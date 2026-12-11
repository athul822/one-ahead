import base64
import json
from unittest.mock import MagicMock

import pytest
from instagrapi.utils import InstagramIdCodec

from app.auth import reset_rate_limiter
from app.config import Settings, get_settings
from app.folders import reset_memory_folders


def make_b64_session(payload: dict | None = None) -> str:
    data = payload or {
        "uuids": {"phone_id": "test-phone"},
        "cookies": {"ds_user_id": "1903424587", "sessionid": "fake-session"},
        "authorization_data": {"ds_user_id": "1903424587"},
    }
    raw = json.dumps(data, separators=(",", ":")).encode("utf-8")
    return base64.b64encode(raw).decode("ascii")


def make_mock_client(user_id: int | None = 1903424587) -> MagicMock:
    """Create a mocked instagrapi Client with working deterministic ID helpers."""
    client = MagicMock()
    client.user_id = user_id
    client.media_pk_from_code.side_effect = lambda code: str(
        InstagramIdCodec.decode(code[:11])
    )

    def _from_url(url: str) -> str:
        parts = [p for p in url.split("/") if p]
        code = parts[-1]
        return str(InstagramIdCodec.decode(code[:11]))

    client.media_pk_from_url.side_effect = _from_url
    client.media_archive.return_value = True
    client.get_settings.return_value = {
        "uuids": {"phone_id": "refreshed"},
        "cookies": {"ds_user_id": str(user_id or "1903424587")},
    }
    return client


@pytest.fixture(autouse=True)
def clear_settings_cache():
    get_settings.cache_clear()
    reset_rate_limiter()
    reset_memory_folders()
    yield
    get_settings.cache_clear()
    reset_rate_limiter()
    reset_memory_folders()


@pytest.fixture
def test_settings() -> Settings:
    return Settings(
        _env_file=None,
        API_KEY="test-secret-key",
        IG_SESSION_B64=make_b64_session(),
        IG_USERNAME="my_personal_account",
        MAX_BATCH=10,
        MIN_DELAY=2.0,
        MAX_DELAY=6.0,
    )

