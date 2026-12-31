# Phase 19, everywhere: plan

Status: written 30 December 2026, waiting for the user's approval. No code yet. The glass screen and
more rooms are for later; this plan is made firm when the user wants to start them.

**Goal:** JARVIS in more than one place: other rooms, any TV or tablet, the phone's camera, and one day
the big glass screen.

**How, in short:** Phase 15 already lets several devices talk to one brain. This phase decides which of
them answers, makes adding and removing them simple, and tries the glass small before it's built big.

**Spec:** `2026-12-30-roadmap-phases-11-to-20.md`, Phase 19.

## Rules for this phase

- Every device has its own key and can be locked out alone.
- One voice, one answer: never two rooms at once.
- Nothing is bought without a price and a yes; parts are one-time costs. The monthly cost doesn't grow
  with rooms.

---

## Part 1. More rooms

- A room is a copy of the first: same program, own Raspberry Pi, own name ("study", "bedroom"). A prepared
  memory card, then pairing from the phone.
- **Who answers:** two rooms hear "Jarvis". Each sends how clearly it heard it; the brain waits 0.15 s and
  gives it to the clearest. With one room there's no wait.
- The conversation follows the user: say "Jarvis" in the next room and it goes on there.
- Announcements where the user was heard last. "Tell the bedroom that dinner is ready."
- Each room has its own quiet hours and may be set to never say private things.

**Tests** (`tests/test_rooms.py`)
- [ ] Two rooms 0.05 s apart: one answers. One room: no wait added.
- [ ] A room that drops out in the middle: the other can go on.
- [ ] A private alert in a room marked "shared": "a note", no text.

## Part 2. Any screen

- A TV or tablet opens the page's address and shows a code; "show it on the living room TV" in the owner's
  voice pairs it.
- A screen only shows. It can't approve, and shows nothing private unless allowed.
- Big type at a distance exists already (`core/window.far`). Smart TVs have old browsers: the flat picture
  is used where 3D doesn't work.

**Tests:** [ ] a code works once, for 5 minutes. [ ] An unpaired screen shows only its code. [ ] The page
in 3D and flat at TV sizes.

## Part 3. The phone's eyes

- "What is this?" on the phone: its camera, by Phase 12's rules: opened by the user, one picture, not kept.

**Tests:** [ ] the picture is nowhere on the server afterwards.

## Part 4. Devices under control

- A panel "my devices": name, last seen, lock out, rename. "Lock out my phone" from any device with the
  owner's voice; it works within a second.

**Tests:** [ ] a locked device in the middle of a conversation is cut off. [ ] The last trusted device
can't lock itself out by mistake: it asks twice.

## Part 5. The glass screen, about 55 inches

Later, and built by the user. Nothing to program but touch: the page fits every size.

**First a sample of about 30 cm**, each way once, looked at in the evening and by day:

| Way | Good | Not so good |
|---|---|---|
| Projector on glass with a special film | really see-through, light, big for the money | needs a dark room and space behind |
| TV or panel behind tinted glass | bright by day, sharp, simplest to build | black, not see-through |
| Transparent display | the film look | very expensive at this size |

- Touch: an infrared frame round the edge, or the hands of Phase 16.
- Safety: hardened glass, a firm frame, air for the heat, no open mains wires. Someone who knows checks the
  mounting before it hangs.
- Prices are looked up on that day. The sample decides; then the parts list and drawings are made.

**Test:** [ ] a touch in each of nine places lands within 1 cm.

---

## Things most likely to go wrong

1. Two rooms answer one another: each knows JARVIS's own voice (`core/echo.py`), and a room that hears an
   announcement being played elsewhere ignores it.
2. A TV left logged in at someone else's place. Screens forget their key after 30 days without use.
3. The big glass is bought before the sample. Don't.

## Tokens

None more: one answer, wherever it's heard.

## Done when

The user asks on the phone and the laptop does it; the right room answers; and a device without a key gets
nothing.

## What the user tests

1. Two rooms, standing between them.
2. The page on a borrowed TV.
3. Locking out a device and trying it.
