# Always listening, anywhere: design

29 December 2026. Status: waiting for the user's yes. No code yet.

## What the user asked for (29 Dec)

- No more "press ENTER", and no closing after a few seconds of quiet: once a
  conversation starts it stays active, like a phone call.
- A simple wake word that works whatever the voice or pronunciation.
- The same performance in a car, on a bike, in traffic, while walking, at a
  party or in a meeting, with other people talking.

## Why it happens today

- `wake_word.mode` is `"push"` in `config.yaml` (since the first version, for
  testing), so JARVIS waits for ENTER.
- `voice.wait_for_speech_seconds` is 5: five quiet seconds end the conversation.
- "Hey Jarvis" is already built (openWakeWord, on this laptop) but switched off.
  The note beside `sensitivity` is backwards: higher makes it harder to wake.

## Measured today

Ten Microsoft voices (Indian English, Hindi, Marathi, British, American,
Australian), 82 clips, noise mixed in by computer. Made-up noise and few clips:
a guide, not a promise. dB = how much louder the speaker is than the noise.

The wake word, heard by the installed model at its present setting (0.6):

| | Clean | Noise (8 dB) | One other person (6 dB) |
|---|---|---|---|
| "Hey Jarvis" | 8 of 10 | 8 of 10 | 4 of 10 |
| "Jarvis" alone | 3 of 10 | 3 of 10 | 0 of 10 |
| Woken wrongly by "Hey Travis" | 4 of 9 | 3 of 9 | 3 of 9 |

Whisper, asked whether the same clips hold the name:

| | Clean | Car (5 dB) | Crowd (5 dB) |
|---|---|---|---|
| "Hey Jarvis" | 10 of 10 | 9 of 10 | 5 of 10 |
| "Jarvis" alone | 10 of 10 | 10 of 10 | 9 of 10 |
| Taken in by "Hey Travis" | 0 of 9 | 0 of 9 | 0 of 9 |

Words Whisper got wrong in whole sentences (9 a row):

| | 10 dB | 5-6 dB | 0 dB (as loud as you) |
|---|---|---|---|
| Car | 3% | - | 12% (77% at -5 dB) |
| Crowd | 1% | 21% | 94% |
| One person beside you | - | 37% | 55% |

The wake model takes 2.2 ms per 80 ms of sound: about 3% of one processor core.

## The design

**1. The wake word is "Jarvis".** "Hey Jarvis" and "Okay Jarvis" work too, and so
does one breath: "Jarvis, what's my battery at?". Two steps: the small model, set
to notice easily, picks out possible calls, then Whisper checks the name. Nothing
leaves the laptop. Still to prove before it's kept: how often an hour of ordinary
talk or television wakes it, and what the checks cost on battery.

**2. A conversation stays open.** No ENTER at all (it still works as a shortcut).
It closes on "bye" or "that's all", or after 5 quiet minutes
(`voice.conversation_minutes`), and then "Jarvis" opens it again. Quiet costs
nothing: no requests are sent. "Hold on" pauses it until "Jarvis". The card
always shows whether it's listening.

**3. It follows the owner's voice.** In an open conversation other voices are
ignored, using the voiceprint, unless they say "Jarvis". Too short to tell counts
only just after JARVIS has spoken. A request ends when the owner stops, even if
the room carries on. After a gap, a sentence plainly meant for someone else gets
no reply (decided in the same request, not an extra one).

**4. It knows when it didn't hear well.** Garbled speech isn't sent as a guess:
"Sorry, it's loud here. Say that again?", once. Steps that ask first still need
the owner's clear "yes, go ahead". In noise the level is measured all the time,
not only at start-up, and Whisper `small` may take over (more accurate, about
2.5 s slower) only if it proves better on noisy recordings.

**5. Noise removal is tried, not assumed.** Published tests mostly find that
cleaning the sound first makes Whisper worse
([2512.17562](https://arxiv.org/abs/2512.17562),
[2603.04710](https://arxiv.org/abs/2603.04710)). One free local filter gets a
measured trial and stays only if fewer words are wrong and replies aren't later.

## What can't be promised

The same performance everywhere isn't possible with the laptop's own microphone:
once the noise is as loud as the voice, the words are lost before any software
sees them. What changes that is a microphone near the mouth.

| Place | Laptop's microphone | Headset or earbuds with noise cancelling |
|---|---|---|
| Room, office, quiet car | good | good |
| Car with music, traffic, meeting | usable, asks again at times | should be good |
| Party, someone talking beside you | poor | should be usable |
| Walking, on a bike | not practical with a laptop | needs JARVIS on a phone (a later step) |

The headset column is an expectation, not measured. JARVIS will switch to a
headset when one is connected, and back when it goes.

## How it's tested

A noise bench of saved clips: car, traffic, wind, crowd, one talker, music, each
at four levels, run before and after every change. Then the user's own voice in
three real places. Kept only if a quiet room is no slower and no less accurate.

## Order of work

1. Conversation stays open; no ENTER. 2. "Jarvis" with the two-step check.
3. Following the owner's voice. 4. Headset switching. 5. Noise bench, "say that
again", trials of `small` and of noise removal. 6. The user's live test.
