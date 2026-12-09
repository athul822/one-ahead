import threading
from unittest.mock import MagicMock

from fastapi.testclient import TestClient

from app.config import Settings, get_settings
from app.main import app
from tests.conftest import make_b64_session, make_mock_client


def _client_with_settings(settings: Settings) -> TestClient:
    app.dependency_overrides[get_settings] = lambda: settings
    return TestClient(app)


def test_health_requires_no_auth():
    client = TestClient(app)
    resp = client.get("/health")
    assert resp.status_code == 200
    assert resp.json() == {"ok": True}


def test_auth_missing_and_wrong_key(test_settings: Settings):
    client = _client_with_settings(test_settings)
    try:
        r_missing = client.post("/unarchive", json={"post_ids": ["123456789"]})
        assert r_missing.status_code == 401

        r_wrong = client.post(
            "/unarchive",
            headers={"X-API-Key": "wrong-key"},
            json={"post_ids": ["123456789"]},
        )
        assert r_wrong.status_code == 401
    finally:
        app.dependency_overrides.clear()


def test_auth_fails_closed_when_api_key_unset():
    settings = Settings(API_KEY="", IG_SESSION_B64=make_b64_session())
    client = _client_with_settings(settings)
    try:
        resp = client.post(
            "/unarchive",
            headers={"X-API-Key": ""},
            json={"post_ids": ["123456789"]},
        )
        assert resp.status_code == 401
    finally:
        app.dependency_overrides.clear()


def test_validation_empty_duplicates_and_max_batch(test_settings: Settings):
    custom = test_settings.model_copy(update={"max_batch": 3})
    client = _client_with_settings(custom)
    headers = {"X-API-Key": custom.api_key}
    try:
        r_empty = client.post("/unarchive", headers=headers, json={"post_ids": []})
        assert r_empty.status_code == 422

        r_blank = client.post("/unarchive", headers=headers, json={"post_ids": ["   "]})
        assert r_blank.status_code == 422

        r_dup = client.post(
            "/unarchive", headers=headers, json={"post_ids": ["111", " 111 "]}
        )
        assert r_dup.status_code == 422

        r_too_many = client.post(
            "/unarchive",
            headers=headers,
            json={"post_ids": ["111", "222", "333", "444"]},
        )
        assert r_too_many.status_code == 422
    finally:
        app.dependency_overrides.clear()


def test_malformed_ids_are_marked_invalid_without_failing_batch(
    monkeypatch, test_settings: Settings
):
    mock_ig = make_mock_client()
    monkeypatch.setattr("app.instagram.build_client", lambda s, cfg: mock_ig)
    monkeypatch.setattr("app.instagram.time.sleep", lambda _s: None)

    client = _client_with_settings(test_settings)
    try:
        resp = client.post(
            "/unarchive",
            headers={"X-API-Key": test_settings.api_key},
            json={
                "post_ids": [
                    "not valid!",
                    "https://example.com/p/B1LbfVPlwIA/",
                    "https://www.instagram.com/someuser/",
                    "2110901750722920960",
                ]
            },
        )
        assert resp.status_code == 200
        body = resp.json()
        assert body["aborted"] is False
        assert body["abort_reason"] is None
        assert [r["status"] for r in body["results"]] == [
            "invalid_id",
            "invalid_id",
            "invalid_id",
            "done",
        ]
        mock_ig.media_archive.assert_called_once_with(
            "2110901750722920960_1903424587", revert=True
        )
    finally:
        app.dependency_overrides.clear()


def test_concurrent_request_returns_409(monkeypatch, test_settings: Settings):
    entered = threading.Event()
    release = threading.Event()

    def slow_media_archive(media_id: str, revert: bool = False) -> bool:
        entered.set()
        release.wait(timeout=5.0)
        return True

    mock_ig = make_mock_client()
    mock_ig.media_archive.side_effect = slow_media_archive
    monkeypatch.setattr("app.instagram.build_client", lambda s, cfg: mock_ig)
    monkeypatch.setattr("app.instagram.time.sleep", lambda _s: None)

    client = _client_with_settings(test_settings)
    headers = {"X-API-Key": test_settings.api_key}
    first_result: dict = {}

    def run_first():
        r = client.post("/unarchive", headers=headers, json={"post_ids": ["123456789"]})
        first_result["status"] = r.status_code

    t = threading.Thread(target=run_first, daemon=True)
    try:
        t.start()
        assert entered.wait(timeout=3.0)

        second = client.post(
            "/unarchive", headers=headers, json={"post_ids": ["987654321"]}
        )
        assert second.status_code == 409
    finally:
        release.set()
        t.join(timeout=3.0)
        app.dependency_overrides.clear()

    assert first_result.get("status") == 200

