import logging
import random
from pathlib import Path

import httpx
from fastapi import (
    BackgroundTasks,
    Depends,
    FastAPI,
    HTTPException,
    Query,
    Request,
    Response,
    status,
)
from fastapi.responses import HTMLResponse
from fastapi.staticfiles import StaticFiles

from app.auth import extract_client_info, verify_api_key
from app.config import Settings, get_settings
from app.folders import (
    DuplicateFolderError,
    FolderNotFoundError,
    create_folder,
    delete_folder,
    get_folders_state,
    move_posts_to_folder,
    rename_folder,
    reorder_folder_posts,
    resolve_word_post_ids,
    sync_folder_archive_status,
    update_alphabet_folders,
)
from app.notify import send_login_notification
from app.instagram import (
    BatchInProgressError,
    InvalidSessionError,
    InvalidThumbUrlError,
    UpstashNotConfiguredError,
    archive_batch,
    fetch_media_thumb,
    list_posts,
    unarchive_batch,
    update_session_b64,
    update_session_from_cookie,
)
from app.models import (
    AlphabetSettingsRequest,
    FolderCreateRequest,
    FolderMoveRequest,
    FolderOrderRequest,
    FoldersState,
    HealthResponse,
    PostTab,
    PostsResponse,
    SessionUpdateRequest,
    SessionUpdateResponse,
    UnarchiveRequest,
    UnarchiveResponse,
    VerifyResponse,
    WordUnarchiveRequest,
    WordUnarchiveResponse,
    WordUnarchiveStepRequest,
)

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s %(levelname)s [%(name)s] %(message)s",
)

STATIC_DIR = Path(__file__).resolve().parent / "static"
STATIC_INDEX = STATIC_DIR / "index.html"
STATIC_ASSETS = STATIC_DIR / "assets"

app = FastAPI(
    title="ig-unarchive-service",
    description="Personal API & web app for managing archived posts on a single Instagram account.",
    version="1.1.0",
)

if STATIC_ASSETS.is_dir():
    app.mount("/assets", StaticFiles(directory=STATIC_ASSETS), name="assets")


def _execute_batch(
    payload: UnarchiveRequest,
    settings: Settings,
    runner,
    archived_target: bool,
) -> UnarchiveResponse:
    if len(payload.post_ids) > settings.max_batch:
        raise HTTPException(
            status_code=getattr(status, "HTTP_422_UNPROCESSABLE_CONTENT", 422),
            detail=f"post_ids may contain at most {settings.max_batch} items",
        )
    try:
        res = runner(payload.post_ids, settings)
    except BatchInProgressError as exc:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail=str(exc),
        ) from exc

    done_ids = [r.id for r in res.results if r.status == "done"]
    if done_ids:
        sync_folder_archive_status(done_ids, archived=archived_target, settings=settings)
    return res


@app.get("/", response_class=HTMLResponse, include_in_schema=False)
def home() -> HTMLResponse:
    """Serve the single-page web management UI."""
    if not STATIC_INDEX.exists():
        raise HTTPException(status_code=404, detail="Web UI not found")
    return HTMLResponse(content=STATIC_INDEX.read_text(encoding="utf-8"))


@app.get("/health", response_model=HealthResponse)
def health() -> HealthResponse:
    """Lightweight health check without auth or external calls."""
    return HealthResponse(ok=True)


@app.post(
    "/auth/verify",
    response_model=VerifyResponse,
    dependencies=[Depends(verify_api_key)],
)
def verify_login(
    request: Request,
    settings: Settings = Depends(get_settings),
) -> VerifyResponse:
    """Verify passcode/API key for UI login and send a login notification."""
    client_ip, user_agent = extract_client_info(request)
    notified = send_login_notification(
        settings,
        event="login_success",
        client_ip=client_ip,
        user_agent=user_agent,
    )
    return VerifyResponse(ok=True, notified=notified)


@app.get(
    "/posts",
    response_model=PostsResponse,
    dependencies=[Depends(verify_api_key)],
)
def get_posts(
    tab: PostTab = Query(default="archived"),
    cursor: str = Query(default=""),
    limit: int = Query(default=18, ge=1, le=50),
    settings: Settings = Depends(get_settings),
) -> PostsResponse:
    """List a page of active or archived posts on the configured account."""
    try:
        return list_posts(tab=tab, settings=settings, cursor=cursor, limit=limit)
    except BatchInProgressError as exc:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail=str(exc),
        ) from exc


@app.post(
    "/unarchive",
    response_model=UnarchiveResponse,
    dependencies=[Depends(verify_api_key)],
)
def unarchive(
    payload: UnarchiveRequest,
    settings: Settings = Depends(get_settings),
) -> UnarchiveResponse:
    """Sequentially unarchive the requested post IDs on the configured account."""
    return _execute_batch(payload, settings, unarchive_batch, archived_target=False)


@app.post(
    "/archive",
    response_model=UnarchiveResponse,
    dependencies=[Depends(verify_api_key)],
)
def archive(
    payload: UnarchiveRequest,
    settings: Settings = Depends(get_settings),
) -> UnarchiveResponse:
    """Sequentially archive the requested post IDs on the configured account."""
    return _execute_batch(payload, settings, archive_batch, archived_target=True)


def _run_word_unarchive_background(post_ids: list[str], settings: Settings) -> None:
    """Execute word-mapped unarchive sequentially in the background with safe delays."""
    try:
        res = unarchive_batch(post_ids, settings)
    except BatchInProgressError as exc:
        logger.warning("Background word unarchive skipped: %s", exc)
        return
    except Exception as exc:
        logger.exception("Background word unarchive failed (%s)", type(exc).__name__)
        return

    done_ids = [r.id for r in res.results if r.status == "done"]
    if done_ids:
        sync_folder_archive_status(done_ids, archived=False, settings=settings)
    if res.aborted:
        logger.warning("Background word unarchive aborted: %s", res.abort_reason)


def _resolve_step_url(request: Request, settings: Settings) -> str:
    """Build the public /unarchive/step callback URL for QStash."""
    if settings.public_base_url and settings.public_base_url.strip():
        base = settings.public_base_url.strip().rstrip("/")
    else:
        base = str(request.base_url).rstrip("/")
        forwarded_proto = request.headers.get("x-forwarded-proto", "").split(",")[0].strip()
        if forwarded_proto == "https" and base.startswith("http://"):
            base = "https://" + base[len("http://"):]
    return f"{base}/unarchive/step"


def _enqueue_qstash_steps(
    post_ids: list[str],
    step_url: str,
    settings: Settings,
) -> None:
    """Publish one delayed QStash message per post so each unarchives in <2s on Vercel."""
    qstash_endpoint = f"{settings.qstash_url.rstrip('/')}/v2/publish/{step_url}"
    cumulative_delay = 0.0
    with httpx.Client(timeout=10.0) as http:
        for idx, pk in enumerate(post_ids):
            if idx > 0:
                step_gap = random.uniform(settings.min_delay, settings.max_delay)
                cumulative_delay += max(step_gap, 1.0)
            headers: dict[str, str] = {
                "Authorization": f"Bearer {(settings.qstash_token or '').strip()}",
                "Content-Type": "application/json",
                "Upstash-Retries": "2",
            }
            if settings.api_key:
                headers["Upstash-Forward-X-API-Key"] = settings.api_key
            delay_sec = int(round(cumulative_delay))
            if delay_sec > 0:
                headers["Upstash-Delay"] = f"{delay_sec}s"
            resp = http.post(qstash_endpoint, headers=headers, json={"post_id": pk})
            if resp.is_error:
                logger.error(
                    "QStash publish failed (%s): %s",
                    resp.status_code,
                    resp.text[:300],
                )
            resp.raise_for_status()


@app.post(
    "/unarchive/step",
    response_model=UnarchiveResponse,
    dependencies=[Depends(verify_api_key)],
)
def unarchive_step(
    payload: WordUnarchiveStepRequest,
    settings: Settings = Depends(get_settings),
) -> UnarchiveResponse:
    """Unarchive a single post (invoked by QStash for each delayed word letter)."""
    try:
        res = unarchive_batch([payload.post_id], settings)
    except BatchInProgressError as exc:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail=str(exc),
        ) from exc

    done_ids = [r.id for r in res.results if r.status == "done"]
    if done_ids:
        sync_folder_archive_status(done_ids, archived=False, settings=settings)
    return res


@app.post(
    "/unarchive/word",
    response_model=WordUnarchiveResponse,
    status_code=status.HTTP_202_ACCEPTED,
)
def unarchive_by_word(
    payload: WordUnarchiveRequest,
    request: Request,
    background_tasks: BackgroundTasks,
    settings: Settings = Depends(get_settings),
) -> WordUnarchiveResponse:
    """Resolve a search word into 1..15 alphabet-folder posts and unarchive via QStash or background."""
    try:
        normalized, post_ids = resolve_word_post_ids(payload.word, settings)
    except httpx.HTTPError as exc:
        raise HTTPException(
            status_code=status.HTTP_502_BAD_GATEWAY,
            detail=f"Failed to load folders from Upstash Redis: {type(exc).__name__}",
        ) from exc

    if post_ids:
        if settings.has_qstash:
            try:
                _enqueue_qstash_steps(
                    post_ids,
                    _resolve_step_url(request, settings),
                    settings,
                )
            except httpx.HTTPError as exc:
                raise HTTPException(
                    status_code=status.HTTP_502_BAD_GATEWAY,
                    detail=f"Failed to enqueue QStash jobs: {type(exc).__name__}",
                ) from exc
        else:
            background_tasks.add_task(_run_word_unarchive_background, post_ids, settings)

    return WordUnarchiveResponse(
        ok=True,
        accepted=True,
        normalized_word=normalized,
        queued_count=len(post_ids),
    )


@app.get(
    "/folders",
    response_model=FoldersState,
    dependencies=[Depends(verify_api_key)],
)
def list_folders(settings: Settings = Depends(get_settings)) -> FoldersState:
    """Return user-defined folders and post assignments."""
    try:
        return get_folders_state(settings)
    except httpx.HTTPError as exc:
        raise HTTPException(
            status_code=status.HTTP_502_BAD_GATEWAY,
            detail=f"Failed to load folders from Upstash Redis: {type(exc).__name__}",
        ) from exc


@app.post(
    "/folders",
    response_model=FoldersState,
    status_code=status.HTTP_201_CREATED,
    dependencies=[Depends(verify_api_key)],
)
def create_folder_route(
    payload: FolderCreateRequest,
    settings: Settings = Depends(get_settings),
) -> FoldersState:
    """Create a new named folder."""
    try:
        return create_folder(payload.name, settings)
    except DuplicateFolderError as exc:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail=str(exc),
        ) from exc
    except httpx.HTTPError as exc:
        raise HTTPException(
            status_code=status.HTTP_502_BAD_GATEWAY,
            detail=f"Failed to save folder in Upstash Redis: {type(exc).__name__}",
        ) from exc


@app.patch(
    "/folders/{folder_id}",
    response_model=FoldersState,
    dependencies=[Depends(verify_api_key)],
)
def rename_folder_route(
    folder_id: str,
    payload: FolderCreateRequest,
    settings: Settings = Depends(get_settings),
) -> FoldersState:
    """Rename an existing folder."""
    try:
        return rename_folder(folder_id, payload.name, settings)
    except FolderNotFoundError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    except DuplicateFolderError as exc:
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail=str(exc)) from exc
    except httpx.HTTPError as exc:
        raise HTTPException(
            status_code=status.HTTP_502_BAD_GATEWAY,
            detail=f"Failed to update folder in Upstash Redis: {type(exc).__name__}",
        ) from exc


@app.delete(
    "/folders/{folder_id}",
    response_model=FoldersState,
    dependencies=[Depends(verify_api_key)],
)
def delete_folder_route(
    folder_id: str,
    settings: Settings = Depends(get_settings),
) -> FoldersState:
    """Delete a folder without modifying Instagram posts."""
    try:
        return delete_folder(folder_id, settings)
    except FolderNotFoundError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    except httpx.HTTPError as exc:
        raise HTTPException(
            status_code=status.HTTP_502_BAD_GATEWAY,
            detail=f"Failed to delete folder in Upstash Redis: {type(exc).__name__}",
        ) from exc


@app.post(
    "/folders/move",
    response_model=FoldersState,
    dependencies=[Depends(verify_api_key)],
)
def move_posts_route(
    payload: FolderMoveRequest,
    settings: Settings = Depends(get_settings),
) -> FoldersState:
    """Move selected posts into a folder (or remove from folders when folder_id is null)."""
    try:
        return move_posts_to_folder(
            folder_id=payload.folder_id,
            post_ids=payload.post_ids,
            posts_meta=payload.posts_meta,
            settings=settings,
        )
    except FolderNotFoundError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    except httpx.HTTPError as exc:
        raise HTTPException(
            status_code=status.HTTP_502_BAD_GATEWAY,
            detail=f"Failed to save folder move in Upstash Redis: {type(exc).__name__}",
        ) from exc


@app.patch(
    "/folders/{folder_id}/order",
    response_model=FoldersState,
    dependencies=[Depends(verify_api_key)],
)
def reorder_folder_route(
    folder_id: str,
    payload: FolderOrderRequest,
    settings: Settings = Depends(get_settings),
) -> FoldersState:
    """Persist custom drag-and-arrange post order (A-Z) for a folder."""
    try:
        return reorder_folder_posts(
            folder_id=folder_id,
            post_ids=payload.post_ids,
            settings=settings,
        )
    except FolderNotFoundError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    except httpx.HTTPError as exc:
        raise HTTPException(
            status_code=status.HTTP_502_BAD_GATEWAY,
            detail=f"Failed to save folder order in Upstash Redis: {type(exc).__name__}",
        ) from exc


@app.put(
    "/settings/alphabet",
    response_model=FoldersState,
    dependencies=[Depends(verify_api_key)],
)
def update_alphabet_settings_route(
    payload: AlphabetSettingsRequest,
    settings: Settings = Depends(get_settings),
) -> FoldersState:
    """Assign up to 15 ordered folders for A-Z word unarchiving."""
    try:
        return update_alphabet_folders(
            folder_ids=payload.alphabet_folder_ids,
            settings=settings,
        )
    except FolderNotFoundError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    except httpx.HTTPError as exc:
        raise HTTPException(
            status_code=status.HTTP_502_BAD_GATEWAY,
            detail=f"Failed to save alphabet settings in Upstash Redis: {type(exc).__name__}",
        ) from exc


@app.post(
    "/session",
    response_model=SessionUpdateResponse,
    dependencies=[Depends(verify_api_key)],
)
def update_session(
    payload: SessionUpdateRequest,
    settings: Settings = Depends(get_settings),
) -> SessionUpdateResponse:
    """Validate and persist a fresh session (IG_SESSION_B64 or sessionid cookie) to Upstash Redis."""
    username: str | None = None
    try:
        if payload.session_b64 is not None:
            update_session_b64(payload.session_b64, settings)
        elif payload.session_cookie is not None:
            username = update_session_from_cookie(payload.session_cookie, settings) or None
    except UpstashNotConfiguredError as exc:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=str(exc),
        ) from exc
    except BatchInProgressError as exc:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail=str(exc),
        ) from exc
    except InvalidSessionError as exc:
        raise HTTPException(
            status_code=getattr(status, "HTTP_422_UNPROCESSABLE_CONTENT", 422),
            detail=str(exc),
        ) from exc
    except httpx.HTTPError as exc:
        raise HTTPException(
            status_code=status.HTTP_502_BAD_GATEWAY,
            detail=f"Failed to store session in Upstash Redis: {type(exc).__name__}",
        ) from exc
    return SessionUpdateResponse(ok=True, username=username)


@app.get(
    "/media-thumb",
    dependencies=[Depends(verify_api_key)],
    include_in_schema=False,
)
def media_thumb(url: str = Query(..., min_length=1)) -> Response:
    """Authenticated proxy for Instagram CDN thumbnails to bypass hotlink blocks."""
    try:
        content, content_type = fetch_media_thumb(url)
    except InvalidThumbUrlError as exc:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=str(exc),
        ) from exc
    except httpx.HTTPError as exc:
        raise HTTPException(
            status_code=status.HTTP_502_BAD_GATEWAY,
            detail=f"Failed to fetch thumbnail: {type(exc).__name__}",
        ) from exc

    return Response(
        content=content,
        media_type=content_type,
        headers={"Cache-Control": "private, max-age=1800"},
    )
