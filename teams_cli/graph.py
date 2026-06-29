from __future__ import annotations

import concurrent.futures
import json
import re
from datetime import datetime, timezone
from typing import Any

import html2text
import requests

from . import store
from .models import Conversation, ConversationType, Message

GRAPH_BASE = "https://graph.microsoft.com/v1.0"
TIMEOUT = 30
CONVO_CACHE_TTL = 300
CHANNEL_CACHE_TTL = 300

_html_converter = html2text.HTML2Text()
_html_converter.ignore_links = True
_html_converter.ignore_images = True
_html_converter.ignore_emphasis = True
_html_converter.body_width = 0


class GraphClient:
    def __init__(self, token: str) -> None:
        self._session = requests.Session()
        self._session.headers.update(
            {"Authorization": f"Bearer {token}", "Accept": "application/json"}
        )

    def _get(self, path: str, params: dict | None = None) -> Any:
        resp = self._session.get(f"{GRAPH_BASE}{path}", params=params, timeout=TIMEOUT)
        if resp.status_code >= 400:
            raise RuntimeError(
                f"GET {path} failed ({resp.status_code}): {resp.text[:200]}"
            )
        return resp.json()

    def _post(self, path: str, body: dict) -> Any:
        resp = self._session.post(f"{GRAPH_BASE}{path}", json=body, timeout=TIMEOUT)
        if resp.status_code >= 400:
            raise RuntimeError(
                f"POST {path} failed ({resp.status_code}): {resp.text[:200]}"
            )
        return resp.json()

    def get_me(self) -> dict:
        return self._get("/me")

    def get_chats(self) -> list[dict]:
        data = self._get(
            "/me/chats",
            params={"$top": 50, "$expand": "lastMessagePreview,members"},
        )
        return data.get("value", [])

    def get_joined_teams(self) -> list[dict]:
        raw = store.cache_get("joined_teams", CONVO_CACHE_TTL)
        if raw:
            return json.loads(raw)
        data = self._get("/me/joinedTeams")
        teams = data.get("value", [])
        store.cache_set("joined_teams", json.dumps(teams), CONVO_CACHE_TTL)
        return teams

    def get_channels(self, team_id: str) -> list[dict]:
        cached = store.get_cached_channels(team_id, CHANNEL_CACHE_TTL)
        if cached is not None:
            return cached
        data = self._get(f"/teams/{team_id}/channels")
        channels = data.get("value", [])
        store.cache_channels(team_id, channels, CHANNEL_CACHE_TTL)
        return channels

    def fetch_all_channels(self, teams: list[dict]) -> dict[str, list[dict]]:
        result: dict[str, list[dict]] = {}
        uncached: list[dict] = []
        for team in teams:
            tid = team["id"]
            cached = store.get_cached_channels(tid, CHANNEL_CACHE_TTL)
            if cached is not None:
                result[tid] = cached
            else:
                uncached.append(team)
        if not uncached:
            return result
        with concurrent.futures.ThreadPoolExecutor(max_workers=8) as pool:
            fut = {pool.submit(self.get_channels, t["id"]): t for t in uncached}
            for f in concurrent.futures.as_completed(fut):
                tid = fut[f]["id"]
                try:
                    result[tid] = f.result()
                except RuntimeError:
                    result[tid] = []
        return result

    def get_chat_messages(self, chat_id: str, top: int = 50) -> list[dict]:
        data = self._get(
            f"/chats/{chat_id}/messages",
            params={"$top": top, "$orderBy": "createdDateTime desc"},
        )
        return list(reversed(data.get("value", [])))

    def get_channel_messages(self, team_id: str, channel_id: str, top: int = 50) -> list[dict]:
        data = self._get(
            f"/teams/{team_id}/channels/{channel_id}/messages",
            params={"$top": top, "$orderBy": "createdDateTime desc"},
        )
        return list(reversed(data.get("value", [])))

    def send_chat_message(self, chat_id: str, content: str) -> None:
        self._post(
            f"/chats/{chat_id}/messages",
            {"body": {"content": content, "contentType": "text"}},
        )

    def send_channel_message(
        self, team_id: str, channel_id: str, content: str
    ) -> None:
        self._post(
            f"/teams/{team_id}/channels/{channel_id}/messages",
            {"body": {"content": content, "contentType": "text"}},
        )


def resolve_conversations(client: GraphClient, me: dict) -> list[Conversation]:
    my_id = me.get("id", "")
    seen: dict[str, Conversation] = {}
    name_counts: dict[str, int] = {}

    chats = client.get_chats()
    for chat in chats:
        chat_id = chat["id"]
        chat_type = chat.get("chatType", "unknown")
        topic = chat.get("topic")

        if chat_type == "oneOnOne":
            other = _other_participant(chat, my_id)
            if other:
                base_name = other
            elif _is_self_chat(chat, my_id):
                base_name = "Saved Messages"
            else:
                base_name = chat_id[:8]
            ctype = ConversationType.DM
            team_name = None
        elif chat_type == "group":
            base_name = topic if topic else f"Group ({chat_id[:8]})"
            ctype = ConversationType.GROUP
            team_name = None
        else:
            continue

        name = _deduplicate(base_name, name_counts)
        preview = chat.get("lastMessagePreview") or {}
        sender = (preview.get("from") or {}).get("user") or {}
        last_msg = None
        if preview.get("id"):
            body = _extract_body(preview.get("body") or {})
            sender_name = sender.get("displayName", "")
            ts = _parse_datetime(preview.get("createdDateTime", ""))
            if sender_name or body:
                last_msg = Message(
                    id=preview["id"],
                    conversation_id=chat_id,
                    sender_name=sender_name,
                    body=body,
                    timestamp=ts,
                )

        seen[chat_id] = Conversation(
            id=chat_id, name=name, type=ctype, team_name=team_name, last_message=last_msg
        )

    teams = client.get_joined_teams()
    all_channels = client.fetch_all_channels(teams)

    for team in teams:
        team_id = team["id"]
        team_display = team.get("displayName", team_id[:8])
        for ch in all_channels.get(team_id, []):
            if ch.get("membershipType", "standard") == "private":
                continue
            ch_id = ch["id"]
            base_name = f"{team_display} / {ch.get('displayName', ch_id[:8])}"
            name = _deduplicate(base_name, name_counts)
            seen[ch_id] = Conversation(
                id=ch_id,
                name=name,
                type=ConversationType.CHANNEL,
                team_name=team_display,
            )

    for conv in seen.values():
        store.cache_conversation(conv.id, conv.name, conv.type.value, conv.team_name)

    sorted_convos = sorted(
        seen.values(),
        key=lambda c: c.last_message.timestamp if c.last_message else datetime.min.replace(tzinfo=timezone.utc),
        reverse=True,
    )
    return sorted_convos


def parse_messages(
    raw: list[dict], conversation_id: str, me_id: str, me_name: str
) -> list[Message]:
    result: list[Message] = []
    for item in raw:
        if not item or not isinstance(item, dict) or "id" not in item:
            continue
        sender = item.get("from") or {}
        user = (sender.get("user") or {}) if isinstance(sender, dict) else {}
        sender_id = user.get("id", "")
        if not sender_id:
            app = (sender.get("application") or {}) if isinstance(sender, dict) else {}
            sender_id = app.get("id", "")
        display = user.get("displayName", "")
        if not display and isinstance(sender, dict):
            app = sender.get("application") or {}
            display = app.get("displayName", "Unknown")
        body = _extract_body(item.get("body") or {})
        ts = _parse_datetime(item.get("createdDateTime", ""))
        result.append(
            Message(
                id=item["id"],
                conversation_id=conversation_id,
                sender_name=display,
                body=body,
                timestamp=ts,
                is_from_user=sender_id == me_id,
            )
        )
    return result


def _parse_datetime(ts_str: str) -> datetime:
    if not ts_str:
        return datetime.now()
    ts_str = ts_str.replace("Z", "+00:00")
    m = re.match(r"(.+?)(?:\.(\d+))?([+-]\d{2}:\d{2})?$", ts_str)
    if not m:
        return datetime.now()
    base = m.group(1)
    frac = m.group(2) or ""
    tz_suffix = m.group(3) or ""
    frac = frac[:6].ljust(6, "0")
    clean = f"{base}.{frac}{tz_suffix}" if frac != "000000" else f"{base}{tz_suffix}"
    return datetime.fromisoformat(clean)


def _other_participant(chat: dict, my_id: str) -> str | None:
    members = chat.get("members", []) or []
    for m in members:
        user_id = (m.get("userId") or "").lower()
        if user_id and user_id != my_id.lower():
            display = m.get("displayName") or ""
            if display:
                return display
            email = m.get("email") or ""
            if email:
                return email.split("@")[0]
    return None


def _is_self_chat(chat: dict, my_id: str) -> bool:
    members = chat.get("members", []) or []
    member_ids = [(m.get("userId") or "").lower() for m in members if m.get("userId")]
    return all(uid == my_id.lower() for uid in member_ids) if member_ids else False


def _deduplicate(base: str, counts: dict[str, int]) -> str:
    counts[base] = counts.get(base, 0) + 1
    if counts[base] > 1:
        return f"{base} ({counts[base]})"
    return base


def _extract_body(body: dict) -> str:
    content = body.get("content", "")
    ctype = body.get("contentType", "text")
    if ctype == "html" and content:
        content = _html_converter.handle(content).strip()
    return content
