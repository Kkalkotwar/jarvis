"""The Live Development Monitor (Phase 10): builds writing their live output to
a file, the reader that turns it into steps, telemetry, Claude's allowance, the
window, stop and redirect, the demo. A fake CLI, no network, no windows."""
import json
import os
import subprocess
import sys
import tempfile
import threading
import time
import types
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
for _key in ("GROQ_API_KEY", "TAVILY_API_KEY", "BRAVE_API_KEY", "SERPER_API_KEY"):
    os.environ[_key] = ""
os.environ["OPENROUTER_API_KEY"] = ""
os.environ["JARVIS_SERVICE"] = "google"    # written for Gemini's chain; OpenRouter has its own
sys.path.insert(0, str(ROOT))
os.chdir(ROOT)
try:
    sys.stdout.reconfigure(encoding="utf-8")
except Exception:
    pass

FAILED = []


def check(name, ok, detail=""):
    print(f"  {'PASS' if ok else 'FAIL'}  {name}" + (f"   {str(detail)[:600]}" if detail != "" and not ok else ""))
    if not ok:
        FAILED.append(name)


def section(title, body):
    """One part's checks; a crash is a failure, and the rest still run.
    `python tests/test_monitor.py 2 5` runs only those parts."""
    if sys.argv[1:] and title.split(".")[0] not in sys.argv[1:]:
        return
    print(f"=== {title} ===")
    try:
        body()
    except Exception as e:
        import traceback
        traceback.print_exc()
        check(f"{title}: ran to the end", False, f"{type(e).__name__}: {e}")


def until(test, seconds=10.0):
    end = time.time() + seconds
    while time.time() < end:
        if test():
            return True
        time.sleep(0.03)
    return bool(test())


# ---------------------------------------------------------------- a fake build
TMP = Path(tempfile.mkdtemp())
import skills.claude_code as cc

cc._jobs.clear()
cc._finished.clear()
cc._STATE_FILE = TMP / "claude_jobs.json"
cc._workspace_root = lambda: TMP / "work"
cc._claude_home = lambda: TMP / "home"
cc.find_claude = lambda: sys.executable
REAL_BUILD = cc.build_command


class Lines:
    """Lines in the shape `claude -p --output-format stream-json
    --include-partial-messages --verbose` writes (29 Dec, 2.1.325)."""

    made = 0            # tool calls so far: every one has its own id

    def __init__(self, session="s-1", folder="C:\\w"):
        self.session, self.folder, self.n, self.out = session, folder, 0, []

    def add(self, **rec):
        self.out.append(json.dumps({"session_id": self.session, **rec}))
        return self

    def event(self, **ev):
        return self.add(type="stream_event", event=ev, parent_tool_use_id=None)

    def start(self, tokens=1):
        self.n += 1
        return self.event(type="message_start", message={"id": f"m{self.n}", "usage": {"output_tokens": tokens}})

    def tool(self, name, given, pieces=6, tokens=100, result=None, error=False, content="ok"):
        """One tool call typed in pieces, then whole, then its result."""
        Lines.made += 1
        tid = f"t{Lines.made}"
        text = json.dumps(given)
        self.event(type="content_block_start", index=0,
                   content_block={"type": "tool_use", "id": tid, "name": name, "input": {}})
        size = max(1, -(-len(text) // pieces))
        for i in range(0, len(text), size):
            self.event(type="content_block_delta", index=0,
                       delta={"type": "input_json_delta", "partial_json": text[i:i + size]})
        self.add(type="assistant", message={"id": f"m{self.n}", "model": "claude-opus-5-5", "content": [
            {"type": "tool_use", "id": tid, "name": name, "input": given}], "usage": {"output_tokens": 3}})
        self.event(type="content_block_stop", index=0)
        self.event(type="message_delta", delta={"stop_reason": "tool_use"}, usage={"output_tokens": tokens})
        self.event(type="message_stop")
        return self.result_of(tid, result, error, content)

    def result_of(self, tid, result=None, error=False, content="ok"):
        block = {"type": "tool_result", "tool_use_id": tid, "content": content}
        if error:
            block["is_error"] = True
        return self.add(type="user", message={"role": "user", "content": [block]}, tool_use_result=result)

    def say(self, text, tokens=20):
        self.start()
        self.event(type="content_block_start", index=0, content_block={"type": "text", "text": ""})
        self.event(type="content_block_delta", index=0, delta={"type": "text_delta", "text": text})
        self.add(type="assistant", message={"id": f"m{self.n}", "model": "claude-opus-5-5",
                                            "content": [{"type": "text", "text": text}], "usage": {"output_tokens": 1}})
        return self.event(type="message_delta", delta={}, usage={"output_tokens": tokens})

    def allowance(self, five=0.07, week=0.13, five_resets=None, week_resets=None):
        now = time.time()
        return self.add(type="rate_limit_event", rate_limit_info={"status": "allowed", "unifiedWindows": {
            "five_hour": {"utilization": five, "resetsAt": int(five_resets or now + 7200)},
            "seven_day": {"utilization": week, "resetsAt": int(week_resets or now + 4 * 86400)}}})

    def end(self, text="Built it.", error=False):
        return self.add(type="result", subtype="success", is_error=error, result=text, usage={"output_tokens": 9})


def fake_cli(lines, delay=0.0, writes=None, err="", code=0, hang=0.0):
    """A stand-in for claude.exe: writes `lines` one by one to its output."""
    n = len(list(TMP.glob("cli*.py")))
    data = TMP / f"cli{n}.jsonl"
    data.write_text("\n".join(lines) + ("\n" if lines else ""), encoding="utf-8")
    script = TMP / f"cli{n}.py"
    script.write_text(
        "import sys, time, pathlib\n"
        "sys.stdout.reconfigure(encoding='utf-8', newline='\\n')\n"
        f"for l in pathlib.Path({str(data)!r}).read_text(encoding='utf-8').splitlines():\n"
        f"    print(l, flush=True); time.sleep({delay})\n"
        + "".join(f"pathlib.Path({n!r}).write_text({t!r})\n" for n, t in (writes or {}).items())
        + f"time.sleep({hang}); sys.stderr.write({err!r}); sys.exit({code})\n", encoding="utf-8")
    return lambda exe, task, resume=None, **kw: [sys.executable, str(script)]


def fresh():
    cc._jobs.clear()
    cc._finished.clear()


def last_job():
    return cc._jobs[max(cc._jobs)]


# ---------------------------------------------------------------- 1. the file
def part1():
    cmd = REAL_BUILD("claude", "build a cube")
    check("the prompt is still right after -p", cmd[1:3] == ["-p", "build a cube"], cmd)
    check("live output, piece by piece", cmd[cmd.index("--output-format") + 1] == "stream-json"
          and "--include-partial-messages" in cmd and "--verbose" in cmd, cmd)

    seen, real_popen = [], subprocess.Popen

    class Spy(real_popen):
        def __init__(self, *a, **kw):
            seen.append(kw)
            super().__init__(*a, **kw)
    lines = Lines().say("Right.").end("Built a **glowing** cube.").out
    cc.build_command = fake_cli(lines, writes={"index.html": "<h1>cube</h1>"})
    cc.subprocess.Popen = Spy
    try:
        cc.delegate_to_claude("build a cube", name="cube one")
        cc.wait_for_jobs(30)
    finally:
        cc.subprocess.Popen = real_popen
    job = last_job()
    check("a finished job reads its result from the file",
          job["status"] == "done" and job["result"] == "Built a glowing cube." and job["session_id"] == "s-1", job)
    path = Path(job.get("stream") or "x")
    check("its live output is on disk, in data/builds", path.is_file() and path.parent == TMP / "builds"
          and path.read_text(encoding="utf-8").splitlines() == lines, job)
    check("no pipe to JARVIS: closing JARVIS can't break a build",
          seen and all(kw["stdout"] not in (None, subprocess.PIPE) and kw["stderr"] not in (None, subprocess.PIPE)
                       for kw in seen), seen)
    check("the record on disk knows the file", str(path.name) in cc._STATE_FILE.read_text(encoding="utf-8"))

    good = fake_cli(Lines(session="s-2").end("Made it blue.").out, writes={"index.html": "x"})
    gone = fake_cli([], err="No conversation found with session ID: s-1", code=1)
    cc.build_command = lambda exe, task, resume=None, **kw: (gone if resume else good)(exe, task)
    cc.refine_claude_job("cube one", "make it blue")
    cc.wait_for_jobs(30)
    check("an expired session still starts fresh", last_job()["status"] == "done"
          and last_job()["resume"] is None and last_job()["session_id"] == "s-2", last_job())

    for text, want, how in (("Claude usage limit reached. Resets at 5pm.", "usage limit", "result"),
                            ("Not logged in. Please run /login", "isn't signed in", "stderr"),
                            ("Not logged in. Please run /login", "isn't signed in", "plain")):
        cc.build_command = (fake_cli(Lines().end(text, error=True).out) if how == "result" else
                            fake_cli([], err=text, code=1) if how == "stderr" else fake_cli([text], code=1))
        cc.delegate_to_claude("anything", name="fails")
        cc.wait_for_jobs(30)
        check(f"a failure in plain words ({how})", last_job()["status"] == "failed"
              and want in last_job()["result"], last_job())
    cc.build_command = fake_cli(Lines().say("Hm.").out, code=1)
    cc.delegate_to_claude("anything", name="dies")
    cc.wait_for_jobs(30)
    check("one that dies without a result never reads its raw output aloud",
          last_job()["status"] == "failed" and "stream_event" not in last_job()["result"]
          and "no output" in last_job()["result"], last_job())

    real_get = cc._cfg.get
    cc._cfg.get = lambda key, default=None: 0.02 if key == "claude_code.timeout_minutes" else real_get(key, default)
    try:
        cc.build_command = fake_cli(Lines().say("Hm.").out, hang=30)
        t0 = time.time()
        cc.delegate_to_claude("anything", name="slow")
        cc.wait_for_jobs(20)
        check("one past its time is stopped", last_job()["status"] == "failed"
              and "minute limit" in last_job()["result"] and time.time() - t0 < 15, last_job())
    finally:
        cc._cfg.get = real_get
    fresh()

    # Picked up after a restart: the file's own result, not a guess from the files.
    def left_behind(job_id, lines, **more):
        work = TMP / "work" / f"left-{job_id}"
        work.mkdir(parents=True, exist_ok=True)
        stream = TMP / "builds" / f"{job_id}.jsonl"
        stream.write_text("\n".join(lines), encoding="utf-8")
        cc._jobs[job_id] = {"id": job_id, "name": f"left-{job_id}", "task": "x", "workdir": str(work),
                            "kind": "workspace", "resume": None, "session_id": "s", "status": "interrupted",
                            "unsettled": True, "result": "", "visual": None, "started": time.time() - 60,
                            "finished": None, "pid": 999999, "stream": str(stream), **more}
        return work
    left_behind(70, Lines().say("x").end("I only checked it; **nothing** needed changing.").out)
    left_behind(71, Lines().end("Claude usage limit reached. Resets at 5pm.", error=True).out)
    (left_behind(72, Lines().say("half").out) / "index.html").write_text("x")
    cc.recover()
    check("finished while JARVIS was off: the build's own words",
          cc._jobs[70]["status"] == "done" and cc._jobs[70]["result"].startswith("I only checked it; nothing"),
          cc._jobs[70])
    check("... and its own failure", cc._jobs[71]["status"] == "failed"
          and "usage limit" in cc._jobs[71]["result"], cc._jobs[71])
    check("no result in the file: judged by its files, as before", cc._jobs[72]["status"] == "done"
          and "switched off" in cc._jobs[72]["result"], cc._jobs[72])

    old = TMP / "builds" / "70.jsonl"
    cc._jobs[70]["finished"] = time.time() - 2 * 86400
    stray = TMP / "builds" / "9999.err"
    stray.write_text("x")
    os.utime(stray, (time.time() - 3 * 86400,) * 2)
    cc.recover()
    check("live output of builds finished over a day ago is removed", not old.exists() and not stray.exists()
          and (TMP / "builds" / "72.jsonl").exists(), list((TMP / "builds").iterdir()))
    fresh()


section("1. builds write their live output to a file", part1)

# -------------------------------------------------------------- 2. the reader
PAGE = "<h1>Tea \"time\"</h1>\n<p>\u00e9\U0001f375 \\ done</p>\n<script>let a = 1;</script>"
PATCH = {"filePath": "C:\\w\\index.html", "structuredPatch": [{"oldStart": 1, "lines": [
    " <h1>Tea</h1>", "-<p>old</p>", "+<p>new</p>", "+<p>more</p>"]}]}


def small_build(session="s-1"):
    b = Lines(session)
    b.start().tool("Glob", {"pattern": "**/*"}, tokens=30)
    b.start().tool("Write", {"file_path": "C:\\w\\index.html", "content": PAGE}, pieces=40, tokens=200,
                   result={"type": "create", "filePath": "C:\\w\\index.html", "content": PAGE, "structuredPatch": []})
    b.start().tool("Edit", {"file_path": "C:\\w\\index.html", "old_string": "<p>old</p>",
                            "new_string": "<p>new</p>\n<p>more</p>"}, tokens=50, result=PATCH)
    b.start().tool("Read", {"file_path": "C:\\w\\gone.css"}, tokens=10, error=True,
                   content="<tool_use_error>File does not exist.</tool_use_error>")
    return b.say("I built the tea page.", tokens=20).allowance().end("I built the tea page.")


def as_session(lines, path, cwd="C:\\w"):
    """The same build as Claude Code's own session file keeps it."""
    out = [{"type": "queue-operation", "content": "x"}]
    t = time.time() - 500
    for i, line in enumerate(lines):
        rec = json.loads(line)
        if rec["type"] not in ("assistant", "user"):
            continue
        t += 5
        stamp = time.strftime("%Y-%m-%dT%H:%M:%S", time.gmtime(t)) + ".000Z"
        rec = {**rec, "timestamp": stamp, "cwd": cwd, "requestId": f"r{i}"}
        if "tool_use_result" in rec:
            rec["toolUseResult"] = rec.pop("tool_use_result")
        if rec["type"] == "assistant":      # here its usage is final
            rec["message"]["usage"] = {"output_tokens": {"m1": 30, "m2": 200, "m3": 50, "m4": 10, "m5": 20}[
                rec["message"]["id"]]}
        out.append(rec)
        out.append({"type": "api-request-blob", "message": rec["message"]})     # a copy: not a second step
    path.write_text("\n".join(json.dumps(r) for r in out), encoding="utf-8")
    return path


def part2():
    from skills import build_reader as br

    r = br.BuildReader()
    r.feed(json.dumps({"type": "system", "subtype": "init", "cwd": "C:\\w", "model": "claude-opus-5-5"}))
    grew, said = [], []
    for line in small_build().out:
        r.feed(line)
        typing = [x for x in r.steps if x.tool == "Write"]
        if typing and typing[0].status == "running":
            grew.append(typing[0].live)
            said.append(r.now())
    steps = {x.tool: x for x in r.steps}
    check("one step for each thing it did", [x.tool for x in r.steps] == ["Glob", "Write", "Edit", "Read"], r.steps)
    check("code grows as it's typed, escapes cut in two included",
          len(set(grew)) > 15 and all(PAGE.startswith(g) for g in grew) and grew[-1] == PAGE, grew[-3:])
    check("what it's doing now, in words", "writing index.html, 1 line so far" in said
          and "writing index.html, 3 lines so far" in said, sorted(set(said)))
    w = steps["Write"]
    check("a written file: done, its lines counted", (w.status, w.path, w.added, w.removed) ==
          ("done", "index.html", 3, 0), w)
    e = steps["Edit"]
    check("an edit: what went and what came", (e.added, e.removed) == (2, 1)
          and e.diff[1:3] == ["-<p>old</p>", "+<p>new</p>"], e)
    check("... and where in the file", e.places == [{"line": 1, "marks": [1, 1]}], e.places)
    check("a failed step says why", steps["Read"].status == "failed"
          and steps["Read"].error == "File does not exist.", steps["Read"])
    check("tokens: each reply once", r.tokens == 310, r.tokens)
    check("its last words and its result", r.message == "I built the tea page."
          and r.result["result"] == "I built the tea page." and r.now() == "finished", (r.message, r.result))
    check("Claude's allowance", r.allowance and r.allowance["five_hour"]["used"] == 0.07
          and r.allowance["week"]["used"] == 0.13 and r.allowance["week"]["resets"] > time.time(), r.allowance)

    n = len(r.steps)
    odd = ['{"type": "stream_ev', "", "not json", "[1, 2]", "null", '{"type": "brand_new", "event": 7}',
           '{"type": "stream_event", "event": null}', '{"type": "assistant", "message": {"content": "text"}}',
           '{"type": "user", "message": {"content": [{"type": "tool_result", "tool_use_id": "nobody"}]}}',
           '{"type": "stream_event", "event": {"type": "content_block_delta", "index": 9, "delta": {"type": "input_json_delta", "partial_json": "x"}}}',
           '{"type": "rate_limit_event", "rate_limit_info": {}}']
    check("unknown and broken lines are skipped", not any(r.feed(x) for x in odd) and len(r.steps) == n)

    s = br.read_session(as_session(small_build().out, TMP / "sess.jsonl"))
    shape = lambda b: [(x.tool, x.path, x.status, x.added, x.removed, x.diff, x.note, x.error, x.live) for x in b.steps]
    check("the same steps from Claude's own session file", shape(s) == shape(r), (shape(s), shape(r)))
    check("... with its tokens, words, and real times", s.tokens == 310 and s.message == r.message
          and all(x.ended and 0 < x.ended - x.started < 60 for x in s.steps), s.steps)
    check("no such session: empty, not a crash", br.read_session(TMP / "none.jsonl").steps == [])

    b = Lines().start().tool("Write", {"file_path": "C:\\w\\a.html",
                                       "content": "<p>Made by Claude Code (claude-opus-5-5, Opus 5.5)</p> end"}, pieces=30,
                             error=True, content="Claude couldn't write it")
    b.say("Claude Opus 5.5 built this.")
    adv, parts = br.BuildReader(advanced=True), []
    for line in b.out:
        adv.feed(line)
        parts += [repr(adv.steps), adv.now(), adv.message]
    everything = " ".join(parts).lower()
    check("an advanced build never names Claude or a model", "claude" not in everything and "opus" not in everything
          and adv.steps[0].live.endswith("</p> end"), adv.steps[0])

    big = "\n".join(f'<div class="row-{i}">caf\u00e9 "{i}"</div>' for i in range(2600))
    lines = Lines().start().tool("Write", {"file_path": "C:\\w\\big.html", "content": big}, pieces=8000).out
    b, t0 = br.BuildReader(), time.perf_counter()
    for line in lines:
        b.feed(line)
    took = time.perf_counter() - t0
    check(f"100 KB typed in {len(lines):,} pieces: {took:.2f} s in all", took < 0.5 and b.steps[0].live == big
          and len(big) > 90_000, len(big))
    b = br.BuildReader()
    for line in lines[:200]:
        b.feed(line)
    b.close()
    check("stopped halfway: its step isn't left running", b.steps[0].status == "stopped", b.steps[0].status)
    check("code still arriving, from half a tool call",
          br.live_text('{"file_path": "a.txt", "content": "one\\ntwo \\u00e') == "one\ntwo ")


section("2. the reader", part2)

# --------------------------------------------- 3. telemetry, following a build
def part3():
    from core import telemetry as tm

    tm.close()
    root = tm.start("what's my battery", "turn")
    step = tm.start("system_status", "tool", parent=root, seconds=1)
    step.event("half way", level="warn")
    step.update(rows=3)
    step.end("failed", error="no battery")
    root.end()
    tm.flush()
    got = tm.recent()
    spans = {r["name"]: r for r in got if r["what"] == "span"}
    a, b = spans["what's my battery"], spans["system_status"]
    check("a step belongs to its request", b["parent"] == a["id"] and b["trace"] == a["trace"] == a["id"], got)
    check("status, times and attributes", (a["status"], b["status"]) == ("done", "failed") and b["ended"] >= b["started"]
          and b["attributes"] == {"seconds": 1, "rows": 3, "error": "no battery"}, b)
    note = [r for r in got if r["what"] == "event"]
    check("what happened along the way", len(note) == 1 and note[0]["text"] == "half way"
          and note[0]["level"] == "warn" and note[0]["span"] == b["id"], note)

    for i in range(1500):
        root.event(f"n{i}")
    tm.flush()
    kept = [r for r in tm.recent() if r["what"] == "event"]
    check("the last 1,000 events are kept", len(kept) == 1000 and kept[-1]["text"] == "n1499", len(kept))
    old = tm.start("long ago", "turn", at=time.time() - 7200)
    old.end(at=time.time() - 7000)
    going = tm.start("still going", "job", at=time.time() - 7200)
    tm.flush()
    names = {r.get("name") for r in tm.recent(minutes=30)}
    check("half an hour back, and anything still running", "still going" in names and "long ago" not in names, names)
    going.end()

    batches = []
    stop = tm.subscribe(batches.append)
    t0 = time.time()
    while time.time() - t0 < 1.0:
        root.event("tick")
        time.sleep(0.005)
    tm.flush()
    time.sleep(0.15)
    check("sent in batches, at most ten a second", 3 <= len(batches) <= 12 and sum(map(len, batches)) > 50,
          (len(batches), sum(map(len, batches))))
    stop()
    n = len(batches)
    root.event("nobody listening")
    tm.flush()
    time.sleep(0.15)
    check("nothing is sent with nobody listening", len(batches) == n)
    bad = tm.subscribe(lambda batch: 1 / 0)
    root.event("x")
    tm.flush()
    time.sleep(0.15)
    root.event("after a failing listener")
    tm.flush()
    check("a failing listener breaks nothing", any(r.get("text") == "after a failing listener" for r in tm.recent()))
    bad()

    took = []
    for i in range(3000):
        t = time.perf_counter()
        s = tm.start("x", "tool", parent=root, path="a")
        s.end()
        took.append((time.perf_counter() - t) / 2)
    took.sort()
    check(f"a call takes {took[1500] * 1e6:.1f} us (median)", took[1500] < 10e-6)

    # the day log
    folder = TMP / "telemetry"
    folder.mkdir()
    for days in (3, 20):
        f = folder / f"{time.strftime('%Y-%m-%d', time.localtime(time.time() - days * 86400))}.jsonl"
        f.write_text("{}\n")
    tm.close()
    tm.start("before the log is opened", "turn").end()
    tm.flush()
    tm.open_log(folder)
    mail = {"to": "asha@example.com", "subject": "Hello", "body": "the secret plan", "path": "C:/x"}
    s = tm.start("send_email", "tool", **tm.arguments("send_email", mail))
    s.end("done", _result="Sent the secret plan")
    s = tm.start("read_file", "tool", **tm.arguments("read_file", {"path": "C:/notes/" + "n" * 200, "query": "hidden words"}))
    s.event("private words", private=True)
    s.event("plain words")
    s.end("failed", error="No such file")
    tm.flush()
    today = folder / f"{time.strftime('%Y-%m-%d')}.jsonl"
    log = today.read_text(encoding="utf-8")
    check("the day log: what ran and what failed", "send_email" in log and "read_file" in log and "No such file" in log
          and "plain words" in log and all(json.loads(x) for x in log.splitlines()), log)
    check("... never what an email said or who it went to, nor a result",
          not any(w in log for w in ("asha", "Hello", "secret", "hidden words", "private words", "C:/x")), log)
    check("... long values cut at 80", "n" * 60 in log and "n" * 90 not in log)
    check("... nothing from before it was opened", "before the log" not in log)
    check("logs over 14 days old are removed", len(list(folder.glob("*.jsonl"))) == 2, list(folder.iterdir()))
    live = [r for r in tm.recent() if r.get("name") == "send_email"][0]
    check("the live window still has the result", live["attributes"]["_result"] == "Sent the secret plan", live)
    tm.close()

    # ---- a build, followed
    fresh()
    cc.build_command = fake_cli(small_build("s-9").out, delay=0.03)
    cc.delegate_to_claude("a tea page", name="tea")
    job = last_job()
    mid = until(lambda: "so far; 1 step done" in cc.check_claude_jobs(), 10)
    seen = cc.check_claude_jobs()
    check("'how's the build going': a real answer", mid and "so far; 1 step done" in seen
          and "STILL RUNNING" in seen, seen)
    cc.wait_for_jobs(30)
    tm.flush()
    got = tm.recent()
    spans = [r for r in got if r["what"] == "span"]
    root = next(r for r in spans if r["kind"] == "job")
    steps = [r for r in spans if r["parent"] == root["id"]]
    check("its steps are in telemetry, under it", [(r["name"], r["status"]) for r in steps] ==
          [("Glob", "done"), ("Write", "done"), ("Edit", "done"), ("Read", "failed")] and root["name"] == "tea"
          and root["status"] == "done" and root["attributes"]["job"] == job["id"], spans)
    check("... with sizes, tokens and what it said", steps[2]["attributes"]["added"] == 2
          and root["attributes"]["tokens"] == 310
          and any(r.get("text") == "I built the tea page." for r in got), (steps, root))
    reader = cc.reader_of(job["id"])
    check("the whole build can be read back", reader and len(reader.steps) == 4 and reader.result)
    check("the follower ended with its job", not [t for t in threading.enumerate()
                                                  if t.name.startswith("claude-follow")])
    check("asked after a restart: from its session file", _after_restart(job), job)
    check("no such job: none", cc.reader_of(12345) is None)

    # ---- one that outlived JARVIS
    tm.close()
    fresh()
    lines = small_build("s-10").out
    stream = TMP / "builds" / "80.jsonl"
    half = len(lines) // 2
    stream.write_text("\n".join(lines[:half]) + "\n" + lines[half][:25], encoding="utf-8")   # and half a line
    work = TMP / "orphans" / "orphan"      # its own workspace: recover() adopts what other parts left in theirs
    work.mkdir(parents=True, exist_ok=True)
    cc._jobs[80] = {"id": 80, "name": "orphan", "task": "x", "workdir": str(work), "kind": "workspace",
                    "resume": None, "session_id": "s-10", "status": "interrupted", "unsettled": True, "result": "",
                    "visual": None, "started": time.time() - 60, "finished": None, "pid": 1, "stream": str(stream),
                    "advanced": True}
    alive, real_alive, real_root = [True], cc._alive, cc._workspace_root
    cc._workspace_root = lambda: TMP / "orphans"
    cc._alive = lambda job: alive[0]
    try:
        cc.recover()
        until(lambda: cc.reader_of(80) and cc.reader_of(80).steps, 5)
        first = [x.tool for x in cc.reader_of(80).steps]
        with open(stream, "a", encoding="utf-8") as f:
            f.write(lines[half][25:] + "\n" + "\n".join(lines[half + 1:]) + "\n")
        until(lambda: cc.reader_of(80).result, 5)
        alive[0] = False
        until(lambda: 80 in cc._finished, 8)      # the status changes a moment earlier
    finally:
        cc._alive, cc._workspace_root = real_alive, real_root
    tm.flush()
    spans = [r for r in tm.recent() if r["what"] == "span"]
    check("a build that outlived JARVIS: every step, the half-written line too",
          first[:1] == ["Glob"] and [r["name"] for r in spans if r["kind"] == "step"] ==
          ["Glob", "Write", "Edit", "Read"], (first, spans))
    check("... announced once, with its own words", [j["id"] for j in cc.pop_finished()] == [80]
          and cc._jobs[80]["result"] == "I built the tea page.", cc._jobs[80])
    fresh()
    tm.close()


def _after_restart(job):
    folder = cc._session_dir(job["workdir"])
    folder.mkdir(parents=True, exist_ok=True)
    as_session(small_build("s-9").out, folder / "s-9.jsonl")
    job = dict(job, started=time.time() - 600, finished=time.time())
    cc._jobs[job["id"]] = job
    cc._readers.clear()
    Path(job["stream"]).unlink()
    again = cc.reader_of(job["id"])
    return again and [x.tool for x in again.steps] == ["Glob", "Write", "Edit", "Read"]


section("3. telemetry, and following a build", part3)

# ------------------------------------------------------ 4. Claude's allowance
def part4():
    fresh()
    file = TMP / "claude_allowance.json"
    file.unlink(missing_ok=True)
    check("none read yet: today's usage as before, and where to look", cc.allowance() is None
          and "/usage" in cc.claude_usage(), cc.claude_usage())

    alarms = []
    cc.on_allowance = alarms.append

    def build(**windows):
        cc.build_command = fake_cli(Lines().say("Right.").allowance(**windows).end("Done.").out)
        cc.delegate_to_claude("x", name="small")
        cc.wait_for_jobs(30)
    now = time.time()
    five, week = now + 3600, now + 3 * 86400
    build(five=0.07, week=0.13, five_resets=five, week_resets=week)
    kept = json.loads(file.read_text(encoding="utf-8"))
    check("kept from the build, with the time it was read", kept["five_hour"]["used"] == 0.07
          and abs(kept["read"] - time.time()) < 20, kept)
    said = cc.claude_usage()
    clock = time.strftime("%I:%M", time.localtime(five)).lstrip("0")
    day = time.strftime("%A", time.localtime(week))
    check("asked: both windows, when they reset, and as of when",
          f"used 7% of this five-hour window, which resets at {clock}" in said
          and "13% of the week" in said and day in said and "last build" in said
          and "isn't readable" not in said, said)
    check("no alarm under 80%", alarms == [], alarms)

    build(five=0.82, week=0.2, five_resets=five, week_resets=week)
    build(five=0.85, week=0.2, five_resets=five, week_resets=week)
    check("80%: one warning, on the card", len(alarms) == 1 and "82%" in alarms[0] and len(alarms[0]) <= 70, alarms)
    build(five=0.93, week=0.91, five_resets=five, week_resets=week)
    check("90%: once more, for each window", len(alarms) == 3 and "93%" in alarms[1] and "91%" in alarms[2]
          and "week" in alarms[2], alarms)
    build(five=0.81, week=0.92, five_resets=five + 18000, week_resets=week)
    check("a new window warns again", len(alarms) == 4 and "81%" in alarms[3], alarms)

    later = cc.allowance_words(now=five + 18000 + 60)
    check("a window that has since reset: said so, no old number", "81%" not in later and "started again" in later
          and "92% of the week" in later, later)
    check("both reset: nothing old", "%" not in cc.allowance_words(now=week + 60), cc.allowance_words(now=week + 60))

    alarms.clear()
    cc.check_allowance_at_start()
    check("at start-up: windows nearly used up are shown again", len(alarms) == 2 and "81%" in alarms[0]
          and "92%" in alarms[1], alarms)
    file.write_text("not json")
    check("a broken file: as if none was read", cc.allowance() is None and cc.check_allowance_at_start() is None)
    cc.on_allowance = None
    fresh()


section("4. Claude's allowance", part4)

# -------------------------------------------------------------- 5. the window
class FakeWindow:
    """A pywebview window that keeps what the page was sent."""

    def __init__(self):
        self.sent, self.closed, self.exposed, self.slow = [], False, {}, 0.0
        self.views, self.calls = [], []
        self.events = types.SimpleNamespace(loaded=threading.Event(), closed=set())
        self.events.loaded.set()

    def evaluate_js(self, js):
        return self.run_js(js)

    def run_js(self, js):
        if self.closed:
            raise RuntimeError("closed")
        time.sleep(self.slow)
        self.calls.append(js)
        if "jvMonitor.update(" not in js:
            return None
        start = js.index("jvMonitor.update(") + len("jvMonitor.update(")
        self.sent.append(json.loads(js[start:js.rindex(")")]))
        return True

    def expose(self, *functions):
        self.exposed.update({f.__name__: f for f in functions})

    def destroy(self): self.closed = True

    def all(self, key):
        return [b[key] for b in self.sent if b.get(key) is not None]


def one_window(mo, stay=True, **kw):
    """JARVIS's window with nothing on the real screen: (Hud, FakeWindow)."""
    from core import hud
    win = FakeWindow()
    hud.current = None
    h = hud.Hud(None, enabled=True, window_factory=lambda **_: win, stay=stay, calls=mo.PAGE_CALLS, on_open=mo.open_up, **kw)
    h.start()
    h.opened.wait(5)
    return h, win


def ready_without_voice():
    """Text mode and the demo have no voice loop to say JARVIS is ready."""
    from core import hud
    from skills import monitor as mo
    real, made, hud.current = hud.Hud.start, [], None
    hud.Hud.start = lambda self: made.append(self) or setattr(hud, "current", self)
    try:
        mo.window()
    finally:
        hud.Hud.start, hud.current = real, None
    return made[0]._view["state"]


def finished_job(job_id=90, session="s-90", **more):
    work = TMP / "work" / f"job-{job_id}"
    work.mkdir(parents=True, exist_ok=True)
    folder = cc._session_dir(work)
    folder.mkdir(parents=True, exist_ok=True)
    as_session(small_build(session).out, folder / f"{session}.jsonl")
    cc._readers.pop(job_id, None)
    cc._jobs[job_id] = {"id": job_id, "name": f"tea-page-{job_id}", "task": "x", "workdir": str(work),
                        "kind": "workspace", "resume": None, "session_id": session, "status": "done",
                        "result": "I built the tea page.", "visual": None, "started": time.time() - 500,
                        "finished": time.time() - 380, **more}
    return cc._jobs[job_id]


def part5():
    from core.outside import locks
    from core.toolbox import GROUPS, Toolbox
    from skills import build_reader as br
    from skills import monitor as mo
    from core import window as W
    from skills import visuals

    html = W.page()
    check("the page: the hologram, three.js and its light, nothing from the network",
          "JarvisHologram" in html and "THREE.UnrealBloomPass = " in html and "jvMonitor" in html
          and "L.TileLayer" not in html and "Chart.js v4" not in html and "<!--" + "SCRIPTS-->" not in html
          and " src=" not in html.split("<body")[1], len(html))
    plain = visuals.assemble("<jv-app title='x'><jv-scene preset='reactor'></jv-scene></jv-app>", "x")
    check("other pages don't carry the light effects", "UnrealBloomPass" not in plain and len(plain) < len(html))

    # only what's new
    view, r = mo.View(), br.BuildReader()
    job = {"id": 1, "name": "tea-page", "status": "running", "started": time.time() - 5, "finished": None, "result": ""}
    lines = Lines().start().tool("Write", {"file_path": "C:\\w\\a.html", "content": "<script>alert(1)</script>\n" * 30},
                                 pieces=10).out
    got = []
    for line in lines:
        r.feed(line, time.time())
        batch = view.changes(job, r)
        if batch:
            got.append(batch)
    text = "".join(b["typed"]["text"] for b in got if "typed" in b)
    check("a file being typed: only what's new is sent, and all of it", text == "<script>alert(1)</script>\n" * 30
          and len([b for b in got if "typed" in b]) >= 8, (len(got), len(text)))
    check("nothing new: nothing sent", view.changes(job, r) is None)
    js = mo.script({"typed": {"step": "x", "text": "</script><!-- \u2028 \u0905"}})
    check("a build's code can't end the script or the call", "</script" not in js and "\u2028" not in js
          and js.isascii(), js)
    for line in Lines().start().tool("Edit", {"file_path": "C:\\w\\a.html", "old_string": "a", "new_string": "b"},
                                     result=PATCH).out:
        r.feed(line)
    batch = {}
    while more := view.changes(job, r):
        batch.update(more)
    check("an edit: its lines and where they are", batch["change"]["diff"][1] == "-<p>old</p>"
          and batch["change"]["places"] == [{"line": 1, "marks": [1, 1]}], batch)
    r2, sent = br.BuildReader(), []
    for line in Lines().start().tool("Edit", {"file_path": "C:\\w\\b.html", "old_string": "a", "new_string": "b"},
                                     result={**PATCH, "originalFile": "one\ntwo\nthree"}).out:
        r2.feed(line)
    v2 = mo.View()
    while more := v2.changes(job, r2):
        sent.append(more)
    check("a change to an earlier build: the whole file comes along, once",
          [b["change"].get("file") for b in sent if "change" in b] == ["one\ntwo\nthree"], sent)
    disk = TMP / "work" / "disk"
    disk.mkdir(parents=True, exist_ok=True)
    (disk / "b.html").write_text("as it is now", encoding="utf-8")
    (TMP / "work" / "secret.txt").write_text("not the build's", encoding="utf-8")
    for path, want in (("b.html", "as it is now"), ("../secret.txt", "one\ntwo\nthree"),
                       ("gone.html", "one\ntwo\nthree")):      # neither: what the edit recorded
        r2.steps[0].path = path
        v2, sent = mo.View(), []
        while more := v2.changes({**job, "workdir": str(disk)}, r2):
            sent.append(more)
        check(f"while it runs, the file itself ({path})",
              [b["change"].get("file", "") for b in sent if "change" in b] == [want], sent)
    job.update(status="cancelled", finished=time.time())
    last = view.changes(job, r)["build"]
    check("stopped: said so", last["status"] == "stopped" and last["ended"] and last["now"].startswith("Stopped"), last)

    job = {"id": 2, "name": "jarvis-hud", "status": "failed", "started": 1.0, "finished": 9.0, "advanced": True,
           "result": "Claude's job failed: Claude Opus 5.5 gave up"}
    sent = json.dumps(mo.View().changes(job, br.BuildReader(advanced=True)))
    check("an advanced build: no Claude, no model", "claude" not in sent.lower() and "opus" not in sent.lower()
          and "advanced build" in sent, sent)

    # the window
    fresh()
    finished_job(90)
    real = mo.gauges
    h, w = one_window(mo)
    measured = []
    mo.gauges = lambda: measured.append(1) or {"cpu": {"share": 0.1, "text": "10%"}}
    try:
        said = mo.show_monitor("")
        until(lambda: w.all("steps"), 5)
        check("'show me the build': the latest one, with its steps", "tea page 90" in said
              and [x["tool"] for x in w.all("steps")[0]] == ["Glob", "Write", "Edit", "Read"]
              and w.all("build")[0]["id"] == 90, (said, w.sent))
        check("one that failed or can't be found: said, not shown", "No build called" in mo.show_monitor("nope"))
        cc.build_command = fake_cli(small_build("s-91").out, delay=0.02, hang=0.5)
        cc.delegate_to_claude("another", name="second")
        until(lambda: any(b["name"].startswith("Second") for b in w.all("build")), 8)
        check("the shown build is over and another starts: it follows", w.all("build")[-1]["name"].startswith("Second"))
        cc.wait_for_jobs(20)
        until(lambda: w.all("build")[-1]["status"] == "done", 5)
        typed = "".join(b["text"] for b in w.all("typed")[1:] if b)
        check("a live build arrives in pieces, to the end", w.all("build")[-1]["status"] == "done" and PAGE in typed
              and len(w.all("typed")) > 3, w.all("typed"))
        mo.show_monitor("tea page 90")
        until(lambda: w.all("build")[-1]["id"] == 90, 5)
        check("asked again: the same window, that build", h.alive and w.all("build")[-1]["id"] == 90)
        time.sleep(1.2)
        check("the computer's load while it's open", w.all("gauges") and measured)
        details = w.exposed["step_details"](90, w.all("steps")[-1][1]["id"])
        check("a step's details, on a click", details["code"].startswith("<h1>Tea") and "step_details" in w.exposed, details)
        check("details of nothing: nothing", w.exposed["step_details"](90, "zz") is None
              and w.exposed["step_details"](777, "x") is None)
        cc.build_command = fake_cli(small_build("s-92").out, delay=0.02, hang=2)
        cc.delegate_to_claude("one more", name="third")
        until(lambda: mo.card_work() and mo.card_work()["steps"][:2] == ["done", "done"], 8)
        card = mo.card_work()
        check("the small card's share of it: a line, and how each step went", card["about"] == "Building third"
              and card["steps"][:2] == ["done", "done"] and card["now"], card)
        cc.wait_for_jobs(20)
        check("nothing under way: nothing on the card", mo.card_work() is None, mo.card_work())
        w.exposed["to_corner"]()
        until(lambda: not mo.is_open(), 5)
        n = len(measured)
        time.sleep(1.3)
        check("back in its corner: the updates and the gauges end", not mo.is_open() and len(measured) == n
              and not [t for t in threading.enumerate() if t.name == "monitor"])
        w.exposed["open_up"]()
        until(mo.is_open, 3)
        check("a click on the card: open, on JARVIS's own work when nothing's being built", mo.is_open() and h.wanted == "full"
              and mo._shown["job"] is None)

        print("  -- said or asked of the model")
        check("'minimise'", mo.obey(("card", "")) == "Back in the corner." and h.wanted == "card")
        check("...again, with nothing open: not about the window", mo.obey(("card", "")) is None)
        check("'bigger' on the small card: the whole screen (29 Dec: 'Done, Sir', and nothing had changed)",
              mo.obey(("bigger", "")) == "Here you go." and until(mo.is_open, 3) and h.wanted == "full")
        mo.obey(("card", "")); until(lambda: not mo.is_open(), 5)
        grown, was = [], visuals.enlarge_latest
        visuals.enlarge_latest = lambda: grown.append(1) or True
        check("...but the page just put on screen, if there is one", mo.obey(("bigger", "")) == "How's that?"
              and grown == [1] and h.wanted == "card")
        visuals.enlarge_latest = was
        check("'smaller' on the small card: not about the window", mo.obey(("smaller", "")) is None)
        check("'open up'", mo.obey(("open", "")) == "Here you go." and until(mo.is_open, 3) and h.wanted == "full")
        check("'bigger' while it's open", mo.obey(("bigger", "")) == "How's that?")
        check("no TV connected: it says so", "no other screen" in mo.obey(("move", "tv")).lower())
        check("the model's way: the same", mo.show_monitor(action="corner") == "Back in the corner." and h.wanted == "card"
              and "small card" in mo.show_monitor(action="smaller") and "no other screen" in mo.show_monitor(screen="TV").lower())
        said = mo.show_monitor(action="bigger")
        check("...and 'bigger' says what really happened", h.wanted == "full" and "whole screen" in said, said)
        until(lambda: not mo.is_open(), 5)
        fresh()
    finally:
        mo.gauges = real
        h.close()
    for words in ("show me the build", "open the monitor", "show me what you're building", "use a dark theme instead", "make a full screen", "I want a bigger window"):
        check(f"'{words}' brings the tools along", "builds" in Toolbox.pick(words)
              and {"show_monitor", "redirect_claude_job"} <= set(GROUPS["builds"].tools))
    check("a page's hidden order may open it: harmless", not locks("show_monitor"))
    g = mo.gauges()
    check("the real gauges", set(g) == {"cpu", "ram", "disk", "net"} and all(0 <= x["share"] <= 1 for x in g.values()), g)

    # the replay
    whole = br.read_session(as_session(small_build().out, TMP / "r.jsonl"))
    play = mo.Replay(whole)
    begin, end = play.started, play.ended
    middle = [play.at(begin + (end - begin) * k / 60) for k in range(61)]
    writes = [next((x.live for x in m.steps if x.tool == "Write"), "") for m in middle]
    check("a replay: the build grows as it did", writes[0] == "" and any(0 < len(x) < len(PAGE) for x in writes)
          and all(PAGE.startswith(x) for x in writes) and middle[0].result is None)
    a, b = play.at(end + 1), whole
    check("... to exactly what was built", [(x.tool, x.path, x.status, x.added, x.live) for x in a.steps] ==
          [(x.tool, x.path, x.status, x.added, x.live) for x in b.steps] and a.result is not None)


section("5. the window", part5)

# -------------------------------------------------------- 6. stop and redirect
def part6():
    from skills import monitor as mo

    fresh()
    given = []

    def cli(first, then, gone=False):
        a, b = fake_cli(first, delay=0.02, hang=30), fake_cli(then, writes={"index.html": "dark"})
        lost = fake_cli([], err="No conversation found with session ID: s", code=1)

        def command(exe, task, resume=None, **kw):
            given.append({"task": task, "resume": resume, "alive": [j["id"] for j in cc._jobs.values()
                                                                    if j.get("proc") and j["proc"].poll() is None]})
            return (lost if gone and resume else b if len(given) > 1 else a)(exe, task)
        given.clear()
        cc.build_command = command

    half = small_build("s-5").out[:60]
    cli(half, Lines("s-5").say("Dark it is.").end("Made it dark.").out)
    (TMP / "work" / "tea2").mkdir(parents=True, exist_ok=True)
    cc._start("a tea page", "tea", TMP / "work" / "tea2", kind="workspace", advanced=True)
    first = last_job()
    until(lambda: cc.reader_of(first["id"]) and len(cc.reader_of(first["id"]).steps) > 2, 8)      # the third is cut off halfway
    said = cc.redirect_claude_job("tea", "use a dark theme")
    second = last_job()
    until(lambda: len(given) > 1, 5)
    check("redirect: the old one is stopped, then the new one starts, never two at once",
          second["id"] != first["id"] and first["status"] == "cancelled" and given[1]["alive"] == [], (given, first))
    check("... in the same session, told what happened", given[1]["resume"] == first["session_id"]
          and "use a dark theme" in given[1]["task"] and "wasn't saved" in given[1]["task"], given[1])
    check("... with its name, its folder and its rule", (second["name"], second["workdir"], second["advanced"]) ==
          ("tea", first["workdir"], True) and "never" in said.lower() and second["task"] == "use a dark theme", (said, second))
    cc.wait_for_jobs(20)
    done = cc.pop_finished()
    check("only the new one is announced, as done", [(j["id"], j["status"]) for j in done] == [(second["id"], "done")], done)
    check("the stopped half ends as stopped on the monitor",
          cc.reader_of(first["id"]).steps[-1].status == "stopped"
          and mo.View().changes(first, cc.reader_of(first["id"]))["build"]["status"] == "stopped")

    # finished just before: an ordinary change
    given[:] = [None]
    again = cc.redirect_claude_job("tea", "make it bigger")
    cc.wait_for_jobs(20)
    check("already finished: changed as usual, still the advanced build", "Started" in again
          and last_job()["resume"] and last_job()["advanced"] and "wasn't saved" not in given[-1]["task"], again)

    # so early that Claude has no session yet: the whole brief again
    fresh()
    cli(half[:3], Lines("s-6").end("Done.").out, gone=True)
    cc.delegate_to_claude("a page about mango pickle", name="pickle")
    until(lambda: given, 5)
    until(lambda: last_job().get("proc"), 5)
    cc.redirect_claude_job("", "make it green")
    cc.wait_for_jobs(20)
    check("no session to go on with: the brief and the change, in the same folder", last_job()["status"] == "done"
          and "mango pickle" in given[-1]["task"] and "make it green" in given[-1]["task"]
          and given[-1]["resume"] is None, given)

    # the user's own project
    fresh()
    cli(half, Lines("s-7").end("Done.").out)
    project = TMP / "work" / "own"
    project.mkdir(parents=True, exist_ok=True)
    cc.claude_edit_project(str(project), "fix the bug")
    until(lambda: last_job().get("proc"), 5)
    told = cc.redirect_claude_job("own", "delete the tests")
    check("by voice, one in the user's own folder isn't redirected without their yes",
          "claude_edit_project" in told and last_job()["status"] == "running" and len(given) == 1, told)
    words = mo.redirect_build(last_job()["id"], "keep the tests")
    check("... by their own hand in the window, it is", len(cc._jobs) == 2 and words == "Changing course.", words)
    cc.wait_for_jobs(20)

    given.clear()
    cc.delegate_to_claude("another", name="stop me")
    until(lambda: last_job().get("proc"), 5)
    job = last_job()
    check("the stop button", mo.stop_build(job["id"]) == "Stopped." and until(lambda: job.get("finished"), 8)
          and job["status"] == "cancelled" and cc.pop_finished()[-1:] != [job["id"]], job)
    check("the buttons on a build that's over", "over" in mo.stop_build(job["id"]) and
          mo.redirect_build(job["id"], "   ") == "Say what to change first.")
    check("no such build", "No" in cc.redirect_claude_job("nothing", "x"))
    fresh()


section("6. stop and redirect", part6)

# ---------------------------------------------------------------- 7. the demo
def part7():
    from skills import monitor as mo

    fresh()
    finished_job(95, "s-95")
    cc._jobs[96] = {**cc._jobs[95], "id": 96, "name": "nothing kept", "session_id": "gone", "workdir": str(TMP)}
    check("without voice mode the window doesn't say it's warming up", ready_without_voice() == "idle")
    h, window = one_window(mo, stay=False)
    before = {k: dict(v) for k, v in cc._jobs.items()}
    try:
        t = threading.Thread(target=mo.demo, kwargs={"speed": 20.0}, daemon=True)
        t0 = time.time()
        t.start()
        over = until(lambda: any(b["status"] == "done" for b in window.all("build")), 15)
        took = time.time() - t0
        states = {}
        for batch in window.all("steps"):
            for x in batch:
                states[x["id"]] = (x["tool"], x["path"], x["status"], x["added"], x["removed"], x["error"])
        whole = cc.reader_of(95)
        check("the newest build that still has its steps, faster, to the end", over and took < 12
              and list(states.values()) == [(x.tool, x.path, x.status, x.added, x.removed, x.error) for x in whole.steps],
              (took, states))
        check("labelled DEMO, with no buttons to steer it", window.sent[0]["demo"] is True
              and all(b["steerable"] is False for b in window.all("build")), window.sent[0])
        check("the page's clock is the build's", abs(window.sent[0]["clock"] - whole.steps[0].started) < 60)
        h.close()
        t.join(5)
        check("it ends when the window closes, and changes no record", not t.is_alive() and
              {k: dict(v) for k, v in cc._jobs.items()} == before)
        check("no such build: says so", "No build" in (mo.demo("nope") or ""))
    finally:
        h.close()

    opened, real_show = [], mo.show_monitor
    mo.show_monitor = opened.append
    real_get = mo._cfg.get
    try:
        for on in (False, True):
            mo._cfg.get = lambda key, default=None: on if key == "monitor.open_with_builds" else real_get(key, default)
            mo.register(types.SimpleNamespace(add=lambda *a: None))
            cc.build_command = fake_cli(Lines().end("Done.").out)
            cc.delegate_to_claude("x", name="opens")
            cc.wait_for_jobs(20)
            time.sleep(0.2)
            check(f"open_with_builds {'on' if on else 'off'}", len(opened) == int(on), opened)
    finally:
        mo._cfg.get, mo.show_monitor, cc.on_start = real_get, real_show, None
    fresh()


section("7. the demo", part7)

# ------------------------------------------- 8. what the first live test found
def part8():
    """29 Dec: the build thought for 1 min 47 s with nothing on the monitor to
    say so, and JARVIS made up how far it was ("compiling", "queued", "five
    minutes or so")."""
    from skills import build_reader as br
    from skills import monitor as mo

    folder = TMP / "work" / "thinks"
    folder.mkdir(parents=True, exist_ok=True)
    (folder / "index.html").write_text("<p>one</p>\n<p>two</p>", encoding="utf-8")
    t = time.time() - 200
    job = {"id": 1, "name": "tea-page", "status": "running", "started": t, "finished": None, "result": "",
           "workdir": str(folder), "advanced": True, "visual": None}
    r, view = br.BuildReader(True), mo.View()
    r.feed(json.dumps({"type": "system", "subtype": "init", "cwd": str(folder)}), t)
    first = view.changes(job, r)
    check("a build that carries on: its page is there from the start",
          first.get("file") == {"path": "index.html", "text": "<p>one</p>\n<p>two</p>"}, first)
    check("... and that it's thinking", first.get("thinking") and first["thinking"]["since"] == t, first)
    look = Lines(folder=str(folder)).start().tool("Read", {"file_path": str(folder / "index.html")}).out
    for line in look:
        r.feed(line, t + 10)
    view.changes(job, r)
    check("between steps", r.now(t + 13) == "working out the next change", r.now(t + 13))
    think = Lines()
    think.start().event(type="content_block_start", index=0, content_block={"type": "thinking", "thinking": ""})
    for i, line in enumerate(think.out):
        r.feed(line, t + 12)
    r.feed(json.dumps({"type": "system", "subtype": "thinking_tokens", "estimated_tokens": 1250}), t + 60)
    check("... for how long", r.now(t + 110) == "working out the next change, 1 min 40 s so far", r.now(t + 110))
    batch = view.changes(job, r)
    check("the page is told, with how much it has thought", batch["thinking"] == {"since": t + 10, "tokens": 1250}, batch)
    check("nothing new: the page isn't sent the same again", "thinking" not in (view.changes(job, r) or {}))
    for line in Lines(folder=str(folder)).start().tool("Edit", {"file_path": "index.html", "old_string": "a", "new_string": "b"}).out[:4]:
        r.feed(line, t + 120)
    check("a step: no longer thinking", view.changes(job, r)["thinking"] is None and r.now().startswith("changing"), r.now())
    new = {**job, "workdir": str(TMP / "work" / "nothing-yet")}
    batch = mo.View().changes(new, br.BuildReader())
    check("a new build: no page yet, and no made-up one", "file" not in batch, batch)
    demo = mo.View().changes({**job, "demo": True}, br.BuildReader())
    check("the demo doesn't start with its ending", "file" not in demo, demo)

    # what JARVIS may say about it
    fresh()
    check("nothing running: nothing to say", cc.running_now() == [], cc.running_now())
    now = time.time()
    for i, minutes in enumerate((2, 12, 5)):
        cc._jobs[i + 1] = {"id": i + 1, "name": f"old-{i}", "status": "done", "advanced": True, "started": now - 9000,
                           "finished": now - 9000 + minutes * 60, "result": "", "workdir": "x"}
    cc._jobs[7] = {**job, "id": 7, "started": now - 269}
    cc._readers[7] = r
    said = cc.running_now()
    check("one running: how long, what it does, how many steps", len(said) == 1 and "4 min 29 s" in said[0]
          and "changing" in said[0] and "1 step done" in said[0] and "never" in said[0].lower(), said)
    check("... and what's really known about how long: earlier ones", "2 to 12 minutes" in said[0], said)
    told = cc.check_claude_jobs()
    check("asked through the tool: the same, and no time limit as a forecast", "2 to 12 minutes" in told
          and "may take up to" not in told, told)
    cc._readers.pop(7, None)
    fresh()


section("8. what the first live test found", part8)

# --------------------------------------------------------- 9. background work
def part9():
    from core import background as bg
    from core import telemetry as tm

    tm.close()
    bg.step("outside any job")              # nothing, and no crash
    go, seen = threading.Event(), []

    def work():
        bg.step("writing it")
        seen.append(bg.running_now())
        bg.step("putting it in Word")
        go.wait(5)
        return "your document is ready.", "note"
    bg.run("document 'Tea'", work)
    until(lambda: seen, 5)
    check("what it's doing now, in words", len(seen[0]) == 1 and "document 'Tea'" in seen[0][0]
          and "writing it" in seen[0][0], seen)
    tm.flush()
    live = [r for r in tm.recent() if r["what"] == "span"]
    check("while it runs: the job, one step done, one going", [(r["kind"], r["name"], r["status"]) for r in live] ==
          [("work", "document 'Tea'", "running"), ("stage", "writing it", "done"),
           ("stage", "putting it in Word", "running")], live)
    go.set()
    bg.wait(5)
    tm.flush()
    check("finished: all of it", [r["status"] for r in tm.recent() if r["what"] == "span"] == ["done"] * 3
          and bg.running_now() == [], tm.recent())

    def fails():
        bg.step("designing it")
        raise RuntimeError("Google's models were all busy. (429)")
    bg.run("tea display", fails)
    bg.wait(5)
    tm.flush()
    last = [r for r in tm.recent() if r["what"] == "span"][-2:]
    words = [r["text"] for r in tm.recent() if r["what"] == "event"]
    check("one that fails: it and its step, and why", [r["status"] for r in last] == ["failed", "failed"]
          and words == ["Google's models were all busy."], (last, words))
    bg.pop_finished()

    two = [threading.Event(), threading.Event()]

    def job(n):
        bg.step(f"step of {n}")
        two[n].set()
        two[1 - n].wait(5)
        bg.step(f"last of {n}")
        return "x", "x"
    for n in (0, 1):
        bg.run(f"job {n}", lambda n=n: job(n))
    bg.wait(5)
    tm.flush()
    spans = [r for r in tm.recent() if r["what"] == "span"]
    roots = {r["id"]: r["name"] for r in spans if r["kind"] == "work"}
    check("two at once don't mix", all(roots[r["parent"]].split()[-1] == r["name"].split()[-1]
                                      for r in spans if r["name"].startswith(("step of", "last of"))), spans)
    bg.pop_finished()
    tm.close()


section("9. background work", part9)

# ----------------------------------------------------- 10. JARVIS's own work
def part10():
    from core import background as bg
    from core import telemetry as tm
    from skills import monitor as mo

    tm.close()
    fresh()
    live = mo.Activity()
    batch = live.changes()
    check("nothing yet: says so", batch["build"]["id"] == "live" and batch["build"]["status"] == "waiting"
          and batch["build"]["steerable"] is False and "steps" not in batch, batch)
    root = tm.start("request", "request", _said="what's the weather")
    think = tm.start("model", "model", parent=root)
    tm.flush()
    batch = live.changes()
    rows = {x["id"]: x for x in batch["steps"]}
    check("a request under way: its words, and what it waits for", rows[root.id]["label"] == "what's the weather"
          and rows[think.id]["root"] == root.id and rows[think.id]["label"] == "Thinking"
          and batch["build"]["status"] == "running" and "what's the weather" in batch["build"]["now"], batch)
    check("nothing new: nothing sent", live.changes() is None)
    think.event("gemini-x: busy, trying the next model", level="warn")
    think.update(first=0.91, tokens=3512, cached=2900)
    think.end("done", model="gemini-y")
    tool = tm.start("check_claude_jobs", "tool", parent=root)
    tool.end("failed")
    root.end("done", first=1.4)
    tm.flush()
    batch = live.changes()
    rows = {x["id"]: x for x in batch["steps"]}
    note = rows[think.id]["note"]
    check("how the wait was spent, in words", all(w in note for w in ("gemini-y", "0.9 s", "3,512", "2,900", "busy")), note)
    check("a tool in plain words, never 'Claude'", rows[tool.id]["status"] == "failed"
          and "claude" not in json.dumps(batch).lower(), rows)
    check("the time to the first words, over the last requests", "1.4 s" in batch["build"]["sum"], batch["build"])

    build = tm.start("tea-page", "job", job=12, advanced=True)
    tm.start("Edit", "step", parent=build)
    work = tm.start("document 'Tea'", "work")
    tm.start("writing it", "stage", parent=work)
    tm.flush()
    rows = live.changes()["steps"]
    check("background work with its steps; a build as one line that opens it",
          [(x["label"], x.get("opens")) for x in rows] == [("Tea page, advanced build", 12), ("Document 'Tea'", None),
                                                           ("Writing it", None)], rows)
    again = []
    for i in range(400):
        tm.start("request", "request", _said=f"n{i}").end()
        if i % 40 == 0:
            tm.flush()
            again.append(live.changes())
    tm.flush()
    batch = live.changes()
    again = [len(b["steps"]) for b in again if b and b.get("restart")]
    check("a long session: the page starts afresh with the latest", again and max(again) <= mo.Activity.KEEP
          and batch["steps"][-1]["label"] == "n399", (again, len(batch["steps"])))
    tm.close()

    # the window
    h, window = one_window(mo)
    hold = threading.Event()
    try:
        said = mo.show_monitor("")
        until(lambda: window.all("build"), 5)
        check("no build ever: JARVIS's own work instead of nothing", window.all("build")[-1]["id"] == "live", (said, window.sent))
        finished_job(90)
        cc._jobs[90]["finished"] = time.time() - 7200
        said = mo.show_monitor("")
        until(lambda: window.all("build")[-1]["id"] == 90, 5)
        check("the latest build: which, and that it isn't now", window.all("build")[-1]["id"] == 90
              and "tea page 90" in said and "nothing is being built" in said.lower() and "2 hours ago" in said, said)
        bg.run("document 'Tea'", lambda: (hold.wait(8), ("x", "x"))[1])
        said = mo.show_monitor("")
        until(lambda: window.all("build")[-1]["id"] == "live", 5)
        check("a document being written: that, not an old build", window.all("build")[-1]["id"] == "live"
              and "document 'Tea'" in said, said)
        hold.set()
        bg.wait(5)
        bg.pop_finished()
        window.exposed["show_item"]("90")
        until(lambda: window.all("build")[-1]["id"] == 90 and len(window.all("which")[-1]) > 1, 5)
        check("the list in the window: any of them", window.all("build")[-1]["id"] == 90
              and [x["id"] for x in window.all("which")[-1]][:2] == ["live", 90], window.all("which"))
        calls = window.calls
        t0 = time.time()
        h.quiet(5)
        took = time.time() - t0
        until(lambda: "hush(true)" in calls[-1], 2)
        time.sleep(0.2)
        n = len(calls)
        time.sleep(1.3)
        check("while JARVIS works out what you said, the window holds still", took < 0.01 and len(calls) == n
              and any("hush(true)" in c for c in calls[-2:]), calls[-2:])
        h.quiet(0)
        until(lambda: len(calls) > n + 1, 3)
        check("... and carries on at once after it", any("hush(false)" in c for c in calls[n:n + 2])
              and until(lambda: any("jvMonitor" in c for c in calls[n:]), 2), calls[n:])
        for words in ("yourself", "what you're doing", "activity"):
            window.exposed["show_item"]("90")
            mo.show_monitor(words)
            check(f"'{words}': JARVIS's own work", mo._shown["job"] is None)
        check("a wrong pick changes nothing", window.exposed["show_item"]("zz") is None and mo._shown["job"] is None)
    finally:
        hold.set()
        h.close()
        until(lambda: not mo.is_open(), 5)
    fresh()
    tm.close()


section("10. JARVIS's own work", part10)

# ------------------------------------- 11. never in the way of hearing you
def part11():
    from core.voice_in import Ears
    calls, ears = [], Ears.__new__(Ears)
    ears.language, ears.beam_size, ears.hint, ears.hotwords = "en", 5, "", ""
    ears.on_transcribing = calls.append
    said = types.SimpleNamespace(text="Hello.", no_speech_prob=0.1, avg_logprob=-0.2)

    def model(audio, **kw):
        def segments():                 # Whisper works while they're read
            check("still while it works, not only at the start", calls[-1:] == [True], calls)
            yield said
        return segments(), None
    ears.load_whisper = lambda: types.SimpleNamespace(transcribe=model)
    check("a request, then a word check: each holds the window still, then lets go",
          ears.transcribe([0.0]) == "Hello." and ears.transcribe_word([0.0])[0] == "Hello."
          and calls == [True, False, True, False], calls)

    def broken(audio, **kw):
        raise RuntimeError("no model")
    ears.load_whisper = lambda: types.SimpleNamespace(transcribe=broken)
    try:
        ears.transcribe([0.0])
    except RuntimeError:
        pass
    check("... after a failure too", calls[-2:] == [True, False], calls)

    def bad(on):
        raise RuntimeError("hook")
    ears.on_transcribing = bad
    ears.load_whisper = lambda: types.SimpleNamespace(transcribe=lambda a, **k: ([said], None))
    check("a broken hook never costs the words", ears.transcribe([0.0]) == "Hello.")


section("11. never in the way of hearing you", part11)

print()
print("ALL GREEN" if not FAILED else f"{len(FAILED)} FAILED: " + "; ".join(FAILED))
sys.stdout.flush()
os._exit(1 if FAILED else 0)
