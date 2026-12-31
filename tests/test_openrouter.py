"""OpenRouter behind the same calls Google's models use: what is sent, what comes
back, the rule that private data goes only to hosts that keep nothing, credit.
A fake network throughout: no key, no cost. Seconds."""
import json
import os
import sys
import threading
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
os.chdir(ROOT)
sys.path.insert(0, str(ROOT))
sys.stdout.reconfigure(encoding="utf-8")
for _key in ("GROQ_API_KEY", "TAVILY_API_KEY", "BRAVE_API_KEY", "SERPER_API_KEY", "GEMINI_API_KEY"):
    os.environ[_key] = ""
os.environ["OPENROUTER_API_KEY"] = "test-key"
os.environ["JARVIS_SERVICE"] = "openrouter"

import httpx  # noqa: E402
from google.genai import types as T  # noqa: E402

from core import gemini, openai_chat, openrouter  # noqa: E402
from core.config import Config  # noqa: E402

FAIL = []


def check(what, ok, detail=""):
    print(("  ok    " if ok else "  FAIL  ") + what + (f"   [{detail}]" if detail and not ok else ""))
    if not ok:
        FAIL.append(what)


def sse(*events, comments=0):
    lines = [": OPENROUTER PROCESSING\n\n"] * comments
    lines += [f"data: {json.dumps(e)}\n\n" for e in events]
    return "".join(lines) + "data: [DONE]\n\n"


def delta(text=None, calls=None, finish=None, **more):
    d = {}
    if text is not None:
        d["content"] = text
    if calls is not None:
        d["tool_calls"] = calls
    return {"choices": [{"delta": d, "finish_reason": finish}], **more}


USAGE = {"choices": [], "usage": {"prompt_tokens": 100, "completion_tokens": 7, "cost": 0.25,
                                  "prompt_tokens_details": {"cached_tokens": 60}}}


class Net:
    """Answers per host, and keeps every request."""
    def __init__(self, **answers):
        self.answers, self.sent, self.gets = answers, [], []

    def __call__(self, request):
        if request.method == "GET":
            self.gets.append(request.url.path)
            path = request.url.path.rsplit("/", 1)[-1]
            return httpx.Response(200, json=self.answers.get(path, {"data": {}}))
        body = json.loads(request.content)
        self.sent.append(body)
        answer = self.answers.get(body["provider"]["only"][0].split("/")[0], sse(delta("Hello."), delta(finish="stop")))
        if callable(answer):
            answer = answer(body)
        if isinstance(answer, tuple):
            return httpx.Response(answer[0], json={"error": {"code": answer[0], "message": answer[1],
                                                             "metadata": answer[2] if len(answer) > 2 else {}}})
        return httpx.Response(200, text=answer, headers={"content-type": "text/event-stream"})


def client(net, **kw):
    return openrouter.Client("test-key", http=httpx.Client(transport=httpx.MockTransport(net)), **kw)


def llm(net, cfg=None):
    g = gemini.Gemini(cfg or Config(), verbose=False)
    g.cfg._raw["assistant"]["openrouter"]["everyday"] = [MODEL, "openai/gpt-oss-120b@cerebras/fp16"]
    g.client = client(net)
    return g


cfg = Config()
MODEL = "openai/gpt-oss-120b@groq"
TOOLS = [T.Tool(function_declarations=[T.FunctionDeclaration(
    name="get_weather", description="Weather.", parameters_json_schema={
        "type": "object", "required": ["place"],
        "properties": {"place": {"type": "string"}, "days": {"type": "integer"},
                       "units": {"type": "string", "enum": ["c", "f"]}}})])]


def config(**kw):
    return T.GenerateContentConfig(system_instruction="Be brief.", max_output_tokens=500,
                                   thinking_config=T.ThinkingConfig(thinking_level=T.ThinkingLevel.MINIMAL), **kw)


print("[1] which model does which job")
check("everyday, strong and screen have their own chains",
      cfg.service == "openrouter" and cfg.models[0] == MODEL and cfg.strong_models[0].endswith("@crusoe/bf16")
      and cfg.screen_models[0].startswith("google/gemma-4"), cfg.models)
check("every chain has a backup", all(len(c) >= 2 for c in (cfg.models, cfg.strong_models, cfg.writing_models, cfg.screen_models)))
check("documents and pages have a writer of their own", not any("gpt-oss" in m for m in cfg.writing_models), cfg.writing_models)
os.environ["JARVIS_SERVICE"] = "google"
check("one setting goes back to Google", Config().models[0].startswith("gemini")
      and Config().strong_models[0].startswith("gemini") and Config().writing_models == Config().strong_models and Config().screen_models == Config().models)
os.environ["JARVIS_SERVICE"] = "openrouter"

print("[2] what is sent")
net = Net()
c = client(net)
history = [
    T.Content(role="user", parts=[T.Part(text="Weather in Pune?")]),
    T.Content(role="model", parts=[T.Part(function_call={"name": "get_weather", "args": {"place": "Pune"}}),
                                   T.Part(function_call={"name": "get_weather", "args": {"place": "Nashik"}})]),
    T.Content(role="user", parts=[T.Part.from_function_response(name="get_weather", response={"result": "30"})]),
    T.Content(role="user", parts=[T.Part.from_function_response(name="get_weather", response={"result": "28"})]),
    T.Content(role="model", parts=[T.Part(text="Warm.")]),
    T.Content(role="user", parts=[T.Part(text="Thanks")])]
c.models.generate_content(model=MODEL, contents="x", config=config(tools=TOOLS))
b = net.sent[0]
check("the model and its host, by name", b["model"] == "openai/gpt-oss-120b" and b["provider"]["only"] == ["groq"])
check("every request: nothing kept, no training, nowhere else",
      b["provider"]["zdr"] is True and b["provider"]["data_collection"] == "deny"
      and b["provider"]["allow_fallbacks"] is False)
m = openrouter.request("google/gemma-4-31b-it@modelrun/fp4", history, config(tools=TOOLS))["messages"]
check("the conversation, in order", [x["role"] for x in m] ==
      ["system", "user", "assistant", "tool", "tool", "assistant", "user"], [x["role"] for x in m])
ids = [t["id"] for t in m[2]["tool_calls"]]
check("each result belongs to its own call", len(set(ids)) == 2 and [m[3]["tool_call_id"], m[4]["tool_call_id"]] == ids
      and m[3]["content"] == "30" and json.loads(m[2]["tool_calls"][1]["function"]["arguments"]) == {"place": "Nashik"})
params = b["tools"][0]["function"]["parameters"]
check("an optional setting may be empty, a needed one may not",
      params["properties"]["days"]["type"] == ["integer", "null"] and params["properties"]["place"]["type"] == "string"
      and None in params["properties"]["units"]["enum"])
check("JARVIS's own tool list is left as it was",
      TOOLS[0].function_declarations[0].parameters_json_schema["properties"]["days"]["type"] == "integer")
check("little thinking, with room for it", b["reasoning"] == {"effort": "low"} and b["max_tokens"] > 500)
c.models.generate_content(model=MODEL, contents="hi", config=config(tools=TOOLS, tool_config=T.ToolConfig(
    function_calling_config=T.FunctionCallingConfig(mode="ANY", allowed_function_names=["get_weather"]))))
check("a tool that must run", net.sent[-1]["tool_choice"] == {"type": "function", "function": {"name": "get_weather"}})
c.models.generate_content(model=MODEL, contents="hi", config=config(tools=TOOLS, tool_config=T.ToolConfig(
    function_calling_config=T.FunctionCallingConfig(mode="NONE"))))
check("no more tools", net.sent[-1]["tool_choice"] == "none" and net.sent[-1]["tools"])
c.models.generate_content(model="google/gemma-4-31b-it@modelrun/fp4", config=config(),
                          contents=[T.Part.from_bytes(data=b"PNG", mime_type="image/png"), "What is it?"])
u = net.sent[-1]["messages"][-1]["content"]
check("a picture and its question go together", {p["type"] for p in u} == {"text", "image_url"}
      and [p for p in u if p["type"] == "image_url"][0]["image_url"]["url"] == "data:image/png;base64,UE5H")
check("no thinking when reading a picture", net.sent[-1]["reasoning"] == {"enabled": False})

print("[3] the privacy rule is in the code")
n = len(net.sent)
for bad in ("google/gemini-3.1-flash-lite@google-vertex", "openai/gpt-oss-120b@Google-Vertex/us", "openai/gpt-oss-120b"):
    try:
        c.models.generate_content(model=bad, contents="hi", config=config())
        ok = False
    except Exception as e:
        ok = not gemini.is_transient(e)
    check(f"refused before anything is sent: {bad}", ok and len(net.sent) == n)
check("the hosts in config.yaml are allowed",
      all(openrouter.split(x) for x in cfg.models + cfg.strong_models + cfg.writing_models + cfg.screen_models))

print("[4] what comes back")
calls = [{"index": 0, "id": "a", "function": {"name": "get_weather<|channel|>x", "arguments": '{"place": "Pu'}}]
net = Net(groq=sse(delta("One "), delta("moment."), delta(calls=calls),
                   delta(calls=[{"index": 0, "function": {"arguments": 'ne", "days": null}'}}]),
                   delta(finish="tool_calls"), USAGE, comments=2))
c = client(net)
chunks = list(c.models.generate_content_stream(model=MODEL, contents="hi", config=config(tools=TOOLS)))
texts = [p.text for ch in chunks for p in (ch.candidates[0].content.parts or []) if p.text]
fc = [p.function_call for ch in chunks for p in (ch.candidates[0].content.parts or []) if p.function_call]
check("words before a tool call aren't kept back", texts == ["One moment."] and not chunks[0].candidates[0].content.parts[0].function_call, texts)
long = ["It's thirty degrees in Pune, clear and dry, with a light ", "breeze from the west. ", "Tomorrow is the same."]
got = [p.text for ch in client(Net(groq=sse(*map(delta, long), delta(finish="stop")))).models.generate_content_stream(model=MODEL, contents="hi", config=config())
       for p in ch.candidates[0].content.parts or [] if p.text]
check("after a first look at the opening, words as they arrive", got == [long[0] + long[1], long[2]], got)
check("a tool call whole, its name clean, empty settings dropped",
      len(fc) == 1 and fc[0].name == "get_weather" and fc[0].args == {"place": "Pune"}, fc)
use = chunks[-1].usage_metadata
check("tokens and cost are counted", use.prompt_token_count == 100 and use.cached_content_token_count == 60
      and abs(c.spent - 0.25) < 1e-9)
whole = c.models.generate_content(model=MODEL, contents="hi", config=config(tools=TOOLS))
check("a whole reply is the same", whole.text == "One moment." and whole.candidates[0].content.parts[-1].function_call.name == "get_weather")
net.answers["groq"] = sse(delta("Cut"), delta(finish="length"))
check("cut at the length limit is said so",
      "MAX_TOKENS" in str(c.models.generate_content(model=MODEL, contents="x", config=config()).candidates[0].finish_reason))


def code_of(answer):
    try:
        list(client(Net(groq=answer)).models.generate_content_stream(model=MODEL, contents="x", config=config(tools=TOOLS)))
    except Exception as e:
        return e
    return None


print("[5] when it goes wrong")
e = code_of((400, "Provider returned error", {"raw": "Tool call validation failed: `/days`: expected integer, but got null"}))
check("a refused tool call: the next host, and this one isn't rested", gemini.is_transient(e) and e.rest == 0, repr(e))
e = code_of(sse(delta(calls=[{"index": 0, "function": {"name": "get_weather", "arguments": '{"pla'}}]), delta(finish="tool_calls")))
check("a garbled tool call: the next host", e is not None and gemini.is_transient(e), repr(e))
e = code_of((404, "No endpoints found matching your data policy (Zero data retention)"))
check("no strict host free: not written off for a day", gemini.is_transient(e) and gemini.status_of(e) != 404, repr(e))
e = code_of((400, "Invalid value for temperature"))
check("a bad request is a bad request", not gemini.is_transient(e), repr(e))
e = code_of((401, "No auth credentials found"))
check("a refused key isn't tried again", not gemini.is_transient(e) and gemini.status_of(e) == 401, repr(e))
e = code_of(sse({"error": {"code": 502, "message": "Upstream error"}, "choices": []}))
check("an error inside the stream", gemini.is_transient(e), repr(e))
e = code_of("".join(f"data: {json.dumps(x)}\n\n" for x in [delta("")]))
check("a stream that just ends", e is not None and gemini.is_transient(e), repr(e))


class Dripping(httpx.SyncByteStream):
    def __iter__(self):
        for _ in range(40):
            time.sleep(0.02)
            yield b": OPENROUTER PROCESSING\n\n"


t0 = time.monotonic()
try:
    openrouter.Client("k", timeout=0.2, http=httpx.Client(transport=httpx.MockTransport(
        lambda r: httpx.Response(200, stream=Dripping())))).models.generate_content(model=MODEL, contents="x", config=config())
    e = None
except Exception as x:
    e = x
check("'still working' forever counts as silence", e is not None and gemini.is_transient(e) and time.monotonic() - t0 < 0.6, repr(e))

print("[5b] it thinks before it speaks (31 Dec: \"Reminder ... ... We need to\")")
past = [T.Content(role="user", parts=[T.Part(text="Weather?")]),
        T.Content(role="model", parts=[T.Part(function_call={"name": "get_weather", "args": {"place": "Pune"}})]),
        T.Content(role="user", parts=[T.Part.from_function_response(name="get_weather", response={"result": "30, clear"})]),
        T.Content(role="model", parts=[T.Part(text="Warm, Sir.")]), T.Content(role="user", parts=[T.Part(text="And Mumbai?")]),
        T.Content(role="model", parts=[T.Part(function_call={"name": "get_weather", "args": {"place": "Mumbai"}})]),
        T.Content(role="user", parts=[T.Part.from_function_response(name="get_weather", response={"result": "33"})])]
m = openrouter.request(MODEL, past, config(tools=TOOLS))["messages"]
m = [x for x in m if x["role"] != "system"]
check("a finished turn's lookup rides in its question", [x["role"] for x in m] == ["user", "assistant", "user", "assistant", "tool"]
      and m[0]["content"].startswith("Weather?") and "get_weather" in m[0]["content"] and "30, clear" in m[0]["content"], m)
check("the turn going on keeps its real call and result", m[3]["tool_calls"][0]["id"] == m[4]["tool_call_id"] and m[4]["content"] == "33", m)
check("its past turns show it thought first", all(x.get("reasoning") for x in m if x["role"] == "assistant"), m)
m = openrouter.request("google/gemma-4-31b-it@modelrun/fp4", past, config())["messages"]
check("only for the model that needs it", not any("reasoning" in x for x in m) and sum(x["role"] == "tool" for x in m) == 2, m)
m = openrouter.request(MODEL, past[:1] + past[3:5], config())["messages"]
check("...and only in a conversation, not when a page or a document is put right", not any("reasoning" in x for x in m), m)
for bad in (["Reminder ", "\u2026 \u2026 ", "... ..."], ["India \u2014 the \u200b \u200b", " \u2014 ... \u2026 ... We"], ["We need to respond ", "succinctly.Done, Sir."],
            ["All right \u2026 \u2026 ... We need", " to answer."]):
    e = code_of(sse(*[delta(x) for x in bad], delta(finish="stop")))
    check(f"garbled, caught before a word of it is heard: {''.join(bad)[:30]!r}", e is not None and gemini.is_transient(e) and e.rest == 0, repr(e))
for good in ("Well... I'd wait, Sir. It clears up by four.", "We need milk, eggs and bread, Sir.", "Hm\u2026 let me think. Yes."):
    r = client(Net(groq=sse(*[delta(x) for x in good.split(" ") for x in (x + " ",)], delta(finish="stop")))).models.generate_content(model=MODEL, contents="x", config=config())
    check(f"an ordinary answer goes through: {good[:24]!r}", r.text.strip() == good, r.text)
net = Net(groq=sse(delta("Reminder \u2026 \u2026 ... ..."), delta(finish="stop")), cerebras=sse(delta("Reminder set, Sir."), delta(finish="stop")))
g = llm(net)
heard = "".join(p.text or "" for ch, _m in g.stream(contents=["hi"], config=config()) for p in ch.candidates[0].content.parts or [])
check("the next host answers instead", heard == "Reminder set, Sir.", heard)

print("[6] over to the backup")
net = Net(groq=(503, "Provider overloaded"), cerebras=sse(delta("From the backup."), delta(finish="stop")))
g = llm(net)
got = list(g.stream(contents=["hi"], config=config()))
check("streamed: the next host answers", got[0][0].text == "From the backup." and got[0][1].endswith("@cerebras/fp16"))
check("the busy host rests", g.models()[0].endswith("@cerebras/fp16"))
net = Net(groq=(400, "Tool call validation failed", {}), cerebras=sse(delta("Fine."), delta(finish="stop")))
g = llm(net)
resp, used = g.generate(contents=["hi"], config=config())
check("whole: a refused tool call goes to the next host", resp.text == "Fine." and g.models()[0] == MODEL, g.models())
g = llm(Net(groq=(503, "x"), cerebras=(503, "x")))
try:
    g.generate(contents=["hi"], config=config())
except gemini.AllModelsBusy as e:
    said = e.spoken("Sir")
check("none free: it says so, and names no Google", "Google" not in said and "Gemini" not in said and "Sir" in said, said)

print("[7] credit")
for answer, word in (((402, "Insufficient credits"), "credit"), ((403, "Key limit exceeded (monthly limit)"), "limit")):
    net = Net(groq=answer, cerebras=sse(delta("no"), delta(finish="stop")))
    g = llm(net)
    for how in ("generate", "stream"):
        net.sent.clear()
        try:
            r = getattr(g, how)(contents=["hi"], config=config())
            list(r) if how == "stream" else r
            said = ""
        except gemini.AllModelsBusy as e:
            said = e.spoken("Sir")
        check(f"{answer[0]} {how}: said plainly, asked only once", word in said and "Sir" in said and len(net.sent) == 1, said)
    check("and no host is blamed for it", g.models()[0] == MODEL)
KEY = {"data": {"limit": 20, "limit_remaining": 15.0, "limit_reset": "monthly"}}
c = client(Net(key=KEY, credits={"data": {"total_credits": 10, "total_usage": 8.0}}))
check("what's left is the smaller of credit and limit", c.check_credit() == (2.0, "credit"))
c.spent += 1.5
check("what was spent since is taken off", abs(c.left()[0] - 0.5) < 1e-9)
c = client(Net(key={"data": {"limit": 20, "limit_remaining": 1.0}}, credits={"data": {"total_credits": 50, "total_usage": 8.0}}))
check("the limit can be what's nearly used up", c.check_credit() == (1.0, "limit"))
check("not known: no alarm", client(Net()).check_credit() == (None, "") and openrouter.low_credit(None, "", cfg) is None)
low, last = openrouter.low_credit(2.0, "credit", cfg), openrouter.low_credit(0.4, "limit", cfg)
check("a warning early, a clearer one near the end", openrouter.low_credit(9.0, "credit", cfg) is None
      and low[0] != last[0] and "credit" in low[1] and "limit" in last[1], (low, last))

print("[8] quick questions")
second = openai_chat.service(cfg)
model, options = openrouter.quick(cfg)
check("the small model, both its hosts, under the same rule", model == "openai/gpt-oss-20b"
      and options["provider"]["only"] == ["coreweave/fp4", "groq"] and options["provider"]["zdr"] is True
      and options["provider"]["data_collection"] == "deny" and options["provider"]["allow_fallbacks"] is False, options)
check("asked at OpenRouter, not at Groq directly", second.url.startswith("https://openrouter.ai/"))

print("[9] a whole turn, through the brain")
from core.brain import Brain  # noqa: E402
from core.memory import Memory  # noqa: E402
from skills.registry import Registry, obj, s  # noqa: E402

db = ROOT / "data" / "_test_openrouter.db"
db.unlink(missing_ok=True)


def brain(net):
    gemini._shared = None
    mem = Memory(db)
    reg = Registry(cfg, mem)
    reg.add("get_weather", "Weather for a place.", obj({"place": s("Where.")}, ["place"]), lambda place="": f"30 in {place}")
    b = Brain(cfg, reg, mem, confirm_fn=lambda *a: False, verbose=False)
    b.llm.client = client(net)
    b.llm.verbose = False
    b.toolbox = None
    return b


def two_steps(body):
    if body["messages"][-1]["role"] == "tool":
        return sse(delta("[joy 0.3] Thirty "), delta("degrees, Sir."), delta(finish="stop"), USAGE)
    return sse(delta(calls=[{"index": 0, "id": "z", "function": {"name": "get_weather", "arguments": '{"place":"Nashik"}'}}]),
               delta(finish="tool_calls"), USAGE)


net = Net(groq=two_steps)
br = brain(net)
heard = []
said = br.think("Please check the weather in Nashik for my trip tomorrow", on_text=heard.append)
check("the tool ran and the answer was spoken", "Thirty degrees, Sir." in "".join(heard) and "joy" not in "".join(heard), heard)
check("starts without any Google key", os.environ["GEMINI_API_KEY"] == "")
check("the tool's result went back", net.sent[-1]["messages"][-1]["content"] == "30 in Nashik", net.sent[-1]["messages"][-1])
check("every request of the turn was strict", net.sent and all(x["provider"]["zdr"] is True and x["provider"]["only"]
                                                             and not x["provider"]["only"][0].startswith("google") for x in net.sent))
br = brain(Net(groq=(402, "Insufficient credits")))
heard = []
said = br.think("Tell me about the tides and why they happen", on_text=heard.append)
check("no credit: JARVIS says that, not 'couldn't reach my model'", "credit" in said and "OpenRouter" in said, said)
br = brain(Net(groq=(402, "Insufficient credits")))
br.language = "hindi"
said = br.think("ज्वार क्यों आता है, ज़रा समझाओ", on_text=heard.append)
check("and in Hindi, as a man", "क्रेडिट" in said and "जाऊँगा" in said, said)
check("no limited mode on another service", br._limited_ok() is False)
br = brain(Net())
br.language = "hindi"
check("Hindi never goes to the small model", br._wants_simple("What is the capital of France?", []) is False)
br.language = "english"
check("a plain question does", br._wants_simple("What is the capital of France?", []) is True)

print("[9b] the warning is said once at each level")
from types import SimpleNamespace  # noqa: E402

import jarvis  # noqa: E402
from contextlib import nullcontext  # noqa: E402

j = jarvis.Jarvis.__new__(jarvis.Jarvis)
state, spoken, now = {}, [], [9.0, "credit"]
j.cfg = cfg
j.memory = SimpleNamespace(get_state=lambda k, d=None: state.get(k, d), set_state=lambda k, v: state.update({k: v}))
j.brain = SimpleNamespace(llm=SimpleNamespace(client=SimpleNamespace(check_credit=lambda: tuple(now))))
j.hud = SimpleNamespace(alert=lambda *a, **k: None)
j._my_turn, j._chime, j.say = nullcontext, (lambda *a: None), (lambda t, *a, **k: spoken.append(t))
for left in (9.0, 1.9, 1.7, 0.4, 0.3, 9.0, 1.9):
    now[0] = left
    j._remind_credit()
check("low, nearly finished, and again after a top-up", len(spoken) == 3 and "nearly" in spoken[1], spoken)

print("[10] the other jobs ask their own models")
asked = {}


class Spy:
    def generate(self, contents, config=None, models=None):
        asked["models"] = models
        return T.GenerateContentResponse(candidates=[T.Candidate(content=T.Content(role="model", parts=[T.Part(text="A page.")]))]), "x"


gemini._shared = Spy()
from skills import imagery, reasoning, system_control, ui_builder  # noqa: E402
shot = ROOT / "data" / "_test_shot.png"
shot.write_bytes(b"PNG")
system_control._cfg, real = cfg, system_control._grab_screen
system_control._grab_screen = lambda: shot
check("the screen goes to the model that sees", system_control.look_at_screen("?") == "A page." and asked["models"] == cfg.screen_models)
system_control._grab_screen = real
shot.unlink()
ui_builder._cfg = cfg
check("pages: the writers, then the everyday ones", ui_builder._chain() == cfg.writing_models + cfg.models)
imagery._cfg = cfg
said = imagery.generate_image("a red bicycle")
check("creating pictures says it isn't set up, and sends nothing to Google", said.startswith("NOT DONE") and "red bicycle" not in said, said)


class Reg:
    def __init__(self):
        self.cfg, self.tools = cfg, {}

    def add(self, name, _d, schema, fn, **_k):
        self.tools[name] = schema


r = Reg()
reasoning.register(r)
check("no promise of checking with code", "check_with_code" not in r.tools["solve_carefully"]["properties"])

gemini._shared = None
try:
    db.unlink(missing_ok=True)
except OSError:
    pass
print("\n" + ("ALL GREEN" if not FAIL else f"{len(FAIL)} FAILED: " + "; ".join(FAIL)))
sys.stdout.flush()
os._exit(1 if FAIL else 0)
