"""Your calendar and inbox — Google Calendar + Gmail.

One-time setup (see README section "Giving JARVIS your calendar & email"):
  1. Make a Google Cloud project, enable the Calendar and Gmail APIs.
  2. Create an OAuth client of type "Desktop app".
  3. Download the JSON, rename it credentials.json, drop it in data/.
  4. Set skills.google: true in config.yaml and run JARVIS — a browser
     opens once to approve. The token is cached in data/token.json.
"""

from __future__ import annotations

import base64
import datetime as dt
from email.mime.text import MIMEText
from pathlib import Path

from core.config import Config
from skills.registry import integer, obj, s

_cfg = Config()
SCOPES = [
    "https://www.googleapis.com/auth/calendar",
    "https://www.googleapis.com/auth/gmail.modify",
    "https://www.googleapis.com/auth/gmail.send",
]
_services: dict = {}


def _service(api: str, version: str):
    if api in _services:
        return _services[api]

    from google.auth.transport.requests import Request
    from google.oauth2.credentials import Credentials
    from google_auth_oauthlib.flow import InstalledAppFlow
    from googleapiclient.discovery import build

    token_path = _cfg.data_dir / "token.json"
    creds_path = _cfg.data_dir / "credentials.json"
    creds = None

    if token_path.exists():
        creds = Credentials.from_authorized_user_file(str(token_path), SCOPES)
    if not creds or not creds.valid:
        if creds and creds.expired and creds.refresh_token:
            creds.refresh(Request())
        else:
            if not creds_path.exists():
                raise RuntimeError(
                    "data/credentials.json is missing — see the README section "
                    "on giving JARVIS your calendar and email."
                )
            flow = InstalledAppFlow.from_client_secrets_file(str(creds_path), SCOPES)
            creds = flow.run_local_server(port=0)
        token_path.write_text(creds.to_json())

    svc = build(api, version, credentials=creds, cache_discovery=False)
    _services[api] = svc
    return svc


# ----------------------------------------------------------------------
# Calendar
# ----------------------------------------------------------------------
def get_calendar_events(days_ahead: int = 1, max_results: int = 20) -> str:
    try:
        svc = _service("calendar", "v3")
        now = dt.datetime.utcnow()
        end = now + dt.timedelta(days=max(1, int(days_ahead)))
        res = svc.events().list(
            calendarId="primary", timeMin=now.isoformat() + "Z",
            timeMax=end.isoformat() + "Z", singleEvents=True,
            orderBy="startTime", maxResults=max_results,
        ).execute()
    except Exception as e:
        return f"Couldn't reach your calendar: {e}"

    items = res.get("items", [])
    if not items:
        return f"Nothing on the calendar for the next {days_ahead} day(s)."
    lines = []
    for ev in items:
        start = ev["start"].get("dateTime", ev["start"].get("date"))
        try:
            when = dt.datetime.fromisoformat(start.replace("Z", "+00:00")) \
                .astimezone().strftime("%a %d %b, %I:%M %p")
        except Exception:
            when = start
        loc = ev.get("location", "")
        lines.append(f"{when} — {ev.get('summary','(untitled)')}"
                     + (f" @ {loc}" if loc else ""))
    return "\n".join(lines)


def create_calendar_event(title: str, start_iso: str, duration_minutes: int = 60,
                          description: str = "", location: str = "") -> str:
    try:
        svc = _service("calendar", "v3")
        start = dt.datetime.fromisoformat(start_iso)
        end = start + dt.timedelta(minutes=int(duration_minutes))
        body = {
            "summary": title,
            "description": description,
            "location": location,
            "start": {"dateTime": start.isoformat(),
                      "timeZone": _cfg.get("user.timezone", "UTC")},
            "end": {"dateTime": end.isoformat(),
                    "timeZone": _cfg.get("user.timezone", "UTC")},
        }
        ev = svc.events().insert(calendarId="primary", body=body).execute()
        return f"Added '{title}' on {start.strftime('%a %d %b at %I:%M %p')}."
    except Exception as e:
        return f"Couldn't create the event: {e}"


# ----------------------------------------------------------------------
# Gmail
# ----------------------------------------------------------------------
def get_emails(query: str = "is:unread", max_results: int = 8) -> str:
    try:
        svc = _service("gmail", "v1")
        res = svc.users().messages().list(
            userId="me", q=query, maxResults=max_results).execute()
        ids = [m["id"] for m in res.get("messages", [])]
        if not ids:
            return f"No messages matching '{query}'."
        out = []
        for mid in ids:
            m = svc.users().messages().get(
                userId="me", id=mid, format="metadata",
                metadataHeaders=["From", "Subject", "Date"]).execute()
            h = {x["name"]: x["value"] for x in m["payload"].get("headers", [])}
            out.append(f"From {h.get('From','?')} — {h.get('Subject','(no subject)')}"
                       f"\n  {m.get('snippet','')[:200]}")
        return "\n\n".join(out)
    except Exception as e:
        return f"Couldn't reach Gmail: {e}"


def send_email(to: str, subject: str, body: str) -> str:
    try:
        svc = _service("gmail", "v1")
        msg = MIMEText(body)
        msg["to"] = to
        msg["subject"] = subject
        raw = base64.urlsafe_b64encode(msg.as_bytes()).decode()
        svc.users().messages().send(userId="me", body={"raw": raw}).execute()
        return f"Sent to {to}."
    except Exception as e:
        return f"Couldn't send it: {e}"


def register(reg) -> None:
    reg.add("get_calendar_events", "What's on the user's Google Calendar.",
            obj({"days_ahead": integer("How many days to look ahead."),
                 "max_results": integer("Max events.")}), get_calendar_events)

    reg.add("create_calendar_event", "Add an event to the calendar.",
            obj({"title": s("Event title."),
                 "start_iso": s("Local start time, YYYY-MM-DDTHH:MM."),
                 "duration_minutes": integer("Length in minutes."),
                 "description": s("Optional notes."),
                 "location": s("Optional location.")},
                ["title", "start_iso"]), create_calendar_event)

    reg.add("get_emails", "Read the user's Gmail. Default is unread. Supports "
            "Gmail search syntax like 'from:mom' or 'is:important newer_than:2d'.",
            obj({"query": s("Gmail search query."),
                 "max_results": integer("How many.")}), get_emails)

    reg.add("send_email", "Send an email from the user's Gmail account.",
            obj({"to": s("Recipient address."), "subject": s("Subject line."),
                 "body": s("Plain-text body.")}, ["to", "subject", "body"]),
            send_email)
