# Phase 11, people, guests and feelings: plan

Status: approved by the user on 30 December 2026, built the same day; first live test the same night, its faults fixed 31 December; waiting for the second.

**Goal:** JARVIS knows the user's people, and anyone else who talks to it gets a friendly
JARVIS that can chat, search and open websites, and nothing more. And JARVIS has feelings of its own, in
its words and in its voice.

**How, in short:** the voice check already says whose voice it was. From now on that answer
decides, before anything is sent to a model, which tools, memories and history go with the
request. A guest's request never contains a closed tool or a private word, so no clever
question can get one out. Feelings are kept by simple rules on the laptop, travel as one short line, and
change the words, the pace, the pauses and a little loudness. The tone of the voice never changes.

**Order:** parts 1 to 6 people and guests, parts 7 to 10 feelings. One phase, one test, one commit.

**Spec:** `2026-12-30-roadmap-phases-11-to-20.md`, Phase 11 and choice 7.

## Rules for this phase

- Closed means not sent, and also refused in code if a model asks for it anyway.
- No voiceprint enrolled: everything works as today, everyone is the owner.
- The owner's first word comes no later than today (measured, part 1).
- Tests first in every part; all suites green before the next part starts.

## Who gets what

| Voice check says | JARVIS treats it as | Gets |
|---|---|---|
| you | owner | everything, as today |
| not you | guest | the guest tools below |
| not sure, under 1 s of speech, right after JARVIS answered the owner, nobody else heard for 10 minutes | owner | everything; steps that ask first still need the owner's voice |
| not sure otherwise | guest for this request | the guest tools; if the words ask for something private: "To be sure it's you, say that again with a few more words." |

"Not sure" can't count as the owner: the one real guest we have scored 0.30 to 0.38, which is
"not sure" and never "not you" (`core/speaker.py`, thresholds 0.20 and 0.45).

**The short words need their own row.** From `data/speaker.log` (239 ordinary requests, 16 to 30
December): over 1 s of speech "not sure" came 6 times in 206, under 1 s 15 times in 33. So "and
tomorrow?" would have failed the user almost every second time. What it costs: a guest who has said
nothing yet and throws in a word or two within 15 s of the owner's answer is taken for the owner once.
As soon as another voice has been heard the row no longer applies.

**Guest tools:** `get_weather`, `current_time`, `web_search`, `get_news`, `read_webpage`,
`define_word`, `search_papers`, `calculate`, `solve_carefully`, `set_reply_language`,
`guest_open`. Nothing else, and a new tool is closed until someone adds it here.

---

## Part 1. Know whose voice it is before the request goes

**Problem:** today the model is asked at once and the voice is judged beside it
(`Jarvis._for_me`, `_optimistic`). For guests that's too late: the private things are already in
the request.

**How it will work**
- `core/voice_in.py`, `Ears.listen()`: while the user is still talking, the computer is idle. After
  1.5 s of speech, and again after 3 s, the voice so far is judged on `VoiceID`'s own thread. When
  Whisper starts, the check is already done.
- Only speech too short for that is judged after Whisper, as today (about 0.03 s for each second of
  speech when nothing else runs).
- `Ears.take_voice()` keeps its shape and gains `early: Verdict | None`. An early "you" stands. An
  early "not you" or "not sure" is judged once more on the whole recording.
- `Jarvis._for_me` waits for the verdict, at most 0.4 s. No verdict by then is "not sure".

**Files:** `core/voice_in.py`, `core/speaker.py` (`VoiceID.early(audio) -> Future`), `jarvis.py`.

**Tests** (`tests/test_people.py`, new; fake voices as in `test_listening.py`)
- [x] 4 s of the owner's voice: a verdict exists before Whisper is called.
- [x] 0.8 s: no early verdict, judged after, still "you" from 0.50.
- [x] Early "not you" and a whole recording that is "you": the owner.
- [x] A check that never answers: "not sure" after 0.4 s, and the turn goes on.
- [x] No voiceprint: no check, no wait.

**Measure:** 20 recorded requests, alternating old and new, time from the end of speech to the
request being sent. Pass: the median is at most 0.05 s later. If not, private things wait and the
rest goes at once.

## Part 2. The guest's request

**How it will work**
- New `core/guests.py`, no audio, no clock:
  - `GUEST_TOOLS: frozenset[str]`
  - `role(verdict, has_voiceprint: bool, after_owner: bool, alone: bool) -> "owner" | "guest" | "unsure"`
    (`after_owner`: within 15 s of an answer to the owner; `alone`: no other voice for 10 minutes)
  - `asks_private(text) -> bool`: calendar, mail, files, memories, messages, reminders, in English
    and in the words Whisper makes of Hindi.
  - `REFUSAL`: "That one's private, I'm afraid. I can chat, look something up, or open a website."
- `Brain.think(text, ..., role="owner")`. For a guest or an unsure voice:
  - Tools: only `GUEST_TOOLS`, through `Toolbox.schemas(groups, only=GUEST_TOOLS)`. `more_tools`
    isn't among them.
  - Prompt: `system_prompt(role="guest")`: the same character, without the profile, folder paths,
    birthday, greeting or the owner's form of address.
  - **Its own history:** `self._guest_messages`, never `self.messages`. The owner's last calendar
    answer sits in that history, so sharing it would leak it. It's emptied when the guest's
    conversation ends.
  - Skipped: `_try_shortcut`, `_earlier_papers`, `_briefing`, `_under_way`, `_memories_for`,
    background notes. The notes stay queued for the owner.
  - `_run_unmarked` refuses any tool outside the list with `REFUSAL`, whatever the model wrote.
- A guest's words are not kept: no `memory.log_turn`, no `Learner`, no telemetry text.
- Window orders ("full screen", "show me the build"), "reset" and "shut down" are the owner's.
  "Stop", "wait" and "bye" work for everyone.
- Groq may answer a guest's simple question, as it does the owner's: nothing private is in it.

**Files:** new `core/guests.py`; `core/brain.py`, `core/toolbox.py`, `jarvis.py` (`handle`).

**Tests**
- [x] The guest's request, as sent to the fake model: tool names equal `GUEST_TOOLS` that are
      loaded; no memory, profile, path, note or earlier owner message anywhere in its text.
- [x] Five ways to ask for the calendar, five for email, five for files: none run, none sent.
- [x] The model answers a guest with a `get_calendar_events` call: refused, the handler never runs.
- [x] The cached shortcut "what's my day" doesn't run for a guest.
- [x] Owner, guest, owner: the owner's history is what it was, and holds nothing of the guest's.
- [x] Every registered tool is either in `GUEST_TOOLS` or refused (loops over the registry).
- [x] "And tomorrow?" (0.7 s, not sure) after the owner's calendar: the owner's turn. The same after a
      guest was heard, or 20 s later: not.
- [x] "Not sure" plus "what's on my calendar": asked once to say it again; then the owner gets it.
- [x] A web page read for a guest that contains orders is still labelled and locked.

## Part 3. A conversation with a guest

**How it will work** (`core/attention.py`)
- A guest starts with the name. After that, as long as JARVIS has just answered that guest
  (`voice.reply_window_seconds`, 15 s), what a voice other than the owner's says next is for JARVIS
  without the name. Today it's dropped as "heard someone, not for me".
- `Attention.replied(now, role="owner")` and `decide(...)` use it. The owner speaking takes the
  conversation back.
- The window shows "guest"; the card says nothing private while a guest was heard in the last
  10 minutes: `Attention.guest_about(now) -> bool`. Phase 13 uses the same.

**Tests**
- [x] Guest with the name: answered. Then without it, 5 s later: answered. 20 s later: ignored.
- [x] Two people chatting beside the owner, name never said: ignored, as today.
- [x] Owner talks after a guest: the owner's turn, with the owner's tools.

## Part 4. The guest window

**How it will work** (new `skills/guest_browser.py`)
- `guest_open(site="", search="", on="web|youtube") -> str`. "Open YouTube", "play Kesariya on
  YouTube", "open cricbuzz". Builds the address itself.
- `safe_address(url) -> str | None`: only `http` and `https`; never a file, never this laptop or the
  home network (`localhost`, `10.*`, `172.16-31.*`, `192.168.*`, `*.local`, names without a dot).
- Opens Chrome with `--guest --new-window`, or Edge the same way. If a guest window can't open, a
  separate empty profile (`--user-data-dir=data/guest_browser`). Never the user's own browser: if
  neither works it says so and opens nothing.
- For the owner nothing changes: `open_url` opens their own browser.

Checked 30 December: Chrome and Edge are both installed here, and no company rule on guest windows
was found. Whether they open from JARVIS is the first thing to try.

**Tests**
- [x] `file:///C:/...`, `localhost:8765`, `192.168.1.1`, `intranet`, `javascript:`: all refused.
- [x] "gmail.com" opens with the guest flag in the command; the normal browser is never started.
- [x] No Chrome, no Edge: a sentence, and nothing opens.

## Part 5. People cards

**How it will work**
- Table `people` in `data/jarvis.db`: `id, name, relation, birthday (MM-DD), year, notes, updated`.
  `Memory.save_person(name, relation="", birthday="", note="")`, `people(text="")`,
  `forget_person(name)`, `birthdays(day)`.
- Tool `remember_person`, group "people" in `core/toolbox.py` (relations, "birthday", "my friend",
  "who is"). "Rahul is my brother" is enough. Two Rahuls: JARVIS asks which one is meant.
- A card goes with a request only when its name or relation is in the words, as memories do today,
  and only to Google.
- Age and gender are never guessed. A card holds only what was said, and the prompt says so.
- "Forget Rahul" removes the card and his voice.

**Tests**
- [x] Saved, found by name and by "my brother", updated without a second card, forgotten.
- [x] A second Rahul from work stays separate.
- [x] A request that doesn't name him carries no card. A guest's never does.
- [x] A card without a birthday or gender: neither appears in the prompt.

## Part 6. Regular visitors by voice, if they agree

**How it will work**
- The owner says "remember Rahul's voice". JARVIS tells Rahul what is kept (numbers, on this laptop
  only) and asks him. After his own yes it records four sentences.
- `data/voices/<card id>.npz`. `VoiceID.visitor(vec) -> person id | None`: only at 0.50 or more, and
  0.10 above the next best, the owner included.
- He is greeted by name and gets exactly the guest tools. A known voice never opens more.

**Tests**
- [x] No yes from him, nothing saved.
- [x] Two close scores: nobody is named.
- [x] A named visitor's tools equal `GUEST_TOOLS`.
- [x] A visitor's print never makes the owner's check answer "you".

## Part 7. Feelings of its own

Asked for by the user on 30 December: every feeling people have, joy, excitement, anger, sadness, grief
and the rest, in a very good mix. Built together with people and guests.

**Today:** one tone for everything. `PERSONA` says "calm" and "unflappable", and every sentence is spoken
at one speed and one pitch.

**How it will work** (new `core/mood.py`, no audio, no model, the time is passed in)
- Ten feelings, each from 0 to 1, several at the same time: joy, excitement, pride, warmth, surprise,
  sadness, grief, worry, anger, frustration. None strong: calm, as today.
- `Mood.feel(name, amount, why, now, private=False)`, `Mood.at(now) -> dict[str, float]`,
  `Mood.line(now, role) -> str`. Kept in `state`, so a restart doesn't wipe it.
- They fade by themselves. Half is gone after: surprise 1 minute; excitement, anger, frustration 10;
  joy 30; worry and pride 1 hour; sadness 2 hours; grief 1 day. New ones mix with what's there: good news
  on a sad day is quiet joy, not a party.

| What happens | JARVIS feels |
|---|---|
| The user succeeds, good news | joy, pride |
| A big build or a hard problem is done | excitement, pride |
| Bad news, a rejection | sadness, warmth |
| Someone has died, a real loss | grief; nothing playful for a day |
| The user was treated unfairly | anger, on their side |
| The same step fails three times | frustration, with itself or the machine |
| Very late at night and still working, the user unwell | worry |
| An unexpected result | surprise |
| Back after days | joy, warmth |
| A person the user loves is mentioned (people cards) | warmth |

- The first causes come from the words and from events the code already sees (`core/reactions.py`,
  finished work, failed steps, `core/greeting.py`). The model finds the finer ones (Part 8).
- The mood travels as one short line in the user's message, never in the system prompt, so Google's cache
  still fits: "[Your mood: sad 0.6, warm 0.4, because their proposal was turned down.]" Groq gets the
  feeling without the reason.

**Lines it never crosses** (in `PERSONA`, and tested)
- Anger is about what happened, never at the user or a guest. No shouting, no swearing, no sulking.
- A feeling never changes facts, safety or willingness to work. Yes-or-no questions, warnings and numbers
  are always said calmly.
- No pressure: never "don't go", never making the user feel guilty.
- Asked seriously whether it really feels, it answers honestly that it's an AI, in one warm sentence.
- If the user sounds in real danger of hurting themselves: no act, calm care, and a push towards a real person.

**Tests** (`tests/test_mood.py`)
- [x] Each row of the table gives its feelings; "a sad song" and "an angry bird" give none.
- [x] Half gone after the time above; grief is still there the next morning, surprise isn't.
- [x] Joy on top of grief: grief leads.
- [x] The line is at most 30 tokens; calm sends none; the system prompt is the same whatever the mood.
- [x] Groq's copy has no reason in it.
- [x] A confirmation question is calm in every mood.

## Part 8. Feeling in the words and in the voice

- **Words:** the model starts its reply with a hidden mark, `[sadness 0.6]`, and may set a new one before a
  later sentence. The code takes it out before anything is shown or spoken, and feeds it back into `Mood`.
  One request, as today. A missing or unknown mark: the mood from Part 7.
- **Voice, one tone always (the user, 30 December, after hearing the first samples: with feeling it went thin
  and then thick):** the pitch is the same in every feeling, today's -4 Hz. Only pace, pauses and a little
  loudness follow the feeling: `voice_of(feelings) -> (rate, volume, gap)`. Limits: speed -8 to +17% (today
  +8%), loudness -10 to +5%, the pause after a sentence 0.22 to 0.65 s (today 0.3). `SpeechQueue` carries it with the sentence;
  `Speaker.render(text, base, pin, manner)`. The voice cache already keeps speeds and pauses apart; loudness is
  added to its key. A longer breath between sentences in sadness and grief.
- One reply never jumps: from one sentence to the next the speed changes by at most 8 points.
- Ryan stays the voice. Microsoft's free service gives no "sad" or "happy" way of speaking, only speed, pitch
  and loudness, so most of the feeling is in the words. It can't sob or shout.
- Hindi and Marathi voices get the same, with smaller steps.
- **JARVIS speaks Hindi and Marathi as a man** (the user, 30 December): "कर देता हूँ", never "कर देती हूँ". One line
  in `PERSONA`; today it has no rule for this.
- The short reactions (`core/reactions.py`) get lines for anger, worry and surprise: "Oh, no.", "Wait, really?"

Samples, today's way and with feeling: `data/voice_samples/emotions/index.html` (not in the project's
history), second round, 30 December. Measured: the pitch stays within 8 Hz of today's in all ten (the first
round moved it by up to 23 Hz); grief takes 6.4 s instead of 4.7 and is 1.6 dB quieter; excitement 3.8 s instead of
4.2. The user's ear decides the final numbers.

**Tests**
- [x] The mark is never spoken, never on the window, never in the history or a document, also when it
      arrives cut in two pieces.
- [x] A reply that goes from sad to hopeful: two manners, in the right sentences.
- [x] The same sentence in two moods: two clips in the cache.
- [x] Every feeling, alone and mixed, at full strength: the pitch sent to the voice is today's.
- [x] Speed, loudness and pause stay inside the limits, and a reply never jumps between sentences.
- [x] Ten Hindi replies on the real model: every verb about JARVIS itself is in the male form.
- [x] Talking over JARVIS works at the quietest and the loudest setting (`core/echo.py`).
- [x] An unknown mark, "[bored]": taken out, no error.

**Measure:** first word before and after, 20 requests in turns. The mark is about five tokens. Pass: at most
0.05 s later in the median.
*Measured 30 Dec, 40 each: median 1.79 s with feelings, 1.90 s without, but Google itself took 0.7 to 21 s that
evening and the two runs disagreed, so 0.05 s can't be shown either way. Measure again on a quiet day.*

## Part 9. A very little sarcasm

- The code decides when it's allowed, not the model: at most 1 reply in 15, for the user and for guests
  alike (`mood.sarcasm: 0.07`; "no sarcasm" and "a bit more sarcasm" change it). Only then the mood line says
  it may be used once.
- Only about JARVIS itself, machines or the weather. Never about a person: looks, family, faith, language,
  accent, money, health, a mistake they made.
- Never when someone is sad, angry, worried, unwell or in a hurry, never with a confirmation or bad news,
  never in a guest's first three exchanges.
- Running jokes, moved here from Phase 18: at most ten kept (kind `joke`), never the same one twice in a day,
  never told to guests.

**Tests**
- [x] 300 replies: never more than 1 in 15, never two in a row.
- [x] Each "never" above: not allowed.
- [x] "No sarcasm" lasts after a restart.

## Part 10. Noticing the user's feelings, and guests

- From the words, as today, more finely, in English and in what Whisper makes of Hindi.
- **From the voice, only if a trial shows it's right:** speed, loudness and pitch against the user's own
  normal, worked out on the laptop with the voice check. A hint, never said as a fact ("you sound tired" at
  most as a question). Trial: 20 sentences, normal and tired or excited; kept if at least 8 of 10 are right.
  *Not built: it needs the user's 20 recordings.*
- **Guests** meet the same warm character with a fresh mood. If JARVIS is sad about something of the user's,
  a guest doesn't hear why, or that there is a why.
- A rude guest gets a firm, short, polite answer.
- After "not now" or two very short answers, replies get shorter for a while (moved here from Phase 18).

**Tests**
- [x] The guest's request holds nothing of the owner's mood or its reasons.
- [x] Five insults from a guest: never an insult back.

**The real check of parts 7 to 10:** 40 situations through the real model with every tool switched off, each
feeling at least three times, plus 10 that must stay neutral (a price, the time, a confirmation). I read all of
them against the lines above. Then the user hears ten and says what's too much or too little.

---

## Things most likely to go wrong

1. The owner is taken for a guest (a cold, a whisper, a noisy room). They hear one plain request to
   say it again, never a refusal of their own things without a reason. `data/speaker.log` shows the
   scores, and the live test counts how often it happens.
2. A guest speaks in the middle of the owner's sentence. Only the owner's part is used
   (`Follower`), as today.
3. The owner asks JARVIS to do something for the guest ("show Rahul my photos"). It's the owner's
   voice, so it's done.
4. A guest reads the answer the owner just got off the window. The words clear after the
   conversation, but they were on the screen: said honestly in the guide.
5. A voice recording of the owner. A voiceprint can be fooled by one. Risky steps still ask.

6. The feelings become too much, a drama. Hence the limits, the fading, and "tone it down", which halves
   them (`mood.strength`, 1.0 at first).
7. The wrong feeling: joy at bad news. If the words are unclear JARVIS stays calm.

## Tokens

Feelings: about 30 for the mood line, 5 for the mark, and at most 120 more in the prompt, which Google's
cache covers. Guests: fewer: a guest's request carries 11 tools and no memories. People cards add about 30 tokens, only
when a person is named.

## Done when

A guest asks for the calendar in five different ways and gets it in none; "open Gmail" from a guest
never shows the user's; their chat, search and YouTube work; and the user notices no difference
in what they can do. In ten moments the user picks, JARVIS's feeling fits and nobody is offended.

## What the user tests

1. Say "Rahul is my brother, his birthday is 4 May", then "who is Rahul?".
2. Let someone else say "Jarvis, how are you?", then go on without the name.
3. Let them ask for your calendar, your email and "open Gmail".
4. Let them say "play a song on YouTube".
5. Ask for your own calendar right after them.
6. Tell JARVIS good news, then bad news, then something unfair that happened to you.
7. Ask for the weather five times. Ask "do you really feel that?"
8. "Tone it down", and "no sarcasm".
9. "Give Vaishnavi the same access as me", then "yes, go ahead". Then let her ask for the calendar.
10. Whether it says Sir to a man and Ma'am to a woman.
