"""A glass panel in JARVIS's window for every answer (Phase 14). A tool hands over
what it found (`registry.show(kind, data)`), beside the words it returns; no model
writes a panel, so it costs no tokens and nothing on it is made up.

`panel()` checks and shortens the data, `from_text()` reads it out of results that
are lists or definitions anyway, `Shelf` knows which panels are open, and
`asked()` understands "close that" and "make the map bigger" without the model.
The page only draws what the shelf says (ui/jarvis/cards.js)."""
from __future__ import annotations

import math
import re
import threading
import time
from pathlib import Path
from urllib.parse import urlparse

from core import mindmap

STAYS = 120.0               # seconds after the answer; pages and routes stay until closed
POINTS, LINES, ITEMS = 240, 6, 8
CLOSED = 8                  # how many closed ones can be brought back
WIDE = ("chart", "picture", "camera", "page", "route")
# Parts of the brain whose panels a guest must not see (core/guests.py)
PRIVATE = {"memory", "calendar", "mail", "files", "documents", "data", "people", "eyes", "builds"}


def _cut(value, limit: int) -> str:
    text = " ".join(str(value if value is not None else "").split())
    return text if len(text) <= limit else text[: limit - 1].rstrip() + "…"


def _number(value) -> float | None:
    try:
        value = float(value)
    except (TypeError, ValueError):
        return None
    return value if math.isfinite(value) else None


def _whole(value) -> int | None:
    value = _number(value)
    return None if value is None else math.floor(value + 0.5)


# ----------------------------------------------------------------------
# what each kind holds
# ----------------------------------------------------------------------
def _weather(d: dict) -> dict | None:
    if _number(d.get("now")) is None or not d.get("place"):
        return None
    hours = [{"at": _cut(h.get("at"), 5), "temp": _whole(h.get("temp")), "rain": _whole(h.get("rain")) or 0}
             for h in (d.get("hours") or [])[:12] if _number(h.get("temp")) is not None]
    return {"title": _cut(str(d["place"]).split(",")[0], 40), "about": _cut(d.get("about"), 60), "hours": hours,
            **{k: _whole(d.get(k)) for k in ("now", "feels", "min", "max", "humidity", "wind")},
            **{k: _cut(d.get(k), 12).lstrip("0") for k in ("sunrise", "sunset")}}


def _list(d: dict) -> dict | None:
    items = [i for i in d.get("items") or [] if str(i.get("text") or "").strip()]
    return {"title": _cut(d.get("title"), 60), "more": max(0, len(items) - ITEMS),
            "items": [{"when": _cut(i.get("when"), 60), "text": _cut(i["text"], 140), "note": _cut(i.get("note"), 100),
                       "state": i.get("state") if i.get("state") in ("done", "late") else ""} for i in items[:ITEMS]]} if items else None


def _text(d: dict) -> dict | None:
    text = re.sub(r"\n{3,}", "\n\n", str(d.get("text") or "")).strip()
    return {"title": _cut(d.get("title"), 80), "text": text[:4000] + ("…" if len(text) > 4000 else "")} if text else None


def _sources(d: dict) -> dict | None:
    items = [{"title": _cut(i.get("title"), 120), "from": _cut(i.get("from"), 40), "date": _cut(i.get("date"), 20),
              "note": _cut(i.get("note"), 220), "url": str(i.get("url") or "") if re.match(r"https?://", str(i.get("url") or "")) else ""}
             for i in (d.get("items") or [])[:LINES] if i.get("title")]
    return {"title": _cut(d.get("title"), 80), "items": items} if items else None


def _chart(d: dict) -> dict | None:
    series = {str(k): [_number(v) for v in vals] for k, vals in list((d.get("series") or {}).items())[:LINES]}
    kind, longest = str(d.get("type") or "line").lower(), max(map(len, series.values()), default=0)
    if not longest or not any(v is not None for vals in series.values() for v in vals):
        return None
    if kind in ("hist", "histogram"):
        kind, x, series = "bar", *_binned(series)
    else:
        x = list(d.get("x") or range(1, longest + 1))[:longest]
        if longest > POINTS:                # evenly, keeping both ends
            at = sorted({round(i * (longest - 1) / (POINTS - 1)) for i in range(POINTS)})
            x = [x[i] for i in at if i < len(x)]
            series = {k: [vals[i] for i in at if i < len(vals)] for k, vals in series.items()}
    plain = [v if isinstance(v, (int, float)) and _number(v) is not None else _cut(v, 24) for v in x]
    return {"title": _cut(d.get("title"), 80), "type": kind, "x": plain, "xlabel": _cut(d.get("xlabel"), 40),
            "ylabel": _cut(d.get("ylabel"), 40), "series": [{"name": _cut(k, 30), "values": v} for k, v in series.items()]}


def _binned(series: dict) -> tuple[list, dict]:
    known = {k: [v for v in vals if v is not None] for k, vals in series.items()}
    every = [v for vals in known.values() for v in vals]
    low, high = min(every), max(every)
    n = min(24, max(4, round(math.sqrt(max(map(len, known.values())))))) if high > low else 1
    step = (high - low) / n or 1
    counts = {k: [0.0] * n for k in known}
    for k, vals in known.items():
        for v in vals:
            counts[k][min(n - 1, int((v - low) / step))] += 1
    return [f"{low + i * step:.3g}" for i in range(n)], counts


def _picture(d: dict) -> dict | None:
    path = Path(str(d.get("path") or ""))
    return {"title": _cut(d.get("title"), 80), "src": path.resolve().as_uri()} if path.is_file() else None


def _page(d: dict) -> dict | None:
    shown = _picture(d)
    return shown and {**shown, "id": str(d.get("id") or ""), "src": f"{shown['src']}?v={d.get('id') or time.time_ns()}"}


def _person(d: dict) -> dict | None:
    lines = [_cut(x, 160) for x in d.get("lines") or [] if str(x).strip()][:ITEMS]
    return {"title": _cut(d.get("title"), 60), "about": _cut(d.get("about"), 60), "lines": lines} if d.get("title") else None


KINDS = {"weather": _weather, "list": _list, "text": _text, "sources": _sources, "chart": _chart, "picture": _picture,
         "camera": _picture, "page": _page, "route": _page, "person": _person}


def panel(kind: str, data) -> dict | None:
    """What the page draws, checked and shortened; None: nothing worth a panel."""
    try:
        made = KINDS[kind](data) if kind in KINDS and isinstance(data, dict) else None
    except (TypeError, ValueError, AttributeError, KeyError, OSError):
        return None
    return made and {"kind": kind, **made}


# ----------------------------------------------------------------------
# results that are lists or definitions already (also when they come from the cache)
# ----------------------------------------------------------------------
_HEAD = re.compile(r"^(?P<title>.+?) \((?P<date>[^()]{3,40})\)(?P<rest>, .+)?$")


def from_text(tool: str, args: dict, result: str) -> tuple[str, dict] | None:
    if tool in ("web_search", "get_news", "search_papers"):
        items = []
        for block in str(result).split("\n\n"):
            lines = [x.strip() for x in block.strip().splitlines() if x.strip()]
            if len(lines) < 2 or not re.match(r"https?://\S+$", lines[-1]):
                continue
            head = _HEAD.match(lines[0])
            title, date, rest = (head["title"], head["date"], (head["rest"] or "").strip(", ")) if head else (lines[0], "", "")
            items.append({"title": title, "date": date, "url": lines[-1], "from": urlparse(lines[-1]).netloc.removeprefix("www."),
                          "note": " ".join(filter(None, [rest and rest + ".", *lines[1:-1]]))})
        about = args.get("query") or args.get("topic") or {"get_news": "News"}.get(tool, "What I found")
        return ("sources", {"title": about, "items": items}) if items else None
    if tool == "define_word":
        word, _, rest = str(result).partition("\n")
        return ("text", {"title": word, "text": re.sub(r"(?m)^- ", "", rest)}) if rest.strip().startswith("- ") else None
    if tool == "solve_carefully" and len(result) > 200:
        return "text", {"title": "How I worked it out", "text": result}
    return None


# ----------------------------------------------------------------------
# which panels are open
# ----------------------------------------------------------------------
_CALLED = {"weather": "weather|forecast|temperature", "route": "map|route|directions", "sources": "search|results?|sources?|news|papers?|headlines",
           "chart": "chart|graph|plot", "picture": "picture|image|photo|chart", "camera": "camera|picture", "page": "page|display|dashboard|screen",
           "text": "text|definition|meaning|answer|working|email|mail", "person": "person|card", "list": "list"}
_TITLED = {"calendar": "meetings?|events?|schedule|calendar", "email": "mails?|emails?|inbox", "tasks": "tasks?|to ?dos?", "reminders": "reminders?"}


class Shelf:
    """The panels on the window, the newest last, and the last few closed. Any
    thread may ask; `version` goes up whenever the page has something to draw."""

    def __init__(self, clock=time.monotonic):
        self._clock, self._lock = clock, threading.RLock()
        self._open: list[dict] = []
        self._closed: list[dict] = []
        self.version = 0

    def add(self, made: dict, key: str = "", private: bool = False) -> str:
        key = key or f"{made['kind']}:{made['title']}".lower()
        with self._lock:
            before = next((p for p in self._open if p["key"] == key), None)
            self._open = [p for p in self._open if p is not before]
            self._closed = [p for p in self._closed if p["key"] != key]
            self._put({"key": key, "made": made, "private": private, "pinned": bool(before and before["pinned"]),
                       "size": before["size"] if before else int(made["kind"] in WIDE)})
        return key

    def _put(self, p: dict) -> None:
        p.update(until=self._clock() + STAYS, fresh=True, came=self._clock())
        self._open.append(p)
        self.version += 1

    def _drop(self, gone: list[dict], keep: bool = True) -> None:
        if gone:
            self._open = [p for p in self._open if p not in gone]
            self._closed = (self._closed + (gone if keep else []))[-CLOSED:]
            self.version += 1

    def turn(self) -> None:
        """A new request: the panels so far belong to an earlier answer."""
        with self._lock:
            for p in self._open:
                p["fresh"] = False

    def tick(self, speaking: bool) -> None:
        """The two minutes count from the end of the answer."""
        now = self._clock()
        with self._lock:
            for p in self._open:
                if speaking and p["fresh"]:
                    p["until"] = now + STAYS
            self._drop([p for p in self._open if now >= p["until"] and not p["pinned"]
                        and (p["private"] or p["made"]["kind"] not in ("page", "route"))])

    def used(self, key: str) -> None:
        """The pointer is on it: not now."""
        with self._lock:
            for p in self._open:
                if p["key"] == key:
                    p["until"] = self._clock() + STAYS

    def guest(self) -> None:
        """Somebody else is in the conversation: nothing private stays."""
        with self._lock:
            self._drop([p for p in self._open if p["private"]])

    def find(self, words: str, among: list[dict]) -> dict | None:
        if not words:
            return among[-1] if among else None
        for p in reversed(among):
            title = p["made"]["title"].lower()
            named = [_CALLED[p["made"]["kind"]], *(names for t, names in _TITLED.items() if t in title)]
            if any(re.fullmatch(rf"(?:{n})", words) for n in named) or words in title and len(words) > 3:
                return p
        return None

    def do(self, what: str, words: str = "") -> dict | None:
        """close, keep, bigger, smaller, back. The panel it was done to, or None."""
        with self._lock:
            if what == "close" and words == "everything":
                gone = list(self._open)
                self._drop(gone)
                return gone[-1] if gone else None
            p = self.find(words, self._closed if what == "back" else self._open)
            if p is None and what == "back" and words:      # still there, unseen in the small card
                p = self.find(words, self._open)
            if p is None:
                return None
            if what == "close":
                self._drop([p])
            elif what == "back":
                self._closed = [c for c in self._closed if c is not p]
                self._open = [o for o in self._open if o is not p]
                self._put(p)
            else:
                if what == "keep":
                    p["pinned"] = True
                else:
                    p["size"] = min(2, max(0, p["size"] + (1 if what == "bigger" else -1)))
                    self._open.remove(p)            # the one that's looked at now
                    self._open.append(p)
                p["until"] = self._clock() + STAYS
                self.version += 1
            return p

    def press(self, key: str, what: str) -> None:
        """The buttons on a panel (called by the page)."""
        with self._lock:
            p = next((p for p in self._open if p["key"] == key), None)
            if p is None:
                return
            if what == "close":
                self._drop([p])
            elif what == "keep":
                p["pinned"] = not p["pinned"]
                p["until"] = self._clock() + STAYS
                self.version += 1
            elif what in ("bigger", "smaller"):
                p["size"] = min(2, max(0, p["size"] + (1 if what == "bigger" else -1)))
                self.version += 1
            elif what == "front":
                self._open.remove(p)
                self._put(p)

    def remove(self, key: str) -> None:
        with self._lock:
            self._drop([p for p in self._open if p["key"] == key], keep=False)

    def newest(self, kinds=WIDE, within: float = STAYS) -> dict | None:
        with self._lock:
            p = self._open[-1] if self._open else None
            return p if p and p["made"]["kind"] in kinds and self._clock() - p["came"] <= within else None

    def has(self, key: str) -> bool:
        with self._lock:
            return any(p["key"] == key for p in self._open)

    def links(self) -> set[str]:
        """The addresses on the panels: all a click may open."""
        with self._lock:
            return {i["url"] for p in self._open for i in p["made"].get("items", []) if i.get("url")}

    def view(self) -> list[dict]:
        with self._lock:
            return [{"key": p["key"], "pinned": p["pinned"], "size": p["size"], **p["made"]} for p in self._open]


# ----------------------------------------------------------------------
# what you can say about them: no model, no wait
# ----------------------------------------------------------------------
_WHICH = r"(?:that|this|it|(?:the|that|this) (?!(?:in|on|to|for|from|as|with) )(?P<which>[\w ]{2,30}?))(?: (?:panel|card|box))?"
_SAYINGS = [(kind, re.compile(words)) for kind, words in (
    ("close all", r"(?:close|clear|hide|dismiss|remove)(?: away)? (?:everything|(?:all|all of)(?: (?:the|these|those|them))?(?: (?:panels|cards|boxes))?|(?:the|these|those) (?:panels|cards))"),
    ("bigger", rf"(?:make|show) {_WHICH} (?:(?:a (?:bit|little)|even|much) )?(?:bigger|larger|big|(?:in )?full ?screen)|(?:enlarge|expand|zoom) {_WHICH.replace('which', 'which2')}"),
    ("smaller", rf"(?:make|show) {_WHICH} (?:(?:a (?:bit|little)|even|much) )?(?:smaller|small)|shrink {_WHICH.replace('which', 'which2')}"),
    ("back", rf"bring (?:back {_WHICH}|{_WHICH.replace('which', 'which2')} back)|(?:show|open)(?: me)? {_WHICH.replace('which', 'which3')} again"),
    ("keep", rf"(?:keep|pin|leave) {_WHICH}(?: (?:open|there|up|on(?: the)? screen))?"),
    ("close", rf"(?:close|hide|dismiss|remove) {_WHICH}|(?:take|put) {_WHICH.replace('which', 'which2')} away"))]


def asked(text: str, name: str = "jarvis") -> tuple[str, str] | None:
    """("bigger", "map") for "Make the map bigger.": only when the whole
    sentence is about a panel. Whether there is such a panel is the shelf's to say."""
    from core.window import plain

    said = plain(text, name, again=True)
    for kind, pattern in _SAYINGS:
        if found := pattern.fullmatch(said):
            which = next((v for v in found.groupdict().values() if v), "")
            if kind in ("bigger", "smaller") and not which:
                return None                 # "make it bigger": the window's own (core/window.py)
            if kind == "back" and which == "better":    # Whisper's "weather" (30 Dec)
                which = "weather"
            return ("close", "everything") if kind == "close all" else (kind, which)
    return None
