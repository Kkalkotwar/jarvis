"""The reliability phase (doc/plans/2026-12-28-reliability-plan.md).
No network, no audio, nothing written outside a temp folder."""
import os
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent

# The user's real keys in .env must never reach a test: load_dotenv doesn't
# replace a variable that is already set, so an empty one keeps them out.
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

from core.config import Config
from core.memory import Memory
from core.toolbox import CORE, GROUPS, Toolbox
from skills.registry import Registry, obj, s

FAILED = []


def check(name, ok, detail=""):
    print(f"  {'PASS' if ok else 'FAIL'}  {name}" + (f"   {detail}" if detail and not ok else ""))
    if not ok:
        FAILED.append(name)


cfg = Config()
tmp = tempfile.TemporaryDirectory(ignore_cleanup_errors=True)
mem = Memory(Path(tmp.name) / "t.db")
reg = Registry(cfg, mem)
reg.load_all()
# Every skill that can be loaded, signed in or not.
from skills.registry import SKILL_MODULES
import importlib
for key, path in SKILL_MODULES.items():
    if key not in reg.loaded:
        try:
            importlib.import_module(path).register(reg)
        except Exception:
            pass
box = Toolbox(reg)

print("=== 1. only the tools a request needs ===")
names = set(reg.names())
grouped = {t for g in GROUPS.values() for t in g.tools}
check("no tool is always sent and in a group too", not (grouped & set(CORE)), grouped & set(CORE))
every = [t["name"] for t in box.schemas(set(GROUPS))]
check("none is sent twice, though one may be in two groups", len(every) == len(set(every)), sorted(n for n in every if every.count(n) > 1))
sent = {t["name"] for t in box.schemas(set())}
check("a tool in no group is always sent", names - grouped <= sent, names - grouped - sent)
check("a plain request gets none of the groups", not (sent & grouped), sent & grouped)
check("all groups together are every tool",
      {t["name"] for t in box.schemas(set(GROUPS))} == names)
check("the order never changes with the groups picked",
      [t["name"] for t in box.schemas({"mail", "calendar"})]
      == [t["name"] for t in box.schemas({"calendar", "mail"})])
base = [t["name"] for t in box.schemas(set())]
check("the always-sent tools come first, in one order",
      [t["name"] for t in box.schemas({"documents", "calendar"})][:len(base)] == base)

for said, group in [
    ("add a meeting tomorrow at 9 with Rahul", "calendar"),
    ("what's on my schedule today?", "calendar"),
    ("read my latest emails", "mail"),
    ("send a mail to my brother", "mail"),
    ("write a document on brake calipers", "documents"),
    ("add the load cases to the report", "documents"),
    ("plan a route to Nashik on my bike", "maps"),
    ("build your UI, the best one", "screens"),
    ("show me a chart of the sales csv", "data"),
    ("delete the test file from my desktop", "files"),
    ("take a screenshot", "computer"),
    ("remind me to drink water in ten minutes", "reminders"),
    ("cancel that reminder", "reminders"),
    ("find recent papers on topology optimisation", "papers"),
    ("what's the news today", "web"),
    ("run a python script that prints the date", "code"),
    ("build me an app for tracking expenses", "builds"),
    ("what's the status of the job?", "builds"),
    ("upload this to my drive", "drive"),
    ("make a google sheet of my budget", "drive"),
    ("open youtube and play some lo-fi", "google"),
    ("forget what I told you about tea", "memory"),
    ("what did we talk about yesterday", "memory"),
    # From the replay of 28 Dec: follow-ups that name no group.
    ("okay, just move it to 12", "calendar"),
    ("add a 3D view of the caliper", "documents"),
    ("make the test cube red instead of blue", "builds"),
]:
    check(f"{said!r} -> {group}", group in box.pick(said), box.pick(said))
for said in ("how are you?", "what's my battery at?", "what's the weather in Pune",
             "who wrote the Iron Man comics?", "turn the volume down", ""):
    check(f"{said!r} -> nothing extra", not box.pick(said), box.pick(said))
check("the group a tool belongs to", box.groups_of(["send_email", "calculate"]) == {"mail"})

reg.add("brand_new_tool", "Something a user added.", obj({"x": s("x")}), lambda x="": "ok")
check("a new skill's tool is sent without being listed anywhere",
      "brand_new_tool" in {t["name"] for t in box.schemas(set())})

size = lambda schemas: sum(len(t["description"]) + len(str(t["parameters"])) for t in schemas)  # noqa: E731
check("the always-sent tools are under a quarter of the whole",
      size(box.schemas(set())) < size(reg.schemas()) / 4,
      f"{size(box.schemas(set()))} of {size(reg.schemas())}")

for said, group in (("कोई नया ईमेल आया है क्या?", "mail"), ("कल मेरी कौन सी मीटिंग है?", "calendar"), ("आज की ख़बरें सुनाओ", "web"),
                    ("मेरे रिमाइंडर बताओ", "reminders"), ("डेस्कटॉप पर कौन सी फ़ाइलें हैं?", "files"), ("ये दस्तावेज़ पढ़ो", "documents"),
                    ("मेरे लिए एक डैशबोर्ड बनाओ", "screens"), ("पुणे से नासिक का रास्ता दिखाओ", "maps"), ("मेल वाचून दाखव", "mail")):
    check(f"in Hindi or Marathi too: {group}", group in Toolbox.pick(said), Toolbox.pick(said))
check("an ordinary Hindi question brings nothing extra", Toolbox.pick("तुम कैसे हो?") == set(), Toolbox.pick("तुम कैसे हो?"))

print("\n=== 2. simple questions, and what the backup model may do ===")
from core.router import LIMITED_TOOLS, SIMPLE_TOOLS, is_simple, limited_tools
for said in ("how are you?", "hello Jarvis", "what's my battery at?", "what's the weather in Pune",
             "What is a carburettor?", "who was Nikola Tesla?", "tell me a joke",
             "what does ephemeral mean?", "what's the capital of Peru?", "thank you",
             "what time is it in Tokyo?"):
    check(f"simple: {said!r}", is_simple(said))
for said in ("open Chrome", "send a mail to my brother", "what's my favourite tea?",
             "what is 15 percent of 240?", "solve this equation", "who won the match yesterday?",
             "what's the price of gold today?", "who is the prime minister of the UK?",
             "delete the test file", "why does brake fade happen?", "compare titanium and steel",
             "what is in my calendar?", "explain how disc brakes work in detail",
             "remember that I like tea", "search for papers on topology optimisation",
             "Hindi mein baat karo", "यह क्या है?", "what is that?", "and in Mumbai?", "yes", "",
             "what do you know about me?", "what's on my screen?", "what is the status of the job?",
             "what is the weather in Pune and email it to Rahul", "turn the volume down",
             "what's in the news about electric cars?",
             "tell me about the document we made", "what is the latest version of Python?"):
    check(f"Google: {said!r}", not is_simple(said))
check("a follow-up to a simple turn stays simple", is_simple("and in Mumbai?", after_simple=True))
check("a pronoun after a Google turn stays with Google", not is_simple("what is it?"))
gated = set(cfg.get("safety.confirm_before", []))
for label, tools in (("simple", SIMPLE_TOOLS), ("limited", LIMITED_TOOLS)):
    check(f"{label}: nothing that asks first", not (set(tools) & gated), set(tools) & gated)
risky = {"send_email", "delete_file", "write_file", "move_file", "run_python", "run_shell",
         "create_calendar_event", "update_calendar_event", "delete_calendar_event",
         "create_document", "add_to_document", "build_ui", "show_visual", "solve_carefully",
         "drive_upload", "forget", "type_text", "claude_edit_project", "recall", "remember",
         "search_past_conversations", "look_at_screen", "draft_email"}
check("limited: no risky tool and no memory", not (set(LIMITED_TOOLS) & risky))
check("an unlisted tool waits for Google", "brand_new_tool" not in
      {t["name"] for t in limited_tools(reg.schemas(), gated)})
check("a tool the user made ask first is left out",
      "open_app" not in {t["name"] for t in limited_tools(reg.schemas(), gated | {"open_app"})})

print("\n=== 3. an OpenAI-style service (a fake one) ===")
import json as _json
from core.openai_chat import Busy, OpenAIChat


class Reply:
    def __init__(self, body, status=200, headers=None):
        self.body, self.status_code, self.headers = body, status, headers or {}
        self.text = _json.dumps(body)

    def json(self):
        return self.body


class Http:
    def __init__(self, *replies):
        self.replies, self.sent = list(replies), []

    def post(self, url, json=None, headers=None, timeout=None):
        self.sent.append({"url": url, "json": json, "headers": headers, "timeout": timeout})
        r = self.replies.pop(0)
        if isinstance(r, Exception):
            raise r
        return r


said = lambda text="", calls=(), **h: Reply({"choices": [{"message": {  # noqa: E731
    "content": text, "tool_calls": [{"id": f"x{i}", "type": "function", "function": {
        "name": n, "arguments": a}} for i, (n, a) in enumerate(calls)]}}],
    "usage": {"prompt_tokens": 900}}, headers=h)
now = [1000.0]
chat = lambda *r: OpenAIChat("https://x/v1", "k", http=Http(*r), clock=lambda: now[0])  # noqa: E731
TOOL = [{"name": "get_weather", "description": "Weather.", "parameters": obj({"location": s("")})}]

c = chat(said("Hello, Sir."))
r = c.generate("m", "SYSTEM", [{"role": "user", "content": "hi"}], TOOL)
body = c.http.sent[0]["json"]
check("text comes back", r.text == "Hello, Sir." and r.calls == [] and r.prompt_tokens == 900)
check("system, words and tools are sent in the OpenAI shape",
      body["messages"][0] == {"role": "system", "content": "SYSTEM"}
      and body["messages"][1] == {"role": "user", "content": "hi"}
      and body["tools"][0]["function"]["name"] == "get_weather" and body["model"] == "m")
check("the key goes in the header only", c.http.sent[0]["headers"]["Authorization"] == "Bearer k"
      and "k" not in body)
history = [{"role": "user", "content": "weather and battery"},
           {"role": "model", "model": "gemini", "text": "", "function_calls": [
               {"name": "get_weather", "args": {"location": "Pune"}, "thought_signature": b"z"},
               {"name": "system_status", "args": {}, "thought_signature": b"z"}]},
           {"role": "tool", "tool_name": "get_weather", "content": "Clear"},
           {"role": "tool", "tool_name": "system_status", "content": "x" * 9000},
           {"role": "user", "content": "thanks"}]
c = chat(said("Done."))
c.generate("m", "S", history, [])
m = c.http.sent[0]["json"]["messages"]
check("Google's tool calls replay with matching ids",
      [x["id"] for x in m[2]["tool_calls"]] == [m[3]["tool_call_id"], m[4]["tool_call_id"]]
      and m[2]["tool_calls"][0]["function"]["arguments"] == '{"location": "Pune"}')
check("a long tool result is cut", len(m[4]["content"]) < 4200)
check("no tools: the field is left out", "tools" not in c.http.sent[0]["json"])
r = chat(said("", [("get_weather", '{"location": "Pune"}')])).generate("m", "S", history[:1], TOOL)
check("a tool call comes back as a name and arguments", r.calls == [("get_weather", {"location": "Pune"})])
for label, bad in (("broken arguments", said("", [("get_weather", "{oops")])),
                   ("a tool it wasn't offered", said("", [("send_email", "{}")])),
                   ("an empty reply", said("")), ("a 503", Reply({}, 503)),
                   ("a refused key", Reply({}, 401)), ("a page that isn't an answer", Reply({"x": 1})),
                   ("a dropped connection", OSError("reset"))):
    try:
        chat(bad).generate("m", "S", history[:1], TOOL)
        check(f"{label} is Busy", False)
    except Busy:
        check(f"{label} is Busy", True)
c = chat(Reply({}, 429, {"retry-after": "30"}), said("Back."))
try:
    c.generate("m", "S", history[:1], [])
except Busy:
    pass
check("a 429 rests the model for the time given", not c.ready("m") and c.ready("other"))
now[0] += 31
check("and it's back afterwards", c.ready("m"))
c = chat(said("Hi.", **{"x-ratelimit-remaining-requests": "25", "x-ratelimit-remaining-tokens": "500",
                        "x-ratelimit-reset-tokens": "20s", "x-ratelimit-reset-requests": "1h2m3s"}))
c.generate("m", "S", history[:1], [])
check("the day's allowance is read from the reply", c.left("m") == 25)
check("requests held back for outages", not c.ready("m", keep=30) and c.ready("m", keep=0))
check("a request too big for this minute isn't sent", not c.ready("m", tokens=2000))
now[0] += 21
check("the minute passes", c.ready("m", tokens=2000))
now[0] += 4000
check("the day's count is dropped once it resets", c.ready("m", keep=30))

mem.conn.close()

print("\n=== 4. from the replays, and what --setup says ===")
check("documentation brings the file tools",
      "files" in Toolbox.pick("do you remember the design documentation?"))
check("Groq said '4:38 p.m. this morning': the time is Google's", not is_simple("what's the time?")
      and not is_simple("what time is it") and is_simple("what time is it in New York?"))
check("the backup never starts a Claude build", "delegate_to_claude" not in LIMITED_TOOLS)
check("that file may be a Word document", "documents" in Toolbox.pick("Open that file again, I just closed it."))
check("asking how long a build has left brings the build tools",
      "builds" in Toolbox.pick("on the update of the technical radar, how much time is left")
      and "builds" in Toolbox.pick("how long will it take?"))

import contextlib
import io

import jarvis
from core import openai_chat
from core.config import Config


class SetupService:
    def __init__(self, fail=()): self.fail = fail
    def generate(self, model, *a, **k):
        if model in self.fail:
            raise openai_chat.Busy("answered 401")
        return openai_chat.Answer("ready", [], 5)
    def left(self, model): return 87


def said(service):
    out, was = io.StringIO(), openai_chat.service
    openai_chat.service = lambda cfg: service
    try:
        with contextlib.redirect_stdout(out):
            jarvis._check_second(Config())
    finally:
        openai_chat.service = was
    return out.getvalue()


check("--setup: no key is a note, not a failure",
      "GROQ_API_KEY" in said(None) and "MISSING" not in said(None))
check("--setup: each model, and what's left today",
      said(SetupService()).count("ok ") == 2 and "87" in said(SetupService()))
check("--setup: a refused key says so",
      "answered 401" in said(SetupService(["openai/gpt-oss-20b"])))

TMP = tmp.name
print("\n=== 5. clean speech, cut-ins, small repairs ===")
import time
from types import SimpleNamespace

import core.speech_stream as ss
from core import echo as echo_mod
from core import voice_in
from core import voice_out

spoken = getattr(ss, "spoken", lambda t: t)
for given, want in [
        ("thinking of the *dandpatta*, a flexible sword, or the *talwar*.",
         "thinking of the dandpatta, a flexible sword, or the talwar."),
        ("Could you mean the **Pavana Lake**?", "Could you mean the Pavana Lake?"),
        ("## Results", "Results"), ("- the first point", "the first point"),
        ("Run `pip install` first.", "Run pip install first."),
        ("See [the guide](https://example.com/a_b) for more.", "See the guide for more."),
        ("***", ""), ("*दांडपट्टा* एक तलवार है।", "दांडपट्टा एक तलवार है।"),
        ("2 * 3 is 6, and 2*3 too.", "2 * 3 is 6, and 2*3 too."),
        ("It's in my_file.py, C# code.", "It's in my_file.py, C# code."),
        # no voice makes these sounds well (28 Dec: "Hmm" came out as "hum", "Hm" no better)
        ("Hmm, that depends.", "That depends."), ("Hm. Let me see.", "Let me see."), ("Hmm...", ""),
        ("It's late. Mm, okay then.", "It's late. Okay then."), ("Um, yes.", "Yes."),
        ("It's 5 mm, and 3 mm.", "It's 5 mm, and 3 mm."), ("HM Treasury said so.", "HM Treasury said so."),
        ("Umbrellas help.", "Umbrellas help."),
        ("It's -5 degrees.", "It's -5 degrees.")]:
    check(f"spoken: {given[:34]!r}", spoken(given) == want, spoken(given))
sp = ss.SentenceSplitter()
pieces = [p for d in ["Try the **Pav", "ana La", "ke.*", "* It is *lov", "ely*.\n", "---\n", "Go."]
          for p in sp.feed(d)] + sp.flush()
check("symbols split across chunks, and right after a full stop",
      pieces == ["Try the Pavana Lake.", "It is lovely.", "Go."], pieces)

loop = getattr(voice_in, "one_phrase_over_and_over", lambda t: False)
check("one phrase over and over is noise",
      loop("It's a little dirty. It's a little dirty, but it's a little dirty."))
check("a real request isn't", not any(loop(t) for t in (
    "Stop. Stop.", "Stop. Stop. Stop.", "No, no, no.", "Open Chrome, then open Word, then open Excel.",
    "Make it red. No, make it blue.", "Include the load cases.", "")))

j = jarvis.Jarvis.__new__(jarvis.Jarvis)
j.cfg, j.voice, j._pending_voice = cfg, None, None
j.cut_in_log = Path(TMP) / "cutins.log"
j.guard = SimpleNamespace(why={"playing": True, "level": 41.5, "voiced": 6, "both": 4, "silero": 0.83})
j.voice = object()
j._pending_voice = {"cut_in": True, "verdict": SimpleNamespace(
    result=lambda timeout=None: SimpleNamespace(describe=lambda: "you 0.61", who="you"))}
if hasattr(j, "_log_cut_in"):
    j._log_cut_in("carried on", "boy.")
    j._log_cut_in("request", "Include\tthe load cases.")
    for _ in range(40):
        time.sleep(0.05)
        if j.cut_in_log.exists() and j.cut_in_log.read_text(encoding="utf-8").count("\n") == 2:
            break
lines = j.cut_in_log.read_text(encoding="utf-8").splitlines() if j.cut_in_log.exists() else []
check("a cut-in leaves one line: scores, voice, words, outcome", len(lines) == 2 and all(
    w in lines[0] for w in ("carried on", "'boy.'", "playing True", "silero 0.83", "you 0.61")), lines)

ears = voice_in.Ears.__new__(voice_in.Ears)
check("a cut-in is recorded for 20 s at most", cfg.get("voice.max_cut_in_seconds") == 20)


def setup_volume(state):
    was, watch = dict(echo_mod._volume), echo_mod.system_gain
    echo_mod._volume.update(state)
    echo_mod.system_gain = lambda: echo_mod._volume["gain"]
    out = io.StringIO()
    try:
        with contextlib.redirect_stdout(out):
            jarvis._check_barge_in(cfg)
    finally:
        echo_mod.system_gain = watch
        echo_mod._volume.clear(); echo_mod._volume.update(was)
    return out.getvalue()


check("--setup: a volume of 100% isn't 'couldn't read'",
      "couldn't read" not in setup_volume({"gain": 1.0, "read": True}))
if sys.platform == "win32":
    check("--setup: a volume it couldn't read is",
          "couldn't read" in setup_volume({"gain": 1.0, "read": False}))

j._turn_heard = {"speech_end": 1000.0, "heard": 1000.0 + 53483}
j.speech = SimpleNamespace(turn_started=1000.0 + 53483, first_audio=2.0)
j.speaker, j._acked, j._answer_at, j._turn_voice = None, False, None, None
j.brain = SimpleNamespace(timing={"total": 3.0, "first_text": 1.5, "tools": []})
out = io.StringIO()
with contextlib.redirect_stdout(out):
    j._print_timing()
check("[timing] leaves out a wait of hours", "53483" not in out.getvalue()
      and "first word 2.0s" in out.getvalue(), out.getvalue())

v = voice_out.Speaker.__new__(voice_out.Speaker)
v.eleven_key = v.eleven_voice = v.kokoro = v.live = None
v._edge_down_until, v.fx = 0.0, 0.0
v.voice_chain = lambda text: ["one"]
v._live_ready = lambda: False
v._nothing_made = lambda failed: None
v.language_of = lambda text: "english"


async def _breaks(text, path, voice=None):
    Path(path).write_bytes(b"")
    raise RuntimeError("no audio")


def _no_sapi(text, path): raise RuntimeError("no voice")


v._edge_to_file, v._sapi_to_file = _breaks, _no_sapi
try:
    v._render_raw("Hello.", Path(TMP) / "clip")
except Exception:
    pass
check("a failed render leaves no empty file", not (Path(TMP) / "clip.mp3").exists())

print("\n=== 6. short-term and long-term memory ===")
import sqlite3

old = Path(TMP) / "old.db"
c = sqlite3.connect(str(old))
c.executescript("""CREATE TABLE facts (id INTEGER PRIMARY KEY AUTOINCREMENT, topic TEXT NOT NULL,
    fact TEXT NOT NULL, created REAL NOT NULL, updated REAL NOT NULL);
CREATE TABLE conversations (id INTEGER PRIMARY KEY AUTOINCREMENT, role TEXT NOT NULL,
    content TEXT NOT NULL, ts REAL NOT NULL);
INSERT INTO facts (topic, fact, created, updated) VALUES ('preferences', 'Likes masala chai.', 1, 1);
INSERT INTO conversations (role, content, ts) VALUES ('user', 'the bracket weighs two kilos', 5);""")
c.commit(); c.close()
m = Memory(old)
check("an old database upgrades with nothing lost",
      m.recall("chai")[0]["fact"] == "Likes masala chai." and "masala chai" in m.profile_block()
      and m.search_history("bracket weight")[0]["content"] == "the bracket weighs two kilos")
m.conn.close(); m = Memory(old)
check("opening it again changes nothing", len(m.recall()) == 1 and len(m.search_history("bracket")) == 1)

m.remember("caliper", "The brake caliper bracket is aluminium, 15 kN clamping.", kind="project")
m.note("document", "Brake Caliper Implementation", "C:/docs/caliper.docx")
m.note("document", "Brake Caliper Implementation", "C:/docs/caliper.docx")
m.note("document", "Gear Study", "C:/Users/someone/OneDrive/My Projects/x.docx")
check("where a thing is is told, never searched", "x.docx" in m.recall("gear study")[0]["fact"]
      and not any(m.related(t) for t in ("sync my OneDrive", "the derivative of x", "design something")))
m.note("research", "solid state batteries", "https://example.org/p1")
block = m.profile_block()
check("only facts about the user go with every request", "chai" in block and "caliper" not in block.lower())
got = m.related("carry on with the caliper work")
check("the right project comes back", len(got) == 2 and all("aliper" in r["fact"] for r in got), got)
check("noted twice is one memory", sum("Implementation" in r["fact"] for r in m.recall("caliper")) == 1)
check("unrelated requests attach nothing", not any(m.related(t) for t in (
    "what's the weather in Pune", "make a document about my work", "open Chrome", "do some research",
    "build it", "", "\"' OR * NEAR(")))
check("a remembered word in another form is found", bool(m.related("any news on the battery front?")))
check("recall with several words, any order", "aluminium" in m.recall("bracket caliper")[0]["fact"])
check("part of a word is still found", bool(m.recall("alumin")))
for i in range(60):
    m.remember("preferences", f"Preference number {i} is a sentence of ordinary length.")
check("at most 1,500 characters of facts are sent, the newest first",
      len(m.profile_block()) <= 1500 and "number 59" in m.profile_block())
check("a fact that didn't fit comes back when it matters",
      any("chai" in r["fact"] for r in m.related("order some chai")))
m.forget("caliper")
check("forget removes the automatic notes too",
      not m.recall("caliper") and not m.related("the caliper") and m.recall("batteries"))
m.remember("home", "The flat has a north balcony.")
m.forget("balcony flat")
check("forget needs every word when the phrase isn't there", not m.recall("balcony"))
m.forget("the preference balcony")
check("and never removes on one shared word", len(m.recall(limit=100)) > 50)
m.conn.executemany("INSERT INTO conversations (role, content, ts) VALUES ('user', ?, ?)",
                   [(f"request {i} about gear {i % 97} and shaft {i % 89}", i) for i in range(10000)])
m.conn.commit()
took = []
for q in ("gear 42 shaft", "bracket", "request about shaft 12"):
    best = 1.0                          # of eight: the code's time, not a busy machine's
    for _ in range(8):
        t0 = time.perf_counter(); m.search_history(q); m.related(q)
        best = min(best, time.perf_counter() - t0)
    took.append(best)
check("a search over 10,000 rows takes under 40 ms", max(took) < 0.04, took)      # 15 on this laptop, 20 to 30 when it's busy
m.conn.close()

from core.brain import shorten_old_results
turn = lambda n: [{"role": "user", "content": f"q{n}", "said": f"q{n}"},
                  {"role": "model", "function_calls": [{"name": "t", "args": {}}]},
                  {"role": "tool", "tool_name": "t", "content": f"{n}" * 5000},
                  {"role": "model", "text": "a" * 900, "function_calls": []}]
msgs = [x for n in range(1, 5) for x in turn(n)]
before = [x["role"] for x in msgs]
shorten_old_results(msgs)
sizes = [len(x["content"]) for x in msgs if x["role"] == "tool"]
check("results over two turns old shrink; words and replies stay",
      sizes[0] < 520 and sizes[1] < 520 and sizes[2:] == [5000, 5000]
      and "look it up again" in msgs[2]["content"] and [x["role"] for x in msgs] == before
      and len(msgs[3]["text"]) == 900, sizes)
again = msgs[2]["content"]; shorten_old_results(msgs)
check("shrinking twice changes nothing", msgs[2]["content"] == again)

print("\n=== 7. Tavily's monthly credits ===")
from skills import web

calls, month, told_by_tavily = [], ["2026-12"], [None]
web._credits_file = lambda: Path(TMP) / "credits.json"
web._month = lambda: month[0]
web._tavily_reported = lambda: told_by_tavily[0]
web._cfg.secret = lambda k: "k" if k == "TAVILY_API_KEY" else ""


class _Tav:
    def post(self, url, **k):
        calls.append(url)
        return SimpleNamespace(raise_for_status=lambda: None, json=lambda: {
            "results": [{"title": "T", "content": "body", "url": "u"}]})
    def get(self, *a, **k): raise OSError("offline")


web._session = _Tav()
web._ddg = web._PROVIDERS["ddgs"] = lambda q, n, news: [{"title": "D", "body": "b", "url": "d"}]
web.web_search("one"); web.web_search("two")
check("each search counts one, and survives a restart",
      web.tavily_credits() == (2, 1000) and "2" in web._credits_file().read_text())
told_by_tavily[0] = 798
web.sync_tavily()
check("Tavily's own higher count wins", web.tavily_credits()[0] == 798)
told_by_tavily[0] = 0
web.sync_tavily()
check("its count lags: a lower one doesn't", web.tavily_credits()[0] == 798)
alarms = []
web.on_credits = alarms.append
first = web.web_search("three") + web.web_search("four")
check("crossing 80% sets off one alarm, and nothing goes to the model",
      len(alarms) == 1 and "800 of 1,000" in alarms[0] and "1,000" not in first, alarms)
told_by_tavily[0] = 899
web.sync_tavily(); web.web_search("five"); web.web_search("five b")
check("and one more at 90%", len(alarms) == 2 and "900 of 1,000" in alarms[1], alarms)
told_by_tavily[0] = 950
web.sync_tavily(); n = len(calls)
out = web.web_search("six"); web.web_search("seven")
check("near the limit it stops asking Tavily and searches elsewhere",
      len(calls) == n and "D\nb\nd" in out and len(alarms) == 3 and "next month" in alarms[2], alarms)
web.check_credits_at_start()
check("every start over 80% shows it again", len(alarms) == 4, alarms)
month[0] = "2027-01"; told_by_tavily[0] = None
web.web_search("eight")
check("a new month starts again", len(calls) == n + 1 and web.tavily_credits()[0] == 1)
web.check_credits_at_start()
check("a start under 80% shows nothing", len(alarms) == 4)

from core import hud as hud_mod
h = hud_mod.Hud(enabled=False)
h.alert("Tavily: 800 of 1,000", seconds=0.2)
h.idle(); h.subtitle("Hello.")
shown = h.view()["alert"]
time.sleep(0.5)
check("the card shows the alarm for a while, whatever else happens",
      shown == "Tavily: 800 of 1,000" and h.view()["alert"] == "" and 'id="alert"' in hud_mod.desktop.page())

import threading
print("\n=== 8. the Google sign-in's reminders ===")
import json
from skills import google_services as gs
gfile = Path(tmp.name) / "google_signin.json"
gs._signin_path = lambda: gfile
START, DAY = 1_798_456_259.0, 86400
check("never signed in: nothing to remind about", gs.signin_reminder(START) is None)
gfile.write_text(json.dumps({"signed_in": START}))
check("quiet until a day before", gs.signin_reminder(START + 5.9 * DAY) is None)
soon, over = gs.signin_reminder(START + 6 * DAY), gs.signin_reminder(START + 7 * DAY)
check("a day before, it says when", soon and soon[0] == "soon" and "tomorrow at " in soon[1]
      and "--google-signin" in soon[2] and len(soon[2]) <= 70, soon)
check("later that day it says today", "today at" in gs.signin_reminder(
    time.mktime(time.localtime(START + 7 * DAY)[:3] + (0, 5, 0, 0, 0, -1)))[1])
check("the moment it ends, it says so", over and over[0] == "over" and "run out" in over[1]
      and len(over[2]) <= 70, over)


class _Card:
    def __init__(self): self.shown = []
    def alert(self, text, seconds=60): self.shown.append(text)


def _jarvis():
    j = jarvis.Jarvis.__new__(jarvis.Jarvis)
    j.cfg, j.hud, j.said, j._turn_lock = cfg, _Card(), [], threading.Lock()
    j.say = lambda text, **kw: j.said.append(text)
    return j


import contextlib, io
with contextlib.redirect_stdout(io.StringIO()):
    j = _jarvis()
    for day in (5, 6, 6.01, 6.5, 7, 7.01):
        j._remind_google_signin(START + day * DAY)
    k = _jarvis()
    k._remind_google_signin(START + 7.5 * DAY)
    gfile.write_text(json.dumps({"signed_in": START + 8 * DAY}))
    k._remind_google_signin(START + 8.1 * DAY); k._remind_google_signin(START + 14 * DAY)
check("said once a day before and once when it ends, on the card too",
      len(j.said) == 2 and "run out" in j.said[1] and len(j.hud.shown) == 2, (j.said, j.hud.shown))
check("the next start shows it on the card without saying it again; a new sign-in starts over",
      len(k.said) == 1 and "runs out" in k.said[0] and len(k.hud.shown) == 2, (k.said, k.hud.shown))
_get = gs._cfg.get
gs._cfg.get = lambda key, default=None: 0 if key == "google.signin_days" else _get(key, default)
check("signin_days 0 (a published app): no reminders", gs.signin_reminder(START + 30 * DAY) is None)
gs._cfg.get = _get


def _new_credentials():
    raise gs.NotSignedIn("made again")


gs._credentials = _new_credentials
gs._services.clear(); gs._services_since = gs.signed_in_at()
gs._services["calendar"] = "old"
same = gs._service("calendar", "v3")
gfile.write_text(json.dumps({"signed_in": START + 9 * DAY}))
try:
    again = gs._service("calendar", "v3")
except gs.NotSignedIn as e:
    again = str(e)
check("signed in again while JARVIS runs: the old connection is dropped",
      (same, again) == ("old", "made again"), (same, again))

print("\n=== 9. the 28 Dec live test ===")
from core import voice_in, voice_out

sp = voice_out.Speaker(cfg)
sp._ensure_mixer = lambda: True
played, rendering = [], threading.Event()


def _slow_render(text, base, pin=False):
    rendering.set()
    time.sleep(0.4)
    return Path(tmp.name) / "none.wav"


sp.render, sp.play_file = _slow_render, played.append
th = threading.Thread(target=sp.say, args=("The stops along your route are on the map.",))
th.start(); rendering.wait(2); sp.stop(); th.join(3)
check("stopped while its sentence is still being made: it's never played", not played, played)
sp.say("Next."); check("the next sentence plays as usual", len(played) == 1)


class _Guard:
    """Barges in the moment it's armed, `before` the sentence sounds or after."""
    heard = None

    def __init__(self): self.barged, self.relearned = threading.Event(), 0
    def arm(self): self.barged.set()
    def disarm(self): self.barged.clear()
    def capture(self): return "audio", 0.0
    def relearn(self): self.relearned += 1


class _Slow:
    """A speaker whose sentence takes a while; `sounds`: already audible."""
    def __init__(self, sounds):
        self.is_speaking, self.sounds, self.said = threading.Event(), sounds, []
        self._over = threading.Event()

    def say(self, text, pin=False):
        self.said.append(text)
        if self.sounds:
            self.is_speaking.set()
        self._over.wait(2)
        self.is_speaking.clear()

    def stop(self): self._over.set()


def _cut_in(sounds, then_heard=""):
    j = _jarvis()
    del j.say
    j.speaker, j.speech, j.text_mode, j.guard = _Slow(sounds), None, False, _Guard()
    j.hud.subtitle = lambda t: None
    j._voice_in_use, j._lead_in, j.voice, j._pending_voice = threading.Event(), None, None, None
    j._interrupt_requested, j._forget_earlier_keys = lambda: False, lambda: None
    j._log_cut_in = lambda *a, **k: None
    j._wait_for_echo_tail = lambda: time.sleep(0.05)

    class _Ears:
        def listen(self, **kw): return then_heard
    j.ears = _Ears()
    with contextlib.redirect_stdout(io.StringIO()):
        if sounds:
            _arm = j.guard.arm
            j.guard.arm = lambda: threading.Timer(0.15, _arm).start()
        return j, j.say("Sir, your document is ready.")


j, heard = _cut_in(sounds=False)
check("cut in before the announcement sounded: it says so", heard is False, heard)
j, heard = _cut_in(sounds=True)
check("cut in once it could be heard: not said again", heard is not False, heard)
j, _ = _cut_in(True, "What's the weather?")
check("a real cut-in doesn't make JARVIS harder to interrupt",
      j._listen_next() == "What's the weather?" and j.guard.relearned == 0, j.guard.relearned)
j, _ = _cut_in(True, "")
j._listen_next()
check("nothing said: it learns its echo again", j.guard.relearned == 1)
j, _ = _cut_in(True, "Your document is ready.")
check("its own words heard back aren't a request", j._listen_next() == "" and j.guard.relearned == 1)

j = _jarvis()
j.running, tries = True, []
j.brain = type("B", (), {"add_note": lambda self, n: tries.append("note")})()
j.say = lambda text, **k: (tries.append("say"), len(tries) > 2)[1]
j.announce_pause = 0.01
j.announce_background({"note": "n", "spoken": "it's ready."})
check("an announcement nobody heard comes again in the next gap",
      tries == ["note", "say", "say"], tries)

for text in ("Wait, wait, wait.", "Wait wait wait wait!", "Stop, stop.", "Okay wait, hold on."):
    check(f"{text!r} stops JARVIS at once", voice_in.is_stop_request(text))
check("'Wait for the document' is a request", not voice_in.is_stop_request("Wait for the document"))

seen = {}


class _Whisper:
    def transcribe(self, audio, **kw):
        seen.update(kw)
        return iter(()), None


ears = voice_in.Ears.__new__(voice_in.Ears)
ears.load_whisper = lambda: _Whisper()
ears.language, ears.beam_size, ears.hint, ears.hotwords = "en", 5, "", ""
ears.transcribe(None)
check("Whisper doesn't retry unclear speech five more times", seen.get("temperature") in (0, 0.0, [0.0]), seen)

from skills import maps
import skills.web as web2
TWO = [{"name": "Mah\u0101baleshwar", "admin1": "Maharashtra", "country": "India", "country_code": "IN",
        "latitude": 17.56, "longitude": 73.4, "population": 13598, "feature_code": "PPL"},
       {"name": "Mahabaleshwar", "admin1": "Maharashtra", "country": "India", "country_code": "IN",
        "latitude": 17.92323, "longitude": 73.65858, "population": 13393, "feature_code": "PPL"}]
asked = []
maps._place_search = lambda name: TWO
maps._nominatim = lambda q: (asked.append(q), [{"lat": "17.924", "lon": "73.657", "name": "Mahabaleshwar"}])[1]
hit, _note = maps.resolve_place("Mahabaleshwar", True)
check("two places with one name: the well-known one", hit and abs(hit[0] - 17.923) < 0.01, hit)
maps._nominatim = lambda q: []
check("... and without an answer, the first as before", maps.resolve_place("Mahabaleshwar", True)[0][0] == 17.56)
maps._nominatim = lambda q: (asked.append(q), [])[1]
asked.clear(); TWO[0]["population"] = 900000
maps.resolve_place("Mahabaleshwar", True)
check("a far bigger one needs no second look", asked == [])
TWO[0]["population"] = 13598
maps._nominatim = lambda q: [{"lat": "17.924", "lon": "73.657", "name": "Mahabaleshwar"}]
web2._load_places = lambda: {}
web2._places_file = lambda: Path(tmp.name) / "places.json"
_rget = web2.requests.get
web2.requests.get = lambda *a, **k: type("R", (), {"raise_for_status": lambda s: None,
                                                  "json": lambda s: {"results": TWO}})()
got = web2._geocode("Mahabaleshwar, Maharashtra")
web2.requests.get = _rget
check("the weather's place search agrees", abs(got[0] - 17.923) < 0.01, got)

from skills import documents as docs
draft = Path(tmp.name) / "Solar.docx"
docs._resolve = lambda path: (draft, True, "")
_allowed, docs.path_is_allowed = docs.path_is_allowed, lambda c, p: (True, "")
docs._pending[docs._key(draft)] = []
docs.add_to_document(content="# Cost Analysis and Economics\n\nA.")
said = docs.add_to_document(content="# Economic Viability and Cost Breakdown\n\nB.")
queue = docs._pending[docs._key(draft)]
check("asked again for the same section while drafting: it goes in once",
      len(queue) == 1 and "B." in queue[0][0] and "instead of" in said, (queue, said))
docs.add_to_document(content="# Maintenance and Cleaning\n\nC.")
check("a different section is added", len(queue) == 2, queue)
docs._pending.pop(docs._key(draft)); docs.path_is_allowed = _allowed

from core.brain import _tidy_second
check("the second service's stray 'Done.' isn't spoken",
      _tidy_second("Battery's at 82 percent. Done.") == "Battery's at 82 percent."
      and _tidy_second("Humidity 62 percent.\nDone.") == "Humidity 62 percent."
      and _tidy_second("Done.") == "Done." and _tidy_second("It is done.") == "It is done.")

from core import openai_chat as oc


class _Http:
    def __init__(self): self.gets = []
    def get(self, url, **kw): self.gets.append(url)


now = [100.0]
chat = oc.OpenAIChat("https://x/v1", "k", http=_Http(), clock=lambda: now[0])
chat.warm_up(); time.sleep(0.1); chat.warm_up(); time.sleep(0.1)
check("the second service's connection is opened when you start talking, once",
      chat.http.gets == ["https://x/v1/models"], chat.http.gets)
now[0] += 60; chat.warm_up(); time.sleep(0.1)
check("and again after a quiet spell", len(chat.http.gets) == 2)

import re
print("\n=== 10. sounding like a person ===")
from core import reactions as rx

for said, tool, want in (
        ("What's the weather in Pune?", "get_weather", "look"),
        ("Open Chrome.", "open_app", "do"),
        ("Solve this integral.", "solve_carefully", "think"),
        ("Why is the sky blue?", None, "think"),
        ("I had such a long day, I'm exhausted.", None, "feel"),
        ("I feel really stressed about work.", None, "feel"),
        ("I got the promotion!", None, "glad"),
        ("I passed my exam today.", None, "glad"),
        ("I finally got my project approved!", None, "glad"),
        ("My proposal was accepted today.", None, "glad"),
        ("I got my project rejected.", None, "feel"),
        ("My loan application was turned down.", None, "feel"),
        ("I didn't get the job.", None, "feel"),
        ("Was my proposal accepted?", None, "think"),
        ("Ok, ok tell me how the solar system works.", None, "think"),
        ("Hey Jarvis, so explain gravity to me.", None, "think"),
        ("Okay, I went home.", None, "ok"),
        ("I'm tired, what's on my calendar?", "get_calendar_events", "look"),
        ("I met an old friend today.", None, "ok"),
        ("How do I fix a tired suspension?", None, "think")):
    got = rx.kind_for(said, tool)
    check(f"reaction to {said!r}: {want}", got == want, got)
check("no reaction is a hum", not any(
    re.search(r"\b(?:h+m+|m{2,}|u+m+|u+h+)\b|हम्म|हं", line, re.I) for ks in rx.LINES.values() for lines in ks.values() for line in lines))
for lang, kinds in rx.LINES.items():
    check(f"{lang}: a reaction for every kind", set(kinds) == set(rx.KINDS) and all(kinds.values()))

acks = [("Right, on it.", 1), ("Let me look.", 2), ("Let me check, Sir.", 3), ("Yeah, I hear you.", 4)]
kinds = {"Right, on it.": "do", "Let me look.": "look", "Let me check, Sir.": "look",
         "Yeah, I hear you.": "feel"}
said = [rx.pick(acks, "look", kinds)[0] for _ in range(3)]
check("the fitting lines take turns", said == ["Let me look.", "Let me check, Sir.", "Let me look."], said)
check("nothing fits yet: a neutral one, never a feeling",
      rx.pick(acks, "think", kinds)[0] in ("Right, on it.", "Let me look.", "Let me check, Sir."))
waiting = [("Still thinking, Sir.", 5)]
kinds["Still thinking, Sir."] = "still"
check("'still thinking' is never the first reaction, nor anything else the second",
      rx.pick(list(waiting), "think", kinds) is None and rx.pick(list(acks), "still", kinds) is None
      and rx.pick(waiting + acks, "still", kinds)[0] == "Still thinking, Sir.")
check("sharing something sad never gets 'On it'",
      rx.pick([a for a in acks if a[1] != 4], "feel", kinds) is None and rx.pick([], "look", kinds) is None)

for whole, want in (("Right, your battery is at eighty percent.", "Your battery is at eighty percent."),
                    ("Hmm, that depends.", "That depends."), ("Hm, that depends.", "That depends."), ("Oh, Sir, it's raining.", "It's raining."),
                    ("Right, Sir.", ""), ("Oh no, that sounds awful.", "Oh no, that sounds awful."),
                    ("So far, it's dry.", "So far, it's dry."), ("Right now it's dry.", "Right now it's dry."),
                    ("Well done, Sir.", "Well done, Sir.")):
    got = rx.without_opener(whole, ("Sir", "Boss"))
    check(f"after a reaction, {whole!r} -> {want!r}", got == want, got)

import numpy as np
from core import voice_fx as vfx
from core.voice_out import Speaker as _Speaker

quiet, tone = np.zeros(24000, "float32"), 0.3 * np.sin(np.arange(24000) * 0.1).astype("float32")
raw = vfx.write_wav(Path(tmp.name) / "raw.wav", np.concatenate([quiet, tone, quiet]), vfx.SR).read_bytes()
plain = _Speaker.__new__(_Speaker)
plain.fx, plain.gap = 0.0, 0.3
clip, _ = plain._save_clip(raw, Path(tmp.name) / "plain.mp3")
length = len(vfx.decode(clip, vfx.SR)) / vfx.SR
check("without the AI effect, the silence around a sentence is still cut", 1.2 < length < 1.5, length)

print("\nALL GREEN" if not FAILED else f"\n{len(FAILED)} FAILED: {FAILED}")
sys.exit(1 if FAILED else 0)
