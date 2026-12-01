# CLAUDE.md — JARVIS

Context for Claude Code working on this repo. Read this before touching anything.

---

## What this is

A voice-driven personal assistant for Vaishnavi's laptop, modelled on JARVIS
from the Iron Man films. It listens for a wake word, transcribes locally,
sends the text to Gemini with a set of tools attached, executes whatever
tools the model picks, and speaks the answer back.

It is **not** a chatbot with a voice bolted on. The whole point is that it
takes real actions on a real machine — opens apps, edits files, reads the
screen, controls the house. Design decisions should keep favouring *doing*
over *describing*.

**Status:** v1 complete and tested. Voice loop, brain, memory and 41 tools all
work. Heavy builds (detailed 3D scenes, apps, multi-file code) are handed off
to Claude Code running on the user's Claude Pro plan — see
`skills/claude_code.py`. Google and smart-home skills are written but ship disabled until the
user does their one-time auth.

---

## Run it

```bash
pip install -r requirements.txt
cp .env.example .env          # then paste in your Gemini API key
python jarvis.py --setup      # preflight: packages, key, mic, skills
python jarvis.py --text       # text mode — use this for development
python jarvis.py              # voice mode
python jarvis.py --say "..."  # one-shot, useful for scripted testing
```

The brain needs a free Gemini API key (aistudio.google.com → Get API key,
no card needed) in `GEMINI_API_KEY`. The wake word (openWakeWord) runs
fully locally, no key needed. `.env` is also used for optional extras
(Home Assistant token, ElevenLabs).

**Develop in `--text` mode.** It skips the whole audio stack, so you get a
two-second feedback loop instead of fighting microphones. Only switch to voice
mode when you're specifically changing voice code.

---

## Architecture

```
        you speak
            │
    ┌───────▼────────┐
    │ core/voice_in  │  openWakeWord ('hey Jarvis') ─► faster-whisper STT
    └───────┬────────┘  (both run locally, nothing uploaded)
            │ text
    ┌───────▼────────┐
    │  core/brain    │  Gemini + tool-calling loop, up to 12 hops
    └───┬────────┬───┘
        │        │ tool_use
        │   ┌────▼─────────┐
        │   │ skills/*     │  41 tools, executed locally
        │   └────┬─────────┘
        │        │ tool_result (fed back, loop continues)
        │ final text
    ┌───▼────────────┐
    │ core/voice_out │  edge-tts ─► pygame playback
    └───────┬────────┘
            │
       JARVIS speaks

    core/memory.py — SQLite, read at every turn (injected into the system
                     prompt) and written by the remember/reminder tools
```

### The files

| File | Responsibility |
|---|---|
| `jarvis.py` | Entry point. `main()` starts pywebview's event loop on the main thread first (a hidden placeholder window, then `webview.start(func=...)`) — all of JARVIS's real logic runs inside that `func` on a background thread pywebview manages, which is what lets `show_visual` create windows on demand without freezing anything. Also: the wake→listen→think→speak loop, the reminder watcher thread, `--setup` preflight, confirmation prompts. |
| `core/brain.py` | `Brain.think()` — the agentic loop. Builds the system prompt, calls Gemini, dispatches tools, feeds results back, returns spoken-ready text. `PERSONA` at the top is the entire personality. |
| `core/voice_in.py` | `Ears` — wake word (openWakeWord), record-until-silence driven by streamed Silero VAD (`SileroStream` + the I/O-free `Endpointer`), Whisper transcription. |
| `core/voice_out.py` | `Speaker` — edge-tts (default) or ElevenLabs, falling back to the system voice (Windows SAPI) when the online voice fails; played through pygame. Sets `is_speaking` so the mic ignores its own output. |
| `core/memory.py` | `Memory` — SQLite over three tables: `facts`, `conversations`, `reminders`. |
| `core/consent.py` | Confirmations: `describe_action()` (what the question says, and what JARVIS says it won't do after a no) and `parse_yes_no()` (reading a spoken or typed answer). |
| `core/gemini.py` | Every Gemini call goes through `shared(cfg).generate()`: hard per-request timeout, failover from `assistant.model` along `assistant.fallback_models` on busy/quota/timeout errors, and a bench that skips a busy model for a few minutes (doubling while it stays busy). Raises `AllModelsBusy` (with a `.spoken()` sentence) only when every model failed. One instance per process, shared by the brain and `look_at_screen`. |
| `core/config.py` | `Config` (dotted lookup over `config.yaml` + `.env`, plus `cfg.models`, the main-then-fallbacks chain) and `path_is_allowed()`, the filesystem guardrail. |
| `skills/registry.py` | `Registry` — collects tools, emits JSON-Schema tool descriptions for Gemini's function-calling, loads skill modules listed in `SKILL_MODULES` and enabled in `config.yaml`. Plus the `obj`/`s`/`num`/`integer`/`boolean` schema helpers. |
| `skills/claude_code.py` | Hands big jobs to Claude Code (`claude -p`) in background threads, on the user's Pro subscription. Each job gets a folder under `~/JarvisWorkspace`; job records and Claude session ids persist in `data/claude_jobs.json` so `refine_claude_job` can `--resume` a build days later. `jarvis.py`'s `claude_job_watcher` announces finished jobs, opens any `index.html` they built via `show_visual`, and queues a note into the brain with `Brain.add_note()`. |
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
```

Both stub the Gemini client, so they cost nothing and need no network. They
cover: the path guard, memory persistence and dedupe, every tool handler,
schema well-formedness, multi-hop tool chaining, tool results being fed back
correctly, the confirmation gate blocking on "no", unknown tools, wrong
arguments, API failure, and context trimming.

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
  `hotwords` (the assistant's name plus `voice.vocabulary`) and
  `beam_size` 5, measured at 0.2 to 1 s extra per sentence on this CPU.
  `collapse_repeats()` removes Whisper's sentence loops on unclear audio.
  "Bye" / "that's all" end the conversation (back to the wake word),
  handled before the model sees them. "Goodbye" / "shut down" quit.
- **edge-tts breaks whenever Microsoft changes its service:** `403,
  message='Invalid response status'`, and voice mode goes silent. 7.2.8
  broke; 7.3.1 works. `Speaker.render()` falls back to the Windows SAPI
  voice (comtypes, no new dependency), or `say`/espeak elsewhere, and skips
  edge-tts for 10 minutes. `--setup` renders one word live, so this shows
  up there.
- **pycaw (2025 builds) changed `AudioUtilities.GetSpeakers()`** to return an
  `AudioDevice` wrapper: use `.EndpointVolume`, because `.Activate()` is gone.
  `set_volume()` handles both. Any COM use (pycaw, SAPI) calls
  `comtypes.CoInitialize()` first, because tools run off the main thread.
- **The speaker must be muted to the mic.** `Speaker.is_speaking` is checked
  in `Ears.wait_for_wake()`. Removing that makes JARVIS wake itself up.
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

---

## Where to take it next

Roughly in order of value-per-effort. The first two are what would most make
it feel like the films.

### 1. Streaming replies
Currently `Brain.think()` blocks for the full response, then speaks. Latency
is a couple of seconds. Switch to
`client.models.generate_content_stream(...)`, buffer the text deltas, and
hand each complete sentence to `Speaker.say()` as it lands so it starts
talking as soon as the first sentence is ready. The tricky part is keeping
the tool-calling loop intact: accumulate function-call deltas across the
stream and only dispatch once the message completes. Consider a small queue
between brain and speaker so synthesis of sentence N+1 overlaps playback of
sentence N.

### 2. Barge-in (interrupt by talking)
Right now `Speaker.say()` blocks. Run playback on its own thread, keep a
lightweight VAD loop on the mic while it plays, and call `Speaker.stop()` the
moment sustained speech is detected above the noise floor. Needs care: the
mic will hear the speakers, so either gate on a higher threshold or add
acoustic echo cancellation. This is the single biggest "feels real" upgrade.

### 3. Proactive mode
A background thread that occasionally asks the model "anything worth saying?"
with system state, calendar and memory in context, and speaks only if the
answer is genuinely useful. Battery low, meeting in ten minutes, it's 2am.
The hard part is restraint — the failure mode is an assistant that won't shut
up. Gate it hard: a minimum interval, a confidence threshold, quiet hours in
`config.yaml`, and never twice about the same thing.

### 4. A HUD
Translucent always-on-top window: waveform while listening, live transcript,
current reply, a spinner while tools run. `pywebview` or a small Tkinter
overlay. Keep it a *view* over the existing loop — no logic moves into it.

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
  user's machine.** Don't replace Whisper with a cloud STT API for a bit of
  latency — that's the wrong trade for this project.
- `path_is_allowed()` on every filesystem tool.
- The confirmation gate on destructive tools.
- The no-markdown-in-speech rule in `PERSONA`.
- `--setup` staying genuinely useful. It's the user's only debugging surface
  when something won't start. Every new dependency gets a line in it.

