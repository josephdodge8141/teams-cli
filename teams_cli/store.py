from __future__ import annotations

import json
import sqlite3
import threading
import time
from pathlib import Path

import platformdirs

_DB_PATH = Path(platformdirs.user_config_dir("teams-cli", ensure_exists=True)) / "state.db"
_local = threading.local()


def _conn() -> sqlite3.Connection:
    if not hasattr(_local, "conn") or _local.conn is None:
        _local.conn = sqlite3.connect(str(_DB_PATH))
        _local.conn.row_factory = sqlite3.Row
        _local.conn.execute("PRAGMA journal_mode=WAL")
        _init_db(_local.conn)
    return _local.conn


def _init_db(conn: sqlite3.Connection) -> None:
    conn.executescript("""
        CREATE TABLE IF NOT EXISTS conversation_cache (
            id TEXT PRIMARY KEY,
            name TEXT NOT NULL,
            type TEXT NOT NULL,
            team_name TEXT,
            cached_at TEXT NOT NULL DEFAULT (datetime('now'))
        );
        CREATE TABLE IF NOT EXISTS read_cursors (
            conversation_id TEXT PRIMARY KEY,
            last_read_message_id TEXT NOT NULL,
            updated_at TEXT NOT NULL DEFAULT (datetime('now'))
        );
        CREATE TABLE IF NOT EXISTS kv_cache (
            key TEXT PRIMARY KEY,
            value TEXT NOT NULL,
            expires_at REAL NOT NULL
        );
    """)


def cache_get(key: str, ttl: float = 0) -> str | None:
    row = _conn().execute(
        "SELECT value FROM kv_cache WHERE key = ? AND expires_at > ?",
        (key, time.time()),
    ).fetchone()
    return row["value"] if row else None


def cache_set(key: str, value: str, ttl: float = 300) -> None:
    _conn().execute(
        "INSERT OR REPLACE INTO kv_cache (key, value, expires_at) VALUES (?, ?, ?)",
        (key, value, time.time() + ttl),
    )
    _conn().commit()


def cache_delete(key: str) -> None:
    _conn().execute("DELETE FROM kv_cache WHERE key = ?", (key,))
    _conn().commit()


def cache_channels(team_id: str, channels: list[dict], ttl: float = 300) -> None:
    cache_set(f"channels:{team_id}", json.dumps(channels), ttl)


def get_cached_channels(team_id: str, ttl: float = 300) -> list[dict] | None:
    raw = cache_get(f"channels:{team_id}", ttl)
    return json.loads(raw) if raw else None


def cache_conversations(conversations: list[dict], ttl: float = 300) -> None:
    cache_set("conversations", json.dumps(conversations, default=str), ttl)


def get_cached_conversations(ttl: float = 300) -> list[dict] | None:
    raw = cache_get("conversations", ttl)
    return json.loads(raw) if raw else None


def set_cursor(conversation_id: str, message_id: str) -> None:
    _conn().execute(
        """INSERT INTO read_cursors (conversation_id, last_read_message_id, updated_at)
           VALUES (?, ?, datetime('now'))
           ON CONFLICT(conversation_id) DO UPDATE SET
               last_read_message_id = excluded.last_read_message_id,
               updated_at = datetime('now')""",
        (conversation_id, message_id),
    )
    _conn().commit()


def get_cursor(conversation_id: str) -> str | None:
    row = _conn().execute(
        "SELECT last_read_message_id FROM read_cursors WHERE conversation_id = ?",
        (conversation_id,),
    ).fetchone()
    return row["last_read_message_id"] if row else None


def cache_conversation(
    conv_id: str, name: str, type_: str, team_name: str | None = None
) -> None:
    _conn().execute(
        """INSERT OR REPLACE INTO conversation_cache (id, name, type, team_name, cached_at)
           VALUES (?, ?, ?, ?, datetime('now'))""",
        (conv_id, name, type_, team_name),
    )
    _conn().commit()


def get_conversation_by_name(name: str) -> dict | None:
    row = _conn().execute(
        "SELECT id, name, type, team_name FROM conversation_cache WHERE name = ?",
        (name,),
    ).fetchone()
    return dict(row) if row else None


def clear_cache() -> None:
    _conn().execute("DELETE FROM conversation_cache")
    _conn().execute("DELETE FROM kv_cache")
    _conn().commit()
