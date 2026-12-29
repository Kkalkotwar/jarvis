# One JARVIS window: design

29 December 2026. Status: waiting for the user's yes. No product code yet.
This is Phase 13 (the sci-fi HUD) brought forward, and it replaces two windows
with one: the HUD card (`core/hud.py`) and the build monitor (`ui/monitor/`).

## What the user asked for (29 Dec)

- One unified, realistic, film-style UI in place of the two.
- It fits their screen, and nothing in it breaks or gets cut off.
- Opened on any other screen (TV, projector), it adjusts itself.
- The layout is ours to design: "I am not a UI guy".
- Research how the films' interfaces were made, and follow the look they
  pasted: near-black glass, cyan light, hairline frames with cut corners,
  rings, fixed-width numbers, amber and red for alerts only.

Pictures: `2026-12-29-one-window/laptop.jpg`, `card.jpg`, `tv.jpg`,
`other-screens.jpg`. They are drawn from `sketch.html`, one page at every size,
with sample data (a real build can't list steps it hasn't reached, so the two
hollow ones won't be there). The real centre is the 3D core the monitor already has.

## What the film designers say, and what we take from it

| What they say | Where | What we do |
|---|---|---|
| Standard HUDs are overloaded; the first thing a pilot learns is blanking what isn't needed | Jayse Hansen, [Pushing Pixels](https://www.pushing-pixels.org/?p=7447) | Panels appear only with something in them. Nothing running: only the core and the words |
| "Lots of negative space, or lots of black" | same | One bright object in the middle, dark around it |
| Everything, "even down to the tiny micro-text", relates to the moment in the story | Cantina Creative, [ProVideo Coalition](https://www.provideocoalition.com/marvels_the_avengers_taking_the_hud_to_new_heights/) | No made-up readouts. Every arc, bar and number is a real one |
| Two HUDs in one, rigged to turn from one mode to the other | same | The card grows into the full view as one movement |
| Must tell its story "in the blink of an eye" | Territory Studio, [Creative Bloq](https://www.creativebloq.com/3d/cinema-4d-secrets-iron-mans-interface-61515419) | The state reads from the ring alone, without reading words |
| In real use, too much depth is distracting; film blur confuses people | Cantina Creative, [ProVideo Coalition 2024](https://www.provideocoalition.com/cantina-creative-on-designing-huds-for-movies-and-real-life/) | 3D in the centre only. Text is flat, sharp and still |

Not found: the films' exact colours or typefaces in the designers' own words.
Several sites were blocked or failed (scifiinterfaces.com, Perception's page,
CGW). The colours here come from the user's description and the monitor.

## How it works

**One window, two sizes.**

- *Card*: the corner tile as today (460 x 150, on top, see-through, never takes
  the keyboard). It is what you see nearly all the time.
- *Full*: the whole screen. The core in the middle with the voice waveform
  around it, what you said and what JARVIS is saying under it, the work's steps
  on the left, the code or result on the right, gauges and the redirect box
  along the bottom.

It opens when asked ("open up", "show me what you're doing") or when the card is
clicked, never by itself. It goes back to the card on "minimise", Esc, its
button, or when another program is brought in front of it. The console keeps the
keyboard unless the redirect box is clicked.

**The ring says the state.**

| State | Ring |
|---|---|
| Standing by | dim and still |
| Listening | the waveform follows your voice |
| Thinking | the inner arcs turn |
| Speaking | the waveform moves with JARVIS's voice |
| A yes or no is needed | amber, with the question in words |
| Something failed | red, with what failed in words |
| Work running | the outer ring fills, one arc per step, the current one white |

The outer ring never claims a percentage: a build doesn't know its own length,
so finished steps are lit and the rest stays dark.

**Nothing is lost.** From the card: state, waveform, you / guest mark, what was
heard, subtitles, the tool spinner, alerts (Tavily, Google sign-in). From the
monitor: steps with search and filter, live code and diffs, step details, stop,
redirect, the list to choose what's shown, gauges, the plan's allowance, "What
I'm doing", the demo.

**Look.** Near-black `#010508`, cyan `#2fd4ff`, pale ink `#dcf4ff`, quiet
`#86aebf`, amber `#ffb020` and red `#ff4d63` for alerts only (the monitor's green
"done" becomes a filled cyan marker). Bahnschrift for words, Cascadia Mono for
numbers and code only. Hairline frames, two corners cut at 45 degrees. Glow on
the core, the current step and changes of state, nowhere else.

## How it fits every screen

1. Every size on the page derives from one number, worked out from the window's
   own width and height, so type, spacing and frames grow together.
2. The shape picks the arrangement: *wide* (two side panels), *tall* (stacked: a
   turned screen, half a screen), *small* (one side panel), *card*. Very wide
   screens keep the panels near the centre.
3. *Across the room*: on a TV or projector the type is at least 2.8% of the
   picture's height (Microsoft's TV minimum: 15 of 540), 5% is kept clear at the
   edges, and it shows fewer things: core, words, steps. Code stays off.
4. Windows gives a screen's real size: over 40 inches is a TV; an external
   screen that reports none is taken for a projector. This can guess wrong, so
   "bigger" and "smaller" change it, and it's remembered for each screen.
5. It refits when moved, turned, plugged in or unplugged. A screen that goes
   away brings it back to the laptop as the card.
6. Text too long for its place is shortened at a word; a step that doesn't fit
   is left out whole, never sliced, and the running step always stays.

**The promise is checked by a test.** It opens the page in Edge at 14 sizes with
short, long and Hindi text and every state, and fails if any tile leaves the
screen, overlaps another or cuts a line. A first version ran on the sketch today,
with one set of sample text: it found cut-off speech, and two faults seen by eye
(the ring touching words, a step sliced in half) were added to it. All 14 pass.

## Which screens, exactly

- **Works with this**: anything connected to this laptop, by HDMI or cast from
  Windows. "Put it on the TV" moves it there.
- **Not in this**: opening JARVIS on another device by itself (a TV's browser, a
  phone). That needs a small server on the home network with a password, since
  JARVIS can delete files and run code. The page will take its data through one
  door, so this can come later without redoing it.
- On a big screen others can read what was said. "Hide my words" keeps the ring
  and the steps and drops the text.

## Speed

The rule is unchanged: nothing here may delay a reply.

- The card stays light: no 3D is loaded until the full view first opens.
- The window holds still while Whisper works, as the monitor does now.
- At most 30 frames a second, none when nothing changes.
- Measured before and after, alternating: Whisper's time, Gemini's first words
  and CPU, for card and full. Kept only if replies come no later than today.

## Ways to build it

- **A. One window that changes size (recommended).** One page, one movement from
  card to full. Risk: switching one Windows window between "small, see-through,
  on top" and "full, ordinary" may flicker. So it's tried first, on its own.
- **B. One page in two windows.** Looks nearly the same and is the fallback if
  that trial flickers; the growing movement is lost.
- **C. Keep both and restyle them.** Least work, but still two things.

## Order of work

1. The trial: one window from card to full and back on the real screen.
2. The page: layouts, look, ring, and the fit test, on recorded data.
3. The card moves onto it (the voice loop's calls stay as they are).
4. The monitor moves onto it; the old two are removed.
5. Other screens: TV and projector, "put it on the TV", bigger / smaller.
6. Measurements, `--setup` lines, then the user's live test.

It starts after Phase 10 has been tested and committed, so the two don't mix.
It adds no requests to any model and no paid service.
