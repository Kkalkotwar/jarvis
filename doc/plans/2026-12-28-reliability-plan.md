# Reliability phase: smaller requests, a free backup, fewer false stops

Written 28 Dec 2026. **Approved 28 Dec, being built.** Comes after
Phase 9 (pushed, 3f9b8a8) and before the Live Development Monitor.

**Goal:** JARVIS answers sooner and more dependably using free services only,
with as few tokens as possible.

**Rules from the user:** free tiers only; JARVIS will be open-sourced, so each
person uses their own keys and it must work with only a Gemini key; lowest
token use; nothing at the cost of latency.

**Build rules:** test first for each task; no new dependency (`requests` is
already used); settings in `config.yaml`, keys in `.env`; nothing gated skips
its confirmation; LF line endings; no commits (the user commits the phase).

## What the evidence says

| Problem | Finding (from `data/`, the code and live checks, 28 Dec) |
|---|---|
| Slow replies | Google overload: 503, 429 and timeouts on most of the chain. |
| Big requests | 77 tools are 41,981 characters, about 10,000 of the ~12,500 tokens sent each time. `PERSONA` is 4,735 characters. |
| "0 spoken lines kept" | Not a bug. 9 lines are kept and today's settings find all 8 acknowledgements. Only one session has run since, and it repeated no other sentence. A real reuse has still not been seen. |
| "Couldn't read the Windows volume" | False alarm. The volume was at 100%, which `--setup` mistakes for "unknown". It did not cause the interruptions. |
| Self-interruptions | Cause unknown. All 8 cut-ins that became requests scored 0.59-0.78 as the owner's voice (JARVIS's own voice stays under 0.27), so those were not JARVIS hearing itself. Cut-ins that came to nothing are not logged. |
| Voice check refused the owner | "Yes, go ahead." scored 0.33 three times, then 0.50. A real guest scored 0.30-0.38, so lowering the bar would let a guest approve risky steps. |
| "heard you 53483 s" | About 14.9 hours: the gap from the last request on 17 Dec to 12:20 on 18 Dec. Most likely the laptop slept mid-listen. |
| Symbols read aloud | Nothing in the code removes markdown before speech. |

## The second free service

**Groq**, model `openai/gpt-oss-120b`. Its limits page shows 10 requests and
8,000 tokens a minute, 100 requests and 200,000 tokens a day; cached tokens
don't count. The page didn't label which plan the table is for, so **check the
Limits page in your own Groq account before Task 2**.

- Today's 12,500-token request can't fit in 8,000 a minute. Task 1 must come first.
- 100 requests a day covers simple questions only. When it runs out, Google takes them.
- **Cerebras is out:** several sites say its free tier now needs a card
  (its own page couldn't be read). Mistral and OpenRouter limits are unchecked.
- The same adapter works with any OpenAI-style service, Ollama included, so
  people who install JARVIS can add their own.
- **Privacy:** Groq receives simple questions and the last few simple turns,
  never the remembered facts. It is off without a key.

## Tasks

### 1. Send only the tools a request needs
**Files:** new `core/toolbox.py`; `core/brain.py`, `config.yaml`, new `tests/test_reliability.py`

- **Always sent (about 1,500 tokens):** weather, web search, system status, open
  and close app, volume, media, remember, recall, set reminder, calculate, open
  URL, look at screen, solve carefully, reply language, `more_tools`.
- **Groups, added when needed:** files, computer, web, papers, memory,
  documents, data, screens, maps, calendar, mail, drive, google links, builds, code.
- `Toolbox.pick(text, recent) -> list[schema]`: the core, groups whose words
  appear in the request, and groups used in the last two turns. Fixed order, so
  Google's prompt cache can still reuse the start.
- `more_tools(groups)` lets the model fetch a missing group. That costs one
  extra round trip, so it must be rare.
- The claimed-action check sends every tool: a missing tool may be the cause.
- A tool in no group is always sent, so a new skill can't vanish.
- Setting: `assistant.tool_groups: true`; false sends everything, as now.

**Tests:** every registered tool is reachable; the plan's request list picks the
right group; a follow-up ("make it 10 am") keeps the calendar group; an unknown
request can reach any group through `more_tools`; gated tools still ask.

**Keep it only if** on 40 past requests, replayed with stubbed tools:
- the median request is under 5,000 tokens;
- the right tool is chosen at least as often as with all 77;
- `more_tools` is needed on fewer than 1 request in 20;
- first words come no later than now.

### 2. Groq for simple questions, Google for the rest
**Files:** new `core/openai_chat.py`, new `core/router.py`; `core/brain.py`, `core/gemini.py`, `.env.example`, `config.yaml`, `jarvis.py` (`--setup`)

The user's choice (28 Dec): simple questions go to Groq, anything complex or
needing accuracy goes to Google.

- `router.is_simple(text, recent) -> bool` decides in code: no model call, no
  tokens, no wait. **When in doubt, Google.**
- **Groq gets:** short general questions, small talk, and simple lookups
  (weather, battery, a definition).
- **Google gets:** every action (apps, files, email, calendar, documents,
  screens, builds), maths and reasoning, live facts and searches, long
  requests, anything about the user or their memories, Hindi and Marathi, and
  follow-ups to any of these.
- Groq is given only read-only lookup tools, so it can't take an action, plus
  `ask_google`, which hands the question over when it isn't sure. It never
  sees the remembered facts, only the last few simple turns.
- If Groq is slow, refuses, or its allowance (counted locally) is used up, the
  question goes to Google. If Google is down, see Task 2b.
- `openai_chat.stream(...)` converts to the OpenAI format and yields
  Gemini-shaped chunks, so the voice path doesn't change. Skipped without
  `GROQ_API_KEY`; `assistant.simple_questions: groq` switches it.
- `--setup` shows whether Groq answers and what is left of today's allowance.

**Tests:** a list of past requests routed as above (every action to Google);
follow-ups stay with Google; Groq is never offered an action tool or a
remembered fact; `ask_google` hands over once, with nothing said twice; 429,
503 and a dropped connection fall back to Google; no key means no request.

**Keep it only if**, on 40 past simple questions asked of both: Groq is right at
least as often as Google, and its first words come sooner. Otherwise it stays
a backup for simple questions only.

### 2b. When Google is down: limited mode
**Files:** `core/router.py`, `core/brain.py`, `core/gemini.py`, `config.yaml`

The user's choice (28 Dec): keep working in a limited way, never let a weaker
model do something that can't be undone.

Starts only when every Google model has failed for a request
(`AllModelsBusy`), and ends as soon as one answers again. JARVIS says once that
it is on its backup.

| In limited mode | What |
|---|---|
| Works | Searches, weather, news, reading files, calendar and mail, web pages; easily undone things: open or close an app, volume, media, reminders; builds handed to Claude Code, which don't run on Google |
| Waits for Google | Sending, deleting, overwriting or moving files, changing the calendar, running code, drafting documents, designing screens, hard maths |

- The waiting list is enforced in code: the backup model is never given those
  tools, so a "yes" can't unlock them. Tools that aren't listed wait too.
- For something that waits, JARVIS says so and keeps that one request. When
  Google is back it **asks** whether to do it; it never runs it unasked.
- Model: Groq's `openai/gpt-oss-120b`, kept for outages. Its limits are per model,
  so Task 2's simple questions are tried first on `openai/gpt-oss-20b`, which
  has its own 100 a day. If 20b isn't accurate enough, both share 120b, with
  30 requests a day held back for outages.
- A second backup service can be added in config. None is chosen: which free
  ones handle tools reliably is untested.
- **Privacy:** in this mode Groq also sees what the request needs, such as a
  calendar entry or an email it is asked to read. Remembered facts stay out.
  `assistant.limited_mode: false` turns the mode off.

**Tests:** starts only after every Google model fails, and ends when one
answers; no waiting tool is ever offered or run; a waiting request is offered
once and not run without a yes; Groq failing too gives one plain sentence.

**Keep it only if** it picks the right tool on at least 18 of 20 past requests
of the "works" kind, replayed with stubbed tools.

### 3. Find why JARVIS stops itself
**Files:** `core/echo.py`, `jarvis.py`, `config.yaml`

The cause isn't known, so measure first, then fix.
- One line per cut-in in `data/cutins.log`: the loudness, pitch and speech
  scores that triggered it, whether JARVIS was playing, whose voice, the words,
  and the outcome (request, stop, ignored, reply resumed). No audio is saved.
- Fix now: a cut-in recording ends after 20 s, not 60
  (`voice.max_cut_in_seconds`), and a request that is one phrase over and over
  ("It's a little dirty..." three times) is dropped and the reply resumes.
- After your next session, decide the real fix from the log.

**Tests:** a line for each outcome; the 20 s limit; repeated phrases dropped,
while a real repeated request ("Stop. Stop.") still stops JARVIS.

### 4. Make "yes, go ahead" recognisable
**Files:** `core/speaker.py`, `core/enrol.py`

- `--enrol-voice` also records "Yes, go ahead." four times, kept as a second
  voiceprint used only for approvals. The 0.45 bar stays.
- Use it only if your takes score clearly above the bar against each other and
  a guest saying the same words stays below it. **This needs a guest for two minutes.**
- Until you re-enrol, nothing changes.

**Tests:** the phrase print approves its owner, refuses another voice, and
never judges ordinary requests; an old voiceprint file still loads.

### 5. Clean speech and no long silences
**Files:** `core/speech_stream.py`, `jarvis.py`

- `spoken(text)` removes markdown (`**`, `*word*`, `#`, backticks, link
  addresses, bullets) from everything said, and leaves "2 * 3" and `my_file`.
- If no words have come `voice.slow_reply_seconds` (2.5) after you stop, play
  one saved acknowledgement: no tokens, one per turn, never before a
  confirmation question.
- If the reply then opens with the same words, they aren't said twice.

**Tests:** both past leaks (`*dandpatta*`, `**Pavana Lake**`); symbols split
across chunks; a slow reply gets one line, a fast one none; no double opening.

### 6. Small repairs
**Files:** `core/echo.py`, `jarvis.py`, `core/voice_out.py`

- `--setup` tells "100%" from "couldn't read the volume".
- `[timing]` leaves out a wait of over two minutes instead of printing it.
- An empty sound file left by a failed render is deleted.

### 7. Short-term and long-term memory
**Files:** `core/memory.py`, `core/brain.py`, `skills/knowledge.py`, `config.yaml`

Added at the user's request (28 Dec). All local, no model call, nothing the
user waits for.

**Today:** 6 facts (286 characters), all sent with every request; the last 12
exchanges, with every tool result in full (up to 12,000 characters each);
searches of facts and past conversations find only the exact phrase.

- **Short-term:** a tool result more than two turns old shrinks to its first
  400 characters and a note to look it up again. The user's words and
  JARVIS's replies stay whole. This is where the tokens are.
- **Long-term:** a `kind` for each memory (about the user, project, research,
  decision) and a date. Research and finished documents and builds are noted
  automatically in one line each (title, date, where it is), never their text.
- **Only what matters is sent:** facts about the user always (at most 1,500
  characters), and up to five other memories whose words match the request.
- **Finding things:** SQLite's built-in word search (FTS5) over memories and
  past conversations, ranked by match and date.
- The cache stays separate: it holds recent lookups for minutes, memory holds
  what should last.
- `forget` removes a memory everywhere, including the automatic notes.
- Memories never go to Groq.

**Tests:** old results shrink and the history stays valid for Gemini; the right
project comes back for "carry on with the caliper work"; unrelated requests
attach nothing; today's database upgrades with nothing lost; a search over
10,000 rows takes under 20 ms.

### 8. Check and document
- All four test files green. The replay from Task 1 before and after, paced to
  stay inside the free limits.
- Update `CLAUDE.md`, the README (Groq key, how to add a provider), `--setup`.

## Order
1, then 2, then 2b (each depends on the one before); 3, 4, 5 and 6 in any order, 7 after them; 8 last.

## What could go wrong
1. The right tool isn't sent, and JARVIS says it can't do something it can.
2. A question that needed Google is taken for a simple one and answered wrongly.
3. Groq's daily allowance runs out: JARVIS must carry on with Gemini, quietly.
4. An acknowledgement plays just as the answer arrives and delays it.
5. Cleaning speech damages maths, file names or Hindi and Marathi text.

## Changed while building

- "Yes, go ahead" is its own command (`--enrol-yes`), so the whole voiceprint
  needn't be recorded again and a guest can come later.
- The slow-reply line is skipped for requests that sound like they lead to a
  question (delete, send, run...); which tool the model will pick isn't known yet.
- In limited mode the backup gets only its own earlier turns, not Google's:
  those may have used what JARVIS remembers.
- The backup never starts builds (the table in 2b said it could): asked
  something vague, it started one. It can still check and show them.
- The time, news and headlines go to Google: Groq said "4:38 p.m. this morning".
- Added at the user's request: Tavily's 1,000 searches a month are counted, with
  a warning on JARVIS's card from 80% and 90% and a stop at 95%.

## Not in this phase
- Starting the model at your first pause: faster, but it spends extra requests.
- Shorter tool descriptions: worth doing later, one at a time, since they decide
  whether the model picks a tool.
- The errors printed at shutdown: not investigated yet.
- Preparing for open source: personal details are in `CLAUDE.md`, `config.yaml`,
  `core/language.py` and two test files; git history and the terms of
  Microsoft's voice need checking. A licence file is already there.

## Your live test
1. Ask ten everyday things: is any tool "missing"?
2. Ask for a document, a route, then a calendar change and "make it 10 am".
3. Talk over JARVIS, then let it finish some long answers in silence.
4. Re-enrol, then approve a harmless script; have a guest try the same.
