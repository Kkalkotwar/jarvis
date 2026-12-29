# Phase 10: the Live Development Monitor — design

17 December 2026. Status: built 29 December 2026.
Checked again on 29 December: the plan (`doc/plans/2026-12-29-live-monitor-plan.md`,
"Changes to the spec") overrides this where they differ, above all: code as it's
typed is the core, not an option.
Source: the user's `doc/Development_Telemetry_Architecture.docx` (16 Dec),
with the changes they agreed to on 17 Dec.

## Why

JARVIS's long work runs out of sight: Claude builds (one to twenty minutes),
drafted documents, figures, detailed screens, route places. Today the only
live signal for a Claude build is the files in its folder (`_progress` in
`skills/claude_code.py`: "claude -p reports nothing until it finishes"). The
user wants to watch that work as it happens, see what each step did, and step
in: a window like an engineering suite's, in JARVIS's own style.

## What the user decided (17 Dec)

- Built with JARVIS's UI kit (`ui/kit/`), in JARVIS's own windows
  (`skills/visuals.py`), not as a separate Electron/React/Tailwind app.
- Live updates pushed into the page with `run_js` (2-3 ms), not a WebSocket:
  no local port open (these tools can delete files and run code).
- OpenTelemetry's field names (trace_id, span_id, parent, status,
  attributes) without its library.
- System-wide resource gauges only (per-program readings cost ~4 s here).
- Stop and redirect a running job, by voice and with buttons; no pause.

## What can't be shown, found 17 Dec

- **Claude's reasoning.** Claude Code stores its thinking blocks empty (only
  a signature): 12 of 12 in the generative-design build's session file. The
  monitor shows Claude's steps, its messages and its file changes instead, and
  says so in the detail panel.
- **Code as it's typed, by default.** The session file records a file write
  only once it's complete (one was 119 KB, after minutes). Typing-speed code
  needs Claude's streamed output instead (see the optional step below).

## Goals

1. Open the monitor by voice ("show me what the build is doing", "open the
   development monitor"); it follows whatever is running, live.
2. See every step of a Claude build: files read, written and edited (each
   edit's before and after), its messages, tokens, time.
3. See JARVIS's own work too: each request's model calls and tools, and
   background jobs with their steps.
4. Click any step for its details.
5. Stop a Claude build, or redirect it with a new instruction, by voice or
   button.
6. A demo that plays a real past build, for testing with nothing running.

## Non-goals

- Pausing a job (a frozen process can lose its connection to Anthropic
  mid-request).
- Stopping or redirecting JARVIS's own background jobs (a document draft
  ~20 s, a detailed screen 20-26 s, route places under a minute):
  `core/background.py` has no way to stop one, and they're short. The
  buttons are hidden for them; asked by voice, JARVIS says it can't stop
  that one and it will be done shortly.
- Showing Claude's private reasoning (not recorded).
- Who may open it (guests): that comes with people and guests.
- A standalone app, a server, or a separate install.

## Anti-goals

- **A slower JARVIS.** Reporting an event costs microseconds on the voice
  path; the window costs nothing while closed and almost nothing while
  nothing runs.
- **A window that grabs attention:** it never opens on its own unless the user
  turns that on, and it never takes the keyboard.
- **A pretty view of invented data:** every number and step is real, except
  in the demo, which is labelled as one.

## Approaches considered

1. **A kit page in a JARVIS window, fed by `run_js` (chosen).** Same windows,
   same look, offline, no new runtime; the route map already updates live
   this way.
2. **The document's standalone Electron + React + Socket.io app.** Rejected:
   Node/Electron to install and keep running, a local port, a second look,
   and it can't share JARVIS's windows or state.
3. **Text only** (a richer `check_claude_jobs`). Too little for what was
   asked; it improves anyway as a by-product (below).

## The design

### The telemetry core (`core/telemetry.py`, new)

- **Spans and events.** `span = telemetry.start(name, kind, parent=None,
  **attributes)`, `span.event(text, level="info")`, `span.end(status)`.
  Fields: trace_id (one per user request or background job), span_id,
  parent_id, name, kind (`turn`, `model`, `tool`, `job`, `step`, `file`),
  status (`starting`, `running`, `done`, `failed`), level (info, warn, debug,
  error), attributes, start and end times.
- **Cost:** a call appends to a lock-guarded queue (target under 10 µs) and
  returns. One worker thread does everything else: the ring buffer of the
  last 1,000 events, the day's log `data/telemetry/YYYY-MM-DD.jsonl` (kept
  open, one line per event; files older than 14 days removed), and, only while
  the monitor is open, batched updates to the page at most 15 times a second
  (the HUD's pattern, `core/hud.py`).
- **What the day log keeps** (for looking back at what ran and what failed):
  names, kinds, statuses, times, sizes, paths, errors, and arguments trimmed
  to 80 characters each. No tool results, no file contents, no Claude
  messages: those stay in memory for the live window, so the log never
  becomes a second copy of emails, documents or code.
- **After a restart:** Claude builds are rebuilt in full from their session
  files; JARVIS's own requests and jobs from the day log, as summaries (no
  detail beyond what the log keeps).

### Where events come from

- **Requests** (`core/brain.py`): each `think()` a turn; each model hop a
  span (model, time to first chunk, tokens, cached tokens from Phase 9);
  each tool a span (arguments, seconds, the result's first 300 characters).
  The hooks `on_tool` / `on_tool_done` already mark tools; model hops need a
  few lines in `_think` / `_call_model`.
- **Background jobs** (`core/background.py`): `run(label, work)` opens a job
  span; jobs report steps where they have them: documents (drafting,
  building, saving), `build_ui` detailed (designing, checking errors, fixing,
  showing), routes (places, stretch 3 of 8), figures.
- **Claude builds** (`skills/claude_code.py`): a follower thread per running
  job reads its session file as it grows. The path is known from the start
  (`_session_dir(workdir)/<session_id>.jsonl`, the id chosen up front), so
  this also works for a build that kept running while JARVIS was closed
  (`recover()`). Each `tool_use` becomes a step (Read a file, Write a file
  with its size, Edit with lines added and removed), each text a log line, an
  error result a failed step, each request's usage the token count.
  `check_claude_jobs` uses the same data, so "how's the build going" gets a
  real answer ("it's editing index.html, 14 edits so far").
- **Resources:** CPU, RAM, disk and network rates, system-wide, from psutil
  once a second, only while the monitor is open.

### The window (`skills/monitor.py`, new; page built from the kit)

Four parts, as the document laid out:

```text
+-----------------------------------+----------------------------+
|  PROCESS GRAPH (3D)               |  TELEMETRY FEED            |
|  nodes per step, linked by parent |  [INFO] Edit index.html    |
|  cyan starting, amber running,    |  [WARN] tool result error  |
|  green done, red failed           |  filter: level, search     |
+-----------------------------------+----------------------------+
|  CODE INSPECTOR                   |  RESOURCES                 |
|  latest file write / edit diff    |  CPU  RAM  DISK  NET       |
|  + added  - removed               |  jv-gauge x4               |
+-----------------------------------+----------------------------+
   [Stop]   [Redirect: ______________________ ]       job: helix
```

- **Process graph:** a new kit component `jv-graph` (three.js, vendored
  already): nodes added and recoloured by script, laid out by parent, the
  running node pulsing. It draws only while something changes or runs and
  stops when idle (animations cost CPU: the HUD gotcha).
- **Telemetry feed:** the kit's `jv-log` (its `add()` already exists), with
  level colours, a level filter and a search box (plain text or a pattern).
- **Code inspector:** the newest Write (the file, scrollable) or Edit (old
  and new as a coloured diff, made in Python with `difflib`). No syntax
  highlighting library this phase.
- **Resources:** four `jv-gauge`s.
- **Details on click:** a panel with what the step was, when, how long, its
  input (the brief, the path, the arguments), its result or diff, and for
  Claude steps the message Claude wrote before it.
- **When several things run at once** (a build for minutes while the user
  keeps talking): the graph shows every request and job from the last 30
  minutes, plus anything still running, each as a root with its steps
  beneath; finished ones fade. The feed shows every event, with a filter by
  job. One job is *selected*: highlighted, named in the footer, followed by
  the code inspector, and the one Stop and Redirect act on. `show_monitor(job)`
  selects it (blank: the running build, else the latest); clicking a root
  selects it; the selection moves on its own only when the selected job ends
  while another build is running.
- **Opening:** a new tool `show_monitor(job="")`. One window, named
  `monitor`; asking again brings it back. Setting `monitor.open_with_builds`
  (default off) opens it whenever a build starts. Never takes the keyboard.

### Advanced builds are never called Claude

The user's rule (Phase 7): an advanced build (`advanced=True`, `build_ui`'s
advanced level) is "the advanced build", never Claude. It holds on this
screen too: such a build's nodes, feed, detail panel and footer say "advanced
build", show no model id, and its reasoning note reads "This build's
reasoning isn't recorded". The same goes for everything `show_monitor`,
`redirect_claude_job` and `check_claude_jobs` say back about it. Builds the
user asked Claude for (`delegate_to_claude`, `refine_claude_job`) are named
as now.

### Stop and redirect

- **Stop:** the existing `cancel_claude_job`, by voice or the Stop button.
- **Redirect:** a new tool `redirect_claude_job(job, instruction)` ("tell the
  build to use a dark theme"): stop the running job, then resume the same
  Claude session with the new instruction (what `refine_claude_job` does for
  a finished job; today it refuses a running one). The Redirect box sends the
  same. Buttons reach Python through pywebview's `js_api` on the monitor
  window (`skills/visuals.py` will need to pass one).
- First a check: that `--resume` works on a session stopped mid-step (it
  may hold a tool call with no result).

### Optional step: code as it's typed

Claude Code can stream its output (`--output-format stream-json`, with
partial messages) instead of one JSON at the end. Try it on this machine's
version first; if it streams tool input as it's written and the final result
still carries everything `_parse_output` needs, the inspector shows code
appearing live. If not, the monitor stays at whole writes and edits.

### Demo

`python jarvis.py --monitor-demo` replays a real past build's session file
(the newest in `~/.claude/projects/*JarvisWorkspace*`) at 10x speed, with
fake request and background spans, labelled DEMO in the window. A replayed
advanced build follows the rule above. Used for the tests and the user's
first look.

## Constraints

- No new dependency: three.js, psutil, pywebview and difflib are already
  there.
- Whisper's time per sentence and Gemini's first words unchanged with the
  monitor open during a build (measured as for the HUD).
- Pages load from `file://` like every visual; the kit's error collector
  applies.
- One commit and push after the user has tested it.

## Testing

- `tests/test_skills.py`: span fields and parent links; the ring buffer
  keeps 1,000; the day file written and pruned; a fake session file grown
  line by line becomes the right steps (Read, Write, Edit with counts, an
  error); a job started while JARVIS was off followed after `recover()`;
  redirect = stop then resume with the new instruction; updates batched, and
  none sent with the window closed; the page assembled with the kit and
  `jv-graph`; `check_claude_jobs` reports steps.
- Timing: `telemetry.start` / `event` / `end` under 10 µs each on this laptop.
- Visual check: the demo rendered with headless Edge (see Testing in
  CLAUDE.md) and on the real screen.

## Left to the builder

The graph layout, node and edge styles within the kit's look, the feed's
wording, how the day file rotates, the exact batching, the demo's fake
spans, and what Redirect does if `--resume` fails after a stop (start fresh
in the same folder, as `_run` already does for an expired session).

## Calls made after the review (for the user to check)

1. Stop and Redirect cover Claude builds only; JARVIS's own short
   background jobs can't be stopped this phase.
2. Advanced builds stay "the advanced build" on the monitor too.
3. With several things running, the graph shows them all and one is
   selected for the inspector and the buttons.
4. The day log keeps summaries, never contents.
