"""OpenRouter, behind the same calls Google's own client has (31 Dec 2026).

core/gemini.py asks `client.models.generate_content[_stream]`; Client here answers
in Google's shapes, so failing over, asking a second model when the first is
silent, documents, the screen, learning and page building all work unchanged.
One setting, assistant.service, says which client it is.

A model is written "model@host" ("openai/gpt-oss-120b@groq"): the same model on
another company's computers is another entry in the chain, with its own rest.

THE RULE (the user, 31 Dec): private data goes only to hosts that keep nothing.
Memories ride along with ordinary questions, so it holds for every request, here
in code, and no setting loosens it: zero data retention, no training, exactly the
host named, nowhere else if it's busy. Google's hosts are refused even so: they
may keep flagged requests for up to 90 days."""

from __future__ import annotations

import base64
import json
import re
import threading
import time

URL = "https://openrouter.ai/api/v1"
THINKING_ROOM = 1024        # thinking counts towards max_tokens: room for it on top
REFUSED_HOSTS = ("google",)
_NO_CREDIT = re.compile(r"limit exceeded|insufficient credit|spend\w* limit", re.I)
# GPT-OSS leaking its notes, or dots and invisible marks, into the answer.
_GARBLED = re.compile(r"(?:(?:\u2026|\.{3})[\s\u200b\u2014]*){2}|\u200b|\bWe (?:need|should|must)(?: to)? (?:respond|answer|reply|say|produce|output)\b", re.I)
GUARD = 60                  # characters looked at before any is let out (~30 ms)
_TOOL_TROUBLE = re.compile(r"tool[ _]?(?:call|use)|function[ _]?call|failed_generation", re.I)


class ServiceError(RuntimeError):
    """Shaped like google-genai's APIError. `rest`: seconds this host sits out
    (0: a passing fault, None: the usual); `why`: "credit" or "limit" at 402."""
    service = "openrouter"

    def __init__(self, code: int, status: str, message: str = "", rest: float | None = None, why: str = ""):
        self.code, self.status, self.message, self.rest, self.why = code, status, message, rest, why
        super().__init__(f"{code} {status}: {message}")


def split(name: str) -> tuple[str, str]:
    """"model@host" in two; refused without a host, or with one that may keep data."""
    model, _at, host = str(name or "").partition("@")
    if not model or not host or host.lower().startswith(REFUSED_HOSTS):
        raise ServiceError(403, "REFUSED", f"{name}: name a host that keeps nothing (model@host)")
    return model, host


def provider(*hosts: str) -> dict:
    """THE RULE, as OpenRouter takes it."""
    for host in hosts:
        split(f"x@{host}")
    return {"only": list(hosts), "order": list(hosts), "allow_fallbacks": False,
            "zdr": True, "data_collection": "deny"}


def _thinking(model: str, level) -> dict:
    level = str(getattr(level, "name", level) or "MINIMAL").upper()
    if "gpt-oss" not in model and level == "MINIMAL":
        return {"enabled": False}
    return {"effort": {"MEDIUM": "medium", "HIGH": "high"}.get(level, "low")}


def quick(cfg) -> tuple[str, dict]:
    """The small model for simple questions (Brain._ask_second), and the
    settings sent with it: OpenRouter itself goes to its second host."""
    chain = [split(m) for m in cfg.get("assistant.openrouter.quick") or []]
    model = chain[0][0]
    return model, {"provider": provider(*(h for m, h in chain if m == model)),
                   "reasoning": _thinking(model, None)}


# ----------------------------------------------------------------------
# Google's shapes -> what is sent
# ----------------------------------------------------------------------
def _loosen(schema):
    """Optional settings may come empty: GPT-OSS writes null for one it leaves
    out, and Groq then refused the whole answer (3 in 100, 31 Dec)."""
    if isinstance(schema, list):
        return [_loosen(x) for x in schema]
    if not isinstance(schema, dict):
        return schema
    out = {k: _loosen(v) for k, v in schema.items()}
    if isinstance(out.get("properties"), dict):
        needed = out.get("required") or []
        for name, p in out["properties"].items():
            if name not in needed and isinstance(p, dict) and isinstance(p.get("type"), str):
                p["type"] = [p["type"], "null"]
                if "enum" in p:
                    p["enum"] = [*p["enum"], None]
    return out


def _tools(config) -> list[dict]:
    return [{"type": "function", "function": {
                "name": d.name, "description": d.description or "",
                "parameters": _loosen(d.parameters_json_schema or {"type": "object", "properties": {}})}}
            for t in getattr(config, "tools", None) or []
            for d in getattr(t, "function_declarations", None) or []]


def _text_of(content) -> str:
    if content is None or isinstance(content, str):
        return content or ""
    parts = getattr(content, "parts", None) or (content if isinstance(content, list) else [content])
    return "".join(p if isinstance(p, str) else p.text or "" for p in parts)


def _messages(contents, system: str) -> list[dict]:
    out = [{"role": "system", "content": system}] if system else []
    turns, loose = [], []
    for c in [contents] if not isinstance(contents, (list, tuple)) else contents:
        if hasattr(c, "parts"):
            turns.append((c.role or "user", list(c.parts or [])))
        else:                               # bare text or a picture: one message together
            if not loose:
                turns.append(("user", loose))
            loose.append(c)
    waiting: list[tuple[str, str]] = []     # (tool, id) of calls with no result yet
    n = 0
    for role, parts in turns:
        text, media = "", []
        calls = []
        for p in parts:
            if isinstance(p, str):
                text += p
            elif p.function_call:
                n += 1
                calls.append({"id": f"call_{n}", "type": "function", "function": {
                    "name": p.function_call.name,
                    "arguments": json.dumps(dict(p.function_call.args or {}), default=str)}})
            elif p.function_response:
                name, result = p.function_response.name, p.function_response.response or {}
                result = result.get("result", result)
                at = next((i for i, (tool, _id) in enumerate(waiting) if tool == name), 0)
                out.append({"role": "tool", "tool_call_id": waiting.pop(at)[1] if waiting else "call_0",
                            "content": result if isinstance(result, str) else json.dumps(result, default=str)})
            elif p.inline_data:
                data = base64.standard_b64encode(p.inline_data.data).decode()
                media.append({"type": "image_url", "image_url": {
                    "url": f"data:{p.inline_data.mime_type or 'image/png'};base64,{data}"}})
            elif p.text and not p.thought:
                text += p.text
        if role == "model":
            turn = {"role": "assistant", "content": text}
            if calls:
                turn["tool_calls"] = calls
                waiting = [(c["function"]["name"], c["id"]) for c in calls]
            out.append(turn)
        elif media:
            out.append({"role": "user", "content": [{"type": "text", "text": text}, *media]})
        elif text:
            out.append({"role": "user", "content": text})
    return out


def _settled(messages: list[dict]) -> list[dict]:
    """For GPT-OSS: finished turns with what was looked up put in the question,
    and every past reply shown as thought about first. Sent plainly, it copied
    the replies that had no thinking and thought out loud: "Reminder ... ... We
    need to". 31 Dec, the same seven requests: garbled 38 times in 63 as they
    were, 0 in 98 like this."""
    now = max((i for i, m in enumerate(messages) if m["role"] == "user"), default=0)
    out, calls = [], {}
    for i, m in enumerate(messages):
        if m["role"] == "assistant":
            if i < now and m.get("tool_calls"):
                calls = {c["id"]: c["function"] for c in m["tool_calls"]}
                continue
            m["reasoning"] = ("I should call the tool." if m.get("tool_calls") else
                              "I have what I need. Answer in one or two spoken sentences.")
        elif m["role"] == "tool" and i < now and out and out[-1]["role"] == "user":
            f = calls.get(m["tool_call_id"]) or {"name": "a tool", "arguments": ""}
            note = f"\n[You ran {f['name']} {f['arguments']}: {m['content']}]"
            if isinstance(out[-1]["content"], str):
                out[-1]["content"] += note
            else:
                out[-1]["content"][0]["text"] += note
            continue
        out.append(m)
    return out


def request(name: str, contents, config=None) -> dict:
    """The whole request, under THE RULE."""
    model, host = split(name)
    level = getattr(getattr(config, "thinking_config", None), "thinking_level", None)
    body = {"model": model, "stream": True, "usage": {"include": True}, "provider": provider(host),
            "reasoning": _thinking(model, level),
            "messages": _messages(contents, _text_of(getattr(config, "system_instruction", None)))}
    tools = _tools(config)
    if tools and "gpt-oss" in model:        # a conversation, not a page put right
        body["messages"] = _settled(body["messages"])
    room = getattr(config, "max_output_tokens", None)
    if room:
        body["max_tokens"] = int(room) + THINKING_ROOM
    if getattr(config, "temperature", None) is not None:
        body["temperature"] = config.temperature
    if tools:
        body["tools"] = tools
        choice = getattr(getattr(config, "tool_config", None), "function_calling_config", None)
        mode = str(getattr(getattr(choice, "mode", None), "name", getattr(choice, "mode", None)) or "")
        if mode == "NONE":
            body["tool_choice"] = "none"
        elif mode == "ANY":
            names = getattr(choice, "allowed_function_names", None) or []
            body["tool_choice"] = ({"type": "function", "function": {"name": names[0]}}
                                   if len(names) == 1 else "required")
    return body


# ----------------------------------------------------------------------
# What comes back -> Google's shapes
# ----------------------------------------------------------------------
def _failure(code: int, error: dict, retry_after: str = "") -> ServiceError:
    """What went wrong, as core/gemini.py sorts it: another host, or not."""
    meta = error.get("metadata") if isinstance(error.get("metadata"), dict) else {}
    message = " ".join(f"{error.get('message') or ''} {meta.get('raw') or ''}".split())[:300]
    if code == 402 or (code == 403 and _NO_CREDIT.search(message)):
        return ServiceError(402, "NO_CREDIT", message, why="limit" if "limit" in message.lower() else "credit")
    if code == 400 and _TOOL_TROUBLE.search(message):
        return ServiceError(502, "BAD_TOOL_CALL", message, rest=0)
    if code == 403:                     # this host's own filter
        return ServiceError(502, "HOST_REFUSED", message, rest=0)
    if code == 404:                     # no strict host up for it now, not "retired"
        return ServiceError(503, "NO_HOST", message)
    if code == 429:
        try:
            rest = min(float(retry_after), 300.0)
        except ValueError:
            rest = 30.0
        return ServiceError(429, "BUSY", message, rest=rest)
    return ServiceError(code, {401: "KEY_REFUSED", 400: "BAD_REQUEST"}.get(code, "FAILED"), message)


def _reply(parts: list, finish: str = "", usage: dict | None = None):
    from google.genai import types
    count = None
    if usage:
        count = types.GenerateContentResponseUsageMetadata(
            prompt_token_count=usage.get("prompt_tokens"), candidates_token_count=usage.get("completion_tokens"),
            cached_content_token_count=(usage.get("prompt_tokens_details") or {}).get("cached_tokens") or 0)
    return types.GenerateContentResponse(usage_metadata=count, candidates=[types.Candidate(
        content=types.Content(role="model", parts=parts),
        finish_reason=getattr(types.FinishReason, finish) if finish else None)])


_FINISH = {"length": "MAX_TOKENS", "content_filter": "SAFETY"}


class Client:
    def __init__(self, key: str, timeout: float = 20.0, http=None):
        self._headers = {"Authorization": f"Bearer {key}"}
        self.timeout = timeout
        if http is None:
            import httpx
            # Kept open between requests: httpx closes an idle connection after 5 s.
            http = httpx.Client(limits=httpx.Limits(keepalive_expiry=120))
        self.http = http
        self.models = self              # client.models.generate_content, as Google's
        self._lock = threading.Lock()
        self.spent = 0.0                # dollars, this session
        self._credit: tuple[float | None, str, float] = (None, "", 0.0)  # left, which, spent then

    # -- credit --------------------------------------------------------
    def _look_up(self, path: str) -> dict:
        resp = self.http.get(URL + path, headers=self._headers, timeout=10)
        if resp.status_code != 200:
            raise _failure(resp.status_code, {"message": f"{path} answered {resp.status_code}"})
        return resp.json().get("data") or {}

    def get(self, model: str = "") -> None:
        """Wakes the connection (Gemini.warm_up); costs nothing."""
        self._look_up("/key")

    def check_credit(self) -> tuple[float | None, str]:
        """Dollars left, and what runs out first: the "credit" or the key's "limit"."""
        spent, found = self.spent, []
        key = self._look_up("/key")
        if key.get("limit_remaining") is not None:
            found.append((float(key["limit_remaining"]), "limit"))
        try:
            money = self._look_up("/credits")
            if money.get("total_credits") is not None:
                found.append((float(money["total_credits"]) - float(money.get("total_usage") or 0), "credit"))
        except ServiceError:
            pass                        # some keys may not see it: the limit then
        left, which = min(found) if found else (None, "")
        self._credit = (left, which, spent)
        return left, which

    def left(self) -> tuple[float | None, str]:
        left, which, spent = self._credit
        return (None if left is None else left - (self.spent - spent)), which

    # -- requests ------------------------------------------------------
    def generate_content(self, model: str, contents, config=None):
        """A whole reply. Streamed underneath too: a host that hangs is noticed."""
        parts, last = [], None
        for chunk in self.generate_content_stream(model, contents, config):
            last = chunk
            parts += chunk.candidates[0].content.parts or []
        from google.genai import types
        text = "".join(p.text for p in parts if p.text)
        last.candidates[0].content.parts = (([types.Part(text=text)] if text else [])
                                            + [p for p in parts if p.function_call])
        return last

    def generate_content_stream(self, model: str, contents, config=None):
        """Yields each piece of text, then the tool calls whole with the counts.
        Nothing is yielded before there's something real, so a host that fails
        first can still be replaced (Gemini.stream)."""
        import httpx
        from google.genai import types

        body = request(model, contents, config)
        asked = getattr(getattr(config, "http_options", None), "timeout", None)
        timeout = asked / 1000 if asked else self.timeout
        calls: dict[int, dict] = {}
        finish, usage, said, ended = "", {}, False, False
        held = "" if "gpt-oss" in model else None       # the first words, until they look right
        with self.http.stream("POST", URL + "/chat/completions", json=body, headers=self._headers,
                              timeout=httpx.Timeout(timeout, connect=min(timeout, 10.0))) as resp:
            if resp.status_code != 200:
                try:
                    error = json.loads(resp.read()).get("error") or {}
                except Exception:
                    error = {}
                raise _failure(resp.status_code, error if isinstance(error, dict) else {"message": str(error)},
                               resp.headers.get("retry-after", ""))
            heard = time.monotonic()
            for line in resp.iter_lines():
                if not line.startswith("data:"):
                    # ": OPENROUTER PROCESSING" keeps coming while nothing happens
                    if time.monotonic() - heard > timeout:
                        raise TimeoutError(f"{model}: nothing for {timeout:.0f} s")
                    continue
                heard = time.monotonic()
                data = line[5:].strip()
                if data == "[DONE]":
                    ended = True
                    break
                event = json.loads(data)
                if event.get("error"):
                    error = event["error"] if isinstance(event["error"], dict) else {"message": str(event["error"])}
                    code = error.get("code")
                    raise _failure(code if isinstance(code, int) else 502, error)
                usage = event.get("usage") or usage
                for choice in event.get("choices") or []:
                    d = choice.get("delta") or {}
                    if held and d.get("tool_calls"):
                        said = True
                        yield _reply([types.Part(text=held)])
                        held = None
                    for c in d.get("tool_calls") or []:
                        call = calls.setdefault(c.get("index", len(calls)), {"name": "", "arguments": ""})
                        f = c.get("function") or {}
                        call["name"] = call["name"] or f.get("name") or ""
                        call["arguments"] += f.get("arguments") or ""
                    finish = choice.get("finish_reason") or finish
                    text = d.get("content") or ""
                    if held is not None and text:
                        held += text
                        if _GARBLED.search(held):
                            raise ServiceError(502, "GARBLED", held[:80], rest=0)
                        if len(held) < GUARD:
                            continue
                        text, held = held, None
                    if text:
                        said = True
                        yield _reply([types.Part(text=text)])
        with self._lock:
            self.spent += float(usage.get("cost") or 0)
        if finish == "error" or not (finish or ended):
            raise ConnectionError(f"{model}: the reply broke off")
        if held:
            said = True
            yield _reply([types.Part(text=held)])
        parts = []
        for _i, c in sorted(calls.items()):
            try:
                args = json.loads(c["arguments"] or "{}")
                if not isinstance(args, dict):
                    raise ValueError("not settings")
            except ValueError as e:
                if not said:
                    raise ServiceError(502, "BAD_TOOL_CALL", f"garbled: {e}", rest=0) from None
                yield _reply([], "MALFORMED_FUNCTION_CALL", usage)
                return
            # GPT-OSS now and then leaves its own marks on the name.
            name = re.split(r"<\||\s", c["name"].removeprefix("functions."))[0]
            parts.append(types.Part(function_call=types.FunctionCall(
                name=name, args={k: v for k, v in args.items() if v is not None})))
        yield _reply(parts, _FINISH.get(finish, "STOP"), usage)


# ----------------------------------------------------------------------
def low_credit(left: float | None, which: str, cfg) -> tuple[str, str] | None:
    """(stage, what to say) when the credit or the limit is running out."""
    early, late = cfg.get("assistant.openrouter.warn_dollars") or (2.0, 0.5)
    if left is None or left > early:
        return None
    dollars = f"about {left:.1f} dollars" if left >= 0.1 else "almost nothing"
    if which == "limit":
        what, then = "monthly spending limit on OpenRouter", "Raise it there, or it starts again next month."
    else:
        what, then = "OpenRouter credit", "Please top it up, or I won't be able to think."
    if left <= late:
        return f"{which}-last", f"my {what} is nearly finished: {dollars} left. {then}"
    return f"{which}-low", f"my {what} is getting low: {dollars} left. {then}"
