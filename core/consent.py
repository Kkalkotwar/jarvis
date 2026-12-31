"""Asking before destructive tools: what to say, and how to read the answer.

Used by jarvis.py (asking out loud) and core/brain.py (the honest reply
when the answer is no).
"""

from __future__ import annotations

import os
import re
from pathlib import Path


class Declined(str):
    """A no from the confirmation that brings its own words, said instead of
    the brain's "Understood, Sir. I won't ...": "That one needs Sir's voice,
    so I won't delete the file." (Phase 8; a guest isn't "Sir"). Falsy, so
    every `if not confirm(...)` reads it as the no it is."""

    def __bool__(self) -> bool:
        return False

_YES = re.compile(r"\b(yes|yeah|yep|yup|ya|y|sure|ok|okay|alright|all right|fine|"
                  r"go ahead|go for it|do it|proceed|confirm|confirmed|please do|"
                  r"absolutely|of course|affirmative|no problem|no worries|"
                  r"(delete|remove|send|upload|run) (it|that|them)|"
                  r"haan|haanji|hanji|ji haan|theek hai|thik hai|kar do|kar dijiye)\b")
_NO = re.compile(r"\b(no|nope|nah|n|don't|do not|not now|stop|cancel|wait|hold on|"
                 r"never mind|nevermind|negative|nahi|nahin|mat karo|ruko)\b")
# The reason, not the answer: asked "Shall I delete the lunch?", "Yes, I
# don't want it" is a yes; the "don't" used to make it a no (11 Dec, the
# user's own way of putting it: "delete that lunch, I don't want it").
# Only when the clause ends there: "I don't want you to delete it" stays a no.
_REASON = re.compile(r"\b(i )?(don'?t|do not) (want|need|like)( it| that| this| them| \w+)?"
                     r"( any ?more)?(?=\s*(?:[.,!?;]|$|and\b|so\b|anyway\b))")


# "Yes for everything. Don't ask me every time." was read as a NO on 2 Dec
# 2026 (the "don't"), and the step was cancelled. These are a yes, and a
# request to stop asking about this kind of step (jarvis.py remembers it).
_BLANKET = re.compile(r"\b(yes (to|for) (all|everything|every thing)|(for|to) everything|"
                      r"(don'?t|do not|no need to|stop|quit|never) (keep )?ask(ing)?\b|"
                      r"without asking|always (say )?(yes|allow|go ahead|do it)|"
                      r"you (don'?t|do not) (need|have) to ask)")
_LEADING_NO = re.compile(r"^\W*(no|nope|nah|negative|cancel|stop)\b")


# "Always yes" / "always no" when JARVIS asks: kept for that kind of step and
# that target, after a restart too (Memory.set_rule). Whisper writes "always
# no" as "always know" now and then.
_ALWAYS_NO = re.compile(r"\balways (?:say )?(?:no|know|nope|refuse|deny)\b|"
                        r"^(?:no )*never(?: (?:do|allow|send|delete|run|upload|change|open)\b.*)?$")
_ALWAYS_YES = re.compile(r"\balways (?:say )?(?:yes|yeah|yep|allow|approve|accept|go ahead|do it|"
                         r"send)\b|\byes always\b")


def always_answer(reply: str) -> str | None:
    """"yes" for "always yes", "no" for "always no", None for anything else
    ("always ask me" and "never mind" included)."""
    text = " ".join(re.sub(r"[^\w']+", " ", (reply or "").lower().replace("’", "'")).split())
    if re.search(r"\b(?:ask|asking|mind|don't always|not always)\b", text):
        return None
    if _ALWAYS_NO.search(text):
        return "no"
    if _ALWAYS_YES.search(text) and not _LEADING_NO.search(text):
        return "yes"
    return None


# What an "always yes" may cover. Never deleting, scripts or commands (the
# user's choice, 29 Dec): those can only be "always no".
ALWAYS_YES_OK = ("send_email", "claude_edit_project", "drive_upload")


def standing_rule(tool: str, args: dict, answer: str) -> tuple[list[str], str] | None:
    """What an "always yes" or "always no" to this step covers: its targets
    (a person, a project, a folder; [""] for the whole kind) and how to say
    it. None when it isn't offered, or nothing says who or where."""
    if answer == "yes" and tool not in ALWAYS_YES_OK:
        return None
    args = args or {}

    def folder(path, up: bool) -> tuple[str, str]:
        p = Path(os.path.normcase(os.path.abspath(os.path.expanduser(str(path)))))
        shown = Path(os.path.abspath(os.path.expanduser(str(path))))
        p, shown = (p.parent, shown.parent) if up else (p, shown)
        return str(p), shown.name or str(shown)

    if tool == "send_email":
        people = [p.strip() for p in re.split(r"[,;]", str(args.get("to") or "")) if p.strip()]
        keys, names = [], []
        for person in people:
            address = re.search(r"[^\s<>]+@[^\s<>]+", person)
            keys.append((address.group(0) if address else person).lower())
            names.append(person.split("<")[0].strip(' "') or keys[-1])
        who = args.get("who") or " and ".join(names)
        return (keys, f"send emails to {who}") if keys else None
    if tool == "claude_edit_project" and args.get("folder"):
        key, name = folder(args["folder"], up=False)
        return [key], f"change the files in {name}"
    if tool in ("drive_upload", "delete_file") and args.get("path"):
        key, name = folder(args["path"], up=True)
        return [key], (f"upload files from {name} to your Google Drive" if tool == "drive_upload"
                       else f"delete files in {name}")
    if answer == "yes":
        return None
    return [""], {"delete_calendar_event": "delete calendar events",
                  "run_python": "run Python scripts", "run_shell": "run terminal commands",
                  }.get(tool, f"use {tool.replace('_', ' ')}")


def wants_no_more_questions(reply: str) -> bool:
    """"Yes for everything", "don't ask me every time", "stop asking"..."""
    text = (reply or "").lower()
    return bool(_BLANKET.search(text)) and not _LEADING_NO.search(text)


def parse_yes_no(reply: str) -> bool | None:
    """True for a clear yes, False for a clear no, None when it's neither
    (silence, a mumble). A no anywhere wins ("okay, no, wait"), except in
    "no problem" / "no worries", and in "don't ask me again" (a yes to stop
    asking), unless the reply starts with no. "Okay" used to count as a no,
    which silently cancelled the step that would have built a Word document."""
    text = (reply or "").lower().replace("’", "'")
    always = always_answer(text)
    if always:
        return always == "yes"
    if wants_no_more_questions(text):
        return True
    if not _LEADING_NO.search(text):
        text = _REASON.sub("", text)
    if _NO.search(re.sub(r"\bno (problem|worries)\b", "", text)):
        return False
    if _YES.search(text):
        return True
    return None


# 29 Dec: "No, not from the office one. I wanted to send it from my Gmail"
# only got "I won't", and everything had to be said again.
_CORRECTS = re.compile(
    r"\bi (?:want|wanted|mean|meant|asked|need|said)\b|\b(?:instead|rather)\b|"
    r"\bnot (?:from|to|for|on|at|the)\b|\bit should\b|"
    r"\b(?:send|change|make|use|put|set|open|call|move|save|upload|delete|run) (?:it|that|them|the|to|my)\b")
_REFUSES = re.compile(r"\b(?:i )?(?:don'?t|do not|didn'?t)\b[^.,;!?]*|\bi said (?:no|stop|wait)\b|"
                      r"\b(?:no|nope|nah|stop|wait|cancel)\b")


def correction(reply: str) -> str:
    """The reply, when it's a no that goes on to say what is wanted ("No,
    send it to Rahul instead"): the next request. "" for a plain no."""
    text = (reply or "").lower().replace("’", "'")
    if parse_yes_no(text) is not False or always_answer(text):
        return ""
    rest = _REFUSES.sub(" ", text)
    return reply.strip() if len(re.findall(r"[\w']+", rest)) >= 4 and _CORRECTS.search(rest) else ""


_PLAINLY = {                    # tool: (the words, the argument they name)
    "open_app": ("open {}", "name"), "close_app": ("close {}", "name"),
    "open_google": ("open Google {}", "app"), "write_file": ("write {}", "path"),
    "move_file": ("move {}", "source"), "remember": ("remember that {}", "fact"),
    "forget": ("forget what I know about {}", "query"),
    "create_calendar_event": ("add {} to your calendar", "title"),
    "update_calendar_event": ("change {} in your calendar", "event"),
    "draft_email": ("draft an email to {}", "to"), "add_task": ("add {} to your tasks", "title"),
    "complete_task": ("tick off {}", "title"), "set_reminder": ("remind you to {}", "text"),
    "cancel_reminder": ("cancel that reminder", ""), "type_text": ("type for you", ""),
    "create_document": ("write the document {}", "title"),
    "add_to_document": ("change that document", ""),
    "create_google_doc": ("make the Google Doc {}", "title"),
    "delegate_to_claude": ("start that build", ""), "refine_claude_job": ("change that build", ""),
    "build_ui": ("build that screen", ""), "show_visual": ("show that on screen", ""),
}


def describe_action(tool: str, args: dict) -> str:
    """What a confirmation is about, as a verb phrase: 'permanently delete
    notes.txt'. run_python / run_shell carry a `purpose` the model fills in."""
    def short(p) -> str:
        return Path(str(p or "")).name or str(p or "that")

    purpose = str(args.get("purpose") or "").strip().rstrip(".")
    if tool == "delete_file":
        return f"permanently delete {short(args.get('path'))}"
    if tool == "run_python":
        return (f"run a Python script to {purpose}" if purpose
                else "run a Python script on this machine")
    if tool == "run_shell":
        return (f"run a terminal command to {purpose}" if purpose
                else f"run the terminal command {str(args.get('command', ''))[:80]}")
    if tool == "claude_edit_project":
        return f"let Claude change the files in {short(args.get('folder'))}"
    if tool == "send_email":
        subject = str(args.get("subject") or "").strip()
        if args.get("who"):             # themselves (google_services.check_recipient)
            return f"send an email to {args['who']}" + (f" about {subject}" if subject else "")
        return (f"send an email to {args.get('to') or 'them'}"
                + (f" about {subject}" if subject else "") + " from your Gmail")
    if tool == "delete_calendar_event":
        # `about` comes from looking the event up before asking (its title
        # and day): "delete the calendar event Lunch, Saturday 12 December..."
        return f"delete the calendar event {args.get('about') or args.get('event') or ''}".rstrip()
    if tool == "drive_upload":
        return f"upload {short(args.get('path'))} to your Google Drive"
    if tool == "trust_person":
        who = str(args.get("name") or "them").strip()
        return (f"give {who} the same access to everything as you" if args.get("access", True)
                else f"take away {who}'s access")
    # Not asked about as a rule, only once hidden orders were read (core/outside.py).
    if tool in ("open_url", "read_webpage"):
        address = re.sub(r"^[a-z]+://(?:www\.)?", "", str(args.get("url") or ""), flags=re.I)
        return f"open the link to {re.split(r'[/?#]', address)[0] or 'that page'}"
    if tool in _PLAINLY:
        words, key = _PLAINLY[tool]
        what = args.get(key) if key else ""
        return words.format(short(what) if key in ("path", "source") else str(what or "that")[:80])
    return f"use {tool.replace('_', ' ')}"
