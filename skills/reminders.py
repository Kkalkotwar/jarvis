"""Reminders, timers and alarms. The background watcher lives in jarvis.py."""

from __future__ import annotations

import re
import time
from datetime import datetime

from skills.registry import integer, num, obj, s

_now = datetime.now
_HOURS = "one two three four five six seven eight nine ten eleven twelve".split()
_CLOCK = re.compile(r"(?P<at>\bat )?\b(?P<h>1[0-2]|[1-9]|" + "|".join(_HOURS) + r")(?:[:.](?P<m>[0-5]\d))?(?: ?o'?clock)?"
                    r"(?: ?(?P<half>[ap])\.?m\b| (?:in the |at |this |to)(?P<part>morning|afternoon|evening|night))?", re.I)
_AROUND = re.compile(r"\b(?:before|after|earlier|later|prior|until|till|between|past|quarter|half|noon|midnight|(?:five|ten|twenty) to)\b", re.I)


def _clock_said(text: str) -> list[tuple[int, int, str]]:
    """The clock times named: (hour 1-12, minute, "a", "p" or ""). Only what is
    surely one ("six pm", "at 9:30"), and none beside "ten minutes before"."""
    text = (text or "").replace("p. m", "pm").replace("a. m", "am")
    if _AROUND.search(text):
        return []
    found = []
    for m in _CLOCK.finditer(text):
        half = (m["half"] or "").lower() or {"morning": "a", "afternoon": "p", "evening": "p", "tonight": "p"}.get((m["part"] or "").lower(), "")
        if not half and not m["part"] and not (m["at"] and m["m"]):
            continue                    # "ten minutes", "two things"
        hour = m["h"].lower()
        found.append((int(hour) if hour.isdigit() else _HOURS.index(hour) + 1, int(m["m"] or 0), half))
    return found


def _wrong_time(due: datetime, text: str) -> bool:
    """The user named a clock time and this isn't it. 31 Dec: "at six pm" came
    as 600 minutes from now, 6 am, and JARVIS said "set for six p.m."."""
    said = _clock_said(text)
    return bool(said) and not any((due.hour % 12 or 12) == h and due.minute == m and half in ("", "ap"[due.hour >= 12])
                                  for h, m, half in said)


def register(reg) -> None:
    mem = reg.memory
    refused = [""]              # the request a wrong time was sent back for: once each

    def set_reminder(text: str, minutes_from_now: float = 0,
                     at_iso: str = "") -> str:
        if at_iso:
            try:
                due = datetime.fromisoformat(at_iso.strip()).timestamp()
            except ValueError:
                return ("I couldn't parse that time. Give it to me as "
                        "YYYY-MM-DDTHH:MM, or use minutes_from_now.")
        elif minutes_from_now and minutes_from_now > 0:
            due = _now().timestamp() + minutes_from_now * 60
        else:
            return "I need either minutes_from_now or an at_iso timestamp."

        if due <= _now().timestamp():
            return "That time has already passed."
        when = datetime.fromtimestamp(due)
        said = getattr(reg, "user_text", "") or ""
        if said != refused[0] and _wrong_time(when, said):
            refused[0] = said
            return (f"NOT set: that would be {when.strftime('%A at %I:%M %p')}, not the time the user said. It's "
                    f"{_now().strftime('%A %d %B %Y, %I:%M %p')} now. Call it again with at_iso: the time they said, on "
                    "the next day it comes round if today's has passed (and say which day).")
        mem.add_reminder(text.strip(), due)
        return (f"Reminder set for {when.strftime('%A %d %B at %I:%M %p')}: {text}. "
                "Say in one short sentence what it's for and the time.")

    def list_reminders() -> str:
        rows = mem.pending_reminders()
        if not rows:
            return "Nothing pending."
        reg.show("list", {"title": "Reminders", "items": [{"when": r["due"], "text": r["text"]} for r in rows]})
        return "\n".join(f"#{r['id']} — {r['due']} — {r['text']}" for r in rows)

    def cancel_reminder(reminder_id: int) -> str:
        mem.complete_reminder(int(reminder_id))
        return f"Cancelled reminder #{reminder_id}."

    def current_time(zone: str = "") -> str:
        if not zone:
            return datetime.now().strftime("%A, %d %B %Y, %I:%M %p")
        try:
            from zoneinfo import ZoneInfo   # Windows needs the tzdata package

            there = datetime.now(ZoneInfo(zone.strip()))
            return f"{zone.strip()}: {there.strftime('%A, %d %B %Y, %I:%M %p')}"
        except Exception:
            return (f"'{zone}' isn't a time zone I know. Use an IANA name such "
                    f"as 'Asia/Tokyo' or 'America/New_York'.")

    reg.add("set_reminder", "Set a reminder or timer. JARVIS will speak it aloud "
            "when it's due, even mid-conversation. Not a Google Calendar notification: "
            "for an event's reminder ('remind me 15 minutes before the meeting' about an "
            "event in the calendar) use reminder_minutes on update_calendar_event. A clock "
            "time ('at six pm') goes in at_iso; minutes_from_now is only for 'in 20 minutes'.",
            obj({"text": s("Just the thing to remember, e.g. 'stretch' or 'call "
                           "the bank'. It's spoken as 'Reminder, <how you "
                           "address them>: <text>', so no greeting or name."),
                 "minutes_from_now": num("Fire this many minutes from now."),
                 "at_iso": s("Or an exact local time, YYYY-MM-DDTHH:MM.")},
                ["text"]), set_reminder)

    reg.add("list_reminders", "Show all pending reminders.", obj({}),
            list_reminders)

    reg.add("cancel_reminder", "Cancel a pending reminder by its id.",
            obj({"reminder_id": integer("The id from list_reminders.")},
                ["reminder_id"]), cancel_reminder)

    reg.add("current_time", "The current date and time in a city the user names "
            "('what time is it in Tokyo'). Their own local time is already in "
            "your context: answer that directly, without calling this.",
            obj({"zone": s("Blank for the user's own local time. For another city, "
                           "its IANA time zone, e.g. 'Asia/Tokyo' or 'Europe/London'.")}),
            current_time)
