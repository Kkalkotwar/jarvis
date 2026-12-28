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
    gs._reg = types.SimpleNamespace(user_text=said, seen=lambda t: t in seen, memory=None)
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

print("\nALL GREEN" if not FAILED else f"\n{len(FAILED)} FAILED: {FAILED}")
sys.exit(bool(FAILED))
