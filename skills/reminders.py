"""Reminders, timers and alarms. The background watcher lives in jarvis.py."""

from __future__ import annotations

import time
from datetime import datetime

from skills.registry import integer, num, obj, s


def register(reg) -> None:
    mem = reg.memory

    def set_reminder(text: str, minutes_from_now: float = 0,
                     at_iso: str = "") -> str:
        if at_iso:
            try:
                due = datetime.fromisoformat(at_iso.strip()).timestamp()
            except ValueError:
                return ("I couldn't parse that time. Give it to me as "
                        "YYYY-MM-DDTHH:MM, or use minutes_from_now.")
        elif minutes_from_now and minutes_from_now > 0:
            due = time.time() + minutes_from_now * 60
        else:
            return "I need either minutes_from_now or an at_iso timestamp."

        if due <= time.time():
            return "That time has already passed."
        mem.add_reminder(text.strip(), due)
        when = datetime.fromtimestamp(due)
        return f"Reminder set for {when.strftime('%A %d %B at %I:%M %p')}: {text}"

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
            "event in the calendar) use reminder_minutes on update_calendar_event.",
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
