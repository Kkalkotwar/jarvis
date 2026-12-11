"""Google apps with no sign-in (Phase 7): open the right Google app in the
browser with everything already filled in — a Gmail draft, a Calendar event,
directions, a YouTube search — through Google's own documented links
(Maps URLs, Calendar's event template, Gmail's compose view). The user
finishes the step there, so nothing is sent or saved without them.

For JARVIS to act inside the user's Google account itself (read mail, add
events, write a Google Doc), skills/google_services.py needs the one-time
sign-in (python jarvis.py --google-signin).
"""

from __future__ import annotations

import datetime as dt
import webbrowser
from urllib.parse import quote, quote_plus, urlencode

from core.config import Config
from skills.registry import obj, s

_cfg = Config()

APPS = ("gmail_compose", "gmail_search", "calendar_event", "calendar_day", "maps_search",
        "maps_directions", "youtube", "drive_search", "new_doc", "new_sheet", "new_slides",
        "new_form", "meet", "translate", "keep", "news")

MODES = {"car": "driving", "drive": "driving", "driving": "driving", "walk": "walking",
         "walking": "walking", "bike": "two-wheeler", "motorbike": "two-wheeler",
         "scooter": "two-wheeler", "two-wheeler": "two-wheeler", "bicycle": "bicycling",
         "cycle": "bicycling", "bicycling": "bicycling", "transit": "transit",
         "train": "transit", "bus": "transit"}

LANGS = {"hindi": "hi", "marathi": "mr", "english": "en", "french": "fr", "german": "de",
         "spanish": "es", "japanese": "ja", "chinese": "zh-CN", "arabic": "ar", "tamil": "ta",
         "telugu": "te", "kannada": "kn", "gujarati": "gu", "bengali": "bn", "urdu": "ur",
         "punjabi": "pa", "malayalam": "ml", "russian": "ru", "italian": "it", "korean": "ko"}


def _when(text: str) -> dt.datetime | None:
    try:
        return dt.datetime.fromisoformat((text or "").strip())
    except ValueError:
        return None


def link(app: str, query: str = "", to: str = "", subject: str = "", body: str = "",
         start: str = "", end: str = "", location: str = "", origin: str = "",
         destination: str = "", mode: str = "", language: str = "") -> tuple[str, str]:
    """(url, what it opens), or ("", why not)."""
    app = (app or "").strip().lower().replace("-", "_").replace(" ", "_")
    if app == "gmail_compose":
        params = {"view": "cm", "fs": "1", "to": to, "su": subject, "body": body}
        return ("https://mail.google.com/mail/?" + urlencode({k: v for k, v in params.items() if v}),
                f"a Gmail draft{' to ' + to if to else ''}{' about ' + subject if subject else ''}")
    if app == "gmail_search":
        return f"https://mail.google.com/mail/u/0/#search/{quote(query)}", f"Gmail searched for {query}"
    if app == "calendar_event":
        begin = _when(start)
        if begin is None:
            return "", "A calendar event needs a start time (YYYY-MM-DDTHH:MM)."
        finish = _when(end) or begin + dt.timedelta(hours=1)
        params = {"action": "TEMPLATE", "text": subject or query or "Event",
                  "dates": f"{begin:%Y%m%dT%H%M%S}/{finish:%Y%m%dT%H%M%S}",
                  "details": body, "location": location,
                  "ctz": _cfg.get("user.timezone", "")}
        return ("https://calendar.google.com/calendar/render?"
                + urlencode({k: v for k, v in params.items() if v}),
                f"a new Calendar event, {params['text']}, at {begin:%H:%M on %d %b}, ready to save")
    if app == "calendar_day":
        day = _when(start) or dt.datetime.now()
        return (f"https://calendar.google.com/calendar/r/day/{day.year}/{day.month}/{day.day}",
                f"Google Calendar on {day:%d %b}")
    if app == "maps_search":
        return (f"https://www.google.com/maps/search/?api=1&query={quote_plus(query)}",
                f"Google Maps searched for {query}")
    if app == "maps_directions":
        params = {"api": "1", "origin": origin or _cfg.get("user.location", ""),
                  "destination": destination or query,
                  "travelmode": MODES.get((mode or "").lower(), "driving")}
        return ("https://www.google.com/maps/dir/?" + urlencode({k: v for k, v in params.items() if v}),
                f"Google Maps directions to {params['destination']} ({params['travelmode']})")
    if app == "youtube":
        return (f"https://www.youtube.com/results?search_query={quote_plus(query)}",
                f"YouTube searched for {query}")
    if app == "drive_search":
        return f"https://drive.google.com/drive/search?q={quote_plus(query)}", f"Drive searched for {query}"
    if app in ("new_doc", "new_sheet", "new_slides", "new_form"):
        kind = {"new_doc": "docs", "new_sheet": "sheets", "new_slides": "slides", "new_form": "forms"}[app]
        return f"https://{kind}.new", f"a new, empty Google {kind[:-1].title()}"
    if app == "meet":
        return "https://meet.new", "a new Google Meet call (its link appears in the browser)"
    if app == "translate":
        target = LANGS.get((language or "").strip().lower(), (language or "en").strip())
        return (f"https://translate.google.com/?sl=auto&tl={quote(target)}&text={quote(query)}&op=translate",
                f"Google Translate into {language or 'English'}")
    if app == "keep":
        return "https://keep.new", "a new Google Keep note"
    if app == "news":
        return f"https://news.google.com/search?q={quote_plus(query)}", f"Google News for {query}"
    return "", f"Unknown app '{app}'. One of: {', '.join(APPS)}."


def open_google(app: str, query: str = "", to: str = "", subject: str = "", body: str = "",
                start: str = "", end: str = "", location: str = "", origin: str = "",
                destination: str = "", mode: str = "", language: str = "") -> str:
    url, what = link(app, query, to, subject, body, start, end, location, origin,
                     destination, mode, language)
    if not url:
        return what
    try:
        webbrowser.open(url, new=2)
    except Exception as e:
        return f"Couldn't open the browser: {e}"
    finish = {"gmail_compose": " The user reviews it and presses Send themselves; nothing was sent.",
              "calendar_event": " The user presses Save themselves; it isn't saved yet."}.get(app, "")
    return f"Opened {what} in the browser.{finish}"


def register(reg) -> None:
    reg.add("open_google",
            "Open a Google app in the browser, already filled in, with no sign-in needed: "
            "gmail_compose (a draft: to, subject, body), gmail_search, calendar_event (a NEW "
            "event's form for the user to save: subject, start YYYY-MM-DDTHH:MM, end, location, "
            "body; never to show an event that exists), calendar_day (shows one day of the "
            "calendar: start = that day, YYYY-MM-DD; blank = today), maps_search ('petrol "
            "pumps near Jalna'), maps_directions (origin, destination, mode: car, bike, walk, "
            "bicycle, transit), youtube, drive_search, new_doc, new_sheet, new_slides, new_form, "
            "meet, translate (query, language), keep, news. The user finishes the step "
            "themselves (pressing Send or Save). Write an email as the user would, in their own "
            "first-person voice and signed with their name: never 'Sir' (that's only how you "
            "address them). When Google is signed in, prefer the tools that act directly "
            "(send_email, create_calendar_event).",
            obj({"app": s("Which: " + ", ".join(APPS) + "."),
                 "query": s("What to search for, translate or open."),
                 "to": s("Email recipient."), "subject": s("Email subject, or the event's title."),
                 "body": s("Email text, or the event's description."),
                 "start": s("Event start, YYYY-MM-DDTHH:MM (local); for calendar_day, the day "
                            "to show, YYYY-MM-DD."),
                 "end": s("Event end, YYYY-MM-DDTHH:MM. Optional."),
                 "location": s("Event location."),
                 "origin": s("Where directions start. Blank = the user's home city."),
                 "destination": s("Where directions go."),
                 "mode": s("Travel mode: car, bike, walk, bicycle, transit."),
                 "language": s("Translate into this language, e.g. Hindi.")},
                ["app"]),
            open_google)
