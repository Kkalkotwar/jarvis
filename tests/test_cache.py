"""Phase 9, the cache (doc/specs/2026-12-17-cache-design.md): the store,
the helpers and every layer, on temp files only (never data/cache.db or
data/voice_cache/). Stubs google-genai like test_skills.py."""
import contextlib
import json
import os
import shutil
import sys
import tempfile
import time
import types
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent

# The user's real keys in .env must never reach a test: load_dotenv doesn't
# replace a variable that is already set, so an empty one keeps them out.
for _key in ("GROQ_API_KEY", "TAVILY_API_KEY", "BRAVE_API_KEY", "SERPER_API_KEY"):
    os.environ[_key] = ""
os.environ["OPENROUTER_API_KEY"] = ""
os.environ["JARVIS_SERVICE"] = "google"    # written for Gemini's chain; OpenRouter has its own
for _stream in (sys.stdout, sys.stderr):     # Devanagari in the results (cp1252 consoles)
    try:
        _stream.reconfigure(encoding="utf-8", errors="replace")
    except Exception:
        pass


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
              "ThinkingConfig", "HttpOptions", "ToolCodeExecution"):
    setattr(genai_types_stub, _name, _Attr)
genai_types_stub.ThinkingLevel = _Attr(MINIMAL="MINIMAL", LOW="LOW")
genai_stub.types = genai_types_stub
google_stub = types.ModuleType("google")
google_stub.genai = genai_stub
sys.modules["google"] = google_stub
sys.modules["google.genai"] = genai_stub
sys.modules["google.genai.types"] = genai_types_stub

sys.path.insert(0, str(ROOT))
os.chdir(ROOT)
os.environ.setdefault("GEMINI_API_KEY", "test-key-dummy")

from core.config import Config  # noqa: E402

fails = []


def check(label, fn):
    try:
        r = fn()
        print(f"  PASS  {label}: {str(r)[:110]}")
    except Exception as e:
        fails.append(label)
        print(f"  FAIL  {label}: {type(e).__name__}: {e}")


def _assert(cond, info=""):
    if not cond:
        raise AssertionError(info)
    return info or "ok"


TMP = Path(tempfile.mkdtemp(prefix="jarvis_cache_test_"))
cfg = Config()

from core.cache import (Store, age_words, args_key, clear, content_words,  # noqa: E402
                        looks_failed, numbers, overlap)

print("\n=== store and helpers ===")


def _store_roundtrip():
    st = Store(TMP / "c.db")
    st.write("CREATE TABLE t(a)")
    st.write("INSERT INTO t VALUES (?)", (1,))
    _assert(st.flush(), "flush timed out")
    rows = st.rows("SELECT a FROM t")
    st.close()
    return _assert(rows == [(1,)], rows)


check("store writes on its own thread and reads back", _store_roundtrip)


def _store_off():
    junk = TMP / "junk.db"
    junk.write_bytes(os.urandom(4096))
    blocker = TMP / "afile"
    blocker.write_text("x")
    out = []
    for path in (junk, blocker / "c.db"):
        st = Store(path)
        _assert(st.ok is False, f"{path} opened")
        st.write("CREATE TABLE t(a)")
        st.bump("voice")
        _assert(st.rows("SELECT 1") == [], "rows from a broken store")
        _assert(st.flush() is True, "flush on a broken store")
        st.close()
        out.append(path.name)
    return out


check("a store that can't open is off, never raises", _store_off)


def _failed_write():
    st = Store(TMP / "f.db")
    st.write("INSERT INTO missing VALUES (1)")
    st.flush()
    _assert(st.failed == 1, st.failed)
    st.write("CREATE TABLE t(a)")
    st.write("INSERT INTO t VALUES (2)")
    st.flush()
    rows = st.rows("SELECT a FROM t")
    st.close()
    return _assert(rows == [(2,)], rows)


check("a write that fails is counted, never raised", _failed_write)


def _bump():
    st = Store(TMP / "s.db")
    st.bump("voice")
    st.bump("voice")
    st.flush()
    rows = st.rows("SELECT hits FROM stats WHERE name='voice'")
    st.close()
    return _assert(rows == [(2,)], rows)


check("hits counted per layer", _bump)

check("content words", lambda: _assert(
    content_words("What's the weather in Pune, Jarvis?") == {"weather", "pune"}
    and content_words("Jarvis?") == frozenset() and content_words("") == frozenset()
    and content_words("Pune's weather") == {"pune", "weather"}
    and content_words("मौसम कैसा है") != frozenset(),
    [content_words("What's the weather in Pune, Jarvis?"), content_words("Pune's weather"),
     content_words("मौसम कैसा है")]))
check("overlap of an empty set is 0", lambda: _assert(
    overlap(frozenset(), frozenset()) == 0.0 and overlap(frozenset({"a"}), frozenset()) == 0.0
    and overlap(frozenset({"a", "b"}), frozenset({"a", "b"})) == 1.0))
check("numbers", lambda: _assert(
    numbers("Tile a 2x10 board: 1,255 ways, 3.50 kg, -4") == ("2", "10", "1255", "3.5", "-4"),
    numbers("Tile a 2x10 board: 1,255 ways, 3.50 kg, -4")))


def _keys():
    def h(location: str = "", days_ahead: int = 1):
        return ""
    a = args_key("w", {"location": " Pune "}, h)
    b = args_key("w", {"location": "pune", "days_ahead": 1.0}, h)
    _assert(a == b, (a, b))
    _assert(args_key("w", {}, h) == args_key("w", {"location": ""}, h), "defaults not filled")
    _assert(args_key("w", {"location": "pune"}, h) != args_key("x", {"location": "pune"}, h),
            "tool not in the key")
    odd = args_key("w", {"location": object()}, h)
    _assert(isinstance(odd, str), odd)
    _assert(args_key("w", {"location": "Pune"}) == args_key("w", {"location": "pune"}),
            "no handler: still tidied")
    return a


check("argument keys: case, spaces, defaults, 1.0 and 1", _keys)


def _failed():
    bad = ["", None, "ERROR running x", "Couldn't get the weather (a; b).",
           "Nothing found for 'x'", "No papers found for 'x' (y).",
           "No dictionary entry found for 'x'.", "[Only Wikipedia answered: nothing live]",
           "Not signed in to Google: run python jarvis.py --google-signin once."]
    good = ["Pune: 24 degrees, clear.", "Nothing on the calendar for the next 1 day(s)."]
    _assert(all(looks_failed(r) for r in bad), [r for r in bad if not looks_failed(r)])
    _assert(not any(looks_failed(r) for r in good), [r for r in good if looks_failed(r)])
    return f"{len(bad)} failures, {len(good)} answers"


check("failed results", _failed)
check("ages in words", lambda: _assert(
    [age_words(s) for s in (10, 61, 360, 7200, 3 * 86400)]
    == ["just now", "1 minute ago", "6 minutes ago", "2 hours ago", "3 days ago"],
    [age_words(s) for s in (10, 61, 360, 7200, 3 * 86400)]))


def _clear():
    d = TMP / "data_clear"
    (d / "voice_cache").mkdir(parents=True)
    for name in ("cache.db", "cache.db-wal", "jarvis.db"):
        (d / name).write_text("x")
    (d / "voice_cache" / "a.wav").write_bytes(b"RIFF")
    said = clear(d)
    _assert(not (d / "cache.db").exists() and not (d / "cache.db-wal").exists(), "db left")
    _assert(not any((d / "voice_cache").iterdir()), "clips left")
    _assert((d / "jarvis.db").exists(), "memory touched")
    return _assert("1" in said, said)


check("clear empties the cache, never memory", _clear)


print("\n=== voice clips (layer 1) ===")
import threading  # noqa: E402

from core.voice_cache import VoiceClips  # noqa: E402
from core.voice_out import Speaker, SpeechQueue  # noqa: E402


def _clips(name, **kw):
    return VoiceClips(Store(TMP / f"{name}.db"), TMP / name, **kw)


def _keys_differ():
    v = _clips("keys")
    base = ("Done, Sir.", "en-GB-RyanNeural", "+0%", "+0Hz", 0.6, 0.3)
    k = v.key(*base)
    _assert(k == v.key(*base), "not stable")
    for i, other in ((1, "en-GB-ThomasNeural"), (2, "+5%"), (3, "+2Hz"), (4, 0.5), (5, 0.4)):
        changed = list(base)
        changed[i] = other
        _assert(v.key(*changed) != k, f"setting {i} didn't change the key")
    return k


check("a clip's key changes with every sound setting", _keys_differ)


def _fake_speaker(name, made_by=None, route="live"):
    """A real Speaker whose voice is a fake: writes a file and reports which
    voice made it (the language's own unless `made_by`)."""
    spk = Speaker(cfg)
    spk.clips = _clips(name)
    calls = []

    def fake(text, base):
        calls.append(text)
        out = base.with_suffix(".wav")
        out.write_bytes(b"RIFF" + text.encode())
        spk._made_it(made_by or spk.voice_chain(text)[0], [], route) if route in ("live", "edge") \
            else spk._made_by(route)
        return out, True
    spk._render_raw = fake
    return spk, calls


def _second_time():
    spk, calls = _fake_speaker("twice")
    outs = [spk.render("Done, Sir.", TMP / f"tmp_twice_{i}") for i in range(3)]
    _assert(len(calls) == 2, calls)
    _assert(outs[2].parent == TMP / "twice" and outs[2].exists(), outs)
    _assert(spk.keeps(outs[2]) and not spk.keeps(outs[0]), "keep flags")
    _assert(spk.clips.hits == 1, spk.clips.hits)
    return outs[2].name


check("kept the second time, played from disk the third", _second_time)


def _pinned():
    spk, calls = _fake_speaker("pinned")
    a = spk.render("One moment, Sir.", TMP / "tmp_pin_a", pin=True)
    b = spk.render("One moment, Sir.", TMP / "tmp_pin_b")
    _assert(len(calls) == 1 and a == b and spk.keeps(a), (calls, a, b))
    return a.name


check("a fixed line is kept the first time", _pinned)


def _backup_not_kept():
    spk, calls = _fake_speaker("backup", made_by="en-GB-ThomasNeural")
    for i in range(3):
        spk.render("Understood, Sir.", TMP / f"tmp_backup_{i}")
    _assert(len(calls) == 3 and spk.clips.size() == 0, (calls, spk.clips.size()))
    spk2, calls2 = _fake_speaker("system", route="system")
    for i in range(3):
        spk2.render("Understood, Sir.", TMP / f"tmp_system_{i}", pin=True)
    _assert(len(calls2) == 3 and spk2.clips.size() == 0, (calls2, spk2.clips.size()))
    return "Thomas and the system voice: made every time, never kept"


check("a backup voice's clip is never kept", _backup_not_kept)


def _lru():
    v = _clips("lru", max_clips=3)
    now = [10_000.0]
    v.clock = lambda: now[0]
    files = []
    for i in range(3):
        f = TMP / "lru" / f"c{i}.wav"
        f.write_bytes(b"x")
        v.add(f"k{i}", f)
        files.append(f)
        now[0] += 10
    now[0] += 3600
    v.get("k0")                       # k0 just played: never the one to go
    f3 = TMP / "lru" / "c3.wav"
    f3.write_bytes(b"x")
    v.add("k3", f3)
    _assert(files[0].exists() and not files[1].exists(), [f.exists() for f in files])
    _assert(v.size() == 3 and v.get("k1") is None, v.size())
    return "c1 went, c0 (just played) stayed"


check("least recently used go first, never one just played", _lru)


def _gone():
    spk, calls = _fake_speaker("gone")
    for i in range(2):
        spk.render("Right away, Sir.", TMP / f"tmp_gone_{i}")
    kept = spk.render("Right away, Sir.", TMP / "tmp_gone_2")
    kept.unlink()
    again = spk.render("Right away, Sir.", TMP / "tmp_gone_3")
    _assert(len(calls) == 3 and again.exists(), (calls, again))
    return again.name


check("a clip gone from disk is made again", _gone)


class _QueueSpeaker:
    enabled = True

    def __init__(self):
        self.is_speaking, self._lock, self.played = threading.Event(), threading.Lock(), []

    def _ensure_mixer(self): return True

    def render(self, text, base):
        p = TMP / f"{text}.wav"
        p.write_bytes(b"x")
        return p

    def keeps(self, path): return path.name.startswith("kept")
    def play_file(self, path): self.played.append(path.name)
    def _say_with_system_voice(self, text): return False
    def stop(self): pass


def _queue_keeps():
    spk = _QueueSpeaker()
    q = SpeechQueue(spk)
    q.say("kept")
    q.say("tmp")
    _assert(q.wait_idle(5), "never idle")
    _assert(spk.played == ["kept.wav", "tmp.wav"], spk.played)
    _assert((TMP / "kept.wav").exists() and not (TMP / "tmp.wav").exists(), "wrong file deleted")
    return spk.played


check("the queue never deletes a kept clip", _queue_keeps)


def _say_keeps():
    spk, calls = _fake_speaker("say")
    spk._ensure_mixer = lambda: True
    spk.play_file = lambda path: None
    spk.say("Systems online, Sir.", pin=True)
    kept = list((TMP / "say").glob("*.wav"))
    _assert(len(kept) == 1 and spk.keeps(kept[0]), kept)
    spk.say("Systems online, Sir.")
    _assert(kept[0].exists() and len(calls) == 1, (calls, kept))
    return kept[0].name


check("say() never deletes a kept clip", _say_keeps)


def _restart():
    spk, calls = _fake_speaker("restart")
    path = spk.render("Good evening, Sir.", TMP / "tmp_restart", pin=True)
    key = spk.clips.key("Good evening, Sir.", spk.voice_chain("Good evening, Sir.")[0],
                        spk.rate, spk.pitch, spk.fx, spk.gap)
    spk.clips.store.flush()
    again = VoiceClips(spk.clips.store, TMP / "restart")
    return _assert(again.get(key) == path, (again.get(key), path))


check("the index survives a restart", _restart)


print("\n=== recent results (layer 2) ===")
from core.cache import Cache  # noqa: E402


def _weather(location: str = ""):
    return f"{location or 'Pune'}: 24 degrees."


def _cache(name, **raw):
    c = Config()
    c._raw.setdefault("user", {})["location"] = "Pune, Maharashtra, India"
    for k, v in raw.items():
        c._raw.setdefault("cache", {})[k] = v
    cache = Cache(c, Store(TMP / f"{name}.db"))
    now = [time.time()]
    cache.clock = lambda: now[0]
    return cache, now


def _fresh_then_expired():
    cache, now = _cache("fresh")
    cache.keep("get_weather", {"location": "Pune"}, _weather, "Pune: 24 degrees.")
    hit = cache.recent("get_weather", {"location": "pune "}, _weather)
    _assert(hit is not None and hit[0] == "Pune: 24 degrees." and hit[1] == 0, hit)
    now[0] += 14 * 60
    _assert(cache.recent("get_weather", {"location": "Pune"}, _weather) is not None, "gone at 14 min")
    now[0] += 2 * 60
    return _assert(cache.recent("get_weather", {"location": "Pune"}, _weather) is None, "kept at 16 min")


check("kept, fresh, then expired", _fresh_then_expired)


def _never_kept():
    cache, _now = _cache("never")
    cache.keep("get_weather", {"location": "Oslo"}, _weather, "Couldn't get the weather (down).")
    cache.keep("system_status", {}, None, '{"battery": {"percent": 81}}')
    _assert(cache.recent("get_weather", {"location": "Oslo"}, _weather) is None, "a failure was kept")
    _assert(cache.recent("system_status", {}, None) is None, "a live reading was kept")
    _assert(cache.fresh_minutes("system_status") == 0 and cache.fresh_minutes("get_news") == 15,
            (cache.fresh_minutes("system_status"), cache.fresh_minutes("get_news")))
    return "failure and live reading: not kept"


check("failures and unlisted tools are never kept", _never_kept)


def _results_restart():
    cache, now = _cache("restart_results")
    cache.keep("web_search", {"query": "Nifty today"}, None, "Nifty closed at 24,100.")
    cache.store.flush()
    again = Cache(cache.cfg, cache.store)
    again.clock = lambda: now[0] + 60
    hit = again.recent("web_search", {"query": "nifty today"}, None)
    return _assert(hit is not None and hit[1] == 60, hit)


check("kept results survive a restart", _results_restart)


def _forget_tool():
    cache, _now = _cache("forget")
    for d in (1, 7):
        cache.keep("get_calendar_events", {"days_ahead": d}, None, f"{d} day: 10:00 AM - Standup")
    cache.keep("get_weather", {"location": "Pune"}, _weather, "Pune: 24 degrees.")
    cache.forget_tool("get_calendar_events")
    _assert(all(cache.recent("get_calendar_events", {"days_ahead": d}, None) is None for d in (1, 7)),
            "calendar still cached")
    return _assert(cache.recent("get_weather", {"location": "Pune"}, _weather) is not None, "weather lost")


check("forget_tool drops every key of that tool", _forget_tool)


def _home_city():
    cache, _now = _cache("home")
    cache.keep("get_weather", {"location": "Pune"}, _weather, "Pune: 24 degrees.")
    for same in ({"location": ""}, {}, {"location": "pune, maharashtra, india"}):
        _assert(cache.recent("get_weather", same, _weather) is not None, same)
    return _assert(cache.recent("get_weather", {"location": "Mumbai"}, _weather) is None, "Mumbai hit")


check("the home city is the same lookup as no place", _home_city)


class _FakeRegistry:
    def __init__(self, tools):
        self.tools = {name: {"name": name, "handler": h} for name, h in tools.items()}

    def get(self, name):
        return self.tools.get(name)

    def watching(self, *_a, **_k):
        return contextlib.nullcontext()


def _refresh():
    cache, now = _cache("refresh")
    calls = []

    def weather(location: str = ""):
        calls.append("weather")
        return "Pune: 24 degrees."

    def calendar(days_ahead: int = 1, query: str = ""):
        calls.append("calendar")
        return "Google isn't signed in yet. In a terminal: python jarvis.py --google-signin"
    reg = _FakeRegistry({"get_weather": weather, "get_calendar_events": calendar})
    first = cache.refresh_once(reg)
    _assert(calls == ["weather", "calendar"] and first == ["get_weather"], (calls, first))
    now[0] += 5 * 60
    cache.refresh_once(reg)
    _assert(calls.count("weather") == 1, calls)                 # still fresh
    now[0] += 9 * 60 + 30                                       # within a minute of 15
    cache.refresh_once(reg)
    _assert(calls.count("weather") == 2, calls)
    _assert(cache.recent("get_weather", {}, weather) is not None, "refresh not kept")
    _assert(cache.refresh_once(_FakeRegistry({})) == [], "refreshed a tool that isn't there")
    return calls


check("refresh: home weather and today's calendar", _refresh)


print("\n=== shortcuts (layer 3) ===")
_any = lambda name: True  # noqa: E731


def _twice():
    cache, _now = _cache("sc_twice")
    cache.learn("what's my battery at", "system_status", {})
    _assert(cache.shortcut_for("what's my battery at", _any) is None, "used after one")
    cache.learn("What's my battery at?", "system_status", {})
    got = cache.shortcut_for("what's my battery at", _any)
    return _assert(got == ("system_status", {}), got)


check("learned twice before it's used", _twice)


def _near():
    cache, _now = _cache("sc_near")
    for _ in range(2):
        cache.learn("battery percentage remaining on my laptop", "system_status", {})
    got = cache.shortcut_for("battery percentage remaining on my laptop today", _any)
    _assert(got == ("system_status", {}), got)
    return _assert(cache.shortcut_for("battery on my phone", _any) is None, "too far matched")


check("near wording, same lookup", _near)


def _agree():
    cache, _now = _cache("sc_agree")
    for _ in range(2):
        cache.learn("what's the weather in Pune", "get_weather", {"location": "Pune"})
        cache.learn("news about electric cars", "get_news", {"topic": "electric cars"})
    _assert(cache.shortcut_for("what's the weather like in Pune?", _any)
            == ("get_weather", {"location": "Pune"}), "Pune missed")
    _assert(cache.shortcut_for("what's the weather in Mumbai", _any) is None, "Mumbai borrowed Pune")
    _assert(cache.shortcut_for("what's the weather in Pune and Mumbai", _any) is None, "extra place")
    return _assert(cache.shortcut_for("news about cricket", _any) is None, "cricket borrowed cars")


check("places and topics must agree", _agree)


def _nothing():
    cache, _now = _cache("sc_nothing")
    for _ in range(2):
        cache.learn("Jarvis?", "system_status", {})
        cache.learn("battery", "system_status", {})
    return _assert(cache.shortcut_for("Jarvis?", _any) is None
                   and cache.shortcut_for("Okay.", _any) is None, "matched nothing")


check("nothing to go on, nothing matched", _nothing)


def _unusable():
    cache, _now = _cache("sc_unusable")
    for _ in range(2):
        cache.learn("my tasks", "list_tasks", {})
        cache.learn("delete my file", "delete_file", {"path": "x"})     # never a shortcut tool
    _assert(cache.shortcut_for("my tasks", lambda n: False) is None, "offered an unusable tool")
    return _assert(cache.shortcut_for("delete my file", _any) is None, "learned an action")


check("a tool that can't run now isn't offered", _unusable)


def _forget_sc():
    cache, _now = _cache("sc_forget")
    for _ in range(2):
        cache.learn("what's my battery at", "system_status", {})
    cache.forget_shortcut("What's my battery at?")
    _assert(cache.shortcut_for("what's my battery at", _any) is None, "still there")
    cache.learn("what's my battery at", "system_status", {})
    cache.learn("what's my battery at", "system_status", {})
    cache.store.flush()
    again = Cache(cache.cfg, cache.store)
    return _assert(again.shortcut_for("what's my battery at", _any) == ("system_status", {}),
                   "not kept across a restart")


check("forget_shortcut, and learned ones survive a restart", _forget_sc)


print("\n=== checked answers (layer 4) ===")
TILING = "Count tilings of a 2x10 board with dominoes and L-trominoes"


def _maths():
    cache, now = _cache("ans_maths")
    cache.keep_answer(TILING, "spoken", "One thousand two hundred and fifty-five ways.", "flash")
    now[0] += 31 * 60                 # past the re-check window
    hit = cache.answer_for("count the tilings of a 2 x 10 board with dominoes and L trominoes",
                           "spoken")
    _assert(hit == "One thousand two hundred and fifty-five ways.", hit)
    _assert(cache.answer_for(TILING.replace("2x10", "2x12"), "spoken") is None, "other numbers")
    _assert(cache.answer_for(TILING, "written") is None, "other mode")
    _assert(cache.answer_for("Jarvis?", "spoken") is None, "nothing to go on")
    return hit


check("a worked answer, matched only with the same numbers", _maths)


def _papers():
    cache, now = _cache("ans_papers")
    cache.keep_papers("find recent papers on topology optimisation of brake calipers",
                      "Two papers stand out: one on lattice calipers, one on SIMP for discs.",
                      ["https://doi.org/10.1/a", "https://arxiv.org/abs/2412.1"])
    got = cache.papers_for("any new papers on topology optimisation for brake calipers")
    _assert(got is not None and got["links"] == ["https://doi.org/10.1/a",
                                                  "https://arxiv.org/abs/2412.1"], got)
    _assert(cache.papers_for("papers on battery chemistry") is None, "unrelated matched")
    now[0] += 8 * 86400
    return _assert(cache.papers_for("any new papers on topology optimisation for brake calipers")
                   is None, "a week-old answer offered")


check("paper answers attached for a week", _papers)


def _drop():
    cache, _now = _cache("ans_drop")
    cache.keep_answer(TILING, "spoken", "1,255 ways.")
    cache.keep_papers("papers on brake calipers", "Two papers.", ["https://x.org/1"])
    said = cache.drop_answer("")
    _assert(cache.papers_for("papers on brake calipers") is None and "brake" in said, said)
    said = cache.drop_answer("the tilings problem")
    _assert(cache.answer_for(TILING, "spoken") is None and "tilings" in said.lower(), said)
    said = cache.drop_answer("the tilings problem")
    return _assert("no stored answer" in said.lower(), said)


check("wrong answers leave", _drop)

from skills import reasoning  # noqa: E402
from skills.registry import SpokenAnswer  # noqa: E402


def _chunk(text):
    return _Attr(candidates=[_Attr(content=_Attr(parts=[_Attr(text=text, thought=False)]))])


class _Llm:
    def __init__(self, pieces, fail=False):
        self.pieces, self.fail, self.calls = pieces, fail, 0

    def stream(self, contents, config, models=None, **_kw):
        self.calls += 1
        for p in self.pieces:
            yield _chunk(p), "gemini-test"
        if self.fail:
            raise RuntimeError("connection reset")


class _NoLlm:
    def stream(self, **kw):
        raise AssertionError("the model was asked again")


def _reg(cache, said, cancelled=lambda: False):
    return _Attr(cfg=cfg, speak=lambda t: (said.append(t), True)[1], cancelled=cancelled,
                 cache=cache)


def _solve_from_store():
    cache, now = _cache("ans_solve")
    said = []
    first = reasoning.solve_carefully(_reg(cache, said), TILING, llm=_Llm(["Seven", " ways."]))
    _assert(isinstance(first, SpokenAnswer) and str(first) == "Seven ways.", first)
    said.clear()
    cache.start_turn()
    now[0] += 31 * 60                 # a repeat soon after is a re-check (see below)
    again = reasoning.solve_carefully(_reg(cache, said), TILING, llm=_NoLlm())
    _assert(isinstance(again, SpokenAnswer) and str(again).startswith(reasoning.EARLIER), again)
    _assert("".join(said) == reasoning.EARLIER + "Seven ways.", said)
    return _assert(cache.turn["answer"] == "maths", cache.turn)


check("solve_carefully answers from the store", _solve_from_store)


def _not_kept():
    cache, _now = _cache("ans_cut")
    reasoning.solve_carefully(_reg(cache, [], cancelled=lambda: True), TILING,
                              llm=_Llm(["Seven", " ways."]))
    _assert(cache.answer_for(TILING, "spoken") is None, "a cut-off answer was kept")
    reasoning.solve_carefully(_reg(cache, []), TILING, llm=_Llm(["Seven"], fail=True))
    return _assert(cache.answer_for(TILING, "spoken") is None, "a broken answer was kept")


check("a cut-off or broken answer is never kept", _not_kept)

print("\n=== review fixes ===")


def _different_problems():
    # C1: a sign, an operator or a variable is a different problem.
    cache, now = _cache("c1")
    pairs = [("Find the roots of x^2 - 5x + 6 = 0", "Find the roots of x^2 + 5x + 6 = 0"),
             ("Solve y'' + 4y = 0", "Solve y'' - 4y = 0"),
             ("Compute 3 + 4", "Compute 3 * 4"),
             ("Differentiate x^3 sin x", "Differentiate y^3 sin y")]
    for a, b in pairs:
        cache.keep_answer(a, "spoken", f"answer to {a}")
        now[0] += 31 * 60             # past the re-check window
        _assert(cache.answer_for(b, "spoken") is None, f"{b!r} got {a!r}'s answer")
        _assert(cache.answer_for(a.upper(), "spoken") == f"answer to {a}", f"{a!r} itself missed")
    return f"{len(pairs)} near-identical pairs kept apart"


check("a sign, operator or variable is a different problem", _different_problems)


def _recheck_soon():
    # I2: asked again soon (likely "that's wrong, work it out again"), or with
    # check_with_code, the model works it out afresh.
    cache, now = _cache("i2")
    llm = _Llm(["Seven", " ways."])
    reasoning.solve_carefully(_reg(cache, []), TILING, llm=llm)
    now[0] += 5 * 60
    reasoning.solve_carefully(_reg(cache, []), TILING, llm=llm)
    _assert(llm.calls == 2, f"a re-ask 5 min later came from the store ({llm.calls} calls)")
    now[0] += 31 * 60
    reasoning.solve_carefully(_reg(cache, []), TILING, check_with_code=True, llm=llm)
    return _assert(llm.calls == 3, f"check_with_code came from the store ({llm.calls} calls)")


check("a problem asked again soon, or checked with code, is worked out afresh", _recheck_soon)


def _ack_file_gone():
    # I5: an acknowledgement whose clip was evicted or cleared is still said.
    spk = _QueueSpeaker()
    q = SpeechQueue(spk)
    q.say("One moment, Sir.", audio=TMP / "evicted_ack.wav", keep=True)
    _assert(q.wait_idle(5), "never idle")
    return _assert(spk.played == ["One moment, Sir..wav"], spk.played)


check("an acknowledgement whose file is gone is made again, never silent", _ack_file_gone)


def _google_connections():
    # I6: Google's httplib2 isn't thread-safe: one request at a time on each
    # connection, then kept for the next, on whatever thread (each turn is a new one).
    made = []

    class _AuthorizedHttp:
        def __init__(self, creds, http=None):
            self.creds, self.http = creds, http
            self.uses = 0
            made.append(self)

        def request(self, wait=0.0, method="GET"):
            self.uses += 1
            _assert(self.uses == 1, "two requests on one connection at once")
            time.sleep(wait)
            self.uses -= 1
            return self

    class _HttpRequest:
        def __init__(self, http, *a, **k):
            self.http = http
    fakes = {"google_auth_httplib2": types.SimpleNamespace(AuthorizedHttp=_AuthorizedHttp),
             "googleapiclient": types.ModuleType("googleapiclient"),
             "googleapiclient.http": types.SimpleNamespace(HttpRequest=_HttpRequest,
                                                           build_http=lambda: object())}
    saved = {k: sys.modules.get(k) for k in fakes}
    sys.modules.update(fakes)
    try:
        from skills import google_services as gs
        builder = gs._pooled_request("creds")

        def ask(wait=0.0, into=None):
            got = builder("shared", None, "uri").http.request(wait)
            if into is not None:
                into.append(got)
            return got

        def on_threads(n, wait):
            got = []
            threads = [threading.Thread(target=ask, args=(wait, got)) for _ in range(n)]
            for t in threads:
                t.start()
            for t in threads:
                t.join()
            return got
        first = ask()
        later = on_threads(1, 0.0)
        together = on_threads(3, 0.1)
        creds = builder("shared", None, "uri").http.credentials
    finally:
        for k, v in saved.items():
            if v is None:
                sys.modules.pop(k, None)
            else:
                sys.modules[k] = v
    _assert(later == [first], "a new thread made a new connection")
    _assert(len(set(map(id, together))) == 3 and len(made) == 3, (len(made), together))
    _assert(creds == "creds", creds)
    return "kept between threads, never shared at the same moment"


check("Google requests: connections are kept, one request at a time on each", _google_connections)


print("\n=== reporting ===")


def _note():
    from core.cache import cache_note
    turn = {"tools": [("get_weather", 360)],
            "shortcut": {"tool": "system_status", "seconds": 0.4, "used": True},
            "answer": "maths"}
    got = cache_note(turn, 2, 9914)
    want = ("cache: voice 2 · get_weather 6 min old · shortcut system_status 0.4s · "
            "checked answer · prompt cached 9,914 tokens")
    return _assert(got == want, got)


check("the timing line says what the cache did", _note)


def _note_empty():
    from core.cache import cache_note
    _assert(cache_note(None, 0, None) == "", cache_note(None, 0, None))
    empty = {"tools": [], "shortcut": None, "answer": None}
    return _assert(cache_note(empty, 0, None) == "", cache_note(empty, 0, None))


check("nothing cached, nothing said", _note_empty)


def _note_slow():
    from core.cache import cache_note
    got = cache_note({"tools": [("web_search", 20)],
                      "shortcut": {"tool": "system_status", "seconds": 0.81, "used": False},
                      "answer": "papers"}, 0, 0)
    want = ("cache: web_search <1 min old · shortcut system_status too slow (0.8s) · "
            "earlier paper answer · prompt cached 0 tokens")
    return _assert(got == want, got)


check("a slow shortcut is named as such", _note_slow)


def _report():
    from core.cache import report
    cache, _now = _cache("report")
    clips = VoiceClips(cache.store, TMP / "report_clips")
    f = TMP / "report_clips" / "a.wav"
    f.write_bytes(b"x" * 1000)
    clips.add("k", f)
    cache.keep("get_weather", {"location": "Pune"}, _weather, "Pune: 24 degrees.")
    for _ in range(2):
        cache.learn("what's my battery at", "system_status", {})
    cache.learn("any reminders", "list_reminders", {})
    cache.keep_answer(TILING, "spoken", "1,255 ways.")
    cache.keep_papers("papers on brake calipers", "Two papers.", ["https://x.org/1"])
    cache.count("results")
    cache.store.bump("voice")
    cache.store.flush()
    lines = report(cache.cfg, cache.store)
    text = "\n".join(lines)
    _assert(len(lines) >= 5, lines)
    for part in ("1 clip", "1 kept", "2 learned", "1 ready", "1 maths", "1 paper"):
        _assert(part in text, f"{part!r} missing: {text}")
    return lines[0]


check("--setup's report", _report)


def _acks_survive_exit():
    import jarvis as jv
    j = jv.Jarvis.__new__(jv.Jarvis)
    kept, temp = TMP / "kept_ack.wav", TMP / "temp_ack.wav"
    for f in (kept, temp):
        f.write_bytes(b"x")
    j.speaker = _Attr(keeps=lambda p: p == kept)
    j._acks = {"english": [("One moment, Sir.", kept), ("On it, Boss.", temp)]}
    j._forget_acks()
    return _assert(kept.exists() and not temp.exists(), (kept.exists(), temp.exists()))


check("powering down keeps the acknowledgements the cache owns", _acks_survive_exit)


# ----------------------------------------------------------------------
shutil.rmtree(TMP, ignore_errors=True)
print("\n" + ("=" * 50))
print("ALL GREEN" if not fails else f"FAILURES: {fails}")
sys.exit(1 if fails else 0)
