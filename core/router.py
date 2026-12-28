"""Which service answers (the reliability phase, the user's choice of 28 Dec).

Simple questions go to a second free service (Groq), everything that acts,
reasons, needs live facts or is about the user goes to Google. When every
Google model is down, the backup carries on in a limited mode: it may look
things up and do what's easily undone; the rest waits for Google.

Decided here in code: no model call, no tokens, no wait. is_simple() lists
what IS simple, so anything unexpected goes to Google. The backup is only
ever offered the tools named here, so nothing it says can run another."""

from __future__ import annotations

import re

from core.toolbox import Toolbox

# Read-only lookups for simple questions.
SIMPLE_TOOLS = ("get_weather", "system_status", "current_time", "define_word")

# Limited mode: reading, and what's easily undone. Not here, so waiting for
# Google: sending, deleting, overwriting, the calendar, code, documents,
# screens, hard maths, and any tool added later. No memory tools: what JARVIS
# remembers never goes to the backup service.
LIMITED_TOOLS = SIMPLE_TOOLS + (
    "web_search", "get_news", "read_webpage", "search_papers", "calculate",
    "open_app", "close_app", "open_url", "open_google", "set_volume", "media_control",
    "set_reminder", "list_reminders", "list_files", "find_files", "read_file",
    "read_document", "inspect_data", "plan_route", "get_calendar_events", "get_emails",
    "read_email", "list_tasks", "drive_search", "drive_read", "read_google_sheet",
    "check_claude_jobs", "show_claude_job", "claude_usage")

MAX_WORDS = 14

_LOOKUP = re.compile(r"\b(?:battery|weather|temperature (?:in|outside)|time is it in|"
                     r"time in|raining|humid\w*)\b", re.I)
_CHAT = re.compile(r"^\W*(?:(?:hi|hello|hey|good (?:afternoon|evening|night)|thanks|"
                   r"thank you)\b.{0,30}|how are you\b.{0,20}|"
                   r"tell me (?:a|another) (?:joke|fun fact|riddle|story)\b.{0,20})$", re.I)
_FACT = re.compile(r"^(?:(?:hey |ok(?:ay)?,? |so,? )*(?:jarvis,? )?)"
                   r"(?:what(?:'s| is| are| was| were)|who(?:'s| is| was| were| wrote| invented| "
                   r"discovered| painted| made)|where(?:'s| is| are)|when (?:was|did|were)|"
                   r"what does .+ mean|define|which (?:country|city|planet|animal))\b", re.I)
_FOLLOW = re.compile(r"^\W*(?:and|what about|how about)\b.{1,40}$", re.I)
# Live, exact, personal or about something said before: Google.
_NOT_SIMPLE = re.compile(
    r"\d|\b(?:my|mine|me|we|our|us|i|i'm|i've|it|that|this|these|those|them|he|she|they|his|her|"
    r"today|tonight|tomorrow|yesterday|now|current\w*|latest|newest|recent\w*|live|price\w*|"
    r"cost\w*|stock\w*|share\w*|score\w*|won|win\w*|match|president|minister|ceo|chief|captain|"
    r"champion|richest|version|release\w*|percent\w*|calculat\w*|equation\w*|solve|prove|"
    r"integral|derivative|formula|why|compare|difference|better|best|detail\w*|step by step|"
    r"(?:the|current|local) time|news|headlines?|status|job|screen|wrong|sure|hindi|marathi)\b", re.I)
_ACTION = re.compile(
    r"\b(?:open|close|play|pause|stop|turn|set|add|make|create|send|delete|remove|write|type|"
    r"run|build|show|find|search|remind|remember|forget|book|cancel|move|change|update|save|"
    r"download|install|email|mail|call|message|draw|plan|read|translate)\b", re.I)


def is_simple(text: str, after_simple: bool = False) -> bool:
    """True only for short small talk, plain lookups and settled general
    knowledge. `after_simple`: the last turn was one too, so "and in
    Mumbai?" belongs to it."""
    text = (text or "").strip().replace("’", "'")
    if not text or not text.isascii() or len(text.split()) > MAX_WORDS or _ACTION.search(text):
        return False
    if _CHAT.match(text):
        return True
    if _LOOKUP.search(text):
        rest = re.sub(r"\b(?:my battery|right now|now|today|current\w*|is it|it)\b", "", text,
                      flags=re.I)
        return not _NOT_SIMPLE.search(rest)
    if _NOT_SIMPLE.search(text) or Toolbox.pick(text) - {"web"}:
        return False
    return bool(_FACT.match(text) or (after_simple and _FOLLOW.match(text)))


def limited_tools(schemas: list[dict], gated=()) -> list[dict]:
    """What the backup may use when Google is down: the list above, less
    anything the user has made ask first."""
    return [t for t in schemas if t["name"] in LIMITED_TOOLS and t["name"] not in gated]
