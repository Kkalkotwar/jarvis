"""Hands: JARVIS's control over your actual computer.

Works on Windows, macOS and Linux — it detects which one you're on.
"""

from __future__ import annotations

import os
import platform
import re
import shutil
import subprocess
import sys
import time
from datetime import datetime
from pathlib import Path

from core.config import Config, path_is_allowed
from skills.registry import boolean, integer, num, obj, s

OS = platform.system()  # "Windows" | "Darwin" | "Linux"
_cfg = Config()

# Friendly name -> what to actually launch, per platform.
APP_ALIASES = {
    "Windows": {
        "chrome": "chrome", "browser": "chrome", "edge": "msedge",
        "firefox": "firefox", "notepad": "notepad", "calculator": "calc",
        "explorer": "explorer", "files": "explorer", "file explorer": "explorer",
        "settings": "ms-settings:", "terminal": "wt", "cmd": "cmd",
        "powershell": "powershell", "vscode": "code", "vs code": "code",
        "code": "code", "spotify": "spotify", "word": "winword",
        "excel": "excel", "powerpoint": "powerpnt", "paint": "mspaint",
        "task manager": "taskmgr", "camera": "microsoft.windows.camera:",
        "whatsapp": "whatsapp", "discord": "discord", "steam": "steam",
    },
    "Darwin": {
        "chrome": "Google Chrome", "browser": "Safari", "safari": "Safari",
        "firefox": "Firefox", "notes": "Notes", "calculator": "Calculator",
        "finder": "Finder", "files": "Finder", "settings": "System Settings",
        "terminal": "Terminal", "vscode": "Visual Studio Code",
        "vs code": "Visual Studio Code", "code": "Visual Studio Code",
        "spotify": "Spotify", "music": "Music", "mail": "Mail",
        "messages": "Messages", "calendar": "Calendar", "preview": "Preview",
        "discord": "Discord", "slack": "Slack", "whatsapp": "WhatsApp",
    },
    "Linux": {
        "chrome": "google-chrome", "browser": "xdg-open https://google.com",
        "firefox": "firefox", "files": "nautilus", "terminal": "gnome-terminal",
        "vscode": "code", "code": "code", "calculator": "gnome-calculator",
    },
}


# ======================================================================
# Apps & windows
# ======================================================================
# Launched processes are kept referenced until they exit: dropping a Popen
# whose process is still running triggers "ResourceWarning: subprocess N is
# still running" in the console.
_launched: list[subprocess.Popen] = []


def _launch(cmd, **kw) -> None:
    _launched[:] = [p for p in _launched if p.poll() is None]
    _launched.append(subprocess.Popen(cmd, **kw))


def _start(target: str) -> None:
    """Windows: raises when there's no such thing. `start` put up an error box
    instead, and JARVIS said "Opened Jimin" over it (30 Dec, a misheard Gmail)."""
    os.startfile(target)


def _start_menus() -> list[Path]:
    return [Path(os.environ[v]) / "Microsoft/Windows/Start Menu/Programs" for v in ("APPDATA", "PROGRAMDATA") if os.environ.get(v)]


def _in_start_menu(name: str) -> str:
    """The Start menu's shortcut of that name, or ""."""
    want = name.strip().lower()
    links = [p for m in _start_menus() if m.is_dir() for p in m.rglob("*.lnk")]
    exact = [p for p in links if p.stem.lower() == want]
    close = [p for p in links if len(want) > 3 and p.stem.lower().startswith(want)]
    return str((exact or close or [""])[0])


def open_app(name: str) -> str:
    key = name.strip().lower()
    target = APP_ALIASES.get(OS, {}).get(key, name.strip())
    try:
        if OS == "Windows":
            try:
                _start(target)
            except OSError:
                if not (found := _in_start_menu(name)):
                    return (f"Not opened: there's no app called {name!r} on this computer. A website (Gmail, YouTube, "
                            "Calendar...) opens with open_google or open_url. If the name looks misheard, ask which was meant.")
                _start(found)
        elif OS == "Darwin":
            _launch(["open", "-a", target])
        else:
            _launch(target.split())
        return f"Opened {name}."
    except Exception as e:
        return f"Couldn't open {name}: {e}"


_BROWSERS = re.compile(r"chrome|msedge|\bedge\b|firefox|brave|opera|vivaldi|safari|browser", re.I)
_BROWSER_ASKED = re.compile(r"\b(?:chrome|edge|firefox|brave|opera|vivaldi|safari|browser|internet|everything|all (?:the |my |of )*(?:tabs|windows|programs|apps))\b", re.I)


def _ask_to_close(pids: list[int], wait: float = 2.5) -> tuple[int, list[int]]:
    """Windows: ask these programs' windows to close, as clicking the cross
    does. (how many had a window, those still open after `wait`): one that
    asks whether to save stays."""
    import ctypes
    from ctypes import wintypes

    user32 = ctypes.windll.user32
    def windows() -> dict[int, list[int]]:
        found: dict[int, list[int]] = {}
        @ctypes.WINFUNCTYPE(wintypes.BOOL, wintypes.HWND, wintypes.LPARAM)
        def each(hwnd, _):
            pid = wintypes.DWORD()
            user32.GetWindowThreadProcessId(hwnd, ctypes.byref(pid))
            if pid.value in pids and user32.IsWindowVisible(hwnd) and user32.GetWindowTextLengthW(hwnd):
                found.setdefault(pid.value, []).append(hwnd)
            return True
        user32.EnumWindows(each, 0)
        return found
    first = windows()
    for hwnds in first.values():
        for hwnd in hwnds:
            user32.PostMessageW(hwnd, 0x0010, 0, 0)         # WM_CLOSE
    left, until = first, time.monotonic() + wait
    while left and time.monotonic() < until:
        time.sleep(0.1)
        left = windows()
    return len(first), list(left)


def close_app(name: str, said: str | None = None) -> str:
    """`said`: the user's own words, None when there are none to go by."""
    try:
        import psutil

        from skills import visuals
        if page := visuals.close_page(name):            # one of JARVIS's own
            return f"Closed the page {page}."

        if said is not None and _BROWSERS.search(name) and not _BROWSER_ASKED.search(said):
            # 1 Jan: "don't open the Google Maps" closed his whole browser.
            return ("NOT closed: that would shut the whole browser and every tab in it, and the user didn't ask for that. One "
                    "tab can't be closed from here: say so if that's what they wanted.")
        needle = {"word": "winword", "edge": "msedge", "powerpoint": "powerpnt"}.get(name.strip().lower(), name.strip().lower())
        found = [p for p in psutil.process_iter(["name"]) if needle and needle in (p.info.get("name") or "").lower()]
        killed = len(found)
        had, left = _ask_to_close([p.pid for p in found]) if found and OS == "Windows" else (0, [])
        if left:
            return (f"NOT closed yet: {name} is still open, most likely asking whether to save something. Tell the user to "
                    "answer it on the screen.")
        if not had:                                     # nothing on screen to ask: ended
            for p in found:
                try:
                    p.terminate()
                except Exception:
                    killed -= 1
        return f"Closed {name}." if killed > 0 \
            else (f"NOT closed: no program or page called '{name}' is open. Tell the user nothing was "
                  "closed; never say it was.")
    except Exception as e:
        return f"Couldn't close it: {e}"


def open_url(url: str) -> str:
    import webbrowser

    if not url.startswith(("http://", "https://")):
        url = "https://" + url
    webbrowser.open(url)
    return f"Opened {url}."


# ======================================================================
# System state
# ======================================================================
def _all_processes() -> list[tuple[int, str, float, int]]:
    """Every process as (id, name, seconds of processor time so far, bytes of
    memory), all in one question to Windows (a few ms). psutil opens each one,
    and the security software looks at every opening: 4 s on a good day, 15.8
    on 31 Dec. The layout is SYSTEM_PROCESS_INFORMATION, 64-bit."""
    import ctypes
    import struct

    ask, size = ctypes.windll.ntdll.NtQuerySystemInformation, 1 << 20
    while True:
        buf, need = ctypes.create_string_buffer(size), ctypes.c_ulong(0)
        status = ask(5, buf, size, ctypes.byref(need)) & 0xFFFFFFFF
        if status == 0:
            break
        if status != 0xC0000004 or size > 1 << 26:      # anything but "too small"
            raise OSError(f"NtQuerySystemInformation: {status:#x}")
        size = max(size * 2, need.value + 65536)
    base, at, rows = ctypes.addressof(buf), 0, []
    while True:
        step, = struct.unpack_from("<I", buf, at)
        user, kernel, length = struct.unpack_from("<qqH", buf, at + 40)
        text, = struct.unpack_from("<Q", buf, at + 64)
        pid, = struct.unpack_from("<Q", buf, at + 80)
        memory, = struct.unpack_from("<Q", buf, at + 144)
        name = ctypes.wstring_at(text, length // 2) if text and base <= text < base + size else ""
        rows.append((pid, name, (user + kernel) / 1e7, memory))
        if not step:
            return rows
        at += step


def _busiest_programs(n: int) -> list[dict]:
    """The busiest over one second, a program's processes counted together
    (a browser is thirty of them)."""
    import time

    before, t = {r[0]: r[2] for r in _all_processes()}, time.perf_counter()
    time.sleep(1.0)
    after, share = _all_processes(), (time.perf_counter() - t) * (os.cpu_count() or 1)
    totals: dict[str, list] = {}
    for pid, name, used, memory in after:
        if pid == 0 or not name:
            continue                                    # spare CPU, not a program
        row = totals.setdefault(name.lower(), [name, 0.0, 0])
        row[1] += max(0.0, used - before.get(pid, used))
        row[2] += memory
    rows = [{"name": name, "cpu": round(100 * used / share, 1), "memory_gb": round(memory / 1e9, 2)}
            for name, used, memory in totals.values()]
    return sorted(rows, key=lambda r: (r["cpu"], r["memory_gb"]), reverse=True)[:n]


def _busiest_processes(n: int = 5) -> list[dict]:
    """Top programs by CPU and memory. Elsewhere than on Windows, through
    psutil, which needs two readings: a first read always says 0%."""
    import time

    import psutil

    if OS == "Windows":
        try:
            return _busiest_programs(n)
        except Exception as e:
            print(f"   [system] {e}")

    procs = list(psutil.process_iter(["name"]))
    for p in procs:
        try:
            p.cpu_percent(None)          # prime: the first reading is always 0
        except Exception:
            pass
    time.sleep(1.0)
    rows = []
    for p in procs:
        if p.info["name"] in ("System Idle Process", "Idle"):
            continue                    # spare CPU, not a program
        try:
            rows.append({"name": p.info["name"], "cpu": p.cpu_percent(None),
                         "memory_gb": round(p.memory_info().rss / 1e9, 2)})
        except Exception:
            pass
    cores = psutil.cpu_count(logical=True) or 1
    for r in rows:
        r["cpu"] = round(r["cpu"] / cores, 1)   # as a share of the whole machine
    return sorted(rows, key=lambda r: (r["cpu"], r["memory_gb"]), reverse=True)[:n]


def system_status(processes: bool = False) -> dict:
    import psutil

    out: dict = {
        "time": datetime.now().strftime("%A %d %B %Y, %I:%M %p"),
        "platform": f"{OS} {platform.release()}",
        "cpu_percent": psutil.cpu_percent(interval=0.4),
        "cpu_cores": psutil.cpu_count(logical=True),
    }
    vm = psutil.virtual_memory()
    out["ram"] = {
        "used_gb": round(vm.used / 1e9, 1),
        "total_gb": round(vm.total / 1e9, 1),
        "percent": vm.percent,
    }
    try:
        du = psutil.disk_usage(str(Path.home()))
        out["disk"] = {"free_gb": round(du.free / 1e9, 1),
                       "total_gb": round(du.total / 1e9, 1),
                       "percent": du.percent}
    except Exception:
        pass
    try:
        b = psutil.sensors_battery()
        if b:
            out["battery"] = {
                "percent": round(b.percent),
                "plugged_in": b.power_plugged,
                "minutes_left": (round(b.secsleft / 60)
                                 if b.secsleft and b.secsleft > 0 else None),
            }
    except Exception:
        pass
    if processes:
        try:
            out["busiest_processes"] = _busiest_processes()
        except Exception as e:
            out["busiest_processes"] = f"couldn't read processes: {e}"
    return out


def set_volume(level: int) -> str:
    level = max(0, min(100, int(level)))
    try:
        if OS == "Darwin":
            subprocess.run(["osascript", "-e",
                            f"set volume output volume {level}"], check=True)
        elif OS == "Windows":
            import comtypes
            from pycaw.pycaw import AudioUtilities

            comtypes.CoInitialize()   # tools run off the main thread
            try:
                speakers = AudioUtilities.GetSpeakers()
                if hasattr(speakers, "EndpointVolume"):
                    # pycaw 2025+: GetSpeakers() returns an AudioDevice
                    # wrapper with the volume control built in.
                    vol = speakers.EndpointVolume
                else:
                    # older pycaw: a raw device that has to be activated
                    from ctypes import POINTER, cast

                    from comtypes import CLSCTX_ALL
                    from pycaw.pycaw import IAudioEndpointVolume

                    iface = speakers.Activate(IAudioEndpointVolume._iid_, CLSCTX_ALL, None)
                    vol = cast(iface, POINTER(IAudioEndpointVolume))
                vol.SetMasterVolumeLevelScalar(level / 100.0, None)
            finally:
                comtypes.CoUninitialize()
        else:
            subprocess.run(["amixer", "-D", "pulse", "sset", "Master",
                            f"{level}%"], check=True)
        return f"Volume at {level} percent."
    except Exception as e:
        return f"Couldn't change the volume: {e}"


def media_control(action: str) -> str:
    """play_pause | next | previous | volume_up | volume_down | mute"""
    keymap = {
        "play_pause": "playpause", "next": "nexttrack",
        "previous": "prevtrack", "volume_up": "volumeup",
        "volume_down": "volumedown", "mute": "volumemute",
    }
    key = keymap.get(action)
    if not key:
        return f"Unknown media action '{action}'."
    try:
        import pyautogui

        pyautogui.press(key)
        return f"{action.replace('_', ' ').title()}."
    except Exception as e:
        return f"Media key failed: {e}"


def lock_screen() -> str:
    try:
        if OS == "Windows":
            subprocess.run(["rundll32.exe", "user32.dll,LockWorkStation"])
        elif OS == "Darwin":
            subprocess.run(["pmset", "displaysleepnow"])
        else:
            subprocess.run(["loginctl", "lock-session"])
        return "Locked."
    except Exception as e:
        return f"Couldn't lock the screen: {e}"


# ======================================================================
# Eyes — screenshot, and actually looking at it
# ======================================================================
def _grab_screen() -> Path:
    import mss

    out = _cfg.data_dir / "screen.png"
    grabber = getattr(mss, "MSS", None) or mss.mss   # mss.mss is deprecated in 10.x
    with grabber() as sct:
        sct.shot(mon=-1, output=str(out))
    return out


def take_screenshot(save_to: str = "") -> str:
    shot = _grab_screen()
    if save_to:
        ok, why = path_is_allowed(_cfg, save_to)
        if not ok:
            return why
        shutil.copy(shot, Path(save_to).expanduser())
        return f"Screenshot saved to {save_to}."
    return f"Screenshot captured at {shot}."


def look_at_screen(question: str = "What is on the screen right now?") -> str:
    """Capture the screen and actually read it, with a model that can see."""
    try:
        from google.genai import types

        from core import gemini

        shot = _grab_screen()
        # Same failover chain as the brain: a busy model is skipped here too.
        resp, _model = gemini.shared(_cfg).generate(
            contents=[types.Part.from_bytes(data=shot.read_bytes(), mime_type="image/png"),
                      question],
            config=types.GenerateContentConfig(
                automatic_function_calling=types.AutomaticFunctionCallingConfig(disable=True),
                thinking_config=types.ThinkingConfig(thinking_level=types.ThinkingLevel.MINIMAL)),
            models=_cfg.screen_models)
        return resp.text or "Couldn't make anything out."
    except Exception as e:
        try:
            from core.gemini import short_error
            detail = short_error(e)
        except Exception:      # google-genai itself missing
            detail = str(e)
        return f"Couldn't read the screen: {detail}"


# ======================================================================
# Files
# ======================================================================
def list_files(folder: str, pattern: str = "*") -> str:
    ok, why = path_is_allowed(_cfg, folder)
    if not ok:
        return why
    p = Path(folder).expanduser()
    if not p.is_dir():
        return f"{p} isn't a folder."
    items = sorted(p.glob(pattern))[:200]
    if not items:
        return f"Nothing matching '{pattern}' in {p}."
    lines = []
    for i in items:
        try:
            size = f"{i.stat().st_size / 1024:.0f} KB" if i.is_file() else "folder"
        except OSError:
            size = "?"
        lines.append(f"{i.name}  ({size})")
    return f"{len(items)} item(s) in {p}:\n" + "\n".join(lines)


# Never worth walking: system and tool folders, huge and full of noise.
_SKIP_DIRS = {"appdata", "node_modules", "__pycache__", "site-packages", "$recycle.bin",
              "venv", ".venv", "windows", "program files", "program files (x86)"}
FIND_SECONDS = 3.0     # a search of the whole home folder took 14.8 s (2 Dec 2026)


def find_files(folder: str, name_contains: str, limit: int = 30) -> str:
    ok, why = path_is_allowed(_cfg, folder)
    if not ok:
        return why
    root = Path(folder).expanduser()
    needle = name_contains.lower()
    hits: list[str] = []
    deadline = time.monotonic() + FIND_SECONDS
    for dirpath, dirnames, filenames in os.walk(root):
        dirnames[:] = [d for d in dirnames
                       if not d.startswith(".") and d.lower() not in _SKIP_DIRS]
        for fn in filenames:
            if needle in fn.lower():
                hits.append(str(Path(dirpath) / fn))
                if len(hits) >= limit:
                    return "\n".join(hits) + f"\n(stopped at {limit})"
        if time.monotonic() > deadline:
            found = "\n".join(hits) + "\n" if hits else ""
            return (f"{found}(stopped after {FIND_SECONDS:g} s without searching everything "
                    f"under {root}: name a smaller folder, such as Documents)")
    return "\n".join(hits) if hits else f"No files matching '{name_contains}'."


def read_file(path: str, max_chars: int = 6000) -> str:
    ok, why = path_is_allowed(_cfg, path)
    if not ok:
        return why
    p = Path(path).expanduser()
    if not p.is_file():
        return f"{p} isn't a file."
    if p.suffix.lower() == ".docx":         # a zip of XML: read as text it's noise
        from skills.documents import read_document
        return read_document(str(p), max_chars)
    try:
        text = p.read_text(encoding="utf-8", errors="replace")
    except Exception as e:
        return f"Couldn't read it: {e}"
    return text[:max_chars] + ("\n...(truncated)" if len(text) > max_chars else "")


def write_file(path: str, content: str, append: bool = False) -> str:
    ok, why = path_is_allowed(_cfg, path)
    if not ok:
        return why
    p = Path(path).expanduser()
    p.parent.mkdir(parents=True, exist_ok=True)
    with open(p, "a" if append else "w", encoding="utf-8") as f:
        f.write(content)
    return f"{'Appended to' if append else 'Wrote'} {p}."


def move_file(source: str, destination: str) -> str:
    for t in (source, destination):
        ok, why = path_is_allowed(_cfg, t)
        if not ok:
            return why
    src, dst = Path(source).expanduser(), Path(destination).expanduser()
    if dst.is_dir():
        dst = dst / src.name
    dst.parent.mkdir(parents=True, exist_ok=True)
    shutil.move(str(src), str(dst))
    return f"Moved to {dst}."


def delete_file(path: str) -> str:
    ok, why = path_is_allowed(_cfg, path)
    if not ok:
        return why
    p = Path(path).expanduser()
    if not p.exists():
        return f"{p} doesn't exist."
    try:
        if p.is_dir():
            _remove_tree(p)
        else:
            _writable(p)
            p.unlink()
    except OSError as e:
        return f"Couldn't delete {p}: {e}"
    return f"Deleted {p}."


def _writable(path) -> None:
    """Clear the read-only flag, which Windows won't delete through."""
    import stat
    try:
        os.chmod(path, stat.S_IWRITE)
    except OSError:
        pass


def _remove_tree(p: Path) -> None:
    """shutil.rmtree that also removes read-only folders and files. OneDrive
    marks the folders it has synced read-only, and Windows then refuses to
    remove even an empty one ("Access is denied")."""
    def retry(func, path, _exc):
        _writable(path)
        func(path)
    if sys.version_info >= (3, 12):
        shutil.rmtree(p, onexc=retry)
    else:
        shutil.rmtree(p, onerror=retry)


# ======================================================================
# Shell
# ======================================================================
def run_shell(command: str, timeout: int = 60, purpose: str = "") -> str:
    # `purpose` is only read aloud by the confirmation prompt (jarvis.py).
    try:
        r = subprocess.run(command, shell=True, capture_output=True,
                           text=True, timeout=timeout)
        out = (r.stdout or "").strip()
        err = (r.stderr or "").strip()
        parts = [f"exit code {r.returncode}"]
        if out:
            parts.append(f"stdout:\n{out[:4000]}")
        if err:
            parts.append(f"stderr:\n{err[:2000]}")
        return "\n".join(parts)
    except subprocess.TimeoutExpired:
        return f"Command timed out after {timeout}s."
    except Exception as e:
        return f"Command failed: {e}"


def type_text(text: str) -> str:
    try:
        import pyautogui

        pyautogui.typewrite(text, interval=0.01)
        return f"Typed {len(text)} characters."
    except Exception as e:
        return f"Couldn't type that: {e}"


# ======================================================================
def register(reg) -> None:
    reg.add("open_app", "Launch an application by name (chrome, spotify, vscode, "
            "notepad, terminal, settings...).",
            obj({"name": s("Application name.")}, ["name"]), open_app)

    reg.add("close_app", "Close a whole program by name (one asking to save stays open), or one of your own pages. "
            "Only when the user asks for that program to be closed: closing the browser closes all their tabs.",
            obj({"name": s("Application or process name.")}, ["name"]), lambda name: close_app(name, reg.user_text or None))

    reg.add("open_url", "Open a website in the default browser.",
            obj({"url": s("URL or domain.")}, ["url"]), open_url)

    reg.add("system_status", "Battery, CPU, RAM and disk, in under a second. Use "
            "for 'how's my laptop', 'battery', 'how much memory'.",
            obj({"processes": boolean("Also list the busiest programs by CPU and "
                                      "memory. Only when asked which programs are "
                                      "using resources or why it's slow: takes "
                                      "about 5 seconds.")}),
            system_status)

    reg.add("set_volume", "Set system output volume, 0 to 100.",
            obj({"level": integer("0-100.")}, ["level"]), set_volume)

    reg.add("media_control", "Control whatever is playing.",
            obj({"action": s("What to do.", ["play_pause", "next", "previous",
                                             "volume_up", "volume_down", "mute"])},
                ["action"]), media_control)

    reg.add("lock_screen", "Lock the computer / put the display to sleep.",
            obj({}), lock_screen)

    reg.add("take_screenshot", "Capture the screen to a file.",
            obj({"save_to": s("Optional path to save it to.")}), take_screenshot)

    reg.add("look_at_screen", "Actually LOOK at what's on screen and answer a "
            "question about it. Use for 'what am I looking at', 'read this error', "
            "'summarise this page'. Not for putting something on the screen.",
            obj({"question": s("What to determine from the screen.")}),
            look_at_screen)

    reg.add("list_files", "List the contents of a folder.",
            obj({"folder": s("Folder path, e.g. ~/Downloads."),
                 "pattern": s("Optional glob, e.g. '*.pdf'.")}, ["folder"]),
            list_files)

    reg.add("find_files", "Search a folder tree for files whose name contains "
            "something.",
            obj({"folder": s("Where to start."),
                 "name_contains": s("Text in the filename."),
                 "limit": integer("Max results.")},
                ["folder", "name_contains"]), find_files)

    reg.add("read_file", "Read a text file's contents.",
            obj({"path": s("File path."),
                 "max_chars": integer("Cap on characters returned.")}, ["path"]),
            read_file)

    reg.add("write_file", "Create or overwrite a text file.",
            obj({"path": s("File path."), "content": s("What to write."),
                 "append": boolean("Append instead of overwrite.")},
                ["path", "content"]), write_file)

    reg.add("move_file", "Move or rename a file.",
            obj({"source": s("Current path."),
                 "destination": s("New path or folder.")},
                ["source", "destination"]), move_file)

    reg.add("delete_file", "Permanently delete a file or folder. Destructive.",
            obj({"path": s("What to delete.")}, ["path"]), delete_file)

    reg.add("run_shell", "Run a shell/terminal command on this machine and return "
            "its output. Powerful — use when no other tool fits. The user is "
            "asked out loud before it runs, using `purpose`.",
            obj({"command": s("The command line."),
                 "purpose": s("What the command will do, as a short phrase "
                              "starting with a verb, e.g. 'list the files in "
                              "Downloads'. Read aloud when asking permission."),
                 "timeout": integer("Seconds before giving up.")}, ["command", "purpose"]),
            run_shell)

    reg.add("type_text", "Type text into whatever window is focused.",
            obj({"text": s("The text to type.")}, ["text"]), type_text)
