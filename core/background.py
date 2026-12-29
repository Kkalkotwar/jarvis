"""Work that finishes after the turn that asked for it.

A long document takes the stronger model a minute or so to write. Making
the user wait through that would break the latency rule, so the tool
starts it here and returns at once; jarvis.py's background watcher says
"your document is ready" when it's done and tells the brain (add_note), so
"open it" or "add a section" work afterwards.
"""

from __future__ import annotations

import threading
import time

from core import telemetry
from core.telemetry import within

_lock = threading.Lock()
_finished: list[dict] = []
_running: dict[int, dict] = {}      # task id -> label, step, since
_here = threading.local()           # the job this thread works on
_next_id = 1


def run(label: str, work) -> int:
    """Run work() on a daemon thread. It returns (spoken, note): the
    sentence JARVIS says when it's done, and what the brain is told.
    Anything it raises becomes a spoken failure instead."""
    global _next_id
    with _lock:
        task_id, _next_id = _next_id, _next_id + 1
        job = _running[task_id] = {"label": label, "step": "", "since": time.time(), "span": None,
                                   "root": telemetry.start(label, "work")}

    def go() -> None:
        _here.job, status = job, "done"
        try:
            with within(job["root"]):
                spoken, note = work()
            item = {"id": task_id, "label": label, "ok": True,
                    "spoken": spoken, "note": note}
        except Exception as e:
            print(f"   [background] {label} failed: {str(e)[:200]}")
            # Spoken: the reason up to any technical detail in brackets.
            reason, status = str(e).split(" (")[0][:160], "failed"
            job["root"].event(reason, level="error")
            item = {"id": task_id, "label": label, "ok": False,
                    "spoken": f"the {label} didn't work out. {reason}",
                    "note": f"Background task '{label}' failed: {e}"}
        if job["span"]:
            job["span"].end(status)
        job["root"].end(status)
        with _lock:
            _running.pop(task_id, None)
            _finished.append(item)

    threading.Thread(target=go, daemon=True, name=f"background-{task_id}").start()
    return task_id


def step(text: str) -> None:
    """What the job on this thread does from now on ("writing it", "putting
    it in Word"), for the monitor and for "how's it going?". Outside a job,
    nothing."""
    job = getattr(_here, "job", None)
    if job is None:
        return
    if job["span"]:
        job["span"].end("done")
    job.update(step=text, since=time.time(), span=telemetry.start(text, "stage", parent=job["root"]))


def running_now() -> list[str]:
    """What each running job is doing, in words for the model."""
    with _lock:
        jobs = [dict(j) for j in _running.values()]
    return [f"{j['label']}: {j['step'] or 'started'}, {time.time() - j['since']:.0f} s so far." for j in jobs]


def pop_finished() -> list[dict]:
    """Finished tasks not yet announced (each is returned once)."""
    with _lock:
        done, _finished[:] = list(_finished), []
    return done


def running() -> list[str]:
    with _lock:
        return [j["label"] for j in _running.values()]


def wait(timeout: float) -> bool:
    """Block until nothing is running (one-shot --say mode), or timeout.
    True if everything finished."""
    end = time.monotonic() + timeout
    while running():
        if time.monotonic() > end:
            return False
        time.sleep(0.2)
    return True
