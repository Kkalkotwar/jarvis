"""The HUD (Phase 5): a small card that stays on top of the screen and shows
what JARVIS is doing. A ring, the state (standing by, listening, thinking,
speaking), a waveform while you talk, the words it heard, the sentence it's
saying, and a spinner with a plain label while a tool runs ("Searching the
web").

It only shows what's happening; nothing is decided here. jarvis.py tells it
what's going on with calls that only update a small dict under a lock
(microseconds, never waiting on the window), and one thread of its own sends
the latest view to the page:
- whenever the view changed;
- about 15 times a second while you're talking (the waveform, from the
  microphone stream that's already open: Mic.level);
- every 0.125 s otherwise, to notice JARVIS starting or stopping speaking
  (Speaker.is_speaking).

pywebview's run_js waits until the page has run the script, which is why that
happens only on the HUD's thread. With nothing changing (standing by) nothing
is sent and the page has no animation running.

The window is pywebview's (jarvis.py keeps pywebview's loop on the main
thread for the whole session; see main()), created like show_visual's
windows: frameless and on top. Two things don't work out of the box on this
laptop (150% scaling), so the HUD handles them itself once the page has
loaded (_fit):
- Size and place came out wrong: off the right edge of the screen, or 445 x
  112 instead of 460 x 150.
- pywebview's "transparent" drew a white box around the card. Instead the
  window is the card: Windows 11 rounds its corners, and the whole window is
  translucent (a layered window, hud.opacity, fainter standing by).

pywebview takes the keyboard when a window opens, even with focus=False, so
whatever had it gets it back (push mode: ENTER in the console). If the
window can't be opened, or is closed, every call still works and does
nothing.

Config (config.yaml): hud.enabled, hud.position (bottom-right, bottom-left,
top-right, top-left), hud.width, hud.opacity, hud.idle_opacity. Voice mode
only."""

from __future__ import annotations

import json
import math
import sys
import threading
import time

# Plain labels for the tool spinner. Anything not listed shows its name.
TOOL_LABELS = {
    "web_search": "Searching the web",
    "get_news": "Reading the news",
    "get_weather": "Checking the weather",
    "read_webpage": "Reading the page",
    "search_papers": "Searching papers",
    "define_word": "Looking it up",
    "look_at_screen": "Looking at your screen",
    "take_screenshot": "Taking a screenshot",
    "solve_carefully": "Working it out",
    "calculate": "Calculating",
    "create_document": "Writing the document",
    "add_to_document": "Editing the document",
    "read_document": "Reading the document",
    "fill_figure_slots": "Making the figures",
    "remove_figure": "Editing the document",
    "inspect_data": "Reading the data",
    "chart_data": "Charting the data",
    "quick_model": "Training a model",
    "run_python": "Running Python",
    "run_shell": "Running a command",
    "delegate_to_claude": "Handing it to Claude",
    "refine_claude_job": "Handing it to Claude",
    "check_claude_jobs": "Checking Claude's jobs",
    "show_claude_job": "Opening Claude's build",
    "cancel_claude_job": "Stopping a Claude job",
    "claude_edit_project": "Claude is editing",
    "remember": "Remembering",
    "recall": "Remembering",
    "forget": "Forgetting",
    "search_past_conversations": "Searching our conversations",
    "set_reminder": "Setting a reminder",
    "list_reminders": "Checking reminders",
    "cancel_reminder": "Cancelling a reminder",
    "find_files": "Finding files",
    "list_files": "Listing files",
    "read_file": "Reading a file",
    "write_file": "Writing a file",
    "move_file": "Moving a file",
    "delete_file": "Deleting a file",
    "show_visual": "Building the display",
    "read_visual": "Opening the display",
    "list_visuals": "Listing displays",
    "system_status": "Checking the system",
    "set_volume": "Setting the volume",
    "media_control": "Controlling media",
    "open_app": "Opening the app",
    "close_app": "Closing the app",
    "open_url": "Opening the page",
    "lock_screen": "Locking the screen",
    "type_text": "Typing",
    "current_time": "Checking the time",
    "generate_image": "Making an image",
    "set_reply_language": "Switching language",
}

HEIGHT = 150                # logical pixels, like hud.width
LISTEN_PUSH = 1 / 15        # waveform updates while listening
POLL = 0.125                # otherwise: notice speaking starting or stopping


def tool_label(name: str) -> str:
    return TOOL_LABELS.get(name) or str(name).replace("_", " ").capitalize()


def loudness(rms: float) -> float:
    """Mic RMS as 0..1 for the waveform: -60 dBFS (a quiet room) is 0, -15 is 1."""
    if not rms or rms <= 0:
        return 0.0
    db = 20 * math.log10(rms)
    return round(min(1.0, max(0.0, (db + 60) / 45)), 3)


def _clip(text: str, limit: int) -> str:
    text = " ".join(str(text or "").split())
    return text if len(text) <= limit else text[: limit - 1].rstrip() + "…"


class Hud:
    """What jarvis.py calls: idle(hint), listening(note), heard(text),
    thinking() at the start of a turn, tool(name) / tool_done(), subtitle(text)
    for each sentence as it starts playing. None of them wait."""

    def __init__(self, cfg=None, level=None, speaking=None, enabled: bool | None = None,
                 window_factory=None):
        get = cfg.get if cfg is not None else (lambda _key, default=None: default)
        self.enabled = bool(get("hud.enabled", True)) if enabled is None else bool(enabled)
        self.width = int(get("hud.width", 460))
        self.position = str(get("hud.position", "bottom-right") or "bottom-right").lower()
        # The whole window's opacity: translucent normally, fainter standing by.
        self.opacity = float(get("hud.opacity", 0.92))
        self.idle_opacity = float(get("hud.idle_opacity", 0.6))
        self.level = level          # () -> RMS of the latest mic audio
        self.speaking = speaking    # () -> True while JARVIS's voice is playing
        self._factory = window_factory
        self._lock = threading.Lock()
        self._view = {"state": "starting", "note": "", "tool": "", "you": "", "who": "", "reply": "",
                      "alert": ""}
        self._version = 0
        self._wake = threading.Event()
        self._closed = threading.Event()
        self._thread: threading.Thread | None = None
        self.window = None
        self.opened = threading.Event()     # the page is up and receiving
        self.timing: dict = {"open": None, "pushes": []}   # seconds; the last 200 pushes
        self.error: str | None = None

    # ------------------------------------------------------------------
    # What the voice loop calls. A dict update under a lock: never waits.
    # ------------------------------------------------------------------
    def _set(self, **fields) -> None:
        with self._lock:
            changed = False
            for key, value in fields.items():
                if self._view.get(key) != value:
                    self._view[key] = value
                    changed = True
            if changed:
                self._version += 1
        if changed:
            self._wake.set()

    def alert(self, text: str, seconds: float = 60) -> None:
        """An amber strip across the top of the card, for a while, whatever
        else it's showing (search credits running out)."""
        self._set(alert=_clip(text, 70))

        def clear() -> None:
            if self.view()["alert"] == _clip(text, 70):
                self._set(alert="")

        timer = threading.Timer(seconds, clear)
        timer.daemon = True
        timer.start()

    def idle(self, hint: str = "") -> None:
        """Standing by (waiting for the wake word): the card dims."""
        self._set(state="idle", note=hint, tool="")

    def listening(self, note: str = "") -> None:
        """Recording the user: the waveform runs. note: "you cut in", "yes or no?"."""
        self._set(state="listening", note=note)

    def heard(self, text: str) -> None:
        self._set(you=_clip(text, 240), note="", who="")

    def voice(self, who: str) -> None:
        """Whose voice that was (Phase 8): "you", "guest" or "unsure", shown
        as a small mark in place of "You:"; "" for none (no voiceprint)."""
        self._set(who=who if who in ("you", "guest", "unsure") else "")

    def thinking(self) -> None:
        """A turn has started: the last reply is cleared."""
        self._set(state="thinking", note="", tool="", reply="")

    def resume(self) -> None:
        """Back to the turn in progress (after a false alarm or a question),
        keeping the reply on screen."""
        self._set(state="thinking", note="")

    def tool(self, name: str) -> None:
        self._set(tool=tool_label(name))

    def tool_done(self) -> None:
        self._set(tool="")

    def subtitle(self, text: str) -> None:
        """The sentence JARVIS has started saying (or is printing, with no voice)."""
        self._set(reply=_clip(text, 320))

    def view(self) -> dict:
        """What the page shows now (tests, --setup)."""
        with self._lock:
            view = dict(self._view)
        view["state"] = self._shown(view["state"])
        return view

    # ------------------------------------------------------------------
    def _shown(self, state: str) -> str:
        """Speaking is read from the speaker, not told: it covers the
        acknowledgements, announcements between turns and a question, and
        ends exactly when the voice does. Listening wins (a barge-in keeps
        the paused voice marked as speaking)."""
        if state != "listening" and self.speaking is not None:
            try:
                if self.speaking():
                    return "speaking"
            except Exception:
                pass
        return state

    def _loudness(self) -> float:
        if self.level is None:
            return 0.0
        try:
            return loudness(self.level())
        except Exception:
            return 0.0

    def start(self) -> None:
        """Open the window on a thread of its own (it takes a moment and
        must never hold up start-up)."""
        if not self.enabled or self._thread is not None:
            return
        self._thread = threading.Thread(target=self._run, daemon=True, name="hud")
        self._thread.start()

    def close(self) -> None:
        self._closed.set()
        self._wake.set()
        window, self.window = self.window, None
        if window is not None and self._factory is None:
            try:
                window.destroy()
            except Exception:
                pass

    def _run(self) -> None:
        try:
            window = self._open()
        except Exception as e:
            self.error = str(e) or type(e).__name__
            print(f"  [hud] couldn't open the HUD ({self.error}); carrying on without it.")
            return
        self.window = window
        self.opened.set()
        try:
            self._loop(window)
        except Exception as e:      # the window went away under us: stop quietly
            self.error = str(e) or type(e).__name__

    def _open(self):
        started = time.perf_counter()
        foreground = _foreground_window()
        if self._factory is not None:
            window = self._factory(width=self.width, height=HEIGHT, page=PAGE)
        else:
            import webview

            x, y = self._place(webview)
            window = webview.create_window(
                "JARVIS HUD", html=PAGE, width=self.width, height=HEIGHT, x=x, y=y,
                resizable=False, frameless=True, easy_drag=True, shadow=False,
                focus=False, on_top=True, background_color="#06101c")
            if window is None:
                raise RuntimeError("pywebview made no window")
        try:
            window.events.closed += self._on_closed
        except Exception:
            pass
        if not window.events.loaded.wait(20):
            raise RuntimeError("the page didn't load within 20 s")
        if self._factory is None:
            _fit(window, self.width, HEIGHT, self.position)
        _give_back_focus(foreground)
        self.timing["open"] = time.perf_counter() - started
        return window

    def _on_closed(self, *_args) -> None:
        self._closed.set()
        self._wake.set()

    def _place(self, webview) -> tuple[int | None, int | None]:
        """Roughly where hud.position is, in pywebview's logical pixels, for
        the window to open there. On Windows _fit() then sets the exact
        place and size: webview.screens reported this 150% screen as scale
        1.0 in one run and 1.5 in the next (it depends on whether pywebview
        had made the process DPI-aware yet), and the first put the HUD off
        the right edge of the screen."""
        area, scale = _work_area(), _system_scale()
        if area is not None:
            left, top, right, bottom = (v / scale for v in area)
        else:
            try:
                screen = webview.screens[0]
            except Exception:
                return None, None
            left, top = screen.x, screen.y
            right, bottom = screen.x + screen.width, screen.y + screen.height - 48
        gap = 12
        x = right - self.width - gap if "right" in self.position else left + gap
        y = top + gap if "top" in self.position else bottom - HEIGHT - gap
        return int(x), int(y)

    def _loop(self, window) -> None:
        sent_version, sent_state, faded = -1, None, None
        while not self._closed.is_set():
            listening = sent_state == "listening"
            self._wake.wait(LISTEN_PUSH if listening else POLL)
            self._wake.clear()
            if self._closed.is_set():
                break
            with self._lock:
                view, version = dict(self._view), self._version
            view["state"] = self._shown(view["state"])
            payload = view if (version != sent_version or view["state"] != sent_state) else None
            level = self._loudness() if view["state"] == "listening" else None
            if payload is None and level is None:
                continue
            idle = view["state"] in ("idle", "starting")
            if idle != faded and self._factory is None:
                _set_opacity(window, self.idle_opacity if idle else self.opacity)
                faded = idle
            started = time.perf_counter()
            window.run_js("window.hud && hud.update(%s, %s)"
                          % (json.dumps(payload), json.dumps(level)))
            pushes = self.timing["pushes"]
            pushes.append(time.perf_counter() - started)
            if len(pushes) > 200:
                del pushes[:100]
            sent_version, sent_state = version, view["state"]


# ----------------------------------------------------------------------
# Keyboard focus. pywebview focuses its browser view when a window is shown,
# even with focus=False; in push mode the console must keep the keyboard
# (ENTER talks to JARVIS), so whatever had it before gets it back.
# ----------------------------------------------------------------------
# ----------------------------------------------------------------------
# Place and size, in physical pixels (Windows). pywebview scales the size and
# position it's given by the window's DPI, then removing the frame keeps only
# the inside: asked for 460 x 150 at 150%, the HUD came out 445 x 112. So once
# the page has loaded, the HUD sets its own size and place, and doesn't take
# the keyboard doing it.
# ----------------------------------------------------------------------
def _work_area():
    """The primary screen's work area (left, top, right, bottom: everything
    but the taskbar) in this process's pixels, or None off Windows."""
    if sys.platform != "win32":
        return None
    try:
        import ctypes
        from ctypes import wintypes

        rect = wintypes.RECT()
        if ctypes.windll.user32.SystemParametersInfoW(0x0030, 0, ctypes.byref(rect), 0):
            return rect.left, rect.top, rect.right, rect.bottom
    except Exception:
        pass
    return None


def _system_scale() -> float:
    try:
        import ctypes

        return (ctypes.windll.user32.GetDpiForSystem() or 96) / 96
    except Exception:
        return 1.0


def _hwnd(window) -> int | None:
    try:
        return int(window.native.Handle.ToInt64())
    except Exception:
        pass
    try:
        import ctypes

        return ctypes.windll.user32.FindWindowW(None, getattr(window, "title", "JARVIS HUD")) or None
    except Exception:
        return None


def _fit(window, width: int, height: int, position: str) -> None:
    """Exact size (width x height at the window's DPI) and place (a corner of
    the primary screen's work area, 12 px in), topmost, not activated."""
    if sys.platform != "win32":
        return
    try:
        import ctypes
        from ctypes import wintypes

        class MONITORINFO(ctypes.Structure):
            _fields_ = [("cbSize", wintypes.DWORD), ("rcMonitor", wintypes.RECT),
                        ("rcWork", wintypes.RECT), ("dwFlags", wintypes.DWORD)]

        user32 = ctypes.windll.user32
        hwnd = _hwnd(window)
        if not hwnd:
            return
        scale = (user32.GetDpiForWindow(hwnd) or 96) / 96
        monitor = user32.MonitorFromPoint(wintypes.POINT(0, 0), 1)     # the primary screen
        info = MONITORINFO()
        info.cbSize = ctypes.sizeof(MONITORINFO)
        if not user32.GetMonitorInfoW(monitor, ctypes.byref(info)):
            return
        work = info.rcWork
        w, h, gap = round(width * scale), round(height * scale), round(12 * scale)
        x = work.right - w - gap if "right" in position else work.left + gap
        y = work.top + gap if "top" in position else work.bottom - h - gap
        user32.SetWindowPos(wintypes.HWND(hwnd), wintypes.HWND(-1), x, y, w, h,
                            0x0010)         # HWND_TOPMOST, SWP_NOACTIVATE
        try:                                # Windows 11 rounds the corners itself
            pref = ctypes.c_int(2)          # DWMWA_WINDOW_CORNER_PREFERENCE: round
            ctypes.windll.dwmapi.DwmSetWindowAttribute(wintypes.HWND(hwnd), 33,
                                                       ctypes.byref(pref), ctypes.sizeof(pref))
        except Exception:
            pass
    except Exception:
        pass


def _set_opacity(window, opacity: float) -> None:
    """The whole window's opacity (a layered window), 0..1. Called from the
    HUD's thread; Windows only."""
    if sys.platform != "win32":
        return
    try:
        import ctypes
        from ctypes import wintypes

        user32 = ctypes.windll.user32
        hwnd = _hwnd(window)
        if not hwnd:
            return
        style = user32.GetWindowLongW(wintypes.HWND(hwnd), -20)
        if not style & 0x80000:                         # WS_EX_LAYERED
            user32.SetWindowLongW(wintypes.HWND(hwnd), -20, style | 0x80000)
        alpha = max(30, min(255, round(opacity * 255)))
        user32.SetLayeredWindowAttributes(wintypes.HWND(hwnd), 0, alpha, 0x2)   # LWA_ALPHA
    except Exception:
        pass


def _foreground_window():
    if sys.platform != "win32":
        return None
    try:
        import ctypes

        return ctypes.windll.user32.GetForegroundWindow()
    except Exception:
        return None


def _give_back_focus(previous) -> None:
    if not previous or sys.platform != "win32":
        return
    try:
        import ctypes

        user32 = ctypes.windll.user32
        if user32.GetForegroundWindow() != previous:
            user32.SetForegroundWindow(previous)
    except Exception:
        pass


# ----------------------------------------------------------------------
# The page. Self-contained (no network), dark, ~460 x 150. hud.update(view,
# level): view is null when only the waveform moves.
# ----------------------------------------------------------------------
PAGE = r"""<!doctype html>
<html><head><meta charset="utf-8"><title>JARVIS HUD</title><style>
:root{--c:#3fd6ff;--amber:#ffb347;--lvl:0}
*{box-sizing:border-box}
html,body{margin:0;height:100%;background:#06101c;overflow:hidden;
  font-family:"Segoe UI","Nirmala UI",system-ui,sans-serif;color:#dff6ff;
  user-select:none;cursor:default}
.card{position:absolute;inset:0;
  background:radial-gradient(circle at 60px 50%,#0b2a40 0%,#06101c 60%);
  box-shadow:inset 0 0 0 1px rgba(63,214,255,.35),inset 0 0 26px rgba(0,140,220,.14);
  display:flex;align-items:center;gap:14px;padding:0 18px 0 16px}
.ring{flex:none;width:76px;height:76px;position:relative}
.layer{position:absolute;inset:0;width:100%;height:100%;overflow:visible}
.spin,.pulse,.core{will-change:transform}
.core{position:absolute;left:26px;top:26px;width:24px;height:24px;border-radius:50%;
  background:#d8fbff;transition:transform .07s linear}
body.listening .core{transform:scale(calc(1 + var(--lvl) * .55))}
body.thinking .spin,body.busy .spin{animation:spin 1.3s linear infinite}
body.speaking .pulse{animation:pulse 1.1s ease-in-out infinite}
body.idle .ring{filter:saturate(.5)}
@keyframes spin{to{transform:rotate(360deg)}}
@keyframes pulse{50%{opacity:.25;transform:scale(1.12)}}
.main{flex:1;min-width:0;display:flex;flex-direction:column;gap:4px}
.top{display:flex;align-items:center;justify-content:space-between;gap:8px;min-height:22px}
.state{font-size:13px;letter-spacing:3px;color:var(--c);text-transform:uppercase;
  white-space:nowrap;overflow:hidden;text-overflow:ellipsis}
.note{letter-spacing:.5px;text-transform:none;color:#9fdcf0}
.tool{display:none;align-items:center;gap:6px;font-size:12px;color:var(--amber);
  border:1px solid rgba(255,179,71,.55);border-radius:11px;padding:2px 9px;
  white-space:nowrap;max-width:200px;overflow:hidden}
.tool span{overflow:hidden;text-overflow:ellipsis}
body.busy .tool{display:flex}
.tool i{flex:none;width:10px;height:10px;border:2px solid var(--amber);
  border-right-color:transparent;border-radius:50%;animation:spin .8s linear infinite}
canvas{width:100%;height:20px;display:block}
.you{font-size:13px;color:#8fb8c8;white-space:nowrap;overflow:hidden;
  text-overflow:ellipsis;min-height:18px}
.who{display:none;font-size:10px;font-weight:600;letter-spacing:.6px;text-transform:uppercase;
  padding:1px 6px;margin-right:6px;border-radius:8px;vertical-align:1px}
.who.you,.who.guest,.who.unsure{display:inline-block}
.who.you{color:#04212c;background:#3fd6ff}
.who.guest{color:#2a1600;background:var(--amber)}
.who.unsure{color:#cfe6ee;background:#35505c}
.alert{position:absolute;left:0;right:0;top:0;height:18px;line-height:18px;font-size:11px;
  font-weight:600;text-align:center;color:#2a1600;background:var(--amber);display:none;
  white-space:nowrap;overflow:hidden;text-overflow:ellipsis}
body.alerting .alert{display:block}
body.alerting .main{padding-top:12px}
.reply{font-size:15px;line-height:1.3;color:#f2fbff;min-height:39px;
  display:-webkit-box;-webkit-line-clamp:2;-webkit-box-orient:vertical;overflow:hidden}
</style></head>
<body class="starting">
<div class="card">
  <div class="alert" id="alert"></div>
  <div class="ring">
    <svg class="layer" viewBox="0 0 76 76"><circle cx="38" cy="38" r="35" fill="none"
       stroke="#0b6fa0" stroke-width="1.5" stroke-dasharray="2 5"/></svg>
    <svg class="layer spin" viewBox="0 0 76 76"><circle cx="38" cy="38" r="29" fill="none"
       stroke="#3fd6ff" stroke-width="3" stroke-dasharray="44 12 20 12"/></svg>
    <svg class="layer pulse" viewBox="0 0 76 76"><circle cx="38" cy="38" r="21" fill="none"
       stroke="#7fe6ff" stroke-width="2"/></svg>
    <div class="core"></div>
  </div>
  <div class="main">
    <div class="top">
      <div class="state"><span id="state">Warming up</span> <span class="note" id="note"></span></div>
      <div class="tool"><i></i><span id="tool"></span></div>
    </div>
    <canvas id="wave" width="640" height="40"></canvas>
    <div class="you"><span class="who" id="who"></span><span id="you"></span></div>
    <div class="reply" id="reply"></div>
  </div>
</div>
<script>
(function(){
  var LABELS={starting:"Warming up",idle:"Standing by",listening:"Listening",
              thinking:"Thinking",speaking:"Speaking"};
  var levels=new Array(64).fill(0), wave=document.getElementById("wave"),
      g=wave.getContext("2d");
  function draw(){
    var w=wave.width,h=wave.height,n=levels.length,bw=w/n;
    g.clearRect(0,0,w,h); g.fillStyle="#3fd6ff";
    for(var i=0;i<n;i++){
      var bh=Math.max(2,levels[i]*h);
      g.globalAlpha=.3+.7*(i/n);
      g.fillRect(i*bw+1,(h-bh)/2,bw-2,bh);
    }
    g.globalAlpha=1;
  }
  function set(id,text){var e=document.getElementById(id);if(e.textContent!==text)e.textContent=text;}
  window.hud={update:function(v,level){
    if(v){
      document.body.className=v.state+(v.tool?" busy":"")+(v.alert?" alerting":"");
      set("alert",v.alert||"");
      set("state",LABELS[v.state]||v.state);
      set("note",v.note?"· "+v.note:"");
      set("tool",v.tool||"");
      var who=document.getElementById("who"),mark=v.you?(v.who||""):"";
      who.className="who "+mark; set("who",{you:"you",guest:"guest",unsure:"?"}[mark]||"");
      set("you",v.you?(mark?"":"You: ")+v.you:"");
      set("reply",v.reply||"");
      if(v.state!=="listening"){levels.fill(0);document.documentElement.style.setProperty("--lvl",0);draw();}
    }
    if(level!==null&&level!==undefined){
      levels.push(level);levels.shift();
      document.documentElement.style.setProperty("--lvl",level);draw();
    }
    return true;
  }};
  draw();
})();
</script>
</body></html>
"""
