from functools import lru_cache
from pydantic import Field, model_validator
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    """Application configuration loaded from environment variables."""

    model_config = SettingsConfigDict(
        env_file=".env",
        env_file_encoding="utf-8",
        extra="ignore",
    )

    api_key: str = Field(default="", alias="API_KEY")
    ig_session_b64: str = Field(default="", alias="IG_SESSION_B64")
    ig_username: str = Field(default="", alias="IG_USERNAME")
    max_batch: int = Field(default=10, ge=1, le=100, alias="MAX_BATCH")
    min_delay: float = Field(default=2.0, ge=0.0, alias="MIN_DELAY")
    max_delay: float = Field(default=6.0, ge=0.0, alias="MAX_DELAY")
    ig_proxy: str | None = Field(default=None, alias="IG_PROXY")
    upstash_redis_rest_url: str | None = Field(
        default=None, alias="UPSTASH_REDIS_REST_URL"
    )
    upstash_redis_rest_token: str | None = Field(
        default=None, alias="UPSTASH_REDIS_REST_TOKEN"
    )
    upstash_session_key: str = Field(
        default="ig_unarchive:session_b64", alias="UPSTASH_SESSION_KEY"
    )
    qstash_token: str | None = Field(default=None, alias="QSTASH_TOKEN")
    qstash_url: str = Field(
        default="https://qstash.upstash.io", alias="QSTASH_URL"
    )
    public_base_url: str | None = Field(default=None, alias="PUBLIC_BASE_URL")
    notify_webhook_url: str | None = Field(default=None, alias="NOTIFY_WEBHOOK_URL")
    max_failed_attempts: int = Field(
        default=5, ge=1, le=50, alias="MAX_FAILED_ATTEMPTS"
    )
    lockout_seconds: int = Field(
        default=900, ge=30, le=86400, alias="LOCKOUT_SECONDS"
    )

    @model_validator(mode="after")
    def validate_delays(self) -> "Settings":
        if self.max_delay < self.min_delay:
            raise ValueError("MAX_DELAY must be greater than or equal to MIN_DELAY")
        return self

    @property
    def has_upstash(self) -> bool:
        return bool(
            self.upstash_redis_rest_url
            and self.upstash_redis_rest_url.strip()
            and self.upstash_redis_rest_token
            and self.upstash_redis_rest_token.strip()
        )

    @property
    def has_qstash(self) -> bool:
        return bool(self.qstash_token and self.qstash_token.strip())


@lru_cache
def get_settings() -> Settings:
    """Return cached settings instance."""
    return Settings()
