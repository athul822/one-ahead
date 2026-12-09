from typing import Literal
from pydantic import BaseModel, Field, field_validator


PostStatus = Literal["done", "failed", "invalid_id", "skipped"]


class UnarchiveRequest(BaseModel):
    """Request body for POST /unarchive."""

    post_ids: list[str] = Field(..., min_length=1)

    @field_validator("post_ids")
    @classmethod
    def validate_post_ids(cls, value: list[str]) -> list[str]:
        if not value:
            raise ValueError("post_ids must contain at least 1 item")
        seen: set[str] = set()
        for item in value:
            if not isinstance(item, str):
                raise ValueError("Each post_id must be a string")
            trimmed = item.strip()
            if not trimmed:
                raise ValueError("post_ids must not contain empty strings")
            if trimmed in seen:
                raise ValueError("post_ids must be unique")
            seen.add(trimmed)
        return value


class PostResult(BaseModel):
    """Per-post unarchive outcome."""

    id: str
    status: PostStatus
    error: str | None = None


class UnarchiveResponse(BaseModel):
    """Response payload for POST /unarchive."""

    results: list[PostResult]
    aborted: bool = False
    abort_reason: str | None = None


class HealthResponse(BaseModel):
    """Response payload for GET /health."""

    ok: bool = True
