"""Asking before destructive tools: what to say, and how to read the answer.

Used by jarvis.py (asking out loud) and core/brain.py (the honest reply
when the answer is no).
"""

from __future__ import annotations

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
    if wants_no_more_questions(text):
        return True
    if not _LEADING_NO.search(text):
        text = _REASON.sub("", text)
    if _NO.search(re.sub(r"\bno (problem|worries)\b", "", text)):
        return False
    if _YES.search(text):
        return True
    return None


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
        return (f"send an email to {args.get('to') or 'them'}"
                + (f" about {subject}" if subject else "") + " from your Gmail")
    if tool == "delete_calendar_event":
        # `about` comes from looking the event up before asking (its title
        # and day): "delete the calendar event Lunch, Saturday 12 December..."
        return f"delete the calendar event {args.get('about') or args.get('event') or ''}".rstrip()
    if tool == "drive_upload":
        return f"upload {short(args.get('path'))} to your Google Drive"
    return f"use {tool.replace('_', ' ')}"
