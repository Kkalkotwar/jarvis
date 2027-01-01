# JARVIS

A voice assistant that actually does things on your laptop — hears you, thinks,
and then opens apps, reads your screen, searches the web, manages your files,
remembers your life, and talks back in a British accent.

Say **"Jarvis"**, then talk. That's the whole interface.

---

## What it can already do

**Hears and speaks, without the wait.** Say "Jarvis" and talk: no key to
press, and the conversation stays open while you use it. Speech-to-text runs locally on your machine, and a neural voice
replies out loud. It starts talking as soon as its first sentence is
written, and you can cut it off mid-reply.

**Runs your computer.** Opens and closes apps, controls volume and media,
locks the screen, reads and writes files, searches folders, runs shell
commands and Python.

**Looks at your screen.** "Jarvis, what's this error?" — it takes a
screenshot and actually reads it.

**Knows the world.** Web search, research papers (journals, conferences and
arXiv preprints), reads web pages, weather, news, word definitions. Web
search is only dependable with a free search key (see step 4 of Setup).

**Writes your documents.** "Write the implementation document for the brake
caliper" gives you a real Word file: headings, tables, numbered equations
you can edit in Word, and figures it actually computes. For engineering
design, that means a real topology optimisation of the part and, from it,
the von Mises stress map, a thermal map, the convergence history and a 3D
view, plus the design space with its loads, workflow diagrams, and charts of
the document's own numbers. Every figure states its assumptions, and none is
made up. Long documents are drafted in the background by a stronger model
(about twenty seconds to a minute): JARVIS answers at once, you carry on, and
it tells you when the file is open. "Add a section on cost", "add more load
cases to the load cases section", "the images are missing" (it fills any
empty figure slots) and "remove figure 5" all work on the document you're
working on.

**Builds you screens.** "Build me a mission dashboard", "make your own
interface, sci-fi": a designer model writes a full page with JARVIS's own UI
kit (panels, gauges, live charts, 3D scenes, maps, a radar, the glowing HUD
look) in the background, usually in 20 to 30 seconds, while you carry on
talking. It checks the page for errors before you see it, and shows it in its
own window. Say "this looks too simple" or ask for something more advanced
and it shifts to its advanced builder (a few minutes) and puts the richer
version in the same window. "Make the title red" changes the page you have.
A small chart or shape it just draws on the spot. Everything is saved, so
you can refine it days later.

**Plans real trips on a real map.** "Plan my bike ride from Pune to Nagpur,
with fuel, food and hospitals": the actual road route (on a motorbike or
scooter it keeps off expressways, where two-wheelers are banned), distance
and riding time, a day-by-day split with the overnight town, an elevation
profile, the weather along the way, and real petrol pumps, places to eat,
hospitals, water, villages and places to stay, each with its kilometre mark.
Street, terrain and satellite maps. The route is up in a few seconds; the
places fill in over a minute or so, and JARVIS tells you what it found
("no fuel listed for 70 km after Jalna"). The places come from
OpenStreetMap, which misses many pumps and dhabas in India, so every day of
the trip has buttons that open Google Maps for fuel, food and hotels near
that stop.

**Works with your Google apps.** With no setup at all, it opens them in your
browser already filled in: a Gmail draft, a Calendar event, Maps directions,
YouTube, Drive, a new Doc, Sheet or Meet, Translate, and you press Send or
Save. Sign in once (see "Giving JARVIS your Google account") and it acts in
them itself: reads and sends mail, manages your calendar and tasks, finds and
reads Drive files, writes Google Docs, Sheets and Slides, and puts "your day"
(calendar, inbox, tasks) on screen.

**Hands the big jobs to Claude.** "Write me a budget app" goes to Claude Code,
running on your Claude Pro plan, so there's no extra cost. It works in the
background, so you can keep talking, and JARVIS tells you when it's done and
opens anything visual it built. "Make the wings longer" picks up the same
Claude session, so it edits the existing build rather than starting over.
Builds live in `~/JarvisWorkspace`. A build still running when you close
JARVIS carries on, and JARVIS picks it up the next time it starts. "How much
Claude have I used today?" totals what its jobs, and every Claude Code
session on this laptop, used today, and how much of your plan's limit is left.

**Lets you watch, and step in.** "Show me the build" opens its window up to
the whole screen with the build as it happens: the code as it's typed, every step, and what it's
working out in between. "Use a dark theme instead" changes its course halfway;
"stop the build" stops it (the window has a box and a button for both). "Show
me what you're doing" shows JARVIS's own requests, its background work and
where the time went. Nothing being built? `python jarvis.py --monitor-demo`
replays one of your past builds. It opens only when you ask
(`monitor:` in `config.yaml`).

**Draws you things.** Image generation for concept art, textures and
reference images (needs billing enabled on your Gemini API project — the
free tier has no quota for it).

**Thinks hard when it matters.** Everyday questions get the fast model and
an answer in a second or two. A genuinely hard problem (a derivation, a
probability puzzle, a multi-step engineering calculation) goes to a
stronger model that thinks it through, and its answer is spoken to you as
it's written: about five seconds for a typical one, fifteen for a very hard
one, with a quick "Let me look." covering the wait.

**Does data science on your files.** "What's in sales.csv?", "plot revenue
by month", "can we predict churn from this?": it profiles a CSV or Excel
file, draws charts (which can go straight into a document), and trains
quick baseline models, reporting accuracy against a naive guess and which
columns matter. All on your laptop. For anything else there's a real Python
interpreter with sympy, scipy, pandas, matplotlib and scikit-learn.

**Remembers you.** Anything you tell it about yourself, your people, your
preferences and your projects gets saved to a local database and is there
next week. It also keeps a searchable transcript of every conversation.

It also picks up lasting things you mention about yourself, quietly, once a
conversation ends (your own words, in your voice; never passwords, health or
money). "What have you learned about me?" lists them, "forget that" removes
one, and `learning: enabled: false` in `config.yaml` turns it off.

People get a card: "Rahul is my brother, his birthday is 4 May." It's used
only when you mention them. JARVIS never guesses anyone's age.

**Sir or Ma'am.** It picks one from the sound of the voice, on your laptop, and
uses neither when it isn't clear. It can be wrong (about 4 voices in 100 in our
test): "call me Ma'am" or "call me Sir" settles it for good.

**Has feelings of its own.** Good news makes it glad, bad news sad, and it
shows in its words and in the pace and loudness of its voice (the pitch never
changes). A little sarcasm now and then, never about people. "Tone it down"
halves it, "show more feeling" brings it back, "no sarcasm" ends the jokes.

**Briefs you in the morning.** "Brief me", or "what's my day like?": the
weather, today's meetings, reminders, tasks due, unread email and builds
finished overnight, in about half a minute. It offers once a day, in the
morning (`briefing: offer`). With a voiceprint, anyone else only hears the
weather.

**Nags you.** Reminders and timers that it speaks aloud when they're due,
even mid-conversation.

**Knows your voice.** Once you've recorded your voiceprint (a minute, see
below), only your voice can approve the risky steps it asks about first:
deleting, sending email, running code. Other people are guests: JARVIS chats
with them, looks things up and opens websites in a separate guest window,
but your calendar, email, files, memories and the laptop itself are closed to
them, in code. If it isn't sure it's you, it asks you to say that again with a
few more words. A regular visitor can have their voice remembered, only if
they say yes themselves. The check runs on your laptop, while you're talking.

**A second person with your access.** "Give Priya the same access as me", then
"yes, go ahead". From then on Priya's voice counts like yours: private things,
every tool, and the yes for risky steps. Only your own voice can give this or
take it back ("make Priya a guest again").

**Shows what it's doing.** "Open full screen" shows a living brain: the part
that lights up is the one really at work (weather, calendar, memory...). Every
answer gets a glass panel beside it: "keep that", "close everything", "bring
back the weather". With nothing to do, it shows the weather, your day, your
reminders and the last things you asked. Colours: "red and gold", "calm
colours", "back to blue". Three small sounds (listening, done, needs you):
"no sounds" turns them off.

**Optional, once you set them up:** your Google account (above), and
smart-home control over lights, fans, AC and TV.

That's 58 tools it can chain together on its own, 79 with Google signed in.
Ask for something that takes four steps and it'll just do the four steps.

---

## Setup — about 20 minutes, once

### 1. Get Python

You need Python 3.10 or newer. Check with:

```
python --version
```

If it's missing, get it from [python.org](https://www.python.org/downloads/).
**On Windows, tick "Add Python to PATH" during install** — this is the single
most common thing people miss.

### 2. Install the packages

Open a terminal in the `jarvis` folder and run:

```
pip install -r requirements.txt
```

This takes a few minutes. It's pulling down a speech recognition engine, so be
patient on the first run.

*If `sounddevice` complains about PortAudio:*
- **macOS** — `brew install portaudio`, then re-run the pip command
- **Linux** — `sudo apt install portaudio19-dev`, then re-run
- **Windows** — usually fine; if not, `pip install --force-reinstall sounddevice`

### 3. Set up the brain

The brain runs in the cloud (so it needs internet), but replies land in a
couple of seconds rather than the minute-plus you'd get running a model
locally on a laptop CPU. Choose one of two services with `assistant: service:`
in `config.yaml`:

**OpenRouter (`openrouter`, the default).** One key for many models, each used
for what it does best. It's paid in advance, a few dollars at a time: in tests
about $5 a month at 100 model calls a day. JARVIS sends your requests only to
companies that promise to keep nothing, and warns you when the credit runs low.
Make a key at [openrouter.ai/keys](https://openrouter.ai/keys), give it a
monthly limit there, and leave automatic top-up off.

**Google Gemini (`google`).** Has a free tier, no card needed. Google may use
free-tier requests to improve its products, so read its terms first. Go to [aistudio.google.com](https://aistudio.google.com), sign in with any
Google account, and click **Get API key**. Free tier, no card needed —
takes about two minutes. Also handles "what's on my screen" natively, no
separate vision model to download.

**The wake word — free, nothing to set up.** It's just "Jarvis". When
someone speaks, your machine writes down the first two seconds and looks for
the name at the start, in many spellings, so your accent is fine. A small
extra model (openWakeWord, a few MB, downloaded once) helps it notice "Hey
Jarvis" in noise. Nothing is sent anywhere until you've said the name. If it
still doesn't know how you say it: `python jarvis.py --teach-name`, half a
minute, once.

*Want to skip voice entirely for now?* Open `config.yaml` and set
`wake_word: mode: push` — then you press ENTER to talk instead.

### 4. Put the key in

Copy `.env.example` to a new file called exactly `.env` (if you haven't
already), open it in any text editor, and paste your key in:

```
OPENROUTER_API_KEY=your-openrouter-key
# or, with service: google
GEMINI_API_KEY=your-gemini-key
```

**Recommended: a web search key.** Without one, web search scrapes result
pages, and from some networks (an office one, for instance) that finds
nothing at all. A free key from [tavily.com](https://tavily.com) (no card)
makes it reliable and fast, about a second a search:

```
TAVILY_API_KEY=your-tavily-key
```

Tavily's free plan allows 1,000 searches a month. JARVIS counts them: a warning
shows on its card at start-up from 80% and again from 90%, and at 95% it uses
the other search services until next month. On another plan, change
`web: tavily_monthly_credits` in `config.yaml`.

Brave (`BRAVE_API_KEY`) and Serper (`SERPER_API_KEY`) keys work too.

**With Google: a second model service.** Google's free models are sometimes
too busy to answer. With a free key from
[console.groq.com](https://console.groq.com) JARVIS carries on: Groq answers
short simple questions, and when Google is down it can still look things up,
open apps, play music and set reminders. Sending, deleting, changing your
calendar, code and documents wait for Google.

```
GROQ_API_KEY=your-groq-key
```

Any service that speaks the OpenAI chat format works instead, a local Ollama
included: change `assistant: second:` in `config.yaml`.

Never share this file. It's already in `.gitignore`.

### 5. Check everything

```
python jarvis.py --setup
```

This tells you exactly what's missing, if anything, and how to fix it. Fix
anything marked `MISSING` or `BROKEN`, then run it again until it says
**"All set."**

### 6. Talk to it

Start in text mode first, to confirm the brain works without wrestling with
microphones:

```
python jarvis.py --text
```

Try: *"what's my battery at"*, *"what's the weather in Pune"*,
*"remember that I prefer chai over coffee"*, *"open chrome"*.

Then go live:

```
python jarvis.py
```

Wait for **"Systems online"**, then say **"Jarvis, what's my battery at?"**
in one breath, or "Jarvis" and then talk. After that just carry on: the
conversation stays open until it's been quiet for five minutes, or you say
"bye" or "hold on". To turn it off, say *"goodbye Jarvis"* or press Ctrl-C.

You can talk over it. Start speaking while JARVIS is replying and its voice
drops at once, then it stops and listens: say *"stop"* to just stop it, or
say what you want instead. Only a voice does this: typing, tapping the
laptop or the desk, and coughing don't. A quick "stop" on its own takes
about a second (JARVIS checks the word first). Keep talking while it's
still thinking and it adds what you said to your request. In push mode,
ENTER, Space or Esc interrupt too.

A small card sits in the bottom-right corner of the screen, above the
taskbar, and shows what JARVIS is doing. While it waits for you it's faded
and still. While you talk a waveform moves and your words appear under
"You:". While it works out an answer the ring spins, and an amber label
says what it's doing ("Searching the web"). While it speaks, the sentence
it's saying shows as a subtitle. Say "full screen" and the same window
opens up over the whole screen, with what it's doing and any build; "back to
the corner" makes it the card again. It fits itself to the screen it's on:
"put it on the TV" (or the projector), "make it bigger", "smaller", "hide my
words" when others can see it. Drag it anywhere. It never takes your
keyboard, so ENTER still goes to the console. Change it, or turn it off,
under `hud:` in `config.yaml`. The card only appears in voice mode.

On Windows you can just double-click `start_jarvis.bat`. On Mac/Linux,
`chmod +x start_jarvis.sh` once, then run `./start_jarvis.sh`.

---

## Making it yours

Everything personality-related lives in `config.yaml`.

**How it addresses you.** "Sir" most of the time and "Boss" now and then,
the way a person varies it. Change `user: address_as:` and
`user: address_sometimes:` (blank = never) to whatever you like; the
`_devanagari` versions are used in Hindi and Marathi replies.

**Greetings.** JARVIS greets you when it starts ("Good morning, Sir. All
systems are up."), and the first reply of the day, after a few days away,
on your birthday (`user: birthday: "MM-DD"`) or late at night opens with a
short greeting that fits. It remembers the last few, so it doesn't repeat
itself. `greetings: enabled: false` turns them off.

**The voice.** `voice: tts_voice:` — currently `en-GB-RyanNeural`, the closest
free voice to the films. Others worth trying:

| Voice | Sounds like |
|---|---|
| `en-GB-RyanNeural` | British male, crisp — the default |
| `en-GB-ThomasNeural` | British male, softer |
| `en-GB-SoniaNeural` | British female |
| `en-IN-PrabhatNeural` | Indian male |
| `en-IN-NeerjaNeural` | Indian female |

Run `edge-tts --list-voices` to see all several hundred of them.

For a different premium voice, put an [ElevenLabs](https://elevenlabs.io)
key and voice ID in `.env` and it's used automatically. Costs money, and
only use voices you have the rights to (the films' JARVIS voice isn't
licensed for this); the free Microsoft voice is honestly very good.

**The "AI colour".** A light effect on the voice (a little EQ, a faint
doubled voice and a short room) that hints at the films' AI without copying
anyone. `voice: ai_filter:` 0.6 is the light version, 1 the full one, 0
off. It adds about 10-30 ms before a reply's first word.

**When Microsoft's voice is down.** JARVIS carries on in Kokoro, a natural
British voice that runs on your laptop (`voice: backup_voice: kokoro`),
instead of the robotic Windows voice. It's too slow to be the everyday
voice (about 2 s a sentence), so it's only the backup. It needs
`pip install kokoro-onnx` and two model files; `python jarvis.py --setup`
says where to get them if they're missing. `backup_voice: system` uses the
Windows voice instead.

**A fast voice.** While you're talking to JARVIS it keeps one connection to
Microsoft's voice open, so each sentence takes about half a second to
prepare instead of one to three seconds. It opens when a conversation
starts and closes after five minutes without use
(`voice: keep_connection_seconds:`). `voice: live_connection: false` goes
back to a new connection for every sentence.

**Its personality.** The whole character lives in one string: `PERSONA` at the
top of `core/brain.py`. Rewrite it and it becomes someone else entirely.

**Speech to text.** `voice: engine: parakeet` is the default: NVIDIA's
Parakeet (free, English), which runs on your machine. `python jarvis.py --setup`
downloads it once (about 630 MB) into `.cache/jarvis/parakeet` in your user
folder. On recordings of Indian speakers it got 6% of words wrong where
Whisper `base` got 12%, and it takes 0.3 to 0.5 s for a short sentence instead
of about 1.2 s. When it isn't sure (spoken Hindi, for example), Whisper listens
too. Names and terms you use go in `voice: vocabulary:`. `engine: whisper` goes
back to Whisper alone; `voice: speech_hint:` and `whisper_model:` are for
Whisper only.

**Hindi and Marathi.** Ask JARVIS to speak Hindi or Marathi and it answers in
that language with a native voice (`voice: tts_voice_hindi:` and
`tts_voice_marathi:`). You can speak Hindi to it as well: speech
recognition turns it into English text, which works well. Spoken Marathi
isn't understood by these speech models, so type it, or speak English or
Hindi.

**The quick "Let me look."** When an answer has to wait for a tool (weather,
a web search), JARVIS says something short that fits ("Let me look.", "Right, on it.") straight away instead of going
quiet for a few seconds. `voice: acknowledge_tools: false` turns that off.

**Staying in conversation.** You say the name once; then the conversation
stays open for `voice: conversation_minutes:` (5) of quiet. With your voice
taught to it (`--enrol-voice`), it answers you and lets other people in the
room go, unless they say "Jarvis" (`speaker: only_owner:`). When it can't
make you out over the noise it asks again instead of guessing. Set
`wake_word: follow_up: false` if you'd rather say the name every time. Say
"bye" or "that's all" to end the conversation, "hold on" to pause it, or
"goodbye Jarvis" / "shut down" to turn it off. "Okay, bye Jarvis" works
too, and a goodbye at the end of something longer ("Just having my dinner.
So bye.") gets its answer first, then ends the conversation.

**Noisy places.** Music, a car, traffic, wind or a crowd are fine while your
voice is clearly louder. When the noise is as loud as you are at the laptop,
no setting helps; a headset does, because its microphone is at your mouth.
Plug one in at any time and JARVIS moves over to it by itself
(`voice: follow_headset:`).

**Which folders it can touch.** `safety: allowed_paths:` — it can only read
and write inside these. Add folders as you need them. `forbidden_paths` wins
over everything.

**What it asks permission for.** `safety: confirm_before:` — currently
deleting files, running shell commands, and running Python. It'll ask out
loud and wait for a spoken "yes".

---

## Giving JARVIS your Google account

Optional, ~10 minutes, free, no card. Without it, JARVIS still opens your
Google apps ready-filled in the browser; with it, it acts in them itself.
Use the personal Google account whose mail and calendar it should use.

1. Go to [console.cloud.google.com](https://console.cloud.google.com), choose
   **New project**, name it `JARVIS`, **Create**.
2. **APIs & Services → Library**: enable **Google Calendar API**, **Gmail
   API**, **Google Tasks API**, **Google Drive API**, **Google Docs API**,
   **Google Sheets API** and **Google Slides API**.
3. **Google Auth Platform → Get started**: app name `JARVIS`, your email,
   audience **External**, **Create**.
4. **Audience → Test users → Add users**: add the Google account you'll
   sign in with, **Save**. While the app is in "Testing", only accounts on
   that list can sign in, and Google ends the sign-in every 7 days
   (JARVIS reminds you a day before and when it ends). **Publish app** would
   remove the 7-day limit, but Google greys it out until the Branding page
   has a homepage, a privacy policy link and an authorised domain, so the
   test-user list is the quick way.
5. **Clients → Create client → Desktop app → Create → Download JSON**, and
   save it as `data\credentials.json` in the jarvis folder. (`data/` is never
   committed to git.)
6. In a terminal: `python jarvis.py --google-signin`. A browser opens once;
   Google warns that it "hasn't verified this app": that's expected for your
   own app, so choose **Advanced → Go to JARVIS** and allow it. The sign-in
   is kept in `data/token.json`, on this laptop only.
7. In `config.yaml`, set `skills: google: true`, and run
   `python jarvis.py --setup`: it should say "Google account signed in".

**"Access blocked: JARVIS has not completed the Google verification
process" (Error 403: access_denied)** means the account you signed in with
isn't on the test-user list (step 4). Add exactly that account under
**Google Auth Platform → Audience → Test users**, save, and run
`python jarvis.py --google-signin` again. Ignore the **Settings → Advanced
settings** page: those claims are for websites that use "Sign in with
Google", not for JARVIS.

Then: *"what's my day look like"* (calendar, inbox and tasks on screen),
*"any unread email from my professor"*, *"put lunch with Riya on Saturday at
one"*, *"add 'service the bike' to my tasks"*, *"find the budget sheet in my
Drive"*, *"make a Google Doc of the trip plan"*, *"turn this table into a
Google Sheet"*. Sending an email, deleting an event and uploading a file
always ask for your yes first.

---

## Giving JARVIS your room

For lights, fans, AC and TV, install
[Home Assistant](https://www.home-assistant.io/installation/) — the free
open-source hub that speaks to nearly every smart device made. A Raspberry Pi
or an old laptop is plenty.

Once your devices show up in it: **Profile → Security → Long-lived access
tokens → Create token.** Put the token and your Home Assistant URL in `.env`,
set `skills: smart_home: true` in `config.yaml`.

Then: *"lights to thirty percent"*, *"turn the AC to twenty-four"*,
*"movie night"*.

---

## Teaching JARVIS your voice

```bash
python jarvis.py --enrol-voice     # about a minute, once
```

It downloads a small voice model once (26 MB), then asks you to read six
lines close to the laptop, repeat three after it from across the room, and
say a few short answers ("Yes.", "Stop."). Only the voiceprint is kept
(`data/voiceprint.npz`, a few hundred numbers); the recordings are not.

From then on JARVIS knows who is speaking: **you**, somebody you gave your own
access ("Jarvis, give Priya my access": she's known by her voice too, and gets
everything you do), or a **guest**, who can chat, look things up and open
websites, but never sees your files, emails or memories. A single short word is
too little to know anyone by, so it also goes by who spoke last; "Priya will be
speaking now" helps it. The steps JARVIS asks about first need your voice:

- someone else asks: "That one needs Sir's voice, so I won't delete it."
- your yes has to be yours on its own: someone else saying "yes" to *your*
  request doesn't count. A quick "Yes." is too short to tell anyone by, so
  JARVIS asks "Shall I go ahead? If so, say: yes, go ahead." If it still
  isn't sure, it asks once more, then says no politely.
- "Yes for everything" (Python, terminal) skips the question only when the
  request itself was clearly in your voice.
- typing in text mode is always trusted: whoever is at the keyboard.

It keeps learning your voice from requests where it was sure it was you,
so a cold or another room doesn't throw it. The HUD shows a small "you" or
"guest" beside what it heard.

If it keeps asking your "yes, go ahead" again, teach it that phrase, with
someone else there for two minutes to compare: `python jarvis.py --enrol-yes`.
It's only used if your guest's voice stays clearly below yours.

**From further away.** Windows runs a noise filter on a laptop's microphone that
can take a voice across the room away. `python jarvis.py --check-distance`
(a minute, once) has you read six lines, from the chair to two metres away, and
keeps whichever way hears you best.

To try it with someone else's voice: `python jarvis.py --check-voice`
(each thing said gets "you" or "not you" and its score). Enrol again any
time; the new voiceprint replaces the old one.

---

## When something misbehaves

**It doesn't hear its name.** Run `python jarvis.py --teach-name` and say
"Jarvis" the way you always do. Check the right microphone is your system
default. Someone talking beside you is the hardest case: say it again, or
"Hey Jarvis". ENTER in its window always works too. Try
`mode: push` to confirm everything else works.

**It cuts you off mid-sentence.** It shouldn't any more after a sentence
that sounds unfinished ("Can you do one thing?", "...add it to the...",
"um"): it waits up to `voice: unfinished_silence_seconds:` (3 s) for the
rest, and one request can run to `max_listen_seconds:` (60 s). If you pause
for longer, raise the first. If it cuts in when you pause *after a finished
sentence* to add details, raise `silence_seconds:` to 1.5, but every reply
then starts about half a second later.

**It stops listening while you're still talking, or says "didn't catch
anything".** Run `--setup`: it should say `speech detection: Silero VAD`.
If it does, lower `voice: vad_threshold:` to 0.35 so quieter speech counts,
and check Windows is using the microphone you're speaking into.

**It stops itself mid-reply, printing "● listening (you cut in)..." when
nobody spoke.** It took something for your voice: someone else talking
nearby, or a cough with a lot of voice in it. It carries on within a second
if it heard nothing. If that happens often, raise
`voice: barge_in_margin_db:` to 15. After a big volume change it re-learns
its own voice within a sentence or two. `voice: barge_in: false` turns
talking over it off.

**It doesn't stop when you talk over it.** Speak at your normal volume,
facing the laptop: its voice should drop within a fraction of a second, and
it stops a moment later. A single quick "stop" goes through a word check,
so it stops about a second later; "Jarvis, stop" stops it at once.
Lower `voice: barge_in_margin_db:` to 9 to make it easier, though it may then
stop itself now and then. With headphones it can't hear itself, so it works
every time. `--setup` should say "interrupt by voice: on".

**The window is heavy on the laptop.** Set `monitor: effects: light` (fewer
neurons, no glow). It also
drops to the light look by itself when it can't keep up, draws nothing while
nothing happens, and holds still while JARVIS works out what you said.

**The card in the corner doesn't appear** (and it printed "[hud] couldn't
open the HUD"). `--setup` should say "HUD on" with a WebView2 version.
WebView2 is Edge's engine and comes with Windows 11; if setup can't find
it, install Microsoft's "WebView2 Evergreen Runtime". JARVIS works the same
without the card. If it's in the way, drag it, change `hud: position:`, or
set `hud: enabled: false`.

**It sounds robotic, and prints "Microsoft's online voice refused the
request".** Microsoft changed its voice service and edge-tts needs
updating: `pip install -U edge-tts`. Until then JARVIS uses the Windows
voice, so it sounds plainer but still talks.

**Hindi or Marathi replies are on screen but not spoken.** Only Microsoft's
online voices speak them (Windows' own voices here are English only). When
one of them doesn't answer, JARVIS hands the sentence to a backup voice
(`voice: tts_backup_voices:`) and prints which; only if every voice fails
does a reply stay on screen. `--setup` checks both languages.

**It answers in the wrong language.** Say plainly which one you want:
"speak in Hindi", "Marathi please", "back to English". JARVIS keeps to it
until you switch again or restart (`assistant: reply_language:` sets the
starting one). If it misheard the language's name, it asks; answer "yes,
Hindi".

**It mishears you.** Speak after "● listening..." appears, close to the
microphone. Names it should expect go in `voice: vocabulary:`. Run `--setup`
and check that its speech line says Parakeet: without its files JARVIS falls
back to Whisper, which makes about twice as many mistakes.

**Web searches come back empty.** Without a search key JARVIS scrapes
result pages, which some networks block. Add a free `TAVILY_API_KEY` to
`.env` (step 4 of Setup). `--setup` shows which search service answered and
how fast. Failing that, update the scraper: `pip install -U ddgs`.

**A hard question takes ten seconds or more.** That's the stronger model
thinking it through (`solve_carefully`): about five seconds for a typical
problem, around fifteen for a very hard one. Everyday questions don't go
there. If it's used for easy ones too, or its answers go wrong, see
`assistant.reasoning_thinking` in `config.yaml`.

**A drafted document says "Draft written by Jarvis: check all values".** A
model wrote every number in it, so check them before you share it, then
delete the line (or set `documents: draft_note: false`). A chart of numbers
nobody gave is left out.

**A document has empty "[Insert figure]" boxes, or a wrong picture.** Say
"the images are missing": JARVIS computes a figure for each empty box in the
background (under a minute) and reopens the document. "Remove figure 5"
takes out a wrong one and renumbers the rest. The stress, thermal and
topology figures come from a simplified 2D model of the part (its size,
load, thickness and material are printed under each one), so they show the
design principle, not a certified analysis.

**It keeps asking before the same step.** When it asks, answer "always
yes" or "always no". It repeats what it will remember, and keeps it after a
restart. "Always yes" covers one person (emails), one project (changes to
its files) or one folder (uploads to Drive); it's never offered for deleting
or for running scripts. "What have I always allowed?" lists them, "start
asking me again about emails" removes one.

**It says "That page contains instructions meant for me".** Something it
read (a page, an email, a file) contains text written to give an assistant
orders. While that text is in the conversation JARVIS asks before every step
that changes, opens or sends something, even one you've always allowed. If
the text is harmless, say yes; "clear context" ends it.

**It keeps asking before running Python.** Answer "yes, and don't ask me
again" (or "yes for everything"): it stops asking about that kind of step
until you restart it. It always asks before deleting anything.

**Equations come out as pictures.** Editable Word equations need Office's
own converter, found automatically where Office is installed. `--setup`
says whether it found it.

**It answers talk that wasn't for it.** Teach it your voice
(`--enrol-voice`): then only you, or someone who says "Jarvis", gets an
answer. In a meeting, say "hold on", or set `wake_word: mode: push`.

**Transcription is poor.** Add the names and terms it mishears to
`voice: vocabulary:` (keep the list short), and check with `--setup` that
the Parakeet speech model is in use.

**It's slow to reply.** After each reply JARVIS prints a `[timing]` line,
counted from the moment you stopped talking:

```text
   [timing] after you stopped: heard you 1.2s, first word 2.6s · model 0.7s to first words
```

*heard you* is waiting for you to finish and writing down your words, *first
word* is when JARVIS started talking, *model* is the AI service's share, and any
tools are listed with their times. When a line like "Let me look." filled a wait, an
*answer* time shows when the real answer began. So the line says whether
the wait is transcription, the AI service, a slow tool or the network. Whatever
*first word* leaves after *heard you* and *model* is the voice: normally
about half a second. If it's well over a second, run `--setup`: its voice
line should say "over a connection kept open". First run is
always slow (it downloads the speech models). Beyond that, Google's free
tier is rate-limited (a handful of requests per minute): if you chain a lot
of tool calls back to back you can hit a `429` error; wait a few seconds
and try again.

**The microphone shows as in use.** In voice mode the microphone stays open
the whole time, so your first word is never cut off while it opens. The
sound only passes through a two-second buffer in memory: nothing is
kept or sent anywhere. The first words after a silence are written down on
your machine to look for the name, and thrown away if it isn't there.

**"My OpenRouter credit is used up"**, or its limit. Top up at
[openrouter.ai/credits](https://openrouter.ai/credits), or raise the limit on
your key. `python jarvis.py --setup` shows what's left.

**"Gemini servers are swamped" / `503 UNAVAILABLE`.** That's Google turning
a model away under load. It's not your setup and not your key. JARVIS
already copes: it moves on to the backup models in `assistant.fallback_models`
and skips the busy one for a few minutes. Run `python jarvis.py --setup` to
see which models are answering right now. If even the backups are busy, wait
a few minutes, or add another model that `--setup` shows as answering.

**"No such file or directory" on your own files.** The path isn't in
`safety: allowed_paths:`. Add it.

**It refuses something reasonable.** Check `forbidden_paths` and
`confirm_before` in `config.yaml`.

---

## How it's put together

```
jarvis.py              the loop: wake -> listen -> think -> speak
config.yaml            personality, voice, safety rules
.env                   optional extras only (never share this)

core/
  brain.py             the model + the agentic tool-calling loop
  gemini.py            busy-model failover, timeouts, model bench
  openrouter.py        OpenRouter: which host gets what, and its privacy rule
  voice_in.py          the microphone, the name, speech-to-text
  attention.py         is it being spoken to? answer, ignore or ask again
  devices.py           moves to a headset when you plug one in
  voice_out.py         text-to-speech
  echo.py              tells your voice from JARVIS's own (talking over it)
  hud.py               JARVIS's window: the card in the corner, or full screen
  window.py            where it goes and how big, on any screen
  memory.py            SQLite: facts, transcript, reminders, "always yes / no"
  outside.py           marks text from outside, spots orders hidden in it
  learn.py             picks up lasting facts about you after a conversation
  config.py            settings + the path guardrails

skills/                  <- everything JARVIS can DO
  registry.py          collects skills into tools the model can call
  system_control.py    apps, files, volume, screen, shell
  web.py               search, pages, weather, news
  knowledge.py         remember / recall / forget
  reminders.py         reminders and timers
  briefing.py          the morning briefing
  code.py              writes and runs Python
  visuals.py           pages in their own window: the kit, error checks
  ui_builder.py        build_ui: detailed (designer model) / advanced builds
  maps.py              plan_route: real routes and the places along them
  google_links.py      opens Google apps ready-filled (no sign-in)
  google_services.py   your Google account: Calendar, Gmail, Tasks, Drive,
                       Docs, Sheets, Slides, "my day"
  imagery.py           image generation
  claude_code.py       hands big builds to Claude Code (your Pro plan)
  build_reader.py      a build's live output, step by step
  monitor.py           shows it in JARVIS's window, with its own work
  smart_home.py        Home Assistant

ui/
  kit/                 JARVIS's UI kit: the look and the jv-* components
  jarvis/              the page of JARVIS's window
  vendor/              three.js, Leaflet, Chart.js, stored here (offline)
```

**Adding a new ability** is deliberately easy. Write a function, describe it,
register it — the model works out the rest:

```python
# skills/my_skill.py
from skills.registry import obj, s

def order_chai(sweetness: str = "medium") -> str:
    # ...your code...
    return f"Chai ordered, {sweetness} sweet."

def register(reg):
    reg.add("order_chai",
            "Order chai. Use when the user wants tea.",
            obj({"sweetness": s("less, medium or extra")}),
            order_chai)
```

Then add `"my_skill": "skills.my_skill"` to `SKILL_MODULES` in
`skills/registry.py` and `my_skill: true` under `skills:` in `config.yaml`.
You never write a single line telling it *when* to call your function — it
reads the description and decides.

---

## A word on privacy and safety

Your microphone audio is transcribed **on your own machine**: Parakeet and Whisper run
locally, nothing is uploaded to transcribe it. Listening for the name
"Jarvis" happens there too, and what's said without it is dropped. In voice mode
the microphone stays open (so no first word is lost), but the sound only
passes through a two-second buffer in memory; nothing is kept.

What *does* leave your laptop: the transcribed text of what you say, sent
to the AI service to be thought about, with what JARVIS remembers that fits
the question, and screenshots when you specifically ask JARVIS to look at your
screen. With OpenRouter it goes only to hosts that promise to keep nothing
("zero data retention"), named one by one in `config.yaml`; that rule is in the
code and no setting loosens it. With `service: google` it goes to Google. That's the trade made for
fast replies — a local model on ordinary laptop hardware is slow enough
(a minute or more per reply) that it stops feeling like a conversation. If
you'd rather nothing ever leave the machine and are fine with slower
replies, `core/brain.py` can be pointed back at a local Ollama model
instead — ask if you want that reverted.

With `service: google` and a second model service (`GROQ_API_KEY`), short simple questions go
to it instead of Google. When Google is down, everything JARVIS can still do
goes through it, including an email or calendar you ask it to read then.
What JARVIS remembers about you is never sent to it.
`assistant: simple_questions` and `limited_mode` switch the two uses off.

Route maps send the places you name to free map services (Valhalla and
OpenStreetMap's servers for the route and places, Open-Meteo for elevation
and weather, Nominatim for town names), the way a map website would. Your
Google sign-in stays in `data/token.json` on this laptop; JARVIS talks to
your Google account directly, nothing goes through anyone else.

When JARVIS hands a job to Claude, the brief goes to Anthropic through
Claude Code, under your Claude account. Those jobs can only read and write
files inside their own folder in `~/JarvisWorkspace`, and they can't run
commands unless you set `claude_code.allow_shell: true`. Letting Claude work
on one of your own project folders always asks for your yes first.

What JARVIS did is logged for two weeks in `data/telemetry/` on this laptop:
which steps ran, how long they took and whether they failed, never your words,
emails or documents.

Your memory database is a plain file at `data/jarvis.db`. It never leaves your
machine as a file; the facts about you, and any memory a request is about, go
to Google with that request. Delete it and JARVIS forgets everything. It also
notes in one line each document, build and paper search it finishes (what and
where, never the text): "forget the brake caliper" removes those too.

When a conversation in which you said something about yourself ends, those
sentences go to Google once more (never to the second service) to pick out
lasting facts, at most ten times a day.

Each time you talk over JARVIS, one line goes in `data/cutins.log` (scores,
the words, what came of it; never audio), to find out why it stops itself.

Your voiceprint (`data/voiceprint.npz`) is made and checked on your laptop
too; no voice is uploaded for it. Each decision is noted in
`data/speaker.log` (the score and the first words heard), so a wrong call
can be traced. Delete `voiceprint.npz` and risky steps take anyone's yes
again.

It can run shell commands and delete files. The `confirm_before` list and
`allowed_paths` in `config.yaml` are your seatbelt — loosen them deliberately,
not casually.

---

## Where to take it next

Done so far: streaming replies (it starts talking as soon as its first
sentence is written), the work tools (documents, hard problems, data
science, research and search), talking over it (it stops and listens, the
way the real one does), its window (a card, or the whole screen), its voice and
character, screens, maps and your Google apps, and knowing your voice
(only you approve the risky steps). Next, in this order:

- **People and guests** — it knows who your people are, and treats a guest
  as a guest.
- **Proactive JARVIS** — a background loop that speaks up unprompted: battery
  low, a meeting in ten minutes, it's 2am and you're still working.
- **Phone access** — expose it over your local network so you can talk to the
  same assistant, with the same memory, from anywhere in the house.

Ask me for any of these and I'll build it into this codebase.

## Credits

`core/voice_title.npz` (Sir or Ma'am from a voice) holds a few numbers fitted on
speakers of [LibriSpeech](https://www.openslr.org/12) (Panayotov, Chen, Povey and
Khudanpur; CC BY 4.0). No recordings are included.

