import random
from types import SimpleNamespace
from unittest.mock import MagicMock

import pytest
from instagrapi.exceptions import (
    ChallengeRequired,
    ClientError,
    LoginRequired,
    MediaNotFound,
)
from instagrapi.utils import InstagramIdCodec

from app.config import Settings
from app.instagram import (
    InvalidSessionError,
    InvalidThumbUrlError,
    archive_batch,
    build_client,
    decode_session_b64,
    encode_session_b64,
    extract_sessionid_from_cookie_input,
    list_posts,
    normalize_post_id,
    unarchive_batch,
    update_session_b64,
    update_session_from_cookie,
    validate_media_thumb_url,
)
from tests.conftest import make_b64_session, make_mock_client


def test_id_normalization_all_supported_formats():
    mock_ig = make_mock_client()
    expected_pk = str(InstagramIdCodec.decode("B1LbfVPlwIA"))

    assert normalize_post_id(mock_ig, "2110901750722920960") == "2110901750722920960"
    assert (
        normalize_post_id(mock_ig, "2110901750722920960_1903424587")
        == "2110901750722920960"
    )
    assert normalize_post_id(mock_ig, "B1LbfVPlwIA") == expected_pk
    assert (
        normalize_post_id(
            mock_ig, "https://www.instagram.com/p/B1LbfVPlwIA/?utm_source=ig_web"
        )
        == expected_pk
    )
    assert (
        normalize_post_id(mock_ig, "https://instagram.com/reel/B1LbfVPlwIA/")
        == expected_pk
    )
    assert mock_ig.media_pk_from_code.call_count == 1
    assert mock_ig.media_pk_from_url.call_count == 2


def test_happy_path_all_done_and_delay_bounds(test_settings: Settings):
    mock_ig = make_mock_client()
    recorded_delays: list[float] = []

    post_ids = [
        "2110901750722920960",
        "2110901750722920961_1903424587",
        "B1LbfVPlwIA",
        "https://www.instagram.com/reel/B-fKL9qpeab/",
    ]
    resp = unarchive_batch(
        post_ids,
        test_settings,
        client_factory=lambda _s, _cfg: mock_ig,
        sleep_fn=recorded_delays.append,
        rng=random.Random(42),
    )

    assert resp.aborted is False
    assert resp.abort_reason is None
    assert [r.id for r in resp.results] == post_ids
    assert all(r.status == "done" for r in resp.results)
    assert all(r.error is None for r in resp.results)

    assert len(recorded_delays) == len(post_ids) - 1
    assert all(
        test_settings.min_delay <= d <= test_settings.max_delay
        for d in recorded_delays
    )
    assert mock_ig.media_archive.call_count == len(post_ids)
    for call in mock_ig.media_archive.call_args_list:
        assert call.kwargs.get("revert") is True
    mock_ig.login.assert_not_called()


def test_archive_batch_uses_revert_false(test_settings: Settings):
    mock_ig = make_mock_client()
    resp = archive_batch(
        ["1001", "1002"],
        test_settings,
        client_factory=lambda _s, _cfg: mock_ig,
        sleep_fn=lambda _s: None,
    )
    assert resp.aborted is False
    assert [r.status for r in resp.results] == ["done", "done"]
    for call in mock_ig.media_archive.call_args_list:
        assert call.kwargs.get("revert") is False


def test_abort_on_challenge_required_post_3_of_5(test_settings: Settings):
    mock_ig = make_mock_client()
    call_count = 0

    def side_effect(media_id: str, revert: bool = False) -> bool:
        nonlocal call_count
        call_count += 1
        if call_count == 3:
            raise ChallengeRequired("checkpoint required")
        return True

    mock_ig.media_archive.side_effect = side_effect
    post_ids = ["1001", "1002", "1003", "1004", "1005"]

    resp = unarchive_batch(
        post_ids,
        test_settings,
        client_factory=lambda _s, _cfg: mock_ig,
        sleep_fn=lambda _s: None,
    )

    assert resp.aborted is True
    assert resp.abort_reason == "challenge_required"
    assert [r.status for r in resp.results] == [
        "done",
        "done",
        "skipped",
        "skipped",
        "skipped",
    ]
    assert mock_ig.media_archive.call_count == 3


def test_single_post_failure_and_already_visible_continue(test_settings: Settings):
    mock_ig = make_mock_client()

    def side_effect(media_id: str, revert: bool = False) -> bool:
        if media_id.startswith("1002"):
            raise MediaNotFound("Media not found")
        if media_id.startswith("1003"):
            raise ClientError("Media is already visible on profile")
        return True

    mock_ig.media_archive.side_effect = side_effect
    resp = unarchive_batch(
        ["1001", "1002", "1003", "1004"],
        test_settings,
        client_factory=lambda _s, _cfg: mock_ig,
        sleep_fn=lambda _s: None,
    )

    assert resp.aborted is False
    assert [r.status for r in resp.results] == ["done", "failed", "done", "done"]
    assert resp.results[1].error is not None


def test_invalid_or_login_required_session_aborts_without_login(test_settings: Settings):
    bad_settings = test_settings.model_copy(update={"ig_session_b64": "not-valid-b64!"})
    resp = unarchive_batch(
        ["1001", "1002"],
        bad_settings,
        sleep_fn=lambda _s: None,
    )
    assert resp.aborted is True
    assert resp.abort_reason == "session_invalid"
    assert [r.status for r in resp.results] == ["skipped", "skipped"]

    mock_ig = make_mock_client()
    mock_ig.media_archive.side_effect = LoginRequired("login_required")
    resp2 = unarchive_batch(
        ["1001", "1002"],
        test_settings,
        client_factory=lambda _s, _cfg: mock_ig,
        sleep_fn=lambda _s: None,
    )
    assert resp2.aborted is True
    assert resp2.abort_reason == "session_invalid"
    assert [r.status for r in resp2.results] == ["skipped", "skipped"]
    mock_ig.login.assert_not_called()


def test_upstash_redis_session_preferred_and_refreshed(test_settings: Settings):
    redis_session = make_b64_session(
        {"uuids": {"phone_id": "from-redis"}, "cookies": {"ds_user_id": "1903424587"}}
    )
    mock_store = MagicMock()
    mock_store.get_session_b64.return_value = redis_session

    seen_session_dicts: list[dict] = []
    mock_ig = make_mock_client()
    refreshed_payload = {
        "uuids": {"phone_id": "updated-after-run"},
        "cookies": {"ds_user_id": "1903424587"},
    }
    mock_ig.get_settings.return_value = refreshed_payload

    def factory(session_data: dict, _cfg: Settings):
        seen_session_dicts.append(session_data)
        return mock_ig

    redis_settings = test_settings.model_copy(
        update={
            "upstash_redis_rest_url": "https://example.upstash.io",
            "upstash_redis_rest_token": "upstash-token",
        }
    )

    resp = unarchive_batch(
        ["1001"],
        redis_settings,
        client_factory=factory,
        store_factory=lambda _cfg: mock_store,
        sleep_fn=lambda _s: None,
    )

    assert resp.aborted is False
    assert seen_session_dicts[0]["uuids"]["phone_id"] == "from-redis"
    mock_store.set_session_b64.assert_called_once()
    saved_b64 = mock_store.set_session_b64.call_args.args[0]
    assert decode_session_b64(saved_b64) == refreshed_payload


def test_list_posts_extracts_carousel_thumbnail_and_handles_abort(test_settings: Settings):
    mock_ig = make_mock_client()
    carousel = SimpleNamespace(
        pk="555",
        id="555_1903424587",
        code="Carousel123",
        media_type=8,
        product_type="carousel_container",
        thumbnail_url=None,
        resources=[SimpleNamespace(thumbnail_url="https://scontent.cdninstagram.com/r1.jpg")],
        caption_text="Carousel post",
        taken_at="2025-05-01T10:00:00Z",
        like_count=3,
        comment_count=1,
    )
    mock_ig.archive_medias_paginated_v1.return_value = ([carousel], "next_99")
    res = list_posts(
        "archived",
        test_settings,
        client_factory=lambda _s, _cfg: mock_ig,
    )
    assert res.aborted is False
    assert res.next_cursor == "next_99"
    assert res.items[0].thumbnail_url == "https://scontent.cdninstagram.com/r1.jpg"

    mock_ig.archive_medias_paginated_v1.side_effect = ChallengeRequired("challenge")
    aborted = list_posts(
        "archived",
        test_settings,
        client_factory=lambda _s, _cfg: mock_ig,
    )
    assert aborted.aborted is True
    assert aborted.abort_reason == "challenge_required"


def test_update_session_b64_and_thumb_url_allowlist(test_settings: Settings):
    mock_store = MagicMock()
    new_b64 = make_b64_session({"cookies": {"ds_user_id": "42"}})
    update_session_b64(new_b64, test_settings, store_factory=lambda _cfg: mock_store)
    mock_store.set_session_b64.assert_called_once()

    assert (
        validate_media_thumb_url("https://scontent-bom2-1.cdninstagram.com/v/img.jpg")
        == "https://scontent-bom2-1.cdninstagram.com/v/img.jpg"
    )
    with pytest.raises(InvalidThumbUrlError):
        validate_media_thumb_url("https://evil.example.com/img.jpg")
    with pytest.raises(InvalidThumbUrlError):
        validate_media_thumb_url("http://scontent.cdninstagram.com/img.jpg")


def test_build_client_applies_proxy(monkeypatch, test_settings: Settings):
    created: list[MagicMock] = []

    class FakeClient:
        def __init__(self):
            self.set_proxy = MagicMock()
            self.set_settings = MagicMock()
            created.append(self)

    monkeypatch.setattr("app.instagram.Client", FakeClient)
    proxied = test_settings.model_copy(
        update={"ig_proxy": "http://user:pass@127.0.0.1:8888"}
    )
    session_dict = decode_session_b64(encode_session_b64({"cookies": {"ds_user_id": "1"}}))
    build_client(session_dict, proxied)

    created[0].set_proxy.assert_called_once_with("http://user:pass@127.0.0.1:8888")
    created[0].set_settings.assert_called_once_with(session_dict)


def test_extract_sessionid_from_cookie_input_variants():
    sample = "1903424587%3Aabcdef1234567890%3A28%3AAYdemoTokenValue=="
    assert extract_sessionid_from_cookie_input(sample) == sample
    assert extract_sessionid_from_cookie_input(f'"{sample}"') == sample
    assert (
        extract_sessionid_from_cookie_input(
            f"Cookie: csrftoken=xyz; sessionid={sample}; ds_user_id=1903424587"
        )
        == sample
    )
    assert extract_sessionid_from_cookie_input(f"sessionid={sample}") == sample
    assert (
        extract_sessionid_from_cookie_input(
            f'[{{"name":"csrftoken","value":"xyz"}},{{"name":"sessionid","value":"{sample}"}}]'
        )
        == sample
    )
    assert (
        extract_sessionid_from_cookie_input(f'{{"cookies":{{"sessionid":"{sample}"}}}}')
        == sample
    )

    for bad in [
        "",
        "   ",
        "12345:short",
        "not_numeric_prefix_long_enough_string_12345",
        "csrftoken=xyz; ds_user_id=1903424587",
        '[{"name":"csrftoken","value":"xyz"}]',
        "{bad json",
    ]:
        with pytest.raises(InvalidSessionError):
            extract_sessionid_from_cookie_input(bad)


def test_update_session_from_cookie_preserves_device_and_saves(test_settings: Settings):
    sample = "1903424587%3Aabcdef1234567890%3A28%3AAYdemoTokenValue"
    mock_store = MagicMock()
    mock_store.get_session_b64.return_value = make_b64_session(
        {
            "uuids": {"phone_id": "keep-phone"},
            "device_settings": {"model": "Pixel"},
            "authorization_data": {"sessionid": "stale-token"},
            "cookies": {"sessionid": "stale-cookie"},
        }
    )

    seen_templates: list[dict] = []
    mock_ig = make_mock_client()
    mock_ig.username = "demo_user"
    new_settings = {
        "uuids": {"phone_id": "keep-phone"},
        "cookies": {"ds_user_id": "1903424587", "sessionid": sample},
    }
    mock_ig.get_settings.return_value = new_settings

    def factory(template: dict, _cfg: Settings):
        seen_templates.append(template)
        return mock_ig

    redis_settings = test_settings.model_copy(
        update={
            "upstash_redis_rest_url": "https://example.upstash.io",
            "upstash_redis_rest_token": "upstash-token",
        }
    )

    username = update_session_from_cookie(
        f"sessionid={sample}",
        redis_settings,
        store_factory=lambda _cfg: mock_store,
        client_factory=factory,
    )

    assert username == "demo_user"
    assert seen_templates[0] == {
        "uuids": {"phone_id": "keep-phone"},
        "device_settings": {"model": "Pixel"},
    }
    mock_ig.login_by_sessionid.assert_called_once_with(sample)
    mock_store.set_session_b64.assert_called_once()
    saved_b64 = mock_store.set_session_b64.call_args.args[0]
    assert decode_session_b64(saved_b64) == new_settings


def test_update_session_from_cookie_rejected_does_not_overwrite(test_settings: Settings):
    sample = "1903424587%3Aabcdef1234567890%3A28%3AAYdemoTokenValue"
    mock_store = MagicMock()
    mock_store.get_session_b64.return_value = None
    mock_ig = make_mock_client()
    mock_ig.login_by_sessionid.side_effect = LoginRequired("login_required")

    with pytest.raises(InvalidSessionError):
        update_session_from_cookie(
            sample,
            test_settings,
            store_factory=lambda _cfg: mock_store,
            client_factory=lambda _t, _cfg: mock_ig,
        )
    mock_store.set_session_b64.assert_not_called()
