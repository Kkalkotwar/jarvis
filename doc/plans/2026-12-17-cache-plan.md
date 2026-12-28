# Phase 9: the cache — Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Five cache layers (spoken clips, recent lookup results, shortcuts for repeat lookups, checked answers, Google's prompt cache) that bring JARVIS's answer sooner without delaying its first word.

**Architecture:** One SQLite file (`data/cache.db`) behind a `Store` with a single writer thread; every layer keeps its index in memory and reads nothing from disk on the reply path except a clip file. Layer 1 lives in `core/voice_cache.py` and plugs into `Speaker.render`; layers 2-4 live in `core/cache.py` and plug into `Brain._run_tool`, `Brain._think` and `solve_carefully`; layer 5 moves the clock from `PERSONA` into each user message. `jarvis.py` builds the store and hands it out: a `Brain` or `Speaker` made without one behaves exactly as today, so every existing test is unaffected.

**Tech Stack:** Python 3, sqlite3, threading (no new dependency).

**Spec:** `doc/specs/2026-12-17-cache-design.md` (approved 17 Dec 2026). Read it first.

## Global Constraints

- Latency first: a cache miss costs microseconds; no SQLite read or write on the reply path (writes go through `Store.write`, which queues); any wait for a cache step is capped (`cache.shortcut_wait_seconds`, 0.8).
- Only lookups are cached or run ahead: never a tool in `safety.confirm_before`, never a tool missing from `cache.fresh_minutes` (layer 2) or `SHORTCUT_TOOLS` (layer 3). The confirmation gate is untouched.
- Every kept result says its age to the model; live readings (`system_status`, screen, files) are never stored.
- No new dependency. Tools are plain functions that return a sentence and never raise. Nothing spoken contains markdown.
- Settings live in a new top-level `cache:` section of `config.yaml`, placed between the `web:` block and `safety:`, at column 0 (the `greetings:` gotcha).
- Tests never touch `data/cache.db` or `data/voice_cache/`: they build a `Store` on a temp path.
- No commit per task. The user commits and pushes the phase after testing it; before that, check line endings (`git ls-files --eol`: the repo is LF).
- Run `python tests/test_cache.py` (new, seconds), `python tests/test_loop.py` (seconds) and `python tests/test_skills.py` (minutes; its real-time voice turns sometimes fail on a busy machine: rerun before suspecting a change).

## Review Focus

1. **A cached clip gone from disk** (cleared, evicted, OneDrive) when its sentence comes up: the sentence is rendered fresh, never silent. Test in Task 2.
2. **`cache.db` that can't be opened or written** (corrupt, locked by a second JARVIS such as a `--say` while voice mode runs, a read-only synced folder): JARVIS starts and replies as without the cache; a failed write is dropped and counted, never raised. Test in Task 1.
3. **Model arguments in other shapes** (`1.0` for `1`, `" Pune "` for `"pune"`, a default left out, an odd type): the same key, never an exception. Test in Task 1.
4. **The user cuts in mid-turn:** nothing learned, no partial answer kept, no shortcut forgotten. Tests in Tasks 5 and 6.
5. **Requests with no content words** ("Jarvis?", "Okay.") never match a stored shortcut or answer; Devanagari words count as words. Tests in Tasks 1 and 5.

---

### Task 1: The store, the helpers and the settings

**Files:**

- Create: `core/cache.py`
- Create: `tests/test_cache.py` (script style like `tests/test_skills.py`: the same google-genai stub header, the same `check(label, fn)` helper, `ALL GREEN` / `FAILURES` at the end)
- Modify: `config.yaml` (new `cache:` section)

**Interfaces:**

- Produces, in `core/cache.py`:
  - `class Store(path: Path)`: `.ok: bool` (False when the file couldn't be opened; every call is then a no-op); `.rows(sql: str, params=()) -> list[tuple]` (load time only); `.write(sql: str, params=()) -> None` (queued to one daemon writer thread; errors counted in `.failed: int`, never raised); `.bump(stat: str) -> None` (a queued upsert into `stats(name, hits, since)`: every layer's hit counts, for `--setup` and the week's report); `.flush(timeout: float = 2.0) -> bool`; `.close() -> None`.
  - `open_store(cfg) -> Store | None`: None when `cache.enabled` is false or the store isn't ok (prints one line why).
  - `STOP_WORDS: frozenset[str]`; `content_words(text: str, name: str = "jarvis") -> frozenset[str]`; `overlap(a: frozenset, b: frozenset) -> float`; `numbers(text: str) -> tuple[str, ...]`; `args_key(name: str, args: dict, handler=None) -> str`; `looks_failed(result) -> bool`; `age_words(seconds: float) -> str`; `clear(data_dir: Path) -> str`.

- [ ] **Step 1: Write the failing tests** in `tests/test_cache.py`, section `=== store and helpers ===`:

```python
check("store writes on its own thread and reads back", ...)
    # Store(tmp/"c.db"); write CREATE TABLE t(a) and INSERT 1; flush(); rows("SELECT a FROM t") == [(1,)]
check("a store that can't open is off, never raises", ...)
    # a file of random bytes, and a path whose parent is a file: .ok is False,
    # write() and rows() return quietly (rows -> []), flush() -> True
check("a write that fails is counted, never raised", ...)
    # on a good store: write("INSERT INTO missing VALUES (1)"); flush(); .failed == 1; a later write still lands
check("hits counted per layer", ...)                # bump("voice") twice, flush: rows("SELECT hits FROM stats WHERE name='voice'") == [(2,)]
check("content words", lambda: _assert(
    content_words("What's the weather in Pune, Jarvis?") == {"weather", "pune"}
    and content_words("Jarvis?") == frozenset() and content_words("") == frozenset()
    and content_words("Pune's weather") == {"pune", "weather"}
    and content_words("मौसम कैसा है") != frozenset(), ...))
check("overlap of an empty set is 0", lambda: _assert(
    overlap(frozenset(), frozenset()) == 0.0 and overlap(frozenset({"a"}), frozenset()) == 0.0
    and overlap(frozenset({"a", "b"}), frozenset({"a", "b"})) == 1.0, ...))
check("numbers", lambda: _assert(
    numbers("Tile a 2x10 board: 1,255 ways, 3.50 kg, -4") == ("2", "10", "1255", "3.5", "-4"), ...))
check("argument keys: case, spaces, defaults, 1.0 and 1", ...)
    # def h(location: str = "", days_ahead: int = 1): ...
    # args_key("w", {"location": " Pune "}, h) == args_key("w", {"location": "pune", "days_ahead": 1.0}, h)
    # args_key("w", {}, h) == args_key("w", {"location": ""}, h)
    # args_key("w", {...}, h) != args_key("x", {...}, h)
    # args_key("w", {"location": object()}, h) is a str (no raise)
check("failed results", ...)
    # True: "", None, "ERROR running x", "Couldn't get the weather (a; b).",
    #   "Nothing found for 'x'", "No papers found for 'x' (y).",
    #   "No dictionary entry found for 'x'.", "[Only Wikipedia answered: ...]",
    #   anything containing "--google-signin"
    # False: "Pune: 24 degrees, clear.", "Nothing on the calendar for the next 1 day(s)."
check("ages in words", lambda: _assert(
    [age_words(s) for s in (10, 61, 360, 7200, 3 * 86400)]
    == ["just now", "1 minute ago", "6 minutes ago", "2 hours ago", "3 days ago"], ...))
check("clear empties the cache, never memory", ...)
    # tmp data dir with cache.db, cache.db-wal, voice_cache/a.wav, jarvis.db:
    # clear(tmp) removes the first three, keeps jarvis.db, returns a sentence naming the clip count
```

- [ ] **Step 2: Run it and see it fail**

Run: `python tests/test_cache.py`
Expected: `ModuleNotFoundError: No module named 'core.cache'`

- [ ] **Step 3: Implement `core/cache.py`'s store and helpers, and the settings**

  - `Store`: one `sqlite3` connection, `check_same_thread=False`, guarded by a lock; `PRAGMA journal_mode=WAL`; `.ok` False on any error opening it or running `PRAGMA quick_check` once. The writer thread drains a `queue.Queue` and commits once per drained batch.
  - `content_words`: lower case, `’` to `'`, tokens `re.findall(r"\w+(?:'\w+)?", ...)` (Unicode, so Devanagari counts), a trailing `'s` removed, then `STOP_WORDS` and the assistant's name dropped. `STOP_WORDS` holds articles, pronouns, question words, auxiliaries and fillers (a, an, the, is, are, am, was, what, what's, whats, how, how's, hows, my, me, i, you, your, can, could, would, will, please, tell, hey, okay, ok, so, now, right, currently, like, at, in, on, of, for, about, to, do, does, there, any, it, its, it's, be, going, give, check, show, let, us, just, again, and, or, with, from); never place, topic or time words ("today", "tomorrow" stay).
  - `overlap`: Jaccard, 0.0 when either set is empty.
  - `numbers`: `-?\d+(?:[.,]\d+)*`, thousands commas removed, trailing decimal zeros removed.
  - `args_key`: defaults filled from `inspect.signature(handler)` when given (any error: skip filling); strings stripped, spaces collapsed, lower case; floats with an integer value become ints; anything else `str()`; `json.dumps([name, args], sort_keys=True, default=str)`.
  - `looks_failed`: the True cases above, by prefix (case-insensitive) or the sign-in marker.
  - `clear`: removes `cache.db`, `cache.db-wal`, `cache.db-shm` and the files in `voice_cache/`; errors (a file in use) are reported in the sentence, not raised.
  - `config.yaml`, after the `web:` block:

```yaml
cache:
  # Phase 9 (doc/specs/2026-12-17-cache-design.md). Lookups only; anything
  # in safety.confirm_before is never cached. python jarvis.py --clear-cache empties it.
  enabled: true
  voice: true                  # layer 1: sentences said twice, and fixed lines, from disk
  voice_clips: 500
  results: true                # layer 2: recent lookup results, minutes per tool
  fresh_minutes:
    get_weather: 15
    get_news: 15
    web_search: 10
    read_webpage: 60
    search_papers: 1440
    define_word: 43200
    get_calendar_events: 10
  refresh: true                # home weather and today's calendar kept fresh
  shortcuts: true              # layer 3: repeat lookups run before the model asks
  shortcut_match: 0.8
  shortcut_wait_seconds: 0.8
  answers: true                # layer 4: checked maths answers, paper searches
  answers_days: 7
  papers_match: 0.6
  clock_in_message: true       # layer 5: the time rides in the message (Google's cache)
```

- [ ] **Step 4: Run it and see it pass**

Run: `python tests/test_cache.py`
Expected: every check PASS, `ALL GREEN`

---

### Task 2: Layer 1, spoken lines from disk

**Files:**

- Create: `core/voice_cache.py`
- Modify: `core/voice_out.py` (`Speaker.__init__`, `render`, `_made_it`, the Kokoro and system branches of `_render_raw`, `say`; `SpeechQueue._render_loop`)
- Test: `tests/test_cache.py`, section `=== voice clips ===`

**Interfaces:**

- Consumes: `Store` (Task 1).
- Produces:
  - `class VoiceClips(store: Store, folder: Path, max_clips: int = 500)`: `.clock = time.time`; `.key(text: str, voice: str, rate: str, pitch: str, fx: float, gap: float) -> str`; `.get(key) -> Path | None` (None and the entry dropped when the file is gone); `.wants(key, pin: bool = False) -> Path | None` (the base path, no suffix, inside `folder` to render into when the clip should be kept now: pinned, or seen once before; otherwise counts this sighting and returns None); `.add(key, path: Path) -> None`; `.owns(path: Path) -> bool`; `.hits: int`; `.size() -> int`. Tables `clips(key, file, last_used, uses)` and `seen(key, count, last)` (at most 5,000 rows, least recent dropped).
  - `Speaker.clips: VoiceClips | None` (None by default: set by `jarvis.py`); `Speaker.render(text: str, base: Path, pin: bool = False) -> Path`; `Speaker.keeps(path: Path) -> bool`; `Speaker.say(text: str, pin: bool = False)`.

- [ ] **Step 1: Write the failing tests**

```python
check("a clip's key changes with every sound setting", ...)
    # key(...) differs when any one of voice, rate, pitch, fx, gap changes; equal for equal inputs
check("kept the second time, played from disk the third", ...)
    # spk = Speaker(cfg); spk.clips = VoiceClips(Store(tmp/"v.db"), tmp/"clips")
    # spk._render_raw = fake: writes bytes to base.with_suffix(".wav"), calls
    #   spk._made_it(spk.voice_chain(text)[0], [], "live"), returns (path, True)
    # three renders of "Done, Sir." -> fake called twice; the third path is inside
    #   tmp/"clips", spk.keeps(third) is True, spk.keeps(first) is False, clips.hits == 1
check("a fixed line is kept the first time", ...)        # render(..., pin=True) then render again: fake called once
check("a backup voice's clip is never kept", ...)
    # fake reports "en-GB-ThomasNeural" (chain[0] is Ryan), and another reports route "system":
    # neither is kept; a later render calls the fake again
check("least recently used go first, never one just played", ...)
    # max_clips=3, four adds with clock set back 1 h for the first three: the oldest
    # file is deleted; with that one's last_used within 120 s, the next oldest goes instead
check("a clip gone from disk is made again", ...)        # unlink the kept file: get() -> None, render calls the fake, sentence returned
check("the queue never deletes a kept clip", ...)
    # _FakeSpeaker with keeps=lambda p: p.name.startswith("kept"): after the queue plays
    # "kept.wav" and "tmp.wav", only "tmp.wav" is gone
check("say() never deletes a kept clip", ...)          # play_file and _ensure_mixer patched; the kept file still exists
check("the index survives a restart", ...)              # store.flush(); a new VoiceClips on the same store and folder: get(key) is the file
```

- [ ] **Step 2: Run them and see them fail**

Run: `python tests/test_cache.py`
Expected: FAIL, `No module named 'core.voice_cache'`

- [ ] **Step 3: Implement**
  - `_made_it` and the Kokoro / system branches also record what made the clip in a `threading.local` (`self._made`: `.voice`, `.route`), because renders run on several threads; `render` clears it before `_render_raw` and reads it after.
  - `render(text, base, pin=False)`: with no `clips`, exactly today's body. Otherwise `key = clips.key(text, voice_chain(text)[0], rate, pitch, fx, gap)`; a hit returns the file (`last_route = "cache"`); else `target = clips.wants(key, pin)` and the clip is rendered into `target` (or `base` when None); it's registered with `clips.add` only when `_made.route` is `"live"` or `"edge"` and `_made.voice` is the key's voice; anything else made into the folder is an ordinary clip, deleted after playing.
  - `keeps(path)`: `clips is not None and clips.owns(path)`. `SpeechQueue._render_loop` sets `keep` from `getattr(self.speaker, "keeps", None)` (fakes without it keep nothing); `Speaker.say` skips the unlink for a kept clip.
  - The index is in memory; `add`, `get` and `wants` write through `Store.write`; each hit also calls `store.bump("voice")`. At load, entries whose file is missing are dropped, and files in the folder with no entry are deleted on a background thread.

- [ ] **Step 4: Run them and see them pass**

Run: `python tests/test_cache.py`, then the voice sections of `python tests/test_skills.py`
Expected: `ALL GREEN` in both (Speaker tests there have `clips` None: unchanged)

---

### Task 3: Layer 5, the clock rides in the message

**Files:**

- Modify: `core/brain.py` (`PERSONA`, `system_prompt`, `_think`, `_call_model`, `retract_last_turn`)
- Test: `tests/test_loop.py`, new section `=== 21. the clock rides in the message ===`

**Interfaces:**

- Produces:
  - `Brain._user_content(user_text: str, notes: list[str], extras: list[str]) -> str`: `"[Now: Wednesday 17 December 2026, 03:12 PM]\n"` (when the clock is in the message), then `"[Background updates since the user last spoke: ...]\n\n"` when there are notes, then each extra followed by `"\n\n"`, then `user_text`. Tasks 5 and 6 pass their notes as `extras`.
  - User messages in `Brain.messages` gain `"said": user_text` and `"notes": notes`.
  - `self.timing["cached_tokens"]`: Google's `cached_content_token_count` on the turn's first model call, or None.
  - The clock is in the message when `cache.enabled` and `cache.clock_in_message` are both true; otherwise `PERSONA` keeps it as today.

- [ ] **Step 1: Write the failing tests**

```python
# brain_mod.datetime replaced by a datetime subclass whose now() returns a set time
prompt_1001 = (set 10:01) b.system_prompt(); prompt_1002 = (set 10:02) b.system_prompt()
assert prompt_1001 == prompt_1002 and "10:01" not in prompt_1001
SCRIPT[:] = [FakeResponse([text_part("Ten past.")])]; b.think("what time is it")
sent = CALLS[-1]["contents"][-1].parts[0].text
assert sent.startswith("[Now: ") and "10:02 AM" in sent and sent.endswith("what time is it")
assert "10:02" not in CALLS[-1]["config"].system_instruction
# switch off: cfg._raw["cache"]["clock_in_message"] = False -> the time is in the system prompt again
# a cut-off turn with a note: retract_last_turn() == the user's words alone, the note re-queued
# usage: a FakeResponse with usage_metadata=Attr(cached_content_token_count=9914) -> b.timing["cached_tokens"] == 9914
```

- [ ] **Step 2: Run and see it fail**

Run: `python tests/test_loop.py`
Expected: section 21 fails on the first assert (the prompts differ by the minute)

- [ ] **Step 3: Implement**
  - `PERSONA`'s line `- Local time: {now} (current to the minute; ...)` becomes `- {clock_rule}`. With the clock in the message: `Local time: at the start of each of {user}'s messages, as [Now: ...]; answer time and date questions from the newest one.` Otherwise today's wording with the time.
  - `_think` builds the message with `_user_content`. `retract_last_turn` returns `m["said"]` and re-queues `m["notes"]` when the message has them; the old content parsing stays for messages without.
  - `_call_model` reads `usage_metadata` from the response (`generate`) or the last chunk that has one (`stream`), with `getattr` defaults (the fakes have none).

- [ ] **Step 4: Run and see it pass**

Run: `python tests/test_loop.py`, then `python tests/test_skills.py`
Expected: `ALL GREEN` in both (the "background note prepended" check still holds: the content contains the note and ends with the request)

---

### Task 4: Layer 2, recent results kept

**Files:**

- Modify: `core/cache.py` (new `class Cache`), `core/brain.py` (`__init__`, `_run_tool`, `think`), `skills/registry.py` (`self.cache = None`)
- Test: `tests/test_cache.py` section `=== recent results ===`; `tests/test_loop.py` section `=== 22. lookups kept for minutes ===`

**Interfaces:**

- Consumes: `Store`, `args_key`, `looks_failed`, `age_words` (Task 1).
- Produces:
  - `class Cache(cfg, store: Store)`: `.clock = time.time`; `.turn: dict` (`{"tools": [], "shortcut": None, "answer": None}`), `.start_turn() -> None`; `.fresh_minutes(name: str) -> float` (0: not cached); `.recent(name: str, args: dict, handler) -> tuple[str, float] | None` (result, age in seconds); `.keep(name: str, args: dict, handler, result) -> None`; `.forget_tool(name: str) -> None`; `.count(stat: str) -> None` (adds to `.stats: dict[str, int]` and calls `store.bump`); `.refresh_once(registry) -> list[str]`; `.start_refresh(registry, running: Callable[[], bool]) -> threading.Thread`. Table `results(key, tool, result, at)`, expired rows dropped at load.
  - `INVALIDATES = {"create_calendar_event": ("get_calendar_events",), "update_calendar_event": ("get_calendar_events",), "delete_calendar_event": ("get_calendar_events",)}`.
  - `Brain(cfg, registry, memory, confirm_fn=None, verbose=True, cache=None)`; `registry.cache` is set to it; `self.timing["cache"]` is `cache.turn` after each turn.

- [ ] **Step 1: Write the failing tests**

```python
# test_cache.py
check("kept, fresh, then expired", ...)
    # keep("get_weather", {"location": "Pune"}, h, "Pune: 24 degrees.") -> recent(...) == (result, ~0)
    # clock + 14 min -> still there; clock + 16 min -> None
check("failures and unlisted tools are never kept", ...)   # a "Couldn't ..." result; system_status
check("kept results survive a restart", ...)               # flush, new Cache on the store: recent() still answers
check("forget_tool drops every key of that tool", ...)
check("the home city is the same lookup as no place", ...)
    # user.location "Pune, India": keep with {"location": "Pune"} -> recent with {"location": ""} answers, and with "pune, india"; "Mumbai" doesn't
check("refresh: home weather and today's calendar", ...)
    # a fake registry with counting get_weather / get_calendar_events handlers:
    # refresh_once runs both when missing, neither when fresh, again within
    # 1 minute of expiry; skips tools not registered; a not-signed-in calendar result isn't kept
# test_loop.py, Brain(..., cache=Cache(cfg, Store(tmp))), get_weather's handler a counting stub
two turns, each FakeResponse call_part("get_weather", {"location": "Pune"}) then text
assert stub.calls == 1
assert CALLS[-1]["contents"][-1].parts[0].function_response["response"]["result"].startswith("(Looked up just now.)")
assert b.timing["cache"]["tools"][0][0] == "get_weather"
# create_calendar_event (stub, success) in a turn -> cache.recent("get_calendar_events", ...) is None
# delete_file added to fresh_minutes in a test cfg, confirm says no -> DECLINED, store untouched
```

- [ ] **Step 2: Run and see them fail**

Run: `python tests/test_cache.py && python tests/test_loop.py`
Expected: `ImportError: cannot import name 'Cache'`

- [ ] **Step 3: Implement**
  - `_run_tool`: after the confirmation gate and only for tools not gated, `recent` first: a hit returns `f"(Looked up {age_words(age)}.) {result}"` and appends `(name, age)` to `cache.turn["tools"]`; otherwise the handler runs and its string result goes to `keep`. After a successful run of a tool in `INVALIDATES`, `forget_tool` for each listed tool. `SpokenAnswer` and dict results: dicts are JSON-encoded first, as today, then kept; `SpokenAnswer`s are never kept here.
  - `think` calls `cache.start_turn()` at the start and sets `timing["cache"]` in its `finally`.
  - A `get_weather` location naming the home city (`user.location`, or its part before the first comma, tidied) is keyed as the blank location: the handler answers both the same way, and it's the key the background refresh keeps fresh.
  - `refresh_once`: `get_weather(location="")` and `get_calendar_events(days_ahead=1, query="")`, each only if registered, not gated, and missing or within 1 minute of expiry. `start_refresh` runs it every 60 s on a daemon thread while `running()` is true; errors are swallowed.

- [ ] **Step 4: Run and see them pass**

Run: `python tests/test_cache.py && python tests/test_loop.py`
Expected: `ALL GREEN` in both

---

### Task 5: Layer 3, shortcuts for repeat lookups

**Files:**

- Modify: `core/cache.py` (shortcuts), `core/brain.py` (`_think`)
- Test: `tests/test_cache.py` section `=== shortcuts ===`; `tests/test_loop.py` section `=== 23. shortcuts ===`

**Interfaces:**

- Consumes: `content_words`, `overlap`, `args_key` (Task 1); `Cache` (Task 4); `_user_content` extras (Task 3).
- Produces:
  - `SHORTCUT_TOOLS = frozenset({"system_status", "get_weather", "get_news", "check_claude_jobs", "claude_usage", "list_reminders", "list_tasks", "get_calendar_events"})`; `PLACE_ARGS = {"get_weather": "location", "get_news": "topic", "get_calendar_events": "query"}`.
  - `Cache.learn(request: str, name: str, args: dict) -> None`; `Cache.shortcut_for(request: str, usable: Callable[[str], bool]) -> tuple[str, dict] | None`; `Cache.forget_shortcut(request: str) -> None`. Table `shortcuts(words, tool, args, count, last)`, at most 2,000 rows.
  - `cache.turn["shortcut"] = {"tool": str, "seconds": float, "used": bool}`.

The matching rule (decided here, from the spec's "places and topics must agree"): a stored request matches when its content words equal the new request's; for tools not in `PLACE_ARGS` also when `overlap >= cache.shortcut_match`. Tools with a place or topic match only on equal content words, so "weather in Mumbai" never borrows Pune's lookup however long the sentence. Among matches, the (tool, args) recorded at least twice with the highest count wins, then the most recent.

- [ ] **Step 1: Write the failing tests**

```python
check("learned twice before it's used", ...)
    # learn("what's my battery at", "system_status", {}) once -> shortcut_for(...) is None; twice -> ("system_status", {})
check("near wording, same lookup", ...)
    # learned twice: "how much battery do I have left"; "how much battery have I got left" matches (overlap 0.8)
check("places and topics must agree", ...)
    # weather in Pune learned twice: "what's the weather like in Pune" matches,
    #   "what's the weather in Mumbai" doesn't; news about electric cars: "news about cricket" doesn't
check("nothing to go on, nothing matched", ...)        # "Jarvis?" and "Okay." -> None
check("a tool that can't run now isn't offered", ...)  # usable=lambda n: False -> None
check("forget_shortcut", ...)
# test_loop.py
learned twice: "what's my battery at" -> system_status; its handler a stub returning {"battery": {"percent": 81}}
order = []; on_tool appends "ack" when called; the fake model appends "model" when asked
SCRIPT[:] = [FakeResponse([text_part("Eighty-one percent.")])]
b.think("What's my battery at?", on_tool=..., on_tool_done=...)
assert order[:2] == ["ack", "model"] and model calls this turn == 1
assert "[Looked up just now" in sent and "81" in sent
# slow: the stub sleeps 1.5 s, wait 0.8 -> the model is asked within 1.0 s, no "[Looked up" in sent,
#   timing["cache"]["shortcut"]["used"] is False
# wrong: the model's first hop calls get_weather anyway -> the turn completes, shortcut_for(...) is None after
# learning: two turns where the model's first hop is call_part("system_status", {}) -> the third turn attaches it
# a turn cancelled mid-stream (cut_in) learns nothing and forgets nothing
```

- [ ] **Step 2: Run and see them fail**

Run: `python tests/test_cache.py && python tests/test_loop.py`
Expected: `AttributeError: 'Cache' object has no attribute 'learn'`

- [ ] **Step 3: Implement**
  - In `_think`, before the first model call, when `cache.shortcuts` is on: `shortcut_for(user_text, usable)`, where `usable` means registered and not gated. On a match: print `   [shortcut] name(args)`, call `on_tool(name, args)` (this plays "One moment" at once and shows the HUD spinner), run `self._run_tool(name, args)` on a daemon thread (so a slow one still lands in layer 2), wait up to `cache.shortcut_wait_seconds`, then call `on_tool_done(name, seconds)`. A result that's back and not `looks_failed` becomes the extra `[Looked up just now, because this request usually needs it: {name} returned: {result[:2000]}]`.
  - After the first hop, unless the turn was cancelled: with no shortcut attached, one call to a `SHORTCUT_TOOLS` tool is learned; with one attached, a call to any `SHORTCUT_TOOLS` tool is a miss (`forget_shortcut`, `count("shortcut_miss")`), and no tool call is a hit (`count("shortcuts")`).

- [ ] **Step 4: Run and see them pass**

Run: `python tests/test_cache.py && python tests/test_loop.py`
Expected: `ALL GREEN` in both

---

### Task 6: Layer 4, checked answers

**Files:**

- Modify: `core/cache.py` (answers), `skills/reasoning.py` (`solve_carefully`), `core/brain.py` (`__init__`: the new tool; `_think`: paper answers)
- Test: `tests/test_cache.py` section `=== checked answers ===`; `tests/test_loop.py` section `=== 24. checked answers ===`; `tests/test_skills.py` (a `check` line for the new tool)

**Interfaces:**

- Consumes: `content_words`, `overlap`, `numbers`, `age_words` (Task 1); `Cache` (Task 4); `_user_content` extras (Task 3).
- Produces:
  - `Cache.answer_for(problem: str, mode: str) -> str | None` (mode `"spoken"` or `"written"`: a match needs the same mode, exactly the same `numbers()`, and `overlap >= cache.shortcut_match` of content words); `Cache.keep_answer(problem: str, mode: str, answer: str, model: str = "") -> None`.
  - `Cache.papers_for(request: str) -> dict | None` (`{"reply": str, "links": list[str], "age": float}`, only answers at most `cache.answers_days` old, `overlap >= cache.papers_match`); `Cache.keep_papers(request: str, reply: str, links: list[str]) -> None`.
  - `Cache.drop_answer(problem: str = "") -> str`: blank drops the answer last given or kept (either kind); otherwise the best match; returns a sentence, also when nothing matched.
  - Table `answers(id, kind, question, words, numbers, mode, answer, links, model, at, last_used)`, at most 500, least recently used dropped.
  - Tool `drop_checked_answer(problem: str = "")`, registered by `Brain.__init__` only when it has a cache and `cache.answers` is on. Description, for the model: for when Sir says a stored worked answer was wrong, or asks to forget it; blank means the last one.
  - `EARLIER = "I worked this one out earlier. "` in `skills/reasoning.py`.

- [ ] **Step 1: Write the failing tests**

```python
check("a worked answer, matched only with the same numbers", ...)
    # keep_answer("Count tilings of a 2x10 board with dominoes and L-trominoes", "spoken", "1,255 ways. ...")
    # answer_for("count the tilings of a 2 x 10 board with dominoes and L trominoes", "spoken") is the answer
    # answer_for(... "2x12" ..., "spoken") is None; answer_for(same, "written") is None
check("paper answers attached for a week", ...)        # keep_papers; papers_for(similar) is a dict; clock + 8 days -> None
check("wrong answers leave", ...)                      # drop_answer("") drops the last; drop_answer("tiling") the match; then the "nothing matched" sentence
check("solve_carefully answers from the store", ...)
    # a fake reg (cfg, speak collecting text, cancelled=lambda: False, cache) and a fake llm streaming "Seven."
    # first call: llm used, answer kept; second call: an llm that raises if called,
    # result is a SpokenAnswer starting EARLIER, speak got EARLIER + "Seven.", cache.turn["answer"] == "maths"
check("a cut-off or broken answer is never kept", ...) # cancelled mid-stream; "(The connection dropped before the end.)"
# test_loop.py: a turn calling a search_papers stub (result with two https links) then text -> kept;
#   a similar request's first model request contains "[An earlier answer to a similar question"
#   and both links; the model then calls drop_checked_answer -> papers_for(...) is None
# test_skills.py: check("drop_checked_answer tool", ...) on a Brain built with a temp cache
```

- [ ] **Step 2: Run and see them fail**

Run: `python tests/test_cache.py`
Expected: `AttributeError: 'Cache' object has no attribute 'keep_answer'`

- [ ] **Step 3: Implement**
  - `solve_carefully`: `cache = getattr(reg, "cache", None)`; with `cache.answers` on, a hit is spoken through `reg.speak(EARLIER + answer)` and returned as `SpokenAnswer(EARLIER + answer, spoken)`; a fresh answer is kept only when it's complete (no exception, not cancelled, not the "connection dropped" ending), with the model name from the stream.
  - `_think`: before the first model call, `papers_for(user_text)` becomes the extra `[An earlier answer to a similar question, from {age}: {reply} Papers: {links}. Use it if it answers this; search again if it doesn't.]` and sets `cache.turn["answer"] = "papers"`. After a turn that ran `search_papers`, wasn't cancelled and has a reply: `keep_papers(user_text, final_text, links)`, the links being the first five `https?://\S+` in that turn's `search_papers` results.

- [ ] **Step 4: Run and see them pass**

Run: `python tests/test_cache.py && python tests/test_loop.py && python tests/test_skills.py`
Expected: `ALL GREEN` in all three

---

### Task 7: Wiring, the [timing] line, --setup and --clear-cache

**Files:**

- Modify: `jarvis.py` (`Jarvis.__init__`, `say`, `_speak_interruptibly`, `_prepare_acks`, `confirm` and the "to be sure" question, the start-up greeting, `start`, shutdown, `_print_timing`, `preflight`, `main`), `core/cache.py` (`cache_note`, `report`)
- Test: `tests/test_cache.py` section `=== reporting ===`

**Interfaces:**

- Consumes: everything above.
- Produces: `cache_note(turn: dict | None, voice_hits: int, cached_tokens: int | None) -> str`; `report(cfg) -> list[str]`; `Jarvis.say(text: str, pin: bool = False)`; `--clear-cache`.

- [ ] **Step 1: Write the failing tests**

```python
check("the timing line says what the cache did", lambda: _assert(
    cache_note({"tools": [("get_weather", 360)], "shortcut": {"tool": "system_status", "seconds": 0.4, "used": True},
                "answer": "maths"}, 2, 9914)
    == "cache: voice 2 · get_weather 6 min old · shortcut system_status 0.4s · checked answer · Google cached 9,914 tokens", ...))
check("nothing cached, nothing said", lambda: _assert(cache_note(None, 0, None) == "", ...))
check("a slow shortcut is named as such", ...)        # used False -> "shortcut system_status too slow (0.8s)"
check("--setup's report", ...)                       # a temp store with one row per layer and stats: one line per layer, sizes and hits
```

- [ ] **Step 2: Run and see them fail**

Run: `python tests/test_cache.py`
Expected: `ImportError: cannot import name 'cache_note'`

- [ ] **Step 3: Implement**
  - `Jarvis.__init__`: `store = cache.open_store(cfg)`; with a store, `self.cache = Cache(cfg, store)` (layers 2-4 by their switches) and, in voice mode with `cache.voice` on, `speaker.clips = VoiceClips(store, cfg.data_dir / "voice_cache", cfg voice_clips)`; `Brain(..., cache=self.cache)`.
  - Fixed lines kept from their first time (`pin=True`): the acknowledgements in `_prepare_acks` (`speaker.render(text, base, pin=True)`; their files are then the cache's, so they load instantly at the next start), "Sorry, was that a yes or a no?", "I didn't catch a yes, so I'll leave it.", "To be sure it's you, please say: yes, go ahead.", and the start-up line. `say(text, pin)` passes it to `speaker.say` and `_speak_interruptibly`. The confirmation question itself names the action, so it isn't pinned (the said-twice rule still applies).
  - `start()`: `self.cache.start_refresh(self.registry, lambda: self.running)` when `cache.refresh` is on. Shutdown: `store.flush()` then `store.close()`.
  - `_print_timing`: `cache_note(t.get("cache"), the speaker's clip hits since the turn began, t.get("cached_tokens"))` appended when not empty.
  - `--clear-cache`: prints `cache.clear(cfg.data_dir)` and exits before anything opens the store. `preflight`: `_check_cache(cfg)` prints `report(cfg)`.

- [ ] **Step 4: Run and see them pass, then check the commands**

Run: `python tests/test_cache.py`, then `python jarvis.py --setup`, then `python jarvis.py --say "what's the weather"` twice
Expected: `ALL GREEN`; `--setup` shows a cache line per layer; the second `--say` prints a `[timing]` line with `get_weather ... old`

---

### Task 8: Measure, decide, document

**Files:**

- Create (outside the repo, in the scratchpad): the bench script
- Modify: `CLAUDE.md`, possibly `config.yaml` (`cache.clock_in_message`)

- [ ] **Step 1: The live bench.** A throwaway script drives the real `Brain` with `on_text` (as voice mode does), a `confirm_fn` that declines, and every tool stubbed except the lookups under test. Paced 5 s, alternating: (a) layer 5, at least 30 requests with the clock in the message and 30 without, first-text medians and cached tokens; (b) shortcut turns against the same requests with shortcuts off, first text and total.
  Expected: layer 5 no slower at the median, or `cache.clock_in_message` is set to false and the numbers say why; shortcut turns' answers about one round trip sooner.
- [ ] **Step 2: The notes against the real model.** Ten shortcut turns and five earlier-answer turns: the model answers from the attached result without calling the tool again in at least 9 of 10, and treats the earlier answer as a starting point. If it doesn't, tune the wording (Tasks 5 and 6) and rerun.
- [ ] **Step 3: CLAUDE.md.** The status line (Phase 9), the architecture sketch (`core/cache.py`, `core/voice_cache.py`), rows for both new files and the changed rows (`core/brain.py`, `core/voice_out.py`, `skills/reasoning.py`, `jarvis.py`, `skills/registry.py`), Testing (`tests/test_cache.py`), the measured numbers as gotchas, and the phase under "Where to take it next".
- [ ] **Step 4: Everything green.**

Run: `python tests/test_cache.py && python tests/test_loop.py && python tests/test_skills.py`
Expected: `ALL GREEN` three times

- [ ] **Step 5: Hand over.** `git ls-files --eol` on the changed files shows LF; nothing committed. The user tests in voice mode (`python jarvis.py`, repeat requests: battery, weather, a solved problem, a paper search) and reads the `[timing]` lines; they commit and push the phase.
