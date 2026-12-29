"""Turns a Claude Code build into steps: what it did, to which file, what it
changed, and the code it's typing right now.

Two sources, one reader:
  - the live output of `claude -p --output-format stream-json
    --include-partial-messages` (data/builds/<job id>.jsonl), line by line;
  - Claude Code's own session file of a finished build (read_session), which
    holds the same steps but nothing while a file is being written: 2.5 and
    3.7 minutes of silence in two real builds, hence the live output.

Reads only. Anything it doesn't know is skipped: Claude Code updates often, and
a new kind of line must never disturb a build. An advanced build
(skills/ui_builder.py) never shows the name Claude, or a model's."""

from __future__ import annotations

import datetime as dt
import json
import re
from dataclasses import dataclass, field
from pathlib import Path

# The part of a tool call that is code, as it's typed.
_CODE = re.compile(r'"(?:content|new_string)"\s*:\s*"')
_PATH = re.compile(r'"(?:file_path|path)"\s*:\s*("(?:[^"\\]|\\.)*")')
_WHOLE = re.compile(r'(?:[^"\\]|\\u[0-9a-fA-F]{4}|\\[^u])*')
_HALF_PAIR = re.compile(r'\\u[dD][89abAB][0-9a-fA-F]{2}$')      # an emoji's first half
_NAMES = re.compile(r"\bclaude(?:[ -]code)?(?:[ -](?:opus|sonnet|haiku|fable)[\w.-]*(?: \d[\d.]*)?)?"
                    r"|\b(?:opus|sonnet|haiku|fable) \d[\d.]*", re.I)
_WORD_END = re.compile(r"[\w.-]+(?: [\w.-]*)?$")


def _unnamed(text: str) -> str:
    return _NAMES.sub("JARVIS", text)


class _Typing:
    """Decodes the code inside a tool call's JSON while it's still arriving,
    each piece looked at once (a page is thousands of pieces)."""

    def __init__(self):
        self.head, self.rest, self.inside, self.over = "", "", False, False

    def add(self, piece: str) -> str:
        if self.over:
            return ""
        if not self.inside:
            self.head += piece
            found = _CODE.search(self.head)
            if not found:
                return ""
            self.inside = True
            piece = self.head[found.end():]
            self.head = self.head[:found.end()]
        text = self.rest + piece
        good = _WHOLE.match(text).group()
        half = _HALF_PAIR.search(good)
        if half and len(text) - half.start() < 12:
            good = good[:half.start()]
        self.rest = text[len(good):]
        self.over = self.rest.startswith('"')
        return json.loads(f'"{good}"', strict=False)

    @property
    def path(self) -> str:
        found = _PATH.search(self.head)
        return json.loads(found.group(1), strict=False) if found else ""


def live_text(partial_json: str) -> str:
    """The code in a tool call that's still arriving."""
    return _Typing().add(partial_json)


@dataclass
class Step:
    id: str
    tool: str
    path: str = ""
    status: str = "running"             # running, done, failed, stopped
    started: float = 0.0
    ended: float | None = None
    added: int = 0
    removed: int = 0
    pieces: list = field(default_factory=list)      # the code, as it arrived
    diff: list = field(default_factory=list)        # an edit's " ", "-" and "+" lines
    note: str = ""                      # what it looked for or ran
    error: str = ""
    before: str = ""                    # what it said before this step
    original: str = ""                  # an edit: the whole file before it
    places: list = field(default_factory=list)      # an edit: [{line, marks}], 1 new, 2 where lines went

    @property
    def live(self) -> str:
        return "".join(self.pieces)

    @property
    def lines(self) -> int:
        return sum(p.count("\n") for p in self.pieces) + 1 if self.pieces else 0


def _when(stamp) -> float | None:
    try:
        return dt.datetime.fromisoformat(str(stamp).replace("Z", "+00:00")).timestamp()
    except ValueError:
        return None


def _places(hunk: dict) -> list[dict]:
    """Where a change is in the file afterwards: runs of lines, counted from 0."""
    out, line, run = [], int(hunk.get("newStart") or hunk.get("oldStart") or 1) - 1, None
    gone = False
    for text in hunk["lines"]:
        if text.startswith("-"):
            gone = True
            continue
        if text.startswith("+"):
            if run is None:
                run = {"line": line, "marks": []}
                out.append(run)
            run["marks"].append(1)
        else:
            if gone and run is None:
                out.append({"line": line, "marks": [2]})
            run = None
        gone, line = False, line + 1
    return out


def _text_of(content) -> str:
    if isinstance(content, str):
        return content
    return " ".join(c.get("text", "") for c in content or []
                    if isinstance(c, dict) and c.get("type") == "text")


def took(seconds: float) -> str:
    seconds = max(0, round(seconds))
    return f"{seconds} s" if seconds < 60 else f"{seconds // 60} min {seconds % 60} s"


class BuildReader:
    def __init__(self, advanced: bool = False):
        self.advanced = advanced
        self.steps: list[Step] = []
        self.message = ""               # the last thing it said
        self.result: dict | None = None
        self.allowance: dict | None = None
        self.cwd = ""
        self.last = 0.0                 # the time of the newest line with one
        self._usage: dict[str, int] = {}
        self._by_id: dict[str, Step] = {}
        self._typing: dict[int, tuple[Step, _Typing]] = {}
        self._held: dict[str, str] = {}     # advanced: the start of a word still arriving
        self._request = ""
        self.began = self.thought = 0       # its first line; tokens thought since the last step

    # ------------------------------------------------------------- reading
    def feed(self, line: str, now: float | None = None) -> bool:
        """Take one line; True if there's something new to show. `now`: the
        time, when following a build as it runs (most lines carry none)."""
        try:
            rec = json.loads(line)
            take = getattr(self, "_on_" + str(rec.get("type")), None)
            if take is None:
                return False
            at = _when(rec["timestamp"]) if rec.get("timestamp") else None
            before, self.last = self.last, at or now or self.last
            self.began = self.began or self.last
            return bool(take(rec, before or self.last))
        except (ValueError, KeyError, TypeError, AttributeError, IndexError):
            return False

    @property
    def tokens(self) -> int:
        return sum(self._usage.values())

    def _count(self, request: str, usage) -> None:
        n = int((usage or {}).get("output_tokens") or 0)
        if request:
            self._usage[request] = max(n, self._usage.get(request, 0))

    def _clean(self, text: str) -> str:
        return _unnamed(text) if self.advanced else text

    def _short(self, path) -> str:
        """A file as the user knows it: inside the build's folder, no folder."""
        text = str(path or "").replace("\\", "/")
        base = self.cwd.replace("\\", "/").rstrip("/") + "/"
        if len(base) > 1 and text.lower().startswith(base.lower()):
            text = text[len(base):]
        elif ":" in text or text.startswith("/"):
            text = text.rsplit("/", 1)[-1]
        return self._clean(text)

    def _step(self, tid: str, tool: str, started: float) -> Step:
        step = self._by_id.get(tid)
        if step is None:
            step = self._by_id[tid] = Step(tid, tool, started=started, before=self.message)
            self.steps.append(step)
        return step

    def _type(self, step: Step, text: str, last: bool = False) -> bool:
        if self.advanced:       # a name can arrive in two pieces
            text = self._held.pop(step.id, "") + text
            tail = None if last else _WORD_END.search(text[-80:])
            if tail:
                self._held[step.id] = tail.group()
                text = text[:len(text) - len(tail.group())]
            text = _unnamed(text)
        if text:
            step.pieces.append(text)
        return bool(text)

    # ----------------------------------------------------- one kind of line each
    def _on_system(self, rec, _before) -> bool:
        self.cwd = rec.get("cwd") or self.cwd
        if rec.get("subtype") == "thinking_tokens":     # how much, never what
            self.thought = int(rec.get("estimated_tokens") or 0)
            return True
        return False

    def _on_stream_event(self, rec, _before) -> bool:
        ev = rec["event"]
        kind = ev["type"]
        if kind == "message_start":
            self._request = ev["message"]["id"]
            self._typing.clear()
            self.thought = 0
            self._count(self._request, ev["message"].get("usage"))
        elif kind == "message_delta":
            self._count(self._request, ev.get("usage"))
            return True
        elif kind == "content_block_start" and ev["content_block"]["type"] == "tool_use":
            block = ev["content_block"]
            self._typing[ev["index"]] = (self._step(block["id"], block["name"], self.last), _Typing())
            return True
        elif kind == "content_block_delta" and ev["delta"]["type"] == "input_json_delta":
            step, typing = self._typing[ev["index"]]
            new = self._type(step, typing.add(ev["delta"]["partial_json"]))
            if not step.path and typing.path:
                step.path, new = self._short(typing.path), True
            return new
        return False

    def _on_assistant(self, rec, before) -> bool:
        msg = rec["message"]
        self.cwd = rec.get("cwd") or self.cwd
        if msg.get("model") == "<synthetic>" or not isinstance(msg["content"], list):
            return False
        self._count(msg.get("id") or rec.get("requestId") or "", msg.get("usage"))
        for block in msg["content"]:
            if block["type"] == "text" and block["text"].strip():
                self.message = self._clean(block["text"].strip())
            elif block["type"] == "tool_use":
                given = block.get("input") or {}
                step = self._step(block["id"], block["name"], before)
                step.path = self._short(given.get("file_path") or given.get("path")) or step.path
                step.note = self._clean(str(given.get("description") or given.get("pattern")
                                            or given.get("command") or ""))[:200]
                code = given.get("content") if "content" in given else given.get("new_string")
                if isinstance(code, str):
                    if step.pieces:
                        self._type(step, "", last=True)
                    else:                       # a session file: whole, at once
                        self._type(step, code, last=True)
        return True

    def _on_user(self, rec, _before) -> bool:
        new = False
        content = rec["message"]["content"]
        for block in content if isinstance(content, list) else []:
            step = self._by_id.get(block.get("tool_use_id"))
            if step is None:
                continue
            new = True
            step.ended = self.last
            if block.get("is_error"):
                step.status = "failed"
                text = re.sub(r"</?tool_use_error>", "", _text_of(block.get("content"))).strip()
                step.error = self._clean(text)[:600]
                continue
            step.status = "done"
            result = rec.get("tool_use_result") or rec.get("toolUseResult")
            patch = result.get("structuredPatch") if isinstance(result, dict) else None
            if patch:
                step.diff = [self._clean(line) for hunk in patch for line in hunk["lines"]]
                step.added = sum(d.startswith("+") for d in step.diff)
                step.removed = sum(d.startswith("-") for d in step.diff)
                step.original = self._clean(result.get("originalFile") or "")
                step.places = [p for hunk in patch for p in _places(hunk)]
            elif step.tool == "Write":
                step.added = step.lines
        return new

    def _on_rate_limit_event(self, rec, _before) -> bool:
        windows = rec["rate_limit_info"]["unifiedWindows"]
        self.allowance = {ours: {"used": float(windows[theirs]["utilization"]),
                                 "resets": float(windows[theirs]["resetsAt"])}
                          for ours, theirs in (("five_hour", "five_hour"), ("week", "seven_day"))
                          if theirs in windows} or None
        return self.allowance is not None

    def _on_result(self, rec, _before) -> bool:
        self.result = rec
        return True

    def close(self) -> None:
        """The build is over: a step it never finished was stopped."""
        for step in self.steps:
            if step.status == "running":
                self._type(step, "", last=True)
                step.status, step.ended = "stopped", self.last

    # ------------------------------------------------------------- in words
    def pause(self) -> dict | None:
        """Between two steps: since when, and how many tokens it has thought.
        It can take minutes (1 min 47 s on 29 Dec) with nothing else to show."""
        if self.result is not None or any(x.status == "running" for x in self.steps):
            return None
        ended = self.steps[-1].ended or self.steps[-1].started if self.steps else self.began
        return {"since": ended, "tokens": self.thought}

    def now(self, at: float | None = None) -> str:
        """What it's doing, for a sentence: "writing index.html, 140 lines so far"."""
        if self.result is not None:
            return "finished"
        step = next((x for x in reversed(self.steps) if x.status == "running"), None)
        if step is None:
            what, since = "working out the next change" if self.steps else "planning", self.pause()["since"]
            return what + (f", {took(at - since)} so far" if at and since and at - since >= 5 else "")
        name = step.path or "a file"
        if step.tool == "Write":
            n = step.lines
            return f"writing {name}" + (f", {n:,} line{'s' if n != 1 else ''} so far" if n else "")
        return {"Edit": f"changing {name}", "Read": f"reading {name}", "Glob": "looking through the files",
                "Grep": "looking through the files", "Bash": "running a command",
                "PowerShell": "running a command"}.get(step.tool, "working")


def read_session(path, advanced: bool = False, since: float = 0.0,
                 until: float = float("inf")) -> BuildReader:
    """A finished build from Claude Code's own session file. Only what was said
    and done: it keeps other copies of the same messages. `since`, `until`: one
    build of several in the same session."""
    reader = BuildReader(advanced)
    try:
        lines = Path(path).read_text(encoding="utf-8", errors="replace").splitlines()
    except OSError:
        return reader
    for line in lines:
        if '"user"' not in line and '"assistant"' not in line:
            continue
        try:
            rec = json.loads(line)
        except ValueError:
            continue
        if rec.get("type") in ("user", "assistant") and since <= (_when(rec.get("timestamp")) or since) <= until:
            reader.feed(line)
    reader.close()
    return reader
