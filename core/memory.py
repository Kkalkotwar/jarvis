"""Long-term memory. A small SQLite file that survives restarts.

What lives here:
  facts         — durable things about you ("prefers tea", "sister is Ananya")
  conversations — a rolling transcript so JARVIS can recall past chats
  reminders     — things to nag you about later
  state         — small bits that outlive a session (greetings said lately)
"""

from __future__ import annotations

import sqlite3
import time
from datetime import datetime
from pathlib import Path

SCHEMA = """
CREATE TABLE IF NOT EXISTS facts (
    id        INTEGER PRIMARY KEY AUTOINCREMENT,
    topic     TEXT NOT NULL,
    fact      TEXT NOT NULL,
    created   REAL NOT NULL,
    updated   REAL NOT NULL
);
CREATE TABLE IF NOT EXISTS conversations (
    id        INTEGER PRIMARY KEY AUTOINCREMENT,
    role      TEXT NOT NULL,
    content   TEXT NOT NULL,
    ts        REAL NOT NULL
);
CREATE TABLE IF NOT EXISTS reminders (
    id        INTEGER PRIMARY KEY AUTOINCREMENT,
    text      TEXT NOT NULL,
    due_ts    REAL NOT NULL,
    done      INTEGER NOT NULL DEFAULT 0,
    created   REAL NOT NULL
);
CREATE TABLE IF NOT EXISTS state (
    key       TEXT PRIMARY KEY,
    value     TEXT NOT NULL,
    updated   REAL NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_facts_topic ON facts(topic);
CREATE INDEX IF NOT EXISTS idx_conv_ts ON conversations(ts);
CREATE INDEX IF NOT EXISTS idx_rem_due ON reminders(due_ts, done);
"""


class Memory:
    def __init__(self, db_path: Path):
        self.db_path = db_path
        self.conn = sqlite3.connect(str(db_path), check_same_thread=False)
        self.conn.row_factory = sqlite3.Row
        self.conn.executescript(SCHEMA)
        self.conn.commit()

    # ------------------------------------------------------------------
    # Facts
    # ------------------------------------------------------------------
    def remember(self, topic: str, fact: str) -> str:
        topic = topic.strip().lower()
        now = time.time()
        cur = self.conn.execute(
            "SELECT id FROM facts WHERE topic=? AND lower(fact)=?",
            (topic, fact.strip().lower()),
        )
        if cur.fetchone():
            return f"Already noted under '{topic}'."
        self.conn.execute(
            "INSERT INTO facts (topic, fact, created, updated) VALUES (?,?,?,?)",
            (topic, fact.strip(), now, now),
        )
        self.conn.commit()
        return f"Noted under '{topic}'."

    def recall(self, query: str = "", limit: int = 25) -> list[dict]:
        if query.strip():
            like = f"%{query.strip().lower()}%"
            cur = self.conn.execute(
                "SELECT topic, fact FROM facts "
                "WHERE lower(topic) LIKE ? OR lower(fact) LIKE ? "
                "ORDER BY updated DESC LIMIT ?",
                (like, like, limit),
            )
        else:
            cur = self.conn.execute(
                "SELECT topic, fact FROM facts ORDER BY updated DESC LIMIT ?",
                (limit,),
            )
        return [dict(r) for r in cur.fetchall()]

    def forget(self, query: str) -> str:
        like = f"%{query.strip().lower()}%"
        cur = self.conn.execute(
            "DELETE FROM facts WHERE lower(fact) LIKE ? OR lower(topic) LIKE ?",
            (like, like),
        )
        self.conn.commit()
        return f"Removed {cur.rowcount} item(s)."

    def profile_block(self, limit: int = 60, skip=None) -> str:
        """A compact digest injected into every system prompt. `skip(fact)`
        leaves out facts something else decides (which language to speak)."""
        rows = [r for r in self.recall(limit=limit) if not (skip and skip(r["fact"]))]
        if not rows:
            return "(nothing recorded yet)"
        grouped: dict[str, list[str]] = {}
        for r in rows:
            grouped.setdefault(r["topic"], []).append(r["fact"])
        return "\n".join(f"- {t}: {'; '.join(f)}" for t, f in grouped.items())

    # ------------------------------------------------------------------
    # Conversation log
    # ------------------------------------------------------------------
    def log_turn(self, role: str, content: str) -> None:
        self.conn.execute(
            "INSERT INTO conversations (role, content, ts) VALUES (?,?,?)",
            (role, content, time.time()),
        )
        self.conn.commit()

    def last_user_turn(self) -> float | None:
        """When the user last said something (epoch seconds), or None."""
        row = self.conn.execute(
            "SELECT MAX(ts) AS ts FROM conversations WHERE role='user'").fetchone()
        return row["ts"] if row and row["ts"] is not None else None

    # ------------------------------------------------------------------
    # Small bits of state that outlive a session (greetings: core/greeting.py)
    # ------------------------------------------------------------------
    def get_state(self, key: str, default: str | None = None) -> str | None:
        row = self.conn.execute("SELECT value FROM state WHERE key=?", (key,)).fetchone()
        return row["value"] if row else default

    def set_state(self, key: str, value: str) -> None:
        self.conn.execute(
            "INSERT INTO state (key, value, updated) VALUES (?,?,?) "
            "ON CONFLICT(key) DO UPDATE SET value=excluded.value, updated=excluded.updated",
            (key, str(value), time.time()))
        self.conn.commit()

    def search_history(self, query: str, limit: int = 10) -> list[dict]:
        like = f"%{query.strip().lower()}%"
        cur = self.conn.execute(
            "SELECT role, content, ts FROM conversations "
            "WHERE lower(content) LIKE ? ORDER BY ts DESC LIMIT ?",
            (like, limit),
        )
        out = []
        for r in cur.fetchall():
            d = dict(r)
            d["when"] = datetime.fromtimestamp(d.pop("ts")).strftime("%Y-%m-%d %H:%M")
            out.append(d)
        return out

    # ------------------------------------------------------------------
    # Reminders
    # ------------------------------------------------------------------
    def add_reminder(self, text: str, due_ts: float) -> int:
        cur = self.conn.execute(
            "INSERT INTO reminders (text, due_ts, created) VALUES (?,?,?)",
            (text, due_ts, time.time()),
        )
        self.conn.commit()
        return cur.lastrowid

    def due_reminders(self) -> list[dict]:
        cur = self.conn.execute(
            "SELECT id, text FROM reminders WHERE done=0 AND due_ts<=? ORDER BY due_ts",
            (time.time(),),
        )
        return [dict(r) for r in cur.fetchall()]

    def pending_reminders(self) -> list[dict]:
        cur = self.conn.execute(
            "SELECT id, text, due_ts FROM reminders WHERE done=0 ORDER BY due_ts"
        )
        out = []
        for r in cur.fetchall():
            d = dict(r)
            d["due"] = datetime.fromtimestamp(d.pop("due_ts")).strftime("%a %d %b, %H:%M")
            out.append(d)
        return out

    def complete_reminder(self, rid: int) -> None:
        self.conn.execute("UPDATE reminders SET done=1 WHERE id=?", (rid,))
        self.conn.commit()
