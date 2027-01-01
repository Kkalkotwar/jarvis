"""JARVIS's window (Phase 5's card; one window since 29 Dec): a small card on top
of the screen that shows what JARVIS is doing, and the same window opened up to
the whole screen, with the build or the request it's working on.

It only shows what's happening; nothing is decided here. jarvis.py tells it
what's going on with calls that only update a small dict under a lock
(microseconds, never waiting on the window), and one thread of its own does
everything the window needs:
- sends the latest view to the page (ui/jarvis) whenever it changed;
- the waveform, about 15 times a second while you talk (Mic.level) or JARVIS
  does (Speaker.level); in a quiet room twice a second, until the next sound;
- every 0.125 s otherwise, to notice JARVIS starting or stopping speaking;
- opens it up, puts it back, moves it to another screen (open_full, to_card,
  move, bigger): asked from any thread, done on this one.

pywebview's run_js waits until the page has run the script, which is why that
happens only on the window's own thread (and skills/monitor.py's, for a build).

Open, it's an ordinary window that others may cover; when one does, the card
comes back by itself. It never takes the keyboard: pywebview does that when a
window opens, even with focus=False, so whatever had it gets it back. Where it
goes, in physical pixels: core/window.py.

If the window can't be opened, or is closed, every call still works and does
nothing. Without voice mode's card (text mode, --monitor-demo, hud.enabled
false), skills/monitor.py makes one with stay=False: closed instead of put back.

Config (config.yaml): hud.enabled, hud.position (bottom-right, bottom-left,
top-right, top-left), hud.width, hud.opacity, hud.idle_opacity."""

from __future__ import annotations

import json
import math
import threading
import time
from collections import deque
from pathlib import Path

from core import mindmap
from core import panels
from core import window as desktop
from core.home import OPEN_TO_ALL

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
    "get_calendar_events": "Checking the calendar",
    "create_calendar_event": "Adding to the calendar",
    "update_calendar_event": "Changing the calendar",
    "delete_calendar_event": "Clearing it from the calendar",
    "get_emails": "Checking the mail",
    "read_email": "Reading the email",
    "draft_email": "Drafting the email",
    "send_email": "Sending the email",
    "list_tasks": "Checking the tasks",
    "add_task": "Adding a task",
    "complete_task": "Ticking it off",
    "show_my_day": "Laying out the day",
    "morning_briefing": "Gathering the briefing",
    "drive_search": "Searching Drive",
    "drive_read": "Reading from Drive",
    "drive_upload": "Uploading to Drive",
    "create_google_doc": "Writing the Google Doc",
    "add_to_google_doc": "Editing the Google Doc",
    "create_google_sheet": "Making the sheet",
    "read_google_sheet": "Reading the sheet",
    "add_rows_to_google_sheet": "Adding to the sheet",
    "create_google_slides": "Making the slides",
    "open_google": "Opening it in the browser",
    "build_ui": "Starting the display",
    "plan_route": "Planning the route",
    "where_is": "Finding it on the map",
    "show_page": "Bringing it back",
    "more_tools": "Getting more tools",
    "standing_answers": "Checking your standing answers",
    "drop_checked_answer": "Dropping the old answer",
    "list_devices": "Checking the devices",
    "control_device": "Switching the device",
    "run_scene": "Setting the scene",
}

HEIGHT = 150                # logical pixels, like hud.width
WAVE_PUSH = 1 / 15          # waveform updates while somebody talks
POLL = 0.125                # otherwise: notice speaking starting or stopping
TONES = {"joy": "gold", "excitement": "gold", "pride": "gold", "warmth": "gold", "sadness": "blue", "grief": "blue",
         "anger": "red", "worry": "violet"}     # how a feeling colours the brain; the others don't
CALM_AFTER, CALM_PUSH = 8.0, 0.5    # this long without a sound: the waveform hardly moves
KEEP = Path(__file__).resolve().parent.parent / "data" / "window.json"

current = None              # the session's window (skills/monitor.py shows the work on it)


def tool_label(name: str) -> str:
    return TOOL_LABELS.get(name) or str(name).replace("_", " ").capitalize()


def loudness(rms: float) -> float:
    """RMS as 0..1 for the waveform: -60 dBFS (a quiet room) is 0, -15 is 1."""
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
    for each sentence as it starts playing, failed(text). None of them wait."""

    def __init__(self, cfg=None, level=None, speaking=None, enabled: bool | None = None,
                 window_factory=None, voice_level=None, work=None, calls=(), on_open=None,
                 stay: bool = True, desk=None, keep: Path | None = None, feelings=None, memories=None, home=None, theme: str = "cyan"):
        get = cfg.get if cfg is not None else (lambda _key, default=None: default)
        self.enabled = bool(get("hud.enabled", True)) if enabled is None else bool(enabled)
        self.width = int(get("hud.width", 460))
        self.position = str(get("hud.position", "bottom-right") or "bottom-right").lower()
        # The card's opacity: translucent normally, fainter standing by.
        self.opacity = float(get("hud.opacity", 0.92))
        self.idle_opacity = float(get("hud.idle_opacity", 0.6))
        self.level = level              # () -> RMS of the latest mic audio
        self.voice_level = voice_level  # () -> 0..1, JARVIS's own voice now
        self.speaking = speaking        # () -> True while JARVIS's voice is playing
        self.work = work                # () -> {"about", "now", "steps"} of a build under way, or None
        self.calls = tuple(calls)       # what the page's buttons may call
        self.on_open = on_open          # a click on the card (None: just open up)
        self.stay = stay
        self.keep = keep or KEEP        # how big it's shown on each screen
        self.feelings = feelings        # () -> {feeling: 0..1}, the strongest first (core/mood.py)
        self.memories = memories        # () -> how many facts JARVIS remembers
        self.home = home                # (private) -> what's beside the brain (core/home.py)
        self._cfg, self._factory = cfg, window_factory
        self._desk = desk or (desktop if window_factory is None and desktop.WINDOWS else None)
        self._lock = threading.Lock()
        self._view = {"state": "starting", "note": "", "tool": "", "you": "", "who": "", "reply": "",
                      "alert": "", "failed": False, "work": None,
                      "mood": None, "memories": 0, "battery": False, "trail": 0, "home": None}
        self._lights = mindmap.Lights()     # which part of the brain this request uses
        self.shelf = panels.Shelf()         # the answers' panels (core/panels.py)
        self._polled = -1e9
        self._version = 0
        self._wake = threading.Event()
        self._closed = threading.Event()
        self._orders: deque = deque()
        self.theme = theme if theme in desktop.THEMES else "cyan"
        if self.theme != "cyan":
            self._orders.append(("theme",))
        self._still_until = 0.0
        self._thread: threading.Thread | None = None
        self.window = None
        self.wanted = "card"                # "full" from the moment it's asked for
        self._full, self._box, self._card = False, None, None
        self._hide = False
        self.opened = threading.Event()     # the page is up and receiving
        self.timing: dict = {"open": None, "change": [], "pushes": []}   # seconds; the last 200 pushes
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
        """An amber strip across the top, for a while, whatever else it's
        showing (search credits running out)."""
        self._set(alert=_clip(text, 70), failed=False)
        self._clear_later(_clip(text, 70), seconds)

    def failed(self, text: str, seconds: float = 12) -> None:
        """Something went wrong: red, until the next request or a while."""
        self._set(alert=_clip(text, 70), failed=True)
        self._clear_later(_clip(text, 70), seconds)

    def _clear_later(self, shown: str, seconds: float) -> None:
        def clear() -> None:
            if self.view()["alert"] == shown:
                self._set(alert="", failed=False)
        timer = threading.Timer(seconds, clear)
        timer.daemon = True
        timer.start()

    def _recovered(self) -> dict:
        return {"failed": False, "alert": ""} if self._view["failed"] else {}

    def idle(self, hint: str = "") -> None:
        """Standing by (waiting for its name): the card dims."""
        self._set(state="idle", note=hint, tool="")

    def listening(self, note: str = "") -> None:
        """Recording the user: the waveform runs. note: "you cut in", "yes or no?"."""
        self._set(state="listening", note=note, **self._recovered())

    def heard(self, text: str) -> None:
        self._set(you=_clip(text, 240), note="", who="")

    def voice(self, who: str) -> None:
        """Whose voice that was (Phase 8): "you", "guest" or "unsure", shown
        as a small mark in place of "You:"; "" for none (no voiceprint)."""
        self._set(who=who if who in ("you", "guest", "unsure") else "")

    def thinking(self) -> None:
        """A turn has started: the last reply is cleared."""
        self.shelf.turn()
        self._light("turn", state="thinking", note="", tool="", reply="", **self._recovered())

    def _light(self, what: str, *how, **fields) -> None:
        with self._lock:
            getattr(self._lights, what)(*how)
            trail = self._view["trail"] + 1
        self._set(trail=trail, **fields)

    def remembered(self, group: str = "memory") -> None:
        """Remembered facts (or people) went with this request."""
        self._light("remembered", group)

    def resume(self) -> None:
        """Back to the turn in progress (after a false alarm or a question),
        keeping the reply on screen."""
        self._set(state="thinking", note="")

    def tool(self, name: str) -> None:
        self._light("tool", name, tool=tool_label(name))

    def tool_done(self, name: str = "") -> None:
        """That tool has finished; without a name, whatever still ran."""
        self._light("done", name, tool="")

    def subtitle(self, text: str) -> None:
        """The sentence JARVIS has started saying (or is printing, with no
        voice), whole: the page shows a long one in parts."""
        self._set(reply=_clip(text, 4000))

    # ------------------------------------------------------------------
    # the answers' panels: only drawn while the window is opened up
    # ------------------------------------------------------------------
    @property
    def showing(self) -> bool:
        return self.alive and self.wanted == "full"

    def panel(self, kind: str, data: dict, key: str = "", private: bool = False) -> bool:
        """A panel for an answer. In the small card it waits, in case the
        window is opened. True when it's on the screen now."""
        made = panels.panel(kind, data) if self.enabled else None
        if made is None:
            return False
        self.shelf.add(made, key, private)
        self._wake.set()
        return self.showing

    def obey(self, order: tuple) -> str | None:
        """What core/panels.py's asked() understood, done; what JARVIS says to
        it. None: there's no such panel, so it was about something else."""
        what, words = order
        # "Bring back the weather" with only the card up: it opens up for it.
        unseen = not self.showing and self.alive and what == "back" and bool(words)
        if not (self.showing or unseen) or self.shelf.do(what, words) is None:
            return None
        if unseen:
            (self.on_open or self.open_full)()
        self._wake.set()
        return ("All clear." if words == "everything" else
                {"close": "Closed.", "keep": "It stays.", "back": "Here it is."}.get(what, "How's that?"))

    def guest(self) -> None:
        """Somebody else is talking: what's private goes."""
        self.shelf.guest()
        self._set(home={k: v for k, v in (self.view()["home"] or {}).items() if k in OPEN_TO_ALL} or None)
        self._wake.set()

    def page_says(self, key: str) -> dict | None:
        """What the page inside that panel reported: its id, errors, whether it shows anything."""
        try:
            return json.loads(self.window.evaluate_js("JSON.stringify(hud.cards.page(%s))" % json.dumps(key)) or "null")
        except Exception:
            return None

    def tell_page(self, key: str, script: str) -> None:
        """A script for the page inside that panel (places arriving on a map)."""
        self.run("hud.cards.tell(%s, %s)" % (json.dumps(key), json.dumps(script)))

    def view(self) -> dict:
        """What the page shows now (tests, --setup)."""
        with self._lock:
            view = dict(self._view)
        return self._whole(view)

    def _whole(self, view: dict) -> dict:
        """The view as the page gets it: with the state read from the speaker,
        and what the brain shows (core/mindmap.py)."""
        view["state"] = self._shown(view["state"])
        view.pop("trail", None)
        view["brain"] = {**self._lights.now(view["state"], (view["work"] or {}).get("part", "")),
                         "mood": view.pop("mood"), "memories": view.pop("memories"), "battery": view.pop("battery")}
        return view

    POLL_MIND = 2.0

    @staticmethod
    def _battery() -> bool:
        import psutil

        now = psutil.sensors_battery()
        return bool(now and not now.power_plugged)

    def _look_inside(self, now: float) -> None:
        """Its mood and how much it remembers, every two seconds; the plug, every thirty."""
        fields = {}
        try:
            feeling, amount = next(iter((self.feelings() if self.feelings else {}).items()), ("", 0))
            fields["mood"] = [TONES[feeling], round(amount, 1)] if feeling in TONES and amount >= 0.2 else None
            fields["memories"] = int(self.memories()) if self.memories else 0
            if now - self._polled >= 30:
                self._polled, fields["battery"] = now, self._battery()
        except Exception:               # a look inside must never cost the window
            pass
        try:
            fields["home"] = self.home(not self._hide) or None if self.home and self.wanted == "full" else None
        except Exception:
            fields["home"] = None
        self._set(**fields)

    # ------------------------------------------------------------------
    # Where and how big. Any thread may ask; the window's own thread does it.
    # ------------------------------------------------------------------
    @property
    def alive(self) -> bool:
        return self._thread is not None and self._thread.is_alive() and not self._closed.is_set()

    @property
    def still(self) -> bool:
        return self.wanted == "full" and self._still_until > time.monotonic()

    def _order(self, what: str, *how) -> None:
        self._orders.append((what, *how))
        self._wake.set()

    def open_full(self, screen=None) -> None:
        self.wanted = "full"
        self._order("shape", True, screen)

    def to_card(self) -> None:
        self.wanted = "card"
        if self.stay:
            self._order("shape", False, None)
        else:
            self.close()

    def move(self, words: str) -> str:
        """To "the TV", "the other screen", "back to the laptop". What happened, in words."""
        every = self._desk.screens() if self._desk else []
        words = words.lower()
        if "back" in words and self.stay:
            self.to_card()
            return "Back in its corner."
        screen = desktop.pick_screen(every, words, self._on(every, self._box))
        if screen is None:
            return ("There's no other screen connected." if len(every) < 2 else
                    "None of the connected screens looks like that one.")
        self.open_full(screen)
        return "It's on that screen now."

    def bigger(self, steps: int) -> None:
        self._order("zoom", steps)

    def wear(self, theme: str) -> None:
        """Another set of colours: cyan, red (and gold), calm."""
        self.theme = theme
        self._order("theme")

    def _do_theme(self, window) -> None:
        window.run_js("hud.theme(%s)" % json.dumps(self.theme))

    def words(self, shown: bool) -> None:
        """Hide (or show again) what's said, both ways: others can see the screen."""
        self._hide = not shown
        self._order("arrange")

    def quiet(self, seconds: float) -> None:
        """Hold the open window still for up to `seconds` (0: carry on).
        Called when you pause, while Whisper works out what you said: an open
        window, drawing, cost it a quarter of a second a sentence (29 Dec).
        The card hardly draws, so it carries on. Returns at once."""
        self._still_until = time.monotonic() + seconds
        self._wake.set()

    def run(self, script: str) -> None:
        """A script for the page, from another thread (skills/monitor.py)."""
        window = self.window
        if window is None:
            raise RuntimeError("the window is closed")
        window.run_js(script)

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

    def _loudness(self, state: str) -> float | None:
        """How loud the one who's talking is, or None: nobody is."""
        try:
            if state == "listening":
                return loudness(self.level()) if self.level is not None else 0.0
            if state == "speaking" and self.voice_level is not None:
                return round(float(self.voice_level()), 3)
        except Exception:
            return 0.0
        return None

    def start(self) -> None:
        """Open the window on a thread of its own (it takes a moment and
        must never hold up start-up)."""
        global current
        if not self.enabled or self._thread is not None:
            return
        current = self
        self._thread = threading.Thread(target=self._run, daemon=True, name="hud")
        self._thread.start()

    def close(self) -> None:
        self._closed.set()
        self._wake.set()
        window, self.window = self.window, None
        if window is not None and hasattr(window, "destroy"):
            try:
                window.destroy()
            except Exception:
                pass

    def _run(self) -> None:
        try:
            window = self._open()
        except Exception as e:
            self._closed.set()
            self.error = str(e) or type(e).__name__
            print(f"  [window] couldn't open it ({self.error}); carrying on without it.")
            return
        self.window = window
        self.opened.set()
        try:
            self._loop(window)
        except Exception as e:      # the window went away under us: stop quietly
            self.error = str(e) or type(e).__name__
        self._closed.set()

    def _open(self):
        started = time.perf_counter()
        desk = self._desk
        before = desk.foreground() if desk else None
        if self._factory is not None:
            window = self._factory(width=self.width, height=HEIGHT)
        else:
            import webview

            page = KEEP.with_name("window.html")
            page.parent.mkdir(parents=True, exist_ok=True)
            page.write_text(desktop.page(self._cfg), encoding="utf-8")
            x = y = None
            if desk:                    # roughly; placed exactly once it has loaded
                x, y = (int(v / desk.screens()[0].scale) for v in self._corner(desk.screens())[:2])
            window = webview.create_window(
                "JARVIS", url=page.as_uri(), width=self.width, height=HEIGHT, x=x, y=y,
                resizable=False, frameless=True, easy_drag=False, shadow=False,
                focus=False, on_top=True, background_color="#010508")
            if window is None:
                raise RuntimeError("pywebview made no window")
        try:
            window.events.closed += self._on_closed
        except Exception:
            pass
        if not window.events.loaded.wait(20):
            raise RuntimeError("the page didn't load within 20 s")

        def open_up() -> None:
            (self.on_open or self.open_full)()

        def to_corner() -> None:
            self.to_card()

        def panel_do(key, what) -> None:            # a panel's buttons, and the pointer on it
            self.shelf.used(str(key)) if what == "used" else self.shelf.press(str(key), str(what))
            self._wake.set()

        def open_link(url) -> None:
            if url in self.shelf.links():
                import webbrowser

                webbrowser.open(url)
        if hasattr(window, "expose"):
            window.expose(open_up, to_corner, panel_do, open_link, *self.calls)
        if desk:
            self._handle = desk.hwnd(window)
            self._sizes = self._read_sizes()
            self._box = self._corner(desk.screens())
            desk.place(self._handle, self._box, True)
            desk.corners(self._handle, True)
            desk.give_back_focus(before)
        self.timing["open"] = time.perf_counter() - started
        return window

    def _on_closed(self, *_args) -> None:
        self._closed.set()
        self._wake.set()

    # ------------------------------------------------------------------
    # the window's own thread
    # ------------------------------------------------------------------
    def _loop(self, window) -> None:
        sent_version, sent_state, faded = -1, None, None
        worked = looked = pushed = minded = 0.0
        self._layout, hushed = self._desk.layout() if self._desk else None, False
        none = shown = (-1, False)          # which panels the page has
        sounds: deque = deque()             # (when, how loud), the last CALM_AFTER seconds
        while not self._closed.is_set():
            moving = sent_state == "listening" or (sent_state == "speaking" and self.voice_level is not None)
            self._wake.wait(WAVE_PUSH if moving else POLL)
            self._wake.clear()
            if self._closed.is_set():
                break
            now = time.monotonic()
            if self.still or hushed:
                if not hushed:
                    window.run_js("hud.hush(true)")
                    hushed = True
                while self.still and not self._closed.is_set():
                    self._wake.wait(max(0.0, self._still_until - time.monotonic()))
                    self._wake.clear()
                if self._closed.is_set():
                    break
                window.run_js("hud.hush(false)")
                hushed = False
            while self._orders:
                what, *how = self._orders.popleft()
                getattr(self, "_do_" + what)(window, *how)
                faded, minded = None, 0.0
            if self.work is not None and now - worked >= 1:
                worked = now
                try:
                    self._set(work=self.work())
                except Exception as e:
                    print(f"  [window] {e}")
            if now - minded >= self.POLL_MIND:
                minded = now
                self._look_inside(now)
            if self._desk and now - looked >= 0.5:
                looked = now
                if (there := self._desk.layout()) != self._layout:
                    self._layout = there
                    time.sleep(0.5)         # Windows moves things about for a moment
                    self._screens_changed(window)
                    faded = None
                elif self._full and self.stay and self.wanted == "full" and self._desk.covered(self._handle, self._box):
                    self.to_card()
            with self._lock:
                view, version = dict(self._view), self._version
            self._whole(view)
            self.shelf.tick(view["state"] == "speaking")
            put = (self.shelf.version, True) if self._full and self.wanted == "full" else none
            if put != shown:
                window.run_js("window.hud && hud.cards && hud.cards.set(%s)" % json.dumps(self.shelf.view() if put[1] else []))
                shown = put
            payload = view if (version != sent_version or view["state"] != sent_state) else None
            level = self._loudness(view["state"])
            if level is not None:
                sounds.append((now, level))
                while sounds[0][0] < now - CALM_AFTER:
                    sounds.popleft()
                heard = [x[1] for x in sounds]
                calm = now - sounds[0][0] > CALM_AFTER * 0.8 and max(heard) - min(heard) < 0.12
                if payload is None and calm and now - pushed < CALM_PUSH:
                    continue
            else:
                sounds.clear()
            if payload is None and level is None:
                continue
            faint = view["state"] in ("idle", "starting") and not self._full
            if self._desk and faint != faded:
                self._desk.opacity(self._handle, self._share(faint))
                faded = faint
            started = time.perf_counter()
            window.run_js("window.hud && hud.update(%s, %s)" % (json.dumps(payload), json.dumps(level)))
            pushed = now
            pushes = self.timing["pushes"]
            pushes.append(time.perf_counter() - started)
            if len(pushes) > 200:
                del pushes[:100]
            sent_version, sent_state = version, view["state"]

    def _share(self, faint: bool) -> float:
        return 1 if self._full else self.idle_opacity if faint else self.opacity

    @staticmethod
    def _on(every: list, box):
        """The screen the middle of `box` is on."""
        if not every or not box:
            return None
        x, y = box[0] + box[2] / 2, box[1] + box[3] / 2
        return next((s for s in every if s.area[0] <= x < s.area[2] and s.area[1] <= y < s.area[3]), None)

    def _corner(self, every: list) -> tuple:
        zoom = getattr(self, "_sizes", {}).get("card", 1)
        return desktop.card_place(every[0], round(self.width * zoom), round(HEIGHT * zoom), self.position)

    def _do_shape(self, window, full: bool, screen) -> None:
        """Open up on `screen` (None: where it is), or back to the card."""
        started, desk = time.perf_counter(), self._desk
        if desk is None:
            self._full = full
            return
        every, self._layout = desk.screens(), desk.layout()
        now = desk.rect(self._handle)
        if full:
            if not self._full:
                self._card = now            # maybe dragged somewhere
            here = self._on(every, now) or every[0]
            screen = screen or here
            left, top, right, bottom = screen.work
            box, how = (left, top, right - left, bottom - top), {}
            if not self._full and here == screen:       # the ring grows out of the card's
                size = now[3] / screen.scale
                how["from"] = [(now[0] - left) / screen.scale + size * .55, (now[1] - top) / screen.scale + size / 2, size * .9]
        else:
            box = self._card if self._card and self._on(every, self._card) else self._corner(every)
            screen, how = self._on(every, box) or every[0], {}
        if self._full == full and tuple(now) == tuple(box):
            return
        before, was = desk.foreground(), 1 if self._full else self.opacity
        for share in (was / 2, 0):          # out of sight while it changes size: no half-drawn frame
            desk.opacity(self._handle, share)
            time.sleep(0.015)
        try:
            self._full, self._box = full, box
            desk.activates(self._handle, full)
            for _ in range(3):              # another screen's scaling may resize it once more
                desk.place(self._handle, box, not full)
                if tuple(desk.rect(self._handle)) == tuple(box):
                    break
            desk.corners(self._handle, not full)
            end = time.monotonic() + 1
            while time.monotonic() < end and abs((window.evaluate_js("innerHeight * devicePixelRatio") or 0) - box[3]) > 3:
                time.sleep(0.005)
            self._arrange(window, screen, how)
            if before != self._handle:
                desk.give_back_focus(before)
            time.sleep(0.03)
        finally:
            for share in (0.3, 0.65, 1):
                desk.opacity(self._handle, round(share * (1 if full else self.opacity), 2) if share < 1 or not full else 1)
                time.sleep(0.016)
        self.timing["change"].append(time.perf_counter() - started)
        self._complain(window)

    def _arrange(self, window, screen, how: dict | None = None) -> None:
        window.run_js("hud.arrange(%s)" % json.dumps({
            "far": self._full and desktop.far(screen), "zoom": self._sizes.get(self._kind(screen), 1), "hide": self._hide, **(how or {})}))

    def _kind(self, screen) -> str:
        return f"{screen.name} {screen.area[2] - screen.area[0]}x{screen.area[3] - screen.area[1]}" if self._full else "card"

    def _do_arrange(self, window) -> None:
        if self._desk:
            every = self._desk.screens()
            self._arrange(window, self._on(every, self._box) or every[0])

    def _do_zoom(self, window, steps: int) -> None:
        if self._desk is None:
            return
        every = self._desk.screens()
        screen = self._on(every, self._box) or every[0]
        kind = self._kind(screen)
        most = 1.8 if self._full else 1.4
        self._sizes[kind] = round(min(most, max(0.7, self._sizes.get(kind, 1) * 1.15 ** steps)), 2)
        try:
            self.keep.write_text(json.dumps(self._sizes), encoding="utf-8")
        except OSError:
            pass
        if self._full:
            self._arrange(window, screen)
        else:
            self._card, self._box = None, self._corner(every)
            self._desk.place(self._handle, self._box, True)

    def _read_sizes(self) -> dict:
        try:
            return {str(k): float(v) for k, v in json.loads(self.keep.read_text(encoding="utf-8")).items()}
        except (OSError, ValueError, AttributeError):
            return {}

    def _screens_changed(self, window) -> None:
        """A screen plugged in or out, or another resolution: inside a screen
        that's still there, or back to the card on the first one."""
        every = self._desk.screens()
        if not every:
            return
        self._card = None
        if self._full and (screen := self._on(every, self._box)):
            self._do_shape(window, True, screen)
        elif self._full:
            self.wanted = "card"
            self._do_shape(window, False, None)
        else:
            self._box = self._corner(every)
            self._desk.place(self._handle, self._box, True)

    def _complain(self, window) -> None:
        try:
            errors = json.loads(window.evaluate_js("JSON.stringify((window.__jv && __jv.errors || []).splice(0))") or "[]")
        except Exception:
            return
        if errors:
            print(f"  [window] the page reported: {'; '.join(map(str, errors))[:400]}")
