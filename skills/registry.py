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
    "visuals": "skills.visuals",
    "imagery": "skills.imagery",
    "claude_code": "skills.claude_code",
    "smart_home": "skills.smart_home",
    "google": "skills.google_services",
}


class Registry:
    def __init__(self, cfg, memory):
        self.cfg = cfg
        self.memory = memory
        self._tools: dict[str, dict] = {}
        self.loaded: list[str] = []      # skill keys load_all() brought up

    # ------------------------------------------------------------------
    def add(self, name: str, description: str, schema: dict, handler) -> None:
        self._tools[name] = {
            "name": name,
            "description": description.strip(),
            "input_schema": schema,
            "handler": handler,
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
