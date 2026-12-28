# Phase 9: the cache — design

17 December 2026. Status: for the user's approval. Nothing is built yet.

## Why

The user, 17 Dec: JARVIS needs "one cache system ... so that its latency and
accurate answer giving capacity can be increased." Latency is the project's
overriding rule (2 Dec: "We will not do anything on the cost of high
latency"), measured from the end of speech to the first word. On 16 Dec
replies felt 1-2 s slower; that was Google's model, overloaded (first words
1.2-18.6 s, median ~3.2 s), not JARVIS. A cache can't make Google faster, but
it can skip work: a voice clip already made, a lookup already done, a model
round trip not needed, a hard problem already solved.

## What the data says (measured 17 Dec)

- **Google's own prompt cache never works for JARVIS today.** The real request
  is ~12,570 tokens (system prompt + 78 tools + history). Google reuses an
  unchanged start of a request for free, but the system prompt holds the clock
  (`now` in `PERSONA`, changes every minute), and any change anywhere in the
  system prompt made Google read everything again:
  - clock where it is, changing: 0 tokens cached in 6 of 6 tries;
  - clock moved to the end of the system prompt: 0 of 6;
  - clock taken out of the system prompt and put in the user's message:
    9,914 tokens cached in 5 of 6 (all but the first);
  - a fixed prompt: 9,914-10,583 cached.
  First-chunk medians over 6 tries each were 1.33 s (clock in the message)
  against 1.65 s (clock where it is), with a lot of noise, so the speed gain
  is not proven yet.
- **Repeats:** of the user's 479 requests (7 Sep-17 Dec), 15% repeat an
  earlier one (57 exact after tidying, 14 near). Most are live questions whose
  answers change: battery 14 times, the time 7, weather 5 (and 2 near), news
  3, job status 4. Stable questions repeat rarely ("what does ephemeral mean"
  3, a derivative 2, a percentage 2, Japan's population 2, how a brake caliper
  works 2).
- **Spoken openings:** 53 of JARVIS's 456 replies (12%) start with a sentence
  it has said before: "Understood, Boss." (11), "Done, Boss." (6), "My
  apologies, Sir." (6), "Understood, Sir." (6), "Done, Sir." (5) and so on.
  Each costs 0.35-0.6 s from Microsoft's voice (a short line ~0.47 s).

## Goals

1. Shorter waits on the requests that repeat (lookups, common openings), and
   on everything if Google's prompt cache proves faster.
2. Consistent, checked answers when a hard problem or a paper search comes
   up again.
3. Every layer measured from the end of speech on two clocks, as the
   `[timing]` line already reports them: the **first word** (on a tool turn
   that's the "One moment") and the **answer** (the first word of the real
   reply). A layer is kept only if the answer comes sooner and the first
   word comes no later.

## Non-goals

- Caching whole replies to whole questions (see Approaches).
- Making Google's model itself faster, or changing models.
- Semantic recall of `facts` and `conversations` (a separate "smaller win").

## Anti-goals (failure even if it works)

- **Stale presented as current:** old weather or an old battery level said
  as now. Every cached result carries its age; live readings (battery, CPU,
  screen, files) are never cached.
- **A cache that slows a reply:** any wait for a cache step is capped; a miss
  costs microseconds.
- **Anything that changes things is cached or run on a guess:** only lookups.
  Tools in `safety.confirm_before` and every tool not on the lookup list are
  never cached or prefetched. The confirmation gate is untouched.
- **A cache that grows without bound** or survives a wrong answer.

## Approaches considered

1. **A cache at each slow step (chosen).** Voice clips, tool results, the
   model's own lookup choices, checked answers, and Google's prompt cache, each
   where its time is spent, each with its own freshness rule. It matches
   where the time actually goes and keeps the model deciding.
2. **One answer cache in front of Gemini** (similar question → the old reply,
   no model call). Rejected: 85% of requests are new, the repeated ones are
   mostly live questions whose answers change, and a reused reply to a
   question that only looks similar is a wrong answer said fast: it works
   against accuracy.
3. **Google's paid explicit cache** (`caches.create`). Not needed: the free
   automatic one works as soon as the system prompt stops changing.

## The design (five layers)

All settings under a new `cache:` section in `config.yaml` (a top-level
section, placed after a block, not inside one: see the `greetings:` gotcha),
with `cache.enabled` and one switch per layer. A new module
`core/cache.py` holds layers 2-4 (one SQLite file, `data/cache.db`, separate
from `jarvis.db`, so clearing the cache never touches memory).

### Layer 1: spoken lines from disk

- A sentence's audio is kept once it has been spoken twice, and always for
  fixed lines written in code (the acknowledgements in `ACKS`, the
  confirmation question, "To be sure it's you, please say: yes, go ahead.",
  declines, start-up lines).
- Key: the exact text plus everything that changes the sound (voice name,
  rate, pitch, `voice.ai_filter`, `voice.sentence_gap_seconds`). A setting
  changed means a new key, never a wrong clip.
- Where: `Speaker.render` (`core/voice_out.py`) looks in the cache before
  `_render_raw`; files in `data/voice_cache/`. The clip that plays must not
  be a file the queue deletes after playing (check `keep` in `SpeechQueue`).
  The echo guard still gets each clip as now (`_tell_echo`).
- Size: at most `cache.voice_clips` (500) clips, least recently used go first.
- Gain: ~0.4 s sooner first word on ~12% of replies, and on every fixed line.

### Layer 2: recent results kept

- Lookup results kept for a while, per tool (`cache.fresh_minutes`):
  `get_weather` 15, `get_news` 15, `web_search` 10 (live prices and scores),
  `read_webpage` 60, `search_papers` 1440, `define_word` 43200. Key: the tool
  plus its arguments, tidied (case, spaces, default values filled in).
- One wrapper in `Brain._run_tool` (`core/brain.py`), before the handler: a
  fresh hit returns at once, prefixed with its age ("(Looked up 6 minutes
  ago.)") so the model can say so; errors and empty results are never kept.
- Background refresh while JARVIS runs: the home city's weather every 15
  minutes (its freshness); today's calendar every 10 minutes when Google is
  signed in (`get_calendar_events` is then added to the list at 10 minutes).
  Both are ordinary lookups the user makes most days; one request each per
  period.
- A change JARVIS makes clears what it changed: creating, updating or
  deleting a calendar event drops the cached calendar results at once, so
  "what's on today" never misses the meeting just added.
- Gain: the tool's own time on a repeat (weather ~1.5 s through the proxy,
  a web search 2-10 s).

### Layer 3: shortcuts for repeat lookups

- **Learning:** after each turn whose first model hop made exactly one call
  to a shortcut tool (`system_status`, `get_weather`, `get_news`,
  `check_claude_jobs`, `claude_usage`, `list_reminders`, `list_tasks`,
  `get_calendar_events`), record the tidied request, the tool and its
  arguments. The model's own choices are what's learned: no routing rules are
  written by hand.
- **Using:** when a new request matches a recorded one (same tidied words, or
  word overlap of at least `cache.shortcut_match`, 0.8) that led to the same
  tool and arguments at least twice, run that lookup at once (through layer
  2) and send its result with the request, in the user message the same way
  background notes go (`_think`, `content = ...`): "[Looked up just now
  because this request usually needs it: system_status → ...]". The model then
  answers in one round trip instead of two.
- **The places and topics must agree:** a match also needs the request's
  place and topic words to agree with the stored arguments, so "weather in
  Mumbai" never borrows a lookup recorded for Pune, and "news about cricket"
  never borrows "news about electric cars".
- **Never waits long:** a lookup not back within `cache.shortcut_wait_seconds`
  (0.8) is dropped from the request (its result still lands in layer 2 for
  when the model asks). A guessed lookup the model didn't need costs only its
  own time, capped the same way.
- **"One moment" at once:** today a tool turn's first sound is the cached
  "One moment", played when the model's first hop asks for the tool (~1.5 s
  after speech ends). A shortcut makes no tool call, so it would lose that
  and leave a silence until the answer. Instead the acknowledgement plays the
  moment a shortcut fires (right after speech ends): the first word comes
  ~1.5 s sooner than today and the answer ~1.5 s sooner too.
- The model still decides everything: it can ignore the result or call
  other tools. Only lookups, never actions.
- Gain: one whole Gemini round trip (~1.5 s on today's numbers, more on busy
  days) on battery, weather, news, job-status and calendar questions.

### Layer 4: checked answers

- **Kept:** a `solve_carefully` answer (the problem as the model wrote it
  for the tool, the answer, the model, the date), and the final reply of a
  turn that used `search_papers` (the question, the reply, the papers'
  links, the date).
- **Not kept:** replies built on `web_search` or `get_news`. Those tools
  are for current things (prices, scores, news), and the everyday model
  can't be trusted to treat a three-day-old answer as old: a stale price said
  as current is exactly anti-goal 1. Their results get layer 2's 10 and 15
  minutes and no more.
- **Used:**
  - `solve_carefully` with the same problem (the model's wording of it,
    tidied, and exactly the same numbers) answers from the store at once, as
    a `SpokenAnswer`, saying it was worked out earlier. Maths doesn't go
    stale.
  - A request similar to a stored paper search gets the stored answer
    attached for the model: "[An earlier answer to a similar question, from
    3 days ago, papers ...]". The model decides whether it applies and can
    search again. Answers older than `cache.answers_days` (7) are not
    attached.
- **Wrong answers leave:** a new tool, `drop_checked_answer`, for "that's
  wrong" or "forget that answer"; the model calls it, and the stored answer
  is deleted.
- Gain: a repeated hard problem in well under a second instead of 4-14 s, and
  the same checked answer each time.

### Layer 5: Google's prompt cache switched on

- The clock line leaves `PERSONA` and goes at the start of each user
  message, `[Now: Wednesday 17 December 2026, 03:12 PM]`, stored in history
  like the message (so the history stays an unchanged start too).
- Everything else in the system prompt stays: the week list changes once a
  day, the greeting, language and remembered facts rarely; each costs one
  uncached request when it changes.
- A test asserts `system_prompt()` is identical at two different minutes.
- Kept only if a bench of at least 30 requests per side, alternating and
  paced, shows first words no slower.

### Seeing it work

- The `[timing]` line adds what the cache did: `voice: cached`, `tool:
  get_weather cached 6 min`, `shortcut: system_status`, `checked answer`, and
  Google's cached tokens.
- `--setup` reports each layer's size and hit counts; `python jarvis.py
  --clear-cache` empties `data/cache.db` and `data/voice_cache/`.

## Constraints

- Latency: a cache miss adds microseconds; disk reads stay off the reply's
  path where they could add more (the index is in memory).
- Files written and reopened at once cost ~20 ms here (security software):
  clips are written once and read many times.
- Typed and spoken requests behave the same; text mode gets layers 2-5.
- Tools keep the project's conventions (plain functions, no raising,
  `path_is_allowed()` where a path is involved).
- One commit and push after the user has tested it.

## Testing

- `tests/test_skills.py`: clip keys change with every voice setting; a clip is
  kept on the second time; least recently used go first; results fresh, aged
  and expired; errors never kept; gated tools never cached; shortcut learning
  and the two-times rule; the 0.8 s cap; checked answers matched only with the
  same numbers; `drop_checked_answer`; `--clear-cache`.
- `tests/test_loop.py`: a shortcut's result reaches the first model request
  and the turn ends in one hop; a wrong shortcut and the model calls its own
  tool; a checked answer attached; the system prompt unchanged across minutes.
- Live bench (a throwaway script outside the repo, the real `Brain`, stubbed
  tools as in earlier phases): the user's real repeated requests and new ones,
  before and after, alternating, paced 5 s; then the user's own voice session
  with the `[timing]` lines.

## Calls made after the review (for the user to check)

1. Two clocks, not one: a layer must bring the answer sooner without
   delaying the first word.
2. A shortcut plays "One moment" at once, so shortcut turns sound as they do
   today, only sooner.
3. Answers built on live searches (`web_search`, `get_news`) are never kept
   beyond minutes; checked answers are maths and paper searches only.
4. A shortcut needs the places and topics to agree, not just most of the
   words.
5. JARVIS's own calendar changes clear the cached calendar at once.

## Left to the builder

The tidying rules for requests and arguments, the SQLite layout, how the
voice-clip index is kept in memory, the exact wording of the notes the model
sees (short, and tested against the real model once), the `--setup` lines.

## Measured gains to report after building

Per layer: how often it hit in a week of real use and the time saved per hit,
plus the bench results for layer 5.
