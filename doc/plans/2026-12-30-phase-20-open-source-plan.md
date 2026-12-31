# Phase 20, open source release: plan

Status: written 30 December 2026, waiting for the user's approval. No code yet. At the very end, once
the user has lived with JARVIS and is fully happy.

**Goal:** someone who has never seen it installs it alone, talks to it, and finds nothing private in it.

**How, in short:** a fresh, clean copy in a new place, without the old history, with its own name. A
checking program must find nothing before it goes out.

**Spec:** `2026-12-30-roadmap-phases-11-to-20.md`, Phase 20 and choice 12.

## Rules for this phase

- The user presses publish, nobody else. What's once public can't be taken back.
- The user's own JARVIS and its project stay as they are.
- Free to use without a card: a new user needs one free Google key.

---

## Part 1. The licences, first of all

It can change what must be built, so it comes first. A table `THIRD_PARTY.md`: every library, model, voice,
sound, font and script, its licence read at its source, and what that asks of us.

Known on 30 December:

| Part | What was found | What to do |
|---|---|---|
| openWakeWord's ready models | non-commercial only (CC BY-NC-SA), says their own page | not included. The new name needs its own wake word anyway: trained on data that allows it, or Whisper's name check alone |
| Voice check (WeSpeaker) | follows its training data, VoxCeleb, CC BY 4.0; one page says MIT | read at the source; credit it |
| Microsoft's voice (`edge-tts`) | the library is LGPL; the service itself isn't an official one for this | an option the user switches on. The default is a voice that may be shared |
| `pygame` | LGPL | fine as a library, named |
| Kokoro's voice | licence not shown on its package page | read at the source |
| Pandoc | GPL, run as a program of its own | installed by the user, not included |
| MediaPipe, OpenCV, trimesh, three.js | listed as Apache, Apache, MIT, MIT | name them |

**Test:** [ ] a check that compares what's installed and what's in `ui/vendor` with the table: anything
missing is a failure.

## Part 2. A clean copy

- A new repository with one first commit. The old history, with its PDFs, stays private.
- New `tools/release_check.py`: searches every file for the user's name, email, birthday, places, folder
  paths, keys, the company's name, names from the people cards and the memory. It reads that list from the
  user's own data at that moment, so the list isn't in the code.
- Out: `data/`, `research/`, logs, plans and notes with private details, `CLAUDE.md`'s history. In their
  place a short `CONTRIBUTING.md` and one page on how it's built.
- `config.yaml` with neutral values: no name, no city, "Sir" as a choice.

**Tests** (`tests/test_release.py`)
- [ ] Each kind of private detail, planted in a text, a picture's hidden data, a file name and a commit: all
      found.
- [ ] The real copy: nothing found.
- [ ] Both suites pass in the copy without `.env` and `data/`.

## Part 3. The name

- JARVIS is Marvel's. Ten suggestions, checked for being free (web, GitHub, PyPI, trade marks in India, the
  US and Europe as far as a search shows). The user chooses.
- `assistant.name` exists already. What still says "Jarvis" in the code (the wake-word spellings, the page,
  the prompt, folder names) reads it from there. The user's own stays JARVIS: that's their setting.
- The look and texts are our own, nothing from the films. The banner and the README don't mention them as if
  it were connected.

**Test:** [ ] with the name "Nova" the word "Jarvis" is nowhere on the screen, in speech or in the prompt.

## Part 4. Installing it

- One command for Windows, one for Linux and the Raspberry Pi. It says what it downloads and how big.
- **A first-start guide in the window:** name, how to be addressed, language, microphone and speaker with a
  live test, the free Google key with a link and a check, the voice. Everything else later.
- `--setup` stays, for when something's wrong.
- Three sizes: laptop only (the default), with the Raspberry Pi, with a server.
- Risky things are off at the start: running commands, email, a server open to the internet.

**Tests**
- [ ] On a clean Windows machine and a clean Linux one: from nothing to the first spoken answer, by the guide
      alone.
- [ ] No microphone, no internet, wrong key: each a sentence that says what to do.
- [ ] Removing it leaves nothing behind but what the user chose to keep.

## Part 5. Showing it

- README: what it does, a picture, how to install, what leaves the computer and to whom, what it costs
  (nothing), its limits.
- Short guides: first steps, a new skill in three steps, the room unit with its parts list, the server,
  privacy.
- A film of one to two minutes, with invented data on the screen.
- `SECURITY.md`: how to report a hole. The tests run by themselves on every change.

**Test:** [ ] every command in the guides is run as written.

## Part 6. The day itself

1. The checking program, once more, on exactly what goes out.
2. Someone who doesn't know JARVIS installs it while the user watches and says nothing.
3. A last look by the user at the list of files.
4. The user publishes.

---

## Things most likely to go wrong

1. Something private slips through. Hence the new copy, the program, a stranger's look, and the user's own.
2. Microsoft or Google change a free service: a second choice for each, and an honest line in the README.
3. Many questions after release. A page of known problems, and the user decides how much time it gets.
4. The employer: whether a private project may be published while working there. The user asks before the day;
   I can't know it.

## Done when

Someone who has never seen it installs it alone and talks to it.

## What the user does

Chooses the name, reads the list of files, asks at work, and presses publish.
