"""Collects every skill into one list of tools Claude can call.

To add your own ability: write a module in skills/ with a register(ctx)
function, flip it on in config.yaml, and add it to SKILL_MODULES below.
"""

from __future__ import annotations

import importlib
import threading
from contextlib import contextmanager

SKILL_MODULES = {
    "system_control": "skills.system_control",
    "web": "skills.web",
    "knowledge": "skills.knowledge",
    "reminders": "skills.reminders",
    "code": "skills.code",
    "reasoning": "skills.reasoning",
    "documents": "skills.documents",
    "data_science": "skills.data_science",
    "visuals": "skills.visuals",
    "ui_builder": "skills.ui_builder",
    "maps": "skills.maps",
    "google_links": "skills.google_links",
    "imagery": "skills.imagery",
    "claude_code": "skills.claude_code",
    "monitor": "skills.monitor",
    "smart_home": "skills.smart_home",
    "google": "skills.google_services",
    "briefing": "skills.briefing",
    "people": "skills.people",
    "guest_browser": "skills.guest_browser",
}


class SpokenAnswer(str):
    """A tool result the user has already heard in full, streamed through
    Registry.speak() as it was written (solve_carefully). When it's the only
    call in its batch, the brain ends the turn with it instead of asking the
    model to repeat it: one model round trip saved (~1-2 s here), and no
    risk of the answer being said twice. `spoken` is False when there was
    no stream to speak into (text mode), so the brain says it instead."""

    spoken: bool = False

    def __new__(cls, text: str, spoken: bool = False):
        obj = super().__new__(cls, text)
        obj.spoken = spoken
        return obj


class Registry:
    def __init__(self, cfg, memory):
        self.cfg = cfg
        self.memory = memory
        self._tools: dict[str, dict] = {}
        self.loaded: list[str] = []      # skill keys load_all() brought up
        # Set by the brain for each turn. speak(text) goes straight into the
        # reply being spoken and returns False when nothing is streaming;
        # cancelled() turns True when the user cuts in.
        self.speak = lambda _text: False
        self.cancelled = lambda: False
        # The user's own words this turn, for rules a tool enforces itself
        # (build_ui's advanced level only when they asked for more).
        self.user_text = ""
        # Whether a text is somewhere in this conversation (set by the brain).
        self.seen = lambda _text: False
        # Called by a tool about to take long, so the user is told (jarvis.py).
        self.heads_up = None
        # Whether this turn is clearly the owner's (jarvis.py, with voice ID):
        # morning_briefing tells anyone else only the weather.
        self.is_owner = lambda: True
        self.voice_checked = lambda: False      # whether voices are told apart at all (jarvis.py)
        # The session's cache (core/cache.py, Phase 9), set by the brain when
        # it has one: solve_carefully keeps and reuses checked answers there.
        self.cache = None
        # The window's panels (Phase 14, core/panels.py), set by jarvis.py:
        # on_show(kind, data, key, tool) -> True when it's on the screen now.
        self.on_show = None
        self._step = threading.local()      # the step this thread is running
        self._shown: dict[str, list] = {}   # what each lookup showed, for when the cache answers it

    @contextmanager
    def watching(self, tool: str, lookup: str = "", quiet: bool = False):
        """While a step runs: what it shows goes on the window and is kept with
        `lookup`. `quiet`: only kept (a lookup refreshed in the background)."""
        before, shown = getattr(self._step, "now", None), []
        self._step.now = (tool, shown, quiet)
        try:
            yield
        finally:                            # until now, what the lookup before showed still counted
            self._step.now = before
            if lookup:
                self._shown.pop(lookup, None)
                if shown:
                    self._shown[lookup] = shown
                while len(self._shown) > 60:
                    self._shown.pop(next(iter(self._shown)), None)

    def show(self, kind: str, data: dict, key: str = "") -> bool:
        """A panel for this answer, beside the words the tool returns. True when
        it's on the screen now. Outside a step, or with no window, nothing."""
        now = getattr(self._step, "now", None)
        if now is None:
            return False
        tool, shown, quiet = now
        shown.append((kind, data, key, tool))
        return False if quiet else self._put_up(kind, data, key, tool)

    def kept(self, lookup: str) -> list[tuple]:
        """What that lookup showed, (kind, data, key, tool) each."""
        return list(self._shown.get(lookup) or [])

    def show_again(self, lookup: str) -> bool:
        """The panels that lookup had, when the cache answered it. False: none known."""
        kept = self.kept(lookup)
        for one in kept:
            self._put_up(*one)
        return bool(kept)

    def _put_up(self, kind: str, data: dict, key: str, tool: str) -> bool:
        try:
            return bool(self.on_show and self.on_show(kind, data, key, tool))
        except Exception as e:              # the window must never cost an answer
            print(f"   [window] {e}")
            return False

    # ------------------------------------------------------------------
    def add(self, name: str, description: str, schema: dict, handler, precheck=None) -> None:
        """`precheck(**args)`, for a tool the user is asked about first
        (safety.confirm_before), runs before the question: a string is the
        result at once (nothing found, so nothing to ask); a dict is added to
        the arguments the question and the handler get (the exact item, and
        `about`, which the question reads out)."""
        self._tools[name] = {
            "name": name,
            "description": description.strip(),
            "input_schema": schema,
            "handler": handler,
            "precheck": precheck,
        }

    def get(self, name: str) -> dict | None:
        return self._tools.get(name)

    def schemas(self) -> list[dict]:
        """Generic {name, description, parameters} shape — core/brain.py
        wraps these into Gemini FunctionDeclarations."""
        return [
            {"name": t["name"], "description": t["description"],
             "parameters": t["input_schema"]}
            for t in self._tools.values()
        ]

    def names(self) -> list[str]:
        return sorted(self._tools)

    # ------------------------------------------------------------------
    def load_all(self) -> list[str]:
        loaded = []
        for key, module_path in SKILL_MODULES.items():
            if not self.cfg.skill_enabled(key):
                continue
            try:
                mod = importlib.import_module(module_path)
                mod.register(self)
                loaded.append(key)
            except Exception as e:
                print(f"[skills] '{key}' didn't load: {e}")
        self.loaded = loaded
        return loaded


def obj(props: dict, required: list[str] | None = None) -> dict:
    """Tiny helper so schemas stay readable."""
    return {
        "type": "object",
        "properties": props,
        "required": required or [],
    }


def s(desc: str, enum: list[str] | None = None) -> dict:
    d = {"type": "string", "description": desc}
    if enum:
        d["enum"] = enum
    return d


def num(desc: str) -> dict:
    return {"type": "number", "description": desc}


def integer(desc: str) -> dict:
    return {"type": "integer", "description": desc}


def boolean(desc: str) -> dict:
    return {"type": "boolean", "description": desc}


def array(desc: str, items: dict | None = None) -> dict:
    return {"type": "array", "description": desc, "items": items or {"type": "string"}}
