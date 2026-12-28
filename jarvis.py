#!/usr/bin/env python3
"""
    ▄▄▄· ▄▄▄  ▌ ▐·▪  .▄▄ ·
    ▄█▀▄ ▀▄ █·▪█·█▌██ ▐█ ▀.     J A R V I S
    ▐█▄▄▌▐▀▀▄ ▐█▐█•▐█·▄▀▀▀█▄    a personal assistant that actually does things

Run it:
    python jarvis.py            voice mode — say "Jarvis", then talk
    python jarvis.py --text     type instead of talk (good for testing)
    python jarvis.py --setup    check that everything is installed correctly
"""

from __future__ import annotations

import argparse
import json
import os
import random
import re
import sys
import tempfile
import threading
import time
from pathlib import Path

os.environ.setdefault("PYGAME_HIDE_SUPPORT_PROMPT", "1")  # no pygame banner
sys.path.insert(0, str(Path(__file__).resolve().parent))

# Check secure connections against the operating system's certificates, not
# Python's own list. This laptop's security software (Forcepoint One
# Endpoint) inspects some connections with its own certificate, which
# Windows trusts and Python's list doesn't, so now and then a request failed
# "certificate verify failed: self-signed certificate in certificate chain"
# (seen on the main Gemini model, 2 Dec 2026), and one such failure benched
# it for five minutes. Verification is unchanged, only the list differs;
# handshakes measured the same. Before any import that sets up a connection
# (edge-tts builds its SSL context when it's imported).
try:
    import truststore
    truststore.inject_into_ssl()
    SYSTEM_CERTIFICATES = True
except Exception:                       # not installed, or Python < 3.10
    SYSTEM_CERTIFICATES = False

from core.brain import Brain          # noqa: E402
from core.config import Config        # noqa: E402
from core import greeting             # noqa: E402
from core.consent import Declined, describe_action, parse_yes_no, wants_no_more_questions  # noqa: E402
from core.hud import Hud              # noqa: E402
from core.speech_stream import SentenceSplitter  # noqa: E402
from core.memory import Memory        # noqa: E402
from skills.registry import Registry  # noqa: E402

# Non-blocking "did the user try to interrupt me" keypress check, used by
# barge-in in push mode. On Windows ENTER, Space or Esc interrupt (the key
# that talks to JARVIS stops it too); anything else typed into its window
# is dropped, so typing doesn't cut a reply off. POSIX (no raw terminal
# mode here) needs a full Enter press.
_INTERRUPT_KEYS = ("\r", "\n", " ", "\x1b")

if sys.platform == "win32":
    import msvcrt

    def _key_pressed() -> bool:
        hit = False
        while msvcrt.kbhit():
            key = msvcrt.getwch()            # consume it
            if key in ("\x00", "\xe0"):      # arrows, F-keys: a second code follows
                if msvcrt.kbhit():
                    msvcrt.getwch()
            elif key in _INTERRUPT_KEYS:
                hit = True
        return hit

    def _flush_keys() -> None:
        while msvcrt.kbhit():
            msvcrt.getch()
else:
    import select

    def _key_pressed() -> bool:
        ready, _, _ = select.select([sys.stdin], [], [], 0)
        if ready:
            sys.stdin.readline()
            return True
        return False

    def _flush_keys() -> None:
        while select.select([sys.stdin], [], [], 0)[0]:
            if not sys.stdin.readline():
                break               # end of input (not a terminal)

BANNER = r"""
   ╦┌─┐┬─┐┬  ┬┬┌─┐
   ║├─┤├┬┘└┐┌┘│└─┐     online
  ╚╝┴ ┴┴└─ └┘ ┴└─┘
"""

# Shut JARVIS down (any phrase starting "goodbye" does too).
GOODBYES = {"goodbye jarvis", "shut down", "shutdown", "power down",
            "goodnight jarvis", "good night jarvis", "exit", "quit"}
# End the conversation without shutting down: voice mode stops listening
# for follow-ups and waits for the wake word / ENTER again. In text mode,
# where there's nothing to go back to, these quit. Matched give or take
# the assistant's name and the words in _AROUND_SIGN_OFF at either end.
SIGN_OFFS = {"bye", "bye bye", "that's all", "thats all", "that is all", "that's all for now",
             "thats all for now", "stop listening", "go to sleep"}
_AROUND_SIGN_OFF = {"ok", "okay", "so", "alright", "well", "then", "thanks"}

# Said the instant a reply has to wait for a tool (the tool, then another
# model call: seconds of silence otherwise). Rendered ahead of time, so they
# play with no delay: English at start-up, Hindi or Marathi in the background
# the first time replies are in it (an English "One moment" before a Hindi
# answer is the language mixing users notice). voice.acknowledge_tools:
# false turns them off. {addr} is user.address_as ("Sir"), {alt} the form
# used now and then (user.address_sometimes, "Boss"); some say neither, as a
# person would. Played in a shuffled order, so no line comes round twice
# before the others have.
ACKS = {
    "english": ("One moment, {addr}.", "On it, {alt}.", "Just a second, {addr}.",
                "Right away, {addr}.", "Working on it.", "Bear with me, {addr}.",
                "Give me a moment.", "Leave it with me, {alt}."),
    "hindi": ("एक पल, {addr}।", "अभी करता हूँ, {alt}।", "बस एक सेकंड, {addr}।",
              "जी, {addr}, देखता हूँ।"),
    "marathi": ("एक क्षण, {addr}.", "लगेच करतो, {alt}.", "एक सेकंद, {addr}.",
                "हो, {addr}, बघतो."),
}


def _plain(text: str) -> str:
    """Lower case, no punctuation (Whisper adds it: "Bye, Jarvis.")."""
    return " ".join(re.sub(r"[^\w\s']", " ", text.lower()).split())


def _is_sign_off(phrase: str, name: str) -> bool:
    """"Okay, bye Jarvis.", "So bye.", "That's all, Jarvis." Whisper often
    writes "bye" as "by" ("Okay, by Jarvis." in the 1 Dec log)."""
    plain = _plain(phrase).replace("thank you", "thanks")
    words = ["bye" if w == "by" else w for w in plain.split() if w != name]
    while words and words[0] in _AROUND_SIGN_OFF:
        words.pop(0)
    while words and words[-1] in _AROUND_SIGN_OFF:
        words.pop()
    return " ".join(words) in SIGN_OFFS


def exit_intent(text: str, name: str = "jarvis") -> str | None:
    """'quit', 'end' (the conversation, not JARVIS), 'after' (reply, then
    end the conversation) or None for anything else."""
    name = name.lower()
    clean = _plain(text)
    if clean in GOODBYES or clean.startswith("goodbye"):
        return "quit"
    if _is_sign_off(clean, name):
        return "end"
    # A farewell closing a longer message ("Nothing much, just having my
    # dinner. So bye.") deserves its reply; then the conversation's over.
    parts = [p for p in re.split(r"[.!?,;]+", text) if p.strip()]
    if len(parts) > 1:
        last = _plain(parts[-1])
        if _is_sign_off(last, name) or last in GOODBYES or last.startswith("goodbye"):
            return "after"
    return None


# ======================================================================
class Jarvis:
    hud = Hud(enabled=False)        # replaced in __init__ (tests build Jarvis without it)
    # The cache (Phase 9, core/cache.py): set in __init__ when it's on.
    store = None                    # core.cache.Store: data/cache.db
    cache = None                    # core.cache.Cache: layers 2-4
    _clip_hits_at_turn = 0          # the voice cache's hits when the turn began
    # Know who's talking (Phase 8): set in __init__ once the owner has enrolled.
    voice = None                    # core.speaker.VoiceID
    _pending_voice = None           # who said what was just heard (Ears.take_voice)
    _turn_voice = None              # ... for the turn in progress (handle())
    _answer_voice = None            # ... for the last answer to a confirmation

    def __init__(self, text_mode: bool = False):
        self.cfg = Config()
        self.text_mode = text_mode or not self.cfg.get("voice.enabled", True)

        self.memory = Memory(self.cfg.data_dir / "jarvis.db")

        self.registry = Registry(self.cfg, self.memory)
        loaded = self.registry.load_all()
        print(f"  skills online : {', '.join(loaded) or 'none'}")
        print(f"  tools ready   : {len(self.registry.names())}")

        self.speaker = None
        self.ears = None
        self.speech = None      # SpeechQueue: streamed replies, sentence by sentence
        self._acks: dict[str, list[tuple[str, Path]]] = {}   # language -> (text, file), ACKS
        self._acks_started: set[str] = set()
        self._ack_count = 0
        self._first_line = True     # next spoken sentence starts a new "Jarvis:" line
        self._acked = False         # this turn opened with an acknowledgement
        self._answer_at = None      # when this turn's real answer started playing
        self._turn_heard: dict = {} # Ears.last_timing for this turn's request
        # Set when a real sentence starts being synthesised (or the turn
        # ends): stops _keep_voice_warm.
        self._voice_in_use = threading.Event()
        self._keeping_warm = False
        if not self.text_mode:
            from core.voice_in import Ears
            from core.voice_out import Speaker, SpeechQueue

            self.speaker = Speaker(self.cfg)
            self.ears = Ears(self.cfg, speaker=self.speaker)
            self.ears.on_speech = self._on_speech
            self.ears.on_pause = self._on_pause
            if self.cfg.get("voice.streaming", True):
                self.speech = SpeechQueue(self.speaker)
                self.speech.on_start = self._show_spoken
            # Know who's talking (Phase 8, core/speaker.py): once the owner
            # has enrolled, every request is checked against their voiceprint
            # (after Whisper, while Gemini thinks), and only their voice
            # approves the steps that ask first (confirm()). Everything else
            # works for anyone.
            if self.cfg.get("speaker.enabled", True):
                try:
                    from core.speaker import VoiceID

                    voice = VoiceID(self.cfg)
                    if voice.ready:
                        self.voice = self.ears.voice_id = voice
                        print(f"  voice ID      : on (enrolled {voice.enrolled_at}, "
                              f"{len(voice.learned)} turns learned since)")
                    else:
                        print("  voice ID      : not enrolled, so risky steps take anyone's yes "
                              "(python jarvis.py --enrol-voice)")
                except Exception as e:
                    print(f"  voice ID      : unavailable ({e})")
        # The HUD (Phase 5, core/hud.py): a card on top of the screen showing
        # what's happening. Voice mode only. Its calls below never wait; the
        # waveform reads the open mic stream, "speaking" the speaker's flag.
        self.hud = Hud(self.cfg, enabled=not self.text_mode and bool(self.cfg.get("hud.enabled", True)),
                       level=(lambda: self.ears.mic.level(0.064)) if self.ears else None,
                       speaking=self.speaker.is_speaking.is_set if self.speaker else None)
        # Set while a confirmation question is being asked and answered, so
        # the interruption watcher doesn't grab the mic or the keyboard.
        self._confirming = threading.Event()
        # Interrupt by voice (Phase 4, core/echo.py): the guard ducks JARVIS's
        # voice when it hears the user over it, then pauses the reply to
        # listen. _interruption is what they said (for handle()); _lead_in an
        # interruption of say() (audio, since, when), for the next listen().
        self.guard = getattr(self.ears, "guard", None)
        self._interruption: str | None = None
        self._lead_in = None
        if self.guard is not None:
            duck = float(self.cfg.get("voice.duck_volume", 0.25))
            self.guard.on_duck = lambda: self.speaker.duck(duck)
            self.guard.on_unduck = lambda: self.speaker.duck(1.0)
            self.guard.on_barge = self._on_barge

        # The cache (Phase 9): one file, data/cache.db, never jarvis.db.
        # Layers 2-4 in any mode; layer 1 (spoken lines) in voice mode.
        from core import cache as cache_mod

        self.store = cache_mod.open_store(self.cfg)
        if self.store is not None:
            self.cache = cache_mod.Cache(self.cfg, self.store)
            if self.speaker is not None and self.cfg.get("cache.voice", True):
                from core.voice_cache import VoiceClips

                self.speaker.clips = VoiceClips(self.store, self.cfg.data_dir / "voice_cache",
                                                int(self.cfg.get("cache.voice_clips", 500)))
        self.brain = Brain(self.cfg, self.registry, self.memory,
                           confirm_fn=self.confirm, cache=self.cache)
        if self.speaker:
            # Devanagari is read in the voice of the language replies are in.
            self.speaker.language_source = lambda: self.brain.language
        self.running = True
        # Held while a conversational turn is in progress (listening,
        # thinking, replying). Background announcers — reminders, finished
        # Claude jobs — take it too, so they wait for a gap instead of
        # talking over JARVIS or into the open microphone.
        self._turn_lock = threading.Lock()
        self._approved: set[str] = set()    # "yes for everything" this session (confirm)
        # Set once the start-up greeting is said: a build that finished while
        # JARVIS was off is announced after it, not over it.
        self._greeted = threading.Event()

    # ------------------------------------------------------------------
    def say(self, text: str, pin: bool = False) -> None:
        """`pin`: a fixed line written in code, kept by the voice cache the
        first time it's said (Phase 9)."""
        print(f"\n  {self.cfg.assistant_name}: {text}\n")
        self.hud.subtitle(text)
        self._first_line = True         # streamed lines after this get their own label
        self._voice_in_use.set()        # real speech now: stop keeping the voice warm
        if not self.speaker:
            return
        if self.speech:
            self.speech.wait_idle()     # never talk over a streamed reply
        if self.text_mode or not self.ears:
            self.speaker.say(text, pin=True) if pin else self.speaker.say(text)
            return
        self._speak_interruptibly(text, pin=True) if pin else self._speak_interruptibly(text)

    def _speak_interruptibly(self, text: str, pin: bool = False) -> None:
        """Speak, but stop the instant the user tries to interrupt: a key in
        push mode, or their voice (the echo guard tells it from JARVIS's
        own). What they said over it goes to the next listen()."""
        self._forget_earlier_keys()
        guard = self._arm_guard()
        thread = threading.Thread(target=self.speaker.say, args=(text,),
                                  kwargs={"pin": True} if pin else {}, daemon=True)
        thread.start()
        try:
            while thread.is_alive():
                if guard is not None and guard.barged.is_set():
                    self._wait_for_echo_tail()
                    audio, since = guard.capture()
                    self._lead_in = (audio, since, time.perf_counter(), guard.heard)
                elif not self._interrupt_requested():
                    time.sleep(0.05)
                    continue
                print("  [interrupted]")
                self.speaker.stop()
                if self.speech:
                    self.speech.stop()        # releases the pause the guard put on
                thread.join(timeout=1.0)
                return
        finally:
            if guard is not None:
                guard.disarm()

    def _arm_guard(self):
        """The echo guard, armed for what comes next (None without it)."""
        if self.guard is not None and self.ears is not None:
            self.guard.arm()
        return self.guard

    def _on_barge(self) -> None:
        """The guard heard the user over JARVIS (on the mic thread): hold
        the reply at once. The turn's loop then listens to what they say."""
        if self.speech is not None:
            self.speech.pause()
        elif self.speaker is not None:
            self.speaker.pause()

    def _take_lead_in(self) -> dict:
        """listen() arguments for an interruption of say() just now: the
        audio from when the user started, and where the mic carries on; or
        {"heard": text} when the guard's word check already knows what
        they said."""
        lead, self._lead_in = self._lead_in, None
        if lead is not None and time.perf_counter() - lead[2] < 2.0:
            if len(lead) > 3 and lead[3]:
                return {"heard": lead[3]}
            return {"lead_in": lead[0], "since": lead[1]}
        return {}

    def _listen_next(self) -> str:
        """What the user says next: over the last say() if they cut in."""
        lead = self._take_lead_in()
        if lead.get("heard"):
            self._pending_voice = self._voice_of(word=True)
            return lead["heard"]
        text = self.ears.listen(**lead) or ""
        self._pending_voice = self._voice_of()
        return text

    def _voice_of(self, word: bool = False, judge: bool = True) -> dict | None:
        """Who said what was just heard (Phase 8): from listen(), or from
        the word check when that's where the words came from. The check
        starts now, after Whisper, and runs while Gemini thinks. An answer
        to a confirmation isn't judged here (judge=False): _owner_approves
        judges it, on its own, when it's needed. None without voice ID."""
        take = getattr(self.ears, "word_voice" if word else "take_voice", None)
        try:
            return take(judge=judge) if take is not None and self.voice is not None else None
        except Exception:
            return None

    # JARVIS's voice reaches the mic ~0.09 s after it pauses (core/echo.py).
    ECHO_TAIL_SECONDS = 0.15

    def _wait_for_echo_tail(self) -> None:
        """After a barge-in, let JARVIS's voice die away at the mic before
        capturing: the masked capture covers its last words, and listening
        carries on from audio with none of them in it (Whisper made words
        of them on 4 Dec: "boy." from "Boss")."""
        guard = self.guard
        if guard is None:
            return
        wait = guard.barged_at + self.ECHO_TAIL_SECONDS - time.perf_counter()
        if wait > 0:
            time.sleep(min(wait, self.ECHO_TAIL_SECONDS))

    # Steps a "yes for everything" covers for the rest of the session.
    # Deleting is never among them: it can't be undone.
    BLANKET_OK = {"run_python": "running Python scripts", "run_shell": "terminal commands",
                  "claude_edit_project": "letting Claude change project files"}

    def confirm(self, tool_name: str, args: dict) -> bool:
        """Asked before anything destructive. Says what will happen, and
        needs a clear yes. An unclear answer gets asked once more, then
        counts as no, said out loud so a cancelled step is never a surprise.
        "Yes for everything" / "don't ask me every time" approves that kind
        of step until JARVIS restarts (never deleting).

        With a voiceprint (Phase 8) only the owner's voice approves: a
        request in someone else's voice is refused at once, politely ("That
        one needs Sir's voice"), and a yes must be the owner's on its own
        (_owner_approves): the question asks for "yes, go ahead", long
        enough to tell who said it. Typed answers are trusted: whoever is at
        the keyboard. "Yes for everything" skips the question only for a
        request that was itself clearly the owner's (_blanket_covers)."""
        action = describe_action(tool_name, args)
        request = self._request_verdict()      # None without voice ID
        if tool_name in self._approved and self._blanket_covers(request):
            print(f"  [confirm] {action}: approved for this session")
            return True
        if self.text_mode or not self.ears:
            print(f"\n  [confirm] {action}\n            {json.dumps(args)[:200]}")
            reply = input("  Proceed? (y/n): ")
            answer = bool(parse_yes_no(reply))
            if answer:
                self._maybe_stop_asking(tool_name, reply)
            return answer
        if self.speech:
            self.speech.wait_idle()     # let the streamed sentences finish first
        if self.brain.cancelled:        # the user cut in meanwhile: nothing to ask
            return False
        if request is not None and request.who == "not_you":
            print(f"  [voice id] {request.describe()}: not the owner's voice, so no")
            self.voice.log("refused", request, action)
            return self._needs_owner(action)
        self._confirming.set()
        # A quick "yes" or "no" said over the question is a short word the
        # guard checks with Whisper: let that count as well as stop words.
        from core.voice_in import is_stop_word
        accept = getattr(self.ears, "word_accept", None)
        self.ears.word_accept = lambda t: parse_yes_no(t) is not None or is_stop_word(t)
        try:
            # With a voiceprint, ask for an answer long enough to tell who
            # gave it: a lone "Yes." never approves by itself (_owner_approves).
            ask = f"That will {action}. Shall I go ahead?" + (
                " If so, say: yes, go ahead." if self.voice is not None else "")
            for attempt in range(2):
                self._answer_since = time.time()     # word checks over the question count too
                # The question names the action, so only the re-ask is a fixed line.
                if attempt == 0:
                    self.say(ask)
                else:
                    self.say("Sorry, was that a yes or a no?", pin=True)
                self.hud.listening("yes or no?")
                reply = self._listen_for_answer()    # a yes said over the question counts
                print(f"  [you] {reply}")
                answer = parse_yes_no(reply)
                self._log_answer(action, reply, answer)
                if answer is not None:
                    if answer:
                        answer = self._owner_approves(action)
                    if answer:
                        self._maybe_stop_asking(tool_name, reply)
                    return answer
            self.say("I didn't catch a yes, so I'll leave it.", pin=True)
            return False
        finally:
            self._confirming.clear()
            self.hud.resume()
            if accept is not None:
                self.ears.word_accept = accept

    # -- Know who's talking (Phase 8) -----------------------------------
    def _request_verdict(self, wait: float = 1.0):
        """Whose voice asked for this turn (a speaker.Verdict), or None: no
        voice ID, or nothing to judge. A request made cutting in over JARVIS
        is never taken as someone else's: JARVIS's voice under it lowers the
        owner's score (0.16-0.36 on the raw mic, 4 Dec recordings)."""
        turn = self._turn_voice
        if self.voice is None or not turn or turn.get("verdict") is None:
            return None
        try:
            verdict = turn["verdict"].result(timeout=wait)
        except Exception:
            return None
        return self._as_heard(verdict, turn.get("cut_in"))

    @staticmethod
    def _as_heard(verdict, cut_in: bool):
        if cut_in and verdict.who == "not_you":
            from dataclasses import replace

            return replace(verdict, who="unsure")
        return verdict

    def _follow_voice(self, text: str) -> None:
        """Once the request's voice is judged (started after Whisper, done
        while Gemini thinks): the HUD's mark, data/speaker.log, and learning
        from a confident turn (never from a cut-in, which has JARVIS's voice
        under it)."""
        turn = self._turn_voice
        if self.voice is None or not turn or turn.get("verdict") is None:
            return
        cut_in = bool(turn.get("cut_in"))

        def judged(future) -> None:
            try:
                verdict = self._as_heard(future.result(), cut_in)
                self.hud.voice(verdict.label)
                self.voice.log("request" + (" (cut in)" if cut_in else ""), verdict, text)
                if not cut_in:
                    self.voice.consider(verdict)
            except Exception as e:      # never let this break a turn
                print(f"  [voice id] {e}")

        turn["verdict"].add_done_callback(judged)

    def _blanket_covers(self, request) -> bool:
        """Whether "yes for everything" skips the question for this request.
        No voiceprint: always, as before. With one, only for a request that
        is itself proof of the owner's voice (listened to normally, at the
        approval bar): on 16 Dec a guest's request scored 0.38, just under
        "you", and a blanket approval asks nothing more."""
        if self.voice is None:
            return True
        return (not (self._turn_voice or {}).get("cut_in")
                and self.voice.approves_request(request))

    def _owner_approves(self, action: str):
        """A yes was heard: was it the owner's? With no voiceprint, yes.
        Only the answers count, never the request. Judged together, the
        owner's long request outweighed anyone's short "yes" to it, so
        another person's yes to the owner's request passed as the owner's
        (16 Dec). So the answer must be the owner's on its own, and long
        enough to tell (VoiceID.approves): a lone "Yes." never is. Not sure:
        once more, "yes, go ahead", judged with the first answer (unless that
        one had JARVIS's voice under it). Not the owner, or still not sure:
        a polite no (_needs_owner)."""
        if self.voice is None:
            return True
        first = self._answer_voice or {}
        answers = [first["audio"]] if first.get("audio") is not None else []
        verdict = self.voice.approves(*answers)
        self.voice.log("approve", verdict, action)
        print(f"  [voice id] the answer: {verdict.describe()}")
        if verdict.who == "you":
            return True
        if verdict.who == "not_you" and not first.get("cut_in"):
            return self._needs_owner(action)
        self._answer_since = time.time()
        self.say("To be sure it's you, please say: yes, go ahead.", pin=True)
        self.hud.listening("say 'yes, go ahead'")
        reply = self._listen_for_answer()
        print(f"  [you] {reply}")
        said = parse_yes_no(reply)
        self._log_answer(action, reply, said)
        if not said:
            return Declined(f"Understood. I won't {action}." if said is False
                            else f"I didn't catch a yes, so I won't {action}.")
        if first.get("cut_in"):         # JARVIS's voice under it: only the new one
            answers = []
        more = self._answer_voice or {}
        if more.get("audio") is not None:
            answers.append(more["audio"])
        verdict = self.voice.approves(*answers)
        self.voice.log("approve again", verdict, action)
        print(f"  [voice id] the answers: {verdict.describe()}")
        if verdict.who == "you":
            return True
        return self._needs_owner(action, sure=verdict.who == "not_you")

    def _needs_owner(self, action: str, sure: bool = True) -> Declined:
        """The polite no (the user's choice, 11 Dec: "That one needs Sir's
        voice"). Said to whoever asked, so it names the owner rather than
        calling the speaker Sir."""
        owner = self.cfg.address_as[:1].upper() + self.cfg.address_as[1:]
        if sure:
            return Declined(f"That one needs {owner}'s voice, so I won't {action}.")
        return Declined(f"I couldn't be sure that was {owner}'s voice, so I won't {action}.")

    def _listen_for_answer(self) -> str:
        """The answer to a yes/no question. 11 Dec: a spoken yes to deleting
        a calendar event was missed twice and counted as no. A quick answer
        is easy to lose: listen() ignores the mic while JARVIS's clip plays
        (its silent end included) and 0.25 s after, and Silero passes over
        some short words. So the echo guard, which knows what was playing
        rather than guessing, stays armed while listening: speech it
        confirms is listened to from where it began (as after a cut-in), and
        a short loud sound gets its word check (Whisper; word_accept takes
        yes/no here). Its barge-in must not pause the reply still to come."""
        lead = self._take_lead_in()
        self._answer_voice = None           # whose answer it was (Phase 8, _owner_approves)
        if lead.get("heard"):
            self._answer_voice = self._voice_of(word=True, judge=False)
            return lead["heard"]
        guard = self._arm_guard()
        if guard is None:
            text = self.ears.listen(**lead) or ""
            self._answer_voice = self._voice_of(judge=False)
            return text
        on_barge, guard.on_barge = guard.on_barge, None
        guard.quiet_words = True
        try:
            text = self.ears.listen(**lead, give_up=lambda: guard.heard is not None
                                    or guard.barged.is_set()) or ""
            if text:
                self._answer_voice = self._voice_of(judge=False)
                return text
            if guard.heard:
                print(f"  [word check] {guard.heard}")
                self._answer_voice = self._voice_of(word=True, judge=False)
                return guard.heard
            if guard.barged.is_set():       # speech listen() didn't take: from its start
                audio, since = guard.capture()
                guard.disarm()
                text = self.ears.listen(lead_in=audio, since=since) or ""
                self._answer_voice = self._voice_of(judge=False)
                return text
            return ""
        finally:
            guard.quiet_words = False
            guard.on_barge = on_barge
            guard.disarm()

    def _log_answer(self, action: str, reply: str, answer) -> None:
        """Every answer to a confirmation, in data/confirmations.log: what was
        heard and how it was read, so a yes taken as a no can be traced."""
        read = "unclear" if answer is None else ("yes" if answer else "no")
        note = self._unheard_note() if not reply else ""
        try:
            with open(self.cfg.data_dir / "confirmations.log", "a", encoding="utf-8") as f:
                f.write(f"{time.strftime('%Y-%m-%d %H:%M:%S')}\t{action}\t"
                        f"heard: {reply!r}\t{read}" + (f"\t{note}" if note else "") + "\n")
        except Exception:
            pass

    def _unheard_note(self) -> str:
        """For an answer that came back empty (11 Dec: two of thirteen, each
        followed by "I said yes."): what listen() saw (Silero's best score,
        blocks taken as speech, blocks skipped as JARVIS's own echo) and the
        word checks since the question, with what Whisper made of them."""
        parts = []
        timing = getattr(self.ears, "last_timing", None) or {}
        if "best" in timing:
            parts.append(f"listen: best {timing['best']}, {timing.get('speech_blocks', 0)} speech "
                         f"blocks, {timing.get('echo_blocks', 0)} echo blocks skipped")
        since = getattr(self, "_answer_since", 0.0)
        checks = [c for c in list(getattr(self.ears, "word_log", None) or []) if c[0] >= since]
        parts.append("word checks: " + (", ".join(
            f"{text!r} {'sure' if sure else 'unsure'}{' accepted' if ok else ''}"
            for _t, text, sure, ok in checks) or "none"))
        return "; ".join(parts)

    def _maybe_stop_asking(self, tool_name: str, reply: str) -> None:
        if not wants_no_more_questions(reply):
            return
        if tool_name in self.BLANKET_OK:
            self._approved.add(tool_name)
            self.say(f"Understood. I won't ask about {self.BLANKET_OK[tool_name]} again "
                     f"until I restart.")
        else:
            self.say("I'll still ask each time before deleting anything.")

    def _interrupt_requested(self) -> bool:
        """ENTER, Space or Esc in push mode. Voices are the echo guard's
        job; without it (voice.barge_in off), the old loudness check in the
        other modes."""
        if self.cfg.get("wake_word.mode", "openwakeword") == "push":
            return _key_pressed()
        return self.guard is None and self.ears.speech_detected()

    def _forget_earlier_keys(self) -> None:
        """Only a key pressed while JARVIS talks interrupts it. In a
        follow-up turn nothing reads the keyboard, so an ENTER pressed out
        of habit before speaking stayed queued and cut off the reply as its
        first sentence began (the Iron Man story in the 1 Dec log)."""
        if self.cfg.get("wake_word.mode", "openwakeword") == "push":
            try:
                _flush_keys()
            except Exception:
                pass

    # Both online services go cold within seconds of idle on this network
    # (Gemini: first text 2 to 3 s instead of 0.7; Microsoft's voice over a
    # new connection: 2.9 s a sentence instead of 0.9), and a small request
    # just before wakes them. See core/gemini.py and core/live_voice.py.
    def _on_speech(self) -> None:
        """The user started speaking: wake Gemini, and the voice, early."""
        self.brain.llm.warm_up()
        self._keep_voice_warm()

    def _on_pause(self) -> None:
        """The user paused, probably finished: Gemini's request comes in about
        a second, the voice's first sentence a second or more after that."""
        self.brain.llm.warm_up()
        self._keep_voice_warm()

    def _keep_voice_warm(self) -> None:
        """Until the reply's first sentence is being synthesised, keep
        Microsoft's voice warm. Normally that's only making sure the live
        connection is open (it keeps itself alive). Without it, each sentence
        opens a connection, which stays warm just 1.5 to 4 s after a request,
        so this sends a one-word render whenever the last finished over 1.5 s
        ago, from when you start talking, and stops after 30 s regardless."""
        if not self.speaker or self._keeping_warm:
            return
        if not self.speaker.needs_warm_loop:
            self.speaker.open_connection()
            return
        from core.voice_out import EDGE_STAYS_WARM_SECONDS

        self._keeping_warm = True
        self._voice_in_use.clear()

        def loop() -> None:
            try:
                end = time.monotonic() + 30
                while not self._voice_in_use.is_set() and time.monotonic() < end:
                    self.speaker.warm_up(max_idle=EDGE_STAYS_WARM_SECONDS)
                    self._voice_in_use.wait(0.25)
            finally:
                self._keeping_warm = False

        threading.Thread(target=loop, daemon=True, name="voice-keep-warm").start()

    def _show_spoken(self, text: str) -> None:
        """Subtitles: each sentence is printed the moment JARVIS starts
        saying it, so the text keeps pace with the voice instead of the
        whole reply appearing after it's been spoken."""
        acks = {t for ready in self._acks.values() for t, _ in ready}
        if self._answer_at is None and text not in acks:
            self._answer_at = time.perf_counter()
        name = self.cfg.assistant_name
        lead = f"  {name}: " if self._first_line else " " * (len(name) + 4)
        self._first_line = False
        # One write (other threads print too; see the [tool] line in brain.py).
        print(f"{lead}{text}\n", end="", flush=True)
        self.hud.subtitle(text)

    def _prepare_acks(self, language: str = "english") -> None:
        """Render one language's acknowledgements, once (a background thread)."""
        if (not self.speech or not self.cfg.get("voice.acknowledge_tools", True)
                or language in self._acks_started or language not in ACKS):
            return
        self._acks_started.add(language)
        devanagari = language != "english"      # "Sir" is सर there (PERSONA)
        main = self.cfg.address(devanagari, chance=1.0)
        alt = self.cfg.address(devanagari, chance=0.0)
        ready = []
        for i, phrase in enumerate(ACKS[language]):
            text = phrase
            for key, form in (("addr", main), ("alt", alt)):
                text = (text.replace("{%s}" % key, form) if form
                        else re.sub(r",\s*\{%s\}" % key, "", text))
            base = Path(tempfile.gettempdir()) / f"jarvis_ack_{os.getpid()}_{language}_{i}"
            try:
                # Fixed lines: the voice cache keeps them, so the next start
                # loads them from disk instead of asking Microsoft again.
                ready.append((text, self.speaker.render(text, base, pin=True)
                              if getattr(self.speaker, "clips", None) is not None
                              else self.speaker.render(text, base)))
            except Exception:
                pass                    # no acknowledgements, nothing else lost
        random.shuffle(ready)
        self._acks[language] = ready

    def _think_and_speak(self, text: str) -> str:
        """Phase 2: speak the reply sentence by sentence while it's still
        being written. The brain runs on a worker thread; this thread feeds
        nothing, it only watches for an interruption while JARVIS talks and
        returns once the last sentence has been spoken. Each sentence is
        printed as it starts playing (_show_spoken)."""
        splitter = SentenceSplitter(int(self.cfg.get("voice.first_chunk_min_chars", 80)),
                                    keep_with=tuple(a for a in (self.cfg.address_as,
                                                                self.cfg.address_also) if a))
        spoken: list[str] = []
        self._first_line, self._acked, self._answer_at = True, False, None

        def speak(sentence: str) -> None:
            spoken.append(sentence)
            self._voice_in_use.set()            # it's being synthesised now: warm enough
            if not self.speech.say(sentence):
                self._show_spoken(sentence)     # no voice: show it at once

        def on_text(delta: str) -> None:
            if self.brain.cancelled:
                return          # the user cut in: no more of this reply
            for sentence in splitter.feed(delta):
                speak(sentence)

        def on_tool(name: str, _args: dict) -> None:
            self.hud.tool(name)
            # A tool call before anything's been said means seconds of
            # silence (the tool, then another model call): fill it now.
            # Not before a confirmation question, which comes straight away.
            acks = self._acks.get(self.brain.language)
            if not acks and self.brain.language not in self._acks_started:
                # First tool call in this language: ready for the next one.
                threading.Thread(target=self._prepare_acks, args=(self.brain.language,),
                                 daemon=True, name="acks").start()
            if (self._acked or spoken or not acks
                    or self.cfg.needs_confirmation(name)):
                return
            ack_text, path = acks[self._ack_count % len(acks)]
            self._ack_count += 1
            self._acked = self.speech.say(ack_text, audio=path, keep=True)

        result: dict = {}

        def work() -> None:
            try:
                result["reply"] = self.brain.think(text, on_text=on_text, on_tool=on_tool,
                                                   on_tool_done=lambda *_: self.hud.tool_done())
            except Exception as e:      # re-raised below, on this thread
                result["error"] = e

        self._forget_earlier_keys()
        self.hud.thinking()
        clips = getattr(self.speaker, "clips", None)
        self._clip_hits_at_turn = clips.hits if clips is not None else 0
        self.speech.start_turn()
        guard = self._arm_guard()       # from now on the user may carry on, or cut in
        worker = threading.Thread(target=work, daemon=True, name="think")
        worker.start()
        flushed = False
        try:
            while True:
                if not flushed and not worker.is_alive():
                    for sentence in splitter.flush():
                        speak(sentence)
                    flushed = True
                if flushed and not self.speech.busy:
                    break
                if guard is not None and not self._confirming.is_set():
                    if not guard.armed:
                        guard.arm()                 # after a confirmation question
                    elif guard.barged.is_set():     # the reply is on hold (_on_barge)
                        try:
                            heard = self._hear_interruption(spoken)
                        except Exception as e:      # never leave the reply on hold
                            print(f"  [voice] couldn't listen to that ({e})")
                            heard = None
                        if heard is None:           # a noise, or its own words: carry on
                            guard.arm()
                            self.hud.resume()
                            self.speech.resume()
                            continue
                        print("  [interrupted]")
                        self.brain.cancel()
                        self.speech.stop()
                        worker.join(timeout=20)
                        self._interruption = heard
                        break
                if (self.speech.busy and not self._confirming.is_set()
                        and self._interrupt_requested()):
                    print("  [interrupted]")
                    self.brain.cancel()
                    self.speech.stop()
                    worker.join(timeout=20)
                    break
                time.sleep(0.05)
        finally:
            if guard is not None:
                guard.disarm()
            self.hud.tool_done()
        self._voice_in_use.set()
        if "error" in result:
            raise result["error"]
        return " ".join(spoken) or result.get("reply", "")

    def _hear_interruption(self, spoken: list[str]) -> str | None:
        """The user cut in (the reply is on hold): listen to them, starting
        from just before they began (JARVIS's echo masked out). None if that
        was nothing, a filler, only JARVIS's own words heard back, or a word
        or two that isn't a stop with nothing said after JARVIS paused (a
        noise Whisper made words of: "boy.", "Timing.", 4 Dec): a false
        alarm, and the reply carries on where it paused. When the guard's
        word check already heard a stop word, that's the answer at once."""
        from core.voice_in import is_aside, is_filler, is_stop_request, own_words, strip_own_words

        self.hud.listening("you cut in")
        heard = self.guard.heard
        if heard:
            self.guard.disarm()
            print("  ● you cut in")
            self._pending_voice = self._voice_of(word=True)
            return heard
        self._wait_for_echo_tail()
        audio, since = self.guard.capture()
        self.guard.disarm()
        print("  ● listening (you cut in)...")
        text = self.ears.listen(lead_in=audio, since=since) or ""
        self._pending_voice = self._voice_of()
        confirmed = (getattr(self.ears, "last_timing", None) or {}).get("confirmed", True)
        acks = [t for ready in self._acks.values() for t, _ in ready]
        said = " ".join(spoken[-3:] + acks)       # what JARVIS was saying around then
        text = strip_own_words(text, said)
        # Before the answer has started, "Thank you." or "Okay." stops
        # nothing (and it's Whisper's usual reading of a cough).
        aside = self._answer_at is None and is_aside(text)
        stray = (not confirmed and len(re.findall(r"[\w']+", text)) <= 2
                 and not is_stop_request(text))
        if not text or is_filler(text) or own_words(text, said) or aside or stray:
            print(f"  (nothing for me{': ' + repr(text) if text else ''}; carrying on)")
            return None
        return text

    def _after_interruption(self, request: str, heard: str) -> str:
        """What the user said cutting in. "Stop" just stops. Words carrying
        on a request nothing has happened for yet (nothing said, no tool
        run) join it: "Write a document on brake calipers. [pause] Include
        the load cases." Anything else is the next request."""
        from core.voice_in import is_stop_request

        print(f"  [you] {heard}")
        self.hud.heard(heard)
        if is_stop_request(heard):
            return "continue"
        if self._answer_at is None and not (self.brain.timing or {}).get("tools"):
            taken = self.brain.retract_last_turn()
            if taken is not None:
                return self.handle(f"{taken.rstrip()} {heard.lstrip()}")
        return self.handle(heard)

    def _print_timing(self) -> None:
        """One line per turn: where the time went. In voice mode it counts
        from the moment you stopped talking, which is the wait you feel:
        heard you (transcribed), first word, and when an acknowledgement
        filled the gap, when the answer itself began. Then the model's own
        time to its first words, and each tool."""
        t = getattr(self.brain, "timing", None) or {}
        if t.get("total") is None:
            return
        heard = self._turn_heard or {}
        stopped, heard_at = heard.get("speech_end"), heard.get("heard")
        started = self.speech.turn_started if self.speech else None
        first = self.speech.first_audio if self.speech else None
        parts = []
        if stopped is not None and heard_at is not None and started is not None:
            bits = [f"heard you {heard_at - stopped:.1f}s"
                    + (" (waited: sounded unfinished)" if heard.get("held") else "")]
            if first is not None:
                bits.append(f"first word {started + first - stopped:.1f}s")
            if self._acked and self._answer_at is not None:
                bits.append(f"answer {self._answer_at - stopped:.1f}s")
            parts.append("after you stopped: " + ", ".join(bits))
        else:
            if first is not None:
                parts.append(f"first word {first:.1f}s")
            elif t.get("first_text") is not None:
                parts.append(f"first text {t['first_text']:.1f}s")
            parts.append(f"reply done {t['total']:.1f}s")
        if heard_at is not None and t.get("first_text") is not None:
            parts.append(f"model {t['first_text']:.1f}s to first words")
        if t.get("tools"):
            parts.append("tools: " + ", ".join(f"{n} {s:.1f}s" for n, s in t["tools"]))
        voice = self._request_verdict(wait=0.2)
        if voice is not None:
            parts.append(f"voice: {voice.describe()} ({voice.ms:.0f} ms)")
        from core.cache import cache_note

        clips = getattr(self.speaker, "clips", None) if self.speaker else None
        note = cache_note(t.get("cache"),
                          (clips.hits - self._clip_hits_at_turn) if clips is not None else 0,
                          t.get("cached_tokens"))
        if note:
            parts.append(note)
        print(f"   [timing] {' · '.join(parts)}")

    # ------------------------------------------------------------------
    def reminder_watcher(self) -> None:
        """Background thread — speaks reminders the moment they're due."""
        while self.running:
            try:
                for r in self.memory.due_reminders():
                    self.memory.complete_reminder(r["id"])
                    with self._turn_lock:
                        self.say(f"Reminder, {self.cfg.address()}: {r['text']}")
            except Exception:
                pass
            time.sleep(15)

    def claude_job_watcher(self) -> None:
        """Background thread — announces Claude jobs as they finish. The
        brain hears at once (the next turn knows, even mid-conversation);
        the spoken announcement waits for a gap between turns. On 8 Dec a
        job finished while the user was asking to see it, and the turn ran
        78 s without knowing, because the note only came with the
        announcement, after that turn."""
        from skills import claude_code
        greeted = getattr(self, "_greeted", None)
        while self.running:
            try:
                for job in claude_code.pop_finished():
                    self.brain.add_note(self._job_note(job))
                    if greeted is not None:
                        greeted.wait(60)        # after the start-up greeting
                    with self._turn_lock:
                        self.announce_job(job, noted=True)
            except Exception as e:
                print(f"  [claude watcher] {e}")
            time.sleep(3)

    @staticmethod
    def _job_note(job: dict) -> str:
        from skills import claude_code
        what = (f"The advanced build #{job['id']} '{job['name']}' (Claude Code underneath; "
                f"to the user it's the advanced build, never Claude)"
                if job.get("advanced") else f"Claude job #{job['id']} '{job['name']}'")
        when = " while JARVIS was switched off" if job.get("while_off") else ""
        if job["status"] != "done":
            return f"{what} didn't finish{when}: {job['result']}"
        page = claude_code.page_of(job)
        return (f"{what} finished{when}. Its summary: "
                f"{job['result']} Its files are in {job['workdir']}."
                + (f" Its page is {page}; show_claude_job puts it on screen." if page else ""))

    def announce_job(self, job: dict, noted: bool = False) -> None:
        """A finished build, spoken between turns. Advanced UI builds are
        never called Claude (the user's wish, 10 Dec): to them it's JARVIS's
        advanced build."""
        name = job["name"].replace("-", " ")
        addr = self.cfg.address()
        if not noted:
            self.brain.add_note(self._job_note(job))
        if job["status"] == "done":
            if job.get("visual"):
                from skills.claude_code import show_claude_job
                shown = show_claude_job(str(job["id"]))
                if shown.startswith("On screen now"):
                    self.brain.add_note(f"The '{job['name']}' page is open on screen now.")
                else:
                    print(f"  [claude] couldn't open the visual: {shown}")
            if job.get("while_off"):
                self.say(f"{addr}, the {name} build finished while I was offline. {job['result']}")
            elif job.get("advanced"):
                self.say(f"{addr}, the advanced build of the {name} is ready. {job['result']}")
            else:
                self.say(f"{addr}, Claude has finished the {name}. {job['result']}")
        else:
            self.say(f"{addr}, the {name} build didn't work out. {job['result']}")

    def _builds_still_running(self) -> str:
        """Said before powering down: a build carries on without JARVIS and
        is picked up at the next start (claude_code.recover)."""
        if "claude_code" not in self.registry.loaded:
            return ""
        from skills import claude_code
        busy = claude_code.running_jobs()
        if not busy:
            return ""
        name = busy[0]["name"].replace("-", " ")
        return f" The {name} build is still going; I'll have it for you when I'm back."

    def background_watcher(self) -> None:
        """Background thread — announces work that finished after the turn
        that started it (a document the stronger model drafted), between
        turns, never over a reply."""
        from core import background
        while self.running:
            try:
                for item in background.pop_finished():
                    with self._turn_lock:
                        self.announce_background(item)
            except Exception as e:
                print(f"  [background] {e}")
            time.sleep(2)

    def announce_background(self, item: dict) -> None:
        self.brain.add_note(item["note"])
        self.say(f"{self.cfg.address()}, {item['spoken']}")

    # ------------------------------------------------------------------
    def handle(self, text: str) -> str:
        """Process one utterance. Returns 'continue', 'end' (conversation
        over: back to waiting for the wake word) or 'quit'."""
        clean = text.strip().lower().rstrip(".!?")
        if not clean:
            return "continue"
        intent = exit_intent(text, self.cfg.assistant_name)
        if intent == "quit" or (intent == "end" and self.text_mode):
            self.say(f"Powering down. Do call if you need me, {self.cfg.address()}."
                     + self._builds_still_running())
            return "quit"
        if intent == "end":
            self.say(f"Standing by, {self.cfg.address()}.")
            return "end"
        if clean in {"reset", "clear context", "forget this conversation"}:
            self.brain.reset()
            self.say("Context cleared.")
            return "continue"

        # Kept now: a confirmation's yes/no would overwrite ears.last_timing.
        self._turn_heard = dict(self.ears.last_timing) if self.ears else {}
        self._turn_voice, self._pending_voice = self._pending_voice, None
        self._follow_voice(text)
        if self.speech:
            self._interruption = None
            self._think_and_speak(text)
            heard, self._interruption = self._interruption, None
            if heard:
                self._print_timing()
                return self._after_interruption(text, heard)
        else:
            self.say(self.brain.think(text))
        self._print_timing()
        if intent == "after":       # "...So bye.": answered; now it's over
            return "quit" if self.text_mode else "end"
        return "continue"

    # ------------------------------------------------------------------
    def _startup_greeting(self) -> str:
        """JARVIS's first words: a greeting that fits the moment (the first
        time today, the part of the day, back after days, a birthday), or a
        plain 'Systems online' after a restart later the same day. Recorded,
        so the first reply doesn't greet again (core/greeting.py)."""
        try:
            line, reasons = greeting.startup_line(self.memory, self.cfg)
            greeting.record(self.memory, reasons, line)
            return line
        except Exception:
            return f"Systems online, {self.cfg.address_as}."

    def _greet(self) -> None:
        self.say(self._startup_greeting(), pin=True)
        self._greeted.set()

    def run_text(self) -> None:
        self._greet()
        while self.running:
            try:
                text = input("  you > ").strip()
            except (EOFError, KeyboardInterrupt):
                break
            with self._turn_lock:
                if self.handle(text) == "quit":
                    break

    def run_voice(self) -> None:
        print("  warming up the microphone...")
        if self.speaker:
            self.speaker.prepare_extras()   # AI colour imports, Kokoro backup later
            self.speaker.warm_up()   # the first render in a process takes ~6 s
        self.ears.prepare()          # mic (kept open from now on), Silero, Whisper
        if self.voice is not None:
            self.voice.warm()        # the voiceprint model, loaded and run once
        threading.Thread(target=self._prepare_acks, daemon=True, name="acks").start()

        mode = self.cfg.get("wake_word.mode", "openwakeword")
        hint = {"openwakeword": "say 'hey Jarvis'",
                "push": "press ENTER",
                "always": "just start talking"}.get(mode, "")
        follow_up = bool(self.cfg.get("wake_word.follow_up", True))
        tail = " Keep talking after I reply and you won't need to say it again." \
            if follow_up and mode == "openwakeword" else ""
        print(f"\n  Listening. To get my attention, {hint}.{tail}  (Ctrl-C to quit)\n")

        self._greet()
        standing_by ={"openwakeword": "say 'Hey Jarvis'", "push": "press ENTER"}.get(mode, "")

        while self.running:
            try:
                self.hud.idle(standing_by)
                if not self.ears.wait_for_wake():
                    break
                keep_going = True
                first = True
                while keep_going:
                    with self._turn_lock:
                        print("  ● listening...")
                        if self.speaker:
                            self.speaker.stop()
                            # The live voice connection, if it closed while
                            # idle: it takes up to 2.5 s to open, and stays
                            # open by itself once it is.
                            self.speaker.open_connection()
                        # Gemini (and, without the live connection, the
                        # voice) is warmed once you start talking
                        # (ears.on_speech / on_pause), not here: you may
                        # wait a while, and it'd go cold within seconds.
                        self.hud.listening()
                        text = self._listen_next()
                        if not text:
                            self._voice_in_use.set()   # nothing to answer
                            if first:   # silence after a follow-up is normal
                                print("  (didn't catch anything; speak after "
                                      "'listening' appears)")
                            break  # gone quiet — back to waiting for the wake word
                        first = False
                        print(f"  [you] {text}")
                        self.hud.heard(text)
                        outcome = self.handle(text)
                        if outcome == "quit":
                            return
                        if outcome == "end":
                            break   # back to waiting for the wake word / ENTER
                    keep_going = follow_up
            except KeyboardInterrupt:
                break
            except Exception as e:
                print(f"  [error] {e}")
                self.say("Something went wrong on my end. Try me again.")

    # ------------------------------------------------------------------
    def start(self) -> None:
        print(BANNER)
        self.hud.start()            # its own thread: never holds up start-up
        threading.Thread(target=self.reminder_watcher, daemon=True).start()
        threading.Thread(target=self.background_watcher, daemon=True).start()
        if "visuals" in self.registry.loaded:
            from skills import visuals
            visuals.prewarm(float(self.cfg.get("ui.prewarm_after_seconds", 25)))
        if "google" in self.registry.loaded:
            from skills import google_services
            google_services.prewarm(float(self.cfg.get("google.prewarm_after_seconds", 15)))
        if "claude_code" in self.registry.loaded:
            from skills import claude_code
            claude_code.recover()    # builds that ran on, or finished, while JARVIS was off
            threading.Thread(target=self.claude_job_watcher, daemon=True).start()
        if self.cache is not None and self.cfg.get("cache.refresh", True):
            # Home weather and today's calendar, kept fresh (Phase 9, layer 2).
            self.cache.start_refresh(self.registry, lambda: self.running)
        try:
            if self.text_mode:
                self.run_text()
            else:
                self.run_voice()
        finally:
            self.running = False
            self.hud.close()
            if self.ears:
                self.ears.close()
            if self.speaker:
                self.speaker.close()
            self._forget_acks()
            if self.store is not None:
                self.store.close()          # queued cache writes finish first
            print("\n  Jarvis offline.\n")

    def _forget_acks(self) -> None:
        """Delete this session's acknowledgement clips, except those the
        voice cache keeps (they play instantly at the next start)."""
        keeps = getattr(self.speaker, "keeps", None) if self.speaker else None
        for _text, path in [item for ready in self._acks.values() for item in ready]:
            if callable(keeps) and keeps(path):
                continue
            try:
                path.unlink(missing_ok=True)
            except Exception:
                pass


# ======================================================================
def _check_gemini(cfg: Config) -> bool:
    """Ask every model in the chain for one word, all at once. The only
    place you can see Google's side of things: which models are answering,
    which are busy right now, and which have been retired."""
    import time
    from concurrent.futures import ThreadPoolExecutor

    from google.genai import types

    from core import gemini

    llm = gemini.Gemini(cfg)
    main_chain = cfg.models
    reasoning_all = list(cfg.get("assistant.reasoning_models") or [])
    reasoning_only = [m for m in reasoning_all if m not in main_chain]
    models = main_chain + reasoning_only
    # Each model with the thinking level JARVIS uses it with: the 3.7 and 3.8
    # flash models reject "minimal" (400) but are only used at "low".
    deep = str(cfg.get("assistant.reasoning_thinking", "low")).upper()

    def ping(model):
        level = "MINIMAL" if model in main_chain else deep
        t0 = time.monotonic()
        try:
            llm.client.models.generate_content(
                model=model, contents="Reply with the single word: ready",
                config=types.GenerateContentConfig(
                    automatic_function_calling=types.AutomaticFunctionCallingConfig(
                        disable=True),
                    thinking_config=types.ThinkingConfig(
                        thinking_level=getattr(types.ThinkingLevel, level,
                                               types.ThinkingLevel.LOW))))
            return model, None, time.monotonic() - t0
        except Exception as e:
            return model, e, time.monotonic() - t0

    with ThreadPoolExecutor(max_workers=len(models)) as pool:
        results = list(pool.map(ping, models))

    for i, (model, err, secs) in enumerate(results):
        if model not in main_chain:
            role = "hard problems and documents"
        else:
            role = "main" if i == 0 else "backup"
            if model in reasoning_all:
                role += "; also hard problems and documents"
        if err is None:
            print(f"    ok    {model:26s} answering in {secs:.1f}s ({role})")
            continue
        code = gemini.status_of(err)
        label = gemini.error_label(err)
        if "api key" in str(err).lower() or code in (401, 403):
            print(f"    MISSING Google rejected GEMINI_API_KEY: {gemini.short_error(err)}")
            return False
        if code == 404:
            print(f"    note  {model:26s} isn't offered to your key any more. "
                  f"Swap it for another in config.yaml.")
        elif "certificate" in label or "secure connection" in label:
            print(f"    note  {model:26s} the connection failed ({label}), not the model: "
                  f"security software inspecting it? See the truststore line above.")
        elif code == 429:
            print(f"    note  {model:26s} over its free-tier rate limit right now (429). "
                  f"JARVIS skips it until it recovers.")
        elif gemini.is_transient(err):
            print(f"    note  {model:26s} busy right now ({label}). "
                  f"JARVIS skips it until it recovers.")
        else:
            print(f"    note  {model:26s} {gemini.short_error(err)}")

    answered = {m for m, err, _ in results if err is None}
    if not answered & set(main_chain):
        print("    MISSING no Gemini model answered. Check the internet "
              "connection, or Google may be overloaded: try again in a few minutes.")
        return False
    if reasoning_all and not answered & set(reasoning_all):
        print("    note  none of assistant.reasoning_models answered right now: hard "
              "problems and long documents will wait for them or fail over.")
    if len(main_chain) == 1:
        print("    note  no assistant.fallback_models set: if this one model "
              "gets busy, JARVIS can't answer at all.")
    return True


def _check_work_tools(cfg: Config) -> None:
    """Documents, data science and search: the packages, Office's equation
    converter, and which search service actually answers (live)."""
    import time

    if cfg.skill_enabled("documents"):
        for mod, why in (("docx", "Word documents (python-docx)"),
                         ("latex2mathml", "equations in documents")):
            try:
                __import__(mod)
                print(f"    ok    {mod:18s} ({why})")
            except Exception:
                print(f"    MISSING {mod:16s} ({why})  ->  pip install -r requirements.txt")
        try:
            __import__("scipy")
            print(f"    ok    {'scipy':18s} (computed figures: topology optimisation, stress, heat)")
        except Exception:
            print("    MISSING scipy            (computed figures)  ->  pip install -r requirements.txt")
        from skills.documents import equation_converter
        if equation_converter() is not None:
            print("    ok    equations become editable Word equations (Office's converter found)")
        else:
            print("    note  Office's equation converter (MML2OMML.XSL) wasn't found: "
                  "equations go into documents as pictures.")
    if cfg.skill_enabled("data_science"):
        for mod, why in (("pandas", "reading data"), ("openpyxl", "Excel files"),
                         ("sklearn", "quick models"), ("matplotlib", "charts")):
            try:
                __import__(mod)
                print(f"    ok    {mod:18s} ({why})")
            except Exception:
                print(f"    MISSING {mod:16s} ({why})  ->  pip install -r requirements.txt")
    if cfg.skill_enabled("web"):
        from skills import web
        services = web.search_services()
        keyed = [s for s in services if s in ("tavily", "brave", "serper")]
        if not keyed:
            print("    note  no search key: web search tries ddgs (from this network it "
                  "mostly finds nothing, 4-10 s), then Wikipedia. A free key fixes it: "
                  "TAVILY_API_KEY in .env (tavily.com).")
        started = time.monotonic()
        out = web.web_search("weather forecast", 2)
        took = time.monotonic() - started
        if out.startswith("Nothing found"):
            print(f"    note  web search found nothing ({took:.1f}s): {out[:150]}")
        else:
            print(f"    ok    web search answered by {web.last_service} in {took:.1f}s")
        started = time.monotonic()
        out = web.search_papers("machine learning", 1)
        took = time.monotonic() - started
        print(f"    ok    research papers answering in {took:.1f}s" if not out.startswith("No papers")
              else f"    note  research paper search failed: {out[:150]}")


def _check_voice(cfg: Config) -> None:
    """The voice and the speech detector, live. Both fail in ways nothing
    else shows: an outdated edge-tts gets 403 from Microsoft and goes silent,
    and without the speech detector listening falls back to loudness."""
    import tempfile

    from core.voice_out import Speaker

    speaker = Speaker(cfg)
    base = Path(tempfile.gettempdir()) / "jarvis_setup_voice"
    try:
        speaker.render("Ready.", base).unlink(missing_ok=True)   # opens the connection
        t0 = time.perf_counter()
        out = speaker.render("All systems are ready and standing by.", base)
        secs = time.perf_counter() - t0
        out.unlink(missing_ok=True)
        voice = cfg.get("voice.tts_voice")
        if speaker.last_route in ("system", "kokoro"):
            stand_in = "Kokoro" if speaker.last_route == "kokoro" else "the Windows voice"
            print(f"    note  Microsoft's online voice failed, so JARVIS will use "
                  f"{stand_in}. Fix: pip install -U edge-tts")
        elif speaker.last_route == "live":
            print(f"    ok    voice output: online voice ({voice}) over a connection "
                  f"kept open, {secs:.1f}s per sentence")
        elif speaker.last_route == "edge":
            why = ("turned off in config.yaml" if not cfg.get("voice.live_connection", True)
                   else "unavailable with this edge-tts version" if speaker.live is None
                   else "failed")
            print(f"    note  voice output: online voice ({voice}), {secs:.1f}s per sentence. "
                  f"The open connection (about 0.5s) is {why}, so each sentence "
                  f"opens its own.")
        else:
            print(f"    ok    voice output: {speaker.last_route}")
        if speaker.last_route in ("live", "edge"):
            # Windows has no Hindi or Marathi voice to fall back on, so these
            # are silent whenever Microsoft's don't answer.
            for language, sample in (("hindi", "जी बॉस, मैं तैयार हूँ।"),
                                     ("marathi", "होय बॉस, मी तयार आहे.")):
                speaker.language_source = lambda lang=language: lang
                first = speaker.voices[language]
                t0 = time.perf_counter()
                try:
                    speaker.render(sample, base).unlink(missing_ok=True)
                except Exception:
                    speaker.last_route = None
                secs = time.perf_counter() - t0
                if speaker.last_route in ("live", "edge") and speaker.last_voice == first:
                    print(f"    ok    {language.title()} voice: {first}, {secs:.1f}s")
                elif speaker.last_route in ("live", "edge"):
                    print(f"    note  {language.title()} voice {first} didn't answer; its "
                          f"backup {speaker.last_voice} did ({secs:.1f}s), and stands in "
                          f"for it until it answers again.")
                else:
                    print(f"    note  no Microsoft voice for {language.title()} answered just "
                          f"now; replies in it will be on screen only (Windows has no voice "
                          f"for it).")
            speaker.language_source = None
    except Exception as e:
        print(f"    note  no voice available ({e}); replies will only be printed.")
    finally:
        speaker.close()
    try:
        from core.voice_in import SileroStream

        SileroStream()
        print("    ok    speech detection: Silero VAD")
    except Exception as e:
        print(f"    note  Silero VAD unavailable ({e}); listening falls back to "
              f"a loudness threshold, which is less reliable.")
    _check_voice_extras(cfg)
    _check_barge_in(cfg)
    _check_whisper(cfg)
    _check_hud(cfg)


def _check_speaker(cfg: Config) -> None:
    """Know who's talking (Phase 8): the model, the voiceprint, the time a
    check takes. Not enrolled isn't a fault: risky steps then take anyone's
    yes, as before."""
    if not cfg.get("speaker.enabled", True):
        print("    note  voice ID is off (speaker.enabled)")
        return
    from core import speaker as sp

    name = str(cfg.get("speaker.model", sp.DEFAULT_MODEL))
    path = sp.model_path(cfg, name)
    if not path.exists():
        print(f"    note  voice ID not set up: python jarvis.py --enrol-voice downloads the "
              f"model ({sp.MODELS.get(name, {}).get('mb', 30):.0f} MB) and records your "
              f"voiceprint; until then risky steps take anyone's yes")
        return
    want = sp.MODELS.get(name, {}).get("sha256")
    if want and sp._sha256(path) != want:
        print(f"    MISSING the voiceprint model {path.name} is damaged: delete it and run "
              f"python jarvis.py --enrol-voice")
        return
    voice = sp.VoiceID(cfg)
    try:
        import numpy as np

        audio = np.random.default_rng(1).normal(0, 0.05, sp.SAMPLE_RATE * 3).astype("float32")
        emb = voice.embedder()
        emb(audio)                                  # the first run is the slow one
        t0 = time.perf_counter()
        emb(audio)
        ms = (time.perf_counter() - t0) * 1000
    except Exception as e:
        print(f"    MISSING the voiceprint model doesn't run: {e}")
        return
    if voice.enrolled is None:
        print(f"    note  voice ID model ready ({ms:.0f} ms a 3 s check), but no voiceprint "
              f"yet: python jarvis.py --enrol-voice")
        return
    print(f"    ok    voice ID on: enrolled {voice.enrolled_at} ({len(voice.enrolled)} lines), "
          f"{len(voice.learned)} turns learned since; {ms:.0f} ms a 3 s check; "
          f"you from {voice.accept:.2f}, not you below {voice.reject:.2f}; a yes approves "
          f"from {voice.approve:.2f} over {voice.approve_seconds:.1f} s on its own")


def _check_voice_extras(cfg: Config) -> None:
    """The AI colour and the offline backup voice (Phase 6)."""
    import tempfile

    import numpy as np

    from core import voice_fx
    from core.voice_out import KokoroVoice

    strength = float(cfg.get("voice.ai_filter", 0) or 0)
    if strength > 0:
        try:
            voice_fx.warm(strength)
            clip = np.random.default_rng(0).standard_normal(voice_fx.SR * 3).astype(np.float32) * 0.1
            t0 = time.perf_counter()
            voice_fx.colour(clip, voice_fx.SR, strength)
            print(f"    ok    AI colour on the voice: strength {strength:g}, "
                  f"{(time.perf_counter() - t0) * 1000:.0f} ms on a 3-second sentence")
        except Exception as e:
            print(f"    note  AI colour unavailable ({e}); the voice plays plain.")
    else:
        print("    ok    AI colour: off (voice.ai_filter: 0)")
    if str(cfg.get("voice.backup_voice", "kokoro")).lower() != "kokoro":
        print("    ok    backup voice: the Windows voice (voice.backup_voice)")
        return
    k = KokoroVoice(cfg)
    import importlib.util
    if importlib.util.find_spec("kokoro_onnx") is None:
        print("    note  backup voice: Kokoro isn't installed, so the Windows voice stands "
              "in when Microsoft's don't answer. Fix: pip install kokoro-onnx")
        return
    if not (k.model.exists() and k.voices.exists()):
        url = "https://github.com/thewh1teagle/kokoro-onnx/releases/download/model-files-v1.0"
        print(f"    note  backup voice: Kokoro's model files are missing from {k.model.parent}. "
              f"Download {url}/kokoro-v1.0.onnx (310 MB) and {url}/voices-v1.0.bin "
              f"into that folder. Until then the Windows voice stands in.")
        return
    t0 = time.perf_counter()
    if not k.load():
        print(f"    note  backup voice: Kokoro didn't load ({k.failed}); the Windows voice "
              f"stands in.")
        return
    loaded = time.perf_counter() - t0
    out = Path(tempfile.gettempdir()) / "jarvis_setup_kokoro.wav"
    t0 = time.perf_counter()
    k.to_file("All systems are ready and standing by.", out)
    secs = time.perf_counter() - t0
    out.unlink(missing_ok=True)
    print(f"    ok    backup voice: Kokoro ({k.voice}), loaded in {loaded:.1f}s, "
          f"{secs:.1f}s per sentence (used only when Microsoft's voices don't answer)")


def _check_hud(cfg: Config) -> None:
    """The HUD needs pywebview and, on Windows, Microsoft's WebView2 runtime
    (Edge's engine; part of Windows 11)."""
    if not cfg.get("hud.enabled", True):
        print("    note  the HUD is off (hud.enabled)")
        return
    try:
        import webview  # noqa: F401
    except Exception as e:
        print(f"    note  the HUD needs pywebview ({e}); voice mode works without it.")
        return
    where = f"{cfg.get('hud.position', 'bottom-right')}, {cfg.get('hud.width', 460)} px wide"
    if sys.platform != "win32":
        print(f"    ok    HUD on ({where})")
        return
    version = ""
    try:
        import winreg
        key = r"SOFTWARE\WOW6432Node\Microsoft\EdgeUpdate\Clients\{F3017226-FE2A-4295-8BDF-00C3A9A7E4C5}"
        for hive in (winreg.HKEY_LOCAL_MACHINE, winreg.HKEY_CURRENT_USER):
            try:
                with winreg.OpenKey(hive, key) as k:
                    version = str(winreg.QueryValueEx(k, "pv")[0])
                    break
            except OSError:
                continue
    except Exception:
        pass
    if version and version != "0.0.0.0":
        print(f"    ok    HUD on ({where}; WebView2 {version})")
    else:
        print(f"    note  HUD on ({where}), but the WebView2 runtime wasn't found: "
              f"if the HUD doesn't appear, install it from Microsoft (Evergreen runtime).")


def _check_barge_in(cfg: Config) -> None:
    """Interrupt by voice: on or off, and what it already knows about how
    loud JARVIS's own voice is at the mic (data/echo.json)."""
    if not cfg.get("voice.barge_in", True):
        print("    note  interrupt by voice is off (voice.barge_in); "
              + ("ENTER, Space or Esc still interrupt." if cfg.get("wake_word.mode") == "push"
                 else "only a loud voice interrupts, and JARVIS's own can set it off."))
        return
    try:
        from core.echo import system_gain

        state = cfg.data_dir / "echo.json"
        saved = json.loads(state.read_text()) if state.exists() else None
        gain = system_gain()
        if saved:
            print(f"    ok    interrupt by voice: on; JARVIS's echo learned {saved.get('saved', '')} "
                  f"(arrives {saved.get('delay_ms', '?')} ms after it speaks), re-learned "
                  f"every session")
        else:
            print("    ok    interrupt by voice: on; it learns how loud its own voice is at "
                  "the mic from its first sentence")
        if gain == 1.0 and sys.platform == "win32":
            time.sleep(0.7)                      # the volume reader's first reading
            if system_gain() == 1.0:
                print("    note  couldn't read the Windows volume (pycaw): turning JARVIS up "
                      "mid-session may make it stop itself until it re-learns")
    except Exception as e:
        print(f"    note  interrupt by voice unavailable ({e})")


def _check_whisper(cfg: Config) -> None:
    """How long one utterance takes to transcribe on this computer. Whisper
    always works on a 30-second window, so this is roughly the cost of every
    sentence, however short: the biggest part of the wait after you stop
    talking."""
    import numpy as np

    size = cfg.get("voice.whisper_model", "base")
    try:
        from faster_whisper import WhisperModel

        model = WhisperModel(size, device="cpu", compute_type="int8",
                             cpu_threads=int(cfg.get("voice.whisper_threads", 0) or 0))
        noise = np.random.default_rng(0).normal(0, 0.003, 32000).astype("float32")
        secs = []
        for _ in range(2):          # the first call in a process is slower
            t0 = time.perf_counter()
            segments, _ = model.transcribe(noise, language=cfg.get("voice.language", "en"),
                                           beam_size=int(cfg.get("voice.beam_size", 5)),
                                           vad_filter=False, without_timestamps=True)
            list(segments)
            secs.append(time.perf_counter() - t0)
        slow = "  (slow: try whisper_model: base)" if secs[-1] > 2 and size != "base" else ""
        print(f"    ok    speech-to-text: whisper '{size}', about {secs[-1]:.1f}s per "
              f"utterance on this computer{slow}")
    except Exception as e:
        print(f"    note  couldn't load whisper '{size}' ({e}); voice mode needs it.")


def _check_claude_code(cfg: Config) -> None:
    """Optional skill, so problems here are notes, not MISSING — JARVIS
    runs fine without it; only delegate_to_claude stops working."""
    import json
    import subprocess
    from datetime import datetime, timezone

    from skills import claude_code

    exe = claude_code.find_claude()
    if not exe:
        print("    note  Claude Code not found — big builds won't work. "
              "Install it, then run 'claude' once to sign in.")
        return
    print(f"    ok    Claude Code at {exe}")
    try:
        r = subprocess.run([exe, "auth", "status"], capture_output=True,
                           text=True, encoding="utf-8", errors="replace",
                           timeout=30, env=claude_code.clean_env())
        info = json.loads(r.stdout)
    except Exception as e:
        print(f"    note  couldn't read Claude Code's sign-in status: {e}")
        return
    if not info.get("loggedIn"):
        print("    note  Claude Code isn't signed in — run 'claude' in a "
              "terminal and log in.")
        return
    plan = info.get("subscriptionType") or info.get("authMethod") or "unknown"
    print(f"    ok    signed in ({plan} plan)")
    if cfg.secret("CLAUDE_CODE_OAUTH_TOKEN"):
        print("    ok    long-lived token (CLAUDE_CODE_OAUTH_TOKEN) in .env")
        return
    expires = info.get("loginExpiresAt")
    if expires:
        try:
            when = datetime.fromisoformat(expires.replace("Z", "+00:00"))
            days = (when - datetime.now(timezone.utc)).days
            print(f"    note  sign-in expires {when:%d %b %Y} ({days} days). "
                  f"For a one-year token run 'claude setup-token' and put "
                  f"it in .env as CLAUDE_CODE_OAUTH_TOKEN.")
        except ValueError:
            pass


def _check_cache(cfg: Config) -> None:
    """Each cache layer's size and how often it has been used. Optional:
    a note, never MISSING (JARVIS works the same without it)."""
    if not cfg.get("cache.enabled", True):
        print("    note  the cache is switched off (cache.enabled in config.yaml)")
        return
    try:
        from core.cache import report

        for line in report(cfg):
            print(f"    ok    {line}")
        print("    note  python jarvis.py --clear-cache empties it (never your memory)")
    except Exception as e:
        print(f"    note  couldn't read the cache: {e}")


def _check_screens_and_google(cfg: Config) -> None:
    """Phase 7: the UI kit and its libraries, the map services, and the
    Google sign-in. All optional: notes, not MISSING."""
    import hashlib

    from skills import visuals
    expected = {  # ui/vendor/README.md: downloaded 10 Dec 2026, two CDNs agreeing
        "vendor/three.min.js": "9274bbcec8d96168", "vendor/OrbitControls.js": "02bb4ade710f3e60",
        "vendor/leaflet.js": "db49d009c841f5ca", "vendor/leaflet.css": "a783710282418482",
        "vendor/chart.umd.js": "74401d738dd3e03e"}
    bad = []
    for rel, digest in expected.items():
        p = visuals.UI_DIR / rel
        if not p.is_file() or hashlib.sha256(p.read_bytes()).hexdigest()[:16] != digest:
            bad.append(rel)
    kit = all((visuals.UI_DIR / k).is_file() for k in ("kit/jarvis-kit.js", "kit/jarvis-kit.css"))
    if kit and not bad:
        print("    ok    UI kit and its libraries (three.js r128, Leaflet 1.9.4, Chart.js 4.4.1)")
    else:
        print(f"    note  UI kit incomplete or changed: {', '.join(bad) or 'ui/kit missing'} "
              f"(pages will lack them; see ui/vendor/README.md)")

    if cfg.skill_enabled("maps"):
        import time as _t
        from skills import maps
        try:
            started = _t.perf_counter()
            route = maps.road_route([(18.5204, 73.8567), (18.7546, 73.4062)], "motorbike")
            print(f"    ok    road routes: {route['router']} answering in "
                  f"{_t.perf_counter() - started:.1f}s"
                  + (f" ({route['warning'][:70]}...)" if route.get("warning") else ""))
        except Exception as e:
            print(f"    note  road routes unavailable right now: {str(e)[:100]}")
        print(f"    ok    places along routes: {cfg.get('maps.places', 'osm')}"
              + ("" if cfg.get("maps.places", "osm") != "google" or cfg.secret("GOOGLE_MAPS_API_KEY")
                 else "  (but GOOGLE_MAPS_API_KEY isn't in .env: OpenStreetMap will be used)"))

    from skills import google_services as g
    if not g._creds_path().exists():
        print("    note  Google account: not set up (open_google still opens the apps ready-filled). "
              "To let JARVIS act in it: README 'Giving JARVIS your Google account'.")
    elif not g._token_path().exists():
        print("    note  Google: credentials.json found, not signed in yet -> "
              "python jarvis.py --google-signin")
    else:
        try:
            g._credentials()
            state = "on" if cfg.skill_enabled("google") else "off (set skills.google: true)"
            print(f"    ok    Google account signed in; its tools are {state}")
            since = g.signed_in_at()
            if since:
                due = since + 7 * 86400
                left = (due - time.time()) / 86400
                print(f"    note  Google: signed in {time.strftime('%d %b', time.localtime(since))}. "
                      f"If the app is in Testing (test users), sign in again by "
                      f"{time.strftime('%d %b', time.localtime(due))}"
                      + (f" ({left:.0f} days left)" if left >= 1 else " (less than a day left)")
                      + ": python jarvis.py --google-signin")
        except Exception as e:
            print(f"    note  Google: {e}")


def preflight() -> None:
    """--setup : tells you exactly what's missing before you try to run."""
    print(BANNER)
    ok = True

    print("  Checking Python packages...")
    required = {
        "google.genai": "the brain", "yaml": "config", "dotenv": "secrets",
        "sounddevice": "microphone", "numpy": "audio maths",
        "faster_whisper": "speech-to-text", "edge_tts": "voice output",
        "pygame": "audio playback", "openwakeword": "wake word",
        "psutil": "system stats", "requests": "web", "ddgs": "web search",
        "webview": "visual display windows, the HUD",
    }
    if sys.platform == "win32":
        required["tzdata"] = "world time zones"   # macOS/Linux have their own
    for mod, why in required.items():
        try:
            __import__(mod)
            print(f"    ok    {mod:18s} ({why})")
        except ImportError:
            ok = False
            print(f"    MISSING {mod:16s} ({why})  ->  pip install -r requirements.txt")
        except Exception as e:
            # Installed, but the system library underneath is missing.
            # Most common: PortAudio, which sounddevice needs.
            ok = False
            print(f"    BROKEN  {mod:16s} ({why})  ->  {e}")
            if mod == "sounddevice":
                print("            Windows: usually already there — try "
                      "'pip install --force-reinstall sounddevice'")
                print("            macOS:   brew install portaudio")
                print("            Linux:   sudo apt install portaudio19-dev")

    if SYSTEM_CERTIFICATES:
        print(f"    ok    {'truststore':18s} (secure connections use this computer's certificates)")
    else:
        print("    note  truststore isn't installed: if company security software inspects "
              "connections, some will fail their certificate check. pip install truststore")

    print("\n  Checking configuration...")
    cfg = Config()

    has_key = bool(cfg.secret("GEMINI_API_KEY"))
    if has_key:
        print("    ok    GEMINI_API_KEY found")
    else:
        ok = False
        print("    MISSING GEMINI_API_KEY — copy .env.example to .env and add "
              "one from https://aistudio.google.com")

    if cfg.get("wake_word.mode") == "openwakeword":
        print("    note  openWakeWord auto-downloads its pretrained model "
              "(a few MB) on first run — needs internet once.")

    if has_key:
        print("\n  Checking Gemini models (live, one word each)...")
        try:
            ok = _check_gemini(cfg) and ok
        except Exception as e:
            print(f"    note  couldn't run the live model check: {e}")

    if cfg.skill_enabled("claude_code"):
        print("\n  Checking Claude Code (big builds, on your Claude plan)...")
        _check_claude_code(cfg)

    print("\n  Checking work tools (documents, data, search)...")
    try:
        _check_work_tools(cfg)
    except Exception as e:
        print(f"    note  couldn't finish the work-tools check: {e}")

    print("\n  Checking the cache (Phase 9)...")
    _check_cache(cfg)

    print("\n  Checking screens, maps and Google...")
    try:
        _check_screens_and_google(cfg)
    except Exception as e:
        print(f"    note  couldn't finish the screens/maps/Google check: {e}")

    print("\n  Checking audio devices...")
    try:
        import sounddevice as sd

        ins = [d for d in sd.query_devices() if d["max_input_channels"] > 0]
        print(f"    ok    {len(ins)} microphone(s) detected"
              if ins else "    MISSING no microphone detected")
    except Exception as e:
        print(f"    note  couldn't query audio devices: {e}")
    _check_voice(cfg)
    try:
        _check_speaker(cfg)
    except Exception as e:
        print(f"    note  couldn't check voice ID: {e}")

    print("\n  Checking skills...")
    mem = Memory(cfg.data_dir / "jarvis.db")
    reg = Registry(cfg, mem)
    loaded = reg.load_all()
    print(f"    ok    {len(reg.names())} tools across: {', '.join(loaded)}")

    print("\n  " + ("All set. Run:  python jarvis.py" if ok
                    else "Fix the items marked MISSING above, then re-run --setup."))


def main() -> None:
    # Hindi or Marathi replies are Devanagari. A Windows console prints that
    # fine, but output redirected to a file or pipe uses the ANSI code page,
    # where print() raises UnicodeEncodeError mid-reply.
    for stream in (sys.stdout, sys.stderr):
        try:
            stream.reconfigure(encoding="utf-8", errors="replace")
        except Exception:
            pass
    ap = argparse.ArgumentParser(description="JARVIS personal assistant")
    ap.add_argument("--text", action="store_true", help="type instead of talk")
    ap.add_argument("--setup", action="store_true", help="check the installation")
    ap.add_argument("--say", type=str, default="", help="run one command and exit")
    ap.add_argument("--google-signin", action="store_true",
                    help="approve JARVIS's access to your Google account (once)")
    ap.add_argument("--enrol-voice", action="store_true",
                    help="record your voiceprint, so only your voice approves risky steps (~1 min)")
    ap.add_argument("--check-voice", action="store_true",
                    help="say a few things and see whose voice JARVIS thinks it is")
    ap.add_argument("--clear-cache", action="store_true",
                    help="empty the cache (kept results, shortcuts, answers, voice clips); "
                         "never your memory")
    args = ap.parse_args()

    if args.clear_cache:
        from core.cache import clear
        print(clear(Config().data_dir))
        return

    if args.setup:
        preflight()
        return
    if args.enrol_voice or args.check_voice:
        from core import enrol
        (enrol.enrol if args.enrol_voice else enrol.check)(Config())
        return
    if args.google_signin:
        from skills import google_services
        print(google_services.sign_in())
        return

    def _run() -> None:
        j = Jarvis(text_mode=args.text or bool(args.say))
        if args.say:
            j.say(j.brain.think(args.say))
            j._print_timing()
            # A one-shot that started a Claude job would otherwise exit and
            # orphan it — wait, then announce, like the live watcher would.
            if "claude_code" in j.registry.loaded:
                from skills import claude_code
                if claude_code.running_jobs():
                    print("  [claude] waiting for the background job to finish...")
                    claude_code.wait_for_jobs(
                        float(j.cfg.get("claude_code.timeout_minutes", 20)) * 60 + 30)
                    for job in claude_code.pop_finished():
                        j.announce_job(job)
            from core import background
            if background.running():
                print("  [background] waiting for the document to finish...")
                background.wait(300)
            for item in background.pop_finished():
                j.announce_background(item)
            if j.store is not None:
                j.store.close()     # the cache's queued writes, before the process ends
        else:
            j.start()
        # Let the process exit — close the hidden placeholder and any
        # visual windows still open, so webview.start() below returns.
        import webview
        for w in list(webview.windows):
            w.destroy()

    # show_visual (skills/visuals.py) needs pywebview's event loop running
    # on the main thread for the *whole* app lifetime, not just when a
    # visual is actually requested — pywebview refuses to run on anything
    # but the main thread, and refuses to start with zero windows. So: a
    # hidden placeholder window first, then all of JARVIS's real logic runs
    # in the background thread pywebview hands us via `func=`.
    import webview
    webview.create_window("jarvis-hidden", html="<html></html>", hidden=True)
    webview.start(func=_run)


if __name__ == "__main__":
    main()
