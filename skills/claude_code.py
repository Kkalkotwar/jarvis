"""Hands big jobs to Claude Code, running on the user's Claude Pro plan — so
it costs nothing beyond the subscription.

Gemini stays the fast conversational brain. When a request is genuinely
heavy (a detailed 3D scene, an app, a multi-file program, debugging a
project), Gemini calls delegate_to_claude(), which starts `claude -p` in a
background thread and returns at once. jarvis.py's job watcher speaks the
result — and opens any visual the job built — when it finishes.

Every job runs:
  - with --restricted: file tools confined to the job's own folder, no
    shell or code execution (unless claude_code.allow_shell is on);
  - with ANTHROPIC_API_KEY & co. stripped from its environment, so it can
    only ever bill the subscription, never a paid API account;
  - in its own folder under claude_code.workspace (~/JarvisWorkspace),
    deliberately OUTSIDE this repo — Claude Code reads every CLAUDE.md in
    the folders above where it runs, and JARVIS's developer notes would
    otherwise leak into every job.

Job records (incl. Claude's session id) persist in data/claude_jobs.json,
so "make the wings longer" still works after a restart: refine_claude_job
resumes the original Claude session with --resume.

A record is saved the moment its job starts, with its process id and a
session id chosen up front (--session-id). claude.exe outlives JARVIS (on
10 Dec a HUD build finished a minute after JARVIS was closed, and since
records were only saved on finish, it was lost: no record, no session to
refine, never announced). recover() at start-up watches a build that is
still running, settles one that finished while JARVIS was off from Claude
Code's own session file (~/.claude/projects/<folder>/<id>.jsonl: the
brief, the final summary, the usage), and adopts workspace folders that
have no record at all.

Each job writes its live output (every step, and code as it's typed) to
data/builds/<id>.jsonl, a file rather than a pipe to JARVIS: with a pipe, a
build that's still writing could break when JARVIS closes. The last line is
its result; recover() uses it too. skills/build_reader.py turns the lines
into steps, for check_claude_jobs and the monitor (skills/monitor.py).

Jobs started as JARVIS's "advanced" UI build (skills/ui_builder.py) carry
advanced=True: the user asked never to hear those called Claude."""

from __future__ import annotations

import datetime as dt
import json
import os
import re
import shutil
import subprocess
import threading
import time
import uuid
from pathlib import Path

from core import telemetry
from core.config import Config, path_is_allowed
from skills.build_reader import BuildReader, read_session, took
from skills.registry import obj, s

_cfg = Config()

_lock = threading.Lock()
_jobs: dict[int, dict] = {}       # id -> job record (plus live "proc")
_finished: list[int] = []         # finished, not yet announced
_readers: dict[int, BuildReader] = {}   # id -> its steps (this session's builds)
_state = {"next_id": 1}
_STATE_FILE = _cfg.data_dir / "claude_jobs.json"
_KEEP_JOBS = 50

# Credentials that would make `claude -p` bill a paid API account instead
# of the subscription ("In non-interactive mode (-p), the key is always
# used when present"), or route it somewhere else entirely.
_STRIP_ENV = ("ANTHROPIC_API_KEY", "ANTHROPIC_AUTH_TOKEN", "ANTHROPIC_BASE_URL")

# Appended to Claude Code's own system prompt for every job.
JOB_BRIEF = (
    "You are the build engine behind JARVIS, a voice assistant. Nobody is "
    "watching this session and nobody can answer questions mid-job, so when "
    "something is ambiguous, make a sensible choice and mention it at the "
    "end. Work only inside the current directory. If the task is visual — a "
    "3D model or scene, a UI, a chart, an animation, a small game — build it "
    "as ONE self-contained index.html in the current directory (inline CSS "
    "and JS; CDN libraries such as Three.js are fine), and unless asked "
    "otherwise give it a dark sci-fi HUD look: near-black background, "
    "glowing cyan accents, monospace type. Your final reply is read aloud: "
    "one or two plain spoken sentences saying what you built or changed. No "
    "markdown, no code, no file lists."
)


# ----------------------------------------------------------------------
# locating and invoking the CLI
# ----------------------------------------------------------------------
def find_claude() -> str | None:
    """The Claude Code executable: config override, then PATH, then the
    standalone install in ~/.local/bin, then the copy bundled inside the
    VS Code extension (newest first — its folder name changes per update)."""
    exe_name = "claude.exe" if os.name == "nt" else "claude"
    candidates = [
        _cfg.get("claude_code.path", "") or None,
        shutil.which("claude"),
        str(Path.home() / ".local" / "bin" / exe_name),
    ]
    ext_root = Path.home() / ".vscode" / "extensions"
    if ext_root.is_dir():
        bundles = sorted(ext_root.glob("anthropic.claude-code-*"),
                         key=lambda p: p.stat().st_mtime, reverse=True)
        candidates += [str(b / "resources" / "native-binary" / exe_name)
                       for b in bundles]
    for c in candidates:
        if c and Path(c).expanduser().is_file():
            return str(Path(c).expanduser())
    return None


def clean_env() -> dict:
    env = os.environ.copy()
    for key in _STRIP_ENV:
        env.pop(key, None)
    # Long-lived subscription token from `claude setup-token`, if the user
    # has put one in .env — survives the regular sign-in expiring.
    token = _cfg.secret("CLAUDE_CODE_OAUTH_TOKEN")
    if token:
        env["CLAUDE_CODE_OAUTH_TOKEN"] = token
    return env


def build_command(exe: str, task: str, resume: str | None = None,
                  session_id: str | None = None) -> list[str]:
    # The prompt goes straight after -p: --tools / --allowedTools are
    # variadic and would swallow a positional argument placed after them.
    cmd = [exe, "-p", task,
           "--output-format", "stream-json", "--include-partial-messages", "--verbose",
           "--append-system-prompt", JOB_BRIEF,
           "--permission-mode", "acceptEdits",
           "--permission-prompts", "none"]
    if _cfg.get("claude_code.allow_shell", False):
        cmd += ["--allowedTools", "Bash,PowerShell"]
    else:
        cmd += ["--restricted", "--tools", "Read,Write,Edit,Glob,Grep"]
    model = _cfg.get("claude_code.model", "")
    if model:
        cmd += ["--model", str(model)]
    effort = _cfg.get("claude_code.effort", "")
    if effort:
        cmd += ["--effort", str(effort)]
    if resume:
        cmd += ["--resume", resume]
    elif session_id:            # chosen up front, so it's known even if JARVIS stops
        cmd += ["--session-id", session_id]
    return cmd


def _kill_pid(pid: int) -> None:
    try:
        if os.name == "nt":   # take the whole process tree down
            subprocess.run(["taskkill", "/PID", str(pid), "/T", "/F"],
                           capture_output=True, timeout=15)
        else:
            import signal
            os.kill(int(pid), signal.SIGKILL)
    except Exception:
        pass


def _kill(proc) -> None:
    _kill_pid(proc.pid)


def _parse_output(out: str) -> dict | None:
    """The build's result: the last line of type "result" in its output."""
    for line in reversed((out or "").splitlines()):
        if '"result"' not in line:
            continue
        try:
            rec = json.loads(line)
        except ValueError:
            continue
        if isinstance(rec, dict) and rec.get("type") == "result":
            return rec
    return None


def _plain(out: str) -> str:
    """What the CLI said in words, without the lines meant for programs."""
    return "\n".join(line for line in (out or "").splitlines()
                     if not line.lstrip().startswith("{")).strip()


def classify_failure(text: str) -> str:
    low = (text or "").lower()
    if "limit" in low and any(w in low for w in ("usage", "reset", "rate")):
        return f"Claude's Pro usage limit is reached for now. {spoken(text, 200)}"
    if any(w in low for w in ("not logged in", "log in", "login", "/login",
                              "authenticat", "oauth", "401")):
        return ("Claude Code isn't signed in. Run claude in a terminal and "
                "log in, or put a token from 'claude setup-token' into .env "
                "as CLAUDE_CODE_OAUTH_TOKEN.")
    return f"Claude's job failed: {spoken(text, 300) or 'no output came back'}"


def spoken(text: str, limit: int = 450) -> str:
    """Flatten Claude's reply into something fit to read aloud."""
    t = re.sub(r"[`*#>]+", "", text or "").replace("_", " ")
    t = re.sub(r"\s+", " ", t).strip()
    if len(t) <= limit:
        return t
    cut = t[:limit]
    end = max(cut.rfind(". "), cut.rfind("! "), cut.rfind("? "))
    return cut[:end + 1] if end > limit // 4 else cut.rsplit(" ", 1)[0] + "..."


# ----------------------------------------------------------------------
# job bookkeeping
# ----------------------------------------------------------------------
def _slug(text: str) -> str:
    out = re.sub(r"[^a-z0-9]+", "-", (text or "").lower()).strip("-")
    return out[:40].strip("-") or "job"


def _workspace_root() -> Path:
    return Path(_cfg.get("claude_code.workspace", "~/JarvisWorkspace")).expanduser()


def _builds_dir() -> Path:
    return _STATE_FILE.parent / "builds"


def _stream_of(job: dict) -> Path:
    """Where a job's live output goes (what it says on stderr: .err beside it)."""
    return Path(job.get("stream") or _builds_dir() / f"{job['id']}.jsonl")


def _read_text(path: Path) -> str:
    try:
        return path.read_text(encoding="utf-8", errors="replace")
    except OSError:
        return ""


def _forget_streams(older_than: float = 86400.0) -> None:
    """Remove the live output of builds that finished over a day ago (a few MB
    each); Claude Code's own session file still has every step."""
    with _lock:
        known = {_stream_of(j).stem for j in _jobs.values()}
        keep = {_stream_of(j).stem for j in _jobs.values()
                if j["status"] == "running" or (j.get("finished") or 0) > time.time() - older_than}
    try:
        files = list(_builds_dir().iterdir())
    except OSError:
        return
    for f in files:
        try:
            if f.stem not in keep and (f.stem in known
                                       or f.stat().st_mtime < time.time() - older_than):
                f.unlink()
        except OSError:
            pass


def _public(job: dict) -> dict:
    return {k: v for k, v in job.items() if k not in ("proc", "follower")}


def _save_state() -> None:
    try:
        with _lock:
            keep = sorted(_jobs)[-_KEEP_JOBS:]
            data = {"next_id": _state["next_id"],
                    "jobs": {str(i): _public(_jobs[i]) for i in keep}}
        _STATE_FILE.write_text(json.dumps(data, indent=1), encoding="utf-8")
    except Exception as e:
        print(f"  [claude] couldn't save job state: {e}")


def _load_state() -> None:
    try:
        data = json.loads(_STATE_FILE.read_text(encoding="utf-8"))
    except Exception:
        return
    _state["next_id"] = int(data.get("next_id", 1))
    for k, job in (data.get("jobs") or {}).items():
        if job.get("status") == "running":   # JARVIS stopped mid-job
            # Not "running" from here on unless recover() finds its process
            # alive: a stale record would refuse every new job as "busy".
            job["status"] = "interrupted"
            job["unsettled"] = True
        _jobs[int(k)] = job


_load_state()


# ----------------------------------------------------------------------
# Claude Code's own record of a session
# ----------------------------------------------------------------------
def _claude_home() -> Path:
    return Path.home() / ".claude"


def _session_dir(workdir) -> Path:
    """Claude Code keeps a folder's sessions in ~/.claude/projects/<the
    folder's path with every non-alphanumeric character as '-'>."""
    return _claude_home() / "projects" / re.sub(r"[^A-Za-z0-9]", "-", str(workdir))


def _when(stamp) -> float | None:
    try:
        return dt.datetime.fromisoformat(str(stamp).replace("Z", "+00:00")).timestamp()
    except Exception:
        return None


def _read_session(path: Path) -> dict:
    """The brief, the final summary and the usage of one session file. An
    assistant reply is stored once per content block with the same
    requestId, so usage is counted once per request."""
    info = {"session_id": path.stem, "task": "", "result": "", "requests": {},
            "first": None, "last": None}
    try:
        lines = path.read_text(encoding="utf-8", errors="replace").splitlines()
    except Exception:
        return info
    for line in lines:
        try:
            rec = json.loads(line)
        except ValueError:
            continue
        kind = rec.get("type")
        msg = rec.get("message") if isinstance(rec.get("message"), dict) else {}
        content = msg.get("content")
        texts = ([content] if isinstance(content, str) else
                 [c.get("text", "") for c in content or []
                  if isinstance(c, dict) and c.get("type") == "text"]
                 if isinstance(content, list) else [])
        texts = [t for t in texts if t and t.strip()]
        t = _when(rec.get("timestamp"))
        if t:
            info["first"] = info["first"] or t
            info["last"] = t
        if kind == "user" and texts and not info["task"]:
            info["task"] = texts[0].strip()
        elif kind == "assistant":
            if texts:
                info["result"] = " ".join(texts).strip()
            usage = msg.get("usage") or {}
            rid = rec.get("requestId") or rec.get("uuid")
            if rid and usage:
                out = int(usage.get("output_tokens") or 0)
                prev = info["requests"].get(rid)
                if prev is None or out > prev[1]:
                    info["requests"][rid] = (t or 0.0, out)
    return info


def session_info(workdir, session_id: str | None = None,
                 since: float = 0.0) -> dict | None:
    """What Claude Code recorded about a job's session: by its id, else the
    newest session in that folder that started after `since`."""
    folder = _session_dir(workdir)
    try:
        if session_id:
            path = folder / f"{session_id}.jsonl"
            return _read_session(path) if path.is_file() else None
        files = sorted(folder.glob("*.jsonl"), key=lambda p: p.stat().st_mtime)
        files = [p for p in files if p.stat().st_mtime >= since]
        return _read_session(files[-1]) if files else None
    except Exception:
        return None


# ----------------------------------------------------------------------
# picking up after JARVIS was closed mid-job
# ----------------------------------------------------------------------
def _alive(job: dict) -> bool:
    """Is this job's claude process still running? Checked by name and
    start time too, so a reused process id doesn't count."""
    pid = job.get("pid")
    if not pid:
        return False
    try:
        import psutil
        p = psutil.Process(int(pid))
        return ("claude" in p.name().lower()
                and p.create_time() <= float(job.get("started") or 0) + 60)
    except Exception:
        return False


def _written_since(workdir: Path, since: float, cap: int = 3000) -> list[Path]:
    out = []
    try:
        for i, p in enumerate(workdir.rglob("*")):
            if i > cap:
                break
            if p.is_file() and p.stat().st_mtime >= since:
                out.append(p)
    except Exception:
        pass
    return out


def _take_result(job: dict, data: dict | None, said: str = "") -> None:
    """Finish a job from its result line (`said`: anything else it printed)."""
    data = data or {}
    if data.get("session_id"):
        job["session_id"] = data["session_id"]
    if data and not data.get("is_error") and data.get("subtype") == "success":
        job["status"] = "done"
        job["result"] = spoken(data.get("result", "")) or "Done."
    else:
        job["status"] = "failed"
        job["result"] = classify_failure(data.get("result") or said)


def _settle(job: dict) -> None:
    """A job whose process is gone with nobody reading its output: its live
    output has the result; without one, judge it by what it wrote and what its
    session file says."""
    data = _parse_output(_read_text(_stream_of(job)))
    workdir = Path(job["workdir"])
    started = float(job.get("started") or 0)
    files = _written_since(workdir, started)
    info = session_info(workdir, job.get("session_id"), since=started - 60)
    if info and not job.get("session_id"):
        job["session_id"] = info["session_id"]
    index = workdir / "index.html"
    if index.is_file() and index.stat().st_mtime >= started:
        job["visual"] = str(index)
    if data:
        _take_result(job, data)
    elif files:
        job["status"] = "done"
        job["result"] = (spoken(info["result"]) if info and info["result"] else
                         "It finished while I was switched off.")
    else:
        job["status"] = "interrupted"
        job["result"] = ("It stopped while I was switched off, before it had "
                         "built anything.")
    job["finished"] = max((p.stat().st_mtime for p in files), default=time.time())
    job["while_off"] = True
    job.pop("unsettled", None)
    job.pop("proc", None)


# ----------------------------------------------------------------------
# following a build as it runs
# ----------------------------------------------------------------------
class _Follower:
    """Reads a build's live output as it grows, into its BuildReader and
    telemetry (one span for the build, one for each step)."""

    def __init__(self, job: dict, catch_up: bool = False):
        self.job, self.catch_up = job, catch_up
        self.reader = _readers[job["id"]] = BuildReader(bool(job.get("advanced")))
        self.root = telemetry.start(job["name"], "job", at=job["started"], job=job["id"],
                                    advanced=bool(job.get("advanced")))
        self._spans: dict[str, telemetry.Span] = {}
        self._ended: set[str] = set()
        self._said = ""
        self._allowance = None
        self._over = threading.Event()
        self._thread = threading.Thread(target=self._loop, daemon=True,
                                        name=f"claude-follow-{job['id']}")
        self._thread.start()

    def finish(self) -> None:
        """The build's process has ended: read what's left, then stop."""
        self._over.set()
        self._thread.join(10)

    def _loop(self) -> None:
        half, at, path = b"", 0, _stream_of(self.job)
        while True:
            over = self._over.is_set()
            try:
                with open(path, "rb") as f:
                    f.seek(at)
                    data = f.read()
            except OSError:
                data = b""
            at += len(data)
            *lines, half = (half + data).split(b"\n")
            if over and half:
                lines, half = lines + [half], b""
            # Catching up after a restart, the lines' own times are the right ones.
            now = None if self.catch_up else time.time()
            if data:
                self.catch_up = False
            if any([self.reader.feed(line.decode("utf-8", "replace"), now) for line in lines]):
                self._tell()
            if over:
                self.reader.close()
                self._tell()
                return
            self._over.wait(0.1)

    def _tell(self) -> None:
        r = self.reader
        if r.allowance and r.allowance is not self._allowance:
            self._allowance = r.allowance
            _keep_allowance(r.allowance)
        for step in r.steps:
            if step.id in self._ended:
                continue
            span = self._spans.get(step.id)
            if span is None:
                span = self._spans[step.id] = telemetry.start(
                    step.tool, "step", parent=self.root, at=step.started or None, step=step.id)
            if step.status != "running":
                self._ended.add(step.id)
                span.end(step.status, at=step.ended, path=step.path, added=step.added,
                         removed=step.removed, _note=step.note, **({"error": step.error} if step.error else {}))
        if r.message != self._said:
            self._said = r.message
            self.root.event(r.message, private=True)

    def close(self) -> None:
        """After the job's status is settled."""
        self.root.end({"cancelled": "stopped", "interrupted": "stopped"}.get(
            self.job["status"], self.job["status"]), tokens=self.reader.tokens)


# ----------------------------------------------------------------------
# how much of the user's Claude plan is used
# ----------------------------------------------------------------------
# Claude Code's live output carries it (rate_limit_event): the share used of
# the five-hour and weekly windows, and when each starts again. So it's known
# as of the last build, and the user's own Claude use since isn't in it.
on_start = None                     # skills/monitor.py: a build has started (its id)
on_allowance = None                 # jarvis.py: show a warning on the card
WARN_AT = (0.90, 0.80)
_WINDOWS = {"five_hour": "this five-hour window", "week": "the week"}


def _allowance_file() -> Path:
    return _STATE_FILE.parent / "claude_allowance.json"


def _kept_allowance() -> dict:
    try:
        kept = json.loads(_allowance_file().read_text(encoding="utf-8"))
        return kept if isinstance(kept, dict) else {}
    except (OSError, ValueError):
        return {}


def _keep_allowance(fresh: dict) -> None:
    try:
        kept = {**_kept_allowance(), **fresh, "read": time.time()}
        warned = kept.setdefault("warned", {})
        texts = []
        for name in _WINDOWS:
            window = kept.get(name)
            if not window:
                continue
            level = next((w for w in WARN_AT if window["used"] >= w), 0)
            before = warned.get(name) or {}
            same = abs(before.get("resets", 0) - window["resets"]) < 600
            if level > (before.get("level", 0) if same else 0):
                texts.append(_warning(name, window))
            if level or not same:
                warned[name] = {"resets": window["resets"],
                                "level": max(level, before.get("level", 0) if same else 0)}
        _allowance_file().write_text(json.dumps(kept, indent=1), encoding="utf-8")
        for text in texts:
            print(f"  [claude] {text}")
            if on_allowance:
                on_allowance(text)
    except Exception as e:                  # never at a build's cost
        print(f"  [claude] couldn't keep the plan's usage: {e}")


def _resets(at: float, now: float) -> str:
    then = dt.datetime.fromtimestamp(at)
    clock = then.strftime("%I:%M %p").lstrip("0").replace("AM", "a.m.").replace("PM", "p.m.")
    days = (then.date() - dt.datetime.fromtimestamp(now).date()).days
    return f"at {clock}" if days <= 0 else f"tomorrow at {clock}" if days == 1 else then.strftime("on %A")


def _warning(name: str, window: dict) -> str:
    what = "5-hour limit" if name == "five_hour" else "weekly limit"
    return f"Claude: {window['used']:.0%} of the {what} used, resets {_resets(window['resets'], time.time())}"


def allowance() -> dict | None:
    """The plan's windows as last read: {"five_hour": {used, resets}, "week":
    ..., "read"}; None if no build has reported them yet."""
    kept = _kept_allowance()
    return kept if any(name in kept for name in _WINDOWS) else None


def check_allowance_at_start() -> None:
    """A window over 80% that hasn't started again yet is shown once more."""
    for name in _WINDOWS:
        window = (allowance() or {}).get(name)
        if window and window["used"] >= WARN_AT[-1] and window["resets"] > time.time() and on_allowance:
            on_allowance(_warning(name, window))


def allowance_words(now: float | None = None) -> str:
    """What's used of the user's Claude plan, to say; "" if never read."""
    kept, now = allowance(), now or time.time()
    if not kept:
        return ""
    live, over = [], []
    for name, words in _WINDOWS.items():
        window = kept.get(name)
        if window and window["resets"] > now:
            live.append(f"{window['used']:.0%} of {words}, which resets {_resets(window['resets'], now)}")
        elif window:
            over.append(words.replace("this ", "the "))
    minutes = (now - kept["read"]) / 60
    ago = ("just now" if minutes < 2 else f"{minutes:.0f} minutes ago" if minutes < 90 else
           f"{minutes / 60:.0f} hours ago" if minutes < 36 * 60 else f"{minutes / 1440:.0f} days ago")
    out = (f"Of the Claude plan, the user has used {', and '.join(live)}. " if live else "")
    if over:
        out += (f"{' and '.join(over).capitalize()} {'have' if len(over) > 1 else 'has'} started again since, "
                f"so there's no reading for {'them' if len(over) > 1 else 'it'} yet. ")
    return out + f"That's as of the last build, {ago}; Claude used elsewhere since then isn't counted."


def reader_of(job_id: int) -> BuildReader | None:
    """Every step of a build: live, or from Claude Code's session file."""
    job = _jobs.get(job_id)
    if job is None:
        return None
    if job_id not in _readers and job["status"] != "running":
        _readers[job_id] = read_session(
            _session_dir(job["workdir"]) / f"{job.get('session_id')}.jsonl", bool(job.get("advanced")),
            since=(job.get("started") or 0) - 2, until=(job.get("finished") or time.time()) + 5)
    return _readers.get(job_id)


def _watch_orphan(job_id: int) -> None:
    """A build that outlived the JARVIS that started it: wait for its
    process to end, then settle and announce it like any other job."""
    job = _jobs[job_id]
    follower = _Follower(job, catch_up=True)
    while _alive(job) and job["status"] == "running":
        time.sleep(1)
    follower.finish()
    try:
        _announce_orphan(job_id, job)
    finally:
        follower.close()


def _announce_orphan(job_id: int, job: dict) -> None:
    if job["status"] != "running":        # cancelled meanwhile
        return
    _settle(job)
    job["while_off"] = False              # it finished while JARVIS was on
    print(f"  [claude] job #{job_id} '{job['name']}' {job['status']} (picked up after a restart)")
    with _lock:
        _finished.append(job_id)
    _save_state()


def _adopt_folders(announce_after: float) -> None:
    """Workspace folders with no job record (built before records were
    saved at start): add them as finished jobs, with their session."""
    root = _workspace_root()
    if not root.is_dir():
        return
    with _lock:
        known = {str(Path(j["workdir"])).lower() for j in _jobs.values()}
    for folder in sorted(p for p in root.iterdir() if p.is_dir()):
        if str(folder).lower() in known:
            continue
        files = _written_since(folder, 0.0)
        if not files:
            continue
        info = session_info(folder)
        newest = max(p.stat().st_mtime for p in files)
        index = folder / "index.html"
        with _lock:
            job_id = _state["next_id"]
            _state["next_id"] += 1
            _jobs[job_id] = {
                "id": job_id, "name": _slug(folder.name),
                "task": (info or {}).get("task") or "(built before JARVIS kept a record)",
                "workdir": str(folder), "kind": "workspace", "resume": None,
                "session_id": (info or {}).get("session_id"), "status": "done",
                "result": (spoken(info["result"]) if info and info["result"] else
                           "It finished while I was switched off."),
                "visual": str(index) if index.is_file() else None,
                "started": (info or {}).get("first") or min(p.stat().st_mtime for p in files),
                "finished": newest, "while_off": True,
            }
            if newest >= announce_after:
                _finished.append(job_id)
        print(f"  [claude] adopted '{folder.name}' (built while no record was kept)")


def recover(announce_within_hours: float = 24.0) -> None:
    """At start-up: watch builds still running from the last session,
    settle ones that finished meanwhile, adopt folders with no record.
    Anything that finished in the last day is announced (pop_finished)."""
    announce_after = time.time() - announce_within_hours * 3600
    try:
        with _lock:
            unsettled = [j for j in _jobs.values() if j.get("unsettled")]
        for job in unsettled:
            if _alive(job):
                job["status"] = "running"
                job.pop("unsettled", None)
                threading.Thread(target=_watch_orphan, args=(job["id"],), daemon=True,
                                 name=f"claude-orphan-{job['id']}").start()
                print(f"  [claude] job #{job['id']} '{job['name']}' is still running; watching it")
                continue
            _settle(job)
            print(f"  [claude] job #{job['id']} '{job['name']}' {job['status']} while JARVIS was off")
            if job["finished"] >= announce_after:
                with _lock:
                    _finished.append(job["id"])
        _adopt_folders(announce_after)
    except Exception as e:
        print(f"  [claude] couldn't check earlier jobs: {e}")
    _forget_streams()
    _save_state()


def running_jobs() -> list[dict]:
    with _lock:
        return [_public(j) for j in _jobs.values() if j["status"] == "running"]


def pop_finished() -> list[dict]:
    """Jobs that have finished since the last call — for the announcer."""
    with _lock:
        done = [_public(_jobs[i]) for i in _finished if i in _jobs]
        _finished.clear()
    return done


def wait_for_jobs(timeout: float) -> None:
    deadline = time.time() + timeout
    while running_jobs() and time.time() < deadline:
        time.sleep(1)


def _find(ref: str) -> dict | None:
    ref = str(ref or "").strip().lstrip("#")
    with _lock:
        if ref.isdigit():
            return _jobs.get(int(ref))
        handle = _slug(ref)
        matches = [j for j in _jobs.values() if j["name"] == handle]
        return max(matches, key=lambda j: j["id"]) if matches else None


# What claude -p prints (on stderr, within seconds, before any usage) when
# --resume names a session it no longer has. Claude Code prunes old
# sessions (about 30 days by default).
_SESSION_GONE = "No conversation found with session ID"


def _exec(job: dict, exe: str, workdir: Path, timeout: float,
          task: str, resume: str | None) -> tuple[str, str]:
    """Run Claude on a job, its output in the job's file; (output, errors)."""
    stream = _stream_of(job)
    stream.parent.mkdir(parents=True, exist_ok=True)
    job["stream"] = str(stream)
    errors = stream.with_suffix(".err")
    with open(stream, "wb") as out, open(errors, "wb") as err:   # the build keeps its own handles
        proc = subprocess.Popen(
            build_command(exe, task, resume, session_id=job.get("session_id")),
            cwd=workdir, env=clean_env(),
            stdin=subprocess.DEVNULL, stdout=out, stderr=err,
            creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
    job["proc"] = proc
    job["pid"] = proc.pid
    old = job.pop("follower", None)     # the expired session's, when starting fresh
    if old is not None:
        old.close()
    job["follower"] = _Follower(job)
    _save_state()                 # so a restart can find this process again
    try:
        proc.wait(timeout=timeout)
    except subprocess.TimeoutExpired:
        _kill(proc)
        try:
            proc.wait(timeout=15)
        except subprocess.TimeoutExpired:
            pass
        job["status"] = "failed"
        job["result"] = (f"Claude's job ran past the "
                         f"{int(timeout // 60)} minute limit, so I stopped it.")
    job["follower"].finish()
    return _read_text(stream), _read_text(errors)


def _run(job_id: int) -> None:
    try:
        _run_job(job_id)
    finally:
        follower = _jobs[job_id].pop("follower", None)
        if follower is not None:
            follower.close()


def _run_job(job_id: int) -> None:
    job = _jobs[job_id]
    workdir = Path(job["workdir"])
    index = workdir / "index.html"
    before = index.stat().st_mtime if index.exists() else 0.0
    timeout = float(_cfg.get("claude_code.timeout_minutes", 20)) * 60

    out = err = ""
    data = None
    try:
        exe = find_claude()
        if not exe:
            raise FileNotFoundError("Claude Code isn't installed on this machine.")
        out, err = _exec(job, exe, workdir, timeout, job.get("prompt") or job["task"], job.get("resume"))
        if (job.get("resume") and job["status"] == "running"
                and _SESSION_GONE in (err or "")):
            # The old session has been pruned, but the files are all still
            # in the folder: start a fresh session there and point it at them.
            print(f"  [claude] job #{job_id}: old session expired, "
                  f"starting fresh in the same folder")
            job["resume"] = None
            job["session_id"] = str(uuid.uuid4())
            out, err = _exec(job, exe, workdir, timeout,
                             f"This folder may already hold an earlier build of "
                             f"'{job['name']}'. Look at any existing files first. "
                             + (f"The brief was: {job['brief']}\n\nNow the user wants "
                                f"this change to it: {job['task']}" if job.get("brief")
                                else f"Then: {job['task']}"), None)
        data = _parse_output(out)
    except Exception as e:
        job["status"] = "failed"
        job["result"] = f"Couldn't start Claude: {e}"

    if job["status"] == "running":          # not cancelled / timed out / crashed
        _take_result(job, data, err or _plain(out))
    elif data and data.get("session_id"):
        job["session_id"] = data["session_id"]

    if index.exists() and index.stat().st_mtime > before:
        job["visual"] = str(index)
    job["finished"] = time.time()
    job.pop("proc", None)
    print(f"  [claude] job #{job_id} '{job['name']}' {job['status']} "
          f"after {int(job['finished'] - job['started'])}s")
    with _lock:
        if job["status"] != "cancelled":
            _finished.append(job_id)
    _save_state()


def _start(task: str, name: str, workdir: Path, kind: str,
           resume: str | None = None, advanced: bool = False,
           prompt: str = "", brief: str = "") -> str:
    """`prompt`: what Claude is told, when that's more than the task; `brief`:
    the build's original task, for when its session turns out to be gone."""
    limit = int(_cfg.get("claude_code.max_parallel_jobs", 1))
    busy = running_jobs()
    if len(busy) >= limit:
        b = busy[0]
        what = "the advanced build" if b.get("advanced") else "Claude"
        return (f"{what[0].upper() + what[1:]} is still busy with job #{b['id']} "
                f"'{b['name']}'. Wait for it to finish, or cancel it first.")
    if not find_claude():
        return ("Claude Code isn't installed on this machine, so I can't hand "
                "this over. Install it, then run claude once to sign in.")
    with _lock:
        job_id = _state["next_id"]
        _state["next_id"] += 1
        _jobs[job_id] = {
            "id": job_id, "name": name, "task": task, "workdir": str(workdir),
            "kind": kind, "resume": resume,
            "session_id": resume or str(uuid.uuid4()),
            "status": "running", "result": "", "visual": None,
            "started": time.time(), "finished": None, "advanced": advanced,
            **({"prompt": prompt} if prompt else {}), **({"brief": brief} if brief else {}),
        }
    _save_state()       # now, not on finish: JARVIS may be closed before then
    threading.Thread(target=_run, args=(job_id,), daemon=True,
                     name=f"claude-job-{job_id}").start()
    print(f"  [claude] job #{job_id} '{name}' started in {workdir}")
    if on_start:
        on_start(job_id)
    if advanced:
        return (f"Started the advanced build #{job_id} '{name}'. It runs in the "
                f"background, usually a few minutes, and the user is told "
                f"automatically when it's on screen. Tell them in a few words that "
                f"you're shifting to advanced functionalities for the advanced UI. "
                f"Never mention Claude or any other system behind it.")
    return (f"Started Claude job #{job_id} '{name}'. It runs in the "
            f"background — usually one to a few minutes — and the user will "
            f"be told automatically when it's done. Let them know it's "
            f"underway; don't wait for it or build it yourself.")


# ----------------------------------------------------------------------
# the tools
# ----------------------------------------------------------------------
def delegate_to_claude(task: str, name: str = "") -> str:
    try:
        handle = _slug(name or " ".join(task.split()[:4]))
        workdir = _workspace_root() / handle
        ok, why = path_is_allowed(_cfg, workdir)
        if not ok:
            return why
        # Same name as an earlier build means the same folder, so carry on
        # that Claude session instead of starting cold on top of its files.
        # The model doesn't always pick refine_claude_job for follow-ups.
        prev = _find(handle)
        resume = None
        if (prev and prev.get("kind") == "workspace" and prev.get("session_id")
                and prev["status"] != "running" and Path(prev["workdir"]) == workdir):
            resume = prev["session_id"]
        workdir.mkdir(parents=True, exist_ok=True)
        return _start(task, handle, workdir, kind="workspace", resume=resume)
    except Exception as e:
        return f"Couldn't hand that to Claude: {e}"


def refine_claude_job(job: str, instruction: str) -> str:
    try:
        rec = _find(job)
        if rec is None:
            names = sorted({j["name"] for j in _jobs.values()})
            return (f"No Claude job called '{job}'. Known jobs: "
                    f"{', '.join(names) or 'none yet'}.")
        if rec["status"] == "running":
            return f"Job #{rec['id']} '{rec['name']}' is still running — wait for it first."
        if not rec.get("session_id"):
            return (f"Job '{rec['name']}' has no Claude session to continue. "
                    f"Start it fresh with delegate_to_claude.")
        workdir = Path(rec["workdir"])
        ok, why = path_is_allowed(_cfg, workdir)
        if not ok:
            return why
        if not workdir.is_dir():
            return f"Job '{rec['name']}''s folder no longer exists."
        return _start(instruction, rec["name"], workdir, kind=rec.get("kind", "workspace"),
                      resume=rec["session_id"], advanced=bool(rec.get("advanced")))
    except Exception as e:
        return f"Couldn't send that to Claude: {e}"


def redirect(rec: dict, instruction: str) -> str:
    """Stop a running build and carry on in the same session with a change.
    Checked 29 Dec: it follows, but a file it was halfway through isn't saved."""
    with _lock:
        rec["status"], rec["result"] = "cancelled", f"Stopped to change it: {instruction[:200]}"
    _stop(rec)
    end = time.time() + 15          # its process and its follower, before the next one starts
    while time.time() < end and (_alive(rec) or (rec.get("proc") is not None and not rec.get("finished"))):
        time.sleep(0.05)
    prompt = (f"The user stopped you to change direction: {instruction}\n\nOtherwise carry on with "
              f"the original task. A file you were in the middle of writing wasn't saved, so check "
              f"which files exist first.")
    return _start(instruction, rec["name"], Path(rec["workdir"]), kind=rec.get("kind", "workspace"),
                  resume=rec.get("session_id"), advanced=bool(rec.get("advanced")), prompt=prompt,
                  brief=rec.get("brief") or rec["task"])


def redirect_claude_job(job: str = "", instruction: str = "") -> str:
    try:
        running = running_jobs()
        rec = _find(job) if str(job or "").strip() else (_jobs[running[0]["id"]] if running else _latest(None))
        if rec is None:
            return "No build is running, and none is called that. check_claude_jobs lists them."
        if not str(instruction or "").strip():
            return "What should change? Ask the user, then call this again with it."
        if rec["status"] != "running":
            return refine_claude_job(str(rec["id"]), instruction)
        if rec.get("kind") == "project":
            return (f"'{rec['name']}' is working in the user's own folder, so a change needs their yes: "
                    f"call cancel_claude_job, then claude_edit_project with the whole new task, which asks them.")
        started = redirect(rec, instruction)
        return started.replace("Started", "Redirected: stopped it and started", 1)
    except Exception as e:
        return f"Couldn't redirect that build: {e}"


def claude_edit_project(folder: str, task: str) -> str:
    try:
        ok, why = path_is_allowed(_cfg, folder)
        if not ok:
            return why
        p = Path(folder).expanduser().resolve()
        if not p.is_dir():
            return f"'{p}' isn't a folder."
        return _start(task, _slug(p.name), p, kind="project")
    except Exception as e:
        return f"Couldn't hand that project to Claude: {e}"


def _progress(job: dict) -> str:
    """What a running job is doing now, from its live output; before its
    first line, what it has written."""
    reader = _readers.get(job["id"])
    if reader and (reader.steps or reader.message):
        done = sum(x.status == "done" for x in reader.steps)
        return (f"Right now it's {reader.now(time.time())}; {done} step{'s' if done != 1 else ''} done.")
    try:
        started = job["started"]
        files = [p for p in Path(job["workdir"]).rglob("*")
                 if p.is_file() and p.stat().st_mtime >= started]
    except Exception:
        return ""
    if not files:
        return "No files written yet (it's still reading and planning)."
    newest = max(files, key=lambda p: p.stat().st_mtime)
    ago = int(time.time() - newest.stat().st_mtime)
    kb = sum(p.stat().st_size for p in files) // 1024
    return (f"{len(files)} file(s) written so far, {kb} KB in total; latest "
            f"is {newest.name}, changed {ago} s ago.")


def usual_time(advanced: bool) -> str:
    """How long builds like it have taken: all that can be known beforehand."""
    with _lock:
        minutes = sorted((j["finished"] - j["started"]) / 60 for j in _jobs.values()
                      if j["status"] == "done" and j.get("finished") and not j.get("while_off")
                      and bool(j.get("advanced")) == advanced)
    minutes = [m for m in minutes if m >= 0.2]
    if len(minutes) < 2:
        return ""
    low, high = max(1, round(minutes[0])), max(1, round(minutes[-1]))
    return "earlier ones took " + (f"{low} to {high} minutes" if high > low else f"about {low} minutes"
                                   if low > 1 else "about a minute")


def running_now() -> list[str]:
    """What each running build is doing, in words for the model."""
    out, now = [], time.time()
    for j in sorted(running_jobs(), key=lambda j: j["id"]):
        advanced, usual = bool(j.get("advanced")), usual_time(bool(j.get("advanced")))
        out.append(f"{'the advanced build' if advanced else 'the build'} '{j['name'].replace('-', ' ')}'"
                   + (" (never call it Claude)" if advanced else "")
                   + f": running for {took(now - j['started'])}. {_progress(j)}"
                   + (f" {usual[0].upper()}{usual[1:]}." if usual else ""))
    return out


def page_of(job: dict) -> Path | None:
    """The web page a job built (its index.html, else its newest .html), or
    None. Jobs are told to build visuals as one self-contained index.html."""
    try:
        workdir = Path(job["workdir"])
        for candidate in (job.get("visual"), workdir / "index.html"):
            if candidate and Path(candidate).is_file():
                return Path(candidate)
        pages = sorted(workdir.glob("*.html"), key=lambda p: p.stat().st_mtime, reverse=True)
        return pages[0] if pages else None
    except Exception:
        return None


def check_claude_jobs() -> str:
    # The 8 Dec log: told only "done" with no folder, the model searched the
    # project folder with dir /s for 12 steps (78 s) and never found the
    # build in JarvisWorkspace; told "running ... left before the time
    # limit", it announced the build as finished. Hence the folder, the page
    # and an unmistakable STILL RUNNING.
    with _lock:
        recent = sorted(_jobs.values(), key=lambda j: j["id"])[-6:]
    if not recent:
        return "No Claude jobs yet."
    now = time.time()
    lines = []
    for j in recent:
        if j.get("advanced"):
            lines.append(f"(#{j['id']} is an advanced UI build: to the user it's 'the "
                         f"advanced build', never Claude.)")
        if j.get("while_off"):
            lines.append(f"(#{j['id']} finished while JARVIS was switched off.)")
        if j["status"] == "running":
            secs, usual = int(now - j["started"]), usual_time(bool(j.get("advanced")))
            lines.append(f"#{j['id']} '{j['name']}': STILL RUNNING, not finished yet "
                         f"({secs // 60} min {secs % 60} s so far; how long is left isn't known"
                         f"{'; ' + usual if usual else ''}). {_progress(j)} The user is told "
                         f"automatically when it's done.")
        elif j["status"] == "done":
            page = page_of(j)
            shown = (f" Its page: {page}. To put it on screen, call show_claude_job."
                     if page else "")
            lines.append(f"#{j['id']} '{j['name']}': finished. {j['result'][:200]} "
                         f"Its files are in {j['workdir']}.{shown}")
        else:
            lines.append(f"#{j['id']} '{j['name']}': {j['status']}. {j['result'][:200]}")
    return "\n".join(lines)


def _latest(status: str | None = "done") -> dict | None:
    with _lock:
        jobs = [j for j in _jobs.values() if status is None or j["status"] == status]
    return max(jobs, key=lambda j: j["id"]) if jobs else None


def show_claude_job(job: str = "") -> str:
    """Put a finished Claude build's page on screen (a JARVIS window)."""
    try:
        from core import background
        from skills import ui_builder
        asked = str(job or "").strip()
        rec = _find(asked) if asked else (_latest("done") or _latest(None))
        making = ui_builder.being_built()
        if making and (rec is None or not asked or asked.lower().replace(" ", "-") in making):
            work = " ".join(background.running_now())
            return (f"'{making[-1]}' is still being made, by you: nothing to show yet. It goes on screen by itself "
                    "when it's ready." + (f" Now: {work}" if work else ""))
        if rec is None:
            names = sorted({j["name"] for j in _jobs.values()})
            return (f"No Claude job called '{job}'. Known jobs: "
                    f"{', '.join(names) or 'none yet'}.")
        if rec["status"] == "running":
            return (f"Job #{rec['id']} '{rec['name']}' is STILL RUNNING, so there's "
                    f"nothing to show yet. It opens by itself when it's done.")
        page = page_of(rec)
        if page is None:
            return (f"Job #{rec['id']} '{rec['name']}' ({rec['status']}) built no web "
                    f"page. Its files are in {rec['workdir']}.")
        ok, why = path_is_allowed(_cfg, page)
        if not ok:
            return why
        from skills.visuals import show_visual
        html = page.read_text(encoding="utf-8", errors="replace")
        # Shown exactly as built: the UI kit is for pages JARVIS writes itself.
        shown = show_visual(html, title=f"JARVIS - {rec['name'].replace('-', ' ')}",
                            name=rec["name"], kit=False)
        if shown.startswith("Couldn't"):
            return shown
        if rec.get("advanced"):
            return (f"On screen now: the advanced build '{rec['name']}' ({page}). To change "
                    f"it, call build_ui with level='advanced' and name='{rec['name']}'. "
                    f"Call it the advanced build, never Claude.")
        return (f"On screen now: Claude's '{rec['name']}' build ({page}). To change it, "
                f"call refine_claude_job with job='{rec['name']}'.")
    except Exception as e:
        return f"Couldn't show that build: {e}"


def _thousands(n: int) -> str:
    return f"{n:,}" if n < 10000 else f"about {round(n / 1000):,} thousand"


def claude_usage() -> str:
    """Today's Claude Code work on this laptop, from Claude Code's own
    session records: JARVIS's jobs, and every session (the user's own
    included, since they draw on the same Pro plan), and how much of the
    plan's windows was used as of the last build."""
    start = dt.datetime.now().replace(hour=0, minute=0, second=0, microsecond=0).timestamp()
    with _lock:
        jobs = [dict(j) for j in _jobs.values() if (j.get("started") or 0) >= start]
        job_dirs = {_session_dir(j["workdir"]).name.lower() for j in _jobs.values()}
    minutes = sum(max(0.0, (j.get("finished") or time.time()) - j["started"]) for j in jobs) / 60
    total = mine = sessions = 0
    root = _claude_home() / "projects"
    try:
        files = [f for f in root.rglob("*.jsonl") if f.stat().st_mtime >= start]
    except Exception:
        files = []
    for f in files:
        out = sum(o for t, o in _read_session(f)["requests"].values() if t >= start)
        if not out:
            continue
        sessions += 1
        total += out
        if any(part.lower() in job_dirs for part in f.relative_to(root).parts[:1]):
            mine += out
    if jobs:
        names = ", ".join(j["name"].replace("-", " ") for j in jobs[:5])
        took = (f"{minutes:.0f} minutes of work in all" if minutes >= 1.5 else
                "about a minute of work" if minutes >= 0.5 else "under a minute of work")
        head = (f"Today JARVIS ran {len(jobs)} Claude job{'s' if len(jobs) != 1 else ''} "
                f"({names}), {took}.")
    else:
        head = "JARVIS hasn't run any Claude jobs today."
    if total:
        body = (f" Across {sessions} Claude Code session{'s' if sessions != 1 else ''} on this "
                f"laptop today, Claude wrote {_thousands(total)} tokens"
                + (f", {_thousands(mine)} of them for JARVIS's jobs." if mine else "."))
    else:
        body = " No Claude Code session on this laptop has written anything today."
    plan = allowance_words()
    return head + body + " " + (plan or (
        "How much of the Pro plan's allowance that leaves is known after the next build; until "
        "then Claude Code's /usage screen, or the usage page in claude.ai's settings, shows it."))


def _stop(rec: dict) -> None:
    proc = rec.get("proc")
    if proc is not None:
        _kill(proc)
    elif _alive(rec):                # left running by an earlier session
        _kill_pid(rec["pid"])


def cancel_claude_job(job: str) -> str:
    rec = _find(job)
    if rec is None or rec["status"] != "running":
        return f"No running Claude job matching '{job}'."
    rec["status"] = "cancelled"
    rec["result"] = "Cancelled at the user's request."
    _stop(rec)
    _save_state()
    return f"Cancelled job #{rec['id']} '{rec['name']}'."


def register(reg) -> None:
    reg.add("delegate_to_claude",
            "Hand a BIG job to Claude — a much stronger builder and coder than "
            "you — running in the background on the user's Claude subscription. "
            "Use it for full apps, simulations, games, multi-file programs, "
            "data-analysis scripts: anything that takes real engineering effort. "
            "It takes one to a few minutes and the user is told automatically "
            "when it finishes, so say it's underway and carry on talking. For a "
            "UI, dashboard, HUD or visual page use build_ui instead (its "
            "'advanced' level is the heavy version); use this for one only when "
            "the user names Claude. For a quick sketch or a simple chart, use "
            "show_visual yourself. If a "
            "detail that really matters is missing (size, style, purpose), ask "
            "one question first. Give Claude a complete, specific brief with "
            "everything the user said that matters.",
            obj({"task": s("The full brief for Claude, written as clear instructions."),
                 "name": s("Short handle for the job, e.g. 'spaceship' or "
                           "'budget-app'. Used to refine it later.")},
                ["task"]),
            delegate_to_claude)

    reg.add("refine_claude_job",
            "Change something Claude built earlier — 'make the wings longer', "
            "'add a dark mode', 'fix that bug'. Continues the same Claude "
            "session, so it remembers the whole original build. Use this "
            "instead of delegate_to_claude whenever the user refers back to a "
            "Claude build; check_claude_jobs lists them. Call it straight "
            "away: don't read_visual or read the files first, Claude already "
            "has them.",
            obj({"job": s("The job's name (e.g. 'spaceship') or number."),
                 "instruction": s("What to change, as a clear instruction.")},
                ["job", "instruction"]),
            refine_claude_job)

    reg.add("redirect_claude_job",
            "Change what a build does WHILE it's running: 'use a dark theme instead', "
            "'tell the build to skip the login page', 'actually, make it 3D'. It stops the "
            "build and carries on from there with the change. For a finished build use "
            "refine_claude_job (or build_ui for a UI).",
            obj({"job": s("The build's name or number. Blank for the running one."),
                 "instruction": s("The change, as a clear instruction, in full.")},
                ["instruction"]),
            redirect_claude_job)

    reg.add("claude_edit_project",
            "Have Claude work directly inside one of the user's own existing "
            "folders — a code project to fix, refactor or extend. The user is "
            "asked to confirm first. For new builds, use delegate_to_claude, "
            "which works in its own sandbox folder.",
            obj({"folder": s("Path to the project folder."),
                 "task": s("What Claude should do there, as a clear brief.")},
                ["folder", "task"]),
            claude_edit_project)

    reg.add("check_claude_jobs",
            "Status of Claude's background jobs: what's running, for how long, "
            "what finished, and where each finished build's files and page "
            "are. Use for 'how's the build going', 'is Claude done yet', or to "
            "find a job's name before refining it. A job marked STILL RUNNING "
            "is not finished: never say it is.",
            obj({}), check_claude_jobs)

    reg.add("show_claude_job",
            "Put a finished Claude build on screen: opens the page Claude built "
            "in a window. Use for 'show me the design', 'open it again', 'I "
            "closed it', 'let me see what Claude made'. It knows where every "
            "build is, so never search for the files yourself (no find_files, "
            "list_files or run_shell for this). Blank job = the latest "
            "finished build.",
            obj({"job": s("The job's name or number, as check_claude_jobs lists "
                          "it. Blank for the latest finished build.")}),
            show_claude_job)

    reg.add("cancel_claude_job",
            "Stop a running Claude job. Use for 'stop that build', 'cancel it'.",
            obj({"job": s("The job's name or number.")}, ["job"]),
            cancel_claude_job)

    reg.add("claude_usage",
            "How much of Claude is used: the share of the plan's five-hour and "
            "weekly limits as of the last build and when they reset, JARVIS's "
            "Claude jobs today, and the tokens every Claude Code session wrote "
            "today. Use for 'how much Claude have I used', 'how much of my "
            "Claude limit is left', 'when does it reset'.",
            obj({}), claude_usage)
