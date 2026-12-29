"""Collects every skill into one list of tools Claude can call.

To add your own ability: write a module in skills/ with a register(ctx)
function, flip it on in config.yaml, and add it to SKILL_MODULES below.
"""

from __future__ import annotations

import importlib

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
        # The session's cache (core/cache.py, Phase 9), set by the brain when
        # it has one: solve_carefully keeps and reuses checked answers there.
        self.cache = None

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
