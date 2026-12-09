import secrets
from fastapi import Depends, Header, HTTPException, status

from app.config import Settings, get_settings


def mask_secret(value: str | None, visible: int = 4) -> str:
    """Return a masked representation of a secret for safe logging."""
    if not value:
        return "<unset>"
    if len(value) <= visible * 2:
        return "***"
    return f"{value[:visible]}...{value[-visible:]}"


def verify_api_key(
    x_api_key: str | None = Header(default=None, alias="X-API-Key"),
    settings: Settings = Depends(get_settings),
) -> None:
    """Validate the X-API-Key header in constant time."""
    expected = settings.api_key
    if not expected or not x_api_key:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Invalid or missing API key",
        )
    if not secrets.compare_digest(x_api_key.encode("utf-8"), expected.encode("utf-8")):
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Invalid or missing API key",
        )

