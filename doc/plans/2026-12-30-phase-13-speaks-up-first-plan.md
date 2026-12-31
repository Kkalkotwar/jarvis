# Phase 13, speaks up first: plan

Status: written 30 December 2026, waiting for the user's approval. No code yet.

**Goal:** JARVIS tells the user what matters without being asked, at the right moment, and
otherwise keeps quiet.

**How, in short:** one gate that everything JARVIS says by itself must pass. Small sources put news
in; the gate decides: say it now, show it, keep it for later, or drop it. Plain rules, no model.

**Spec:** `2026-12-30-roadmap-phases-11-to-20.md`, Phase 13 and choice 8.

## Rules for this phase

- **Quiet from 12 midnight to 6 in the morning**, only for JARVIS speaking first. It always answers
  when spoken to, at any hour.
- Reminders the user set themselves always sound, on time. They don't pass the gate.
- Never over a reply or into the open microphone: everything is still said in a gap between turns
  (`Jarvis._my_turn`).
- No request to a model to decide whether to speak.

---

## Part 1. The gate

**New `core/alerts.py`**, no audio, the time is passed in:
- `Alert(kind, key, text, private=False, pressing=False, until=None)`. `key` makes "the same thing"
  recognisable: `meeting:<id>:<start>`. `pressing` is for what's useless later.
- `Moment(now, talking, guest_about, last_voice, in_meeting, quiet_until)`.
- `Gate.put(alert, moment) -> "say" | "show" | "hold" | "drop"` and
  `Gate.waiting(moment) -> list[Alert]`.

| Situation | What happens |
|---|---|
| Said before (same key) | drop, for good, also after a restart |
| The user switched this kind off | drop |
| Midnight to 6 | hold; a pressing one is shown on the card |
| The user is in a meeting | hold; a pressing one is shown |
| A guest was heard in the last 10 minutes, and it's private | say only "Sir, you have a note", details to the owner's voice |
| Something else was said by itself in the last 10 minutes | hold, unless pressing |
| Nobody heard for 30 minutes | pressing: say; the rest: hold until the next talk |
| Its time is over (`until`) | drop |
| Otherwise | say |

- What was held is told the next time the user talks, after their answer, in one breath: "While it
  was quiet: the build finished, and Rahul's birthday is today." Three at most, the rest "and two
  more, if you want them".
- Work the user is waiting for in a conversation that's still open counts as an answer. At 2 am, with
  the user talking, the document they just asked for is announced.
- Kept in the table `alerts` (`key, kind, at, outcome`) in `data/jarvis.db`, older than 60 days
  removed.

**Settings:** `alerts.enabled`, `alerts.quiet: ["00:00", "06:00"]`, `alerts.gap_minutes: 10`,
`alerts.kinds` (all on).

**Tests** (`tests/test_alerts.py`)
- [ ] One test for each row of the table, with the exact outcome.
- [ ] 23:59 says, 00:00 holds, 05:59 holds, 06:00 says; quiet hours across midnight ("22:00" to
      "07:00") also work.
- [ ] The same meeting twice, and again after a restart: once.
- [ ] A meeting moved to another time is new.
- [ ] Held news whose time is over is never told.
- [ ] Five held: three told, "two more" offered.

## Part 2. What it speaks about

**New `core/watch.py`**: one thread, each source on its own clock. `Source(kind, every_seconds,
look: () -> list[Alert])`. A source that fails is left alone for a while and never stops the others.

| Kind | Where it comes from | When it's told |
|---|---|---|
| Meeting soon | the calendar already kept fresh by the cache (`core/cache.py`), looked at every minute | 10 minutes before; pressing. With a place: 45 minutes before, too |
| Battery | `psutil`, every minute, not plugged in | at 20%, and at 10% as pressing |
| Finished work | `claude_job_watcher`, `background_watcher` | when it's finished |
| Birthday | people cards (Phase 11) | the first talk of the day |
| Rain | Open-Meteo by the hour, home place | in the morning if 60% or more between 9 and 20 h; and before a meeting with a place |
| Google sign-in ending | `google_signin_watcher` | as today |

- The three watchers in `jarvis.py` that speak today go through the gate too. `reminder_watcher`
  doesn't.
- Not signed in to Google, or no internet: that source is silent, no error is spoken.

**Tests** (fake calendar, battery and weather)
- [ ] A meeting at 15:00: one alert at 14:50, none at 14:51.
- [ ] An all-day event and one the user declined: none.
- [ ] Battery 21, 20, 19, plugged in, 20 again: one alert, then a new one after charging.
- [ ] Rain 59%: none. 60%: one in the day, not one for every hour.
- [ ] A build finished at 3 am while nobody talks: held, and told at 9.
- [ ] A reminder at 3 am sounds at 3 am.

## Part 3. The user steers it

- "Stop telling me about the battery", "don't tell me about rain any more", "you can tell me again":
  recognised in code, kept in `state`; the tool `alert_settings(kind, on)` for other wordings.
- "Quiet for an hour", "don't disturb me until six": `quiet_until`. "What did I miss?" tells
  everything that waits.
- In a meeting: from the calendar (an event now, with other people in it). "I'm in a meeting" works
  too.

**Tests**
- [ ] Ten wordings, English and Hinglish; "tell me about the battery" doesn't switch anything.
- [ ] After "quiet for an hour" even a finished build waits; a reminder still sounds.
- [ ] Only the owner's voice can change it or hear what waits.

## Part 4. On the window

- `Hud.alert` as today for what's shown. A small dot with a number when something waits.
- With a guest about, the card shows "a note", never the text.

**Tests:** [ ] the text isn't in what the page is sent while a guest is about.

---

## Things most likely to go wrong

1. Too much talk. The live test counts: every alert is written to `data/alerts.log` with why it was
   said, so one that annoyed the user can be traced to its rule.
2. The laptop slept through the meeting time: on waking, an alert whose time is over is dropped, not
   read out late.
3. The user is on a call that isn't in the calendar. JARVIS can't know. "Quiet for an hour" is the
   answer today.
4. A guest hears a private line because the voice check hadn't heard them yet. Private kinds
   (calendar, documents) are said in few words by default: "Your meeting is in ten minutes", no
   names.

## Tokens

None for deciding. The calendar and the weather are fetched without a model.

## Latency

Nothing here runs in a turn. The watching thread sleeps between looks. Measured before and after:
first word on ten requests, no change expected.

## Done when

A normal day has only alerts the user was glad to get.

## What the user tests

1. A test meeting 12 minutes ahead; leave it alone.
2. Unplug the laptop near 20%.
3. Ask for a document and keep talking.
4. "Stop telling me about rain", then "what did I miss?".
5. A reminder set for just after midnight.
