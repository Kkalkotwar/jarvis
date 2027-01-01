"""What the 31 Dec live test found (its log). No network, no audio, seconds."""
import os
import sys
import threading
import time
import types
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
for _key in ("GROQ_API_KEY", "TAVILY_API_KEY", "BRAVE_API_KEY", "SERPER_API_KEY", "OPENROUTER_API_KEY"):
    os.environ[_key] = ""
os.environ["GEMINI_API_KEY"] = "test"
os.environ["JARVIS_SERVICE"] = "google"
sys.path.insert(0, str(ROOT))
os.chdir(ROOT)
try:
    sys.stdout.reconfigure(encoding="utf-8")
except Exception:
    pass

FAILED = []


def check(name, ok, detail=""):
    print(f"  {'PASS' if ok else 'FAIL'}  {name}" + (f"   {detail}" if detail != "" and not ok else ""), flush=True)
    if not ok:
        FAILED.append(name)


def part(title, fn):
    print(f"=== {title} ===", flush=True)
    try:
        fn()
    except Exception as e:
        import traceback
        traceback.print_exc()
        check(f"{title}: ran to its end", False, f"{type(e).__name__}: {e}")


def the_owner_stays_the_owner():
    from core.guests import Room

    r = Room(voiceprint=True)
    check("'Jarvis.' as the first word of the day, too short to know the voice: the owner",
          r.role("unsure", 0.5, "Jarvis.", 10.0, score=0.38) == "owner")
    r = Room(voiceprint=True); r.answered("owner", 100.0)
    check("'What?' a while after an answer: the owner", r.role("unsure", 0.5, "What?", 140.0, score=0.27) == "owner")
    check("'Okay, great.': the owner", r.role("unsure", 1.4, "Okay, great.", 160.0, score=0.44) == "owner")
    check("nobody else is thought to be about after that", not r.guest_about(170.0))
    check("nearly sure, in the owner's open conversation: the owner",
          r.role("unsure", 1.8, "Tell me about black holes.", 110.0, score=0.43) == "owner")
    check("...asking for something private: still asked to say it again",
          r.role("unsure", 1.8, "Read my emails.", 112.0, score=0.43) == "unsure")
    r = Room(voiceprint=True); r.answered("owner", 100.0)
    check("the real guest's scores (0.30 over 2 s, 0.38 over 3.6) stay a guest",
          r.role("unsure", 1.8, "Tell me about black holes.", 105.0, score=0.37) == "guest"
          and r.role("unsure", 2.0, "Tell me about black holes.", 105.0, score=0.295) == "guest"
          and r.role("unsure", 3.6, "Tell me about black holes.", 105.0, score=0.378) == "guest")
    r.answered("guest", 106.0)
    check("...and then they're about", r.guest_about(300.0))
    check("...and their 'Okay.' is theirs", r.role("unsure", 0.5, "Okay.", 108.0, score=0.30) == "guest")
    r = Room(voiceprint=True); r.answered("owner", 100.0)
    check("a short request in a voice unlike his: a guest", r.role("unsure", 0.7, "And tomorrow?", 130.0, score=0.12) == "guest")
    r.answered("guest", 131.0)
    check("...but that isn't somebody else in the room for ten minutes", not r.guest_about(135.0))


def google_lines_that_died():
    from skills import google_services as gs

    made = []

    class Line:
        def __init__(self, dies=False):
            self.dies, self.asked = dies, 0
            made.append(self)

        def request(self, uri, method="GET", **k):
            self.asked += 1
            if self.dies:
                raise ConnectionAbortedError(10053, "An established connection was aborted by the software in your host machine")
            return "answer"

    clock = [0.0]
    c = gs._Connections("creds", new=Line, clock=lambda: clock[0])
    check("a request works", c.request("u") == "answer" and len(made) == 1)
    clock[0] = 20.0
    check("the next uses the same line", c.request("u") == "answer" and len(made) == 1)
    made[0].dies = True
    check("a line cut while idle: asked again on a new one, nobody notices", c.request("u") == "answer" and len(made) == 2)
    check("...and the dead one is gone", c.request("u") == "answer" and made[0].asked == 3 and len(made) == 2, (made[0].asked, len(made)))
    clock[0] = 200.0
    c.request("u", method="POST")
    check("sending something never risks an old line", len(made) == 3, len(made))
    made[-1].dies = True
    try:
        c.request("u", method="POST")
        twice = True
    except ConnectionAbortedError:
        twice = False
    check("...and is never sent twice by itself", not twice and made[-1].asked == 2)
    said = gs._fail("read your email", ConnectionAbortedError(10053, "An established connection was aborted"))
    check("the failure in plain words, with no cause made up", "connection to Google" in said and "10053" not in said
          and "try" in said.lower(), said)


def pages_that_close():
    from core import panels
    from skills import visuals

    class Win:
        def __init__(self): self.open = True
        def destroy(self): self.open = False

    a, b = Win(), Win()
    visuals._windows.clear()
    visuals._windows.update({"bench-press-dashboard": a, "pune-goa-route": b})
    visuals._titles.update({"bench-press-dashboard": "Bench Press Dashboard", "pune-goa-route": "Pune to Goa"})
    check("'close this bench press dashboard now' is understood",
          panels.asked("Close this bench press dashboard now.") == ("close", "bench press dashboard"),
          panels.asked("Close this bench press dashboard now."))
    check("'Okay, close the dashboard.' too", panels.asked("Okay, close the dashboard.") == ("close", "dashboard"))
    check("no such page: said so, nothing closed", visuals.close_page("weather") == "" and a.open and b.open)
    check("the page closes", visuals.close_page("dashboard") == "Bench Press Dashboard" and not a.open and b.open)
    check("...and is really gone", "bench-press-dashboard" not in visuals._windows)
    visuals._last[:] = "pune-goa-route", time.monotonic()
    check("'close it' closes the one that just came up", visuals.close_page("") == "Pune to Goa" and not b.open)
    check("...then there's nothing", visuals.close_page("") == "")
    from skills import system_control as sc
    c = Win(); visuals._windows["sales-dashboard"] = c; visuals._titles["sales-dashboard"] = "Sales Dashboard"
    said = sc.close_app("Sales Dashboard")
    check("close_app knows JARVIS's own pages", not c.open and "Closed" in said, said)
    said = sc.close_app("zzz-no-such-thing")
    check("nothing to close: it says NOT closed", "NOT CLOSED" in said.upper(), said)


def words_for_the_window():
    from core import window

    for words, theme in {"Change to red team.": "red", "Shift it to blue bar.": "cyan", "Change to the red theme.": "red",
                         "Shift to blue theme.": "cyan", "Change it to blue back.": "cyan", "Switch to calm team.": "calm",
                         "Go back to blue.": "cyan", "Shift it back to blue.": "cyan", "Change the team to red.": "red"}.items():
        check(f"theme: {words}", window.asked(words) == ("theme", theme), window.asked(words))
    for words in ("Tell me about the red team.", "What's a red team exercise?", "Change the chart to blue.", "Open the blue folder.", "Email the red team."):
        check(f"not the theme: {words}", (window.asked(words) or ("",))[0] != "theme", window.asked(words))


def how_long_a_document():
    from skills import documents as d

    for words, pages in {"Write a two page document on how solar panels work.": 2, "Make me a 3-page report on batteries.": 3,
                         "Write a document about tea.": 0, "I want five pages on wind power.": 5, "Open page two.": 0,
                         "Create a one page summary.": 1, "Write a document of 2 to 3 pages on gears.": 3}.items():
        check(f"pages: {words}", d.pages_asked(words) == pages, d.pages_asked(words))
    short = "# Solar\n" + "word " * 250
    check("two pages asked, half a page written: the writer does it", d.too_short(short, "Write a two page document on solar panels."))
    check("...enough written: kept", not d.too_short("word " * 900, "Write a two page document on solar panels."))
    check("a document on a subject, a few lines written: the writer does it", d.too_short(short, "Create a document on how solar panels work."))
    check("'save that as a document': what was said is what's saved", not d.too_short(short, "Save that as a document."))
    check("...'put this table in Word' too", not d.too_short(short, "Put this table in a Word document."))
    check("...a short note stays short", not d.too_short(short, "Write a short note about the meeting."))
    check("two pages in words, for the writer", "900" in d.length_line(2) and "2 pages" in d.length_line(2), d.length_line(2))
    seen = {}
    was = d._draft, d._target, d.background.run, d._remember
    d._target = lambda *a: (Path("x.docx"), "")
    d._remember = lambda *a, **k: None
    d.background.run = lambda label, work: work()
    d._draft = lambda title, brief, target, toc, opened: seen.update(brief=brief)
    d._reg = types.SimpleNamespace(user_text="Write a two page document on how solar panels work.")
    try:
        said = d.create_document("Solar", content=short)
    finally:
        d._draft, d._target, d.background.run, d._remember = was
        d._reg = None
    check("the writer gets the user's words, the length and what was written", "two page document on how solar" in seen.get("brief", "")
          and "900" in seen["brief"] and "word word" in seen["brief"], seen)
    check("...and JARVIS says it's being written, not done", "Drafting" in said, said)


def what_was_heard():
    from core.voice_in import is_stop_request, sounds_unfinished

    for t in ("Tell me one thing, are there any new", "Tell me one thing, are there any new.", "Do I have any", "Show me the latest."):
        check(f"more is coming: {t!r}", sounds_unfinished(t))
    for t in ("What's new?", "Is there anything new?", "Anything new?", "This laptop is new.", "Nothing new."):
        check(f"finished: {t!r}", not sounds_unfinished(t))
    for t in ("I said you stop.", "I said stop.", "I told you to stop.", "I said stop it, Jarvis.", "You stop."):
        check(f"a stop: {t!r}", is_stop_request(t))
    for t in ("I said you stop the music at ten.", "I told you to stop by the shop."):
        check(f"not a stop: {t!r}", not is_stop_request(t))
    import jarvis as jv
    for t, kind in {"We can talk later.": "end", "Okay, we'll talk later.": "end", "We will come back by Jarvis.": "end", "Talk to you later, Jarvis.": "end",
                    "See you later.": "end", "I'll talk to you tomorrow.": "end", "Bye bye Jarvis, thank you.": "end",
                    "Can we talk later about the budget?": None, "Remind me to talk to Ravi later.": None, "What does see you later mean?": None}.items():
        check(f"farewell: {t}", jv.exit_intent(t) == kind, jv.exit_intent(t))


def which_language():
    from core import language as L

    for t, cur, want in (("Okay, back to English.", "hindi", "english"), ("Back to English now, please.", "hindi", "english"), ("Speaking Hindi now.", "english", "hindi"),
                         ("English again.", "hindi", "english"), ("Let's go back to Hindi.", "english", "hindi")):
        check(f"{t} -> {want}", L.requested(t, cur) == want, L.requested(t, cur))
        check("...and it's only that", L.only_switch(t))
    check("the page in English isn't a switch", L.requested("Translate it back to English.", "hindi") is None, L.requested("Translate it back to English.", "hindi"))
    for t in ("Speak in Hindi and tell me the weather.", "Can you explain gravity in Hindi?"):
        check(f"more than a switch: {t}", not L.only_switch(t))
    check("it answers in the new language", "अंग्रेज़ी" not in L.switched("english", "Sir") and "हिंदी" in L.switched("hindi", "Sir"), L.switched("hindi", "Sir"))


def two_openers():
    from core.reactions import without_opener

    N = ("Sir", "Boss")
    for said, left in {"Sure thing, Sir.": "", "Of course, Sir. ": "", "Certainly, Sir—the meeting is at five.": "The meeting is at five.",
                       "Absolutely, Boss.": "", "Sure thing, Sir. It's done.": "It's done.", "Sure, it's done.": "It's done.",
                       "Great question about tea.": "Great question about tea.", "Of course the moon is far.": "Of course the moon is far."}.items():
        check(f"after 'Sure, Sir.': {said!r}", without_opener(said, N) == left, without_opener(said, N))


def busiest_programs():
    from skills import system_control as sc

    t = time.monotonic()
    rows = sc._busiest_processes(5)
    took = time.monotonic() - t
    check("the busiest programs in two seconds", took < 2.0, took)
    check("...with names, load and memory", len(rows) == 5 and all(r["name"] and r["cpu"] >= 0 and r["memory_gb"] >= 0 for r in rows), rows)
    check("...each program once, however many parts it runs in", len({r["name"].lower() for r in rows}) == 5, rows)
    import psutil
    me = psutil.Process()
    mine = next((r for r in sc._all_processes() if r[0] == me.pid), None)
    check("...the figures agree with Windows' own", mine and abs(mine[3] - me.memory_info().rss) < 60e6, (mine, me.memory_info().rss))


def what_it_runs_on():
    from core.brain import about_itself, asks_about_itself

    for t in ("Which model are you using?", "Which model read the screen?", "How much credit do we have left?", "How many credits did you use from OpenRouter?",
              "Are you using Kimi?", "How much money have we spent on OpenRouter?"):
        check(f"about itself: {t}", asks_about_itself(t))
    for t in ("Build a machine learning model.", "What's the credit card limit?", "Which phone model should I buy?", "Explain the Bohr model."):
        check(f"not: {t}", not asks_about_itself(t))
    cfg = types.SimpleNamespace(service="openrouter", models=["openai/gpt-oss-120b@groq"], strong_models=["openai/gpt-oss-120b@crusoe/bf16"],
                                writing_models=["moonshotai/kimi-k3.2-flash@modal/mxfp4"], screen_models=["google/gemma-4-31b-it@modelrun/fp4"],
                                get=lambda k, d=None: {"assistant.openrouter.quick": ["openai/gpt-oss-20b@coreweave/fp4"]}.get(k, d))
    said = about_itself(cfg, (7.12, "limit"), 0.21)
    check("each job's model in words fit to be spoken", "Gemma 4 31B" in said and "Kimi K3.2 Flash" in said and "GPT-OSS 120B" in said
          and "/" not in said.replace("and/or", "") and "@" not in said, said)
    check("...the credit left and used", "7.1" in said and "0.21" in said, said)
    check("...unknown credit isn't made up", "isn't known" in about_itself(cfg, (None, ""), 0.0), about_itself(cfg, (None, ""), 0.0))


def quicker_second_try():
    from core import gemini

    class Cfg:
        service, model_key, models = "google", "GEMINI_API_KEY", ["a", "b"]
        def __init__(self, **k): self.k = k
        def get(self, k, d=None): return self.k.get(k, d)
        def secret(self, k, d=""): return "x"
    g = gemini.Gemini(Cfg(), verbose=False)
    check("Google: the next model after 6 s, as before", g.hedge_after == 6)
    c = Cfg(**{"assistant.openrouter.hedge_after_seconds": 2.0, "assistant.hedge_after_seconds": 6})
    c.service, c.model_key = "openrouter", "OPENROUTER_API_KEY"
    g = gemini.Gemini(c, verbose=False)
    check("OpenRouter: after 2 s, its answers start within one", g.hedge_after == 2.0 and g.hedge_slow <= 1.2, (g.hedge_after, g.hedge_slow))


def never_said_quiet():
    import jarvis as jv

    check("'(quiet)' is known however it's written", all(jv.Jarvis._is_quiet(t) for t in ("(quiet)", "(Quiet).", "quiet")))
    from core.attention import Attention
    from core.config import Config
    a = Attention(Config(), voiceprint=True)
    a.open(0.0); a.replied(0.0)
    check("the owner asking for something after a gap: for JARVIS", not a.decide("Okay, do one thing, or tell me.", "you", True, 60.0).aside)
    check("...a question too", not a.decide("What's the weather like?", "you", True, 90.0).aside)
    check("...a remark may be for somebody else", a.decide("I'm coming down in a minute.", "you", True, 130.0).aside)


def two_listeners():
    """Parakeet hears first; Whisper is asked only when it's unsure (spoken Hindi)."""
    import numpy as np
    from core import parakeet
    from core.config import Config
    from core.voice_in import Ears

    cfg = Config()
    ears = Ears(cfg, mic=types.SimpleNamespace())
    asked = []

    class First:
        said = ("What's my battery at?", -0.01)
        def hear(self, audio, names): asked.append(("parakeet", names)); return self.said

    class Second:
        said, logprob, silent = "What is the weather like today?", -0.4, 0.1
        def transcribe(self, audio, **k):
            asked.append(("whisper", ""))
            return ([types.SimpleNamespace(text=self.said, avg_logprob=self.logprob, no_speech_prob=self.silent)] if self.said else []), None

    ears.parakeet, ears._whisper = First(), Second()
    audio = np.zeros(16000, "float32")
    check("a sure answer: Whisper isn't asked", ears.transcribe(audio) == "What's my battery at?" and [a[0] for a in asked] == ["parakeet"], asked)
    check("...it's told the names to expect", "Jarvis" in asked[0][1], asked)
    check("...and it was sure", ears._was_sure("What's my battery at?"))
    First.said = ("Aaj ka mausam kaisa hey", -0.31)
    check("spoken Hindi: Whisper puts it into English", ears.transcribe(audio) == "What is the weather like today?" and ears._was_sure("What is the weather like today?"))
    First.said, Second.said = ("What's the weather like today in the city?", -0.27), "What the weather like to day in the city?"
    check("English in noise, both much the same: the better listener's words", ears.transcribe(audio) == "What's the weather like today in the city?")
    First.said, Second.said, Second.logprob = ("Kuch bhi nahin", -0.4), "Something nobody said.", -1.3
    text = ears.transcribe(audio)
    check("neither is sure: asked again, not made up", text == "Kuch bhi nahin" and not ears._was_sure(text), text)
    First.said, Second.said = ("Mm-hmm.", -0.22), ""
    check("a word in the noise that Whisper calls silence: nothing", ears.transcribe(audio) == "")
    First.said, Second.said, Second.logprob = ("Hey Zaravis", -0.31), "Hey Jarvis.", -0.4
    check("either of them heard the name: that's the name", ears.transcribe(audio) == "Hey Jarvis." and ears._was_sure("Hey Jarvis."))
    First.said, Second.said, Second.logprob = ("Hey Jarvis.", -0.62), "He is Arvis.", -0.75
    check("...the other way round", ears.transcribe(audio) == "Hey Jarvis." and ears._was_sure("Hey Jarvis."))
    First.said, Second.said, Second.logprob = ("Hey Travis", -0.31), "Hey Jarvis.", -1.3
    First.said, Second.said, Second.logprob = ("Jarvis, aaj ka mausam kaisa hey", -0.31), "Jarvis, what is the weather like today?", -0.4
    check("the name and then Hindi: Whisper's English", ears.transcribe(audio) == "Jarvis, what is the weather like today?")
    Second.said = "What is the weather like today?"
    check("...and the name isn't lost if only the first heard it", ears.transcribe(audio) == "Jarvis, What is the weather like today?", ears.transcribe(audio))
    First.said, Second.said, Second.logprob = ("Hey Travis", -0.31), "Hey Jarvis.", -1.3
    check("...not on a wild guess", ears.transcribe(audio) == "Hey Travis")
    First.said, Second.said, Second.logprob, asked[:] = ("", None), "Hey Jarvis.", -0.5, []
    check("standing by, nothing made out: Whisper has its look too, as before", ears.first_words(audio) == "Hey Jarvis." and len(asked) == 2, asked)
    First.said = ("These are the beasts.", -0.19)
    check("...or it isn't quite sure", ears.first_words(audio) == "Hey Jarvis.")
    First.said, asked[:] = ("Hey Travis, how was the service?", -0.16), []
    check("...sure that it was 'Hey Travis': it stays Travis, whatever Whisper would say", ears.first_words(audio) == "Hey Travis, how was the service?" and len(asked) == 1, asked)
    check("'Zarvis' is the name too", ears.called("Hey Zarvis.") == "")
    First.said, asked[:] = ("Hey Zoey, come here.", -0.4), []
    ears.first_words(audio)
    check("...one look of each, not two", [a[0] for a in asked] == ["parakeet", "whisper"], asked)
    Second.said = "We talked about the harvest."
    First.said = ("We talked about the harvest festival.", -0.02)
    check("...other talk stays other talk", ears.called(ears.first_words(audio)) is None)
    First.said, asked[:] = ("Jarvis, open Chrome.", -0.02), []
    check("...the name heard at once: no second look", ears.first_words(audio) == "Jarvis, open Chrome." and [a[0] for a in asked] == ["parakeet"], asked)
    ears.listen = lambda **k: "Service, what is the weather like today?"
    check("called, but the name is misspelt in the whole request: the request isn't lost", ears.wait_for_name() == "Service, what is the weather like today?")
    ears.listen = lambda **k: "Zaravis."
    check("...the name alone is still just the name", ears.wait_for_name() == "")
    First.said, asked[:] = ("", None), []
    check("a noise is nothing: no words, no second look", ears.transcribe(audio) == "" and [a[0] for a in asked] == ["parakeet"], asked)
    First.said = ("Stop.", -0.05)
    check("a quick 'Stop.' over JARVIS", ears.transcribe_word(audio) == ("Stop.", True))
    First.said, Second.said, Second.logprob, Second.silent = ("", None), "Strobe.", -0.8, 0.2
    check("...one it didn't catch: Whisper has a look, as before", ears.transcribe_word(audio) == ("Strobe.", True))
    ears.parakeet = None
    Second.said, Second.logprob = "Open Chrome.", -0.3
    check("without the new model: Whisper, as before", ears.transcribe(audio) == "Open Chrome.")

    class Broken:
        def hear(self, *a): raise RuntimeError("gone")
    ears.parakeet = Broken()
    check("it breaks: Whisper takes over", ears.transcribe(audio) == "Open Chrome." and ears.parakeet is None)
    check("the files are checked by their fingerprints", set(parakeet.FILES) == {"encoder.int8.onnx", "decoder.int8.onnx", "joiner.int8.onnx", "tokens.txt"}
          and all(len(h) == 64 for h in parakeet.FILES.values()))
    here = parakeet.folder(cfg)
    if parakeet.ready(cfg):
        import wave
        p = parakeet.Parakeet(cfg)
        check("the real one: silence is nothing", p.hear(np.zeros(16000, "float32"), "Jarvis")[0] == "")
        noise = np.random.default_rng(1).normal(0, 0.02, 32000).astype("float32")
        check("...noise is nothing", p.hear(noise, "Jarvis, Gmail")[0] == "")
    else:
        print(f"  (the model isn't in {here}: the real one not tried)")


def two_voice_lines():
    from core.live_voice import TwoLines

    class Line:
        def __init__(self, waits, fails=False):
            self.waits, self.fails, self.asked, self.opened, self.closed = list(waits), fails, [], 0, False
        is_open, connects = True, 1
        def open(self): self.opened += 1
        def close(self): self.closed = True
        def synthesize(self, text, voice, rate="", pitch=""):
            self.asked.append(text)
            time.sleep(self.waits.pop(0) if self.waits else 0.02)
            if self.fails:
                raise ConnectionError("no audio")
            return f"{id(self)}".encode()

    def timed(lines, text="Hello."):
        t = time.monotonic()
        try:
            return lines.synthesize(text, "v", "+0%", "+0Hz"), time.monotonic() - t
        except Exception as e:
            return e, time.monotonic() - t
    a, b = Line([0.05]), Line([])
    two = TwoLines(a, b, after=0.2)
    two.open()
    check("both lines are kept ready", a.opened == b.opened == 1)
    got, took = timed(two)
    check("a quick sentence: one line", got == str(id(a)).encode() and not b.asked and took < 0.15, took)
    a.waits = [1.0]
    got, took = timed(two)
    check("a slow one: the second line is asked and wins", got == str(id(b)).encode() and 0.2 < took < 0.45, took)
    got, took = timed(two, "Next.")
    check("...the next sentence doesn't wait for the slow one", got == str(id(b)).encode() and took < 0.15 and "Next." not in a.asked, took)
    a, b = Line([], fails=True), Line([])
    got, took = timed(TwoLines(a, b, after=0.5))
    check("the first fails at once: so does the sentence, for the next voice to take", isinstance(got, ConnectionError) and not b.asked, got)
    a, b = Line([0.3], fails=True), Line([0.3])
    got, took = timed(TwoLines(a, b, after=0.1))
    check("it fails after the second was asked: that one's answer", got == str(id(b)).encode(), got)
    a, b = Line([0.2], fails=True), Line([0.2], fails=True)
    got, took = timed(TwoLines(a, b, after=0.1))
    check("both fail: said so", isinstance(got, ConnectionError), got)
    two = TwoLines(a, b); two.close()
    check("both close", a.closed and b.closed)
    from core.speech_stream import SentenceSplitter
    from core.config import Config
    n = int(Config().get("voice.first_chunk_min_chars"))
    said = list(SentenceSplitter(n).feed("The river garden is ready for the market, and after that the signal goes to the bridge near the station. "))
    check("a long opening sentence starts with its first part", len(said) == 2 and said[0].startswith("The river garden is ready for the market"), said)
    said = list(SentenceSplitter(n).feed("Yes, it's done, Sir. "))
    check("...a short one stays whole", len(said) == 1, said)


def reminders_at_the_time_said():
    """31 Dec, on the real model: "at six pm" came as 600 minutes from now, 6 am, and "set for six p.m." was said."""
    from datetime import datetime
    from skills import reminders

    now = datetime(2026, 12, 31, 20, 16)
    kept, tools = [], {}
    reg = types.SimpleNamespace(memory=types.SimpleNamespace(add_reminder=lambda t, due: kept.append(datetime.fromtimestamp(due))), user_text="",
                                add=lambda name, d, schema, fn: tools.update({name: (d, fn)}))
    reminders.register(reg)
    real, reminders._now = reminders._now, lambda: now
    try:
        def ask(said, **k):
            kept.clear(); reg.user_text = said
            return tools["set_reminder"][1]("sign it", **k)
        got = ask("Remind me at six pm to sign it.", minutes_from_now=600)
        check("six pm, sums done wrongly (6:16 am): not set, and told how", not kept and "NOT set" in got and "at_iso" in got, got)
        ask("Remind me at six pm to sign it.", at_iso="2027-01-01T18:00")
        check("...with the time itself: set", kept == [datetime(2027, 1, 1, 18, 0)], kept)
        ask("Remind me at 9:30 to call.", minutes_from_now=74)
        check("9:30 with no am or pm: this evening is right", len(kept) == 1, kept)
        check("7.30 in the evening isn't 7.30 am", "NOT set" in ask("remind me at 7.30 in the evening", at_iso="2027-01-01T07:30") and not kept)
        ask("Remind me in ten minutes to stretch.", minutes_from_now=10)
        check("in ten minutes: no clock time to check", len(kept) == 1, kept)
        ask("Remind me ten minutes before the 9 pm call.", at_iso="2026-12-31T20:50")
        check("...before the 9 pm call: not 9 pm itself", len(kept) == 1, kept)
        ask("Set an alarm for noon tomorrow and at quarter past seven pm.", at_iso="2027-01-01T12:00")
        check("words it doesn't read are let through", len(kept) == 1, kept)
        said = "Remind me that the match is at 9:00 pm."
        first = ask(said, at_iso="2026-12-31T20:45")
        check("a time that wasn't the reminder's own: asked once, then taken", "NOT set" in first and "NOT set" not in ask(said, at_iso="2026-12-31T20:45") and len(kept) == 1, kept)
        check("the model is told to give a clock time as a time", "at_iso" in tools["set_reminder"][0], tools["set_reminder"][0])
    finally:
        reminders._now = real


def nothing_said_twice():
    """"Noted, Sir. Noted, Sir.": once before the tool, once after it."""
    from core.voice_out import SpeechQueue

    said = []
    speaker = types.SimpleNamespace(enabled=True, _ensure_mixer=lambda: True, is_speaking=threading.Event(), stop=lambda: None, pause=None, resume=None)
    q = SpeechQueue.__new__(SpeechQueue)
    q.speaker, q._lock, q._pending, q._idle, q._generation = speaker, threading.Lock(), 0, threading.Event(), 0
    q._texts = types.SimpleNamespace(put=lambda item: said.append(item[1]))
    q.start_turn()
    for t in ("Noted, Sir.", "Noted, Sir!", "It's on your list.", "Noted, Sir."):
        check(f"queued or known: {t}", q.say(t))
    check("the same sentence twice running is said once", said == ["Noted, Sir.", "It's on your list.", "Noted, Sir."], said)
    q.start_turn(); q.say("Noted, Sir.")
    check("...a new turn may say it again", said[-1] == "Noted, Sir." and len(said) == 4, said)


PARTS = [("1. the owner stays the owner", the_owner_stays_the_owner), ("2. Google's lines", google_lines_that_died), ("3. closing pages", pages_that_close),
         ("4. the window's colours", words_for_the_window), ("5. a document's length", how_long_a_document), ("6. unfinished, stop, farewell", what_was_heard),
         ("7. the language", which_language), ("8. one opener, not two", two_openers), ("9. the busiest programs", busiest_programs),
         ("10. what it runs on", what_it_runs_on), ("11. the next model sooner", quicker_second_try), ("12. '(quiet)'", never_said_quiet), ("13. two listeners", two_listeners),
         ("14. two voice lines", two_voice_lines),
         ("15. reminders at the time said", reminders_at_the_time_said), ("16. nothing said twice", nothing_said_twice)]
only = sys.argv[1:]
for title, fn in PARTS:
    if not only or title.split(".")[0] in only:
        part(title, fn)
print("\nALL GREEN" if not FAILED else f"\n{len(FAILED)} FAILED: {FAILED}", flush=True)
os._exit(bool(FAILED))
