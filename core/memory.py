"""Long-term memory. A small SQLite file that survives restarts.

What lives here:
  facts         — durable memories, each of a kind: about you ("prefers tea"),
                  a project, research, a decision, an automatic note of a
                  finished document or build, or learned (core/learn.py)
  conversations — a rolling transcript so JARVIS can recall past chats
  reminders     — things to nag you about later
  rules         — "always yes" / "always no" to a kind of step, for one person,
                  project or folder (core/consent.py)
  people        — a card for each person in your life: only what you said
  state         — small bits that outlive a session (greetings said lately)
"""

from __future__ import annotations

import difflib
import json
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
CREATE TABLE IF NOT EXISTS people (
    id        INTEGER PRIMARY KEY AUTOINCREMENT,
    name      TEXT NOT NULL,
    relation  TEXT NOT NULL DEFAULT '',
    birthday  TEXT NOT NULL DEFAULT '',
    year      INTEGER NOT NULL DEFAULT 0,
    notes     TEXT NOT NULL DEFAULT '',
    updated   REAL NOT NULL,
    title     TEXT NOT NULL DEFAULT '',     -- what they asked to be called: Sir, Ma'am
    access    TEXT NOT NULL DEFAULT ''      -- 'full': the owner's own access (set_access)
);
CREATE INDEX IF NOT EXISTS idx_facts_topic ON facts(topic);
CREATE INDEX IF NOT EXISTS idx_conv_ts ON conversations(ts);
CREATE INDEX IF NOT EXISTS idx_rem_due ON reminders(due_ts, done);
"""
KINDS = ("user", "project", "research", "decision", "joke")     # what remember saves
MAX_JOKES = 10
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


_SAME = {"mom": "mother", "mum": "mother", "mummy": "mother", "dad": "father", "daddy": "father", "papa": "father",
         "bro": "brother", "sis": "sister"}
_NOT_A_RELATION = {"the", "a", "an", "of", "from", "at", "in", "my", "our", "best", "old", "close", "elder", "older",
                   "younger", "big", "little", "work", "college", "school"}


def _birthday(text: str) -> tuple[str, int]:
    """("MM-DD", year or 0) from "03-12", "1994-07-02", "12 March" or "March 12"; ("", 0) if it isn't a day."""
    text = re.sub(r"(\d)(?:st|nd|rd|th)\b", r"\1", text.strip().replace(",", " ").replace(" of ", " "))
    text = " ".join(text.split())
    for given, form in ((text, "%Y-%m-%d"), (text, "%d %B %Y"), (text, "%B %d %Y"), (text, "%d %b %Y")):
        try:
            d = datetime.strptime(given, form)
            return f"{d:%m-%d}", d.year
        except ValueError:
            pass
    for form in ("%m-%d", "%d %B", "%B %d", "%d %b", "%b %d"):
        try:                                # 2000: 29 February is a birthday
            return f"{datetime.strptime(f'2000 {text}', f'%Y {form}'):%m-%d}", 0
        except ValueError:
            pass
    return "", 0


def _words(text: str) -> set[str]:
    from core.cache import content_words

    return {re.sub(r"\W", "", w) for w in content_words(text) if len(w) > 1} - {""}


# What a fact about somebody's taste says, apart from what it's about.
_TASTE = frozenset("like love lov lik prefer enjoy favourit favorit want fond into choos choic preferenc".split())
_AGAINST = frozenset("dislike dislik hate hat not never no don't doesn't didn't isn't can't won't avoid stop allergic".split())
_AGAINST |= {w.replace("'", "") for w in _AGAINST}
_SUBJECT = re.compile(r"\s*((?:the )?user(?:'s)?|(?:[A-Z][\w.-]*(?:'s|’s)?\s+)+)")


def stem(word: str) -> str:
    """Enough for 'prefer' to find 'prefers' and 'hiking' 'hike'; not a dictionary."""
    for end in ("ing", "ed", "es", "s"):
        if word.endswith(end) and len(word) - len(end) >= 3 and not word.endswith("ss"):
            word = word[:-len(end)]
            break
    return word[:-1] if word.endswith("e") and len(word) > 3 else word


def _gist(text: str) -> tuple[frozenset[str], bool, bool]:
    """(what it's about, as stems; whether it's for it; whether it's about taste at all)."""
    words = {stem(w) for w in _words(text)} | {w for w in re.findall(r"[\w']+", text.lower().replace("’", "'"))
                                               if w in _AGAINST}
    return (frozenset(words - _TASTE - _AGAINST - {"user"}), not words & _AGAINST,
            bool(words & (_TASTE | _AGAINST)))


_NOT = re.compile(r"\b(?:not|never|no|\w+n['’]?t|cannot)\b", re.I)


def _details(text: str) -> tuple:
    """What makes two facts with the same words two facts: a "not", and the
    signs too short to be words ("blood group B", "number 7")."""
    return bool(_NOT.search(text)), frozenset(re.findall(r"(?<!^)\b(?:\d|[A-HJ-Z])\b", text))


def _about_whom(fact: str) -> set[str]:
    """The words a fact opens with that only name whose it is."""
    m = _SUBJECT.match(fact)
    return {stem(w) for w in _words(m[1])} - _TASTE - _AGAINST - {"user"} if m else set()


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
        have = {r["name"] for r in self.conn.execute("PRAGMA table_info(people)")}
        for column in ("title", "access"):
            if column not in have:
                self.conn.execute(f"ALTER TABLE people ADD COLUMN {column} TEXT NOT NULL DEFAULT ''")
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
        if (known := self.known(fact)) is not None:
            return f"Already noted: {known}"
        near = self.also_about(fact)
        self.conn.execute(
            "INSERT INTO facts (topic, fact, kind, created, updated) VALUES (?,?,?,?,?)",
            (topic, fact.strip(), kind if kind in KINDS else "user", now, now),
        )
        if kind == "joke":                      # the newest few: an old joke isn't one
            self.conn.execute("DELETE FROM facts WHERE kind='joke' AND id NOT IN "
                              "(SELECT id FROM facts WHERE kind='joke' ORDER BY id DESC LIMIT ?)", (MAX_JOKES,))
        self.conn.commit()
        return f"Noted under '{topic}'." + (
            " Also on file about the same thing (if it's out of date now, forget it): "
            + "; ".join(f'"{f}"' for f in near) if near else "")

    def known(self, fact: str, me: str = "") -> str | None:
        """The fact on file that says the same, whoever's name it opens with:
        "Kunal prefers chai over coffee" and "Kunal Kalkotwar prefers chai
        over coffee." were both kept (1 Jan), and only one of them deleted."""
        about, pro, _taste = _gist(fact)
        whom, mine = _about_whom(fact), {stem(w) for w in _words(me)}
        for r in self.conn.execute("SELECT fact FROM facts WHERE kind NOT IN ('document', 'build')"):
            if r["fact"].strip().lower() == fact.strip().lower():
                return r["fact"]
            if _details(r["fact"]) != _details(fact):
                continue
            theirs, their_pro, _t = _gist(r["fact"])
            who = _about_whom(r["fact"])
            same_person = whom == who or (whom and who and (whom < who or who < whom)) or not (whom | who) - mine
            if about - whom and pro == their_pro and about - whom == theirs - who and same_person:
                return r["fact"]
        return None

    def also_about(self, fact: str) -> list[str]:
        """Other facts of taste about the same thing: the new one may replace them."""
        about, _pro, taste = _gist(fact)
        about = about - _about_whom(fact)
        if not taste:
            return []
        found = []
        for r in self.conn.execute("SELECT fact FROM facts WHERE kind IN ('user', 'learned') ORDER BY updated DESC"):
            theirs, _p, their_taste = _gist(r["fact"])
            if their_taste and about & (theirs - _about_whom(r["fact"])):
                found.append(r["fact"])
        return found[:3]

    def joke(self, now: float) -> str | None:
        """A running joke not used in the last day, the longest unused first."""
        told = json.loads(self.get_state("jokes_told") or "{}")
        jokes = [r for r in self.conn.execute("SELECT id, fact FROM facts WHERE kind='joke' ORDER BY id")
                 if now - told.get(str(r["id"]), -1e9) > 86400]
        if not jokes:
            return None
        pick = min(jokes, key=lambda r: told.get(str(r["id"]), -1e9))
        told = {k: v for k, v in told.items() if now - v < 30 * 86400} | {str(pick["id"]): now}
        self.set_state("jokes_told", json.dumps(told))
        return pick["fact"]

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

    def how_many(self) -> int:
        """Facts it knows, about anything (the brain on the screen has a neuron for each, up to a limit)."""
        return self.conn.execute("SELECT count(*) FROM facts").fetchone()[0]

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
        found = self._search("facts", _FACT, words, limit + len(sent), where="AND facts.kind != 'joke'")
        return [r for r in found if r["id"] not in sent
                and not (skip and skip(r["fact"]))][:limit]

    def forget(self, query: str) -> str:
        """Memories holding the phrase, automatic notes included; when none
        does, those holding every one of its words in any form (never just
        some), and never a dislike for a like. Says which went, or plainly
        that nothing did: told "cleared" when two notes about chai were still
        there, the user asked four times (1 Jan)."""
        phrase = " ".join(query.split())
        rows = self.conn.execute("SELECT id, topic, fact FROM facts ORDER BY updated DESC").fetchall()
        gone = []
        if phrase:
            at_a_word = re.compile(r"(?<!\w)" + re.escape(phrase), re.I)
            gone = [r for r in rows if at_a_word.search(r["fact"]) or at_a_word.search(r["topic"])]
        about, pro, taste = _gist(phrase)
        if not gone and about:
            for r in rows:
                theirs, their_pro, _t = _gist(f"{r['fact']} {r['topic']}")
                if about <= theirs and (not taste or pro == their_pro):
                    gone.append(r)
        if not gone:
            near = [r["fact"] for r in rows if about & _gist(r["fact"])[0]][:3]
            return (f"NOT DONE: nothing on file says '{phrase}', so nothing was removed. Tell the user that."
                    + (" The closest: " + "; ".join(f'"{f}"' for f in near) + "." if near else ""))
        self.conn.executemany("DELETE FROM facts WHERE id=?", [(r["id"],) for r in gone])
        self.conn.commit()
        return f"Removed {len(gone)}: " + "; ".join(f'"{r["fact"][:120]}"' for r in gone[:6]) + "."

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
    def named(self, name: str, relation: str = "") -> list[dict]:
        """The cards of this name (and relation, when given)."""
        rows = [dict(r) for r in self.conn.execute("SELECT * FROM people ORDER BY id")
                if r["name"].lower() == name.strip().lower()]
        return [r for r in rows if not relation.strip() or r["relation"].lower() == relation.strip().lower()]

    def save_person(self, name: str, relation: str = "", birthday: str = "", note: str = "", who: str = "") -> str:
        """A new card, or more on one there is. Never a second card for the
        same name without asking (`who`: "new" or "same", the user's answer)."""
        name, relation, note = " ".join(name.split()), relation.strip().lower(), note.strip()
        if not name:
            return "Couldn't save that: whose name is it?"
        day, year = _birthday(birthday)
        if birthday.strip() and not day:
            return f"Couldn't save that: {birthday!r} isn't a day of the year. Ask for the day and the month."
        same = self.named(name)
        exact = [c for c in same if relation and c["relation"] == relation]
        blank = [c for c in same if not c["relation"]]
        if who == "new":
            card = None
        elif len(exact) == 1:
            card = exact[0]
        elif len(same) == 1 and (not relation or blank or who == "same"):
            card = same[0]
        elif same:
            known = ", ".join(c["relation"] or "no relation known" for c in same)
            return (f"Not saved: you already know {name} ({known}). Ask the user whether it's the same person or "
                    "which one is meant, then call this again with the relation, and who='same' or who='new'.")
        else:
            card = None
        now = time.time()
        if card is None:
            self.conn.execute("INSERT INTO people (name, relation, birthday, year, notes, updated) VALUES (?,?,?,?,?,?)",
                              (name, relation, day, year, note, now))
        else:
            notes = card["notes"]
            if note and note.lower() not in notes.lower():
                notes = f"{notes} {note}".strip()
            self.conn.execute("UPDATE people SET relation=?, birthday=?, year=?, notes=?, updated=? WHERE id=?",
                              (relation or card["relation"], day or card["birthday"],
                               year or (0 if day and day != card["birthday"] else card["year"]), notes[-600:], now, card["id"]))
        self.conn.commit()
        return f"Saved about {name}."

    def people(self, text: str | None = None) -> list[dict]:
        """Everyone, or the people these words are about: by name, or as
        "my brother". At most four."""
        rows = [dict(r) for r in self.conn.execute("SELECT * FROM people ORDER BY id")]
        if text is None:
            return rows
        words = {_SAME.get(w, w) for w in re.findall(r"\w+", text.lower())}
        mine = {_SAME.get(w, w) for m in re.finditer(r"\b(?:my|our)\s+((?:[\w-]+\s*){1,3})", text.lower())
                for w in re.findall(r"\w+", m.group(1))}
        found = []
        for r in rows:
            names = re.findall(r"\w+", r["name"].lower())
            to_user = {_SAME.get(w, w) for w in re.findall(r"\w+", r["relation"])} - _NOT_A_RELATION
            # "Vishnavi" is Vaishnavi, as Whisper heard it (30 Dec).
            near = bool(names) and len(names[0]) >= 6 and any(
                abs(len(w) - len(names[0])) <= 2 and difflib.SequenceMatcher(None, w, names[0]).ratio() >= 0.85 for w in words)
            if (names and names[0] in words) or near or to_user & mine:
                found.append(r)
        return found[:4]

    def person(self, pid: int) -> dict | None:
        row = self.conn.execute("SELECT * FROM people WHERE id=?", (pid,)).fetchone()
        return dict(row) if row else None

    def trusted(self) -> list[dict]:
        """The people who have the owner's own access (skills/people.py: trust_person)."""
        return [dict(r) for r in self.conn.execute("SELECT * FROM people WHERE access='full' ORDER BY id")]

    def set_access(self, pid: int, full: bool) -> None:
        self.conn.execute("UPDATE people SET access=? WHERE id=?", ("full" if full else "", pid))
        self.conn.commit()

    def set_title(self, pid: int, title: str) -> None:
        self.conn.execute("UPDATE people SET title=? WHERE id=?", (title, pid))
        self.conn.commit()

    def birthdays(self, day: str) -> list[dict]:
        """Whose birthday is on this day, "MM-DD"."""
        return [dict(r) for r in self.conn.execute("SELECT * FROM people WHERE birthday=? ORDER BY id", (day,))]

    def forget_person(self, name: str, relation: str = "") -> tuple[list[int], str]:
        """(ids removed, what to say). Two of that name: asks which."""
        cards = self.named(name, relation)
        if not cards:
            return [], f"There's no card for {name}, so nothing was removed."
        if len(cards) > 1:
            return [], (f"Nothing removed yet. Ask which {name} is meant: "
                        + ", ".join(c["relation"] or "no relation known" for c in cards) + ".")
        self.conn.execute("DELETE FROM people WHERE id=?", (cards[0]["id"],))
        self.conn.commit()
        return [cards[0]["id"]], f"Forgotten: {cards[0]['name']}, with their voice if it was kept."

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

    def last_said(self, limit: int) -> list[str]:
        """What the user said last, the newest first."""
        return [r["content"] for r in self.conn.execute(
            "SELECT content FROM conversations WHERE role='user' ORDER BY id DESC LIMIT ?", (limit,))]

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

    def pending_reminders(self, before: float = 1e12) -> list[dict]:
        cur = self.conn.execute(
            "SELECT id, text, due_ts FROM reminders WHERE done=0 AND due_ts<=? ORDER BY due_ts", (before,)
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
