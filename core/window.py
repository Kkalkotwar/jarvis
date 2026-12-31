"""Where JARVIS's one window goes (29 Dec 2026): the screens Windows knows, how
big they really are, the corner card and the whole screen, all in physical
pixels. pywebview's own sizes and places come out wrong at 150% scaling, so the
window is placed here once its page has loaded.

Off Windows every call does nothing and the window stays where pywebview puts it."""
from __future__ import annotations

import json
import re
import sys
from pathlib import Path
from typing import NamedTuple

WINDOWS = sys.platform == "win32"
FAR_INCHES = 40                     # from here up it's a TV, watched from the sofa


class Screen(NamedTuple):
    name: str
    area: tuple                     # left, top, right, bottom: all of it
    work: tuple                     # ... without the taskbar
    scale: float                    # 1.5 at 150%
    inches: float                   # diagonal; 0 when the screen doesn't say
    primary: bool


def far(screen: Screen) -> bool:
    """Read from across the room? A TV by its size; an external screen that
    gives none is taken for a projector ("bigger" and "smaller" correct it)."""
    return screen.inches > FAR_INCHES or (not screen.inches and not screen.primary)


def card_place(screen: Screen, width: int, height: int, corner: str) -> tuple:
    """(x, y, w, h) of the card in that corner of the screen."""
    left, top, right, bottom = screen.work
    gap = round(12 * screen.scale)
    w = min(round(width * screen.scale), right - left - 2 * gap)
    h = min(round(height * screen.scale), bottom - top - 2 * gap)
    return (right - w - gap if "right" in corner else left + gap,
            top + gap if "top" in corner else bottom - h - gap, w, h)


def pick_screen(every: list, words: str, now: Screen | None = None) -> Screen | None:
    """The screen meant by "the TV", "the projector", "the other screen", "the laptop"."""
    words = words.lower()
    if any(w in words for w in ("laptop", "main", "first", "back", "here")):
        return next((s for s in every if s.primary), None)
    others = [s for s in every if s is not now and s != now]
    size = lambda s: (s.inches, s.area[2] - s.area[0])
    if any(w in words for w in ("tv", "television", "projector", "big", "wall")):
        return max((s for s in every if far(s)), key=size, default=None)
    return max(others, key=size, default=None)


def edid_inches(edid: bytes) -> float:
    """A screen's diagonal from the details it reports itself (cm at 21 and 22)."""
    if len(edid) < 23:
        return 0.0
    return (edid[21] ** 2 + edid[22] ** 2) ** 0.5 / 2.54 if edid[21] and edid[22] else 0.0


# ----------------------------------------------------------------------
# what you can say about it, understood here: no model, no wait
# ----------------------------------------------------------------------
_WHERE = r"(?:the )?(?P<where>tv|television|projector|big screen|other screen|second screen|other monitor|laptop(?: screen)?|main screen)"
_IT = r"(?:it|this|you|yourself|everything|(?:the|this|your) (?:window|screen|display))"
_FULL = r"full ?screen(?: mode| view)?"
_SOUNDS = r"(?:(?:the|your|those|these) )?(?:sounds|chimes|beeps)"
THEMES = {"cyan": "cyan|blue|normal|usual|default|first|original", "red": "red(?: and gold)?|gold|iron ?man(?:'?s)?", "calm": "calm|quiet|gr[ae]y"}
# What Whisper made of them (30 Dec).
_HEARD = ((re.compile(r"\bcome? ?colou?rs?\b"), "calm colours"), (re.compile(r"\bred (?:n|and|in) ?(?:board|bold|cold|old)\b"), "red and gold"),
          # 31 Dec: "change to red team", "shift it to blue bar" built a page each instead.
          (re.compile(r"\b(red|blue|cyan|calm|gold|normal|usual|default) (?:teams?|them|thing|dream|bar|back|bag|pack)$"), r"\1 theme"),
          (re.compile(r"\b(the|your) team(?= (?:back )?to )"), r"\1 theme"), (re.compile(r"^shift\b"), "change"))
_NAMED, _LOOK = "|".join(THEMES.values()), r"(?:the|your) (?:theme|colou?rs?|look)"
_ASKED = [(kind, re.compile(rf"(?:{words})")) for kind, words in (
    ("open", r"open (?:yourself )?up|go big|show me what you(?:'re| are) (?:doing|working on)(?: right now| now)?"
             rf"|(?:(?:i want|go|open|switch|change|put|make|show|turn|get)(?: {_IT})? )?(?:(?:in|into|to|on|as) )?(?:the |a )?{_FULL}"
             rf"|make {_IT} full(?: size)?|maximi[sz]e(?: {_IT})?|fill the (?:whole |entire )?screen|(?:use|take) the (?:whole|full|entire) screen"),
    ("card", rf"(?:exit|leave|close|end|stop)(?: the)? {_FULL}|make {_IT} (?:very |really )?small|(?:minimi[sz]e|shrink)(?: yourself| the window| it)?|(?:go |get )?back (?:to|in|into) (?:the|your) corner|(?:go|get) (?:to|in|into) (?:the|your) corner"
             r"|close (?:the|your) (?:monitor|window)"),
    ("move", rf"(?:(?:put|show|move) (?:it|this|yourself|the window)|go) (?:back )?(?:on|onto|to) {_WHERE}|(?P<back>back to) {_WHERE.replace('where', 'home')}"),
    ("bigger", rf"(?:make (?:{_IT}|the text|the words) )?(?:(?:a (?:bit|little)|even|much) )?(?:bigger|larger)|make {_IT} (?:very |really )?(?:big|large)"
               rf"|(?:enlarge|expand)(?: {_IT})?|increase (?:the |your )?(?:(?:screen|window)(?: size)?|size(?: of (?:the|your) (?:screen|window))?)"),
    ("smaller", rf"(?:make (?:{_IT}|the text|the words) )?(?:(?:a (?:bit|little)|even|much) )?smaller"),
    ("hide", r"hide (?:my|the|our) words"), ("show", r"show (?:my|the|our) words(?: again)?"),
    ("off", rf"(?:no(?: more)?|stop|mute|silence|(?:turn|switch) off)(?: making| with)? {_SOUNDS}|(?:turn |switch )?{_SOUNDS} off"),
    ("on", rf"(?:turn|switch) (?:back )?on {_SOUNDS}|(?:turn |switch )?{_SOUNDS} (?:back )?on"),
    ("theme", rf"(?:(?:(?:go|change|switch|turn|set)(?: it| {_LOOK})?(?: back)?(?: to| into)|use|put on|i want|make it) )?(?:the |a |your )?(?P<theme>{_NAMED}) (?:theme|colou?rs?|look)"
              rf"|(?:change|switch|set|turn) {_LOOK}(?: back)? to (?:the )?(?P<theme2>{_NAMED})"
              r"|(?:go |make it )?(?P<theme3>red and gold)|(?:(?:go|change|switch|turn)(?: it)? )?back to (?:the )?(?P<theme4>blue|cyan|red and gold|red|(?:normal|usual|default|calm)(?= (?:theme|colou?rs?|look)))(?: (?:theme|colou?rs?|look))?"))]


def plain(text: str, name: str = "jarvis", again: bool = False) -> str:
    """The sentence without marks, politeness and JARVIS's name; `again`: with a last "again"."""
    said = " ".join(re.sub(r"[^\w' ]", " ", text.lower().replace("’", "'")).split())
    said = re.sub(rf"^(?:(?:hey|ok|okay|and|now|so|{re.escape(name.lower())}|please|can you|could you|would you|no(?! (?:more|sounds|chimes|beeps)\b)|yes|yeah|all ?right|i said|i mean|i meant|i told you) )+", "", said)
    last = "please|now" + ("" if again or said.endswith("words again") else "|again")
    return re.sub(rf"(?: (?:{last}|{re.escape(name.lower())}))+$", "", said)


def asked(text: str, name: str = "jarvis") -> tuple | None:
    """("move", "tv") for "Put it on the TV.": only when the whole sentence is
    about JARVIS's own window; everything else goes to the model."""
    said = plain(text, name)
    for heard, meant in _HEARD:
        said = heard.sub(meant, said)
    for kind, pattern in _ASKED:
        if found := pattern.fullmatch(said):
            where = found.groupdict()
            if kind in ("on", "off"):
                return "sounds", kind
            if kind == "theme":
                named = next(where[k] for k in ("theme", "theme2", "theme3", "theme4") if where[k])
                return kind, next(t for t, names in THEMES.items() if re.fullmatch(names, named))
            return kind, (f"back to the {where['home']}" if where.get("back") else where.get("where") or "")
    return None


_ITS_LOOK = re.compile(r"\b(?:your(?:self)?|you)\b[^.?!]{0,24}\b(?:colou?rs?|theme)\b|\b(?:colou?rs?|theme) (?:for|of) yourself\b|\byour look\b(?! at)", re.I)
_CHANGE = re.compile(r"\b(?:change|switch|give yourself|make|use|set|put on|try|wear|go for)\b", re.I)
_OTHER_THINGS = re.compile(r"\b(?:charts?|graphs?|pages?|documents?|slides?|dashboards?|tables?|plots?|website|app)\b", re.I)


def wants_new_look(text: str) -> bool:
    """JARVIS's own colours, put in some way asked() doesn't know: the model
    picks which, but it has to use the tool (Brain._must)."""
    return bool(_ITS_LOOK.search(text) and _CHANGE.search(text) and not _OTHER_THINGS.search(text)
                and not re.match(r"\W*(?:what|which|why|how|who)\b", text, re.I))


# ----------------------------------------------------------------------
# the page (ui/jarvis), in one self-contained file
# ----------------------------------------------------------------------
UI = Path(__file__).resolve().parent.parent / "ui"
LATER = ["vendor/three.min.js", *(f"vendor/postprocessing/{n}.js" for n in (
    "CopyShader", "LuminosityHighPassShader", "EffectComposer", "RenderPass", "ShaderPass", "UnrealBloomPass")),
    "jarvis/brain.js", "jarvis/hologram.js"]    # the living brain: kept as text until the window is first opened up


def page(cfg=None) -> str:
    from core.mindmap import GROUPS
    from skills.visuals import COLLECTOR

    get = cfg.get if cfg is not None else (lambda _key, default=None: default)
    name = str(get("assistant.name", "Jarvis") or "Jarvis").upper()
    effects = str(get("monitor.effects", "auto"))
    read = lambda file: (UI / file).read_text(encoding="utf-8").replace("</script", "<\\/script")
    scripts = "".join(f'<script type="text/later">\n{read(f)}\n</script>\n' for f in LATER)
    scripts += f"<script>window.JARVIS_PARTS = {json.dumps(GROUPS)};</script>\n"
    scripts += "".join(f"<script>\n{read(f)}\n</script>\n" for f in ("jarvis/shell.js", "jarvis/cards.js", "jarvis/home.js", "jarvis/panels.js"))
    html = (UI / "jarvis" / "page.html").read_text(encoding="utf-8")
    html = html.replace("<html ", f'<html data-effects="{effects if effects in ("full", "light") else "auto"}" ', 1)
    html = html.replace("<head>", "<head>" + COLLECTOR % "window", 1).replace("<b>JARVIS</b>", f"<b>{name}</b>", 1)
    return html.replace("<!--SCRIPTS-->", scripts, 1)


# ----------------------------------------------------------------------
# Windows
# ----------------------------------------------------------------------
def _user32():
    import ctypes

    return ctypes.windll.user32


def _inches(device: str) -> float:
    """The attached screen's size, from its EDID in the registry."""
    import ctypes
    import winreg
    from ctypes import wintypes

    class DISPLAY_DEVICE(ctypes.Structure):
        _fields_ = [("cb", wintypes.DWORD), ("DeviceName", wintypes.WCHAR * 32),
                    ("DeviceString", wintypes.WCHAR * 128), ("StateFlags", wintypes.DWORD),
                    ("DeviceID", wintypes.WCHAR * 128), ("DeviceKey", wintypes.WCHAR * 128)]

    found = DISPLAY_DEVICE()
    found.cb = ctypes.sizeof(found)
    if not _user32().EnumDisplayDevicesW(device, 0, ctypes.byref(found), 1):
        return 0.0
    parts = found.DeviceID.split("#")       # \\?\DISPLAY#MODEL#INSTANCE#{...}
    if len(parts) < 3:
        return 0.0
    try:
        path = rf"SYSTEM\CurrentControlSet\Enum\DISPLAY\{parts[1]}\{parts[2]}\Device Parameters"
        with winreg.OpenKey(winreg.HKEY_LOCAL_MACHINE, path) as key:
            return edid_inches(winreg.QueryValueEx(key, "EDID")[0])
    except OSError:
        return 0.0


def screens() -> list:
    """The screens there are now, the first one (with the taskbar) first."""
    if not WINDOWS:
        return []
    import ctypes
    from ctypes import wintypes

    class INFO(ctypes.Structure):
        _fields_ = [("cbSize", wintypes.DWORD), ("rcMonitor", wintypes.RECT), ("rcWork", wintypes.RECT),
                    ("dwFlags", wintypes.DWORD), ("szDevice", wintypes.WCHAR * 32)]

    out, box = [], lambda r: (r.left, r.top, r.right, r.bottom)

    def one(monitor, _dc, _rect, _data):
        info = INFO()
        info.cbSize = ctypes.sizeof(info)
        if _user32().GetMonitorInfoW(wintypes.HMONITOR(monitor), ctypes.byref(info)):
            x, y = wintypes.UINT(96), wintypes.UINT(96)
            try:
                ctypes.windll.shcore.GetDpiForMonitor(wintypes.HMONITOR(monitor), 0, ctypes.byref(x), ctypes.byref(y))
            except Exception:
                pass
            out.append(Screen(info.szDevice, box(info.rcMonitor), box(info.rcWork), x.value / 96,
                              _inches(info.szDevice), bool(info.dwFlags & 1)))
        return True
    kind = ctypes.WINFUNCTYPE(wintypes.BOOL, wintypes.HMONITOR, wintypes.HDC, ctypes.POINTER(wintypes.RECT), wintypes.LPARAM)
    before = None
    try:                        # real pixels, in a process Windows scales for too (--setup)
        aware = _user32().SetThreadDpiAwarenessContext
        aware.restype, aware.argtypes = ctypes.c_void_p, [ctypes.c_void_p]
        before = aware(-4)
    except Exception:
        pass
    _user32().EnumDisplayMonitors(None, None, kind(one), 0)
    if before:
        aware(before)
    return sorted(out, key=lambda s: not s.primary)


def hwnd(window) -> int | None:
    try:
        return int(window.native.Handle.ToInt64())
    except Exception:
        pass
    try:
        return _user32().FindWindowW(None, window.title) or None
    except Exception:
        return None


def place(handle: int, box: tuple, on_top: bool) -> None:
    """Exact place and size in physical pixels; never takes the keyboard. Not
    on top: still in front of what's there now, but others can cover it."""
    from ctypes import wintypes

    x, y, w, h = box
    user32, me = _user32(), wintypes.HWND(handle)
    user32.SetWindowPos(me, wintypes.HWND(-1), x, y, w, h, 0x0010 | 0x0040)     # NOACTIVATE, SHOWWINDOW
    if not on_top:
        user32.SetWindowPos(me, wintypes.HWND(-2), x, y, w, h, 0x0010)


def rect(handle: int) -> tuple:
    import ctypes
    from ctypes import wintypes

    r = wintypes.RECT()
    _user32().GetWindowRect(wintypes.HWND(handle), ctypes.byref(r))
    return r.left, r.top, r.right - r.left, r.bottom - r.top


def activates(handle: int, on: bool) -> None:
    """May a click give it the keyboard? Open, yes: the box to change a build
    is typed in. The card never."""
    from ctypes import wintypes

    user32, me = _user32(), wintypes.HWND(handle)
    style = user32.GetWindowLongW(me, -20)
    user32.SetWindowLongW(me, -20, style & ~0x08000000 if on else style | 0x08000000)      # WS_EX_NOACTIVATE


def layout() -> tuple:
    """Changes when a screen comes, goes or changes size (a few µs)."""
    return tuple(_user32().GetSystemMetrics(i) for i in (0, 1, 76, 77, 78, 79, 80)) if WINDOWS else ()


def corners(handle: int, rounded: bool) -> None:
    try:
        import ctypes
        from ctypes import wintypes

        kind = ctypes.c_int(2 if rounded else 1)
        ctypes.windll.dwmapi.DwmSetWindowAttribute(wintypes.HWND(handle), 33, ctypes.byref(kind), 4)
    except Exception:
        pass


def opacity(handle: int, share: float) -> None:
    """The whole window's opacity (a layered window), 0..1."""
    from ctypes import wintypes

    user32, me = _user32(), wintypes.HWND(handle)
    style = user32.GetWindowLongW(me, -20)
    if not style & 0x80000:
        user32.SetWindowLongW(me, -20, style | 0x80000)
    user32.SetLayeredWindowAttributes(me, 0, max(0, min(255, round(share * 255))), 0x2)


def covered(handle: int, box: tuple) -> bool:
    """Is another program's window in front of the middle of ours?"""
    from ctypes import wintypes

    user32 = _user32()
    user32.WindowFromPoint.argtypes = [wintypes.POINT]
    user32.WindowFromPoint.restype = user32.GetAncestor.restype = wintypes.HWND
    x, y, w, h = box
    hidden = 0
    for fx, fy in ((.5, .5), (.3, .4), (.7, .4), (.3, .65), (.7, .65)):
        at = user32.WindowFromPoint(wintypes.POINT(int(x + w * fx), int(y + h * fy)))
        root = user32.GetAncestor(wintypes.HWND(at), 2) if at else None
        hidden += root not in (None, handle)
    return hidden >= 3


def foreground() -> int | None:
    return _user32().GetForegroundWindow() if WINDOWS else None


def give_back_focus(previous) -> None:
    """pywebview takes the keyboard when a window opens, even with
    focus=False: whatever had it gets it back."""
    if previous and WINDOWS:
        try:
            if _user32().GetForegroundWindow() != previous:
                _user32().SetForegroundWindow(previous)
        except Exception:
            pass
