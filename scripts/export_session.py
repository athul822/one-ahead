#!/usr/bin/env python3
"""Local-only interactive script to export an Instagram session for IG_SESSION_B64.

Run locally once; never deploy or run inside the API service.
"""

import base64
import getpass
import json
import os
import sys
from pathlib import Path

import httpx
from instagrapi import Client
from instagrapi.exceptions import ChallengeRequired, TwoFactorRequired


def _challenge_code_handler(username: str, choice) -> str:
    """Prompt interactively for Instagram checkpoint/challenge verification code."""
    channel = getattr(choice, "name", None) or str(choice)
    while True:
        code = input(
            f"Security challenge ({channel}) for {username}. Enter verification code: "
        ).strip()
        if code:
            return code


def _maybe_upload_session(b64_session: str) -> None:
    """Optionally push the freshly exported session to a deployed API's POST /session."""
    api_url = input(
        "\nOptional: Enter deployed API base URL to upload session now (or press Enter to skip): "
    ).strip().rstrip("/")
    if not api_url:
        return

    api_key = getpass.getpass("Enter API_KEY for that server (input hidden): ").strip()
    if not api_key:
        print("Skipped upload: empty API_KEY.", file=sys.stderr)
        return

    try:
        with httpx.Client(timeout=15.0) as http:
            resp = http.post(
                f"{api_url}/session",
                headers={"X-API-Key": api_key},
                json={"session_b64": b64_session},
            )
            resp.raise_for_status()
        print("Uploaded session to remote Upstash Redis successfully.")
    except Exception as exc:
        print(f"Remote upload failed ({type(exc).__name__}: {exc})", file=sys.stderr)


def main() -> int:
    print("=== Instagram Session Export (Local Only) ===")
    print("Credentials are prompted interactively and never saved to disk.\n")

    username = getpass.getpass("Instagram username (input hidden): ").strip()
    if not username:
        print("Error: username cannot be empty.", file=sys.stderr)
        return 1

    password = getpass.getpass("Instagram password (input hidden): ")
    if not password:
        print("Error: password cannot be empty.", file=sys.stderr)
        return 1

    client = Client()
    client.challenge_code_handler = _challenge_code_handler

    proxy = os.environ.get("IG_PROXY", "").strip()
    if proxy:
        client.set_proxy(proxy)
        print("Using IG_PROXY from environment.")

    try:
        try:
            client.login(username, password)
        except TwoFactorRequired:
            code = input("Enter 2FA verification code: ").strip()
            if not code:
                print("Error: 2FA verification code is required.", file=sys.stderr)
                return 1
            client.login(username, password, verification_code=code)
    except ChallengeRequired as exc:
        print(
            f"\nChallenge required ({exc}). Approve the login attempt in the Instagram app "
            "or complete verification, then re-run this script.",
            file=sys.stderr,
        )
        return 1
    except Exception as exc:
        print(f"\nLogin failed: {type(exc).__name__}: {exc}", file=sys.stderr)
        return 1

    output_path = Path("session.json")
    client.dump_settings(output_path)

    settings_dict = client.get_settings()
    raw_json = json.dumps(settings_dict, separators=(",", ":")).encode("utf-8")
    b64_session = base64.b64encode(raw_json).decode("ascii")

    print("\n" + "=" * 72)
    print("WARNING: SECRET CREDENTIALS — DO NOT COMMIT OR SHARE!")
    print("Both `session.json` and the `IG_SESSION_B64` string below grant full")
    print("authenticated access to your Instagram account. Treat them like a password.")
    print("=" * 72)
    print(f"\nSaved session settings to: {output_path.resolve()}")
    print("\nPaste this value into your IG_SESSION_B64 environment variable:\n")
    print(b64_session)
    print("\n" + "=" * 72)

    _maybe_upload_session(b64_session)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
