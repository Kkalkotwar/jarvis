"""Asking before destructive tools: what to say, and how to read the answer.

Used by jarvis.py (asking out loud) and core/brain.py (the honest reply
when the answer is no).
"""

from __future__ import annotations

import re
from pathlib import Path

_YES = re.compile(r"\b(yes|yeah|yep|yup|ya|y|sure|ok|okay|alright|all right|fine|"
                  r"go ahead|go for it|do it|proceed|confirm|confirmed|please do|"
                  r"absolutely|of course|affirmative|no problem|no worries)\b")
_NO = re.compile(r"\b(no|nope|nah|n|don't|do not|not now|stop|cancel|wait|hold on|"
                 r"never mind|nevermind|negative)\b")


def parse_yes_no(reply: str) -> bool | None:
    """True for a clear yes, False for a clear no, None when it's neither
    (silence, a mumble). A no anywhere wins ("okay, no, wait"), except in
    "no problem" / "no worries". "Okay" used to count as a no, which
    silently cancelled the step that would have built a Word document."""
    text = (reply or "").lower()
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
    return f"use {tool.replace('_', ' ')}"
