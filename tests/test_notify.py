from types import SimpleNamespace
from unittest.mock import MagicMock

from app.config import Settings
from app.notify import send_login_notification


def test_notify_skips_when_unset_or_invalid():
    s = Settings(_env_file=None, API_KEY="1234", NOTIFY_WEBHOOK_URL="")
    assert send_login_notification(s, "login_success", "1.2.3.4", "Chrome") is False

    bad = Settings(_env_file=None, API_KEY="1234", NOTIFY_WEBHOOK_URL="ftp://invalid")
    assert send_login_notification(bad, "login_success", "1.2.3.4", "Chrome") is False


def test_notify_formats_ntfy_discord_slack_and_generic(monkeypatch):
    calls: list[dict] = []

    class FakeHttp:
        def __init__(self, timeout=5.0):
            pass

        def __enter__(self):
            return self

        def __exit__(self, *args):
            return False

        def post(self, url, **kwargs):
            calls.append({"url": url, **kwargs})
            return SimpleNamespace(raise_for_status=lambda: None)

    monkeypatch.setattr("app.notify.httpx.Client", FakeHttp)

    ntfy = Settings(API_KEY="1234", NOTIFY_WEBHOOK_URL="https://ntfy.sh/my-secret-topic")
    assert send_login_notification(ntfy, "login_success", "1.2.3.4", "Safari") is True
    assert "content" in calls[-1]
    assert calls[-1]["headers"]["Title"] == "IG Archive Manager: Login"

    ntfy_no_scheme = Settings(API_KEY="1234", NOTIFY_WEBHOOK_URL="ntfy.sh/my-secret-topic")
    assert send_login_notification(ntfy_no_scheme, "login_success", "1.2.3.4", "Safari") is True
    assert calls[-1]["url"] == "https://ntfy.sh/my-secret-topic"

    discord = Settings(
        API_KEY="1234",
        NOTIFY_WEBHOOK_URL="https://discord.com/api/webhooks/123/abc",
    )
    assert send_login_notification(discord, "login_failed", "1.2.3.4", "curl") is True
    assert "content" in calls[-1]["json"]
    assert "Failed Login" in calls[-1]["json"]["content"]

    slack = Settings(
        API_KEY="1234",
        NOTIFY_WEBHOOK_URL="https://hooks.slack.com/services/T0/B0/XX",
    )
    assert send_login_notification(slack, "login_locked", "1.2.3.4", "bot") is True
    assert "LOCKOUT ALERT" in calls[-1]["json"]["text"]

    generic = Settings(
        API_KEY="1234",
        NOTIFY_WEBHOOK_URL="https://example.com/webhook",
    )
    assert send_login_notification(generic, "login_success", "1.2.3.4", "Edge") is True
    assert calls[-1]["json"]["event"] == "login_success"
    assert calls[-1]["json"]["ip"] == "1.2.3.4"

