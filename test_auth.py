"""Run this to test auth and Graph API connectivity.
Usage: python test_auth.py
"""
import sys
sys.path.insert(0, ".")

from teams_cli.auth import get_token, TOKEN_PATH, _token_remaining, _decode_jwt_payload
from teams_cli.graph import GraphClient, GRAPH_BASE
import requests

print("Step 1: Checking stored token...", flush=True)
if TOKEN_PATH.exists():
    import json
    data = json.loads(TOKEN_PATH.read_text())
    tok = data.get("access_token", "")
    rem = _token_remaining(tok)
    print(f"  Token found, expires in {int(rem // 60)} min", flush=True)
    payload = _decode_jwt_payload(tok)
    if payload:
        print(f"  Token scopes: {payload.get('scp', 'not found')}", flush=True)
else:
    print("  No stored token found.", flush=True)
    print("  Run 'teams r' first to paste one.", flush=True)
    sys.exit(1)

print("\nStep 2: Testing Graph API connectivity...", flush=True)
try:
    r = requests.get(f"{GRAPH_BASE}/me", headers={"Authorization": f"Bearer {tok}"}, timeout=10)
    print(f"  Status: {r.status_code}", flush=True)
    if r.status_code == 200:
        print(f"  User: {r.json().get('displayName', 'unknown')}", flush=True)
    else:
        print(f"  Error: {r.text[:300]}", flush=True)
except Exception as e:
    print(f"  FAILED: {type(e).__name__}: {e}", flush=True)

print("\nStep 3: Test chat permissions...", flush=True)
try:
    r = requests.get(f"{GRAPH_BASE}/me/chats?$top=1", headers={"Authorization": f"Bearer {tok}"}, timeout=10)
    print(f"  Status: {r.status_code}", flush=True)
    if r.status_code == 200:
        data = r.json()
        print(f"  Chats found: {len(data.get('value', []))}", flush=True)
    else:
        print(f"  Error: {r.text[:300]}", flush=True)
except Exception as e:
    print(f"  FAILED: {type(e).__name__}: {e}", flush=True)

print("\nDone.", flush=True)
