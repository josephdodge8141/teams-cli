from __future__ import annotations

import base64
import json
import pathlib
import subprocess
import sys
import termios
import time
import tty

import platformdirs

TOKEN_PATH = pathlib.Path(
    platformdirs.user_config_dir("teams-cli", ensure_exists=True)
) / "token.json"


def _read_key() -> str:
    fd = sys.stdin.fileno()
    old = termios.tcgetattr(fd)
    try:
        tty.setraw(fd)
        return sys.stdin.read(1)
    finally:
        termios.tcsetattr(fd, termios.TCSADRAIN, old)


def _clipboard() -> str:
    if sys.platform == "darwin":
        return subprocess.check_output(["pbpaste"], text=True)
    elif sys.platform == "linux":
        return subprocess.check_output(["xclip", "-o", "-selection", "clipboard"], text=True)
    else:
        raise RuntimeError("Clipboard not supported on this OS.")


def _decode_jwt_payload(token: str) -> dict | None:
    try:
        payload_b64 = token.split(".")[1]
        padded = payload_b64 + "=" * (4 - len(payload_b64) % 4)
        return json.loads(base64.urlsafe_b64decode(padded))
    except (IndexError, ValueError, json.JSONDecodeError):
        return None


def _token_expiry(token: str) -> int:
    payload = _decode_jwt_payload(token)
    if payload and "exp" in payload:
        return payload["exp"]
    return 0


def _token_remaining(token: str) -> float:
    return _token_expiry(token) - time.time()


def get_token() -> str:
    token_path = TOKEN_PATH
    token = None
    remaining = 0

    if token_path.exists():
        try:
            data = json.loads(token_path.read_text())
            token = data.get("access_token", "")
            remaining = _token_remaining(token)
        except (json.JSONDecodeError, KeyError):
            token = None

    if token and remaining > 60:
        return token

    if token and remaining > 0:
        print(f"\n  Token expires in {int(remaining // 60)} min", flush=True)

    print(
        "\n  1. Open https://developer.microsoft.com/en-us/graph/graph-explorer",
        flush=True,
    )
    print("  2. Sign in and copy the token from the Access Token tab", flush=True)
    print("  3. Press p to authenticate, or q to quit", flush=True)

    key = _read_key()

    if key.lower() != "p":
        print(flush=True)
        print("  Aborted.", flush=True)
        sys.exit(0)

    print("\n  Reading token from clipboard...", flush=True)

    try:
        raw = _clipboard().strip()
    except Exception as e:
        raise RuntimeError(f"Failed to read clipboard: {e}")

    if not raw:
        raise RuntimeError(
            "Clipboard is empty. Copy the token from Graph Explorer first."
        )

    remaining = _token_remaining(raw)
    if remaining < 0:
        raise RuntimeError(
            "Token is already expired. Get a fresh one from Graph Explorer."
        )

    token_path.parent.mkdir(parents=True, exist_ok=True)
    token_path.write_text(
        json.dumps({"access_token": raw, "expires_at": _token_expiry(raw)})
    )

    print(f"  Token cached - good for ~{int(remaining // 60)} min.\n", flush=True)
    return raw
