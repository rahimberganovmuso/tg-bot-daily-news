from __future__ import annotations

import sqlite3
from contextlib import closing
from typing import Any, Iterable, Sequence

from .config import DATA_DIR, DB_PATH

SCHEMA = """
CREATE TABLE IF NOT EXISTS channels (
    chat_id   INTEGER PRIMARY KEY,
    title     TEXT NOT NULL,
    username  TEXT,
    enabled   INTEGER NOT NULL DEFAULT 1
);
CREATE TABLE IF NOT EXISTS settings (
    key   TEXT PRIMARY KEY,
    value TEXT NOT NULL
);
"""


def _connect() -> sqlite3.Connection:
    DATA_DIR.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(DB_PATH, timeout=30)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA journal_mode=WAL")
    return conn


def init_db() -> None:
    with closing(_connect()) as conn, conn:
        conn.executescript(SCHEMA)


# --------------------------------------------------------------------------
# Settings
# --------------------------------------------------------------------------
def get_setting(key: str, default: str | None = None) -> str | None:
    with closing(_connect()) as conn:
        row = conn.execute("SELECT value FROM settings WHERE key = ?", (key,)).fetchone()
    return row["value"] if row else default


def set_setting(key: str, value: str | None) -> None:
    with closing(_connect()) as conn, conn:
        conn.execute(
            """
            INSERT INTO settings(key, value) VALUES(?, ?)
            ON CONFLICT(key) DO UPDATE SET value = excluded.value
            """,
            (key, "" if value is None else str(value)),
        )


# --------------------------------------------------------------------------
# Channels
# --------------------------------------------------------------------------
def list_channels(enabled_only: bool = False) -> list[dict[str, Any]]:
    query = "SELECT chat_id, title, username, enabled FROM channels ORDER BY title COLLATE NOCASE"
    if enabled_only:
        query = (
            "SELECT chat_id, title, username, enabled FROM channels "
            "WHERE enabled = 1 ORDER BY title COLLATE NOCASE"
        )
    with closing(_connect()) as conn:
        rows = conn.execute(query).fetchall()
    return [
        {
            "chat_id": r["chat_id"],
            "title": r["title"],
            "username": r["username"],
            "enabled": bool(r["enabled"]),
        }
        for r in rows
    ]


def sync_channels(channels: Sequence[dict[str, Any]]) -> None:
    """Upsert current dialogs. Existing channels keep their enabled flag;
    new channels are enabled by default; channels no longer present are removed."""
    ids = [int(c["chat_id"]) for c in channels]
    with closing(_connect()) as conn, conn:
        for c in channels:
            conn.execute(
                """
                INSERT INTO channels(chat_id, title, username, enabled)
                VALUES (?, ?, ?, 1)
                ON CONFLICT(chat_id) DO UPDATE SET
                    title = excluded.title,
                    username = excluded.username
                """,
                (int(c["chat_id"]), c["title"], c.get("username")),
            )
        if ids:
            placeholders = ",".join("?" for _ in ids)
            conn.execute(
                f"DELETE FROM channels WHERE chat_id NOT IN ({placeholders})", ids
            )
        else:
            conn.execute("DELETE FROM channels")


def set_channels_enabled(chat_ids: Iterable[int], enabled: bool) -> None:
    ids = [int(c) for c in chat_ids]
    if not ids:
        return
    with closing(_connect()) as conn, conn:
        conn.executemany(
            "UPDATE channels SET enabled = ? WHERE chat_id = ?",
            [(1 if enabled else 0, cid) for cid in ids],
        )
