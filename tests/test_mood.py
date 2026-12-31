"""Phase 11, feelings: what gives JARVIS one, how they fade and mix, the hidden
marks, the voice (one tone, always), sarcasm. No network, no model, no sound."""
import os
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
os.environ.setdefault("GEMINI_API_KEY", "test")
sys.path.insert(0, str(ROOT))
os.chdir(ROOT)
try:
    sys.stdout.reconfigure(encoding="utf-8")
except Exception:
    pass

import faulthandler
faulthandler.dump_traceback_later(90, exit=True)

import numpy as np

from core import mood
from core.config import Config
from core.memory import Memory
from core.mood import FEELINGS, Manner, Marks, Mood, clean, notice, voice_of

FAILED = []


def check(name, ok, detail=""):
    print(f"  {'PASS' if ok else 'FAIL'}  {name}" + (f"   {detail}" if detail != "" and not ok else ""), flush=True)
    if not ok:
        FAILED.append(name)


cfg = Config()
TMP = Path(tempfile.mkdtemp())
T = 1_000_000.0
MIN, HOUR = 60, 3600

print("=== 1. what gives a feeling ===")
GIVES = {
    "My proposal got approved!": {"joy", "pride"}, "I finally passed the exam": {"joy", "pride"}, "Good news, Jarvis.": {"joy"},
    "Mera promotion ho gaya": {"joy", "pride"},
    "My proposal was rejected.": {"sadness", "warmth"}, "I didn't get the job": {"sadness"}, "I have some bad news.": {"sadness"},
    "My grandfather passed away last night.": {"grief", "warmth"}, "I lost my mother": {"grief"}, "Meri nani guzar gayi": {"grief"},
    "My manager took credit for my work.": {"anger", "warmth"}, "They blamed me for everything": {"anger"}, "That's so unfair, they cheated me": {"anger"},
    "I'm not feeling well.": {"worry"}, "I have a fever": {"worry"}, "I'm exhausted": {"worry", "warmth"}, "Main bahut thak gaya hoon": {"worry"},
    "You won't believe what happened!": {"surprise"},
}
for text, wanted in GIVES.items():
    got = set(notice(text))
    check(f"{text!r}: {', '.join(sorted(wanted))}", wanted <= got, got)
for text in ("Play a sad song", "Show me the angry birds game", "What's the weather?", "How did Napoleon die?", "Delete the file.",
             "My battery died", "Explain grief in psychology", "What does unfair mean?", "Who won the match?", "Is it bad to skip breakfast?",
             "Set a timer for five minutes", "My phone died on me", "Did my proposal get approved?", "Write a story where my hero is rejected"):
    check(f"nothing in {text!r}", not notice(text), notice(text))

print("=== 2. fading and mixing ===")


def fresh():
    return Mood(Memory(":memory:"), cfg)


for name, half in {"surprise": MIN, "excitement": 10 * MIN, "anger": 10 * MIN, "frustration": 10 * MIN, "joy": 30 * MIN,
                   "worry": HOUR, "pride": HOUR, "sadness": 2 * HOUR, "grief": 24 * HOUR}.items():
    m = fresh()
    m.feel(name, 0.8, "", T)
    check(f"{name}: half gone after its time", abs(m.at(T + half)[name] - 0.4) < 0.01, m.at(T + half))
m = fresh()
m.feel("grief", 0.9, "", T); m.feel("surprise", 0.9, "", T)
morning = m.at(T + 9 * HOUR)
check("grief is there the next morning, surprise isn't", morning.get("grief", 0) > 0.5 and "surprise" not in morning, morning)
m.feel("joy", 0.8, "", T + HOUR)
now = m.at(T + HOUR)
check("good news on a day of grief: quiet joy, grief leads", 0 < now["joy"] < 0.3 and next(iter(now)) == "grief", now)
check("a restart doesn't wipe it", Mood(m.memory, cfg).at(T + HOUR) == now)
m.feel("bored", 0.5, "", T); m.feel("joy", 7, "", T + HOUR)
check("an unknown feeling is nothing, and none goes over 1", "bored" not in m.at(T) and max(m.at(T + HOUR).values()) <= 1)

m = fresh()
check("calm sends nothing", m.line(T) == "")
m.feel("sadness", 0.6, "something of theirs was turned down", T); m.feel("warmth", 0.4, "", T)
line = m.line(T)
check("the line", line == "[Your mood: sadness 0.6, warmth 0.4, because something of theirs was turned down.]", line)
check("...at most 30 tokens, whatever happens", all(len(x) <= 4 * 30 for x in [line, *[
    (lambda q: ([q.feel(f, 0.9, "x" * 300, T) for f in FEELINGS], q.line(T))[1])(fresh())]]))
check("...without the reason", m.line(T, why=False) == "[Your mood: sadness 0.6, warmth 0.4.]", m.line(T, why=False))

print("=== 3. the hidden marks ===")


def run(*chunks):
    f, out = Marks(), []
    for c in chunks:
        out += f.feed(c)
    return out + f.flush()


said = lambda parts: "".join(p for p in parts if isinstance(p, str))
felt = lambda parts: [p for p in parts if isinstance(p, dict)]
p = run("[sadness 0.6] Oh. I'm sorry.")
check("taken out and read", said(p) == "Oh. I'm sorry." and felt(p) == [{"sadness": 0.6}], p)
p = run("[sad", "ness 0", ".6] Oh. ", "I'm sorry. [jo", "y 0.4] But look at this.")
check("also when it comes in pieces, twice", said(p) == "Oh. I'm sorry. But look at this." and felt(p) == [{"sadness": 0.6}, {"joy": 0.4}], p)
p = run("[joy 0.5, pride 0.3] Yes!")
check("two at once", felt(p) == [{"joy": 0.5, "pride": 0.3}], p)
for odd in ("[bored] Hello.", "[joy] Hello.", "[calm] Hello.", "[bored 0.3] Hello.", "[Joy 0.7]Hello.", "[mood: joy 0.4] Hello.", "[joy0.3]Hello."):
    check(f"{odd!r}: never spoken", said(run(odd)) == "Hello.", run(odd))
for odd in ("[conversation ends] Hello.", "[content] Hello.", "[neutral 0.2] Hello.", "[You ran get_weather {\"place\": \"Pune\"}: 30] Hello."):
    check(f"GPT-OSS's own notes ({odd[:14]!r}): never spoken", said(run(odd)) == "Hello.", run(odd))
for keep in ("See reference [1] here.", "The array [3, 4] is short.", "An open [ bracket", "It costs [your price here for the item] now."):
    check(f"{keep!r}: left alone", said(run(keep)) == keep and clean(keep) == keep, run(keep))
check("an ordinary word isn't held back", run("Hello there")[0] == "Hello there")
check("a faint mark on a plain fact is calm, also after a strong one", Marks().feed("[joy 0.2] Canberra. [sadness 0.7, warmth 0.1] Oh. [excitement 0.0] So.") == [{}, "Canberra. ", {"sadness": 0.7}, "Oh. ", {}, "So."])
check("a whole text cleaned", clean("[joy 0.6] Done. [pride 0.2] Well done.") == "Done. Well done.")

print("=== 4. the voice: one tone, only pace, loudness and pauses ===")
BASE = Manner(8, 0, 0.3)
SHOWN = {"joy": (12, 3, .28), "excitement": (17, 4, .22), "sadness": (-3, -7, .5), "grief": (-8, -10, .65), "anger": (5, 5, .4),
         "frustration": (9, 3, .3), "worry": (2, -4, .4), "surprise": (13, 3, .3), "pride": (4, 1, .38)}
for name, wanted in SHOWN.items():
    check(f"{name} at its strongest is what he heard in the samples", voice_of({name: 1.0}, BASE) == Manner(*wanted), voice_of({name: 1.0}, BASE))
check("calm, or hardly anything: today's voice", voice_of({}, BASE) == BASE and voice_of({"joy": 0.15}, BASE) == BASE)
rng = np.random.default_rng(1)
worst = [voice_of({f: float(rng.random()) for f in rng.choice(FEELINGS, 4, replace=False)}, BASE) for _ in range(3000)]
check("3,000 mixtures stay inside the limits", all(-8 <= v.rate <= 17 and -10 <= v.volume <= 5 and .22 <= v.gap <= .65 for v in worst))
check("a manner has no pitch in it", Manner._fields == ("rate", "volume", "gap"))
step = voice_of({"grief": 1.0}, BASE, last=voice_of({"excitement": 1.0}, BASE))
check("from one sentence to the next at most 8 points", step.rate == 17 - 8, step)
check("Hindi: smaller steps", voice_of({"sadness": 1.0}, BASE, language="hindi").rate == 2 or voice_of({"sadness": 1.0}, BASE, language="hindi").rate == 3)

from core.voice_out import SpeechQueue, Speaker
from core.voice_cache import VoiceClips
asked = []


class Live:
    def synthesize(self, text, voice, rate, pitch):
        asked.append((text, rate, pitch))
        return text.encode()


spk = Speaker(cfg)
spk.live, spk.eleven_key, spk.eleven_voice = Live(), None, None
spk._live_ready = lambda: True
from core import voice_fx
tone = (np.sin(2 * np.pi * 200 * np.arange(voice_fx.SR) / voice_fx.SR) * 0.5).astype(np.float32)
voice_fx.decode = lambda *a, **k: np.concatenate([np.zeros(6000, np.float32), tone, np.zeros(20000, np.float32)])


def made(manner):
    import wave
    path = spk.render("I see.", TMP / f"c{time.perf_counter_ns()}", manner=manner)
    with wave.open(str(path)) as w:
        x = np.frombuffer(w.readframes(w.getnframes()), np.int16) / 32767
    return len(x) / voice_fx.SR, float(np.abs(x).max())


spk.clips = None
calm, quiet, loud = made(None), made(Manner(-8, -10, 0.65)), made(Manner(17, 5, 0.22))
check("quieter and louder, and the pause after", abs(quiet[1] / calm[1] - 0.9) < 0.01 and abs(loud[1] / calm[1] - 1.05) < 0.01
      and quiet[0] - calm[0] > 0.3 and calm[0] - loud[0] > 0.05, (calm, quiet, loud))
check("the pace goes to the voice, and the pitch is today's every time", [a[1] for a in asked] == ["+8%", "-8%", "+17%"]
      and {a[2] for a in asked} == {cfg.get("voice.tts_pitch")}, asked)
keys = {VoiceClips.key("I see.", "v", f"{m.rate:+d}%", "-4Hz", 0.6, m.gap, m.volume) for m in (BASE, Manner(8, -5, 0.3), Manner(4, 0, 0.3))}
check("two moods, two clips in the cache", len(keys) == 3)
check("...and the clips kept so far still fit", VoiceClips.key("I see.", "v", "+8%", "-4Hz", 0.6, 0.3) == VoiceClips.key("I see.", "v", "+8%", "-4Hz", 0.6, 0.3, 0))

print("=== 5. a reply through the brain ===")
from core import guests
from core.brain import Brain
from skills.registry import Registry


class FakeLLM:
    verbose = False

    def __init__(self):
        self.script, self.sent = [], []

    def _next(self, contents, config):
        from google.genai import types as G
        self.sent.append((contents("m"), config))
        item = self.script.pop(0) if self.script else "Right."
        return G.Part.from_text(text=item) if isinstance(item, str) else G.Part(
            function_call={"name": item[0], "args": item[1]}, thought_signature=b"x")

    def _wrap(self, part):
        return types.SimpleNamespace(usage_metadata=None, candidates=[types.SimpleNamespace(
            content=types.SimpleNamespace(parts=[part]), finish_reason=None)])

    def generate(self, contents, config, **kw):
        return self._wrap(self._next(contents, config)), "m"

    def stream(self, contents, config, **kw):
        from google.genai import types as G
        part = self._next(contents, config)
        if part.text:
            for i in range(0, len(part.text), 5):
                yield self._wrap(G.Part.from_text(text=part.text[i:i + 5])), "m"
        else:
            yield self._wrap(part), "m"

    def all_resting(self): return False
    def warm_up(self): pass


mem = Memory(TMP / "brain.db")
mem.set_state("greeted_day", time.strftime("%Y-%m-%d"))
from core import greeting
greeting.due = lambda *a, **k: {}
reg = Registry(cfg, mem)
reg.load_all()
for _n, _t in reg._tools.items():
    _t["handler"] = (lambda n: lambda **kw: "Couldn't: it broke." if n == "get_news" else f"{n}: fine")(_n)
brain = Brain(cfg, reg, mem, confirm_fn=lambda *a: False, verbose=False)
llm = brain.llm = FakeLLM()
brain.second = None


def ask(text, reply, **kw):
    llm.script = list(reply) if isinstance(reply, (list, tuple)) else [reply]
    order = []
    brain.on_feeling = lambda f: order.append(f)
    answer = brain.think(text, on_text=lambda t: order.append(t), **kw)
    return answer, order


words = lambda call: "\n".join(str(p.text or "") for c in call[0] for p in c.parts)
answer, order = ask("My proposal was rejected.", "[sadness 0.7] Oh. I'm sorry, Sir. [joy 0.4] Your next one is ready, though.")
heard = "".join(x for x in order if isinstance(x, str))
check("no mark is spoken, returned or kept", "[" not in heard + answer + "".join(m.get("text") or "" for m in brain.messages), (heard, answer))
check("...the feelings arrive in their places", [x for x in order if isinstance(x, dict)] == [{"sadness": 0.7}, {"joy": 0.4}]
      and "sorry" in "".join(x for x in order[order.index({"sadness": 0.7}):order.index({"joy": 0.4})] if isinstance(x, str)), order)
check("...and into its mood", brain.mood.at(time.time()).get("sadness", 0) >= 0.4)
check("Google gets the mood and why", "[Your mood: " in words(llm.sent[-1]) and "because" in words(llm.sent[-1]))
system = llm.sent[-1][1].system_instruction
ask("What's two plus two?", "Four.")
check("the system prompt is the same whatever the mood", llm.sent[-1][1].system_instruction == system)
check("only the newest message carries a mood", words(llm.sent[-1]).count("[Your mood:") == 1)
answer, order = ask("Tell me again.", "[bored] Four, Sir.")
check("an unknown mark goes, no error", answer == "Four, Sir.")
brain.think("Hi, who are you?", role="guest")
sent = words(llm.sent[-1]) + llm.sent[-1][1].system_instruction
check("a guest's request holds nothing of the owner's mood", "turned down" not in sent and "[Your mood" not in words(llm.sent[-1]))
llm.script = ["Right."]
brain.think("My proposal was rejected.", role="guest")
check("...a guest is felt with too, with a mood of their own", "[Your mood: " in words(llm.sent[-1]))
brain.guest_left()
brain.think("Hello", role="guest")
check("...gone when they've left", "[Your mood" not in words(llm.sent[-1]))
ask("And now?", "Fine.")


class FakeSecond:
    def __init__(self): self.sent = []
    def ready(self, *a, **k): return True

    def generate(self, model, system, messages, tools, **kw):
        self.sent.append(str(messages) + system)
        return FakeAnswer("[joy 0.5] Paris, Sir.", [])


import collections
FakeAnswer = collections.namedtuple("FakeAnswer", "text calls")
brain.second = FakeSecond()
brain._wants_simple = lambda *a: True
answer, order = ask("What's the capital of France?", "never")
check("the second service gets the feeling, never the reason", "[Your mood: " in brain.second.sent[-1] and "because" not in brain.second.sent[-1].split("[Your mood")[1][:80])
check("...and its marks are taken out too", answer == "Paris, Sir." and {"joy": 0.5} in order, (answer, order))
brain.second = None
del brain._wants_simple

m2 = brain.mood = fresh()
ask("Any news?", [("get_news", {"topic": str(i)}) for i in range(3)] + ["[frustration 0.5] It won't answer."])
check("the same step failing three times: frustration", m2.at(time.time()).get("frustration", 0) >= 0.5, m2.at(time.time()))
brain.mood = fresh()
mem.save_person("Anna", "wife")
ask("Anna is coming home today.", "Lovely.")
check("someone loved is mentioned: warmth", "warmth" in brain.mood.at(time.time()))
for rule in ("never at", "as a man", "you're an AI", "sarcastic only when"):
    check(f"the system prompt says it: {rule!r}", rule in system)
check("...a guest's prompt too, about hurting themselves", "hurt" in system and "hurt" in brain._guest_prompt())

print("=== 6. a spoken reply ===")
import jarvis as jv
from core.speech_stream import SentenceSplitter

spoken = []
j = jv.Jarvis.__new__(jv.Jarvis)
j.cfg, j.text_mode, j.running, j.guard = cfg, False, True, None
j.speaker = types.SimpleNamespace(clips=None, rate="+8%", gap=0.3)
j.speech = types.SimpleNamespace(say=lambda t, audio=None, keep=False, manner=None: spoken.append((t, manner)) or True, busy=False,
                                 start_turn=lambda: None, stop=lambda: None)
j._turn_heard, j._reacted, j._pending_voice = None, "", None
j._acks, j._ack_kinds, j._acks_started = {}, {}, set()
j._voice_in_use, j._confirming = threading.Event(), threading.Event()
j._arm_guard = lambda: None
j._forget_earlier_keys = lambda: None
j._interrupt_requested = lambda: False
brain.mood = fresh()
j.brain = brain
llm.script = ["[sadness 0.9] Oh. I'm sorry, Sir. You worked hard on that. [joy 0.6] But there's good news as well. We can still win it."]
j._think_and_speak("The result came.")
got = {t: m for t, m in spoken}
check("from sad to hopeful: two manners, in the right sentences", got["You worked hard on that."].rate < 4
      and got["We can still win it."].rate > 8 and "[" not in " ".join(got), spoken)
rates = [(m or BASE).rate for _t, m in spoken]
check("...and never a jump of more than 8", all(abs(a - b) <= 8 for a, b in zip(rates, rates[1:])), rates)
spoken.clear(); brain.mood = fresh(); llm.script = ["It's four o'clock."]
j._think_and_speak("What time is it?")
check("a plain answer: today's voice, so the kept clips fit", spoken == [("It's four o'clock.", None)], spoken)
spoken.clear(); brain.mood.feel("sadness", 0.9, "", time.time()); llm.script = ["It's four o'clock."]
j._think_and_speak("What time is it?")
check("no mark: the mood it's in", spoken[0][1] is not None and spoken[0][1].rate < 8, spoken)
q = SpeechQueue.__new__(SpeechQueue)
import inspect
check("a question to confirm has no manner to get wrong", "manner" not in inspect.signature(jv.Jarvis.say).parameters)

print("=== 7. a very little sarcasm ===")
m = fresh()
yes = [m.may_tease("What's the weather?", T + i) for i in range(300)]
gaps = np.diff([i for i, y in enumerate(yes) if y])
check("300 replies: never more than one in 15", 10 <= sum(yes) <= 20 and min(gaps) >= 15, (sum(yes), gaps))


def ready():
    m = fresh()
    for i in range(20):
        m.may_tease("Delete that.", T)      # counted, never allowed
    return m


for text in ("My grandfather passed away.", "I'm exhausted", "Delete that file", "Quick, I'm late!", "Send the email to Rahul", "I have a fever", "Hurry up"):
    check(f"never with {text!r}", not ready().may_tease(text, T))
m = ready(); m.feel("sadness", 0.5, "", T)
check("never while it's sad", not m.may_tease("What's the weather?", T))
check("never in a guest's first three exchanges", not ready().may_tease("What's the weather?", T, exchanges=2) and ready().may_tease("What's the weather?", T, exchanges=3))
m = ready()
check("'no sarcasm' is heard", m.asked_about_sarcasm("No sarcasm please.") and not m.may_tease("What's the weather?", T))
check("...and lasts after a restart", Mood(m.memory, cfg).sarcasm == 0)
m = ready(); m.feel("sadness", 0.12, "", T); m.asked_about_strength("Tone it down.")
check("toned down, a sad moment is still no time for jokes", not m.may_tease("What's the weather?", T))
m = fresh(); m.asked_about_sarcasm("Be a bit more sarcastic.")
check("'more' and 'less'", m.sarcasm > 0.07 and (m.asked_about_sarcasm("a little less sarcasm"), m.sarcasm)[1] < 0.14 and not m.asked_about_sarcasm("What is sarcasm?"))
brain.mood = ready()
ask("What's the weather?", "Still raining.")
check("only then is the model told it may", "sarcastic" in words(llm.sent[-1]))
ask("What's the weather?", "Still raining.")
check("...not two in a row", "sarcastic" not in words(llm.sent[-1]))
for i in range(12):
    mem.remember("joke", f"The printer joke number {i}.", "joke")
jokes = [r for r in mem.conn.execute("SELECT * FROM facts WHERE kind='joke'")]
check("ten running jokes at most, the newest", len(jokes) == 10 and "number 11" in jokes[-1]["fact"])
first = [mem.joke(T + i) for i in range(12)]
check("never the same one twice in a day", len(set(first[:10])) == 10 and first[10] is None and mem.joke(T + 25 * HOUR))
check("jokes aren't facts about the user, nor recalled as such", "printer" not in mem.profile_block() and not mem.related("The printer is broken"))

print("=== 8. short when they're busy ===")
m = fresh()
m = fresh(); m.feel("joy", 0.8, "a win", T)
check("'tone it down': half of everything", m.asked_about_strength("Tone it down a little, Jarvis.") and abs(m.at(T)["joy"] - 0.4) < 0.01 and m.softened({"joy": 0.8}) == {"joy": 0.4}, (m.strength, m.at(T)))
check("...once more: a quarter; and back up again", (m.asked_about_strength("Don't be so dramatic."), m.strength)[1] == 0.25 and (m.asked_about_strength("Show more feeling"), m.strength)[1] == 0.5)
check("...none at all, if that's what they want", m.asked_about_strength("Stop being so emotional.") and m.strength == 0.25 and m.asked_about_strength("No feelings, please.") and m.at(T) == {} and m.softened({"joy": .8}) == {})
check("...and out of nothing back to all", m.asked_about_strength("You can be emotional again") and m.strength == 1.0)
check("a text to be toned down isn't about JARVIS", not any(m.asked_about_strength(x) for x in ("Tone it down in the second paragraph of the report", "Tone down the language in that email", "What does emotional mean?", "Write a more emotional ending")) and m.strength == 1.0)
kept = Memory(TMP / "strength.db"); Mood(kept, cfg).asked_about_strength("Tone it down.")
check("...kept for the next time", Mood(kept, cfg).strength == 0.5)
m = fresh(); m.asked_about_strength("No feelings, please.")
check("...and with none, the words are told so too", "matter-of-fact" in m.line(T) and "matter-of-fact" not in fresh().line(T))
brain.mood = fresh()
ask("Tone it down, Jarvis.", "Of course, Sir.")
_a, order = ask("I got the job!", "[joy 0.8] Congratulations, Sir!")
check("said to JARVIS: half in the voice as well", brain.mood.strength == 0.5 and {"joy": 0.4} in order, order)
brain.mood = fresh()

check("'not now': short for a while", (m.hear("Not now, I'm busy.", T), "short" in m.line(T + 60))[1] and "short" not in m.line(T + HOUR))
m = fresh()
m.hear("No.", T); m.hear("Fine.", T + 5)
check("two very short answers: the same", "short" in m.line(T + 10))
m = fresh()
m.hear("Stop.", T); m.hear("What's the weather in Pune today?", T + 5)
check("...one isn't enough", "short" not in m.line(T + 10))
m = fresh()
m.hear("Open Chrome.", T); m.hear("Volume up.", T + 5)
check("...nor are two short orders", "short" not in m.line(T + 10))

from core.reactions import kind_for, LINES
check("the first reaction fits", [kind_for(t) for t in ("My grandfather passed away.", "My manager took credit for my work.", "You won't believe what happened!")] == ["sorry", "unfair", "really"])
check("...in all three languages", all(LINES[lang].get(k) for lang in LINES for k in ("sorry", "unfair", "really")))

print()
print("ALL GREEN" if not FAILED else f"{len(FAILED)} FAILED: {FAILED}", flush=True)
os._exit(bool(FAILED))
