"""The morning briefing: weather, today's meetings, reminders, tasks due,
unread email and builds finished overnight, collected at the same time and
told in about 100 words.

The tool only collects: the model that asked for it says it, in the reply it
was going to write anyway, so a briefing costs one ordinary request. Every
source gets WAIT seconds; one that's slow or can't be read is named, never
passed off as empty. Only the owner's voice gets more than the weather
(registry.is_owner, set by jarvis.py)."""

from __future__ import annotations

import re
import threading
import time
from datetime import datetime, timedelta

from core.cache import REFRESH, looks_failed
from core.greeting import day_key
from skills.registry import obj

WAIT = 3.0                  # seconds, for all of them together
HOW = ("Tell {user} this aloud as a briefing, about 100 words at most: what matters most first, "
       "in natural sentences, only what's here, no guesses. Leave out what's empty, or say it in a few "
       "words. If something couldn't be read, always end by saying so, once.")


class _SignIn(Exception):
    pass


_ASKED = re.compile(
    r"\bbrief me\b(?! (?:on|about)\b(?! (?:my day|today)))|"
    r"\b(?:give|read|tell|start|do|have|hear|want|get)\b.{0,20}\b(?:my|the|a|morning|daily) briefing\b|"
    r"^\W*(?:my |the )?(?:morning |daily )?briefing(?: please)?\W*$|"
    r"\b(?:what's|what is|how's|how is) my (?:day|morning) (?:like|look\w*)|"
    r"\bwhat (?:does|will) my day look like\b|\bcatch me up\b(?! (?:on|about|with)\b)", re.I)
_GOOD_MORNING = re.compile(r"^\W*(?:(?:hey|hi|hello)\W+)?(?:good )?morning(?:\W+(?:hey )?\w+)?\W*$", re.I)


def asked_for(text: str, morning: bool) -> bool:
    """Whether this asks for the briefing. Decided here because the model,
    told "Brief me", said "Let's see what's on the ledger" and looked nothing
    up (29 Dec). `morning`: it's morning and today's hasn't been offered or
    given, so a "good morning" by itself counts too."""
    text = (text or "").replace("’", "'")
    return bool(_ASKED.search(text) or (morning and _GOOD_MORNING.match(text)))


def mark_given(memory, now: datetime | None = None) -> None:
    """Offered or given today: not offered again (core/greeting.py)."""
    memory.set_state("briefed_day", day_key(now or datetime.now()))


def _gather(sources: dict, seconds: float) -> tuple[dict, dict]:
    """Run them all at once. (what they gave, what went wrong with the rest)"""
    got, wrong = {}, {name: "too slow" for name in sources}

    def run(name, fetch) -> None:
        try:
            got[name] = fetch()
            wrong.pop(name, None)
        except Exception as e:
            signed_out = isinstance(e, _SignIn) or type(e).__name__ == "NotSignedIn"
            wrong[name] = "sign in" if signed_out else "failed"

    workers = [threading.Thread(target=run, args=item, daemon=True, name=f"briefing-{item[0]}")
               for item in sources.items()]
    until = time.monotonic() + seconds
    for w in workers:
        w.start()
    for w in workers:
        w.join(max(0.0, until - time.monotonic()))
    return dict(got), dict(wrong)


def register(reg) -> None:
    mem = reg.memory

    def look(name: str, args: dict) -> str:
        """A lookup tool's result, a recent one if the cache has it."""
        handler = reg.get(name)["handler"]
        kept = reg.cache.recent(name, args, handler) if reg.cache is not None else None
        out = kept[0] if kept else str(handler(**args))
        if "--google-signin" in out:
            raise _SignIn
        if looks_failed(out):
            raise RuntimeError(name)
        if not kept and reg.cache is not None:
            reg.cache.keep(name, args, handler, out)
        return out[:700]

    def meetings() -> str:
        out = look(*REFRESH[1])
        return "none" if out.startswith("Nothing on the calendar") else out

    def reminders() -> str:
        today = datetime.now().strftime("%a %d %b")
        return "; ".join(f"{r['due'].split(', ')[-1]} {r['text']}" for r in mem.pending_reminders()
                         if r["due"].startswith(today))[:400]

    def tasks() -> str:
        from skills import google_services
        today = f"{datetime.now():%Y-%m-%d}"
        due = [t for t in google_services._tasks() if not t["done"] and t["due"] and t["due"] <= today]
        return "; ".join(t["title"] + (" (overdue)" if t["due"] < today else "") for t in due[:6])[:400]

    def email() -> str:
        from skills import google_services
        return "; ".join(f"{m['from']}: {m['subject']}"[:120]
                         for m in google_services._messages("is:unread in:inbox", 3)[:3])

    def builds() -> str:
        from skills import claude_code
        since = (datetime.now() - timedelta(days=1)).replace(hour=18, minute=0).timestamp()
        return "; ".join(f"{j['name']} ({'finished' if j['status'] == 'done' else 'did not finish'})"
                         for j in list(claude_code._jobs.values())
                         if (j.get("finished") or 0) >= since)[:300]

    def morning_briefing() -> str:
        how = HOW.format(user=reg.cfg.user_name)
        now = f"{datetime.now():%A %d %B, %H:%M}"
        if not reg.is_owner():
            got, _wrong = _gather({"weather": lambda: look(*REFRESH[0])}, WAIT)
            return (f"Only the weather can be told: this wasn't clearly {reg.cfg.owner_address}'s voice, and the "
                    f"rest is private. Say so politely, and that {reg.cfg.owner_address} can ask again in a "
                    f"longer sentence.\nWeather: {got.get('weather', 'could not be read')}")
        mark_given(mem)
        # (what it's called when it can't be read, its heading, how to get it)
        parts = [("the weather", "Weather", lambda: look(*REFRESH[0])),
                 ("reminders", "Reminders", reminders)]
        if "google" in reg.loaded:
            parts[1:1] = [("calendar", "Meetings", meetings)]
            parts += [("email", "Unread email", email), ("tasks", "Tasks due", tasks)]
        if "claude_code" in reg.loaded:
            parts.append(("builds", "Builds finished since yesterday evening", builds))
        got, wrong = _gather({name: fetch for name, _h, fetch in parts}, WAIT)
        lines = [how, f"Now: {now}."]
        lines += [f"{heading}: {got[name] or 'none'}" for name, heading, _f in parts if name in got]
        reg.show("list", {"title": "Today", "items": [{"when": heading, "text": got[name]} for name, heading, _f in parts if got.get(name)]})
        signed_out = [n for n in ("calendar", "email", "tasks") if wrong.get(n) == "sign in"]
        if signed_out:
            names = " and ".join(filter(None, [", ".join(signed_out[:-1]), signed_out[-1]]))
            lines.append(f"Couldn't read the {names}: the Google sign-in has to be renewed.")
        others = [n for n in wrong if n not in signed_out]
        if others:
            lines.append(f"Couldn't read just now: {', '.join(others)}.")
        return "\n".join(lines)

    reg.add("morning_briefing",
            "The user's day in one go: weather, today's meetings, reminders, tasks due, unread email and "
            "finished builds. Use for 'brief me', 'what's my day like', 'catch me up', a 'good morning' "
            "said by itself, and a yes to your offer of a briefing. Call it alone: it looks everything up.",
            obj({}), morning_briefing)
