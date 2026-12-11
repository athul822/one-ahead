import logging
from datetime import datetime, timezone
from urllib.parse import urlparse

import httpx

from app.config import Settings

logger = logging.getLogger(__name__)


def _format_notification(
    event: str,
    client_ip: str,
    user_agent: str,
    detail: str,
) -> tuple[str, str, str]:
    """Build (title, priority, body) for a login/security notification."""
    ts = datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M:%S UTC")
    short_ua = (user_agent or "unknown")[:120]
    if event == "login_success":
        title = "IG Archive Manager: Login"
        priority = "default"
        headline = "Successful login to IG Archive Manager."
    elif event == "login_locked":
        title = "IG Archive Manager: LOCKOUT ALERT"
        priority = "high"
        headline = "Too many wrong passcode attempts; access temporarily locked."
    else:
        title = "IG Archive Manager: Failed Login"
        priority = "high"
        headline = "Failed passcode attempt on IG Archive Manager."

    lines = [headline, f"Time: {ts}", f"IP: {client_ip}", f"Device: {short_ua}"]
    if detail:
        lines.append(f"Info: {detail}")
    return title, priority, "\n".join(lines)


def send_login_notification(
    settings: Settings,
    event: str,
    client_ip: str,
    user_agent: str,
    detail: str = "",
) -> bool:
    """Send a best-effort login notification to NOTIFY_WEBHOOK_URL (ntfy/Discord/Slack/JSON)."""
    url = (settings.notify_webhook_url or "").strip()
    if not url:
        return False
    if "://" not in url:
        url = f"https://{url}"

    parsed = urlparse(url)
    if parsed.scheme not in ("http", "https") or not parsed.netloc:
        logger.warning("Ignoring invalid NOTIFY_WEBHOOK_URL")
        return False

    title, priority, body = _format_notification(event, client_ip, user_agent, detail)
    host = (parsed.hostname or "").lower()

    try:
        with httpx.Client(timeout=5.0) as http:
            if host == "ntfy.sh" or host.startswith("ntfy.") or ".ntfy." in host:
                resp = http.post(
                    url,
                    content=body.encode("utf-8"),
                    headers={
                        "Title": title,
                        "Priority": priority,
                        "Content-Type": "text/plain; charset=utf-8",
                    },
                )
            elif host in ("discord.com", "discordapp.com") or host.endswith(
                (".discord.com", ".discordapp.com")
            ):
                resp = http.post(url, json={"content": f"**{title}**\n{body}"})
            elif host == "hooks.slack.com" or host.endswith(".slack.com"):
                resp = http.post(url, json={"text": f"*{title}*\n{body}"})
            else:
                resp = http.post(
                    url,
                    json={
                        "event": event,
                        "title": title,
                        "message": body,
                        "ip": client_ip,
                        "user_agent": (user_agent or "")[:120],
                        "timestamp": datetime.now(timezone.utc).isoformat(),
                    },
                )
            resp.raise_for_status()
        return True
    except Exception as exc:
        logger.warning("Failed to send login notification (%s)", type(exc).__name__)
        return False

