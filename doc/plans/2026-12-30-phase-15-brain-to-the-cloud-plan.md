# Phase 15, brain to the cloud: plan

Status: written 30 December 2026, waiting for the user's approval. No code yet.

**Goal:** JARVIS is always on: in the room on a Raspberry Pi, and on the phone. With the laptop off
nothing else is blocked, however big the work is.

**How, in short:** today's one program becomes three. The **brain** (server) thinks, remembers and
works. A **room** (laptop first, then the Pi) hears, speaks and shows. The **laptop helper** opens
apps and files when it happens to be on. Between them travel words and small messages, never sound
or pictures of the user's voice or face.

**Spec:** `2026-12-30-roadmap-phases-11-to-20.md`, Phase 15 and choice 6. Diagram:
`doc/architecture/jarvis-at-home.html`. Parts: `doc/architecture/room-parts-check.html`.

## Rules for this phase

- At most 5,000 rupees a month, everything included. Only fixed prices or prepaid credit.
- JARVIS never rents or buys anything by itself: the price first, then a yes.
- The voice is recognised and turned into words on the user's own devices. A picture leaves only when
  the user asks JARVIS to look (Phase 12).
- `python jarvis.py` on the laptop alone goes on working until the user says it isn't needed.
- Nothing is bought before the step that needs it has passed its test.

## Five stages, each with its own go

| Stage | What | Money |
|---|---|---|
| A | Free tests | 0 |
| B | Split JARVIS in three, all still on the laptop | 0 |
| C | The brain on the server | about 2,250 a month starts |
| D | The phone | 0 |
| E | The room on the Raspberry Pi | 20,900 to 24,800, once |

After each stage the user tries it and says go. This is one phase, but it may be several commits.

---

## Stage A. Free tests

A small script for each, outside the project, on Oracle's free server (ARM, the same kind of
processor as the Pi, so the Pi's software can be tried there too).

| # | Question | Pass | If not |
|---|---|---|---|
| 1 | Does Google's free AI answer from a server? | 50 requests over a day, as many good as from home | try another provider's address before renting |
| 2 | Does Microsoft's voice work from a server? | 50 sentences | fetched at home (the room does it anyway); the phone uses its own voice |
| 3 | How long does an answer take through the server? | first word at most 0.2 s later than from the laptop | a server nearer to home |
| 4 | Do JARVIS's programs install and run on ARM? | all suites pass, but for the Windows parts | replace the one that doesn't |
| 5 | Does a big build finish there, laptop off? | one real build with the user's plan | see "Builds" below |
| 6 | One engineering run | the caliper from `skills/figures.py`, same result | - |
| 7 | Does it all fit in 4 GB? | brain and one build together, 0.5 GB spare | builds one at a time; bigger size only for a real need |

What was checked on 30 December: the speech, voice-check and sound libraries have versions for ARM.
How fast speech is recognised on a Pi 5 isn't settled: one report says the model JARVIS uses needs
about as long as the speech itself, which would be slower than the laptop. That test needs a real Pi and is the
first thing in stage E.

## Stage B. Split in three, on the laptop

**1. The messages.** New `link/messages.py`: small JSON messages with `v` (version), `type`, `id`.

| From a room or the phone | From the brain |
|---|---|
| `hello` (device, what it can do) | `piece` (a bit of the answer) |
| `request` (text, whose voice, language) | `tool`, `done` |
| `cancel` (the user cut in) | `confirm` (question, needs the owner) |
| `answer` (yes or no, and the voice check's result) | `announce` (text, private, pressing) |
| `state` (someone's talking, guest about) | `panel`, `brain` (the living brain's state) |
| `did` (the result of a `do`) | `do` (open an app, look with the camera) |

**2. The brain.** New `link/server.py` (aiohttp, which is already installed): `/ws`, the page, `/health`.
New `core/session.py`: `Session(device)` runs what `Jarvis` does around the brain today: the turn, the
confirmation, announcements, whose turn it is. One brain and one memory; each device has its own
conversation.

**3. The room.** New `room/main.py`: `core/voice_in`, `voice_out`, `echo`, `speaker`, `attention`,
`devices` as they are, with `link/client.py` in place of `Brain`. It connects again by itself (1, 2, 4,
up to 30 s).

**4. The laptop helper.** New `helper/main.py`: only the tools that act on the laptop.

**5. Where each tool runs.** New `core/places.py`: `PLACE: dict[str, "brain" | "room" | "helper"]`.
- helper: `open_app`, `close_app`, `type_text`, `take_screenshot`, `look_at_screen`, `lock_screen`, the
  laptop's own files, `claude_edit_project` for folders only on the laptop.
- room: volume, media, camera, screen.
- brain: everything else.
- With the helper off: "Your laptop is off, so I can't open Excel there. I can do it when it's on."
  It offers; it doesn't pretend.

**Tests** (`tests/test_link.py`, real sockets on this machine, fake model)
- [ ] Every registered tool has a place (loops over the registry).
- [ ] With no helper connected, every "brain" tool runs. This is the user's rule as a test.
- [ ] A whole turn through the link: the same pieces, in order, as without it.
- [ ] Cutting in: `cancel` stops the turn within 0.1 s.
- [ ] The line breaks in the middle of an answer: what was heard stays heard, nothing is done twice (a
      request keeps its `id`), the room says it lost the line.
- [ ] A gated step: the yes counts only with the owner's voice check; a guest's doesn't.
- [ ] Two devices at the same time: two conversations, one memory.
- [ ] An announcement is said in one place: where the user talked last.
- [ ] Unknown message, broken message, one of 5 MB: refused, the connection stays up.
- [ ] All existing suites, unchanged.

**Measure:** the added time on the laptop itself. Pass: under 0.02 s.

## Stage C. The server

**1. The machine.** 4 GB, about 2,250 rupees a month. Providers compared again on that day: price in
rupees with tax, near India, disks encrypted by the provider, backups. Written in `server/README.md`.

**2. What runs** (`server/compose.yaml`): `brain`, `builder` and `caddy` (the locked door, HTTPS). Each
restarts by itself. The brain is packed so it can move to another machine as it is.

**3. The door**
- Only the HTTPS port is open. The maker's way in is a key, never a password.
- Every device has its own key, 32 random bytes; the server keeps only its fingerprint
  (`data/devices.json`). Pairing: "add a device" in the owner's voice shows a code that works once, for
  5 minutes.
- Ten wrong keys from an address: closed to it for an hour. A lost device is locked out with one
  sentence.

**4. Secrets.** Keys and the Google sign-in in files only the brain can read, not in the code, the
image or the backup's name. The builder can't see them.

**5. Backups.** Every night: a consistent copy of `data/jarvis.db`, the devices, projects and
documents, encrypted before it leaves (restic), to a second provider. The first restore is done before
the server counts as finished, then once a month. "When was the last backup?" gets a real answer.

**6. Watching.** A free outside service expects a sign of life every 5 minutes; when it stops, the
phone is told. Its name for the machine says nothing about the user. Security updates install by
themselves, restarts between 4 and 5 am. The last three versions are kept; going back is one command.

**7. Builds.** Claude Code on the server, signed in with the user's own plan. The makers document a
long-lived token for this (`claude setup-token`); some people report it being refused, which is why it
is test 5. `clean_env()` stays, so nothing is ever billed to a key. It works in the `builder`
container: it sees its project folder, not memory, keys or email. The same goes for `run_python` and
`run_shell`.

**8. Documents.** Word's equation converter belongs to Office on the laptop and may not be copied. On
the server Pandoc makes the same native equations. `documents._equation` tries Office, then Pandoc,
then a picture.

**9. Projects.** Kept on the server, copied at night with the backup. The helper fetches what's new
when the laptop is on, into `~/JarvisWorkspace`. Changed in both places: both kept, and said.

**10. Google sign-in without the laptop.** Today it needs a program on the laptop. It becomes a page
behind the door, `/google`, opened from the phone. The weekly renewal stays until Google's "publish"
step works; with a web address of our own that may be possible, to try here.

**11. Moving the memory.** Copy, compare the counts of every table, switch, keep the old file. From
then on the server's is the only one that is written; the laptop's own mode uses it through the link.

**12. The spending book.** New `core/spend.py`: `quote(item, hours) -> rupees`, `allowed(rupees) ->
bool`, `note(...)`, table `spend`. GPU at most 1,500 a month, everything at most 5,000. Warnings at 60%
and 80%. Stage C tests one rented GPU for ten minutes: price said, a yes, run, machine deleted, booked.
The jobs themselves come in Phase 17.

**Tests** (`tests/test_server.py`, no network)
- [ ] No key, wrong key, locked device, used code: nothing, and the answer doesn't say which.
- [ ] Ten wrong tries close the door for that address only.
- [ ] A build's container has none of the secrets in its environment or files.
- [ ] Backup, wipe, restore: the same memories, projects and devices.
- [ ] `allowed(...)` refuses at 5,000, and when the book can't be read.
- [ ] A rented machine whose work crashes is still deleted; after a restart, one left over is found and
      deleted.
- [ ] A document with 10 equations made without Office: 10 native equations.
- [ ] The time zone is the user's, not the server's: "remind me at 7", the quiet hours, "tomorrow".

**On the real server:** kill the brain in a turn (back within 10 s); restart the machine; restore a
backup on a second machine; look at the open ports from outside.

## Stage D. The phone

- The same page as the window (`ui/jarvis`), in the phone's browser, saved to the home screen. It
  works on mobile data when power or internet at home is gone.
- **Talking:** hold the button and speak. The words are recognised on the phone itself, if a trial shows
  it's quick enough. If not: the keyboard's own dictation, and typing. Sound isn't sent to our server.
- **JARVIS's voice:** from the server if test 2 passed, else the phone's own.
- **Risky steps:** the phone can't check the voiceprint, so a yes there needs the phone's own lock, your
  fingerprint or face (a passkey: nothing of it leaves the phone).
- Alerts as notifications, by Phase 13's rules. On the locked screen only "JARVIS has a note".
- Pictures: "what is this?" with the phone's camera comes in Phase 19.

**Tests:** [ ] a yes without the fingerprint isn't one. [ ] 390 pixels wide, nothing cut off. [ ] A
locked phone's notification has no private word. [ ] The line drops in a lift: it carries on after.

## Stage E. The room on the Raspberry Pi

**Before everything is bought:** the Pi, its power supply, cooler and card first. Then these tests:
1. Speech to words: 20 recorded requests. Pass: no more than 0.3 s slower than the laptop, and no more
   words wrong. Else, in this order: other ways to run the same model, a smaller model with JARVIS's
   word hints, a different free model.
2. Memory with the page open: at least 0.7 GB free of 4.
3. The living brain: 30 pictures a second, else the next smaller level.
4. The 1,000 rupee microphone at 1, 2 and 3 metres, with JARVIS talking and with a fan on.
5. The user's Bluetooth speaker: its delay against talking over JARVIS. Too late or uneven: the cable and
   the small adapter.

Only a part that fails is replaced by a better one.

**What has to change for it**
- `core/echo.py`: the volume is read from Windows today; on the Pi from its own sound system. The delay
  (85 ms today) is measured at the first start and kept for each speaker.
- The window is the browser in full screen. The backup voice is a light one, chosen in the test.
- **It fits the memory it finds** (`room/size.py`, `plan(total_mb) -> Features`): 2 GB voice only, 4 GB
  with the screen, 8 GB everything at its best.
- The card: the log stays in memory and is written once an hour, so the card lasts. Nothing that matters
  is only on the Pi.
- Starts by itself after a power cut. No keyboard needed: the Wi-Fi and the pairing are done from the
  phone.
- **Without internet** it says so, and still does the time, timers, reminders it already knows, volume
  and "stop".
- The voiceprint moves from the laptop once, over the home network. New microphone, so JARVIS asks for
  a few sentences again.

**Tests:** [ ] `plan(1900)`, `plan(3900)`, `plan(7900)`. [ ] Internet gone: a timer set before still
rings. [ ] Existing listening and echo suites on ARM.

---

## Things most likely to go wrong

1. Google or Microsoft refuse a server's address, now or one day. The room keeps its own way to the
   voice; the second model service stays for Google.
2. The Pi is too slow at turning speech into words. Tested on the Pi before the rest is bought.
3. Two brains by mistake (laptop and server), two memories. Stage C.11: only one is ever written.
4. A build eats the server's memory and the talking stops. The builder has a limit, the brain doesn't
   share it.
5. The weekly Google sign-in while travelling: from the phone.
6. Something private on a rented machine: said plainly to the user. The encrypted backup and the locked
   door lower the risk; they don't remove it.

## Cost, every month

Server 2,250; tax and backup up to 650; GPU up to 1,500, only when used; spare 600. At most 5,000; about
2,900 without heavy work.

## Done when

The laptop is off; tomorrow's calendar, asked from the room and from the phone, comes no later than
today; and a big build started by voice finishes, can be seen and steered from the phone.

## What the user tests

1. Laptop off: ten ordinary requests in the room.
2. The same on the phone, outside, on mobile data.
3. Start a build in the room, watch and change it on the phone.
4. Pull the plug of the Pi. Then switch the home internet off.
5. Then live with it. The next phases wait until the user is happy with this one.
