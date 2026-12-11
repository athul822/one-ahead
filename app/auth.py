import hashlib
import logging
import secrets
import threading
import time

import httpx
from fastapi import Depends, Header, HTTPException, Request, status

from app.config import Settings, get_settings
from app.notify import send_login_notification

logger = logging.getLogger(__name__)

_RATE_LOCK = threading.Lock()
# Maps IP hash -> (failed_count, expires_at_epoch)
_FAILED_ATTEMPTS: dict[str, tuple[int, float]] = {}


def mask_secret(value: str | None, visible: int = 4) -> str:
    """Return a masked representation of a secret for safe logging."""
    if not value:
        return "<unset>"
    if len(value) <= visible * 2:
        return "***"
    return f"{value[:visible]}...{value[-visible:]}"


def reset_rate_limiter() -> None:
    """Clear in-memory failed login counters (used by tests)."""
    with _RATE_LOCK:
        _FAILED_ATTEMPTS.clear()


def extract_client_info(request: Request) -> tuple[str, str]:
    """Return (client_ip, user_agent) from an incoming FastAPI request."""
    forwarded = request.headers.get("x-forwarded-for", "").strip()
    if forwarded:
        client_ip = forwarded.split(",")[0].strip()
    elif request.headers.get("x-real-ip"):
        client_ip = request.headers.get("x-real-ip", "").strip()
    elif request.client and request.client.host:
        client_ip = request.client.host
    else:
        client_ip = "unknown"
    user_agent = request.headers.get("user-agent", "unknown")
    return client_ip, user_agent


def _ip_key(client_ip: str) -> str:
    digest = hashlib.sha256(client_ip.encode("utf-8")).hexdigest()[:16]
    return f"ig_unarchive:auth_fail:{digest}"


def _upstash_get_int(settings: Settings, key: str) -> int:
    url = (settings.upstash_redis_rest_url or "").rstrip("/")
    headers = {"Authorization": f"Bearer {settings.upstash_redis_rest_token}"}
    with httpx.Client(timeout=3.0) as http:
        resp = http.post(url, headers=headers, json=["GET", key])
        resp.raise_for_status()
        val = resp.json().get("result")
    return int(val) if val is not None else 0


def _upstash_incr_with_ttl(settings: Settings, key: str, ttl: int) -> int:
    url = (settings.upstash_redis_rest_url or "").rstrip("/")
    headers = {"Authorization": f"Bearer {settings.upstash_redis_rest_token}"}
    with httpx.Client(timeout=3.0) as http:
        resp = http.post(
            f"{url}/pipeline",
            headers=headers,
            json=[["INCR", key], ["EXPIRE", key, ttl]],
        )
        resp.raise_for_status()
        results = resp.json()
    return int(results[0]["result"])


def _upstash_delete(settings: Settings, key: str) -> None:
    url = (settings.upstash_redis_rest_url or "").rstrip("/")
    headers = {"Authorization": f"Bearer {settings.upstash_redis_rest_token}"}
    with httpx.Client(timeout=3.0) as http:
        resp = http.post(url, headers=headers, json=["DEL", key])
        resp.raise_for_status()


def _get_failed_count(settings: Settings, key: str) -> int:
    if settings.has_upstash:
        try:
            return _upstash_get_int(settings, key)
        except Exception as exc:
            logger.warning("Upstash auth check failed (%s); using memory", type(exc).__name__)
    now = time.monotonic()
    with _RATE_LOCK:
        entry = _FAILED_ATTEMPTS.get(key)
        if not entry:
            return 0
        count, expires_at = entry
        if now >= expires_at:
            _FAILED_ATTEMPTS.pop(key, None)
            return 0
        return count


def _record_failure(settings: Settings, key: str) -> int:
    if settings.has_upstash:
        try:
            return _upstash_incr_with_ttl(settings, key, settings.lockout_seconds)
        except Exception as exc:
            logger.warning("Upstash auth incr failed (%s); using memory", type(exc).__name__)
    now = time.monotonic()
    with _RATE_LOCK:
        entry = _FAILED_ATTEMPTS.get(key)
        if not entry or now >= entry[1]:
            count = 1
        else:
            count = entry[0] + 1
        _FAILED_ATTEMPTS[key] = (count, now + settings.lockout_seconds)
        return count


def _clear_failures(settings: Settings, key: str) -> None:
    if settings.has_upstash:
        try:
            _upstash_delete(settings, key)
        except Exception:
            pass
    with _RATE_LOCK:
        _FAILED_ATTEMPTS.pop(key, None)


def verify_api_key(
    request: Request,
    x_api_key: str | None = Header(default=None, alias="X-API-Key"),
    settings: Settings = Depends(get_settings),
) -> None:
    """Validate X-API-Key in constant time with brute-force lockout and alerting."""
    client_ip, user_agent = extract_client_info(request)
    key = _ip_key(client_ip)

    if _get_failed_count(settings, key) >= settings.max_failed_attempts:
        raise HTTPException(
            status_code=status.HTTP_429_TOO_MANY_REQUESTS,
            detail=f"Too many failed attempts. Try again in {settings.lockout_seconds} seconds.",
        )

    expected = settings.api_key
    is_valid = bool(
        expected
        and x_api_key
        and secrets.compare_digest(x_api_key.encode("utf-8"), expected.encode("utf-8"))
    )

    if not is_valid:
        attempts = _record_failure(settings, key)
        if attempts >= settings.max_failed_attempts:
            if attempts == settings.max_failed_attempts:
                send_login_notification(
                    settings,
                    event="login_locked",
                    client_ip=client_ip,
                    user_agent=user_agent,
                    detail=f"Locked after {attempts} failed attempts",
                )
            raise HTTPException(
                status_code=status.HTTP_429_TOO_MANY_REQUESTS,
                detail=f"Too many failed attempts. Try again in {settings.lockout_seconds} seconds.",
            )

        if attempts == 1:
            send_login_notification(
                settings,
                event="login_failed",
                client_ip=client_ip,
                user_agent=user_agent,
            )
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Invalid or missing API key",
        )

    _clear_failures(settings, key)
