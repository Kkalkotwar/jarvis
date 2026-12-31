# Phase 16, hands: plan

Status: written 30 December 2026, waiting for the user's approval. No code yet. File names are
checked again when its turn comes, because phases 11 to 15 change some of them.

**Goal:** the user moves, turns, enlarges and throws away what's on the screen with a hand in the
air.

**How, in short:** the camera of Phase 12 gives pictures; MediaPipe finds 21 points on each hand, on the
device; our own small code turns those points into six gestures; the window of Phase 14 obeys them as if
they were a mouse.

**Spec:** `2026-12-30-roadmap-phases-11-to-20.md`, Phase 16 and choice 9.

## Rules for this phase

- The camera is on only between "hand control" and its end. No video is saved, nothing leaves the
  device.
- Only the owner's voice starts it.
- Voice comes first: while the user speaks, hand tracking rests if it slows Whisper.
- An extra: everything it does can be done by voice too.

**New library:** MediaPipe (listed as Apache 2.0, with versions for this laptop and for ARM). The hand
model's own licence is read at its source before it's built in.

---

## Trial first (about a minute each)

- Pictures a second and load on this laptop; the same on the Pi.
- Whisper's time with tracking on and off, alternating.
- The user's room in the evening: how often the hand is lost at 0.5, 1 and 2 metres.

**It decides:** in Python (`core/camera.live`) or inside the page (MediaPipe also exists for the
browser). Python is the first choice because Phase 12's camera code already opens and closes it safely.
Pass: 15 looks a second and Whisper no slower.

## Part 1. From points to gestures

**New `core/hands.py`**, no camera, no window: `Hands.feed(points, now) -> list[Gesture]`.
`Gesture(kind, phase, x, y, amount)`, with `phase` start, move or end.

| Hand | Rule | Gesture |
|---|---|---|
| Open palm, still for 0.5 s | five fingers out, facing the camera | `ready`; without it nothing else counts |
| Pinch and move | thumb and forefinger closer than 0.25 of the palm; let go at 0.40 | `grab` |
| Two pinching hands apart or together | their distance, compared with the start | `scale` |
| Closed hand turned | angle of the wrist, from 8 degrees | `turn` |
| Swipe | open hand, over 0.25 of the picture in under 0.4 s | `throw`, left or right |
| Point | only the forefinger out, still for 0.3 s | `point` |

- All measured in palm widths, so distance from the camera doesn't matter.
- Points are smoothed little when the hand moves fast and more when it's still (a one-euro filter).
- A hand lost for less than 0.3 s carries on; longer ends the gesture where it is.
- 10 s without a gesture: `ready` is needed again.

**Tests** (`tests/test_hands.py`): recorded points only, no pictures: the user makes each gesture ten
times, and ten minutes of ordinary sitting and typing.
- [ ] Nine of ten of each gesture, the first time.
- [ ] The ten ordinary minutes: none.
- [ ] A trembling pinch doesn't let go and grab again.
- [ ] A hand that vanishes in a grab: the panel stays there.
- [ ] Two people's hands: only the first two are followed, and the first one leads.
- [ ] Left and right hand alike.

## Part 2. Starting and stopping

- "Jarvis, hand control", "let me use my hands", "haath se control", and its end: "stop", "hands off",
  "that's enough". Recognised in code.
- Ends by itself after a minute without a hand, when the window closes, when the laptop locks.
- The window shows "Camera on" and a small drawing of the hand as JARVIS sees it, never the picture.
- "Can you see me?" meanwhile uses the camera that's already open.

**Tests:** [ ] a guest can't start it. [ ] After a minute without hands `camera.is_open()` is False.
[ ] "Stop" ends hand control first, and JARVIS's talking if it is talking.

## Part 3. The window obeys

- `ui/jarvis/hands.js`: a soft point of light follows the hand; what it's over glows.
- `grab` moves a panel, `scale` its size, `turn` the map, a 3D model or the living brain, `throw` closes
  a panel or brings the next one. A thrown panel can be brought back by voice for a minute.
- **Point and speak:** while `point` is on, "open this", "what's this", "close this" mean what's under
  the point. The panel's name travels with the request.
- Hands can't approve anything and can't press "stop the build": those need the voice.

**Tests** (real page, points played into it)
- [ ] Each gesture does its thing to the right panel.
- [ ] "Close this" with nothing under the point: "Point at it and say it again."
- [ ] A panel can't be dragged off the screen for good.
- [ ] Hand and mouse at the same time: no jumping.

---

## Things most likely to go wrong

1. Little light: the points jump. JARVIS says once that it's too dark for hands.
2. Tired arms. All gestures work with the hand low, beside the keyboard.
3. Talking with one's hands sets things off. That's why `ready` comes first.
4. The load. It rests while the user speaks, and drops to 10 looks a second when the machine is busy.

## Tokens

None. "Open this" adds the panel's name to the request.

## Done when

Nine of ten gestures work the first time, and ten minutes of normal sitting and typing trigger none.

## What the user tests

1. Every gesture ten times, sitting as usual.
2. Ten minutes of work with hand control on.
3. "Open this" and "close this" while pointing.
4. In the evening, with only the desk lamp.
