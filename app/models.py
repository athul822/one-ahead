from typing import Literal
from pydantic import BaseModel, Field, field_validator, model_validator


PostStatus = Literal["done", "failed", "invalid_id", "skipped"]
PostTab = Literal["active", "archived"]


class UnarchiveRequest(BaseModel):
    """Request body for POST /unarchive and POST /archive."""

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
    """Per-post archive/unarchive outcome."""

    id: str
    status: PostStatus
    error: str | None = None


class UnarchiveResponse(BaseModel):
    """Response payload for POST /unarchive and POST /archive."""

    results: list[PostResult]
    aborted: bool = False
    abort_reason: str | None = None


class MediaItem(BaseModel):
    """Normalized Instagram post summary returned by GET /posts."""

    pk: str
    id: str
    code: str
    media_type: int
    product_type: str = ""
    thumbnail_url: str | None = None
    caption: str = ""
    taken_at: str
    like_count: int = 0
    comment_count: int = 0
    archived: bool
    permalink: str


class PostsResponse(BaseModel):
    """Response payload for GET /posts."""

    items: list[MediaItem]
    next_cursor: str = ""
    aborted: bool = False
    abort_reason: str | None = None
    error: str | None = None


class SessionUpdateRequest(BaseModel):
    """Request body for POST /session."""

    session_b64: str | None = Field(default=None)
    session_cookie: str | None = Field(default=None)

    @model_validator(mode="after")
    def validate_session_input(self) -> "SessionUpdateRequest":
        b64 = (self.session_b64 or "").strip()
        cookie = (self.session_cookie or "").strip()
        if not b64 and not cookie:
            raise ValueError("Provide either session_b64 or session_cookie")
        if b64 and cookie:
            raise ValueError("Provide only one of session_b64 or session_cookie")
        self.session_b64 = b64 or None
        self.session_cookie = cookie or None
        return self


class SessionUpdateResponse(BaseModel):
    """Response payload for POST /session."""

    ok: bool = True
    storage: Literal["upstash_redis"] = "upstash_redis"
    username: str | None = None


class HealthResponse(BaseModel):
    """Response payload for GET /health."""

    ok: bool = True


class VerifyResponse(BaseModel):
    """Response payload for POST /auth/verify."""

    ok: bool = True
    notified: bool = False


class Folder(BaseModel):
    """User-defined folder for organizing Instagram posts."""

    id: str
    name: str
    created_at: str


class FolderCreateRequest(BaseModel):
    """Request body for POST /folders."""

    name: str = Field(..., min_length=1, max_length=60)

    @field_validator("name")
    @classmethod
    def strip_name(cls, value: str) -> str:
        cleaned = value.strip()
        if not cleaned:
            raise ValueError("Folder name cannot be empty")
        return cleaned


class FolderMoveRequest(BaseModel):
    """Request body for POST /folders/move."""

    folder_id: str | None = None
    post_ids: list[str] = Field(..., min_length=1, max_length=200)
    posts_meta: list[MediaItem] = Field(default_factory=list)

    @field_validator("post_ids")
    @classmethod
    def validate_pks(cls, value: list[str]) -> list[str]:
        cleaned: list[str] = []
        seen: set[str] = set()
        for item in value:
            s = item.strip()
            if s and s not in seen:
                seen.add(s)
                cleaned.append(s)
        if not cleaned:
            raise ValueError("post_ids must contain at least 1 non-empty ID")
        return cleaned


class FolderOrderRequest(BaseModel):
    """Request body for PATCH /folders/{folder_id}/order."""

    post_ids: list[str] = Field(default_factory=list, max_length=200)

    @field_validator("post_ids")
    @classmethod
    def validate_order_pks(cls, value: list[str]) -> list[str]:
        cleaned: list[str] = []
        seen: set[str] = set()
        for item in value:
            s = item.strip()
            if s and s not in seen:
                seen.add(s)
                cleaned.append(s)
        return cleaned


class AlphabetSettingsRequest(BaseModel):
    """Request body for PUT /settings/alphabet."""

    alphabet_folder_ids: list[str] = Field(default_factory=list, max_length=15)

    @field_validator("alphabet_folder_ids")
    @classmethod
    def validate_folder_ids(cls, value: list[str]) -> list[str]:
        cleaned: list[str] = []
        seen: set[str] = set()
        for item in value:
            s = item.strip()
            if s and s not in seen:
                seen.add(s)
                cleaned.append(s)
        return cleaned[:15]


class WordUnarchiveRequest(BaseModel):
    """Request body for POST /unarchive/word."""

    word: str = Field(..., min_length=1, max_length=200)


class WordUnarchiveStepRequest(BaseModel):
    """Request body for POST /unarchive/step (called by QStash)."""

    post_id: str = Field(..., min_length=1, max_length=100)


class WordUnarchiveResponse(BaseModel):
    """Response payload for POST /unarchive/word."""

    ok: bool = True
    accepted: bool = True
    normalized_word: str
    queued_count: int


class FoldersState(BaseModel):
    """Persisted folder definitions, post->folder assignments, and cached metadata."""

    folders: list[Folder] = Field(default_factory=list)
    assignments: dict[str, str] = Field(default_factory=dict)
    posts_meta: dict[str, MediaItem] = Field(default_factory=dict)
    folder_orders: dict[str, list[str]] = Field(default_factory=dict)
    alphabet_folder_ids: list[str] = Field(default_factory=list)
    persistent: bool = False
