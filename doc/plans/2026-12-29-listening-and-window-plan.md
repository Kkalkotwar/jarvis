# Always listening + one window: build plan

Specs: `doc/specs/2026-12-29-always-listening-design.md`,
`doc/specs/2026-12-29-one-window-design.md`. Approved by the user 29 Dec
("build everything together"). On main, uncommitted, beside Phase 10 (a copy of
Phase 10 as it was is kept outside the repo). Tests first; no commits: the user
commits after testing. Latency: nothing here may delay an ordinary reply.

Measured first (29 Dec): Whisper's average log-probability under -0.9 = almost
always garbage (car -5 dB, crowd 0 dB), above -0.88 = mostly right; the small wake
model alone hears "Jarvis, open Chrome" 4 times in 10 even at 0.06.

## Half one: listening

- [x] L1 `core/attention.py` (no audio): `called(text, name, spellings)` -> None or
  the words after the name; `Attention.decide(text, who, sure, cut_in, now)` ->
  answer / ignore / again / pause, plus `aside` (maybe not meant for JARVIS).
- [x] L2 `Endpointer`: waiting isn't recording (60 s counts from the first word);
  in a noisy room, "speech" must stand out from the background; quiet rooms
  unchanged.
- [x] L3 `Ears.listen(wait=, give_up=)`, `last_timing["sure"]`; `Ears.wait_for_name()`:
  speech begins -> the first words checked by Whisper -> the same recording carries
  on as the request. ENTER still works as a shortcut.
- [x] L4 `Jarvis.run_voice`: a conversation stays open `voice.conversation_minutes`;
  announcements take their turn during it (`_my_turn`).
- [x] L5 whose voice: judged before the request goes out only when someone else has
  been heard, or after a gap; otherwise as now, while Gemini thinks.
- [x] L6 "(quiet)": the model's answer to words not meant for it is never spoken or kept.
- [x] L7 teach it your "Jarvis": `--teach-name`; `--setup` lines.
- [x] L8 a headset plugged in or out: the microphone follows Windows' default.
- [x] L9 noise bench (`tests/noise_bench.py`); trials of `small` and one noise filter.

## Half two: the window

- [x] W1 trial: one window from card to full and back.
- [x] W2 `ui/jarvis/` page: layouts, ring, panels, on recorded data; fit test at 14 sizes.
- [x] W3 the card moves onto it (`core/hud.py` calls unchanged).
- [x] W4 the monitor moves onto it; `ui/monitor/` page and the HUD's page removed.
- [x] W5 other screens: across-the-room size, move, bigger / smaller, hide my words.
- [x] W6 measurements, docs, `--setup`, all suites.

## Review focus

1. A name said in ordinary talk ("I told Jarvis...") must not open a request.
2. A reminder due during a quiet open conversation is still spoken on time.
3. A yes/no answer is never dropped by the new "whose voice" rules.
4. With no voiceprint (a new user of the open-source version) it all still works.
5. The microphone disappearing mid-conversation recovers by itself.
