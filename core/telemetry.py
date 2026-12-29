"""What JARVIS is doing, for the monitor (skills/monitor.py) and a day log.

    span = telemetry.start("get_weather", "tool", parent=turn, city="Pune")
    span.event("asking the backup service", level="warn")
    span.end("done")

A call puts a small record on a queue and returns (a few microseconds): it sits
on the reply path. One worker thread does the rest: the last 1,000 events and
the recent spans in memory, the day's log, and, only while someone listens (the
monitor is open), batches to them at most ten times a second.

The day log (data/telemetry/YYYY-MM-DD.jsonl, 14 days) is for looking back at
what ran and what failed. It never becomes a second copy of the user's emails,
documents or code: no results, no words from a build (private=True), no
attribute whose name starts with "_", and argument values only from
arguments(), which keeps harmless ones. It's written once open_log() is called
(Jarvis.start), so tests and scripts leave no trace."""

from __future__ import annotations

import datetime as dt
import itertools
import json
import queue
import threading
import time
from collections import deque
from contextlib import contextmanager
from pathlib import Path

KEEP_EVENTS = 1000
KEEP_SPANS = 3000
KEEP_DAYS = 14
BATCH_SECONDS = 0.1

# Arguments that say what a step was about without holding anyone's words.
_PLAIN = frozenset({"path", "name", "title", "folder", "city", "place", "app", "app_name", "job", "level",
                    "origin", "destination", "vehicle", "mode", "action", "language", "location"})
# Tools whose arguments are the user's own affairs, whatever they're called.
_PRIVATE = ("email", "calendar", "remember", "recall", "forget", "reminder", "task", "conversation", "my_day",
            "briefing", "note", "clipboard", "type_text")

_queue: queue.SimpleQueue = queue.SimpleQueue()
_ids = itertools.count(1)
_lock = threading.Lock()
_events: deque = deque(maxlen=KEEP_EVENTS)
_spans: dict[int, dict] = {}
_listeners: list = []
_waiting: list = []                 # records not yet sent to the listeners
_log = {"folder": None, "day": "", "file": None}
_worker: threading.Thread | None = None
_here = threading.local()
version = 0                         # goes up with every record: anything new to show?


def arguments(tool: str, given: dict | None) -> dict:
    """The arguments of a step that are fit to show and to log."""
    if any(word in tool for word in _PRIVATE):
        return {}
    return {k: str(v)[:80] for k, v in (given or {}).items() if k in _PLAIN and v not in (None, "")}


class Span:
    __slots__ = ("id", "trace")

    def __init__(self, sid: int, trace: int):
        self.id, self.trace = sid, trace

    def event(self, text: str, level: str = "info", private: bool = False) -> None:
        _put("event", self.id, {"text": text, "level": level, "at": time.time(), "private": private})

    def update(self, **attributes) -> None:
        _put("update", self.id, attributes)

    def end(self, status: str = "done", at: float | None = None, **attributes) -> None:
        _put("end", self.id, (status, at or time.time(), attributes))


def start(name: str, kind: str, parent: Span | None = None, at: float | None = None,
          about: dict | None = None, **attributes) -> Span:
    """`about`: more attributes, under any names (arguments() has a "name")."""
    sid = next(_ids)
    trace = parent.trace if parent is not None else sid
    _put("start", sid, {"what": "span", "id": sid, "trace": trace, "parent": parent.id if parent is not None else None,
                        "name": name, "kind": kind, "status": "running", "started": at or time.time(),
                        "ended": None, "attributes": {**(about or {}), **attributes}})
    return Span(sid, trace)


@contextmanager
def within(span: Span | None):
    """What this thread does now belongs to `span`: note() finds it."""
    before = getattr(_here, "span", None)
    _here.span = span
    try:
        yield span
    finally:
        _here.span = before


def note(text: str, level: str = "info") -> None:
    """An event on whatever this thread is doing; outside of that, nothing."""
    span = getattr(_here, "span", None)
    if span is not None:
        span.event(text, level)


def _put(*record) -> None:
    try:                            # on the reply path: never its problem
        _queue.put(record)
        if _worker is None:
            _begin()
    except Exception:
        pass


# ---------------------------------------------------------------- the worker
def _begin() -> None:
    global _worker
    with _lock:
        if _worker is None:
            _worker = threading.Thread(target=_loop, daemon=True, name="telemetry")
            _worker.start()


def _loop() -> None:
    sent = 0.0
    while True:
        wait = max(0.0, sent + BATCH_SECONDS - time.monotonic()) if _waiting else None
        try:
            record = _queue.get(timeout=wait)
        except queue.Empty:
            record = None
        if record is not None:
            if record[0] == "stop":
                record[1].set()
                return
            if record[0] == "flush":
                _flush_log()
                record[1].set()
            else:
                try:
                    _take(*record)
                except Exception:
                    pass
        if _waiting and time.monotonic() - sent >= BATCH_SECONDS:
            sent = time.monotonic()
            with _lock:
                batch, _waiting[:] = list(_waiting), []
                listeners = list(_listeners)
            for listener in listeners:
                try:
                    listener(batch)
                except Exception:
                    pass
        if _queue.empty():
            _flush_log()


def _take(kind: str, sid: int, data) -> None:
    global version
    version += 1
    with _lock:
        if kind == "start":
            _spans[sid] = record = data
            if len(_spans) > KEEP_SPANS:
                for old in [i for i, s in _spans.items() if s["ended"]][:KEEP_SPANS // 4]:
                    del _spans[old]
        else:
            span = _spans.get(sid)
            if span is None:
                return
            if kind == "event":
                record = {"what": "event", "span": sid, "trace": span["trace"], **data}
                _events.append(record)
            else:
                record = span
                if kind == "end":
                    span["status"], span["ended"], data = data
                span["attributes"].update(data)
        if _listeners:
            _waiting.append(json_copy(record))
    if kind == "end" or (kind == "event" and not data["private"]) or (kind == "start" and data["parent"] is None):
        _write(record)


def json_copy(record: dict) -> dict:
    return {**record, "attributes": dict(record["attributes"])} if "attributes" in record else dict(record)


# --------------------------------------------------------------- the day log
def open_log(folder) -> None:
    """Start the day log in `folder`; logs over two weeks old are removed."""
    folder = Path(folder)
    try:
        folder.mkdir(parents=True, exist_ok=True)
        oldest = (dt.date.today() - dt.timedelta(days=KEEP_DAYS)).isoformat()
        for f in folder.glob("????-??-??.jsonl"):
            if f.stem < oldest:
                f.unlink()
    except OSError as e:
        print(f"  [monitor] no day log: {e}")
        return
    flush()
    _log["folder"] = folder


def _write(record: dict) -> None:
    if _log["folder"] is None:
        return
    try:
        day = dt.date.today().isoformat()
        if day != _log["day"] or _log["file"] is None:
            if _log["file"]:
                _log["file"].close()
            _log["file"] = open(_log["folder"] / f"{day}.jsonl", "a", encoding="utf-8", newline="\n")
            _log["day"] = day
        kept = {k: v for k, v in record.items() if k not in ("what", "private")}
        if "attributes" in kept:
            kept["attributes"] = {k: v[:200] if isinstance(v, str) else v
                                  for k, v in kept["attributes"].items() if not k.startswith("_")}
        _log["file"].write(json.dumps(kept, ensure_ascii=False, default=str) + "\n")
    except (OSError, ValueError):
        pass


def _flush_log() -> None:
    try:
        if _log["file"]:
            _log["file"].flush()
    except (OSError, ValueError):
        pass


# ---------------------------------------------------------------- the readers
def recent(minutes: float = 30) -> list[dict]:
    """The spans that ran in the last `minutes` or still do, then the events."""
    since = time.time() - minutes * 60
    with _lock:
        live = {s["trace"] for s in _spans.values() if s["ended"] is None or s["ended"] >= since}
        spans = [json_copy(s) for s in _spans.values() if s["trace"] in live]
        return spans + [dict(e) for e in _events if e["at"] >= since]


def subscribe(listener):
    """Call `listener(batch)` with new and changed records; returns stop()."""
    with _lock:
        _listeners.append(listener)

    def stop() -> None:
        with _lock:
            if listener in _listeners:
                _listeners.remove(listener)
            if not _listeners:
                _waiting.clear()
    return stop


def flush(timeout: float = 5.0) -> None:
    """Wait until everything so far has been taken in."""
    if _worker is not None:
        done = threading.Event()
        _queue.put(("flush", done))
        done.wait(timeout)


def close() -> None:
    """Stop the worker, close the log, forget everything."""
    global _worker
    if _worker is not None:
        done = threading.Event()
        _queue.put(("stop", done))
        done.wait(5)
        _worker = None
    if _log["file"]:
        _log["file"].close()
    _log.update(folder=None, day="", file=None)
    with _lock:
        _events.clear()
        _spans.clear()
        _waiting.clear()
        _listeners.clear()
