"""What the open window shows beside the brain when nothing is running (Phase 14):
the weather, what's in the calendar, reminders, the last things asked, the battery.

Only what JARVIS knows already: the results the cache keeps fresh in the background
(core/cache.py) and its own database. It never looks anything up, and what isn't
known isn't there: no empty boxes, no made-up numbers. The page: ui/jarvis/home.js."""
from __future__ import annotations

import re
from datetime import datetime, timedelta

from core import panels

OPEN_TO_ALL = ("weather", "battery")        # the rest is gone while somebody else is about
ITEMS, ASKED, SOON = 6, 3, timedelta(days=7)


def battery() -> dict | None:
    import psutil

    now = psutil.sensors_battery()
    return {"percent": round(now.percent), "plugged": bool(now.power_plugged)} if now else None


def _known(cache, registry, tool: str, args: dict) -> tuple[str, dict | None] | None:
    """(the words, the panel's data) of a lookup that's still fresh, or None."""
    found = registry.get(tool)
    if not found or cache is None:
        return None
    text = cache.recent(tool, args, found["handler"])
    kept = registry.kept(cache.lookup(tool, args, found["handler"])) if text else []
    return (text[0], panels.panel(*kept[0][:2]) if kept else None) if text else None


def view(cache, registry, memory, private: bool = True) -> dict:
    out: dict = {}
    if (sky := _known(cache, registry, "get_weather", {"location": ""})) and sky[1]:
        out["weather"] = sky[1]
    if power := battery():
        out["battery"] = power
    if not private:
        return out
    if day := _known(cache, registry, "get_calendar_events", {"days_ahead": 1, "query": ""}):
        if day[1]:
            out["today"] = day[1]["items"][:ITEMS]
        elif day[0].startswith("Nothing on the calendar"):
            out["today"] = []
    if soon := memory.pending_reminders(before=(datetime.now() + SOON).timestamp()):
        out["reminders"] = [{"when": r["due"], "text": panels._cut(r["text"], 140)} for r in soon[:ITEMS]]
    asked: dict[str, str] = {}
    for words in memory.last_said(12):          # "Yes." and "Stop." aren't questions
        plain = re.sub(r"\W+", " ", words).strip().lower()
        if len(plain.split()) >= 2:
            asked.setdefault(plain, panels._cut(words, 90))
    if asked:
        out["asked"] = list(asked.values())[:ASKED]
    return out
