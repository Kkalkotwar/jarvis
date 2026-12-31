# JARVIS roadmap: phases 11 to 20

30 December 2026. Status: every phase has been talked through with the user and settled
(19 as far as it can be now: one room first; more rooms and the glass screen later).
No code yet. Each phase has its own detailed plan beside this file; building starts, one
phase at a time, after the user has approved them.

**The aim:** a JARVIS that feels like Tony Stark's: it knows who is there, speaks
up when it matters, looks alive, sees, follows your hands, and gets big jobs done.

(The old "Phase 13, sci-fi HUD" was built early, on 29 December, as the one
window. So number 13 is free again.)

## All phases at a glance

| Phase | Name | What you get | Needs first |
|---|---|---|---|
| 11 | People, guests and feelings | Knows your people; guests get a safe, limited JARVIS; it has feelings of its own | - |
| 12 | Eyes | Opens the camera when you ask: "can you see me?", "what am I holding?" Greeting you as you walk in comes later | 11 |
| 13 | Speaks up first | Tells you about meetings, battery and finished work without being asked | 11 |
| 14 | The living screen | The film look: a moving core, panels that open with each answer, sound | - |
| 15 | Brain to the cloud | JARVIS is always on, in your room on a Raspberry Pi and on your phone; your laptop can be off | 12, 14 |
| 16 | Hands | Grab, turn, zoom and throw away panels with your hand in the air | 12, 14 |
| 17 | The workshop | 3D models you can turn, take apart and ask about | 14, 16 |
| 18 | Big jobs | One sentence starts a whole chain of steps: "get me ready for work" | 13 |
| 19 | Everywhere | The big glass screen, more rooms and other screens | 15 |
| 20 | Open source release | Anyone can install it; nothing private is in it | the rest |

**Why this order:** the eyes come right after people and guests, because the greeting as
you walk in, which matters most to you, will build on them. The new look comes before gestures, because
gestures need something worth grabbing. The move to the cloud brings the room unit and
the phone with it, because both of them talk to it.

The whole picture, to click through: `doc/architecture/jarvis-at-home.html`. All twenty phases,
built and to come, on one page: `doc/architecture/jarvis-all-phases.html`.

## The detailed plans (30 December)

Beside this file, each named `2026-12-30-phase-<number>-...-plan.md`: 11 people and guests, 12 eyes,
13 speaks up first, 14 living screen, 15 brain to the cloud, 16 hands, 17 workshop, 18 big jobs,
19 everywhere, 20 open source. Written together so that they fit; from 16 on, file names are checked
again when the turn comes.

**Settled while writing them, for the user to confirm:**
- A voice JARVIS isn't sure of gets the guest's JARVIS, and is asked to say it again for private things.
- On the phone, a yes to a risky step needs the phone's own lock (fingerprint or face), because the phone
  can't check the voiceprint.
- The Pi, its power supply, cooler and card are bought and tested first; microphone, camera and speaker after.
- JARVIS's ready-made wake-word model is for non-commercial use only, so the public version gets its own.

## Rules for every phase

- Replies never get slower. Each phase is timed before and after.
- Free tools only, with licences that allow open source.
- As few tokens as possible: work is done on the laptop where it can be.
- A small trial comes first wherever we don't know if this laptop can do it.
- One commit per phase, by you, after your own test.

---

## Phase 11: People and guests

- People cards: name, relation, birthday, what matters to them. "Rahul is my
  brother" is enough to start one.
- Guest mode, decided 30 December: a guest can chat with JARVIS freely, as people do with
  ChatGPT, ask general questions, the weather and the time, and have it search the
  internet. They can also open the browser, YouTube and any website. Nothing else: email,
  calendar, files, memories, anything personal and every other action on the machine are
  closed. Enforced in code: closed tools and memories are never sent with a guest's request.
- A guest's pages open in the browser's guest window, never the user's own: the user's
  browser is signed in, so Gmail or Drive would open there. Web addresses only, never a
  file on the laptop. To check when building: Chrome's and Edge's guest windows, started
  from JARVIS, on this work laptop.
- Regular visitors can be known by voice, if they agree.
- Age and gender are never guessed, only taken from what you said.
- **Feelings, added by the user on 30 December, built together with this phase:** joy, excitement, pride,
  warmth, surprise, sadness, grief, worry, anger and frustration, mixed as in a person, in the words and in the
  voice. They fade with time. Anger is on the user's side, never at anyone in the room. Very little sarcasm, for
  the user and for guests alike, so that nobody is offended.

**Done when:** a guest asks for your calendar in five different ways and gets it
in none, "open Gmail" from a guest never shows yours, a guest's chat, web search and
YouTube work normally, and you notice no difference.

## Phase 12: Eyes

**First part, simple (decided 30 December): the camera opens only when asked.**
- "Hey Jarvis, can you see me?", "Jarvis, kya tum mujhe dekh pa rahe ho?", "What am I
  holding?", "read this label", "how do I look?": the camera opens, takes a picture, JARVIS
  answers, and it closes again by itself.
- In English or Hindi, in ordinary words. Only the owner's voice opens it. The window shows
  clearly when it's on.
- Documents and whiteboards held up to it can become notes.
- No faces are recognised or saved, so nobody else in the room is noticed or named.
- The picture goes to Google's free model for the answer, and only then. On the free plan
  Google may use what it's sent to improve its products.

**Later, only after the first part is tested and the user says so:** the camera stays on,
knows the user's face, and greets them as they walk in.
- Finding and recognising faces would run on the user's own device, with small free models
  (YuNet and SFace from OpenCV; InsightFace doesn't allow commercial use, so it's out for an
  open-source JARVIS). No video saved.
- Faces kept as numbers on the device only: the user first, then only people who said yes.
  Strangers are not named or saved. "Forget Rahul's face" works.
- A face never approves a risky step, because a photo can fool it. Your voice stays the key.
- This is a work laptop: check what the company allows before saving colleagues' faces.

Until then the warm greeting comes by voice: the first "Jarvis" after a while gets it.

**Done when (first part):** asked ten different ways in English and Hindi, the camera opens
and the answer is right; it is never on otherwise; and replies are no slower.

## Phase 13: Speaks up first

- Meeting soon, low battery, a build or document finished, a birthday today, rain
  before you leave.
- Decided 30 December: **quiet from 12 midnight to 6 in the morning** (a setting), only for
  JARVIS speaking first. It always answers when the user talks to it, at any hour.
- News from the quiet hours, or from when nobody is around, waits and is told the next time
  they talk. Reminders they set themselves always sound, on time.
- Silent during the user's meetings. A minimum gap between alerts, never the same thing
  twice, and "stop telling me about that" is remembered.
- With a guest present, private things appear as "you have a note", not aloud.
- Mostly simple rules on the laptop, so it costs almost no tokens.

**Done when:** a normal day has only alerts you were glad to get.

## Phase 14: The living screen

**Why it looks simple today:** the window shows panels only while work is running.
The rest of the time it's one core on a black screen, and maps, pages and answers
open in separate windows.

1. **A living brain (the user's idea, 30 December).** A big glowing core in the middle, and
   around it a dense web of neurons, like a human mind or a mind map: many points of light,
   joined to each other, always holding on, with sparks running along the links, so it looks
   as if JARVIS is always thinking. Very sci-fi.
   - Resting: slow, soft sparks; it breathes. Listening: the web leans in and follows your
     voice. Thinking: the core works alone. Speaking: the core and the voice neurons move
     with JARVIS's voice. Alert: amber.
   - **Only the neurons a task needs light up (the user, 30 December: with all of them at
     once it looks random).** Groups of neurons stand for memory, search, weather, calendar,
     files, builds and so on. "What's the weather?" lights the voice, then the core, then the
     weather neurons, then the voice again; the rest stays quiet. The same task lights the
     same neurons every time. The resting sparks are only the look and never claim that work
     is being done.
   - A new thing JARVIS remembers adds a neuron; related memories are linked.
   - A moving preview, not part of JARVIS: `doc/architecture/living-brain-preview.html`
     (1,500 neurons; 60 frames a second alone in the browser, not yet measured beside
     JARVIS's listening).
2. **Every answer gets its own panel.** Ask for the weather and a weather panel
   unfolds; a route opens a 3D map; a stock or data question draws its chart.
   All in the same window, gliding in and out.
3. **A home view.** When nothing runs: your day, weather, reminders, battery,
   the last things you asked. All real, never made-up numbers.
4. **Depth.** Glass panels at different distances that shift slightly as the view
   moves. Words stay flat and sharp, so they are easy to read.
5. **A start-up sequence**, and quiet sounds for listening, done and alert (can be
   turned off).
6. **Themes:** the cyan one, a gold and red one, and a calm one for the office.

**Trial first:** a web of many neurons is heavy to draw. The laptop has basic Intel graphics, and an open, drawing window
slowed listening on 29 December (1.58 s a sentence against 1.27 s, on battery).
The user saw the preview on 30 December and liked it very much, so that is the look. It is
measured on this screen for smoothness and for listening time; if it's too heavy, it gets
fewer neurons, not another look.

**Done when:** you like it, it runs smoothly, and replies come no later than today.

## Phase 15: Brain to the cloud

- JARVIS's thinking, memory and tools run on a small server that is always on. Your
  laptop is no longer needed, and becomes a helper that opens apps and files when it
  happens to be on.
- Today JARVIS is one Windows program. It is split into three: the **brain** (server),
  the **room program** (hears, recognises, speaks) and the **laptop helper**.
- Your voice and face are never sent to the server: only words and small messages.
- Production basics from the first day: every device has its own key, a crash restarts
  by itself, a nightly backup that we practise restoring, a health check that tells
  your phone, and updates that can be undone.
- The room program runs on the laptop first, then on the Raspberry Pi, still in this phase.
- JARVIS opens in your phone's browser, at home and away, with the same memory.

**The rule (the user, 30 December): with the laptop off, nothing else may be blocked,
however big the work is.** So:
- Big builds (apps, programs, engineering tools) run on the server, not on the laptop.
- Projects, documents and results are kept on the server, with a second copy. The
  laptop gets its copy when it's on.
- Engineering work uses tools that run on the server: JARVIS's own optimisation and
  figures today, free CAD and simulation programs later.
- You see and steer the work from any screen: the wall, the phone, a TV.
- Every tool JARVIS has gets a check with the laptop off. The only ones allowed to
  fail are those that act on the laptop itself.

What needs new work for this: builds start the builder on the laptop today, and Word's
own converter for equations comes from the Office on the laptop, so the server needs
another way to make them.

What can't move: programs that exist only on your Windows laptop, and files that were
never copied off it.

**Test first, before any money is spent:**
1. Does Google's free AI answer from a cloud server? Some people report refusals.
2. Does the voice still work? It is fetched from home, because people report that
   Microsoft's service refuses cloud servers.
3. Can a Raspberry Pi write down your speech as quickly and as well as the laptop?
4. How much longer does an answer take through the server?
5. Does one big build and one engineering run finish on the server with the laptop off?

**Cost:** free to try on Oracle's free server, which was halved in June 2026 without
an announcement, so it's not something to depend on. A small paid server is $12 a
month, about 1,100 rupees, enough for talking and everyday tools. Big builds need more
memory: 4 GB is $24 a month, about 2,250 rupees. The Mumbai prices are not confirmed.

**Choosing the server (the user, 30 December): the cheapest one that does the work
well and stays secure.** Compare the providers again when this phase starts, because
prices change. Start small, and move to a bigger size only when a real job needs it.

**Budget (the user, 30 December): never more than 5,000 rupees a month, everything
included. A one-time cost is better than a monthly one.** So:
- Only fixed prices or prepaid credit. Nothing that can grow by itself.
- JARVIS never rents anything by itself. It says the price first and needs a yes.
- Big simulations rent a graphics computer by the hour from prepaid credit, which stops
  at zero. RunPod lists an RTX 4090 at $0.34 to $0.89 an hour (about 32 to 84 rupees).

**Decided (the user, 30 December): Raspberry Pi, cloud server and rented GPU hours. No
home computer for now.** The whole of it on one page: `doc/architecture/jarvis-the-plan.html`.
- **Cloud server** (4 GB, about 2,250 rupees a month): the brain, memory, builds, projects.
- **Raspberry Pi 5** (4 GB) in the room: hears, sees, speaks, shows.
- **Phone:** the same JARVIS, also when power or internet fails at home (a must-have).
- **Rented GPU** by the hour, prepaid, for very heavy work only, after a yes.
- **Laptop:** a helper only.

The month, at most 5,000 rupees: server 2,250, tax and backup up to 650, GPU up to 1,500,
spare 600. About 2,900 without heavy work. The user's existing Claude plan is not counted.
Bought once: 20,900 to 24,800 rupees (Pi, power supply, cooler, case, camera,
a simple USB microphone 1,000 to 1,600, a simple speaker about 1,000 or the user's own
Bluetooth one, and 2,500 for a 64 GB microSD card, A2 rated). The Pi 5 has no headphone
socket: a speaker on a cable needs a small USB sound adapter (250 to 500), and a screen needs a
micro HDMI to HDMI cable (140 to 700); both are in the total. Parts checked on paper:
`doc/architecture/room-parts-check.html`. Test Bluetooth's delay against
talking over JARVIS (`core/echo.py` expects the echo about 85 ms after `play()`), and the
microphone from across the room; upgrade only the part that falls short.

The order inside this phase: free tests, then the server, then the Pi and the phone page.
Then the user lives with it. Only when fully sure, and with the money, may it move to a
stronger computer of their own; the brain is packed so that it can.

**Security, all of it from the first day:**
- One locked way in (HTTPS), with a separate key for every device. Everything else on
  the server is closed.
- Keys and the Google sign-in are kept apart from the code, on an encrypted disk.
- Risky steps still need the owner's voice.
- Nightly encrypted backup in a second place, and a restore that has been tried.
- Security updates install by themselves, and the phone is told if the server goes quiet.
- A spending limit and an alert well before it, so a bill can never be a surprise.

**Honest limits:** your memories and Google sign-in then live on a rented server. And
without internet, JARVIS can only do simple things such as the time and timers.

**Done when:** the laptop is off, you ask for tomorrow's calendar from another device,
the answer comes no later than it does today, and a big build started by voice
finishes without the laptop.

## Phase 16: Hands

| Your hand | What happens |
|---|---|
| Open palm, held | JARVIS notices your hand; gestures are on |
| Pinch and move | Grab a panel and place it |
| Two hands apart or together | Bigger or smaller |
| Turn a closed hand | Turn the map, the 3D model or the living brain |
| Swipe | Throw the panel away, or bring the next one |
| Point and say "open this" | Voice and hand together |

**The camera (decided 30 December):** "Jarvis, hand control" opens it, in English or Hindi;
it closes at "stop" or after a minute without hands. Hands are followed on the device only,
no video is saved, and only the owner's voice starts it. The gestures above are agreed.

**How:** Google's free MediaPipe finds 21 points on each hand, on the laptop. We
write the gestures ourselves.

**Trial first:** how smooth it is on this laptop, in your room's light, and
whether it slows listening. If it does, tracking rests while you speak.

**Honest limits:** it works about half a metre to two metres from the camera, needs
some light, and is tiring for long use. So it's an extra; everything still works by
voice.

**Done when:** nine of ten gestures work the first time, and ten minutes of normal
sitting and typing trigger none by accident.

## Phase 17: The workshop

- Open a 3D file (STL, OBJ, GLB) as a glowing model in the middle of the screen.
  Turn it by voice or hand, cut it open, pull its parts apart, measure it.
- "Show me the brake caliper": JARVIS's own optimisation results in 3D, with stress
  and heat as colours. This suits your engineering work.
- Your data as 3D: a globe, a network, a chart you can walk around.
- Ask about what you're looking at: "what is this part?", "make it lighter".
- Looks its best on a TV or projector.
- "Make it lighter" gives a new design beside the old one, to compare.

**Agreed on 30 December,** with two rules: very heavy calculations run on the rented GPU,
price first, only after a yes, inside the monthly limit; and results are shown as a first
check, to be confirmed before a part is made.

**Honest limit:** real holograms floating in the air need special hardware. This is
the same picture on a screen or wall.

**Done when:** you can load your own model, take it apart by hand and voice, and
explain it to someone from the screen.

## Phase 18: Big jobs

- Modes, agreed on 30 December: "work mode" opens the work apps and the project and shows
  today's plan; "presentation mode" opens the slides, sets the volume and stops JARVIS
  speaking first; "good night" tells you about tomorrow, saves its work and goes quiet. You
  make your own by telling JARVIS what each should do.
- Jobs with many steps: "find three papers on this, make a summary document and
  put a review on my calendar". JARVIS shows the steps, does them one after another,
  and asks before anything risky.
- It carries on in the background and can pick up where it stopped.
- With the laptop off, everything but opening the laptop's own apps and files still works.
- Smart home is left out for now. The code stays switched off until you have something
  to connect.

**Done when:** three real jobs from your week run from one sentence each.

## Phase 19: Everywhere

- More rooms, each with its own Raspberry Pi. (The first one, and the phone, come in
  Phase 15.)
- **The big screen is built, not bought:** a glass of about 55 inches that we make
  ourselves, later. The ways to compare then: a projector on glass with a special film,
  or an ordinary TV or panel behind glass; touch from a frame around the edge, or the
  camera following your hand (Phase 16). A small sample is tried before the big one.
- Until then any monitor or TV you can borrow works, because the screen is a web page
  that fits every size.
- Opens on a TV or tablet without a cable.
- Your phone's camera as JARVIS's eyes.
- Every device has its own key, and one lost device can be locked out alone.

**Done when:** you ask on the phone, the laptop does it, and a device without the
password gets nothing.

## Phase 20: Open source release

- Simple install and a first-start guide that asks for the name, voice and free keys.
- Nothing personal in the code or its history. The PDFs removed from the project are
  still in its history, so the release is a fresh, clean copy without the old history.
- A new name for the public version, chosen then: JARVIS is Marvel's. The user's own stays
  JARVIS.
- At the very end, once the user has lived with it and is fully happy.
- Licences checked for every library, model, voice and sound.
- Clear documentation, screenshots and a short film of it working.
- Works on a computer without our settings, tested on a clean one.

**Done when:** someone who has never seen it installs it alone and talks to it.

## Parked, to slot in when wanted

- Faster hearing with the Parakeet model, an offline Hindi voice, word fixes (from
  the VoiceStudio review).
- YouTube video summaries.
- Outside tools through MCP.

## Choices for you

1. **Order.** Decided 30 December: Eyes right after people and guests, and the brain
   moves to the cloud.
2. **Look.** Decided 30 December: a glowing core inside a living web of neurons, as in
   `doc/architecture/living-brain-preview.html`, which the user saw and liked. Changed the same
   day: only the neurons a task needs light up.
3. **Camera.** Decided 30 December: off by default, on when you ask in English or Hindi
   ("can you see me?"), and it closes again after the answer. Keeping it on is looked at
   later, after testing.
4. **Faces.** Later, together with the camera staying on.
5. **Smart home.** Decided 30 December: no lights, plugs or TV for now, so it is left out.
6. **Server.** Decided 30 December: Oracle's free one for the tests, then a paid one of about
   2,250 rupees a month. No home computer for now.
7. **Guests.** Decided 30 December: free chat, general questions, weather, time, web
   search, and opening the browser, YouTube and websites (in a guest window); nothing
   personal and nothing else.
8. **Speaking first.** Decided 30 December: the list in Phase 13, quiet from midnight to 6 am;
   it always answers when spoken to.
9. **Hands.** Decided 30 December: the six gestures of Phase 16, camera only while in use.
10. **Workshop.** Decided 30 December: as in Phase 17.
11. **Big jobs.** Decided 30 December: the three modes and the step-by-step jobs of Phase 18.
12. **Release.** Decided 30 December: as in Phase 20.
13. **Feelings.** Decided 30 December: all of them, in a good mix, very little sarcasm, in Phase 11. The tone of
    the voice stays the same in every feeling; only pace, pauses and a little loudness change. In Hindi,
    JARVIS speaks as a man.

## Checked for this plan (30 December)

- The laptop has a built-in webcam, basic Intel graphics and an Intel AI chip that
  JARVIS doesn't use yet. None of the camera software is installed.
- [MediaPipe for Python](https://developers.google.com/edge/mediapipe/solutions/setup_python.md)
  lists Python 3.9 to 3.14 (JARVIS uses 3.13);
  [hand tracking](https://developers.google.com/edge/mediapipe/solutions/vision/hand_landmarker/web_js)
  can also run inside JARVIS's own window. Its licence is to be confirmed at its source.
- Face models: [YuNet and SFace](https://huggingface.co/opencv/opencv_zoo/blob/30e431e4c2f784faadc76d62470bc039768a5425/README.md)
  are reported as MIT and Apache 2.0;
  [InsightFace's models](https://github.com/deepinsight/insightface/blob/e68b8b076fb11e9f75c87244d234385f0f318181/model_zoo/README.md)
  are for non-commercial research only.
- Google's [live video mode](https://firebase.google.com/docs/ai-logic/live-api/limits-and-specs)
  takes one picture a second and lasts about two minutes a session by default.
- **Not tested yet:** how fast any of this runs on this laptop.
