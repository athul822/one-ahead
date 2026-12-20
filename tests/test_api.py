import threading
from datetime import datetime, timezone
from types import SimpleNamespace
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


def test_home_serves_web_ui_without_leaking_secrets(test_settings: Settings):
    client = _client_with_settings(test_settings)
    try:
        resp = client.get("/")
        assert resp.status_code == 200
        assert "text/html" in resp.headers.get("content-type", "")
        assert "IG Archive Manager" in resp.text
        assert test_settings.api_key not in resp.text
        assert test_settings.ig_session_b64 not in resp.text
    finally:
        app.dependency_overrides.clear()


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

        r_posts = client.get("/posts")
        assert r_posts.status_code == 401

        r_archive = client.post("/archive", json={"post_ids": ["123456789"]})
        assert r_archive.status_code == 401

        r_session = client.post("/session", json={"session_b64": "abc"})
        assert r_session.status_code == 401
    finally:
        app.dependency_overrides.clear()


def test_auth_fails_closed_when_api_key_unset():
    settings = Settings(_env_file=None, API_KEY="", IG_SESSION_B64=make_b64_session())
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


def test_archive_endpoint_calls_revert_false(monkeypatch, test_settings: Settings):
    mock_ig = make_mock_client()
    monkeypatch.setattr("app.instagram.build_client", lambda s, cfg: mock_ig)
    monkeypatch.setattr("app.instagram.time.sleep", lambda _s: None)

    client = _client_with_settings(test_settings)
    try:
        resp = client.post(
            "/archive",
            headers={"X-API-Key": test_settings.api_key},
            json={"post_ids": ["2110901750722920960"]},
        )
        assert resp.status_code == 200
        assert resp.json()["results"] == [
            {"id": "2110901750722920960", "status": "done", "error": None}
        ]
        mock_ig.media_archive.assert_called_once_with(
            "2110901750722920960_1903424587", revert=False
        )
    finally:
        app.dependency_overrides.clear()


def test_get_posts_lists_archived_and_active(monkeypatch, test_settings: Settings):
    mock_ig = make_mock_client()
    fake_media = SimpleNamespace(
        pk="3043958654278549590",
        id="3043958654278549590_1903424587",
        code="Co-UES7P8BW",
        media_type=1,
        product_type="feed",
        thumbnail_url="https://scontent.cdninstagram.com/v/t51.jpg",
        caption_text="Hello world",
        taken_at=datetime(2025, 1, 2, 12, 0, tzinfo=timezone.utc),
        like_count=12,
        comment_count=2,
    )
    mock_ig.archive_medias_paginated_v1.return_value = ([fake_media], "cursor_1")
    mock_ig.user_medias_paginated_v1.return_value = ([fake_media], "")
    monkeypatch.setattr("app.instagram.build_client", lambda s, cfg: mock_ig)

    client = _client_with_settings(test_settings)
    headers = {"X-API-Key": test_settings.api_key}
    try:
        r_arch = client.get("/posts?tab=archived&limit=12", headers=headers)
        assert r_arch.status_code == 200
        data_arch = r_arch.json()
        assert data_arch["next_cursor"] == "cursor_1"
        assert data_arch["items"][0]["archived"] is True
        assert data_arch["items"][0]["pk"] == "3043958654278549590"

        r_act = client.get("/posts?tab=active&limit=12", headers=headers)
        assert r_act.status_code == 200
        data_act = r_act.json()
        assert data_act["items"][0]["archived"] is False
    finally:
        app.dependency_overrides.clear()


def test_session_update_endpoint_and_ssrf_thumb_guard(
    monkeypatch, test_settings: Settings
):
    client = _client_with_settings(test_settings)
    headers = {"X-API-Key": test_settings.api_key}
    try:
        # Without Upstash configured, /session fails cleanly with 400.
        r_no_upstash = client.post(
            "/session",
            headers=headers,
            json={"session_b64": make_b64_session()},
        )
        assert r_no_upstash.status_code == 400

        r_cookie_no_upstash = client.post(
            "/session",
            headers=headers,
            json={"session_cookie": "1903424587%3Aabcdef1234567890%3A28%3AAYdemoTokenValue"},
        )
        assert r_cookie_no_upstash.status_code == 400

        # Empty or ambiguous /session payloads fail validation with 422.
        assert client.post("/session", headers=headers, json={}).status_code == 422
        assert (
            client.post(
                "/session",
                headers=headers,
                json={"session_b64": "abc", "session_cookie": "def"},
            ).status_code
            == 422
        )

        # Valid session_cookie calls update_session_from_cookie and returns username.
        monkeypatch.setattr(
            "app.main.update_session_from_cookie",
            lambda cookie, cfg: "my_personal_account",
        )
        r_cookie_ok = client.post(
            "/session",
            headers=headers,
            json={"session_cookie": "1903424587%3Aabcdef1234567890%3A28%3AAYdemoTokenValue"},
        )
        assert r_cookie_ok.status_code == 200
        assert r_cookie_ok.json() == {
            "ok": True,
            "storage": "upstash_redis",
            "username": "my_personal_account",
        }

        # SSRF protection on /media-thumb rejects non-Instagram hosts and HTTP.
        r_ssrf = client.get(
            "/media-thumb?url=http://169.254.169.254/latest/meta-data/",
            headers=headers,
        )
        assert r_ssrf.status_code == 400

        monkeypatch.setattr(
            "app.main.fetch_media_thumb",
            lambda url: (b"\xff\xd8\xff", "image/jpeg"),
        )
        r_ok = client.get(
            "/media-thumb?url=https://scontent.cdninstagram.com/pic.jpg",
            headers=headers,
        )
        assert r_ok.status_code == 200
        assert r_ok.headers["content-type"] == "image/jpeg"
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


def test_login_verify_notifies_and_bruteforce_locks_out(monkeypatch, test_settings: Settings):
    events: list[str] = []

    def fake_notify(settings, event, client_ip, user_agent, detail=""):
        events.append(event)
        return True

    monkeypatch.setattr("app.auth.send_login_notification", fake_notify)
    monkeypatch.setattr("app.main.send_login_notification", fake_notify)

    strict = test_settings.model_copy(
        update={"api_key": "4321", "max_failed_attempts": 3, "lockout_seconds": 60}
    )
    client = _client_with_settings(strict)
    try:
        r1 = client.post("/auth/verify", headers={"X-API-Key": "0000"})
        assert r1.status_code == 401
        r2 = client.post("/auth/verify", headers={"X-API-Key": "1111"})
        assert r2.status_code == 401
        r3 = client.post("/auth/verify", headers={"X-API-Key": "2222"})
        assert r3.status_code == 429

        # Even the right code is blocked while locked out.
        r_blocked = client.post("/auth/verify", headers={"X-API-Key": "4321"})
        assert r_blocked.status_code == 429

        # Reset rate limiter and verify valid login notifies.
        from app.auth import reset_rate_limiter

        reset_rate_limiter()
        r_ok = client.post("/auth/verify", headers={"X-API-Key": "4321"})
        assert r_ok.status_code == 200
        assert r_ok.json() == {"ok": True, "notified": True}

        assert events == ["login_failed", "login_locked", "login_success"]
    finally:
        app.dependency_overrides.clear()


def test_folder_routes_require_auth_and_manage_posts(test_settings: Settings):
    client = _client_with_settings(test_settings)
    headers = {"X-API-Key": test_settings.api_key}
    try:
        assert client.get("/folders").status_code == 401
        assert client.post("/folders", json={"name": "Work"}).status_code == 401

        r_create = client.post("/folders", headers=headers, json={"name": "Work"})
        assert r_create.status_code == 201
        fid = r_create.json()["folders"][0]["id"]

        r_dup = client.post("/folders", headers=headers, json={"name": "work"})
        assert r_dup.status_code == 409

        r_rename = client.patch(
            f"/folders/{fid}", headers=headers, json={"name": "Portfolio"}
        )
        assert r_rename.status_code == 200
        assert r_rename.json()["folders"][0]["name"] == "Portfolio"

        r_move = client.post(
            "/folders/move",
            headers=headers,
            json={"folder_id": fid, "post_ids": ["555"], "posts_meta": []},
        )
        assert r_move.status_code == 200
        assert r_move.json()["assignments"] == {"555": fid}

        r_del = client.delete(f"/folders/{fid}", headers=headers)
        assert r_del.status_code == 200
        assert r_del.json()["folders"] == []
    finally:
        app.dependency_overrides.clear()


def test_word_unarchive_and_alphabet_routes(monkeypatch, test_settings: Settings):
    mock_ig = make_mock_client()
    monkeypatch.setattr("app.instagram.build_client", lambda s, cfg: mock_ig)
    monkeypatch.setattr("app.instagram.time.sleep", lambda _s: None)

    client = _client_with_settings(test_settings)
    headers = {"X-API-Key": test_settings.api_key}
    try:
        assert (
            client.put("/settings/alphabet", json={"alphabet_folder_ids": []}).status_code
            == 401
        )

        f1 = client.post("/folders", headers=headers, json={"name": "Alpha 1"}).json()[
            "folders"
        ][0]["id"]
        f2 = client.post("/folders", headers=headers, json={"name": "Alpha 2"}).json()[
            "folders"
        ][1]["id"]

        client.post(
            "/folders/move",
            headers=headers,
            json={"folder_id": f1, "post_ids": ["1001", "1002"], "posts_meta": []},
        )
        client.post(
            "/folders/move",
            headers=headers,
            json={"folder_id": f2, "post_ids": ["2001"], "posts_meta": []},
        )

        r_order = client.patch(
            f"/folders/{f1}/order",
            headers=headers,
            json={"post_ids": ["1002", "1001"]},
        )
        assert r_order.status_code == 200
        assert r_order.json()["folder_orders"][f1] == ["1002", "1001"]

        r_cfg = client.put(
            "/settings/alphabet",
            headers=headers,
            json={"alphabet_folder_ids": [f1, f2]},
        )
        assert r_cfg.status_code == 200
        assert r_cfg.json()["alphabet_folder_ids"] == [f1, f2]

        # "b a" -> normalized "BA": pos 0 ('B' -> idx 1 in f1 = 1001), pos 1 ('A' -> idx 0 in f2 = 2001)
        r_word = client.post(
            "/unarchive/word",
            headers=headers,
            json={"word": "b a"},
        )
        assert r_word.status_code == 202
        body = r_word.json()
        assert body["ok"] is True
        assert body["accepted"] is True
        assert body["normalized_word"] == "BA"
        assert body["queued_count"] == 2
        assert mock_ig.media_archive.call_count == 2
        called_ids = [c.args[0] for c in mock_ig.media_archive.call_args_list]
        assert called_ids == ["1001_42", "2001_42"]
    finally:
        app.dependency_overrides.clear()


def test_word_unarchive_with_qstash_and_step_route(monkeypatch, test_settings: Settings):
    mock_ig = make_mock_client()
    monkeypatch.setattr("app.instagram.build_client", lambda s, cfg: mock_ig)
    monkeypatch.setattr("app.instagram.time.sleep", lambda _s: None)

    published: list[dict] = []

    class FakeHttpResponse:
        def raise_for_status(self):
            return None

    class FakeHttpClient:
        def __init__(self, *args, **kwargs):
            pass

        def __enter__(self):
            return self

        def __exit__(self, *args):
            return False

        def post(self, url, headers=None, json=None):
            published.append({"url": url, "headers": headers or {}, "json": json})
            return FakeHttpResponse()

    monkeypatch.setattr("app.main.httpx.Client", FakeHttpClient)

    qstash_settings = test_settings.model_copy(
        update={
            "qstash_token": "qstash-secret",
            "qstash_url": "https://qstash.upstash.io",
            "public_base_url": "https://my-app.vercel.app",
        }
    )
    client = _client_with_settings(qstash_settings)
    headers = {"X-API-Key": qstash_settings.api_key}
    try:
        assert (
            client.post("/unarchive/step", json={"post_id": "1001"}).status_code == 401
        )

        f1 = client.post("/folders", headers=headers, json={"name": "S1"}).json()[
            "folders"
        ][0]["id"]
        f2 = client.post("/folders", headers=headers, json={"name": "S2"}).json()[
            "folders"
        ][1]["id"]
        client.post(
            "/folders/move",
            headers=headers,
            json={"folder_id": f1, "post_ids": ["1001"], "posts_meta": []},
        )
        client.post(
            "/folders/move",
            headers=headers,
            json={"folder_id": f2, "post_ids": ["2001"], "posts_meta": []},
        )
        client.put(
            "/settings/alphabet",
            headers=headers,
            json={"alphabet_folder_ids": [f1, f2]},
        )

        r_word = client.post("/unarchive/word", json={"word": "aa"})
        assert r_word.status_code == 202
        assert r_word.json()["queued_count"] == 2
        assert len(published) == 2
        assert published[0]["url"] == (
            "https://qstash.upstash.io/v2/publish/https://my-app.vercel.app/unarchive/step"
        )
        assert published[0]["json"] == {"post_id": "1001"}
        assert "Upstash-Delay" not in published[0]["headers"]
        assert published[0]["headers"]["Upstash-Forward-X-API-Key"] == qstash_settings.api_key
        assert published[1]["json"] == {"post_id": "2001"}
        assert published[1]["headers"]["Upstash-Delay"].endswith("s")
        # Not executed directly during /unarchive/word when QStash is active
        assert mock_ig.media_archive.call_count == 0

        # Now simulate QStash calling /unarchive/step
        r_step = client.post(
            "/unarchive/step",
            headers=headers,
            json={"post_id": "1001"},
        )
        assert r_step.status_code == 200
        assert r_step.json()["results"][0]["status"] == "done"
        assert mock_ig.media_archive.call_count == 1
    finally:
        app.dependency_overrides.clear()
