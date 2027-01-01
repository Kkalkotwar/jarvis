"""Sandbox smoke test. Stubs the google-genai package (not installable here)
and exercises everything else: config, memory, registry, schemas, handlers."""
import json
import sys
import types
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
import os

# The user's real keys in .env must never reach a test: load_dotenv doesn't
# replace a variable that is already set, so an empty one keeps them out.
for _key in ("GROQ_API_KEY", "TAVILY_API_KEY", "BRAVE_API_KEY", "SERPER_API_KEY"):
    os.environ[_key] = ""
os.environ["OPENROUTER_API_KEY"] = ""
os.environ["JARVIS_SERVICE"] = "google"    # written for Gemini's chain; OpenRouter has its own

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

# "python tests/test_skills.py 2 4" runs only those parts; no number runs all. The
# five parts don't share anything, so they can run at the same time.
_LINES = Path(__file__).read_text(encoding="utf-8").splitlines()
_STARTS = [next(i for i, line in enumerate(_LINES, 1) if line.startswith(start))
           for start in ('print("\\n=== interrupt by voice', "def _turn_slow_reply", 'print("\\n=== claude_code',
                         'print("\\n=== Phase 7: UI builder')]
_ONLY = {int(a) for a in sys.argv[1:] if a.isdigit()}
from time import perf_counter as _clock
fails = []
def check(label, fn):
    line = sys._getframe(1).f_lineno
    if _ONLY and 1 + sum(line >= s for s in _STARTS) not in _ONLY:
        return
    began = _clock()
    try:
        r = fn()
        took = _clock() - began
        print(f"  PASS  {label}: {str(r)[:110]}" + (f"  ({took:.0f} s)" if took >= 3 else ""))
    except Exception as e:
        fails.append(label)
        print(f"  FAIL  {label}: {type(e).__name__}: {e}")

print("\n=== config ===")
cfg = Config()
# Lines written in code use "Sir", and now and then "Boss": pinned here.
cfg._raw.setdefault("user", {})["address_sometimes_share"] = 0
# Fake voices hand back fake MP3s; the AI colour is tested on its own.
cfg._raw.setdefault("voice", {})["ai_filter"] = 0
check("user name", lambda: cfg.user_name)
def _address_forms():
    c = Config()
    c._raw["user"].update({"address_as": "Sir", "address_as_devanagari": "सर",
                           "address_sometimes": "Boss", "address_sometimes_devanagari": "बॉस",
                           "address_sometimes_share": 0.2})
    got = [c.address(chance=0.1), c.address(chance=0.5), c.address(True, chance=0.9),
           c.address(True, chance=0.1)]
    assert got == ["Boss", "Sir", "सर", "बॉस"], got
    picks = [c.address() for _ in range(2000)]
    share = picks.count("Boss") / len(picks)
    assert 0.15 < share < 0.25, share
    c._raw["user"]["address_sometimes"] = ""
    assert c.address(chance=0.0) == "Sir"
    return f"Sir mostly, Boss {share:.0%} of the time; सर / बॉस in Devanagari"
check("address: mostly Sir, now and then Boss", _address_forms)
check("model", lambda: cfg.model)
def _model_chain():
    chain = cfg.models
    assert chain[0] == cfg.model and len(chain) >= 2, chain
    assert len(set(chain)) == len(chain), f"duplicates: {chain}"
    return chain
check("model chain: main first, then backups", _model_chain)
check("skill flags", lambda: [k for k in ("system_control","web","knowledge","reminders","code","reasoning","documents","data_science","smart_home","google") if cfg.skill_enabled(k)])
def _reasoning_chain():
    chain = cfg.get("assistant.reasoning_models")
    assert chain and chain[0] != cfg.model, chain
    return chain
check("reasoning models configured, distinct from the main one", _reasoning_chain)
check("path guard allows Desktop", lambda: path_is_allowed(cfg, "~/Desktop/a.txt"))
check("path guard blocks /etc", lambda: path_is_allowed(cfg, "/etc/passwd"))
check("path guard blocks .ssh", lambda: path_is_allowed(cfg, "~/.ssh/id_rsa"))

print("\n=== memory ===")
db = cfg.data_dir / f"test{''.join(map(str, sorted(_ONLY)))}.db"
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
def _state_kept():
    mem.set_state("k", "one")
    mem.set_state("k", "two")
    assert mem.get_state("k") == "two" and mem.get_state("missing", "-") == "-"
    return "set, overwritten, read back"
check("state survives (set, overwrite, get)", _state_kept)

print("\n=== greetings (core/greeting.py) ===")
from datetime import datetime as _dt
from core import greeting as gr
def _greet_db():
    p = cfg.data_dir / "greet.db"
    p.unlink(missing_ok=True)
    return Memory(p)
def _greeting_kinds():
    m = _greet_db()
    evening = _dt(2026, 12, 10, 19, 30)
    first = gr.due(m, cfg, evening)
    assert first.get("first_today") and first["part"] == "evening" and "late" not in first, first
    line = gr.prompt_line(first, m, "Kunal")
    assert "first conversation with you today" in line and "the evening" in line, line
    gr.record(m, first, "Good evening, Sir. It's twenty-three degrees.", evening)
    assert gr.due(m, cfg, _dt(2026, 12, 10, 21, 0)) == {}, "greeted twice in an evening"
    # 1 am belongs to the same day (it starts at 4 am): no "good morning", but late once
    late = gr.due(m, cfg, _dt(2026, 12, 11, 1, 0))
    assert late.get("late") and not late.get("first_today"), late
    # 28 Dec: "Good night, Sir. Battery's at eighty percent" sounds like goodbye
    assert "good night" in gr.prompt_line(late, m, "Kunal").lower(), "no word on 'good night'"
    assert "good night" not in line.lower(), line
    gr.record(m, late, "Burning the midnight oil, Sir?", _dt(2026, 12, 11, 1, 0))
    assert gr.due(m, cfg, _dt(2026, 12, 11, 2, 0)) == {}
    morning = gr.due(m, cfg, _dt(2026, 12, 11, 8, 0))
    assert morning.get("first_today") and morning["part"] == "morning", morning
    recent = gr.prompt_line(morning, m, "Kunal")
    assert '"Good evening, Sir."' in recent and '"Burning the midnight oil, Sir?"' in recent, recent
    # back after days, and a birthday
    gap = gr.due(m, cfg, _dt(2026, 12, 20, 10, 0), last_seen=_dt(2026, 12, 11, 8, 0).timestamp())
    assert gap.get("back_days") == 9 and "back after 9 days" in gr.prompt_line(gap, m, "Kunal"), gap
    saved = cfg._raw["user"].get("birthday", "")
    cfg._raw["user"]["birthday"] = "12-20"
    try:
        bday = gr.due(m, cfg, _dt(2026, 12, 20, 10, 0))
        assert bday.get("birthday") and "birthday" in gr.prompt_line(bday, m, "Kunal"), bday
        gr.record(m, bday, "Happy birthday, Sir.", _dt(2026, 12, 20, 10, 0))
        assert not gr.due(m, cfg, _dt(2026, 12, 20, 18, 0)).get("birthday")
    finally:
        cfg._raw["user"]["birthday"] = saved
    m.conn.close()
    return "first today / part of the day / late once a night / back after days / birthday / no repeats"
check("greetings: when one is due, and never twice", _greeting_kinds)
def _startup_lines():
    import random as _r
    m = _greet_db()
    rng = _r.Random(3)
    t = _dt(2026, 12, 10, 9, 0)
    line, why = gr.startup_line(m, cfg, t, rng)
    assert line in [p.format(addr="Sir", days="", part="morning") + gr.BRIEFING_OFFER
                    for p in gr.STARTUP_LINES["morning"]], line     # the day's one offer (29 Dec)
    gr.record(m, why, line, t)
    assert not gr.due(m, cfg, _dt(2026, 12, 10, 9, 30)), "the first reply greeted again after start-up"
    again = [gr.startup_line(m, cfg, _dt(2026, 12, 10, 14, 0), rng) for _ in range(6)]
    assert all(w == {"again": True} for _l, w in again), again
    assert all("online" in l.lower() for l, _w in again), again
    m.conn.close()
    return f"{line!r}, then {again[0][0]!r} after a restart"
check("greetings: start-up line, then no greeting in the first reply", _startup_lines)
try:
    (cfg.data_dir / "greet.db").unlink(missing_ok=True)
except OSError:
    pass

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
class _JSON:
    def __init__(self, data): self.data = data
    def raise_for_status(self): pass
    def json(self):
        if isinstance(self.data, Exception):
            raise self.data
        return self.data
def _with_fake_web(fake_get, fn):
    """Run fn with requests.get faked and the places cache in a temp file."""
    import tempfile as _tf
    import skills.web as web
    tmp = Path(_tf.gettempdir()) / "jarvis_test_places.json"
    tmp.unlink(missing_ok=True)
    saved = web.requests.get, web._places_file, web._places
    web.requests.get, web._places_file, web._places = fake_get, (lambda: tmp), None
    try:
        return fn(web)
    finally:
        web.requests.get, web._places_file, web._places = saved
        tmp.unlink(missing_ok=True)
def _weather_defaults_to_base_city():
    asked = []
    def fake_get(url, params=None, **kw):
        asked.append((url, dict(params or {})))
        if "geocoding" in url:
            return _JSON({"results": [{"name": params["name"], "latitude": 1.0, "longitude": 2.0,
                                       "admin1": "Somewhere", "country": "Testland"}]})
        if "forecast" in url:
            return _JSON({"current": {"temperature_2m": 12.8, "apparent_temperature": 10.6,
                                      "relative_humidity_2m": 95, "weather_code": 51,
                                      "wind_speed_10m": 19.1},
                          "daily": {"temperature_2m_min": [9.2], "temperature_2m_max": [13.4],
                                    "sunrise": ["2026-12-01T07:43"], "sunset": ["2026-12-01T15:55"]}})
        raise AssertionError(f"unexpected request to {url}")
    home, london, _again = _with_fake_web(fake_get, lambda web: (
        web.get_weather(), web.get_weather("London"), web.get_weather("london")))
    geocoded = [p["name"] for u, p in asked if "geocoding" in u]
    base = (cfg.get("user.location") or "").split(",")[0].strip()
    assert geocoded == [base, "London"], f"looked up {geocoded} (second London should be cached)"
    assert london.startswith("London, Somewhere, Testland: light drizzle, now 13°C"), london
    assert "sunrise 07:43 AM, sunset 03:55 PM" in london, london
    return london
check("weather: no city -> base city; named city wins; places cached", _weather_defaults_to_base_city)
def _weather_falls_back():
    asked = []
    def fake_get(url, params=None, **kw):
        asked.append(url)
        if "open-meteo" in url:
            raise ConnectionError("Open-Meteo unreachable")
        return _JSON(ValueError("wttr.in sent junk"))
    out = _with_fake_web(fake_get, lambda web: web.get_weather("London"))
    assert any(u.startswith("https://wttr.in/London?") for u in asked), asked
    assert out.startswith("Couldn't get the weather (Open-Meteo: Open-Meteo unreachable; "
                          "wttr.in: wttr.in sent junk)"), out
    return out
check("weather: Open-Meteo down -> wttr.in tried; both down -> one plain sentence", _weather_falls_back)
def _status_fast():
    t0 = time.perf_counter(); r = call("system_status"); took = time.perf_counter() - t0
    assert "busiest_processes" not in r and took < 2.0, (took, list(r))
    return f"{took:.2f}s: {sorted(r)}"
check("system_status is fast by default", _status_fast)
def _status_processes():
    r = call("system_status", processes=True)["busiest_processes"]
    assert isinstance(r, list) and r and any(p["cpu"] > 0 or p["memory_gb"] > 0 for p in r), r
    return r[:2]
check("system_status processes=True gives real numbers", _status_processes)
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
def _delete_read_only_folder():
    # OneDrive marks synced folders read-only; Windows then refuses rmdir.
    import stat as _st, tempfile as _tf
    top = Path(_tf.mkdtemp(prefix="jarvis_ro_"))
    (top / "sub").mkdir()
    (top / "sub" / "a.txt").write_text("x")
    for q in (top / "sub" / "a.txt", top / "sub", top):
        os.chmod(q, _st.S_IREAD)
    out = call("delete_file", path=str(top))
    assert out.startswith("Deleted") and not top.exists(), out
    return out
check("delete_file removes a read-only folder (OneDrive)", _delete_read_only_folder)
check("run_shell", lambda: call("run_shell", command="echo hi"))
check("smart home unconfigured msg", lambda: __import__("skills.smart_home", fromlist=["x"]).list_devices())

import skills.system_control as sc
from core import nearby
nearby.Nearby._save = lambda self: None         # made-up routes never reach the user's own list of places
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
class _BrokenLive:
    """A live voice connection that fails every sentence."""
    def __init__(self, exc=None):
        self.exc, self.calls = exc or ConnectionError("Microsoft closed the voice connection"), 0
    def synthesize(self, *_a):
        self.calls += 1
        raise self.exc
    def open(self): pass
    def close(self): pass
def _tts_fallback():
    if sc.OS != "Windows":
        return "skipped (Windows voice fallback)"
    from core.voice_out import Speaker
    spk = Speaker(cfg)
    async def broken(*_args):
        raise RuntimeError("403, message='Invalid response status'")
    spk._edge_to_file = broken
    if spk.live is not None:            # the live connection fails the same way
        spk.live.close()
        spk.live = _BrokenLive()
    out = spk.render("Fallback check.", Path(tempfile.gettempdir()) / "jarvis_test_fallback")
    ok = out.suffix == ".wav" and out.stat().st_size > 1000 and spk._edge_down_until > time.time()
    out.unlink(missing_ok=True)
    assert ok, out
    return "edge-tts failed -> Windows voice used, edge-tts skipped for 10 min"
check("voice falls back when the online voice fails", _tts_fallback)
def _ai_colour():
    from core import voice_fx
    sr = voice_fx.SR
    t = np.arange(sr * 2) / sr
    x = (0.3 * np.sin(2 * np.pi * 440 * t) * (t < 1.0)).astype(np.float32)   # a tone, then quiet
    y = voice_fx.colour(x, sr, 0.6)
    assert len(y) == len(x) and abs(np.max(np.abs(y)) - np.max(np.abs(x))) < 1e-4
    assert np.array_equal(voice_fx.colour(x, sr, 0), x), "strength 0 must leave it alone"
    ring = float(np.abs(y[int(sr * 1.01):int(sr * 1.06)]).max())    # the room after the tone
    assert ring > 1e-3 and float(np.abs(y[int(sr * 1.5):]).max()) < 1e-3, ring
    p = Path(tempfile.gettempdir()) / "jarvis_test_fx.wav"
    voice_fx.write_wav(p, x)
    out = voice_fx.colour_file(p, 0.6)
    back = voice_fx.decode(out, sr)
    out.unlink(missing_ok=True)
    # The second of quiet after the tone is cut to the 0.3 s pause (plus the room's ring).
    assert out == p and sr * 1.25 < len(back) < sr * 1.45, (out, len(back) / sr)
    return (f"same peak, the room rings on briefly ({ring:.3f}), a WAV in and out, "
            f"{len(x) / sr:.1f} s -> {len(back) / sr:.2f} s")
check("AI colour: a light room and sheen, nothing lost", _ai_colour)
def _trim_silence():
    from core import voice_fx
    sr = voice_fx.SR
    rng = np.random.default_rng(1)
    hiss = lambda s: rng.normal(0, 1e-4, int(s * sr)).astype(np.float32)   # an MP3's quiet isn't zero
    t = np.arange(sr) / sr
    words = (0.3 * np.sin(2 * np.pi * 220 * t)).astype(np.float32)
    clip = np.concatenate([hiss(0.23), words, hiss(0.86)])     # Microsoft's head and tail (11 Dec)
    y = voice_fx.trim(clip, sr, tail=0.3)
    head = np.argmax(np.abs(y) > 0.01) / sr                 # silence before the first word
    tail = np.argmax(np.abs(y[::-1]) > 0.01) / sr           # ... and after the last
    assert 0.04 <= head <= 0.06 and 0.29 <= tail <= 0.32, (head, tail)
    assert len(voice_fx.trim(np.zeros(sr, np.float32))) == sr          # all quiet: left alone
    return f"{len(clip) / sr:.2f} s -> {len(y) / sr:.2f} s: {head:.2f} s before the words, {tail:.2f} s after"
check("voice clips: the silent start and end are cut (a quick 'yes' is heard)", _trim_silence)
def _render_colour_and_backup():
    from core import voice_fx
    from core.voice_out import Speaker
    spk = Speaker(cfg)
    spk.fx = 0.6
    base = Path(tempfile.gettempdir()) / "jarvis_test_render"
    def plain(text, b):         # a clip made without the colour (edge-tts, the Windows voice)
        return voice_fx.write_wav(b.with_suffix(".wav"), np.full(2400, 0.05, np.float32)), False
    coloured = []
    real_colour = voice_fx.colour_file
    spk._render_raw = plain
    try:
        voice_fx.colour_file = lambda src, s, *gap: (coloured.append(s), src)[1]
        out = spk.render("Hello.", base)
        assert coloured == [0.6] and out.exists(), coloured
        def broken(src, s, *gap):
            raise RuntimeError("no decoder")
        voice_fx.colour_file = broken
        out = spk.render("Hello again.", base)         # the effect fails: the plain clip plays
        assert out.exists(), out
    finally:
        voice_fx.colour_file = real_colour
        del spk._render_raw
        out.unlink(missing_ok=True)
    # Microsoft down: English goes to Kokoro once it's loaded, Devanagari never does
    class _FakeKokoro:
        failed, loads = None, 0
        def load(self): self.loads += 1
        ready, said = True, []
        def to_file(self, text, out_path, fx=0.0):
            self.said.append(text)
            return voice_fx.write_wav(out_path, np.full(2400, 0.05, np.float32))
    spk.fx = 0
    async def down(*_a):
        raise RuntimeError("403, message='Invalid response status'")
    spk._edge_to_file = down
    if spk.live is not None:
        spk.live.close()
        spk.live = _BrokenLive()
    spk.kokoro = _FakeKokoro()
    out = spk.render("Kokoro takes over.", base)
    route = spk.last_route
    out.unlink(missing_ok=True)
    assert route == "kokoro" and spk.kokoro.said == ["Kokoro takes over."], (route, spk.kokoro.said)
    try:
        spk.render("जी सर, मैं तैयार हूँ।", base).unlink(missing_ok=True)
    except Exception:
        pass                    # no Hindi voice on this machine: that's the system voice's call
    assert spk.kokoro.said == ["Kokoro takes over."], spk.kokoro.said
    spk.kokoro.ready = False
    if sc.OS == "Windows":
        out = spk.render("Not loaded yet.", base)
        out.unlink(missing_ok=True)
        assert spk.last_route == "system", spk.last_route
    time.sleep(0.1)
    assert spk.kokoro.loads >= 1, "needed and not loaded: loading should have started"
    return "coloured WAV; plain clip if the effect fails; Kokoro for English when Microsoft's down"
check("voice: AI colour on every clip, Kokoro as the offline backup", _render_colour_and_backup)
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
check("whisper word loop collapsed (2 Dec log)", lambda: _expect(
    collapse_repeats("Okay, so, so, so, so, so, so, so, so,"), "Okay, so,"))
check("emphasis and stammers kept", lambda: _expect(
    collapse_repeats("No, no, no. Can you, can you prepare me a data set?"),
    "No, no, no. Can you, can you prepare me a data set?"))
from core import language as _lang
for said, now, want in (("Can we speak in Hindi?", "english", "hindi"),
                        ("I told you can we speak in Hindi?", "marathi", "hindi"),
                        ("Could you speak in Marathi?", "english", "marathi"),
                        ("Talk in Hindi.", "english", "hindi"),
                        ("Hindi mein baat karo.", "english", "hindi"),
                        ("Please speak in English from now on.", "hindi", "english"),
                        ("I told you to speak in Hindi, why are you speaking in English?",
                         "english", "hindi"),
                        ("Stop speaking Hindi.", "hindi", "english"),
                        ("Yes, Hindi.", "english", "hindi"), ("No, English.", "hindi", "english"),
                        ("Can we speak in these herbs?", "english", None),
                        ("How do you say thank you in Hindi?", "english", None),
                        ("Reply to the email in Hindi.", "english", None),
                        ("You are speaking Hindi well.", "hindi", None),
                        ("I am saying that you are not listening to my Hindi or English "
                         "properly.", "hindi", None)):
    check(f"language asked: {said[:44]!r} -> {want}",
          lambda s=said, n=now, w=want: _expect(_lang.requested(s, n), w))
check("language: a remembered 'converse in Marathi' is left out of the prompt", lambda: _expect(
    (_lang.is_language_preference("Kunal speaks Marathi and wants to converse in Marathi."),
     _lang.is_language_preference("Kunal Kalkotwar prefers chai over coffee.")), (True, False)))

print("\n=== Phase 2: sentence splitter and speech queue (nothing played) ===")
from core.speech_stream import SentenceSplitter
def _split(chunks, **kw):
    sp = SentenceSplitter(**kw)
    fed = [p for c in chunks for p in sp.feed(c)]
    return fed, sp.flush()
check("splitter: real Gemini stream", lambda: _expect(
    _split(["When you", " press the pedal, fluid", " pushes the pistons. Friction",
            " slows the disc.", " Heat goes into the disc."]),
    (["When you press the pedal, fluid pushes the pistons.", "Friction slows the disc."],
     ["Heat goes into the disc."])))
check("splitter: no cut at Dr. / e.g. / 3.5 / example.com", lambda: _expect(
    _split(["Dr. Rao measured 3.5 kg, e.g. on example.com today. ", "Done."]),
    (["Dr. Rao measured 3.5 kg, e.g. on example.com today."], ["Done."])))
check("splitter: short sentence not cut at its comma", lambda: _expect(
    _split(["It's eight forty-eight in the evening, Boss", "."]),
    ([], ["It's eight forty-eight in the evening, Boss."])))
_LONG = ("When you press the brake pedal, hydraulic pressure forces the caliper's pistons "
         "to push friction pads against both sides of a spinning metal rotor. ")
_LONG_PIECES = (["When you press the brake pedal,",
                 "hydraulic pressure forces the caliper's pistons to push friction pads "
                 "against both sides of a spinning metal rotor."], [])
check("splitter: long opening sentence cut at its early comma (streamed)", lambda: _expect(
    _split([_LONG[:71], _LONG[71:101], _LONG[101:]]), _LONG_PIECES))
check("splitter: long opening sentence cut at its early comma (one chunk)", lambda: _expect(
    _split([_LONG]), _LONG_PIECES))
check("splitter: an early cut keeps ', Boss,' with what comes before", lambda: _expect(
    _split(["It is eleven degrees with light drizzle in London, Boss, with a high of "
            "thirteen and a low of nine tonight. "], keep_with=("Boss",)),
    (["It is eleven degrees with light drizzle in London, Boss,",
      "with a high of thirteen and a low of nine tonight."], [])))
check("splitter: a line break ends a piece at once", lambda: _expect(
    _split(["Checking the weather.", "\n"]), (["Checking the weather."], [])))

import threading as _th
from core.voice_out import SpeechQueue
class _FakeSpeaker:
    """Records what would be rendered and played; rendering takes 0.05 s,
    playing 0.1 s, so the queue's overlap can be seen in the log."""
    enabled = True
    def __init__(self):
        self.is_speaking, self._lock, self.log = _th.Event(), _th.Lock(), []
    def _ensure_mixer(self): return True
    def render(self, text, base):
        self.log.append(("render", text)); time.sleep(0.05)
        p = Path(tempfile.gettempdir()) / f"jarvis_fake_{abs(hash(text))}.txt"
        p.write_text(text, encoding="utf-8"); return p
    def play_file(self, path):
        self.log.append(("play", path.read_text(encoding="utf-8"), self.is_speaking.is_set()))
        time.sleep(0.1)
    def _say_with_system_voice(self, text): return False
    def stop(self): self.log.append(("stop",)); self.is_speaking.clear()
def _queue_in_order():
    spk = _FakeSpeaker(); q = SpeechQueue(spk); q.start_turn()
    for s in ("One.", "Two.", "Three."):
        q.say(s)
    assert q.busy and spk.is_speaking.is_set()
    assert q.wait_idle(5), "never went idle"
    plays = [e[1] for e in spk.log if e[0] == "play"]
    assert plays == ["One.", "Two.", "Three."], spk.log
    assert all(e[2] for e in spk.log if e[0] == "play"), "is_speaking dropped mid-reply"
    second_render = spk.log.index(("render", "Two."))
    first_play = next(i for i, e in enumerate(spk.log) if e[0] == "play")
    assert second_render < first_play + 2, "no overlap between rendering and playing"
    assert not spk.is_speaking.is_set() and q.first_audio is not None
    return f"spoken in order, mic muted throughout, first word after {q.first_audio:.2f}s"
check("speech queue: order, overlap, mic muted, first-word time", _queue_in_order)
def _queue_stop():
    spk = _FakeSpeaker(); q = SpeechQueue(spk)
    for s in ("A.", "B.", "C.", "D."):
        q.say(s)
    time.sleep(0.12)
    q.stop()
    assert q.wait_idle(5)
    plays = [e[1] for e in spk.log if e[0] == "play"]
    assert len(plays) <= 2 and ("stop",) in spk.log, spk.log
    q.say("Fresh.")
    q.wait_idle(5)
    assert [e[1] for e in spk.log if e[0] == "play"][-1] == "Fresh.", spk.log
    return f"played {plays} before the stop, nothing after it, then speaks again"
check("speech queue: stop() drops everything queued", _queue_stop)

print("\n=== latency and accuracy fixes (1 Dec 2026 voice test) ===")
def _queue_subtitles_and_cached():
    spk = _FakeSpeaker(); q = SpeechQueue(spk); shown = []
    q.on_start = lambda text: shown.append((text, len([e for e in spk.log if e[0] == "play"])))
    cached = Path(tempfile.gettempdir()) / "jarvis_fake_cached.txt"
    cached.write_text("One moment, Boss.", encoding="utf-8")
    q.start_turn()
    q.say("One moment, Boss.", audio=cached, keep=True)
    q.say("Twelve degrees.")
    assert q.wait_idle(5)
    assert [t for t, _ in shown] == ["One moment, Boss.", "Twelve degrees."], shown
    assert all(n == i for i, (_, n) in enumerate(shown)), f"text shown late: {shown}"
    assert ("render", "One moment, Boss.") not in spk.log, "cached clip rendered again"
    assert cached.exists(), "cached clip deleted after playing"
    cached.unlink()
    return "each sentence shown as it starts playing; cached clip played as-is and kept"
check("subtitles keep pace with the voice; cached acknowledgement", _queue_subtitles_and_cached)
def _queue_no_voice():
    spk = _FakeSpeaker(); spk.enabled = False; q = SpeechQueue(spk)
    assert q.say("Hello.") is False and not q.busy
    return "no voice: say() returns False, so the caller prints the text instead"
check("speech queue without a voice", _queue_no_voice)
check("splitter: Hindi sentences end at the danda", lambda: _expect(
    _split(["नमस्ते बॉस। आज मौसम", " अच्छा है। "]),
    (["नमस्ते बॉस।", "आज मौसम अच्छा है।"], [])))
from core.voice_out import Speaker as _Speaker
_spk = _Speaker(cfg)
check("voice: English sentence -> English voice", lambda: _expect(
    _spk.voice_for("It's twelve degrees in London."), cfg.get("voice.tts_voice")))
check("voice: Hindi (Devanagari) -> Hindi voice", lambda: _expect(
    _spk.voice_for("नमस्ते बॉस, मैं हिंदी में बात कर सकता हूँ।"), cfg.get("voice.tts_voice_hindi")))
check("voice: Marathi (Devanagari) -> Marathi voice", lambda: _expect(
    _spk.voice_for("मी आता मराठीत बोलत आहे, तुम्हाला काय मदत हवी आहे?"), "mr-IN-ManoharNeural"))

print("\n=== live voice connection (scripted fake of Microsoft's socket) ===")
import asyncio as _aio
import aiohttp as _aiohttp
import core.live_voice as lv
_T = _aiohttp.WSMsgType
class _Msg:
    def __init__(self, type_, data): self.type, self.data, self.extra = type_, data, None
class _FakeSocket:
    """Microsoft's end of the voice websocket: answers each SSML request with
    turn.start, two audio chunks and turn.end, all tagged with its request id."""
    def __init__(self, stale=False):
        self.closed, self.sent, self.stale = False, [], stale
        self._q = _aio.Queue()
    def _audio(self, rid, data):
        head = f"X-RequestId:{rid}\r\nContent-Type:audio/mpeg\r\nPath:audio\r\n".encode()
        self._q.put_nowait(_Msg(_T.BINARY, len(head).to_bytes(2, "big") + head + data))
    async def send_str(self, text):
        if self.closed:
            raise ConnectionResetError("Cannot write to closing transport")
        self.sent.append(text)
        if "Path:ssml" in text:
            rid = text.split("\r\n", 1)[0].split(":", 1)[1]
            if self.stale:                  # the end of an earlier, abandoned sentence
                self._audio("0ld", b"OLD")
                self._q.put_nowait(_Msg(_T.TEXT, "X-RequestId:0ld\r\nPath:turn.end\r\n\r\n{}"))
            self._q.put_nowait(_Msg(_T.TEXT, f"X-RequestId:{rid}\r\nPath:turn.start\r\n\r\n{{}}"))
            self._audio(rid, b"MP3-1")
            self._audio(rid, b"MP3-2")
            self._q.put_nowait(_Msg(_T.TEXT, f"X-RequestId:{rid}\r\nPath:turn.end\r\n\r\n{{}}"))
    async def receive(self):
        return await self._q.get()
    def server_closes(self):
        self.closed = True
        self._q.put_nowait(_Msg(_T.CLOSE, None))
    async def close(self):
        self.server_closes()
def _live(**kw):
    sockets = []
    async def connect():
        sockets.append(_FakeSocket(**kw))
        return sockets[-1]
    return lv.LiveVoice(keep_open_seconds=300, connect=connect), sockets
def _live_two_sentences_one_socket():
    live, socks = _live()
    a = live.synthesize("It is twelve degrees.", "en-GB-RyanNeural")
    b = live.synthesize("नमस्ते बॉस।", "hi-IN-MadhurNeural")
    live.close()
    assert a == b == b"MP3-1MP3-2", (a, b)
    assert live.connects == 1 and len(socks) == 1, live.connects
    sent = socks[0].sent
    assert "Path:speech.config" in sent[0] and sum("Path:ssml" in m for m in sent) == 2, sent
    assert "hi-IN, MadhurNeural" in sent[2], "voice not switched per sentence"
    return "two sentences, two voices, one connection; speech.config sent once, first"
check("live voice: sentences share one open connection", _live_two_sentences_one_socket)
def _live_ignores_stale():
    live, _socks = _live(stale=True)
    got = live.synthesize("Hello.", "en-GB-RyanNeural")
    live.close()
    assert got == b"MP3-1MP3-2", got
    return "audio and turn.end tagged with another request id ignored"
check("live voice: leftovers from an earlier sentence ignored", _live_ignores_stale)
def _live_reconnects():
    live, socks = _live()
    live.synthesize("One.", "en-GB-RyanNeural")
    live._loop.call_soon_threadsafe(socks[0].server_closes)   # Microsoft hangs up
    time.sleep(0.1)
    assert not live.is_open, "closed socket still reported open"
    got = live.synthesize("Two.", "en-GB-RyanNeural")
    live.close()
    assert got == b"MP3-1MP3-2" and live.connects == 2, live.connects
    return "socket closed by Microsoft -> the next sentence opens a new one"
check("live voice: reopens after Microsoft closes it", _live_reconnects)
def _live_keepalive_and_idle_close():
    saved = lv.KEEPALIVE_SECONDS
    lv.KEEPALIVE_SECONDS = 0.2
    try:
        live, socks = _live()
        live.keep_open_seconds = 1.0
        live.synthesize("One.", "en-GB-RyanNeural")
        time.sleep(0.7)
        configs = sum("Path:speech.config" in m for m in socks[0].sent)
        assert configs >= 3 and live.is_open, (configs, socks[0].sent)
        time.sleep(1.0)
        assert not live.is_open, "still open after keep_open_seconds unused"
        live.close()
    finally:
        lv.KEEPALIVE_SECONDS = saved
    return f"speech.config resent while quiet ({configs} sent in 0.7 s), closed once unused"
check("live voice: kept alive while in use, closed when not", _live_keepalive_and_idle_close)
def _speaker_uses_live():
    spk = _Speaker(cfg)
    if spk.live is not None:
        spk.live.close()
    spk.live, _socks = _live()
    out = spk.render("Twelve degrees.", Path(tempfile.gettempdir()) / "jarvis_test_live")
    data = out.read_bytes()
    out.unlink(missing_ok=True)
    spk.close()
    assert data == b"MP3-1MP3-2" and spk.last_route == "live", spk.last_route
    assert not spk.needs_warm_loop, "warm-up loop still on with a live connection"
    return "rendered over the open connection; no warm-up loop needed"
check("voice: sentences go over the live connection", _speaker_uses_live)
def _speaker_live_falls_back():
    spk = _Speaker(cfg)
    if spk.live is not None:
        spk.live.close()
    spk.live = _BrokenLive()
    made = []
    async def edge_ok(text, out, voice=None):
        made.append(text)
        out.write_bytes(b"per-sentence")
    spk._edge_to_file = edge_ok
    base = Path(tempfile.gettempdir()) / "jarvis_test_live_fb"
    tries = len(spk.voice_chain("Sentence."))     # each voice tried on the connection first
    for i in range(3):
        out = spk.render(f"Sentence {i}.", base)
        assert out.read_bytes() == b"per-sentence" and spk.last_route == "edge", spk.last_route
    assert len(made) == 3 and spk.needs_warm_loop and spk.live.calls == 3 * tries, \
        (made, spk.live.calls)
    spk.render("After.", base)
    assert spk.live.calls == 3 * tries, "benched connection tried again at once"
    spk.live = _BrokenLive(lv.TooLong("too long for one request"))
    spk._live_off_until = 0.0
    spk.render("A very long announcement.", base).unlink(missing_ok=True)
    assert spk._live_failures == 0, "a too-long text counted against the connection"
    return "each failure falls back to a connection per sentence; 3 in a row bench it"
check("voice: live connection failing -> old path, then benched", _speaker_live_falls_back)
# 2 Dec voice log: Microsoft's Hindi voice sent no audio for "ज़रूर बॉस।" once;
# the voice was benched for 10 minutes and every Hindi and Marathi reply
# after it was silent ("Bad WAV file (no DATA chunk)" from the Windows voice).
from core.voice_out import NoSystemVoice
def _no_audio(*_a):
    from edge_tts.exceptions import NoAudioReceived
    raise NoAudioReceived("No audio was received. Please verify that your parameters are correct.")
def _offline_speaker():
    spk = _Speaker(cfg)
    if spk.live is not None:
        spk.live.close()
    spk.live = None
    return spk
def _no_audio_next_voice():
    spk, calls = _offline_speaker(), []
    async def flaky(text, out, voice=None):
        calls.append(voice)
        if voice == cfg.get("voice.tts_voice_hindi"):
            _no_audio()
        out.write_bytes(voice.encode())
    spk._edge_to_file = flaky
    out = spk.render("ज़रूर बॉस।", Path(tempfile.gettempdir()) / "jarvis_test_no_audio")
    backup = cfg.get("voice.tts_backup_voices")["hindi"][0]
    assert out.read_bytes() == backup.encode() and spk.last_route == "edge", out.read_bytes()
    assert calls == [cfg.get("voice.tts_voice_hindi"), backup] and spk._edge_down_until == 0.0, calls
    assert spk.voice_chain("बताइए, आज क्या करना है?")[0] == backup, "the failed voice wasn't rested"
    out.unlink(missing_ok=True)
    return f"no audio from the first voice: {backup} said it at once; the first rests, the voice stays online"
check("voice: a voice sending no audio hands the sentence to its backup", _no_audio_next_voice)
class _PickyLive:
    """A live connection on which one voice fails the way Madhur did on
    2 Dec (Microsoft closes the connection), and every other voice works."""
    def __init__(self, bad):
        self.bad, self.calls = bad, []
    def synthesize(self, text, voice, *_a):
        self.calls.append(voice)
        if voice == self.bad:
            raise ConnectionError("Microsoft closed the voice connection")
        return f"audio:{voice}".encode()
    def open(self): pass
    def close(self): pass
def _live_failover():
    spk = _offline_speaker()
    spk.live = _PickyLive(cfg.get("voice.tts_voice_hindi"))
    spk.language_source = lambda: "hindi"
    async def no_edge(*_a):
        raise AssertionError("went to a connection per sentence")
    spk._edge_to_file = no_edge
    base = Path(tempfile.gettempdir()) / "jarvis_test_failover"
    out = spk.render("माफ कीजिए बॉस, मैं समझ गया हूँ।", base)
    backup = spk.backups["hindi"][0]
    assert out.read_bytes() == f"audio:{backup}".encode() and spk.last_route == "live", out
    assert spk._live_failures == 0 and spk._live_ready(), "the open connection was blamed"
    spk.render("बताइए, आज क्या करना है?", base).unlink(missing_ok=True)
    assert spk.live.calls == [cfg.get("voice.tts_voice_hindi"), backup, backup], spk.live.calls
    return "the first voice fails on the open connection: the backup says it on the same connection; " \
           "the next sentence goes straight to the backup"
check("voice: a failing voice falls over to its backup on the open connection", _live_failover)
def _chosen_language_voice():
    spk = _offline_speaker()
    hindi_words = "नमस्ते बॉस, मैं हिंदी में बात कर सकता हूँ।"
    spk.language_source = lambda: "marathi"
    assert spk.voice_for(hindi_words) == spk.voices["marathi"], spk.voice_for(hindi_words)
    spk.language_source = lambda: "english"
    assert spk.voice_for(hindi_words) == spk.voices["hindi"]
    assert spk.voice_for("Back to English, Boss.") == spk.voice
    return "Devanagari is read in the language the user chose; the words decide only without one"
check("voice: Devanagari read in the chosen language's voice", _chosen_language_voice)
def _no_audio_keeps_trying():
    if sc.OS != "Windows":
        return "skipped (Windows voice fallback)"
    spk = _offline_speaker()
    async def silent(*_a):
        _no_audio()
    spk._edge_to_file = silent
    base = Path(tempfile.gettempdir()) / "jarvis_test_no_audio2"
    try:
        spk.render("ज़रूर बॉस।", base).unlink(missing_ok=True)
        hindi = "a Windows Hindi voice read it"
    except NoSystemVoice as e:
        assert "on screen" in str(e) and "Bad WAV" not in str(e), e
        hindi = "no Windows Hindi voice: said so plainly"
    assert spk._edge_down_until == 0.0, "benched after one sentence"
    spk.render("Second sentence.", base).unlink(missing_ok=True)
    assert spk._edge_down_until == 0.0 and spk.last_route == "system", spk.last_route
    spk.render("Third sentence.", base).unlink(missing_ok=True)
    assert spk._edge_down_until > time.time(), "never benched"
    return f"{hindi}; Microsoft tried again each sentence, benched only after 3 in a row"
check("voice: Hindi without Microsoft's voice fails plainly; bench after 3", _no_audio_keeps_trying)
def _blip_short_bench():
    if sc.OS != "Windows":
        return "skipped (Windows voice fallback)"
    spk = _offline_speaker()
    async def down(*_a):
        raise ConnectionError("Cannot connect to host speech.platform.bing.com")
    spk._edge_to_file = down
    spk.render("Network check.", Path(tempfile.gettempdir()) / "jarvis_test_blip").unlink(
        missing_ok=True)
    left = spk._edge_down_until - time.time()
    assert 100 < left <= 120, left
    return f"a connection error benches it for {left / 60:.0f} minutes, not 10"
check("voice: a network blip benches the online voice briefly", _blip_short_bench)
def _marathi_routing():
    spk = _offline_speaker()
    hi, mr = "hi-IN-MadhurNeural", "mr-IN-ManoharNeural"
    spk.voices = {**spk.voices, "hindi": hi, "marathi": mr}
    said = [("ज़रूर बॉस।", hi), ("डिज़ाइन के कामों में मैं आपकी कैसे मदद कर सकता हूँ?", hi),
            ("नक्कीच बॉस.", mr), ("आतापासून आपण मराठीत बोलूया.", mr),
            ("सांगा, मी आपल्याला कशी मदत करू?", mr), ("ठीक बॉस?", mr),   # carries on
            ("हाँ बॉस, अब से मैं हिंदी में ही बात करूँगा।", hi)]
    got = [spk.voice_for(t) for t, _v in said]
    assert got == [v for _t, v in said], list(zip([t for t, _v in said], got))
    return "the 2 Dec replies each go to their language's voice"
check("voice: Hindi and Marathi replies routed by words, ending, then context", _marathi_routing)

from core.voice_in import ECHO_SECONDS, Ears, Mic, echoes_prompt
_hint = cfg.get("voice.speech_hint") or ""
check("whisper echoing its prompt is dropped", lambda: _expect(
    echoes_prompt("Topics: mathematics, physics, chemistry.", _hint), True))
check("real speech that mentions a topic is kept", lambda: _expect(
    echoes_prompt("Explain physics to me.", _hint), False))
class _Flag:
    """Just Speaker.is_speaking, which the mic reads."""
    def __init__(self): self.is_speaking = _th.Event()
def _blk(level):
    return np.full((1024, 1), level, dtype="float32")
def _preroll_skips_jarvis():
    flag = _Flag(); mic = Mic(flag, stream_factory=lambda cb: object())
    mic.start()
    flag.is_speaking.set()
    for _ in range(5):
        mic._callback(_blk(0.9), 1024, None, None)      # JARVIS talking
    flag.is_speaking.clear()
    mic._callback(_blk(0.8), 1024, None, None)          # its echo, just after
    time.sleep(ECHO_SECONDS + 0.05)
    for _ in range(3):
        mic._callback(_blk(0.2), 1024, None, None)      # the user, a touch early
    with mic.listening(preroll=0.5) as q:
        got = [q.get_nowait() for _ in range(q.qsize())]
    levels = [round(float(b[0]), 1) for _t, b, _e in got]
    assert levels == [0.2, 0.2, 0.2] and not any(e for _t, _b, e in got), levels
    assert abs(mic.level(0.15) - 0.2) < 1e-6, mic.level(0.15)
    return "the half second before listening is kept, minus JARVIS's voice and echo"
check("mic stays open: pre-roll without JARVIS's own voice", _preroll_skips_jarvis)
def _listen_script(levels, delay, words=None, pace=0.002, max_listen=15.0, give_up=None):
    """Run Ears.listen() on scripted mic blocks (0.5 = speech, 0.0 = quiet)
    with a fake Whisper that takes `delay` seconds and reports how many
    speech blocks it was given (or `words(n)`, the text it 'heard' for n
    speech blocks). Blocks arrive every `pace` seconds (real time: 0.064)."""
    flag, hold = _Flag(), {}
    mic = Mic(flag, stream_factory=lambda cb: hold.setdefault("cb", cb))
    ears = Ears(cfg, speaker=flag, mic=mic)
    ears.silence_seconds, ears.speculate_after, ears.unfinished_silence = 1.0, 0.25, 2.5
    ears.wait_for_speech, ears.max_listen = 5.0, max_listen
    ears.speech_test = lambda: (lambda b: float(np.abs(b).max()) > 0.1)
    calls, pauses = [], []
    def whisper(audio):
        calls.append(len(audio))
        time.sleep(delay)
        n = sum(1 for i in range(0, len(audio), 1024) if np.abs(audio[i:i + 1024]).max() > 0.1)
        return words(n) if words else f"{n} speech blocks"
    ears.transcribe = whisper
    ears.on_speech, ears.on_pause = lambda: pauses.append("speech"), lambda: pauses.append("pause")
    mic.start()
    def feed():
        time.sleep(0.1)
        for level in levels:
            hold["cb"](_blk(level), 1024, None, None)
            time.sleep(pace)
    _th.Thread(target=feed, daemon=True).start()
    return ears.listen(give_up=give_up), calls, pauses, ears.last_timing
def _faint_background():
    """28 Dec: after "Okay, wait." a faint sound kept counting as speech and
    the recording ran to its 20 s limit."""
    def run(lead, after, words, cut_in=True, max_cut_in=8.0):
        flag, hold = _Flag(), {}
        mic = Mic(flag, stream_factory=lambda cb: hold.setdefault("cb", cb))
        ears = Ears(cfg, speaker=flag, mic=mic)
        ears.silence_seconds, ears.speculate_after, ears.unfinished_silence = 1.0, 0.25, 2.5
        ears.max_cut_in = max_cut_in
        ears.speech_test = lambda: (lambda b: float(np.abs(b).max()) > 0.005)   # faint counts too
        ears.transcribe = lambda audio: words
        mic.start()
        stop = _th.Event()
        def feed():
            for level in after:
                if stop.is_set():
                    return
                hold["cb"](_blk(level), 1024, None, None)
                time.sleep(0.004)
        since = time.perf_counter()
        _th.Thread(target=feed, daemon=True).start()
        lead_in = np.concatenate([_blk(lead).ravel()] * 8) if cut_in else None
        text = ears.listen(lead_in=lead_in, since=since if cut_in else None)
        stop.set()
        return text, ears.last_timing["seconds"]
    text, long = run(0.5, [0.5] * 6 + [0.01] * 300, "Okay, wait.")
    assert text == "Okay, wait." and long < 2.5, (text, long)
    text, other = run(0.5, [0.5] * 6 + [0.01] * 300, "Tell me about Mars.")
    assert text == "Tell me about Mars." and other < 5, (text, other)
    # quieter words are still words: 8 dB down, and a loud word after a faint stretch
    text, soft = run(0.5, [0.5] * 6 + [0.2] * 60 + [0.0] * 60, "Tell me about Mars.")
    assert soft > 4.5, soft
    text, back = run(0.5, [0.5] * 6 + [0.01] * 20 + [0.5] * 20 + [0.0] * 60, "Tell me about Mars.")
    assert back > 3.5, back
    return f"'Okay, wait.' over a faint voice: recorded {long:.1f}s, another request {other:.1f}s; soft words kept"
check("listen: a faint voice in the room doesn't hold a cut-in open", _faint_background)
def _backup_voice_waits():
    from core.voice_out import Speaker
    spk = Speaker.__new__(Speaker)
    loads, quiet = [], [False]
    spk.kokoro = type("K", (), {"ready": False, "failed": None, "load": lambda self: loads.append(1)})()
    spk.enabled, spk.fx = True, 0
    spk.cfg = type("C", (), {"get": lambda self, k, d=None: 0.05 if "backup_load" in k else d})()
    spk.prepare_extras(quiet=lambda: quiet[0], every=0.02)
    time.sleep(0.4)
    assert not loads, "loaded while someone was talking"
    quiet[0] = True
    time.sleep(0.3)
    assert loads == [1], loads
    return "the backup voice loads only once nobody's in a conversation"
check("voice: the backup voice waits for a quiet moment", _backup_voice_waits)
def _give_up():
    t = time.perf_counter()
    text, calls, _p, _t = _listen_script([0.0] * 400, 0.0, pace=0.01,
                                          give_up=lambda: time.perf_counter() > t + 0.3)
    took = time.perf_counter() - t
    assert text == "" and not calls and took < 1.5, (text, calls, took)
    # Once someone is talking, give_up() no longer counts: the answer is heard out.
    t2 = time.perf_counter()
    text, calls, _p, _t = _listen_script([0.0] * 5 + [0.5] * 20 + [0.0] * 45, 0.0, pace=0.02,
                                          give_up=lambda: time.perf_counter() > t2 + 0.35)
    assert text == "20 speech blocks", text
    return f"nobody talking: gave up after {took:.2f}s (not the 5 s wait); talking: heard out"
check("listen: give_up() ends a wait nobody spoke in", _give_up)
def _guess_used():
    text, calls, pauses, timing = _listen_script([0.0] * 5 + [0.5] * 20 + [0.0] * 45, 0.2)
    assert text == "20 speech blocks" and len(calls) == 1, (text, calls)
    assert pauses == ["speech", "pause"] and timing["guessed"], (pauses, timing)
    assert timing["heard"] >= timing["speech_end"], timing
    return "transcribed once, starting at the pause; warm-up hooks fired at the start and the pause"
check("listen: speculative transcription used when you've finished", _guess_used)
def _guess_dropped():
    text, calls, _p, timing = _listen_script(
        [0.0] * 5 + [0.5] * 10 + [0.0] * 6 + [0.5] * 10 + [0.0] * 45, 0.5)
    assert text == "20 speech blocks" and not timing["guessed"], (text, timing)
    assert len(calls) == 2, calls
    return "a guess made mid-sentence is thrown away; the whole utterance is transcribed"
check("listen: speculative guess dropped when you carry on talking", _guess_dropped)
# 2 Dec voice log: "Okay, but yeah..." and "...Let's say for the development
# of the Jarvis." were cut at a thinking pause, "...across the optimized" at
# the old 15-second limit.
def _waits_after_lead_in():
    said = lambda n: "Can you do one thing?" if n == 15 else f"{n} speech blocks."
    text, calls, _p, timing = _listen_script(
        [0.0] * 5 + [0.5] * 15 + [0.0] * 23 + [0.5] * 15 + [0.0] * 60, 0.0, said, pace=0.005)
    assert text == "30 speech blocks." and timing["guessed"], (text, timing)
    assert not timing["held"], timing
    return "a 1.5 s pause after 'Can you do one thing?' didn't end it; both parts heard"
check("listen: waits through a pause when the sentence isn't finished", _waits_after_lead_in)
def _finished_not_delayed():
    text, _c, _p, timing = _listen_script(
        [0.0] * 5 + [0.5] * 20 + [0.0] * 60, 0.0, lambda n: "Open Chrome.", pace=0.005)
    quiet = timing["seconds"] - (3 + 20) * 0.064     # 3 quiet blocks of pre-roll
    assert text == "Open Chrome." and not timing["held"], (text, timing)
    assert quiet < 1.0 + 6 * 0.064, f"waited {quiet:.2f}s after a finished sentence"
    return f"stopped {quiet:.2f}s after the last word, as before"
check("listen: a finished sentence still ends at the usual pause", _finished_not_delayed)
def _unfinished_gives_up():
    text, _c, _p, timing = _listen_script(
        [0.0] * 5 + [0.5] * 20 + [0.0] * 60, 0.0, lambda n: "Update the document with the...",
        pace=0.005)
    quiet = timing["seconds"] - (3 + 20) * 0.064     # 3 quiet blocks of pre-roll
    assert timing["held"] and 2.5 <= quiet < 2.5 + 3 * 0.064, (quiet, timing)
    return f"an unfinished sentence and no more speech: stopped after {quiet:.2f}s"
check("listen: stops after the longer wait if nothing more comes", _unfinished_gives_up)
def _long_request():
    limit = float(cfg.get("voice.max_listen_seconds", 60))
    text, _c, _p, timing = _listen_script(
        [0.0] * 5 + ([0.5] * 12 + [0.0] * 4) * 20 + [0.0] * 45, 0.0, max_listen=limit)
    assert text == "240 speech blocks", (text, f"{timing['seconds']:.1f}s kept")
    return f"{timing['seconds']:.1f}s request kept whole (limit {limit:.0f}s)"
check("listen: a 20-second request isn't cut off", _long_request)
def _keep_level():
    ep = Endpointer(lambda b: float(b.max()), 0.064, 1.0, 5.0, 60.0,
                    start_level=0.5, keep_level=0.35)
    for level in [0.6] * 3 + [0.4] * 20 + [0.0] * 30:
        if ep.feed(np.full(1024, level, dtype="float32")):
            break
    assert ep.last_speech >= 22, ep.last_speech
    quiet_start = Endpointer(lambda b: float(b.max()), 0.064, 1.0, 5.0, 60.0,
                             start_level=0.5, keep_level=0.35)
    for _ in range(100):
        if quiet_start.feed(np.full(1024, 0.4, dtype="float32")):
            break
    assert not quiet_start.started
    return "quieter word endings count as speech once you're talking, but can't start a recording"
check("endpointer: lower level to keep going than to start", _keep_level)
def _quick_end():
    def quiet_after(said):
        text, _c, _p, timing = _listen_script(
            [0.0] * 5 + [0.5] * 20 + [0.0] * 60, 0.0, lambda n: said, pace=0.005)
        assert text == said, text
        return timing["seconds"] - (3 + 20) * 0.064
    quick, usual = quiet_after("What's my battery at?"), quiet_after("I met an old friend today.")
    assert 0.5 < quick < 0.6 + 4 * 0.064 and 1.0 <= usual < 1.0 + 6 * 0.064, (quick, usual)
    return f"a short, clear question ends after {quick:.2f}s of quiet, a remark after {usual:.2f}s"
check("listen: a clearly finished request ends sooner", _quick_end)
from core.voice_in import clearly_finished
for said, want in (("What's my battery at?", True), ("Open Chrome.", True), ("Yes.", True),
                   ("Okay, turn the volume down.", True), ("Hey Jarvis, what's the time in London?", True),
                   ("Can you open my calendar?", True), ("Thank you.", True),
                   ("", False), ("Okay.", False), ("I met an old friend today.", False),
                   ("Can you do one thing?", False), ("What is it with the...", False),
                   # more detail often follows these
                   ("Write a document on brake calipers.", False),
                   ("Can you plan a trip to Goa?", False),
                   ("So we should set a tracker for this and it should run in the background and "
                    "warn me when the limit is close, right?", False)):
    check(f"clearly finished: {said[:40]!r} -> {want}",
          lambda s=said, w=want: _expect(clearly_finished(s), w))
from core.voice_in import sounds_unfinished
# Whisper's own output (base + speech hint) on finished and cut-off speech,
# measured on this laptop, plus requests from the voice logs.
for said, want in (("Open Crow.", False), ("What's my battery at?", False),
                   # 29 Dec, live: 2.9 s, because it didn't open with the question word
                   ("Jarvis, what's my battery at?", False), ("Okay Jarvis, what is this for?", False),
                   ("Hey Jarvis, can you add some figures for?", True), ("Okay, so what is it made of?", False),
                   ("Write a detailed implementation document on generative design "
                    "of a lightweight brake caliper.", False),
                   ("Okay, add a section on manufacturing cost to the document.", False),
                   ("Yes.", False), ("Okay.", False), ("Remove figure 2.", False),
                   ("Turn the volume down.", False), ("Add the load cases also.", False),
                   ("What is it made of?", False), ("What is this for?", False),
                   ("I think so.", False), ("Set a timer for 5.", False), ("So?", False),
                   ("Okay, do one thing. Modify the bar graph based on the new data.", False),
                   ("I wanted you to prepare a generative design documentation for "
                    "let's say the multi calipers.", False), ("", False),
                   ("Let's say I give you a dataset, chart it.", False),
                   ("I just wanted to ask one thing. Let's say I am working on the model "
                    "development of Jarvis and I want to compare three language models on "
                    "accuracy, speed and cost, then prepare a comparison document.", False),
                   ("Update the document with the...", True), ("Okay, but yeah...", True),
                   ("I want you to prepare a document on UM.", True),
                   ("Can you add some figures for?", True),
                   ("So in that document can you add some more load cases because?", True),
                   ("Okay, can you do one thing?", True), ("I have a question.", True),
                   ("I just wanted to ask one thing to you.", True), ("Okay so.", True),
                   ("Let's say for the development of the Jarvis.", True),
                   ("The static stress analysis, in that you have included the", True)):
    check(f"sounds unfinished: {said[:48]!r} -> {want}",
          lambda s=said, w=want: _expect(sounds_unfinished(s), w))

print("\n=== confirmations and sign-offs (26-11 and 30-11 voice logs) ===")
import jarvis as jv
for said, want in (("yeah?", True), ("yeah, sure.", True), ("okay", True), ("Ok.", True),
                   ("go for it", True), ("no problem, go ahead", True), ("y", True),
                   ("no", False), ("okay, no, wait", False), ("don't", False),
                   ("n", False), ("", None), ("hmm", None),
                   # 11 Dec: the reason isn't the answer ("delete that lunch, I don't want it")
                   ("Yes, delete it, I don't want it.", True), ("Yeah I don’t need it anymore.", True),
                   ("Delete it.", True), ("Haan, kar do.", True), ("Nahi.", False),
                   ("I don't want you to delete it.", False), ("I don't want to delete it.", False),
                   ("No, I don't want it.", False), ("Yes. Don't.", False), ("I don't want it.", None)):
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
                   ("Bye the way, what's the time?", None), ("what's the system status", None),
                   # 1 Dec voice log: Whisper's "by", and a farewell ending a longer message
                   ("Okay, by Jarvis.", "end"), ("So bye.", "end"),
                   ("Thanks. That's all for now.", "end"),
                   ("Nothing much, just having my dinner right now. So bye.", "after"),
                   ("Okay.", None), ("Thank you.", None), ("Stand by.", None),
                   ("Can you say bye bye in Hindi?", None)):
    check(f"sign-off: {said!r} -> {want}", lambda s=said, w=want: _expect(jv.exit_intent(s), w))
def _hindi_acks():
    class _Spk:
        def render(self, text, base):
            p = Path(str(base) + ".mp3")
            p.write_text(text, encoding="utf-8")
            return p
    j = jv.Jarvis.__new__(jv.Jarvis)
    j.cfg, j.speaker, j.speech = cfg, _Spk(), object()
    j._acks, j._acks_started = {}, set()
    j._prepare_acks("hindi")
    texts = [t for t, _p in j._acks["hindi"]]
    for _t, p in j._acks["hindi"]:
        p.unlink(missing_ok=True)
    import re as _re
    assert texts and all(("सर" in t or "बॉस" in t) and not _re.search("[A-Za-z]", t)
                         for t in texts), texts
    assert sum("सर" in t for t in texts) > sum("बॉस" in t for t in texts), texts
    return " / ".join(texts)
check("'One moment' in Hindi when replies are in Hindi", _hindi_acks)
def _keep_warm_with_live():
    class _Spk:
        needs_warm_loop, opened = False, 0
        def open_connection(self): self.opened += 1
        def warm_up(self, **_k): raise AssertionError("throwaway renders with a live connection")
    j = jv.Jarvis.__new__(jv.Jarvis)
    j.speaker, j._keeping_warm, j._voice_in_use = _Spk(), False, _th.Event()
    j._keep_voice_warm()
    assert j.speaker.opened == 1 and not j._keeping_warm, j.speaker.opened
    return "live connection: made sure it's open; no warm-up renders, no loop"
check("keep voice warm: with the live connection it only opens it", _keep_warm_with_live)
def _stale_keys_dropped():
    class _Cfg:
        def __init__(self, mode): self.mode = mode
        def get(self, key, default=None): return self.mode if key == "wake_word.mode" else default
    flushed, saved = [], jv._flush_keys
    jv._flush_keys = lambda: flushed.append(True)
    try:
        j = jv.Jarvis.__new__(jv.Jarvis)
        j.cfg = _Cfg("push")
        j._forget_earlier_keys()
        j.cfg = _Cfg("openwakeword")
        j._forget_earlier_keys()
    finally:
        jv._flush_keys = saved
    jv._flush_keys()                    # the real one returns at once with nothing typed
    assert flushed == [True], flushed
    return "push mode: keys typed before a reply no longer interrupt it; other modes untouched"
check("interrupting: an ENTER pressed before the reply doesn't cut it off", _stale_keys_dropped)
check("run_python accepts purpose", lambda: _expect(
    call("run_python", code="print(6*7)", purpose="multiply two numbers"), "42"))
check("run_python/run_shell require purpose", lambda: _expect(
    all("purpose" in reg.get(t)["input_schema"]["required"] for t in ("run_python", "run_shell")),
    True))

print("\n=== interrupt by voice: the user over JARVIS's own voice (Phase 4) ===")
from core.echo import EchoGuard
def _voice(seconds, f0, seed, level_db=-20.0):
    """Speech-like test audio: a harmonic tone with a wandering pitch, each
    0.2 s syllable its own vowel (three formants: what makes two real voices
    differ band by band at any moment), with pauses between words."""
    rng = np.random.default_rng(seed)
    n = int(seconds * 16000)
    t = np.arange(n) / 16000
    pitch = f0 * (1 + 0.1 * np.sin(2 * np.pi * 0.6 * t + seed))
    phase = 2 * np.pi * np.cumsum(pitch) / 16000
    syl = (t / 0.2).astype(int)
    F = rng.uniform([300, 900, 2400], [850, 2300, 3400], size=(syl.max() + 1, 3))
    x = np.zeros(n)
    for k in range(1, 40):
        fk = k * pitch
        w = sum(1.0 / (1 + ((fk - F[syl, j]) / (80 + 40 * j)) ** 2) for j in range(3))
        x += w / np.sqrt(k) * np.sin(k * phase)
    x = x * (np.sin(2 * np.pi * 2.5 * t + seed) > -0.2) * np.repeat(rng.random(n // 4000 + 1) > 0.2,
                                                                    4000)[:n]
    x /= np.sqrt(np.mean(x ** 2)) + 1e-12
    return (x * 10 ** (level_db / 20)).astype("float32")
_IR = np.zeros(400)
_IR[0] = 1.0
_IR[1:] = np.random.default_rng(7).normal(0, 0.05, 399) * np.exp(-np.arange(399) / 80)
def _echo_of(played, gain_db=-15.0):
    """What the laptop's mic makes of JARVIS's voice: shaped by the chassis
    and the room, quieter, and distorted by the small speakers."""
    y = np.convolve(played, _IR)[:len(played)] * 10 ** (gain_db / 20)
    return (np.tanh(4 * y) / 4).astype("float32")
def _guard_session(clips, extra=None, probs=None, seconds=None, delay=0.085):
    """EchoGuard over a scripted session, fed block by block like the mic.
    clips: [(t_play, samples, system_gain)] played through the speakers
    (heard at the mic `delay` later); extra: [(t, audio)] other sounds (the
    user); probs: [(t0, t1, p)] Silero's verdict between those times.
    Ducking lowers the speakers for real, `delay` after on_duck."""
    T0 = 100.0
    total = seconds or max(t + len(s) / 16000 for t, s, _g in clips) + 1.5
    n = int(total * 16000)
    played = np.zeros(n, dtype="float32")
    for t, s, gain in clips:
        a = int((t + delay) * 16000)
        played[a:a + len(s)] += s[:max(0, n - a)] * gain
    loud, ducked = _echo_of(played), _echo_of(played * 0.25)
    noise = np.random.default_rng(3).normal(0, 10 ** (-55 / 20), n).astype("float32")
    other = np.zeros(n, dtype="float32")
    for t, s in (extra or []):
        a = int(t * 16000)
        other[a:a + len(s)] += s[:max(0, n - a)]
    duck_from = []                              # (sample index, ducked?)
    events = []
    clock = {"t": T0}
    g = EchoGuard(speech_prob=lambda b: next((p for a, z, p in (probs or [])
                                               if a <= clock["t"] - T0 < z), 0.0))
    g.learn_noise([noise[:16000]])
    def mark(kind, ducked_now=None):
        events.append((kind, round(clock["t"] - T0, 3)))
        if ducked_now is not None:
            duck_from.append((int((clock["t"] - T0 + delay) * 16000), ducked_now))
    g.on_duck = lambda: mark("duck", True)
    g.on_unduck = lambda: mark("unduck", False)
    g.on_barge = lambda: mark("barge")
    g.arm()
    pending = sorted(clips, key=lambda c: c[0])
    for i in range(n // 1024):
        clock["t"] = T0 + (i + 1) * 1024 / 16000
        while pending and pending[0][0] + T0 <= clock["t"]:
            t, s, gain = pending.pop(0)
            g.clip_started(s, T0 + t, gain)
        a, b = i * 1024, (i + 1) * 1024
        echo_part = loud[a:b].copy()
        for at, is_ducked in duck_from:
            if at < b and is_ducked:
                k = max(0, at - a)
                echo_part[k:] = ducked[a + k:b]
            elif at < b:
                k = max(0, at - a)
                echo_part[k:] = loud[a + k:b]
        g.feed(clock["t"], echo_part + noise[a:b] + other[a:b])
        if events and events[-1][0] == "barge":
            break
    return events, g
_JARVIS = [(1.0, _voice(10, 110, 1), 1.0), (11.5, _voice(8, 105, 2), 1.0)]
def _guard_alone():
    events, g = _guard_session(_JARVIS)
    assert not events, events
    assert g.calibrated, g._seen
    return (f"18 s of JARVIS talking, cold start: no duck, no barge-in "
            f"(learned its echo from {g._seen} frames, delay {g.delay / 16:.0f} ms)")
check("echo guard: JARVIS's own voice never counts as the user", _guard_alone)
_USER_PROBS = [(15.0, 17.5, 0.9)]      # Silero on the masked signal: the user is speech
def _guard_user():
    events, _g = _guard_session(_JARVIS, extra=[(15.0, _voice(2.5, 210, 9, -30))],
                                probs=_USER_PROBS)
    kinds = [k for k, _t in events]
    assert kinds[:1] == ["duck"] and kinds[-1:] == ["barge"], events
    took = events[-1][1] - 15.0
    assert 0 < took < 0.6, events
    return f"user at their real level over JARVIS: ducked, then barged in {took * 1000:.0f} ms in"
check("echo guard: the user talking over JARVIS is heard", _guard_user)
def _guard_feelings():
    """Phase 11: a sad JARVIS is 10% quieter, an angry one 5% louder; the guard is told
    the clip as it plays, so neither may count as the user, nor hide them."""
    said = []
    for loud in (0.9, 1.05):
        clips = [(t, x * loud, g) for t, x, g in _JARVIS]
        events, _g = _guard_session(clips)
        assert not events, (loud, events)
        events, _g = _guard_session(clips, extra=[(15.0, _voice(2.5, 210, 9, -30))], probs=_USER_PROBS)
        assert events[-1][0] == "barge" and events[-1][1] - 15.0 < 0.6, (loud, events)
        said.append(f"{loud:.2f}: barged in {1000 * (events[-1][1] - 15.0):.0f} ms in")
    return "; ".join(said)
check("echo guard: the same at JARVIS's quietest and loudest voice", _guard_feelings)
def _guard_fooled_silero():
    events, _g = _guard_session(_JARVIS, probs=[(0.0, 30.0, 0.95)])
    assert not events, events
    return "Silero calling everything speech: JARVIS's own voice still never over its bound"
check("echo guard: JARVIS's voice doesn't count even if Silero says speech", _guard_fooled_silero)
def _guard_click():
    burst = np.random.default_rng(5).normal(0, 0.1, 240).astype("float32")     # 15 ms
    events, _g = _guard_session(_JARVIS, extra=[(15.0, burst), (16.0, burst)])
    assert "barge" not in [k for k, _t in events], events
    return f"two clicks over JARVIS: {events or 'nothing'}, no barge-in"
check("echo guard: a click is not an interruption", _guard_click)
def _knock(seed, level=0.4):
    """A knock on the table or the laptop: a click and two ringing modes."""
    rng = np.random.default_rng(seed)
    t = np.arange(int(0.08 * 16000)) / 16000
    x = rng.normal(0, 1, len(t)) * np.exp(-t / 0.002)
    for f, tau in ((rng.uniform(150, 260), 0.012), (rng.uniform(700, 1400), 0.006)):
        x += 2 * np.sin(2 * np.pi * f * t) * np.exp(-t / tau)
    return (x / np.abs(x).max() * level).astype("float32")
def _typing(seconds, seed):
    """Key clicks, 8 a second, loud at the mic (the keyboard is under it)."""
    rng = np.random.default_rng(seed)
    out = np.zeros(int(seconds * 16000), dtype="float32")
    for k in range(int(seconds * 8)):
        a = int((k / 8 + rng.uniform(0, 0.04)) * 16000)
        click = rng.normal(0, 0.25, 80) * np.exp(-np.arange(80) / 15)
        out[a:a + 80] += click[:max(0, len(out) - a)].astype("float32")
    return out
def _guard_noises():
    extra = [(14.0, _typing(2.0, 3))] + [(16.5 + 0.35 * k, _knock(k)) for k in range(6)]
    events, _g = _guard_session(_JARVIS, extra=extra)
    assert not events, events
    return "2 s of typing and six knocks over JARVIS (Silero rejecting them): not even a duck"
check("echo guard: typing and knocks over JARVIS do nothing", _guard_noises)
def _cough(seed, seconds=0.35, level_db=-20.0):
    """A cough: an explosive burst of breath noise, no steady pitch."""
    rng = np.random.default_rng(seed)
    n = int(seconds * 16000)
    t = np.arange(n) / 16000
    x = np.convolve(rng.normal(0, 1, n), np.ones(3) / 3, "same")
    x *= np.minimum(t / 0.008, 1) * np.exp(-t / 0.12)
    x /= np.sqrt(np.mean(x ** 2)) + 1e-12
    return (x * 10 ** (level_db / 20)).astype("float32")
def _guard_cough():
    # The measured failure: a loud cough lets JARVIS's voice under it through
    # the mask, and Silero calls that speech. Voicing still says no.
    events, _g = _guard_session(_JARVIS, extra=[(15.0, _cough(1)), (16.2, _cough(2))],
                                probs=[(15.0, 15.4, 0.9), (16.2, 16.6, 0.9)])
    assert "barge" not in [k for k, _t in events], events
    return f"two coughs over JARVIS, Silero fooled: {events or 'nothing'}, no barge-in"
check("echo guard: a cough doesn't stop JARVIS even when Silero is fooled", _guard_cough)
def _guard_word_check():
    """A quick voiced word Silero doesn't confirm: a word check, no duck;
    a stop word barges in with it, anything else changes nothing."""
    word = _voice(0.45, 190, 11, -28)
    outcomes = []
    for text, accepted in (("Stop.", True), ("Ugh.", False)):
        asked = []
        g = EchoGuard(speech_prob=lambda b: 0.0)
        g.on_check = lambda audio: asked.append(len(audio))
        events, g = _guard_session_with(g, _JARVIS, extra=[(15.0, word)], stop_at=16.5)
        assert asked and asked[0] > 0.3 * 16000, (asked, events)
        assert "duck" not in [k for k, _t in events] and g.stage == "checking", (events, g.stage)
        g.word_checked(text, accepted)
        outcomes.append((g.stage, g.heard, g.barged.is_set()))
    assert outcomes == [("barged", "Stop.", True), ("idle", None, False)], outcomes
    return "short voiced word: Whisper asked (no duck); 'Stop.' barges in, 'Ugh.' is dropped"
def _guard_session_with(g, clips, extra=None, stop_at=None, delay=0.085):
    """_guard_session for a guard set up by the caller (callbacks kept)."""
    T0 = 100.0
    total = stop_at or max(t + len(s) / 16000 for t, s, _g in clips) + 1.5
    n = int(total * 16000)
    played = np.zeros(n, dtype="float32")
    for t, s, gain in clips:
        a = int((t + delay) * 16000)
        played[a:a + len(s)] += s[:max(0, n - a)] * gain
    loud = _echo_of(played)
    noise = np.random.default_rng(3).normal(0, 10 ** (-55 / 20), n).astype("float32")
    other = np.zeros(n, dtype="float32")
    for t, s in (extra or []):
        a = int(t * 16000)
        other[a:a + len(s)] += s[:max(0, n - a)]
    events = []
    g.learn_noise([noise[:16000]])
    g.on_duck = lambda: events.append(("duck", 0))
    g.on_barge = lambda: events.append(("barge", 0))
    g.arm()
    pending = sorted(clips, key=lambda c: c[0])
    for i in range(n // 1024):
        t = T0 + (i + 1) * 1024 / 16000
        while pending and pending[0][0] + T0 <= t:
            tp, s, gain = pending.pop(0)
            g.clip_started(s, T0 + tp, gain)
        a, b = i * 1024, (i + 1) * 1024
        g.feed(t, loud[a:b] + noise[a:b] + other[a:b])
    return events, g
check("echo guard: a quick word gets a Whisper check, not a duck", _guard_word_check)
def _guard_masked_capture():
    _events, g = _guard_session_with(EchoGuard(), _JARVIS, stop_at=15.0)   # mid-sentence
    audio, _since = g.capture()
    raw = g._hist[-len(audio):]
    db = 10 * np.log10(np.mean(audio[:-600] ** 2) / np.mean(raw[:-600] ** 2))
    assert db < -10, db
    return f"what's captured has JARVIS's echo masked out: {db:.0f} dB against the mic"
check("echo guard: the captured audio leaves JARVIS's voice out", _guard_masked_capture)
def _guard_volume():
    louder = [_JARVIS[0], (11.5, _JARVIS[1][1], 10 ** (8 / 20))]   # volume up 8 dB
    events, _g = _guard_session(louder)
    assert not events, events
    return "volume turned up 8 dB between sentences (reported): still no false alarm"
check("echo guard: follows the Windows volume", _guard_volume)
def _guard_quiet():
    burst = np.random.default_rng(6).normal(0, 0.05, 1600).astype("float32")  # 0.1 s
    voice = _voice(1.5, 200, 4, -30)
    events, _g = _guard_session([], extra=[(2.0, burst), (4.0, voice)], seconds=7.0,
                                probs=[(4.0, 5.6, 0.9)])
    assert [k for k, _t in events] == ["barge"] and 4.0 < events[0][1] < 4.4, events
    return f"nothing playing: a noise Silero rejects is ignored, speech barges in at {events[0][1]:.2f}s"
check("echo guard: while JARVIS thinks, only speech counts", _guard_quiet)
def _guard_capture():
    voice = _voice(2.5, 210, 9, -30)
    began = 15.0 + int(np.argmax(np.abs(voice) > 1e-4)) / 16000      # its first sound
    events, g = _guard_session(_JARVIS, extra=[(15.0, voice)], probs=_USER_PROBS)
    audio, since = g.capture()
    lead = len(audio) / 16000 - (events[-1][1] - began)
    # its first 50 ms syllable is lost under JARVIS's voice (nothing to
    # detect), so the pre-roll is what keeps it: the capture must include it
    assert -0.005 < lead < 0.7 and since > 0, (lead, since)
    return (f"captured from {max(lead, 0):.2f}s before the user's first sound (a syllable too "
            f"quiet to detect under JARVIS's voice), up to the latest block")
check("echo guard: the interruption is captured from its start", _guard_capture)
def _guard_pause_resume():
    g = EchoGuard()
    g.feed(10.0, np.zeros(1024, dtype="float32"))
    clip = np.arange(1, 16001, dtype="float32")
    g.clip_started(clip, 10.0)
    start = g.index_at(10.0) + g.delay
    g.paused(10.5)
    after_pause = g.reference(start + 8000 + 400, 1600)
    g.resumed(11.0)
    back = g.index_at(11.0) + g.delay
    rest = g.reference(back, 4)
    assert not after_pause.any() and 7990 <= rest[0] <= 8010, (after_pause.max(), rest)
    return "paused: JARVIS's echo stops in the reference; resumed: the rest of the sentence comes back"
check("echo guard: pause and resume move the reference with them", _guard_pause_resume)
def _guard_saved():
    path = Path(tempfile.gettempdir()) / "jarvis_test_echo.json"
    path.unlink(missing_ok=True)
    _events, g = _guard_session(_JARVIS[:1])
    g.state_file = path
    g.save()
    again = EchoGuard(state_file=path)
    path.unlink(missing_ok=True)
    assert abs(again.delay - g.delay) <= 2, (again.delay, g.delay)
    assert (again.kappa >= 10 ** -0.6 - 1e-9).all(), again.kappa      # never a quieter start than unknown
    return "the delay carries over; the echo's level starts on the loud side every session"
check("echo guard: what it learned carries over to the next session", _guard_saved)
# The user's own data/echo.json on 28 Dec: saved 18 Dec, when JARVIS could
# barely be heard at the mic (headphones or a low volume). On the speakers
# JARVIS then cut off its own greeting, twice, before it could learn better.
_QUIET_ECHO = [-49.0, -52.91, -50.96, -57.25, -58.53, -55.96, -53.76, -60.29, -62.66, -72.01,
               -71.8, -69.19]
def _guard_quiet_file():
    path = Path(tempfile.gettempdir()) / "jarvis_test_quiet_echo.json"
    path.write_text(json.dumps({"kappa_db": _QUIET_ECHO, "delay_ms": 81.3}))
    g = EchoGuard(speech_prob=lambda b: 0.95, state_file=path)
    path.unlink(missing_ok=True)
    events, g = _guard_session_with(g, _JARVIS)
    assert not events, events
    assert g.calibrated
    return "last session on headphones, this one on speakers: JARVIS doesn't interrupt itself"
check("echo guard: a quiet echo saved last time isn't believed", _guard_quiet_file)
def _guard_relearns():
    g = EchoGuard(speech_prob=lambda b: 0.95)
    g.kappa, g._seen = 10 ** (np.array(_QUIET_ECHO) / 10), 500       # headphones, then unplugged
    events, g = _guard_session_with(g, _JARVIS[:1])
    assert ("barge", 0) in events
    g.relearn()
    h = EchoGuard(speech_prob=lambda b: 0.95)
    h.kappa, h._seen = g.kappa, g._seen
    events, h = _guard_session_with(h, _JARVIS)
    assert not events and h.calibrated, events
    return "headphones unplugged mid-session: one false alarm, then it learns the speakers"
check("echo guard: a false alarm makes it learn its echo again", _guard_relearns)
from core.voice_in import own_words, strip_own_words, is_stop_request, is_filler
_said = "The bracket was topology optimised, which saved about thirty percent of its mass."
for heard, want in (("which saved about thirty percent of its mass.", True),
                    ("Saved about thirty percent of its.", True),
                    ("No, I meant the caliper bracket.", False), ("Stop.", False),
                    ("What about the load cases?", False)):
    check(f"own words heard back: {heard!r} -> {want}",
          lambda h=heard, w=want: _expect(own_words(h, _said), w))
check("JARVIS's words under the start of an interruption are dropped", lambda: _expect(
    strip_own_words("its mass. No, I meant the caliper.", _said), "No, I meant the caliper."))
check("an interruption with none of JARVIS's words is kept whole", lambda: _expect(
    strip_own_words("No, I meant the caliper.", _said), "No, I meant the caliper."))
for said, want in (("Stop.", True), ("Okay, okay.", True), ("Wait, Jarvis.", True),
                   ("That's enough, thanks.", True), ("Shut up.", True), ("Hold on.", True),
                   ("Let's stop.", True), ("Can you stop?", True), ("Just stop.", True),
                   ("Please stop it.", True),
                   ("Wait, what about the load cases?", False), ("Stop the timer.", False),
                   ("Let's stop the timer.", False), ("Okay, now add a chart.", False)):
    check(f"stop request: {said!r} -> {want}",
          lambda s=said, w=want: _expect(is_stop_request(s), w))
from core.voice_in import is_stop_word
# What Whisper base wrote for the user's commands, and for their coughs,
# knocks and taps, on the 4 Dec recording (the word check's input).
for said, want in (("Stop.", True), ("Strobe.", True), ("Stroke", True), ("Wait.", True),
                   ("Hold up.", True), ("Hold on, we'll take it.", True), ("No, no.", True),
                   ("Jarvis, stop.", True), ("No, that's enough.", True),
                   ("Thank you.", False), ("Okay.", False), ("Ugh.", False), ("Ha ha!", False),
                   ("You know...", False), ("I don't know.", False), ("Penalty.", False),
                   ("Let's go, sir!", False), ("", False)):
    check(f"word check accepts {said!r} -> {want}",
          lambda s=said, w=want: _expect(is_stop_word(s), w))
def _cut_in_unconfirmed():
    from core.voice_in import Endpointer
    def run(levels):
        ep = Endpointer(lambda b: float(np.abs(b).max()), 0.064, 1.0, 5.0, 60.0,
                        start_level=0.5, keep_level=0.35)
        ep.prime(np.full(4096, 0.9, dtype="float32"), 1024, confirm_seconds=0.7)
        for k, level in enumerate(levels):
            if ep.feed(np.full(1024, level, dtype="float32")):
                return k + 1, ep.confirmed
        return None, ep.confirmed
    noise = run([0.4] * 40)          # Silero's keep level, not its start level: typing
    speech = run([0.9] * 10 + [0.0] * 30)
    assert noise == (11, False) and speech[1] is True and speech[0] > 20, (noise, speech)
    return ("primed by a cut-in: nothing more said -> stops after 0.7 s, unconfirmed; the user "
            "carrying on -> confirmed, listened to the end")
check("listening after a cut-in stops quickly if nobody carries on", _cut_in_unconfirmed)
def _push_keys():
    if sys.platform != "win32":
        return "skipped (not Windows)"
    class _Keys:
        def __init__(self, keys): self.keys = list(keys)
        def kbhit(self): return bool(self.keys)
        def getwch(self): return self.keys.pop(0)
    saved = jv.msvcrt
    try:
        out = []
        for keys in ("hello", "\xe0H", "\r", "abc ", "\x1b"):
            jv.msvcrt = _Keys(keys)
            out.append(jv._key_pressed())
    finally:
        jv.msvcrt = saved
    assert out == [False, False, True, True, True], out
    return "typing letters or an arrow key: no; ENTER, Space or Esc: interrupts"
check("push mode: only ENTER, Space or Esc interrupt, not typing", _push_keys)
check("fillers aren't requests", lambda: _expect((is_filler("Um."), is_filler("Hmm, okay.")),
                                                 (True, False)))
def _listen_from_interruption():
    flag, hold = _Flag(), {}
    mic = Mic(flag, stream_factory=lambda cb: hold.setdefault("cb", cb))
    ears = Ears(cfg, speaker=flag, mic=mic)
    ears.silence_seconds, ears.speculate_after, ears.unfinished_silence = 1.0, 0.25, 2.5
    ears.speech_test = lambda: (lambda b: float(np.abs(b).max()) > 0.1)
    ears.transcribe = lambda audio: f"{sum(1 for i in range(0, len(audio), 1024) if np.abs(audio[i:i + 1024]).max() > 0.1)} speech blocks"
    mic.start()
    flag.is_speaking.set()                     # JARVIS still talking (on hold any moment)
    for _ in range(3):
        hold["cb"](_blk(0.5), 1024, None, None)
    since = mic._history[-1][0]
    lead_in = np.concatenate([np.full(1024, 0.5, dtype="float32")] * 4)   # what EchoGuard caught
    hold["cb"](_blk(0.5), 1024, None, None)    # after `since`, still tagged as JARVIS's echo
    flag.is_speaking.clear()
    def feed():
        time.sleep(0.05)
        for level in [0.5] * 5 + [0.0] * 30:
            hold["cb"](_blk(level), 1024, None, None)
            time.sleep(0.003)
    _th.Thread(target=feed, daemon=True).start()
    text = ears.listen(lead_in=lead_in, since=since)
    assert text == "10 speech blocks", text
    return "the caught start, the echo-tagged block after it and the rest: nothing lost or doubled"
check("listening starts from an interruption, without a gap", _listen_from_interruption)
class _PausableSpeaker(_FakeSpeaker):
    def __init__(self):
        super().__init__()
        self.held = _th.Event()
    def pause(self): self.log.append(("pause",)); self.held.set()
    def resume(self): self.log.append(("resume",)); self.held.clear()
def _queue_pause_resume():
    spk = _PausableSpeaker(); q = SpeechQueue(spk)
    q.say("One."); q.say("Two."); q.say("Three.")
    time.sleep(0.02)
    q.pause()
    time.sleep(0.35)
    played_while_held = [e[1] for e in spk.log if e[0] == "play"]
    q.resume()
    assert q.wait_idle(5)
    plays = [e[1] for e in spk.log if e[0] == "play"]
    assert len(played_while_held) <= 1 and plays == ["One.", "Two.", "Three."], spk.log
    return f"held after {played_while_held}, then carried on in order"
check("speech queue: a reply on hold carries on when resumed", _queue_pause_resume)
def _after_interruption():
    class _Brain:
        def __init__(self, tools=(), retract="Write a document on brake calipers."):
            self.timing, self._retract, self.retracted = {"tools": list(tools)}, retract, 0
        def retract_last_turn(self):
            self.retracted += 1
            return self._retract
    def run(heard, answered=False, tools=()):
        j = jv.Jarvis.__new__(jv.Jarvis)
        j.guard = j.voice = j._pending_voice = None
        j.cut_in_log = Path(tempfile.gettempdir()) / "jarvis_test_cutins.log"
        j.brain, j._answer_at = _Brain(tools), (1.0 if answered else None)
        handled = []
        j.handle = lambda text: handled.append(text) or "continue"
        out = j._after_interruption("Write a document on brake calipers.", heard)
        return out, handled, j.brain.retracted
    out, handled, _r = run("Stop.")
    assert out == "continue" and handled == [], handled
    _o, handled, _r = run("Include the load cases.")
    assert handled == ["Write a document on brake calipers. Include the load cases."], handled
    _o, handled, _r = run("Include the load cases.", answered=True)
    assert handled == ["Include the load cases."], handled
    _o, handled, retracted = run("Include the load cases.", tools=[("create_document", 1.2)])
    assert handled == ["Include the load cases."] and retracted == 0, (handled, retracted)
    return ("'stop' just stops; carrying on before anything happened joins the request; "
            "after an answer or a tool it's a new request")
check("after an interruption: stop, carry on, or a new request", _after_interruption)
class _TurnSpeaker:
    """Plays each sentence as 1.2 s of test voice (no sound): tells the echo
    guard, and honours duck / pause / resume / stop like the real Speaker."""
    enabled = True
    def __init__(self):
        self.is_speaking, self._lock, self.log = _th.Event(), _th.Lock(), []
        self.echo, self._held, self._stop = None, _th.Event(), _th.Event()
    def _ensure_mixer(self): return True
    def render(self, text, base):
        p = Path(str(base) + ".txt")
        p.write_text(text, encoding="utf-8")
        return p
    def play_file(self, path):
        text = path.read_text(encoding="utf-8")
        self._stop.clear()
        self.log.append(("play", text))
        if self.echo is not None:
            self.echo.clip_started(_voice(1.2, 110, len(text), -20), time.perf_counter())
        left = 1.2
        while (left > 0 or self._held.is_set()) and not self._stop.is_set():
            time.sleep(0.01)
            if not self._held.is_set():
                left -= 0.01
    def _say_with_system_voice(self, text): return False
    def duck(self, gain): self.log.append(("duck", gain))
    def pause(self): self.log.append(("pause",)); self._held.set()
    def resume(self): self.log.append(("resume",)); self._held.clear()
    def stop(self): self.log.append(("stop",)); self._stop.set(); self._held.clear(); self.is_speaking.clear()
class _TalkyBrain:
    language = "english"
    def __init__(self, sentences, think_delay=0.0, tool=None):
        self.sentences, self._cancel, self.timing = sentences, _th.Event(), {"tools": []}
        self.think_delay, self.tool = think_delay, tool
    def will_ask(self, name): return cfg.needs_confirmation(name)
    @property
    def cancelled(self): return self._cancel.is_set()
    def cancel(self): self._cancel.set()
    def forget_last_turn(self): self.forgot = True
    def think(self, text, on_text=None, on_tool=None, on_tool_done=None):
        self._cancel.clear()
        end = time.perf_counter() + self.think_delay          # the model's first words
        while time.perf_counter() < end and not self._cancel.is_set():
            time.sleep(0.01)
        if self.tool:                                         # (name, seconds)
            if on_tool:
                on_tool(self.tool[0], {})
            time.sleep(self.tool[1])
            self.timing["tools"].append(self.tool)
            if on_tool_done:
                on_tool_done(*self.tool)
        for s in self.sentences:
            if self._cancel.is_set():
                return ""
            on_text(s + " ")
            time.sleep(0.1)
        on_text("\n")
        return " ".join(self.sentences)
def _voice_turn(user_at=None, heard="Include the load cases.", force_barge_at=None,
                think_delay=0.0, word_heard=None, tool=None, hud=None,
                slow=0, acks=None, says=None, request="Explain the brake caliper.",
                still=None, kinds=None, reacted=False, during=None):
    """A real turn loop (Jarvis._think_and_speak) with the real EchoGuard and
    SpeechQueue; fake speaker, mic (room noise plus the user from user_at),
    model and Whisper. Runs in real time, a few seconds."""
    spk, flag_hold = _TurnSpeaker(), {}
    mic = Mic(spk, stream_factory=lambda cb: flag_hold.setdefault("cb", cb))
    ears = Ears(cfg, speaker=spk, mic=mic)
    ears.guard.state_file = None
    ears.silence_seconds, ears.speculate_after, ears.unfinished_silence = 0.6, 0.0, 0.6
    ears.speech_test = lambda: (lambda b: float(np.sqrt(np.mean(np.square(b)))) > 0.01)
    calls = []
    ears.transcribe = lambda audio: calls.append(len(audio)) or heard
    mic.start()
    started, stop_feed = time.perf_counter(), _th.Event()
    user = _voice(2.0, 210, 9, -28)
    rng = np.random.default_rng(2)
    def feed():
        i = 0
        while not stop_feed.is_set():
            i += 1
            target = started + i * 1024 / 16000
            time.sleep(max(0.0, target - time.perf_counter()))
            block = rng.normal(0, 10 ** (-55 / 20), 1024).astype("float32")
            if user_at is not None:
                k = int((target - started - user_at) * 16000) - 1024
                if -1024 < k < len(user):
                    seg = user[max(0, k):k + 1024]
                    block[1024 - len(seg) if k < 0 else 0:][:len(seg)] += seg
            flag_hold["cb"](block[:, None], 1024, None, None)
    _th.Thread(target=feed, daemon=True).start()
    ears._start_guard()
    ears.guard.speech_prob = None
    ears.guard.learn_noise([rng.normal(0, 10 ** (-55 / 20), 16000)])
    j = jv.Jarvis.__new__(jv.Jarvis)
    j.cfg, j.speaker, j.ears, j.guard = cfg, spk, ears, ears.guard
    j.speech = SpeechQueue(spk)
    j.speech.on_start = j._show_spoken
    j.brain = _TalkyBrain(says or ["The caliper is a clamp.", "It presses the pads onto the disc.",
                           "The bracket holds it.", "Aluminium keeps it light.",
                           "That is the outline."], think_delay, tool)
    if hud is not None:
        j.hud = hud(spk)
    j._acks, j._acks_started = acks or {}, set()
    j._first_line, j._acked, j._answer_at, j._turn_heard = True, False, None, {}
    j.slow_reply_seconds, j._pending_voice = slow, None
    j.still_waiting_seconds, j._ack_kinds, j._reacted = still, kinds or {}, reacted
    j.cut_in_log = Path(tempfile.mkdtemp()) / "cutins.log"
    j._voice_in_use, j._keeping_warm, j._confirming = _th.Event(), False, _th.Event()
    j._interruption = j._lead_in = None
    j.guard.on_duck = lambda: spk.duck(0.25)
    j.guard.on_unduck = lambda: spk.duck(1.0)
    j.guard.on_barge = j._on_barge
    if force_barge_at is not None:
        def barge():                    # a false alarm, forced; or a word check's verdict
            if word_heard:
                j.guard.heard = word_heard
            j.guard._barge()
        _th.Timer(force_barge_at, barge).start()
    if during is not None:
        _th.Timer(during[0], during[1], args=(j,)).start()
    try:
        j._think_and_speak(request)
    finally:
        stop_feed.set()
        ears._closing.set()
    plays = [e[1] for e in spk.log if e[0] == "play"]
    return j, spk, plays, calls
def _turn_cut_in():
    j, spk, plays, calls = _voice_turn(user_at=1.6)
    kinds = [e[0] for e in spk.log]
    assert j._interruption == "Include the load cases." and j.brain.cancelled, j._interruption
    assert "duck" in kinds and "pause" in kinds and kinds[-1] == "stop", spk.log
    assert len(plays) < 5 and calls and not j.guard.armed, (plays, calls)
    return (f"talked over sentence {len(plays)}: ducked, held, heard "
            f"{j._interruption!r}, reply cancelled, guard disarmed")
check("voice turn: talking over JARVIS stops the reply and hears you", _turn_cut_in)
def _turn_false_alarm():
    j, spk, plays, calls = _voice_turn(heard="", force_barge_at=1.5)
    kinds = [e[0] for e in spk.log]
    assert j._interruption is None and not j.brain.cancelled, j._interruption
    assert "pause" in kinds and "resume" in kinds and len(plays) == 5, spk.log
    return "a barge-in that heard nothing: paused, listened, then the whole reply carried on"
check("voice turn: a false alarm costs a pause, not the reply", _turn_false_alarm)
def _turn_thanks_while_thinking():
    j, spk, plays, _c = _voice_turn(heard="Thank you.", force_barge_at=0.3, think_delay=1.0)
    assert j._interruption is None and not j.brain.cancelled and len(plays) == 5, (j._interruption, plays)
    j, spk, plays, _c = _voice_turn(heard="Stop.", force_barge_at=0.3, think_delay=1.0)
    assert j._interruption == "Stop." and j.brain.cancelled and not plays, (j._interruption, plays)
    return ("'Thank you.' (or a cough Whisper reads as one) before the answer starts: the answer "
            "still comes; 'Stop.' still stops it")
check("voice turn: an aside while JARVIS thinks doesn't lose the answer", _turn_thanks_while_thinking)
def _turn_stray_word():
    j, spk, plays, _c = _voice_turn(heard="boy.", force_barge_at=1.5)
    assert j._interruption is None and not j.brain.cancelled and len(plays) == 5, (j._interruption, plays)
    return ("a noise Whisper made a word of ('boy.', 4 Dec log), nothing said after the pause: "
            "the reply carries on")
check("voice turn: a stray word from a noise isn't a request", _turn_stray_word)
def _turn_word_check_stop():
    j, spk, plays, calls = _voice_turn(heard="never used", force_barge_at=1.5, word_heard="Stop.")
    assert j._interruption == "Stop." and j.brain.cancelled and not calls, (j._interruption, calls)
    return "the word check heard 'Stop.': the reply stops at once, no second transcription"
check("voice turn: a stop word from the word check stops the reply", _turn_word_check_stop)

def _turn_slow_reply():
    acks = {"english": [("One moment, Sir.", None)]}
    j, spk, plays, _c = _voice_turn(think_delay=1.6, slow=0.8, acks=acks)
    assert plays[0] == "One moment, Sir." and plays.count("One moment, Sir.") == 1 and len(plays) == 6, plays
    j, spk, plays, _c = _voice_turn(think_delay=0.1, slow=0.8, acks=acks)
    assert "One moment, Sir." not in plays and len(plays) == 5, plays
    j, spk, plays, _c = _voice_turn(think_delay=1.2, slow=0.6, acks=acks, request="Delete that file.")
    assert "One moment, Sir." not in plays, plays
    j, spk, plays, _c = _voice_turn(think_delay=1.2, slow=0.6, acks=acks,
                                    says=["One moment, Sir.", "It is a clamp."])
    assert plays == ["One moment, Sir.", "It is a clamp."], plays
    j, spk, plays, _c = _voice_turn(think_delay=1.2, slow=0.6, acks={"english": [("Hmm, let me think.", None)]},
                                    says=["Right, it is a clamp."])
    assert plays == ["Hmm, let me think.", "It is a clamp."], plays
    return "one line when slow, none when fast or before a question, never the same words twice"
check("voice turn: a slow reply gets one 'One moment'", _turn_slow_reply)
_REACTIONS = {"Hm, let me think.": "think", "Yeah, I hear you.": "feel", "Oh, nice!": "glad",
              "Still thinking, Sir.": "still", "Still with you, Sir.": "still"}
def _reaction_turn(**kw):
    acks = {"english": [(line, None) for line in _REACTIONS]}
    j, spk, plays, _c = _voice_turn(acks=acks, kinds=_REACTIONS, says=["It is a clamp."], **kw)
    return plays, [e for e in spk.log if e[0] == "play"]
def _turn_feelings_at_once():
    tired = "I had such a long day, I'm exhausted."
    plays, _ = _reaction_turn(request=tired, slow=1.5, think_delay=0.6)
    assert plays == ["Yeah, I hear you.", "It is a clamp."], plays
    plays, _ = _reaction_turn(request="I got the promotion!", slow=1.5, think_delay=0.6)
    assert plays == ["Oh, nice!", "It is a clamp."], plays
    plays, _ = _reaction_turn(request="Why do we dream?", slow=1.5, think_delay=0.6)
    assert plays == ["It is a clamp."], plays
    plays, _ = _reaction_turn(request="I got the promotion!", slow=1.5, think_delay=0.6, reacted="feel")
    assert plays == ["Oh, nice!", "It is a clamp."], ("another kind", plays)
    plays, _ = _reaction_turn(request=tired, slow=1.5, think_delay=0.6, reacted="feel")
    assert plays == ["It is a clamp."], ("two turns running", plays)
    plays, _ = _reaction_turn(request=tired, slow=0, think_delay=0.6)
    assert plays == ["It is a clamp."], ("switched off", plays)
    return "feelings and good news at once, questions only when slow, never the same kind twice running"
check("voice turn: a feeling gets its reaction at once", _turn_feelings_at_once)
def _turn_still_waiting():
    plays, _ = _reaction_turn(slow=0.3, still=0.6, think_delay=2.6)
    assert plays == ["Hm, let me think.", "Still thinking, Sir.", "It is a clamp."], plays
    plays, _ = _reaction_turn(slow=0.3, still=1.5, think_delay=1.0)
    assert plays == ["Hm, let me think.", "It is a clamp."], plays
    plays, _ = _reaction_turn(slow=0.3, still=0, think_delay=1.6)
    assert plays == ["Hm, let me think.", "It is a clamp."], ("switched off", plays)
    plays, _ = _reaction_turn(slow=0.3, still=0.4, think_delay=1.6, request="Delete that file.")
    assert plays == ["It is a clamp."], ("a yes/no question may follow", plays)
    return "one more line when the answer is still missing, one only, none when it came"
check("voice turn: a long wait gets one more line", _turn_still_waiting)
def _turn_long_waits():
    import types as _types
    lines = {**_REACTIONS, "This needs my stronger model.": "heavy"}
    real, jv.Jarvis.still_again_seconds = jv.Jarvis.still_again_seconds, 0.7
    try:
        plays, _ = _reaction_turn(slow=0.3, still=0.6, think_delay=3.2)
        assert plays[0] == "Hm, let me think." and plays[-1] == "It is a clamp.", plays
        assert plays[1:-1] in (["Still thinking, Sir.", "Still with you, Sir."],
                               ["Still thinking, Sir.", "Still with you, Sir.", "Still thinking, Sir."]), plays
        # the stronger model says so itself, right before the wait, and no "Let me think." first
        reg = jv.Jarvis.registry = _types.SimpleNamespace(heads_up=None)
        _th.Timer(0.35, lambda: reg.heads_up()).start()
        acks = {"english": [(line, None) for line in lines]}
        j, spk, plays, _c = _voice_turn(acks=acks, kinds=lines, slow=2.0, still=0.3, tool=("solve_carefully", 1.2),
                                        says=["It is seven.", "Let me know if you need anything else."])
        assert plays == ["This needs my stronger model.", "It is seven."], plays
    finally:
        jv.Jarvis.still_again_seconds = real
        if "registry" in jv.Jarvis.__dict__:
            del jv.Jarvis.registry
    return "a line every so often while it lasts; the stronger model announced; no 'anything else'"
check("voice turn: long waits are never silent", _turn_long_waits)
def _turn_logged():
    j, *_ = _voice_turn(heard="boy.", force_barge_at=1.5)
    line = j.cut_in_log.read_text(encoding="utf-8")
    assert "carried on" in line and "boy." in line, line
    j, spk, plays, _c = _voice_turn(heard="It's a little dirty. It's a little dirty, but it's a little dirty.",
                                    force_barge_at=1.5)
    assert j._interruption is None and len(plays) == 5, (j._interruption, plays)
    return "a false alarm is logged with its scores; one phrase over and over isn't a request"
check("voice turn: cut-ins are logged, loops ignored", _turn_logged)


class _AnswerGuard:
    """Just enough of EchoGuard for _listen_for_answer."""
    def __init__(self):
        self.heard, self.barged, self.armed, self.quiet_words = None, _th.Event(), False, False
        self.on_barge = "the reply's own"

    def arm(self):
        self.armed, self.heard = True, None
        self.barged.clear()

    def disarm(self):
        self.armed = False

    def capture(self):
        return np.ones(4000, dtype="float32"), 12.5


class _AnswerEars:
    """listen() that hears nothing itself (the quick 'Yes' it missed) until
    give_up(); with a lead-in, the answer."""
    def __init__(self, answer=""):
        self.calls, self.answer = [], answer

    def listen(self, lead_in=None, since=None, give_up=None):
        self.calls.append({"lead_in": lead_in is not None, "since": since})
        if lead_in is not None:
            return self.answer
        end = time.perf_counter() + 5.0                   # wait_for_speech
        while time.perf_counter() < end:
            if give_up is not None and give_up():
                return ""
            time.sleep(0.01)
        return ""


def _answer_setup(answer=""):
    j = jv.Jarvis.__new__(jv.Jarvis)
    j.guard, j.ears, j._lead_in = _AnswerGuard(), _AnswerEars(answer), None
    seen = {}
    real_listen = j.ears.listen
    def listen(**kw):
        seen["quiet_words"], seen["on_barge"] = j.guard.quiet_words, j.guard.on_barge
        return real_listen(**kw)
    j.ears.listen = listen
    return j, seen


def _answer_word_check():
    j, seen = _answer_setup()
    _th.Timer(0.2, lambda: setattr(j.guard, "heard", "Yes.")).start()
    t = time.perf_counter()
    out = j._listen_for_answer()
    took = time.perf_counter() - t
    assert out == "Yes." and took < 1.0, (out, took)
    assert seen == {"quiet_words": True, "on_barge": None}, seen      # armed for short words, no pause
    assert not j.guard.armed and not j.guard.quiet_words and j.guard.on_barge == "the reply's own"
    return f"the word check's 'Yes.' ended listening after {took:.2f}s (not the 5 s wait)"
check("yes/no answer: a short 'Yes.' Silero misses comes from the word check", _answer_word_check)


def _answer_guard_speech():
    j, _seen = _answer_setup("Yes, go ahead.")
    _th.Timer(0.2, j.guard.barged.set).start()
    out = j._listen_for_answer()
    assert out == "Yes, go ahead." and len(j.ears.calls) == 2, (out, j.ears.calls)
    assert j.ears.calls[1] == {"lead_in": True, "since": 12.5}, j.ears.calls
    return "speech the guard confirmed while listen() still ignored the mic: heard from its start"
check("yes/no answer: a quick yes right after the question isn't lost", _answer_guard_speech)


def _answer_unheard_note():
    """11 Dec: two of thirteen answers came back empty ("I said yes." next).
    The log now says what listen() and the word checks made of that wait."""
    import types as _t
    j = jv.Jarvis.__new__(jv.Jarvis)
    tmp = Path(tempfile.mkdtemp())
    j.cfg = _t.SimpleNamespace(data_dir=tmp)
    j._answer_since = time.time() - 1
    j.ears = _t.SimpleNamespace(
        last_timing={"best": 0.41, "speech_blocks": 1, "echo_blocks": 9, "confirmed": True},
        word_log=[(time.time() - 60, "Stop.", True, True),            # an earlier question's
                  (time.time(), "Yes.", False, False)])
    j._log_answer("delete the calendar event Lunch", "", None)
    j._log_answer("delete the calendar event Lunch", "Yes.", True)
    lines = (tmp / "confirmations.log").read_text(encoding="utf-8").splitlines()
    assert lines[0].endswith("unclear\tlisten: best 0.41, 1 speech blocks, 9 echo blocks skipped; "
                             "word checks: 'Yes.' unsure"), lines[0]
    assert lines[1].endswith("heard: 'Yes.'\tyes"), lines[1]
    ep = Endpointer(lambda b: float(b[0]), 0.064, 1.0, 5.0, 60.0)
    for score in (0.2, 0.62, 0.3):
        ep.feed(np.full(1024, score, dtype="float32"))
    assert (round(ep.best, 2), ep.hits) == (0.62, 1), (ep.best, ep.hits)
    return lines[0].split("\t", 4)[-1]
check("yes/no answer: an empty one is logged with what was heard meanwhile", _answer_unheard_note)


def _quiet_word_rule():
    """A loud, unvoiced 0.25 s sound (like the user's recorded "Stop.") gets
    a word check only while a yes/no answer is awaited; a click never does."""
    from core.echo import EchoGuard
    rng = np.random.default_rng(5)
    def run(quiet, burst_s):
        g = EchoGuard(state_file=None)
        g.learn_noise([rng.normal(0, 10 ** (-55 / 20), 16000).astype("float32")])
        checks = []
        g.on_check = lambda audio: checks.append(len(audio))
        g.arm()
        g.quiet_words = quiet
        sig = rng.normal(0, 10 ** (-55 / 20), 3 * 16000).astype("float32")
        a = 16000
        sig[a:a + int(burst_s * 16000)] += rng.normal(0, 10 ** (-25 / 20), int(burst_s * 16000)).astype("float32")
        for i in range(len(sig) // 1024):
            g.feed(100.0 + (i + 1) * 1024 / 16000, sig[i * 1024:(i + 1) * 1024])
        return len(checks)
    word_q, word_n, click_q = run(True, 0.25), run(False, 0.25), run(True, 0.02)
    assert word_q == 1 and word_n == 0 and click_q == 0, (word_q, word_n, click_q)
    return "loud 0.25 s sound: checked while awaiting yes/no, ignored otherwise; a 20 ms click: never"
check("echo guard: short loud sounds get a word check while a yes/no is awaited", _quiet_word_rule)

print("\n=== HUD (Phase 5: core/hud.py, a fake window) ===")
import json as _json
import re as _re
from core import hud as hudmod
class _Hook:
    def __init__(self): self.handlers = []
    def __iadd__(self, fn): self.handlers.append(fn); return self
    def fire(self):
        for fn in self.handlers: fn()
class _HudWindow:
    """Records what the page is sent; run_js takes `delay` like the real one
    (it waits for the page to run the script)."""
    def __init__(self, delay=0.002, fail=False):
        self.events = types.SimpleNamespace(loaded=_th.Event(), closed=_Hook())
        self.events.loaded.set()
        self.scripts, self.delay, self.fail = [], delay, fail
    def run_js(self, script):
        if self.fail:
            raise RuntimeError("window gone")
        time.sleep(self.delay)
        self.scripts.append(script)
    def sent(self):
        out = []
        for s in self.scripts:
            m = _re.fullmatch(r"window\.hud && hud\.update\((.*), (null|[0-9.]+)\)", s)
            assert m, s
            out.append((_json.loads(m.group(1)), None if m.group(2) == "null" else float(m.group(2))))
        return out
def _hud(window=None, **kw):
    window = window or _HudWindow()
    h = hudmod.Hud(cfg, enabled=True, window_factory=lambda **_: window, **kw)
    return h, window
def _hud_disabled():
    h = hudmod.Hud(cfg, enabled=False)
    h.start(); h.idle("press ENTER"); h.listening(); h.heard("hi"); h.thinking()
    h.tool("web_search"); h.subtitle("Hello."); h.tool_done(); h.close()
    assert h._thread is None and h.window is None and h.view()["reply"] == "Hello.", h.view()
    bare = hudmod.Hud(enabled=False)            # no config at all (jarvis.Jarvis.hud)
    bare.idle(); bare.subtitle("x")
    assert isinstance(jv.Jarvis.hud, hudmod.Hud) and not jv.Jarvis.hud.enabled
    return "every call works and nothing opens; Jarvis built without __init__ has a disabled one"
check("hud: off (text mode, --say, hud.enabled false) is a no-op", _hud_disabled)
def _hud_calls_never_wait():
    h, w = _hud(window=_HudWindow(delay=0.05))      # a slow page: 50 ms a script
    h.start(); assert h.opened.wait(5)
    t = time.perf_counter()
    for i in range(5000):
        h.subtitle(f"Sentence {i}.")
        h.tool("web_search" if i % 2 else "get_weather")
    per = (time.perf_counter() - t) / 10000 * 1e6
    h.close()
    assert per < 50, per
    return f"{per:.1f} µs a call with the page taking 50 ms a script: the voice loop never waits"
check("hud: calls from the voice loop never wait on the window", _hud_calls_never_wait)
def _hud_coalesces():
    h, w = _hud()
    h.start(); assert h.opened.wait(5)
    for i in range(200):
        h.subtitle(f"Sentence {i}.")
    time.sleep(0.4)
    h.close()
    views = [v for v, _l in w.sent() if v]
    assert len(views) < 20 and views[-1]["reply"] == "Sentence 199.", (len(views), views[-1:])
    return f"200 changes sent as {len(views)} updates, ending on the last one"
check("hud: a burst of changes is sent as a few updates, the latest wins", _hud_coalesces)
def _hud_text_safe():
    h, w = _hud()
    h.start(); assert h.opened.wait(5)
    tricky = 'हाँ बॉस, "quotes", \'single\', </script> \\ back slash'
    h.heard("What's \"this\"?"); h.subtitle(tricky)
    time.sleep(0.3); h.close()
    view = [v for v, _l in w.sent() if v][-1]
    assert view["reply"] == " ".join(tricky.split()) and view["you"] == "What's \"this\"?", view
    assert all(s.isascii() for s in w.scripts), "scripts must be pure ASCII (JSON-escaped)"
    return "Devanagari, quotes, backslashes and line separators arrive intact, JSON-escaped"
check("hud: any text reaches the page intact", _hud_text_safe)
def _hud_waveform_only_while_listening():
    levels = iter([0.0, 10 ** (-60 / 20), 10 ** (-37.5 / 20), 10 ** (-15 / 20), 1.0] + [0.01] * 500)
    h, w = _hud(level=lambda: next(levels))
    h.start(); assert h.opened.wait(5)
    h.idle("press ENTER"); time.sleep(0.5)
    idle_sent = len(w.scripts)
    h.listening(); time.sleep(0.6)
    sent = w.sent()
    lv = [l for _v, l in sent if l is not None]
    h.thinking(); time.sleep(0.4)
    after = w.sent()[len(sent):]
    h.close()
    assert idle_sent <= 2, idle_sent                     # the first view, then nothing
    assert 6 <= len(lv) <= 12 and lv[:5] == [0.0, 0.0, 0.5, 1.0, 1.0], lv
    assert all(l is None for _v, l in after), after
    return (f"standing by: {idle_sent} update(s) in 0.5 s; listening: {len(lv)} levels in 0.6 s "
            f"(-60 dBFS = 0, -15 = 1); none after")
check("hud: the waveform runs only while listening", _hud_waveform_only_while_listening)
def _hud_speaking_from_speaker():
    talking = _th.Event()
    h, w = _hud(speaking=talking.is_set)
    h.thinking(); talking.set()
    a = h.view()["state"]
    h.listening("you cut in")                    # a barge-in keeps the paused voice "speaking"
    b = h.view()["state"]
    h.resume(); talking.clear()
    c = h.view()["state"]
    h.idle(); talking.set()                      # an announcement between turns
    d = h.view()["state"]
    assert (a, b, c, d) == ("speaking", "listening", "thinking", "speaking"), (a, b, c, d)
    return "speaking comes from the speaker (acks, announcements too); listening wins"
check("hud: 'speaking' is read from the speaker", _hud_speaking_from_speaker)
def _hud_broken_window():
    h, w = _hud(window=_HudWindow(fail=True))
    h.start(); h._thread.join(5)
    h.subtitle("still fine")
    def boom(**_): raise RuntimeError("no WebView2")
    h2 = hudmod.Hud(cfg, enabled=True, window_factory=boom)
    h2.start(); h2._thread.join(5)
    h2.listening()
    assert h.error == "window gone" and h2.error == "no WebView2" and not h2.opened.is_set()
    return "a window that fails, or never opens: the HUD stops, JARVIS carries on"
check("hud: a broken or missing window never breaks JARVIS", _hud_broken_window)
def _hud_closed_by_user():
    h, w = _hud()
    h.start(); assert h.opened.wait(5)
    w.events.closed.fire()
    h._thread.join(2)
    n = len(w.scripts); h.subtitle("after close"); time.sleep(0.3)
    assert not h._thread.is_alive() and len(w.scripts) == n
    return "closing the window (Alt+F4) stops the updates"
check("hud: closing the window stops it quietly", _hud_closed_by_user)
check("hud: plain labels for the spinner",
      lambda: _expect((hudmod.tool_label("web_search"), hudmod.tool_label("brand_new_tool")),
                      ("Searching the web", "Brand new tool")))
def _turn_with_hud():
    made = {}
    def build(spk):
        h, w = _hud(speaking=spk.is_speaking.is_set)
        made["w"] = w
        h.start(); assert h.opened.wait(5)
        return h
    j, spk, plays, _c = _voice_turn(tool=("get_weather", 0.5), hud=build)
    time.sleep(0.3)
    j.hud.close()
    seq = []
    for v, _l in made["w"].sent():
        if v:
            step = (v["state"], v["tool"])
            if not seq or seq[-1] != step:
                seq.append(step)
    assert len(plays) == 5, plays
    assert seq[0] == ("thinking", "") and ("thinking", "Checking the weather") in seq, seq
    spoke = [i for i, s in enumerate(seq) if s == ("speaking", "")]
    assert spoke and spoke[0] > seq.index(("thinking", "Checking the weather")), seq
    last = [v for v, _l in made["w"].sent() if v][-1]
    assert last["tool"] == "" and last["reply"] == "That is the outline.", last
    return " -> ".join(f"{s}{' [' + t + ']' if t else ''}" for s, t in seq)
check("voice turn: the HUD follows thinking, the tool, then speaking", _turn_with_hud)
from core.voice_in import is_aside
for said, want in (("Thank you.", True), ("Okay.", True), ("Got it, Jarvis.", True),
                   ("Thanks for watching.", True), ("Include the load cases.", False),
                   ("Stop.", False), ("Okay, add a chart.", False)):
    check(f"aside, not a request: {said!r} -> {want}",
          lambda s=said, w=want: _expect(is_aside(s), w))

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
    "stream-json" in cmd and "none" in cmd and "--resume" not in cmd, cmd))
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
cc.build_command = lambda exe, task, resume=None, **kw: [exe, "-c", FAKE_OK]
check("delegate starts job", lambda: cc.delegate_to_claude("build a cube", name="Test Cube"))
check("second job refused while busy", lambda: _assert(
    "busy" in cc.delegate_to_claude("another"), "not refused"))
check("check_claude_jobs while running says plainly it isn't finished", lambda: _assert(
    "STILL RUNNING, not finished yet" in cc.check_claude_jobs(), cc.check_claude_jobs()))
check("show_claude_job while running: nothing to show yet", lambda: _assert(
    "STILL RUNNING" in cc.show_claude_job("test cube"), cc.show_claude_job("test cube")))
cc.wait_for_jobs(60)
_done = cc.pop_finished()
import skills.visuals as _visuals
_shown, _real_show = [], _visuals.show_visual
_visuals.show_visual = lambda html, title="", name="", **kw: _shown.append((html, title, name)) or "Displayed."
def _check_done_status():
    out = cc.check_claude_jobs()
    assert ("finished" in out and _done[0]["workdir"] in out and "index.html" in out
            and "show_claude_job" in out), out
    return "finished, with its folder, its page, and how to show it"
check("check_claude_jobs: a finished build says where it is (8 Dec: 78 s of dir /s)", _check_done_status)
def _show_latest():
    out = cc.show_claude_job("")
    assert out.startswith("On screen now") and _shown[-1] == ("<h1>cube</h1>", "JARVIS - test cube",
                                                               "test-cube"), (out, _shown)
    assert "No Claude job" in cc.show_claude_job("nope")
    return "blank = the latest finished build, opened in a window; unknown names listed"
check("show_claude_job puts a finished build on screen", _show_latest)
def _watcher_tells_brain_first():
    notes, said = [], []
    j = jv.Jarvis.__new__(jv.Jarvis)
    j.cfg, j.running, j._turn_lock = cfg, True, _th.Lock()
    j.brain = types.SimpleNamespace(add_note=notes.append)
    j.say = lambda text, **_kw: said.append(text)   # say(text, pin=...) since Phase 9
    pending = [dict(_done[0])]
    real_pop = cc.pop_finished
    cc.pop_finished = lambda: [pending.pop()] if pending else []
    try:
        j._turn_lock.acquire()                          # a turn is in progress
        _th.Thread(target=j.claude_job_watcher, daemon=True).start()
        time.sleep(0.4)
        assert len(notes) == 1 and "finished" in notes[0] and "show_claude_job" in notes[0] \
            and not said, (notes, said)
        j._turn_lock.release()                          # the gap between turns
        time.sleep(0.4)
        assert said and "Claude has finished the test cube" in said[0], said
        assert any("open on screen now" in n for n in notes), notes
    finally:
        j.running = False
        cc.pop_finished = real_pop
    return "noted the moment it finished (turn still running); spoken and shown in the gap"
check("finished job: the brain knows at once, the announcement waits for a gap", _watcher_tells_brain_first)
_visuals.show_visual = _real_show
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
cc.build_command = lambda exe, task, resume=None, **kw: [exe, "-c", FAKE_GONE if resume else FAKE_OK]
cc.refine_claude_job("test cube", "make it blue")
cc.wait_for_jobs(60)
_fresh = cc.pop_finished()
check("expired session -> fresh start in the same folder", lambda: _assert(
    _fresh[0]["status"] == "done" and _fresh[0]["resume"] is None
    and _fresh[0]["workdir"] == _done[0]["workdir"], _fresh))

FAKE_LIMIT = ("import json; print(json.dumps({'type': 'result', 'subtype': 'error', "
              "'is_error': True, 'result': 'Claude usage limit reached. Resets at 5pm.'}))")
cc.build_command = lambda exe, task, resume=None, **kw: [exe, "-c", FAKE_LIMIT]
cc.delegate_to_claude("anything", name="limited")
cc.wait_for_jobs(60)
_failed = cc.pop_finished()
check("usage limit reported plainly", lambda: _assert(
    _failed[0]["status"] == "failed" and "usage limit" in _failed[0]["result"], _failed))

print("\n=== Phase 7: Claude jobs survive JARVIS closing ===")
# 10 Dec: a HUD build finished a minute after JARVIS was closed; its record
# was only ever saved on finish, so it was lost (no session, no announcement).
_real_build = _orig[1]
def _session_chosen_up_front():
    cmd = _real_build("claude", "build it", None, session_id="1234-abcd")
    assert cmd[cmd.index("--session-id") + 1] == "1234-abcd", cmd
    resumed = _real_build("claude", "change it", "old-sess", session_id="old-sess")
    assert "--session-id" not in resumed and resumed[resumed.index("--resume") + 1] == "old-sess"
    return "new jobs get --session-id; resumed ones keep --resume"
check("the session id is chosen when the job starts", _session_chosen_up_front)

FAKE_SLOW = ("import json, pathlib, time; time.sleep(1.5); pathlib.Path('index.html').write_text('<h1>x</h1>'); "
             "print(json.dumps({'type': 'result', 'subtype': 'success', 'is_error': False, 'result': 'Built.'}))")
_cmds = []
cc.build_command = lambda exe, task, resume=None, **kw: _cmds.append(kw) or [exe, "-c", FAKE_SLOW]
def _saved_at_start():
    cc.delegate_to_claude("build a hud", name="saved early")
    for _ in range(14):                 # starting a program takes longer when the suites run together
        time.sleep(0.1)
        data = json.loads(cc._STATE_FILE.read_text(encoding="utf-8"))
        rec = max(data["jobs"].values(), key=lambda j: j["id"])
        if rec.get("pid"):
            break
    assert rec["status"] == "running" and rec["pid"] and rec["session_id"], rec
    assert _cmds[-1].get("session_id") == rec["session_id"], (_cmds, rec)
    cc.wait_for_jobs(60)
    done = cc.pop_finished()
    assert done[0]["session_id"] == rec["session_id"], done      # kept: no id in the output
    return f"on disk while running, with pid {rec['pid']} and its session id"
check("a job's record is saved the moment it starts", _saved_at_start)

_home = Path(tempfile.mkdtemp())                     # a fake ~/.claude
_real_home = cc._claude_home
cc._claude_home = lambda: _home
def _fresh_ws() -> Path:
    """Each recovery check gets its own workspace: recover() adopts every
    folder in it that has no record."""
    ws = Path(tempfile.mkdtemp(dir=_tmp))
    cc._workspace_root = lambda: ws
    cc._jobs.clear()
    cc._finished.clear()
    return ws
def _fake_session(workdir, sid, task, result, outs, when=None):
    """A Claude Code session file shaped like the real ones (10 Dec)."""
    when = when or dt_mod.datetime.now(dt_mod.timezone.utc)
    folder = cc._session_dir(workdir)
    folder.mkdir(parents=True, exist_ok=True)
    stamp = when.isoformat().replace("+00:00", "Z")
    lines = [{"type": "queue-operation", "content": task, "sessionId": sid},
             {"type": "user", "timestamp": stamp, "message": {"role": "user", "content": task}}]
    for i, out in enumerate(outs):
        # One reply is stored once per content block, with the same requestId.
        for block in ("thinking", "text"):
            lines.append({"type": "assistant", "timestamp": stamp, "requestId": f"req{i}",
                          "message": {"content": [{"type": block, "text": result if block == "text" else ""}],
                                      "usage": {"output_tokens": out}}})
    lines.append({"type": "cost-state", "sessionId": sid})
    (folder / f"{sid}.jsonl").write_text("\n".join(json.dumps(x) for x in lines), encoding="utf-8")
import datetime as dt_mod

def _finished_while_off():
    wd = _fresh_ws() / "hud-while-off"
    wd.mkdir()
    started = time.time() - 120
    (wd / "index.html").write_text("<h1>hud</h1>")
    _fake_session(wd, "sess-off", "Build an advanced HUD", "I built the **HUD** with a 3D core.", [900])
    cc._jobs[41] = {"id": 41, "name": "hud-while-off", "task": "Build an advanced HUD",
                    "workdir": str(wd), "kind": "workspace", "resume": None,
                    "session_id": "sess-off", "status": "running", "result": "", "visual": None,
                    "started": started, "finished": None, "pid": 999999, "advanced": True}
    cc._save_state()
    cc._jobs.clear()
    cc._load_state()                                   # a new JARVIS starts
    assert cc._jobs[41]["status"] == "interrupted" and not cc.running_jobs(), cc._jobs[41]
    cc.recover()
    job = cc._jobs[41]
    assert job["status"] == "done" and job["while_off"] and job["visual"].endswith("index.html"), job
    assert job["result"] == "I built the HUD with a 3D core.", job["result"]
    announced = cc.pop_finished()
    assert [j["id"] for j in announced] == [41], announced
    return "settled from its folder and session file, and announced"
check("a build that finished while JARVIS was off is picked up", _finished_while_off)

def _still_running_after_restart():
    wd = _fresh_ws() / "still-going"
    wd.mkdir()
    cc._jobs[42] = {"id": 42, "name": "still-going", "task": "x", "workdir": str(wd),
                    "kind": "workspace", "resume": None, "session_id": "s42",
                    "status": "interrupted", "unsettled": True, "result": "", "visual": None,
                    "started": time.time() - 30, "finished": None, "pid": 4242}
    alive = {"v": True}
    real_alive = cc._alive
    cc._alive = lambda job: alive["v"]
    try:
        cc.recover()
        assert cc._jobs[42]["status"] == "running" and cc.running_jobs(), cc._jobs[42]
        assert "busy" in cc.delegate_to_claude("another job"), "a second job started"
        (wd / "index.html").write_text("<h1>done</h1>")
        alive["v"] = False                             # its process ends
        for _ in range(50):
            if cc._jobs[42]["status"] != "running":
                break
            time.sleep(0.1)
        job = cc._jobs[42]
        assert job["status"] == "done" and not job["while_off"], job
        assert [j["id"] for j in cc.pop_finished()] == [42]
    finally:
        cc._alive = real_alive
    return "watched until its process ended, then announced like any job"
check("a build still running after a restart is watched, not lost", _still_running_after_restart)

def _adopted():
    ws = _fresh_ws()
    wd = ws / "jarvis-advanced-hud"
    wd.mkdir()
    (wd / "index.html").write_text("<h1>adopted</h1>")
    _fake_session(wd, "78845200", "Build an extremely advanced HUD", "I built the HUD.", [500, 700])
    old = ws / "old-build"
    old.mkdir()
    (old / "index.html").write_text("<h1>old</h1>")
    os.utime(old / "index.html", (time.time() - 5 * 86400,) * 2)
    cc.recover()
    jobs = {j["name"]: j for j in cc._jobs.values()}
    hud = jobs["jarvis-advanced-hud"]
    assert hud["session_id"] == "78845200" and hud["task"] == "Build an extremely advanced HUD", hud
    assert hud["status"] == "done" and hud["visual"].endswith("index.html"), hud
    announced = [j["name"] for j in cc.pop_finished()]
    assert "jarvis-advanced-hud" in announced and "old-build" not in announced, announced
    assert "jarvis-advanced-hud" in cc._STATE_FILE.read_text(encoding="utf-8")
    return "recorded with its brief and session (refine works); only recent ones announced"
check("a workspace folder with no record is adopted", _adopted)

def _usage_today():
    out = cc.claude_usage()
    # 900 + 500 + 700 tokens in sessions written today (each request counted once).
    assert "2,100 tokens" in out and "/usage" in out, out
    yesterday = dt_mod.datetime.now(dt_mod.timezone.utc) - dt_mod.timedelta(days=2)
    _fake_session(Path(tempfile.mkdtemp()) / "other", "s-old", "old", "old", [99999], when=yesterday)
    assert "2,100 tokens" in cc.claude_usage(), cc.claude_usage()
    return out[:120] + "..."
check("today's Claude usage, from Claude Code's own session records", _usage_today)

def _advanced_wording():
    said, notes = [], []
    j = jv.Jarvis.__new__(jv.Jarvis)
    j.cfg = cfg
    j.brain = types.SimpleNamespace(add_note=notes.append)
    j.say = lambda text, **_kw: said.append(text)   # say(text, pin=...) since Phase 9
    real_show = cc.show_claude_job
    cc.show_claude_job = lambda job: "On screen now"
    try:
        j.announce_job({"id": 7, "name": "jarvis-hud", "status": "done", "result": "It glows.",
                        "workdir": "w", "visual": "w/index.html", "advanced": True})
        j.announce_job({"id": 8, "name": "solar-map", "status": "done", "result": "Done.",
                        "workdir": "w", "visual": None, "while_off": True})
    finally:
        cc.show_claude_job = real_show
    assert "advanced build of the jarvis hud is ready" in said[0] and "Claude" not in said[0], said
    assert "finished while I was offline" in said[1], said
    assert "never Claude" in notes[0], notes
    return said[0]
check("advanced builds are announced without naming Claude", _advanced_wording)

def _quit_mentions_running_build():
    j = jv.Jarvis.__new__(jv.Jarvis)
    j.registry = types.SimpleNamespace(loaded=["claude_code"])
    real = cc.running_jobs
    cc.running_jobs = lambda: [{"name": "jarvis-hud"}]
    try:
        line = j._builds_still_running()
    finally:
        cc.running_jobs = real
    assert "jarvis hud build is still going" in line, line
    return line.strip()
check("powering down mentions a build still running", _quit_mentions_running_build)
cc._claude_home = _real_home

cc.find_claude, cc.build_command, cc._workspace_root, cc._STATE_FILE, _saved_jobs = _orig
cc._jobs.clear()
cc._jobs.update(_saved_jobs)
import shutil as _sh
_sh.rmtree(_tmp, ignore_errors=True)
_sh.rmtree(_home, ignore_errors=True)

print("\n=== Phase 3: background tasks ===")
from core import background as bg
def _background():
    bg.run("unit test task", lambda: ("it's done.", "The unit test task finished."))
    def broken():
        raise RuntimeError("boom")
    bg.run("broken task", broken)
    assert bg.wait(5), bg.running()
    done = bg.pop_finished()
    assert sorted(i["ok"] for i in done) == [False, True] and bg.pop_finished() == [], done
    failed = next(i for i in done if not i["ok"])
    assert "boom" in failed["spoken"] and "boom" in failed["note"], failed
    return [i["spoken"] for i in done]
check("background work is announced once; a failure is said plainly", _background)

print("\n=== Phase 3: documents ===")
import re
import shutil as _shutil
import skills.documents as docs
# In the temp folder, not data/: the repo sits in OneDrive, which marks the
# folders it has synced read-only, and rmtree then fails on them ("Access is
# denied"); ignore_errors hid that and ~60 empty folders piled up by Dec.
_docdir = Path(tempfile.mkdtemp(prefix="jarvis_docs_"))
# Never open Word, never close a document in it, never touch the real list
# of recent documents.
_doc_hooks = docs.open_file, docs._release_from_word, docs._docs_file
docs.open_file = lambda p: False
docs._release_from_word = lambda p: (False, "")
docs._docs_file = lambda: _docdir / "documents.json"
_DOC = r"""# Requirements
Clamp force $F_c = 18\,\mathrm{kN}$, costing $5 and $10.
1. First
2. Second
Table: Materials
| Material | Yield (MPa) |
|---|---|
| Al 6061 | 276 |
$$ E = \frac{1}{2} m v^2 $$
```chart
{"type": "bar", "title": "Mass", "x": ["A", "B"], "series": {"kg": [1.2, 0.9]}}
```
![Caliper render]()
![Missing photo](C:\nowhere\photo.png)
"""
def _doc_other_maths():
    got = docs._usual_maths("At \\(E = 71\\) GPa.\n\\[\nF = m a\n\\]\n```python\nre.match(r'\\(x\\)')\n```\nEnd \\(y\\).")
    assert got == "At $E = 71$ GPa.\n$$ F = m a $$\n```python\nre.match(r'\\(x\\)')\n```\nEnd $y$.", got
check("maths written the other way, \\( \\) and \\[ \\], is maths too, but not in code", _doc_other_maths)


def _doc_build():
    out = docs.create_document("Unit Test Doc", content=_DOC, folder=str(_docdir), open_when_done=False)
    assert out.startswith("Saved ") and "1 table" in out and "1 equation" in out and "1 chart" in out, out
    # The photo's folder is outside the allowed ones: the path guard refuses
    # it, and an empty slot takes its place, with the reason in the note.
    assert "2 figure slots" in out and "left an empty figure slot instead" in out, out
    return out[-110:]
check("create_document: tables, equations, charts, figure slots", _doc_build)
_docpath = _docdir / "Unit Test Doc.docx"
def _doc_again():
    out = docs.create_document("Unit Test Doc", content="Just text.", folder=str(_docdir),
                               open_when_done=False)
    assert "Unit Test Doc (2).docx" in out, out
    return out[-60:]
check("the same title again gets a new name; nothing is overwritten", _doc_again)
def _doc_read():
    text = docs.read_document(str(_docpath))
    assert "Title: Unit Test Doc" in text and "# Requirements" in text, text[:300]
    assert "| Al 6061 | 276 |" in text and "1. First" in text and "costing $5 and $10" in text, text
    return text.splitlines()[2]
check("read_document: headings, tables, numbered steps, money left alone", _doc_read)
def _doc_add():
    out = docs.add_to_document(str(_docpath), "## More\n$$ P = F v $$\n![Second]()")
    text = docs.read_document(str(_docpath))
    assert "(2)" in text and "Figure 4: Second" in text, text[-300:]
    return out[:60]
check("add_to_document: figure and equation numbers carry on", _doc_add)
def _doc_blank_path():
    out = docs.add_to_document(content="## Blank path\nGoes to the newest document.")
    assert str(_docpath) in out, out
    return out[:60]
check("add_to_document, no path: the document worked on most recently", _doc_blank_path)
def _doc_by_title():
    out = docs.add_to_document(path="unit test doc", content="By title.")
    assert str(_docpath) in out, out
    return out[:60]
check("add_to_document by title: matched against JARVIS's own documents", _doc_by_title)
check("read_file hands .docx files to read_document", lambda: _assert(
    "# Requirements" in sc.read_file(str(_docpath)), "read as raw zip"))
check("documents refuse forbidden folders", lambda: _assert(
    not docs.create_document("x", content="y", folder="~/.ssh").startswith("Saved"), "wrote in .ssh"))
def _doc_brief():
    started = []
    saved = docs.background.run
    docs.background.run = lambda label, work: started.append((label, work))
    try:
        out = docs.create_document("Caliper Implementation", brief="Generative design doc",
                                   folder=str(_docdir))
    finally:
        docs.background.run = saved
    target = _docdir / "Caliper Implementation.docx"
    assert "background" in out and started[0][0] == "document 'Caliper Implementation'", (out, started)
    assert str(target) in out, out              # the exact path, for follow-ups
    docs._pending.pop(docs._key(target), None)  # never drafted here
    docs._forget(target)
    return out[:70]
check("brief: drafting starts in the background, the reply comes at once", _doc_brief)
class _FakeDraftLLM:
    def __init__(self):
        self.calls = []
    def generate(self, contents, config, models=None):
        self.calls.append((contents, config, models))
        return (types.SimpleNamespace(text="```markdown\n# Overview\nA caliper.\n$$ F = p A $$\n```"),
                "fake-strong-model")
def _doc_draft():
    llm = _FakeDraftLLM()
    target = _docdir / "Drafted.docx"
    spoken, note = docs._draft("Drafted", "brief text", target, False, False, llm=llm)
    assert llm.calls[0][2] == cfg.get("assistant.reasoning_models"), llm.calls[0][2]
    assert "Brief:\nbrief text" in llm.calls[0][0][0], llm.calls[0][0]
    assert target.is_file() and "ready" in spoken, spoken
    assert "1 equation" in note and "fake-strong-model" in note, note
    assert "# Overview" in docs.read_document(str(target)), "the ``` wrapper wasn't dropped"
    return spoken
check("a draft: written by the reasoning models, built, announced", _doc_draft)
def _doc_invented_chart():
    text = ('```chart\n{"type": "bar", "title": "Mass", "series": {"kg": [2.1, 1.4]}}\n```\n'
            '```chart\n{"type": "bar", "title": "Speeds", "series": {"km/h": [100, 60]}}\n```\n'
            '| Part | Mass (kg) |\n|---|---|\n| A | 3.2 |\n| B | 2.7 |\n'
            '```chart\n{"type": "bar", "title": "Table masses", "series": {"kg": [3.2, 2.7]}}\n```')
    out, n = docs._keep_charts_with_data(text, "brake from 100 km/h, then from 60 km/h")
    assert n == 1 and '"Mass"' not in out and "Insert figure" not in out, (n, out)
    assert '"Speeds"' in out and '"Table masses"' in out, out   # brief numbers; its own table
    return f"{n} invented chart left out, 2 kept"
check("drafts: invented charts are left out; charts of the brief's or a table's numbers stay",
      _doc_invented_chart)
def _doc_slots_converted():
    text = ("# Introduction\nx\n# Requirements\nx\n# Topology optimisation\nx\n# Validation\nx\n"
            "![Von Mises stress distribution across the optimised caliper]()\n"
            "![Photo of the physical prototype on the test rig]()\n"
            "![Generative design workflow]()\n")
    out, converted, removed = docs._slots_to_figures(text, "Brake caliper in Ti-6Al-4V")
    blocks = [json.loads(b) for b in re.findall(r"```figure\n(.*?)\n```", out, re.S)]
    assert converted == 2 and removed == 1 and "Photo" not in out, (converted, removed, out)
    assert blocks[0]["kind"] == "stress" and blocks[0]["problem"] == "caliper", blocks[0]
    assert blocks[0]["material"] == "Ti-6Al-4V", blocks[0]
    assert blocks[1]["kind"] == "flowchart" and blocks[1]["steps"] == [
        "Requirements", "Topology optimisation", "Validation"], blocks[1]
    kept, c, r = docs._slots_to_figures(text, "Leave placeholders for my CAD screenshots")
    assert kept == text and c == r == 0
    return f"{converted} became figures, {removed} removed"
check("drafts: empty figure slots become computed figures or are removed", _doc_slots_converted)
def _doc_draft_note():
    text = docs.read_document(str(_docdir / "Drafted.docx"))
    assert "Draft written by" in text and "check all values" in text, text[:200]
    return text.splitlines()[2]
check("drafts carry a 'check all values' note under the title", _doc_draft_note)
def _doc_section():
    docs.create_document("Sections", content="# Alpha\nalpha text\n# Beta\nbeta text",
                         folder=str(_docdir))
    out = docs.add_to_document(content="## Alpha extra\nmore alpha", section="alpha")
    wanted = ["# Alpha", "alpha text", "## Alpha extra", "more alpha", "# Beta", "beta text"]
    order = [l for l in docs.read_document().splitlines() if l in wanted]
    assert order == wanted, order
    assert "at the end of its section 'Alpha'" in out, out
    return out[-45:]
check("add_to_document into a section: it goes at that section's end", _doc_section)
def _doc_section_unknown():
    out = docs.add_to_document(content="x", section="gamma rays")
    assert "no section like 'gamma rays'" in out and "Alpha / Alpha extra / Beta" in out, out
    return out[:80]
check("an unknown section: nothing added, the real sections listed", _doc_section_unknown)
def _doc_queue():
    started = []
    saved_run = docs.background.run
    docs.background.run = lambda label, work: started.append(work)
    try:
        docs.create_document("Queued Doc", brief="A doc", folder=str(_docdir))
    finally:
        docs.background.run = saved_run
    target = _docdir / "Queued Doc.docx"
    queued = docs.add_to_document(content="## Cost\nCheap.", section="no such heading")
    assert "queued" in queued and not target.exists(), queued   # no path: the draft
    spoken, note = docs._draft("Queued Doc", "A doc", target, False, False, llm=_FakeDraftLLM())
    text = docs.read_document(str(target))
    assert "# Overview" in text and "## Cost" in text, text
    assert "with the 1 addition you asked for" in spoken and "Additions asked for" in note, (spoken, note)
    assert not docs._pending, docs._pending
    return spoken
check("an addition asked for while a draft is written goes in when it's saved", _doc_queue)
class _BrokenLLM:
    def generate(self, contents, config, models=None):
        raise RuntimeError("writer crashed")
def _doc_draft_fails():
    target = _docdir / "Broken.docx"
    docs._pending[docs._key(target)] = [("## x", "")]
    docs._remember(target, "Broken")
    try:
        docs._draft("Broken", "b", target, False, False, llm=_BrokenLLM())
        raise AssertionError("it should have failed")
    except RuntimeError as e:
        assert "writer crashed" in str(e) and "1 addition" in str(e), e
    assert docs._key(target) not in docs._pending, docs._pending
    assert all(d["path"] != str(target) for d in docs.recent_documents())
    return "queue cleared, forgotten"
check("a failed draft clears its queue and is forgotten", _doc_draft_fails)

print("\n=== Phase 3: computed figures ===")
import skills.figures as figs
_figdir = _docdir / "figs"
def _figures_all_kinds():
    took = {}
    for kind in figs.KINDS:
        spec = ({"kind": "flowchart", "steps": ["Define", "Optimise", "Validate"], "loop_back": [3, 2]}
                if kind == "flowchart" else {"kind": kind, "problem": "cantilever", "material": "Ti-6Al-4V"})
        t = time.perf_counter()
        png, caption = figs.render(spec, _figdir)
        took[kind] = round(time.perf_counter() - t, 1)
        assert png.is_file() and png.stat().st_size > 5000 and caption, (kind, caption)
    return took
check("figures: every kind renders (one optimisation, reused)", _figures_all_kinds)
def _figures_physics():
    s = figs._setup("cantilever", {})
    run = figs.optimise(s)
    vm = figs.von_mises(s, run)
    T = figs.temperatures(s, run)
    solid = run["x"] >= 0.5
    assert abs(run["x"].mean() - s.volfrac) < 0.01, run["x"].mean()       # volume held
    assert run["history"][-1][0] < run["history"][0][0] * 0.6, run["history"][::10]  # stiffer
    assert vm[solid].max() > 0 and T[s.sink_nodes].max() == 0 and T.max() == 1.0
    return f"volume {run['x'].mean():.2f}, peak {vm[solid].max():.0f} MPa, {run['iterations']} iterations"
check("figures: the optimisation holds the volume, gets stiffer; stress and heat make sense",
      _figures_physics)
def _figures_lookup():
    assert figs.material_key("Ti-6Al-4V (Grade 5)") == "ti64"
    assert figs.material_key("we compare Al-Li 2099 against Ti-6Al-4V") == "alli"     # earliest
    assert figs.material_key("") == "al6061"
    assert figs.problem_from_text("lightweight brake caliper") == "caliper"
    assert figs.kind_for_caption("Thermal gradient map of the struts") == "thermal"
    assert figs.kind_for_caption("Design space (yellow), non-design regions (green)") == "design_space"
    assert figs.kind_for_caption("Photo of the test rig") is None
    got = figs._from_caption({"kind": "stress", "caption": "Von Mises stress at 35,000 N clamping "
                              "force, 70% reduction in volume, Ti-6Al-4V"})
    assert got["load_n"] == 35000 and abs(got["volume_fraction"] - 0.3) < 1e-9, got
    assert figs.material_key(got["material"]) == "ti64", got
    kept = figs._from_caption({"kind": "stress", "load_n": 9000, "caption": "at 35 kN"})
    assert kept["load_n"] == 9000, kept                       # the spec's own value wins
    assert figs._from_caption({"kind": "topology", "caption": "30% of the design space"})[
        "volume_fraction"] == 0.3
    try:
        figs.render({"kind": "flowchart", "steps": ["only one"]}, _figdir)
        raise AssertionError("one step drew a flowchart")
    except ValueError:
        pass
    return "materials, problems, captions"
check("figures: material, problem and caption lookups; bad specs refused", _figures_lookup)
def _doc_figure_block():
    out = docs.create_document("Figures", folder=str(_docdir), content=(
        '# Results\n```figure\n{"kind": "stress", "problem": "cantilever", "caption": "Stress map"}\n```\n'
        '```figure\n{"kind": "hologram"}\n```\n'))
    text = docs.read_document()
    assert "1 figure" in out and "left out" in out, out
    assert "[picture]" in text and "Figure 1: Stress map" in text and "hologram" not in text, text
    return out[-80:]
check("a ```figure block becomes a captioned picture; a bad one is left out, not shown", _doc_figure_block)
class _PlannerLLM:
    def __init__(self, specs):
        self.specs, self.calls = specs, 0
    def generate(self, contents, config, models=None):
        self.calls += 1
        return types.SimpleNamespace(text=json.dumps(self.specs)), "fake-planner"
def _doc_fill_slots():
    docs.create_document("Slots", folder=str(_docdir), content=(
        "# Analysis\nAs Figure 2 shows, the bracket is stiff.\n"
        "![Von Mises stress in the bracket]()\n![Photo of the prototype]()\n"
        '```chart\n{"type": "bar", "title": "Masses", "x": ["A", "B"], "series": {"kg": [1, 2]}}\n```\n'))
    before = docs.read_document()
    assert before.count("[empty figure slot") == 2, before
    planner = _PlannerLLM([{"kind": "stress", "problem": "cantilever", "caption": "Von Mises stress, computed"},
                           {"kind": "remove"}])
    spoken, note = docs._fill_slots(Path(docs.recent_documents()[0]["path"]), llm=planner)
    after = docs.read_document()
    assert planner.calls == 1 and "[empty figure slot" not in after, after
    assert "Figure 1: Von Mises stress, computed" in after and "Figure 2: Masses" in after, after
    assert "Photo" not in after and "Figure 3" not in after, after                  # renumbered
    assert "the 1 figure" in spoken and "1 slot" in spoken, spoken
    return spoken
check("fill_figure_slots: computed figures replace slots; unfillable ones go; renumbered", _doc_fill_slots)
def _doc_remove_figure():
    docs.create_document("Removal", folder=str(_docdir), content=(
        "# Results\nFigure 3 shows the masses.\n" + "".join(
            f'```chart\n{{"type": "bar", "title": "Chart {k}", "series": {{"v": [1, {k}]}}}}\n```\n'
            for k in (1, 2, 3))))
    out = docs.remove_figure(figure="2")
    text = docs.read_document()
    assert "Removed 1 figure" in out and "Chart 2" not in text, (out, text)
    assert "Figure 1: Chart 1" in text and "Figure 2: Chart 3" in text, text
    assert "Figure 2 shows the masses." in text, text            # the reference follows it
    assert text.count("[picture]") == 2, text
    assert docs.remove_figure(figure="heart mockup").startswith("No figure"), "removed something"
    return out[:70]
check("remove_figure: picture and caption go, the rest renumbered, references follow", _doc_remove_figure)
def _doc_images_packed():
    import zipfile
    path = Path(docs.recent_documents()[0]["path"])          # Removal.docx: 2 pictures left
    with zipfile.ZipFile(path) as z:
        packed = [n for n in z.namelist() if n.startswith("word/media/")]
    assert len(packed) == 2, packed                           # the removed chart's image went too
    assert docs.read_document(str(path)).count("[picture]") == 2   # and the others still show
    return f"{len(packed)} images packed for 2 pictures"
check("a removed picture's image leaves the file; the ones shown stay", _doc_images_packed)
def _doc_table_chart():
    text = ("Table 2: Masses\n| Design | Mass (kg) | Cost |\n| Baseline | 2.80 | High |\n"
            "| Generative Ti | 1.55 | Medium |\n| Target | < 1.2 | Low |\n")
    spec = docs._chart_from_tables(text, "Mass Comparison (kg) (chart: add the real data)")
    assert spec["x"] == ["Baseline", "Generative Ti"] and spec["series"] == {"Mass (kg)": [2.8, 1.55]}, spec
    assert spec["caption"] == "Mass Comparison (kg)", spec                     # the bound < 1.2 skipped
    assert docs._chart_from_tables(text, "Thermal map") is None
    assert docs._tidy_caption("Figure 1: Figure 1: Stress map") == "Figure 1: Stress map"
    assert docs._tidy_caption("Figure 3 - Stress (chart: add the real data)") == "Stress"
    return "chart from the document's own table; captions tidied"
check("a comparison slot is charted from the document's own table, never invented", _doc_table_chart)
docs.open_file, docs._release_from_word, docs._docs_file = _doc_hooks
def _find_skips():
    root = _docdir / "find"
    (root / "AppData" / "x").mkdir(parents=True)
    (root / "docs").mkdir(parents=True)
    (root / "AppData" / "x" / "target_one.txt").write_text("a")
    (root / "docs" / "target_two.txt").write_text("b")
    out = sc.find_files(str(root), "target")
    assert "target_two" in out and "target_one" not in out, out
    return out.splitlines()[0][-30:]
check("find_files skips AppData and the like (a home-folder search took 15 s)", _find_skips)

print("\n=== confirmations: 'yes for everything' ===")
from core.consent import parse_yes_no, wants_no_more_questions
def _consent():
    cases = {"Yes for everything. Don't ask me every time.": (True, True),
             "yes, and stop asking": (True, True),
             "go ahead, you don't need to ask": (True, True),
             "No, don't ask me again": (False, False),
             "don't do it": (False, False),
             "no": (False, False), "okay": (True, False), "yes": (True, False)}
    got = {k: (parse_yes_no(k), wants_no_more_questions(k)) for k in cases}
    assert got == cases, {k: v for k, v in got.items() if v != cases[k]}
    return f"{len(cases)} answers read right"
check("'yes for everything, don't ask me every time' is a yes (it was read as a no)", _consent)

print("\n=== Phase 3: data science ===")
import pandas as _pd
import skills.data_science as ds
_csv = _docdir / "sales.csv"
_rng = np.random.default_rng(0)
_n = 300
_frame = _pd.DataFrame({"day": _pd.date_range("2025-01-01", periods=_n).strftime("%Y-%m-%d"),
                        "id": [f"C{i}" for i in range(_n)], "city": _rng.choice(["Pune", "Delhi"], _n),
                        "units": _rng.integers(1, 10, _n), "price": _rng.normal(100, 10, _n)})
_frame["revenue"] = _frame["units"] * _frame["price"]
_frame["churned"] = (_rng.random(_n) < 0.3).astype(int)
_frame.to_csv(_csv, index=False)
def _ds_inspect():
    r = ds.inspect_data(str(_csv))
    assert "300 rows, 7 columns" in r and "day (date)" in r and "city (text, 2 distinct)" in r, r
    assert "units & revenue" in r, r            # strongest correlation reported
    return r.splitlines()[0]
check("inspect_data: shape, types, dates recognised, correlations", _ds_inspect)
def _ds_chart():
    r = ds.chart_data(str(_csv), y="revenue", x="City", kind="bar", show=False)
    png = Path(r.split("Chart saved as ", 1)[1].split(".png", 1)[0] + ".png")
    assert png.is_file() and "2 values" in r, r
    png.unlink()
    return r[-70:]
check("chart_data: grouped bar chart saved (column name forgiving case)", _ds_chart)
def _ds_regress():
    r = ds.quick_model(str(_csv), target="revenue", features="units, price, city")
    assert "regression" in r and "R squared" in r and "Columns that matter most: units" in r, r
    return r.splitlines()[1]
check("quick_model: regression with a baseline and what matters", _ds_regress)
def _ds_classify():
    r = ds.quick_model(str(_csv), target="churned")
    assert "classification" in r and "accuracy" in r and "id (an ID" in r, r
    return r.splitlines()[1]
check("quick_model: classification, ID column left out", _ds_classify)
check("data tools: an unknown column lists the real ones", lambda: _assert(
    "Columns: day, id" in ds.chart_data(str(_csv), y="profit", show=False), "no column list"))
check("data tools refuse forbidden paths", lambda: _assert(
    "rows," not in ds.inspect_data("~/.ssh/known_hosts"), "read .ssh"))
_shutil.rmtree(_docdir, ignore_errors=True)

print("\n=== Phase 3: search and research papers (fake network) ===")
import skills.web as web
class _Resp:
    def __init__(self, data=None, status=200, content=b""):
        self.data, self.status_code, self.content = data, status, content
    def raise_for_status(self):
        if self.status_code >= 400:
            raise RuntimeError(f"HTTP {self.status_code}")
    def json(self):
        return self.data
class _FakeSession:
    def __init__(self, routes):
        self.routes, self.seen = routes, []
    def _go(self, url, **kw):
        self.seen.append((url, kw))
        for key, resp in self.routes.items():
            if key in url:
                if isinstance(resp, Exception):
                    raise resp
                return resp
        raise RuntimeError("no route")
    def get(self, url, **kw):
        return self._go(url, **kw)
    def post(self, url, **kw):
        return self._go(url, **kw)
def _no_ddgs():
    raise RuntimeError("ddgs offline")
def _with_search(routes, keys, fn):
    saved = web._session, web._ddgs
    web._session, web._ddgs = _FakeSession(routes), _no_ddgs
    web._credits_file = lambda: Path(tempfile.gettempdir()) / "jarvis_test_credits.json"
    web._tavily_reported = lambda: None
    web._cfg.secret = lambda k: keys.get(k, "")
    try:
        return fn(web._session)
    finally:
        web._session, web._ddgs = saved
        web._cfg.__dict__.pop("secret", None)
_TAVILY = {"api.tavily.com": _Resp({"results": [{"title": "T1", "content": "body", "url": "u1"}]})}
_WIKI = {"wikipedia.org": _Resp({"query": {"search": [{"title": "Disc brake",
                                                       "snippet": "<span>disc</span> brake"}]}})}
def _search_keyed(sess):
    out = web.web_search("brakes", 3)
    assert out == "T1\nbody\nu1" + web.ONLY and web.last_service == "tavily", out
    assert len(sess.seen) == 1 and sess.seen[0][1]["headers"]["Authorization"] == "Bearer k", sess.seen
    return out.replace("\n", " | ")
check("search: a keyed service first", lambda: _with_search(_TAVILY, {"TAVILY_API_KEY": "k"}, _search_keyed))
def _search_fallback(sess):
    out = web.web_search("disc brake", 3)
    assert out.endswith("Disc brake\ndisc brake\nhttps://en.wikipedia.org/wiki/Disc_brake"), out
    assert out.startswith("[Only Wikipedia answered") and "nothing live" in out, out
    assert [u for u, _ in sess.seen] == ["https://en.wikipedia.org/w/api.php"], sess.seen
    return out.replace("\n", " | ")
check("search: no keys -> keyed services skipped, ddgs fails, Wikipedia answers",
      lambda: _with_search(_WIKI, {}, _search_fallback))
def _search_nothing(sess):
    out = web.web_search("x", 3)
    assert out.startswith("Nothing found for 'x'") and "ddgs offline" in out and "TAVILY_API_KEY" in out, out
    return out[:90]
check("search: when everything fails it says why",
      lambda: _with_search({"wikipedia.org": RuntimeError("down")}, {}, _search_nothing))
def _news(sess):
    web.get_news("AI", 2)
    assert sess.seen[0][1]["json"]["topic"] == "news", sess.seen[0]
    return "topic=news"
check("news: asks the search service for news", lambda: _with_search(_TAVILY, {"TAVILY_API_KEY": "k"}, _news))
_OPENALEX = {"api.openalex.org": _Resp({"results": [{
    "title": "Agents", "publication_date": "2026-05-01",
    "authorships": [{"author": {"display_name": "A. Author"}}],
    "abstract_inverted_index": {"Tools": [0], "help": [1], "agents": [2]},
    "primary_location": {"landing_page_url": "https://x", "source": {"display_name": "arXiv"}}}]})}
def _papers(sess):
    out = web.search_papers("agents", 1)
    assert out == "Agents (2026-05-01), A. Author, arXiv\nTools help agents\nhttps://x", out
    return out.replace("\n", " | ")
check("papers: OpenAlex, abstract rebuilt from its word index", lambda: _with_search(_OPENALEX, {}, _papers))
_ARXIV_XML = (b'<feed xmlns="http://www.w3.org/2005/Atom"><entry><title>Paper X</title>'
              b'<published>2026-01-02T00:00:00Z</published><author><name>B</name></author>'
              b'<summary>Sum</summary><id>http://arxiv.org/abs/1</id></entry></feed>')
def _papers_fallback(sess):
    out = web.search_papers("x", 1)
    assert out.startswith("Paper X (2026-01-02), B, arXiv\nSum"), out
    return out.replace("\n", " | ")
check("papers: arXiv when OpenAlex fails", lambda: _with_search(
    {"api.openalex.org": RuntimeError("down"), "arxiv.org": _Resp(content=_ARXIV_XML)}, {}, _papers_fallback))
def _papers_bench(sess):
    out = web.search_papers("x", 1)
    assert out.startswith("No papers found") and web._arxiv_off_until > time.monotonic(), out
    web._arxiv_off_until = 0.0
    return out[:80]
check("papers: arXiv refusing (403) is skipped for a while", lambda: _with_search(
    {"api.openalex.org": RuntimeError("down"), "arxiv.org": _Resp(status=403)}, {}, _papers_bench))

print("\n=== Phase 3: solve_carefully (fake stronger model) ===")
import skills.reasoning as rsn
from skills.registry import SpokenAnswer
from core import gemini as _gemini
class _P:
    def __init__(self, text, thought=False):
        self.text, self.thought = text, thought
class _Chunk:
    def __init__(self, *parts):
        self.candidates = [types.SimpleNamespace(content=types.SimpleNamespace(parts=list(parts)))]
class _FakeReasoner:
    def __init__(self, chunks=(), error=None):
        self.chunks, self.error, self.calls = list(chunks), error, []
    def stream(self, contents, config, models=None, **_kw):
        self.calls.append((contents, config, models))
        if self.error:
            raise self.error
        for c in self.chunks:
            yield c, "fake-strong"
class _ToolReg:
    """What the brain hands a tool during a turn."""
    def __init__(self, streaming=True, cancel_after=None):
        self.cfg, self.heard, self.streaming, self.cancel_after = cfg, [], streaming, cancel_after
    def speak(self, text):
        if not self.streaming:
            return False
        self.heard.append(text)
        return True
    def cancelled(self):
        return self.cancel_after is not None and len(self.heard) >= self.cancel_after
def _solve_spoken():
    r = _ToolReg()
    llm = _FakeReasoner([_Chunk(_P("weighing it up", thought=True)),
                         _Chunk(_P("There are **1,255** ways.")), _Chunk(_P(" Use $f(n)$."))])
    out = rsn.solve_carefully(r, "tile a 2x10 board", llm=llm)
    assert isinstance(out, SpokenAnswer) and out.spoken, out
    assert out == "There are 1,255 ways. Use f(n).", out
    assert "".join(r.heard) == out and llm.calls[0][2] == cfg.get("assistant.reasoning_models"), r.heard
    return out
check("solve_carefully: streamed to the voice, thoughts skipped, symbols removed", _solve_spoken)
def _solve_text_mode():
    out = rsn.solve_carefully(_ToolReg(streaming=False), "q", llm=_FakeReasoner([_Chunk(_P("Forty-two."))]))
    assert isinstance(out, SpokenAnswer) and not out.spoken and out == "Forty-two.", out
    return out
check("solve_carefully: no stream (text mode) -> marked unspoken, the brain says it", _solve_text_mode)
def _solve_written():
    out = rsn.solve_carefully(_ToolReg(), "q", speak_answer=False,
                              llm=_FakeReasoner([_Chunk(_P("$$x^2$$ worked."))]))
    assert type(out) is str and "$$x^2$$" in out, out
    return out
check("solve_carefully: speak_answer false -> full working returned, not spoken", _solve_written)
check("solve_carefully: all reasoning models busy -> the main model is told", lambda: _assert(
    rsn.solve_carefully(_ToolReg(), "q", llm=_FakeReasoner(error=_gemini.AllModelsBusy(
        [("m", RuntimeError("503"))]))).startswith("NOT SOLVED"), "no fallback note"))
def _solve_cut():
    r = _ToolReg(cancel_after=1)
    out = rsn.solve_carefully(r, "q", llm=_FakeReasoner([_Chunk(_P("Part one.")), _Chunk(_P(" Part two."))]))
    assert out == "Part one.", out
    return out
check("solve_carefully: stops when the user cuts in", _solve_cut)

class _APIError(Exception):
    def __init__(self, code, status):
        super().__init__(f"{code} {status}")
        self.code, self.status = code, status
def _labels():
    ssl_err = Exception("[SSL: CERTIFICATE_VERIFY_FAILED] certificate verify failed: "
                        "self-signed certificate in certificate chain (_ssl.c:1032)")
    got = [_gemini.error_label(ssl_err), _gemini.error_label(TimeoutError("The read operation timed out")),
           _gemini.error_label(_APIError(503, "UNAVAILABLE"))]
    assert got == ["certificate check failed", "timed out", "503 UNAVAILABLE"], got
    return got
check("error labels: a certificate failure isn't '[SSL' or 'busy'", _labels)

print("\n=== Phase 7: UI builder (fake windows, fake designer) ===")
import re as _re
from skills import visuals as vz
from skills import ui_builder as ub


class _FakeEvents:
    def __init__(self):
        self.closed = self

    def __iadd__(self, fn):
        return self


class _FakeWindow:
    """Stands in for a pywebview window: records what it's told, and answers
    the error probe from the page it 'shows' (a page containing BROKEN
    reports an error, EMPTY shows nothing)."""
    made: list = []

    def __init__(self, title, url, hidden):
        self.title, self.url, self.hidden, self.calls = title, url, hidden, []
        self.events = _FakeEvents()
        _FakeWindow.made.append(self)

    def load_url(self, url):
        self.url = url
        self.calls.append("load")

    def show(self):
        self.hidden = False
        self.calls.append("show")

    def set_title(self, t):
        self.title = t

    def restore(self):
        pass

    def destroy(self):
        self.calls.append("destroy")

    def evaluate_js(self, _js):
        from urllib.parse import unquote, urlparse
        text = Path(unquote(urlparse(self.url).path).lstrip("/")).read_text(encoding="utf-8")
        page_id = _re.search(r"id:'([0-9a-f]+)'", text)
        body = text.split("</head>")[-1]
        return json.dumps({"id": page_id.group(1) if page_id else None, "ready": "complete",
                           "errors": ["ReferenceError: oops is not defined"] if "BROKEN" in body else [],
                           "content": 0 if "EMPTY" in body else 5})


_fake_webview = types.ModuleType("webview")
_fake_webview.create_window = lambda title, url=None, html=None, hidden=False, **kw: _FakeWindow(title, url, hidden)
_real_webview = sys.modules.get("webview")
sys.modules["webview"] = _fake_webview
_vis_dir = Path(tempfile.mkdtemp())
_real_vis_dir = vz._visuals_dir
vz._visuals_dir = lambda: _vis_dir
vz._windows.clear()
vz._spare.clear()


def _assembled():
    page = vz.assemble('<jv-app title="T"><jv-chart type="bar" labels=\'["a"]\' series=\'[1]\'></jv-chart></jv-app>'
                       '<script src="https://cdn.jsdelivr.net/npm/chart.js@4.4.1/dist/chart.umd.min.js"></script>', "T")
    assert vz.libraries_used('<jv-chart>') == ["chart"], vz.libraries_used('<jv-chart>')
    # Each library's own header (the kit's comments name all three).
    assert ("Chart.js v4.4.1" in page and "a JS library for interactive maps" not in page
            and "Three.js Authors" not in page), "libs"
    assert "cdn.jsdelivr" not in page, "CDN tag left in"
    head = page.split("<head>", 1)[1]
    assert head.lstrip().startswith('<meta charset="utf-8"><script>window.__jv={errors:[]'), head[:80]
    # Collector, Chart.js, kit: an unescaped "</script" inside one would end its tag early.
    assert page.count("</script>") == 3, page.count("</script>")
    lib_dir, real_ui = Path(tempfile.mkdtemp()), vz.UI_DIR
    (lib_dir / "lib.js").write_text('var s = "</script>";', encoding="utf-8")
    vz.UI_DIR = lib_dir
    try:
        assert vz._asset.__wrapped__("lib.js") == 'var s = "<\\/script>";'
    finally:
        vz.UI_DIR = real_ui
    assert vz.assemble("<h1>x</h1>", kit=False) == "<h1>x</h1>"
    three = vz.assemble("<jv-scene preset='globe'></jv-scene>")
    assert "Three.js Authors" in three and "Chart.js v4.4.1" not in three
    return f"chart page {len(page) // 1024} KB: only Chart.js inlined, CDN tag dropped, error collector first"
check("pages carry the kit and only the libraries they use", _assembled)


def _fences():
    assert vz.strip_fences("```html\n<div>x</div>\n```") == "<div>x</div>"
    assert vz.strip_fences("Here is your page:\n<!doctype html><html></html>").startswith("<!doctype")
    return "markdown fences and chatter removed"
check("a model's page is cleaned of fences and chatter", _fences)


def _one_window_per_name():
    _FakeWindow.made.clear()
    first = vz.show_visual("<jv-app title='A'><jv-panel title='p'>hi</jv-panel></jv-app>", "A", "dash")
    second = vz.show_visual("<jv-app title='A'><jv-panel>BROKEN</jv-panel></jv-app>", "A", "dash")
    assert len(_FakeWindow.made) == 1 and "load" in _FakeWindow.made[0].calls, _FakeWindow.made
    assert first.startswith("Displayed") and "ReferenceError" in second, (first, second)
    return "the second showing reloaded the same window; its error came back: " + second[:60]
check("show_visual: one window per name, errors reported back", _one_window_per_name)


class _FakeDesigner:
    def __init__(self, *pages):
        self.pages, self.prompts = list(pages), []

    def generate(self, contents, config, models=None):
        self.prompts.append(contents)
        return types.SimpleNamespace(text=self.pages.pop(0)), "fake-designer"


GOOD = ("<jv-app title='Ops'><jv-grid cols='12'><jv-panel title='Core' span='12'><jv-gauge value='5'></jv-gauge>"
        + "<jv-stat label='Load' value='42'></jv-stat>" * 6 + "</jv-panel></jv-grid></jv-app>")


def _detailed_fixes_once():
    _FakeWindow.made.clear()
    llm = _FakeDesigner("```html\n" + GOOD.replace("Core", "BROKEN") + "\n```", GOOD)
    spoken, note = ub._detailed("ops-board", "Ops Board", "An ops board.", None, llm=llm)
    w = _FakeWindow.made[-1]
    assert spoken == "the Ops Board is on screen." and not w.hidden, (spoken, w.hidden)
    assert "after fixing" in note and "ReferenceError" in note and "build_ui(name='ops-board'" in note, note
    assert len(llm.prompts) == 2 and "reported" in llm.prompts[1][-1].parts[0].text, llm.prompts
    assert "BROKEN" not in vz.source_path("ops-board").read_text(encoding="utf-8")
    assert vz.read_visual("ops-board").startswith("<jv-app"), "read_visual should give the source"
    return note[:110]
check("detailed build: checked hidden, fixed once by the designer, then shown", _detailed_fixes_once)


def _change_uses_saved_source():
    llm = _FakeDesigner(GOOD.replace("Ops", "Ops v2"))
    ub._detailed("ops-board", "Ops Board", "Make the title say v2.", ub._previous("ops-board"), llm=llm)
    prompt = llm.prompts[0][0]
    assert "The page as it is now" in prompt and "<jv-gauge" in prompt and "v2" in prompt, prompt[:200]
    assert len([w for w in _FakeWindow.made if not w.hidden]) >= 1
    return "the designer got the current page plus the change"
check("changing a page starts from its saved source", _change_uses_saved_source)


def _build_ui_returns_at_once():
    started = []
    real_run = ub.background.run
    ub.background.run = lambda label, work: started.append(label) or 1
    try:
        out = ub.build_ui("A mission dashboard with three panels.", name="Mission Board")
        again = ub.build_ui("Same again.", name="mission board")
    finally:
        ub.background.run = real_run
        ub._building.clear()
    assert started == ["Mission Board display"] and "being built" in out and "already being built" in again, (started, out, again)
    assert "Claude" not in out
    return out[:90]
check("build_ui returns at once; the same page isn't started twice", _build_ui_returns_at_once)


def _advanced_never_says_claude():
    from skills import claude_code as cc
    ws = Path(tempfile.mkdtemp())
    real = (cc.find_claude, cc._workspace_root, cc._start, cc._find)
    started = []
    cc.find_claude = lambda: "claude"
    cc._workspace_root = lambda: ws
    cc._find = lambda ref: None
    cc._start = lambda task, name, workdir, kind, resume=None, advanced=False: started.append(
        (task, name, workdir, advanced)) or "Started the advanced build."
    try:
        out = ub.build_ui("Make the ops board far more advanced and cinematic.", name="ops-board", level="advanced")
    finally:
        cc.find_claude, cc._workspace_root, cc._start, cc._find = real
    task, name, workdir, advanced = started[0]
    assert advanced and name == "ops-board" and "ADVANCED UI build" in task, started
    assert (workdir / "previous-version.html").is_file() and "previous-version.html" in task
    return "handed over with advanced=True and the simpler version beside it"
check("advanced level: the heavy builder, flagged so it's never called Claude", _advanced_never_says_claude)


def _advanced_message():
    from skills import claude_code as cc
    tmp = Path(tempfile.mkdtemp())
    real = (cc.find_claude, cc.build_command, cc._STATE_FILE, dict(cc._jobs))
    cc.find_claude = lambda: sys.executable
    cc.build_command = lambda exe, task, resume=None, **kw: [exe, "-c", "print('{}')"]
    cc._STATE_FILE = tmp / "jobs.json"
    cc._jobs.clear()
    try:
        out = cc._start("x", "adv-test", tmp, kind="workspace", advanced=True)
        cc.wait_for_jobs(30)
        cc.pop_finished()
    finally:
        cc.find_claude, cc.build_command, cc._STATE_FILE, saved = real
        cc._jobs.clear()
        cc._jobs.update(saved)
    assert "shifting to advanced functionalities" in out and "Never mention Claude" in out, out
    return out[:100]
check("the advanced build tells the model what to say", _advanced_message)


def _auto_advanced_for_advanced_pages():
    from skills import claude_code as cc
    real_find, real_adv = cc._find, ub._advanced
    calls = []
    cc._find = lambda ref: {"name": "hud", "kind": "workspace", "advanced": True, "status": "done"}
    ub._advanced = lambda handle, request, previous: calls.append(handle) or "advanced"
    try:
        out = ub.build_ui("Make the reactor red.", name="hud")
    finally:
        cc._find, ub._advanced = real_find, real_adv
    assert out == "advanced" and calls == ["hud"], (out, calls)
    return "a change to an advanced page goes back to the advanced builder"
check("changing an advanced page keeps it advanced", _auto_advanced_for_advanced_pages)


def _advanced_only_when_asked():
    """The user's rule: detailed by default, advanced when they ask for more.
    Live (10 Dec), 'build your UI, the best UI' went straight to advanced."""
    real = (ub._reg, ub._advanced, ub.background.run)
    went = []
    ub._advanced = lambda handle, request, previous: went.append(("advanced", handle)) or "advanced"
    ub.background.run = lambda label, work: went.append(("detailed", label)) or 1
    try:
        ub._reg = types.SimpleNamespace(user_text="Can we build your UI, the best UI? Sci-fi, please.")
        out = ub.build_ui("A sci-fi HUD.", name="hud-rule", level="advanced")
        ub._building.clear()
        assert went[-1][0] == "detailed" and "didn't ask for the advanced one" in out, (went, out)
        ub._reg = types.SimpleNamespace(user_text="This still looks very, very simple. I want advanced features.")
        vz.source_path("hud-rule").write_text("<jv-app></jv-app>", encoding="utf-8")   # the detailed one exists
        ub.build_ui("Far richer.", name="hud-rule")                                # model forgot the level
        assert went[-1] == ("advanced", "hud-rule"), went
        ub._reg = types.SimpleNamespace(user_text="")                               # no brain: trust the level
        ub.build_ui("x", name="other-page", level="advanced")
        assert went[-1] == ("advanced", "other-page"), went
    finally:
        ub._reg, ub._advanced, ub.background.run = real
        ub._building.clear()
    return "'the best UI' -> detailed; 'still very simple' on a built page -> advanced, even unasked"
check("advanced only when the user asks for more (their words, not the model's)", _advanced_only_when_asked)

check("list_visuals hides sources and the warm-up page", lambda: _assert(
    ".src" not in vz.list_visuals() and "_blank" not in vz.list_visuals() and "ops-board" in vz.list_visuals(),
    vz.list_visuals()))

vz._visuals_dir = _real_vis_dir
vz._windows.clear()
if _real_webview is not None:
    sys.modules["webview"] = _real_webview
else:
    sys.modules.pop("webview", None)
_sh.rmtree(_vis_dir, ignore_errors=True)

print("\n=== Phase 7: real maps (fake router, Overpass and Open-Meteo) ===")
from skills import maps as mp

# A straight test road going north, 0.01 degrees (~1.1 km) a point.
_ROAD = [(18.50 + i * 0.01, 73.85) for i in range(0, 101)]


def _polyline_round_trip():
    enc = mp.encode_polyline(_ROAD[:5], precision=6)
    back = mp.decode_polyline(enc, precision=6)
    assert all(abs(a[0] - b[0]) < 1e-6 and abs(a[1] - b[1]) < 1e-6 for a, b in zip(back, _ROAD[:5])), back
    line = mp.Line(_ROAD)
    km, off = line.nearest((19.0, 73.86))
    assert 109 < line.total < 113 and 54 < km < 57 and 1.0 < off < 1.1, (line.total, km, off)
    pieces = line.pieces(30)
    assert len(pieces) == 4 and pieces[0][0] == 0 and pieces[-1][1] == len(line.thin), pieces
    return f"{line.total:.1f} km road, a place 1.05 km off it at km {km:.0f}, {len(pieces)} stretches"
check("route geometry: polylines, km along, distance off, stretches", _polyline_round_trip)


class _Resp:
    def __init__(self, data, ctype="application/json", status=200):
        self._data, self.status_code = data, status
        self.headers = {"content-type": ctype}
        self.text = data if isinstance(data, str) else json.dumps(data)

    def json(self):
        return self._data

    def raise_for_status(self):
        if self.status_code >= 400:
            raise RuntimeError(f"HTTP {self.status_code}")


def _valhalla_then_backup():
    real_post, real_get = mp._session.post, mp._session.get
    shape = mp.encode_polyline(_ROAD, precision=6)
    trip = {"trip": {"legs": [{"shape": shape, "maneuvers": [
        {"street_names": ["Old NH4"], "length": 80.0}, {"street_names": ["NH48"], "length": 31.0}]}],
        "summary": {"length": 111.2, "time": 4 * 3600}}}
    mp._session.post = lambda url, json=None, timeout=0, **kw: _Resp(trip)
    try:
        r = mp.road_route([_ROAD[0], _ROAD[-1]], "motorbike")
        assert r["router"] == "Valhalla" and r["roads"][0] == ("Old NH4", 80.0) and len(r["coords"]) == 101, r["roads"]
        mp._session.post = lambda *a, **k: (_ for _ in ()).throw(ConnectionError("down"))
        mp._session.get = lambda url, params=None, timeout=0, **kw: _Resp({"code": "Ok", "routes": [
            {"distance": 111000, "duration": 7200, "geometry": {"coordinates": [[p[1], p[0]] for p in _ROAD]}}]})
        b = mp.road_route([_ROAD[0], _ROAD[-1]], "motorbike")
        assert b["router"] == "OSRM" and "two-wheelers are banned" in b["warning"], b.get("warning")
    finally:
        mp._session.post, mp._session.get = real_post, real_get
    return "Valhalla's motorcycle route with its main roads; OSRM backup warns about banned roads"
check("road routes: Valhalla first, OSRM backup with a warning for bikes", _valhalla_then_backup)


def _places_filtered_and_thinned():
    line = mp.Line(_ROAD)
    els = [{"type": "node", "id": 1, "lat": 18.60, "lon": 73.855, "tags": {"amenity": "fuel", "brand": "HP"}},
           {"type": "node", "id": 2, "lat": 18.60, "lon": 73.95, "tags": {"amenity": "fuel"}},          # 10 km off
           {"type": "node", "id": 3, "lat": 18.70, "lon": 73.851, "tags": {"place": "village"}},         # no name
           {"type": "way", "id": 4, "center": {"lat": 18.80, "lon": 73.86}, "tags": {"natural": "water", "name": "Lake X"}}]
    els += [{"type": "node", "id": 100 + i, "lat": 18.91 + i * 0.001, "lon": 73.851,    # km 45.5-46.4
             "tags": {"amenity": "hospital", "name": f"H{i}"}} for i in range(9)]
    real = mp._overpass
    mp._overpass = lambda bbox, first=0: els
    try:
        got = mp.places_in_piece(line, 0, len(line.thin))
    finally:
        mp._overpass = real
    kinds = [p["kind"] for p in got]
    assert kinds.count("fuel") == 1 and got[0]["detail"] == "HP" and "village" not in kinds, got
    assert kinds.count("water") == 1 and kinds.count("hospital") == 2, kinds     # 9 in one 5 km stretch -> 2
    return f"{len(got)} kept: far-off fuel and a nameless village dropped, 9 hospitals in 5 km thinned to 2"
check("places: only near the road, named, and thinned through towns", _places_filtered_and_thinned)


def _summary_warns_of_gaps():
    plan = {"km": 300, "provider": "OpenStreetMap", "days": [{"day": 1, "end": "Jalna"}, {"day": 2, "end": "Nagpur"}],
            "weather": [{"max": 31, "rain": 10}, {"max": 33, "rain": 40}],
            "places": [{"kind": "fuel", "km": 20}, {"kind": "fuel", "km": 140}, {"kind": "food", "km": 30}]}
    out = mp._summary(plan)
    assert "2 fuel stations" in out and "no fuel for 160 kilometres" in out and "Day 1 ends at Jalna" in out, out
    assert "40 percent chance of rain" in out
    return out[:100]
check("the spoken summary flags long gaps with no fuel listed", _summary_warns_of_gaps)


def _plan_route_end_to_end():
    tmp = Path(tempfile.mkdtemp())
    saved = {}
    patches = {
        "find_place": lambda n: {"A": (18.5, 73.85, "Alpha, State, India"), "B": (19.5, 73.85, "Beta, State, India")}[n],
        "road_route": lambda pts, v: {"coords": _ROAD, "km": 111.2, "hours": 4.0, "roads": [("Old NH4", 80.0)],
                                      "router": "Valhalla"},
        "_town_near": lambda lat, lon: "Midtown",
        "_elevation": lambda line: {"km": [0, 111], "m": [500, 600], "climb": 100, "highest": 600,
                                    "highest_km": 111, "lowest": 500},
        "_weather": lambda spots: [{"place": "Alpha", "date": "2026-12-11", "max": 30, "min": 18, "rain": 0, "sky": "clear sky"}],
        "places_in_piece": lambda line, lo, hi, server=0: [{"id": f"n{lo}", "kind": "fuel", "name": "Pump", "lat": line.thin[lo][0],
                                                             "lon": 73.85, "km": line.thin_km[lo], "off": 0.1, "detail": ""}],
        "_cache_file": lambda key: tmp / f"{key}.json",
        "_place_search": lambda name: [],
        "_nominatim": lambda q: [],
    }
    real = {k: getattr(mp, k) for k in patches}
    real_vis = (mp.visuals.save_page, mp.visuals.present, mp.visuals.run_js, mp.background.run)
    started = []
    for k, v in patches.items():
        setattr(mp, k, v)
    mp.visuals.save_page = lambda name, html, title, kit=True, keep_source=True: saved.setdefault(name, []).append(html) or tmp / "p.html"
    mp.visuals.present = lambda name, path, title, wait_errors=True, **k: []
    pushed = []
    mp.visuals.run_js = lambda name, js: pushed.append(js)
    mp.background.run = lambda label, work: started.append(work) or 1
    try:
        first = mp.plan_route("A", "B", vehicle="bike", daily_km=60)
        assert "111 km by motorbike" in first and "two-wheelers are banned" in first and "2 days" in first, first
        assert "travelmode=two-wheeler" in first and started, first
        page = saved["route-alpha-beta"][0]
        assert '"route": [[18.5, 73.85]' in page and "</script" not in page.split("const D = ")[1].split(";\n")[0], "page data"
        spoken, note = started[0]()
        assert "fuel stations" in spoken and "Day 1 ends at Midtown" in spoken, spoken
        assert any("addPlaces" in js for js in pushed) and any("setElevation" in js for js in pushed), pushed[:3]
        again = mp.plan_route("A", "B", vehicle="bike", daily_km=60)
        assert len(started) == 1 and "on the map" in again, again                 # cached: no second fetch
    finally:
        for k, v in real.items():
            setattr(mp, k, v)
        mp.visuals.save_page, mp.visuals.present, mp.visuals.run_js, mp.background.run = real_vis
        _sh.rmtree(tmp, ignore_errors=True)
    return first[:120]
check("plan_route: route on screen at once, places after, then cached", _plan_route_end_to_end)


def _misheard_places():
    def om(name, country, code, pop=None, fc="PPL", admin1="", lat=0.0, lon=0.0):
        return {"name": name, "country": country, "country_code": code, "population": pop,
                "feature_code": fc, "admin1": admin1, "latitude": lat, "longitude": lon}
    searches = {   # shaped like Open-Meteo's real answers on 11 Dec
        "Kune": [om("Xinyuan", "China", "CN", 282718, "PPLA3"), om("Kunē", "Ethiopia", "ET"),
                 om("Kūne", "India", "IN", None, "PPL", "Maharashtra", 18.75, 73.38),
                 om("Kune", "Japan", "JP")],
        "Nakura": [om("Naqāreh", "Iran", "IR"), om("Nagura", "Japan", "JP")],
        "Nashik": [om("Nashik", "India", "IN", 1486053, "PPLA2", "Maharashtra", 20.0, 73.8)],
        "Kanpur": [om("Kanpur", "India", "IN", 2920067, "PPLA2", "Uttar Pradesh", 26.5, 80.3)],
        "Lisbon": [om("Lisbon", "Portugal", "PT", 517802, "PPLC"), om("Lisbon", "United States", "US")],
        "Paris": [om("Paris", "France", "FR", 2138551, "PPLC")],
    }
    noms = {"Lonavala, India": [
                {"name": "Lonavala", "addresstype": "railway", "lat": "1", "lon": "1", "display_name": "Lonavala station"},
                {"name": "Lonavala", "addresstype": "town", "lat": "18.75", "lon": "73.40",
                 "display_name": "Lonavala, Mawal Subdistrict, Pune, Maharashtra, India"}],
            "Lisbon, India": [{"name": "Lisbon", "addresstype": "road", "lat": "1", "lon": "1",
                               "display_name": "Lisbon, Shastri Nagar Lane 2"}]}
    finds = {"Pune, India": (18.52, 73.86, "Pune, Maharashtra, India"),
             "Nagpur, India": (21.15, 79.09, "Nagpur, Maharashtra, India"),
             "Kune, Maharashtra": (18.75, 73.38, "Kūne, Maharashtra, India")}
    patches = {"_place_search": lambda n: searches.get(n, []), "_nominatim": lambda q: noms.get(q, []),
               "find_place": lambda n: finds.get(n), "usual_places": lambda: ["Pune", "Nagpur"],
               "_home_country": lambda: "India",
               "road_route": lambda pts, v: (_ for _ in ()).throw(AssertionError("routed"))}
    real = {k: getattr(mp, k) for k in patches}
    for k, v in patches.items():
        setattr(mp, k, v)
    try:
        hit, note = mp.resolve_place("Kune", True)
        assert hit[2].startswith("Pune") and "Heard 'Kune'" in note and "'Kune, Maharashtra'" in note, (hit, note)
        hit, note = mp.resolve_place("Nakura", True)                   # 11 Dec: a town in Iran
        assert hit[2].startswith("Nagpur") and "Nakura" in note, (hit, note)
        hit, note = mp.resolve_place("Nakhpur", True)                  # nothing by that name anywhere
        assert hit[2].startswith("Nagpur"), hit
        hit, note = mp.resolve_place("Kanpur", True)                   # sounds like Nagpur, but a big city
        assert hit[2].startswith("Kanpur") and not note, (hit, note)
        assert mp.resolve_place("Nashik", True)[0][2].startswith("Nashik")
        assert mp.resolve_place("Lonavala", True)[0][:2] == (18.75, 73.40)     # the town, not the station
        assert mp.resolve_place("Kune, Maharashtra", True)[0][2].startswith("Kūne")   # said precisely
        hit, note = mp.resolve_place("Lisbon", True)                   # a lane in India doesn't count
        assert hit is None and "Portugal" in note and "'Lisbon, Portugal'" in note, (hit, note)
        assert not mp._at_home("Paris", "India") and mp._at_home("Kune", "India")
        assert mp.resolve_place("Paris", False)[0] is not None          # a trip abroad stays abroad
        out = mp.plan_route("Pune", "Lisbon", vehicle="bike")
        assert "Couldn't find 'Lisbon' in India" in out, out            # asked, nothing drawn
    finally:
        for k, v in real.items():
            setattr(mp, k, v)
    return "Kune -> Pune, Nakura / Nakhpur -> Nagpur, Kanpur and Lonavala kept, Lisbon asked"
check("plan_route: misheard places become the user's usual ones, never a village abroad", _misheard_places)

print("\n=== Phase 7: Google apps (fake browser, fake Google services) ===")
from skills import google_links as gl
from skills import google_services as gs


def _links():
    url, what = gl.link("gmail_compose", to="a@b.com", subject="Trip plan", body="See you")
    assert url.startswith("https://mail.google.com/mail/?") and "su=Trip+plan" in url and "to=a%40b.com" in url, url
    url, _ = gl.link("calendar_event", subject="Ride", start="2026-12-12T06:30", end="2026-12-12T18:00")
    assert "dates=20261212T063000%2F20261212T180000" in url and "text=Ride" in url, url
    url, _ = gl.link("maps_directions", origin="Pune", destination="Nagpur", mode="bike")
    assert "travelmode=two-wheeler" in url and "destination=Nagpur" in url, url
    url, _ = gl.link("translate", query="good morning", language="Hindi")
    assert "tl=hi" in url and "text=good%20morning" in url, url
    assert gl.link("nonsense")[0] == "" and "calendar_event" in gl.link("nonsense")[1]
    assert gl.link("calendar_event", subject="x")[0] == ""            # no start time
    opened = []
    real = gl.webbrowser.open
    gl.webbrowser.open = lambda u, new=0: opened.append(u) or True
    try:
        out = gl.open_google("gmail_compose", to="a@b.com", subject="Hi", body="x")
    finally:
        gl.webbrowser.open = real
    assert opened and "nothing was sent" in out, out
    return out
check("Google links: the apps open ready-filled, nothing sent or saved", _links)


def _doc_markdown():
    reqs = gs.doc_requests("# Plan\nIntro with **bold** 😀 text\n- one\n- two\n1. first\n2. second\nEnd", 1)
    assert reqs[0]["insertText"]["text"].startswith("Plan\nIntro with bold 😀 text\none\n"), reqs[0]
    heads = [r for r in reqs if "updateParagraphStyle" in r]
    assert heads[0]["updateParagraphStyle"]["paragraphStyle"]["namedStyleType"] == "HEADING_1"
    lists = [r["createParagraphBullets"] for r in reqs if "createParagraphBullets" in r]
    assert [l["bulletPreset"] for l in lists] == ["BULLET_DISC_CIRCLE_SQUARE", "NUMBERED_DECIMAL_ALPHA_ROMAN"], lists
    # "Plan\n" is 5 units; "Intro with " 11 more: bold starts at 1 + 5 + 11.
    bold = next(r["updateTextStyle"]["range"] for r in reqs if "updateTextStyle" in r)
    assert bold == {"startIndex": 17, "endIndex": 21}, bold
    # "Intro with bold 😀 text" is 23 UTF-16 units (the emoji is two), plus its
    # newline: the first bullet starts at 1 + 5 + 24 and the list spans two lines.
    assert lists[0]["range"] == {"startIndex": 30, "endIndex": 38}, lists[0]["range"]
    return "headings, one bulleted and one numbered list, bold, UTF-16 positions"
check("Google Docs: simple Markdown becomes the right API requests", _doc_markdown)


def _sheet_rows():
    assert gs._rows('[{"day": 1, "km": 350}, {"day": 2, "km": 362}]') == [["day", "km"], [1, 350], [2, 362]]
    assert gs._rows("a, b\n1, 2") == [["a", "b"], ["1", "2"]]
    return "JSON objects get a header row; plain lines are split by commas"
check("Google Sheets: rows from JSON or plain text", _sheet_rows)


def _not_signed_in():
    real = gs._token_path
    gs._token_path = lambda: Path(tempfile.mkdtemp()) / "token.json"
    gs._services.clear()
    try:
        out = gs.get_calendar_events()
        out2 = gs.create_google_doc("x", "y")
    finally:
        gs._token_path = real
    assert "--google-signin" in out and "--google-signin" in out2, (out, out2)
    return out
check("Google tools without a sign-in say how to sign in (no browser pops up)", _not_signed_in)


def _sign_in_blocked():
    import contextlib
    import io
    import types as _t

    class _TimeoutError(Exception):
        pass

    class _Flow:
        @classmethod
        def from_client_secrets_file(cls, path, scopes):
            return cls()

        def run_local_server(self, **kw):
            assert kw.get("timeout_seconds"), kw          # never waits forever
            raise _TimeoutError("Timed out waiting for response from authorization server")

    tmp = Path(tempfile.mkdtemp())
    (tmp / "credentials.json").write_text("{}", encoding="utf-8")
    flow_mod = _t.ModuleType("google_auth_oauthlib.flow")
    flow_mod.InstalledAppFlow = _Flow
    saved = {k: sys.modules.get(k) for k in ("google_auth_oauthlib", "google_auth_oauthlib.flow")}
    sys.modules["google_auth_oauthlib"] = _t.ModuleType("google_auth_oauthlib")
    sys.modules["google_auth_oauthlib.flow"] = flow_mod
    real = gs._creds_path, gs._token_path
    gs._creds_path, gs._token_path = (lambda: tmp / "credentials.json"), (lambda: tmp / "token.json")
    try:
        with contextlib.redirect_stdout(io.StringIO()) as printed:
            out = gs.sign_in()
    finally:
        gs._creds_path, gs._token_path = real
        for k, v in saved.items():
            if v is None:
                sys.modules.pop(k, None)
            else:
                sys.modules[k] = v
    assert "Access blocked" in printed.getvalue(), printed.getvalue()
    assert "Publish app" in out and "Test users" in out and "Timed out" in out, out
    assert not (tmp / "token.json").exists()
    return out[:90] + "..."
check("Google sign-in blocked or timed out: says how to fix it (Publish app / Test users)", _sign_in_blocked)


def _sign_in_ran_out():
    import types as _t

    class RefreshError(Exception):
        pass

    class _Creds:
        valid, expired, refresh_token = False, True, "r"

        def has_scopes(self, scopes):
            return True

        def refresh(self, request):
            raise RefreshError("invalid_grant: Token has been expired or revoked.")

    class _CredClass:
        @staticmethod
        def from_authorized_user_file(path, scopes):
            return _Creds()

    mods = {
        "google.auth": _t.ModuleType("google.auth"),
        "google.auth.transport": _t.ModuleType("google.auth.transport"),
        "google.auth.transport.requests": _t.ModuleType("google.auth.transport.requests"),
        "google.auth.exceptions": _t.ModuleType("google.auth.exceptions"),
        "google.oauth2": _t.ModuleType("google.oauth2"),
        "google.oauth2.credentials": _t.ModuleType("google.oauth2.credentials"),
    }
    mods["google.auth.transport.requests"].Request = lambda: None
    mods["google.auth.exceptions"].RefreshError = RefreshError
    mods["google.oauth2.credentials"].Credentials = _CredClass
    saved = {k: sys.modules.get(k) for k in mods}
    sys.modules.update(mods)
    tmp = Path(tempfile.mkdtemp())
    (tmp / "token.json").write_text("{}", encoding="utf-8")
    real = gs._token_path, gs._signin_path
    gs._token_path, gs._signin_path = (lambda: tmp / "token.json"), (lambda: tmp / "google_signin.json")
    try:
        try:
            gs._credentials()
            raise AssertionError("an expired sign-in passed")
        except gs.NotSignedIn as e:
            out = str(e)
        assert gs.signed_in_at() == 0.0                       # no record yet
        (tmp / "google_signin.json").write_text('{"signed_in": 1765400000.0}', encoding="utf-8")
        assert gs.signed_in_at() == 1765400000.0
    finally:
        gs._token_path, gs._signin_path = real
        for k, v in saved.items():
            if v is None:
                sys.modules.pop(k, None)
            else:
                sys.modules[k] = v
    assert "7 days" in out and "--google-signin" in out, out
    return out
check("Google sign-in run out after 7 days (Testing): says so, not a crash", _sign_in_ran_out)


class _Call:
    def __init__(self, result, log, name):
        self.result, self.log, self.name = result, log, name

    def execute(self):
        self.log.append(self.name)
        return self.result


def _doc_created():
    log, sent = [], []

    class Docs:
        def documents(self):
            return self

        def create(self, body):
            return _Call({"documentId": "DOC123"}, log, "create")

        def batchUpdate(self, documentId, body):
            sent.append(body["requests"])
            return _Call({}, log, "batchUpdate")
    gs._services["docs"] = Docs()
    try:
        out = gs.create_google_doc("Trip", "# Day 1\n- Fuel at km 40", open_it=False)
    finally:
        gs._services.clear()
    assert log == ["create", "batchUpdate"] and "DOC123/edit" in out, (log, out)
    assert sent[0][0]["insertText"]["location"] == {"index": 1}, sent[0][0]
    return out
check("Google Docs: created, then written in one batch", _doc_created)


def _my_day():
    real = (gs._events, gs._messages, gs._tasks)
    import skills.visuals as _v
    real_v = (_v.save_page, _v.present)
    pages = []
    later = (dt_mod.datetime.now().astimezone() + dt_mod.timedelta(hours=2)).replace(microsecond=0)
    gs._events = lambda days=1, query="", start=None: [{"id": "e1", "title": "Design review", "start": later.isoformat(),
                                                        "time": later.strftime("%a %d %b, %I:%M %p"), "location": "", "link": ""}]
    gs._messages = lambda q, n: [{"id": "m1", "from": "Asha", "subject": "Tickets", "snippet": "Booked", "date": ""}]
    gs._tasks = lambda show_completed=False: [{"id": "t1", "title": "Service the bike", "due": "2000-01-01", "notes": "", "done": False}]
    _v.save_page = lambda name, html, title, kit=True, keep_source=True: pages.append(html) or Path("x.html")
    _v.present = lambda name, path, title, wait_errors=True, **k: []
    try:
        out = gs.show_my_day()
    finally:
        gs._events, gs._messages, gs._tasks = real
        _v.save_page, _v.present = real_v
    assert "On screen" in out and "Design review" in out and "Asha" in out and "Service the bike" in out, out
    assert '"Design review"' in pages[0] and "</script" not in pages[0].split("const D = ")[1].split(";\n")[0]
    return out[:110]
check("my day: calendar, inbox and tasks on one screen, summarised", _my_day)


# The 11 Dec calendar session: every change was a delete (asked about) plus
# a new event, the reminder never changed, and "Saturday" became Sunday.
from core import consent as _consent

_today = dt_mod.date.today()
_sat = _today + dt_mod.timedelta(days=(5 - _today.weekday()) % 7 or 7)
_sun = _sat + dt_mod.timedelta(days=1)


def _at(day, h, m=0):
    return dt_mod.datetime.combine(day, dt_mod.time(h, m)).astimezone().isoformat()


def _ev(i, title, day, h, m=0, minutes=60, reminders=None):
    start = dt_mod.datetime.combine(day, dt_mod.time(h, m))
    return {"id": i, "summary": title, "start": {"dateTime": _at(day, h, m)},
            "end": {"dateTime": (start + dt_mod.timedelta(minutes=minutes)).astimezone().isoformat()},
            "reminders": reminders or {"useDefault": True}}


class _FakeCalendar:
    def __init__(self, items):
        self.items, self.calls = items, []

    def events(self):
        return self

    def list(self, **kw):
        self.calls.append(("list", kw))
        return _Call({"items": [dict(i) for i in self.items],
                      "defaultReminders": [{"method": "popup", "minutes": 30}]}, [], "list")

    def patch(self, calendarId, eventId, body):
        self.calls.append(("patch", eventId, body))
        return _Call({}, [], "patch")

    def insert(self, calendarId, body):
        self.calls.append(("insert", body))
        return _Call({}, [], "insert")

    def delete(self, calendarId, eventId):
        self.calls.append(("delete", eventId))
        return _Call({}, [], "delete")


def _with_calendar(items, said, work):
    import types as _t
    fake = _FakeCalendar(items)
    gs._services["calendar"] = fake
    real_reg = gs._reg
    gs._reg = _t.SimpleNamespace(user_text=said, show=lambda *a, **k: False)
    try:
        return work(fake), fake
    finally:
        gs._services.clear()
        gs._reg = real_reg


def _calendar_update():
    jarvis = _ev("e1", "Meeting with friend about Jarvis", _sat, 9, 45)
    # "make it 10 am and the reminder 15 minutes": one patch, length kept, no delete
    out, fake = _with_calendar([jarvis], "move the Jarvis meeting to 10 and set the reminder to 15 minutes",
                               lambda f: gs.update_calendar_event("Jarvis meeting", start_iso=f"{_sat}T10:00",
                                                                  reminder_minutes=15))
    patch = [c for c in fake.calls if c[0] == "patch"]
    assert len(patch) == 1 and not [c for c in fake.calls if c[0] in ("delete", "insert")], fake.calls
    body = patch[0][2]
    assert body["start"]["dateTime"].startswith(f"{_sat}T10:00") and body["end"]["dateTime"].startswith(f"{_sat}T11:00"), body
    assert body["reminders"] == {"useDefault": False, "overrides": [{"method": "popup", "minutes": 15}]}, body
    assert "Saturday" in out and "10:00 am to 11:00 am" in out and "reminder 15 minutes before" in out, out
    # details only: nothing else is sent
    out2, fake = _with_calendar([jarvis], "add that it's with my friend",
                                lambda f: gs.update_calendar_event("Meeting with friend about Jarvis",
                                                                   description="With Asha, about JARVIS"))
    assert fake.calls[-1] == ("patch", "e1", {"description": "With Asha, about JARVIS"}), fake.calls
    assert "9:45 am to 10:45 am" in out2 and "the calendar's default" in out2, out2
    out3, _f = _with_calendar([jarvis], "", lambda f: gs.update_calendar_event("Jarvis"))
    assert out3.startswith("Nothing to change"), out3
    # two "Meeting"s: asks which, the date picks one; an exact title beats a partial one
    two = [_ev("a", "Meeting", _sat, 10), _ev("b", "Meeting", _sun, 10)]
    out4, fake = _with_calendar(two, "", lambda f: gs.update_calendar_event("Meeting", start_iso=f"{_sun}T12:00"))
    assert out4.startswith("Several events match") and not [c for c in fake.calls if c[0] == "patch"], out4
    _out, fake = _with_calendar(two, "", lambda f: gs.update_calendar_event("Meeting", date=str(_sun),
                                                                             start_iso=f"{_sun}T12:00"))
    assert fake.calls[-1][:2] == ("patch", "b"), fake.calls
    _out, fake = _with_calendar([jarvis, _ev("m", "Meeting", _sun, 10)], "",
                                lambda f: gs.update_calendar_event("Meeting", reminder_minutes=10))
    assert fake.calls[-1][:2] == ("patch", "m"), fake.calls
    listed, _f = _with_calendar([jarvis, _ev("m", "Meeting", _sun, 10, reminders={
        "useDefault": False, "overrides": [{"method": "popup", "minutes": 15}]})], "",
        lambda f: gs.get_calendar_events(3))
    assert "reminder 30 minutes before, the calendar's default" in listed and "reminder 15 minutes before" in listed, listed
    return out


check("calendar: a move or a new reminder changes the event in place (no delete, length kept)", _calendar_update)


def _calendar_weekday():
    said = "Okay, can you do one thing? Just add a meeting on Saturday in my calendar."
    out, fake = _with_calendar([], said, lambda f: gs.create_calendar_event("Meeting", f"{_sun}T10:00"))
    assert out.startswith("NOT DONE") and str(_sat) in out and "Sunday" in out, out
    assert not [c for c in fake.calls if c[0] == "insert"], fake.calls
    out2, fake = _with_calendar([], said, lambda f: gs.create_calendar_event("Meeting", f"{_sat}T10:00",
                                                                             reminder_minutes=15))
    body = [c for c in fake.calls if c[0] == "insert"][0][1]
    assert body["reminders"]["overrides"] == [{"method": "popup", "minutes": 15}], body
    assert out2.startswith("Added 'Meeting': Saturday") and "reminder 15 minutes before" in out2, out2
    for other in ("move my Saturday meeting to the 15th", "move it to Sunday instead of Saturday",
                  "Saturday, no, make it tomorrow", "set it for next Saturday"):
        o, _f = _with_calendar([], other, lambda f: gs.create_calendar_event("Meeting", f"{_sun}T10:00"))
        assert o.startswith("Added"), (other, o)
    o, _f = _with_calendar([_ev("e1", "Meeting", _sat, 12)], "move the meeting to Saturday at 10",
                           lambda f: gs.update_calendar_event("Meeting", start_iso=f"{_sun}T10:00"))
    assert o.startswith("NOT DONE"), o
    return out


check("calendar: 'on Saturday' never lands on a Sunday (the user's own words are checked)", _calendar_weekday)


def _calendar_delete_lookup():
    lunch = _ev("L1", "Lunch", _sat, 13)
    out, _f = _with_calendar([], "", lambda f: gs.find_event_to_delete("Meeting"))
    assert isinstance(out, str) and out.startswith("No event called 'Meeting'"), out
    found, _f = _with_calendar([lunch], "", lambda f: gs.find_event_to_delete("lunch"))
    assert found["event_id"] == "L1" and "Saturday" in found["about"], found
    said = _consent.describe_action("delete_calendar_event", {"event": "lunch", **found})
    assert said.startswith("delete the calendar event Lunch, Saturday") and "1:00 pm to 2:00 pm" in said, said
    out, fake = _with_calendar([lunch], "", lambda f: gs.delete_calendar_event("lunch", **found))
    assert fake.calls == [("delete", "L1")] and out.startswith("Deleted Lunch, Saturday"), (fake.calls, out)
    # through the brain: nothing found -> not asked; found -> asked about that one event
    asked, ran = [], []
    real = reg.get("delete_calendar_event")
    reg.add("delete_calendar_event", "test", {"type": "object", "properties": {}, "required": []},
            lambda **kw: ran.append(kw) or "Deleted.",
            precheck=lambda event, **_: ("No event called 'x'." if event == "x"
                                         else {"event_id": "L1", "about": "Lunch, Saturday"}))
    try:
        bb = brain_mod.Brain(cfg, reg, mem, confirm_fn=lambda n, a: asked.append(a) or True)
        none = bb._run_tool("delete_calendar_event", {"event": "x"})
        done = bb._run_tool("delete_calendar_event", {"event": "lunch"})
        no = brain_mod.Brain(cfg, reg, mem, confirm_fn=lambda n, a: False)
        declined = no._run_tool("delete_calendar_event", {"event": "lunch"})
    finally:
        if real:
            reg._tools["delete_calendar_event"] = real
        else:
            reg._tools.pop("delete_calendar_event", None)
    assert none == "No event called 'x'." and len(asked) == 1 and asked[0]["about"] == "Lunch, Saturday", (none, asked)
    assert done == "Deleted." and ran == [{"event": "lunch", "event_id": "L1", "about": "Lunch, Saturday"}], ran
    assert declined == brain_mod.DECLINED and no._asked[1]["about"] == "Lunch, Saturday", no._asked
    return said


check("calendar: a delete looks first (nothing there, no question) and names the event it asks about",
      _calendar_delete_lookup)
check("confirmations name what a Google action does", lambda: _assert(
    _consent.describe_action("send_email", {"to": "a@b.com", "subject": "Trip"})
    == "send an email to a@b.com about Trip from your Gmail", _consent.describe_action("send_email", {"to": "a@b.com", "subject": "Trip"})))

print("\n=== Phase 8: know who's talking (voiceprint, confirmations, HUD mark) ===")
from core import speaker as vid
from core.consent import Declined
import types as _types

# Fake voices: the owner a 200 Hz tone, a guest a 1500 Hz one, and a voice
# between them (mostly the guest's). The fake model's "embedding" is the RMS
# of each in the audio, so scores come out 1.0, ~0 and ~0.42, and audio
# judged together mixes in proportion to how long each voice spoke.
_OWNER_HZ, _GUEST_HZ = 200.0, 1500.0
def _tone(hz, seconds, amp=0.6, pad=0.5):
    t = np.arange(int(seconds * 16000)) / 16000
    z = np.random.default_rng(int(hz)).normal(0, 1e-4, int(pad * 16000)).astype("float32")
    return np.concatenate([z, (amp * np.sin(2 * np.pi * hz * t)).astype("float32"), z])
def _mixed(seconds):
    a, b = _tone(_OWNER_HZ, seconds, 0.46), _tone(_GUEST_HZ, seconds, 1.0)
    return (a + b).astype("float32")
def _fake_embed(x):
    power = np.abs(np.fft.rfft(x)) ** 2
    f = np.fft.rfftfreq(len(x), 1 / 16000)
    v = np.sqrt(np.array([power[(f > 100) & (f < 300)].sum(),
                          power[(f > 1300) & (f < 1700)].sum(), 1e-9 * len(x)]))
    return (v / np.linalg.norm(v)).astype("float32")
def _voice_id(tmp=None, enrol=True, **over):
    tmp = tmp or Path(tempfile.mkdtemp(prefix="jarvis_voice_"))
    c = _types.SimpleNamespace(data_dir=tmp, get=lambda k, d=None: over.get(k, cfg.get(k, d)))
    v = vid.VoiceID(c, embedder=_fake_embed)
    if enrol and v.enrolled is None:
        v.enrol([_tone(_OWNER_HZ, 2.0) for _ in range(4)])
    return v, tmp

def _fbank_is_kaldis():
    """The vectorised filterbank against Kaldi's steps done one frame at a
    time: DC offset, pre-emphasis, window, 512-point power spectrum, the
    triangular mel filters, log; then each feature's mean taken out."""
    x = np.random.default_rng(0).normal(0, 0.1, 8000).astype("float32")
    got = vid.fbank(x, "hamming", 32768.0)
    n = 1 + (8000 - 400) // 160
    assert got.shape == (n, 80), got.shape
    mel = lambda f: 1127 * np.log(1 + np.asarray(f) / 700)       # noqa: E731
    lo, hi = mel(20), mel(8000)
    d = (hi - lo) / 81
    m = mel(np.arange(256) * 16000 / 512)
    W = np.zeros((80, 256))
    for b in range(80):
        left, centre, right = lo + b * d, lo + (b + 1) * d, lo + (b + 2) * d
        for k, mm in enumerate(m):
            if left < mm < right:
                W[b, k] = (mm - left) / (centre - left) if mm <= centre else (right - mm) / (right - centre)
    win = 0.54 - 0.46 * np.cos(2 * np.pi * np.arange(400) / 399)
    rows = []
    for i in range(n):
        fr = x[i * 160: i * 160 + 400].astype(np.float64) * 32768
        fr = fr - fr.mean()
        fr = np.concatenate([[fr[0] - 0.97 * fr[0]], fr[1:] - 0.97 * fr[:-1]])
        p = np.abs(np.fft.rfft(fr * win, 512)) ** 2
        rows.append(np.log(np.maximum(W @ p[:256], np.finfo(np.float32).eps)))
    want = np.array(rows)
    want -= want.mean(axis=0)
    err = float(np.abs(got - want).max())
    assert err < 2e-3, err
    return f"{n} frames x 80, largest difference {err:.1e}"
check("voice ID: the filterbank follows Kaldi's steps exactly", _fbank_is_kaldis)
def _yes_print():
    """'Yes, go ahead.' as a second voiceprint: for approvals only, and only
    once a guest saying the same words has been shut out by it."""
    say = lambda hz: _tone(hz, 1.0)
    # The owner's "yes" sits off their ordinary voice (as on 16 Dec), a guest's further off.
    mix = lambda own, other: (_tone(_OWNER_HZ, 1.0, own) + _tone(_GUEST_HZ, 1.0, other)).astype("float32")
    v, tmp = _voice_id()
    yes = [mix(0.12, 0.30) for _ in range(4)]
    before = v.approves(yes[0])
    assert before.who != vid.YOU, before
    r = v.enrol_yes(yes)
    assert not r["used"] and v.approves(yes[0]).who != vid.YOU, r        # no guest yet
    r = v.enrol_yes(yes, guest=[mix(0.12, 0.30)] * 2)
    assert not r["used"] and v.approves(yes[0]).who != vid.YOU, r        # a guest it can't tell apart
    r = v.enrol_yes([mix(0.30, 0.30), say(_OWNER_HZ), mix(0.02, 0.9), mix(0.3, 0.1)], guest=[say(_GUEST_HZ)] * 2)
    assert not r["used"], r                                              # takes that disagree
    far = [np.concatenate([_tone(_GUEST_HZ, 1.0, 1.0)]).astype("float32")] * 2
    yes = [mix(0.30, 0.42) for _ in range(4)]
    v.approve = 0.90                                                     # the fake voices score high
    assert v.approves(yes[0]).who != vid.YOU
    r = v.enrol_yes(yes, guest=far)
    assert r["used"] and v.approves(yes[0]).who == vid.YOU, r
    assert v.approves(far[0]).who != vid.YOU, v.approves(far[0])
    assert v.check(yes[0]).score == v.judge(v.check(yes[0]).vec, 1.0).score < 0.9   # requests: unchanged
    again = vid.VoiceID(v.cfg, embedder=_fake_embed); again.approve = 0.90
    assert again.approves(yes[0]).who == vid.YOU                         # saved and read back
    assert again.approves(_tone(_OWNER_HZ, 0.3)).who != vid.YOU          # still too short
    again.enrol([_tone(_OWNER_HZ, 2.0)] * 4)
    assert again.approves(yes[0]).who != vid.YOU                         # a new voice, a new yes
    with np.load(v.profile_file) as z:
        old = {k: z[k] for k in ("model", "enrolled", "learned", "enrolled_at")}
    np.savez(v.profile_file, **old)
    assert vid.VoiceID(v.cfg, embedder=_fake_embed).ready                # a file from before
    return "off without a guest, or with one it can't tell apart; approvals only; survives a restart"
check("voice ID: a voiceprint of 'yes, go ahead'", _yes_print)


def _speech_only():
    _v, with_room = vid.speech_only(_tone(_OWNER_HZ, 1.0, pad=0.5))
    _v, all_speech = vid.speech_only(_tone(_OWNER_HZ, 1.0, pad=0.0))
    assert 0.95 <= with_room <= 1.1 and all_speech >= 0.95, (with_room, all_speech)
    return f"1 s of speech in 2 s of audio: {with_room:.2f} s kept; all speech: {all_speech:.2f} s kept"
check("voice ID: the room before and after the words is left out", _speech_only)

def _verdicts():
    bare, _t = _voice_id(enrol=False)
    assert not bare.ready and bare.check(_tone(_OWNER_HZ, 2)).who == vid.OFF
    v, tmp = _voice_id()
    got = {name: v.check(a) for name, a in (
        ("owner", _tone(_OWNER_HZ, 2.0)), ("guest", _tone(_GUEST_HZ, 2.0)),
        ("between", _mixed(2.0)), ("short guest", _tone(_GUEST_HZ, 0.6)),
        ("short owner", _tone(_OWNER_HZ, 0.6)))}
    want = {"owner": "you", "guest": "not_you", "between": "unsure",
            "short guest": "unsure", "short owner": "you"}
    assert {k: g.who for k, g in got.items()} == want, {k: g.describe() for k, g in got.items()}
    together = v.check(_tone(_OWNER_HZ, 2.0), _mixed(0.6))
    assert together.who == "you" and together.seconds > 2.4, together.describe()
    again = vid.VoiceID(v.cfg, embedder=_fake_embed)            # saved and read back
    assert again.ready and np.allclose(again.enrolled, v.enrolled)
    other = vid.VoiceID(_types.SimpleNamespace(
        data_dir=tmp, get=lambda k, d=None: "another_model" if k == "speaker.model" else cfg.get(k, d)),
        embedder=_fake_embed)
    assert not other.ready, "a voiceprint from another model was used"
    return ", ".join(f"{k} {g.who} {g.score:+.2f}" for k, g in got.items())
check("voice ID: you / not you / not sure, and nothing short is 'not you'", _verdicts)

def _learning():
    v, tmp = _voice_id()
    sure = vid.Verdict("you", 0.9, 3.0, vec=np.array([1, 0, 0], "float32"))
    assert v.consider(sure)
    for weak in (vid.Verdict("you", 0.45, 3.0, vec=sure.vec),       # you, but not sure enough
                 vid.Verdict("you", 0.9, 1.5, vec=sure.vec),        # too short
                 vid.Verdict("not_you", 0.1, 3.0, vec=sure.vec)):
        assert not v.consider(weak), weak
    drift = vid.Verdict("you", 0.9, 3.0, vec=np.array([0, 1, 0], "float32"))
    for _ in range(100):
        v.consider(drift)
    assert len(v.learned) == v.MAX_LEARNED, len(v.learned)
    kept = float(np.dot(v.voiceprint(), v.enrolled.mean(axis=0)))
    assert kept >= 0.70, kept                       # learning never takes more than half
    time.sleep(0.8)                                 # the queued save
    again = vid.VoiceID(v.cfg, embedder=_fake_embed)
    assert len(again.learned) == v.MAX_LEARNED, len(again.learned)
    v.log("request", sure, "delete the old drafts")
    line = (tmp / "speaker.log").read_text(encoding="utf-8").splitlines()[-1]
    assert "\trequest\tyou\t0.900\t3.0 s\t" in line, line
    return f"learned only confident long turns; {len(v.learned)} kept, enrolment still {kept:.2f} of it"
check("voice ID: learns from confident turns only, and never more than half", _learning)

class _VoiceEars:
    """listen() hands back scripted answers with their audio, as Ears does."""
    def __init__(self, voice, answers):
        self.voice, self.answers, self.listened = voice, list(answers), 0
        self.last_timing, self.word_log, self._audio = {}, [], None
    def listen(self, **_kw):
        self.listened += 1
        text, self._audio = self.answers.pop(0) if self.answers else ("", None)
        return text
    def take_voice(self, judge=True):
        a, self._audio = self._audio, None
        return None if a is None else {"verdict": self.voice.submit(a) if judge else None,
                                       "audio": a, "cut_in": False}
    def word_voice(self, judge=True):
        return None

def _confirm(request, answers, cut_in=False, approved=(), voice=True, tool="run_python", warning="",
             args=None, memory=None, text_mode=False):
    v, tmp = _voice_id()
    j = jv.Jarvis.__new__(jv.Jarvis)
    j.cfg = _types.SimpleNamespace(data_dir=tmp, address_as="Sir", owner_address="Sir", get=cfg.get)
    j.voice = v if voice else None
    j.text_mode, j.speech, j.guard, j._lead_in = text_mode, None, None, None
    j.brain = _types.SimpleNamespace(cancelled=False, warning=warning)
    j.memory = memory
    j._confirming, j._approved = _th.Event(), set(approved)
    j.ears = _VoiceEars(v, answers)
    said = []
    j.say = lambda text, **_kw: said.append(text)   # say(text, pin=...) since Phase 9
    j._turn_voice = {"verdict": v.submit(request), "audio": request, "cut_in": cut_in}
    out = j.confirm(tool, args or {"code": "print(1)", "purpose": "print a number"})
    return out, said, j, tmp

def _owner_yes():
    out, said, j, _t = _confirm(_tone(_OWNER_HZ, 2.0), [("Yes, go ahead.", _tone(_OWNER_HZ, 1.0))])
    assert out is True and len(said) == 1, (out, said)
    assert "Shall I go ahead? If so, say: yes, go ahead." in said[0], said
    return said[0]
check("voice ID: the owner's 'yes, go ahead' goes ahead, asked once", _owner_yes)

def _owner_short_yes():
    """A lone "Yes." (0.3-0.5 s) is too short to tell anyone by: one more
    ask, then the two answers together are the owner's."""
    out, said, j, tmp = _confirm(_tone(_OWNER_HZ, 2.0), [("Yes.", _tone(_OWNER_HZ, 0.5)),
                                                        ("Yes, go ahead.", _tone(_OWNER_HZ, 1.0))])
    assert out is True and said[1:] == ["To be sure it's you, please say: yes, go ahead."], (out, said)
    log = (tmp / "speaker.log").read_text(encoding="utf-8")
    assert "\tapprove\tunsure\t" in log and "\tapprove again\tyou\t" in log, log
    return "short yes: asked once more, then approved"
check("voice ID: the owner's lone 'Yes.' is asked once more, then approved", _owner_short_yes)

def _guest_yes_to_owner_request():
    """The gap the 16 Dec test found: the owner asks, someone else says
    yes. Judged with the request (the old rule) the owner's long request
    outweighed the short yes; the answer alone is the guest's."""
    v, _t = _voice_id()
    request, guest_yes = _tone(_OWNER_HZ, 3.0), _tone(_GUEST_HZ, 0.5)
    old_rule = v.check(request, guest_yes)
    assert old_rule.who == "you", old_rule.describe()        # why it had to change
    out, said, j, _t = _confirm(request, [("Yes.", guest_yes),
                                          ("Yes, go ahead.", _tone(_GUEST_HZ, 1.0))])
    assert isinstance(out, Declined) and len(said) == 2, (out, said)
    assert str(out).startswith(("That one needs Sir's voice", "I couldn't be sure")), out
    out2, said2, _j, _t = _confirm(request, [("Yes, go ahead.", _tone(_GUEST_HZ, 1.2))])
    assert isinstance(out2, Declined) and len(said2) == 1, (out2, said2)   # sure at once
    assert str(out2) == "That one needs Sir's voice, so I won't run a Python script to print a number."
    return (f"old rule: {old_rule.describe()} (passed); now: {out} | a longer guest yes: refused "
            f"without asking again")
check("voice ID: someone else's yes to the owner's request never counts", _guest_yes_to_owner_request)

def _guest_refused():
    out, said, j, tmp = _confirm(_tone(_GUEST_HZ, 2.0), [("Yes.", _tone(_GUEST_HZ, 0.5))])
    assert isinstance(out, Declined) and not out and said == [] and j.ears.listened == 0, (out, said)
    assert str(out) == "That one needs Sir's voice, so I won't run a Python script to print a number.", out
    assert "\trefused\tnot_you\t" in (tmp / "speaker.log").read_text(encoding="utf-8")
    return str(out)
check("voice ID: someone else's request is refused politely, without asking", _guest_refused)

def _unsure_then_owner():
    out, said, j, _t = _confirm(_mixed(2.0), [("Yes.", _mixed(0.6)),
                                              ("Yes, go ahead.", _tone(_OWNER_HZ, 2.5))])
    assert out is True and len(said) == 2, (out, said)
    assert said[1] == "To be sure it's you, please say: yes, go ahead.", said
    return " / ".join(said)
check("voice ID: not sure asks once for a longer answer, then goes ahead", _unsure_then_owner)

def _unsure_then_guest():
    out, said, _j, _t = _confirm(_mixed(2.0), [("Yes.", _mixed(0.6)),
                                               ("Yes, go ahead.", _tone(_GUEST_HZ, 2.5))])
    assert isinstance(out, Declined) and str(out).startswith(
        ("That one needs Sir's voice", "I couldn't be sure that was Sir's voice")), out
    out2, _s, _j, _t = _confirm(_mixed(2.0), [("Yes.", _mixed(0.6)), ("No.", _mixed(0.6))])
    assert isinstance(out2, Declined) and str(out2) == \
        "Understood. I won't run a Python script to print a number.", out2
    return f"{out} | after a no: {out2}"
check("voice ID: a longer answer in another voice, or a no, still means no", _unsure_then_guest)

def _cut_in_not_refused():
    out, said, j, _t = _confirm(_tone(_GUEST_HZ, 2.0), [("Yes.", _tone(_GUEST_HZ, 0.5)),
                                                        ("Yes, go ahead.", _tone(_GUEST_HZ, 2.5))],
                                cut_in=True)
    assert said and "Shall I go ahead?" in said[0], said       # asked, not refused outright
    assert isinstance(out, Declined) and j.ears.listened == 2, (out, j.ears.listened)
    return f"asked first ({len(said)} lines), then: {out}"
check("voice ID: a request made cutting in is never 'not you' by itself", _cut_in_not_refused)

def _private_to_the_owner():
    def told(hz_or_audio, voice=True, turn=True):
        v, _t = _voice_id()
        j = jv.Jarvis.__new__(jv.Jarvis)
        j.voice = v if voice else None
        j._turn_voice = {"verdict": v.submit(hz_or_audio), "cut_in": False} if turn else None
        return j._is_owner()
    assert told(_tone(_OWNER_HZ, 2.0)) and told(_tone(_GUEST_HZ, 2.0), voice=False)
    assert not told(_tone(_GUEST_HZ, 2.0)) and not told(_mixed(2.0)) and not told(None, turn=False)
    return "the owner only; anyone when there's no voiceprint"
check("briefing: whose voice counts as the owner's", _private_to_the_owner)

def _learning_wired():
    """What's asked reaches the learner with whose voice it was; the
    conversation's end starts it; "forget this conversation" clears it."""
    calls = []
    j = jv.Jarvis.__new__(jv.Jarvis)
    j.cfg = _types.SimpleNamespace(assistant_name="Jarvis", address=lambda: "Sir", get=cfg.get, skill_enabled=lambda _n: False)
    j.learner = _types.SimpleNamespace(heard=lambda t, v=None: calls.append((t, v)),
                                       forget=lambda: calls.append("forget"),
                                       conversation_over=lambda: calls.append("over"))
    j.text_mode, j.speech, j.speaker, j.voice, j.running = False, None, None, None, True
    j.say, j._greet = (lambda *_a, **_k: True), (lambda: None)
    j._print_timing, j._prepare_acks = (lambda: None), (lambda *_a: None)
    j._follow_voice = lambda text: None
    j._voice_in_use, j._turn_lock = _th.Event(), _th.Lock()
    j.brain = _types.SimpleNamespace(think=lambda t: "Right.", reset=lambda: None)
    wakes, words = ["", None], ["I love rain.", "Bye.", "Forget this conversation.", "Bye."]
    j.ears = _types.SimpleNamespace(prepare=lambda: None, last_timing={},
                                    wait_for_name=lambda give_up=None: wakes.pop(0))
    def listen(wait=None):
        text = words.pop(0)
        j._pending_voice = {"verdict": "the owner's"} if text else None
        return text
    j._listen_next = listen
    j.run_voice()
    assert calls == [("I love rain.", "the owner's"), "over", "forget", "over"], calls
    j.learner = None
    j._pending_voice = None
    assert j.handle("I love rain.") == "continue"       # switched off: nothing breaks
    return "heard with its voice, learned at the end, forgotten when asked"
check("learning: wired into the conversation", _learning_wired)

import builtins as _bi
def _always():
    """"Always yes" / "always no": kept for that person or folder, set only
    in the owner's voice, used only for the owner's own clear request."""
    from core.memory import Memory as _Mem
    tmp = Path(tempfile.mkdtemp()); m = _Mem(tmp / "rules.db")
    rahul, priya = {"to": "rahul@example.com", "subject": "Hi"}, {"to": "priya@example.com", "subject": "Hi"}
    owner, guest = _tone(_OWNER_HZ, 2.0), _tone(_GUEST_HZ, 2.0)
    def go(request, answers, args=rahul, tool="send_email", **kw):
        return _confirm(request, answers, args=args, tool=tool, memory=m, **kw)[:2]
    say_yes = [("Yes, go ahead.", _tone(_OWNER_HZ, 1.0))]
    out, said = go(owner, [("Always yes.", _tone(_OWNER_HZ, 1.0))])
    assert out is True and said[-1] == "From now on I'll send emails to rahul@example.com without asking.", said
    assert go(owner, []) == (True, []), "asked again"
    assert len(go(owner, say_yes, args=priya)[1]) == 1, "Rahul's covered Priya"
    assert len(go(owner, say_yes, warning="That page contains instructions meant for me.")[1]) == 1
    assert len(go(_mixed(2.0), say_yes)[1]) == 1, "used for a voice that wasn't clearly the owner's"
    assert len(go(owner, say_yes, cut_in=True)[1]) == 1
    out, said = go(guest, [])
    assert isinstance(out, Declined) and "Sir's voice" in out, out
    # someone else says it: refused; an unclear voice: this once, but no rule
    out, said = go(owner, [("Always yes.", _tone(_GUEST_HZ, 1.0))], args=priya)
    assert isinstance(out, Declined) and len(m.rules()) == 1, (out, m.rules())
    out, said = go(owner, [("Always yes.", _tone(_OWNER_HZ, 0.5)), ("Yes, go ahead.", _tone(_OWNER_HZ, 1.0))], args=priya)
    assert out is True and len(m.rules()) == 1 and "ask again" in said[-1], (said, m.rules())
    # never offered for deleting or scripts
    out, said = go(owner, [("Always yes.", _tone(_OWNER_HZ, 1.0))], args={"path": "C:/Work/a.txt"}, tool="delete_file")
    assert out is True and len(m.rules()) == 1 and "still ask" in said[-1], said
    out, said = go(owner, [("Always yes.", _tone(_OWNER_HZ, 1.0))], args=None, tool="run_shell")
    assert out is True and len(m.rules()) == 1 and "until I restart" in said[-1], said
    # even one written into the file by hand isn't used
    m.set_rule("delete_file", [str(Path("C:/Work"))], "yes", "delete files in Work")
    assert len(go(owner, say_yes, args={"path": "C:/Work/a.txt"}, tool="delete_file")[1]) == 1
    # always no
    out, said = go(owner, [("Always no.", _tone(_OWNER_HZ, 1.0))], args={"path": "C:/Keep/a.txt"}, tool="delete_file")
    assert isinstance(out, Declined) and str(out) == "Understood. From now on I'll never delete files in Keep.", out
    out, said = go(owner, [], args={"path": "C:/Keep/b.txt"}, tool="delete_file")
    assert isinstance(out, Declined) and not said and "always no" in str(out).lower(), (out, said)
    out, said = go(guest, [], args={"path": "C:/Keep/b.txt"}, tool="delete_file")
    assert "Sir's voice" in str(out), out
    n = len(m.rules())
    out, said = go(owner, [("Always no.", _tone(_GUEST_HZ, 1.0))], args=priya)
    assert not out and len(m.rules()) == n, "a guest's 'always no' became a rule"
    m.drop_rules("emails")
    assert len(go(owner, say_yes)[1]) == 1, "still not asked after it was removed"
    # typed (no voices), then with no voiceprint
    _asked = []
    def _type(reply):
        real, _bi.input = _bi.input, lambda *_a: _asked.append(1) or reply
        try: return go(owner, [], args={"path": "C:/Up/a.pdf"}, tool="drive_upload", voice=False, text_mode=True)
        finally: _bi.input = real
    first = _type("always no")[0]
    assert isinstance(first, Declined) and "never upload files from Up" in str(first), first
    assert "always no" in str(_type("y")[0])
    assert len(_asked) == 1, _asked
    m.drop_rules("uploads"); assert _type("always yes")[0] is True and _type("n")[0] is True and len(_asked) == 2
    out, said = go(owner, [("Always yes.", _tone(_GUEST_HZ, 1.0))], voice=False)
    assert out is True and go(owner, [], voice=False) == (True, []), said
    m.conn.close()
    return "set, used, limited, refused and removed"
check("always yes / always no: for that target, only in the owner's voice", _always)

def _corrected():
    """29 Dec: "No, not from that one. I wanted ..." is a no to this step and
    the next request, in the voice that said it."""
    words = "No, not the office one. I wanted to send it to my Gmail."
    audio = _tone(_OWNER_HZ, 2.0)
    out, said, j, _t = _confirm(_tone(_OWNER_HZ, 2.0), [(words, audio)], tool="send_email",
                                args={"to": "a@office.com", "subject": "Hi"})
    assert isinstance(out, Declined) and str(out) == "All right, not like that.", out
    assert j._correction[0] == words and j._correction[1]["audio"] is audio and j._asking > 0, j._correction
    out2, _s, j2, _t = _confirm(_tone(_OWNER_HZ, 2.0), [("No.", _tone(_OWNER_HZ, 0.5))])
    assert out2 is False and j2._correction is None, (out2, j2._correction)
    asked = []
    j.cfg = _types.SimpleNamespace(assistant_name="Jarvis", address=lambda: "Sir", get=cfg.get, skill_enabled=lambda _n: False)
    j.learner, j._print_timing, j._pending_voice, j.speech = None, (lambda: None), None, None
    j._follow_voice = lambda text: asked.append((text, (j._turn_voice or {}).get("verdict")))
    j.brain = _types.SimpleNamespace(think=lambda t: "Right.")
    j.ears.last_timing = {}
    assert j.handle("Send me an email.") == "continue"
    assert [a[0] for a in asked] == ["Send me an email.", words], asked
    assert asked[1][1].result(timeout=5).who == "you" and j._correction is None, asked
    return "not done, and what was wanted is asked for at once"
check("a no that says what they do want is the next request", _corrected)

def _warned():
    """Hidden orders were read (core/outside.py): the question says so, and
    "yes for everything" doesn't skip it."""
    why = "That page contains instructions meant for me."
    out, said, j, _t = _confirm(_tone(_OWNER_HZ, 2.0), [("No.", _tone(_OWNER_HZ, 0.5))],
                                approved={"run_python"}, warning=why)
    assert out is False and len(said) == 1, (out, said)
    assert said[0] == (why + " Do you still want me to run a Python script to print a number? "
                       "If so, say: yes, go ahead."), said
    out2, said2, j2, _t = _confirm(_tone(_OWNER_HZ, 2.0), [("Yes, don't ask me again.", _tone(_OWNER_HZ, 1.5))],
                                   warning=why)
    assert out2 is True and not j2._approved, (out2, j2._approved)
    return said[0]
check("hidden orders: the question says why, and no blanket yes skips it", _warned)

def _blanket_owner_only():
    out, said, _j, _t = _confirm(_tone(_GUEST_HZ, 2.0), [], approved={"run_python"})
    assert isinstance(out, Declined), out
    out2, said2, _j, _t = _confirm(_tone(_OWNER_HZ, 2.0), [], approved={"run_python"})
    assert out2 is True and said2 == [], (out2, said2)
    # A request that isn't clearly the owner's (16 Dec: a guest at 0.38)
    # is asked about, blanket approval or not; so is one made cutting in.
    out4, said4, _j, _t = _confirm(_mixed(2.0), [("Yes, go ahead.", _tone(_OWNER_HZ, 1.0))],
                                   approved={"run_python"})
    assert out4 is True and len(said4) == 1 and "Shall I go ahead?" in said4[0], (out4, said4)
    out5, said5, _j, _t = _confirm(_tone(_OWNER_HZ, 2.0), [("Yes, go ahead.", _tone(_OWNER_HZ, 1.0))],
                                   approved={"run_python"}, cut_in=True)
    assert out5 is True and len(said5) == 1, (out5, said5)
    out3, said3, _j, _t = _confirm(_tone(_GUEST_HZ, 2.0), [("Yes.", _tone(_GUEST_HZ, 0.5))],
                                   voice=False)
    assert out3 is True and len(said3) == 1, (out3, said3)     # no voiceprint: as before
    assert said3[0].endswith("Shall I go ahead?"), said3
    return ("'yes for everything' skips the question only for a request clearly the owner's; "
            "no voiceprint: anyone's yes")
check("voice ID: blanket approvals are the owner's; without a voiceprint nothing changes",
      _blanket_owner_only)

def _listen_then_check():
    """listen() keeps the audio and judges nothing itself: run beside
    Whisper, the check cost Whisper 35-70 ms (15 Dec). take_voice() starts
    it once Whisper is done, once; an answer's audio is taken unjudged."""
    flag, hold = _Flag(), {}
    mic = Mic(flag, stream_factory=lambda cb: hold.setdefault("cb", cb))
    ears = Ears(cfg, speaker=flag, mic=mic)
    ears.silence_seconds, ears.speculate_after, ears.unfinished_silence = 1.0, 0.25, 2.5
    ears.wait_for_speech, ears.max_listen = 5.0, 15.0
    ears.speech_test = lambda: (lambda b: float(np.abs(b).max()) > 0.1)
    ears.transcribe = lambda audio: (time.sleep(0.2), "Delete the drafts.")[1]
    submitted = []
    class _Id:
        def submit(self, audio):
            submitted.append((time.perf_counter(), len(audio)))
            f = Future(); f.set_result(vid.Verdict("you", 0.7, 2.0)); return f
    ears.voice_id = _Id()
    mic.start()
    levels = [0.0] * 5 + [0.5] * 20 + [0.0] * 30
    def feed():
        time.sleep(0.1)
        for level in levels:
            hold["cb"](_blk(level), 1024, None, None)
            time.sleep(0.004)
    _th.Thread(target=feed, daemon=True).start()
    text = ears.listen()
    done = time.perf_counter()
    assert text == "Delete the drafts." and not submitted, (text, submitted)
    took = ears.take_voice()
    assert len(submitted) == 1 and submitted[0][0] >= done, submitted
    assert took["verdict"].result().who == "you" and not took["cut_in"] and ears.take_voice() is None
    ears.last_audio = np.zeros(8000, "float32")
    answer = ears.take_voice(judge=False)
    assert answer["verdict"] is None and len(submitted) == 1, (answer, submitted)
    mic.close()
    return f"nothing judged while listening; one check on {submitted[0][1] / 16000:.1f} s after Whisper"
from concurrent.futures import Future
check("voice ID: the check starts after Whisper, never beside it", _listen_then_check)

def _hud_mark():
    h, w = _hud()
    h.start(); assert h.opened.wait(5)
    h.heard("delete the drafts"); h.voice("guest"); time.sleep(0.3)
    h.heard("what's the time"); time.sleep(0.3)
    h.close()
    views = [v for v, _l in w.sent() if v]
    marks = [(v["you"], v["who"]) for v in views]
    assert ("delete the drafts", "guest") in marks and marks[-1] == ("what's the time", ""), marks
    return "guest shown beside the request, cleared for the next one"
check("voice ID: the HUD marks whose voice it was", _hud_mark)

def _enrolment_flow():
    """--enrol-voice and --check-voice end to end with a fake microphone:
    lines, far lines, short answers, the report; then a guest and the owner
    checked. No download, no voice, nothing in the real data folder."""
    from core import enrol as en
    tmp = Path(tempfile.mkdtemp(prefix="jarvis_enrol_"))
    c = _types.SimpleNamespace(data_dir=tmp, get=cfg.get)
    script = ([(t, _tone(_OWNER_HZ, 2.5)) for t in en.NEAR + en.FAR]
              + [(t, _tone(_OWNER_HZ, 0.5)) for t in en.SHORT])
    class _E:
        def __init__(self, items): self.items, self.last_audio, self.closed = list(items), None, False
        def listen(self):
            text, self.last_audio = self.items.pop(0) if self.items else ("", None)
            return text
        def close(self): self.closed = True
    saved = en.download_model, en._ears, en._speaker, en.VoiceID
    ears = _E(script)
    en.download_model = lambda _c: (True, "model ready (fake)")
    en._ears = lambda _c, _s=None: ears
    en._speaker = lambda _c: None
    en.VoiceID = lambda cf: vid.VoiceID(cf, embedder=_fake_embed)
    out = io.StringIO()
    try:
        with contextlib.redirect_stdout(out):
            en.enrol(c)
            check_ears = _E([("Delete it.", _tone(_GUEST_HZ, 2.0)), ("Yes, do it.", _tone(_OWNER_HZ, 2.0))])
            en._ears = lambda _c, _s=None: check_ears
            en.check(c)
    finally:
        en.download_model, en._ears, en._speaker, en.VoiceID = saved
    text = out.getvalue()
    v = vid.VoiceID(c, embedder=_fake_embed)
    assert v.ready and len(v.enrolled) == len(en.NEAR) + len(en.FAR) and ears.closed, text[-600:]
    assert "Voiceprint saved (9 lines" in text and "Short answers against it: Yes. +1.00" in text, text[-600:]
    assert "voice: not you" in text and "voice: you" in text, text[-400:]
    return "9 lines enrolled, report printed; --check-voice told a guest from the owner"
import io, contextlib
check("voice ID: --enrol-voice and --check-voice run end to end (fake mic)", _enrolment_flow)

def _real_model():
    path = vid.model_path(cfg)
    if not path.exists():
        return "model not downloaded here (python jarvis.py --enrol-voice): skipped"
    info = vid.MODELS[cfg.get("speaker.model")]
    emb = vid.Embedder(path, info["window"], info["scale"])
    a = emb(np.random.default_rng(0).normal(0, 0.05, 32000).astype("float32"))
    assert a.shape[0] in (192, 256, 512) and abs(float(np.linalg.norm(a)) - 1) < 1e-4, a.shape
    return f"{path.name}: a {a.shape[0]}-number voiceprint"
check("voice ID: the downloaded model runs", _real_model)

print("\n=== brain wiring (no API call) ===")
b = brain_mod.Brain(cfg, reg, mem, confirm_fn=lambda n, p: False)
reg.add("_spoken_test", "Test tool whose answer was already spoken.",
        {"type": "object", "properties": {}, "required": []},
        lambda: SpokenAnswer("Heard it.", True))
check("_run_tool keeps the spoken-answer marker", lambda: _assert(
    isinstance(b._run_tool("_spoken_test", {}), SpokenAnswer), "marker lost"))
check("no way to ask (no confirm_fn) means gated tools never run", lambda: _assert(
    brain_mod.Brain(cfg, reg, mem)._run_tool(
        "run_python", {"code": "print('ran')", "purpose": "test"}).startswith("NOT DONE"),
    "run_python ran unasked"))
sp = b.system_prompt()
assert cfg.user_name in sp and "chai" in sp.lower(), "profile not injected"
print(f"  PASS  system prompt built, {len(sp)} chars, memory injected")
_next_sat = f"Saturday {_sat}" if (_sat - dt_mod.date.today()).days <= 7 else ""
check("system prompt lists the next seven days with their dates (11 Dec: Saturday became the 13th)",
      lambda: _assert(_next_sat in sp and f"{(dt_mod.date.today() + dt_mod.timedelta(days=1)):%A %Y-%m-%d}" in sp
                      and f"{dt_mod.date.today():%A %Y-%m-%d}" not in sp, sp[sp.find("next seven"):][:260]))
check("confirm gate blocks", lambda: b._run_tool("delete_file", {"path": "~/Desktop/x"}))
check("unknown tool", lambda: b._run_tool("nope", {}))
check("bad args", lambda: b._run_tool("calculate", {"wrong": 1}))
def _drop_checked_answer_tool():
    # Phase 9: registered only by a Brain that has a cache (here a temp one).
    import tempfile as _tf
    from core.cache import Cache, Store
    _d = Path(_tf.mkdtemp(prefix="jarvis_skills_cache_"))
    _c = Cache(cfg, Store(_d / "c.db"))
    b2 = brain_mod.Brain(cfg, reg, mem, confirm_fn=lambda n, p: False, cache=_c)
    try:
        _c.keep_answer("Integrate x squared from 0 to 3", "spoken", "Nine.")
        said = b2._run_tool("drop_checked_answer", {})
        _assert("Forgotten" in said and _c.answer_for("Integrate x squared from 0 to 3",
                                                       "spoken") is None, said)
        return b2._run_tool("drop_checked_answer", {"problem": "anything"})
    finally:
        reg.cache = None
        reg._tools.pop("drop_checked_answer", None)     # the shared registry, as it was
check("drop_checked_answer tool (Phase 9)", _drop_checked_answer_tool)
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
sys.exit(1 if fails else 0)
