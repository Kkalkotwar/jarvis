# Live Development Monitor (Phase 10) Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

Status: for the user's approval (29 Dec 2026). Nothing is built yet.

**Goal:** a JARVIS window that shows a build as it happens (every step, the code
as it's typed, tokens, time), lets the user stop or redirect it, and then shows
JARVIS's own requests and background jobs too.

**Architecture:** Claude Code writes its live output to a file, which one reader
turns into steps; `core/telemetry.py` carries steps from anywhere to a page
built from the UI kit, in batches, only while the page is open. The buttons
call Python through pywebview.

**Tech Stack:** what's already there: Python, pywebview, the kit, three.js,
psutil. No new packages, no server, no port.

**Spec:** `doc/specs/2026-12-17-live-monitor-design.md`, with the changes below.

## Checked on this laptop, 29 Dec (one tiny build)

| Question | Answer |
|---|---|
| What does a build's session file show while Claude writes a big file? | Nothing: 2.5 min silent in one past build, almost 4 in another, most of the build. As designed, the monitor would have stood still. |
| Does `--output-format stream-json --include-partial-messages` show code as it's typed? | Yes, about ten small pieces a second (105 in 4.6 s). |
| Is the final result still there? | Yes, the last line, type `result`, with the fields used today. |
| Can a build stopped halfway through writing a file be redirected? | Yes: same session, new instruction followed. The half-written file is lost. |
| Does an edit's before and after have to be worked out? | No: `structuredPatch` in the results. No `difflib`. |
| Can the buttons work on the warmed spare window? | `window.expose()` is made to work after loading; Task 5 tries it. |
| Can Claude's allowance be read? | Yes, which we thought impossible: `rate_limit_event` gives the share used of the 5-hour and weekly windows, and when each resets. |

## Changes to the spec

1. **Code as it's typed is the core, not an option** (first row above).
2. **The live output goes to a file, not a pipe.** Read through a pipe, a build
   could die when JARVIS closes, and a build must survive that (Phase 7). A file
   also lets JARVIS pick the build up again with every step.
3. **Claude's allowance joins the phase** (the user, 28 Dec: "keep track on token
   also"): asked by voice, on the monitor, and a warning at 80% and 90%.
4. **Two halves with a live test between them:** A, builds (what the user will
   use most); B, JARVIS's own work, which touches the reply path.
5. **The day log keeps no argument values from email, memory, calendar or task
   tools.** The spec's "trimmed to 80 characters" would still hold the start of
   an email.
6. **The feed names a tool, never what it returned;** results show only on a
   click, so an email isn't on screen by itself.
7. **The look is a film-style hologram** (the user, by voice, 29 Dec: "sci-fi",
   "hyper realistic", "Iron Man movie type"). See "The look" below.
8. Since 28 Dec tools are sent in groups: the two new ones join `builds`, with
   words for them ("monitor", "redirect", "instead").

## The look

A realistic hologram, as in the Iron Man films, in our own design (no film
artwork, logos or footage: JARVIS will be open-sourced).

- **The centre:** the build as a 3D object with real depth: a glowing core, rings
  turning at different speeds, and each step a lit node joining it along a beam
  of light. The camera drifts slowly, and glides to a node you click.
- **What makes it look real:** true light bloom, depth of field towards the back,
  glass panels with lit edges and reflections, faint dust and scan light, a
  slight flicker as things appear. The kit's flat glow sprites aren't enough:
  bloom needs three.js r128's own effect files (MIT), kept in `ui/vendor/` and
  checked on two CDNs like the rest.
- **Around it:** glass panels standing in the same space (steps, code, gauges),
  code appearing as light while it's typed, ring gauges with fine tick marks.
- **Colour carries meaning:** cyan working, white-hot the step running now, green
  done, amber waiting, red failed.
- **Every moving part shows something real**, the bar the kit already holds pages
  to: the core turns faster with the output's speed, a pulse is a finished step.
  Nothing invented fills a gap.
- **Text stays sharp and readable:** effects are on the 3D layer only, never on
  code or the feed.
- **It must not slow JARVIS:** effects at half resolution, 30 frames a second, 3D
  stopped when nothing changes (only light CSS motion stays), and a plainer look
  by itself if frames fall behind (`monitor.effects: auto | full | light`).

## Global Constraints

- Latency first: `telemetry` calls under 10 µs; Whisper's time and Gemini's first
  words unchanged with the monitor open during a build.
- Closed window: no page work, no gauges. Idle: the graph stops drawing.
- It opens only when asked (`monitor.open_with_builds: false`) and never takes the
  keyboard.
- An advanced build is "the advanced build" everywhere: never Claude, no model name.
- Everything shown is real, except the demo, which says DEMO.
- Text from builds, pages and tools goes in with `textContent`, never as HTML.
- Builds stay on the Pro plan (`clean_env`) and in their own folder (`--restricted`).
- LF line endings. No commits: the user commits after their live test.

## Review Focus

- A line caught half-written in the file: kept until the rest arrives, never lost or a crash.
- JARVIS closed mid-build, then started: every step is there, and it's announced once.
- Redirect just as the build finishes: treated as an ordinary change, never two builds.
- A 100 KB file being typed: the page gets only what's new, and stays smooth.
- An unknown kind of line (Claude Code updates often): skipped; the build is unaffected.

---

# Part A: watching and steering builds

### Task 1: builds write their live output to a file

**Files:** `skills/claude_code.py`, `tests/test_skills.py` (its fake CLI)

**Produces:** `build_command(...)` with `stream-json`, `--include-partial-messages`,
`--verbose`; `job["stream"]` (`data/builds/<id>.jsonl`; errors in `<id>.err`);
`_parse_output(text) -> dict | None`: the last line of type `result`.

- [x] Tests: the command has the three flags and the prompt still right after `-p`;
  a finished job reads its result from the file; an expired session still starts
  fresh; a failure still gives today's sentences; a time-out still stops it.
- [x] Test: the job's process holds no pipe to JARVIS (stdout and stderr are files).
- [x] Test: `_settle` and `_watch_orphan` use the file's own result when there is
  one, else judge by the files as now.
- [x] Watch them fail, implement, all of `test_skills.py` green.
- [x] Files of builds finished over a day ago are removed at start-up (test).

### Task 2: the reader

**Files:** create `skills/build_reader.py`; test `tests/test_monitor.py`

**Produces:**
- `Step`: `id, tool, path, status, started, ended, added, removed, live, diff, note, error`
- `BuildReader(advanced=False)`: `.feed(line) -> bool` (anything new), `.steps`,
  `.message`, `.tokens`, `.result`, `.allowance`, `.now() -> str` ("writing index.html, 140 lines so far")
- `live_text(partial_json) -> str`: the code in a tool call that's still arriving
- `read_session(path, advanced=False) -> BuildReader`: a finished build, from
  Claude's own session file (only `user` and `assistant` lines: it keeps other copies)

- [x] Tests on made-up lines in the real shape: a Write typed in pieces (an escape
  cut in two included) grows, then is done with its line count; an Edit has added
  and removed lines; a failed step; tokens counted once per request; the allowance;
  unknown and broken lines skipped; the same build gives the same steps from the
  live file and from its session file.
- [x] Test: with `advanced=True` nothing it returns contains "Claude" or a model name.
- [x] Test: a 100 KB file typed in 8,000 pieces takes under 0.5 s in all.
- [x] Fail, implement, green.

### Task 3: telemetry, and following a build

**Files:** create `core/telemetry.py`; modify `skills/claude_code.py`; `tests/test_monitor.py`

**Consumes:** `BuildReader`, `job["stream"]`.

**Produces:**
- `telemetry.start(name, kind, parent=None, **attributes) -> Span`; `Span.event(text, level="info")`,
  `Span.update(**attributes)`, `Span.end(status="done", **attributes)`; fields as in the spec
- `telemetry.recent(minutes=30) -> list[dict]`, `telemetry.subscribe(fn) -> stop`
  (batches, at most 10 a second), `telemetry.close()`
- `claude_code.reader_of(job_id) -> BuildReader | None`

- [x] Tests: parents linked; the last 1,000 events kept; the day log
  (`data/telemetry/`) written, pruned after 14 days, with no argument values from
  private tools and no results; nothing sent with no subscriber; each call under 10 µs (median).
- [x] Tests: a file growing line by line becomes steps in telemetry; a build picked
  up by `recover()` too; the follower ends with its job.
- [x] Test: `check_claude_jobs` says what a build is doing now ("writing index.html,
  140 lines so far; 6 steps done").
- [x] Fail, implement, green.

### Task 4: Claude's allowance

**Files:** `skills/claude_code.py`, `jarvis.py`, `tests/test_monitor.py`

**Produces:** `claude_code.allowance() -> dict | None` (kept in `data/claude_allowance.json`
with the time it was read); `claude_usage` answers with it.

- [x] Tests: "You've used 7% of this five-hour window, it resets at 3:50 p.m., and
  13% of the week"; one whose window has since reset says so, not an old number;
  none yet: as today. It's as of the last build, and says when that was.
- [x] Test: past 80% and 90% the HUD card shows it (`Hud.alert`, as for Tavily), once each a window.
- [x] Fail, implement, green.

### Task 5: the window

**Files:** create `skills/monitor.py`, `ui/monitor/page.html`; modify `ui/kit/jarvis-kit.js`,
`.css`, `skills/registry.py`, `core/toolbox.py`, `core/outside.py` (harmless), `config.yaml`; `tests/test_monitor.py`

**Produces:** the tool `show_monitor(job="")`; `jvMonitor.update(batch)` in the page;
kit component `jv-graph` (`.set(node)`, `.link(a, b)`), and `jv-log` rows with a level.

- [x] **The look first:** the page with one past build's real steps in it, before any
  wiring, on the real screen. The user sees it and says what to change; only then the rest.
- [x] Vendor the bloom files (two CDNs, SHA-256, `ui/vendor/README.md`, `--setup`);
  a page without `jv-graph` doesn't carry them (test).
- [x] Tests: the page is assembled with the kit and three.js only; one window, brought
  back when asked again; a closed window ends the updates and the gauges; only new
  text is sent for a file being typed; `<script>` in a build's code is shown as text.
- [x] Build it: feed (level and job filters, search), code being typed or the edit's
  + and - lines, four gauges, details on click, the footer with tokens, time and allowance.
- [x] `jv-graph`: a node per step, coloured by status, the running one pulsing. Its own
  draw loop: `JV.scene` draws every frame, and this must stop when nothing changes.
- [x] Measure frames a second and CPU at `full` and `light`; test that `auto` steps down.
- [x] Look at it in headless Edge and on the real screen (size, keyboard not taken).

### Task 6: stop and redirect

**Files:** `skills/claude_code.py`, `skills/monitor.py`, `core/toolbox.py`, `tests/test_monitor.py`

**Produces:** the tool `redirect_claude_job(job, instruction)`; `stop_build(id)`,
`redirect_build(id, text)`, `step_details(id)` exposed to the page.

- [x] Tests: redirect stops the build, waits for its process to end, resumes the same
  session with the new instruction, keeps the name and `advanced`; the stopped half
  isn't announced as failed; a finished build is changed as today; an expired session
  starts fresh in the same folder.
- [x] Test: by voice, one working in the user's own project folder isn't redirected
  without their yes (it says to use `claude_edit_project`, which asks).
- [x] Fail, implement, green. Then one small real build, redirected halfway.

### Task 7: the demo, then the user's first live test

- [x] `python jarvis.py --monitor-demo [name]`: a real past build from its session
  file at 10x, labelled DEMO, no Claude used (test: the same steps as `read_session`).
*Built 29 Dec. What differs from the above:* the hologram and the step list live in
`ui/monitor/` (`hologram.js`, `panels.js`), not in the kit as `jv-graph` / `jv-log`,
so no other page carries them; `auto` stepping down was checked in Edge with 40 ms
wasted in every frame (it went to `light`), not in the test files; the user sees the
look together with the first live test, in the demo. Measured: 30 frames a second at
1280x745 while a build runs and none once it's finished, the window open in 0.4 s,
~19% of the whole machine with everything drawing at `full` (CPU at `light` not measured yet). A real build was
redirected 16 lines into its page: stopped at once, the changed page 23 s later.

- [x] All suites green. The user tries: the demo; a real build with the monitor open;
  "use a dark theme instead" halfway; "stop the build"; closing JARVIS during a build;
  "how much of my Claude have I used?". Fix what the log shows before Part B.

---

# Part B: JARVIS's own work

### Task 8: requests

**Files:** `core/brain.py`, `core/gemini.py` (which model was asked), `tests/test_loop.py`

- [x] Tests: a request is one root; under it each model call (model or second service,
  time to first words, tokens, cached) and each tool (seconds, failed or not); a
  declined, repeated, interrupted or failed one ends with that status; telemetry
  failing never breaks a turn.
- [x] Fail, implement, green.

### Task 9: background jobs

**Files:** `core/background.py`, `skills/documents.py`, `skills/ui_builder.py`, `skills/maps.py`, `tests/test_monitor.py`

**Produces:** `background.step(text)`: a no-op outside a job.

- [x] Tests: a job is a root with its steps (drafting, building, saving; designing,
  checking, fixing, showing; stretch 3 of 8); a failure is one. Stop and Redirect are
  hidden for these.
- [x] Fail, implement, green (`documents.py` stays CRLF).

### Task 10: measure, document, second live test

- [x] With a build running, monitor closed and open, alternating: Whisper's time a
  request and Gemini's first words (8 each), and CPU with the graph idle and running.
  Slower than the noise between runs: fix it before going on.
- [x] `--setup` line, README (how to open it, what it shows, the allowance),
  `CLAUDE.md`, the spec's status. All suites green, then the user's second live test.

*Built 29 Dec.* From the user's first live test, fixed first: a thinking build showed
nothing for minutes, and JARVIS invented its progress (both in CLAUDE.md's gotchas).
What differs: requests and background work are a second view of the same window
("What I'm doing"), chosen from a list or by asking; its right-hand panel shows where
a request's time went. Measured with the window open: Gemini's first words 0.85 s
against 0.81; Whisper was slower (1.58 s against 1.27), so the window now holds still
while Whisper works (1.12). Still to come: the user's second live test.

## Choices for the user

1. **Redirect at once, or after the file being written?** At once (recommended): it's
   what you'd expect, but the half-written file is started again. After it: nothing
   is wasted, but a big file can take four minutes.
2. **Two halves with a test between** (recommended), or everything, then one test?
3. **Open by itself when a build starts?** Off (recommended): "show me the build"
   opens it. It can be turned on in `config.yaml` at any time.
