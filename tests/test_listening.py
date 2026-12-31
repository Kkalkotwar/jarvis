"""Always listening (29 Dec): the name, a conversation that stays open, noise,
whose voice. No microphone, no network, no Whisper."""
import os
import queue
import sys
import threading
import time
import types
from concurrent.futures import Future
from contextlib import contextmanager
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

import numpy as np

FAILED = []


import faulthandler
faulthandler.dump_traceback_later(40, exit=True)        # a wait that never ends says where


def check(name, ok, detail=""):
    print(f"  {'PASS' if ok else 'FAIL'}  {name}" + (f"   {detail}" if detail != "" and not ok else ""), flush=True)
    if not ok:
        FAILED.append(name)


print("=== 1. the name ===")
from core.attention import Attention, called, called_inside

for said, rest in [
        ("Jarvis.", ""), ("Hey Jarvis", ""), ("Okay, Jarvis.", ""), ("He Jarvis", ""),
        ("Jarvis, open Chrome.", "open Chrome."), ("Hey Jarvis what's my battery at?", "what's my battery at?"),
        # as Whisper may write it from an Indian voice
        ("Jarwis, what's the time?", "what's the time?"), ("Jaarvis.", ""), ("Jarves", ""), ("Jervis.", ""),
        ("Hey Javis, stop.", "stop."), ("Jar vis, open Word.", "open Word."), ("Jarvis Jarvis", ""),
        ("Hello Jarvis, good morning.", "good morning."), ("Garvis", ""), ("Jarvis's", "")]:
    got = called(said, "jarvis")
    check(f"called: {said!r}", got == rest, repr(got))
for said in ["Hey Travis, how was the service?", "I was telling my friend about Jarvis yesterday.", "Service.",
             "She was jealous of the harvest.", "Jobs in Paris", "Java is a language", "Thank you.", "",
             "Nervous?", "He gives me the report.", "Charges apply.", "The harvest"]:
    check(f"not called: {said!r}", called(said, "jarvis") is None, repr(called(said, "jarvis")))
check("a spelling taught by the user counts", called("Charles, open Word.", "jarvis", {"charles"}) == "open Word.")
check("another name works too (open source)", called("Hey Friday, lights on", "friday") == "lights on"
      and called("Hey Jarvis", "friday") is None)

print("=== 2. who is being answered ===")


def att(voiceprint=True, **over):
    values = {"voice.conversation_minutes": 5, "voice.reply_window_seconds": 15, **over}
    return Attention(types.SimpleNamespace(get=lambda k, d=None: values.get(k, d), assistant_name="JARVIS"),
                     voiceprint=voiceprint)


a = att()
a.open(100.0)
check("open for five quiet minutes, then closed", a.left(100.0) == 300 and a.left(399) == 1 and a.left(401) == 0)
a.active(390.0)
check("anything said keeps it open", a.left(400) == 290)
a.replied(500.0)
D = lambda text, who, now=505.0, sure=True, at=a: at.decide(text, who, sure, now)
check("the owner is answered", D("What about tomorrow?", "you").action == "answer")
check("someone else is left alone", D("What about tomorrow?", "not_you").action == "ignore")
d = D("Jarvis, what's the time?", "not_you")
check("...unless they say the name", (d.action, d.text) == ("answer", "what's the time?"), d)
check("a short reply just after JARVIS spoke counts", D("Okay.", "unsure").action == "answer")
check("...but not a minute later", D("Okay.", "unsure", now=570.0).action == "ignore")
check("the owner is still answered a minute later, as perhaps not for JARVIS",
      (D("Tell her I'm coming.", "you", now=570.0).action, D("Tell her I'm coming.", "you", now=570.0).aside)
      == ("answer", True))
check("...with no such doubt just after a reply, or with the name",
      not D("Tell her I'm coming.", "you").aside and not D("Jarvis, tell her I'm coming.", "you", now=570.0).aside)
check("words it isn't sure of are asked again, once",
      [D("Fifty hello bat", "you", sure=False).action, D("Fifty hello bat", "you", sure=False).action]
      == ["again", "answer"])
D("Fine.", "you")
mumble = D("bat", "you", sure=False)
check("...and after a clear one the model decides, not the same question again", mumble.action == "answer" and mumble.aside)
check("a stranger's mumble isn't asked about", D("bat", "not_you", sure=False).action == "ignore"
      and D("bat", "unsure", sure=False, now=570.0).action == "ignore")
for t in ("Hold on.", "Hold on a minute, Jarvis.", "Jarvis, stop listening.", "Give me a minute.", "One second.",
          # 29 Dec, live: answered, and "wait for five minutes" became a reminder
          "Okay, just hold on for a minute. I'll be back.", "Okay, wait for five minutes.", "Wait, wait, I'll be back.",
          "I'll be right back.", "Wait a minute.", "Hold on for ten minutes, I will be back soon."):
    check(f"pause: {t!r}", D(t, "you").action == "pause", D(t, "you"))
for t in ("Hold on to that file for me.", "I'll be back at five, remind me to call her.", "Wait five minutes and then remind me.",
          "I'm back.", "Wait.", "Set a timer for five minutes."):
    check(f"not a pause: {t!r}", D(t, "you").action == "answer", D(t, "you"))
b = att(voiceprint=False)
b.replied(500.0)
check("no voiceprint: anyone, while the reply is fresh", b.decide("And tomorrow?", "off", True, 505).action == "answer")
check("...then the name", b.decide("And tomorrow?", "off", True, 560).action == "ignore"
      and b.decide("Jarvis, and tomorrow?", "off", True, 560).action == "answer")
check("a guest JARVIS is talking with needs no name either", b.decide("And you?", "off", True, 506).action == "answer"
      and att().decide("And you?", "not_you", True, 506, guest=True).action == "ignore")
g = att()
g.replied(500.0)
check("...while the reply is fresh", g.decide("And you?", "not_you", True, 506, guest=True).action == "answer"
      and g.decide("And you?", "not_you", True, 506).action == "ignore"
      and g.decide("And you?", "not_you", True, 560, guest=True).action == "ignore")

print("=== 3. when a request starts and ends ===")
from core.config import Config
from core.voice_in import Ears, Endpointer, Mic, NameGate

cfg = Config()
BLOCK = 0.064


def blk(level):
    return np.full((1024, 1), level, dtype="float32")


def run_ep(levels, room=0.0, wait=5.0, longest=60.0, silence=1.0):
    """(started, seconds recorded, seconds until it stopped)."""
    ep = Endpointer(lambda b: 1.0 if b.max() > 0.004 else 0.0, BLOCK, silence, wait, longest, room=lambda: room)
    n = 0
    for level in levels:
        n += 1
        if ep.feed(blk(level)):
            break
    return ep.started, round(len(ep.chunks) * BLOCK, 1), round(n * BLOCK, 1)


got = run_ep([0.0] * 2000 + [0.3] * 40 + [0.0] * 60, wait=300)
check("two minutes of quiet, then a request: heard whole", got[0] and 3.5 < got[1] < 4.3, got)
got = run_ep([0.3] * 3000, longest=60)
check("...and one request still ends at its limit", 60 <= got[2] < 61, got)
check("nobody speaks: it ends when the wait does", run_ep([0.0] * 3000, wait=20)[2] == 20.0)
crowd = list(np.random.default_rng(3).uniform(0.008, 0.012, 4000))
got = run_ep(crowd, room=0.01, wait=30)
check("a crowd's murmur doesn't start a recording", not got[0], got)
got = run_ep(crowd[:100] + [0.04, 0.03, 0.05] * 15 + crowd, room=0.01, wait=30)
check("in a crowd a request ends when the user stops, though the crowd goes on", got[0] and got[1] < 5.0, got)
got = run_ep([0.05] * 20 + [0.012] * 30 + [0.05] * 10 + [0.0] * 40, room=0.001)
check("in a quiet room soft words still count, as before", got[1] > 4.0, got)

print("=== 4. listening, on a scripted microphone ===")


class Flag:
    def __init__(self):
        self.is_speaking = threading.Event()


def ears_on(script, words, pace=0.002, delay=0.0, **kw):
    """Ears on a fake mic playing `script` (levels); Whisper answers words(n speech blocks)."""
    hold, flag = {}, Flag()
    mic = Mic(flag, stream_factory=lambda cb: hold.setdefault("cb", cb))
    ears = Ears(cfg, speaker=flag, mic=mic)
    ears.mode = "name"
    ears.silence_seconds, ears.quick_silence, ears.speculate_after, ears.unfinished_silence = 1.0, 0.6, 0.25, 2.5
    ears.speech_test = lambda: (lambda b: float(np.abs(b).max()) > 0.1)
    ears.seen = []

    def whisper(audio):
        time.sleep(delay)
        n = sum(1 for i in range(0, len(audio), 1024) if np.abs(audio[i:i + 1024]).max() > 0.1)
        ears.seen.append(n)
        return words(n)
    ears.transcribe = whisper
    ears.wake_scores = lambda block: 0.0
    mic.start()

    def feed():
        time.sleep(0.05)
        for level in script:
            if callable(level):
                level()
                continue
            hold["cb"](blk(level), 1024, None, None)
            time.sleep(pace)
    threading.Thread(target=feed, daemon=True).start()
    return ears


Q, S = [0.0], [0.5]
e = ears_on(Q * 400 + S * 12 + Q * 40, lambda n: "What's the time?")
check("listen(wait=...): patient past the usual five seconds", e.listen(wait=120) == "What's the time?")
stop = threading.Event()
e = ears_on(Q * 60 + [stop.set] + Q * 400, lambda n: "x")
check("...and it gives way when JARVIS has something to say",
      e.listen(wait=120, give_up=stop.is_set) == "" and e.last_timing["gave_up"] is True, e.last_timing)
e = ears_on(S * 10 + Q * 40, lambda n: "Fine.")
check("whether Whisper was sure comes with the words", e.listen() == "Fine." and e.last_timing["sure"] is True)

say = lambda n: "Jarvis." if n <= 9 else "Jarvis, open Chrome."
e = ears_on(Q * 50 + S * 8 + Q * 60, say)
check("the name alone opens the conversation", e.wait_for_name() == "", e.seen)
e = ears_on(Q * 50 + S * 25 + Q * 60, say)
check("the name and a request in one breath", e.wait_for_name() == "open Chrome.", e.seen)
e = ears_on(Q * 20 + S * 100 + Q * 60, lambda n: "Jarvis, write me a long letter to the bank about it.")
got = e.wait_for_name()
check("a long request is recorded to its end, checked after its first words",
      got.startswith("write me") and len(e.seen) >= 2 and e.seen[0] < 45 and e.seen[-1] == 100, (got, e.seen))
talk = iter(["Did you see the match?", "It was great.", "Jarvis."])
e = ears_on(Q * 20 + (S * 20 + Q * 30) * 2 + S * 8 + Q * 60, lambda n: next(talk, "Jarvis."), pace=0.004)
check("other talk is let go, then the name is still heard", e.wait_for_name() == "" and len(e.seen) == 3, e.seen)
e = ears_on(Q * 20 + (S * 6 + Q * 2) * 25 + Q * 30 + S * 8 + Q * 60, lambda n: "Jarvis." if n < 20 else "And the news today is long.", pace=0.004)
check("a long speech is checked once, not all the way through", e.wait_for_name() == "" and len(e.seen) == 2, e.seen)
pressed = threading.Event()
e = ears_on(Q * 50 + [pressed.set] + Q * 500, lambda n: "x")
check("a key still opens it", e.wait_for_name(give_up=pressed.is_set) == "" and not e.seen)
e = ears_on(Q * 20 + S * 20 + Q * 30 + S * 20 + Q * 60, lambda n: "Jarvis, hello there.")
e.voice_id = types.SimpleNamespace(check=lambda audio: types.SimpleNamespace(who="not_you"))
got = []
t = threading.Thread(target=lambda: got.append(e.wait_for_name(give_up=pressed.is_set)), daemon=True)
pressed.clear(); t.start(); time.sleep(0.8); pressed.set(); t.join(3)
check("a voice that isn't the owner's isn't sent to Whisper just for talking", not e.seen, e.seen)
e = ears_on(Q * 20 + S * 20 + Q * 60, lambda n: "Hey Jarvis, hello there.")
e.voice_id = types.SimpleNamespace(check=lambda audio: types.SimpleNamespace(who="not_you"))
e.wake_scores = lambda block: 0.9 if block.max() > 0.1 else 0.0
check("...but a guest's 'Hey Jarvis' works", e.wait_for_name() == "hello there.", e.seen)
g = NameGate(lambda t: None, lambda b: 0.0, None)
for _ in range(4):
    g.begin(); g.missed()
g.begin()
check("a television: after four misses only a likely name is checked", not g.allow(np.zeros(16000)))
g.best = 0.1
check("...one the small model half hears", g.allow(np.zeros(16000)))

print("=== 5. a conversation that stays open ===")
import jarvis as jv


def verdict(who):
    f = Future()
    f.set_result(types.SimpleNamespace(who=who, score=0.5, seconds=2.0, label={"you": "you", "not_you": "guest"}.get(who, "unsure"),
                                       describe=lambda: who))
    return f


def talk(script, calls=(), think=None, voice=True, minutes=5, mode="name", clock=None):
    """Runs run_voice on scripted things heard: (text, who[, sure]) or "" for a quiet
    wait, or a function to call. Returns (what happened, jarvis)."""
    log = []
    j = jv.Jarvis.__new__(jv.Jarvis)
    values = {"wake_word.mode": mode, "voice.conversation_minutes": minutes}
    j.cfg = types.SimpleNamespace(assistant_name="Jarvis", skill_enabled=lambda k: False, address=lambda: "Sir", address_as="Sir",
                                  get=lambda k, d=None: values.get(k, cfg.get(k, d)))
    j.text_mode, j.speech, j.speaker, j.running, j.learner = False, None, None, True, None
    j.voice = types.SimpleNamespace(log=lambda *a: None, consider=lambda v: None, submit=lambda a: None, warm=lambda: None) if voice else None
    j.say = lambda t, pin=False: log.append(("say", t)) or True
    j._greet = lambda: None
    j._print_timing, j._prepare_acks = (lambda: None), (lambda *_a: None)
    j._voice_in_use, j._turn_lock = threading.Event(), threading.Lock()
    j.attention = Attention(j.cfg, voiceprint=voice)
    now = [1000.0]
    j._now = lambda: now[0]
    j.now = now
    j.brain = types.SimpleNamespace(think=think or (lambda t: f"re: {t}"), reset=lambda: None, cancel=lambda: log.append(("cancel",)),
                                    add_note=lambda t: log.append(("note", t)), forget_last_turn=lambda: log.append(("retract",)))
    script, calls = list(script), list(calls)
    ears = types.SimpleNamespace(prepare=lambda: None, last_timing={}, mic=types.SimpleNamespace(room=lambda: 0.0))

    def wait_for_name(give_up=None):
        log.append(("standing by",))
        return calls.pop(0) if calls else None

    def listen(wait=None):
        while script and callable(script[0]):
            script.pop(0)(j)
        if j._queued:
            ears.last_timing = {"gave_up": True}
            return ""
        item = script.pop(0) if script else ""
        if item == "":
            now[0] += wait or 5
            ears.last_timing = {"gave_up": False}
            return ""
        text, who, *sure = item
        now[0] += 3
        ears.last_timing = {"sure": sure[0] if sure else True}
        j._pending_voice = {"verdict": who if isinstance(who, Future) else verdict(who), "cut_in": False} if voice else None
        return text
    ears.wait_for_name, j.ears, j._listen_next = wait_for_name, ears, listen
    j.run_voice()
    return log, j


said = lambda log: [x[1] for x in log if x[0] == "say"]
log, _ = talk([("Hello.", "you"), ("What's the time?", "you"), "", ])
check("after the greeting it's listening, with no ENTER and no name",
      said(log) == ["re: Hello.", "re: What's the time?"] and log[-1] == ("standing by",), log)
gap = lambda s: (lambda j: j.now.__setitem__(0, j.now[0] + s))
log, _ = talk([("Hello.", "you"), gap(200), ("Go on.", "you")])
check("three quiet minutes later it still listens", said(log) == ["re: Hello.", "re: Go on."], log)
log, _ = talk([("Hello.", "you"), ""], calls=["open Chrome.", ""])
check("after five it needs the name; the name with a request is answered at once",
      said(log)[:2] == ["re: Hello.", "re: open Chrome."], log)
check("the name alone is answered with a word", any("Sir" in t for t in said(log)[2:]), log)
log, _ = talk([("Bye.", "you")])
check("bye closes it", said(log) == ["Standing by, Sir."] and log[-1] == ("standing by",), log)
log, _ = talk([("Hold on a minute.", "you")])
check("hold on pauses it until the name", len(said(log)) == 1 and log[-1] == ("standing by",)
      and "Jarvis" in said(log)[0], log)
log, _ = talk([("Hello.", "you"), gap(30), ("Pass the salt.", "not_you"), ("Is it raining?", "you")])
check("someone else in the room isn't answered", said(log) == ["re: Hello.", "re: Is it raining?"], log)
log, _ = talk([("Jarvis, who are you?", "not_you")])
check("...unless they use the name", said(log) == ["re: who are you?"], log)
log, _ = talk([("Fifty bat hello.", "you", False), ("What's the time?", "you")])
check("unclear words are asked again, not guessed at", "again" in said(log)[0].lower()
      and said(log)[1] == "re: What's the time?", log)


def slowly(who):
    """A voice check still running when the words are there, as it is live."""
    f = Future()
    threading.Timer(0.05, lambda: f.set_result(verdict(who).result())).start()
    return f


log, _ = talk([("Hello.", "you"), ("Mumble bat hello.", slowly("not_you"), False), ("What's the time?", "you")])
check("someone else's unclear words, just after a reply: no 'say it again' (29 Dec: three times)",
      said(log) == ["re: Hello.", "re: What's the time?"], log)
log, _ = talk([("Hello.", "you"), ("Mumble bat hello.", slowly("you"), False)])
check("...the owner's: asked again", "again" in said(log)[1].lower(), log)
log, _ = talk([("Hello.", "you"), gap(60), ("Tell her I'm coming.", "you")])
check("after a gap the model is told it may not be meant for it", any("(quiet)" in x[1] for x in log if x[0] == "note"), log)
log, _ = talk([("Hello.", "you"), gap(60), ("Tell her I'm coming.", "you")], think=lambda t: "(quiet)" if "her" in t else "Hi.")
check("...and its (quiet) is never spoken or kept", said(log) == ["Hi."] and ("retract",) in log, log)
log, _ = talk([("Hello.", "off"), ("And you?", "off"), gap(60), ("Anyone there?", "off")], voice=False)
check("no voiceprint: works for anyone while it's fresh, then by name", said(log) == ["re: Hello.", "re: And you?"], log)
log, _ = talk(["", ("Hello.", "you"), "", ""], calls=["", ""], mode="push")
check("push mode still works, and stays open", said(log) == ["re: Hello."], log)


def remind(j):
    def speak():
        with j._my_turn():
            j.say("Reminder, Sir: the kettle.")
    threading.Thread(target=speak, daemon=True).start()
    end = time.time() + 2
    while not j._queued and time.time() < end:
        time.sleep(0.005)


log, _ = talk([("Hello.", "you"), remind, ("Thanks.", "you")])
check("a reminder is spoken during a quiet open conversation, which then goes on",
      said(log) == ["re: Hello.", "Reminder, Sir: the kettle.", "re: Thanks."], log)

from core.brain import Brain
from core.memory import Memory
import tempfile
m = Memory(Path(tempfile.mkdtemp()) / "t.db")
b = Brain.__new__(Brain)
b.memory, b._notes, b._notes_lock = m, [], threading.Lock()
m.log_turn("user", "Hello."); m.log_turn("assistant", "Hi, Sir.")
time.sleep(0.01)
b._turn_began = time.time()
m.log_turn("user", "Tell her I'm coming."); m.log_turn("assistant", "(quiet)")
b.messages = [{"role": "user", "content": "Hello."}, {"role": "model", "text": "Hi, Sir."},
              {"role": "user", "content": "x", "said": "Tell her I'm coming.", "notes": ["The kettle is done.", jv.Jarvis.ASIDE]},
              {"role": "model", "text": "(quiet)"}]
b.forget_last_turn()
kept = [r["content"] for r in m.conn.execute("SELECT content FROM conversations")]
check("words for somebody else leave nothing behind, but an update for the next turn stays",
      len(b.messages) == 2 and b._notes == ["The kettle is done."] and kept == ["Hello.", "Hi, Sir."], (b.messages, b._notes, kept))

print("=== 6. teaching the name, and a headset ===")
from core import enrol
from core.attention import load_spellings, new_spelling

check("a new spelling is a word of its own", new_spelling("Charles.", "jarvis") == "charles"
      and new_spelling("Jarwis.", "jarvis") is None and new_spelling("Thank you.", "jarvis") is None
      and new_spelling("How are you doing?", "jarvis") is None)
heard = iter(["Jarvis.", "Charles.", "Charles", "Thank you.", "", "Jarwis.", "Charles.", "Chavez."])
path = Path(tempfile.mkdtemp()) / "name_spellings.json"
report = enrol.learn_name(lambda: next(heard, ""), "Jarvis", path, tell=lambda t: None, times=8)
check("teaching: what Whisper writes twice or more is kept", load_spellings(path) == {"charles"}, load_spellings(path))
check("...and it says how it went", report["understood"] == 2 and report["said"] == 7 and report["learned"] == ["charles"], report)
check("...so the name is then heard", called("Charles, open Word", "jarvis", load_spellings(path)) == "open Word")

from core.devices import DeviceWatch
ids, log = [("mic A", "out A")], []
w = DeviceWatch(lambda: ids[0], on_mic=lambda: log.append("mic"), on_speakers=lambda: log.append("speakers"))
w.look(); w.look()
check("nothing plugged in: nothing happens", log == [])
ids[0] = ("headset", "out A"); w.look()
check("a new microphone is noticed, once", (w.look(), log)[1] == ["mic"], log)
ids[0] = ("headset", "headset out"); w.look()
check("...and new speakers", log == ["mic", "speakers"], log)
ids[0] = (None, None); w.look(); ids[0] = ("headset", "headset out"); w.look()
check("a moment when Windows can't say changes nothing", log == ["mic", "speakers"], log)

opened = []
mic = Mic(None, stream_factory=lambda cb: opened.append(cb) or types.SimpleNamespace(stop=lambda: None, close=lambda: None))
mic.start()
mic._callback(blk(0.5), 1024, None, None)
mic.restart()
check("the microphone reopens while someone is listening to it", len(opened) == 2)
with mic.listening() as q:
    opened[-1](blk(0.2), 1024, None, None)
    check("...and the same listener hears the new one", abs(float(q.get(timeout=1)[1][0]) - 0.2) < 1e-6)

print("=== 7. when listening itself fails ===")
j = jv.Jarvis.__new__(jv.Jarvis)
spoken, waits, tries = [], [], []
j.cfg = types.SimpleNamespace(assistant_name="jarvis", get=lambda k, d=None: {"voice.follow_headset": False, "wake_word.mode": "name"}.get(k, d))
j.speaker = j.voice = j.learner = None
j.running, j.hud = True, types.SimpleNamespace(idle=lambda *a: None, failed=lambda *a: None)
j._prepare_acks, j._greet, j._converse = lambda *a: None, lambda: None, lambda first: "end"
j.say, j._pause = lambda t, **k: spoken.append(t), waits.append


def broken(give_up=None):
    tries.append(1)
    if len(tries) > 6:
        return None
    raise OSError("no microphone")


j.ears = types.SimpleNamespace(prepare=lambda: None, wait_for_name=broken)
j.run_voice()
check("a microphone that's gone is mentioned once, not over and over", len(spoken) == 1, spoken)
check("...and tried again, less and less often", len(waits) == 6 and waits == sorted(waits) and waits[-1] >= 10, waits)

print("=== 8. whose voice carries on ===")
from core.speaker import Follower


def follow(scores):                             # one score every 0.4 s, each over 0.8 s
    f, now = Follower(lambda audio: scores[int(audio[0])], accept=0.45), []
    for i in range(len(scores)):
        f.look(np.full(4, i), start=i * 0.4)
        now.append(f.left_at)
    return f, now


f, now = follow([0.6, 0.6, 0.55, 0.5, 0.6, 0.4, 0.6])
check("your own voice, a weak moment included, isn't cut", f.left_at is None and f.began_at == 0.0, now)
f, now = follow([0.6, 0.6, 0.3, 0.1, 0.05])
check("you stop, somebody else carries on: that's the end of your request", 1.2 <= f.left_at <= 1.5 and now[2] is None, now)
f, now = follow([0.6, 0.6, 0.1, 0.1, 0.6, 0.6])
check("...unless you go on", now[3] is not None and f.left_at is None, now)
f, now = follow([0.05, 0.1, 0.1, 0.4, 0.6, 0.6])
check("someone talking before you is left out of your request", f.left_at is None and abs(f.began_at - 1.2) < 1e-6, f.began_at)
f, now = follow([0.2, 0.2, 0.1, 0.05])
check("a guest's request is left alone", f.left_at is None and f.began_at == 0.0, now)
f, now = follow([None, 0.6, None, None])
check("a moment without a voice says nothing", f.left_at is None)

f = Follower(lambda a: 0.4 if a[0] < 0.1 else 0.6, accept=0.45)
for i, loud in enumerate([0.2, 0.2, 0.05, 0.05]):
    f.look(np.full(4, loud), start=i * 0.4)
check("a voice much like yours, but clearly quieter, isn't you either", f.left_at is not None and f.left_at < 1.5, f.left_at)
f = Follower(lambda a: 0.58, accept=0.45)
for i, loud in enumerate([0.2, 0.2, 0.05, 0.05, 0.05]):
    f.look(np.full(4, loud), start=i * 0.4)
check("...while you, just speaking lower, are", f.left_at is None)

f, now = Follower(lambda a: 0.7 if a[0] < 0.1 else 0.6, accept=0.45), []
for i in range(20):
    f.look(np.full(4, 0.2 if i < 3 else 0.06), start=i * 0.3)
    now.append(f.left_at)
check("a voice just like yours, but far quieter for four seconds: you had stopped",
      now[12] is None and f.left_at is not None and f.left_at < 1.8, now)
f.look(np.full(4, 0.2), start=6.0)
check("...unless you go on", f.left_at is None, f.left_at)

f, now = follow([0.05, 0.6, 0.1])
check("for the name alone one look each side is enough", f.left_at is None and f.began_at == 0.0 and f.mine()[0] == 0.4 and 0.8 <= f.mine()[1] <= 1.3, f.mine())
f = Follower(lambda a: 0.65 if a[0] < 0.21 else 0.2, accept=0.45)
for i, loud in enumerate([0.2, 0.2, 0.22, 0.22, 0.22]):
    f.look(np.full(4, loud), start=i * 0.4)
check("somebody talking over you, as loud as you: you haven't stopped", f.left_at is None)

O = [0.3]                                       # someone else, quieter
voices = lambda: Follower(lambda a: 0.05 + 0.55 * float(np.mean(np.abs(a) > 0.4)) if np.abs(a).max() > 0.2 else None, accept=0.45)
heard_lengths = []


def crowded(script, words):
    e = ears_on(script, words, pace=0.004)
    e.voice_id = types.SimpleNamespace(follower=voices, check=lambda a: types.SimpleNamespace(who="you"))
    return e


e = crowded(Q * 5 + S * 40 + O * 600, lambda n: "What's the time?")
t0 = time.time(); got = e.listen()
check("a talker in the room no longer holds the request open", got == "What's the time?" and time.time() - t0 < 1.5, (got, time.time() - t0))
check("...and their words aren't in it", 36 <= e.seen[-1] <= 50, e.seen)
e = crowded(Q * 5 + O * 40 + S * 40 + Q * 60, lambda n: "What's the time?")
e.listen()
check("...nor what they said just before", 36 <= e.seen[-1] <= 54, e.seen)
e = crowded(Q * 5 + S * 40 + O * 28 + S * 40 + Q * 60, lambda n: "I need you to open the" if n < 60 else "I need you to open the report.")
check("words that sound unfinished wait for you, over the talker", e.listen() == "I need you to open the report.", e.seen)
e = ears_on(Q * 5 + S * 40 + Q * 60, lambda n: "Fine, thanks.")
check("with no voiceprint nothing changes", e.listen() == "Fine, thanks.")

took = []
for follows in (False, True):
    e = crowded(Q * 20 + O * 100 + S * 25 + O * 700, None)
    e.transcribe = lambda audio: "Jarvis, open Chrome." if np.abs(audio).max() > 0.4 else "And the news today is long."
    if not follows:
        del e.voice_id.follower
    t0 = time.time(); got = e.wait_for_name(give_up=lambda: time.time() - t0 > 2)
    took.append((got, round(time.time() - t0, 1)))
check("its name, over somebody who goes on talking: heard as soon as it's your voice (and not without a voiceprint)",
      took[0][0] == "" and took[1][0] == "open Chrome.", took)
e = crowded(Q * 20 + O * 18 + S * 14 + O * 700, None)
sizes = []
e.transcribe = lambda audio: sizes.append((np.abs(audio) < 0.4).mean()) or ("Jarvis." if sizes[-1] < 0.75 else "she said so in the meeting Jarvis, the charges")
t0 = time.time(); got = e.wait_for_name(give_up=lambda: time.time() - t0 > 3)
check("...in the middle of their sentence: only your part is read, and their talk after it isn't recorded", got == "" and time.time() - t0 < 1.5 and sizes[0] < 0.75, (got, time.time() - t0, sizes))
for text, rest in {"Harvest festival. Jarvis.": "Jarvis.", "Today, hey Jarvis, open Chrome.": "hey Jarvis, open Chrome.",
                   "I was telling my father Jarvis.": None, "She showed Jarvis to me.": None, "Not the job.": None}.items():
    check(f"the name after somebody's words: {text!r}", called_inside(text, "jarvis") == rest, called_inside(text, "jarvis"))
e = crowded(Q * 20 + O * 14 + S * 24 + Q * 60, lambda n: "From Monday. Jarvis, what's the time?")
t0 = time.time(); got = e.wait_for_name(give_up=lambda: time.time() - t0 > 3)
check("...their last words, still in it, don't hide the name", got == "what's the time?", got)
e = crowded(Q * 20 + S * 24 + Q * 100, lambda n: "I like it. Jarvis was here.")
t0 = time.time(); got = e.wait_for_name(give_up=lambda: time.time() - t0 > 2)
check("...but when only you spoke, a name in the middle isn't a call", time.time() - t0 > 1.9, got)
e = crowded(Q * 20 + S * 600, lambda n: "And then I told them the whole story.")
t0 = time.time(); e.wait_for_name(give_up=lambda: time.time() - t0 > 2.5)
check("you, talking on to somebody else: checked once, not all the way through", len(e.seen) == 1, e.seen)
who = ["you"]
g = NameGate(lambda t: None, lambda b: 0.0, types.SimpleNamespace(check=lambda a: types.SimpleNamespace(who=who[0])))
for _ in range(6):
    g.begin(); g.missed()
check("a room full of talk: your voice is always worth a look, theirs isn't", g.allow(np.zeros(16000)) and not who.__setitem__(0, "unsure") and not g.allow(np.zeros(16000)))

print()
print("ALL GREEN" if not FAILED else f"{len(FAILED)} FAILED: {FAILED}", flush=True)
os._exit(bool(FAILED))
