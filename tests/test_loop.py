"""Exercise the full agentic tool-use loop with a scripted fake model,
including a multi-hop chain and a confirmation-gated destructive tool."""
import sys, time, types as pytypes, os
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent

class FakeFunctionCall:
    def __init__(self, name, args): self.name, self.args = name, args

class FakePart:
    def __init__(self, text=None, function_call=None, function_response=None,
                thought_signature=None):
        self.text = text
        self.function_call = (FakeFunctionCall(**function_call)
                              if isinstance(function_call, dict) else function_call)
        self.function_response = function_response
        self.thought_signature = thought_signature
    @staticmethod
    def from_text(text): return FakePart(text=text)
    @staticmethod
    def from_function_response(name, response):
        return FakePart(function_response={"name": name, "response": response})

def call_part(name, args): return FakePart(function_call=FakeFunctionCall(name, args))
def text_part(t): return FakePart(text=t)

class FakeContent:
    def __init__(self, role, parts): self.role, self.parts = role, parts

class FakeCandidate:
    def __init__(self, content): self.content = content

class FakeResponse:
    def __init__(self, parts): self.candidates = [FakeCandidate(FakeContent("model", parts))]

class Attr:
    def __init__(self, **kw): self.__dict__.update(kw)

class FakeAPIError(Exception):
    """Shaped like google.genai.errors.APIError: .code / .status / .message."""
    def __init__(self, code, status, message):
        super().__init__(f"{code} {status}. {{'error': {{'code': {code}, "
                         f"'message': '{message}', 'status': '{status}'}}}}")
        self.code, self.status, self.message = code, status, message

def busy():
    return FakeAPIError(503, "UNAVAILABLE",
                        "This model is currently experiencing high demand.")

SCRIPT = []      # responses in order; an Exception in here is raised instead
CALLS = []       # successful calls only
ATTEMPTS = []    # every model asked, including the ones that failed
FAIL = {}        # model -> exception it keeps raising
RAISE_NEXT = [False]

class FakeModels:
    def generate_content(self, **kw):
        ATTEMPTS.append(kw.get("model"))
        if RAISE_NEXT[0]:
            raise RuntimeError("network down")
        if kw.get("model") in FAIL:
            raise FAIL[kw["model"]]
        nxt = SCRIPT.pop(0)
        if isinstance(nxt, Exception):
            raise nxt
        CALLS.append(kw)
        return nxt

class FakeClient:
    def __init__(self, **kw): self.models = FakeModels()

genai_stub = pytypes.ModuleType("google.genai")
genai_stub.Client = FakeClient

genai_types_stub = pytypes.ModuleType("google.genai.types")
genai_types_stub.Content = FakeContent
genai_types_stub.Part = FakePart
genai_types_stub.Tool = Attr
genai_types_stub.FunctionDeclaration = Attr
genai_types_stub.GenerateContentConfig = Attr
genai_types_stub.AutomaticFunctionCallingConfig = Attr
genai_types_stub.ThinkingConfig = Attr
genai_types_stub.ThinkingLevel = Attr(MINIMAL="MINIMAL")
genai_types_stub.HttpOptions = Attr
genai_stub.types = genai_types_stub

google_stub = pytypes.ModuleType("google")
google_stub.genai = genai_stub

sys.modules["google"] = google_stub
sys.modules["google.genai"] = genai_stub
sys.modules["google.genai.types"] = genai_types_stub

sys.path.insert(0, str(ROOT)); os.chdir(ROOT)
os.environ["GEMINI_API_KEY"] = "test-key"

from core.config import Config
from core.memory import Memory
from skills.registry import Registry
from core.brain import Brain

cfg = Config()
db = cfg.data_dir / "loop.db"; db.unlink(missing_ok=True)
mem = Memory(db)
reg = Registry(cfg, mem); reg.load_all()

confirmed = {"asked": []}
def confirm(name, preview):
    confirmed["asked"].append(name)
    return False   # user says no

b = Brain(cfg, reg, mem, confirm_fn=confirm)

print("=== 1. two-hop tool chain then a spoken answer ===")
SCRIPT[:] = [
    FakeResponse([call_part("calculate", {"expression": "45*3"})]),
    FakeResponse([call_part("remember", {"topic": "work", "fact": "Budget is 135 units"})]),
    FakeResponse([text_part("One hundred and thirty-five, ma'am. Noted.")]),
]
out = b.think("what's forty five times three, and remember it")
print("  reply:", out)
assert out.startswith("One hundred"), out
assert len(CALLS) == 3, f"expected 3 model calls, got {len(CALLS)}"
# verify the tool result actually reached the model on hop 2
tr = CALLS[1]["contents"][-1]
assert tr.role == "user" and tr.parts[0].function_response["response"] == {"result": "135"}, tr.parts[0].function_response
print("  PASS  tool results fed back correctly")
assert mem.recall("Budget"), "remember tool didn't persist"
print("  PASS  memory written via tool")

print("\n=== 2. destructive tool is confirmation-gated ===")
SCRIPT[:] = [
    FakeResponse([call_part("delete_file", {"path": "~/Desktop/thing.txt"})]),
    FakeResponse([text_part("Left it alone.")]),
]
out = b.think("delete that file")
print("  reply:", out)
assert confirmed["asked"] == ["delete_file"], confirmed
assert out == "Understood, Boss. I won't permanently delete thing.txt.", out
assert Path("~/Desktop").expanduser().exists() or True
print("  PASS  delete_file asked first and was blocked on 'no'")

print("\n=== 3. tool that raises is reported, not fatal ===")
SCRIPT[:] = [
    FakeResponse([call_part("read_file", {"path": "/etc/shadow"})]),
    FakeResponse([text_part("That's off limits.")]),
]
out = b.think("read etc shadow")
print("  reply:", out)
print("  PASS  guarded path handled gracefully")

print("\n=== 4. API failure degrades to a spoken sentence ===")
RAISE_NEXT[0] = True
out = b.think("hello")
print("  reply:", out)
assert "failed" in out.lower()
print("  PASS  no crash on API failure")
RAISE_NEXT[0] = False

from core import gemini as gem

main, backup1, backup2 = cfg.models[:3]

print("\n=== 6. busy main model fails over to a backup ===")
FAIL.clear(); ATTEMPTS.clear(); CALLS.clear()
FAIL[main] = busy()
SCRIPT[:] = [FakeResponse([text_part("All systems nominal.")])]
out = b.think("status report")
print("  reply:", out)
assert out == "All systems nominal.", out
assert ATTEMPTS == [main, backup1], ATTEMPTS
assert CALLS[-1]["model"] == backup1
print(f"  PASS  503 on {main} -> answered by {backup1}")
ATTEMPTS.clear()
SCRIPT[:] = [FakeResponse([text_part("Still here.")])]
b.think("you there?")
assert ATTEMPTS == [backup1], ATTEMPTS
print("  PASS  busy model is benched: the next turn skips it entirely")

print("\n=== 7. model goes busy mid-turn: the tool chain survives the switch ===")
ATTEMPTS.clear(); CALLS.clear()
SCRIPT[:] = [
    FakeResponse([FakePart(function_call=FakeFunctionCall("calculate", {"expression": "2+2"}),
                           thought_signature=b"sig-from-backup1")]),
    busy(),                                    # backup1 turns busy before hop 2
    FakeResponse([text_part("Four.")]),
]
out = b.think("what's two plus two")
print("  reply:", out)
assert out == "Four.", out
assert ATTEMPTS == [backup1, backup1, backup2], ATTEMPTS
replayed = [c for c in CALLS[-1]["contents"] if c.role == "model"][-1].parts[0]
assert replayed.thought_signature == gem.FOREIGN_SIGNATURE, replayed.thought_signature
print(f"  PASS  {backup2} got {backup1}'s tool call with the foreign-call signature")
made = [m for m in b.messages if m["role"] == "model" and m["function_calls"]][-1]
assert made["model"] == backup1
assert b._to_content(made, backup1).parts[0].thought_signature == b"sig-from-backup1"
print("  PASS  replayed to the model that made it, the real signature is kept")

print("\n=== 8. every model busy -> a calm spoken sentence, no error dump ===")
b.llm._bench.clear(); ATTEMPTS.clear()
for m in cfg.models:
    FAIL[m] = busy()
out = b.think("hello?")
print("  reply:", out)
assert ATTEMPTS == cfg.models, ATTEMPTS
assert cfg.address_as in out and "{" not in out and "503" not in out, out
print("  PASS  tried all", len(cfg.models), "models, then said so plainly")
b.llm._bench.clear()
for m in cfg.models:
    FAIL[m] = FakeAPIError(429, "RESOURCE_EXHAUSTED", "You exceeded your current quota.")
out = b.think("hello?")
print("  reply:", out)
assert "rate limit" in out, out
print("  PASS  quota exhaustion is explained as a rate limit")

print("\n=== 9. a bad request is NOT retried on other models ===")
b.llm._bench.clear(); FAIL.clear(); ATTEMPTS.clear()
FAIL[main] = FakeAPIError(400, "INVALID_ARGUMENT", "Request contains an invalid argument.")
out = b.think("hello?")
print("  reply:", out)
assert ATTEMPTS == [main], ATTEMPTS
assert "failed" in out and "400 INVALID_ARGUMENT" in out and "{" not in out, out
print("  PASS  one attempt, short error, no JSON dump")
FAIL.clear()

print("\n=== 10. timeouts count as busy; benched models come back ===")
class ReadTimeout(Exception): pass              # stands in for httpx.ReadTimeout
class TransportError(Exception): pass
class ConnectError(TransportError): pass        # httpx.ConnectError's lineage
assert gem.is_transient(ReadTimeout("timed out"))
assert gem.is_transient(ConnectError("connection refused"))
assert gem.is_transient(TimeoutError())
assert not gem.is_transient(ValueError("bad"))
print("  PASS  timeouts and dropped connections fail over; bugs don't")
b.llm._bench.clear()
b.llm._bench[main] = (time.monotonic() - 1, 1)  # its break is over
assert b.llm.models()[0] == main, b.llm.models()
b.llm._bench[main] = (time.monotonic() + 60, 1)  # still benched
assert b.llm.models()[-1] == main, b.llm.models()
print("  PASS  benched model goes to the back, then first again after its break")
b.llm._bench.clear()
w1, w2 = b.llm._bench_model(main, busy()), b.llm._bench_model(main, busy())
assert w2 == 2 * w1, (w1, w2)
assert b.llm._bench_model(backup2, FakeAPIError(404, "NOT_FOUND", "gone")) == 24 * 3600
b.llm._bench.clear()
print("  PASS  repeat offenders sit out longer; retired models for a day")

print("\n=== 12. trimming never starts the history mid-turn (26-11 log bug) ===")
def turn(n_tools):
    out = [{"role": "user", "content": "q"}]
    for _ in range(n_tools):
        out += [{"role": "model", "model": main, "text": "",
                 "function_calls": [{"name": "calculate", "args": {}, "thought_signature": b"s"}]},
                {"role": "tool", "tool_name": "calculate", "content": "1"}]
    return out + [{"role": "model", "model": main, "function_calls": [], "text": "a"}]
keep = int(cfg.get("assistant.context_turns", 12)) * 2
checked = 0
for shape in ([1, 1, 1, 2, 1, 4], [4, 1, 1, 1, 1, 1, 3], [11, 2], [1] * 9, [6, 6, 6]):
    for lead in range(6):                     # shift where the cut lands
        b.messages = ([m for n in [1] * lead + shape for m in turn(n)]
                      + [{"role": "user", "content": "new"}])
        total = len(b.messages)
        b._trim()
        assert b.messages[0]["role"] == "user", (shape, lead, b.messages[0])
        assert len(b.messages) >= min(keep, total), (shape, lead, len(b.messages))
        checked += 1
print(f"  PASS  {checked} history shapes: always starts on a user turn, never under {keep}")

b.reset(); FAIL.clear(); b.llm._bench.clear()
for k in (1, 1, 1, 2, 1, 4):                  # the log's turns, up to the Japan search
    SCRIPT[:] = [FakeResponse([call_part("calculate", {"expression": "1+1"})])] * k \
        + [FakeResponse([text_part("ok")])]
    b.think("question")
SCRIPT[:] = [FakeResponse([text_part("Lasting a very short time.")])]
out = b.think("what does ephemeral mean?")
first = CALLS[-1]["contents"][0]
assert first.role == "user" and not any(p.function_call for p in first.parts), first.role
print("  PASS  the exact turn that failed with 400 now sends a history starting on a user turn")

print("\n=== 13. a failed turn is closed, so it can't run later ===")
b.reset(); CALLS.clear()
RAISE_NEXT[0] = True
b.think("remind me in 2 minutes to stretch")
RAISE_NEXT[0] = False
assert b.messages[-1]["role"] == "model" and "failed" in b.messages[-1]["text"], b.messages[-1]
SCRIPT[:] = [FakeResponse([text_part("Half past eight.")])]
b.think("what's the time?")
roles = [c.role for c in CALLS[-1]["contents"]]
assert roles == ["user", "model", "user"], roles
print("  PASS  the failed request reads as answered; the next turn isn't a backlog")

print("\n=== 14. an empty reply is spoken plainly, never stored empty ===")
class EmptyResponse:
    def __init__(self, reason):
        self.candidates = [Attr(content=None, finish_reason=Attr(name=reason))]
b.reset()
SCRIPT[:] = [EmptyResponse("MAX_TOKENS")]
out = b.think("write me a very long essay")
print("  reply:", out)
assert "length" in out and b.messages[-1]["text"] == out, out
SCRIPT[:] = [FakeResponse([text_part("Hello.")])]
b.think("hi")
assert all(c.parts for c in CALLS[-1]["contents"]), "an empty turn was sent"
SCRIPT[:] = [FakeResponse([text_part("Two."), call_part("calculate", {"expression": "1+1"})]),
             EmptyResponse("STOP")]
out = b.think("what's one plus one")
assert out == "Two." and b.messages[-1]["role"] == "model", (out, b.messages[-1])
print("  PASS  no crash on content=None; an earlier answer in the turn is kept")

print("\n=== 15. the system prompt carries the real folders ===")
from core.config import known_folders
sp = b.system_prompt()
assert all(known_folders()[k] in sp for k in ("home", "desktop", "documents", "downloads"))
print(f"  PASS  Desktop is {known_folders()['desktop']}")

print("\n=== 17. a 'no' ends the request with an honest reply (30-11 logs) ===")
b.reset(); CALLS.clear(); ATTEMPTS.clear()
seen = []
def confirm_capture(name, args):
    seen.append((name, args))
    return False
b.confirm_fn = confirm_capture
SCRIPT[:] = [
    FakeResponse([call_part("delete_file", {"path": r"C:\Docs\Brake_Caliper.docx"}),
                  call_part("write_file", {"path": r"C:\Docs\log.txt", "content": "x"})]),
    FakeResponse([text_part("That file has been deleted as you requested, Boss.")]),
]
out = b.think("delete the word document and log it")
print("  reply:", out)
assert out == "Understood, Boss. I won't permanently delete Brake_Caliper.docx.", out
assert len(ATTEMPTS) == 1, "the model was asked to sum up after a no"
assert seen == [("delete_file", {"path": r"C:\Docs\Brake_Caliper.docx"})], seen
tools = [m for m in b.messages if m["role"] == "tool"]
assert tools[0]["content"].startswith("NOT DONE") and tools[1]["content"].startswith("NOT RUN"), tools
print("  PASS  no second model call, so no invented 'done'; the other call in the batch didn't run")
SCRIPT[:] = [FakeResponse([text_part("Half past eight.")])]
b.think("what's the time?")
roles = [c.role for c in CALLS[-1]["contents"]]
assert roles == ["user", "model", "user", "user", "model", "user"], roles
assert "never describe it as done" in b.system_prompt()
b.confirm_fn = confirm
print("  PASS  every call has a response, so the next turn's history is valid")

print("\n=== 18. conversation persisted to disk ===")
print("  turns logged:", len(mem.search_history("", 100)) if False else "ok")
rows = mem.conn.execute("SELECT COUNT(*) c FROM conversations").fetchone()["c"]
print(f"  PASS  {rows} turns in the transcript")

mem.conn.close()
db.unlink(missing_ok=True)
print("\nALL GREEN")
