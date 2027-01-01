"""Greetings that fit the moment (Phase 6).

The code decides whether a greeting is due and why; the words come from the
model, as the opening of the reply it was writing anyway, so a greeting adds
no wait. The reasons: the first conversation of the day (with the part of
the day), back after a long gap, the user's birthday, and a late night (once
a night). At start-up JARVIS says a line of its own instead (startup_line):
nothing is waiting on the model then, and the first reply doesn't greet
again. The last few openings are remembered (Memory's state table), so the
model is told not to reuse them and start-up lines don't repeat.

A day starts at 4 am here: a conversation at 1 am belongs to the night
before, so "good morning" waits for the morning.
"""

from __future__ import annotations

import json
import random
import re
from datetime import datetime, timedelta

DAY_STARTS_AT = 4        # hour: before it, it's still the previous night
RECENT_KEPT = 6          # openings remembered so they aren't reused

# Said by JARVIS itself at start-up. {addr} is how it addresses the user;
# {days} the gap, {part} the part of the day. Our own lines, never the films'.
STARTUP_LINES = {
    "morning": ("Good morning, {addr}. All systems are up.",
                "Morning, {addr}. Ready when you are.",
                "Good morning, {addr}. Everything's online and waiting."),
    "afternoon": ("Good afternoon, {addr}. Systems are online.",
                  "Afternoon, {addr}. At your service.",
                  "Good afternoon, {addr}. Everything's running."),
    "evening": ("Good evening, {addr}. Systems are online.",
                "Evening, {addr}. What are we working on?",
                "Good evening, {addr}. All systems ready."),
    "night": ("Working late, {addr}? I'm ready when you are.",
              "Still up, {addr}. Systems are online.",
              "The midnight shift, {addr}? All systems ready."),
    "back": ("Welcome back, {addr}. It's been {days} days.",
             "Good to have you back, {addr}. {days} days, by my count."),
    "birthday": ("Good {part}, {addr}, and happy birthday.",
                 "Happy birthday, {addr}. All systems online, and at your service."),
    "again": ("Systems online, {addr}.", "Back online, {addr}.", "Online and ready, {addr}."),
}

BRIEFING_OFFER = " Shall I brief you?"      # once a day, in the morning (skills/briefing.py)


def part_of_day(now: datetime) -> str:
    h = now.hour
    if DAY_STARTS_AT <= h < 12:
        return "morning"
    if 12 <= h < 17:
        return "afternoon"
    if 17 <= h < 22:
        return "evening"
    return "night"


def day_key(now: datetime) -> str:
    """The date a moment belongs to, the day starting at DAY_STARTS_AT."""
    return (now - timedelta(hours=DAY_STARTS_AT)).strftime("%Y-%m-%d")


def _is_birthday(cfg, now: datetime) -> bool:
    raw = str(cfg.get("user.birthday", "") or "").strip()
    # "MM-DD", the year before or after it or not at all; "21-02" can only be the day first.
    numbers = [int(n) for n in re.findall(r"\d+", raw) if len(n) <= 2]
    if len(numbers) != 2:
        return False
    month, date = numbers if numbers[0] <= 12 else numbers[::-1]
    day = now - timedelta(hours=DAY_STARTS_AT)
    return (month, date) == (day.month, day.day)


def _recent(memory) -> list[str]:
    try:
        return list(json.loads(memory.get_state("recent_greetings") or "[]"))
    except (ValueError, TypeError):
        return []


def due(memory, cfg, now: datetime | None = None, last_seen: float | None = None) -> dict:
    """Why a greeting is due now, or {} when none is. Keys: first_today,
    part, back_days, birthday, late. `last_seen` is when the user last
    spoke (epoch seconds), else read from the conversation log; call it
    before the current message is logged."""
    if not cfg.get("greetings.enabled", True):
        return {}
    now = now or datetime.now()
    if last_seen is None:
        last_seen = memory.last_user_turn()
    today = day_key(now)
    reasons: dict = {}
    if memory.get_state("greeted_day") != today:
        reasons["first_today"] = True
        if last_seen:
            gap = (now - datetime.fromtimestamp(last_seen)).total_seconds() / 86400
            if gap >= float(cfg.get("greetings.long_gap_days", 3)):
                reasons["back_days"] = int(gap)
    if _is_birthday(cfg, now) and memory.get_state("birthday_greeted") != today:
        reasons["birthday"] = True
    if (reasons.get("first_today") and part_of_day(now) == "morning" and cfg.skill_enabled("briefing")
            and cfg.get("briefing.offer", True) and memory.get_state("briefed_day") != today):
        reasons["briefing"] = True
    if (now.hour >= 23 or now.hour < DAY_STARTS_AT) and memory.get_state("late_noted") != today:
        reasons["late"] = True
    if reasons:
        reasons["part"] = part_of_day(now)
    return reasons


def prompt_line(reasons: dict, memory, user: str) -> str:
    """The system prompt's instruction for a due greeting ('' if none)."""
    if not reasons:
        return ""
    bits = []
    if reasons.get("back_days"):
        bits.append(f"{user} is back after {reasons['back_days']} days without talking to you")
    elif reasons.get("first_today"):
        bits.append(f"this is {user}'s first conversation with you today")
    if reasons.get("birthday"):
        bits.append(f"it's {user}'s birthday")
    part = reasons.get("part", "")
    when = {"night": "late at night"}.get(part, f"the {part}") if part else ""
    if reasons.get("late") and not reasons.get("first_today"):
        bits.append("it's getting late")
    line = "Greeting due: " + ", and ".join(bits or ["it's late"])
    if when:
        line += f". It's {when} here"
    line += (". Open this reply with a brief greeting that fits (a few words, in the "
             "reply language), then answer. If the request is urgent, keep it to two words.")
    if reasons.get("briefing"):
        line += (" End it by asking if they'd like their morning briefing, unless that's what this "
                 "request is (a good morning by itself is): then call morning_briefing.")
    if part == "night":
        line += " Never \"good night\": that's a goodbye."
    recent = _recent(memory)
    if recent:
        line += " Don't open with any of these, used lately: " + "; ".join(
            f'"{r}"' for r in recent[-RECENT_KEPT:]) + "."
    return line


def _opening(reply: str) -> str:
    """The first sentence of a reply, as it's remembered."""
    first = re.split(r"(?<=[.!?।])\s+", (reply or "").strip(), maxsplit=1)[0]
    return first[:80]


def record(memory, reasons: dict, reply: str, now: datetime | None = None) -> None:
    """A greeting was said (start-up line or a reply that opened with one):
    mark today greeted and remember the opening."""
    if not reasons:
        return
    now = now or datetime.now()
    today = day_key(now)
    memory.set_state("greeted_day", today)
    if reasons.get("briefing"):             # offered, or given: once a day
        memory.set_state("briefed_day", today)
    if reasons.get("birthday"):
        memory.set_state("birthday_greeted", today)
    if reasons.get("late") or part_of_day(now) == "night":
        memory.set_state("late_noted", today)
    opening = _opening(reply)
    if opening:
        recent = [r for r in _recent(memory) if r != opening] + [opening]
        memory.set_state("recent_greetings", json.dumps(recent[-RECENT_KEPT:]))


def startup_line(memory, cfg, now: datetime | None = None, rng=random) -> tuple[str, dict]:
    """JARVIS's own line at start-up, and the reasons it covers (to record).
    A restart later in a day already greeted gets a plain 'Systems online'."""
    now = now or datetime.now()
    reasons = due(memory, cfg, now)
    if reasons.get("birthday"):
        pool = STARTUP_LINES["birthday"]
    elif reasons.get("back_days"):
        pool = STARTUP_LINES["back"]
    elif reasons.get("first_today") or reasons.get("late"):
        pool = STARTUP_LINES[part_of_day(now)]
    else:
        pool = STARTUP_LINES["again"]
        reasons = {"again": True}
    recent = set(_recent(memory))
    fill = dict(addr=cfg.address(), days=reasons.get("back_days", ""), part=part_of_day(now))
    lines = [p.format(**fill) for p in pool]
    fresh = [line for line in lines if line not in recent] or lines
    return rng.choice(fresh) + (BRIEFING_OFFER if reasons.get("briefing") else ""), reasons
