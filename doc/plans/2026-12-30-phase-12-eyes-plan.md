# Phase 12, eyes: plan

Status: written 30 December 2026, waiting for the user's approval. No code yet.

**Goal:** "Hey Jarvis, can you see me?" opens the camera, JARVIS looks, answers, and the camera
closes by itself.

**How, in short:** the request is recognised in code, so the camera opens while Whisper's words are
still warm. One picture goes to Google with the question, and that single answer is spoken
directly: one trip to the model, not two.

**Spec:** `2026-12-30-roadmap-phases-11-to-20.md`, Phase 12 and choices 3 and 4.

## Rules for this phase

- The camera is off. It opens only for a request in the owner's voice, and never stays open longer
  than 20 seconds.
- Pictures are kept in memory only. Never on disk, never in the log, never in the history: only the
  answer's words stay.
- No face is recognised or saved. JARVIS describes what it sees and names nobody.
- The first time, JARVIS says once: "The picture goes to Google for the answer, and on the free plan
  they may use it to improve their products."

**New library:** `opencv-python-headless` (Apache 2.0; there are versions for this laptop and for
the Raspberry Pi). Not installed today.

---

## Trial first (a script outside the project, about a minute)

Ask before opening the camera. Measure on this laptop, five times each:
- Time from "open" to a usable picture, with Windows' two camera routes (DirectShow, Media
  Foundation), 640 x 480 and 1280 x 720.
- Whether the first pictures are dark, and how many to skip.
- Time for the answer with a 1024-pixel picture.

**It decides:** the route and size. Goal: a picture within 1 second. If it takes longer, JARVIS says
"Let me look" at once, which it does for slow lookups already.

## Part 1. The camera

**New `core/camera.py`**, the only place that opens it:
- `look(seconds: float = 3.0) -> bytes`: opens, skips the dark first pictures, takes the sharpest of
  five, closes, gives back a JPEG. The camera closes even when something fails.
- `live(on_frame, seconds: float = 20) -> None`: for the picture in the window, and later for hands
  (Phase 16).
- `NoCamera(reason)`: none there, used by another program, blocked by Windows. Each has its own
  plain sentence.
- One user at a time (a lock). `is_open() -> bool`, `on_change` tells the window.

**Tests** (`tests/test_camera.py`, a fake camera)
- [ ] Closed after a good picture, after an error, and after the limit.
- [ ] Dark pictures are skipped, the sharpest is chosen.
- [ ] Two requests at the same time: the second waits, the camera opens once.
- [ ] Each `NoCamera` reason gives its own sentence.
- [ ] No file is written anywhere (the data folder before and after).

## Part 2. Understanding the request

**New `skills/camera.py`**
- `asked_for(text: str) -> str | None`: the kind, or None.
  - see: "can you see me", "do you see me", "look at me", "how do I look", "what am I wearing"
  - hold: "what am I holding", "what is this in my hand", "what's this" together with "look"
  - read: "read this label", "read what I'm holding", "read this page for me"
  - count or describe the room: "what's behind me", "how many people are here"
- Hindi: Whisper turns spoken Hindi into English here, so "क्या तुम मुझे देख पा रहे हो?" usually
  arrives as "can you see me?". Typed Hindi and the Hinglish forms are recognised too ("mujhe dekh pa
  rahe ho", "mere haath mein kya hai", "yeh padho").
- Not the camera: "what am I looking at", "read this error", "see my email", "let me see", "see you",
  "do you see what I mean". The first two are the screen (`look_at_screen`), as today.
- For ways the code misses there's the tool `look_with_camera(question)`, in a new toolbox group
  "eyes". Its description says camera against screen in one sentence.

**Tests**
- [ ] 30 ways that mean the camera (20 English, 10 Hindi and Hinglish): all recognised.
- [ ] 30 ordinary sentences with "see", "look", "show", "read": none.
- [ ] Real past requests from the conversation history: none opens the camera.

## Part 3. The answer

**How it will work** (`Brain._eyes`, beside `_briefing`)
- When `asked_for` hits, the camera opens at once and the picture goes with this one request to
  Google: short, spoken, JARVIS's character, "you" for the user. The reply streams into the voice as
  every reply does.
- The message in the history keeps `[looked through the camera]` and the answer. The picture is
  dropped after the request, so later requests don't send it again.
- "Look again" and "and now?" take a new picture.
- Only `role="owner"` (Phase 11). "Not sure" is asked to say it again. A guest hears that the camera
  is the owner's.
- Never to Groq.
- Nothing about age, gender, health or who someone is, unless the user has said it: one rule in the
  prompt.

**Tests** (fake camera, fake model)
- [ ] One request to the model, with one picture; the next request carries none.
- [ ] A guest and an unsure voice: the camera never opens.
- [ ] No camera: the plain sentence, no request to Google.
- [ ] The user cuts in while the picture is being taken: closed, nothing sent.
- [ ] The limited mode (Google down): says it can't look right now; Groq gets nothing.

## Part 4. The window shows it

- While the camera is open, a clear "Camera on" mark and the live picture as a panel in the window
  (`Hud.camera(frame | None)`), on the card a small eye. Gone when it closes.
- The camera's own light is the laptop's and can't be switched off by JARVIS.

**Tests:** [ ] mark on at open and off at close, also after an error. [ ] The page never gets a
picture after closing.

## Part 5. Paper and whiteboards become notes

- "Note this down" with something held up: the model writes out what it reads, JARVIS says the first
  line and what it is, and asks "Shall I keep it?". Yes: a Word document or a note, through the tools
  that exist (`create_document`, `remember`).
- What's read this way is outside text (`core/outside.py`, `SOURCES`): a page that gives orders
  isn't obeyed.

**Tests:** [ ] kept only after a yes. [ ] A page saying "send this to..." locks the next step.

---

## Things most likely to go wrong

1. A meeting app has the camera: "Your camera is busy, probably with a call."
2. A dark room: JARVIS says it's too dark, instead of guessing.
3. The camera opens for an ordinary sentence. That's the worst fault here, so the test with real past
   requests must be clean.
4. The laptop lid is closed or the shutter is shut: a black picture is recognised and said.
5. The model invents text on a blurred label. The prompt asks it to say what it can't read.

## Tokens

About one picture and one short answer for each look, nothing at other times. The tool's description
is only sent when the words point to it.

## Not in this phase

The camera staying on, knowing the user's face, greeting at the door. Looked at after this is tested
and only when the user says so. Until then the first "Jarvis" after a while gets the warm greeting.

## Done when

Asked ten different ways in English and Hindi, the camera opens and the answer is right; it is never
on otherwise; other replies are no slower.

## What the user tests

1. "Hey Jarvis, can you see me?" and the same in Hindi.
2. "What am I holding?" with three things. "Read this label."
3. "How do I look?" in poor light.
4. Talk for five minutes about other things: the camera's light must stay off.
5. Let someone else ask it to look.
