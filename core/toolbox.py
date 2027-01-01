"""Which tools a request is sent with (the reliability phase).

77 tools are about 10,000 of the 12,500 tokens every request used to carry,
and most requests need none of them or one. Now each request gets the CORE
tools, plus the GROUPS its words point to, plus those of the last two turns
("make it 10 am" belongs to the calendar event just made). No model decides
this: it's a few regular expressions, so it costs no tokens and no wait.

A wrong guess isn't a dead end: the always-sent more_tools lets the model
fetch any group (one extra round trip), so the patterns are generous, and a
tool listed nowhere here is always sent (a new skill can't vanish).

The order is fixed: always-sent tools first, then the groups in the order
below, so Google's prompt cache can go on reusing an unchanged start."""

from __future__ import annotations

import re
import unicodedata
from typing import NamedTuple

CORE = ("get_weather", "web_search", "system_status", "current_time", "open_app",
        "close_app", "set_volume", "media_control", "open_url", "look_at_screen",
        "remember", "recall", "set_reminder", "calculate", "solve_carefully",
        "set_reply_language", "drop_checked_answer", "more_tools")

# Tools that only read or look things up. A turn that used nothing else
# changed nothing, whatever its reply says: on 8 Dec JARVIS called read_file,
# then said "I have updated the visual display... You can see this new
# interface on your screen now", and the user found nothing new.
# 11 Dec: get_calendar_events, then "I've updated it directly now so your
# alert will arrive fifteen minutes before", and nothing had changed: the
# Google reading tools belong here too.
READ_ONLY_TOOLS = frozenset({
    "read_file", "list_files", "find_files", "read_document", "read_visual", "list_visuals",
    "check_claude_jobs", "web_search", "read_webpage", "get_news", "get_weather",
    "search_papers", "define_word", "recall", "search_past_conversations", "list_reminders",
    "system_status", "current_time", "calculate", "inspect_data", "look_at_screen", "where_is",
    "get_calendar_events", "get_emails", "read_email", "list_tasks", "drive_search",
    "drive_read", "read_google_sheet", "claude_usage", "more_tools", "morning_briefing",
})


class Group(NamedTuple):
    about: str              # what more_tools tells the model
    tools: tuple
    words: re.Pattern


def _w(pattern: str) -> re.Pattern:
    return re.compile(rf"\b(?:{pattern})\b", re.I)


RELATIONS = (r"brothers?|sisters?|mother|mom|mum|father|dad|parents?|wife|husband|partner|son|daughter|"
             r"child(?:ren)?|kids?|friends?|cousins?|uncle|aunt|nephew|niece|grand\w+|boss|manager|"
             r"colleagues?|neighbou?rs?|teacher|doctor|girlfriend|boyfriend|fianc\w+|family|roommates?|"
             r"flatmates?|classmates?|(?:\w+-|\w+ )in-law")

GROUPS: dict[str, Group] = {
    "briefing": Group("the briefing on the user's day", ("morning_briefing",),
                      _w(r"brief\w*|good morning|my (?:day|morning)|catch me up|what did i miss")),
    "web": Group("news, reading a web page, definitions",
                 ("get_news", "read_webpage", "define_word"),
                 _w(r"news|headlines?|articles?|web ?(?:page|site)s?|links?|https?|defin\w+|"
                    r"meaning of|what does \w+ mean|look up|read (?:this|that|the) (?:page|site)")),
    "papers": Group("research papers", ("search_papers",),
                    _w(r"papers?|research\w*|stud(?:y|ies)|journals?|arxiv|literature|"
                       r"publications?|citations?|state of the art")),
    "memory": Group("forgetting facts, searching past conversations, 'always yes' answers",
                    ("forget", "search_past_conversations", "standing_answers"),
                    _w(r"always|allowed|(?:ask|asking) me|without asking|stop asking|permissions?|"
                       r"forget|forgot|remember\w*|memor\w+|yesterday|last (?:time|week|night)|"
                       r"earlier|previous\w*|(?:did|have) (?:we|i) (?:talk\w*|discuss\w*|say|said|"
                       r"tell|told|ask\w*)|we (?:talked|discussed|spoke)|the other day")),
    "people": Group("the people in the user's life, knowing a voice, giving somebody the user's own access",
                    ("remember_person", "forget_person", "remember_voice", "trust_person"),
                    _w(r"birthdays?|born|who(?:'s| is| \w+ (?:is|was))|(?:my|our) (?:\w+ )?(?:" + RELATIONS + r")|"
                       r"guests?|owners?|access\w*|trust\w*|users?|voices?|"
                       r"(?:his|her|their|\w+'s) voice|forget (?!about|it|that|this)\w+")),
    "reminders": Group("listing and cancelling reminders",
                       ("list_reminders", "cancel_reminder"),
                       _w(r"remind\w*|alarms?|timers?")),
    "files": Group("files and folders: find, read, write, move, delete",
                   ("list_files", "find_files", "read_file", "write_file", "move_file",
                    "delete_file"),
                   _w(r"files?|folders?|director(?:y|ies)|desktop|downloads?|document\w*|"
                      r"delete|remove|rename|move|copy|save\w*|txt|text file|csv|pdf|notes?")),
    "computer": Group("typing, screenshots, locking the computer",
                      ("type_text", "take_screenshot", "lock_screen"),
                      _w(r"type|typing|write (?:this|that|it) (?:here|in|into)|screen ?shots?|"
                         r"capture|lock|dictat\w+|paste")),
    "code": Group("running Python and shell commands", ("run_python", "run_shell"),
                  _w(r"python|scripts?|code|coding|program\w*|commands?|terminal|shell|"
                     r"powershell|run|execute|install\w*|pip|automat\w+|convert\w*|unzip|"
                     r"zip|compress\w*")),
    "documents": Group("Word documents: write, add to, read, figures",
                       ("create_document", "add_to_document", "read_document",
                        "fill_figure_slots", "remove_figure"),
                       _w(r"documents?|docx?|reports?|word file|(?:that|this|the) file|write[- ]?up|sections?|"
                          r"chapters?|figures?|equations?|thesis|proposals?|letters?|essays?|"
                          r"add (?:a|an|the|some|more)|draft\w*|document\w+|"
                          r"summar(?:y|ies) (?:doc|report)|load cases?")),
    "data": Group("tables of data: inspect, chart, model",
                  ("inspect_data", "chart_data", "quick_model"),
                  _w(r"data|dataset|csv|excel|xlsx|spreadsheets?|charts?|graphs?|plots?|"
                     r"plott\w+|histogram|correlat\w+|regress\w+|predict\w*|columns?|"
                     r"statistics|trends?|model (?:this|that|the|it)|train\w*|parquet")),
    "screens": Group("pages, dashboards, HUDs and pictures on screen",
                     ("show_page", "show_visual", "build_ui", "list_visuals", "read_visual",
                      "generate_image"),
                     _w(r"show\w*|display\w*|visual\w*|ui|user interface|interfaces?|hud|"
                        r"dashboards?|screens?|diagrams?|draw\w*|sketch\w*|pictures?|images?|"
                        r"photos?|illustrat\w+|animat\w+|simulat\w+|pages?|designs?|3d|"
                        r"advanced|nominal|compar\w+|charts?|graphs?|flow ?charts?|widgets?")),
    "maps": Group("where a place is, planning road trips on a map", ("where_is", "plan_route", "show_page"),
                  _w(r"where(?: exactly)? (?:is|are)|where's|address|located|routes?|trips?|maps?|driv(?:e|ing) (?:to|from)|rid(?:e|ing)|bikes?|"
                     r"motorbikes?|motorcycles?|travel\w*|journey|directions?|distance|"
                     r"how far|petrol|fuel|highways?|road|navigat\w+|by car|kilomet\w+|km")),
    "calendar": Group("the user's Google calendar",
                      ("get_calendar_events", "create_calendar_event",
                       "update_calendar_event", "delete_calendar_event", "show_my_day"),
                      _w(r"calendars?|meetings?|events?|schedul\w+|appointments?|agenda|"
                         r"my day|busy|free (?:today|tomorrow|on|at)|resched\w+|invit\w+|"
                         r"(?:move|shift|change|make) (?:it|that|this) (?:to|at|by|\d)|"
                         r"book|calls? (?:with|at)|plans? for|birthday|"
                         r"(?:mon|tues|wednes|thurs|fri|satur|sun)day")),
    "mail": Group("the user's email and to-do list",
                  ("get_emails", "read_email", "draft_email", "send_email", "add_task",
                   "list_tasks", "complete_task"),
                  _w(r"e-?mails?|mails?|inbox|gmail|unread|repl(?:y|ies)|send|sent|messages?|"
                     r"tasks?|to-?dos?|to do list|shopping list")),
    "drive": Group("the user's Google Drive, Docs, Sheets and Slides",
                   ("drive_search", "drive_read", "drive_upload", "create_google_doc",
                    "add_to_google_doc", "create_google_sheet", "read_google_sheet",
                    "add_rows_to_google_sheet", "create_google_slides"),
                   _w(r"google (?:drive|docs?|sheets?|slides?|document|spreadsheet|"
                      r"presentation)|(?:my|the|in|on|to|from) drive|upload\w*|"
                      r"(?:spread)?sheets?|slides?|presentations?|ppt|deck")),
    "google": Group("opening Google apps ready-filled in the browser", ("open_google",),
                    _w(r"google|youtube|gmail|maps|translat\w+|meet|keep|forms?|docs?|"
                       r"sheets?|slides?|drive|songs?|videos?|compose|calendar|e-?mails?")),
    "builds": Group("big app builds in the background, and their progress",
                    ("delegate_to_claude", "refine_claude_job", "check_claude_jobs",
                     "show_claude_job", "cancel_claude_job", "claude_edit_project",
                     "claude_usage", "show_monitor", "redirect_claude_job"),
                    _w(r"claude|monitor\w*|themes?|colou?rs?|sounds?|chimes?|full ?screen|bigger|windows?|redirect\w*|instead|watch|build\w*|built|jobs?|apps? (?:for|that|to|which)|"
                       r"applications?|websites?|web ?apps?|games?|projects?|develop\w*|"
                       r"make (?:it|the|this|that)|refactor\w*|codebase|progress|status|usage|"
                       r"finished|ready|how (?:long|much (?:time|longer))|time (?:is )?left|"
                       r"advanced|prototype\w*|software|tool that")),
}

_OF = {tool: name for name, g in GROUPS.items() for tool in g.tools}


# Typed Hindi and Marathi (spoken Hindi reaches here in English). "कोई नया ईमेल
# आया है क्या?" was answered "I can't see emails" (31 Dec). Beginnings of words,
# without the dots under letters; \b doesn't work after a Devanagari vowel sign.
_DEVANAGARI = re.compile("[\u0900-\u097f]")
HINDI = {name: re.compile("|".join(words.split())) for name, words in {
    "web": "खबर समाचार न्यूज बातम्या वेबसाइट मतलब अर्थ",
    "papers": "रिसर्च शोध",
    "memory": "भूल विसर",
    "people": "भाई बहन पत्नी बीवी दोस्त माँ मां पापा बायको मित्र",
    "reminders": "रिमाइंडर याद आठवण",
    "files": "फाइल फोल्डर डेस्कटॉप",
    "computer": "टाइप स्क्रीनशॉट लॉक",
    "documents": "दस्तावेज डॉक्युमेंट डॉक्यूमेंट रिपोर्ट",
    "data": "डेटा चार्ट ग्राफ",
    "screens": "डैशबोर्ड डॅशबोर्ड स्क्रीन पेज",
    "maps": "रास्ता रास्ते रूट नक्श मैप सफर यात्रा प्रवास",
    "calendar": "कैलेंडर कॅलेंडर मीटिंग बैठक अपॉइंटमेंट",
    "mail": "ईमेल मेल मैसेज संदेश इनबॉक्स टास्क भेज पाठव",
}.items()}


# "Bring all the details on my screen" is not "what's on my screen?".
_ONTO_SCREEN = re.compile(r"\b(?:bring|put|show|display|get|throw|pull|open)\b[^.?!]*\b(?:on ?to|on|to|up on)\s+(?:the|my|your)?\s*screen\b", re.I)
_LOOKS = re.compile(r"\b(?:check|look(?:ing)? at|read|see what|what(?:'s| is| do you see)|tell me what)\b[^.?!]*\bscreen\b", re.I)


def puts_on_screen(text: str) -> bool:
    return bool(_ONTO_SCREEN.search(text or "") and not _LOOKS.search(text))


class Toolbox:
    def __init__(self, registry):
        self.registry = registry

    @staticmethod
    def pick(text: str) -> set[str]:
        """The groups these words point to."""
        text = unicodedata.normalize("NFD", text or "").replace("\u093c", "")          # ख़बर and खबर are one word
        found = {name for name, g in GROUPS.items() if g.words.search(text)}
        if _DEVANAGARI.search(text):
            found |= {name for name, words in HINDI.items() if words.search(text)}
        return found

    @staticmethod
    def groups_of(tools) -> set[str]:
        return {_OF[t] for t in tools if t in _OF}

    def schemas(self, groups) -> list[dict]:
        """The tools to send: always-sent first, then the groups', in a
        fixed order whatever order they were picked in."""
        every = self.registry.schemas()
        by_name = {t["name"]: t for t in every}
        first = [t for t in every if t["name"] not in _OF]
        return first + [by_name[n] for n in dict.fromkeys(n for name, g in GROUPS.items() if name in groups for n in g.tools)
                        if n in by_name]

    def available(self) -> list[str]:
        """Groups with at least one tool loaded."""
        return [n for n, g in GROUPS.items() if any(self.registry.get(t) for t in g.tools)]
