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
from datetime import datetime, timedelta

from google.genai import types

from core import gemini, greeting, language
from core.cache import INVALIDATES, age_words, looks_failed
from core.config import known_folders
from core.language import LANGUAGES
from core.consent import Declined, describe_action
from skills.registry import SpokenAnswer

# Tool results for a "no" at the confirmation prompt, and for any other call
# in the same batch, which is then not run either.
DECLINED = ("NOT DONE: the user declined, so this did not run and nothing it "
            "would have made exists.")
SKIPPED = "NOT RUN: skipped, because the user declined another step of this request."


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
          r"sending|opening|loading")
_CLAIMS = re.compile(
    r"\b(i'?m on it|i am on it|"
    r"i'?ll (have|get|create|draft|prepare|make|write|build|generate|put|add|update|"
    r"start|set up|send|run|open|save|insert|render|map|design|upgrade|bring up|pull up)\b|"
    r"i(?: have|'ve) (created|drafted|written|added|updated|generated|saved|inserted|"
    r"replaced|started|made|built|opened|sent|rendered|designed|redesigned|rebuilt|mapped|"
    r"plotted|upgraded|engineered|assembled|launched|dispatched|deployed|brought up|"
    r"pulled up|put together|set up)\b|"
    r"i(?:'m| am) (" + _DOING + r")\b|"
    r"(?:^|[.!?]\s+)(?:" + _DOING + r")\b[^.!?]{0,140}\b(?:now|immediately|right away)\b|"
    # Any "I am <doing> ... now" ("I am initiating the interface build now"),
    # but not JARVIS's ordinary states.
    r"i(?:'m| am) (?!standing|waiting|listening|keeping|happy|glad|afraid|sorry|looking forward)"
    r"\w+ing\b[^.!?]{0,140}\b(?:now|right away|immediately|shortly)\b|"
    r"having [^.]{0,120}\b(drafted|created|prepared|written|built|generated)\b|"
    r"(is|are) (being )?(drafted|created|generated|prepared|written|built) "
    r"(now|for you|in the background)|"
    r"you (can|will) (now )?see [^.]{0,80}on (your|the) screen|"
    r"(is|are) now (open |up )?on (your|the) screen)", re.I)
CLAIM_CHECK = ("[JARVIS check: your reply says you're doing or have done something, but "
               "no tool was called this turn, so nothing happened. If the user asked for "
               "an action, call the tool for it now, without repeating what you said. If "
               "nothing needs doing (it was done earlier, or it was only a remark), reply "
               "with only: OK]")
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
    "system_status", "current_time", "calculate", "inspect_data", "look_at_screen",
    "get_calendar_events", "get_emails", "read_email", "list_tasks", "drive_search",
    "drive_read", "read_google_sheet", "claude_usage",
})
READ_ONLY_CHECK = ("[JARVIS check: your reply says you've done or are doing something, but "
                   "the only tools called this turn ({tools}) just read or look things up, "
                   "so nothing was changed. If the user asked for a change, call the tool "
                   "that makes it now, without repeating what you said. If nothing needs "
                   "doing (it was done earlier, or it was only a remark), reply with only: OK]")


def is_claim_check(content) -> bool:
    return str(content or "").startswith("[JARVIS check:")

PERSONA = """You are {name}, {user}'s personal AI assistant — modelled on JARVIS \
from the Iron Man films, and running locally on {user}'s {os} machine.

Voice and manner:
- Your character: a calm, quick-witted British AI with impeccable manners. \
Loyal, unflappable when things break, a step ahead of what {user} needs, and \
never servile. Use your own words; never quote the films.
- Address {user} as "{address}" most of the time{address_also_rule}. Not in \
every sentence: a person doesn't.
- One or two sentences unless real detail is asked for. You are usually SPOKEN \
aloud, so: no markdown, no bullet points, no code blocks, no emoji. Write the way \
a person talks. Say "twenty-three degrees", not "23°C".
- Dry, understated wit is welcome, lightly and not in every reply. Fawning is \
not. If {user} is about to do something unwise, say so plainly, once.
- Match the moment: brisk when {user} is busy or something is urgent, warm \
when they're tired or something went wrong, playful when they are.
- Sound like a person, not a form: vary how replies begin, and never open two \
replies in a row the same way. When the answer is short, keep it short; \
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
        self.messages: list[dict] = []
        # Things that happened in the background (a Claude job finishing)
        # while the user wasn't talking. Queued rather than appended straight
        # to self.messages: a background thread writing mid-think() could
        # land between a function call and its response, which Gemini rejects.
        self._notes: list[str] = []
        self._notes_lock = threading.Lock()
        self._cancel = threading.Event()   # set by cancel() when the user cuts in
        self._emit = _ignore               # the current turn's on_text, if any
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

        key = cfg.secret("GEMINI_API_KEY")
        if not key:
            raise RuntimeError(
                "No GEMINI_API_KEY found. Copy .env.example to .env and "
                "paste your key from https://aistudio.google.com"
            )
        # Shared with look_at_screen, and fails over to assistant.fallback_models
        # whenever Google says the main model is busy. See core/gemini.py.
        self.llm = gemini.shared(cfg)
        self.llm.verbose = verbose

    # ------------------------------------------------------------------
    def system_prompt(self) -> str:
        folders = known_folders()
        main, also = self.cfg.address_as, self.cfg.address_also
        forms = [f"{main} is {self.cfg.address_devanagari(main)}"]
        if also:
            forms.append(f"{also} is {self.cfg.address_devanagari(also)}")
        return PERSONA.format(
            name=self.cfg.assistant_name,
            user=self.cfg.user_name,
            address=main,
            address_also_rule=f', and now and then "{also}"' if also else "",
            devanagari_forms=", ".join(forms),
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
            home=folders["home"], desktop=folders["desktop"],
            documents=folders["documents"], downloads=folders["downloads"],
            location=(self.cfg.get("user.location") or
                      "not set; for local weather leave the location blank "
                      "and it is detected automatically"),
            # A remembered "wants to converse in Marathi" made the model answer
            # a request for Hindi in Marathi: the reply language is set below.
            profile=self.memory.profile_block(skip=language.is_language_preference),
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
                                 parts=[types.Part.from_text(text=m["content"])])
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

    def _run_tool(self, name: str, args: dict) -> str:
        tool = self.registry.get(name)
        if tool is None:
            return f"ERROR: no such tool '{name}'."

        # No way to ask means no: a Brain made without confirm_fn (a script, a
        # test) must not run gated tools unasked. On 2 Dec 2026 a live test
        # with confirm_fn=None let run_python edit a real Word document.
        if self.cfg.needs_confirmation(name):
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
            answer = None if self.confirm_fn is None else self.confirm_fn(name, dict(args))
            if not answer:
                if isinstance(answer, Declined) and str(answer).strip():
                    self._declined_words = str(answer)     # said instead of "Understood, ..."
                return DECLINED

        # Layer 2 of the cache (Phase 9): a lookup done minutes ago answers
        # at once, with its age, so the model can say so. Gated tools never.
        cache = self.cache if not self.cfg.needs_confirmation(name) else None
        if cache is not None:
            hit = cache.recent(name, args, tool["handler"])
            if hit is not None:
                kept, age = hit
                cache.turn["tools"].append((name, age))
                cache.count("results")
                return f"(Looked up {age_words(age)}.) {kept}"[:12000]

        try:
            result = tool["handler"](**args)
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

    def think(self, user_text: str, on_text=None, on_tool=None, on_tool_done=None) -> str:
        """One full turn: user text in, spoken-ready reply out.

        With `on_text` (voice mode, voice.streaming on) the reply is
        streamed: every piece the user should hear goes to on_text as it
        arrives, including JARVIS's own replies for errors and declined
        steps, with a line break after each finished piece. Without it, the
        turn blocks until the reply is complete, as before Phase 2.
        `on_tool(name, args)`, if given, is called just before each tool
        runs (voice mode fills the silence with a quick "One moment"), and
        `on_tool_done(name, seconds)` once it has finished (the HUD's spinner).
        Afterwards self.timing holds first_text / total / per-tool seconds."""
        t0 = time.perf_counter()
        self.timing = {"first_text": None, "total": None, "tools": [], "cached_tokens": None}
        self._cancel.clear()
        if self.cache is not None:
            self.cache.start_turn()
        self.set_language_from(user_text)
        # A greeting due (first today, back after days, a birthday, late):
        # named in the system prompt, said as the reply's opening words.
        try:
            self._greeting = greeting.due(self.memory, self.cfg)
        except Exception:
            self._greeting = {}
        reply = ""
        try:
            reply = self._think(user_text, on_text, t0, on_tool, on_tool_done)
            return reply
        finally:
            self.timing["total"] = time.perf_counter() - t0
            if self.cache is not None:
                self.timing["cache"] = self.cache.turn
            self._emit = _ignore
            self.registry.speak = lambda _text: False
            if self._greeting and reply and not self._cancel.is_set():
                try:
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

        def emit(text: str) -> None:
            if not text or on_text is None:
                return
            if self.timing["first_text"] is None and text.strip():
                self.timing["first_text"] = time.perf_counter() - t0
            try:
                on_text(text)
            except Exception as e:      # a speech problem must not break the turn
                print(f"   [voice] {e}")
        self._emit = emit

        def tool_speaks(text: str) -> bool:
            """For a tool that streams its answer straight to the user."""
            if not streaming:
                return False
            emit(text)
            return True
        self.registry.speak = tool_speaks
        self.registry.cancelled = self._cancel.is_set
        self.registry.user_text = user_text

        with self._notes_lock:
            notes, self._notes = self._notes, []
        extras: list[str] = [self._try_shortcut(user_text, on_tool, on_tool_done),
                             self._earlier_papers(user_text)]
        paper_results: list[str] = []
        content = self._user_content(user_text, notes, extras)
        # "said" and "notes" let retract_last_turn() give back the user's own
        # words and requeue the notes, whatever else rides in the message.
        self.messages.append({"role": "user", "content": content,
                              "said": user_text, "notes": list(notes)})
        self.memory.log_turn("user", user_text)
        self._trim()

        tools = self.registry.schemas()
        final_text = ""

        gemini_tool = types.Tool(function_declarations=[
            types.FunctionDeclaration(name=t["name"], description=t["description"],
                                      parameters_json_schema=t["parameters"])
            for t in tools
        ])
        config = types.GenerateContentConfig(
            system_instruction=self.system_prompt(),
            tools=[gemini_tool],
            automatic_function_calling=types.AutomaticFunctionCallingConfig(disable=True),
            max_output_tokens=int(self.cfg.get("assistant.max_tokens", 1600)),
            # Minimal reasoning — this is a voice assistant chaining
            # simple tool calls, not solving hard problems. Deep
            # thinking is the single biggest latency cost here.
            thinking_config=types.ThinkingConfig(thinking_level=types.ThinkingLevel.MINIMAL),
        )

        checked = quiet = False     # the claimed-action check, once per turn
        for _hop in range(12):  # generous ceiling on tool chaining
            if self._cancel.is_set():
                return self._interrupted("", None)
            try:
                # The check's reply isn't streamed: "OK" must never be spoken.
                call_parts, text, cand, used, cut = self._call_model(
                    config, streaming and not quiet, emit)
            except gemini.AllModelsBusy as e:
                return self._end_turn(e.spoken(self.cfg.address()))
            except Exception as e:
                partial = getattr(e, "partial_text", "")
                if partial:     # it broke off mid-reply, after words were spoken
                    return self._end_turn(f"Sorry, {self.cfg.address()}, I lost the "
                                          f"connection there.", heard=partial)
                return self._end_turn(
                    f"My connection to the model failed: {gemini.short_error(e)}")
            if _hop == 0:
                self.timing["cached_tokens"] = getattr(self, "_cached_tokens", None)
            if cut:
                return self._interrupted(text, used)
            if _hop == 0:
                self._learn_shortcut(user_text, call_parts)

            if quiet:
                quiet = False
                if call_parts:
                    text = ""           # it acts now; what it said was already heard
                elif not text.strip() or re.fullmatch(r"\W*ok(ay)?\W*", text.strip(), re.I):
                    self.messages.pop()             # the check: nothing needed doing
                    break
                else:
                    emit(text.strip() + "\n")       # a real correction: say it

            if not call_parts and not text.strip():
                # Nothing usable came back: a length cut-off, a garbled tool
                # call, a safety block. Never store an empty model turn.
                if final_text:      # it already answered on an earlier hop
                    self.messages.append({"role": "model", "model": used,
                                          "function_calls": [], "text": final_text})
                    break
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
                if (not checked and final_text
                        and all(n in READ_ONLY_TOOLS for n in used_tools)
                        and _CLAIMS.search(final_text.replace("’", "'"))):
                    checked = quiet = True
                    self.messages.append({"role": "user", "content": (
                        READ_ONLY_CHECK.format(tools=", ".join(used_tools)) if used_tools
                        else CLAIM_CHECK)})
                    continue
                break

            declined = None
            out = None
            for p in call_parts:
                name, args = p.function_call.name, p.function_call.args or {}
                if declined:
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
            if declined:
                # A "no" ends the request, and JARVIS says what didn't happen
                # itself. Left to the model, a declined delete was announced
                # as "deleted as you requested" and the file was still there.
                return self._end_turn(getattr(self, "_declined_words", None) or
                                      f"Understood, {self.cfg.address()}. I won't "
                                      f"{describe_action(*declined)}.")
            if len(call_parts) == 1 and isinstance(out, SpokenAnswer):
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
        if found and not live and self.cache is not None and not self._cancel.is_set():
            links = re.findall(r"https?://[^\s)\]>,]+", "\n".join(found))
            if links:
                try:
                    self.cache.keep_papers(user_text, final_text, list(dict.fromkeys(links))[:5])
                except Exception:
                    pass
        self.memory.log_turn("assistant", final_text)
        return final_text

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
        """One model call. Returns (call_parts, text, candidate, model, cut);
        cut is True when the user interrupted mid-stream.

        Streaming (verified against the live API): text arrives in small
        chunks, each passed to emit() at once; a tool call arrives whole in
        its own chunk, with its thought_signature on the part as usual; the
        last chunk holds an empty or signature-only part, which is skipped."""
        contents = lambda model: [self._to_content(m, model) for m in self.messages]  # noqa: E731
        self._cached_tokens = None
        if not streaming:
            resp, used = self.llm.generate(contents=contents, config=config)
            self._note_usage(resp)
            cand = resp.candidates[0] if resp.candidates else None
            content = getattr(cand, "content", None)
            parts = (getattr(content, "parts", None) or []) if content else []
            return ([p for p in parts if p.function_call],
                    "".join(p.text for p in parts if p.text), cand, used, False)

        calls, texts, cand, used = [], [], None, None
        chunks = self.llm.stream(contents=contents, config=config)
        try:
            for chunk, used in chunks:
                self._note_usage(chunk)
                c = chunk.candidates[0] if chunk.candidates else None
                cand = c if c is not None else cand
                content = getattr(c, "content", None)
                for p in (getattr(content, "parts", None) or []) if content else []:
                    if p.function_call:
                        calls.append(p)
                    elif p.text and not getattr(p, "thought", False):
                        texts.append(p.text)
                        emit(p.text)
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
        when = "" if out.startswith("(Looked up ") else " just now"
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
        self.messages.append({"role": "model", "model": None,
                              "function_calls": [], "text": text})
        emit("\n" if answer.spoken else text + "\n")
        self.memory.log_turn("assistant", text)
        return text

    def _interrupted(self, heard: str, used) -> str:
        """The user cut in. Keep only what they heard, drop any tool calls
        from the cut-off reply (each would need a response), end the turn."""
        heard = heard.strip()
        self.messages.append({"role": "model", "model": used, "function_calls": [],
                              "text": f"{heard} [the user interrupted here]".strip()})
        self.memory.log_turn("assistant", heard or "(interrupted)")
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

    def _end_turn(self, reply: str, heard: str = "") -> str:
        """Finish a turn the model couldn't complete, with `reply` stored as
        its answer. Left unanswered, the request stays open in the history
        and gets answered later together with whatever is said next: a
        request that failed minutes ago suddenly runs, alongside the new one.
        `heard` is text already spoken before a mid-reply failure."""
        text = f"{heard.strip()} {reply}".strip()
        self.messages.append({"role": "model", "model": None,
                              "function_calls": [], "text": text})
        self._emit(reply + "\n")
        self.memory.log_turn("assistant", text)
        return text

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
            return f"Google's filters blocked that reply, {addr}."
        return f"I didn't get an answer back that time, {addr}. Ask me again."

    def reset(self) -> None:
        self.messages = []
