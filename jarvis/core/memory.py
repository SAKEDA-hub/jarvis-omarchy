"""Async SQLite + FTS5 long-term memory shared across PC voice, CLI, and Telegram."""

from __future__ import annotations

import logging
import re
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

import aiosqlite

log = logging.getLogger("jarvis.memory")


def _fts_safe_query(query: str) -> str:
    """Convert free-form Russian/English search text into safe FTS5 MATCH tokens."""
    tokens = re.findall(r"[\wа-яА-ЯёЁ]+", query, flags=re.UNICODE)
    if not tokens:
        return ""
    return " OR ".join(f'"{t}"*' for t in tokens[:8])


class MemoryStore:
    """Persistent async SQLite storage with FTS5 full-text search for dialogs, notes, and facts."""

    def __init__(self, db_path: Path) -> None:
        self.db_path = db_path
        self._db: aiosqlite.Connection | None = None

    async def init(self) -> None:
        self.db_path.parent.mkdir(parents=True, exist_ok=True)
        self._db = await aiosqlite.connect(str(self.db_path))
        self._db.row_factory = aiosqlite.Row
        await self._db.execute("PRAGMA journal_mode=WAL;")
        await self._db.execute("PRAGMA synchronous=NORMAL;")

        await self._db.executescript(
            """
            CREATE TABLE IF NOT EXISTS messages (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                session_id TEXT NOT NULL DEFAULT 'default',
                source TEXT NOT NULL DEFAULT 'pc_voice',
                role TEXT NOT NULL,
                content TEXT NOT NULL,
                created_at TEXT NOT NULL
            );

            CREATE VIRTUAL TABLE IF NOT EXISTS messages_fts USING fts5(
                content,
                content='messages',
                content_rowid='id',
                tokenize='unicode61'
            );

            CREATE TRIGGER IF NOT EXISTS messages_ai AFTER INSERT ON messages BEGIN
                INSERT INTO messages_fts(rowid, content) VALUES (new.id, new.content);
            END;

            CREATE TRIGGER IF NOT EXISTS messages_ad AFTER DELETE ON messages BEGIN
                INSERT INTO messages_fts(messages_fts, rowid, content)
                VALUES ('delete', old.id, old.content);
            END;

            CREATE TABLE IF NOT EXISTS notes (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                title TEXT NOT NULL,
                content TEXT NOT NULL,
                tags TEXT NOT NULL DEFAULT '',
                created_at TEXT NOT NULL,
                updated_at TEXT NOT NULL
            );

            CREATE VIRTUAL TABLE IF NOT EXISTS notes_fts USING fts5(
                title,
                content,
                tags,
                content='notes',
                content_rowid='id',
                tokenize='unicode61'
            );

            CREATE TRIGGER IF NOT EXISTS notes_ai AFTER INSERT ON notes BEGIN
                INSERT INTO notes_fts(rowid, title, content, tags)
                VALUES (new.id, new.title, new.content, new.tags);
            END;

            CREATE TRIGGER IF NOT EXISTS notes_au AFTER UPDATE ON notes BEGIN
                INSERT INTO notes_fts(notes_fts, rowid, title, content, tags)
                VALUES ('delete', old.id, old.title, old.content, old.tags);
                INSERT INTO notes_fts(rowid, title, content, tags)
                VALUES (new.id, new.title, new.content, new.tags);
            END;

            CREATE TRIGGER IF NOT EXISTS notes_ad AFTER DELETE ON notes BEGIN
                INSERT INTO notes_fts(notes_fts, rowid, title, content, tags)
                VALUES ('delete', old.id, old.title, old.content, old.tags);
            END;

            CREATE TABLE IF NOT EXISTS facts (
                key TEXT PRIMARY KEY,
                value TEXT NOT NULL,
                updated_at TEXT NOT NULL
            );
            """
        )
        await self._db.commit()
        log.info("SQLite FTS5 memory initialized at %s", self.db_path)

    async def close(self) -> None:
        if self._db is not None:
            await self._db.close()
            self._db = None

    @property
    def db(self) -> aiosqlite.Connection:
        if self._db is None:
            raise RuntimeError("MemoryStore.init() must be awaited before use.")
        return self._db

    @staticmethod
    def _now() -> str:
        return datetime.now(timezone.utc).isoformat(timespec="seconds")

    # ── Conversation history ──────────────────────────────────────────────

    async def add_message(
        self,
        role: str,
        content: str,
        *,
        source: str = "pc_voice",
        session_id: str = "default",
    ) -> int:
        cur = await self.db.execute(
            "INSERT INTO messages(session_id, source, role, content, created_at) VALUES (?, ?, ?, ?, ?)",
            (session_id, source, role, content, self._now()),
        )
        await self.db.commit()
        return int(cur.lastrowid or 0)

    async def get_recent_messages(
        self, limit: int = 16, session_id: str = "default"
    ) -> list[dict[str, Any]]:
        cur = await self.db.execute(
            """
            SELECT id, source, role, content, created_at
            FROM messages
            WHERE session_id = ?
            ORDER BY id DESC
            LIMIT ?
            """,
            (session_id, limit),
        )
        rows = await cur.fetchall()
        return [dict(r) for r in reversed(rows)]

    async def search_history(self, query: str, limit: int = 8) -> list[dict[str, Any]]:
        fts_q = _fts_safe_query(query)
        if not fts_q:
            return []
        cur = await self.db.execute(
            """
            SELECT m.id, m.source, m.role, m.content, m.created_at
            FROM messages_fts f
            JOIN messages m ON m.id = f.rowid
            WHERE messages_fts MATCH ?
            ORDER BY rank
            LIMIT ?
            """,
            (fts_q, limit),
        )
        return [dict(r) for r in await cur.fetchall()]

    # ── Notes ─────────────────────────────────────────────────────────────

    async def save_note(self, title: str, content: str, tags: str = "") -> int:
        now = self._now()
        cur = await self.db.execute(
            "INSERT INTO notes(title, content, tags, created_at, updated_at) VALUES (?, ?, ?, ?, ?)",
            (title.strip(), content.strip(), tags.strip(), now, now),
        )
        await self.db.commit()
        return int(cur.lastrowid or 0)

    async def search_notes(self, query: str, limit: int = 8) -> list[dict[str, Any]]:
        fts_q = _fts_safe_query(query)
        if not fts_q:
            return await self.list_notes(limit=limit)
        cur = await self.db.execute(
            """
            SELECT n.id, n.title, n.content, n.tags, n.updated_at
            FROM notes_fts f
            JOIN notes n ON n.id = f.rowid
            WHERE notes_fts MATCH ?
            ORDER BY rank
            LIMIT ?
            """,
            (fts_q, limit),
        )
        return [dict(r) for r in await cur.fetchall()]

    async def list_notes(self, limit: int = 10) -> list[dict[str, Any]]:
        cur = await self.db.execute(
            "SELECT id, title, content, tags, updated_at FROM notes ORDER BY id DESC LIMIT ?",
            (limit,),
        )
        return [dict(r) for r in await cur.fetchall()]

    async def delete_note(self, note_id: int) -> bool:
        cur = await self.db.execute("DELETE FROM notes WHERE id = ?", (note_id,))
        await self.db.commit()
        return (cur.rowcount or 0) > 0

    # ── Facts / Preferences ───────────────────────────────────────────────

    async def set_fact(self, key: str, value: str) -> None:
        await self.db.execute(
            """
            INSERT INTO facts(key, value, updated_at)
            VALUES (?, ?, ?)
            ON CONFLICT(key) DO UPDATE SET value=excluded.value, updated_at=excluded.updated_at
            """,
            (key.strip().lower(), value.strip(), self._now()),
        )
        await self.db.commit()

    async def get_all_facts(self) -> dict[str, str]:
        cur = await self.db.execute("SELECT key, value FROM facts ORDER BY key")
        return {row["key"]: row["value"] for row in await cur.fetchall()}

    async def build_context_snippet(self, query: str) -> str:
        """Assemble concise memory context (facts + relevant notes/history) for LLM prompt."""
        lines: list[str] = []
        facts = await self.get_all_facts()
        if facts:
            lines.append("Известные факты: " + "; ".join(f"{k}={v}" for k, v in list(facts.items())[:12]))

        notes = await self.search_notes(query, limit=3)
        if notes:
            lines.append(
                "Релевантные заметки: "
                + " | ".join(f"#{n['id']} {n['title']}: {n['content'][:120]}" for n in notes)
            )

        return "\n".join(lines)
