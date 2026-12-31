# Phase 14, the living screen: plan

Status: approved by the user on 30 December 2026, built the same day; first live test the same night, its faults fixed 31 December; waiting for the second.

**Goal:** the window looks alive, a glowing core in a web of neurons. A task lights only the neurons it
needs, and every answer opens in the window as its own glass panel.

**How, in short:** the look is the preview the user liked
(`doc/architecture/living-brain-preview.html`), moved into JARVIS's window. What it shows comes from
events JARVIS already records, so it never pretends.

**Spec:** `2026-12-30-roadmap-phases-11-to-20.md`, Phase 14 and choice 2.

## Rules for this phase

- Replies come no later than today. While Whisper works the picture holds still, as now
  (`Hud.quiet`, `jvMonitor.hush`).
- Too heavy means fewer neurons, never another look.
- **Nothing looks random (the user, 30 December).** While JARVIS works, sparks and light are only in the parts
  that task uses, and on the fibres between them and the core. The rest of the web goes quiet and dark.
- Everything shown as a fact is a fact. The resting sparks are only the look, and carry no words.
- Words stay flat, sharp and readable.
- Everything is one self-contained page, as today (`core/window.page()`), so the same page can run
  on the Raspberry Pi in Phase 15.

---

## Trial first

The preview's web inside the real window, on battery and on mains, about a minute for each setting:
1,500, 800 and 400 neurons, at 30 and at 15 pictures a second.
- Whisper's time per sentence, alternating with the window closed (single sentences in turns: blocks a
  minute apart differ more than the effect).
- The computer's load at rest, and pictures a second.

**It decides** the numbers for each level. Pass: Whisper no slower than with today's open window, and
the resting picture under 5% load. The Pi is measured in Phase 15.

## Part 1. The living brain

**Files:** new `ui/jarvis/brain.js` (takes the place of the core in `hologram.js`; its bars of code
for builds stay), `ui/jarvis/shell.js`, `core/window.py` (packs it).

- `brain.start(canvas, {neurons, fps})`, `brain.state(name)` (rest, listen, understand, work, speak,
  learn), `brain.alert(on)`, `brain.level(0..1)`, `brain.light({group: 0..1}, {into: group})`,
  `brain.grow(group)`, `brain.pace(on)`.
- **Real work lights real groups:** new `core/mindmap.py`: `GROUPS` (voice, memory, search, weather, calendar,
  mail, files, documents, maps, screens, data, builds, people, eyes, laptop) and `group_of(tool) -> str`. Fed by
  `Hud.tool` / `tool_done`, which exist.
- **Each group has its own circuit:** a fixed set of neurons (62 of 1,500 in the preview) and a bundle of fibres to
  the core. The same task lights the same neurons every time.
- **One request, step by step**, each step from an event JARVIS already has:

  | What JARVIS does | What lights up |
  |---|---|
  | Hears you | Voice, sparks running in to the core |
  | Understands (the model thinks, no tool yet) | The core alone |
  | Uses a tool | That tool's group, sparks running out to it |
  | Uses a second one | The second at full light, the first stays faintly lit |
  | Uses two at the same time | Both |
  | Answers | Voice, with the groups it used faintly lit |
  | Remembered facts really went with the request | Memory, faintly |
  | A build runs in the background | Builds, faintly, until it's done |

- The brain turns gently so the group at work faces you, and back when JARVIS speaks.
- **Its mood colours it** (Phase 11, `Mood.at`): calm cyan; joy and excitement warm gold and livelier; sadness
  and grief deep blue and slow; anger a red glow at the core, no flashing; worry a soft violet. It glides over
  two seconds. Amber stays for alerts only. With a guest about, the guest's mood is shown, not the user's.
- The number of neurons in "memory" follows the real number of memories, up to a limit. A new memory
  adds one, with a short glow.
- It measures itself: when pictures come too slowly for 5 s it drops one level (1,500, 800, 400) and
  stays there. On battery it rests at 15 pictures a second.
- The small card keeps its flat ring: 3D starts only when the window is opened, as today.

**Tests** (`tests/test_window.py`, real page in headless Edge)
- [x] Every loaded tool has a group (loops over the registry).
- [x] Each state changes the picture; "alert" is amber, and no mood looks like it.
- [x] `light("calendar")` lights the word "Calendar"; at rest every word is dim.
- [x] For each group: every lit neuron and every spark belongs to that group. None anywhere else.
- [x] The same tool twice: exactly the same neurons.
- [x] Weather and calendar in one request: both, in the order they ran, then faint while JARVIS answers.
- [x] While the model thinks and no tool runs: the core alone.
- [x] `hush` stops all drawing within one picture.
- [x] A slow machine (simulated): the level drops once and doesn't jump back and forth.
- [x] No 3D on the machine: the flat core is shown, nothing breaks.

## Part 2. A panel for every answer

**How it will work**
- `registry.show(kind, data, key="")`, set by `jarvis.py`; a tool calls it beside its spoken result.
  Without a window it does nothing. New `core/panels.py` checks and shortens the data:
  `panel(kind, data) -> dict | None`.
- Kinds: `weather` (now and by the hour), `list` (meetings, tasks, reminders, mail subjects), `text`
  (a long answer, a definition), `sources` (web search, papers), `chart`, `picture`, `page` (a visual
  or a finished build), `route`, `person`, `camera`.
- Pages and routes, which open in windows of their own today, open inside the window as a panel. The
  hidden check for errors (`visuals.open_hidden`) stays as it is; only the place where the page is
  shown changes. If a page won't work inside, it opens as today.
- New `ui/jarvis/cards.js`: glide in, make room, glide out. At most three at a time: the oldest goes
  small to the edge. They close by themselves two minutes after the answer unless pinned ("keep that").
- By voice, in code: "close that", "close everything", "keep that", "make the map bigger", "bring back
  the weather".
- What a guest may not see isn't there (Phase 11).

**Tests**
- [x] Each kind draws from sample data at the 14 sizes the suite already uses, nothing cut off or on
      top of something else.
- [x] Four answers: three panels and one small one.
- [x] A tool called with no window: same spoken result, no error.
- [x] A route page: its live updates (`jvRoute.*`) reach the panel.
- [x] Text with `<script>` in it is shown as text.
- [x] Turning to a guest's conversation takes private panels away.

## Part 3. The home view

- Open, with nothing running: the brain, and around it today's meetings, the weather, reminders, the
  battery, what's waiting (Phase 13), the last three things asked.
- From the cache only (`Cache.recent`) and kept fresh in the background. What isn't known isn't
  shown: no empty boxes, no made-up numbers.

**Tests:** [x] with nothing known there's only the brain and the clock. [x] Not signed in: no calendar
box.

## Part 4. Depth, start-up, sound, themes

- **Depth:** panels at three distances that shift slightly with the pointer (with the hand in Phase
  16). Text itself is never tilted.
- **Start-up:** four seconds in which the web grows from the core, while JARVIS really loads. Never
  longer than the loading, and it doesn't hold back the first request.
- **Sounds:** listening, done, alert. Made by our own code (`core/sounds.py`), so there's no licence
  to check. Under 0.2 s, quiet. Played by the same player as the voice and announced to the echo guard
  first (`clip_pending`). `window.sounds: true`; "no sounds" switches them off.
- **Themes:** cyan (default), red and gold, calm. Five colours in `page.html`; "change to the red
  theme".

**Tests**
- [x] The echo guard hears each sound without cutting in or ducking (the closed loop used for noises).
- [x] Words can be read on each theme (contrast at least 4.5 to 1).
- [x] "Fewer movements" set in Windows: no start-up film, still brain.

---

## Things most likely to go wrong

1. An open window slowed listening before (1.58 against 1.27 s, on battery, 29 December). Hence the
   trial and the stillness while Whisper works.
2. A page inside the window behaves differently from its own window. Each of the user's saved pages in
   `data/visuals/` is opened once inside as a check.
3. Panels cover the brain on a small screen. The size tests catch it.
4. Something private stays on the screen when the user walks away. Private panels close after two
   minutes.

## Tokens

None. Tools hand the data over directly; no model writes a panel.

## Done when

The user likes it, it runs smoothly, and replies come no later than today.

## What the user tests

1. Open the window and leave it for a minute. Then ask for the weather, and "do I need an umbrella for my
   meeting?": do the right parts light up, in the right order?
2. Weather, a route, a definition, "what's on my calendar", one after the other.
3. "Keep that", "close everything", "bring back the weather".
4. "Remember that ..." and watch the web.
5. The three themes, and the sounds.
