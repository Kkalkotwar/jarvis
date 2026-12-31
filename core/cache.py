"""The cache (Phase 9, doc/specs/2026-12-17-cache-design.md).

Five layers, each where its time is spent:
  1. spoken lines from disk            core/voice_cache.py, Speaker.render
  2. recent lookup results kept         Cache.recent / keep, Brain._run_tool
  3. shortcuts for repeat lookups       Cache.shortcut_for / learn, Brain._think
  4. checked answers                    Cache.answer_for / papers_for, solve_carefully
  5. Google's prompt cache              the clock moves into the user message (brain.py)

One SQLite file, data/cache.db, separate from jarvis.db so clearing the
cache never touches memory. Latency is the rule: every layer keeps its index
in memory, nothing is read from the file on the reply path, and every write
goes through Store.write, which queues it for one writer thread (a file
written here costs ~20 ms more than it should: the security software).
Only lookups are ever cached or run ahead; nothing in safety.confirm_before.
"""

from __future__ import annotations

import inspect
import json
import queue
import re
import sqlite3
import threading
import time
from pathlib import Path


class Store:
    """data/cache.db behind one connection. Reads (`rows`) are for load
    time; writes are queued and done by one daemon thread, committed once per
    batch, so a caller never waits on the disk. A file that can't be opened
    (corrupt, locked, a read-only synced folder) leaves `ok` False and every
    call a quiet no-op: JARVIS then simply runs without the cache. A failed
    write is counted in `failed`, never raised."""

    def __init__(self, path: Path):
        self.path = Path(path)
        self.ok = False
        self.failed = 0
        self._conn = None
        self._lock = threading.Lock()
        self._queue: queue.Queue = queue.Queue()
        try:
            self.path.parent.mkdir(parents=True, exist_ok=True)
            conn = sqlite3.connect(str(self.path), check_same_thread=False, timeout=2.0)
            if conn.execute("PRAGMA quick_check").fetchone()[0] != "ok":
                raise sqlite3.DatabaseError("quick_check failed")
            conn.execute("PRAGMA journal_mode=WAL")
            conn.execute("CREATE TABLE IF NOT EXISTS stats "
                         "(name TEXT PRIMARY KEY, hits INTEGER, since REAL)")
            conn.commit()
            self._conn = conn
            self.ok = True
        except Exception as e:
            self.error = f"{type(e).__name__}: {e}"
            return
        threading.Thread(target=self._writer, daemon=True, name="cache-writer").start()

    def rows(self, sql: str, params=()) -> list[tuple]:
        if not self.ok:
            return []
        try:
            with self._lock:
                return [tuple(r) for r in self._conn.execute(sql, params).fetchall()]
        except Exception:
            return []

    def write(self, sql: str, params=()) -> None:
        if self.ok:
            self._queue.put((sql, tuple(params)))

    def bump(self, stat: str) -> None:
        """One more hit for a layer (stats: --setup, and the week's report)."""
        self.write("INSERT INTO stats(name, hits, since) VALUES (?, 1, ?) "
                   "ON CONFLICT(name) DO UPDATE SET hits = hits + 1", (stat, time.time()))

    def flush(self, timeout: float = 2.0) -> bool:
        """Wait until every queued write is done (tests, shutdown)."""
        if not self.ok:
            return True
        done = threading.Event()
        self._queue.put(done)
        return done.wait(timeout)

    def close(self) -> None:
        if not self.ok:
            return
        self.flush()
        self.ok = False
        self._queue.put(None)
        try:
            with self._lock:
                self._conn.close()
        except Exception:
            pass

    def _writer(self) -> None:
        while True:
            batch = [self._queue.get()]
            while True:
                try:
                    batch.append(self._queue.get_nowait())
                except queue.Empty:
                    break
            stop = False
            events = []
            with self._lock:
                for item in batch:
                    if item is None:
                        stop = True
                    elif isinstance(item, threading.Event):
                        events.append(item)
                    else:
                        try:
                            self._conn.execute(*item)
                        except Exception:
                            self.failed += 1
                try:
                    if not stop:
                        self._conn.commit()
                except Exception:
                    self.failed += 1
            for e in events:
                e.set()
            if stop:
                return


def open_store(cfg) -> Store | None:
    """The session's store, or None when the cache is off or unusable."""
    if not cfg.get("cache.enabled", True):
        return None
    store = Store(Path(cfg.data_dir) / "cache.db")
    if not store.ok:
        print(f"  cache         : off ({getattr(store, 'error', 'unusable')}); "
              f"python jarvis.py --clear-cache resets it")
        return None
    return store


# ----------------------------------------------------------------------
# Tidying requests and arguments
#
# Words that say nothing about WHAT is asked: articles, pronouns, question
# words, auxiliaries, fillers. Place, topic and time words ("pune",
# "cricket", "today", "tomorrow") are never in here: they decide the lookup.
STOP_WORDS = frozenset("""
a an the is are am was were be been what what's whats how how's hows my me i i'm
you your can could would will please tell hey okay ok so now right currently like
at in on of for about to do does did there any it its it's going give check show
let let's us just again and or with from up this that some much also
""".split())

_WORD = re.compile(r"\w+(?:'\w+)?")
_NUMBER = re.compile(r"-?\d+(?:[.,]\d+)*")


def content_words(text: str, name: str = "jarvis") -> frozenset[str]:
    """What a request is about: lower case, punctuation gone, a trailing 's
    dropped, STOP_WORDS and the assistant's name removed. Unicode words
    count, so Devanagari isn't an empty request."""
    words = set()
    for w in _WORD.findall((text or "").lower().replace("’", "'")):
        if w in STOP_WORDS:
            continue
        if w.endswith("'s"):
            w = w[:-2]
        if w and w != name.lower() and w not in STOP_WORDS:
            words.add(w)
    return frozenset(words)


def overlap(a: frozenset, b: frozenset) -> float:
    """Jaccard overlap; nothing to go on (an empty side) is 0."""
    if not a or not b:
        return 0.0
    return len(a & b) / len(a | b)


def numbers(text: str) -> tuple[str, ...]:
    """Every number in order: "1,255" is 1255, "3.50" is 3.5."""
    out = []
    for n in _NUMBER.findall(text or ""):
        if re.fullmatch(r"-?\d{1,3}(,\d{3})+(\.\d+)?", n):
            n = n.replace(",", "")
        n = n.replace(",", ".")
        if "." in n:
            n = n.rstrip("0").rstrip(".")
        out.append(n)
    return tuple(out)


def _tidy_value(v):
    if isinstance(v, bool) or v is None:
        return v
    if isinstance(v, float) and v.is_integer():
        return int(v)
    if isinstance(v, (int, float)):
        return v
    if isinstance(v, str):
        return " ".join(v.split()).lower()
    if isinstance(v, (list, tuple)):
        return [_tidy_value(x) for x in v]
    if isinstance(v, dict):
        return {str(k): _tidy_value(x) for k, x in v.items()}
    return str(v)


def args_key(name: str, args: dict, handler=None) -> str:
    """One key per lookup: the tool and its arguments with defaults filled
    in from the handler, text tidied (case, spaces), 1.0 read as 1."""
    full = {}
    if handler is not None:
        try:
            for p in inspect.signature(handler).parameters.values():
                if p.default is not inspect.Parameter.empty and p.kind in (
                        p.POSITIONAL_OR_KEYWORD, p.KEYWORD_ONLY):
                    full[p.name] = p.default
        except Exception:
            full = {}
    try:
        full.update(dict(args or {}))
    except Exception:
        full = {"args": str(args)}
    tidy = {str(k): _tidy_value(v) for k, v in full.items()}
    return json.dumps([name, tidy], sort_keys=True, default=str, ensure_ascii=False)


# What lookup tools say when they found nothing or broke (skills/web.py,
# skills/google_services.py). Never kept: a cached failure would hide the
# answer for the whole freshness window.
_FAILED = ("error", "couldn't", "could not", "nothing found", "no papers found",
           "no dictionary entry", "[only wikipedia answered", "say what",
           "google isn't signed in", "the google sign-in", "not run", "not done")


def looks_failed(result) -> bool:
    if result is None:
        return True
    text = str(result).strip()
    if not text:
        return True
    low = text.lower()
    return low.startswith(_FAILED) or "--google-signin" in low


def age_words(seconds: float) -> str:
    """How long ago, the way it's said: "just now", "6 minutes ago"."""
    s = max(0.0, float(seconds))
    if s < 60:
        return "just now"
    for size, unit in ((86400, "day"), (3600, "hour"), (60, "minute")):
        if s >= size:
            n = int(s // size)
            return f"{n} {unit}{'' if n == 1 else 's'} ago"
    return "just now"


# ----------------------------------------------------------------------
# Layers 2-4

# A change JARVIS makes drops the cached lookups it made stale: "what's on
# today" must never miss the meeting just added.
INVALIDATES = {
    "create_calendar_event": ("get_calendar_events",),
    "update_calendar_event": ("get_calendar_events",),
    "delete_calendar_event": ("get_calendar_events",),
}

# Layer 3: the lookups a request can trigger before the model asks. Only
# lookups (nothing here changes anything), and only ones the user repeats.
SHORTCUT_TOOLS = frozenset({"system_status", "get_weather", "get_news", "check_claude_jobs",
                            "claude_usage", "list_reminders", "list_tasks",
                            "get_calendar_events"})
# Tools whose arguments name a place or topic: their shortcuts need the same
# content words, never just most of them ("weather in Mumbai" is not Pune's).
PLACE_ARGS = {"get_weather": "location", "get_news": "topic", "get_calendar_events": "query"}
SHORTCUTS_MAX = 2000
ANSWERS_MAX = 500
# A problem asked again this soon after its answer was given is a re-check
# ("that's wrong, work it out again"), not a repeat: worked out afresh.
RECHECK_SECONDS = 30 * 60


def _answer_words(text: str) -> frozenset[str]:
    """A problem's or question's words, without its numbers (compared on
    their own, exactly) or stray letters ("2x10" and "2 x 10" alike)."""
    return frozenset(w for w in content_words(text)
                     if len(w) > 1 and not any(c.isdigit() for c in w))


_OPERATORS = set("+*/^=<>()[]{}|!×÷−·√π∫∑²³'")


def _skeleton(text: str) -> tuple[str, ...]:
    """A problem's maths in order: operators and single-letter variables.
    "x^2 - 5x + 6" and "x^2 + 5x + 6" share every word and number; this
    tells them apart (the review's C1). A hyphen or apostrophe inside a word
    ("L-trominoes", "what's") is spelling, not maths."""
    t = (text or "").lower()
    out = []
    for i, ch in enumerate(t):
        before = t[i - 1] if i else " "
        after = t[i + 1] if i + 1 < len(t) else " "
        if ch in "-'":
            if before.isalpha() and after.isalpha():
                continue
            out.append("-" if ch == "-" else "'")
        elif ch in _OPERATORS:
            out.append(ch)
        elif ch.isalpha() and not before.isalpha() and not after.isalpha():
            out.append(ch)
    return tuple(out)

# Kept fresh in the background while JARVIS runs (cache.refresh): lookups
# the user makes most days, one request each per freshness period.
REFRESH = (("get_weather", {"location": ""}),
           ("get_calendar_events", {"days_ahead": 1, "query": ""}))


class Cache:
    """Layers 2-4 for one session. In-memory indexes over data/cache.db;
    every write queued through the Store. `turn` says what the cache did in
    the turn in progress (Brain.timing["cache"], the [timing] line)."""

    def __init__(self, cfg, store: Store):
        self.cfg = cfg
        self.store = store
        self.clock = time.time
        self.stats: dict[str, int] = {}
        self.turn: dict = {}
        self.start_turn()
        self.look_now = threading.Event()        # something kept fresh was changed: read it again
        self._lock = threading.Lock()
        self._results: dict[str, list] = {}       # key -> [tool, result, at]
        location = str(cfg.get("user.location") or "")
        self._home = {f for f in (" ".join(location.split()).lower(),
                                  " ".join(location.split(",")[0].split()).lower()) if f}
        store.write("CREATE TABLE IF NOT EXISTS results "
                    "(key TEXT PRIMARY KEY, tool TEXT, result TEXT, at REAL)")
        store.flush()
        longest = max([float(v or 0) for v in (cfg.get("cache.fresh_minutes") or {}).values()] or [0])
        cutoff = self.clock() - longest * 60
        store.write("DELETE FROM results WHERE at < ?", (cutoff,))
        for key, tool, result, at in store.rows("SELECT key, tool, result, at FROM results"):
            if at >= cutoff:
                self._results[key] = [tool, result, at]
        # Layer 3: (content words, tool, argument key) -> [call args, count, last]
        self._shortcuts: dict[tuple, list] = {}
        store.write("CREATE TABLE IF NOT EXISTS shortcuts (words TEXT, tool TEXT, akey TEXT, "
                    "call TEXT, count INTEGER, last REAL, PRIMARY KEY (words, tool, akey))")
        store.flush()
        for words, tool, akey, call, count, last in store.rows(
                "SELECT words, tool, akey, call, count, last FROM shortcuts"):
            try:
                self._shortcuts[(frozenset(json.loads(words)), tool, akey)] = [
                    json.loads(call), count, last]
            except Exception:
                continue
        # Layer 4: id -> answer record (maths answers and paper searches)
        self._answers: dict[int, dict] = {}
        self.last_answer_id: int | None = None
        store.write("CREATE TABLE IF NOT EXISTS answers (id INTEGER PRIMARY KEY, kind TEXT, "
                    "question TEXT, words TEXT, numbers TEXT, mode TEXT, answer TEXT, "
                    "links TEXT, model TEXT, at REAL, last_used REAL)")
        store.flush()
        for row in store.rows("SELECT id, kind, question, words, numbers, mode, answer, links, "
                              "model, at, last_used FROM answers"):
            try:
                i, kind, question, words, nums, mode, answer, links, model, at, last = row
                self._answers[i] = {"kind": kind, "question": question,
                                    "words": frozenset(json.loads(words)),
                                    "numbers": tuple(json.loads(nums)), "mode": mode,
                                    "answer": answer, "links": json.loads(links or "[]"),
                                    "model": model, "at": at, "last_used": last}
            except Exception:
                continue

    def start_turn(self) -> None:
        self.turn = {"tools": [], "shortcut": None, "answer": None}

    def count(self, stat: str) -> None:
        self.stats[stat] = self.stats.get(stat, 0) + 1
        self.store.bump(stat)

    # -- layer 2: recent results ---------------------------------------
    def fresh_minutes(self, name: str) -> float:
        """How long a result of this tool stays usable; 0: never kept
        (not a listed lookup, a gated tool, or layer 2 switched off)."""
        if not self.cfg.get("cache.results", True) or self.cfg.needs_confirmation(name):
            return 0.0
        try:
            return float((self.cfg.get("cache.fresh_minutes") or {}).get(name, 0) or 0)
        except (TypeError, ValueError):
            return 0.0

    def _key(self, name: str, args: dict, handler) -> str:
        args = dict(args or {})
        if name == "get_weather":
            # The home city named is the same lookup as no place named: the
            # tool answers both alike, and the refresh keeps the blank one.
            place = " ".join(str(args.get("location", "") or "").split()).lower()
            if place in self._home:
                args["location"] = ""
        return args_key(name, args, handler)

    def lookup(self, name: str, args: dict, handler) -> str:
        """The key of this lookup, here and in Registry.kept."""
        return self._key(name, args, handler)

    def recent(self, name: str, args: dict, handler) -> tuple[str, float] | None:
        """A result still fresh enough, and its age in seconds; or None."""
        minutes = self.fresh_minutes(name)
        if not minutes:
            return None
        key = self._key(name, args, handler)
        with self._lock:
            entry = self._results.get(key)
            if entry is None:
                return None
            age = self.clock() - entry[2]
            if age > minutes * 60:
                self._results.pop(key, None)
                self.store.write("DELETE FROM results WHERE key = ?", (key,))
                return None
        return entry[1], max(0.0, age)

    def keep(self, name: str, args: dict, handler, result) -> None:
        if not self.fresh_minutes(name) or looks_failed(result):
            return
        if not isinstance(result, str):
            result = json.dumps(result, ensure_ascii=False, default=str)
        key = self._key(name, args, handler)
        now = self.clock()
        with self._lock:
            self._results[key] = [name, result, now]
        self.store.write("INSERT OR REPLACE INTO results(key, tool, result, at) "
                         "VALUES (?, ?, ?, ?)", (key, name, result, now))

    def forget_tool(self, name: str) -> None:
        with self._lock:
            for key in [k for k, e in self._results.items() if e[0] == name]:
                self._results.pop(key, None)
        self.store.write("DELETE FROM results WHERE tool = ?", (name,))
        if any(name == tool for tool, _ in REFRESH):
            self.look_now.set()

    # -- layer 3: shortcuts --------------------------------------------
    def _matches(self, stored: frozenset, tool: str, words: frozenset) -> bool:
        if not words or not stored:
            return False
        if stored == words:
            return True
        return (tool not in PLACE_ARGS
                and overlap(stored, words) >= float(self.cfg.get("cache.shortcut_match", 0.8)))

    @staticmethod
    def _row(words: frozenset) -> str:
        return json.dumps(sorted(words), ensure_ascii=False)

    def learn(self, request: str, name: str, args: dict) -> None:
        """The model's own choice: this request needed this lookup."""
        words = content_words(request)
        if name not in SHORTCUT_TOOLS or not words:
            return
        args = dict(args or {})
        ident = (words, name, args_key(name, args))
        now = self.clock()
        with self._lock:
            entry = self._shortcuts.get(ident)
            if entry is None:
                entry = self._shortcuts[ident] = [args, 0, now]
            entry[1] += 1
            entry[2] = now
            count = entry[1]
            stale = []
            if len(self._shortcuts) > SHORTCUTS_MAX:
                stale = sorted(self._shortcuts, key=lambda k: self._shortcuts[k][2])[
                    :SHORTCUTS_MAX // 10]
                for k in stale:
                    self._shortcuts.pop(k, None)
        self.store.write("INSERT OR REPLACE INTO shortcuts(words, tool, akey, call, count, last) "
                         "VALUES (?, ?, ?, ?, ?, ?)",
                         (self._row(words), name, ident[2],
                          json.dumps(args, ensure_ascii=False, default=str), count, now))
        for w, tool, akey in stale:
            self.store.write("DELETE FROM shortcuts WHERE words = ? AND tool = ? AND akey = ?",
                             (self._row(w), tool, akey))

    def shortcut_for(self, request: str, usable) -> tuple[str, dict] | None:
        """The lookup this request has needed at least twice before, if the
        tool can run now (`usable(name)`): same content words, or (no place
        or topic in the tool's arguments) overlap of cache.shortcut_match."""
        if not self.cfg.get("cache.shortcuts", True):
            return None
        words = content_words(request)
        if not words:
            return None
        best = None
        with self._lock:
            for (stored, tool, _akey), (call, count, last) in self._shortcuts.items():
                if (count < 2 or tool not in SHORTCUT_TOOLS
                        or not self._matches(stored, tool, words)):
                    continue
                if best is None or (count, last) > (best[2], best[3]):
                    best = (tool, call, count, last)
        if best is None or not usable(best[0]):
            return None
        return best[0], dict(best[1])

    def forget_shortcut(self, request: str) -> None:
        """A shortcut the model didn't trust (it asked for a lookup anyway)."""
        words = content_words(request)
        with self._lock:
            gone = [k for k in self._shortcuts if self._matches(k[0], k[1], words)]
            for k in gone:
                self._shortcuts.pop(k, None)
        for w, tool, akey in gone:
            self.store.write("DELETE FROM shortcuts WHERE words = ? AND tool = ? AND akey = ?",
                             (self._row(w), tool, akey))

    # -- layer 4: checked answers ---------------------------------------
    def _answers_on(self) -> bool:
        return bool(self.cfg.get("cache.answers", True))

    def _best_answer(self, kind: str, words: frozenset, bar: float, nums=None, mode=None,
                     max_age: float | None = None, skeleton=None):
        best, best_score = None, 0.0
        now = self.clock()
        for i, a in self._answers.items():
            if a["kind"] != kind or (mode is not None and a["mode"] != mode):
                continue
            if nums is not None and a["numbers"] != nums:
                continue
            if skeleton is not None and _skeleton(a["question"]) != skeleton:
                continue
            if max_age is not None and now - a["at"] > max_age:
                continue
            score = overlap(a["words"], words)
            if score >= bar and score > best_score:
                best, best_score = i, score
        return best

    def _store_answer(self, kind: str, question: str, mode: str, answer: str,
                      links: list[str], model: str, replace: int | None) -> None:
        now = self.clock()
        with self._lock:
            if replace is not None:
                self._answers.pop(replace, None)
                self.store.write("DELETE FROM answers WHERE id = ?", (replace,))
            i = max(self._answers, default=0) + 1
            words = _answer_words(question) if kind == "maths" else content_words(question)
            nums = numbers(question) if kind == "maths" else ()
            self._answers[i] = {"kind": kind, "question": question, "words": words,
                                "numbers": nums, "mode": mode, "answer": answer,
                                "links": list(links), "model": model, "at": now,
                                "last_used": now}
            self.last_answer_id = i
            stale = []
            if len(self._answers) > ANSWERS_MAX:
                stale = sorted(self._answers, key=lambda k: self._answers[k]["last_used"])[
                    :len(self._answers) - ANSWERS_MAX]
                for k in stale:
                    self._answers.pop(k, None)
        self.store.write(
            "INSERT OR REPLACE INTO answers(id, kind, question, words, numbers, mode, answer, "
            "links, model, at, last_used) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
            (i, kind, question, json.dumps(sorted(words), ensure_ascii=False),
             json.dumps(list(nums)), mode, answer, json.dumps(list(links)), model, now, now))
        for k in stale:
            self.store.write("DELETE FROM answers WHERE id = ?", (k,))

    def _used(self, i: int) -> None:
        now = self.clock()
        self._answers[i]["last_used"] = now
        self.last_answer_id = i
        self.store.write("UPDATE answers SET last_used = ? WHERE id = ?", (now, i))

    def answer_for(self, problem: str, mode: str) -> str | None:
        """solve_carefully's answer to this problem, worked out before: the
        same mode, exactly the same numbers, and the model's wording of it
        (tidied) overlapping by cache.shortcut_match. Maths doesn't go stale."""
        if not self._answers_on():
            return None
        words = _answer_words(problem)
        if not words:
            return None
        with self._lock:
            i = self._best_answer("maths", words, float(self.cfg.get("cache.shortcut_match", 0.8)),
                                  nums=numbers(problem), mode=mode, skeleton=_skeleton(problem))
            if i is None or self.clock() - self._answers[i]["last_used"] < RECHECK_SECONDS:
                return None
            self._used(i)
            answer = self._answers[i]["answer"]
        self.turn["answer"] = "maths"
        self.count("answers")
        return answer

    def keep_answer(self, problem: str, mode: str, answer: str, model: str = "") -> None:
        if not self._answers_on() or not (answer or "").strip() or not _answer_words(problem):
            return
        with self._lock:
            old = self._best_answer("maths", _answer_words(problem),
                                    float(self.cfg.get("cache.shortcut_match", 0.8)),
                                    nums=numbers(problem), mode=mode,
                                    skeleton=_skeleton(problem))
        self._store_answer("maths", problem, mode, answer.strip(), [], model, old)

    def papers_for(self, request: str) -> dict | None:
        """An earlier paper search's answer to a similar question, at most
        cache.answers_days old: offered to the model, which decides."""
        if not self._answers_on():
            return None
        words = content_words(request)
        if not words:
            return None
        days = float(self.cfg.get("cache.answers_days", 7))
        with self._lock:
            i = self._best_answer("papers", words, float(self.cfg.get("cache.papers_match", 0.6)),
                                  max_age=days * 86400)
            if i is None:
                return None
            self._used(i)
            a = self._answers[i]
            found = {"reply": a["answer"], "links": list(a["links"]),
                     "age": max(0.0, self.clock() - a["at"])}
        self.turn["answer"] = "papers"
        self.count("papers")
        return found

    def keep_papers(self, request: str, reply: str, links: list[str]) -> None:
        if not self._answers_on() or not (reply or "").strip() or not content_words(request):
            return
        with self._lock:
            old = self._best_answer("papers", content_words(request),
                                    float(self.cfg.get("cache.papers_match", 0.6)))
        self._store_answer("papers", request, "", reply.strip(), links[:5], "", old)

    def drop_answer(self, problem: str = "") -> str:
        """drop_checked_answer: blank is the answer last given or kept."""
        with self._lock:
            if (problem or "").strip():
                words = content_words(problem) | _answer_words(problem)
                scored = [(overlap(a["words"], words), i) for i, a in self._answers.items()]
                scored = [s for s in scored if s[0] > 0]
                i = max(scored)[1] if scored else None
            else:
                i = self.last_answer_id if self.last_answer_id in self._answers else None
            if i is None:
                return "There was no stored answer matching that, so nothing was forgotten."
            gone = self._answers.pop(i)
            if self.last_answer_id == i:
                self.last_answer_id = None
        self.store.write("DELETE FROM answers WHERE id = ?", (i,))
        return (f"Forgotten: the stored answer to '{gone['question'][:100]}'. "
                f"It won't be used again.")

    def refresh_once(self, registry, first: bool = False) -> list[str]:
        """Home weather and today's calendar, when missing or within a
        minute of going stale. Returns the tools refreshed. `first` in this
        session: also when only the words are left from the last one (the
        window's home view needs the numbers)."""
        done = []
        if not self.cfg.get("cache.refresh", True):
            return done
        for name, args in REFRESH:
            tool = registry.get(name)
            minutes = self.fresh_minutes(name)
            if tool is None or not minutes:
                continue
            handler = tool.get("handler")
            key = self._key(name, args, handler)
            with self._lock:
                entry = self._results.get(key)
            if (entry is not None and self.clock() - entry[2] < minutes * 60 - 60
                    and not (first and not registry.kept(key))):
                continue
            try:
                with registry.watching(name, key, quiet=True):      # its panel is kept, not put up
                    result = handler(**args)
            except Exception:
                continue
            if not looks_failed(result):
                self.keep(name, args, handler, result)
                done.append(name)
        return done

    def start_refresh(self, registry, running) -> threading.Thread:
        def loop() -> None:
            first = True
            while running():
                try:
                    self.refresh_once(registry, first)
                except Exception:
                    pass
                first = False
                for _ in range(60):
                    if not running():
                        return
                    time.sleep(1)           # also what Google needs to show a change
                    if self.look_now.is_set():
                        self.look_now.clear()
                        break
        t = threading.Thread(target=loop, daemon=True, name="cache-refresh")
        t.start()
        return t


# ----------------------------------------------------------------------
# Seeing it work

def cache_note(turn: dict | None, voice_hits: int, cached_tokens: int | None) -> str:
    """The [timing] line's account of what the cache did this turn."""
    parts = []
    if voice_hits:
        parts.append(f"voice {voice_hits}")
    for name, age in (turn or {}).get("tools") or []:
        parts.append(f"{name} {int(age // 60)} min old" if age >= 60 else f"{name} <1 min old")
    shortcut = (turn or {}).get("shortcut")
    if shortcut:
        parts.append(f"shortcut {shortcut['tool']} {shortcut['seconds']:.1f}s" if shortcut["used"]
                     else f"shortcut {shortcut['tool']} too slow ({shortcut['seconds']:.1f}s)")
    answer = (turn or {}).get("answer")
    if answer:
        parts.append("checked answer" if answer == "maths" else "earlier paper answer")
    if cached_tokens is not None:
        parts.append(f"prompt cached {cached_tokens:,} tokens")
    return ("cache: " + " · ".join(parts)) if parts else ""


def report(cfg, store: Store | None = None) -> list[str]:
    """--setup: each layer's size and how often it has been used."""
    own = store is None
    if own:
        path = Path(cfg.data_dir) / "cache.db"
        if not path.exists():
            return ["nothing cached yet (it fills as JARVIS is used)"]
        store = Store(path)
        if not store.ok:
            return [f"the cache file can't be read ({getattr(store, 'error', '?')}): "
                    f"python jarvis.py --clear-cache"]

    def one(sql: str, default=0):
        rows = store.rows(sql)
        return rows[0][0] if rows and rows[0][0] is not None else default

    try:
        hits = dict(store.rows("SELECT name, hits FROM stats"))
        since = one("SELECT MIN(since) FROM stats", None)
        clips = one("SELECT COUNT(*) FROM clips")
        folder = Path(cfg.data_dir) / "voice_cache"
        mb = (sum(f.stat().st_size for f in folder.iterdir()) / 1e6) if folder.is_dir() else 0.0
        results = one("SELECT COUNT(*) FROM results")
        learned = one("SELECT COUNT(*) FROM shortcuts")
        ready = one("SELECT COUNT(*) FROM shortcuts WHERE count >= 2")
        maths = one("SELECT COUNT(*) FROM answers WHERE kind = 'maths'")
        papers = one("SELECT COUNT(*) FROM answers WHERE kind = 'papers'")
    except Exception as e:
        return [f"the cache file can't be read ({e}): python jarvis.py --clear-cache"]
    finally:
        if own:
            store.close()
    on = lambda key: "" if cfg.get(f"cache.{key}", True) else " (switched off)"  # noqa: E731
    lines = [
        f"1 spoken lines: {clips} clip{'' if clips == 1 else 's'} kept ({mb:.1f} MB), "
        f"{hits.get('voice', 0)} played from disk{on('voice')}",
        f"2 recent results: {results} kept, {hits.get('results', 0)} used{on('results')}",
        f"3 shortcuts: {learned} learned, {ready} ready, {hits.get('shortcuts', 0)} used, "
        f"{hits.get('shortcut_miss', 0)} dropped by the model{on('shortcuts')}",
        f"4 checked answers: {maths} maths, {papers} paper search"
        f"{'' if papers == 1 else 'es'}, {hits.get('answers', 0) + hits.get('papers', 0)} used"
        f"{on('answers')}",
        f"5 Google's prompt cache: "
        f"{'on (the time rides in each message)' if cfg.get('cache.clock_in_message', True) else 'off'}",
    ]
    if since:
        lines.append(f"counting since {time.strftime('%d %b %Y', time.localtime(since))}")
    return lines


def clear(data_dir: Path) -> str:
    """--clear-cache: empties data/cache.db and data/voice_cache/. Never
    touches jarvis.db (memory, conversations, reminders)."""
    data_dir = Path(data_dir)
    problems = []
    for name in ("cache.db", "cache.db-wal", "cache.db-shm"):
        try:
            (data_dir / name).unlink(missing_ok=True)
        except Exception as e:
            problems.append(f"{name}: {e}")
    clips = 0
    folder = data_dir / "voice_cache"
    if folder.is_dir():
        for f in folder.iterdir():
            try:
                f.unlink()
                clips += 1
            except Exception as e:
                problems.append(f"{f.name}: {e}")
    said = f"Cache cleared: stored results, shortcuts and answers, and {clips} voice clip" \
           f"{'' if clips == 1 else 's'}. Memory is untouched."
    if problems:
        said += " Couldn't remove: " + "; ".join(problems[:5])
    return said
