"""A second model service, in the OpenAI chat format (Groq by default; any
service that speaks it works, a local Ollama included).

Replies are taken whole, not streamed: these services write a short spoken
reply in a fraction of a second, and a whole reply can be checked before a
word is said, so handing over to Google never says anything twice. Every
problem is one exception, Busy, and the caller moves on.

The allowance comes from the service's own reply headers, so nothing is
guessed or stored: what's left today, what's left this minute, and how long
to rest after a 429."""

from __future__ import annotations

import json
import re
import threading
import time
from typing import NamedTuple

RESULT_CHARS = 4000         # of a tool's result: the free limits are per minute


class Busy(RuntimeError):
    """This service can't answer this one."""


class Answer(NamedTuple):
    text: str
    calls: list             # [(name, args)]
    prompt_tokens: int | None


def _seconds(value) -> float:
    """"1h2m3.5s", "250ms" or "30" as seconds; 0 when it isn't one."""
    text = str(value or "").strip()
    try:
        return float(text)
    except ValueError:
        unit = {"h": 3600, "m": 60, "s": 1, "ms": 0.001}
        return sum(float(n) * unit[u] for n, u in re.findall(r"([\d.]+)(ms|h|m|s)", text))


def _to_openai(system: str, messages: list[dict]) -> list[dict]:
    """Brain.messages in the OpenAI shape. Each tool result needs the id of
    its call; Gemini has none, so they're numbered in order."""
    out, waiting, n = [{"role": "system", "content": system}], [], 0
    for m in messages:
        if m["role"] == "user":
            out.append({"role": "user", "content": m["content"]})
        elif m["role"] == "tool":
            out.append({"role": "tool", "tool_call_id": waiting.pop(0) if waiting else "call_0",
                        "content": str(m["content"])[:RESULT_CHARS]})
        else:
            calls = []
            for c in m.get("function_calls") or []:
                n += 1
                calls.append({"id": f"call_{n}", "type": "function", "function": {
                    "name": c["name"], "arguments": json.dumps(dict(c["args"] or {}), default=str)}})
            waiting = [c["id"] for c in calls]
            turn = {"role": "assistant", "content": m.get("text") or ("" if calls else "(no reply)")}
            if calls:
                turn["tool_calls"] = calls
            out.append(turn)
    return out


def service(cfg):
    """The second service set in config.yaml (assistant.second), or None:
    switched off, or no key in .env for one that needs it."""
    if cfg.service == "openrouter":     # its small model, for the simple questions only
        from core import openrouter
        key = cfg.secret(cfg.model_key)
        return OpenAIChat(openrouter.URL, key, ping="/key") if key and cfg.get("assistant.openrouter.quick") else None
    base = cfg.get("assistant.second.base_url")
    env = cfg.get("assistant.second.key_env", "")
    key = cfg.secret(env) if env else ""
    if not base or (env and not key):
        return None
    return OpenAIChat(base, key or "")


WARM_SECONDS = 30.0         # still open after 30 s of quiet (28 Dec); not measured past that


class OpenAIChat:
    def __init__(self, base_url: str, key: str = "", http=None, clock=time.monotonic, ping: str = "/models"):
        self.ping = ping
        self.url = base_url.rstrip("/") + "/chat/completions"
        self.key = key
        if http is None:
            import requests

            http = requests.Session()       # one connection, kept open
        self.http, self.clock = http, clock
        self._lock = threading.Lock()
        self._last_used = -1e9
        self._rest: dict[str, float] = {}                   # model -> resting until
        self._day: dict[str, tuple[int, float]] = {}        # model -> (requests left, until)
        self._minute: dict[str, tuple[int, float]] = {}     # model -> (tokens left, until)

    # ------------------------------------------------------------------
    def left(self, model: str) -> int | None:
        """Requests left today, or None when it hasn't said."""
        n, until = self._day.get(model, (None, 0.0))
        return n if self.clock() < until else None

    def warm_up(self) -> None:
        """Open the connection in the background, if it's been quiet: the
        first request on a new one took 2.1 s here, the next 0.25 s. Listing
        the models costs none of the day's requests."""
        with self._lock:
            if self.clock() - self._last_used < WARM_SECONDS:
                return
            self._last_used = self.clock()

        def run() -> None:
            try:
                self.http.get(self.url.replace("/chat/completions", self.ping), timeout=5,
                              headers={"Authorization": f"Bearer {self.key}"} if self.key else {})
            except Exception:
                pass                    # the real request will say what's wrong
        threading.Thread(target=run, daemon=True, name="second-warm-up").start()

    def ready(self, model: str, tokens: int = 0, keep: int = 0) -> bool:
        """Whether to ask it: not resting, more than `keep` requests left
        today, and room this minute for `tokens`."""
        now = self.clock()
        left = self.left(model)
        room, until = self._minute.get(model, (0, 0.0))
        return (now >= self._rest.get(model, 0.0)
                and (left is None or left > keep)
                and (now >= until or room >= tokens))

    def _note(self, model: str, headers) -> None:
        now = self.clock()
        with self._lock:
            for store, what in ((self._day, "requests"), (self._minute, "tokens")):
                try:
                    store[model] = (int(headers[f"x-ratelimit-remaining-{what}"]),
                                    now + _seconds(headers.get(f"x-ratelimit-reset-{what}")))
                except (KeyError, TypeError, ValueError):
                    pass

    # ------------------------------------------------------------------
    def generate(self, model: str, system: str, messages: list[dict], tools: list[dict],
                 max_tokens: int = 800, timeout: float = 10.0,
                 options: dict | None = None) -> Answer:
        body = {"model": model, "messages": _to_openai(system, messages),
                "max_tokens": max_tokens, **(options or {})}
        if tools:
            body["tools"] = [{"type": "function", "function": {
                "name": t["name"], "description": t["description"],
                "parameters": t["parameters"]}} for t in tools]
        headers = {"Authorization": f"Bearer {self.key}"} if self.key else {}
        try:
            resp = self.http.post(self.url, json=body, headers=headers, timeout=timeout)
        except Exception as e:
            raise Busy(f"no connection ({type(e).__name__})") from e
        self._last_used = self.clock()
        self._note(model, resp.headers)
        if resp.status_code != 200:
            if resp.status_code == 429:
                wait = _seconds(resp.headers.get("retry-after")) or 60.0
            else:                       # a refused key won't mend itself in a minute
                wait = 3600.0 if resp.status_code in (401, 403, 404) else 60.0
            self._rest[model] = self.clock() + wait
            raise Busy(f"answered {resp.status_code}")
        try:
            data = resp.json()
            said = data["choices"][0]["message"]
            text = (said.get("content") or "").strip()
            calls = [(c["function"]["name"], json.loads(c["function"].get("arguments") or "{}"))
                     for c in said.get("tool_calls") or []]
            calls = [(n, {k: v for k, v in a.items() if v is not None} if isinstance(a, dict) else a)
                     for n, a in calls]     # null: a setting it left out
        except Exception as e:
            raise Busy(f"sent something unreadable ({type(e).__name__})") from e
        offered = {t["name"] for t in tools}
        if any(n not in offered or not isinstance(a, dict) for n, a in calls):
            raise Busy("asked for a tool it wasn't offered")
        if not text and not calls:
            raise Busy("sent an empty reply")
        return Answer(text, calls, (data.get("usage") or {}).get("prompt_tokens"))
