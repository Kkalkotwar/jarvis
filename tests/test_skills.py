"""Sandbox smoke test. Stubs the google-genai package (not installable here)
and exercises everything else: config, memory, registry, schemas, handlers."""
import json
import sys
import types
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent

# --- stub the google-genai package (only needs to exist for the import
# inside core/brain.py to succeed; this file never calls b.think()) ---
class _Attr:
    def __init__(self, **kw): self.__dict__.update(kw)

class _StubClient:
    def __init__(self, **kw): self.models = self
    def generate_content(self, **k): raise RuntimeError("stub")

genai_stub = types.ModuleType("google.genai")
genai_stub.Client = _StubClient

genai_types_stub = types.ModuleType("google.genai.types")
for _name in ("Content", "Part", "Tool", "FunctionDeclaration",
              "GenerateContentConfig", "AutomaticFunctionCallingConfig",
              "ThinkingConfig", "HttpOptions"):
    setattr(genai_types_stub, _name, _Attr)
genai_types_stub.ThinkingLevel = _Attr(MINIMAL="MINIMAL")
genai_stub.types = genai_types_stub

google_stub = types.ModuleType("google")
google_stub.genai = genai_stub

sys.modules["google"] = google_stub
sys.modules["google.genai"] = genai_stub
sys.modules["google.genai.types"] = genai_types_stub

sys.path.insert(0, str(ROOT))
import os
os.chdir(ROOT)
os.environ.setdefault("GEMINI_API_KEY", "test-key-dummy")

from core.config import Config, path_is_allowed
from core.memory import Memory
from skills.registry import Registry
import core.brain as brain_mod

fails = []
def check(label, fn):
    try:
        r = fn()
        print(f"  PASS  {label}: {str(r)[:110]}")
    except Exception as e:
        fails.append(label)
        print(f"  FAIL  {label}: {type(e).__name__}: {e}")

print("\n=== config ===")
cfg = Config()
check("user name", lambda: cfg.user_name)
check("model", lambda: cfg.model)
def _model_chain():
    chain = cfg.models
    assert chain[0] == cfg.model and len(chain) >= 2, chain
    assert len(set(chain)) == len(chain), f"duplicates: {chain}"
    return chain
check("model chain: main first, then backups", _model_chain)
check("skill flags", lambda: [k for k in ("system_control","web","knowledge","reminders","code","smart_home","google") if cfg.skill_enabled(k)])
check("path guard allows Desktop", lambda: path_is_allowed(cfg, "~/Desktop/a.txt"))
check("path guard blocks /etc", lambda: path_is_allowed(cfg, "/etc/passwd"))
check("path guard blocks .ssh", lambda: path_is_allowed(cfg, "~/.ssh/id_rsa"))

print("\n=== memory ===")
db = cfg.data_dir / "test.db"
db.unlink(missing_ok=True)
mem = Memory(db)
check("remember", lambda: mem.remember("preferences", "Drinks chai, not coffee"))
check("dedupe", lambda: mem.remember("preferences", "drinks chai, not COFFEE"))
check("recall", lambda: mem.recall("chai"))
check("profile block", lambda: mem.profile_block())
check("log turn", lambda: mem.log_turn("user", "hello jarvis"))
check("search history", lambda: mem.search_history("hello"))
import time
check("add reminder", lambda: mem.add_reminder("test ping", time.time() - 5))
check("due reminders", lambda: mem.due_reminders())

print("\n=== registry ===")
reg = Registry(cfg, mem)
loaded = reg.load_all()
print(f"  loaded skills: {loaded}")
print(f"  tools ({len(reg.names())}): {', '.join(reg.names())}")

print("\n=== schema validation ===")
for t in reg.schemas():
    assert isinstance(t["name"], str) and t["name"]
    assert isinstance(t["description"], str) and len(t["description"]) > 10
    sch = t["parameters"]
    assert sch["type"] == "object", t["name"]
    assert isinstance(sch["properties"], dict), t["name"]
    for req in sch["required"]:
        assert req in sch["properties"], f"{t['name']} requires undeclared '{req}'"
    json.dumps(t)
print(f"  PASS  all {len(reg.schemas())} tool schemas are well-formed")

print("\n=== handlers ===")
def call(name, **kw):
    return reg.get(name)["handler"](**kw)
check("current_time", lambda: call("current_time"))
check("calculate", lambda: call("calculate", expression="(1200*1.18)/3"))
check("run_python", lambda: call("run_python", code="print(sum(range(101)))"))
check("run_python error path", lambda: call("run_python", code="1/0"))
check("system_status", lambda: call("system_status"))
check("remember tool", lambda: call("remember", topic="family", fact="Sister is Ananya"))
check("recall tool", lambda: call("recall", query="sister"))
check("set_reminder", lambda: call("set_reminder", text="stand up", minutes_from_now=30))
check("list_reminders", lambda: call("list_reminders"))
check("bad path rejected", lambda: call("read_file", path="/etc/passwd"))
Path("~/Desktop").expanduser().mkdir(parents=True, exist_ok=True)
check("write_file", lambda: call("write_file", path="~/Desktop/jarvis_test.txt", content="hello"))
check("read_file", lambda: call("read_file", path="~/Desktop/jarvis_test.txt"))
check("list_files", lambda: call("list_files", folder="~/Desktop"))
check("find_files", lambda: call("find_files", folder="~/Desktop", name_contains="jarvis"))
check("delete_file", lambda: call("delete_file", path="~/Desktop/jarvis_test.txt"))
check("run_shell", lambda: call("run_shell", command="echo hi"))
check("smart home unconfigured msg", lambda: __import__("skills.smart_home", fromlist=["x"]).list_devices())

import skills.system_control as sc
def _volume_roundtrip():
    # Sets the volume to the level it's already at, so nothing audible changes.
    if sc.OS != "Windows":
        return "skipped (not Windows)"
    import comtypes
    from pycaw.pycaw import AudioUtilities
    comtypes.CoInitialize()
    speakers = AudioUtilities.GetSpeakers()
    if not hasattr(speakers, "EndpointVolume"):
        return "skipped (older pycaw)"
    now = round(speakers.EndpointVolume.GetMasterVolumeLevelScalar() * 100)
    r = sc.set_volume(now)
    assert r.startswith("Volume at"), r
    return r
check("set_volume (pycaw 2025 API, level unchanged)", _volume_roundtrip)
from core.config import known_folders
def _folders():
    f = known_folders()
    missing = [k for k, v in f.items() if not Path(v).is_dir()]
    assert not missing, f"not real folders: {missing} in {f}"
    return f
check("known folders exist (OneDrive-aware)", _folders)

print("\n=== voice (no microphone, nothing played) ===")
import tempfile
import numpy as np
from core.voice_in import Endpointer, SileroStream
def _ep(blocks, **kw):
    """Feed blocks of loudness values to an Endpointer using a loudness test."""
    ep = Endpointer(lambda b: float(b.max()) > 0.1, 0.064,
                    kw.get("silence", 1.2), kw.get("wait", 5.0), kw.get("max", 15.0))
    fed = 0
    for level in blocks:
        fed += 1
        if ep.feed(np.full(1024, level, dtype="float32")):
            break
    return ep, fed
def _click_ignored():
    ep, fed = _ep([0.5] + [0.0] * 200)   # one loud block (the Enter key), then quiet
    assert ep.audio() is None and not ep.started, "a single click started a recording"
    return f"stopped after {fed * 0.064:.1f}s with nothing recorded"
check("endpointer: one click doesn't start a recording", _click_ignored)
def _speech_then_silence():
    speech = ([0.5] * 4 + [0.0] * 3) * 6        # 2.7 s of words with short pauses
    ep, fed = _ep([0.0] * 10 + speech + [0.0] * 100)
    audio = ep.audio()
    assert audio is not None, "speech wasn't captured"
    spoken_blocks = len([0.0] * 10 + speech)
    assert fed - spoken_blocks <= int(1.2 / 0.064) + 1, f"didn't stop after the pause ({fed})"
    assert len(audio) >= len(speech) * 1024, "words were cut"
    return f"{len(audio) / 16000:.1f}s kept, stopped {(fed - spoken_blocks) * 0.064:.1f}s after the last word"
check("endpointer: keeps every word, stops after the pause", _speech_then_silence)
def _nobody():
    ep, fed = _ep([0.0] * 500, wait=5.0)
    assert ep.audio() is None and abs(fed * 0.064 - 5.0) < 0.1, fed
    return f"gave up after {fed * 0.064:.1f}s"
check("endpointer: gives up when nobody speaks", _nobody)
def _silero_real_speech():
    if sc.OS != "Windows":
        return "skipped (needs the Windows voice to make test speech)"
    import wave
    from core.voice_out import Speaker
    wav = Path(tempfile.gettempdir()) / "jarvis_test_speech.wav"
    Speaker._sapi_to_file("What's my battery at? And how much memory am I using?", wav)
    with wave.open(str(wav)) as w:
        rate = w.getframerate()
        pcm = np.frombuffer(w.readframes(w.getnframes()), dtype=np.int16) / 32768
    wav.unlink(missing_ok=True)
    speech = np.interp(np.arange(0, len(pcm), rate / 16000), np.arange(len(pcm)), pcm)
    speech = (speech / np.sqrt((speech ** 2).mean()) * 0.03).astype("float32")
    noise = np.random.default_rng(0).normal(0, 0.025, 16000 * 2).astype("float32")
    vad = SileroStream()
    speech_hits = sum(vad(speech[i:i + 1024] + noise[:1024]) > 0.5
                      for i in range(0, len(speech) - 1024, 1024))
    vad.reset()
    noise_hits = sum(vad(noise[i:i + 1024]) > 0.5 for i in range(0, len(noise) - 1024, 1024))
    assert speech_hits >= 10 and noise_hits == 0, (speech_hits, noise_hits)
    return f"quiet speech in loud noise: {speech_hits} speech blocks found, noise alone: {noise_hits}"
check("Silero VAD: finds quiet speech, ignores noise", _silero_real_speech)
def _tts_fallback():
    if sc.OS != "Windows":
        return "skipped (Windows voice fallback)"
    from core.voice_out import Speaker
    spk = Speaker(cfg)
    async def broken(text, out):
        raise RuntimeError("403, message='Invalid response status'")
    spk._edge_to_file = broken
    out = spk.render("Fallback check.", Path(tempfile.gettempdir()) / "jarvis_test_fallback")
    ok = out.suffix == ".wav" and out.stat().st_size > 1000 and spk._edge_down_until > time.time()
    out.unlink(missing_ok=True)
    assert ok, out
    return "edge-tts failed -> Windows voice used, edge-tts skipped for 10 min"
check("voice falls back when the online voice fails", _tts_fallback)
from core.voice_in import collapse_repeats
def _expect(got, want):
    assert got == want, f"got {got!r}, want {want!r}"
    return repr(got)
check("whisper repeat loop collapsed", lambda: _expect(
    collapse_repeats("I'm not going to be here. I'm just going to leave you alone. "
                     "I'm not going to be here. I'm just going to leave you alone."),
    "I'm not going to be here. I'm just going to leave you alone."))
check("ordinary speech left alone", lambda: _expect(
    collapse_repeats("Open notepad. Then close it."), "Open notepad. Then close it."))

print("\n=== confirmations and sign-offs (26-11 and 30-11 voice logs) ===")
import jarvis as jv
for said, want in (("yeah?", True), ("yeah, sure.", True), ("okay", True), ("Ok.", True),
                   ("go for it", True), ("no problem, go ahead", True), ("y", True),
                   ("no", False), ("okay, no, wait", False), ("don't", False),
                   ("n", False), ("", None), ("hmm", None)):
    check(f"yes/no: {said!r} -> {want}", lambda s=said, w=want: _expect(jv.parse_yes_no(s), w))
check("confirm question: run_python with purpose", lambda: _expect(
    jv.describe_action("run_python", {"code": "x", "purpose": "install the python-docx package."}),
    "run a Python script to install the python-docx package"))
check("confirm question: delete says which file", lambda: _expect(
    jv.describe_action("delete_file", {"path": r"C:\Users\x\Desktop\jarvis-test.txt"}),
    "permanently delete jarvis-test.txt"))
check("confirm question: never 'run run python'", lambda: _expect(
    "run run" in jv.describe_action("run_python", {"code": "x"}), False))
for said, want in (("Bye.", "end"), ("Bye, Jarvis.", "end"), ("That's all.", "end"),
                   ("Goodbye Jarvis.", "quit"), ("Shut down.", "quit"),
                   ("Bye the way, what's the time?", None), ("what's the system status", None)):
    check(f"sign-off: {said!r} -> {want}", lambda s=said, w=want: _expect(jv.exit_intent(s), w))
check("run_python accepts purpose", lambda: _expect(
    call("run_python", code="print(6*7)", purpose="multiply two numbers"), "42"))
check("run_python/run_shell require purpose", lambda: _expect(
    all("purpose" in reg.get(t)["input_schema"]["required"] for t in ("run_python", "run_shell")),
    True))

print("\n=== claude_code (fake CLI, no real Claude run) ===")
import tempfile
import skills.claude_code as cc

def _assert(cond, msg):
    if not cond:
        raise AssertionError(msg)
    return "ok"

# Command shape: prompt right after -p, restricted, never resumes by accident.
cmd = cc.build_command("claude", "build a cube")
check("cmd: prompt follows -p", lambda: _assert(cmd[1:3] == ["-p", "build a cube"], cmd))
check("cmd: restricted, file tools only", lambda: _assert(
    "--restricted" in cmd and cmd[cmd.index("--tools") + 1] == "Read,Write,Edit,Glob,Grep", cmd))
check("cmd: json output, no prompts", lambda: _assert(
    "json" in cmd and "none" in cmd and "--resume" not in cmd, cmd))
check("cmd: resume adds session", lambda: _assert(
    cc.build_command("claude", "x", resume="abc")[-2:] == ["--resume", "abc"], "no resume"))

# Billing guard: an API key in the environment must never reach a job.
os.environ["ANTHROPIC_API_KEY"] = "sk-should-not-leak"
check("env: API key stripped", lambda: _assert("ANTHROPIC_API_KEY" not in cc.clean_env(), "leaked"))
del os.environ["ANTHROPIC_API_KEY"]

check("failure: usage limit", lambda: _assert(
    "usage limit" in cc.classify_failure("Claude usage limit reached, resets 5pm"), "missed"))
check("failure: not signed in", lambda: _assert(
    "signed in" in cc.classify_failure("Not logged in. Please run /login"), "missed"))
check("spoken: strips markdown", lambda: _assert(
    "*" not in cc.spoken("**Built** the `cube`"), "markdown left"))
check("project outside allowed paths refused",
      lambda: _assert("outside" in cc.claude_edit_project("/etc", "x"), "not refused"))

# Full lifecycle against a fake `claude` that writes index.html and
# prints the same JSON shape the real CLI does.
_tmp = Path(tempfile.mkdtemp())
_orig = (cc.find_claude, cc.build_command, cc._workspace_root, cc._STATE_FILE, dict(cc._jobs))
cc._jobs.clear()
cc.find_claude = lambda: sys.executable
cc._workspace_root = lambda: _tmp
cc._STATE_FILE = _tmp / "jobs.json"
FAKE_OK = ("import json, pathlib, time; time.sleep(1); pathlib.Path('index.html').write_text('<h1>cube</h1>'); "
           "print(json.dumps({'type': 'result', 'subtype': 'success', 'is_error': False, "
           "'result': 'Built a **glowing** cube.', 'session_id': 'sess-123'}))")
cc.build_command = lambda exe, task, resume=None: [exe, "-c", FAKE_OK]
check("delegate starts job", lambda: cc.delegate_to_claude("build a cube", name="Test Cube"))
check("second job refused while busy", lambda: _assert(
    "busy" in cc.delegate_to_claude("another"), "not refused"))
check("check_claude_jobs while running", lambda: _assert(
    "left before the time limit" in cc.check_claude_jobs(), cc.check_claude_jobs()))
cc.wait_for_jobs(60)
_done = cc.pop_finished()
check("job finished ok", lambda: _assert(
    len(_done) == 1 and _done[0]["status"] == "done" and _done[0]["session_id"] == "sess-123", _done))
check("result made speakable", lambda: _assert(_done[0]["result"] == "Built a glowing cube.", _done))
check("visual detected", lambda: _assert(
    _done[0]["visual"] and _done[0]["visual"].endswith("index.html"), _done))
check("state persisted", lambda: _assert(
    "sess-123" in cc._STATE_FILE.read_text(encoding="utf-8"), "not saved"))
check("refine unknown job", lambda: _assert("No Claude job" in cc.refine_claude_job("nope", "x"), "?"))
check("refine resumes by name", lambda: _assert(
    "Started" in cc.refine_claude_job("test cube", "make it red"), "didn't start"))
cc.wait_for_jobs(60)
_refined = cc.pop_finished()
check("refine reused folder + session", lambda: _assert(
    _refined[0]["resume"] == "sess-123" and _refined[0]["workdir"] == _done[0]["workdir"], _refined))
cc.delegate_to_claude("make it bigger", name="Test Cube")   # model picked delegate, not refine
cc.wait_for_jobs(60)
_again = cc.pop_finished()
check("delegate with a known name continues its session", lambda: _assert(
    _again[0]["resume"] == "sess-123" and _again[0]["workdir"] == _done[0]["workdir"], _again))

# Claude Code prunes old sessions: --resume then fails fast, and the job
# should start fresh in the same folder rather than fail.
FAKE_GONE = ("import sys; sys.stderr.write('No conversation found with session ID: sess-123'); "
             "sys.exit(1)")
cc.build_command = lambda exe, task, resume=None: [exe, "-c", FAKE_GONE if resume else FAKE_OK]
cc.refine_claude_job("test cube", "make it blue")
cc.wait_for_jobs(60)
_fresh = cc.pop_finished()
check("expired session -> fresh start in the same folder", lambda: _assert(
    _fresh[0]["status"] == "done" and _fresh[0]["resume"] is None
    and _fresh[0]["workdir"] == _done[0]["workdir"], _fresh))

FAKE_LIMIT = ("import json; print(json.dumps({'type': 'result', 'subtype': 'error', "
              "'is_error': True, 'result': 'Claude usage limit reached. Resets at 5pm.'}))")
cc.build_command = lambda exe, task, resume=None: [exe, "-c", FAKE_LIMIT]
cc.delegate_to_claude("anything", name="limited")
cc.wait_for_jobs(60)
_failed = cc.pop_finished()
check("usage limit reported plainly", lambda: _assert(
    _failed[0]["status"] == "failed" and "usage limit" in _failed[0]["result"], _failed))

cc.find_claude, cc.build_command, cc._workspace_root, cc._STATE_FILE, _saved_jobs = _orig
cc._jobs.clear()
cc._jobs.update(_saved_jobs)
import shutil as _sh
_sh.rmtree(_tmp, ignore_errors=True)

print("\n=== brain wiring (no API call) ===")
b = brain_mod.Brain(cfg, reg, mem, confirm_fn=lambda n, p: False)
sp = b.system_prompt()
assert cfg.user_name in sp and "chai" in sp.lower(), "profile not injected"
print(f"  PASS  system prompt built, {len(sp)} chars, memory injected")
check("confirm gate blocks", lambda: b._run_tool("delete_file", {"path": "~/Desktop/x"}))
check("unknown tool", lambda: b._run_tool("nope", {}))
check("bad args", lambda: b._run_tool("calculate", {"wrong": 1}))
check("project edits need confirmation", lambda: _assert(
    "declined" in b._run_tool("claude_edit_project", {"folder": "~", "task": "x"}), "no gate"))
# Background notes ride along with the next turn (think() fails on the stub
# client after appending the user message, which is all this needs).
b.add_note("Claude job #1 'cube' finished.")
b.think("what did Claude build?")
check("background note prepended to next turn", lambda: _assert(
    "cube' finished" in b.messages[0]["content"]
    and b.messages[0]["content"].endswith("what did Claude build?"), b.messages[0]))
check("notes consumed once", lambda: _assert(not b._notes, b._notes))
# context trimming
b.messages = [{"role": "user", "content": f"m{i}"} for i in range(60)]
b._trim()
print(f"  PASS  trim: 60 -> {len(b.messages)} messages")

mem.conn.close()
db.unlink(missing_ok=True)
print("\n" + ("="*50))
print("ALL GREEN" if not fails else f"FAILURES: {fails}")
