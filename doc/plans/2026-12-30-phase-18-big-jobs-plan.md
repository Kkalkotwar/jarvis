# Phase 18, big jobs: plan

Status: written 30 December 2026, waiting for the user's approval. No code yet. File names are
checked again when its turn comes.

**Goal:** one sentence starts a whole chain of steps, seen on the screen, that JARVIS finishes by itself
and picks up again after a stop.

**How, in short:** modes are lists of steps the user agreed on, run by code. Jobs are steps that a model
plans once and code then runs one after another, through the same tools and the same safety questions as
always.

**Spec:** `2026-12-30-roadmap-phases-11-to-20.md`, Phase 18 and choice 11.

## Rules for this phase

- A job can do nothing that a single request couldn't, and asks before the same steps.
- It says "done" only for a step whose tool said so.
- It never blocks talking: jobs run in the background.
- With the laptop off everything works but opening the laptop's own apps and files.
- Smart home stays switched off.

---

## Part 1. Modes

**New `skills/modes.py`** and the table `modes` (`name, steps, words, updated`).
`Step(tool, args, when="")`.

| Mode | Steps to begin with |
|---|---|
| "work mode" | opens the work apps and the project, shows today's plan on the window |
| "presentation mode" | opens the slides, sets the volume, JARVIS stops speaking first (Phase 13) until "presentation over" |
| "good night" | tomorrow's first meeting, weather and reminders in two sentences, saves its work, goes quiet |

- The first time, JARVIS asks which apps and which project, and remembers it.
- **Your own modes:** "when I say gym mode, play my workout list and tell me the weather". A model turns
  the sentence into steps once; JARVIS reads them back; after a yes they're kept. From then on no model
  is needed.
- "Change work mode: no Outlook", "what does gym mode do?", "forget gym mode".
- Steps run at the same time where they don't depend on each other. One that fails doesn't stop the rest;
  at the end one sentence: "Work mode is on. Excel didn't open."
- A step that asks first (`safety.confirm_before`) still asks. A mode can't contain deleting.
- Recognised in code when the words are the mode's name, so it starts at once.

**Tests** (`tests/test_jobs.py`)
- [ ] Each of the three modes: its steps, in order, with the settings asked for.
- [ ] A new mode is kept only after a yes, and runs without a model.
- [ ] A step that doesn't exist, or deletes: refused when it's made.
- [ ] "I was in work mode all day" starts nothing.
- [ ] Laptop off: the laptop's steps are named as not done, the rest run.
- [ ] A guest can't start or change a mode.
- [ ] "Good night" after midnight tells about the day that's coming, not the day after it.

## Part 2. Jobs with many steps

**New `core/jobs.py`** and the table `jobs`: `Job(id, asked, steps, state)`,
`JobStep(tool, args, uses, status, result)`; `plan(text) -> Job`, `run(job)`, `resume()`, `stop(job)`,
`change(job, words)`.

- For example: "find three papers on this, make a summary document and put a review on my calendar."
- **Which requests:** those that name three or more things to do, or say "and then". Fewer stay an
  ordinary turn.
- **The plan:** one request to the stronger model (`assistant.reasoning_models`), at most 12 steps, only
  tools that exist. Checked in code: names, arguments, order. JARVIS says it in one sentence and starts;
  the steps appear in the window as a list that ticks off.
- **Running:** through `Brain._run_tool`, so hidden orders, prechecks, questions and rules all apply. Where a
  step needs judgement ("choose the best three"), one small model request with only what that step needs.
- **Questions:** asked when the step comes, in a gap between turns. No answer: the job waits there, does
  the steps that don't depend on it, and the window shows "needs your yes". It never takes silence for a
  yes.
- **After each step** its state is saved. After a crash or restart: finished steps aren't run again. A step
  that was in the middle: if it only reads, it runs again; if it sends or creates, JARVIS checks first
  whether it happened, and asks if it can't tell.
- **Steering:** "how's the job going?" (from the records, never guessed), "skip the calendar", "stop the
  job", "use five papers instead".
- **The end:** one sentence and the results as panels.
- Two jobs at most at the same time, 30 minutes for a job unless it holds a build.

**Tests** (fake model and tools)
- [ ] The example: four steps in order, the document gets the papers found.
- [ ] A plan with an unknown tool: asked once to correct it, then said plainly.
- [ ] Stopped in step 3 of 5, restarted: 1 and 2 aren't run again.
- [ ] Stopped during `send_email`: not sent twice.
- [ ] A web page with hidden orders in step 1: the next step that acts is asked about.
- [ ] "No" to a step: it and what needs it are left out, and the end says so.
- [ ] A step fails: tried once more, then the job goes on or ends, and says which.
- [ ] The user talks meanwhile: answers as quick as without a job.
- [ ] A guest hears nothing of it.

Character, wit and running jokes were planned here; they moved to Phase 11 with the feelings.

---

## Things most likely to go wrong

1. The plan misunderstands the sentence. It's said before the first step, and "no, ..." changes it at
   once.
2. Something is done twice after a crash. Hence the tests with email and calendar.
3. A long job goes on after it's pointless. "Stop the job" works at any moment, also from the phone.
4. A mode opens private things in front of others. "Presentation mode" also hides private panels.

## Tokens

A mode: none. A job: one plan, and a small request only where a step needs judgement. That's fewer than
today, where every step sends the whole conversation again.

## Done when

Three real jobs from the user's week run from one sentence each.

## What the user tests

1. The three modes, then one of their own.
2. Three real jobs they choose.
3. Close JARVIS in the middle of one and start it again.
4. Say no to one step.
