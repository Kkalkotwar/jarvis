"""What the 29 Dec live test found (its log): an email to a guessed address,
a correction that was lost, 57 and 95 s for a problem nobody had given yet,
long silences. No network, no audio."""
import os
import sys
import time
import types
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
for _key in ("GROQ_API_KEY", "TAVILY_API_KEY", "BRAVE_API_KEY", "SERPER_API_KEY"):
    os.environ[_key] = ""
os.environ["OPENROUTER_API_KEY"] = ""
os.environ["GEMINI_API_KEY"] = "test"
os.environ["JARVIS_SERVICE"] = "google"    # written for Gemini's chain; OpenRouter has its own
sys.path.insert(0, str(ROOT))
os.chdir(ROOT)
try:
    sys.stdout.reconfigure(encoding="utf-8")
except Exception:
    pass

from core.config import Config
from core.consent import correction, describe_action, standing_rule

FAILED = []


def check(name, ok, detail=""):
    print(f"  {'PASS' if ok else 'FAIL'}  {name}" + (f"   {detail}" if detail and not ok else ""))
    if not ok:
        FAILED.append(name)


cfg = Config()

print("=== 1. who an email goes to ===")
from skills import google_services as gs

OWN = "asha.rao21@gmail.com"


class FakeMail:
    """Gmail's service: the calls JARVIS makes, answered from a list."""

    def __init__(self, messages=(), written_to=()):
        self.kept, self.written_to = {m["id"]: m for m in messages}, written_to
        self.trips, self.sent, self.fail = 0, [], set()

    def users(self): return self
    def messages(self): return self
    def drafts(self): return self

    def _call(self, answer):
        def execute():
            self.trips += 1
            return answer()
        return types.SimpleNamespace(execute=execute, answer=answer)

    def getProfile(self, userId): return self._call(lambda: {"emailAddress": OWN})

    def list(self, userId, q, maxResults):
        if q.startswith("from:"):
            return self._call(lambda: {"messages": [{"id": "x"}]} if any(a in q for a in self.written_to) else {})
        return self._call(lambda: {"messages": [{"id": i} for i in list(self.kept)[:maxResults]]})

    def get(self, userId, id, format, metadataHeaders=None):
        def answer():
            if id in self.fail:
                self.fail.discard(id)
                raise RuntimeError("429 too many at once")
            return self.kept[id]
        return self._call(answer)

    def send(self, userId, body): return self._call(lambda: self.sent.append(body) or {"id": "s"})

    def new_batch_http_request(self, callback):
        calls = []

        def execute():
            self.trips += 1
            for rid, call in calls:
                try:
                    callback(rid, call.answer(), None)
                except Exception as e:
                    callback(rid, None, e)
        return types.SimpleNamespace(add=lambda c, request_id: calls.append((request_id, c)), execute=execute)


def msg(i, sender, to, subject, labels):
    return {"id": i, "labelIds": labels, "snippet": "Hello", "payload": {"headers": [
        {"name": "From", "value": sender}, {"name": "To", "value": to}, {"name": "Subject", "value": subject}]}}


mail = FakeMail(written_to=("asha.rao@bigfirm.com", "rahul@example.com"))
gs._service = lambda api, version: mail
gs._own = ""


def recipient(to, said, seen=()):
    gs._reg = types.SimpleNamespace(user_text=said, seen=lambda t: t in seen, memory=None, show=lambda *a, **k: False)
    return gs.check_recipient(to=to, subject="Hello", body="Hello")


mine = {"to": OWN, "who": "your own Gmail"}
check("'me' is their own Gmail", recipient("me", "Send me an email saying hello.") == mine,
      recipient("me", "Send me an email saying hello."))
GUESS = "asha.rao@bigfirm.com"
for said in ("Send it to me and just say hello in it.", "Send the email from Gmail to my Gmail.",
             "Can you email me the link?"):
    check(f"a guessed address becomes their Gmail: {said!r}", recipient(GUESS, said) == mine, recipient(GUESS, said))
check("their office address, when they ask for it", recipient(GUESS, "Send it to my office email.") == {"to": GUESS})
check("...or name the firm", recipient(GUESS, "Send it to me at Big Firm dot com, bigfirm.") == {"to": GUESS})
check("someone they've written to", recipient("rahul@example.com", "Send Rahul the file he gave to me.")
      == {"to": "rahul@example.com"})
out = recipient("priya@example.com", "Send Priya an email.")
check("a made-up address isn't sent to, or asked about", isinstance(out, str) and out.startswith("NOT SENT")
      and "priya@" not in out, out)
check("one they spelled out is fine", recipient("priya@example.com", "Send it to priya at the rate example dot com")
      == {"to": "priya@example.com"})
check("...or one that's in this conversation",
      recipient("priya@example.com", "Send it to Priya.", seen=("priya@example.com",)) == {"to": "priya@example.com"})
check("a name alone isn't an address", str(recipient("Priya", "Send Priya an email.")).startswith("NOT SENT"))
both = recipient("me, rahul@example.com", "Send it to me and Rahul.")
check("two people", both == {"to": f"{OWN}, rahul@example.com"}, both)
check("their own address is looked up once", gs._own == OWN)
check("the question says whose mailbox", describe_action("send_email", {**mine, "subject": "Hello"})
      == "send an email to your own Gmail about Hello")
check("so does 'always yes'", standing_rule("send_email", mine, "yes") == ([OWN], "send emails to your own Gmail"),
      standing_rule("send_email", mine, "yes"))
check("sending to 'me' works without the check too", "Sent" in gs.send_email("me", "Hi", "Hi") and mail.sent)

print("=== 2. reading email ===")
mail = FakeMail([msg("a", "Bank <b@bank.com>", OWN, "Statement", ["INBOX", "UNREAD"]),
                 msg("b", OWN, "asha.rao@bigfirm.com", "Hello", ["SENT"]),
                 msg("c", OWN, OWN, "Note", ["SENT", "INBOX"])])
got = gs.get_emails("Hello", 5)
check("two trips to Google, not one per email", mail.trips == 2, mail.trips)
lines = got.split("\n\n")
check("one that was sent says so, and to whom", "SENT to asha.rao@bigfirm.com" in lines[1]
      and "not in their inbox" in lines[1], lines[1])
check("one that came in is as before", lines[0].startswith("[a] From Bank — Statement"), lines[0])
check("one to themselves is in the inbox", "not in their inbox" not in lines[2], lines[2])
mail.fail = {"b"}
check("one Google turned down is asked for again", gs.get_emails("Hello", 5) == got)

print("=== 3. nothing to solve yet ===")
from skills import reasoning as rsn

for text in ("Complex algebra question help requested by user", "Complex algebra assistance requested",
             "User wants help with some difficult maths problems.", "Help me solve complex algebra issues"):
    check(f"no problem in it: {text!r}", rsn.nothing_to_solve(text))
for text in ("tile a 2x10 board", "Solve x squared plus 5x = 6", "Prove there are infinitely many primes",
             "Find the roots of the quadratic a b c", "q", "Integrate sin of x"):
    check(f"a problem: {text!r}", not rsn.nothing_to_solve(text))


class Slow:
    def __init__(self): self.asked = []
    def stream(self, **kw):
        self.asked.append(kw)
        yield types.SimpleNamespace(candidates=[types.SimpleNamespace(content=types.SimpleNamespace(
            parts=[types.SimpleNamespace(text="Seven.", thought=False)]))]), "m"


told, llm = [], Slow()
reg = types.SimpleNamespace(cfg=cfg, cache=None, speak=lambda t: True, cancelled=lambda: False,
                            heads_up=lambda: told.append(len(llm.asked)))
out = rsn.solve_carefully(reg, "Complex algebra assistance requested", llm=llm)
check("it's asked for at once, and no model is called", "ask" in out.lower() and not llm.asked and not told, out)
rsn.solve_carefully(reg, "tile a 2x10 board", llm=llm)
check("a real one: the user is told before the wait", told == [0] and len(llm.asked) == 1, told)
check("the wait has a limit", 0 < llm.asked[0].get("hedge", 0) < llm.asked[0].get("first_within", 0) <= 60,
      {k: v for k, v in llm.asked[0].items() if k in ("hedge", "first_within")})

from core import gemini as gm


class Client:
    def __init__(self, delays): self.delays, self.asked, self.models = delays, [], self
    def generate_content_stream(self, model, contents, config):
        self.asked.append(model)
        time.sleep(self.delays[model])
        yield types.SimpleNamespace(text=model)


def stream(delays, **kw):
    g = gm.Gemini.__new__(gm.Gemini)
    real = gm.Gemini(cfg, verbose=False)
    g.__dict__.update(real.__dict__)
    g.client = Client(delays)
    began = time.monotonic()
    try:
        used = [m for _c, m in g.stream([], None, models=list(delays), **kw)]
    except gm.AllModelsBusy:
        used = "busy"
    return used, time.monotonic() - began


used, took = stream({"slow-a": 1.5, "quick-b": 0.05}, hedge=0.2)
check("a stronger model that says nothing: the next is asked too", used == ["quick-b"] and took < 1.0, (used, took))
used, took = stream({"slow-a": 2.0, "slow-b": 2.0}, hedge=0.2, first_within=0.5)
check("none answers in time: it stops waiting", used == "busy" and took < 1.2, (used, took))

print("=== 4. a no that says what they do want ===")
for text in ("No, not from the office one. I wanted to send the email to my Gmail.",
             "No, send it to Rahul instead.", "No no, I meant the other file in Downloads.",
             "Wait, change the subject to hello first."):
    check(f"carries on: {text!r}", correction(text) == text)
for text in ("No.", "No, don't do it.", "No, I don't want it.", "No, I said no.", "Stop, stop.", "No, never mind, leave it.",
             "No, I don't want you to send it.", "Yes, send it to my Gmail.", "", "Always no."):
    check(f"just a no: {text!r}", correction(text) == "")

print("=== 5. what's said while waiting ===")
from core import reactions as rx

kinds = {}
for lang in rx.LINES:
    check(f"{lang}: a line for the stronger model", len(rx.LINES[lang].get("heavy", ())) >= 1)
acks = [("Let me think.", "a"), ("This one needs my stronger model.", "b")]
kinds = {"Let me think.": "think", "This one needs my stronger model.": "heavy"}
check("said only when meant", rx.pick(list(acks), "think", kinds)[0] == "Let me think."
      and rx.pick(acks[1:], "think", kinds) is None and rx.pick(list(acks), "heavy", kinds)[1] == "b")
check("...or a plain one while it isn't ready", rx.pick(acks[:1], "heavy", kinds)[1] == "a")
for text in ("Let me know if you need anything else.", "Is there anything else I can help you with, Sir?",
             "Anything else, Sir?", "Just let me know if there's anything else you need, Sir."):
    check(f"left out: {text!r}", rx.is_closer(text))
for text in ("Let me know if the train is late.", "Anything else would be cheating.", "Glad to hear it, Sir.",
             "Let me know when you're ready."):
    check(f"kept: {text!r}", not rx.is_closer(text))

print("=== 6. small things ===")
check("'brief me' is in the words Whisper expects", "brief me" in (cfg.get("voice.vocabulary") or []))
from core import learn
asked = []
fake = types.SimpleNamespace(generate=lambda contents, config: asked.append(config) or (types.SimpleNamespace(text="[]"), "m"))
learn.Learner(cfg, None, llm=fake)._ask(["I build gearboxes."], [])
check("learning prints no warning", asked[0].automatic_function_calling.disable is True)
from core.config import full_speed
if sys.platform == "win32":
    check("Windows is asked not to slow JARVIS down", full_speed() is True)


print("=== 7. the 30 Dec live test (Phases 11 and 14) ===")
import tempfile
import threading
from core.brain import Brain
from core.memory import Memory
from core.mood import Marks, clean
from skills.registry import Registry

check("the clock stamp is never read out", clean("[Now: Wednesday 30 December 2026, 11:05 PM] Good evening, Sir.") == "Good evening, Sir.",
      clean("[Now: Wednesday 30 December 2026, 11:05 PM] Good evening, Sir."))
check("...nor any other note of its own", clean("[Speaking now: Priya, Sam's wife, by Sam's choice.] Hello.") == "Hello.")
marks = Marks()
bits = [p for piece in ("[No", "w: Wednesday 30 December", " 2026, 11:05 PM]", " Hello.") for p in marks.feed(piece)] + marks.flush()
check("...in pieces too", "".join(b for b in bits if isinstance(b, str)).strip() == "Hello.", bits)
marks = Marks()
check("a mark cut off halfway isn't read out ('[joy 0')", [p for p in marks.feed("Fine. [joy 0") + marks.flush() if isinstance(p, str)] == ["Fine. "])
check("...a bracket that's part of the answer stays", clean("The list [1, 2] has two. [note") == "The list [1, 2] has two. [note")


class FakeLLM:
    """Google, scripted: text, (tool, args), an exception, or "" for nothing."""
    verbose = False

    def __init__(self): self.script, self.sent = [], []

    def generate(self, contents, config, **kw):
        from google.genai import types as T
        self.sent.append((contents("m"), config))
        item = self.script.pop(0) if self.script else "Right."
        if isinstance(item, Exception):
            raise item
        part = T.Part.from_text(text=item) if isinstance(item, str) else T.Part(
            function_call={"name": item[0], "args": item[1]}, thought_signature=b"x")
        parts = [part] if item else []
        return types.SimpleNamespace(usage_metadata=None, candidates=[types.SimpleNamespace(
            content=types.SimpleNamespace(parts=parts), finish_reason=None)]), "m"

    def all_resting(self): return False
    def warm_up(self): pass


tmp = Path(tempfile.mkdtemp())
memory = Memory(tmp / "live.db")
reg = Registry(cfg, memory); reg.load_all()
llm = FakeLLM()
cfg._raw.setdefault("user", {})["address_sometimes_share"] = 0
brain = Brain(cfg, reg, memory, confirm_fn=lambda *_a: False)
brain.llm = llm
words_sent = lambda n=-1: "\n".join(str(p) for c in llm.sent[n][0] for p in c.parts)

llm.script = ["[joy 0", "Try argan oil, Sir."]
check("an answer that is only a broken mark: asked again, once", brain.think("How do I stop frizzy hair?") == "Try argan oil, Sir." and len(llm.sent) == 2)


class Busy503(Exception):
    code, status, message = 503, "UNAVAILABLE", "This model is currently experiencing high demand. Spikes in demand are usually temporary."


llm.script = [Busy503(), "Here you are."]
check("a model that gives up before a word: the next one is asked", brain.think("Look up frizzy hair.") == "Here you are.")
llm.script = [Busy503(), Busy503()]
said = brain.think("Look up frizzy hair.")
check("...and never its error message read out", "503" not in said and "UNAVAILABLE" not in said and "demand" not in said and said.endswith("moment."), said)
brain.language = "hindi"; llm.script = [Busy503(), Busy503()]
said = brain.think("Look up frizzy hair.")
check("...in Hindi when it's speaking Hindi", "मॉडल" in said and "सर" in said, said)
brain.language = "english"
from core import gemini
llm.script = [gemini.AllModelsBusy([("m", Busy503())])]
brain.language = "hindi"
said = brain.think("Hello there, explain rain.")
check("...all models busy, in Hindi too", "मॉडल" in said, said)
brain.language = "english"

from core.brain import CLAIM_CHECK, _CLAIMS
for claim in ("Understood, Sir. Consider it locked into my memory.", "Vaishnavi and you are the ones with full access, always.",
              "Noted, Sir. She's now set as an owner.", "Right then, let's get the full expert breakdown for you, Sir.",
              "Got it, Boss. Priya's access is sorted.", "I've noted down Priya's birthday.", "Right away, Sir. Let's add some crimson to the display.",
              "I've switched to the red one.", "It's all taken care of, Sir.", "Red and gold it is.", "Back to calm it is, Sir.", "Duly noted, Sir.", "Consider it done, Sir."):
    check(f"a claim, to be checked: {claim[:52]}", _CLAIMS.search(claim))
for fine in ("It's a pleasant night in Pune, Sir.", "Let's see, Sir.", "Glad to hear it.", "You have full marks for that.", "Let's go.", "Let's hope so.", "I've always liked that one.", "Take care, Sir."):
    check(f"...not one: {fine}", not _CLAIMS.search(fine))
check("nothing can do it: then it has to say so", "isn't done" in CLAIM_CHECK or "wasn't done" in CLAIM_CHECK)

from core.window import asked as window_asked
for words, wanted in {"I said red and gold.": "red", "Red and gold.": "red", "I said calm colors.": "calm", "Calm colours.": "calm", "Comcolors.": "calm",
                      "Okay, back to the normal colors.": "cyan", "No, I said blue colours.": "cyan", "Back to blue.": "cyan", "Red N-board.": "red",
                      "Jarvis, I mean the red and gold theme.": "red"}.items():
    check(f"colours without the model: {words}", window_asked(words) == ("theme", wanted), window_asked(words))
for words in ("Paint the wall red and gold.", "I said I like red.", "Is gold expensive?", "I said go back to normal."):
    check(f"...not: {words}", window_asked(words) is None, window_asked(words))
from core.window import wants_new_look
for words in ("Give yourself other colours, something with red.", "Change your colours.", "I want you to use a calmer theme for yourself.", "Can you change your look to something warmer?"):
    check(f"a new look, however it's put: {words[:48]}", wants_new_look(words))
for words in ("What's your favourite colour?", "Change the colours of the chart.", "You look tired.", "Give me your look at this file.", "Make your chart colours blue."):
    check(f"...not one: {words}", not wants_new_look(words))
from core.panels import asked as panels_asked
check("'I said, bring back the weather'", panels_asked("I said, bring back the weather.") == ("back", "weather"))
check("...heard as 'the better'", panels_asked("Bring back the better.") == ("back", "weather"))
looked = []
reg.look = lambda order: looked.append(order) or "Red and gold it is."
show = reg.get("show_monitor")["handler"]
check("the model can change the colours too", show(theme="red") == "Red and gold it is." and looked == [("theme", "red")])
check("...and the sounds", show(sounds="off") and looked[-1] == ("sounds", "off"))
from core.toolbox import Toolbox
check("...and has the tool when they're mentioned", all("builds" in Toolbox.pick(w) for w in ("Change your colours.", "I want another theme.")))

from skills import system_control as sc
if sc.OS == "Windows":
    t0 = time.time()
    out = sc.open_app("Jimin-no-such-app")
    check("an app that isn't there: said so, not 'Opened'", "Opened" not in out and "Gmail" in out and time.time() - t0 < 3, out)
    real, tried = sc._start, []
    def fake_start(target):
        tried.append(target)
        if not target.endswith((".lnk", "notepad.exe", "notepad")):
            raise FileNotFoundError(target)
    sc._start = fake_start
    check("one that is", sc.open_app("notepad") == "Opened notepad.")
    links = tmp / "Programs" / "Notes"; links.mkdir(parents=True); (links / "Sticky Pad.lnk").write_text("")
    menus, sc._start_menus = sc._start_menus, lambda: [tmp / "Programs"]
    check("one that's only in the Start menu", sc.open_app("sticky pad") == "Opened sticky pad." and tried[-1].endswith("Sticky Pad.lnk"), tried)
    sc._start, sc._start_menus = real, menus

from skills import ui_builder as ub
note = ub.what_is_real('<jv-panel tag="SIMULATED"><jv-stat value="24"></jv-panel><script>JV.tick(()=>{})</script>')
check("a built page says it isn't live", "no live data" in note and "made up" in note, note)
check("...one that fetches isn't called made up", "made up" not in ub.what_is_real("<script>fetch('https://api.open-meteo.com/x')</script>"))
from skills import claude_code as cc
ub._building["daily-dashboard"] = time.time() - 20
out = cc.show_claude_job("daily-dashboard")
check("'show me the build' while the page is being made", "still being made" in out.lower() and "by itself" in out, out)
ub._building.clear()

from core.voice_in import gibberish
for noise in ("S7, S7, S7.", "5-5-5-5-5-5-5-5-5-5-5-5", "1, 1, 1, 1."):
    check(f"nothing anybody said: {noise}", gibberish(noise))
for real_words in ("No, no, no.", "Stop, stop, stop.", "BMW.", "Open VLC.", "NASA, ISRO.", "Yes, sir.", "555-0199.", "2-2-1", "Seven, seven, seven.", "10, 20, 30.", "4.5."):
    check(f"...words: {real_words}", not gibberish(real_words))

from core.attention import Attention
at = Attention(cfg, voiceprint=True)
at.open(0.0)
first = at.decide("What do you make of your daughter?", "you", False, 5.0).action
at.replied(6.0)
check("not sure of the words: asked once...", first == "again")
at.decide("It's fine.", "you", True, 12.0)
later = at.decide("Very good, you can do it.", "you", False, 30.0)
check("...and not again and again while others talk: the model decides if it's meant for it", later.action == "answer" and later.aside)
check("...but always when it's called by name", at.decide("Jarvis, add the Veshna.", "you", False, 40.0).action == "again")
check("...and again after two minutes", at.decide("What about the car?", "you", False, 200.0).action == "again")

import jarvis as jv
from core.voice_in import Ears
m = Memory(tmp / "names.db"); m.save_person("Vaishnavi", "wife"); m.save_person("Rahul")
j = jv.Jarvis.__new__(jv.Jarvis)
j.memory, j.cfg = m, cfg
e = Ears.__new__(Ears); e.hotwords = "Jarvis, Claude"
j.ears = e
j._teach_names()
check("Whisper knows the names of your people", e.hotwords.startswith("Jarvis, Claude") and "Vaishnavi" in e.hotwords and "Rahul" in e.hotwords
      and cfg.user_name in e.hotwords, e.hotwords)
j._teach_names()
check("...once each", e.hotwords.count("Vaishnavi") == 1)
check("'Gmail' is in the words it expects", "Gmail" in cfg.get("voice.vocabulary"))
from skills.people import wants_access
cards = [{"name": "Priya"}]
for words, wanted in {"Add Priya as a user with the same access as mine.": True, "So we need to add Priya in our memory, like she is not guest, she is your first owner.": True,
                      "Priya is not a guest. She can use everything of yours.": True, "Give Priya my access.": True, "She should not be taken as a guest.": True,
                      "Treat her as an owner too.": True, "Make her a guest again.": False, "Take away Priya's access.": False,
                      "Remove the access I gave Priya.": False}.items():
    check(f"access, seen in code: {words[:56]}", wants_access(words, cards) is wanted, wants_access(words, cards))
for words in ("Is Priya a guest?", "Who has access?", "Why did you take her as a guest?", "Priya is coming as a guest on Sunday.", "Priya needs access to the shared folder.",
              "Remember Priya's birthday.", "Email Priya that she has full access to the report."):
    check(f"...not asked: {words}", wants_access(words, cards) is None, wants_access(words, cards))
check("...nobody named: the model's to judge", wants_access("Give full access to the folder.", []) is None)
m2 = Memory(tmp / "access.db"); m2.save_person("Priya", "wife")
r2 = Registry(cfg, m2); r2.load_all()
asked2 = []
b2 = Brain(cfg, r2, m2, confirm_fn=lambda n, a: asked2.append((n, dict(a))) or False); b2.llm = llm2 = FakeLLM()
llm2.script = [("trust_person", {"name": "Priya"})]
said = b2.think("Priya is not a guest, she has the same access as me.")
must = llm2.sent[0][1].tool_config.function_calling_config
check("then the model has to use the tool", str(must.mode).endswith("ANY") and must.allowed_function_names == ["trust_person"] and asked2 and asked2[0][0] == "trust_person", (must, asked2))
llm2.script = ["Fine."]; b2.think("Hello there.")
check("...and only then", llm2.sent[-1][1].tool_config is None)
pre = Registry(cfg, m); pre.load_all()
check("a name heard a little wrong finds the card, so the question names the right person",
      pre.get("trust_person")["precheck"](name="Vishnavi") == {"name": "Vaishnavi"}, pre.get("trust_person")["precheck"](name="Vishnavi"))
check("...somebody else's doesn't", pre.get("trust_person")["precheck"](name="Vishnu") is None)

class Slow:
    """Google's client: `quiet` models send nothing for a while."""
    def __init__(self, quiet): self.quiet, self.asked = quiet, []
    @property
    def models(self): return self
    def generate_content_stream(self, model, contents, config):
        self.asked.append((model, time.monotonic()))
        time.sleep(self.quiet.get(model, 0.0))
        yield f"from {model}"


class HedgeCfg:
    service, model_key = "google", "GEMINI_API_KEY"
    models = ["a", "b", "c"]
    def get(self, k, d=None): return {"assistant.hedge_after_seconds": 0.6, "assistant.hedge_when_slow_seconds": 0.15}.get(k, d)
    def secret(self, k, d=""): return "x"


g = gemini.Gemini(HedgeCfg(), verbose=False)
g.client = Slow({"a": 1.2})
def ask():
    t0, g.client.asked = time.monotonic(), []
    out = [c for c, _m in g.stream(["x"], None)]
    return out, time.monotonic() - t0
out1, t1 = ask()
out2, t2 = ask()
check("a silent model: the next is asked after the usual wait", out1 == ["from b"] and 0.55 < t1 < 0.9, (out1, t1))
check("...and while it's slow, much sooner", out2 == ["from b"] and t2 < 0.4, (out2, t2))
g.client = Slow({}); ask()
check("...quick again: as before", g._hedge_wait("a", 0.6) == 0.6, g._hedge_wait("a", 0.6))

print("\nALL GREEN" if not FAILED else f"\n{len(FAILED)} FAILED: {FAILED}")
sys.exit(bool(FAILED))
