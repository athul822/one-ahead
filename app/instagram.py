import base64
import binascii
import json
import logging
import random
import re
import threading
import time
from typing import Any, Callable
from urllib.parse import urlparse

import httpx
from instagrapi import Client
from instagrapi.exceptions import (
    CaptchaChallengeRequired,
    ChallengeError,
    ChallengeRequired,
    ClientLoginRequired,
    ClientThrottledError,
    ClientUnauthorizedError,
    FeedbackRequired,
    LoginRequired,
    PleaseWaitFewMinutes,
    ProxyAddressIsBlocked,
    RateLimitError,
    ReloginAttemptExceeded,
    SentryBlock,
)

from app.auth import mask_secret
from app.config import Settings
from app.models import (
    MediaItem,
    PostResult,
    PostTab,
    PostsResponse,
    UnarchiveResponse,
)

logger = logging.getLogger(__name__)

# Process-level lock ensuring only one Instagram batch/fetch executes at a time.
_BATCH_LOCK = threading.Lock()

_NUMERIC_RE = re.compile(r"^\d{1,30}$")
_PK_USERID_RE = re.compile(r"^(\d{1,30})_(\d{1,30})$")
_SHORTCODE_RE = re.compile(r"^[A-Za-z0-9_-]{6,45}$")
_URL_MEDIA_SEGMENTS = {"p", "reel", "reels", "tv"}

_ALLOWED_THUMB_SUFFIXES = (
    ".cdninstagram.com",
    ".fbcdn.net",
    ".instagram.com",
)
_MAX_THUMB_BYTES = 5 * 1024 * 1024

SESSION_INVALID_EXCEPTIONS = (
    LoginRequired,
    ClientLoginRequired,
    ClientUnauthorizedError,
    ReloginAttemptExceeded,
)

ABORT_REASON_MAP: tuple[tuple[tuple[type[BaseException], ...], str], ...] = (
    (SESSION_INVALID_EXCEPTIONS, "session_invalid"),
    ((ChallengeRequired, ChallengeError, CaptchaChallengeRequired), "challenge_required"),
    ((PleaseWaitFewMinutes, RateLimitError, ClientThrottledError), "rate_limited"),
    ((FeedbackRequired,), "feedback_required"),
    ((SentryBlock,), "sentry_block"),
    ((ProxyAddressIsBlocked,), "proxy_blocked"),
)

_ALREADY_VISIBLE_MARKERS = (
    "already visible",
    "already unarchived",
    "not archived",
    "not in archive",
    "already in feed",
)

_ALREADY_ARCHIVED_MARKERS = (
    "already archived",
    "already only me",
)


class BatchInProgressError(Exception):
    """Raised when another Instagram operation is already running."""


class InvalidSessionError(Exception):
    """Raised when the stored Instagram session cannot be decoded or loaded."""


class InvalidPostIdError(Exception):
    """Raised when a post identifier cannot be parsed into a media PK."""


class UpstashNotConfiguredError(Exception):
    """Raised when runtime session updates are attempted without Upstash Redis."""


class InvalidThumbUrlError(Exception):
    """Raised when a requested thumbnail URL is outside the Instagram CDN allowlist."""


def _sanitize_error_message(exc: BaseException) -> str:
    """Return a concise, secret-free error message."""
    msg = f"{type(exc).__name__}: {exc}".strip()
    if len(msg) > 200:
        msg = msg[:197] + "..."
    return msg


def _is_already_in_target_state(exc: BaseException, revert: bool) -> bool:
    """Return True when Instagram indicates the post is already in the desired state."""
    msg = str(exc).lower()
    markers = _ALREADY_VISIBLE_MARKERS if revert else _ALREADY_ARCHIVED_MARKERS
    return any(marker in msg for marker in markers)


def _classify_abort(exc: BaseException) -> str | None:
    """Map an instagrapi exception to an abort_reason, or None for per-post errors."""
    for exc_types, reason in ABORT_REASON_MAP:
        if isinstance(exc, exc_types):
            return reason
    return None


def decode_session_b64(session_b64: str) -> dict[str, Any]:
    """Decode base64-encoded JSON session settings."""
    raw = (session_b64 or "").strip()
    if not raw:
        raise InvalidSessionError("Session data is empty")
    try:
        decoded_bytes = base64.b64decode(raw, validate=True)
        parsed = json.loads(decoded_bytes.decode("utf-8"))
    except (binascii.Error, UnicodeDecodeError, json.JSONDecodeError, ValueError) as exc:
        raise InvalidSessionError("Session data is malformed") from exc
    if not isinstance(parsed, dict) or not parsed:
        raise InvalidSessionError("Session payload must be a non-empty JSON object")
    return parsed


def encode_session_b64(session_data: dict[str, Any]) -> str:
    """Encode session settings dict as a compact base64 JSON string."""
    payload = json.dumps(session_data, separators=(",", ":")).encode("utf-8")
    return base64.b64encode(payload).decode("ascii")


class UpstashSessionStore:
    """Minimal Upstash Redis REST client for reading and persisting IG_SESSION_B64."""

    def __init__(self, rest_url: str, rest_token: str, key: str) -> None:
        self.rest_url = rest_url.rstrip("/")
        self.rest_token = rest_token
        self.key = key

    def _headers(self) -> dict[str, str]:
        return {"Authorization": f"Bearer {self.rest_token}"}

    def get_session_b64(self) -> str | None:
        with httpx.Client(timeout=10.0) as http:
            resp = http.post(
                self.rest_url,
                headers=self._headers(),
                json=["GET", self.key],
            )
            resp.raise_for_status()
            data = resp.json()
        result = data.get("result")
        return result if isinstance(result, str) and result.strip() else None

    def set_session_b64(self, session_b64: str) -> None:
        with httpx.Client(timeout=10.0) as http:
            resp = http.post(
                self.rest_url,
                headers=self._headers(),
                json=["SET", self.key, session_b64],
            )
            resp.raise_for_status()


def _make_store(
    settings: Settings,
    store_factory: Callable[[Settings], UpstashSessionStore] | None = None,
) -> UpstashSessionStore:
    if store_factory is not None:
        return store_factory(settings)
    return UpstashSessionStore(
        settings.upstash_redis_rest_url or "",
        settings.upstash_redis_rest_token or "",
        settings.upstash_session_key,
    )


def load_session_dict(
    settings: Settings,
    store_factory: Callable[[Settings], UpstashSessionStore] | None = None,
) -> tuple[dict[str, Any], UpstashSessionStore | None]:
    """Load session settings, preferring Upstash Redis if configured."""
    store: UpstashSessionStore | None = None
    session_b64: str | None = None

    if settings.has_upstash:
        store = _make_store(settings, store_factory=store_factory)
        try:
            session_b64 = store.get_session_b64()
            if session_b64:
                logger.info(
                    "Loaded Instagram session from Upstash Redis (len=%d)",
                    len(session_b64),
                )
        except Exception as exc:
            logger.warning(
                "Failed to read session from Upstash Redis (%s); falling back to env",
                type(exc).__name__,
            )

    if not session_b64:
        session_b64 = settings.ig_session_b64
        if session_b64:
            logger.info(
                "Loaded Instagram session from IG_SESSION_B64 (len=%d)",
                len(session_b64.strip()),
            )

    if not session_b64 or not session_b64.strip():
        raise InvalidSessionError("No Instagram session configured")

    return decode_session_b64(session_b64), store


def save_session_if_needed(
    client: Client,
    store: UpstashSessionStore | None,
) -> None:
    """Persist refreshed instagrapi settings back to Upstash Redis when configured."""
    if store is None:
        return
    try:
        refreshed = client.get_settings()
        if isinstance(refreshed, dict) and refreshed:
            encoded = encode_session_b64(refreshed)
            store.set_session_b64(encoded)
            logger.info("Persisted refreshed session to Upstash Redis (len=%d)", len(encoded))
    except Exception as exc:
        logger.warning(
            "Failed to persist refreshed session to Upstash Redis (%s)",
            type(exc).__name__,
        )


_DEVICE_TEMPLATE_KEYS = (
    "uuids",
    "device_settings",
    "user_agent",
    "country",
    "country_code",
    "locale",
    "timezone_offset",
    "timezone_name",
)
_SESSIONID_PAIR_RE = re.compile(r"(?:^|;\s*)sessionid\s*=", re.IGNORECASE)


def extract_sessionid_from_cookie_input(raw: str) -> str:
    """Extract and validate an Instagram sessionid from a raw value, Cookie header, or JSON."""
    text = (raw or "").strip()
    if not text:
        raise InvalidSessionError("Session cookie input is empty")

    candidate: str | None = None
    if text[0] in ("{", "["):
        try:
            parsed = json.loads(text)
        except json.JSONDecodeError as exc:
            raise InvalidSessionError("Cookie JSON is malformed") from exc
        if isinstance(parsed, list):
            for item in parsed:
                if (
                    isinstance(item, dict)
                    and str(item.get("name", "")).strip().lower() == "sessionid"
                ):
                    val = item.get("value")
                    if isinstance(val, str) and val.strip():
                        candidate = val.strip()
                        break
        elif isinstance(parsed, dict):
            if isinstance(parsed.get("sessionid"), str) and parsed["sessionid"].strip():
                candidate = parsed["sessionid"].strip()
            elif isinstance(parsed.get("cookies"), dict):
                val = parsed["cookies"].get("sessionid")
                if isinstance(val, str) and val.strip():
                    candidate = val.strip()
        if not candidate:
            raise InvalidSessionError("No 'sessionid' cookie found in JSON input")
    else:
        header_text = text
        if header_text.lower().startswith("cookie:"):
            header_text = header_text.split(":", 1)[1].strip()
        if ";" in header_text or _SESSIONID_PAIR_RE.search(header_text):
            for part in header_text.split(";"):
                segment = part.strip()
                if "=" not in segment:
                    continue
                name, value = segment.split("=", 1)
                if name.strip().lower() == "sessionid":
                    candidate = value.strip()
                    break
            if candidate is None:
                raise InvalidSessionError("No 'sessionid' cookie found in cookie string")
        else:
            candidate = header_text

    candidate = candidate.strip().strip("\"'")
    if (
        len(candidate) <= 30
        or not re.match(r"^\d+", candidate)
        or any(ch.isspace() or ch == ";" for ch in candidate)
    ):
        raise InvalidSessionError(
            "Invalid Instagram sessionid cookie (expected the full 'sessionid' value starting with your numeric user ID)"
        )
    return candidate


def _load_device_template(
    settings: Settings,
    store: UpstashSessionStore,
) -> dict[str, Any]:
    """Return non-auth device settings from any existing session to preserve device fingerprint."""
    try:
        existing, _ = load_session_dict(settings, store_factory=lambda _cfg: store)
    except InvalidSessionError:
        return {}
    return {
        key: existing[key]
        for key in _DEVICE_TEMPLATE_KEYS
        if key in existing
    }


def _build_login_client(device_template: dict[str, Any], settings: Settings) -> Client:
    """Construct an instagrapi Client seeded with optional device template and proxy."""
    client = Client()
    if settings.ig_proxy and settings.ig_proxy.strip():
        client.set_proxy(settings.ig_proxy.strip())
    if device_template:
        client.set_settings(device_template)
    return client


def update_session_b64(
    session_b64: str,
    settings: Settings,
    store_factory: Callable[[Settings], UpstashSessionStore] | None = None,
) -> None:
    """Validate and save a new base64 session into Upstash Redis."""
    if not settings.has_upstash and store_factory is None:
        raise UpstashNotConfiguredError(
            "UPSTASH_REDIS_REST_URL and UPSTASH_REDIS_REST_TOKEN must be set to update sessions at runtime"
        )
    parsed = decode_session_b64(session_b64)
    normalized_b64 = encode_session_b64(parsed)
    store = _make_store(settings, store_factory=store_factory)
    store.set_session_b64(normalized_b64)
    logger.info("Updated stored session in Upstash Redis (len=%d)", len(normalized_b64))


def update_session_from_cookie(
    session_cookie: str,
    settings: Settings,
    store_factory: Callable[[Settings], UpstashSessionStore] | None = None,
    client_factory: Callable[[dict[str, Any], Settings], Client] | None = None,
) -> str:
    """Exchange an Instagram sessionid cookie for a full instagrapi session and persist it."""
    if not settings.has_upstash and store_factory is None:
        raise UpstashNotConfiguredError(
            "UPSTASH_REDIS_REST_URL and UPSTASH_REDIS_REST_TOKEN must be set to update sessions at runtime"
        )
    sessionid = extract_sessionid_from_cookie_input(session_cookie)

    if not _BATCH_LOCK.acquire(blocking=False):
        raise BatchInProgressError("Another Instagram operation is currently running")

    try:
        store = _make_store(settings, store_factory=store_factory)
        device_template = _load_device_template(settings, store)
        factory = client_factory or _build_login_client
        client = factory(device_template, settings)
        try:
            client.login_by_sessionid(sessionid)
        except AssertionError as exc:
            raise InvalidSessionError("Invalid Instagram sessionid cookie format") from exc
        except (ChallengeRequired, ChallengeError, CaptchaChallengeRequired) as exc:
            raise InvalidSessionError(
                "Instagram requires a security challenge for this session; verify in browser and try again"
            ) from exc
        except SESSION_INVALID_EXCEPTIONS as exc:
            raise InvalidSessionError(
                "Instagram rejected this sessionid cookie (expired or invalid)"
            ) from exc
        except Exception as exc:
            raise InvalidSessionError(
                f"Failed to verify sessionid cookie ({_sanitize_error_message(exc)})"
            ) from exc

        refreshed = client.get_settings()
        if not isinstance(refreshed, dict) or not refreshed:
            raise InvalidSessionError("Instagram client returned empty session settings")

        normalized_b64 = encode_session_b64(refreshed)
        store.set_session_b64(normalized_b64)
        username = str(getattr(client, "username", "") or "")
        logger.info(
            "Updated stored session from sessionid cookie in Upstash Redis (len=%d)",
            len(normalized_b64),
        )
        return username
    finally:
        _BATCH_LOCK.release()


def build_client(session_data: dict[str, Any], settings: Settings) -> Client:
    """Construct an instagrapi Client from saved session settings (never logs in)."""
    client = Client()
    if settings.ig_proxy and settings.ig_proxy.strip():
        client.set_proxy(settings.ig_proxy.strip())
    client.set_settings(session_data)
    logger.debug(
        "Initialized Instagram client (proxy=%s, api_key=%s)",
        "set" if settings.ig_proxy else "unset",
        mask_secret(settings.api_key),
    )
    return client


def _extract_shortcode_from_url(raw: str) -> str:
    """Validate an Instagram post/reel URL and return its canonical URL for instagrapi."""
    candidate = raw if "://" in raw else f"https://{raw}"
    parsed = urlparse(candidate)
    if parsed.scheme not in ("http", "https"):
        raise InvalidPostIdError("Unsupported URL scheme")
    host = parsed.netloc.lower().split(":")[0]
    if host != "instagram.com" and not host.endswith(".instagram.com"):
        raise InvalidPostIdError("URL host must be instagram.com")

    parts = [p for p in parsed.path.split("/") if p]
    code: str | None = None
    if len(parts) >= 2 and parts[0].lower() in _URL_MEDIA_SEGMENTS:
        code = parts[1]
    elif len(parts) >= 3 and parts[1].lower() in _URL_MEDIA_SEGMENTS:
        code = parts[2]

    if not code or not _SHORTCODE_RE.match(code):
        raise InvalidPostIdError("URL does not contain a valid media shortcode")
    seg = parts[0].lower() if parts[0].lower() in _URL_MEDIA_SEGMENTS else parts[1].lower()
    return f"https://www.instagram.com/{seg}/{code}/"


def normalize_post_id(client: Client, raw_id: str) -> str:
    """Normalize a pk, pk_userid, shortcode, or Instagram URL to a numeric media pk."""
    s = raw_id.strip()
    if not s:
        raise InvalidPostIdError("Empty post identifier")

    if "://" in s or "instagram.com/" in s.lower():
        canonical_url = _extract_shortcode_from_url(s)
        try:
            pk = str(client.media_pk_from_url(canonical_url))
        except Exception as exc:
            raise InvalidPostIdError("Failed to parse media URL") from exc
        if not _NUMERIC_RE.match(pk) or int(pk) <= 0:
            raise InvalidPostIdError("Parsed media PK from URL is invalid")
        return pk

    if _NUMERIC_RE.match(s):
        if int(s) <= 0:
            raise InvalidPostIdError("Media PK must be positive")
        return s

    pk_user_match = _PK_USERID_RE.match(s)
    if pk_user_match:
        pk, user_id = pk_user_match.groups()
        if int(pk) <= 0 or int(user_id) <= 0:
            raise InvalidPostIdError("Media ID components must be positive")
        return pk

    if _SHORTCODE_RE.match(s):
        try:
            pk = str(client.media_pk_from_code(s))
        except Exception as exc:
            raise InvalidPostIdError("Failed to decode shortcode") from exc
        if not _NUMERIC_RE.match(pk) or int(pk) <= 0:
            raise InvalidPostIdError("Decoded media PK is invalid")
        return pk

    raise InvalidPostIdError("Unrecognized post identifier format")


def _abort_all(
    post_ids: list[str],
    existing: list[PostResult],
    start_idx: int,
    reason: str,
    error_message: str | None = None,
) -> UnarchiveResponse:
    """Mark remaining posts from start_idx onward as skipped and return aborted response."""
    results = list(existing)
    for idx in range(start_idx, len(post_ids)):
        err = error_message if idx == start_idx else None
        results.append(PostResult(id=post_ids[idx], status="skipped", error=err))
    return UnarchiveResponse(results=results, aborted=True, abort_reason=reason)


def run_archive_batch(
    post_ids: list[str],
    settings: Settings,
    revert: bool = True,
    client_factory: Callable[[dict[str, Any], Settings], Client] | None = None,
    store_factory: Callable[[Settings], UpstashSessionStore] | None = None,
    sleep_fn: Callable[[float], None] | None = None,
    rng: random.Random | None = None,
) -> UnarchiveResponse:
    """Sequentially archive (revert=False) or unarchive (revert=True) posts under a lock."""
    if not _BATCH_LOCK.acquire(blocking=False):
        raise BatchInProgressError("Another Instagram operation is already in progress")

    factory = client_factory if client_factory is not None else build_client
    do_sleep = sleep_fn if sleep_fn is not None else time.sleep

    try:
        try:
            session_data, store = load_session_dict(settings, store_factory=store_factory)
            client = factory(session_data, settings)
        except InvalidSessionError:
            return _abort_all(
                post_ids,
                [],
                0,
                reason="session_invalid",
                error_message="Session missing or invalid; re-run scripts/export_session.py",
            )

        rand = rng if rng is not None else random
        results: list[PostResult] = []
        performed_request = False
        session_invalid = False

        for idx, raw_id in enumerate(post_ids):
            try:
                media_pk = normalize_post_id(client, raw_id)
            except InvalidPostIdError:
                results.append(
                    PostResult(id=raw_id, status="invalid_id", error="Invalid post identifier")
                )
                continue

            if performed_request and settings.max_delay > 0:
                delay = rand.uniform(settings.min_delay, settings.max_delay)
                do_sleep(delay)

            # Avoid an extra media_info_v1 lookup when the authenticated user_id is known.
            user_id = getattr(client, "user_id", None)
            target_id = (
                f"{media_pk}_{user_id}"
                if isinstance(user_id, int) and not isinstance(user_id, bool) and user_id > 0
                else media_pk
            )

            performed_request = True
            try:
                # Verified in instagrapi 2.2.1 & 3.2.26: Client.media_archive takes revert=True/False.
                ok = client.media_archive(target_id, revert=revert)
                if ok is False:
                    results.append(
                        PostResult(
                            id=raw_id,
                            status="failed",
                            error="Instagram returned non-ok status",
                        )
                    )
                else:
                    results.append(PostResult(id=raw_id, status="done"))
            except Exception as exc:
                abort_reason = _classify_abort(exc)
                if abort_reason is not None:
                    session_invalid = abort_reason == "session_invalid"
                    err_msg = (
                        "Session invalid; re-run scripts/export_session.py"
                        if session_invalid
                        else _sanitize_error_message(exc)
                    )
                    if not session_invalid:
                        save_session_if_needed(client, store)
                    return _abort_all(
                        post_ids,
                        results,
                        idx,
                        reason=abort_reason,
                        error_message=err_msg,
                    )

                if _is_already_in_target_state(exc, revert=revert):
                    results.append(PostResult(id=raw_id, status="done"))
                else:
                    results.append(
                        PostResult(
                            id=raw_id,
                            status="failed",
                            error=_sanitize_error_message(exc),
                        )
                    )

        if performed_request and not session_invalid:
            save_session_if_needed(client, store)

        return UnarchiveResponse(results=results, aborted=False, abort_reason=None)
    finally:
        _BATCH_LOCK.release()


def unarchive_batch(
    post_ids: list[str],
    settings: Settings,
    client_factory: Callable[[dict[str, Any], Settings], Client] | None = None,
    store_factory: Callable[[Settings], UpstashSessionStore] | None = None,
    sleep_fn: Callable[[float], None] | None = None,
    rng: random.Random | None = None,
) -> UnarchiveResponse:
    """Sequentially unarchive posts on the authenticated account under a process lock."""
    return run_archive_batch(
        post_ids=post_ids,
        settings=settings,
        revert=True,
        client_factory=client_factory,
        store_factory=store_factory,
        sleep_fn=sleep_fn,
        rng=rng,
    )


def archive_batch(
    post_ids: list[str],
    settings: Settings,
    client_factory: Callable[[dict[str, Any], Settings], Client] | None = None,
    store_factory: Callable[[Settings], UpstashSessionStore] | None = None,
    sleep_fn: Callable[[float], None] | None = None,
    rng: random.Random | None = None,
) -> UnarchiveResponse:
    """Sequentially archive posts on the authenticated account under a process lock."""
    return run_archive_batch(
        post_ids=post_ids,
        settings=settings,
        revert=False,
        client_factory=client_factory,
        store_factory=store_factory,
        sleep_fn=sleep_fn,
        rng=rng,
    )


def _extract_thumbnail_url(media: Any) -> str | None:
    """Pick the best available thumbnail URL from an instagrapi Media object."""
    thumb = getattr(media, "thumbnail_url", None)
    if thumb:
        return str(thumb)

    resources = getattr(media, "resources", None) or []
    for res in resources:
        res_thumb = getattr(res, "thumbnail_url", None)
        if res_thumb:
            return str(res_thumb)

    image_versions2 = getattr(media, "image_versions2", None)
    candidates = getattr(image_versions2, "candidates", None) or []
    if candidates:
        url = getattr(candidates[0], "url", None)
        if url:
            return str(url)
    return None


def _media_to_item(media: Any, archived: bool) -> MediaItem:
    pk = str(getattr(media, "pk", ""))
    code = str(getattr(media, "code", ""))
    taken_at_raw = getattr(media, "taken_at", "")
    taken_at = (
        taken_at_raw.isoformat()
        if hasattr(taken_at_raw, "isoformat")
        else str(taken_at_raw)
    )
    media_type = int(getattr(media, "media_type", 1) or 1)
    product_type = str(getattr(media, "product_type", "") or "")
    seg = "reel" if product_type == "clips" else "p"
    permalink = f"https://www.instagram.com/{seg}/{code}/" if code else ""
    return MediaItem(
        pk=pk,
        id=str(getattr(media, "id", pk)),
        code=code,
        media_type=media_type,
        product_type=product_type,
        thumbnail_url=_extract_thumbnail_url(media),
        caption=str(getattr(media, "caption_text", "") or ""),
        taken_at=taken_at,
        like_count=int(getattr(media, "like_count", 0) or 0),
        comment_count=int(getattr(media, "comment_count", 0) or 0),
        archived=archived,
        permalink=permalink,
    )


def list_posts(
    tab: PostTab,
    settings: Settings,
    cursor: str = "",
    limit: int = 18,
    client_factory: Callable[[dict[str, Any], Settings], Client] | None = None,
    store_factory: Callable[[Settings], UpstashSessionStore] | None = None,
) -> PostsResponse:
    """Fetch a page of active or archived posts for the authenticated account."""
    if not _BATCH_LOCK.acquire(blocking=False):
        raise BatchInProgressError("Another Instagram operation is already in progress")

    factory = client_factory if client_factory is not None else build_client
    try:
        try:
            session_data, store = load_session_dict(settings, store_factory=store_factory)
            client = factory(session_data, settings)
        except InvalidSessionError:
            return PostsResponse(
                items=[],
                next_cursor="",
                aborted=True,
                abort_reason="session_invalid",
                error="Session missing or invalid; re-run scripts/export_session.py",
            )

        try:
            if tab == "archived":
                medias, next_cursor = client.archive_medias_paginated_v1(
                    amount=limit, end_cursor=cursor
                )
            else:
                user_id = getattr(client, "user_id", None)
                if not isinstance(user_id, int) or isinstance(user_id, bool) or user_id <= 0:
                    user_id = int(client.account_info().pk)
                medias, next_cursor = client.user_medias_paginated_v1(
                    str(user_id), amount=limit, end_cursor=cursor
                )
        except Exception as exc:
            abort_reason = _classify_abort(exc)
            if abort_reason is not None:
                session_invalid = abort_reason == "session_invalid"
                if not session_invalid:
                    save_session_if_needed(client, store)
                return PostsResponse(
                    items=[],
                    next_cursor="",
                    aborted=True,
                    abort_reason=abort_reason,
                    error=(
                        "Session invalid; re-run scripts/export_session.py"
                        if session_invalid
                        else _sanitize_error_message(exc)
                    ),
                )
            return PostsResponse(
                items=[],
                next_cursor="",
                aborted=False,
                error=_sanitize_error_message(exc),
            )

        save_session_if_needed(client, store)
        items = [_media_to_item(m, archived=(tab == "archived")) for m in medias]
        return PostsResponse(
            items=items,
            next_cursor=next_cursor or "",
            aborted=False,
            abort_reason=None,
        )
    finally:
        _BATCH_LOCK.release()


def validate_media_thumb_url(url: str) -> str:
    """Ensure thumbnail proxy URL points strictly to an HTTPS Instagram/Meta CDN host."""
    raw = (url or "").strip()
    parsed = urlparse(raw)
    if parsed.scheme != "https" or not parsed.netloc:
        raise InvalidThumbUrlError("Thumbnail URL must use HTTPS")
    if parsed.username or parsed.password:
        raise InvalidThumbUrlError("Credentials are not allowed in thumbnail URL")
    host = parsed.hostname.lower() if parsed.hostname else ""
    if not any(
        host == suffix.lstrip(".") or host.endswith(suffix)
        for suffix in _ALLOWED_THUMB_SUFFIXES
    ):
        raise InvalidThumbUrlError("Thumbnail host is not an allowed Instagram CDN domain")
    return raw


def fetch_media_thumb(url: str) -> tuple[bytes, str]:
    """Fetch a validated Instagram CDN thumbnail image safely."""
    safe_url = validate_media_thumb_url(url)
    with httpx.Client(timeout=10.0, follow_redirects=False) as http:
        resp = http.get(safe_url)
        resp.raise_for_status()
        content_type = resp.headers.get("content-type", "image/jpeg").split(";")[0].strip()
        if not content_type.startswith("image/"):
            raise InvalidThumbUrlError("Remote resource is not an image")
        if len(resp.content) > _MAX_THUMB_BYTES:
            raise InvalidThumbUrlError("Thumbnail exceeds maximum allowed size")
        return resp.content, content_type
