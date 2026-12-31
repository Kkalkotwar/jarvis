"""The user's own Google account: Calendar, Gmail, Tasks, Drive, Docs,
Sheets, Slides, and "my day" as a dashboard (Phase 7, 10 Dec 2026).

One-time setup (README, "Giving JARVIS your Google account"):
  1. A Google Cloud project with the Calendar, Gmail, Tasks, Drive, Docs,
     Sheets and Slides APIs enabled; the user's account added under
     Audience, Test users (in "Testing" Google ends the sign-in every 7
     days: --setup shows the date, from data/google_signin.json; "Publish
     app" is greyed out until Branding has a homepage, a privacy policy and
     an authorised domain).
  2. An OAuth client of type "Desktop app", saved as data/credentials.json.
  3. python jarvis.py --google-signin (a browser opens once to approve; the
     token is kept in data/token.json, on this laptop only), then
     skills.google: true in config.yaml.

Signing in only ever happens from that command: a tool never opens a
browser mid-conversation. Sending email, deleting events and uploading
files ask for a spoken yes first (safety.confirm_before). With no sign-in,
skills/google_links.py still opens the apps ready-filled in the browser.
"""

from __future__ import annotations

import base64
import datetime as dt
import json
import re
import threading
import time
import webbrowser
from email.mime.text import MIMEText
from http.client import HTTPException
from ssl import SSLError
from pathlib import Path

from core.config import Config, path_is_allowed
from skills.registry import boolean, integer, obj, s

_cfg = Config()
SCOPES = [
    "https://www.googleapis.com/auth/calendar",
    "https://www.googleapis.com/auth/gmail.modify",
    "https://www.googleapis.com/auth/gmail.send",
    "https://www.googleapis.com/auth/tasks",
    "https://www.googleapis.com/auth/drive",
    "https://www.googleapis.com/auth/documents",
    "https://www.googleapis.com/auth/spreadsheets",
    "https://www.googleapis.com/auth/presentations",
]
_services: dict = {}
_services_since: float | None = None    # the sign-in _services was made with
_own = ""                                # the signed-in Gmail address (own_address)

DOC = "application/vnd.google-apps.document"
SHEET = "application/vnd.google-apps.spreadsheet"
SLIDES = "application/vnd.google-apps.presentation"


class NotSignedIn(RuntimeError):
    pass


def _token_path() -> Path:
    return _cfg.data_dir / "token.json"


def _creds_path() -> Path:
    return _cfg.data_dir / "credentials.json"


def _credentials():
    if not _token_path().exists():         # before any import: the common case, and fast
        raise NotSignedIn("Google isn't signed in yet. In a terminal: python jarvis.py --google-signin")
    from google.auth.transport.requests import Request
    from google.oauth2.credentials import Credentials

    creds = Credentials.from_authorized_user_file(str(_token_path()), SCOPES)
    if not creds.has_scopes(SCOPES):
        raise NotSignedIn("Google needs signing in again for the new apps (Tasks, Drive, Docs, "
                          "Sheets, Slides). In a terminal: python jarvis.py --google-signin")
    if not creds.valid:
        if creds.expired and creds.refresh_token:
            from google.auth.exceptions import RefreshError
            try:
                creds.refresh(Request())
            except RefreshError as e:          # invalid_grant: Testing apps lose it after 7 days
                raise NotSignedIn("The Google sign-in has run out (while the JARVIS app is in "
                                  "Testing, Google ends it every 7 days). In a terminal: "
                                  "python jarvis.py --google-signin") from e
            _token_path().write_text(creds.to_json(), encoding="utf-8")
        else:
            raise NotSignedIn("The Google sign-in has expired. In a terminal: "
                              "python jarvis.py --google-signin")
    return creds


BLOCKED_HELP = (
    "If Google said 'Access blocked: JARVIS has not completed the Google verification "
    "process' (Error 403: access_denied), the account you signed in with isn't a test user. "
    "In Google Cloud (the JARVIS project): Google Auth Platform, Audience, Test users, Add "
    "users, add exactly that account, Save. (Publish app would also do, but Google greys it "
    "out until Branding has a homepage, a privacy policy and an authorised domain.) Then run "
    "python jarvis.py --google-signin again.")


def sign_in() -> str:
    """The one-time browser approval (python jarvis.py --google-signin)."""
    from google_auth_oauthlib.flow import InstalledAppFlow

    if not _creds_path().exists():
        return ("data/credentials.json is missing: create a Desktop-app OAuth client in Google "
                "Cloud, download its JSON and save it there (README: 'Giving JARVIS your Google "
                "account').")
    flow = InstalledAppFlow.from_client_secrets_file(str(_creds_path()), SCOPES)
    print("A browser opens for Google. 'Google hasn't verified this app' is expected: choose "
          "Advanced, then Go to JARVIS.\nIf it says 'Access blocked', close it and press Ctrl+C: "
          "that account isn't a test user yet.", flush=True)
    try:
        # Google's "Access blocked" page never comes back here, so don't wait forever.
        creds = flow.run_local_server(port=0, prompt="consent", timeout_seconds=300)
    except KeyboardInterrupt:
        return "Stopped. " + BLOCKED_HELP
    except Exception as e:                 # WSGITimeoutError, or access_denied after "Cancel"
        return f"Google didn't sign in ({type(e).__name__}: {e}). " + BLOCKED_HELP
    _token_path().write_text(creds.to_json(), encoding="utf-8")
    _signin_path().write_text(json.dumps({"signed_in": time.time()}), encoding="utf-8")
    _forget_services()
    return ("Signed in to Google. Now set skills.google: true in config.yaml and start JARVIS. "
            "(While the app is in Testing, run this again within 7 days: "
            "python jarvis.py --setup shows the date.)")


def _signin_path() -> Path:
    return _cfg.data_dir / "google_signin.json"


def signed_in_at() -> float:
    """When --google-signin last succeeded (0 if unknown), for --setup's reminder."""
    try:
        return float(json.loads(_signin_path().read_text(encoding="utf-8"))["signed_in"])
    except Exception:
        return 0.0


def signin_reminder(now: float | None = None) -> tuple[str, str, str] | None:
    """(stage, what JARVIS says, what its card shows) from a day before the
    sign-in ends ("soon") and once it has ("over"), else None. Google ends a
    Testing app's sign-in after 7 days; google.signin_days 0: it doesn't end."""
    now = time.time() if now is None else now
    days, since = float(_cfg.get("google.signin_days", 7) or 0), signed_in_at()
    if not since or days <= 0:
        return None
    ends = since + days * 86400
    if now >= ends:
        return ("over", "your Google sign-in has run out. Calendar, mail and Drive wait until "
                        "you sign in again; the command is on my card.",
                "Google sign-in ended. Run: python jarvis.py --google-signin")
    if now < ends - 86400:
        return None
    t = time.localtime(ends)
    clock = f"{t.tm_hour % 12 or 12}:{t.tm_min:02d} {'a.m.' if t.tm_hour < 12 else 'p.m.'}"
    day = "today" if t.tm_yday == time.localtime(now).tm_yday else "tomorrow"
    return ("soon", f"your Google sign-in runs out {day} at {clock}. Please sign in again before then.",
            f"Google sign-in ends {day}: python jarvis.py --google-signin")


def reminder_said(stage: str) -> bool:
    """True if `stage` was already said for this sign-in; otherwise notes that
    it is now. Signing in again rewrites the file, which starts over."""
    data = json.loads(_signin_path().read_text(encoding="utf-8"))
    said = data.setdefault("reminded", [])
    if stage in said:
        return True
    said.append(stage)
    _signin_path().write_text(json.dumps(data), encoding="utf-8")
    return False


def _forget_services() -> None:
    global _own
    _services.clear()
    _own = ""                              # perhaps another account


def _service(api: str, version: str):
    global _services_since
    since = signed_in_at()
    if since != _services_since:           # signed in again, perhaps in another window
        if _services_since is not None:
            _forget_services()
        _services_since = since
    if api not in _services:
        creds = _credentials()             # says "sign in" before any slow import
        from googleapiclient.discovery import build
        _services[api] = build(api, version, credentials=creds, cache_discovery=False,
                               requestBuilder=_pooled_request(creds))
    return _services[api]


class _Connections:
    """Open connections to Google, each used by one request at a time
    (httplib2 isn't thread-safe) and then kept for the next, whichever thread
    it's on. One per thread, as before, was a new connection every turn: each
    turn has a thread of its own.

    Something on this laptop cuts a connection that has been quiet for two to
    three minutes (measured 31 Dec), and the request that finds out fails in
    0.003 s: "couldn't read your calendar", twice "couldn't read your email".
    So one that failed is thrown away, a reading request is asked again on a new
    one, and what changes or sends something never starts on an old one (nor is
    it ever repeated: it may have arrived)."""

    OLD = 45.0                              # seconds unused

    def __init__(self, creds, new=None, clock=time.monotonic):
        self.credentials = creds
        self._new, self._clock = new or self._open_one, clock
        self._free: list = []               # (connection, last used); append and pop are atomic

    def _open_one(self):
        import google_auth_httplib2
        from googleapiclient.http import build_http
        return google_auth_httplib2.AuthorizedHttp(self.credentials, http=build_http())

    def request(self, uri, method="GET", *args, **kwargs):
        reading = str(method).upper() == "GET"
        try:
            http, used = self._free.pop()   # the last one used: the likeliest still open
            kept = reading or self._clock() - used <= self.OLD
        except IndexError:
            kept = False
        if not kept:
            http = self._new()
        try:
            answer = http.request(uri, method, *args, **kwargs)
        except (ConnectionError, SSLError, HTTPException):      # not a timeout: that one was waited for
            if not (kept and reading):
                raise
            http = self._new()
            answer = http.request(uri, method, *args, **kwargs)
        self._free.append((http, self._clock()))
        return answer


def _pooled_request(creds):
    connections = _Connections(creds)

    def build_request(_shared_http, *args, **kwargs):
        from googleapiclient.http import HttpRequest

        return HttpRequest(connections, *args, **kwargs)
    return build_request


def _fail(what: str, e: Exception) -> str:
    if isinstance(e, NotSignedIn):
        return str(e)
    if isinstance(e, (OSError, HTTPException)) and not getattr(e, "resp", None):
        return (f"Couldn't {what}: the connection to Google dropped. Why isn't known, so don't guess; "
                "the sign-in is fine and trying again usually works.")
    text = str(e)
    m = re.search(r'"message":\s*"([^"]+)"', text) or re.search(r"returned \"([^\"]+)\"", text)
    return f"Couldn't {what}: {m.group(1) if m else text[:200]}"


def _local(stamp: str) -> dt.datetime | None:
    try:
        return dt.datetime.fromisoformat(stamp.replace("Z", "+00:00")).astimezone()
    except Exception:
        return None


def _open(url: str, open_it: bool) -> bool:
    if open_it and url:
        try:
            return bool(webbrowser.open(url, new=2))
        except Exception:
            return False
    return False


# ----------------------------------------------------------------------
# Calendar
# ----------------------------------------------------------------------
# 11 Dec, the user's first calendar session: with no way to change an event,
# every "move it", "make it 10 am", "add the details", "set the reminder to
# 15 minutes" was a delete (asking "Shall I go ahead?" each time, 7-13 s)
# and a new event: 12 events made and 11 deleted for one meeting, and the
# reminder never changed (an event's own notification couldn't be set, so
# JARVIS set its own spoken reminders and wrote "Reminder set for 15 minutes
# before" into the description). Hence update_calendar_event and
# reminder_minutes. "Add a meeting on Saturday" also landed on Sunday the
# 13th, and JARVIS said "Saturday" while the result said "Sun 13 Dec":
# results now spell the day out, and a date that isn't the weekday the user
# named is refused (_weekday_slip).
_reg = None                             # the registry: the user's own words this turn
DAYS = ("monday", "tuesday", "wednesday", "thursday", "friday", "saturday", "sunday")
# Other ways of naming a day. With one of these in the user's words, a
# weekday there may be the old day ("move Saturday's meeting to the 15th").
_OTHER_DAY = re.compile(
    r"\b(today|tonight|tomorrow|yesterday|day after|next|week|weekend|fortnight|month|"
    r"january|february|april|june|july|august|september|october|november|december|"
    r"jan|feb|apr|jun|jul|aug|sept?|oct|nov|dec|\d{1,2}(st|nd|rd|th)|\d{1,2}/\d{1,2}|"
    r"\d{4}-\d{2}-\d{2}|from|instead)\b")


def _clock(t: dt.datetime) -> str:
    return t.strftime("%I:%M %p").lstrip("0").lower()            # "9:45 am"


def _day(d: dt.date) -> str:
    return f"{d:%A} {d.day} {d:%B}"                               # "Saturday 12 December"


def _say_when(start: dt.datetime | None, end: dt.datetime | None = None,
              all_day: str = "") -> str:
    """'Saturday 12 December, 9:45 am to 10:45 am': the weekday spelled out,
    so the model reads back the day that was actually booked."""
    if start is None:
        try:
            return f"{_day(dt.date.fromisoformat(all_day))} (all day)"
        except ValueError:
            return f"{all_day} (all day)"
    text = f"{_day(start)}, {_clock(start)}"
    if end is not None:
        text += f" to {_clock(end)}" if end.date() == start.date() else f" to {_day(end)}, {_clock(end)}"
    return text


def _ahead(minutes: int) -> str:
    if minutes <= 0:
        return "at the start"
    for size, unit in ((10080, "week"), (1440, "day"), (60, "hour")):
        if minutes % size == 0:
            n = minutes // size
            return f"{n} {unit}{'s' if n > 1 else ''} before"
    return f"{minutes} minutes before"


def _reminder_text(reminders: dict | None, default: list | None) -> str:
    """'reminder 30 minutes before, the calendar's default', 'no reminder'."""
    reminders = reminders or {"useDefault": True}
    using_default = reminders.get("useDefault", False)
    items = (default or []) if using_default else reminders.get("overrides", [])
    if not items:
        return "no reminder"
    text = "reminder " + ", ".join(_ahead(int(m)) for m in sorted({r.get("minutes", 0) for r in items}))
    return text + (", the calendar's default" if using_default else "")


def _events(days_ahead: int = 1, query: str = "", start: dt.datetime | None = None) -> list[dict]:
    svc = _service("calendar", "v3")
    begin = start or dt.datetime.now().astimezone()
    end = begin + dt.timedelta(days=max(1, int(days_ahead)))
    res = svc.events().list(calendarId="primary", timeMin=begin.isoformat(), timeMax=end.isoformat(),
                            singleEvents=True, orderBy="startTime", maxResults=100,
                            q=query or None).execute()
    default = res.get("defaultReminders", [])
    out = []
    for ev in res.get("items", []):
        st, en = ev.get("start", {}), ev.get("end", {})
        when = _local(st["dateTime"]) if "dateTime" in st else None
        until = _local(en["dateTime"]) if "dateTime" in en else None
        out.append({"id": ev.get("id"), "title": ev.get("summary", "(untitled)"),
                    "start": when.isoformat() if when else st.get("date", ""),
                    "end": until.isoformat() if until else en.get("date", ""),
                    "time": _say_when(when, until, st.get("date", "")),
                    "reminder": _reminder_text(ev.get("reminders"), default),
                    "description": ev.get("description", ""),
                    "location": ev.get("location", ""), "link": ev.get("htmlLink", "")})
    return out


def _show(kind: str, data: dict) -> None:
    """A panel in the window (skills/registry.py: show)."""
    if _reg is not None:
        _reg.show(kind, data)


def get_calendar_events(days_ahead: int = 1, query: str = "") -> str:
    try:
        items = _events(days_ahead, query)
    except Exception as e:
        return _fail("reach your calendar", e)
    if not items:
        return f"Nothing on the calendar for the next {days_ahead} day(s)."
    _show("list", {"title": "Calendar", "items": [{"when": e["time"], "text": e["title"], "note": e["location"]} for e in items]})
    return "\n".join(f"{e['time']} — {e['title']}" + (f" @ {e['location']}" if e["location"] else "")
                     + (f"; {e['reminder']}" if e.get("reminder") else "")
                     for e in items)


def _weekday_slip(day: dt.date) -> str:
    """Why `day` can't be what the user meant, or ''. Only when their own
    words this turn name one weekday and no other way of saying a day:
    "add a meeting on Saturday" and a date that's a Sunday."""
    words = (getattr(_reg, "user_text", "") or "").lower()
    named = {d for d in DAYS if re.search(rf"\b{d}\b", words)}
    if len(named) != 1 or _OTHER_DAY.search(words):
        return ""
    want = named.pop()
    if DAYS[day.weekday()] == want:
        return ""
    today = dt.date.today()
    nearest = today + dt.timedelta(days=(DAYS.index(want) - today.weekday()) % 7 or 7)
    return (f"NOT DONE: the user said {want.title()}, but {day.isoformat()} is a "
            f"{DAYS[day.weekday()].title()}. The coming {want.title()} is {nearest.isoformat()} "
            f"({_day(nearest)}). Call again with the right date.")


def _parse_start(text: str) -> dt.datetime:
    start = dt.datetime.fromisoformat((text or "").strip())
    return start.replace(tzinfo=None) if start.tzinfo else start


def _reminders(minutes) -> dict | None:
    """An event's own notification, replacing the calendar's default."""
    if minutes is None or int(minutes) < 0:
        return None
    return {"useDefault": False, "overrides": [{"method": "popup", "minutes": int(minutes)}]}


def create_calendar_event(title: str, start_iso: str, duration_minutes: int = 60,
                          description: str = "", location: str = "",
                          reminder_minutes: int = -1) -> str:
    try:
        start = _parse_start(start_iso)
        slip = _weekday_slip(start.date())
        if slip:
            return slip
        svc = _service("calendar", "v3")
        end = start + dt.timedelta(minutes=int(duration_minutes or 60))
        zone = _cfg.get("user.timezone", "UTC")
        body = {"summary": title, "description": description, "location": location,
                "start": {"dateTime": start.isoformat(), "timeZone": zone},
                "end": {"dateTime": end.isoformat(), "timeZone": zone}}
        if _reminders(reminder_minutes):
            body["reminders"] = _reminders(reminder_minutes)
        svc.events().insert(calendarId="primary", body=body).execute()
        said = f"Added '{title}': {_say_when(start, end)}"
        if _reminders(reminder_minutes):
            said += f", reminder {_ahead(int(reminder_minutes))}"
        return said + "."
    except ValueError:
        return f"Couldn't read the start time '{start_iso}': use YYYY-MM-DDTHH:MM."
    except Exception as e:
        return _fail("create the event", e)


def _find_event(event: str, date: str = "", days_ahead: int = 30) -> tuple[dict | None, str]:
    """The one event meant: (event, '') or (None, what to say instead).
    From the start of today (an event earlier today can still be changed);
    an exact title wins over one that only contains the words; `date`
    (YYYY-MM-DD) picks between several."""
    midnight = dt.datetime.now().astimezone().replace(hour=0, minute=0, second=0, microsecond=0)
    items = _events(max(1, int(days_ahead or 30)) + 1, start=midnight)
    want = (event or "").strip().lower()
    words = set(re.findall(r"\w+", want))

    def near(title: str) -> bool:      # "Jarvis meeting" for "Meeting with friend about Jarvis"
        title = title.lower()
        return bool(want) and (want in title or title in want
                               or words <= set(re.findall(r"\w+", title)))

    exact = [e for e in items if e["title"].strip().lower() == want]
    matches = exact or [e for e in items if near(e["title"])]
    if date:
        on_day = [e for e in matches if e["start"][:10] == date.strip()[:10]]
        if not on_day and matches:
            return None, (f"No '{event}' on {date}. There is: "
                          + "; ".join(f"{e['title']}, {e['time']}" for e in matches[:5]) + ".")
        matches = on_day
    if not matches:
        return None, f"No event called '{event}' in the next {days_ahead} days."
    if len(matches) > 1:
        return None, (f"Several events match '{event}': "
                      + "; ".join(f"{e['title']}, {e['time']}" for e in matches[:6])
                      + ". Call again with the full title, or the date (YYYY-MM-DD).")
    return matches[0], ""


def update_calendar_event(event: str, date: str = "", start_iso: str = "",
                          duration_minutes: int = 0, new_title: str = "", description: str = "",
                          location: str = "", reminder_minutes: int = -1,
                          days_ahead: int = 30) -> str:
    try:
        ev, why = _find_event(event, date, days_ahead)
        if ev is None:
            return why
        body: dict = {}
        if new_title:
            body["summary"] = new_title
        if description:
            body["description"] = description
        if location:
            body["location"] = location
        start = end = None
        if start_iso or duration_minutes:
            old_start = _local(ev["start"]) if "T" in ev["start"] else None
            old_end = _local(ev["end"]) if "T" in ev.get("end", "") else None
            start = _parse_start(start_iso) if start_iso else (
                old_start.replace(tzinfo=None) if old_start else None)
            if start is None:
                return (f"'{ev['title']}' is an all-day event: give start_iso "
                        "(YYYY-MM-DDTHH:MM) to give it a time.")
            if start_iso:
                slip = _weekday_slip(start.date())
                if slip:
                    return slip
            length = (dt.timedelta(minutes=int(duration_minutes)) if duration_minutes else
                      (old_end - old_start) if old_start and old_end else dt.timedelta(hours=1))
            end = start + length
            zone = _cfg.get("user.timezone", "UTC")
            body["start"] = {"dateTime": start.isoformat(), "timeZone": zone}
            body["end"] = {"dateTime": end.isoformat(), "timeZone": zone}
        if _reminders(reminder_minutes):
            body["reminders"] = _reminders(reminder_minutes)
        if not body:
            return (f"Nothing to change in '{ev['title']}' ({ev['time']}): give a new start, "
                    "length, title, notes, location or reminder_minutes.")
        _service("calendar", "v3").events().patch(calendarId="primary", eventId=ev["id"],
                                                  body=body).execute()
        when = _say_when(start, end) if start else ev["time"]
        reminder = (f"reminder {_ahead(int(reminder_minutes))}" if _reminders(reminder_minutes)
                    else ev.get("reminder", ""))
        changed = [k for k, v in (("title", new_title), ("notes", description),
                                  ("location", location)) if v]
        return (f"Updated '{new_title or ev['title']}': {when}" + (f", {reminder}" if reminder else "")
                + (f" (changed: {', '.join(changed)})" if changed else "") + ".")
    except ValueError:
        return f"Couldn't read the start time '{start_iso}': use YYYY-MM-DDTHH:MM."
    except Exception as e:
        return _fail("change the event", e)


def find_event_to_delete(event: str, days_ahead: int = 30, date: str = "", **_) -> str | dict:
    """Runs before the user is asked (Registry precheck): nothing to delete
    means nothing to ask (11 Dec: "Shall I go ahead?" for an event already
    gone), and the question names the one event it will delete."""
    try:
        ev, why = _find_event(event, date, days_ahead)
    except Exception as e:
        return _fail("reach your calendar", e)
    if ev is None:
        return why
    return {"event_id": ev["id"], "about": f"{ev['title']}, {ev['time']}"}


def delete_calendar_event(event: str, days_ahead: int = 30, date: str = "",
                          event_id: str = "", about: str = "") -> str:
    try:
        if not event_id:
            ev, why = _find_event(event, date, days_ahead)
            if ev is None:
                return why
            event_id, about = ev["id"], f"{ev['title']}, {ev['time']}"
        _service("calendar", "v3").events().delete(calendarId="primary", eventId=event_id).execute()
        return f"Deleted {about or event}."
    except Exception as e:
        return _fail("delete the event", e)


def prewarm(delay: float = 15.0) -> None:
    """Google's libraries, a fresh token, the services and an open connection,
    a little after start-up: the first calendar request of the 11 Dec session
    took 4.2 s, the next ones 0.7 s; the first email on 29 Dec took 6.9 s,
    and the briefing gave up on it."""
    def go() -> None:
        time.sleep(delay)
        try:
            _service("calendar", "v3")     # _credentials() refreshes a stale token first
            _service("tasks", "v1")
            own_address()
        except Exception:
            pass

    if _token_path().exists():
        import threading
        threading.Thread(target=go, daemon=True, name="google-warm").start()


# ----------------------------------------------------------------------
# Gmail
# ----------------------------------------------------------------------
def _headers(msg: dict) -> dict:
    return {h["name"]: h["value"] for h in msg.get("payload", {}).get("headers", [])}


def own_address() -> str:
    """The Gmail address JARVIS is signed in with, asked for once."""
    global _own
    if not _own:
        _own = _service("gmail", "v1").users().getProfile(userId="me").execute()["emailAddress"]
    return _own


# 29 Dec, "send me an email": nothing told the model the user's address, so it
# made one up from their Windows folder names (it happened to exist: their work
# account), asked about it, and "always yes" then stood for the wrong mailbox.
_ME = ("me", "myself", "self", "my gmail", "my email", "the user")
_TO_ME = re.compile(
    r"\b(?:to|for) (?:me|myself)\b|\b(?:to|for|on|in) my (?:own |personal )?(?:g-?mail|e-?mail|mail|inbox|id|"
    r"address|account)\b|\b(?:e-?mail|mail|message|send) (?:me|myself)\b", re.I)
_ANOTHER_OF_MINE = re.compile(r"\b(?:work|office|official|company|business|corporate|college|"
                              r"university|school|other|second)\b", re.I)
_SPELLED = re.compile(r"@|\bat the rate\b|\bdot (?:com|in|org|net|co|edu)\b|\bat (?:gmail|outlook|"
                      r"yahoo|hotmail)\b", re.I)
NO_ADDRESS = ("NOT SENT: nobody gave you that address, it was a guess. Ask who it should go to and "
              "their email address, in one short question.")


def _written_to(address: str) -> bool:
    found = _service("gmail", "v1").users().messages().list(
        userId="me", q=f"from:{address} OR to:{address}", maxResults=1).execute()
    return bool(found.get("messages"))


def check_recipient(to: str = "", **_) -> str | dict:
    """Runs before the user is asked (Registry precheck). "me" becomes their
    own Gmail, and so does an address made up for them; anyone else's must
    have come from somewhere: the user, this conversation, or their mail."""
    said = str(getattr(_reg, "user_text", "") or "")
    seen = getattr(_reg, "seen", None) or (lambda _text: False)
    try:
        own = own_address()
        out = []
        for person in filter(None, (p.strip() for p in re.split(r"[,;]", str(to or "")))):
            found = re.search(r"[^\s<>\"]+@[^\s<>\"]+", person)
            address = found.group(0).lower() if found else ""
            if person.lower() in _ME or address == own.lower():
                out.append(own)
                continue
            if not address:
                return NO_ADDRESS
            name, _at, firm = address.partition("@")
            mine = re.sub(r"[^a-z]", "", own.lower().split("@")[0])
            looks_mine = any(len(part) >= 4 and part in mine for part in re.split(r"[^a-z]+", name))
            if (looks_mine and _TO_ME.search(said) and not _ANOTHER_OF_MINE.search(said)
                    and firm.split(".")[0] not in said.lower()):
                out.append(own)
            elif _SPELLED.search(said) or seen(address) or _written_to(address):
                out.append(person)
            else:
                return NO_ADDRESS
    except Exception as e:
        return _fail("reach Gmail, so nothing was sent", e)
    if not out:
        return NO_ADDRESS
    out = list(dict.fromkeys(out))
    return {"to": ", ".join(out), **({"who": "your own Gmail"} if out == [own] else {})}


def _addressed(to: str) -> str:
    return own_address() if str(to or "").strip().lower() in _ME else to


def _messages(query: str, n: int) -> list[dict]:
    """The newest `n` that match, in two trips to Google: the list, then all
    of them at once (0.3 s for five; one by one took 1.8, 29 Dec)."""
    svc = _service("gmail", "v1")
    res = svc.users().messages().list(userId="me", q=query, maxResults=n).execute()
    ids = [m["id"] for m in res.get("messages", [])]
    if not ids:
        return []

    def ask(i: str):
        return svc.users().messages().get(userId="me", id=i, format="metadata",
                                          metadataHeaders=["From", "To", "Subject", "Date"])
    got: dict = {}
    batch = svc.new_batch_http_request(
        callback=lambda i, msg, error: got.__setitem__(i, msg) if error is None else None)
    for i in ids:
        batch.add(ask(i), request_id=i)
    batch.execute()
    out = []
    for i in ids:
        msg = got.get(i) or ask(i).execute()        # one Google turned down (too many at once)
        h, labels = _headers(msg), msg.get("labelIds") or []
        sender = re.sub(r"\s*<[^>]+>", "", h.get("From", "?")).strip('" ') or h.get("From", "?")
        out.append({"id": i, "from": sender, "subject": h.get("Subject", "(no subject)"),
                    "snippet": msg.get("snippet", "")[:200], "date": h.get("Date", ""),
                    "to": h.get("To", ""), "sent_only": "SENT" in labels and "INBOX" not in labels})
    return out


def get_emails(query: str = "is:unread", max_results: int = 8) -> str:
    try:
        items = _messages(query or "is:unread", int(max_results or 8))
    except Exception as e:
        return _fail("reach Gmail", e)
    if not items:
        return f"No messages matching '{query}'."
    _show("list", {"title": "Email", "items": [{"text": m["subject"] or "(no subject)", "note": f"To {m.get('to') or '?'}" if m.get("sent_only") else m["from"]}
                                               for m in items]})
    # 29 Dec: a sent email turned up in a search and JARVIS said it was "right
    # there in your inbox"; it had gone to another address.
    return "\n\n".join(
        f"[{m['id']}] " + (f"SENT to {m.get('to') or '?'} (not in their inbox)" if m.get("sent_only")
                           else f"From {m['from']}") + f" — {m['subject']}\n  {m['snippet']}" for m in items)


def _body_text(payload: dict) -> str:
    if payload.get("mimeType") == "text/plain" and payload.get("body", {}).get("data"):
        return base64.urlsafe_b64decode(payload["body"]["data"]).decode("utf-8", "replace")
    for part in payload.get("parts", []) or []:
        text = _body_text(part)
        if text:
            return text
    if payload.get("mimeType") == "text/html" and payload.get("body", {}).get("data"):
        html = base64.urlsafe_b64decode(payload["body"]["data"]).decode("utf-8", "replace")
        return re.sub(r"\s+", " ", re.sub(r"<[^>]+>", " ", html))
    return ""


def read_email(email_id: str) -> str:
    try:
        msg = _service("gmail", "v1").users().messages().get(userId="me", id=email_id,
                                                              format="full").execute()
    except Exception as e:
        return _fail("open that email", e)
    h = _headers(msg)
    body = re.sub(r"\n{3,}", "\n\n", _body_text(msg.get("payload", {})).strip())
    _show("text", {"title": h.get("Subject") or "Email", "text": f"From {h.get('From', '?')}\n\n{body or msg.get('snippet', '')}"})
    return (f"From: {h.get('From', '?')}\nTo: {h.get('To', '?')}\nSubject: {h.get('Subject', '')}\nDate: {h.get('Date', '')}"
            f"\n\n{body[:6000] or msg.get('snippet', '')}")


def _raw(to: str, subject: str, body: str) -> str:
    msg = MIMEText(body)
    msg["to"], msg["subject"] = to, subject
    return base64.urlsafe_b64encode(msg.as_bytes()).decode()


def draft_email(to: str, subject: str, body: str) -> str:
    try:
        to = _addressed(to)
        _service("gmail", "v1").users().drafts().create(
            userId="me", body={"message": {"raw": _raw(to, subject, body)}}).execute()
        return f"Saved a draft to {to} in Gmail; nothing was sent."
    except Exception as e:
        return _fail("save the draft", e)


def send_email(to: str, subject: str, body: str, who: str = "") -> str:
    """`who` comes from check_recipient, for the question."""
    try:
        to = _addressed(to)
        _service("gmail", "v1").users().messages().send(
            userId="me", body={"raw": _raw(to, subject, body)}).execute()
        return f"Sent to {to}" + (", the user's own Gmail." if who else ".")
    except Exception as e:
        return _fail("send it", e)


# ----------------------------------------------------------------------
# Tasks
# ----------------------------------------------------------------------
def _tasks(show_completed: bool = False) -> list[dict]:
    res = _service("tasks", "v1").tasks().list(tasklist="@default", showCompleted=show_completed,
                                               showHidden=show_completed, maxResults=100).execute()
    out = []
    for t in res.get("items", []):
        due = (t.get("due") or "")[:10]
        out.append({"id": t["id"], "title": t.get("title", ""), "due": due,
                    "notes": t.get("notes", ""), "done": t.get("status") == "completed"})
    return out


def list_tasks(show_completed: bool = False) -> str:
    try:
        items = _tasks(bool(show_completed))
    except Exception as e:
        return _fail("reach Google Tasks", e)
    if not items:
        return "No tasks."
    today = f"{dt.date.today()}"
    _show("list", {"title": "Tasks", "items": [{"text": t["title"], "note": t["due"] and f"Due {t['due']}",
                                                "state": "done" if t["done"] else "late" if t["due"] and t["due"] < today else ""} for t in items]})
    return "\n".join(f"{'[done] ' if t['done'] else ''}{t['title']}" + (f" (due {t['due']})" if t["due"] else "")
                     for t in items)


def add_task(title: str, notes: str = "", due: str = "") -> str:
    try:
        body = {"title": title, "notes": notes}
        if due:
            body["due"] = f"{dt.date.fromisoformat(due[:10]).isoformat()}T00:00:00.000Z"
        _service("tasks", "v1").tasks().insert(tasklist="@default", body=body).execute()
        return f"Added the task '{title}'" + (f", due {due[:10]}." if due else ".")
    except Exception as e:
        return _fail("add the task", e)


def complete_task(title: str) -> str:
    try:
        match = next((t for t in _tasks() if title.lower() in t["title"].lower()), None)
        if match is None:
            return f"No open task matching '{title}'."
        _service("tasks", "v1").tasks().patch(tasklist="@default", task=match["id"],
                                              body={"status": "completed"}).execute()
        return f"Marked '{match['title']}' done."
    except Exception as e:
        return _fail("update the task", e)


# ----------------------------------------------------------------------
# Drive
# ----------------------------------------------------------------------
KIND_NAMES = {DOC: "Google Doc", SHEET: "Google Sheet", SLIDES: "Google Slides",
              "application/vnd.google-apps.folder": "folder", "application/pdf": "PDF"}


def _find_file(ref: str, mime: str | None = None) -> dict | None:
    svc = _service("drive", "v3")
    ref = (ref or "").strip()
    fields = "id,name,mimeType,webViewLink,modifiedTime"
    m = re.search(r"/d/([A-Za-z0-9_-]{20,})", ref) or re.search(r"[?&]id=([A-Za-z0-9_-]{20,})", ref)
    if m or re.fullmatch(r"[A-Za-z0-9_-]{25,}", ref):
        return svc.files().get(fileId=m.group(1) if m else ref, fields=fields).execute()
    q = "name contains '{}' and trashed = false".format(ref.replace("\\", "\\\\").replace("'", "\\'"))
    if mime:
        q += f" and mimeType = '{mime}'"
    res = svc.files().list(q=q, orderBy="modifiedTime desc", pageSize=5, fields=f"files({fields})").execute()
    files = res.get("files", [])
    return files[0] if files else None


def drive_search(query: str, max_results: int = 10) -> str:
    try:
        svc = _service("drive", "v3")
        q = "(name contains '{0}' or fullText contains '{0}') and trashed = false".format(
            query.replace("\\", "\\\\").replace("'", "\\'"))
        res = svc.files().list(q=q, orderBy="modifiedTime desc", pageSize=int(max_results or 10),
                               fields="files(id,name,mimeType,webViewLink,modifiedTime)").execute()
    except Exception as e:
        return _fail("search Drive", e)
    files = res.get("files", [])
    if not files:
        return f"Nothing in Drive matching '{query}'."
    return "\n".join(f"{f['name']} ({KIND_NAMES.get(f['mimeType'], f['mimeType'].split('/')[-1])}, "
                     f"changed {f.get('modifiedTime', '')[:10]}) {f.get('webViewLink', '')}" for f in files)


def drive_read(file: str) -> str:
    try:
        f = _find_file(file)
        if f is None:
            return f"No file in Drive matching '{file}'."
        svc = _service("drive", "v3")
        export = {DOC: "text/plain", SHEET: "text/csv", SLIDES: "text/plain"}.get(f["mimeType"])
        if export:
            data = svc.files().export(fileId=f["id"], mimeType=export).execute()
        elif f["mimeType"].startswith("text/") or f["mimeType"] in ("application/json",):
            data = svc.files().get_media(fileId=f["id"]).execute()
        else:
            return (f"{f['name']} is a {KIND_NAMES.get(f['mimeType'], f['mimeType'])}; I can't read its "
                    f"text here. Link: {f.get('webViewLink', '')}")
        text = data.decode("utf-8", "replace") if isinstance(data, bytes) else str(data)
        return f"{f['name']} ({KIND_NAMES.get(f['mimeType'], f['mimeType'])}):\n{text[:10000]}"
    except Exception as e:
        return _fail("read that file", e)


def drive_upload(path: str, convert: bool = False) -> str:
    ok, why = path_is_allowed(_cfg, path)
    if not ok:
        return why
    try:
        from googleapiclient.http import MediaFileUpload
        p = Path(path).expanduser()
        if not p.is_file():
            return f"'{p}' isn't a file."
        body = {"name": p.name}
        if convert:
            target = {".docx": DOC, ".doc": DOC, ".txt": DOC, ".md": DOC, ".xlsx": SHEET,
                      ".csv": SHEET, ".pptx": SLIDES}.get(p.suffix.lower())
            if target:
                body = {"name": p.stem, "mimeType": target}
        f = _service("drive", "v3").files().create(
            body=body, media_body=MediaFileUpload(str(p), resumable=True),
            fields="id,name,webViewLink").execute()
        return f"Uploaded {f['name']} to Drive: {f.get('webViewLink', '')}"
    except Exception as e:
        return _fail("upload it", e)


# ----------------------------------------------------------------------
# Docs
# ----------------------------------------------------------------------
def _u16(text: str) -> int:
    """Docs counts positions in UTF-16 code units."""
    return len(text.encode("utf-16-le")) // 2


def doc_requests(content: str, at: int) -> list[dict]:
    """Simple Markdown (# headings, - bullets, 1. numbers, **bold**) as Docs
    API requests that insert it at index `at`."""
    paras = []
    for raw in (content or "").replace("\r", "").split("\n"):
        line = raw.rstrip()
        style, bullet = "NORMAL_TEXT", None
        m = re.match(r"^(#{1,3})\s+(.*)", line)
        if m:
            line, style = m.group(2), f"HEADING_{len(m.group(1))}"
        elif re.match(r"^\s*[-*•]\s+", line):
            line, bullet = re.sub(r"^\s*[-*•]\s+", "", line), "BULLET_DISC_CIRCLE_SQUARE"
        elif re.match(r"^\s*\d+[.)]\s+", line):
            line, bullet = re.sub(r"^\s*\d+[.)]\s+", "", line), "NUMBERED_DECIMAL_ALPHA_ROMAN"
        if not line and paras and not paras[-1][0]:
            continue                                   # one blank line is enough
        bolds, plain, pos = [], "", 0
        for part in re.split(r"(\*\*.+?\*\*)", line):
            if part.startswith("**") and part.endswith("**") and len(part) > 4:
                inner = part[2:-2]
                bolds.append((_u16(plain), _u16(plain) + _u16(inner)))
                plain += inner
            else:
                plain += part
        paras.append((plain, style, bullet, bolds))
    text = "".join(p[0] + "\n" for p in paras)
    reqs = [{"insertText": {"location": {"index": at}, "text": text}}]
    idx, run = at, None                                # run: (preset, start) of a list
    for plain, style, bullet, bolds in paras + [("", "NORMAL_TEXT", None, [])]:
        n = _u16(plain) + 1
        if run and bullet != run[0]:
            reqs.append({"createParagraphBullets": {"range": {"startIndex": run[1], "endIndex": idx},
                                                    "bulletPreset": run[0]}})
            run = None
        if bullet and run is None:
            run = (bullet, idx)
        if style != "NORMAL_TEXT":
            reqs.append({"updateParagraphStyle": {"range": {"startIndex": idx, "endIndex": idx + n},
                                                  "paragraphStyle": {"namedStyleType": style},
                                                  "fields": "namedStyleType"}})
        for b0, b1 in bolds:
            reqs.append({"updateTextStyle": {"range": {"startIndex": idx + b0, "endIndex": idx + b1},
                                             "textStyle": {"bold": True}, "fields": "bold"}})
        idx += n
    return reqs


def create_google_doc(title: str, content: str = "", open_it: bool = True) -> str:
    try:
        docs = _service("docs", "v1")
        doc = docs.documents().create(body={"title": title}).execute()
        if content.strip():
            docs.documents().batchUpdate(documentId=doc["documentId"],
                                         body={"requests": doc_requests(content, 1)}).execute()
        url = f"https://docs.google.com/document/d/{doc['documentId']}/edit"
        opened = _open(url, open_it)
        return f"Created the Google Doc '{title}'{', open in the browser' if opened else ''}: {url}"
    except Exception as e:
        return _fail("create the Google Doc", e)


def add_to_google_doc(doc: str, content: str) -> str:
    try:
        f = _find_file(doc, DOC)
        if f is None:
            return f"No Google Doc matching '{doc}'."
        docs = _service("docs", "v1")
        body = docs.documents().get(documentId=f["id"]).execute()["body"]["content"]
        end = body[-1]["endIndex"] - 1
        reqs = doc_requests(content, end + 1)
        reqs.insert(0, {"insertText": {"location": {"index": end}, "text": "\n"}})
        docs.documents().batchUpdate(documentId=f["id"], body={"requests": reqs}).execute()
        return f"Added to '{f['name']}': {f.get('webViewLink', '')}"
    except Exception as e:
        return _fail("add to that Doc", e)


# ----------------------------------------------------------------------
# Sheets
# ----------------------------------------------------------------------
def _rows(rows: str = "", csv_path: str = "") -> list[list]:
    if csv_path:
        ok, why = path_is_allowed(_cfg, csv_path)
        if not ok:
            raise ValueError(why)
        import csv
        with open(Path(csv_path).expanduser(), newline="", encoding="utf-8-sig") as fh:
            return [r for r in csv.reader(fh)]
    if not rows.strip():
        return []
    try:
        data = json.loads(rows)
        if isinstance(data, list) and data and isinstance(data[0], dict):
            head = list(data[0].keys())
            return [head] + [[r.get(k, "") for k in head] for r in data]
        return [r if isinstance(r, list) else [r] for r in data]
    except ValueError:
        return [[c.strip() for c in line.split(",")] for line in rows.strip().splitlines()]


def create_google_sheet(title: str, rows: str = "", csv_path: str = "", open_it: bool = True) -> str:
    try:
        values = _rows(rows, csv_path)
        sheets = _service("sheets", "v4")
        book = sheets.spreadsheets().create(body={"properties": {"title": title}},
                                            fields="spreadsheetId,spreadsheetUrl,sheets.properties.sheetId").execute()
        if values:
            sheets.spreadsheets().values().update(
                spreadsheetId=book["spreadsheetId"], range="A1", valueInputOption="USER_ENTERED",
                body={"values": values}).execute()
            sid = book["sheets"][0]["properties"]["sheetId"]
            sheets.spreadsheets().batchUpdate(spreadsheetId=book["spreadsheetId"], body={"requests": [
                {"repeatCell": {"range": {"sheetId": sid, "startRowIndex": 0, "endRowIndex": 1},
                                "cell": {"userEnteredFormat": {"textFormat": {"bold": True}}},
                                "fields": "userEnteredFormat.textFormat.bold"}},
                {"updateSheetProperties": {"properties": {"sheetId": sid, "gridProperties": {"frozenRowCount": 1}},
                                           "fields": "gridProperties.frozenRowCount"}},
                {"autoResizeDimensions": {"dimensions": {"sheetId": sid, "dimension": "COLUMNS"}}}]}).execute()
        opened = _open(book["spreadsheetUrl"], open_it)
        return (f"Created the Google Sheet '{title}' with {max(0, len(values) - 1)} rows"
                f"{', open in the browser' if opened else ''}: {book['spreadsheetUrl']}")
    except Exception as e:
        return _fail("create the Google Sheet", e)


def read_google_sheet(sheet: str, cells: str = "") -> str:
    try:
        f = _find_file(sheet, SHEET)
        if f is None:
            return f"No Google Sheet matching '{sheet}'."
        res = _service("sheets", "v4").spreadsheets().values().get(
            spreadsheetId=f["id"], range=cells or "A1:Z200").execute()
        rows = res.get("values", [])
        if not rows:
            return f"'{f['name']}' is empty there."
        return f"{f['name']} ({len(rows)} rows):\n" + "\n".join(", ".join(map(str, r)) for r in rows[:100])
    except Exception as e:
        return _fail("read that Sheet", e)


def add_rows_to_google_sheet(sheet: str, rows: str) -> str:
    try:
        f = _find_file(sheet, SHEET)
        if f is None:
            return f"No Google Sheet matching '{sheet}'."
        values = _rows(rows)
        _service("sheets", "v4").spreadsheets().values().append(
            spreadsheetId=f["id"], range="A1", valueInputOption="USER_ENTERED",
            insertDataOption="INSERT_ROWS", body={"values": values}).execute()
        return f"Added {len(values)} row(s) to '{f['name']}'."
    except Exception as e:
        return _fail("add to that Sheet", e)


# ----------------------------------------------------------------------
# Slides
# ----------------------------------------------------------------------
def create_google_slides(title: str, slides: str, subtitle: str = "", open_it: bool = True) -> str:
    """slides: JSON [{"title": "...", "bullets": ["...", ...]}, ...]."""
    try:
        spec = json.loads(slides) if isinstance(slides, str) else slides
        if not isinstance(spec, list) or not spec:
            return "Give the slides as a JSON list of {\"title\", \"bullets\"}."
        svc = _service("slides", "v1")
        deck = svc.presentations().create(body={"title": title}).execute()
        pid, first = deck["presentationId"], deck["slides"][0]["objectId"]
        reqs = [{"createSlide": {"objectId": "jv_title", "insertionIndex": 0,
                                 "slideLayoutReference": {"predefinedLayout": "TITLE"},
                                 "placeholderIdMappings": [
                                     {"layoutPlaceholder": {"type": "CENTERED_TITLE"}, "objectId": "jv_t0"},
                                     {"layoutPlaceholder": {"type": "SUBTITLE"}, "objectId": "jv_s0"}]}},
                {"insertText": {"objectId": "jv_t0", "text": title}},
                {"deleteObject": {"objectId": first}}]
        if subtitle:
            reqs.insert(2, {"insertText": {"objectId": "jv_s0", "text": subtitle}})
        for i, sl in enumerate(spec, 1):
            reqs.append({"createSlide": {"objectId": f"jv_slide{i}", "insertionIndex": i,
                                         "slideLayoutReference": {"predefinedLayout": "TITLE_AND_BODY"},
                                         "placeholderIdMappings": [
                                             {"layoutPlaceholder": {"type": "TITLE"}, "objectId": f"jv_t{i}"},
                                             {"layoutPlaceholder": {"type": "BODY"}, "objectId": f"jv_b{i}"}]}})
            reqs.append({"insertText": {"objectId": f"jv_t{i}", "text": str(sl.get("title", ""))}})
            bullets = [str(b) for b in sl.get("bullets", []) if str(b).strip()]
            if bullets:
                reqs.append({"insertText": {"objectId": f"jv_b{i}", "text": "\n".join(bullets)}})
        svc.presentations().batchUpdate(presentationId=pid, body={"requests": reqs}).execute()
        url = f"https://docs.google.com/presentation/d/{pid}/edit"
        opened = _open(url, open_it)
        return (f"Created '{title}' in Google Slides with {len(spec) + 1} slides"
                f"{', open in the browser' if opened else ''}: {url}")
    except Exception as e:
        return _fail("create the slides", e)


# ----------------------------------------------------------------------
# My day: a dashboard of today's calendar, inbox and tasks
# ----------------------------------------------------------------------
DAY_PAGE = r"""<jv-app title="Your day" subtitle="__DATE__" status="GOOGLE">
<jv-grid cols="12">
  <jv-panel title="Today" span="12"><jv-row>
    <jv-stat label="Events" value="__EVENTS__"></jv-stat><jv-stat label="Next" value="__NEXT__"></jv-stat>
    <jv-stat label="Unread" value="__UNREAD__"></jv-stat><jv-stat label="Tasks open" value="__TASKS__"></jv-stat>
  </jv-row></jv-panel>
  <jv-panel title="Calendar" tag="google calendar" span="5" scroll height="430"><jv-timeline id="cal"></jv-timeline></jv-panel>
  <jv-panel title="Inbox" tag="unread" span="4" scroll height="430"><div id="mail"></div></jv-panel>
  <jv-panel title="Tasks" tag="google tasks" span="3" scroll height="430"><div id="todo"></div></jv-panel>
</jv-grid></jv-app>
<script>
const D = __DATA__;
JV.ready(() => {
  const now = Date.now();
  const cal = document.getElementById("cal");
  if (!D.events.length) cal.outerHTML = '<div class="jv-dim">Nothing on the calendar today.</div>';
  D.events.forEach(e => {
    const el = document.createElement("jv-event"), t = e.start.includes("T") ? new Date(e.start) : null;
    el.setAttribute("time", t ? t.toLocaleTimeString([], {hour: "2-digit", minute: "2-digit"}) : "ALL DAY");
    el.setAttribute("label", e.title);
    el.setAttribute("status", t && t.getTime() < now ? "done" : "now");
    if (e.location) el.textContent = e.location;
    cal && cal.appendChild(el);
  });
  document.getElementById("mail").innerHTML = D.mail.length ? D.mail.map(m =>
    `<jv-item label="${JV.esc(m.subject)}" sub="${JV.esc(m.from + " · " + m.snippet)}" status="info"></jv-item>`).join("")
    : '<div class="jv-dim">No unread mail.</div>';
  document.getElementById("todo").innerHTML = D.tasks.length ? D.tasks.map(t =>
    `<jv-item label="${JV.esc(t.title)}" sub="${JV.esc(t.due ? "due " + t.due : "")}" status="${t.due && t.due <= D.today ? "warn" : "ok"}"></jv-item>`).join("")
    : '<div class="jv-dim">No open tasks.</div>';
});
</script>"""


def show_my_day() -> str:
    from skills import visuals
    today = dt.datetime.now().astimezone()
    midnight = today.replace(hour=0, minute=0, second=0, microsecond=0)
    problems, events, mail, tasks = [], [], [], []
    try:
        events = _events(1, start=midnight)
    except Exception as e:
        problems.append(_fail("read the calendar", e))
    try:
        mail = _messages("is:unread in:inbox", 10)
    except Exception as e:
        problems.append(_fail("read Gmail", e))
    try:
        tasks = [t for t in _tasks() if not t["done"]]
    except Exception as e:
        problems.append(_fail("read Tasks", e))
    if problems and not (events or mail or tasks):
        return " ".join(dict.fromkeys(problems))
    upcoming = [e for e in events if "T" in e["start"] and _local(e["start"]) and _local(e["start"]) > today]
    nxt = _local(upcoming[0]["start"]).strftime("%H:%M") if upcoming else "—"
    data = {"events": events, "mail": mail, "tasks": tasks, "today": today.date().isoformat()}
    subs = {"__DATE__": today.strftime("%A %d %B"), "__EVENTS__": str(len(events)), "__NEXT__": nxt,
            "__UNREAD__": str(len(mail)) + ("+" if len(mail) == 10 else ""), "__TASKS__": str(len(tasks))}
    page = DAY_PAGE
    for k, v in subs.items():
        page = page.replace(k, visuals.html_escape(v))
    page = page.replace("__DATA__", json.dumps(data).replace("</", "<\\/"))
    try:
        path = visuals.save_page("my-day", page, "Your day", keep_source=False)
        visuals.present("my-day", path, "Your day", private=True)
        shown = "On screen: your day."
    except Exception as e:
        shown = f"(Couldn't show the dashboard: {e})"
    due = [t for t in tasks if t["due"] and t["due"] <= data["today"]]
    lines = [shown,
             f"Calendar today: {len(events)} event(s)" + (": " + "; ".join(
                 f"{e['time'].split(', ')[-1]} {e['title']}" for e in events[:6]) if events else "") + ".",
             f"Unread mail: {len(mail)}{'+' if len(mail) == 10 else ''}" + (" (latest from " + ", ".join(
                 dict.fromkeys(m['from'] for m in mail[:4])) + ")" if mail else "") + ".",
             f"Open tasks: {len(tasks)}" + (f", {len(due)} due today or overdue: " + "; ".join(
                 t["title"] for t in due[:5]) if due else "") + "."]
    return " ".join(lines + problems)


# On 10 Dec a drafted email to the user's brother began "Sir, just a quick note".
EMAIL_VOICE = ("Write it as the user would, in their own first-person voice and signed with "
               "their name: never 'Sir' (that's only how you address them).")


# ----------------------------------------------------------------------
def register(reg) -> None:
    global _reg
    _reg = reg
    reg.add("get_calendar_events",
            "What's on the user's Google Calendar: the next few days, optionally only events "
            "matching a word. Each event comes with its day, time and reminder.",
            obj({"days_ahead": integer("How many days ahead (1 = today and the next 24 hours)."),
                 "query": s("Only events matching this. Optional.")}), get_calendar_events)
    reg.add("create_calendar_event",
            "Add a new event to the user's Google Calendar. To change an event that's already "
            "there, use update_calendar_event (never delete it and add it again).",
            obj({"title": s("Event title."), "start_iso": s("Local start time, YYYY-MM-DDTHH:MM."),
                 "duration_minutes": integer("Length in minutes (default 60)."),
                 "description": s("Optional notes."), "location": s("Optional location."),
                 "reminder_minutes": integer(
                     "The event's own notification, this many minutes before (replaces the "
                     "calendar's default). Leave out for the default.")},
                ["title", "start_iso"]), create_calendar_event)
    reg.add("update_calendar_event",
            "Change an event on the user's Google Calendar in place: move it to another day or "
            "time, change its length, title, notes or location, or its notification "
            "(reminder_minutes: 15 for '15 minutes before'). Use for 'move it', 'reschedule', "
            "'make it 10 am', 'add the details', 'set the reminder'. Only what you give changes; "
            "a new start keeps the event's length. No need to ask the user first.",
            obj({"event": s("The event's title, or words from it."),
                 "date": s("The event's current date, YYYY-MM-DD, if several share the title."),
                 "start_iso": s("New local start, YYYY-MM-DDTHH:MM."),
                 "duration_minutes": integer("New length in minutes."),
                 "new_title": s("New title."),
                 "description": s("New notes (replace the old ones: include what should stay)."),
                 "location": s("New location."),
                 "reminder_minutes": integer("Notify this many minutes before the start.")},
                ["event"]), update_calendar_event)
    reg.add("delete_calendar_event",
            "Delete an event from the user's Google Calendar for good (they're asked first). "
            "Only to remove it: to move or change it, use update_calendar_event.",
            obj({"event": s("The event's title, or words from it."),
                 "date": s("Its date, YYYY-MM-DD, if several share the title."),
                 "days_ahead": integer("How far ahead to look (default 30 days).")}, ["event"]),
            delete_calendar_event, precheck=find_event_to_delete)
    reg.add("get_emails",
            "List the user's Gmail messages: unread by default, or any Gmail search ('from:mom', "
            "'is:important newer_than:2d', 'in:sent'). Each has an id in brackets for read_email.",
            obj({"query": s("Gmail search query."), "max_results": integer("How many.")}), get_emails)
    reg.add("read_email", "Read one email in full, by the id get_emails gave.",
            obj({"email_id": s("The message id.")}, ["email_id"]), read_email)
    reg.add("draft_email", "Save an email as a Gmail draft without sending it. " + EMAIL_VOICE,
            obj({"to": s("Recipient address, or 'me'."), "subject": s("Subject line."),
                 "body": s("Plain-text body.")}, ["to", "subject", "body"]), draft_email)
    reg.add("send_email", "Send an email from the user's Gmail (they're asked to confirm first). "
            + EMAIL_VOICE,
            obj({"to": s("Recipient address, or 'me' for the user's own Gmail. Never guess one."),
                 "subject": s("Subject line."),
                 "body": s("Plain-text body.")}, ["to", "subject", "body"]), send_email,
            precheck=check_recipient)
    reg.add("list_tasks", "The user's Google Tasks (their to-do list).",
            obj({"show_completed": boolean("Include finished tasks.")}), list_tasks)
    reg.add("add_task", "Add a task to the user's Google Tasks.",
            obj({"title": s("The task."), "notes": s("Optional details."),
                 "due": s("Due date, YYYY-MM-DD. Optional.")}, ["title"]), add_task)
    reg.add("complete_task", "Mark one of the user's Google Tasks done, by its title.",
            obj({"title": s("The task's title, or words from it.")}, ["title"]), complete_task)
    reg.add("drive_search", "Find files in the user's Google Drive by name or content.",
            obj({"query": s("Words to look for."), "max_results": integer("How many.")}, ["query"]),
            drive_search)
    reg.add("drive_read",
            "Read a file from Google Drive (a Doc's text, a Sheet as CSV, a Slides deck's text) by "
            "its name, link or id.",
            obj({"file": s("The file's name, link or id.")}, ["file"]), drive_read)
    reg.add("drive_upload", "Upload a file from this computer to the user's Google Drive.",
            obj({"path": s("The file's path."),
                 "convert": boolean("Turn Word/Excel/PowerPoint/CSV into Google's own format.")},
                ["path"]), drive_upload)
    reg.add("create_google_doc",
            "Create a Google Doc in the user's Drive, written in simple Markdown (# headings, - "
            "bullets, 1. numbers, **bold**), and open it. For Word files use create_document.",
            obj({"title": s("The document's title."), "content": s("Its text, in simple Markdown."),
                 "open_it": boolean("Open it in the browser (default true).")}, ["title"]),
            create_google_doc)
    reg.add("add_to_google_doc", "Add text (simple Markdown) to the end of an existing Google Doc.",
            obj({"doc": s("The Doc's name, link or id."), "content": s("What to add.")},
                ["doc", "content"]), add_to_google_doc)
    reg.add("create_google_sheet",
            "Create a Google Sheet from rows (a JSON array of rows, the first row the headers) or "
            "a CSV file, and open it.",
            obj({"title": s("The sheet's title."), "rows": s("JSON array of rows, headers first."),
                 "csv_path": s("Or a CSV file on this computer."),
                 "open_it": boolean("Open it in the browser (default true).")}, ["title"]),
            create_google_sheet)
    reg.add("read_google_sheet", "Read the values in one of the user's Google Sheets.",
            obj({"sheet": s("The Sheet's name, link or id."),
                 "cells": s("A range like 'A1:D50' or 'Sheet1!A:C'. Optional.")}, ["sheet"]),
            read_google_sheet)
    reg.add("add_rows_to_google_sheet", "Append rows to one of the user's Google Sheets.",
            obj({"sheet": s("The Sheet's name, link or id."), "rows": s("JSON array of rows.")},
                ["sheet", "rows"]), add_rows_to_google_sheet)
    reg.add("create_google_slides",
            "Create a Google Slides deck: a title slide, then one slide per entry with a title and "
            "bullet points, and open it.",
            obj({"title": s("The deck's title."),
                 "slides": s("JSON list: [{\"title\": \"...\", \"bullets\": [\"...\"]}, ...]."),
                 "subtitle": s("Title slide's subtitle. Optional."),
                 "open_it": boolean("Open it in the browser (default true).")}, ["title", "slides"]),
            create_google_slides)
    reg.add("show_my_day",
            "Show the user's day on screen and summarise it: today's Google Calendar, unread "
            "Gmail and open Google Tasks. Use for 'what's my day', 'brief me', 'what do I have "
            "today'.",
            obj({}), show_my_day)
