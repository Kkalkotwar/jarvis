# CLAUDE.md — JARVIS

Context for Claude Code working on this repo. Read this before touching anything.

---

## What this is

A voice-driven personal assistant for Vaishnavi's laptop, modelled on JARVIS
from the Iron Man films. It listens for a wake word, transcribes locally,
sends the text to a model (OpenRouter's since 31 Dec 2026, or Gemini) with a set of tools attached, executes whatever
tools the model picks, and speaks the answer back.

It is **not** a chatbot with a voice bolted on. The whole point is that it
takes real actions on a real machine — opens apps, edits files, reads the
screen, controls the house. Design decisions should keep favouring *doing*
over *describing*.

**Status:** v1 complete and tested; Phase 2 (streamed voice replies) and
Phase 3 (work tools: Word documents, hard problems on a stronger model, data
science, research papers, keyed web search) done. Phase 4 (interrupt by
voice: talk over JARVIS and it ducks, then stops to listen; `core/echo.py`)
done: tested live and pushed (5 Dec), after a second round that made only
a voice count (typing, taps and coughs cut in at first). Phase 5 (the HUD:
a small card on top of the screen showing what JARVIS is doing;
`core/hud.py`) done: tested live and pushed (8 Dec), with fixes from that
session's log (hedged model requests, showing Claude builds, catching
claims after read-only tools, fiction flagged as fiction). Phase 6 (voice
and character: a new persona, "Sir" mostly and "Boss" now and then,
greetings that fit the moment, the light "AI colour" on the voice, Kokoro
as the offline backup voice; `core/greeting.py`, `core/voice_fx.py`) done:
tested live and pushed by the user (10 Dec). Phase 7 (screens, maps and
Google apps: `build_ui` with a local UI kit at detailed and advanced
levels, `plan_route` on real map data, Google apps with and without
sign-in, Claude jobs that survive JARVIS closing; `skills/ui_builder.py`,
`skills/maps.py`, `skills/google_links.py`, `skills/google_services.py`,
`ui/`) done: tested live and pushed by the user (11 Dec). Phase 8 (know
who's talking: a local voiceprint, and only the owner's voice approves the
steps that ask first; `core/speaker.py`, `core/enrol.py`) built; enrolled
and tested live 16 Dec with a real guest, then fixed (a yes judged on its
own, thresholds from the guest's scores); waiting for the second live test.
Phase 9 (the cache: spoken lines from disk, recent lookups kept for
minutes, shortcuts for repeat lookups, checked answers, Google's prompt
cache switched on; `core/cache.py`, `core/voice_cache.py`) built 17 Dec;
pushed by the user (28 Dec). The reliability phase (fewer tools per request,
a free second model service, cut-in log, a "yes, go ahead" voiceprint, clean
speech, short- and long-term memory; `core/toolbox.py`, `core/router.py`,
`core/openai_chat.py`, plan `doc/plans/2026-12-28-reliability-plan.md`) built
28 Dec, Groq and Tavily keys in; waiting for the user's live test. Five ideas
from OpenJarvis (repeated steps, hidden orders, always yes / always no, learning
about the owner, the morning briefing; plan `doc/plans/2026-12-28-five-ideas-plan.md`)
built 29 Dec; first live test the same night, its faults fixed (see "First live
test" below), waiting for the second. Phase 10 (the Live Development Monitor:
watch a build as it happens, change or stop it halfway; `skills/monitor.py`,
`skills/build_reader.py`, `core/telemetry.py`, `ui/jarvis/`, plan
`doc/plans/2026-12-29-live-monitor-plan.md`, which overrides the spec): the first
half (builds) built and tried live by the user 29 Dec, the faults of that session
fixed; the second (JARVIS's own requests and background work in it) built the same
day, waiting for the second live test. Always listening (just "Jarvis", no ENTER, a
conversation that stays open, the owner's voice among others) and one window (the HUD
card and the monitor in one, Phase 13 moved up) built together 29 Dec beside it
(`core/attention.py`, `core/devices.py`, `core/window.py`, `core/hud.py`,
`ui/jarvis/`; specs and plan of 2026-12-29), tested, committed and pushed (30 Dec).
**Phases 11 and 14 built together 30 Dec** (plans `doc/plans/2026-12-30-phase-11-*` and
`-phase-14-*`; the whole road is `doc/plans/2026-12-30-roadmap-phases-11-to-20.md`), waiting
for the user's second live test (the first, 30 Dec, is in the gotchas). Phase 11: guests kept apart in code, people cards,
JARVIS's own feelings (`core/guests.py`, `core/mood.py`, `skills/people.py`,
`skills/guest_browser.py`). Phase 14: the living brain, a panel for every answer, the home
view, three themes, three sounds (`core/mindmap.py`, `core/panels.py`, `core/home.py`,
`core/sounds.py`, `ui/jarvis/{brain,cards,home}.js`).
**OpenRouter instead of Google (31 Dec, not a phase):** Google's credit ran out. `assistant.service:
openrouter | google`; `core/openrouter.py`, plan and measurements in `doc/model-architecture/`. Built
and tested on made-up data. **Second live test (31 Dec, 11 + 14 + OpenRouter): its faults fixed the same day** (gotcha "Second
live test"), the biggest change being the speech model: **Parakeet instead of Whisper base**, by the user's wish
(`core/parakeet.py`). Committed by the user with the phases. **Third live test (1 Jan 2027): its faults fixed the same day**
(gotcha "Third live test": who is speaking, hearing from across the room, places by name, looked up instead of
made up). Uncommitted, waiting for the fourth live test; then phases 12 and 13, when the user says so.
JARVIS will be open-sourced: free or cheap, and as few tokens as possible,
never at the cost of accuracy (the user, 28 Dec).
Voice loop, brain, memory and all tools work (85 with Google signed in). Heavy builds (apps,
multi-file code, the advanced UI level) are handed off to Claude Code
running on the user's Claude Pro plan — see `skills/claude_code.py`. The
signed-in Google tools and smart-home skills are written but ship disabled
until the user does their one-time auth.

**Latency is the overriding constraint** (the user, 2 Dec 2026: "We will not
do anything on the cost of high latency"). Every feature is designed for the
shortest wait from the end of speech to the first word, and measured that
way: speak results directly rather than via another model hop, run long
work in the background and announce it, keep connections open, warm heavy
imports after start-up, and check that new tools don't slow ordinary replies.

---

## Run it

```bash
pip install -r requirements.txt
cp .env.example .env          # then paste in your Gemini API key
python jarvis.py --setup      # preflight: packages, key, mic, skills
python jarvis.py --text       # text mode — use this for development
python jarvis.py              # voice mode
python jarvis.py --say "..."  # one-shot, useful for scripted testing
python jarvis.py --monitor-demo # the monitor on a real past build, 10x speed, no Claude used
python jarvis.py --clear-cache  # empty data/cache.db and data/voice_cache/ (never memory)
```

The brain needs `OPENROUTER_API_KEY` (`assistant.service: openrouter`, prepaid) or, with
`service: google`, a free `GEMINI_API_KEY`. Tests set `JARVIS_SERVICE=google` with blank keys. The wake word runs
fully locally, no key needed. `.env` is also used for optional extras
(a web search key such as `TAVILY_API_KEY`, Home Assistant token, ElevenLabs).

**Develop in `--text` mode.** It skips the whole audio stack, so you get a
two-second feedback loop instead of fighting microphones. Only switch to voice
mode when you're specifically changing voice code.

---

## Architecture

```
        you speak
            │
    ┌───────▼────────┐
    │ core/voice_in  │  "Jarvis" (NameGate) ─► Parakeet, Whisper if unsure
    └───────┬────────┘  (both run locally, nothing uploaded)
            │ text
    ┌───────▼────────┐
    │  core/brain    │  Gemini (streamed) + tool-calling loop, up to 12 hops
    └───┬────────┬───┘
        │        │ tool_use
        │   ┌────▼─────────┐
        │   │ skills/*     │  the tools, run locally. Hard problems and
        │   └────┬─────────┘  long documents go to assistant.reasoning_models
        │        │ tool_result (fed back, loop continues), or a SpokenAnswer
        │        │ (solve_carefully already said it: the turn ends there)
        │ final text
    ┌───▼────────────┐
    │ core/voice_out │  sentence by sentence: Microsoft's voice over one
    │                │  open socket (core/live_voice) ─► pygame playback
    └───────┬────────┘
            │
       JARVIS speaks

    core/memory.py — SQLite, read at every turn (injected into the system
                     prompt) and written by the remember/reminder tools
    core/background.py — work that outlives its turn (a drafted document),
                     announced by jarvis.py's background_watcher
    core/echo.py — EchoGuard: hears every mic block, knows what JARVIS is
                     playing, tells the user's voice from JARVIS's own and
                     from noises (interrupt by voice: duck, then pause the
                     reply and listen; short words get a Whisper word check)
    core/attention.py — is this for JARVIS? the name, how long a conversation
                     stays open, answer / ignore / ask again / pause
    core/hud.py — JARVIS's one window (ui/jarvis): a card on top of the
                     screen (voice mode), or opened up to the whole screen with
                     the build or request in it. A view only: jarvis.py tells
                     it, one thread of its own draws it
    core/speaker.py — VoiceID: the owner's voiceprint (ONNX speaker
                     embeddings, local). Each request is checked beside
                     Whisper (you / not you / not sure); confirm() lets only
                     the owner's voice approve a gated step
    core/cache.py — the cache (Phase 9): data/cache.db behind one writer
                     thread, every index in memory. Recent lookups kept for
                     minutes (Brain._run_tool), shortcuts run before the
                     model asks (Brain._think), checked answers
                     (solve_carefully, paper searches); core/voice_cache.py
                     plays sentences said before from disk (Speaker.render)
```

### The files

| File | Responsibility |
|---|---|
| `jarvis.py` | Entry point. `main()` starts pywebview's event loop on the main thread first (a hidden placeholder window, then `webview.start(func=...)`) — all of JARVIS's real logic runs inside that `func` on a background thread pywebview manages, which is what lets `show_visual` create windows on demand without freezing anything. Also: the wake→listen→think→speak loop, the reminder watcher thread, `--setup` preflight (including Whisper's time per sentence), confirmation prompts, subtitles (`_show_spoken`), the cached "One moment" acknowledgements (`ACKS`: eight in English, `{addr}` / `{alt}` for the two address forms, played in a shuffled order), the start-up greeting (`_startup_greeting`, `core/greeting.py`), warm-ups when the user starts speaking and pauses (`_on_speech`, `_on_pause`, `_keep_voice_warm`), and the `[timing]` line counted from the end of speech. Interrupt by voice: `_think_and_speak` arms `self.guard` for the turn (thinking included); a barge-in holds the reply (`_on_barge`). `_hear_interruption` takes a word check's stop word (`guard.heard`) as the answer at once; otherwise it waits for JARVIS's voice to die away at the mic (`_wait_for_echo_tail`, 0.15 s after the barge-in), listens from just before the user started (the masked capture) and returns None for nothing, a filler, JARVIS's own words heard back (`own_words`), before the answer has started an aside ("Thank you."), or a stray word: one or two words that aren't a stop, with nothing said after JARVIS paused ("boy.", "Timing." from noises, 4 Dec): the reply then carries on (`speech.resume()`). Otherwise the turn is cancelled and `_after_interruption` decides: a stop request just stops; words carrying on a request nothing happened for yet join it (`Brain.retract_last_turn`); anything else is the next request. `say()` stops on a barge-in and leaves the audio (or the word check's text) for the next listen (`_take_lead_in`, `_listen_next`), so a yes said over a confirmation question counts; `confirm()` widens the word check to yes/no meanwhile (`Ears.word_accept`). In push mode ENTER, Space or Esc interrupt (`_key_pressed`); other typing is dropped. The HUD (`self.hud`, voice mode only; a disabled class-level one for tests that skip `__init__`) is told what happens at points that already exist: `idle` before waiting for the wake word, `listening` before each listen (notes "you cut in", "yes or no?"), `heard`, `thinking` when a turn starts, `tool` / `tool_done` (Brain's `on_tool` / `on_tool_done`), `subtitle` from `say()` and `_show_spoken`, `resume` after a false alarm or a question. Since Phase 7: `start()` calls `claude_code.recover()` and `visuals.prewarm()`; finished builds are announced after the start-up greeting (`_greeted`), an advanced build as "the advanced build" (never Claude), one that finished while JARVIS was off as such; powering down mentions a build still running (`_builds_still_running`); `--google-signin`; `--setup` checks the UI kit's hashes, the router and the Google sign-in (`_check_screens_and_google`). Since Phase 8: `self.voice` (a `VoiceID`, only once the owner has enrolled; `Ears.voice_id` too); every way a request is heard records whose voice it was (`_voice_of`: `Ears.take_voice`, or `word_voice` when the word check heard it) as `_pending_voice`, which `handle()` makes `_turn_voice` (`_follow_voice`: HUD mark, `speaker.log`, learning unless it was a cut-in); `_request_verdict` (a cut-in is never "not you"); `confirm()` refuses a "not you" request without asking (`_needs_owner`, a `Declined`), asks "Shall I go ahead? If so, say: yes, go ahead." with a voiceprint, lets "yes for everything" skip the question only for a request that is itself proof of the owner's voice (`_blanket_covers`: not a cut-in, `VoiceID.approves_request`), and checks a yes with `_owner_approves` (the answer audio only, never the request: `VoiceID.approves`; not sure: "To be sure it's you, please say: yes, go ahead.", once, judged with the first answer unless that one was a cut-in); the `[timing]` line ends with the voice verdict; `--enrol-voice`, `--check-voice` (`core/enrol.py`); `--setup` runs `_check_speaker`. Since Phase 9: `__init__` opens the cache (`cache.open_store`, `self.store`, `self.cache`; `speaker.clips` a `VoiceClips` in voice mode) and gives the brain `cache=`; fixed lines are said with `pin=True` (`say(text, pin)`: the acknowledgements in `_prepare_acks`, "Sorry, was that a yes or a no?", "I didn't catch a yes...", "To be sure it's you...", the start-up line; the confirmation question names its action, so it isn't); `_forget_acks()` at power-down deletes only clips the cache doesn't keep; `start()` runs `cache.start_refresh`; the `[timing]` line ends with `cache_note` (voice clips from disk this turn, `_clip_hits_at_turn`); `--clear-cache`; `--setup` runs `_check_cache`; `--say` prints its `[timing]` line and closes the store (queued writes die with the process otherwise). |
| `core/brain.py` | `Brain.think(text, on_text=None, on_tool=None, on_tool_done=None)` — the agentic loop. Builds the system prompt, calls Gemini, dispatches tools, feeds results back, returns spoken-ready text. With `on_text` (voice mode) it streams: every piece the user should hear goes to `on_text` as it arrives, including JARVIS's own replies for errors and declined steps. `on_tool(name, args)` comes just before a tool runs (the "One moment"), `on_tool_done(name, seconds)` after it (the HUD's spinner); a failing hook never breaks the turn. `cancel()` stops a turn when the user cuts in; `timing` records first text, total and per-tool seconds (printed as `[timing]`). Each turn hands tools `registry.speak` / `registry.cancelled` / `registry.user_text`; a tool that returns a `SpokenAnswer` as the only call in its batch ends the turn (`_spoken_answer`), with no further model call. A reply that claims an action (`_CLAIMS`) in a turn with no tool call gets one quiet, unstreamed check (`CLAIM_CHECK`): the model acts, or its "OK" is dropped unspoken. (Since 10 Dec `_CLAIMS` also knows the screen-building verbs, "Doing X ... now" and any `I am ...ing ... now` bar JARVIS's ordinary states; "I've ..." had never matched.) Likewise when every tool the turn called only reads or looks up (`READ_ONLY_TOOLS`; `READ_ONLY_CHECK` names them): 8 Dec, read_file then "I have updated the visual display". `language` is the one reply language: `set_language_from()` switches it on a plain request before each turn (`core/language.py`), the brain registers a `set_reply_language` tool for switches only the model can infer, and the system prompt ends on `language.prompt_line()`; remembered facts about which language to speak are left out of the profile. `retract_last_turn()` takes back a turn cut off before anything was said or done (the user carried on talking), `cancelled` says whether the turn in progress was cut off. `PERSONA` at the top is the entire personality: since Phase 6 a calm, quick-witted British AI in its own words (never the films' lines), "Sir" most of the time and `user.address_sometimes` ("Boss") now and then, tone matched to the moment; a greeting due this turn (`core/greeting.py`, `self._greeting`) goes in the prompt and is recorded once the reply is out. A confirmation that comes back as a `Declined` (Phase 8) ends the turn with its own words (`_declined_words`) instead of "Understood, Sir. I won't ...". Since Phase 9 (`cache=`, a `core.cache.Cache`, None for tests and scripts): the clock is no longer in `PERSONA` (`{clock_rule}`) but at the start of each user message (`_user_content`: `[Now: ...]`, then notes, then what the cache attached), when `cache.enabled` and `cache.clock_in_message`, so Google's implicit cache can reuse the unchanged start of the request; user messages carry `said` and `notes`, which `retract_last_turn` gives back; `timing["cached_tokens"]` (`_note_usage`, the first hop). `_run_tool` answers a listed lookup from `cache.recent` with "(Looked up N minutes ago.)" before its handler, keeps fresh results, and drops what a change makes stale (`INVALIDATES`, gated changes too: deleting an event clears the cached calendar); never caches gated tools. `_try_shortcut` runs a repeat lookup before the first model call (`on_tool` first, so "One moment" plays at once; capped at `cache.shortcut_wait_seconds`) and attaches its result (one too slow or failed is forgotten); `_learn_shortcut` learns the first hop's single lookup or forgets a shortcut the model didn't trust; `_earlier_papers` attaches an earlier paper answer; paper answers are kept after a turn whose `search_papers` found papers with links and that used no `web_search` / `get_news`; `drop_checked_answer` is registered when there's a cache; `timing["cache"]` is `cache.turn`. |
| `core/toolbox.py` | Which tools a request is sent with: `CORE` always, plus the `GROUPS` its words point to (`Toolbox.pick`, regular expressions, no model), plus those of the last two turns; `more_tools` lets the model fetch any group. A tool listed nowhere is always sent. `assistant.tool_groups: false` sends everything. A new tool: add it to a group. `puts_on_screen()`: the request is to put something up, so `look_at_screen` stays away (`Brain._tools_now`). `where_is` and `show_page` are in maps / screens. |
| `core/router.py` | `is_simple()`: may this go to the second service (short general questions, battery, weather)? `SIMPLE_TOOLS`, and `LIMITED_TOOLS` for when Google is down (`limited_tools` also drops anything in `safety.confirm_before`). |
| `core/openai_chat.py` | `OpenAIChat`: any OpenAI-format service (`assistant.second`, Groq by default). Whole replies, every problem is `Busy`, the allowance read from its own headers (`ready`, `left`). `Brain._ask_second` uses it: "simple" (falls back to Google in the same turn, nothing said twice; `ask_google`) and "limited" (every Google model failed or resting; said once; `leave_for_google` keeps the latest request, and `_google_answered` offers it, never runs it). It never gets memories, a Google turn, or the result of a tool it isn't offered. |
| `core/reactions.py` | The one short line that fills a wait (28 Dec, in place of "One moment"): `LINES` per language and kind (look / do / think / feel / glad / ok / still), `kind_for(request, tool)` (the tool about to run, else the words), `pick` (lines take turns; never "On it" to someone upset), `without_opener` (drops the answer's own "Right, ..." after a reaction). Rendered by `Jarvis._prepare_acks`, said by `acknowledge` in `_think_and_speak`. |
| `core/outside.py` | Text written by others (29 Dec). `label()` marks results of the `SOURCES` tools with "[Outside text: ...]" (`RULE` in `PERSONA` explains it); `orders_in()` is a word check, no model (<3 ms for 12,000 characters: plain words are looked for before any pattern), for text giving an assistant orders; `locks(tool)`: everything that isn't in `READ_ONLY_TOOLS` (now in `core/toolbox.py`) or `_HARMLESS`, plus `read_webpage` (an address can carry something out). The brain marks the message (`orders`), and while one is in `Brain.messages` `_run_tool` asks before a locked step with `Brain.warning` saying why; no standing or blanket yes skips it. `Brain.will_ask(name)` says whether a question is coming. A new tool that returns outside text: add it to `SOURCES`. |
| `core/learn.py` | `Learner` (29 Dec): `heard()` keeps the owner's sentences about themselves (`worth_sending`; no secrets; with a voiceprint only turns judged "you"), `conversation_over()` sends them in one small request on its own thread, `_worth_keeping` drops secrets, health, money and anything not said. Facts are kind `learned` (`Memory.learn`): never in the profile, only attached when the words match. Unsent sentences wait in `state` (`learn_pending`) for the next time; `learning.per_day`. Google only, never the second service. |
| `skills/briefing.py` | `morning_briefing` (29 Dec): collects everything at the same time, `WAIT` 3 s in all, names what couldn't be read; the reply itself is the briefing, no extra request. `asked_for()` recognises the request in code and `Brain._briefing` collects before the model is asked (told "Brief me", the model said "Let's see what's on the ledger" and looked nothing up); the result rides like a memory, so it's gone from the next request and never reaches the second service. Offered once a day by `core/greeting.py` (`briefing` in the reasons, `briefed_day` in `state`); `Brain.offered_briefing` makes a short yes count. Not clearly the owner's voice (`registry.is_owner`): the weather only. |
| `core/guests.py` | Who is being answered (Phase 11), no audio, no model. `Room` decides owner or guest from the voice verdict BEFORE anything is sent (`Jarvis._whose` waits 0.4 s at most for it; the check starts while the user still talks); since 1 Jan it weighs `core/likely.py`'s odds for the owner, each trusted person and a stranger with who spoke last, who was announced (`introduced`: "Priya will be speaking", "I'm Priya" -> `expect`) and whether a guest is about; only when that doesn't settle it, and the words need the owner (`needs_owner`), JARVIS asks once to hear it again. `GUEST_TOOLS` is an allowlist: a guest's request is sent with those only, and `refuse` stops anything else in code. `Brain._role` / `messages`: two histories, never mixed; a guest's request holds no memory, card or owner's mood. A new tool is closed to guests until it's added there. |
| `core/mood.py` | JARVIS's feelings (Phase 11). `notice(text)` (what the user's words give), `Mood` (one kept in `state` for the owner, a fresh one per guest: `feel`, `hear`, `at(now)` with half-lives, `line()` for the user's message, never the system prompt), `Marks` (takes "[joy 0.6]" out of a reply wherever a chunk cuts it, and gives it to `Brain.on_feeling`), `voice_of` (pace, loudness, pause; NEVER pitch: it went thin and thick, the user, 30 Dec). `strength` ("tone it down" halves, `softened`), `may_tease` (sarcasm decided in code, 1 in 15 at most). `RULES` is its part of the prompt. |
| `core/address.py`, `core/voice_title.npz` | Who is spoken to and how: `Speaking` (`cfg.speaking`; None = the owner; `cfg.owner_address` is always the owner's), "Sir" / "Ma'am" / neither from the voice embedding and pitch (`title_heard`; pitch alone called three of eleven women Sir), `title_said` ("call me Ma'am"). `title_for` (the owner: "answer Priya with ma'am", kept on the card); `right_title` / `Titles` (1 Jan): a wrong "Sir" or "ma'am" said TO somebody is corrected in code as the reply streams, and in the history; one talked ABOUT isn't touched (856 past replies: only the nine wrong ones changed). |
| `core/lines.py` | The lines JARVIS says itself, in Hindi and Marathi, found by their English template (`translated`). A new fixed line needs its translation here. |
| `skills/people.py`, `skills/guest_browser.py` | A card per person, attached only when the request names them (`Brain._people_for`); a visitor's voice only after their own yes. `guest_open`: a guest window of Chrome or Edge, internet addresses only, never the owner's browser. |
| `core/mindmap.py` | `Lights`: which part of the brain is lit, from telemetry's real work only. A new tool group needs a part here (a test loops over the registry). |
| `core/panels.py` | A panel per answer: tools call `registry.show(kind, data)` beside their words (no tokens; works with no window), `from_text` covers results that are lists anyway, `Shelf` says which are open (`private` ones go when a guest talks), `asked()` "close that", "keep that", "bring back the weather" without the model. Pages and maps open inside only when the window is open, else in their own. |
| `core/home.py` | `view()`: the open window at rest, only from what the cache and database already hold; never looks anything up; `private=False` leaves only `OPEN_TO_ALL`. |
| `core/sounds.py` | The three sounds, made here, all above 1.5 kHz; played by `Speaker.chime` through `play_file`, so the echo guard is told. |
| `core/background.py` | `run(label, work)` on a daemon thread; `work()` returns (what JARVIS says, what the brain is told). `step(text)` says what the job on this thread does now (nothing outside a job); `running_now()` in words for the model. `pop_finished()` for `jarvis.py`'s `background_watcher`, which speaks between turns and calls `Brain.add_note()`; `wait()` for one-shot `--say`. |
| `core/speech_stream.py` | `SentenceSplitter` — turns streamed text into speakable sentences (not at "Dr.", "3.5", "example.com"; line breaks cut at once). `Once`: what this turn has already said isn't said again after a tool or a check. The first piece may also be cut at a dash. |
| `core/voice_in.py` | `Ears` — wake word (openWakeWord), listening driven by streamed Silero VAD (`SileroStream` + the I/O-free `Endpointer`), Whisper transcription that starts speculatively at the first pause (`_Guess`), whose text also decides whether the pause ends the request (`sounds_unfinished`), `on_speech`/`on_pause` hooks, `last_timing`. All of it reads one microphone stream kept open for the session (`Mic`: tags JARVIS's own voice as echo, gives a pre-roll; `listening(since=)` replays every block after a time, echo or not). `Ears.guard` is the session's `EchoGuard`, fed every block from `prepare()` on (`_start_guard`, its own thread and its own Silero state, run on the masked signal); the guard's word checks run here (`_check_word` on a thread: `transcribe_word`, Whisper with no VAD filter, no prompt, temperature 0, and "sure" only at no-speech <= 0.45 and log-probability >= -1.2; `word_accept`, normally `is_stop_word`, decides). `listen(lead_in=, since=)` starts already recording from an interruption (`Endpointer.prime`); speech must follow within `voice.cut_in_confirm_seconds` (0.7) or it stops there, and `last_timing["confirmed"]` says which. Text checks for interruptions: `own_words`, `strip_own_words`, `is_stop_request` ("Let's stop.", "Can you stop?" too), `is_stop_word` (the word check: stop words near the start, with Whisper's mishearings of the user's "Stop."), `is_aside`, `is_filler`. Since Phase 8: `voice_id` (set by jarvis.py); `listen()` keeps `last_audio` / `last_cut_in` and judges nothing itself; `take_voice(judge=)` hands them over once, starting the voice check then (after Whisper); `word_voice()` the same for an accepted word check's audio (`last_word_audio`). Since 29 Dec: `wait_for_name()` (standing by) runs `listen(gate=NameGate)`: the small wake model scores every block, the voiceprint sorts out talk that's clearly someone else's, Whisper writes the first ~2 s and the name must open them; the same recording then goes on as the request. Not for JARVIS: `_let_them_finish` waits for a pause, or for the owner's voice coming in over theirs. While recording, `Follower` (`core/speaker.py`) says when the owner stopped and somebody else goes on; only their part is transcribed (`_yours`). `last_timing["sure"]`: Whisper's confidence; unsure in noise is asked again. |
| `core/parakeet.py` | The first listener (31 Dec): NVIDIA Parakeet TDT 0.6B v2 int8 (CC-BY-4.0, English) through `sherpa-onnx`, beam search with `voice.vocabulary` and the user's people as names to expect, 4 threads (8 is slower). Four files with pinned SHA-256 in `~/.cache/jarvis/parakeet` (never in the repo: OneDrive would sync 650 MB); only `--setup` downloads. `Ears.transcribe`: Parakeet's words if its average log-probability is over `SECOND_LOOK` (-0.2), else Whisper listens too and the two are compared; an unclear call counts if either heard the name. Standing by, `first_words`: Whisper also looks when Parakeet made nothing out or wasn't sure (under -0.17); when it was sure, that stands. `transcribe_word` the same. Without the files, Whisper alone. |
| `core/voice_out.py` | `Speaker` — Microsoft's voice over the live connection (`core/live_voice.py`), else edge-tts's connection per sentence, or ElevenLabs; each sentence tries `voice_chain()`: its language's voice, then `voice.tts_backup_voices`, on the open connection first; a voice that fails hands the sentence straight to the next and rests (`_rest`, 5 min doubling); only when no voice answers is the connection or service blamed (`_nothing_made`), and then the offline voices take over: `KokoroVoice` (English, once loaded: `prepare_extras()` loads it `voice.backup_load_after_seconds` after voice-mode start-up, `voice.backup_voice: kokoro`), then the system voice (Windows SAPI, English only here); `render()` = `_render_raw()` (returns the file and whether it's coloured) plus the AI colour (`core/voice_fx.py`) for clips not coloured in memory, falling back to the plain clip if the effect fails; played through pygame; `language_of()` reads Devanagari in the language the user chose (`language_source` = `Brain.language`), else by its words; `open_connection()` / `warm_up()` keep the online voice fast; `last_route` says which way the last sentence was made. `SpeechQueue` — streamed replies: one thread renders sentence N+1 while another plays N; `on_start` (subtitles), pre-rendered clips (the "One moment" acknowledgements), `stop()` for interruptions, `pause()` / `resume()` to hold a reply while JARVIS listens to the user cutting in. Both keep `is_speaking` set so the mic ignores JARVIS's own voice. For the echo guard (`Speaker.echo`): `play_file` warns it before `play()` (`clip_pending`), then hands it the clip decoded at 16 kHz (`_tell_echo`, `voice_fx.decode`) with the Windows volume; `duck()`, `pause()`, `resume()`, `stop()` tell it too. Since Phase 9: `clips` (a `VoiceClips`, set by jarvis.py; None renders as before); `render(text, base, pin=False)` plays a kept clip from disk, renders a sentence said for the second time (or a `pin`ned fixed line) into the cache's folder and keeps it only if the language's own voice made it over Microsoft's service (`_made`, a thread-local set by `_made_by` in every route: sentences, acknowledgements and `say()` render on different threads); `_render_coloured` is the old `render`; `keeps(path)`: `SpeechQueue` and `say()` never delete a kept clip; a pre-rendered clip whose file has gone (evicted, cleared) is rendered again from its text, never silent. |
| `core/echo.py` | `EchoGuard` — interrupt by voice. Per 16 ms frame, the mic's energy in 12 bands against a bound on JARVIS's own echo: the reference (what's playing, placed ~85 ms after `play()`, aligned per clip by GCC-PHAT, max-held over -48..+32 ms) x the typical echo per band (`kappa`, a running median learned from JARVIS's own speech every session, saved in `data/echo.json`) x 12 dB, plus the room noise. Louder isn't enough, it must be a voice: `voicing()` (normalised autocorrelation below 1.5 kHz, Boersma's window correction) with a steady pitch, and Silero (`speech_prob`, set by `Ears`) on the masked signal (`_mask`: every FFT bin under the predicted echo zeroed, overlap-added into `_mhist`). The excess CUSUM counts voiced frames only while JARVIS plays; a frame both steadily voiced and Silero-confirmed is a "both" frame. While playing: 2 "both" frames and enough excess duck (`on_duck`), 4 barge in (`on_barge`), else volume back after 0.6 s (`on_unduck`). With nothing playing: Silero-confirmed excess (`H_QUIET`) and 2 "both" frames. A sound that ends with 4+ steady voiced frames (a run of 3) and no confirmation gets a word check (`on_check(audio)`, no duck); `word_checked(text, accepted)` barges in with `heard` or lets it go. Without Silero, steady voicing alone. Acts only while `armed`; `capture()` gives the masked audio from just before the onset; `barged_at` is when it barged in. `system_gain()`: the Windows volume, read twice a second on its own thread. ~1.1 ms per 64 ms block with Silero. |
| `core/hud.py` | `Hud` — JARVIS's one window (29 Dec; the card since Phase 5), a view of the voice loop. The calls (`idle`, `listening`, `heard`, `voice`, `thinking`, `resume`, `tool`, `tool_done`, `subtitle`, `alert`, `failed`) only update a dict under a lock (~1 µs); one thread of its own does everything with the window: sends the view on a change, the waveform 15 times a second while someone talks (twice in a quiet room, `CALM_AFTER`), polls `Speaker.is_speaking` every 0.125 s. `open_full(screen)`, `to_card()`, `move(words)`, `bigger(±1)`, `words(shown)`: asked from any thread, done on that one (fade out, `SetWindowPos`, wait for the page's size, arrange, fade in). Open it's an ordinary window; covered, the card comes back. Size per screen kept in `data/window.json`. `stay=False` (text mode, `--monitor-demo`, no card): closed instead of put back. `quiet(seconds)` holds the page still while Whisper works. `current` is the one in use; `work` / `calls` / `on_open` come from `skills/monitor.py`. `pieces()`: a long sentence is shown in parts. `desk` / `window_factory` for tests. |
| `core/window.py` | The screens (physical pixels, scale, inches from EDID), where the card and the full window go, `far()` (a TV or projector: bigger type), `page()` (one self-contained file; the 3D scripts kept as text until needed), `asked(text)`: "full screen", "put it on the TV", "bigger", "hide my words" understood without the model (`Jarvis.asked_of_window`). |
| `core/attention.py` | No audio, no clock. `called(text, name, spellings)`: the words after the name when it opens the text, in the many ways Whisper spells it (`_JARVIS`, `data/name_spellings.json` from `--teach-name`); `called_inside`: after somebody else's last words. `Attention.decide(text, who, sure, now)` → answer / ignore / again / pause; `judge_first`: wait for the voice check only when someone else has been about lately. In between the model is asked at once and `Jarvis._not_the_owner` drops the answer unsaid if the voice was someone else's. `ASIDE`: the model may answer "(quiet)" to words not meant for it; never spoken or kept. |
| `core/devices.py` | `DeviceWatch`: a headset plugged in or out; the microphone and speakers follow Windows' default (`voice.follow_headset`). |
| `core/likely.py` | How likely a voice is somebody's (1 Jan), no audio: a score against what that person's own voice scores over that much speech (0.33 for half a second, 0.81 for ten) and what a stranger's does (about 0.07). `quality`: how well a voice is known (four sentences: 0.74 of it). Replaces one bar for everybody; `speaker.accept` / `reject` are left for `Follower` and approvals. |
| `core/distance.py` | `--check-distance`: the microphone opened with and without Windows' noise filter at once, six lines from the chair to 2 m, the better way kept per microphone (`data/mic.json`; `voice.mic_filter: auto`). `without_filter`, `tried`. |
| `core/nearby.py` | The names of towns, suburbs and villages around `user.location` (one OpenStreetMap request, once, `data/nearby.json`) plus places the user asked for. Names for Parakeet to expect, `settle()` for a transcript (only near-certain corrections), `closest()` inside place tools only. |
| `core/speaker.py` | Know who's talking (Phase 8). `fbank()`: Kaldi's 80 log-mel filterbank in NumPy (checked step by step against Kaldi's per-frame formulas in the tests; mean taken out per utterance). `speech_only()`: the voiced 20 ms frames (the room before and after the words pulls every voice together). `Embedder`: one ONNX model on onnxruntime, 2 threads, audio in, unit vector out. `MODELS`: four sherpa-onnx exports with their SHA-256, window and sample scale; `speaker.model` picks one (ResNet34-LM), `download_model()` fetches it once into `data/models/speaker/` (only `--enrol-voice` calls it). `VoiceID`: the voiceprint (`data/voiceprint.npz`: the model's name, the enrolment vectors, up to 60 learned ones), `judge()` (cosine; `accept` / `reject`, and under `min_seconds` only "you" from `short_accept`, never "not you"), `check(*audios)` (several recordings of one person judged together), `approves(*answers)` (a risky step's approval: the answers alone, `approve` over `approve_seconds`, so a lone "Yes." never approves), `approves_request()` (the same bar for "yes for everything"), `submit()` (check on its own worker thread; `Ears.take_voice` starts it once Whisper is done, never beside it), `consider()` (learning: "you" at `learn_score` over `learn_seconds`; learned turns take at most half of `voiceprint()`; one queued save covers a burst), `enrol()`, `log()` (`data/speaker.log`), `warm()`. `Verdict`: `who` (you / not_you / unsure / off), score, seconds of speech, ms, the vector; `label` for the HUD. `Follower`: whose voice goes on, 0.8 s windows every 0.3 s; judges only once the owner has been heard; far quieter for 4 s is somebody else however alike. |
| `core/cache.py` | The cache (Phase 9, `doc/specs/2026-12-17-cache-design.md`). `Store`: `data/cache.db` (never `jarvis.db`), one connection, writes queued for one daemon thread and committed per batch (`write`, `bump` for per-layer hit counts in `stats`, `flush`, `close`); a file that can't be opened leaves `ok` False and everything a no-op; a failed write is counted (`failed`), never raised. `open_store(cfg)`. Helpers: `content_words` (lower case, `STOP_WORDS` and the assistant's name out, Unicode words count), `overlap` (Jaccard, 0 for an empty side), `numbers`, `args_key` (defaults from the handler, text tidied, 1.0 as 1), `looks_failed` (results never kept), `age_words`. `Cache(cfg, store)`, every index in memory: layer 2 `recent` / `keep` / `forget_tool` (`cache.fresh_minutes` per tool; the home city keyed as no place), `refresh_once` / `start_refresh` (home weather, today's calendar, within a minute of going stale); layer 3 `learn` / `shortcut_for` / `forget_shortcut` (`SHORTCUT_TOOLS`; used after two identical choices; tools in `PLACE_ARGS` need the same content words, others `cache.shortcut_match` overlap); layer 4 `answer_for` / `keep_answer` (same mode, exactly the same numbers, the same `_skeleton` of operators and single-letter variables, words without numbers; not within `RECHECK_SECONDS`, 30 min, of the answer's last use: a re-ask that soon is "work it out again"), `papers_for` / `keep_papers` (`cache.papers_match`, at most `cache.answers_days` old), `drop_answer`; `turn` (what it did this turn), `count`. `cache_note` (the `[timing]` line), `report` (`--setup`), `clear` (`--clear-cache`). |
| `core/voice_cache.py` | `VoiceClips` (Phase 9, layer 1): kept clips in `data/voice_cache/`, index in memory (tables `clips`, `seen`). `key()` (text, voice, rate, pitch, AI colour, gap), `get()` (a clip gone from disk is dropped and kept again next time), `wants(key, pin)` (where to render it if it should be kept now: pinned, or seen once before), `add()` (at most `cache.voice_clips`, least recently used first, never one used in the last 120 s), `owns()`, `hits`. Files with no entry, over a minute old, are removed at start. |
| `core/enrol.py` | `--enrol-voice`: the guided minute (six lines read close, three repeated after JARVIS from across the room, four short answers for the report only), recorded through `Ears.listen()` like voice mode, then `VoiceID.enrol` and a report (each line against the rest, the short answers' scores). `--check-voice`: anyone speaks, each utterance gets its verdict and score (for trying it with someone else). |
| `core/live_voice.py` | `LiveVoice` — one websocket to Microsoft's voice kept open between sentences (0.35–0.6 s a sentence instead of 0.9–3 s), on its own event-loop thread; `synthesize()` from any thread, `open()` when a conversation starts, keep-alive every 15 s, closed after `voice.keep_connection_seconds` unused. Built from edge-tts's own URL, headers, token and SSML. `TwoLines` (31 Dec): a second open line is asked for the same sentence when the first has sent nothing for `voice.second_line_after_seconds` (0.6); the first to answer wins. Since 1 Jan the line that was quickest last is asked first, and the second after 0.35 s. |
| `core/memory.py` | `Memory` — SQLite over four tables: `facts`, `conversations`, `reminders`, and `state` (`get_state` / `set_state`: small values that outlive a session, such as the greetings said lately). `last_user_turn()`: when the user last spoke. Since 1 Jan: facts that differ only in a number, a letter or a "not" are two facts (`_details`); `forget` says what it really removed. |
| `core/greeting.py` | Greetings (Phase 6). `due(memory, cfg)` says why one is due: the first conversation of the day (a day starts at 4 am), back after `greetings.long_gap_days`, `user.birthday`, late at night (once a night); `prompt_line()` puts it in the system prompt, so the model opens its reply with a few words (no extra wait); `record()` marks it said and remembers the opening (the last six are listed as not to reuse). `startup_line()`: JARVIS's own first words in voice and text mode (`STARTUP_LINES`, by part of the day, or "Systems online" after a restart the same day); recorded, so the first reply doesn't greet again. |
| `core/voice_fx.py` | The "AI colour" on the voice (Phase 6, `voice.ai_filter`, 0.6 = the light version the user chose by ear): EQ, a faint doubled voice at 11 and 17 ms, a 110 ms room (`colour`, one SOS cascade plus `oaconvolve`). `colour_bytes()` colours Microsoft's MP3 straight from memory into the WAV that plays (`Speaker._save_clip`); `colour_file()` for clips that arrive as files; `decode()` (PyAV directly, skipping the resampler for 24 kHz mono) is also the echo guard's decoder now; `warm()` imports scipy and PyAV at start-up (2.5 s the first time). |
| `core/language.py` | Which language JARVIS replies in, decided in code: `requested(text, current)` recognises "speak in Hindi", "Hindi mein baat karo", "Yes, Hindi.", "stop speaking Hindi" (not translating, writing in Hindi or complaining); `prompt_line()` is the system prompt's last word; `is_language_preference()` spots remembered facts about it. |
| `core/consent.py` | Confirmations: `describe_action()` (what the question says, and what JARVIS says it won't do after a no), `parse_yes_no()` (reading a spoken or typed answer) and `wants_no_more_questions()` ("yes for everything", "don't ask me every time": `Jarvis.confirm` then approves that kind of step for the session, never deleting). `Declined` (Phase 8): a falsy string a confirmation can return; the brain says it instead of "Understood, Sir. I won't ..." (to a guest: "That one needs Sir's voice, so I won't ..."). |
| `core/gemini.py` | Every Gemini call goes through `shared(cfg).generate()`: hard per-request timeout, failover from `assistant.model` along `assistant.fallback_models` on busy/quota/timeout errors, and a bench that skips a busy model for a few minutes (doubling while it stays busy). Raises `AllModelsBusy` (with a `.spoken()` sentence) only when every model failed. `stream()` on the main chain is hedged: when the newest model still waiting has sent nothing for `assistant.hedge_after_seconds` (6), the next model is asked too (at most two at once) and the first to answer wins; `_settle_losers` closes late answers and benches late failures. A bad request (400) stops further hedging but doesn't sink a model still answering. `warm_up()` wakes the connection in the background after an idle gap (it goes cold, see Gotchas); requests never wait for it. `generate()` / `stream()` take `models=` for another chain (`assistant.reasoning_models`; the bench is shared), and `long_request(seconds)` gives a call a longer deadline that Google actually honours (see Gotchas). One instance per process, shared by the brain, `look_at_screen`, `solve_carefully` and document drafting. |
| `core/openrouter.py` | OpenRouter behind Google's own client shapes (`client.models.generate_content[_stream]`), so `core/gemini.py`'s failover, hedging and bench and everything above work unchanged. Models are `model@host`, four chains plus the small one in `assistant.openrouter`: `quick` (`Brain._ask_second`), `everyday` (`cfg.models`), `strong` (`cfg.strong_models`, hard problems), `writing` (`cfg.writing_models`, documents and pages), `screen` (`cfg.screen_models`). THE RULE, in code: every request names its host, `zdr`, no training, no fallback elsewhere, Google hosts refused; private data goes only to hosts that keep nothing (the user, 31 Dec). `_settled` (GPT-OSS's history), `_GARBLED` (its first words checked), `_loosen` (null settings), `check_credit` / `low_credit` (`Jarvis.credit_watcher`: at $2 and $0.50). |
| `core/config.py` | `Config` (dotted lookup over `config.yaml` + `.env`, plus `cfg.models`, the main-then-fallbacks chain, and `cfg.address()`: how a line written in code addresses the user, `user.address_as` mostly and `user.address_sometimes` about `address_sometimes_share` of the time, Devanagari forms via `address_devanagari()`) and `path_is_allowed()`, the filesystem guardrail. |
| `skills/registry.py` | `Registry` — collects tools, emits JSON-Schema tool descriptions for Gemini's function-calling, loads skill modules listed in `SKILL_MODULES` and enabled in `config.yaml`. Plus the `obj`/`s`/`num`/`integer`/`boolean`/`array` schema helpers, `SpokenAnswer` (a result the user already heard), and the per-turn `speak` / `cancelled` hooks and `user_text` (the user's own words this turn, for rules a tool enforces itself) the brain sets; `cache` (Phase 9), the session's `Cache` when the brain has one. |
| `skills/visuals.py` | Pages in windows (Phase 7). `assemble()` makes any page self-contained: the error collector (`COLLECTOR`, first script: `window.__jv.errors`, failed scripts and stylesheets but not tiles), the kit's CSS and JS, and only the vendored libraries it uses (`libraries_used`: any mention of `jv-map` / `jv-scene` / `jv-chart`, `L.`, `THREE.`, `new Chart(`, or a CDN tag for them, which is then dropped), inlined; `</script` in a library is escaped. `save_page` writes `data/visuals/<name>.html` and the model's own source to `<name>.src.html` (what `read_visual` returns and what edits start from). One window per name (`_windows`): showing a name again reloads its window. `present()` shows a page and reads its errors back (`page_errors`: waits for the page's own id and `readyState`, then `PROBE_JS`; "shows nothing" counts); `open_hidden` + `reveal` check a page hidden first; `run_js` updates a live page; `prewarm()` keeps one hidden window ready (`_spare`). Pages load from `file://` URLs, not `html=`. `show_visual` (quick: the everyday model writes it, kit preloaded; `kit=False` shows a page exactly as built, e.g. Claude's). `show_page(name)` brings a page back ("open the map"); `show_visual` never draws over a real route: it shows the route again. |
| `skills/ui_builder.py` | `build_ui(request, name, level, title)` (Phase 7). Detailed (default): `_detailed` in the background (`core/background.py`) — the designer (`assistant.reasoning_models`, then the everyday models; `BUILDER` is the kit reference and the rules: honesty, SIMULATED tags, grid rows summing to 12) writes the page, it's loaded hidden, its errors go back to the designer once (`FIXER`), then it's revealed and announced. Changes start from the saved source. Advanced: `_advanced` starts a Claude Code job with `advanced=True` (`ADVANCED_BRIEF`; the simpler version beside it as `previous-version.html`); the user's rule is enforced against their own words (`ASKED_FOR_MORE` on `registry.user_text`): advanced only when they asked for more or the page already is advanced, and a page they call too simple shifts up even if the model forgot the level. |
| `skills/maps.py` | `plan_route(origin, destination, via, vehicle, daily_km)` (Phase 7). At once: places (`find_place`: Open-Meteo's search shared with the weather, then Nominatim), the road route (`road_route`: Valhalla, motorcycle / motor_scooter costing obeys roads that ban two-wheelers; OSRM backup with a warning), `Line` (km along, distance off, ~60 km stretches), `_days`, the page (`PAGE`, built from the kit, no model) shown with Google Maps buttons per day. Background (`_enrich`): overnight town names (Nominatim, 1/s), elevation (Open-Meteo, 100 points), weather at the day ends, places per stretch (`places_in_piece`: an Overpass box query, two at a time on different servers, filtered by distance per kind, `thin_places` through towns) pushed live into the page (`jvRoute.*` via `visuals.run_js`), then `_summary` spoken (counts, the longest stretch with no fuel listed, day ends, weather). Cached in `data/routes/<key>.json`. `maps.places: google` uses `_google_places` (Places API searchAlongRoute, untested without a key). Since 1 Jan: `where_is(place)` (one place: address, area, a Maps link); `near()`, `_precise`, `_area_in`: a place is looked for around home first, road names and landmarks too, and one only found roughly is said to be (`INEXACT`). |
| `skills/google_links.py` | `open_google(app, ...)` (Phase 7): Gmail compose, Calendar event template, Maps search and directions (two-wheeler mode), YouTube, Drive search, docs.new / sheets.new / slides.new / forms.new, meet.new, Translate, Keep, News, opened ready-filled in the browser (`link()` builds the URL). No sign-in; the user presses Send or Save. |
| `skills/google_services.py` | The user's Google account (key `google`, off until signed in): Calendar (get, create, update in place with its own reminder, delete after looking it up), Gmail (list, read, draft, send), Tasks, Drive (search, read: Docs as text, Sheets as CSV; upload), Docs (`doc_requests`: simple Markdown to API requests, UTF-16 positions, lists grouped so numbering holds), Sheets (create from rows or CSV, read, append), Slides (title slide plus one per entry), `show_my_day` (a kit dashboard plus a summary). Sign-in only through `python jarvis.py --google-signin` (`sign_in`); a tool never opens a browser; `_credentials` checks the token before any import. `send_email`, `delete_calendar_event`, `drive_upload` are in `safety.confirm_before`. httplib2 isn't thread-safe and the cache's threads call these tools beside the turn's own, so each connection serves one request at a time and is then kept for the next, on any thread (`_Connections`, `_pooled_request`; one per thread meant a new connection every turn). `check_recipient` is `send_email`'s precheck (29 Dec): "me", or an address made up for the user, becomes the signed-in Gmail (`own_address`); any other must come from the user, the conversation (`registry.seen`) or their mail. `_messages` reads all emails in one batch. |
| `ui/kit/` | `jarvis-kit.css` / `jarvis-kit.js`: the look (scoped to `jv-*` and `body.jv`) and the components (`jv-app`, `jv-grid`, `jv-panel`, `jv-stat`, `jv-gauge`, `jv-ring`, `jv-bar`, `jv-chart`, `jv-table`, `jv-list`/`jv-item`, `jv-timeline`/`jv-event`, `jv-log`, `jv-tabs`, `jv-radar`, `jv-wave`, `jv-scene` with presets, `jv-map`, `jv-clock`, `jv-countdown`) and helpers (`JV.ready`, `JV.tick`, `JV.scene`, ...). Custom elements without shadow DOM, set up once the document is parsed; component errors go to `window.__jv.errors`. `ui/vendor/`: three.js r128 (+ OrbitControls), Leaflet 1.9.4, Chart.js 4.4.1, each checked byte-for-byte on two CDNs (`ui/vendor/README.md`; `--setup` checks the hashes). |
| `skills/reasoning.py` | `solve_carefully` — hard problems to `assistant.reasoning_models` at `reasoning_thinking` ("low"), streamed straight into the voice through `reg.speak`, returned as a `SpokenAnswer`. `speak_answer=false` returns the full working (LaTeX) for a next step such as a document; `check_with_code` adds Google's Python sandbox (~2 s). Since Phase 9: with `reg.cache`, the same problem (same mode, numbers and operators) is answered from the store at once, spoken after `EARLIER`, unless asked again within 30 minutes or with `check_with_code` (fresh work then); only a complete answer is kept (not cut off, not broken off). |
| `skills/documents.py` | `create_document` (content: built at once; brief: drafted in the background by the reasoning models, `core/background.py`), `add_to_document`, `read_document`. A Markdown dialect (`FORMAT`) → python-docx: native Word equations (LaTeX → latex2mathml → Office's MML2OMML.XSL; pictures without Office), numbered equations, captioned tables and figures, charts (`chart_png`, also used by the data tools), figure slots, code, A4. Drafts get a "check all values" note, and charts whose numbers aren't in the brief become figure slots. "The document" is resolved by `_resolve()`: blank path = the newest entry in `data/documents.json` (every document JARVIS made or edited), a title or name matches those first; additions to a draft still being written are queued (`_pending`) and applied once it's saved; `section` inserts at the end of that section (`_section_end`); a file open in Word is closed there first (only with no unsaved changes) and reopened (`_release_from_word`), and read through Word when it's locked (`_read_via_word`). `fill_figure_slots` (background: the reasoning models plan a computed figure per empty slot, keyword fallback, charts only of the document's own numbers via `_chart_from_tables`) and `remove_figure` (renumbers captions and references; `_drop_unused_images`). Drafts: `_keep_charts_with_data` drops invented charts, `_slots_to_figures` turns empty slots into figures or removes them. |
| `skills/figures.py` | Computed figures for documents (```figure blocks): a real 2D SIMP topology optimisation (`optimise`, presets caliper / bracket / cantilever / bridge / mbb, cached per problem) and from it `von_mises` (MPa for the load and thickness), `temperatures` (steady conduction, relative), convergence and an oblique 3D view (`_extruded`); the design-space schematic; flowcharts. `render(spec)`; `_from_caption` fills settings a caption states; `kind_for_caption` maps slot captions to kinds. Assumptions are printed on every figure. |
| `skills/data_science.py` | `inspect_data`, `chart_data`, `quick_model` on CSV / Excel / JSON / Parquet. Tables cached by path and modification time; pandas / matplotlib / scikit-learn imported in a background thread 15 s after start-up. |
| `skills/web.py` | Search through `web.search_order` (Tavily, Brave, Serper with keys; ddgs; Wikipedia) on one kept-open `requests.Session`; `search_papers` (OpenAlex, then arXiv); weather (Open-Meteo, then wttr.in); news; pages; definitions. Since 1 Jan: a misheard town becomes the closest one near home, said openly (`_place_meant`); the weather says now, high and low in words; `web_search` results end with `ONLY` (only what's written here is known). |
| `skills/claude_code.py` | Hands big jobs to Claude Code (`claude -p`) in background threads, on the user's Pro subscription. Each job gets a folder under `~/JarvisWorkspace`; job records and Claude session ids persist in `data/claude_jobs.json` so `refine_claude_job` can `--resume` a build days later. Since Phase 7 a record is saved the moment a job starts, with its `pid` and a session id chosen up front (`--session-id`), and `recover()` (called by `Jarvis.start`) watches a build still running from the last session (`_watch_orphan`), settles one that finished while JARVIS was off (`_settle`, from Claude Code's own session file: `session_info` / `_read_session` read `~/.claude/projects/<folder>/<id>.jsonl` for the brief, the final summary and per-request usage) and adopts workspace folders with no record (`_adopt_folders`); anything finished in the last day is announced. `advanced=True` jobs (build_ui's advanced level) are never called Claude to the user. `claude_usage` totals today's jobs and every Claude Code session's output tokens. `jarvis.py`'s `claude_job_watcher` tells the brain the moment a job finishes (`Brain.add_note()`, `_job_note`: summary, folder, page), then, in the next gap between turns, opens its page and announces it. `check_claude_jobs` gives a finished build's folder and page (`page_of`: its `index.html`, else its newest `.html`) and says STILL RUNNING, not finished yet, for one that isn't, and what it's doing now. Since Phase 10 a job writes `stream-json` to `data/builds/<id>.jsonl` (a file, not a pipe, so it survives JARVIS closing), followed by `_Follower` (`reader_of(id)`); `redirect` stops a build, waits for its process to end and resumes the session with the new instruction (tool `redirect_claude_job`; the stopped half isn't announced); the plan's allowance comes from the same output (`allowance_words`, the HUD at 80% and 90%); `show_claude_job(job="")` puts a finished build's page on screen (blank = the latest), so the model never searches for the files. |
| `skills/build_reader.py` | `BuildReader`: Claude Code's live output (or a session file, `read_session`) → `Step`s (tool, path, status, lines so far, diff). Advanced builds: `_unnamed` takes Claude's and the models' names out of everything it returns. |
| `core/telemetry.py` | What's happening, as spans (`start`, `event`, `end`; ~1 µs a call, never raises), the last 1,000 in memory and a day log in `data/telemetry/` (14 days). `arguments()` keeps only harmless arguments, none for private tools; attributes starting with "_" (the user's words) are never logged. `within(span)` / `note(text)`: an event on whatever this thread is doing (`core/gemini.py` says which model was busy). Roots: `request` (`Brain.think`, with `model` and `tool` spans under it from `_call_model`, `_ask_second`, `_run_tool`), `work` (`background.run`, its `stage`s from `background.step("writing it")`), `job` (a build). |
| `skills/monitor.py` | What the window shows when it's open: builds and JARVIS's own work. `View.changes` sends the page only what's new, while `hud.current` is open; `stop_build`, `redirect_build`, `step_details` are what the page may call (`PAGE_CALLS`); `card_work()` the card's one line; `show_monitor(job, action, screen)` the tool, `obey(order)` the phrases `core/window.py` recognised; `Replay` / `demo` for `--monitor-demo`. Opens only when asked (`monitor.open_with_builds`). `Activity` is View's counterpart for JARVIS's own work: rows from telemetry in plain words, never "Claude" (`_BUILD_LABELS`). |
| `ui/jarvis/` | The window's page. `page.html` (look and layouts: card, wide, tall, across the room), `shell.js` (state, subtitles in parts, waves, layout; loads the 3D core 450 ms after opening), `panels.js` (steps, code, gauges, the redirect box), `brain.js` (the living brain; fixed circuit per part, drops a level when slow), `cards.js` (panels), `home.js` (at rest), three themes as colour tokens in `page.html` (`Hud.wear`), `hologram.js` (builds: three.js with bloom from `ui/vendor/postprocessing/`; each bar of light is a real line of code; at most 30 frames a second, none when nothing changes; `monitor.effects`). |
| `skills/*.py` | The tools themselves. Each module exposes `register(reg)`. |
| `tests/` | Sandbox tests that stub the Gemini client. Run these after any change. |

---

## Conventions — follow these

**Tool functions are plain Python functions.** No classes, no decorators. They
take keyword arguments matching their schema and return a string (or a
dict/list, which the brain JSON-encodes). They never raise for expected
failures — they return a human-readable sentence explaining what went wrong,
because that sentence goes straight back to the model, which will reason
about it and try something else.

```python
def open_app(name: str) -> str:
    try:
        ...
        return f"Opened {name}."
    except Exception as e:
        return f"Couldn't open {name}: {e}"   # not raise
```

**Tool descriptions are prompt engineering, not documentation.** They are the
only thing that decides whether the model calls your tool at the right
moment. Write them for the model: say what it's for and when to reach for it.
Compare:

- Bad: `"Captures the screen."`
- Good: `"Actually LOOK at what's on screen and answer a question about it.
  Use for 'what am I looking at', 'read this error', 'summarise this page'."`

**Everything JARVIS says is spoken aloud.** No markdown, no bullets, no code
blocks, no emoji in anything that reaches `say()`. The `PERSONA` string
enforces this — don't weaken it. Numbers and units should read naturally.

**Cross-platform or explicitly guarded.** `OS` in `skills/system_control.py`
is `"Windows" | "Darwin" | "Linux"`. Branch on it; never assume. The target
machine is a Windows/Mac laptop.

**Filesystem access goes through `path_is_allowed()`.** Every tool that takes
a path must call it first and return the refusal string on failure. No
exceptions — this is the seatbelt.

**Destructive tools go in `safety.confirm_before`.** The brain routes those
through `Jarvis.confirm()`, which asks out loud and requires a spoken yes.

**Config over constants.** Anything a user might want to change belongs in
`config.yaml`, read via `cfg.get("dotted.path", default)`. Secrets belong in
`.env` via `cfg.secret("KEY")`. Never hardcode either.

---

## Adding a skill

Three steps, no framework:

```python
# skills/my_skill.py
from skills.registry import obj, s, integer

def do_thing(target: str, count: int = 1) -> str:
    try:
        ...
        return f"Did it to {target}, {count} times."
    except Exception as e:
        return f"Couldn't: {e}"

def register(reg) -> None:
    reg.add("do_thing",
            "One or two sentences telling the model what this is for and "
            "when to use it. Include example phrasings the user might say.",
            obj({"target": s("What to act on."),
                 "count": integer("How many times.")},
                ["target"]),                       # required params
            do_thing)
```

1. Write the module.
2. Add `"my_skill": "skills.my_skill"` to `SKILL_MODULES` in
   `skills/registry.py`.
3. Add `my_skill: true` under `skills:` in `config.yaml`.

`reg.memory` is available inside `register()` if the skill needs the database
(see `skills/knowledge.py` for the closure pattern).

You never write routing logic. The model reads the description and decides.

---

## Testing

```bash
python tests/test_skills.py   # config, memory, handlers, schemas, Claude jobs (fake CLI)
python tests/test_loop.py     # the agentic loop against a scripted fake model
python tests/test_cache.py    # the cache (Phase 9), on temp files only; seconds
python tests/test_reliability.py  # tool groups, second service, memory, clean speech; seconds
python tests/test_ideas.py    # hidden orders, always yes / no, learning, the briefing; seconds
python tests/test_live.py     # what the 29 Dec live test found: recipients, corrections, long waits; seconds
python tests/test_monitor.py  # builds followed, redirected, the monitor; "5 7" runs only those parts
python tests/test_listening.py # the name, open conversations, whose voice; seconds
python tests/test_window.py   # screens, the page at 14 sizes (headless Edge), one window; "3" skips the slow part 2
python tests/test_people.py   # guests, people cards, visitors' voices; seconds
python tests/test_mood.py     # feelings, sarcasm, "tone it down"; 20 s
python tests/test_openrouter.py # what is sent and where, failover, credit, garbled answers; seconds
python tests/test_live31.py   # what the 31 Dec live test found; "5 13" runs only those parts
python tests/test_live0101.py # what the 1 Jan live test found, 18 parts; the same
# test_skills.py is in five parts that can run at the same time: "1" to "5"
python tests/test_living.py   # brain, panels, home, themes, sounds; 3 5 7 9 drive Edge: run those one at a time
# timing checks fail when several suites run at once: run that one alone before suspecting a change
python tests/noise_bench.py requests name talk car crowd talker far  # not a test: how well it hears in noise
```

Both stub the Gemini client, so they cost nothing and need no network. They
cover: the path guard, memory persistence and dedupe, every tool handler,
schema well-formedness, multi-hop tool chaining, tool results being fed back
correctly, the confirmation gate blocking on "no", unknown tools, wrong
arguments, API failure, and context trimming. Since Phase 3 also: documents
built and read back (equations, numbering carried on, drafts from a fake
writer, invented charts turned into slots), the data tools on a generated
CSV, search and paper fallbacks over a fake network, background
announcements, and `solve_carefully`'s spoken answers ending the turn
(including interruption and text mode). Since Phase 4: `EchoGuard` on
speech-like test voices (harmonics with a vowel's formants per syllable: with
one spectral shape for every voice, the user was barely distinguishable)
through a simulated echo path with ducking applied for real, and two
real-time turns through the actual `_think_and_speak`, guard and
`SpeechQueue` with a fake speaker, mic and model (a cut-in, a false alarm,
an aside while thinking). Since 4 Dec also: typing, knocks and coughs over
JARVIS (a cough with Silero fooled), a word check accepted and dropped, the
masked capture, the cut-in early exit, a stray word from a noise and a word
check's stop in a real turn, push-mode keys. Since Phase 5: the HUD with a
fake window that records what the page is sent (calls never wait on a slow
page, bursts are merged, any text arrives intact as ASCII JSON, the
waveform only while listening, "speaking" read from the speaker, a broken,
missing or closed window), and a real-time turn that shows thinking, the
tool's spinner, then speaking; `on_tool_done` in the loop. Since Phase 7:
Claude jobs saved at start, settled or watched after a restart, folders
adopted, today's usage (a fake `~/.claude`); pages assembled with only the
libraries they use, one window per name, errors read back, a detailed build
fixed once by a fake designer, the advanced level only on the user's own
words; routes (fake Valhalla, OSRM, Overpass, Open-Meteo), places filtered
and thinned, the spoken summary, plan_route cached; Google links, Docs
requests (UTF-16 positions, grouped lists), Sheets rows, not-signed-in
messages, my day; the 10 Dec claim phrasings in `test_loop.py`. Since
Phase 8: the filterbank against Kaldi's steps done frame by frame, the
voiced-frame trim, the verdict rules and learning on a fake model (tones
for voices, `_fake_embed`: RMS per band, so audio judged together mixes by
how long each voice spoke), every `confirm()` path (the owner, the
owner's lone "Yes." asked once more, someone else's yes to the owner's
request, a guest refused without a question, not sure then the owner, not
sure then a guest or a no, a cut-in never refused outright, blanket
approvals only for a request clearly the owner's, no voiceprint), `listen()` judging nothing until `take_voice()`, the HUD mark,
the real model when it's downloaded, and a `Declined` no in
`test_loop.py`. Since Phase 9, `test_cache.py`: the store (a corrupt or
blocked file, a failed write), the helpers, voice clips (kept the second
time, fixed lines the first, never a backup voice's, least recently used,
a clip gone from disk, the queue and `say()` never deleting a kept clip),
recent results (fresh, expired, failures never, the home city, refresh),
shortcuts (twice first, places and topics agreeing, nothing to go on),
checked answers (same numbers only, papers for a week, `solve_carefully`
from the store, cut-off answers never kept), the `[timing]` note, the
`--setup` report, acknowledgements kept at power-down; and `test_loop.py`
sections 26-29: the system prompt unchanged across minutes, a lookup
answered from the cache with its age, a calendar change clearing it, a
gated tool never cached, a shortcut's "One moment" before the model call
and its one-hop answer, a slow lookup dropped, a shortcut the model didn't
trust forgotten, nothing learned from a cut-off turn, paper answers
attached and dropped. They take a few seconds each (test_skills a few
minutes in all: its real-time voice turns now and then fail on a busy
machine; run it again before suspecting a change). Redirected to a file,
test_skills' Devanagari lines fail on the console's code page: set
`PYTHONIOENCODING=utf-8`.

For pages on the real screen when the display is asleep (ImageGrab gives
pure black), render the saved page with headless Edge:
`msedge --headless=new --screenshot=out.png --window-size=1650,1080
--virtual-time-budget=7000 file:///.../data/visuals/<name>.html` (WebGL,
maps and charts all draw).

For the HUD on the real screen, a throwaway script outside the repo that
runs like `main()` (a hidden window, then `webview.start(func=...)`), opens
`Hud`, steps it through its states with a fake mic level and takes a
screenshot of the corner (`PIL.ImageGrab`) shows its look, place and size;
`GetForegroundWindow` before and after shows whether it took the keyboard.
End such scripts with `os._exit`: a window left open keeps the process
alive.

For barge-in on real audio, record first, then iterate offline: play
sentences through `Speaker.render` + pygame while recording the mic exactly
as `Mic` does (16 kHz, 1024-sample blocks, callback times), and feed the
recording to `EchoGuard` block by block with the clips registered at their
`play()` times, applying a duck to the recorded echo ~85 ms after the guard
asks for it. Ask before playing anything aloud, and save recordings outside
the repo (a script that `chdir`s into the repo put one in it once). For
noises, a guided session works: a Tk window (always on top, big text, a
countdown) tells the user what to do when (type, tap the laptop, knock the
table, cough, say short commands), first with JARVIS silent, then talking,
and the segment times are logged. Noises recorded with JARVIS silent can be
added to recordings of JARVIS alone at their real level (the mic sums
sound linearly), which gives a closed loop with exact timing: apply the
duck to the echo only.

For live checks the stubs can't cover, write a throwaway script outside the
repo that drives the real `Brain` with `on_text` (as voice mode does), and
open generated `.docx` files in Word over COM
(`comtypes.client.CreateObject("Word.Application")`, `OMaths.Count`) to
confirm Word accepts them and the equations are native.

**A live Brain in a script touches the user's real machine.** Give it a
`confirm_fn` that declines, and replace the handler of every tool the test
doesn't exercise with a stub (allowlist the ones it does). Keep documents
out of the user's folders (patch `documents._target`, guard
`documents._append`, isolate `documents._docs_file`) and out of Word
(`documents.open_file`, `documents._release_from_word`). On 2 Dec 2026 a
replay guarded only the document tools: the model, refused, wrote Python to
edit the user's real document, and with no `confirm_fn` it ran unasked. It
was reverted, and `Brain._run_tool` now refuses gated tools when there's no
`confirm_fn` at all.

**Run both after any change.** If you add a tool, add a `check(...)` line for
it in `test_skills.py`. If you change the loop, extend `test_loop.py`.

Manual smoke test for anything voice-related, since the tests can't cover audio:

```bash
python jarvis.py --setup      # must report "All set"
python jarvis.py              # say "Jarvis", then "what's my battery at"
```

---

## Gotchas already hit

- **`sounddevice` raises `OSError`, not `ImportError`,** when PortAudio is
  missing. Any import check must catch broad `Exception`. `preflight()` does.
- **`duckduckgo_search` was renamed to `ddgs` in 2025, and the old package
  now returns nothing for every search** (no error, just empty results),
  so the model reported "no headlines" and retried searches four times.
  `ddgs` is the requirement; `skills/web.py` still tries both imports.
- **Context trimming must cut only where a user turn begins.**
  `Brain._trim()` moves the cut BACK to the user message that started that
  turn. A window opening on a model turn with a function call gets
  `400 "Please ensure that function call turn comes immediately after a
  user turn or after a function response turn"`. Every following turn
  then failed the same way, because each failed turn only added one
  message and the cut kept landing inside the same long tool chain. Don't
  simplify it back to a slice, and don't walk forward (forward skipped tool
  results but stopped on the model's function call).
- **A turn that fails must still end with a model reply in
  `Brain.messages`** (`Brain._end_turn()`). A dangling user message gets
  answered later alongside the next one. That's how a backlog of failed
  requests (write a file, delete it, run Python, type text) all ran at
  once in a single turn. The same goes for an empty Gemini response
  (`content=None` on MAX_TOKENS, MALFORMED_FUNCTION_CALL or safety): it gets
  a spoken reply, and an empty model turn is never stored.
- **A "no" at a confirmation ends the request, in code.** Gemini (the
  lite models at least) ignores a declined tool result. It announced "That
  file has been deleted as you requested" with the file still there, even
  with a `NOT DONE` result and a persona rule against it. So `Brain.think()`
  stops the turn at a decline and says `Understood, ... I won't <action>`
  itself (`core/consent.describe_action`). Any other calls in that batch get
  a `NOT RUN` response, because every function call needs a response or the
  next request is rejected. Don't hand the summary back to the model.
- **Yes/no from speech is parsed in `core/consent.parse_yes_no()`.** The
  old check had no "okay", so an "okay" silently cancelled the script that
  would have built a Word document, and JARVIS then claimed it existed. A
  "no" anywhere wins, and an unclear answer is asked once more, then
  counts as no, out loud. `run_python` / `run_shell` take a required
  `purpose` that the question reads out, so a yes is to something specific
  ("run a Python script to install the python-docx package"), never "That
  will run run python".
- **OneDrive moves Desktop and Documents** (here
  `...\OneDrive - Accenture\Desktop`), so `~/Desktop` is the wrong folder.
  The model, left to guess, wrote to `C:\Users\Kunal\Desktop`.
  `config.known_folders()` asks Windows for the real paths, and the system
  prompt carries them. Tool descriptions mustn't carry example values the
  model can copy: get_weather's "e.g. 'Pune, India'" became its default city.
- **`Brain.messages` is a list of plain dicts, translated to Gemini
  `types.Content` objects fresh on every call** via `_to_content()` — it's
  never passed to the API directly. If you write a test that snapshots
  `self.messages` itself (not the per-call `contents` list), deep-copy it;
  it's still mutated in place via `.append()` every hop.
- **Gemini function-call parts carry a `thought_signature`** (a bytes blob,
  sibling of `.function_call` on the `Part`, not inside it) that must be
  echoed back verbatim when replaying that turn in the next request, or
  the API rejects it. `Part.from_function_call()` has no parameter for
  this — build the part with the general `types.Part(function_call=...,
  thought_signature=...)` constructor instead, as `_to_content()` does.
- **Tool results go back with `role="user"`, not `role="tool"`** — despite
  what some Gemini docs suggest, this API generation only accepts
  USER/MODEL/SYSTEM-family roles; `role="tool"` is rejected outright. The
  internal `self.messages` dict still uses `"role": "tool"` for clarity —
  only `_to_content()`'s translation maps it to Gemini's `"user"`.
- **Any single Gemini model can be overloaded for hours.** `gemini-3.6-
  flash` did it first, then `gemini-3.1-flash-lite` (the stable pick at
  the time) returned `503 UNAVAILABLE "high demand"` or hung until a `504`
  for 30+ minutes while sibling models answered in 1-2s. Two lessons:
  the SDK does **not** retry by default (`retry_options=None` means one
  attempt) but it also has **no timeout**, so an overloaded model shows up
  as a silent multi-minute hang rather than an error. That's why every
  call now goes through `core/gemini.py`: a hard per-request deadline, failover
  along `assistant.fallback_models`, and a bench so the busy model is
  skipped for a few minutes. Never call `client.models.generate_content`
  directly from new code; use `gemini.shared(cfg).generate(...)`.
  `--setup` pings every model in the chain, so it shows which are busy.
- **Failing over mid-turn means replaying one model's function call to
  another.** Gemini 3 rejects a replayed call with *no* thought signature
  (`400 "Function call is missing a thought signature"`). Each model turn in
  `Brain.messages` records which model produced it, and `_to_content()`
  swaps in Google's documented placeholder (`gemini.FOREIGN_SIGNATURE`) for
  calls made by a different model than the one being asked. Both the
  placeholder and the original signature were verified accepted across
  models; the placeholder is the documented route.
- **The `gemini-2.5-*` models return 404 for new keys.** Don't put them in
  `fallback_models`. A 404 benches the model for a day rather than failing
  the turn.
- **`psutil`'s battery field is `secsleft`, not `secs_left`.** This typo in
  `system_status()` silently dropped the entire `battery` key for months
  behind a bare `except Exception: pass` — the model correctly noticed
  battery data was missing and kept trying other tools to get it. A
  silently-swallowed exception in a tool is worse than a loud one; prefer
  narrower excepts where practical.
- **`pywebview` must run on the process's main thread** on this Windows/
  WebView2 backend — confirmed by hitting `WebViewException: pywebview
  must be run on a main thread` directly, contrary to some docs suggesting
  Windows is more flexible than macOS here. It also refuses to `start()`
  with zero windows created (`create_window()` must happen first). This is
  why `jarvis.py`'s `main()` creates a hidden placeholder window, then runs
  *all* of JARVIS's actual logic inside `webview.start(func=...)`'s
  background thread — not just when a visual is requested. Don't try to
  spin up pywebview lazily from inside `skills/visuals.py`'s `show_visual()`
  on its own thread; that was the first (broken) design.
- **openWakeWord defaults to `.tflite` model files**, but we deploy with
  `onnxruntime` (better Windows wheel support than `tflite-runtime`) — the
  `Model(..., inference_framework="onnx")` argument in
  `Ears._load_wake_model()` is required, not optional. Also,
  `download_models()`'s "already cached" check looks for the `.tflite`
  filename specifically, even though we only need the `.onnx` one — so it
  will always attempt a network download unless wrapped in try/except, even
  when the `.onnx` files you actually need are already present locally.
- **Listening uses Silero VAD, not a loudness threshold.** The old
  threshold came from one second of calibration at start-up. One noisy
  second set it to 0.074, and normal laptop-mic speech (around 0.03) never
  crossed it. The Enter key's click started the recording and the "silence"
  after it ended it 1.2 s later, before you'd said anything.
  `core/voice_in.py` now streams faster-whisper's bundled Silero model,
  carrying its h/c state between 512-sample windows (verified identical to
  the whole-clip call). `Endpointer` holds the start/stop rules with no
  audio I/O, so tests feed it directly. `calibrate()` uses the median block
  loudness, capped at 0.03; only barge-in and the no-Silero fallback use it.
- **Whisper mishears names and domain terms** on a laptop mic: "jealous"
  for Jarvis, "genocide" for generative design. `transcribe()` passes
  `hotwords` (the assistant's name plus `voice.vocabulary`), the
  `voice.speech_hint` sentence as `initial_prompt`, and `beam_size` 5.
  `collapse_repeats()` removes Whisper's sentence loops on unclear audio,
  and `echoes_prompt()` drops a transcript that is only the prompt's own
  words (Whisper "hears" its prompt in noise). "Bye" / "that's all" end the
  conversation (back to the wake word), handled before the model sees them,
  give or take "okay", "so", "thanks" and the assistant's name; Whisper's
  "by" counts ("Okay, by Jarvis." went to the model as a request). A
  farewell ending a longer message ("...having my dinner. So bye.") gets
  its reply, then ends the conversation (`exit_intent` returns `"after"`).
  "Goodbye" / "shut down" quit.
- **Whisper costs the same for every utterance, however short.**
  faster-whisper pads to a 30-second window (`pad_or_trim` to 3000 frames;
  CTranslate2 rejects anything else), so on this laptop "Thank you" takes
  as long as a 10 s sentence: `small` ~3 s, `base` ~1 s. Beam size and
  threads barely matter (`small` was best at 6 threads, ~15%). On 12 noisy
  technical requests, word errors: `small` 9%, `base` 14%, `base` with the
  speech hint 9% (each still misses some words the other gets). Hence
  `base` + hint is the default. Measure before switching back: this was
  half of the 30 Nov "it's lagging" complaint, and the old `[timing]`
  line couldn't show it (its clock started after transcription).
- **Transcription starts at the first pause** (`speculate_after_seconds`,
  0.25 s), while the endpointer waits out `silence_seconds`. The guess is
  keyed by `Endpointer.last_speech`: if more speech arrives it's stale and
  ignored. One model instance serialises concurrent calls in CTranslate2,
  so a stale guess still running delays the final transcription by its
  remainder; that's why only one guess runs at a time.
- **Long spoken requests were cut off** (2 Dec 2026 voice log), two ways:
  the 15 s cap on one recording ("...stress distribution across the
  optimized": the user pauses to think, so 28 words filled 15 s), and the
  1 s pause rule ("Okay, but yeah...", "Let's say for the development of
  the Jarvis."). A longer `silence_seconds` would slow every reply, so the
  guess decides instead: after `silence_seconds`, `listen()` ends once the
  current guess is ready if `sounds_unfinished()` says it's finished, else
  waits up to `unfinished_silence_seconds` (3 s). Whisper base + hint here
  ends finished requests in "." or "?" (even "Yes."); cut-off speech came
  back as "with the...", "figures for?", "because?", "on UM.", "Can you do
  one thing?". On the 199 saved requests it flagged 3, all real cut-offs.
  Real speech fed in real time: finished requests heard 1.02-1.09 s after
  the last word, before and after; 2.5 s pauses after a lead-in or
  mid-sentence, and a 24 s request, now arrive whole. Cap now 60 s. Once
  speech has started, Silero counts down to `vad_keep_threshold` (0.35, its
  own rule), so quiet word endings aren't a pause. Test speech from SAPI
  carries ~0.65 s of silence after each clip and 0.1 s before: trim it, or
  a "1.8 s" pause is really 2.6 s. Not caught: a pause after a sentence that
  sounds finished ("Write a document on brake calipers. [1.5 s] Include the
  load cases."), and "and" heard as "end."; merging speech that carries on
  after the cut belongs with interrupt-by-voice (Phase 4).
- **The microphone stays open for the whole voice session** (`Mic`).
  Opening a stream cost 0.1 s, and 0.4 s the first time in a process, and
  the first words went missing ("What's your functionality?" arrived as
  "Functionality"). Blocks are tagged `echo` while `is_speaking` is set and
  for 0.25 s after, and listening never uses them, including in its 0.5 s
  pre-roll. Wake word, calibration and barge-in read the same stream; don't
  open a second one.
- **Both online services go cold within SECONDS of idle.** Microsoft's
  voice, same sentence: 0.97 s right after a request, 0.86 s 1.5 s after,
  2.93 s 4 s after. Gemini: first text 0.7 s back to back, often 2 to 3 s
  after 10 to 30 s (noisy). A TCP connect to Microsoft took 1 ms, so a local
  proxy (the company's security client) intercepts; DNS and TLS to it are
  fast, and it seems to keep its own connection out only briefly. Whatever
  is cold slows the first request(s) after the gap, whichever they are: a
  `models.get` took the hit itself (up to 2.2 s), and a request sent
  alongside a cold one was slow too. Two designs that failed, both caught
  by the end-to-end bench: one warm-up at the pause with requests waiting
  on it (the model's share rose), then one at the start of speech (the
  voice was cold again 4 s later; first sentence 1.8 to 3.4 s after its
  text). A one-word render every 1.5 s from the pause (the next design)
  still left sentences at 1.9 to 4 s in the 1 Dec voice log: a cold
  warm-up takes ~3 s itself, and the real sentence, sent while it was
  still running, was cold too. Now the voice keeps ONE connection open
  (`core/live_voice.py`, next gotcha), so nothing goes cold;
  `jarvis._keep_voice_warm()` only opens it, and its old render loop runs
  only when the live connection is unavailable. Gemini is warmed at the
  start of speech, at the pause, and about every second while a tool runs
  (`Brain._run_tool_kept_warm`). Requests never wait on a warm-up.
- **The reply text used to appear after the voice.** It was printed once
  the whole reply had been spoken. `SpeechQueue.on_start` now prints each
  sentence as it starts playing (`Jarvis._show_spoken`), and the cached
  reaction (`core/reactions.py`) fills the silence before a tool's
  answer. It's skipped before confirmation-gated tools, whose question
  follows at once.
- **Hindi and Marathi:** the English voice can't read Devanagari, and
  romanised Hindi ("main Hindi mein baat kar sakta hoon") read by it sounds
  broken. `PERSONA` asks for Devanagari, `Speaker.voice_for()` routes those
  sentences to the hi-IN or mr-IN voice by their words, and the splitter
  cuts at the danda (।). Whisper with `language: "en"` translates spoken
  Hindi into English text (works, even with `base`); spoken Marathi
  doesn't work with base or small (garbage; auto-detect calls it Punjabi,
  and auto-detect costs a second encoder pass). Measured 1 Dec on Hindi
  and romanised-Hinglish clips: `"en"` is the best mode; `language: "hi"`
  writes Hindi in Urdu script with `base`, auto-detect does the same and
  costs 0.7–2 s more, `task: translate` is no better than `"en"`, and
  `small` is no more accurate on Hindi for 2.5x the time. Hinglish full of
  names, said into a laptop mic, still comes out garbled sometimes. Output
  redirected to a file used cp1252 and crashed on Devanagari, so `main()`
  reconfigures stdout to UTF-8. `PERSONA` spells the address for Devanagari
  replies (Boss is बॉस): Gemini once wrote बोझ ("burden").
- **A file written and opened again at once costs ~20 ms more here** (the
  security software checks it). The AI colour first wrote Microsoft's MP3,
  decoded it from disk and wrote the WAV: 37-57 ms a sentence, with the
  decode, the effect and the write adding up to 18 ms. Now the MP3 is
  decoded from memory (`voice_fx.colour_bytes`) and only the WAV is
  written. faster-whisper's `decode_audio` also runs `gc.collect()` (37 ms
  against 21 ms on a 6 s clip), and passing Microsoft's 24 kHz mono audio
  through a resampler cost more again: `voice_fx.decode` skips both.
- **Kokoro's int8 model is slower than its fp32 one on this CPU** (2.2x
  real time against 0.6x: dynamic quantisation doesn't pay here), and even
  fp32 is ~2 s a sentence, so Kokoro is the offline backup, not the voice.
  It takes ~2 s and ~400 MB to load (the laptop has 34 GB), hence loading it
  20 s after voice-mode start-up, never on demand.
- **A new top-level section in `config.yaml` must go after the block it
  follows, not inside it.** A `greetings:` section put after
  `user.address_sometimes_share` swallowed `timezone` and `location`, and
  the weather test caught JARVIS losing its home city.
- **edge-tts breaks whenever Microsoft changes its service:** `403,
  message='Invalid response status'`, and voice mode goes silent. 7.2.8
  broke; 7.3.1 works. `Speaker.render()` falls back to the Windows SAPI
  voice (comtypes, no new dependency), or `say`/espeak elsewhere, and skips
  edge-tts for 10 minutes. `--setup` renders one word live, so this shows
  up there.
- **Microsoft's voices fail one at a time, so each language has backups.**
  On 2 Dec 2026 hi-IN-MadhurNeural failed 8 of 24 Hindi sentences (and 5 of
  15 more in repeats), whatever the rate and pitch, over both routes:
  Microsoft closes the connection, or sends no audio, after ~2.5-3 s. That
  day the male Indian voices (Madhur, en-IN-Prabhat) failed often, the
  female ones (Swara, Neerja) and Ryan never. Brian (multilingual) and Swara
  answered all 24. The old code benched the whole online voice for 10
  minutes after one such sentence; Windows here has English voices only
  (SAPI sees David and Zira; Settings' OneCore voices aren't visible to
  `SAPI.SpVoice`), so every Hindi reply after it was silent ("Bad WAV file
  (no DATA chunk)": SAPI wrote an empty file) and the first word of one
  reply came 13 s late. Now `render()` hands a failed sentence to the next
  voice in `voice_chain()` on the same open connection (forced failure,
  real service: 0.8 s in all, next sentences 0.2-0.3 s straight to Brian),
  rests the voice that failed (5 min, doubling per failure in the session),
  and blames the connection only when every voice fails on it. Don't retry
  the same voice: each failure costs ~3 s. Hindi clarity, read back by
  Whisper small: Madhur 11% characters wrong, Brian 12%, Swara 13%, William
  16%. `_sapi_to_file` raises `NoSystemVoice` for Devanagari with no
  Hindi/Marathi voice; `--setup` renders a Hindi and a Marathi sentence and
  says which voice answered. Voice warnings print once a minute.
- **The reply language is decided in code** (`core/language.py`). On 2 Dec
  2026 "I told you, can we speak in Hindi?" got Marathi ("आतापासून आपण
  हिंदीतच बोलूया", Marathi agreeing to speak Hindi): the remember tool had
  saved "Kunal speaks Marathi and wants to converse in Marathi" from an
  earlier "could you speak in Marathi?", it rode in every system prompt,
  and the lite model was guessing the language from history. Now plain
  requests switch `Brain.language` before the model is called, the prompt
  ends on the one reply language (it holds while the user speaks English,
  since Whisper turns Hindi speech into English anyway), such facts are
  filtered out of the profile and the remember tool is told not to save
  them, Devanagari is read in the chosen language's voice, and the "One
  moment" acknowledgements have Hindi and Marathi versions (rendered the
  first time that language is used). Replayed against the real model, the
  session's turns all came back in the right language at ~1 s. A rule
  example ("these herbs" for Hindi) was copied by the model, which then
  announced "Hindi it is" while the code still said English: hence the
  `set_reply_language` tool for switches only the model can infer, and no
  examples in that rule.
- **Whisper base on Indian-accented English** (Microsoft's en-IN voices as a
  stand-in; the user's own audio isn't recorded): clean, 0.6% words wrong;
  with noise, a quiet voice, a phone-quality band and fast speech, base 4.0%
  (1.2 s), base with "Hindi, Marathi, English" in `voice.vocabulary` 3.1%
  ("Maraji", "Muraki" became "Marathi"), small 1.2% (3.7 s). Whisper's own
  confidence (avg_logprob) doesn't flag the wrong ones (most scored -0.07 to
  -0.3, like right ones), so a second pass with small only when unsure gains
  little: below -0.3 it ran on 11% of turns and errors went 4.0% to 2.5%.
  Small for everything is the accuracy option, at +2.5 s every turn.
  Whisper also loops on words ("Okay, so, so, so, so, so, so, so, so,"):
  `collapse_repeats` keeps one (four or more of a word, three of a phrase).
- **pycaw (2025 builds) changed `AudioUtilities.GetSpeakers()`** to return an
  `AudioDevice` wrapper: use `.EndpointVolume`, because `.Activate()` is gone.
  `set_volume()` handles both. Any COM use (pycaw, SAPI) calls
  `comtypes.CoInitialize()` first, because tools run off the main thread.
- **How Gemini streams (verified live, Dec 2026).** Text comes in small
  chunks. A tool call arrives whole in its own chunk, with its
  `thought_signature` on the part, exactly as without streaming. The last
  chunk holds an empty or signature-only part, which must be skipped.
  `gemini.stream()` fails over only before the first chunk; after that an
  error is the caller's, because switching model mid-reply would repeat
  spoken words. The brain emits `"\n"` after each hop's text so the
  splitter speaks its last sentence before tools run. On interruption it
  drops the cut-off reply's tool calls, since each would need a response.
- **Gemini's text arrives within ~0.15 s of its first word** (flash-lite),
  so cutting the first sentence early at a comma gains nothing and breaks
  the phrasing. `SentenceSplitter` only does it past 80 characters.
- **edge-tts opens a new websocket for every sentence**, and here that's
  ~0.9 s a sentence when recently used, ~3 s cold, ~6 s on the first call
  in a process (it also closes any connector it's given, so it can't reuse
  one). One socket carries any number of sentences: send `speech.config`
  once, then one SSML message per sentence. Measured 1 Dec: 0.35–0.6 s a
  sentence after gaps of 0.5–20 s, the first sentence on a new socket
  included, voices switching freely (the hi-IN voice's very first request
  took 1.5 s, on Microsoft's side). Microsoft closes a silent socket after
  ~35 s; resending `speech.config` every 15 s keeps it open (websocket
  pings don't). Every reply message carries its request's `X-RequestId`,
  which `LiveVoice` matches so a sentence never picks up another's audio.
  Binary (audio) messages start with a 2-byte header length: edge-tts's
  own `get_headers_and_data` glues those bytes onto the first header name,
  so `live_voice.split_message()` parses them itself. Raw PCM isn't offered
  ("Unsupported Edge output format"); only MP3 and WebM/Opus are.
  `LiveVoice` imports edge-tts's internals (URL, headers, DRM token, SSML),
  so upgrading edge-tts after a Microsoft change fixes both paths; if those
  internals move, `Speaker.live` is None and sentences use the old path.
- **The free web services fail from this network, so keep a backup.**
  wttr.in answered `500` for every city on 1 Dec 2026, and the model then
  spent 20 s on web searches before giving up; `get_weather` now asks
  Open-Meteo first (place coordinates cached in `data/places.json`: ~1.5 s
  per request through the proxy) and wttr.in second. Web search (`ddgs`,
  which scrapes result pages) is flaky from the office network: only the
  Bing and Google backends answer, and not every time (4–10 s, then
  sometimes "No results found"); DuckDuckGo, Brave, Mojeek, Yahoo and
  Wikipedia always come back empty. Gemini's Google Search grounding would
  avoid scraping, but this key's free tier returns `429` for it on every
  model (plain requests work), so it needs billing. Since Phase 3, keyed
  search APIs come first (`web.search_order`): Tavily, Brave and Serper all
  answer from this network (a bad key came back in 1-2 s), then ddgs, then
  Wikipedia's API (~1 s, no key) as the last resort. Without a key, live
  questions (a share price, a cricket score) took 16-22 s: ddgs answers
  slowly and patchily, and the model rephrased three or four times. So a
  Wikipedia-only result now says it has nothing live, `PERSONA` allows one
  rephrasing, and the `web_search` description says not to search for
  well-known facts (that alone took "who wrote the Iron Man comics" from
  4-35 s to 1.6 s). The key is the real fix.
- **Reading per-process data costs ~4 s on this laptop** (likely the
  security software), while listing names takes 0.04 s. `system_status`
  only lists the busiest programs when asked (`processes=true`), and takes
  two readings a second apart, because psutil's first per-process CPU read
  is always 0.0. The old version spent 4 s every call returning zeros.
- **Don't make the model call a tool for what's already in its context.**
  The local time is in the system prompt; `current_time` is only for other
  cities. Each avoided tool call saves a Gemini round trip (~1–2 s here).
- **The speaker must be muted to the mic.** `Speaker.is_speaking` is checked
  in `Ears.wait_for_wake()`. Removing that makes JARVIS wake itself up.
- **Interrupt by voice can't use "is someone talking?"** Silero calls
  JARVIS's own voice from the speakers speech (94% of its frames), and the
  old loudness check false-triggered the same way. Measured 3 Dec 2026 (66%
  volume): JARVIS at -33 dBFS at the mic, the user reading normally -30.5,
  the room -53, so the user is barely louder than the echo. A linear echo
  canceller removed 0.5 dB at first: the speakers run 0.09% (850 ppm) fast
  against the mic (separate clocks: the mic is the Intel SST array, the
  speakers the Realtek codec), so the echo drifts ~14 samples a second
  through every sentence. Stretching the reference fixed coherence (0.75-0.92
  in the speech bands), but then the speakers' distortion capped it at 6-8 dB
  even for the best fixed filter. Energy against a bound works: see
  `core/echo.py`'s header. On the recordings: no false alarm in 46 s of
  JARVIS alone from a cold start; the user's real voice inserted at its real
  level ducked JARVIS in 89 ms and was confirmed at 121 ms (median; 90%
  150 ms), 6 dB quieter 147 ms; ~0.4 ms of work per 64 ms block.
- **The echo arrives 76-89 ms after `play()`, and that varies by session**
  (the mixer's buffer timing) **and by up to 6 ms per sentence** (when
  `play()` lands in SDL's mix cycle), so every clip is aligned by GCC-PHAT
  once its first second is in. The typical echo per band differed by up to
  10 dB between two sessions (the lid angle, likely): a model trained on one
  session false-alarmed all through the other, so it's learned live every
  session, starting cautious (+6 dB until 120 echo frames), and saved.
- **A quiet saved echo made JARVIS interrupt itself** (28 Dec, the user's first
  live test of the reliability phase). `data/echo.json` from 18 Dec held -49 to
  -72 dB (headphones or a very low volume, most likely); on the speakers at 100%
  JARVIS's voice was far over that bound, voiced, and speech to Silero, so it
  cut off its own greeting, and nothing is learned from sound taken for the
  user, so it never got better. `_load` now starts every session on the loud
  side, and `relearn()` runs after any false alarm.
- **"Stop" must also reach a sentence still being made** (28 Dec, second live
  test). `Speaker.stop()` only stopped what was playing, so an announcement cut
  off while rendering played in full afterwards, guard off, and listening (which
  ignores echo tags after a cut-in) recorded it as the user's 20 s request.
  `Speaker.say` compares `_stops` before playing; `say()` returns False when
  nobody could have heard it, and `announce_background` says it in the next gap.
- **`relearn()` only after a false alarm.** After every cut-in over a fixed line
  it made JARVIS harder to interrupt just when the user was trying to.
- **Whisper retries unclear speech up to five times** at random temperatures
  (2.5 s instead of 0.8, same words), so `temperature=0.0`. Two waits of 13 and
  22 s that day aren't explained for certain; a document's figures and build
  don't slow Whisper. `[timing]` now shows "transcribing N s" on waits over 3 s.
- **India has two Mahabaleshwars of ~13,000 people**, and Open-Meteo lists the
  wrong one first (226 km from Pune, not 118). `web.settle_place` lets
  OpenStreetMap's ranking choose between places of similar size.
- **A stream's first blocks can be digital silence.** A noise floor taken
  from them (the 20th percentile of the first second) came out 18 dB low,
  and the room itself then looked like a voice wherever the reference was
  quiet, such as a sentence's silent first 200 ms: four false ducks in the
  first sentence. `learn_noise` takes the median and skips zeros.
- **JARVIS must tell the guard before it plays, not after.** Decoding the
  clip for the reference took 271 ms the first time (imports, COM for the
  Windows volume), and its echo reaches the mic after ~85 ms: the guard then
  hears speech with nothing playing, which is what the user sounds like.
  `play_file` calls `clip_pending()` before `play()` (no decisions until the
  samples arrive, 13-19 ms warm), and the volume is read on its own thread.
- **pygame's `music.get_busy()` is False while paused** (pygame 2), so
  `play_file`'s loop also waits on `Speaker._paused`, set before
  `music.pause()`, or a paused sentence counts as finished and is dropped.
  `music.load()` resets the volume to full, so `play_file` re-applies the
  duck after every load.
- **Whisper reads a cough as "Thank you."** Before JARVIS has started its
  answer, an interruption that comes back as an aside ("Thank you.",
  "Okay.") is ignored and the answer still comes (`is_aside`); once it's
  talking, the same words mean "enough" and stop it (`is_stop_request`).
- **Louder than JARVIS's echo isn't the same as a voice.** The user's first
  live test (4 Dec, volume 100%) cut in about 20 times on typing, taps on the
  laptop and the table, and coughs. Whisper then made words of the noise
  and of JARVIS's paused voice in the lead-in ("Science and technique.",
  "boy." from "Boss", "Third." from "thirteen", "Timidore.", "Bye-bye."),
  which went to the model as requests, and typing kept one recording going
  for 11 s. A guided recording of their noises: coughs at -20 dBFS (peaks
  near full scale, louder than their speech at -25), key clicks and knocks
  peaking at -5 to -7 dBFS, JARVIS's echo -27.5 dBFS. The old guard on it:
  9 of 9 coughs, 6 tap bursts and 1 typing burst barged in while JARVIS
  talked; with JARVIS silent, Silero on the raw mic rejected all of them.
  What separates them under the echo (`core/echo.py`'s header): a steady
  pitch (taps, typing, knocks: 2 voiced frames at most) and Silero on the
  masked signal (no window over 0.5 for echo, typing or taps), counted
  together, because coughs are partly voiced and a loud cough lets JARVIS's
  voice under it through the mask (Silero then says speech). Closed loop on
  the recording: 148 noise runs, no barge-in; the user's phrases ducked
  JARVIS 0.15 s and stopped it 0.35 s after their first sound (median).
- **Silero misses short commands.** The user's "Stop." scored 0.00 and
  "Wait." 0.18, even with nothing playing (it needs a few hundred ms of
  speech), and Whisper base heard their "Stop." over JARVIS as "Strobe." or
  "Stroke". Short voiced sounds get a word check instead (`Ears.transcribe_word`,
  ~0.85 s here; greedy decoding is no faster, the encoder is the cost). With
  a prompt of stop words Whisper wrote "That's enough." and "Okay." for
  coughs and knocks, so there's no prompt; it retried at random temperatures
  and gave different words each run, so temperature is 0. A cough's words
  ("Ugh.", "Ha ha!", "I love you.") came with no-speech 0.34-0.56 or
  log-probability below -1.15, the user's commands 0.14-0.28 and -0.6 to
  -1.1. One "Stop." that's nearly all hiss isn't caught by anything
  (Whisper hears no speech in it either).
- **After a cut-in, wait for JARVIS's voice to die away before capturing.**
  It reaches the mic ~0.09 s after the pause; listening that carried on
  from blocks before that heard JARVIS's last syllables as the user's words.
  `_hear_interruption` waits 0.15 s from the barge-in, then takes the masked
  capture. And when nothing more is said within 0.7 s of the pause,
  `Endpointer.prime(confirm_seconds=)` ends listening there (unconfirmed);
  one or two words that aren't a stop are then ignored as a stray noise.
- **A spoken "yes" to a confirmation was lost, twice, and counted as no**
  (11 Dec: deleting a calendar event). Microsoft's clips start with ~0.23 s
  and end with ~0.85 s of silence, and listen() ignores the mic while a clip
  plays and 0.25 s after (`ECHO_SECONDS`): for ~1.1 s after "Shall I go
  ahead?" a quick answer went nowhere, the 5 s wait ran out, the re-ask had
  the same tail. Three fixes. `voice_fx.trim` cuts clips to 0.05 s before
  and `voice.sentence_gap_seconds` (0.3) after: the first word of every
  reply comes ~0.18 s sooner and sentences no longer have ~0.85 s of dead
  air between them (coloured clips only, i.e. `ai_filter` > 0).
  `Jarvis._listen_for_answer` keeps the echo guard armed while waiting
  (it knows what played, it doesn't guess from a tag): speech it confirms
  is listened to from where it began (`listen(give_up=)`, then the cut-in
  path), and with `guard.quiet_words` any loud sound of 0.1 s or more gets
  a word check, voiced or not (the user's recorded "Stop." was never
  steadily voiced and Silero gave it 0.27; that take is nearly all hiss and
  Whisper hears nothing in it either; knocks, taps, typing and coughs all
  came back empty). `parse_yes_no` drops a closing reason ("Yes, delete
  it, I don't want it" was a no from its "don't"; "I don't want you to
  delete it" still is one). Every answer is logged in
  `data/confirmations.log` (what was heard, how it was read). The next
  session: 11 of 13 heard the first time, two came back empty (then "I
  said yes."); an empty answer's line now ends with what listen() saw
  (Silero's best score, blocks taken as speech, echo blocks skipped) and
  the word checks since the question (`Jarvis._unheard_note`).
- **With no way to change a calendar event, every change was a delete and
  a new event** (11 Dec, the first session with Google signed in): "move
  it", "make it 10 am", "add the details", "set the reminder to 15
  minutes" each asked "Shall I go ahead?" (7-13 s a turn) and recreated
  it: 12 events made and 11 deleted for one meeting (Google's own list,
  `showDeleted`). The reminder never changed, since an event's own
  notification couldn't be set: JARVIS set its own spoken reminders
  (one 15 minutes from *then*) and wrote "Reminder set for 15 minutes
  before" into the notes. Now `update_calendar_event` patches in place
  (a new start keeps the length; not gated), `reminder_minutes` sets the
  event's own popup, and listings show each event's reminder (the
  calendar's default too, from the list's `defaultReminders`). "A meeting
  on Saturday" (said on Friday the 11th) went in on Sunday the 13th, and
  JARVIS read back "Saturday" over a result saying "Sun 13 Dec": results
  spell the day out, the prompt lists the next seven dates, and a date
  that isn't the one weekday the user named is refused in code
  (`_weekday_slip` on `registry.user_text`; not when they also name another
  day, a date, "tomorrow", "next"...). A delete looks the event up first
  (Registry `precheck`, run by `Brain._run_tool` before asking): nothing
  there, no question (one was asked for a meeting already deleted); the
  question names the event and its day. "I can still see it" was the
  browser's page not yet refreshed: Google had it deleted a second after
  the yes. And after only `get_calendar_events`, "I've updated it directly
  now" went unchecked: the Google reading tools are in `READ_ONLY_TOOLS`.
  Whisper heard "reminder" as "diameter" once, and the model moved the
  meeting 15 minutes earlier.
- **In push mode, any key used to interrupt.** Now only ENTER, Space or Esc
  do (`_key_pressed`); other typing in JARVIS's window is dropped.
- **A busy model cost its whole 20 s deadline, and a shorter one won't
  do.** The 8 Dec log: 24.5 s to the first word (the main model timed
  out, the next answered), and 42 s to "swamped" (two timeouts and a
  429). But a tool call arrives whole (see "How Gemini streams"), so a
  big one sends nothing until it's all written: a show_visual page took
  11.6 s and 26.4 s to its first chunk from models working fine (and
  gemini-3.5-flash hit the 20 s deadline mid-call), so a 10 s
  first-chunk deadline would throw good answers away. Hence hedging
  (`Gemini.stream`): after 6 s of silence the next model is asked as
  well, and whichever answers first is used. Live the same day: short
  replies 2.7 s with no second request; big calls 11-15 s where waiting
  out the failures would have taken ~19 s or more. The SDK's own timeout
  is per read (httpx), so it limits gaps between chunks, not the whole
  reply. solve_carefully's chain isn't hedged (its first words take 4-14 s
  by design).
- **pywebview's sizes and places are wrong at 150% scaling.** This laptop is
  1920x1200 at 150%. `webview.screens` reported scale 1.0 in one run and 1.5
  in the next (the func thread races pywebview's `SetProcessDPIAware`), and
  the first put the HUD off the right edge of the screen. pywebview also
  multiplies the given position and size by the window's DPI, then removing
  the frame keeps only the inside: 460x150 came out 445x112. So `Hud._fit`
  sets the exact size and place with `SetWindowPos`, in physical pixels,
  once the page has loaded (the work area from `GetMonitorInfoW`, the scale
  from `GetDpiForWindow`). Size anything else that must fit exactly the same way.
- **pywebview's `transparent=True` drew a white box around the card**
  (WebView2 here). The HUD window is the card instead: Windows 11 rounds its
  corners (`DwmSetWindowAttribute` 33), and the whole window is translucent
  as a layered window (`SetLayeredWindowAttributes`); WebView2 draws fine in
  it.
- **A pywebview window takes the keyboard when it opens, even with
  `focus=False`** (it focuses the browser on `Shown`; a transparent one also
  calls `Activate()`). In push mode (the user's) ENTER would then go to the
  HUD instead of the console. `Hud._open` notes the foreground window first
  and gives it back after the page loads (checked: VS Code got it back
  every run). `focus=False` still stops clicks or drags on the HUD from
  taking it.
- **`run_js` waits for the page to run the script** (2-3 ms here, more
  while the page is busy). Only the HUD's own thread calls it; the voice
  loop's HUD calls just update a dict (~1 µs, measured with a page taking
  50 ms a script).
- **Animations on SVG parts are repainted by the CPU.** The ring's spinner
  and pulse cost ~2% of this 14-thread machine as SVG `<g>` transforms;
  as separate HTML layers (`will-change: transform`), 1.3-2.3% while
  thinking, speaking or listening, ~0 standing by (nothing animates then).
  Whisper's time per sentence was unchanged with the HUD animating (0.69 vs
  0.76 s with no HUD, 8 runs each), and so was Gemini's first text while
  thinking (median 4.30 vs 5.11 s idle, 8 alternating requests; the network
  was slow that day).
- **Tool results are truncated at 12,000 chars** in `Brain._run_tool()`.
  A tool returning a huge blob will be silently cut — paginate instead.
- **`claude -p` bills an API key over the subscription whenever one is
  present** in its environment ("In non-interactive mode, the key is always
  used when present"). `claude_code.clean_env()` strips
  `ANTHROPIC_API_KEY` / `ANTHROPIC_AUTH_TOKEN` / `ANTHROPIC_BASE_URL` from
  every job. Never remove that — it's what keeps jobs on the Pro plan.
- **Claude Code reads every CLAUDE.md in the folders above where it runs.**
  That's why job folders live in `~/JarvisWorkspace`, outside this repo —
  inside it, this file would be loaded into every build job.
- **The prompt must come straight after `-p`** in `build_command()`.
  `--tools` and `--allowedTools` are variadic and swallow any positional
  argument placed after them.
- **`claude -p` has ~20s of startup overhead** even for a one-word reply,
  and real builds take one to a few minutes. That's why jobs run on
  background threads and get announced later, rather than blocking a turn.
- **Claude Code prunes old sessions (about 30 days by default).** `--resume`
  on a pruned id fails in seconds with `No conversation found with session
  ID` on stderr, before any usage. `_run()` catches that and restarts the job
  fresh in the same folder, telling Claude to look at the existing files.
  Likewise `delegate_to_claude` with an existing job's name resumes that
  session, because the model doesn't always choose `refine_claude_job`.
- **Never append to `Brain.messages` from another thread.** A note landing
  between a function call and its response breaks the Gemini request. Use
  `Brain.add_note()`, which queues the text for the next `think()`.
- **Windows PowerShell 5.1 strips double quotes** from arguments passed to
  native executables, so `python -c "...'quoted'..."` arrives mangled. For
  scripted checks, write a `.py` file and run that instead.
- **The company's security software inspects some TLS connections**
  (Forcepoint One Endpoint; its root, "CN=localhost, OU=Forcepoint One
  Endpoint", is in the Windows root store). Python's own list (certifi)
  doesn't have that root, so now and then a request failed
  "CERTIFICATE_VERIFY_FAILED: self-signed certificate in certificate chain"
  (the main Gemini model in `--setup`, 2 Dec 2026), and since it counts as
  a transport error the model got benched for five minutes. Usually the
  certificates are the real ones (checked: Google, Microsoft, Let's
  Encrypt...), which is why it's intermittent. `jarvis.py` calls
  `truststore.inject_into_ssl()` before any other import, so verification
  uses the Windows store: handshakes measured the same (74 vs 120 ms to
  Gemini, 62 vs 56 ms to Microsoft's voice), and Gemini, the live voice and
  requests all work. It must run before edge-tts is imported (edge-tts builds
  its SSL context at import). ddgs uses its own TLS stack and isn't affected.
  `gemini.error_label()` names these failures; cutting the error text at its
  first colon had printed "busy right now ([SSL)".
- **`--setup` must ping each model the way it's used.** The 3.7 and 3.8
  flash models answer 400 "Thinking level MINIMAL is not supported", but are
  only used at "low" (solve_carefully, drafts); a minimal-thinking ping made
  them look broken. A model in both chains (`gemini-3-flash-preview`) counts
  for both. Lite models at "low" thinking were wrong on two of three test
  problems (tilings 1,537 and 2,387, it's 1,255; brake heat 114 kJ, it's
  145 kJ), so they're not in `reasoning_models` even as a last resort.
- **A per-request timeout doesn't reach Google by itself** (google-genai
  2.22). The SDK sends the deadline as an `X-Server-Timeout` header, but
  writes it into the client's shared headers on the first request and only
  fills it in when it's missing, so every later request carried the
  client's 20 s: a document draft with `HttpOptions(timeout=240000)` got
  `504 DEADLINE_EXCEEDED` at 20 s on every model. Use
  `gemini.long_request(seconds)`, which also sets the header (per-request
  headers do override the client's).
- **The everyday model is fast but not careful; the pro models need
  billing.** On three test problems (2 Dec 2026, streamed, first words):
  `gemini-3.5-flash-lite` at minimal thinking answered in 0.4 to 3 s but got
  the hard one wrong (4,860 tilings; it's 1,255). `gemini-3-flash-preview`
  was right on all three: low thinking 4.5 / 4.4 / 13.6 s, medium 4.2 / 5.3 /
  33.7 s, high 5.6 / 11.7 / 55.2 s. So `solve_carefully` uses low, and the
  fast model answers everyday maths itself (live: "15 percent of 240" never
  went to the stronger model). `gemini-3.1-pro-preview` and
  `gemini-pro-latest` answer 429 on the free tier. Built-in code execution
  works on the free tier (+2 s), so it's opt-in per call (`check_with_code`).
  The newest flash models (3.5 to 3.8) were often 503-busy that day, which is
  why `reasoning_models` is a chain.
- **The document writer invents chart data whatever it's told.** Asked twice
  in its instructions never to, `gemini-3-flash-preview` still drew a
  "weight comparison" from masses the brief never gave. So
  `_keep_charts_with_data()` keeps a drafted chart only if every number it
  plots is in the brief; the rest become figure slots captioned "add the
  real data", and drafts carry a "check all values" line under the title
  (`documents.draft_note`). Don't rely on the prompt alone for this.
- **"The document" must be resolved in code, not left to the model.** In the
  user's 2 Dec session, "add load cases to the document we just prepared"
  first called `add_to_document` without a path (it failed), then searched
  Documents for "Brake" and appended to a two-day-old file with a similar
  name; an earlier addition landed in the right file only because the draft
  had been saved seconds before. So documents JARVIS makes or edits are
  recorded (`data/documents.json`), a blank path means the newest, names
  match those first, and an addition to a draft in progress is queued. The
  replay afterwards: create, add while drafting (queued, 2.5 s), add after
  (same file, inserted at the end of its load-cases section), "a new
  document" (a new file). Also seen in replays: the lite model said "I'm
  having the document drafted" without calling any tool (so `PERSONA` now
  forbids claiming an action without its tool call in the same reply), and,
  refused by a test guard, it tried to edit the .docx with `run_python`
  (the `add_to_document` description now rules that out).
- **Document figures are computed, never improvised.** On 2 Dec 2026 a draft
  was full of empty "[Insert figure]" slots (the writer was told to leave
  them), and asked for images JARVIS tried `generate_image` (no quota on the
  free tier) and then `run_python`, which drew a heart labelled "stress flow
  mockup", then a stress plot of invented numbers, each inserted twice, the
  slots still empty. Now `skills/figures.py` computes them (a real SIMP run,
  its stress / heat / convergence / 3D views, the design space,
  flowcharts), drafts contain no empty slots, `fill_figure_slots` and
  `remove_figure` fix existing documents, and the tool descriptions forbid
  `run_python` / `generate_image` for figures. Caliper run: 96x48 elements,
  70 iterations, 5-8 s, holds the volume exactly, builds the bridge over the
  disc gap; the other views reuse the run (~0.4 s).
- **A figure must agree with its caption.** A drafted caption said "35,000 N
  clamping force" and "70% reduction in volume" while its spec had neither,
  so the figure showed the 15 kN default. `figures._from_caption` fills
  missing settings from the caption, and the writer is told to put the
  numbers in the spec. Planners also wrote "Figure 1:" into captions
  ("Figure 1: Figure 1: ..."): `_tidy_caption` strips it.
- **python-docx's `Part.drop_rel()` counts only `r:id` references**, and a
  picture refers to its image with `r:embed`, so it would unlink images still
  shown. `_drop_unused_images` counts every reference itself. Without it, a
  removed picture's image stays packed in the file.
- **Matplotlib's 3D voxels are slow:** 6-11 s for one extruded part (every
  face a polygon). The 3D view is an oblique extrusion composed as an image
  (`_extruded`): 1.3 s, smoother and clearer.
- **A OneDrive document open in Word is locked even for reading**
  (`PermissionError`, which python-docx reports as "Package not found").
  `read_document` failed on it and the model went hunting with `find_files`
  over the whole home folder (14.8 s) and three `run_python` scripts, a 77 s
  turn. Now it reads through Word (`_read_via_word`), `find_files` skips
  AppData and the like and stops after 3 s.
- **"Yes for everything. Don't ask me every time." was read as a no** (the
  "don't"), cancelling the step. `parse_yes_no` checks for such blanket
  answers first, unless the reply starts with "no".
- **Word locks a document it has open**, so writing to it fails. Before an
  addition, `_release_from_word()` finds it in the running Word over COM
  (`GetActiveObject`; a OneDrive file can show its web address as
  `FullName`, so the name is compared too), closes it if `Saved` is true,
  and the file is reopened after the change. With unsaved changes it's left
  alone and the user is asked to save: closing would lose their edits.
- **Word merges tables that touch,** so two equations in a row (each a
  borderless three-cell row, the usual way to number equations) became one
  table: `_equation()` adds an empty paragraph after each. python-docx's
  "List Number" style keeps counting across separate lists in one document
  (1, 2, 3, then 4, 5), so numbered steps are numbered by hand.
- **Equations are native only with Office's own converter**
  (`MML2OMML.XSL`, found under `Program Files\Microsoft Office\...\Office16`).
  LaTeX → MathML is latex2mathml; MathML → Office Math is that stylesheet
  through lxml. Without it they're matplotlib mathtext pictures. Checked by
  opening the file in Word itself over COM (`Documents.Open`, `OMaths.Count`):
  a drafted 10-page document had 31 native equations.
- **This pandas stores text as its own string type, not `object`,** so a
  `dtype == object` test never matched and date columns stayed text (a
  362-label date chart took 3.1 s instead of 0.2 s). Test with
  `is_object_dtype(s) or is_string_dtype(s)`.
- **arXiv refuses the office network.** Its API answered once, then 403 to
  every request (it allows one request every three seconds, and an office
  shares one address). `search_papers` asks OpenAlex first (free, no key,
  ~1.5 s, covers arXiv preprints plus journals and conferences) and benches
  arXiv for 30 minutes after a refusal. For "newest first", OpenAlex sorted
  by date surfaced unrelated papers (its search matches loosely) and dated
  2027 (journals list issues ahead), so it's the most relevant from the last
  180 days, then sorted by date.
- **scikit-learn's first import costs ~3 s here** (the first model took
  3.0 s, the next 0.5 s), python-docx plus the equation converter ~1.5 s,
  matplotlib ~1 s. `documents` and `data_science` import them on background
  threads 12 to 15 s after start-up, not during it (the voice and Whisper
  load then).
- **A Claude job's record was only saved when it finished** (10 Dec). The
  user closed JARVIS at 16:13; claude.exe carried on (children outlive the
  process on Windows) and wrote a 51 KB HUD at 16:14:23, but the record, its
  session id and the announcement were gone. Records are now saved at start
  with the pid and a `--session-id` chosen up front, and `recover()` runs at
  every start. Claude Code's own `~/.claude/projects/<path with every
  non-alphanumeric as '-'>/<session>.jsonl` holds the brief (first user
  record), the summary (last assistant text) and usage per request (an
  assistant reply is stored once per content block, same `requestId`: count
  each request once). Claude Code has no command that shows the Pro plan's
  remaining allowance to a script (`/usage` is interactive only).
- **The everyday model's pages were capped by its reply length**: 4,096
  tokens, so the 10 Dec HUD was 12.7 KB, and "very, very nominal". Pages
  now come from `build_ui`'s designer (the reasoning models, 16-19 s to
  write, ~20-26 s to the screen, 166-288 lines with the kit) or, for more,
  the advanced level.
- **The first WebView2 window in a process takes seconds** (6.6 s, and 2.25
  s in another run, from a hidden page); the next loaded a 974 KB page hidden
  in 0.74 s and a tiny one in 0.37 s. A hidden window runs the page's
  scripts and `evaluate_js` answers in ~10 ms, which is how errors are read
  before a page is shown. `visuals.prewarm()` keeps one warm. Pages load
  from `file://` URLs (inlined libraries make them ~1 MB; WebView2's
  NavigateToString, behind `html=`, stops at 2 MB).
- **The display may be asleep during a session** (an evening run): ImageGrab
  then captures pure black even though the screen isn't locked. Headless
  Edge renders saved pages instead (see Testing).
- **A designer used a lit material with no lights**, so its "neural core"
  was black lines; `JV.scene` adds soft default lights. It also wrote
  "Kunal authenticated via FaceID", "BIOMETRIC AUTH" and a weather reading
  into a HUD nobody gave data for: `BUILDER` names those cases outright
  (models follow concrete examples better than general rules) and wants
  SIMULATED tags on made-up panels. And it left a hole in the grid: rows
  must add up to 12.
- **A page that creates components in script needs their library too.**
  The route page made its elevation `jv-chart` with `createElement`, so a
  `<jv-chart` test found nothing and Chart.js wasn't inlined: any mention
  counts now.
- **CARTO's basemaps answer "API KEY REQUIRED"** (10 Dec, from a local page),
  though a plain request got a tile. **OpenStreetMap's own tiles came back
  "Access blocked: App is not following the tile usage policy"** in JARVIS's
  window (11 Dec, the user's first route; a `file://` page sends no Referer),
  though headless Edge got them, so a test there proves nothing. OpenTopoMap
  didn't answer from here. Every layer is Esri now (`World_Dark_Gray_Base` +
  reference labels, `World_Street_Map`, `World_Topo_Map`, `World_Imagery`),
  and `BUILDER` tells designers to use jv-map's layers, not their own.
- **The free OSRM servers can't avoid motorways**: `exclude=` (toll,
  motorway, both) is refused on router.project-osrm.org and
  routing.openstreetmap.de alike. Valhalla (valhalla1.openstreetmap.de) in
  motorcycle mode obeys `motorcycle=no`: Mumbai-Pune kept to the old NH4
  through Lonavala (147 km), while its car mode took the expressway, which
  bans two-wheelers (Samruddhi Mahamarg does too). 0.5 s, faster than OSRM.
- **OpenStreetMap's place servers are slow and flaky from here.** One query
  around a 150 km route: 33 s on maps.mail.ru, a timeout on overpass-api.de;
  kumi's mirror was down ("No such file or directory ... osm3s_osm_base")
  and private.coffee's backends answered that at random. Busy servers often
  refuse first (429 "too many requests", 502, an empty error page) and
  answer the same query seconds later, so each server rests briefly and is
  tried again. A 60 km box took 14-36 s; two at a time on different servers
  took Mumbai-Nashik's places from 105 s to 43 s. A box around a city
  holds hundreds of hospitals (613 on that route), hence `thin_places`.
  OSM also misses many Indian pumps and dhabas, which the page and the
  summary say, with Google Maps buttons per day for Google's listings.
- **"Build your UI, the best UI" went straight to the advanced level**, and
  in a replay the model claimed "I am spinning up an advanced HUD" or "I am
  initiating the interface build now" with no tool call at all. `build_ui`
  now checks the level against the user's own words (`registry.user_text`),
  and `_CLAIMS` catches those forms; `"i (have|'ve)"` had never matched
  "I've". A claimed build that's caught costs two more model hops (~10 s
  turn), still better than nothing built.
- **The model wrote "Sir, just a quick note..." into the user's email to
  their brother.** The email tools now say to write in the user's own
  first-person voice.
- **A Google sign-in in "Testing" mode expires after 7 days, and "Publish
  app" is greyed out** (11 Dec) until Branding has a homepage, a privacy
  policy link and an authorised domain. A Testing app blocks every account
  not under Audience → Test users ("Access blocked: JARVIS has not completed
  the Google verification process", 403 access_denied, a page that never
  redirects back, so `run_local_server` waited forever: now
  `timeout_seconds=300` and `BLOCKED_HELP`). So the README has the user add
  their account as a test user; `sign_in` records the time
  (`data/google_signin.json`), `--setup` shows the date to sign in again by,
  and a refresh refused after 7 days (`RefreshError`, invalid_grant) becomes
  `NotSignedIn` with the command, not a crash. The unverified-app warning is
  expected either way. Signing in is only ever `--google-signin`: a tool that
  opened a browser mid-turn would block the turn. `_credentials()` checks
  for the token before importing Google's libraries (the tests stub the
  `google` package, and it's faster).
- **A day of builds uses up the designer's free tier**: after this phase's
  tests, `--setup` showed gemini-3-flash-preview at 429 and the newer flash
  models busy (503/504). `build_ui` then falls back to the everyday models.
- **Time to first word with the new tools couldn't be pinned down**: 30
  replies per set, medians 1.24 s (53 tools), 1.74 s (57) and 1.50 s (77,
  with Google), so the biggest set was faster than the middle one, and
  Gemini was busy throughout (8-15 s outliers in every set). Re-measure on
  a quiet day.
- **OneDrive marks the folders it has synced read-only, and Windows then
  won't remove even an empty one** ("Access is denied" from `rmdir`; a
  folder made a moment ago deletes fine). The tests' cleanup used
  `rmtree(..., ignore_errors=True)` on `data/_test_docs_*`, so 63 empty
  folders piled up from 2 Dec to 11 Dec unnoticed, and `delete_file` would
  have failed on any synced folder on the Desktop or in Documents. The test
  documents now go to the temp folder, and `delete_file` clears the flag
  and retries (`system_control._remove_tree`). The data folder also carries
  an inherited `Everyone: DENY delete-child` entry; it didn't block this.
- **Speaker checks: short clips and JARVIS's voice are what's hard** (15
  Dec, the user's 4 Dec recordings; `core/speaker.py`'s header has the
  numbers). Enrolled from only 2.7 s of their reading, the owner's clean
  speech of a second or more scored 0.40-0.62 while 515 tries by others
  (26 LibriSpeech speakers, 48 Microsoft voices including the Indian
  English, Hindi and Marathi ones reading English, and JARVIS's own voice,
  all put through the room's real noise at the user's level) stayed under
  0.27. But "No, no." (0.4 s) scored 0.12, a nearly silent "Stop." -0.06,
  and their voice over JARVIS on the raw mic 0.16-0.36. Hence: nothing
  under `min_seconds` is "not you" and a cut-in is never "not you". (A yes
  was judged together with its request too, until the next gotcha.) All
  four candidate models (two
  WeSpeaker, two 3D-Speaker, 26-30 MB) shut others out about equally; the
  difference was the owner over JARVIS (CAM++ fell to -0.05) and time
  (ERes2Net 20% slower than ResNet34). Hamming or Kaldi's povey window made
  no difference. Installing a package for a reference filterbank was
  blocked by the permission classifier; the test checks `fbank` against
  Kaldi's steps written out instead (2e-5).
- **The voice check slowed Whisper when they ran together**: 35-70 ms
  (4-7%) on 2.6-8 s requests, the check itself taking 85-374 ms instead of
  30 ms per second of speech. Nothing needs the verdict before a
  confirmation (a model reply later), so `take_voice()` starts it after
  Whisper, in the wait for Gemini's first words. An answer to a
  confirmation is checked only when it's needed (`_owner_approves`).
- **A yes judged together with its request let anyone approve the owner's
  request** (16 Dec, the first live test, in `data/speaker.log`). The
  owner's long request outweighs a short "Yes.", so the pair scored as the
  owner whoever said the yes: on recordings, the owner's 3 s request plus
  another person's 0.6 s answer passed 60 times in 60. Now only the
  answers count (`VoiceID.approves`), and they must be long enough:
  `approve_seconds` 0.7, so the question asks for "yes, go ahead". The
  same test had a real guest in the room: 0.30-0.38 over 0.9-3.6 s, never
  under `reject` (so never refused outright) and just under the old
  `accept` 0.40, while recorded strangers had stayed under 0.27 (same room
  and microphone). The owner's requests scored 0.48-0.81, so `accept` and
  `approve` are 0.45; "yes for everything" now needs the request itself
  at that bar, since a guest's request at 0.41 would have skipped the
  question. The owner's 4 Dec short commands alone: 0.39-0.70 for real
  words, two together 0.43-0.70 (tenth percentile up). One guest so far:
  keep checking the margin in `speaker.log` ("approve" lines are the
  answer's own score now).
- **"JARVIS takes 1-2 s more to reply" on 16 Dec was Google, not JARVIS.**
  The voice check isn't on the reply's path (it runs on its own thread
  after Whisper). Measured that afternoon on the real request (78 tools,
  12,250 prompt tokens): the main model's first words took 1.2-18.6 s,
  median ~3.2 s (it was ~0.8-1.5 s in early December), and a five-word
  "say hello" with no tools took 5.2 s before Google answered `503 "This
  model is currently experiencing high demand"`, while `models.get` came
  back in 0.19 s (the network is fine). Cutting the request to 11 tools or
  halving the descriptions made no difference across two runs (the first
  run suggested it did; the second reversed it: medians 4.6 and 4.7 s
  against 3.1 s for the full request). Hedging sooner, simulated on the 51
  timings, left the median at 3.2 s for 50-60% more requests, so
  `hedge_after_seconds` stays at 6. What JARVIS could take back:
  `voice.whisper_threads` 8 (base: 0.83 s a request against 1.02 s with
  the default 4, on the user's own clips), ~0.2 s off every reply. The
  `[timing]` line's "model N s to first words" shows Google's share.
- **The clock in the system prompt switched Google's prompt cache off**
  (17 Dec). Google reuses an unchanged start of a request for free, but
  `PERSONA` held the time to the minute, and any change anywhere in the
  system prompt made Google read all ~12,500 tokens again: 0 cached in 6 of
  6 with the clock changing, 0 of 6 with it moved to the end of the prompt,
  9,914 cached in 5 of 6 with it in the user message. Now it rides at the
  start of each user message (`[Now: ...]`), stored with it in the history.
  Anything else that changes the system prompt costs one uncached request:
  the week list (daily), a greeting due, the language, a remembered fact.
- **Without a fresh reading, the model reports an old one** (17 Dec bench):
  asked "what's my battery at?" again in the same conversation, it said
  "still eighty-one percent" from the earlier tool result in the history,
  without checking, 9 times in 9. A shortcut (cache layer 3) attaches a
  fresh reading to the request, so the repeat is both current and one round
  trip faster.
- **A kept clip must never be deleted by the code that cleans up clips**:
  `SpeechQueue` deletes every clip after playing, `Speaker.say` too, and
  `jarvis.start` deleted every acknowledgement file at power-down. All three
  now ask `Speaker.keeps()` first; without that the cache would point at
  files gone from disk (`VoiceClips.get` copes, but nothing would ever play
  from it).
- **`--say` must close the store before the process ends**: the cache's
  writes are queued for a daemon thread, which dies with the process, and
  the next `--say` found nothing cached.
- **Learning from the model's own choices needs care**: a shortcut is
  only used after the same lookup was chosen twice for the same words, a
  shortcut the model then didn't trust (it asked for a lookup anyway) is
  forgotten at once, nothing is learned from a turn the user cut off, and
  tools with a place or topic (`PLACE_ARGS`) need the same content words,
  so "weather in Mumbai" never borrows a lookup made for Pune.

- **An open, drawing window slows Whisper** (29 Dec, on battery): 1.58 s a sentence
  against 1.27 with no window; stopping only the 3D drawing wasn't clearly enough.
  With the whole page still (`jvMonitor.hush`: no drawing, no CSS animation, nothing
  sent) 1.12. Gemini's first words didn't change. Measure such things by alternating
  single sentences: blocks a minute apart differed by more than the effect.
- **A build can think for minutes with nothing to show** (1 min 47 s, 29 Dec): the
  user twice said the monitor showed no changes. `BuildReader.pause()` now says since
  when and how much (`system` / `thinking_tokens` lines), and a build that carries on
  shows its page from the start.
- **Asked how a build is going, the model made it up** ("compiling", "queued",
  "halfway, five minutes"). `Brain._under_way` attaches the facts
  (`claude_code.running_now`, `background.running_now`) to requests that ask, only
  while something runs, for Google only; how long earlier builds took is the only
  forecast (`usual_time`).
- **Headless Edge with `--virtual-time-budget` hangs on the monitor's page** (29
  Dec: software drawing). Drive it through `--remote-debugging-port` with
  `--use-angle=d3d11 --enable-gpu` and take the screenshot from there.
- **A script that ends with `os._exit` loses unflushed prints** when its output
  isn't a console: print with `flush=True`. And job numbers carry on from the real
  ones even with `_STATE_FILE` patched: use `max(cc._jobs)`, not 1.
- **The small wake model isn't enough for a bare "Jarvis"** (29 Dec): 3 of 10, and "Hey
  Travis" woke it 4 times in 9; Whisper asked for the name heard 29 of 30 and was never
  fooled. Bench, all on synthetic voices (Indian, British, American): the name 24/24 in
  quiet, 10/10 over music (5 dB), 7/7 in a car to 5 dB, 24/30 with someone talking beside
  the user (10 dB quieter; 1/14 when as loud); ordinary talk 211 s, no false wakes. The
  last words of somebody else often come before the name ("Harvest festival. Jarvis."):
  `called_inside`, only with both voices in the recording.
- **A talker in the room held a request open for 32 s** and got into its words: `Follower`.
  Two computer voices can score 0.5-0.7 against each other, so loudness decides after 4 s;
  one nearly as loud and alike still gets through.
- **Tried and not used** (29 Dec): the GTCRN noise filter (crowd at 5 dB: 33% of words
  wrong against 16% without it; Whisper copes better with the noise than with its traces)
  and Whisper `small` (11% against 16%, ~2.5 s slower every time). Noise as loud as the
  voice needs a headset, not software.
- **The first opening of the window took 2.7 s** (three.js); its scripts now run 450 ms
  after it's up: 0.36 s. Whisper 0.76 s with it open, 0.79 with the card (held still
  meanwhile, 6 each); Gemini's first words 2.7 and 2.4 s, all noise. 4.4% CPU open.
- **First live test of the one window (29 Dec, 20:19 and 20:27).** "Make a full screen"
  wasn't in `window.asked`'s words, so the model pressed F11 in another program; "Make it
  bigger" on the card did nothing, the tool said so, and the model still said "Done, Sir".
  Now bigger on the card opens it up (or fills the screen with a page put up in the last two
  minutes, `visuals.enlarge_latest`). The window itself always worked: check the words first.
- **A cut-in waited up to 20 s for the turn it stopped** (same log): the claim check
  wasn't streamed, so it went from one busy model to the next. `Gemini.stream(stopped=)`
  gives up within 0.05 s, and the check is streamed with nothing said from it.
- **The name in front hid the question word**: "Jarvis, what's my battery at?" counted as
  unfinished (2.9 s instead of ~1). `sounds_unfinished` skips `_OPENING` words.
- **"stopped at the 20-second limit" was printed for a cut-in that just ended early**; it
  now needs the limit to be reached. "Wait for five minutes" and "I'll be back" pause.
- **The tools were most of every request** (28 Dec): 77 tools are ~10,000 of
  12,500 tokens. With groups the median request is 3,527. Judged by replaying
  past requests with all tools and with the picked ones, comparing the first
  tool chosen; patterns were widened from what differed. A new skill whose
  words nothing matches costs a `more_tools` round trip, so give it words.
- **Two threads appending to one file on Windows lose lines** (text mode seeks
  to the end, then writes): `cutins.log` has a lock.
- **Search over memories must not see paths**: every document's path has the
  same folder names, so "documents" or "x" matched them all. `facts.place`
  holds the location; the word search (FTS5, triggers keep it in step) never
  sees it. Words every request has (`_EVERYDAY`) don't count either.
- **A markdown mark after a full stop hid the sentence end** ("**Pavana
  Lake.** It"): `_END` allows them, and `spoken()` strips them.
- **Asked what it was doing, the model made it up** ("I was organising your files", in
  Hindi, 30 Dec, no tool called): `mood.RULES` now says it was simply there, waiting.
- **A reply that broke off ran into its apology** ("buildingSorry, Sir"): `_end_turn` ends
  the sentence first.
- **"Access blocked" maps came back in pages saved before 11 Dec** (30 Dec): the tile address
  is inside each saved page. `visuals._freshen` moves any refused server to Esri when a page
  is shown, also in pages built with a map of their own.
- **While a panel is refreshed, replace it only when the new one is there**
  (`registry.watching`), or it flickers; and the home view fetches once per session, since
  the cache keeps the words but not the panel's data.
- **First live test of Phases 11 and 14 (30 Dec), and what it changed** (`tests/test_live.py` 7,
  `tests/test_people.py` 8-9):
  - "Add Vaishnavi with my access" had no tool: the model said it was done. Now `trust_person`
    (card `access='full'`, their voice counts as "you" with `Verdict.person`; only the owner's own
    voice approves it). On the real model it still wasn't called two times in three ("access is
    sorted"), so `wants_access` reads the words and `Brain._must` forces the tool on the first
    step (Google's mode ANY); `wants_new_look` does the same for the window's colours. When a
    tool must run, don't rely on its description.
  - Notes ("[Now: ...]") and half a mark ("[joy 0") were read out: `core/mood.py` strips both; an
    answer that is nothing else is asked for once more, like an error before the first word. An
    error's text is only printed, never spoken.
  - The main model was silent for 6 s ten times: once a model has lost to the next one, that one
    is asked after `assistant.hedge_when_slow_seconds` (2.5) for five minutes.
  - `start "" name` puts up an error box and JARVIS said "Opened": `os.startfile` raises (0.07 s),
    then the Start menu's shortcuts are tried.
  - hi-IN-MadhurNeural dropped 8 of 10 sentences (31 Dec); mr-IN-ManoharNeural reads Hindi in 0.3 s,
    as clearly (11.6% of characters wrong against Brian's 9.8%, Whisper small). Backups are men only.
  - Whisper gets the names of the user's people (`Jarvis._teach_names`, at each conversation):
    same time, fewer mistakes. Unsure words are asked again at most every two minutes unless
    JARVIS is named; "S7, S7, S7." is nothing (`gibberish`).
- **Second live test of 11 + 14, first of OpenRouter (31 Dec): the lag was the laptop's listening, not the model.** 58
  answers: first word 3.0 s (median), of which 2.3 s "heard you" (pause plus Whisper) and 0.85 s the model; making the
  voice over 1 s in 36 of 58. Hence Parakeet, `TwoLines`, a long first sentence split at a comma after 50 characters.
  Measured on real Indian speakers (Common Voice): words wrong 12.4% Whisper base, 6.3% Parakeet; with a crowd 10 dB
  under the voice 22% and 7%; 1.2 s whatever the length against 0.31 / 0.47 / 0.94 s for 1.5 / 2.5 / 5 s of speech.
  Through the real `Ears` (`noise_bench.py`): 16% to 0% in quiet, 16% to 5% in a crowd. Also tried: Qwen3-ASR (4.8%, but
  3.5 s) and Svarupa (22 to 74%). It writes "Okay." or "Yeah." for silence at a score near -1.4 (`NO_WORDS`).
  - "Couldn't read your calendar": the laptop cuts a connection to Google unused for ~150 s, and the next request fails in
    3 ms. `_Connections` asks a reading request once more on a new line; sending never starts on an old line, nor repeats.
  - The owner's own "Jarvis." or "What?" was too short to be sure of and made them a guest: `Room._doubt`, `NEARLY`.
  - Standing by in a crowd, Parakeet alone caught the name 43 times of 48, Whisper 47; with `first_words` 62 of 64 against
    59. Whisper alone writes "Hey Jarvis" for "Hey Travis", which Parakeet gets right with a sure score.
  - "At six pm" was set 600 minutes ahead (6 am) and announced as six p.m.: models can't do that sum.
    `reminders._wrong_time` compares with the clock time in the user's own words and sends it back once.
  - What code can answer isn't left to the model: a language switch, "close that page", which model runs it and what
    credit is left (`about_itself`), the length asked for in a document (`pages_asked`, `too_short`).
- **Third live test (1 Jan 2027), `tests/test_live0101.py`:**
  - One bar (0.45) for who is speaking made the owner a guest after every short word, and a trusted person never more than
    "not sure". A score only means something beside how long the speech was: `core/likely.py`.
  - Windows' own noise filter (IntelliGo here) takes the room 21 dB down and a voice a metre away with it. WASAPI's RAW mode
    opens the microphone without it; only the user's own voice can say which is better, hence `--check-distance`.
  - Place names: Parakeet got 3 of 32 right, 19 of 32 with the names around home to expect, in the same time and with no
    false ones in ordinary speech. Correcting the text freely turned "Python" into "Patan": only near-certain ones are.
    Open-Meteo doesn't know Lonavala, Tathawade or Hinjewadi; Nominatim with a box around home does.
  - Asked where a place is or what's on, the model made it up. `asks_where` and `asks_about_events` now force the lookup
    (`Brain._must`). Groq answers 400 "Tool choice is required, but model did not call a tool" when the model writes words
    instead: nothing of a forced step is spoken, it's reminded once (`look_first`), and the second time it may answer
    freely. Search results were decorated too (who plays, the food): `web.ONLY` stopped it.
  - It closed the browser to "close the map" and drew a made-up map over the real route: `close_app` needs the user's own
    words for a browser, `show_visual` leaves routes alone.
  - It called the owner "ma'am" for ten replies after one about his wife: `address.Titles`. What the code knows (who is
    speaking, what they're called, whether anything is running) isn't left to the model.
  - A hold-back in the reply stream must let go before a feeling mark (`_titles.flush()`), or a sentence gets the next one's voice.
  - A browser test that changes the page's world (`before=`) must put its script in the page: run after opening, it raced the 3D.
- **GPT-OSS 120B spoke its notes** ("Reminder ... ... We need to", "[conversation ends]"), only with past
  turns in the history and after a tool result: 38 of 63 on seven recorded requests over Groq, on most
  other hosts too, 0 of 126 on BaseTen. Temperature, more thinking, no tools or telling it not to didn't cure it.
  `openrouter._settled` (finished lookups folded into the question, a `reasoning` line on past replies):
  0 of 98. When changing how history is sent, replay real recorded requests many times: one run shows nothing.
- **It writes a third of the length asked for** (about 700 words of 2,000, on every host), so documents
  and pages have their own models. GLM 5.3 and MiniMax M3.1 wrote full length but invented test results.
- **GPT-OSS writes `null` for optional settings** and Groq refuses the whole answer (400): schemas are
  loosened, nulls dropped. 402, or 403 "limit exceeded", is the credit: asking other models is pointless.
- **Some models can't work with thinking switched off** (Kimi: 400), so `--setup` pings at the level used.
- **The tool groups know English words**: typed Hindi "कोई नया ईमेल?" was sent without the email tools
  and answered "I can't see emails". `toolbox.HINDI`; a new group needs its Hindi words there.
- **Killing a headless Edge leaves its children** (31 Dec: 103 of them, holding the tests' ports, and
  the browser tests timed out). `tests/edge.py` ends the whole tree and takes a free port.

---

## Where to take it next

### Reliability — BUILT (28 Dec 2026)
Approved by the user after the December logs. `Memory` (`core/memory.py`):
facts have a `kind`; only facts about the user go with every request (1,500
characters at most), others when the request's words match (`related`,
attached to that user message as `memories`, popped at the next turn);
finished documents, builds and paper searches are noted in one line
(`note`). `shorten_old_results`: tool results over two turns old shrink to
400 characters. `jarvis.py`: `_log_cut_in`, `voice.max_cut_in_seconds`,
`one_phrase_over_and_over`, one "One moment" when nothing is said
`voice.slow_reply_seconds` after the user stops (not before a likely
question, `_MAY_ASK`). `VoiceID.enrol_yes` (`--enrol-yes`): used only when a
guest saying the same words stays clearly below the bar. Tavily's
monthly allowance (`skills/web.py`): counted in `data/search_credits.json`,
checked against Tavily's own count in the background at start-up (the higher
wins), a strip on the HUD from 80% and 90% (`Hud.alert`), and from 95% Tavily is
skipped until next month (`web.tavily_monthly_credits`). Groq measured 28 Dec on
past requests: 32 simple ones, the same tool as Google in 31, the whole reply in
0.44 s (median) against 1.01 s to Google's first words, one wrong ("4:38 p.m.
this morning", so the time now goes to Google); 20 outage requests, 16-17
right by one reading, short of the plan's 18. Of its three misses, a build
started from a vague request (`delegate_to_claude` is no longer in
`LIMITED_TOOLS`) and a build not checked are fixed; asked for a folder's
contents by name, it still asks for the full path. The Google sign-in's reminders
(`google_services.signin_reminder`, `Jarvis.google_signin_watcher`): a day
before it ends and when it does, said once each and shown on the card;
`google.signin_days` (0 for a published app). Tests blank the optional keys
(`GROQ_API_KEY`...) at the top: with a real one in `.env`, a fake outage was
answered by Groq. Not done: the live test,
the real cause of self-interruptions (read `data/cutins.log` after it).

### Five ideas from OpenJarvis: BUILT (29 Dec 2026)
Ideas only, no code copied (plan `doc/plans/2026-12-28-five-ideas-plan.md`; the
user's choices: the briefing is offered once each morning, learning is quiet,
"always yes" never covers deleting or scripts). See `core/outside.py`,
`core/learn.py`, `skills/briefing.py` above, and:
- **Repeated steps** (`Brain._already`, `_did`): the same lookup twice in one
  request isn't run again ("You already have this result above"), a third time
  takes the tools away (`tool_config` mode NONE, tools still listed so Google's
  cache fits; accepted live by three models) and the model answers. Three
  `web_search` a request (`assistant.max_searches`). `LIVE_TOOLS` and anything
  after a change run again; one that failed may be tried once more.
- **Standing answers**: `consent.always_answer` / `standing_rule` (targets: each
  address, a project, a folder), `Memory.set_rule` / `rule_for` / `drop_rules`
  (table `rules`), used in `Jarvis.confirm`. Set only if that answer alone is the
  owner's voice, used only for a request clearly the owner's
  (`_blanket_covers`). A `Declined` is falsy: never `declined or answer`.
- A test that needs a long chain of steps must use different arguments each
  time, or it's stopped as a repeat.
Idea 6 (MCP) is left out.

**First live test (29 Dec, 00:53), and what it changed** (`tests/test_live.py`):
- "Send me an email" went to an address the model made up from the Windows folder
  names in its prompt (it existed: the user's work account), and "always yes" was
  then kept for it. Hence `check_recipient`. Never let a model fill in an address.
- "No, not from that one, I wanted ..." only got "I won't". `consent.correction`:
  such a no ends the step ("All right, not like that.") and its words are the next
  request at once (`Jarvis._correction`, `handle`), in the voice that said them.
- "Can you help me with complex algebra?" called `solve_carefully` with no problem:
  53 and 90 s. `reasoning.nothing_to_solve` answers at once. A real problem is
  announced (`registry.heads_up`, reactions of kind "heavy"), asks the next model
  after 12 s, gives up on first words after 45 s, and "Still on it" comes every
  12 s (`still_again_seconds`). The same two requests replayed live: 5.5 and 6.1 s.
- The briefing's 3 s ran out on email: the first Gmail call was cold (3 s), and five
  emails took 1.8 s one by one (0.3 s in a batch). Gmail is warmed at start-up.
- A sent email found by a search was said to be "in your inbox": listings now mark
  SENT ones and to whom.
- Whisper heard "brief me" as "please me", "believe me", "breathe me": 0 of 6 test
  clips right, 6 of 6 with it in `voice.vocabulary`, same time.
- On battery Windows slows a console program down: Whisper 1.5 s a sentence, 1.2 s
  with `config.full_speed()`. The 5.1 s one (just after the browser opened) isn't
  explained for certain.
- `[timing]` counted the time spent on a yes/no question as the model's; it now says
  "asked you N s" and "waiting for your yes or no N s".
Not done: the second live test.

### A more human conversation, step one: BUILT (28 Dec 2026)
The user wants it to feel like talking to a person. Quicker end of listening:
`clearly_finished` (short questions, commands, answers) ends after
`voice.quick_silence_seconds` (0.6), everything else after 1 s. Whisper is the
limit (0.55 s for a short request, 1.1-1.4 s for 9-14 s of speech; beam 1, 2 or
5 cost the same). Reactions (`core/reactions.py`), also after 2 s of silence
(3 s if the last reply had one). `PERSONA`: contractions, react first, no
"Anything else?". `[timing]` shows "making the voice N s" from 1 s. Voices timed
28 Dec, seconds a sentence: Ryan 0.35-0.9, Oliver 0.33-0.64 (Brian 0.9-4.0,
William 2.7-6.8, Prabhat 2.1-2.5; Andrew failed every time); Microsoft's list no
longer names Ryan or Thomas, though Ryan still answers. The user
chose Ryan as he was (28 Dec, `data/voice_samples/`). A silent rehearsal (a
Microsoft en-IN voice fed through the real `Ears`, Brain and `Speaker`, tools
stubbed) heard 7 of 7 requests; first sound 1.7-2.0 s after the last word, the
answer 1.8-9.6 s (Google busy). It found: Ryan reads "Hmm" as "hum", "Good night, Sir" as a greeting (now ruled
out in `greeting.prompt_line`), and "got my project approved" answered with
"Right." Then (approved 28 Dec): a feeling or good news gets its reaction as
soon as it's heard (`reactions.AT_ONCE`, not two turns running), and an answer
still missing `voice.still_waiting_seconds` (4) after any reaction gets one more
line (kind "still"), never when a yes/no question may follow. First live test (28 Dec, 23:27):
every request heard, both "wait"s stopped it. Fixed from its log: no hums at
all ("Hm" sounded wrong too: out of `LINES`, and `spoken()` drops them from the
model's sentences); after "Okay, wait." a faint sound (0.6 s of the user's voice
in 20 s) held the recording to its limit, so speech 14 dB under the user's
loudest no longer counts for ending (`Endpointer.since_loud`), and a stop
request ends it after 1 s; the Kokoro backup loads only while standing by
(`_nobody_talking`; it took Whisper from 0.8 to 2.2 s on the first request);
"Ok, ok tell me..." is a question (`_OPENERS`); only the same kind of reaction
isn't given twice running. One answer came 5 s after Google's first words, not
reproduced in 4 tries: `[timing]` now shows "N s to a whole sentence". Not done:
"mm-hm" while the user talks.

The user chose the order on 2 Dec 2026: Phase 3 work tools (done), then
Phase 4 interrupt by voice (section 2 below, done), Phase 5 the HUD
(section 4, done). On 10 Dec they chose the next round: Phase 6 voice and
character (below, done), then, after testing it, inserted Phase 7 screens,
maps and Google apps (below, done); then Phase 8 know who's talking (local
speaker recognition; only the owner's voice approves gated tools; below,
built). On 17 Dec they approved a new order: Phase 9 the cache (below,
built), Phase 10 the Live Development Monitor (their
`doc/Development_Telemetry_Architecture.docx`, designed in
`doc/specs/2026-12-17-live-monitor-design.md`: the UI kit in a JARVIS
window fed by `run_js`, not Electron; stop and redirect Claude builds),
and since 30 Dec ten approved phases (the roadmap in `doc/plans/`): 11 people, guests and
feelings and 14 the living screen (built), 12 eyes, 13 speaks up first, 15 the brain moves to
a cloud server, 16 hands, 17 workshop, 18 big jobs, 19 everywhere, 20 open source.
Each phase gets one commit and push after the user has tested it. The user
plans each phase before any code: present the plan and its open choices
first (Phases 9 and 10 have design docs in `doc/specs/`, plans in
`doc/plans/`).

### The cache — BUILT (Phase 9, Dec 2026)
The user, 17 Dec: a cache "so that its latency and accurate answer giving
capacity can be increased". Design `doc/specs/2026-12-17-cache-design.md`,
plan `doc/plans/2026-12-17-cache-plan.md`. Five layers, each where its
time goes: spoken lines from disk (12% of replies open with a sentence said
before, 0.35-0.6 s each from Microsoft), recent lookups kept for minutes
(weather 15, news 15, web search 10, pages 60, papers a day, definitions a
month; home weather and today's calendar refreshed in the background),
shortcuts (a repeat lookup runs before the model asks: one round trip
instead of two), checked answers (`solve_carefully` and paper searches;
answers built on live searches never kept beyond minutes), and Google's
implicit prompt cache, switched on by moving the clock out of the system
prompt. Every layer is measured on two clocks from the end of speech, the
first word and the answer, and kept only if the answer comes sooner and
the first word no later. Measured 17 Dec on the real model (stubbed tools,
paced 5 s, alternating): with the clock in the message, Google reused
~9,900 of ~12,500 tokens on 25 of 32 requests, and first text came at a
median 1.90 s against 3.67 s with the clock in the prompt (noisy: Google
was slow at times on both sides), so `clock_in_message` stays on. "What's
my battery at?" from a fresh conversation: the answer at a median 1.80 s
with the shortcut against 3.77 s without (12 each, both looked the battery
up every time); the model answered from the attached reading without
another lookup 10 times in 10. A paper answer attached 3 times: answered
from it twice, searched again once. `--say` weather twice: the second
`get_weather 0.0s`, "Google cached 9,957 tokens". Not done: the user's live
voice test (layer 1 can't be measured without playing audio) and a week of
real hit counts (`--setup` shows them).

### Know who's talking — BUILT (Phase 8, Dec 2026)
The user's choices (11 Dec, "go with your recommendations", 15 Dec): when
someone else asks for a risky step, refuse politely ("That one needs Sir's
voice"); when not sure, ask once for a longer answer ("yes, go ahead");
keep refining the voiceprint from confident turns; anyone can wake it until
Phase 9; a small you / guest mark on the HUD. Typed input is trusted.
Built: `core/speaker.py` (WeSpeaker ResNet34-LM, 26.5 MB from the
sherpa-onnx releases, SHA-256 pinned, onnxruntime, Kaldi features in
NumPy), `core/enrol.py` (`--enrol-voice`, `--check-voice`), `confirm()`'s
owner check (`_owner_approves`, `_needs_owner`, `Declined` through the
brain), the HUD mark, `--setup`'s line, `speaker:` in `config.yaml`. With
no voiceprint everything works as before. Measured: see the gotchas (the
model choice, thresholds, and why the check runs after Whisper: Whisper's
time unchanged). Enrolled 16 Dec (9 lines, agreeing 0.64-0.87) and tested
live the same afternoon with a real guest, which found the request + yes
gap and moved `accept` to 0.45 (see the gotchas). Not done: the second
live test of the fix (a guest saying "yes, go ahead" to the owner's
request; how often the owner is asked twice); one guest isn't much to
set thresholds by, so more `--check-voice` with other people helps.

### Screens, maps and Google apps — DONE (Phase 7, Dec 2026)
From the 10 Dec log: a HUD "very, very nominal" (the everyday model's
4,096-token cap), a trip map drawn as an SVG with invented fuel stops, a
Claude build lost when JARVIS closed. The user's choices (10 Dec): all
Google apps (Maps, no-sign-in links, Calendar / Gmail / Tasks, Drive / Docs
/ Sheets / Slides); places from OpenStreetMap now with Google's Places API
ready for a key; Detailed by default and, when they ask for more, the
advanced build, announced as "shifting to advanced functionalities for the
advanced UI" without ever mentioning Claude. Measured: a detailed HUD in
20-26 s to the screen (designer 15-19 s), no errors after the fixes; route
on screen in 4.8 s, all places on Mumbai-Nashik in 43 s; recovery at
start-up 0.01 s, `claude_usage` 0.6-0.7 s over 70 MB of session logs. Live
through the real brain: the six requests from the log chose build_ui (then
the advanced level on "still very nominal"), claude_usage, plan_route
(motorbike), open_google and show_visual. Not done: the Google tools
against the real account (waiting for the user's credentials.json), the
Google Places path (no key), a long trip (Pune-Nagpur) end to end, and a
quiet-day re-measure of first-word latency.

### Voice and character — DONE (Phase 6, Dec 2026)
The user's choices (10 Dec): Ryan stays the voice; the light "AI colour"
(`core/voice_fx.py`, `voice.ai_filter: 0.6`); Kokoro as the offline backup
instead of the Windows voice; "mostly Sir, Boss now and then"
(`user.address_sometimes`). New `PERSONA` character, greetings
(`core/greeting.py`: the model writes them into the first reply, so they
cost nothing; a code-written line at start-up), eight acknowledgements.
Not cloned: Paul Bettany's voice from the films (no licensed version
exists; the "JARVIS voice models" online are unauthorized clones), and
ElevenLabs wasn't wanted. Measured (10 Dec, same 8 lines, seconds per
sentence, median): Ryan 0.86 (short line 0.47), Thomas 1.28 (one sentence
3.6 s), Kokoro fp32 George 2.15, Daniel 2.32, Fable 2.65, Lewis 2.73
(0.57-0.68x real time; thread counts 4-12 changed little); Kokoro int8 was
2.1-2.2x real time, slower than playback. Microsoft's free service has only
two en-GB male voices (Ryan, Thomas). The colour adds 12 ms to a short
first sentence and 26-32 ms to a long one; live replies with the new
persona started in 1.1-1.4 s. Not done: an echo-guard closed-loop check
with the coloured voice played through the speakers (needs the user's OK);
the guard is told the coloured clip, so its model of JARVIS's own voice
still holds.

### Work tools — DONE (Phase 3, Dec 2026)
For what the user does (documentation, maths and science, data science, AI
work): `skills/documents.py`, `skills/reasoning.py`, `skills/data_science.py`,
`search_papers` and keyed search in `skills/web.py`. Live on 2 Dec: a hard
problem went to the stronger model and was right, first words in 12.9 s; a
medium one in 5.3 s; "15 percent of 240" stayed on the fast model (2.0 s);
a 1,600-word, 9-10 page implementation document was drafted in the
background in about 20 s. With 49 tools instead of 41 the median time to the
first text of an ordinary reply was unchanged (0.81 vs 0.82 s, then 0.85 vs
0.96 s in a second run; alternating, same questions). A benchmark that
fires requests back to back hits the free tier's per-minute limit (429 on
the main model) and fails over; pace benchmarks a few seconds apart. Not done:
reading PDFs (needs pypdf), diagrams in documents (would need a renderer),
and Gemini's own search grounding (billing).

### 1. Streaming replies — DONE (Phase 2, Dec 2026)
Voice mode streams: `Brain.think(text, on_text=...)` hands text to
`SentenceSplitter`, then `SpeechQueue`, which renders sentence N+1 while N
plays. Measured on this laptop (five standard questions, real services):
average time to the first word fell from 6.5 s to 3.7 s; questions without
tools start in about 2 s; there are no gaps between sentences. What's left
is Gemini round trips (~1–2 s each on this network) and Microsoft's
voice (0.35–0.6 s a sentence over the live connection). Playing audio as
its first bytes arrive (~0.2–0.4 s on the live connection) would save
another ~0.2 s; Microsoft only sends MP3 or Opus, so that needs a
streaming decoder.

### 2. Barge-in (interrupt by talking) — DONE (Phase 4, Dec 2026)
Talk over JARVIS in any mode and its voice drops to a quarter, then it
stops to listen (`core/echo.py`, wired in `jarvis.py`); a filler, its own
words heard back or a stray word and the reply carries on where it paused.
Only a voice counts (4 Dec, after the first live test): typing, taps,
knocks and coughs don't, and a quick "Stop." gets a Whisper word check
while JARVIS carries on (it stops ~0.9 s after the word). Speaking
while it's still thinking counts too: words that carry on a request nothing
has happened for yet are merged into it, which also covers the endpointer
cutting a request at a pause that sounded finished. In push mode ENTER,
Space or Esc interrupt too; only keys pressed while JARVIS talks count
(`_forget_earlier_keys()`: an ENTER pressed out of habit before speaking cut
the next reply off at its first sentence, 1 Dec log). Settings:
`voice.barge_in`, `barge_in_margin_db`, `duck_volume`,
`cut_in_confirm_seconds`. Measured on recordings of the user's voice and
noises (see the gotchas), then tested live by the user and pushed (5 Dec).
Not measured: other people talking nearby (a voice: they would interrupt
it too). An interruption during a slow tool waits for the tool to finish
before the new request goes (the turn's history is shared). A voiced cough
may duck JARVIS for half a second now and then (6 of 36 in the closed
loop); a false barge-in costs a pause of under a second.

### 3. Proactive mode (Phase 10)
A background thread that occasionally asks the model "anything worth saying?"
with system state, calendar and memory in context, and speaks only if the
answer is genuinely useful. Battery low, meeting in ten minutes, it's 2am.
The hard part is restraint — the failure mode is an assistant that won't shut
up. Gate it hard: a minimum interval, a confidence threshold, quiet hours in
`config.yaml`, and never twice about the same thing.

### 4. A HUD — DONE (Phase 5, Dec 2026)
`core/hud.py`: a translucent card on top of the screen in voice mode,
bottom-right above the taskbar (the user's choices, 5 Dec: the compact
card; stays, dimmed, while standing by; voice mode only). The ring and
state (warming up, standing by, listening, thinking, speaking), a waveform
while you talk, "You:" with what it heard, the sentence being spoken as a
subtitle, and an amber spinner with a plain label while a tool runs. It's a
view: no logic moved into it, and `hud.enabled: false` changes nothing
else. Opens in ~0.4-2 s on its own thread at start-up; draggable; never
takes the keyboard. Settings: `hud.enabled`, `position`, `width`,
`opacity`, `idle_opacity`. Costs: see the gotchas (unchanged Whisper and
Gemini times; 1.3-2.3% CPU during a turn, ~0 standing by). Not done: a
live transcript while you're still talking (Whisper only runs at pauses;
the guess could be shown), remembering where it was dragged, and screens
other than the primary.

### 5. Network access from your phone
Wrap the brain in a small FastAPI server, keep one shared `Memory` and
`Registry`, expose `/talk`. Then the same assistant with the same memory
answers from anywhere in the house. Bind to LAN only and put a token on it —
this tool set can delete files and run shell commands.

### 6. Smaller wins
- Vector search over `facts` and `conversations` so recall is semantic rather
  than `LIKE '%...%'`.
- Per-tool timing in the transcript, so slow tools are visible.
- A `skills/spotify.py` using the Web API for real playback control rather
  than media keys.
- Multi-turn confirmation memory ("yes, and stop asking me about this one").

---

## Things not to break

- The local-first privacy story: **wake word and transcription run on the
  user's machine.** Don't replace Parakeet and Whisper with a cloud STT API for a bit of
  latency — that's the wrong trade for this project.
- `path_is_allowed()` on every filesystem tool.
- The confirmation gate on destructive tools.
- The no-markdown-in-speech rule in `PERSONA`.
- `--setup` staying genuinely useful. It's the user's only debugging surface
  when something won't start. Every new dependency gets a line in it.

