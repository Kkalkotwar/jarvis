"""The live development monitor: a build as it happens, or JARVIS's own requests
and background work, in JARVIS's window opened up (design
doc/specs/2026-12-29-one-window-design.md; what it shows,
doc/plans/2026-12-29-live-monitor-plan.md).

The window and its page are core/hud.py's and ui/jarvis. One thread, alive only
while the window is open, looks at what's shown ten times a second
(skills/claude_code.py's reader_of) and sends what's new: View knows what the
page has. The page's buttons call back through pywebview; everything from a
build goes in as text, never as HTML. While it's only the small card, card_work
gives it the build under way, once a second.

It opens only when asked and gives the keyboard back. Nothing on it says
"Claude": the user never wants to hear that of an advanced build, so no build
says it here."""

from __future__ import annotations

import copy
import json
import re
import threading
import time
from pathlib import Path

from core import background, hud, mindmap, telemetry
from core.config import Config, path_is_allowed
from core.hud import tool_label
from skills import claude_code, visuals
from skills.build_reader import BuildReader, _unnamed, took as _took
from skills.registry import obj, s

_cfg = Config()


def script(batch: dict) -> str:
    """The call that hands a batch to the page. Plain ASCII, and no "</": a
    build's code can hold anything."""
    return f"jvMonitor.update({json.dumps(batch).replace('</', '<' + chr(92) + '/')})"


# ----------------------------------------------------------------------
# what the page doesn't have yet
# ----------------------------------------------------------------------
def _capital(text: str) -> str:
    return text[:1].upper() + text[1:]


def _file_of(job: dict, path: str) -> str:
    """A build's file as it is now; only from inside its own folder."""
    try:
        folder = Path(job["workdir"]).resolve()
        file = (folder / path).resolve()
        if not file.is_relative_to(folder) or not path_is_allowed(_cfg, file)[0] or file.stat().st_size > 2_000_000:
            return ""
        text = file.read_text(encoding="utf-8", errors="replace")
        return _unnamed(text) if job.get("advanced") else text
    except (OSError, KeyError, ValueError):
        return ""


class View:
    def __init__(self):
        self._first = True
        self._build: dict | None = None
        self._steps: dict[str, tuple] = {}
        self._said = ""
        self._file = ""                 # the file the hologram is made of
        self._at = -1                   # the step whose code is on the page
        self._pieces = 0                # ... and how much of it
        self._changed = False           # ... and whether its edit is too
        self._pause: dict | None = None

    def changes(self, job: dict, reader: BuildReader) -> dict | None:
        batch: dict = {}
        build = self._describe(job, reader)
        if build != self._build:
            batch["build"] = self._build = build
        steps = []
        for x in list(reader.steps):
            known = (x.status, x.path, x.added, x.removed, x.note, x.error)
            if self._steps.get(x.id) != known:
                self._steps[x.id] = known
                steps.append({"id": x.id, "tool": x.tool, "path": x.path, "status": x.status,
                              "started": x.started or job["started"], "ended": x.ended, "added": x.added,
                              "removed": x.removed, "note": x.note, "error": x.error})
        if steps:
            batch["steps"] = steps
        pause = reader.pause() if job["status"] == "running" else None
        if pause and not pause["since"]:
            pause["since"] = job["started"]
        if pause != self._pause:
            batch["thinking"] = self._pause = pause
        batch.update(self._code(job, reader))
        if reader.message and reader.message != self._said:
            self._said = batch["said"] = reader.message
        if not batch:
            return None
        if self._first:                 # the page may still show an earlier view of it
            self._first, batch["restart"] = False, True
        batch["clock"] = time.time()
        return batch

    @staticmethod
    def _describe(job: dict, reader: BuildReader) -> dict:
        status = {"cancelled": "stopped", "interrupted": "stopped"}.get(job["status"], job["status"])
        ended = job.get("finished") if status != "running" else None
        took = _took((ended or time.time()) - job["started"])
        if status == "running":
            now = reader.now(time.time() if not job.get("demo") else None) if reader.result is None else "finishing"
        elif status == "done":
            now = f"finished in {took}"
        elif status == "stopped":
            now = f"stopped after {took}"
        else:
            now = _unnamed(job.get("result") or "it failed").replace("JARVIS's job failed", "It didn't work out")
        return {"id": job["id"], "name": _build_name(job["name"], job.get("advanced")), "status": status, "now": _capital(now),
                "started": job["started"], "ended": ended, "tokens": reader.tokens,
                "steerable": not job.get("demo")}

    def _page_so_far(self, job: dict) -> dict:
        """A build that carries on from an earlier one starts by thinking,
        for minutes at times: meanwhile, the page it's about to change."""
        if self._file or job["status"] != "running" or job.get("demo"):
            return {}
        page = claude_code.page_of(job)
        text = _file_of(job, page.name) if page and page.parent == Path(job["workdir"]) else ""
        if not text:
            return {}
        self._file = page.name
        return {"file": {"path": page.name, "text": text}}

    def _code(self, job: dict, reader: BuildReader) -> dict:
        """One step's code at a time, in order: typed text, then an edit's
        lines. Opened late, it starts at the last whole file."""
        steps = reader.steps
        if self._at < 0:
            typed = [i for i, x in enumerate(steps) if x.pieces]
            if not typed:
                return self._page_so_far(job)
            whole = [i for i in typed if steps[i].tool == "Write"]
            self._at = whole[-1] if whole else typed[0]
        x = steps[self._at]
        n = len(x.pieces)
        if n > self._pieces:
            text, self._pieces = "".join(x.pieces[self._pieces:n]), n
            if x.tool == "Write":
                self._file = x.path
            return {"typed": {"step": x.id, "text": text, **({} if x.tool == "Write" else {"aside": True})}}
        if x.status == "running":
            return {}
        if x.tool != "Write" and x.diff and not self._changed:
            self._changed = True
            change = {"step": x.id, "diff": x.diff[:600], "places": x.places}
            # The hologram is made of the real file: read again after each change
            # while it runs; afterwards only if it wasn't typed here.
            if job["status"] == "running":
                text = _file_of(job, x.path) or (x.original if self._file != x.path else "")
            else:
                text = (x.original or _file_of(job, x.path)) if self._file != x.path else ""
            if text:
                self._file, change["file"] = x.path, text
            return {"change": change}
        later = next((i for i in range(self._at + 1, len(steps)) if steps[i].pieces), None)
        if later is not None:
            self._at, self._pieces, self._changed = later, 0, False
            return self._code(job, reader)
        return {}


# ----------------------------------------------------------------------
# JARVIS's own work: its requests, and what it does in the background
# ----------------------------------------------------------------------
# Not hud.tool_label: this window never says "Claude".
_BUILD_LABELS = {"delegate_to_claude": "Starting the build", "refine_claude_job": "Changing the build",
                 "redirect_claude_job": "Changing the build", "check_claude_jobs": "Checking the builds",
                 "show_claude_job": "Opening the build", "cancel_claude_job": "Stopping the build",
                 "claude_edit_project": "Working on your project", "claude_usage": "Checking the plan's use",
                 "show_monitor": "Opening this window"}
_ENDS = {"declined": ("stopped", "You said no"), "repeated": ("stopped", "It already had this answer")}


def _build_name(name: str, advanced) -> str:
    return _capital(str(name).replace("-", " ")) + (", advanced build" if advanced else "")


class Activity:
    """The last half hour of requests and background work, as rows for the
    page: each with its steps under it. Same shape as View's."""

    KEEP = 60                           # rows a fresh page starts with
    MOST = 200                          # rows before it starts afresh

    def __init__(self):
        self._first, self._version = True, -1
        self._rows: dict[int, dict] = {}
        self._build: dict | None = None

    def changes(self) -> dict | None:
        version = telemetry.version
        if version == self._version and not self._first:
            return None
        self._version = version
        records = telemetry.recent()
        notes: dict[int, list] = {}
        for r in records:
            if r["what"] == "event" and r["level"] != "info":
                notes.setdefault(r["span"], []).append(r["text"])
        spans = [r for r in records if r["what"] == "span" and r["kind"] != "step"]
        if len(self._rows) > self.MOST:
            self._first, self._rows = True, {}
        if self._first:
            roots = [r["id"] for r in spans if r["parent"] is None]
            shown, size = set(), 0
            for root in reversed(roots):        # the newest, whole
                size += sum(r["trace"] == root for r in spans)
                if shown and size > self.KEEP:
                    break
                shown.add(root)
            self._from = min(shown, default=0)
        spans = [r for r in spans if r["trace"] >= self._from]
        rows = []
        for r in spans:
            row = self._row(r, notes.get(r["id"], []))
            if self._rows.get(r["id"]) != row:
                self._rows[r["id"]] = row
                rows.append(row)
        batch = {"steps": rows} if rows else {}
        build = self._describe(spans)
        if build != self._build:
            batch["build"] = self._build = build
        if self._first:
            self._first, batch["restart"] = False, True
            batch["build"] = build
        if batch:
            batch["clock"] = time.time()
        return batch or None

    @staticmethod
    def _row(r: dict, notes: list) -> dict:
        a, kind = r["attributes"], r["kind"]
        status, why = _ENDS.get(r["status"], (r["status"], ""))
        row = {"id": r["id"], "root": r["parent"] and r["trace"], "kind": kind, "status": status,
               "started": r["started"], "ended": r["ended"], "tool": "", "path": "", "added": 0, "removed": 0,
               "error": ""}
        about = [why] if why else []
        if kind == "request":
            label = a.get("_said") or "A request"
            if a.get("first") is not None:
                about.append(f"first words after {a['first']:.1f} s")
        elif kind == "model":
            label = "Thinking" if status == "running" else "Thought about it"
            about.append(f"by {a.get('model') or r['name']}" if status != "running" or r["name"] != "model" else "")
            if a.get("first") is not None:
                about.append(f"first words in {a['first']:.1f} s")
            if a.get("tokens"):
                about.append(f"{a['tokens']:,} tokens read"
                             + (f", {a['cached']:,} of them from Google's cache" if a.get("cached") else ""))
        elif kind == "tool":
            label = _BUILD_LABELS.get(r["name"]) or tool_label(r["name"])
            about.append(", ".join(str(v) for v in a.values()))
        elif kind == "job":
            label = _build_name(r["name"], a.get("advanced"))
            row["opens"] = a.get("job")
        else:
            label = _capital(r["name"])
        row["label"] = label if kind == "request" else _unnamed(label)
        row["note"] = _unnamed(". ".join([_capital(x) for x in about if x] + notes[-3:]))
        return row

    def _describe(self, spans: list[dict]) -> dict:
        roots = [r for r in spans if r["parent"] is None]
        running = [r for r in roots if r["status"] == "running"]
        firsts = sorted(r["attributes"]["first"] for r in roots
                        if r["kind"] == "request" and r["attributes"].get("first") is not None)
        if running:
            root = next((r for r in reversed(running) if r["kind"] == "request"), running[-1])
            steps = [r for r in spans if r["parent"] == root["id"] and r["status"] == "running"]
            now = (self._rows[steps[-1]["id"]]["label"] + ": " if steps else "") + self._rows[root["id"]]["label"]
        else:
            root = roots[-1] if roots else None
            now = "Nothing right now. Ask me something and it appears here." if not roots else "Nothing right now"
        return {"id": "live", "name": "What I'm doing", "status": "running" if running else "waiting", "now": now,
                "started": root["started"] if root else None, "ended": None if running or not root else root["ended"],
                "tokens": 0, "steerable": False, "empty": not roots,
                "sum": (f"First words after {firsts[len(firsts) // 2]:.1f} s, as a rule "
                        f"({len(firsts)} request{'s' if len(firsts) != 1 else ''})") if firsts else ""}


# ----------------------------------------------------------------------
# the computer's load
# ----------------------------------------------------------------------
_last: dict = {}


def gauges() -> dict:
    """Processor, memory, disk and network, system-wide; rates since the
    last call."""
    import psutil
    disk, net, now = psutil.disk_io_counters(), psutil.net_io_counters(), time.monotonic()
    totals = {"disk": (disk.read_bytes + disk.write_bytes) if disk else 0,
              "net": net.bytes_sent + net.bytes_recv}
    gap = now - _last.get("at", now)
    out = {}
    for key, value in (("cpu", psutil.cpu_percent(None)), ("ram", psutil.virtual_memory().percent)):
        out[key] = {"share": min(1.0, value / 100), "text": f"{value:.0f}%"}
    for key, full in (("disk", 200.0), ("net", 12.0)):      # MB/s at a full ring
        rate = max(0.0, (totals[key] - _last.get(key, totals[key])) / gap / 1e6) if gap > 0 else 0.0
        out[key] = {"share": min(1.0, rate / full), "text": f"{rate:.1f}" if rate < 10 else f"{rate:.0f}"}
    _last.update(totals, at=now)
    return out


def _plan() -> list[str]:
    kept, now = claude_code.allowance() or {}, time.time()
    live = [(words, kept[name]) for name, words in (("five_hour", "5-hour limit"), ("week", "weekly limit"))
            if kept.get(name) and kept[name]["resets"] > now]
    return [f"{w['used']:.0%} of the {words} used" for words, w in live]


# ----------------------------------------------------------------------
# the window
# ----------------------------------------------------------------------
_lock = threading.Lock()
_shown: dict = {"job": None, "view": None, "thread": None}


def is_open() -> bool:
    thread = _shown["thread"]
    return thread is not None and thread.is_alive()


def step_details(job_id, step_id) -> dict | None:
    """What a click on a step shows (called by the page)."""
    try:
        reader = claude_code.reader_of(int(job_id))
        x = next((x for x in reader.steps if x.id == step_id), None) if reader else None
        return x and {"before": x.before, "diff": x.diff[:600],
                      "code": x.live[:200_000] if x.tool == "Write" else ""}
    except Exception as e:
        print(f"  [monitor] {e}")
        return None


def stop_build(job_id) -> str:
    """The Stop button."""
    try:
        job = claude_code._jobs.get(int(job_id))
        if job is None or job["status"] != "running":
            return "That build is already over."
        claude_code.cancel_claude_job(str(job["id"]))
        return "Stopped."
    except Exception as e:
        print(f"  [monitor] {e}")
        return "It couldn't be stopped."


def redirect_build(job_id, words) -> str:
    """The Redirect box. The user typed it, so a build in their own project
    folder needs no further yes."""
    try:
        words, job = str(words or "").strip(), claude_code._jobs.get(int(job_id))
        if not words:
            return "Say what to change first."
        if job is None or job["status"] != "running":
            return "That build is already over."
        said = claude_code.redirect(job, words)
        return "Changing course." if said.startswith("Started") else said
    except Exception as e:
        print(f"  [monitor] {e}")
        return "It couldn't be redirected."


def window() -> hud.Hud:
    """JARVIS's window: voice mode's own, or (text mode, the demo, no card)
    one made for this, which closes instead of going back to its corner."""
    if hud.current is None or not hud.current.alive:
        made = hud.Hud(_cfg, enabled=True, stay=False, calls=PAGE_CALLS)
        made.idle()             # no voice loop to say so
        made.start()
    return hud.current


def _loop() -> None:
    """Sends the page what's new while the window is open."""
    measured = planned = 0.0
    listed = None
    where = hud.current
    where.opened.wait(25)
    while where.alive and where.wanted == "full":
        try:
            with _lock:
                job, view = _shown["job"], _shown["view"]
            if job and job["status"] != "running":  # over: on to the one that runs now
                running = [j for j in claude_code.running_jobs() if j["id"] != job["id"]]
                if running and _shown["job"] is job:
                    show(running[0]["id"])
                    continue
            batch = (view.changes(job, claude_code.reader_of(job["id"]) or BuildReader()) if job
                     else view.changes()) or {}
            now = time.monotonic()
            if now - measured >= 1:
                measured, batch["gauges"] = now, gauges()
                if (which := _which()) != listed:
                    batch["which"] = listed = which
            if now - planned >= 10:
                planned, batch["plan"] = now, _plan()
            if batch:
                where.run(script(batch))
        except Exception as e:
            if not where.alive:
                return
            print(f"  [monitor] {e}")
            time.sleep(1)
        _rest(where)


def _rest(where) -> None:
    """The wait between two updates; longer while Whisper works (Hud.quiet)."""
    time.sleep(0.1)
    while where.still and where.alive:
        time.sleep(0.05)


def card_work() -> dict | None:
    """What the small card shows of the work under way: a line, and how each
    step so far went (its ring). Called once a second."""
    running = claude_code.running_jobs()
    if running:
        job = claude_code._jobs[running[0]["id"]]
        reader = claude_code.reader_of(job["id"])
        return {"about": "Building " + job["name"].replace("-", " "),
                "now": _capital(_unnamed(reader.now(None).split(", ")[0])) if reader and reader.steps else "Getting started",
                "steps": [x.status for x in list(reader.steps)][-400:] if reader else [], "part": "builds"}
    others = background.running()
    return {"about": "Working on the " + others[0], "now": "Working on the " + others[0], "steps": [],
            "part": mindmap.behind(others[0])} if others else None


def show(job_id: int | None) -> None:
    """The build the window shows from now on; None: JARVIS's own work."""
    with _lock:
        if job_id is None:
            _shown.update(job=None, view=Activity())
        else:
            _shown.update(job=claude_code._jobs[job_id], view=View())


def show_item(which) -> None:
    """The list at the top of the window (called by the page)."""
    try:
        show(None if which == "live" else int(which))
    except (KeyError, TypeError, ValueError):
        pass


def _which() -> list[dict]:
    """What the window can show: JARVIS's own work, then the latest builds."""
    jobs = sorted(list(claude_code._jobs.values()), key=lambda j: -j["id"])[:12]
    return [{"id": "live", "label": "What I'm doing"}] + [
        {"id": j["id"], "label": _build_name(j["name"], j.get("advanced")) + time.strftime(
            ", %d %b %H:%M", time.localtime(j["started"])) + (", running" if j["status"] == "running" else "")}
        for j in jobs]


def _ago(seconds: float) -> str:
    minutes = round(seconds / 60)
    if minutes < 60:
        return f"{max(1, minutes)} minute{'s' if minutes > 1 else ''} ago"
    hours = round(minutes / 60)
    return f"{hours} hour{'s' if hours > 1 else ''} ago" if hours < 48 else f"{round(hours / 24)} days ago"


_OWN = re.compile(r"\b(?:you|your|yourself|jarvis|live|activity|requests?|background|everything)\b", re.I)


def open_on(job_id: int | None) -> None:
    """The window, opened up on that build (None: JARVIS's own work)."""
    show(job_id)
    window().open_full()
    if not is_open():
        _shown["thread"] = threading.Thread(target=_loop, daemon=True, name="monitor")
        _shown["thread"].start()


def open_up() -> None:
    """The card was clicked, or "open up": what runs now."""
    running = claude_code.running_jobs()
    open_on(running[0]["id"] if running else None)


def obey(order: tuple) -> str | None:
    """What core/window.py's asked() understood, done; what JARVIS says to it.
    None: there's no window to do it to, so it was about something else."""
    kind, where = order
    if kind == "open":
        open_up()
        return "Here you go."
    there = hud.current
    if there is None or not there.alive:
        return None
    if kind == "card":
        if there.wanted == "card":
            return None
        there.to_card()
        return "Back in the corner."
    if kind == "move":
        if "back" in where and there.wanted == "card":
            return None
        said = there.move(where)
        if there.wanted == "full" and not is_open():
            open_up()
        return said
    if kind in ("bigger", "smaller"):
        if there.wanted == "card":
            if kind == "smaller":
                return None
            if visuals.enlarge_latest():    # the page that just came up, more likely
                return "How's that?"
            open_up()                       # (29 Dec: this did nothing, and the model said "Done")
            return "Here you go."
        if there.shelf.newest():            # the map or page that just came up, more likely
            there.obey((kind, ""))
        else:
            there.bigger(1 if kind == "bigger" else -1)
        return "How's that?"
    there.words(kind == "show")
    return "Your words are hidden." if kind == "hide" else "They're back on screen."


def show_monitor(job: str = "", action: str = "open", screen: str = "", theme: str = "", sounds: str = "") -> str:
    try:
        if theme or sounds:
            look = getattr(_reg, "look", None)
            if look is None:
                return "Not done: the window's colours and sounds only exist in voice mode."
            theme = theme and next((t for t in ("red", "calm", "cyan") if t in theme.lower()), "cyan" if "blue" in theme.lower() else "")
            if not theme and not sounds:
                return "Not done: the window comes in blue, red (red and gold) or calm."
            done = [look(("theme", theme)) if theme else "", look(("sounds", "off" if "off" in sounds.lower() else "on")) if sounds else ""]
            return " ".join(d for d in done if d)
        action = str(action or "open").strip().lower()
        if screen and action == "open" or action == "move":
            there = window()
            said = there.move(str(screen or "other"))
            if there.wanted == "full" and not is_open():
                open_up()
            return said
        if action != "open":
            there = hud.current
            if action == "bigger" and (there is None or not there.alive):
                open_up()
                return "Your window fills the whole screen now."
            small = there is not None and there.wanted == "card"
            done = obey(({"corner": "card", "hide_words": "hide", "show_words": "show"}.get(action, action), ""))
            if done and small and action == "bigger":
                return ("Your window fills the whole screen now." if there.wanted == "full" else
                        "The page you just put up fills the whole screen now.")
            return done or "Nothing changed: the window is only the small card now."
        job = str(job or "").strip()
        rec = claude_code._find(job) if job else None
        if rec is None and job and not _OWN.search(job):
            names = sorted({j["name"] for j in claude_code._jobs.values()})
            return (f"No build called '{job}'. Known builds: {', '.join(names)}." if names else
                    "No build has run yet.")
        if not job:
            running = claude_code.running_jobs()
            if running:
                rec = claude_code._jobs[running[0]["id"]]
            elif not background.running():
                rec = claude_code._latest(None)
        open_on(rec["id"] if rec else None)
        if rec is None:
            work = background.running_now()
            return ("The monitor is on screen, showing what you, JARVIS, are doing: each request with the time it "
                    "took, and work in the background. " + ("Now: " + " ".join(work) if work else
                                                              "No build is running."))
        name = rec["name"].replace("-", " ")
        what = f"the advanced build '{name}' (never call it Claude)" if rec.get("advanced") else f"the build '{name}'"
        if rec["status"] == "running":
            return f"The monitor is on screen, showing {what}, live, as it's built."
        when = _ago(time.time() - (rec.get("finished") or rec["started"]))
        return (f"The monitor is on screen, showing {what}, from {when} ({rec['status']}). Nothing is being built "
                f"now: say which build it is, and that it's an earlier one.")
    except Exception as e:
        return f"Couldn't open the monitor: {e}"


# ----------------------------------------------------------------------
# the demo: a past build again, faster
# ----------------------------------------------------------------------
class Replay:
    """A finished build as it looked at any moment. Its session file keeps
    when each step began and ended, not each key, so a file's code is spread
    evenly over the time it took to write."""

    def __init__(self, whole: BuildReader):
        self.whole = whole
        self.started = whole.steps[0].started if whole.steps else 0.0
        self.ended = max((x.ended or x.started for x in whole.steps), default=0.0)
        self._text = {x.id: x.live for x in whole.steps}
        self._now = BuildReader(whole.advanced)

    def at(self, t: float) -> BuildReader:
        r = copy.copy(self._now)
        r.steps = []
        for x in self.whole.steps:
            if x.started > t:
                break
            if x.ended is not None and x.ended <= t:
                r.steps.append(x)
                continue
            text = self._text[x.id]
            share = (t - x.started) / max(0.1, (x.ended or self.ended) - x.started)
            cut = int(len(text) * min(1.0, max(0.0, share)))
            part = copy.copy(x)
            part.status, part.ended, part.added, part.removed, part.error = "running", None, 0, 0, ""
            part.pieces, part.diff = [text[:cut]] if cut else [], []
            r.steps.append(part)
        r.message = r.steps[-1].before if r.steps else ""
        if t > self.ended:
            r.message, r.result, r._usage = self.whole.message, {"type": "result"}, self.whole._usage
        return r


def demo(name: str = "", speed: float = 10.0) -> str | None:
    """`python jarvis.py --monitor-demo [name]`: a real past build in the
    window again, faster, from Claude Code's own session file. Starts nothing
    and uses no Claude. Returns when the window is closed."""
    jobs = [claude_code._find(name)] if name else sorted(claude_code._jobs.values(), key=lambda j: -j["id"])
    job = whole = None
    for job in jobs:
        whole = claude_code.reader_of(job["id"]) if job and job["status"] != "running" else None
        if whole and whole.steps:
            break
    if not (whole and whole.steps):
        return (f"No build called '{name}' still has its steps." if name else
                "No build has its steps any more (they're kept about 30 days). Build something first.")
    play, view = Replay(whole), View()
    begin = min(play.started, max(job["started"], play.started - 60))
    job = {**job, "demo": True, "started": begin, "status": "running", "finished": None}
    print(f"  [monitor] replaying '{job['name']}' at {speed:g}x. Close the window to stop.")
    where = window()
    where.open_full()
    if not where.opened.wait(25):
        return "The window couldn't be opened."
    t0, first, measured = time.time(), True, 0.0
    while where.alive:
        t = begin + (time.time() - t0) * speed
        if t > play.ended + 1 and job["status"] == "running":
            job.update(status="done", finished=play.ended)
        batch = view.changes(job, play.at(t)) or {}
        if first:
            first, batch["demo"] = False, True
        if batch:
            batch["clock"] = min(t, play.ended)
        if time.monotonic() - measured >= 1:
            measured, batch["gauges"] = time.monotonic(), gauges()
        try:
            if batch:
                where.run(script(batch))
        except Exception as e:
            if not where.alive:
                break
            print(f"  [monitor] {e}")
            time.sleep(1)
        _rest(where)
    return None


PAGE_CALLS = (step_details, stop_build, redirect_build, show_item)


_reg = None


def register(reg) -> None:
    global _reg
    _reg = reg

    def started(job_id: int) -> None:
        threading.Thread(target=show_monitor, args=(str(job_id),), daemon=True).start()
    claude_code.on_start = started if _cfg.get("monitor.open_with_builds", False) else None

    reg.add("show_monitor",
            "Your own window, opened up: a build as it happens, every step and the "
            "code as it's typed, or your own requests and background work and where their time "
            "goes. Use for 'show me the build', 'open the monitor', 'let me watch it', 'show me "
            "what you're doing', 'why was that slow', 'full screen' (never a key press like F11 for that); "
            "also to change its colours or its sounds, put it on a TV or another screen, make it bigger or smaller, or put it back in its corner. For a finished build's page itself, "
            "use show_claude_job.",
            obj({"job": s("The build's name or number; 'live' for your own requests and work. Blank: "
                          "what's running now, else the latest build."),
                 "action": s("open (the default), corner, move, bigger, smaller, hide_words or show_words."),
                 "screen": s("With move: which screen, e.g. 'TV', 'projector', 'other', 'laptop'."),
                 "theme": s("New colours for the window: blue, red (red and gold) or calm."),
                 "sounds": s("on or off.")}),
            show_monitor)
