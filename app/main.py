import logging
from fastapi import Depends, FastAPI, HTTPException, status

from app.auth import verify_api_key
from app.config import Settings, get_settings
from app.instagram import BatchInProgressError, unarchive_batch
from app.models import HealthResponse, UnarchiveRequest, UnarchiveResponse

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s %(levelname)s [%(name)s] %(message)s",
)

app = FastAPI(
    title="ig-unarchive-service",
    description="Personal API for sequentially unarchiving posts on a single Instagram account.",
    version="1.0.0",
)


@app.get("/health", response_model=HealthResponse)
def health() -> HealthResponse:
    """Lightweight health check without auth or external calls."""
    return HealthResponse(ok=True)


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
    if len(payload.post_ids) > settings.max_batch:
        raise HTTPException(
            status_code=getattr(status, "HTTP_422_UNPROCESSABLE_CONTENT", 422),
            detail=f"post_ids may contain at most {settings.max_batch} items",
        )

    try:
        return unarchive_batch(payload.post_ids, settings)
    except BatchInProgressError as exc:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail=str(exc),
        ) from exc

