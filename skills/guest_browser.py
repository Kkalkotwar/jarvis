"""A browser window for guests (Phase 11).

Somebody else may open a website or YouTube, but never the owner's browser:
that one is signed in to their mail. So it's a guest window of Chrome or Edge,
with no history and no accounts, or an empty profile of its own where guest
windows are switched off. If neither browser is there, nothing opens.
"""
from __future__ import annotations

import os
import re
import subprocess
from pathlib import Path
from urllib.parse import quote_plus

from core.guests import safe_address
from skills.registry import obj, s

_BROWSERS = {"chrome": ("Google/Chrome/Application/chrome.exe", r"Google\Chrome"),
             "edge": ("Microsoft/Edge/Application/msedge.exe", r"Microsoft\Edge")}
_SITES = {"youtube": "https://www.youtube.com", "google": "https://www.google.com",
          "wikipedia": "https://www.wikipedia.org", "gmail": "https://gmail.com",
          "cricbuzz": "https://www.cricbuzz.com", "instagram": "https://www.instagram.com",
          "facebook": "https://www.facebook.com", "netflix": "https://www.netflix.com",
          "amazon": "https://www.amazon.in", "flipkart": "https://www.flipkart.com",
          "google maps": "https://www.google.com/maps", "whatsapp": "https://web.whatsapp.com"}
_profile = Path("data/guest_browser")


def _found() -> dict[str, str]:
    """The browsers installed here: name -> program."""
    found = {}
    for name, (program, _key) in _BROWSERS.items():
        for var in ("ProgramFiles", "ProgramFiles(x86)", "LOCALAPPDATA"):
            path = Path(os.environ.get(var) or "?") / program
            if path.exists():
                found[name] = str(path)
                break
    return found


def _guest_allowed(browser: str) -> bool:
    """A company can switch guest windows off; Chrome then opens a normal
    one, signed in, instead."""
    try:
        import winreg
    except ImportError:
        return True
    for root in (winreg.HKEY_LOCAL_MACHINE, winreg.HKEY_CURRENT_USER):
        try:
            with winreg.OpenKey(root, rf"SOFTWARE\Policies\{_BROWSERS[browser][1]}") as key:
                if winreg.QueryValueEx(key, "BrowserGuestModeEnabled")[0] == 0:
                    return False
        except OSError:
            pass
    return True


def _start(command: list[str]) -> None:
    subprocess.Popen(command, stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)


def _open(url: str) -> bool:
    for name, program in _found().items():
        own = (["--guest"] if _guest_allowed(name) else
               [f"--user-data-dir={_profile.resolve() / name}", "--no-first-run", "--no-default-browser-check"])
        try:
            _start([program, *own, "--new-window", url])
            return True
        except OSError as e:
            print(f"   [guest window] {name}: {e}")
    return False


def guest_open(site: str = "", search: str = "", on: str = "web") -> str:
    site, search = site.strip(), search.strip()
    known = _SITES.get(re.sub(r"\.com$|^www\.", "", site.lower())) if "." not in site else None
    if site.lower() == "youtube" and search:
        on = "youtube"
    if search or (site and not known and re.fullmatch(r"[\w' &-]+", site) and site.lower() != "localhost"):
        words = quote_plus(search or site)
        url = (f"https://www.youtube.com/results?search_query={words}" if on == "youtube"
               else f"https://www.google.com/search?q={words}")
    elif site:
        url = known or safe_address(site)
        if url is None:
            return "Not allowed: only pages on the internet, nothing on this laptop or its network."
    else:
        return "Nothing to open yet: ask which website, or what to look for."
    if _open(url):
        return f"Opened {search or site} in a guest window."
    return "Couldn't open it: a guest window needs Chrome or Edge, and neither would start."


def register(reg) -> None:
    global _profile
    _profile = reg.cfg.data_dir / "guest_browser"
    reg.add("guest_open", "Open a website or a YouTube search in a separate, empty browser window. Use for "
            "'open YouTube', 'play some song', 'open cricbuzz', 'search the web for cafes and show me'.",
            obj({"site": s("The website's name or address."),
                 "search": s("What to search for."),
                 "on": s("Where to search.", enum=["web", "youtube"])}), guest_open)
