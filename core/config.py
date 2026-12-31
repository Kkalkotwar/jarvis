"""Loads config.yaml + .env and hands the settings to everything else."""

from __future__ import annotations

import functools
import os
import sys
from pathlib import Path

import yaml
from dotenv import load_dotenv

ROOT = Path(__file__).resolve().parent.parent
DATA_DIR = ROOT / "data"
DATA_DIR.mkdir(exist_ok=True)


class Config:
    def __init__(self, path: Path | None = None):
        load_dotenv(ROOT / ".env")
        path = path or ROOT / "config.yaml"
        with open(path, "r", encoding="utf-8") as f:
            self._raw = yaml.safe_load(f) or {}

    # ---- dotted lookup: cfg.get("voice.tts_voice") ----
    def get(self, dotted: str, default=None):
        node = self._raw
        for part in dotted.split("."):
            if not isinstance(node, dict) or part not in node:
                return default
            node = node[part]
        return node

    def secret(self, key: str, default: str = "") -> str:
        return os.getenv(key, default) or default

    # ---- convenience properties used all over the codebase ----
    @property
    def user_name(self) -> str:
        return self.get("user.name", "sir")

    @property
    def address_as(self) -> str:
        """What to call whoever is speaking: the owner's own form, or while
        somebody else speaks (`speaking`, set by jarvis.py), theirs. '' when
        it isn't known: no title beats a wrong one."""
        return self.owner_address if self.speaking is None else self.speaking.title

    speaking = None             # a core.address.Speaking, or None for the owner

    @property
    def owner_address(self) -> str:
        return self.get("user.address_as", "sir")

    @property
    def address_also(self) -> str:
        """The address JARVIS uses now and then instead ("Boss"), or ''."""
        return self.owner_also if self.speaking is None else ""

    @property
    def owner_also(self) -> str:
        return str(self.get("user.address_sometimes", "") or "")

    def address(self, devanagari: bool = False, chance=None) -> str:
        """How a line written in code addresses the user: address_as most of
        the time, user.address_sometimes about one time in
        user.address_sometimes_share (the model varies its own lines). With
        devanagari, the forms written for Hindi and Marathi replies."""
        import random

        main, also = self.address_as, self.address_also
        if devanagari:
            main = self.address_devanagari(main)
            also = self.address_devanagari(also) if also else ""
        share = float(self.get("user.address_sometimes_share", 0.2) or 0)
        roll = random.random() if chance is None else chance
        return also if also and roll < share else main

    def address_devanagari(self, form: str) -> str:
        """`form` ("Sir", "Boss") as it's written in a Hindi or Marathi reply."""
        from core.address import DEVANAGARI

        known = {self.owner_address.lower(): self.get("user.address_as_devanagari", ""),
                 self.owner_also.lower(): self.get("user.address_sometimes_devanagari", ""),
                 **DEVANAGARI}
        return str(known.get(str(form).lower()) or form)

    @property
    def assistant_name(self) -> str:
        return self.get("assistant.name", "Jarvis")

    @property
    def model(self) -> str:
        return self.get("assistant.model", "gemini-3.1-flash-lite")

    @property
    def service(self) -> str:
        """Who runs the models: "openrouter" or "google" (assistant.service).
        JARVIS_SERVICE in the environment wins: the tests use it."""
        name = os.getenv("JARVIS_SERVICE") or self.get("assistant.service") or "google"
        return str(name).strip().lower()

    @property
    def model_key(self) -> str:
        """The name of the key that service needs in .env."""
        return "OPENROUTER_API_KEY" if self.service == "openrouter" else "GEMINI_API_KEY"

    def _chain(self, job: str) -> list[str]:
        return list(self.get(f"assistant.openrouter.{job}") or []) if self.service == "openrouter" else []

    @property
    def models(self) -> list[str]:
        """The main model, then its stand-ins for when it's turned away."""
        if self.service == "openrouter":
            return self._chain("everyday")
        chain = [self.model, *(self.get("assistant.fallback_models", []) or [])]
        return list(dict.fromkeys(m for m in chain if m))

    @property
    def strong_models(self) -> list[str]:
        """For hard problems."""
        if self.service == "openrouter":
            return self._chain("strong") or self.models
        return list(self.get("assistant.reasoning_models") or []) or self.models

    @property
    def writing_models(self) -> list[str]:
        """For documents and pages: long work in the background."""
        return self._chain("writing") or self.strong_models

    @property
    def screen_models(self) -> list[str]:
        """The ones that can see (look_at_screen)."""
        return self._chain("screen") or self.models

    @property
    def data_dir(self) -> Path:
        return DATA_DIR

    def skill_enabled(self, name: str) -> bool:
        return bool(self.get(f"skills.{name}", False))

    def allowed_paths(self) -> list[Path]:
        return [Path(p).expanduser().resolve()
                for p in self.get("safety.allowed_paths", [])]

    def forbidden_paths(self) -> list[Path]:
        return [Path(p).expanduser().resolve()
                for p in self.get("safety.forbidden_paths", [])]

    def needs_confirmation(self, tool_name: str) -> bool:
        # Giving somebody the owner's access is asked about whatever config.yaml says.
        return tool_name == "trust_person" or tool_name in (self.get("safety.confirm_before", []) or [])


@functools.lru_cache(maxsize=1)
def known_folders() -> dict[str, str]:
    """The user's real home, Desktop, Documents and Downloads folders.

    Not simply ~/Desktop: OneDrive's folder backup moves them (here Desktop
    is ...\\OneDrive - Accenture\\Desktop), and a model left to guess writes
    to a folder that doesn't exist or that the user never sees. Windows is
    asked directly; anything that fails keeps the plain ~/<name> default."""
    home = Path.home()
    out = {"home": str(home), "desktop": str(home / "Desktop"),
           "documents": str(home / "Documents"),
           "downloads": str(home / "Downloads")}
    if os.name != "nt":
        return out
    try:
        import ctypes
        import uuid
        from ctypes import wintypes

        class GUID(ctypes.Structure):
            _fields_ = [("Data1", wintypes.DWORD), ("Data2", wintypes.WORD),
                        ("Data3", wintypes.WORD), ("Data4", ctypes.c_ubyte * 8)]

        ids = {"desktop": "B4BFCC3A-DB2C-424C-B029-7FE99A87C641",
               "documents": "FDD39AD0-238F-46AF-ADB4-6C85480369C7",
               "downloads": "374DE290-123F-4565-9164-39C4925E467B"}
        for name, folder_id in ids.items():
            u = uuid.UUID(folder_id)
            guid = GUID(u.fields[0], u.fields[1], u.fields[2],
                        (ctypes.c_ubyte * 8)(*u.bytes[8:]))
            path = ctypes.c_wchar_p()
            if ctypes.windll.shell32.SHGetKnownFolderPath(
                    ctypes.byref(guid), 0, None, ctypes.byref(path)) == 0:
                out[name] = path.value
                ctypes.windll.ole32.CoTaskMemFree(path)
    except Exception:
        pass
    return out


def full_speed() -> bool:
    """Ask Windows not to slow this process down. On battery, or with another
    window in front, it runs a console program on slower settings: Whisper
    took 1.5 s a sentence instead of 1.2 (29 Dec, on battery)."""
    if sys.platform != "win32":
        return False
    try:
        import ctypes
        from ctypes import wintypes

        class _Throttling(ctypes.Structure):
            _fields_ = [("Version", wintypes.ULONG), ("ControlMask", wintypes.ULONG),
                        ("StateMask", wintypes.ULONG)]

        kernel = ctypes.WinDLL("kernel32")
        kernel.GetCurrentProcess.restype = wintypes.HANDLE
        kernel.SetProcessInformation.argtypes = [wintypes.HANDLE, ctypes.c_int, ctypes.c_void_p,
                                                 wintypes.DWORD]
        state = _Throttling(1, 1, 0)        # execution speed: ours to decide, never throttled
        return bool(kernel.SetProcessInformation(kernel.GetCurrentProcess(), 4,
                                                 ctypes.byref(state), ctypes.sizeof(state)))
    except Exception:
        return False


def path_is_allowed(cfg: Config, target: str | Path) -> tuple[bool, str]:
    """Guardrail so JARVIS can't wander into places it shouldn't."""
    try:
        p = Path(target).expanduser().resolve()
    except Exception as e:  # pragma: no cover
        return False, f"That path doesn't look valid: {e}"

    for bad in cfg.forbidden_paths():
        if p == bad or bad in p.parents:
            return False, f"'{p}' is on the forbidden list."

    allowed = cfg.allowed_paths()
    if not allowed:
        return True, ""
    for ok in allowed:
        if p == ok or ok in p.parents:
            return True, ""
    return False, (
        f"'{p}' is outside the folders I'm allowed into. "
        f"Permitted: {', '.join(str(a) for a in allowed)}"
    )
