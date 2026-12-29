"""Long-term memory. A small SQLite file that survives restarts.

What lives here:
  facts         — durable memories, each of a kind: about you ("prefers tea"),
                  a project, research, a decision, an automatic note of a
                  finished document or build, or learned (core/learn.py)
  conversations — a rolling transcript so JARVIS can recall past chats
  reminders     — things to nag you about later
  rules         — "always yes" / "always no" to a kind of step, for one person,
                  project or folder (core/consent.py)
  state         — small bits that outlive a session (greetings said lately)
"""

from __future__ import annotations

import re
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
CREATE TABLE IF NOT EXISTS rules (
    tool      TEXT NOT NULL,
    target    TEXT NOT NULL,
    answer    TEXT NOT NULL,
    words     TEXT NOT NULL,
    created   REAL NOT NULL,
    PRIMARY KEY (tool, target)
);
CREATE INDEX IF NOT EXISTS idx_facts_topic ON facts(topic);
CREATE INDEX IF NOT EXISTS idx_conv_ts ON conversations(ts);
CREATE INDEX IF NOT EXISTS idx_rem_due ON reminders(due_ts, done);
"""
KINDS = ("user", "project", "research", "decision")     # what remember saves
PROFILE_CHARS = 1500        # of facts about the user, sent with every request

# In half of all requests: on their own they say nothing about which memory.
_EVERYDAY = frozenset("""
make create write build open file files document documents work working project projects
research paper papers find search look add new one thing things want need know like carry
go today tomorrow time page screen app start stop help use using user get see some more
about here when who why which was were have has had been but if then than them they he she
his her we our us not no yes good great sir boss continue keep put done finish finished
decision news latest last any made fact facts remember said talked design designs concept
""".split())


# A memory as it's read back: with where it is, which the word search never
# sees (every path here has the same folder names in it).
_FACT = ("facts.id, facts.topic, facts.kind, facts.updated, "
         "facts.fact || CASE facts.place WHEN '' THEN '' ELSE ' (' || facts.place || ')' END AS fact")


def _words(text: str) -> set[str]:
    from core.cache import content_words

    return {re.sub(r"\W", "", w) for w in content_words(text) if len(w) > 1} - {""}


def _index(conn, table: str, columns: str) -> None:
    """SQLite's own word search (FTS5) over a table, kept in step by
    triggers and filled from what's there the first time."""
    new = conn.execute("SELECT 1 FROM sqlite_master WHERE name=?", (f"{table}_fts",)).fetchone() is None
    if not new:
        return
    cols = columns.split(", ")
    values = {w: ", ".join(f"{w}.{c}" for c in cols) for w in ("new", "old")}
    add = f"INSERT INTO {table}_fts(rowid, {columns}) VALUES (new.id, {values['new']});"
    drop = (f"INSERT INTO {table}_fts({table}_fts, rowid, {columns}) "
            f"VALUES ('delete', old.id, {values['old']});")
    conn.executescript(f"""BEGIN;
CREATE VIRTUAL TABLE {table}_fts USING fts5({columns}, content='{table}', content_rowid='id',
    tokenize='porter unicode61');
CREATE TRIGGER {table}_fts_ai AFTER INSERT ON {table} BEGIN {add} END;
CREATE TRIGGER {table}_fts_ad AFTER DELETE ON {table} BEGIN {drop} END;
CREATE TRIGGER {table}_fts_au AFTER UPDATE OF {columns} ON {table} BEGIN {drop} {add} END;
INSERT INTO {table}_fts({table}_fts) VALUES ('rebuild');
COMMIT;""")


class Memory:
    def __init__(self, db_path: Path):
        self.db_path = db_path
        self.conn = sqlite3.connect(str(db_path), check_same_thread=False)
        self.conn.row_factory = sqlite3.Row
        self.conn.executescript(SCHEMA)
        have = {r["name"] for r in self.conn.execute("PRAGMA table_info(facts)")}
        for column, default in (("kind", "user"), ("place", "")):   # place: a file, folder or link
            if column not in have:
                self.conn.execute(f"ALTER TABLE facts ADD COLUMN {column} "
                                  f"TEXT NOT NULL DEFAULT '{default}'")
        self.conn.commit()
        self.fts = True
        try:
            _index(self.conn, "facts", "topic, fact")
            _index(self.conn, "conversations", "content")
        except sqlite3.OperationalError:    # an SQLite built without FTS5: phrases only
            self.conn.rollback()
            self.fts = False

    # ------------------------------------------------------------------
    # Facts
    # ------------------------------------------------------------------
    def remember(self, topic: str, fact: str, kind: str = "user") -> str:
        topic = topic.strip().lower()
        now = time.time()
        cur = self.conn.execute(
            "SELECT id FROM facts WHERE topic=? AND lower(fact)=?",
            (topic, fact.strip().lower()),
        )
        if cur.fetchone():
            return f"Already noted under '{topic}'."
        self.conn.execute(
            "INSERT INTO facts (topic, fact, kind, created, updated) VALUES (?,?,?,?,?)",
            (topic, fact.strip(), kind if kind in KINDS else "user", now, now),
        )
        self.conn.commit()
        return f"Noted under '{topic}'."

    def learn(self, topic: str, fact: str, replaces: int = 0) -> bool:
        """A fact picked up from a conversation (core/learn.py). False if it's
        known already. `replaces`: the fact it brings up to date."""
        from core.cache import content_words, overlap

        now = time.time()
        if replaces:
            cur = self.conn.execute("UPDATE facts SET fact=?, updated=? WHERE id=? "
                                    "AND kind IN ('user', 'learned')", (fact, now, replaces))
        else:
            if any(overlap(content_words(fact), content_words(r["fact"])) >= 0.7
                   for r in self.recall(fact, 5)):
                return False
            cur = self.conn.execute(
                "INSERT INTO facts (topic, fact, kind, created, updated) VALUES (?,?,'learned',?,?)",
                (topic.strip().lower(), fact, now, now))
        self.conn.commit()
        return bool(cur.rowcount)

    def learned(self, limit: int = 25) -> list[dict]:
        return [dict(r) for r in self.conn.execute(
            f"SELECT {_FACT} FROM facts WHERE kind='learned' ORDER BY updated DESC LIMIT ?", (limit,))]

    def note(self, kind: str, what: str, where: str = "") -> None:
        """An automatic one-line memory of something finished (research, a
        document, a build): what, and where it is; never its text. Noted
        again, only its date moves."""
        fact = " ".join(what.split())[:200]
        now = time.time()
        cur = self.conn.execute("UPDATE facts SET updated=?, place=? WHERE kind=? AND fact=?",
                                (now, where, kind, fact))
        if not cur.rowcount:
            self.conn.execute("INSERT INTO facts (topic, fact, kind, place, created, updated) "
                              "VALUES (?,?,?,?,?,?)", (kind, fact, kind, where, now, now))
        self.conn.commit()

    def _search(self, table: str, columns: str, words, limit: int, joined: str = " OR ",
                where: str = "") -> list[dict]:
        """Best matches first (FTS5's bm25), the newer of equals first."""
        if not words or not self.fts:
            return []
        when = "updated" if table == "facts" else "ts"
        match = joined.join(f'"{w}"' for w in sorted(words))
        return [dict(r) for r in self.conn.execute(
            f"SELECT {columns} FROM {table}_fts JOIN {table} ON {table}.id = {table}_fts.rowid "
            f"WHERE {table}_fts MATCH ? {where} ORDER BY round(rank, 1), {when} DESC LIMIT ?",
            (match, limit))]

    def recall(self, query: str = "", limit: int = 25) -> list[dict]:
        """Memories holding the query's words, best first; else holding the
        query as part of a word; blank lists everything, newest first."""
        if query.strip():
            found = self._search("facts", _FACT, _words(query) - _EVERYDAY or _words(query),
                                 limit)
            if found:
                return found
            like = f"%{query.strip().lower()}%"
            cur = self.conn.execute(
                f"SELECT {_FACT} FROM facts WHERE lower(topic) LIKE ? OR lower(fact) LIKE ? "
                "ORDER BY updated DESC LIMIT ?", (like, like, limit))
        else:
            cur = self.conn.execute(
                f"SELECT {_FACT} FROM facts ORDER BY updated DESC LIMIT ?", (limit,))
        return [dict(r) for r in cur.fetchall()]

    def related(self, text: str, limit: int = 5, skip=None) -> list[dict]:
        """Memories this request is about, beyond the facts every request
        carries: projects, research, decisions, documents, builds, and facts
        about the user that didn't fit. Words every request has ("make a
        document") match nothing."""
        words = _words(text) - _EVERYDAY
        if not words:
            return []
        sent = {r["id"] for r in self._profile_rows(skip)}
        found = self._search("facts", _FACT, words, limit + len(sent))
        return [r for r in found if r["id"] not in sent
                and not (skip and skip(r["fact"]))][:limit]

    def forget(self, query: str) -> str:
        """Memories holding the phrase, automatic notes included; when none
        does, those holding every one of its words (never just some)."""
        like = f"%{query.strip().lower()}%"
        if not query.strip():
            return "Removed 0 item(s)."
        cur = self.conn.execute(
            "DELETE FROM facts WHERE lower(fact) LIKE ? OR lower(topic) LIKE ?",
            (like, like),
        )
        gone = cur.rowcount
        if not gone:
            ids = [(r["id"],) for r in self._search("facts", "facts.id", _words(query), 100, " AND ")]
            self.conn.executemany("DELETE FROM facts WHERE id=?", ids)
            gone = len(ids)
        self.conn.commit()
        return f"Removed {gone} item(s)."

    def _profile_rows(self, skip=None, limit: int = 60) -> list[dict]:
        """The facts about the user sent with every request: the newest that
        fit in PROFILE_CHARS."""
        rows, room = [], PROFILE_CHARS
        for r in self.conn.execute("SELECT * FROM facts WHERE kind='user' "
                                   "ORDER BY updated DESC, id DESC LIMIT ?", (limit,)):
            if skip and skip(r["fact"]):
                continue
            room -= len(r["fact"]) + len(r["topic"]) + 5
            if room < 0:
                break
            rows.append(dict(r))
        return rows

    def profile_block(self, limit: int = 60, skip=None) -> str:
        """A compact digest injected into every system prompt. `skip(fact)`
        leaves out facts something else decides (which language to speak)."""
        rows = self._profile_rows(skip, limit)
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

    def unlog(self, since: float) -> None:
        """Take back what was logged from `since` on: it wasn't said to JARVIS."""
        self.conn.execute("DELETE FROM conversations WHERE ts >= ?", (since,))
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

    # ------------------------------------------------------------------
    # Standing answers: "always yes", "always no"
    # ------------------------------------------------------------------
    def set_rule(self, tool: str, targets: list[str], answer: str, words: str) -> None:
        self.conn.executemany("INSERT OR REPLACE INTO rules VALUES (?,?,?,?,?)",
                              [(tool, t, answer, words, time.time()) for t in targets])
        self.conn.commit()

    def rule_for(self, tool: str, targets: list[str]) -> str | None:
        """"no" if any of these targets has one, "yes" only if all do."""
        found = [r["answer"] for t in targets for r in self.conn.execute(
            "SELECT answer FROM rules WHERE tool=? AND target=?", (tool, t))]
        if "no" in found:
            return "no"
        return "yes" if found and len(found) == len(targets) else None

    def rules(self) -> list[dict]:
        return [dict(r) for r in self.conn.execute("SELECT * FROM rules ORDER BY created")]

    def drop_rules(self, about: str) -> list[str]:
        """Forget the standing answers these words point to ("emails", "emails
        to Rahul", "everything"). Returns what they were about."""
        def stems(text: str) -> set[str]:
            return {re.sub(r"(?:ing|es|ed|e|s)$", "", w) for w in re.findall(r"\w+", text.lower())}

        everything = re.search(r"\b(?:everything|all|every one)\b", about.lower())
        wanted = stems(" ".join(_words(about)))
        gone = [r for r in self.rules() if everything
                or (wanted and wanted <= stems(f"{r['words']} {r['target']}"))]
        self.conn.executemany("DELETE FROM rules WHERE tool=? AND target=?",
                              [(r["tool"], r["target"]) for r in gone])
        self.conn.commit()
        return [r["words"] for r in gone]

    def search_history(self, query: str, limit: int = 10) -> list[dict]:
        rows = self._search("conversations", "role, conversations.content AS content, ts",
                            _words(query) - _EVERYDAY or _words(query), limit)
        if not rows:
            rows = self.conn.execute(
                "SELECT role, content, ts FROM conversations "
                "WHERE lower(content) LIKE ? ORDER BY ts DESC LIMIT ?",
                (f"%{query.strip().lower()}%", limit)).fetchall()
        out = []
        for r in rows:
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
