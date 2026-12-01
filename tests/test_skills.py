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
    assert london.startswith("London, Somewhere, Testland: light drizzle, 13°C"), london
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
    _spk.voice_for("नमस्ते बॉस, मैं हिंदी में बात कर सकता हूँ।"), "hi-IN-MadhurNeural"))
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
    for i in range(3):
        out = spk.render(f"Sentence {i}.", base)
        assert out.read_bytes() == b"per-sentence" and spk.last_route == "edge", spk.last_route
    assert len(made) == 3 and spk.needs_warm_loop and spk.live.calls == 3, (made, spk.live.calls)
    spk.render("After.", base)
    assert spk.live.calls == 3, "benched connection tried again at once"
    spk.live = _BrokenLive(lv.TooLong("too long for one request"))
    spk._live_off_until = 0.0
    spk.render("A very long announcement.", base).unlink(missing_ok=True)
    assert spk._live_failures == 0, "a too-long text counted against the connection"
    return "each failure falls back to a connection per sentence; 3 in a row bench it"
check("voice: live connection failing -> old path, then benched", _speaker_live_falls_back)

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
def _listen_script(levels, delay):
    """Run Ears.listen() on scripted mic blocks (0.5 = speech, 0.0 = quiet)
    with a fake Whisper that takes `delay` seconds and reports how many
    speech blocks it was given."""
    flag, hold = _Flag(), {}
    mic = Mic(flag, stream_factory=lambda cb: hold.setdefault("cb", cb))
    ears = Ears(cfg, speaker=flag, mic=mic)
    ears.silence_seconds, ears.speculate_after = 1.0, 0.25
    ears.wait_for_speech, ears.max_listen = 5.0, 15.0
    ears.speech_test = lambda: (lambda b: float(np.abs(b).max()) > 0.1)
    calls, pauses = [], []
    def whisper(audio):
        calls.append(len(audio))
        time.sleep(delay)
        n = sum(1 for i in range(0, len(audio), 1024) if np.abs(audio[i:i + 1024]).max() > 0.1)
        return f"{n} speech blocks"
    ears.transcribe = whisper
    ears.on_speech, ears.on_pause = lambda: pauses.append("speech"), lambda: pauses.append("pause")
    mic.start()
    def feed():
        time.sleep(0.1)
        for level in levels:
            hold["cb"](_blk(level), 1024, None, None)
            time.sleep(0.002)
    _th.Thread(target=feed, daemon=True).start()
    return ears.listen(), calls, pauses, ears.last_timing
def _guess_used():
    text, calls, pauses, timing = _listen_script([0.0] * 5 + [0.5] * 20 + [0.0] * 40, 0.2)
    assert text == "20 speech blocks" and len(calls) == 1, (text, calls)
    assert pauses == ["speech", "pause"] and timing["guessed"], (pauses, timing)
    assert timing["heard"] >= timing["speech_end"], timing
    return "transcribed once, starting at the pause; warm-up hooks fired at the start and the pause"
check("listen: speculative transcription used when you've finished", _guess_used)
def _guess_dropped():
    text, calls, _p, timing = _listen_script(
        [0.0] * 5 + [0.5] * 10 + [0.0] * 6 + [0.5] * 10 + [0.0] * 40, 0.5)
    assert text == "20 speech blocks" and not timing["guessed"], (text, timing)
    assert len(calls) == 2, calls
    return "a guess made mid-sentence is thrown away; the whole utterance is transcribed"
check("listen: speculative guess dropped when you carry on talking", _guess_dropped)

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
                   ("Bye the way, what's the time?", None), ("what's the system status", None),
                   # 1 Dec voice log: Whisper's "by", and a farewell ending a longer message
                   ("Okay, by Jarvis.", "end"), ("So bye.", "end"),
                   ("Thanks. That's all for now.", "end"),
                   ("Nothing much, just having my dinner right now. So bye.", "after"),
                   ("Okay.", None), ("Thank you.", None), ("Stand by.", None),
                   ("Can you say bye bye in Hindi?", None)):
    check(f"sign-off: {said!r} -> {want}", lambda s=said, w=want: _expect(jv.exit_intent(s), w))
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
