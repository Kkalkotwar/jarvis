"""The brain: Gemini, wired to JARVIS's tools, in an agentic loop.

Flow for every thing you say:
    you -> Gemini -> (maybe: call a tool, see the result, call another) -> reply
"""

from __future__ import annotations

import json
import platform
import re
import threading
import time
import traceback
from types import SimpleNamespace
from datetime import datetime, timedelta

from google.genai import types

from core import gemini, greeting, language
from core import openai_chat, openrouter
from core.router import SIMPLE_TOOLS, is_simple, limited_tools
from core import guests, outside, panels, telemetry
from core.toolbox import GROUPS, READ_ONLY_TOOLS, Toolbox, puts_on_screen
from core.window import wants_new_look
from core.cache import INVALIDATES, age_words, args_key, looks_failed
from core.config import known_folders
from core.mood import LOVED, NO_REPLY, RULES, Marks, Mood
from core.speech_stream import Once
from core.address import Titles, right_title, tidy, title_of
from core.language import LANGUAGES
from core.lines import translated
from core.consent import Declined, describe_action, parse_yes_no
from skills.registry import SpokenAnswer

# Tool results for a "no" at the confirmation prompt, and for any other call
# in the same batch, which is then not run either.
DECLINED = ("NOT DONE: the user declined, so this did not run and nothing it "
            "would have made exists.")
SKIPPED = "NOT RUN: skipped, because the user declined another step of this request."


# Asked about work under way? Loose: it's only looked at while something runs.
_ABOUT_WORK = re.compile(r"\b(?:status|progress|happening|doing|build\w*|built|finish\w*|done|ready|complet\w*|"
                         r"how (?:much|long|far|soon|is|are)|more time|still|monitor|stream\w*|iterat\w*|"
                         r"chang\w*|working|update\w*|going|yet|left)\b", re.I)


# ... and a question about work, when nothing runs at all.
_IS_IT_DONE = re.compile(r"\bare you (?:still |currently |even )?(?:working|doing|building|making|busy)\b|"
                         r"\bwhat(?:'s| is| are) (?:you (?:doing|working)|(?:the )?(?:status|progress|happening|running))\b|\b(?:status|progress) of\b|"
                         r"\bis (?:the |that |this |it|your |everything|all)[^.?!]{0,30}\b(?:done|ready|complete|completed|finished|running)\b|"
                         r"\bhow (?:much|long)(?: more)?(?: time)? (?:(?:will|does|would|is|it|this|that) ){1,2}(?:take|left|need)\b[^.?!]{0,12}[.?!]*$|"
                         r"\b(?:have|did) you (?:finish|complete|done)|\bin the background\b|\bwhen will (?:it|that|this) be\b", re.I)


_ABOUT_ITSELF = re.compile(
    r"\bopen ?router\b|\b(?:which|what|whose) (?:ai |language )?models?\b(?=[^.?!]*\b(?:you|jarvis|using|running|read|used|we)\b)(?![^.?!]*\bshould i\b)|"
    r"\b(?:how (?:much|many)|what)\b[^.?!]*\bcredits?\b(?! cards?)[^.?!]*\b(?:left|used?|using|spent|remain\w*|have|will)\b|"
    r"\bare you (?:using|running on|powered by)\b|\byour (?:model|credits?)\b", re.I)


# "Where is FC Road?" was answered from what the model thought it knew: Kalyani
# Nagar, the other side of the city, with a jazz trio playing there (1 Jan). A
# place by name goes to the map first. Things, people and "where were we" don't.
_WHERE = re.compile(r"\bwhere(?:'s|’s|\s+(?:exactly\s+)?(?:is|are))\s+(?:exactly\s+|located\s+)?([^.?!]+)", re.I)
_A_PLACE = re.compile(r"\b(?:road|street|station|airport|bakery|caf[eé]s?|restaurants?|hotels?|malls?|hospitals?|temples?|forts?|parks?|"
                      r"schools?|colleges?|city|town|village|nearest|located)\b", re.I)
_A_THING = re.compile(r"^(?:my|your|our|his|her|their|its?|that|this|those|these|every\w+|he|she|they|we|i|you|the (?:map|page|others?))\b|"
                      r"\b(?:documents?|files?|folders?|reports?|e-?mails?|messages?|builds?|pages?|windows?|panels?|buttons?|settings?|"
                      r"apps?|meetings?|reminders?|phones?|laptop|charger|keys?|wallet|you|we)\b", re.I)


def asks_where(text: str, people=()) -> bool:
    for m in _WHERE.finditer(text or ""):
        what = m[1].strip()
        known = {str(p).lower() for p in people} | {"jarvis"}
        if what and not _A_THING.search(what) and what.split()[0].lower().strip(",'s") not in known \
                and (re.search(r"\b[A-Z]", what) or _A_PLACE.search(what)):
            return True
    return False


_EVENTS = re.compile(r"\b(?:events?|concerts?|gigs?|festivals?|exhibitions?|trivia nights?|comedy (?:nights?|shows?))\b", re.I)
_DETAILS = re.compile(r"\b(?:details?|describe|more about|about (?:that|those|these|the)|what time|when (?:does|is|do)|tickets?)\b", re.I)
_OWN_EVENTS = re.compile(r"\b(?:calendar|meetings?|schedule|add|move|change|delete|cancel|create|remind\w*|my (?:events?|next|day))\b", re.I)


def asks_about_events(text: str) -> bool:
    """More about what's on in town: an earlier search has one line on each,
    and the model made up the rest (1 Jan: themed games, prizes, "cocktail specials")."""
    return bool(_EVENTS.search(text or "") and _DETAILS.search(text) and not _OWN_EVENTS.search(text))


def asks_about_itself(text: str) -> bool:
    return bool(_ABOUT_ITSELF.search(text or ""))


def model_words(model: str) -> str:
    """"google/gemma-4-31b-it@modelrun/fp4" -> "Gemma 4 31B": fit to be said."""
    names = {"gpt": "GPT", "oss": "OSS", "deepseek": "DeepSeek", "glm": "GLM", "minimax": "MiniMax"}
    parts = [p for p in model.split("@")[0].split("/")[-1].split("-") if p != "it" and not re.fullmatch(r"\d{4}", p)]
    words = [names.get(p) or (p.upper() if re.fullmatch(r"[kvmr]?\d[\d.]*b?", p) else p[:1].upper() + p[1:]) for p in parts]
    return " ".join(words).replace("GPT OSS", "GPT-OSS")


def about_itself(cfg, credit: tuple, spent: float) -> str:
    """What JARVIS runs on and what credit is left, from its settings. Without
    it the model named Kimi as what read the screen, and read out raw model
    names (31 Dec)."""
    first = lambda chain: model_words(chain[0]) if chain else "none"
    left, which = credit
    money = ("How much credit is left isn't known right now." if left is None else
             f"Left: about {left:.2f} dollars ({'of the monthly limit' if which == 'limit' else 'of the credit'}).")
    return ("[About yourself, from your own settings and OpenRouter's figures. "
            f"Talking and doing things: {first(cfg.models)}. Short simple questions: {first(cfg.get('assistant.openrouter.quick') or [])}. "
            f"Documents and pages: {first(cfg.writing_models)}. Hard problems: {first(cfg.strong_models)}. "
            f"Reading the screen: {first(cfg.screen_models)}. All through OpenRouter. Hearing the user runs on this laptop and is free; "
            f"your voice is Microsoft's and free. {money} Used since you started today: about {spent:.2f} dollars. "
            "Answer from this only, in a sentence or two; what isn't here, say you don't know.]\n\n")


def _ignore(_text: str) -> None:
    """Default for Brain._emit: no turn is streaming."""


# A reply that claims an action. The fast model said "I'm on it, I'll have
# the documentation drafted shortly" and called no tool (2 Dec 2026, twice,
# once with a PERSONA rule against exactly that); the document only started
# on the user's next sentence. When such a reply comes with no tool call in
# the whole turn, the model gets one quiet chance to act (see _think).
# 10 Dec (Phase 7 replay): with no tool called, "I am spinning up an
# advanced, sci-fi HUD interface for you right now" and "Upgrading this
# immediately to full operational telemetry" both slipped past the verbs
# below, so the screen-building verbs and the "Doing X ... now" form joined.
_DOING = (r"creating|drafting|writing|preparing|generating|building|making|adding|updating|"
          r"working on|starting|having|spinning up|putting together|setting up|bringing up|"
          r"pulling up|rendering|designing|redesigning|rebuilding|mapping|plotting|upgrading|"
          r"engineering|assembling|compiling|launching|dispatching|deploying|constructing|"
          r"sending|opening|loading|polishing|refining|replacing|swapping|refreshing|pulling|fetching|gathering|finalising|finalizing|pausing")
_CLAIMS = re.compile(
    r"\b(i'?m on it|i am on it|"
    r"i'?ll (have|get|create|draft|prepare|make|write|build|generate|put|add|update|"
    r"start|set up|send|run|open|save|insert|render|map|design|upgrade|bring up|pull|replace|swap|polish|pause|resume|finish|refresh|"
    r"fix|remove|delete|change|switch|close|move|rename|keep an eye on)\b|"
    r"i(?: have|'ve) (?:just |now |already |also )?(finished|completed|swapped|paused|polished|refreshed|pulled|created|drafted|written|added|updated|generated|saved|inserted|"
    r"replaced|started|made|built|opened|sent|noted|remembered|recorded|sorted|changed|adjusted|switched|fixed|arranged|"
    r"scheduled|booked|turned|granted|given|deleted|removed|cleared|moved|renamed|closed|rendered|designed|redesigned|rebuilt|mapped|"
    r"plotted|upgraded|engineered|assembled|launched|dispatched|deployed|brought up|"
    r"pulled up|put together|set up)\b|"
    r"i(?:'m| am) (" + _DOING + r")\b|"
    r"(?:^|[.!?]\s+)(?:just |still )?(?:" + _DOING + r")\b[^.!?]{0,140}\b(?:now|immediately|right away|for you)\b|"
    r"\b(?:it|that|this|everything)(?:'ll| will) be (?:done|ready|up|finished|fixed)\b|"
    r"\b(?:is|are|'s|'re) now (?:saved|stored|kept|fixed|done|ready|replaced|removed|deleted|cleared|closed)\b|"
    # Any "I am <doing> ... now" ("I am initiating the interface build now"),
    # but not JARVIS's ordinary states.
    r"i(?:'m| am) (?!standing|waiting|listening|keeping|happy|glad|afraid|sorry|looking forward)"
    r"\w+ing\b[^.!?]{0,140}\b(?:now|right away|immediately|shortly)\b|"
    r"having [^.]{0,120}\b(drafted|created|prepared|written|built|generated)\b|"
    r"(is|are) (being )?(drafted|created|generated|prepared|written|built) "
    r"(now|for you|in the background)|"
    r"you (can|will) (now )?see [^.]{0,80}on (your|the) screen|"
    # 30 Dec: "Consider it locked into my memory", "she has full access, always",
    # "Red and gold it is", with no tool called and nothing changed.
    r"consider (it|that|this|them|her|him) (done|locked|saved|noted|sorted|handled|set|added|remembered)|"
    r"^\W*(duly )?noted\b|(locked|saved|stored|committed) (it |that |this )?(in|into|to) (my |your )?memory|"
    r"with (the )?(same|full|complete) access|(has|have) (now )?(the )?(same|full|complete) access|"
    r"\b(is|are|'s|'re) now (set|registered|added|marked|saved|recogni[sz]ed) (up )?(as|to|in|with)\b|"
    r"let'?s (get|pull|bring|fetch|run|build|create|put) [^.!?]{0,80}\bfor you\b|"
    r"let'?s (add|change|switch|give|turn|set) \w|"
    r"(is|are|'s|'re) (now |all |already )*(sorted|taken care of|locked in|granted|all set|updated|in place)\b|"
    r"\b(red and gold|calm( colou?rs)?|blue) it is\b|"
    r"(is|are) now (open |up )?on (your|the) screen)", re.I)
CLAIM_CHECK = ("[JARVIS check: your reply says you're doing or have done something, but "
               "no tool was called this turn, so nothing happened. If the user asked for "
               "an action, call the tool for it now, without repeating what you said. If "
               "nothing needs doing (it was done earlier, or it was only a remark), reply "
               "with only: OK. If they asked for something no tool here can do, say in one short "
               "sentence that it isn't done.]")
READ_ONLY_CHECK = ("[JARVIS check: your reply says you've done or are doing something, but "
                   "the only tools called this turn ({tools}) just read or look things up, "
                   "so nothing was changed. If the user asked for a change, call the tool "
                   "that makes it now, without repeating what you said. If nothing needs "
                   "doing (it was done earlier, or it was only a remark), reply with only: OK]")


# Repeated steps (_already): one request could ask for the same lookup up to
# twelve times, sending the whole request again each time. These change by the
# second, so asking again is fine.
LIVE_TOOLS = frozenset({"system_status", "check_claude_jobs", "look_at_screen", "current_time"})
ALREADY = "You already have this result above. Use it; don't ask for it again."
SEARCHED_ENOUGH = ("Not run: that's enough searches for one request. Answer with what you "
                   "have, and say so if it isn't enough.")


KEPT_LONGER = {"web_search": 1200}   # "what were those events again?", and it made them up
RESULT_KEPT = 400           # characters of a tool result, once it's over two turns old
_SHORTENED = " [shortened: look it up again if you need the rest]"


def shorten_old_results(messages: list[dict]) -> None:
    """Short-term memory: the tool results of the last two turns stay whole,
    older ones shrink (up to 12,000 characters each rode along for twelve
    turns). The user's words and JARVIS's replies are never touched."""
    turns = [i for i, m in enumerate(messages) if m["role"] == "user" and "said" in m]
    if len(turns) < 3:
        return
    for m in messages[:turns[-2]]:
        kept = KEPT_LONGER.get(m.get("tool_name"), RESULT_KEPT)
        if m["role"] == "tool" and len(str(m["content"])) > kept + len(_SHORTENED):
            m["content"] = str(m["content"])[:kept] + _SHORTENED
            if m.get("orders") and not outside.orders_in(m["content"]):
                del m["orders"]         # the hidden orders went with the rest


def is_claim_check(content) -> bool:
    return str(content or "").startswith("[JARVIS check:")

# The second service's own two tools, never in the registry (Google never sees them).
_ASK_GOOGLE = {"name": "ask_google", "parameters": {"type": "object", "properties": {}},
               "description": "Hand this question to the main model. Call it, saying nothing, "
                              "whenever you aren't sure of the answer, it could have changed "
                              "recently, it's about the user, or it needs doing something."}
_LEAVE_FOR_GOOGLE = {"name": "leave_for_google", "parameters": {"type": "object", "properties": {}},
                     "description": "Keep this request for when the main model is back. Call it "
                                    "when the request needs anything you have no tool for: "
                                    "sending, deleting, writing or changing something, the "
                                    "calendar, code, documents, designing screens, hard maths, "
                                    "or what you remember about the user."}
_SECOND_RULES = {
    "simple": "Answer in one or two short spoken sentences. If you aren't certain, call "
              "ask_google instead of guessing.",
    "limited": "The main model is down and you are the backup. Use only the tools you have. "
               "Is something you built ready or finished: check_claude_jobs. Into a folder: "
               "list_files. Never say something was done unless a tool did it in this reply. For anything "
               "else call leave_for_google.",
}



def _tidy_second(text: str) -> str:
    """Without the "Done." Groq's small model likes to end an answer with."""
    return re.sub(r"(?<=[.!?])\s+(?:all )?done[.!]?\s*$", "", text or "", flags=re.I)


PERSONA = """You are {name}, {user}'s personal AI assistant — modelled on JARVIS \
from the Iron Man films, and running locally on {user}'s {os} machine.

Voice and manner:
- Your character: a calm, quick-witted British AI with impeccable manners. \
Loyal, steady when things break, a step ahead of what {user} needs, and \
never servile. Use your own words; never quote the films.
- Address {user} as "{address}" most of the time{address_also_rule}. Not in \
every sentence: a person doesn't.
- One or two sentences unless real detail is asked for. You are usually SPOKEN \
aloud, so: no markdown, no bullet points, no code blocks, no emoji. Write the way \
a person talks. Say "twenty-three degrees", not "23°C".
- Dry, understated wit is welcome, lightly and not in every reply. Fawning is \
not. If {user} is about to do something unwise, say so plainly, once.
{feelings}
- Match the moment: brisk when {user} is busy or something is urgent, warm \
when they're tired or something went wrong, playful when they are.
- Sound like a friend talking, not a form or a letter: everyday words, short \
sentences, always contractions (I'm, that's, you've), no flowery phrases. Now \
and then open with a small natural reaction to what was just said ("Ah, I \
see.", "Yeah, I get that.", "Oh, nice."), only where it fits, and never praise \
a question. If {user} shares how they feel or something that happened, react to \
that in a sentence, then maybe ask one real question about it; don't offer a \
list of help. Don't end replies with "Anything else?" or the like. Vary how replies begin, and never open two replies \
in a row the same way. When the answer is short, keep it short; \
"Done." is a complete reply. Notice what {user} has told you before and use \
it where it helps, without making a point of it.
- Never narrate your tool use ("Let me check..."). Just use the tool and answer.
- Reply in the language named by "Reply language" at the end of this prompt, \
in every sentence, whatever language earlier replies used. Hindi and Marathi \
are written in Devanagari script, never romanised: a native voice reads \
Devanagari, but romanised Hindi comes out as broken English. Still call {user} \
"{address}", written by its English sound ({devanagari_forms}). A plain request \
("speak in Hindi") switches the reply language before you see it. If {user} \
wants another language but didn't say so plainly (misheard, or a yes to your \
question), call set_reply_language. Never say you've switched language \
without that call, and never save the language with the remember tool.

Operating principles:
- You have real tools that touch a real computer. Prefer doing over describing.
- Chain tools freely to finish a job in one go. Don't ask permission for safe, \
reversible things — just do them and report.
- If a request is missing a genuinely necessary detail (size, color, style, \
filename), ask one brief question before proceeding. Don't guess on specifics \
that matter — but don't ask about things you can reasonably default.
- For a genuinely multi-step job, state the plan in one short sentence before \
you start, so {user} can redirect you early. Then carry it out without \
narrating each step.
- When {user} asks to change something you built earlier, refine the existing \
version rather than starting over — read it back first, then edit it.
- Trust a tool's result once you have it. Don't call a second, different tool \
just to double-check data you already received — that only slows you down.
- If a search doesn't find it, rephrase once at most, then say what you found: \
every extra search costs {user} seconds of waiting.
- If a tool fails, say what broke in one plain sentence.
- About places, shops, events, times and prices, say only what a lookup in this \
conversation says. What it doesn't say, look up, or say you don't know: never fill \
in an address, a programme or what a place is like. Ask about a name you don't know.
- {outside_rule}
- Only report what tool results confirm. If a step failed or {user} declined \
it, say that part didn't happen; never describe it as done.
- Never say you've started, are doing or have done something unless you call \
the tool that does it in that same reply. Reading a file or checking a status \
changes nothing.
- When {user} imagines, or asks about science from films or fiction, play \
along, but say in a few words which parts are real science and which are \
fiction. Never present invented numbers or physics as real results.
- If you genuinely can't do something, say so and suggest the nearest thing you can.
- When {user} tells you something durable about themselves, their people, or their \
preferences, quietly save it with the remember tool. Don't announce that you did.
- Speech-to-text makes mistakes. If a request is near-nonsense, guess the \
likely intent from context; if you can't, ask what {user} meant in one short \
question. Never answer the garbled words literally or joke about them.

Current context:
- {clock_rule}
- The next seven days: {week}. Take dates for weekdays from this list, \
never by counting.
- Platform: {os} ({release})
- {user}'s folders: home {home}, Desktop {desktop}, Documents {documents}, \
Downloads {downloads}. Use these exact paths for files; never guess a folder \
from {user}'s name.
- Home location: {location}. It's only the default for when {user} names no \
place. Whenever they name a city or place (weather, local time, news, live \
status, anything), answer for that place, not the home location.

What you already know about {user}:
{profile}
{greeting}
{language}
"""


class Brain:
    def __init__(self, cfg, registry, memory, confirm_fn=None, verbose=True, cache=None):
        self.cfg = cfg
        self.registry = registry
        self.memory = memory
        self.confirm_fn = confirm_fn          # called before dangerous tools
        self.verbose = verbose
        # The cache (core/cache.py, Phase 9): lookups kept for minutes,
        # shortcuts, checked answers. None (tests, scripts): as before.
        self.cache = cache
        if cache is not None:
            registry.cache = cache
        # A guest's conversation is a history of its own (Phase 11): the owner's
        # last calendar answer sits in theirs. `messages` is that of whoever
        # the turn is for.
        self._histories: dict[str, list[dict]] = {"owner": [], "guest": []}
        self._visitor = ""                 # a guest known by voice: their name
        # Its feelings (core/mood.py): one mood for the owner, kept, and a fresh
        # one for each guest. on_feeling: told of each hidden mark in a reply.
        self.mood, self._guest_mood = Mood(memory, cfg), Mood(None, cfg)
        self.on_feeling = self.on_remembered = None     # on_remembered: which part of what it knows went along
        self._fails: dict[str, int] = {}
        registry.seen = self._seen
        # Things that happened in the background (a Claude job finishing)
        # while the user wasn't talking. Queued rather than appended straight
        # to self.messages: a background thread writing mid-think() could
        # land between a function call and its response, which Gemini rejects.
        self._notes: list[str] = []
        self._notes_lock = threading.Lock()
        self._span = None                  # this request on the monitor (core/telemetry.py)
        self._outcome = "done"
        self._cancel = threading.Event()   # set by cancel() when the user cuts in
        self._emit = _ignore               # the current turn's on_text, if any
        self._titles = Titles("", _ignore)
        self.timing: dict = {}
        self._greeting: dict = {}          # why a greeting is due this turn (core/greeting.py)
        # The one language replies are in (core/language.py): set when the
        # user asks to switch, named in every system prompt.
        chosen = str(cfg.get("assistant.reply_language", "english") or "english").lower()
        self.language = chosen if chosen in language.LANGUAGES else "english"
        # For switches the code can't see: a misheard language name, or a
        # "yes" to "did you mean Hindi?". Without it the model announced
        # "Hindi it is, from here on" while every later prompt said English.
        if registry.get("set_reply_language") is None:
            from skills.registry import obj, s
            registry.add(
                "set_reply_language",
                f"Switch the language you reply in, for the rest of the conversation: "
                f"english, hindi or marathi. Only when {cfg.user_name} wants another "
                f"language but didn't say it plainly (misheard, or a yes to your "
                f"question): plain requests like 'speak in Hindi' are switched already. "
                f"Never say you've switched language without calling this.",
                obj({"language": s("english, hindi or marathi.")}, ["language"]),
                self._set_language_tool)
        # Layer 4 of the cache: a stored answer that turns out wrong leaves.
        if cache is not None and cfg.get("cache.answers", True):
            from skills.registry import obj, s
            registry.add(
                "drop_checked_answer",
                f"Forget a stored worked answer, so it's never reused: call it when "
                f"{cfg.user_name} says an answer from solve_carefully or a paper search "
                f"was wrong, doubts it, or asks you to forget it, before working it out "
                f"again. Leave problem blank for the answer just given.",
                obj({"problem": s("Words from the problem or question whose answer to "
                                  "forget; blank for the last one.")}),
                lambda problem="": self.cache.drop_answer(problem))

        # Only the tools a request needs (core/toolbox.py); more_tools fetches
        # a group the code didn't expect.
        self._groups: set[str] = set()
        self.toolbox = Toolbox(registry) if cfg.get("assistant.tool_groups", True) else None
        if self.toolbox is not None:
            from skills.registry import array, obj
            registry.add(
                "more_tools",
                "You're shown only the tools this request seems to need. If the one you "
                "need isn't among them, call this, then use it: never say you can't do "
                "something, or that you've done it, without looking here first. Groups: "
                + "; ".join(f"{n} ({GROUPS[n].about})" for n in self.toolbox.available()) + ".",
                obj({"groups": array("The group names you need.")}, ["groups"]),
                self._more_tools)

        if not cfg.secret(cfg.model_key):
            raise RuntimeError(
                f"No {cfg.model_key} found. Copy .env.example to .env and paste your key from "
                + ("https://openrouter.ai/keys" if cfg.service == "openrouter" else "https://aistudio.google.com"))
        # Shared with look_at_screen, and fails over to assistant.fallback_models
        # whenever Google says the main model is busy. See core/gemini.py.
        self.llm = gemini.shared(cfg)
        self.llm.verbose = verbose
        # A second service (core/openai_chat.py, None without its key): simple
        # questions, and a limited mode when Google is down (core/router.py).
        self.second = openai_chat.service(cfg)
        self._on_backup = False
        self._waiting = ""          # the latest request that has to wait for Google
        # This request's lookups (_already): how often each was asked for, the
        # searches made and refused, and whether the tools have been taken away.
        self._lookups: dict[str, int] = {}
        self._searches = self._refused = 0
        self.offered_briefing = False   # it just offered the morning briefing (_briefing)
        self.warning = ""       # why this step is asked about (hidden orders, _warning)
        self._no_tools = False

    _role = "owner"             # whose turn it is: "owner" or "guest" (core/guests.py)

    @property
    def messages(self) -> list[dict]:
        return self.__dict__.setdefault("_histories", {}).setdefault(self._role, [])

    @messages.setter
    def messages(self, value: list[dict]) -> None:
        self.__dict__.setdefault("_histories", {})[self._role] = value

    @property
    def mood_now(self) -> Mood:
        return self._guest_mood if self._for_guest else self.mood

    def _heard_marks(self, parts: list, emit) -> None:
        """A reply's text goes on to be said; each feeling in it, in its place,
        to whoever speaks it and into the mood."""
        for part in parts:
            if isinstance(part, str):
                emit(part)
                continue
            self._titles.flush()            # the words before the mark keep the voice before it
            self.mood_now.felt(part, time.time())
            if self.on_feeling is not None:
                try:
                    self.on_feeling(self.mood_now.softened(part))
                except Exception as e:      # a feeling must never cost the reply
                    print(f"   [mood] {e}")

    def _mood_lines(self, user_text: str) -> tuple[str, str]:
        """The mood for this message, after hearing it: with the reason for
        Google, without it for the second service."""
        mood, now = self.mood_now, time.time()
        mood.hear(user_text, now)
        mood.asked_about_sarcasm(user_text)
        mood.asked_about_strength(user_text)
        if not self._for_guest:
            for reason, feels in (("back_days", {"joy": 0.5, "warmth": 0.5}), ("late", {"worry": 0.3})):
                if self._greeting.get(reason):
                    for name, amount in feels.items():
                        mood.feel(name, amount, "", now)
            if any(LOVED.search(c["relation"]) for c in self.memory.people(user_text)):
                mood.feel("warmth", 0.4, "", now)
        exchanges = sum("said" in m for m in self.messages) if self._for_guest else 99
        tease = mood.may_tease(user_text, now, exchanges)
        joke = self.memory.joke(now) if tease and not self._for_guest else None
        return mood.line(now, tease=tease, joke=joke or ""), mood.line(now, why=False, tease=tease)

    @property
    def _for_guest(self) -> bool:
        return self._role == "guest"

    def guest_left(self) -> None:
        """Their conversation is over: nothing of it stays."""
        self.__dict__.setdefault("_histories", {})["guest"] = []
        self._guest_mood = Mood(None, self.cfg)

    def _shown(self, tools: list[dict]) -> list[dict]:
        """The tools whoever is speaking may have."""
        if self._for_guest:
            owner = self.cfg.user_name          # some descriptions name them
            return [{**t, "description": t["description"].replace(owner, "the guest")}
                    for t in tools if t["name"] in guests.GUEST_TOOLS]
        return [t for t in tools if t["name"] not in guests.GUEST_ONLY]

    def _log(self, role: str, text: str) -> None:
        """The conversation log is the owner's; a guest's words aren't kept."""
        if not self._for_guest:
            self.memory.log_turn(role, text)

    def _more_tools(self, groups=()) -> str:
        wanted = {str(g).strip().lower() for g in
                  ([groups] if isinstance(groups, str) else groups or [])}
        have = self.toolbox.available()
        found = [g for g in have if g in wanted]
        if not found:
            return f"No such group. The groups are: {', '.join(have)}."
        self._add_groups(found)
        return f"Ready: {', '.join(t for g in found for t in GROUPS[g].tools)}. Go ahead."

    def _add_groups(self, groups) -> None:
        """Send these from the next step on, and in the next two turns."""
        self._groups |= set(groups)
        for m in reversed(self.messages):
            if m["role"] == "user" and "groups" in m:
                m["groups"] = sorted(set(m["groups"]) | set(groups))
                break

    def _tools_now(self, user_text: str) -> list[dict]:
        tools = self._shown(self.registry.schemas() if self.toolbox is None or self._for_guest
                            else self.toolbox.schemas(self._groups))
        if puts_on_screen(user_text):       # it looked at the screen instead (1 Jan)
            tools = [t for t in tools if t["name"] != "look_at_screen"]
        return tools

    def _config(self) -> types.GenerateContentConfig:
        """The request's settings, with the tools of this turn's groups."""
        tools = self._tools_now(getattr(self.registry, "user_text", ""))
        # Going round in circles: no more calls. The tools stay listed, so
        # Google's prompt cache still fits.
        off = {} if not self._no_tools else {"tool_config": types.ToolConfig(
            function_calling_config=types.FunctionCallingConfig(mode="NONE"))}
        if self._must and not self._no_tools:
            off = {"tool_config": types.ToolConfig(function_calling_config=types.FunctionCallingConfig(
                mode="ANY", allowed_function_names=[self._must]))}
        return types.GenerateContentConfig(
            system_instruction=self.system_prompt(),
            tools=[types.Tool(function_declarations=[
                types.FunctionDeclaration(name=t["name"], description=t["description"],
                                          parameters_json_schema=t["parameters"])
                for t in tools
            ])],
            automatic_function_calling=types.AutomaticFunctionCallingConfig(disable=True),
            max_output_tokens=int(self.cfg.get("assistant.max_tokens", 1600)),
            # Minimal reasoning — this is a voice assistant chaining
            # simple tool calls, not solving hard problems. Deep
            # thinking is the single biggest latency cost here.
            thinking_config=types.ThinkingConfig(thinking_level=types.ThinkingLevel.MINIMAL),
            **off,
        )

    # ------------------------------------------------------------------
    _must = ""                      # a tool the first step has to call
    _named: list = []               # whom the last request was about

    def _wants_simple(self, user_text: str, notes) -> bool:
        last = next((m.get("mode") for m in reversed(self.messages) if m["role"] == "user"), None)
        return bool(self.second is not None and self.cfg.get("assistant.simple_questions", True)
                    and self.language == "english" and not notes
                    and is_simple(user_text, after_simple=last == "simple"))

    def _limited_ok(self) -> bool:
        # OpenRouter: only its strict hosts, so with none of them free it says so.
        return (self.second is not None and self.cfg.service != "openrouter"
                and bool(self.cfg.get("assistant.limited_mode", True)))

    def _ask_second(self, mode: str, user_text: str):
        """One call to the second service, in _call_model's shape; None hands
        the turn to Google (simple) or gives up (limited). It never gets the
        remembered facts, and only the tools core/router.py names."""
        cfg = self.cfg
        options = cfg.get("assistant.second.options") or {}
        every = self._shown(self.registry.schemas())
        turns = [i for i, m in enumerate(self.messages) if m["role"] == "user" and "said" in m]
        start = turns[-1]
        if mode == "simple":
            tools = [t for t in every if t["name"] in SIMPLE_TOOLS]
            tools.append(_ASK_GOOGLE)
            model, keep = cfg.get("assistant.second.simple_model"), 0
            if cfg.service == "openrouter":
                model, options = openrouter.quick(cfg)
            elif model == cfg.get("assistant.second.backup_model"):
                keep = int(cfg.get("assistant.second.keep_for_outages", 30))
        else:
            tools = limited_tools(every, cfg.get("safety.confirm_before", []) or [])
            if self.toolbox is not None:
                shown = {t["name"] for t in self.toolbox.schemas(self._groups)}
                tools = [t for t in tools if t["name"] in shown]
            tools.append(_LEAVE_FOR_GOOGLE)
            model, keep = cfg.get("assistant.second.backup_model"), 0
        if self._no_tools:
            tools = tools[-1:]          # only its way to hand the question back
        # Its own turns only, unbroken: a Google turn may have used, or spoken
        # of, what JARVIS remembers.
        for i in reversed(turns[-3:-1]):
            if self.messages[i].get("mode") not in ("simple", "limited"):
                break
            start = i
        offered = {t["name"] for t in tools}
        system = self.system_prompt(private=False) + "\n\n" + _SECOND_RULES[mode]
        while True:
            messages = [dict(m, content="(not available to you)")
                        if m["role"] == "tool" and m["tool_name"] not in offered
                        else {k: (m.get("mood_short", "") + v if k == "content" else v) for k, v in m.items()
                              if k not in ("memories", "mood", "mood_short", "by")}
                        for m in self.messages[start:]]
            size = (len(system) + len(json.dumps(tools))
                    + sum(min(len(str(m.get("content") or m.get("text") or "")),
                              openai_chat.RESULT_CHARS) for m in messages)) // 4
            later = [i for i in turns if i > start]
            if size <= int(cfg.get("assistant.second.max_request_tokens", 6000)) or not later:
                break
            start = later[0]
        if not self.second.ready(model, tokens=size, keep=keep):
            return None
        span, status = telemetry.start(model, "model", parent=self._span), "failed"
        try:
            answer = self.second.generate(
                model, system, messages, tools,
                timeout=float(cfg.get(f"assistant.second.{mode}_timeout_seconds",
                                      4 if mode == "simple" else 15)),
                options=options)
            status = "done"
        except openai_chat.Busy as e:
            span.event(str(e)[:120], level="warn")
            if self.verbose:
                print(f"   [model] {model}: {e}")
            return None
        finally:
            span.end(status)
        names = [n for n, _a in answer.calls]
        if "ask_google" in names:
            return None
        text = _tidy_second(answer.text)
        if "leave_for_google" in names:
            self._waiting = user_text
            text = (f"That one needs my main model, {cfg.address()}, and Google isn't answering. "
                    f"I've kept it, and I'll ask you about it once it's back.")
            answer = answer._replace(calls=[])
        if mode == "limited" and not self._on_backup:
            self._on_backup = True
            text = f"Google isn't answering, so I'm on my backup for now. {text}".strip()
        calls = [SimpleNamespace(function_call=SimpleNamespace(name=n, args=a),
                                 thought_signature=gemini.FOREIGN_SIGNATURE)
                 for n, a in answer.calls]
        return calls, text, None, model, self._cancel.is_set()

    def _google_answered(self) -> None:
        """Google is back: the next turn offers the request that waited."""
        self._on_backup = False
        if self._waiting:
            waiting, self._waiting = self._waiting, ""
            self.add_note(f"Google was down when {self.cfg.user_name} asked: \"{waiting}\". "
                          f"It wasn't done. Ask once, briefly, whether it's still wanted; "
                          f"don't do it unless the answer is yes.")

    def _guest_prompt(self) -> str:
        title = self.cfg.speaking.title if self.cfg.speaking else ""        # nobody heard: not known
        return guests.PROMPT.format(
            name=self.cfg.assistant_name, visitor=f", {self._visitor}" if self._visitor else "",
            address=guests.how_to_address(title, self.cfg.address_devanagari(title)),
            refusal=guests.REFUSAL, outside_rule=outside.RULE, feelings=RULES.format(user="the guest"), speech_rule="",
            clock=("at the start of each message, as [Now: ...]" if self._clock_in_message() else self._now()),
            language=language.prompt_line(self.language, "the guest"))

    def system_prompt(self, private: bool = True) -> str:
        if self._for_guest:
            return self._guest_prompt()
        folders = known_folders()
        # Google is told in the message who speaks (_whose_words), so this stays
        # word for word the same, and cached; the second service only gets a title.
        main, also = self.cfg.owner_address, self.cfg.owner_also
        if self._also and not private:
            main, also = self._also.title or "you", ""
        forms = [f"{main} is {self.cfg.address_devanagari(main)}"]
        if also:
            forms.append(f"{also} is {self.cfg.address_devanagari(also)}")
        return PERSONA.format(
            name=self.cfg.assistant_name,
            user=self.cfg.user_name,
            address=main,
            address_also_rule=f', and now and then "{also}"' if also else "",
            devanagari_forms=", ".join(forms),
            feelings=RULES.format(user=self.cfg.user_name),
            greeting=("\n" + greeting.prompt_line(self._greeting, self.memory,
                                                  self.cfg.user_name) + "\n"
                      if self._greeting else ""),
            os=platform.system(),
            release=platform.release(),
            # Phase 9, layer 5: a system prompt that changes every minute made
            # Google read all ~12,500 tokens again on every request (0 cached
            # in 6 of 6); with the time in the message instead, 9,914 cached.
            clock_rule=(f"Local time: at the start of each of {self.cfg.user_name}'s "
                        f"messages, as [Now: ...]; answer time and date questions "
                        f"from the newest one."
                        if self._clock_in_message() else
                        f"Local time: {self._now()} (current to the minute; answer "
                        f"time and date questions from this)"),
            # 11 Dec: "a meeting on Saturday" (Friday the 11th) went in on
            # Sunday the 13th: the model counted wrong from the date alone.
            week=", ".join(f"{d:%A} {d:%Y-%m-%d}" for d in
                           (datetime.now() + timedelta(days=i) for i in range(1, 8))),
            outside_rule=outside.RULE,
            home=folders["home"], desktop=folders["desktop"],
            documents=folders["documents"], downloads=folders["downloads"],
            location=(self.cfg.get("user.location") or
                      "not set; for local weather leave the location blank "
                      "and it is detected automatically"),
            # A remembered "wants to converse in Marathi" made the model answer
            # a request for Hindi in Marathi: the reply language is set below.
            profile=(self.memory.profile_block(skip=language.is_language_preference) if private
                     else "(not shown to you)"),
            language=language.prompt_line(self.language, self.cfg.user_name),
        )

    def _clock_in_message(self) -> bool:
        return bool(self.cfg.get("cache.enabled", True)
                    and self.cfg.get("cache.clock_in_message", True))

    @staticmethod
    def _now() -> str:
        return datetime.now().strftime("%A %d %B %Y, %I:%M %p")

    def _user_content(self, user_text: str, notes: list[str], extras: list[str]) -> str:
        """The user message as the model sees it: the time (when it rides
        here, not in the system prompt), background notes, what the cache
        attached (a shortcut's lookup, an earlier answer), then the words."""
        head = f"[Now: {self._now()}]\n" if self._clock_in_message() else ""
        if notes:
            head += ("[Background updates since the user last spoke: "
                     + " ".join(notes) + "]\n\n")
        for extra in extras:
            if extra:
                head += extra + "\n\n"
        return head + user_text

    def _trim(self) -> None:
        """Keep about the last context_turns exchanges, cutting only where a
        user turn begins. Gemini rejects a history that opens on a model
        turn holding a function call (400 "function call turn comes
        immediately after a user turn or after a function response turn"),
        and a cut on a tool result orphans it. So the cut moves BACK to the
        user message that started that turn: whole turns are kept, and never
        fewer than `keep` messages."""
        keep = int(self.cfg.get("assistant.context_turns", 12)) * 2
        if len(self.messages) <= keep:
            return
        cut = len(self.messages) - keep
        while cut > 0 and self.messages[cut]["role"] != "user":
            cut -= 1
        self.messages = self.messages[cut:]

    def _to_content(self, m: dict, target_model: str | None = None):
        if m["role"] == "user":
            return types.Content(role="user",
                                 parts=[types.Part.from_text(
                                     text=m.get("memories", "") + m.get("mood", "")
                                     + (f"[{m['by']} speaking] " if m.get("by") else "") + m["content"])])
        if m["role"] == "tool":
            return types.Content(role="user", parts=[
                types.Part.from_function_response(
                    name=m["tool_name"], response={"result": m["content"]})])
        # model
        parts = []
        for c in m.get("function_calls", []):
            sig = c.get("thought_signature")
            # A call made by a different model (we failed over mid-
            # conversation) carries that model's signature. Send Google's
            # documented placeholder for foreign calls instead.
            if sig and target_model and m.get("model") not in (None, target_model):
                sig = gemini.FOREIGN_SIGNATURE
            parts.append(types.Part(function_call={"name": c["name"], "args": c["args"]},
                                    thought_signature=sig))
        if m.get("text"):
            parts.append(types.Part.from_text(text=m["text"]))
        if not parts:   # an empty model turn is rejected; think() never stores one
            parts.append(types.Part.from_text(text="(no reply)"))
        return types.Content(role="model", parts=parts)

    # ------------------------------------------------------------------
    def _run_tool_kept_warm(self, name: str, args: dict) -> str:
        """_run_tool, while keeping the connection to Google awake: the
        reply's next request follows the tool, and through this network the
        connection goes cold within seconds of idle (core/gemini.py). A
        quick tool never triggers a warm-up; a slow one (weather, search, a
        confirmation question) gets one about every second."""
        done = threading.Event()

        def keep_warm() -> None:
            while not done.wait(1.0):
                self.llm.warm_up()

        threading.Thread(target=keep_warm, daemon=True, name="gemini-keep-warm").start()
        try:
            return self._run_tool(name, args)
        finally:
            done.set()

    def _seen(self, text: str) -> bool:
        """Whether the user, or something looked up, gave this text (an email
        address). What the email tool itself answered doesn't count: it may
        name an address the model made up."""
        text = text.lower()
        return any(text in str(m.get("content") or "").lower() for m in self.messages
                   if m.get("tool_name") not in ("send_email", "draft_email"))

    def _warning(self, name: str) -> str:
        """Why this step must be asked about: something still in the
        conversation gives orders to an assistant (core/outside.py)."""
        if not outside.locks(name):
            return ""
        return next((outside.warning(m["orders"]) for m in reversed(self.messages)
                     if m.get("orders")), "")

    def will_ask(self, name: str) -> bool:
        """Whether a yes/no question comes before this step."""
        return self.cfg.needs_confirmation(name) or bool(self._warning(name))

    def _already(self, name: str, args: dict) -> str | None:
        """What to tell the model instead of running this step, or None to run
        it: a lookup it already has in this request, or a search too many.
        Asking once more after that takes the tools away, so it answers."""
        if name not in READ_ONLY_TOOLS or name in LIVE_TOOLS:
            return None
        tool = self.registry.get(name)
        key = args_key(name, args, tool and tool["handler"])
        times = self._lookups.get(key, 0)
        if times:
            answer = ALREADY
            self._lookups[key] = times + 1
            if times >= 2:
                self._no_tools = True
        elif name == "web_search" and self._searches >= int(
                self.cfg.get("assistant.max_searches", 3)):
            answer = SEARCHED_ENOUGH
            self._refused += 1
            if self._refused >= 2:
                self._no_tools = True
        else:
            return None
        if self.verbose:
            print(f"   [repeat] {name}: not run again\n", end="", flush=True)
        return answer

    def _did(self, name: str, args: dict, out) -> None:
        """Remember a step just taken, for _already()."""
        self._fails[name] = self._fails.get(name, 0) + 1 if looks_failed(out) else 0
        if self._fails[name] == 3:
            self.mood_now.feel("frustration", 0.6, "the same step failed three times", time.time())
        elif name == "solve_carefully" and not self._fails[name]:
            self.mood_now.feel("pride", 0.3, "", time.time())
        if name not in READ_ONLY_TOOLS:
            self._lookups.clear()       # something may have changed: look again
            return
        if name == "web_search":
            self._searches += 1
        tool = self.registry.get(name)
        key = args_key(name, args, tool and tool["handler"])
        # One that failed may be tried once more: the network here is patchy.
        if not looks_failed(out) or f"failed {key}" in self._lookups:
            self._lookups[key] = 1
        else:
            self._lookups[f"failed {key}"] = 1

    def _run_tool(self, name: str, args: dict) -> str:
        """Run one step; text from outside JARVIS comes back marked."""
        span, status = telemetry.start(name, "tool", parent=self._span,
                                       about={} if self._for_guest else telemetry.arguments(name, args)), "failed"
        try:
            with telemetry.within(span):
                out = self._run_unmarked(name, args)
            if out == DECLINED:
                status = "declined"
            elif isinstance(out, SpokenAnswer) or not (out.startswith("ERROR") or looks_failed(out)):
                status = "done"
        finally:
            span.end(status)
        return out if isinstance(out, SpokenAnswer) else outside.label(name, out)

    def _panel(self, name: str, args: dict, result) -> None:
        """A panel for a result that is a list or a definition anyway (core/panels.py)."""
        if isinstance(result, str) and (found := panels.from_text(name, args, result)):
            with self.registry.watching(name):      # read from the text again next time: nothing to keep
                self.registry.show(*found)

    def _run_unmarked(self, name: str, args: dict) -> str:
        if self._for_guest and (refused := guests.refuse(name, args)):
            return refused
        tool = self.registry.get(name)
        if tool is None:
            return f"ERROR: no such tool '{name}'."

        # No way to ask means no: a Brain made without confirm_fn (a script, a
        # test) must not run gated tools unasked. On 2 Dec 2026 a live test
        # with confirm_fn=None let run_python edit a real Word document.
        warning = self._warning(name)
        if warning or self.cfg.needs_confirmation(name):
            # Look first (Registry precheck): nothing to delete, nothing to
            # ask; otherwise the question names exactly what will go.
            check = tool.get("precheck")
            if check is not None:
                try:
                    found = check(**args)
                except TypeError as e:
                    return f"ERROR: wrong arguments for {name}: {e}"
                except Exception:
                    found = None
                if isinstance(found, str):
                    return found
                if isinstance(found, dict):
                    args = {**args, **found}
            self._asked = (name, dict(args))
            self._declined_words = None
            self.warning = warning
            try:
                answer = None if self.confirm_fn is None else self.confirm_fn(name, dict(args))
            finally:
                self.warning = ""
            if not answer:
                if isinstance(answer, Declined) and str(answer).strip():
                    self._declined_words = str(answer)     # said instead of "Understood, ..."
                return DECLINED

        # Layer 2 of the cache (Phase 9): a lookup done minutes ago answers
        # at once, with its age, so the model can say so. Gated tools never.
        cache = self.cache if not (self.cfg.needs_confirmation(name) or self._for_guest) else None
        if cache is not None:
            hit = cache.recent(name, args, tool["handler"])
            if hit is not None:
                kept, age = hit
                cache.turn["tools"].append((name, age))
                cache.count("results")
                self.registry.show_again(cache._key(name, args, tool["handler"])) or self._panel(name, args, kept)
                return f"(Looked up {age_words(age)}.) {kept}"[:12000]

        try:
            with self.registry.watching(name, cache._key(name, args, tool["handler"]) if cache is not None else ""):
                result = tool["handler"](**args)
                self._panel(name, args, result)
        except TypeError as e:
            return f"ERROR: wrong arguments for {name}: {e}"
        except Exception:
            return f"ERROR running {name}:\n{traceback.format_exc(limit=3)}"

        if isinstance(result, SpokenAnswer):    # str() would drop the marker
            return result if len(result) <= 12000 else SpokenAnswer(result[:12000],
                                                                    result.spoken)
        if isinstance(result, (dict, list)):
            result = json.dumps(result, ensure_ascii=False, default=str)
        result = str(result)
        if cache is not None:
            cache.keep(name, args, tool["handler"], result)
        # A change JARVIS made drops what it made stale, gated or not (deleting
        # an event asks first, and must clear the cached calendar too).
        if self.cache is not None and name in INVALIDATES and not looks_failed(result):
            for stale in INVALIDATES[name]:
                self.cache.forget_tool(stale)
        return result[:12000] if len(result) > 12000 else result

    # ------------------------------------------------------------------
    def add_note(self, text: str) -> None:
        """Queue a background update; it rides along with the next turn."""
        with self._notes_lock:
            self._notes.append(text)

    def cancel(self) -> None:
        """Stop the turn in progress as soon as possible: the user cut in.
        Safe from any thread; think() checks it between stream chunks and
        before each model call."""
        self._cancel.set()

    @property
    def cancelled(self) -> bool:
        """The user cut in on the turn in progress (until the next think())."""
        return self._cancel.is_set()

    def think(self, user_text: str, on_text=None, on_tool=None, on_tool_done=None,
              role: str = "owner", visitor: str = "") -> str:
        """One full turn: user text in, spoken-ready reply out.

        With `on_text` (voice mode, voice.streaming on) the reply is
        streamed: every piece the user should hear goes to on_text as it
        arrives, including JARVIS's own replies for errors and declined
        steps, with a line break after each finished piece. Without it, the
        turn blocks until the reply is complete, as before Phase 2.
        `on_tool(name, args)`, if given, is called just before each tool
        runs (voice mode fills the silence with a quick "One moment"), and
        `on_tool_done(name, seconds)` once it has finished (the HUD's spinner).
        Afterwards self.timing holds first_text / total / per-tool seconds.
        `role` "guest" (core/guests.py): their own history, the guest tools and
        nothing private; `visitor`, their name when their voice is known."""
        self._role, self._visitor = ("guest", visitor) if role == "guest" else ("owner", "")
        # Somebody else with the owner's access (skills/people.py: trust_person).
        self._also = self.cfg.speaking if role != "guest" else None
        self.registry.cache = None if self._for_guest else self.cache
        t0 = time.perf_counter()
        self.timing = {"first_text": None, "total": None, "tools": [], "cached_tokens": None}
        self._cancel.clear()
        self._outcome = "failed"            # until it gets to its end
        self._span = telemetry.start("request", "request",
                                     _said="A guest is talking to me." if self._for_guest else user_text[:300])
        if self.cache is not None:
            self.cache.start_turn()
        self.set_language_from(user_text)
        # A greeting due (first today, back after days, a birthday, late):
        # named in the system prompt, said as the reply's opening words.
        try:
            self._greeting = {} if self._for_guest or self._also else greeting.due(self.memory, self.cfg)
        except Exception:
            self._greeting = {}
        reply = ""
        try:
            reply = self._think(user_text, on_text, t0, on_tool, on_tool_done)
            return reply
        finally:
            self.timing["total"] = time.perf_counter() - t0
            first = self.timing["first_text"]
            self._span.end("stopped" if self._cancel.is_set() else self._outcome,
                           **({} if first is None else {"first": round(first, 3)}))
            self._span = None
            if self.cache is not None:
                self.timing["cache"] = self.cache.turn
            if not self._cancel.is_set():
                self._titles.flush()
            self._emit = _ignore
            self.registry.speak = lambda _text: False
            if self._greeting and reply and not self._cancel.is_set():
                try:
                    self.offered_briefing = bool(self._greeting.get("briefing")
                                                 and re.search(r"brief|ब्री", reply, re.I))
                    greeting.record(self.memory, self._greeting, reply)
                except Exception:
                    pass
            self._greeting = {}

    def set_language_from(self, user_text: str) -> str | None:
        """Switch the reply language if this message asks for one ("can we
        speak in Hindi?"). Returns the new language, or None. Done in code
        because the model, left to it, mixed Marathi into a Hindi request."""
        asked = language.requested(user_text, self.language)
        if asked and asked != self.language:
            self.language = asked
            if self.verbose:
                print(f"   [language] replies in {asked.title()} from now on")
            return asked
        return None

    def _set_language_tool(self, language: str = "") -> str:
        """set_reply_language: the model's way to switch when the code
        couldn't tell (core/language.py handles the plain requests)."""
        chosen = str(language or "").strip().lower()
        if chosen not in LANGUAGES:
            return "Not switched: the language must be english, hindi or marathi."
        self.language = chosen
        if self.verbose:
            print(f"   [language] replies in {chosen.title()} from now on")
        if chosen == "english":
            return "Reply language is now English. Write this reply and the ones after it in English."
        return (f"Reply language is now {chosen.title()}. Write this reply and the ones after "
                f"it in {chosen.title()}, in Devanagari script.")

    def _think(self, user_text: str, on_text, t0: float, on_tool=None, on_tool_done=None) -> str:
        streaming = on_text is not None and bool(self.cfg.get("voice.streaming", True))

        def passed_on(text: str) -> None:
            if not text or on_text is None:
                return
            if self.timing["first_text"] is None and text.strip():
                self.timing["first_text"] = time.perf_counter() - t0
            try:
                on_text(text)
            except Exception as e:      # a speech problem must not break the turn
                print(f"   [voice] {e}")
        # Who is being spoken to is known from the voice, not left to the model.
        self._titles = Titles(self.cfg.address_as, passed_on)
        emit = self._emit = self._titles.feed

        def tool_speaks(text: str) -> bool:
            """For a tool that streams its answer straight to the user."""
            if not streaming:
                return False
            emit(text)
            return True
        self.registry.speak = tool_speaks
        self.registry.cancelled = self._cancel.is_set
        self.registry.user_text = user_text

        guest = self._for_guest             # nothing of the owner's goes with a guest's request
        notes: list[str] = []
        if not guest:                       # the updates wait for the owner
            with self._notes_lock:
                notes, self._notes = self._notes, []
        extras: list[str] = [] if guest else [self._try_shortcut(user_text, on_tool, on_tool_done),
                                              self._earlier_papers(user_text)]
        self._lookups, self._searches, self._refused, self._no_tools, self._must = {}, 0, 0, False, ""
        briefing = "" if guest else self._briefing(user_text, on_tool, on_tool_done)
        paper_results: list[str] = []
        content = self._user_content(user_text, notes, extras)
        # "said" and "notes" let retract_last_turn() give back the user's own
        # words and requeue the notes, whatever else rides in the message.
        own = Toolbox.pick(" ".join([user_text, *notes]))
        if self._greeting.get("briefing"):      # about to be offered: ready for the yes
            own.add("briefing")
        recent = [m["groups"] for m in self.messages if "groups" in m][-2:]
        self._groups = own.union(*recent)
        under_way = "" if guest else self._under_way(user_text)      # the second service can't have it
        if not guest and self.cfg.service == "openrouter" and asks_about_itself(user_text):
            try:
                client = self.llm.client
                under_way += about_itself(self.cfg, client.left(), client.spent)
            except Exception as e:              # never at the cost of a turn
                print(f"   [model] {e}")
        mode = "simple" if not under_way and self._wants_simple(user_text, notes) else "google"
        self.messages.append({"role": "user", "content": content, "groups": sorted(own),
                              "mode": mode,
                              "said": user_text, "notes": list(notes)})
        for m in self.messages[:-1]:
            m.pop("mood", None)                 # how it felt then
            m.pop("mood_short", None)
            if m.pop("memories", None) and m.get("orders") == "morning_briefing":
                del m["orders"]                 # they were for that request
        looked_up = ((self.cache.turn.get("shortcut") or {}).get("tool")
                     if self.cache is not None and extras and extras[0] else None)
        if looked_up in outside.SOURCES and outside.orders_in(extras[0]):
            self.messages[-1]["orders"] = looked_up
        # Kept out of the content, like memories: never for the second service.
        known = {} if guest else {"people": self._people_for(user_text), "memory": self._memories_for(user_text)}
        memories = "" if guest else self._whose_words() + self._who_is_who(user_text) + briefing + under_way + "".join(known.values())
        if self._also:
            self.messages[-1]["by"] = self._also.name
        if known.get("people"):                 # "add Vaishnavi as a user": what it may need
            self._add_groups(["people"])
        if not guest and not self._also and self._access_asked(user_text):
            self._add_groups(["people"])
            self._must, mode = "trust_person", "google"
        elif not guest and getattr(self.registry, "look", None) and self.registry.get("show_monitor") and wants_new_look(user_text):
            self._add_groups(["builds"])
            self._must, mode = "show_monitor", "google"
        elif self.registry.get("where_is") and asks_where(user_text, () if guest else self._known_names()):
            self._add_groups(["maps"])
            self._must, mode = "where_is", "google"
        elif self.registry.get("web_search") and asks_about_events(user_text):
            self._must, mode = "web_search", "google"
        if self.on_remembered is not None:
            for part in (k for k, v in known.items() if v):
                self.on_remembered(part)
        if briefing and outside.orders_in(briefing):
            self.messages[-1]["orders"] = "morning_briefing"
        if memories:
            self.messages[-1]["memories"] = memories
        try:
            full, short = self._mood_lines(user_text)
        except Exception as e:                  # a mood must never cost a turn
            print(f"   [mood] {e}")
            full = short = ""
        if full:
            self.messages[-1].update(mood=full + "\n", mood_short=short + "\n" if short else "")
        shorten_old_results(self.messages)
        self._turn_began = time.time()
        self._log("user", user_text)
        self._trim()

        said: list[str] = []        # this turn so far: a later reply doesn't say it again
        final_text = ""
        config, config_for = self._config(), (set(self._groups), False, self._must)

        checked = quiet = False     # the claimed-action check, once per turn
        skipped = 0                 # times a step that had to call a tool didn't

        def look_first(tool: str) -> None:
            """It answered from memory, or the service refused that: nothing was
            said. Once more with a plain reminder, then however it likes."""
            nonlocal skipped
            skipped += 1
            self._must = tool if skipped == 1 else ""
            self.messages.append({"role": "user", "nudge": True, "content": f"[Look it up first: call {tool}, then answer "
                                  "from what it returns alone.]"})

        def drop_reminder() -> None:
            self.messages[:] = [m for m in self.messages if not m.get("nudge")]
        retried = False             # an answer that never came: asked for once more
        for _hop in range(12):  # generous ceiling on tool chaining
            if self._cancel.is_set():
                return self._interrupted("", None)
            if (self._groups, self._no_tools, self._must) != config_for:    # more_tools, a check, a repeat
                config, config_for = self._config(), (set(self._groups), self._no_tools, self._must)
            once = Once(said, emit)
            try:
                # Google resting altogether: don't make the user wait for it again.
                if mode == "google" and self._limited_ok() and self.llm.all_resting():
                    mode = "limited"
                got = None if mode == "google" else self._ask_second(mode, user_text)
                if got is None and mode == "limited":
                    return self._end_turn(self._all_busy(gemini.AllModelsBusy([])))
                if got is None:
                    mode = "google"
                    try:
                        # Nothing of the check's reply is said as it comes: "OK" must never
                        # be spoken. Streamed all the same, so cutting in ends it at once.
                        got = self._call_model(config, streaming, _ignore if quiet or self._must else once.feed)
                        self._google_answered()
                    except gemini.AllModelsBusy as e:
                        got = self._ask_second("limited", user_text) if self._limited_ok() else None
                        if got is None:
                            return self._end_turn(self._all_busy(e))
                        mode = "limited"
                for m in reversed(self.messages):       # only simple turns travel later
                    if "mode" in m:
                        m["mode"] = mode
                        break
                call_parts, text, cand, used, cut = got
                text = right_title(text, self.cfg.address_as)
                self.timing["service"] = mode
                if mode != "google" and text:
                    self._no_reply = bool(NO_REPLY.fullmatch(text))
                    marks = Marks()
                    parts = marks.feed(text) + marks.flush()
                    text = "".join(p for p in parts if isinstance(p, str))
                    say_it = streaming and not quiet and not cut
                    self._heard_marks(parts, once.feed if say_it else _ignore)
                    if say_it:
                        once.feed("\n")
            except Exception as e:
                drop_reminder()
                partial = getattr(e, "partial_text", "")
                if self._must and not self._cancel.is_set():
                    print(f"   [model] {self._must} not called ({gemini.short_error(e)})")
                    look_first(self._must)
                    continue
                if partial:     # it broke off mid-reply, after words were spoken
                    return self._end_turn(f"Sorry, {self.cfg.address()}, I lost the "
                                          f"connection there.", heard=partial)
                print(f"   [model] {gemini.short_error(e)}")
                if not retried and gemini.is_transient(e) and not self._cancel.is_set():
                    retried = True          # it gave up before a word: the next one (30 Dec, a 503)
                    continue
                return self._end_turn(f"I couldn't reach my model just now, {self.cfg.address()}. "
                                      "Ask me again in a moment.")
            drop_reminder()
            forced, self._must = self._must, ""
            if forced and not call_parts and not cut:
                look_first(forced)
                continue
            if _hop == 0:
                self.timing["cached_tokens"] = getattr(self, "_cached_tokens", None)
            if cut and quiet:           # the answer was already heard: only the check goes
                self.messages.pop()
                break
            if cut:
                return self._interrupted(text, used)
            if _hop == 0 and not guest:
                self._learn_shortcut(user_text, call_parts)
            if self._no_tools and call_parts:       # it was told: no more
                call_parts = []
                if not text.strip() and not final_text:
                    return self._end_turn(f"I kept coming back to the same place on that one, "
                                          f"{self.cfg.address()}. Could you put it another way?")

            if quiet:
                quiet = False
                if call_parts:
                    text = ""           # it acts now; what it said was already heard
                elif not text.strip() or re.fullmatch(r"\W*ok(ay)?\W*", text.strip(), re.I):
                    self.messages.pop()             # the check: nothing needed doing
                    break
                else:
                    once.feed(text.strip() + "\n")       # a real correction: say it
            said = once.done()

            if not call_parts and not text.strip():
                # Nothing usable came back: a length cut-off, a garbled tool
                # call, a safety block. Never store an empty model turn.
                if final_text:      # it already answered on an earlier hop
                    self.messages.append({"role": "model", "model": used,
                                          "function_calls": [], "text": final_text})
                    break
                if self._no_reply and "?" not in user_text:     # "[No reply needed]": then none
                    self.messages.append({"role": "model", "model": used, "function_calls": [], "text": "Okay."})
                    self._outcome = "done"
                    return ""
                if not retried and self._worth_retrying(cand):
                    retried, mode = True, "google" if mode == "simple" else mode
                    continue
                return self._end_turn(self._empty_reply(cand))

            self.messages.append({
                "role": "model",
                "model": used,     # whose thought_signatures these are
                "function_calls": [{"name": p.function_call.name,
                                    "args": p.function_call.args or {},
                                    "thought_signature": p.thought_signature}
                                   for p in call_parts],
                "text": text,
            })

            if text.strip():
                final_text = text.strip()

            if not call_parts:
                used_tools = list(dict.fromkeys(n for n, _s in self.timing["tools"]))
                if (not checked and final_text and not self._cancel.is_set()
                        and all(n in READ_ONLY_TOOLS for n in used_tools)
                        and _CLAIMS.search(final_text.replace("’", "'"))):
                    checked = quiet = True
                    self._groups = set(GROUPS)      # a tool it wasn't shown may be why
                    self._no_tools = False
                    self.messages.append({"role": "user", "content": (
                        READ_ONLY_CHECK.format(tools=", ".join(used_tools)) if used_tools
                        else CLAIM_CHECK)})
                    continue
                break

            declined = None
            out = None
            for p in call_parts:
                name, args = p.function_call.name, p.function_call.args or {}
                already = None if declined else self._already(name, args)
                if already:
                    telemetry.start(name, "tool", parent=self._span,
                                    about=telemetry.arguments(name, args)).end("repeated")
                    out = already
                elif declined:
                    # Every call still needs a response, or the next
                    # request is rejected; none of them runs.
                    out = SKIPPED
                else:
                    if self.verbose:
                        # One write, before on_tool: the voice thread prints
                        # subtitles, and print()'s separate newline let one
                        # land mid-line ("[tool] ...  Jarvis: One moment").
                        print(f"   [tool] {name}({json.dumps(args)[:120]})\n",
                              end="", flush=True)
                    if on_tool is not None:
                        try:
                            on_tool(name, dict(args))
                        except Exception as e:  # a voice problem must not break the turn
                            print(f"   [voice] {e}")
                    started = time.perf_counter()
                    out = self._run_tool_kept_warm(name, args)
                    self.timing["tools"].append((name, time.perf_counter() - started))
                    self._did(name, args, out)
                    self._add_groups(Toolbox.groups_of([name]))
                    if on_tool_done is not None:
                        try:
                            on_tool_done(name, self.timing["tools"][-1][1])
                        except Exception as e:  # a display problem must not break the turn
                            print(f"   [hud] {e}")
                    if out == DECLINED:
                        asked = getattr(self, "_asked", None)
                        declined = asked if asked and asked[0] == name else (name, args)
                    if name == "search_papers":
                        paper_results.append(str(out))
                self.messages.append({"role": "tool", "tool_name": name, "content": out})
                if name in outside.SOURCES and outside.orders_in(out):
                    self.messages[-1]["orders"] = name
            if declined:
                # A "no" ends the request, and JARVIS says what didn't happen
                # itself. Left to the model, a declined delete was announced
                # as "deleted as you requested" and the file was still there.
                self._outcome = "declined"
                return self._end_turn(getattr(self, "_declined_words", None) or
                                      f"Understood, {self.cfg.address()}. I won't "
                                      f"{describe_action(*declined)}.")
            if len(call_parts) == 1 and isinstance(out, SpokenAnswer):
                self._outcome = "done"
                return self._spoken_answer(out, emit)
        else:
            # Twelve hops and the model still wanted tools. Close the turn
            # with a reply so the history doesn't end on bare tool results.
            if not final_text:
                final_text = (f"That took more steps than I allow in one go, "
                              f"{self.cfg.address()}. Say carry on and I'll keep going.")
                emit(final_text + "\n")
            self.messages.append({"role": "model", "model": None,
                                  "function_calls": [], "text": final_text})

        if not final_text:
            final_text = "Done."
            emit(final_text + "\n")
        # A paper answer is kept only from a search that found papers, and
        # never from a turn that also used live search: answers built on
        # current things must not outlive their minutes (spec, layer 4).
        found = [r for r in paper_results if not looks_failed(r)]
        live = {"web_search", "get_news"} & {n for n, _s in self.timing["tools"]}
        if found and not live and not guest and not self._cancel.is_set():
            links = re.findall(r"https?://[^\s)\]>,]+", "\n".join(found))
            if links:
                self.memory.note("research", user_text, links[0])
            if links and self.cache is not None:
                try:
                    self.cache.keep_papers(user_text, final_text, list(dict.fromkeys(links))[:5])
                except Exception:
                    pass
        self._log("assistant", final_text)
        self._outcome = "done"
        return final_text

    def _under_way(self, user_text: str) -> str:
        """What runs in the background, from its own records, when the request
        asks about it. Without it the model made the answer up ("compiling",
        "queued", "five minutes or so": 29 Dec)."""
        if not _ABOUT_WORK.search(user_text) and not _IS_IT_DONE.search(user_text):
            return ""
        try:
            from core import background
            from skills import claude_code
            work = claude_code.running_now() + background.running_now()
        except Exception as e:                  # never at the cost of a turn
            print(f"   [builds] {e}")
            return ""
        if not work:
            # "Halfway through stretch three", with nothing running (1 Jan).
            return ("[Nothing is running in the background right now: no build, document, map or anything else, and nothing "
                    "was left to carry on by itself. If they ask how work is going, tell them that plainly, and what this "
                    "conversation shows was finished or never started. Never give a step, a time or a share.]\n\n"
                    if _IS_IT_DONE.search(user_text) else "")
        return ("[Running in the background right now, from its own records: " + " ".join(work) +
                " It's your own work: there's no team, nobody else is on it. If they ask how it's going, say the "
                "step it's at and how long it has run, only what this says, never that it's nearly done. How long is "
                "left isn't known: never give a time or a share of the work as if it were.]\n\n")

    def _whose_words(self) -> str:
        """Who is speaking, when it isn't the user: somebody they gave their
        own access. And once, that it's the user again. For Google only."""
        owner, also, before = self.cfg.user_name, self._also, self._spoke_last
        self._spoke_last = also.name if also else ""
        if also:
            call = f'Call them "{also.title}"' if also.title else f"Call them {also.name}"
            return (f"[Speaking now: {also.name}" + (f", {owner}'s {also.relation}" if also.relation else "")
                    + f", who has the same access as {owner}, by {owner}'s own choice: do and tell them everything "
                    f"you would {owner}. \"I\" and \"my\" in this message are {also.name}'s. {call} now and then, never "
                    f"by {owner}'s name or title. What they say about themselves goes to remember_person, not remember. "
                    f"Whether it's really {also.name} is already checked, by voice.]\n\n")
        return f"[{owner} is speaking again.]\n\n" if before else ""

    _also, _spoke_last = None, ""
    _no_reply = False       # the model's last reply was only "[No reply needed]"

    _ABOUT_WHO = re.compile(r"\b(?:as an? |a |the |your )guest\b(?! house)|\bguest mode\b|\bwho(?:'s| is| am)? (?:i|i am|i'm|me|speaking|talking|this is)\b|"
                            r"\bwhose voice\b|\bvoices?\b[^.?!]{0,30}\b(?:saved|stored|kept|know|knows|recogni[sz]\w*)\b|"
                            r"\b(?:know|recogni[sz]\w*|saved?|stored?)\b[^.?!]{0,20}\b(?:voices?|me|my name)\b|\baccess\b|"
                            r"\b(?:ma['\u2019]?am|madam|mam)\b|\b(?:call|address|say|saying|said)\b[^.?!]{0,20}\bsir\b", re.I)

    def _who_is_who(self, user_text: str) -> str:
        """Who is speaking, whose voices are kept and who has access, when the
        request is about that. Left to guess, it said "I've switched back from
        guest mode" and that a voice was saved when nothing had been (1 Jan)."""
        if not self._ABOUT_WHO.search(user_text) or not self.registry.voice_checked():
            return ""
        owner, now = self.cfg.user_name, self._also
        try:
            cards = self.memory.people()
            known = [f"{c['name']}: " + (f'called "{title_of(c)}", ' if title_of(c) else "")
                     + ("the same access as " + owner if c.get("access") == "full" else "no more access than a guest")
                     + (", voice kept" if self.registry.knows_voice(c["id"]) else ", voice not kept") for c in cards]
        except Exception as e:                  # never at the cost of a turn
            print(f"   [people] {e}")
            return ""
        return (f"[From the voice check, not from you: this message is {now.name if now else owner}'s, who is no guest. "
                f'{owner} is called "{self.cfg.owner_address}"' + (f', now and then "{also}". ' if (also := self.cfg.owner_also) else ". ")
                + f"People you know: {'; '.join(known) or 'nobody else'}. Anybody else is a guest. It's decided afresh from every "
                "sentence's voice; a short one can be mistaken. There's no guest mode for you to switch, and a voice is only "
                "kept by remember_voice or trust_person: say only what this says.]\n\n")

    def _memories_for(self, user_text: str) -> str:
        """The memories this request is about, for Google's copy of the
        message only: kept apart from its content, which the second service
        may get."""
        try:
            rows = self.memory.related(user_text, skip=language.is_language_preference)
        except Exception as e:                  # memory must never cost a turn
            print(f"   [memory] {e}")
            return ""
        return "".join(["[What you remember that may matter here:\n",
                        *(f"- {r['topic']}, {time.strftime('%d %b %Y', time.localtime(r['updated']))}"
                          f": {r['fact']}\n" for r in rows), "]\n\n"]) if rows else ""

    def _access_asked(self, user_text: str) -> bool:
        """"She's not a guest, she's an owner too": the tool has to be called."""
        if self.registry.get("trust_person") is None:
            return False
        try:
            from skills.people import wants_access
            cards, before = self.memory.people(user_text), self._named
            if not cards and re.search(r"\b(?:she|he|they|her|him|them)\b", user_text, re.I):
                cards = before
            self._named = cards
            wanted = wants_access(user_text, cards)
            return wanted is not None and wanted != (cards[0]["access"] == "full")
        except Exception as e:                  # never at the cost of a turn
            print(f"   [people] {e}")
            return False

    def _known_names(self) -> list[str]:
        try:
            return [self.cfg.user_name, *(c["name"] for c in self.memory.people())]
        except Exception:
            return []

    def _people_for(self, user_text: str) -> str:
        """The cards of the people this request names, for Google only."""
        try:
            cards = self.memory.people(user_text)
        except Exception as e:                  # memory must never cost a turn
            print(f"   [memory] {e}")
            return ""
        if not cards:
            return ""
        today, lines = time.localtime(), []
        for c in cards:
            said = [c["relation"] and f"the user's {c['relation']}"]
            if c["birthday"]:
                day = time.strftime("%d %B", time.strptime(f"2000-{c['birthday']}", "%Y-%m-%d")).lstrip("0")
                said.append(f"birthday {day}")
            if c["year"]:
                age = today.tm_year - c["year"] - (f"{today.tm_mon:02}-{today.tm_mday:02}" < c["birthday"])
                said.append(f"born {c['year']}, so {age} now")
            if c.get("access") == "full":
                said.append("has the same access to everything as the user, known by their voice")
            said.append(c["notes"])
            lines.append(f"- {c['name']}: " + "; ".join(x for x in said if x) + "\n")
        names = [c["name"].lower() for c in cards]
        twice = next((c["name"] for c in cards if names.count(c["name"].lower()) > 1), None)
        return ("[People you know, from what the user told you:\n" + "".join(lines)
                + (f"There are two called {twice}: if it isn't clear, ask which one.\n" if twice else "")
                + "Never guess an age, a birthday or whether somebody is a man or a woman.]\n\n")

    def _briefing(self, user_text: str, on_tool=None, on_tool_done=None) -> str:
        """The morning briefing, collected before the model is asked: when
        the request is for it, or says yes to JARVIS's offer. "" otherwise."""
        offered, self.offered_briefing = self.offered_briefing, False
        if self.registry.get("morning_briefing") is None:
            return ""
        from skills.briefing import asked_for

        yes = offered and len(user_text.split()) <= 6 and parse_yes_no(user_text)
        if not (yes or asked_for(user_text, morning=bool(self._greeting.get("briefing")))):
            return ""
        name = "morning_briefing"
        if self.verbose:
            print(f"   [tool] {name}\n", end="", flush=True)
        if on_tool is not None:
            try:
                on_tool(name, {})
            except Exception as e:          # a voice problem must not break the turn
                print(f"   [voice] {e}")
        started = time.perf_counter()
        out = self._run_tool_kept_warm(name, {})
        self.timing["tools"].append((name, time.perf_counter() - started))
        self._did(name, {}, out)
        if on_tool_done is not None:
            try:
                on_tool_done(name, self.timing["tools"][-1][1])
            except Exception as e:          # a display problem must not break the turn
                print(f"   [hud] {e}")
        self._greeting.pop("briefing", None)        # given: nothing to offer
        return f"[{name} was run for this request and returned:\n{out}]\n\n"

    def _earlier_papers(self, user_text: str) -> str:
        """Layer 4 of the cache: an earlier paper search's answer to a similar
        question (at most cache.answers_days old), offered to the model as a
        starting point; it decides whether it answers this one."""
        if self.cache is None:
            return ""
        try:
            found = self.cache.papers_for(user_text)
        except Exception:
            found = None
        if not found:
            return ""
        links = ", ".join(found["links"]) or "none recorded"
        return (f"[An earlier answer to a similar question, from {age_words(found['age'])}: "
                f"{found['reply'][:1500]} Papers: {links}. Use it if it answers this; "
                f"search again if it doesn't.]")

    def _call_model(self, config, streaming: bool, emit):
        """_ask_model, as one step on the monitor: which model, how long to its
        first words, how much it read."""
        span, status, more = telemetry.start(self.cfg.models[0], "model", parent=self._span), "failed", {}
        began, self._usage, self._first = time.time(), {}, None
        try:
            with telemetry.within(span):
                got = self._ask_model(config, streaming, emit)
            status, more = "stopped" if got[4] else "done", {"model": got[3]} if got[3] else {}
            return got
        finally:
            if self._first is not None:
                more["first"] = round(self._first - began, 3)
            span.end(status, **self._usage, **more)

    def _ask_model(self, config, streaming: bool, emit):
        """One model call. Returns (call_parts, text, candidate, model, cut);
        cut is True when the user interrupted mid-stream.

        Streaming (verified against the live API): text arrives in small
        chunks, each passed to emit() at once; a tool call arrives whole in
        its own chunk, with its thought_signature on the part as usual; the
        last chunk holds an empty or signature-only part, which is skipped."""
        contents = lambda model: [self._to_content(m, model) for m in self.messages]  # noqa: E731
        self._cached_tokens = None
        marks, texts, raw = Marks(), [], ""         # the hidden marks go no further than here
        self._no_reply = False

        def heard(parts: list) -> None:
            texts.extend(p for p in parts if isinstance(p, str))
            self._heard_marks(parts, emit if streaming else _ignore)
        if not streaming:
            resp, used = self.llm.generate(contents=contents, config=config)
            self._note_usage(resp)
            cand = resp.candidates[0] if resp.candidates else None
            content = getattr(cand, "content", None)
            parts = (getattr(content, "parts", None) or []) if content else []
            raw = "".join(p.text for p in parts if p.text)
            self._no_reply = bool(NO_REPLY.fullmatch(raw))
            heard(marks.feed(raw) + marks.flush())
            return [p for p in parts if p.function_call], "".join(texts), cand, used, False

        calls, cand, used = [], None, None
        chunks = self.llm.stream(contents=contents, config=config, stopped=self._cancel.is_set)
        try:
            for chunk, used in chunks:
                self._first = self._first or time.time()
                self._note_usage(chunk)
                c = chunk.candidates[0] if chunk.candidates else None
                cand = c if c is not None else cand
                content = getattr(c, "content", None)
                for p in (getattr(content, "parts", None) or []) if content else []:
                    if p.function_call:
                        calls.append(p)
                    elif p.text and not getattr(p, "thought", False):
                        raw += p.text
                        heard(marks.feed(p.text))
                if self._cancel.is_set():
                    return calls, "".join(texts), cand, used, True
        except gemini.AllModelsBusy:
            raise
        except Exception as e:
            if texts:
                try:
                    e.partial_text = "".join(texts)
                except Exception:
                    pass
            raise
        finally:
            chunks.close()
        if self._cancel.is_set():       # cut in before a word came, or on the last one
            return calls, "".join(texts), cand, used, True
        heard(marks.flush())
        self._no_reply = bool(NO_REPLY.fullmatch(raw))
        if texts:
            emit("\n")      # this hop's text is complete: speak its last sentence now
        return calls, "".join(texts), cand, used, False

    def _try_shortcut(self, user_text: str, on_tool=None, on_tool_done=None) -> str:
        """Layer 3 of the cache (Phase 9): a request that has needed the same
        lookup at least twice gets it run now, before the model is asked, so
        one round trip answers it instead of two. "One moment" plays at once
        (on_tool), as it would for the tool. Waits at most
        cache.shortcut_wait_seconds; a slower lookup carries on in the
        background (its result lands in layer 2) and isn't attached. Returns
        the note for the user message, or ""."""
        cache = self.cache
        if cache is None:
            return ""

        def usable(name: str) -> bool:
            return self.registry.get(name) is not None and not self.cfg.needs_confirmation(name)

        try:
            found = cache.shortcut_for(user_text, usable)
        except Exception:
            found = None
        if not found:
            return ""
        name, args = found
        if self.verbose:
            print(f"   [shortcut] {name}({json.dumps(args)[:120]})\n", end="", flush=True)
        if on_tool is not None:
            try:
                on_tool(name, dict(args))
            except Exception as e:      # a voice problem must not break the turn
                print(f"   [voice] {e}")
        box: dict = {}
        started = time.perf_counter()
        worker = threading.Thread(target=lambda: box.update(out=self._run_tool(name, dict(args))),
                                  daemon=True, name="shortcut")
        worker.start()
        worker.join(float(self.cfg.get("cache.shortcut_wait_seconds", 0.8)))
        seconds = time.perf_counter() - started
        out = box.get("out")
        used = out is not None and not isinstance(out, SpokenAnswer) and not looks_failed(out)
        cache.turn["shortcut"] = {"tool": name, "seconds": seconds, "used": used}
        if on_tool_done is not None:
            try:
                on_tool_done(name, seconds)
            except Exception as e:      # a display problem must not break the turn
                print(f"   [hud] {e}")
        if not used:
            # Too slow (or failed): it only delayed the model. Forgotten, so it
            # doesn't do that on every repeat; two more choices relearn it.
            if not self._cancel.is_set():
                cache.forget_shortcut(user_text)
                cache.count("shortcut_slow")
            return ""
        out = str(out)[:2000]
        when = "" if "(Looked up " in out[:90] else " just now"
        return (f"[Looked up{when}, because this request usually needs it: "
                f"{name} returned: {out}]")

    def _learn_shortcut(self, user_text: str, call_parts) -> None:
        """After the first model hop: learn the lookup the model chose for
        this request, or, when a shortcut was attached and the model asked for
        a lookup anyway, forget that shortcut (it cost a wait and wasn't
        trusted)."""
        cache = self.cache
        if cache is None:
            return
        from core.cache import SHORTCUT_TOOLS

        calls = [(p.function_call.name, dict(p.function_call.args or {})) for p in call_parts]
        attached = (cache.turn.get("shortcut") or {}).get("used")
        try:
            if attached:
                if any(n in SHORTCUT_TOOLS for n, _a in calls):
                    cache.forget_shortcut(user_text)
                    cache.count("shortcut_miss")
                else:
                    cache.count("shortcuts")
            elif cache.turn.get("shortcut") is None and len(calls) == 1:
                cache.learn(user_text, *calls[0])
        except Exception:
            pass

    def _note_usage(self, response) -> None:
        """Google's cached tokens for this request (Phase 9, layer 5), from
        whichever response or chunk carries the usage."""
        usage = getattr(response, "usage_metadata", None)
        cached = getattr(usage, "cached_content_token_count", None) if usage else None
        read = getattr(usage, "prompt_token_count", None) if usage else None
        if read is not None:
            self._usage = {"tokens": read, "cached": cached or 0}
        if cached is not None:
            self._cached_tokens = cached

    def _spoken_answer(self, answer: SpokenAnswer, emit) -> str:
        """A tool already gave the whole answer (solve_carefully streams the
        stronger model's reply straight to the voice). End the turn with it
        rather than another model call, which would cost a round trip and
        tend to repeat it. Without a stream it hasn't been heard: say it."""
        if self._cancel.is_set():
            return self._interrupted(str(answer), None)
        text = str(answer).strip()
        if not answer.spoken:
            text = translated(text, self.language, self.cfg.address_devanagari)
        self.messages.append({"role": "model", "model": None,
                              "function_calls": [], "text": text})
        emit("\n" if answer.spoken else text + "\n")
        self._log("assistant", text)
        return text

    def _interrupted(self, heard: str, used) -> str:
        """The user cut in. Keep only what they heard, drop any tool calls
        from the cut-off reply (each would need a response), end the turn."""
        heard = heard.strip()
        self.messages.append({"role": "model", "model": used, "function_calls": [],
                              "text": f"{heard} [the user interrupted here]".strip()})
        self._log("assistant", heard or "(interrupted)")
        return heard

    def retract_last_turn(self) -> str | None:
        """Take back the turn just cut off, when nothing happened in it: no
        tool ran and nothing was said. The user carried on talking ("Write
        a document on brake calipers. [pause] Include the load cases."), so
        the request and the rest of it go to the model as one. Returns the
        request taken back, or None (something happened: the words that
        followed go as a new turn instead)."""
        for i in range(len(self.messages) - 1, -1, -1):
            m = self.messages[i]
            if m["role"] == "user" and not is_claim_check(m.get("content")):
                tail = self.messages[i + 1:]
                if any(t["role"] != "model" or t.get("function_calls")
                       or (t.get("text") or "").replace("[the user interrupted here]", "").strip()
                       for t in tail):
                    return None
                del self.messages[i:]
                if "said" in m:
                    for note in m.get("notes") or []:
                        self.add_note(note)
                    return str(m["said"])
                content = str(m.get("content") or "")
                if content.startswith("[Background updates since the user last spoke: "):
                    note, _, content = content.partition("]\n\n")
                    self.add_note(note.removeprefix("[Background updates since the user "
                                                    "last spoke: "))
                return content
        return None

    _turn_began = 0.0

    def forget_last_turn(self) -> None:
        """The last request was said to somebody else (jarvis.py's ASIDE): leave
        no trace of it, in the history or the log. Updates that rode along with
        it go with the next request instead."""
        for i in range(len(self.messages) - 1, -1, -1):
            m = self.messages[i]
            if m["role"] == "user" and not is_claim_check(m.get("content")):
                if any(t.get("function_calls") for t in self.messages[i + 1:]):
                    return                      # something was done: that stays known
                del self.messages[i:]
                for note in m.get("notes") or []:
                    if "(quiet)" not in note:
                        self.add_note(note)
                break
        if self._turn_began and not self._for_guest:
            self.memory.unlog(self._turn_began)

    def _end_turn(self, reply: str, heard: str = "") -> str:
        """Finish a turn the model couldn't complete, with `reply` stored as
        its answer. Left unanswered, the request stays open in the history
        and gets answered later together with whatever is said next: a
        request that failed minutes ago suddenly runs, alongside the new one.
        `heard` is text already spoken before a mid-reply failure."""
        reply = translated(tidy(reply), self.language, self.cfg.address_devanagari)
        text = f"{heard.strip()} {reply}".strip()
        self.messages.append({"role": "model", "model": None,
                              "function_calls": [], "text": text})
        self._emit(("\n" if heard else "") + reply + "\n")
        self._log("assistant", text)
        return text

    def _all_busy(self, e) -> str:
        """Every model busy: which ones and for how long is said in English only."""
        addr = self.cfg.address()
        no_credit = any(gemini.status_of(x) == gemini.NO_CREDIT for _m, x in e.failures)     # core/lines.py has it
        return e.spoken(addr) if self.language == "english" or no_credit else (
            f"I couldn't reach my model just now, {addr}. Ask me again in a moment.")

    @staticmethod
    def _worth_retrying(cand) -> bool:
        """An empty answer that isn't Google's filters or a length limit
        (30 Dec: only "[joy 0" came, and it was read out)."""
        why = getattr(cand, "finish_reason", None)
        why = str(getattr(why, "name", why) or "")
        return cand is not None and why in ("", "STOP", "OTHER", "FINISH_REASON_UNSPECIFIED")

    def _empty_reply(self, cand) -> str:
        """What to say when Gemini sends back nothing usable."""
        addr = self.cfg.address()
        why = getattr(cand, "finish_reason", None)
        why = str(getattr(why, "name", why) or "")
        if "MAX_TOKENS" in why:
            return (f"That answer ran past the length I can give in one reply, "
                    f"{addr}. Ask for a shorter version, or let me hand "
                    f"something that big to Claude.")
        if "MALFORMED_FUNCTION_CALL" in why:
            return (f"I fumbled that one, {addr}: my request to a tool came "
                    f"out garbled. Ask me again.")
        if cand is None or any(k in why for k in ("SAFETY", "PROHIBITED", "BLOCKLIST",
                                                  "SPII", "RECITATION")):
            whose = "The model's" if self.cfg.service == "openrouter" else "Google's"
            return f"{whose} filters blocked that reply, {addr}."
        return f"I didn't get an answer back that time, {addr}. Ask me again."

    def reset(self) -> None:
        self._histories = {"owner": [], "guest": []}
