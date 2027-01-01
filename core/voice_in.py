"""JARVIS's ears: wake word detection + speech-to-text.

Wake word  -> openWakeWord (pretrained "hey_jarvis" model), fully local and free.
Transcribe -> faster-whisper, running locally on your CPU. Free and private.

Two things keep the gap after you stop talking short:
- The microphone is opened once and kept open (Mic), so listening never
  waits for it and never misses your first word.
- Transcription starts at your first pause, while the endpointer is still
  making sure you've finished (speculative transcription). If you carry on,
  the guess is thrown away; if you're done, the text is ready about when
  the pause is confirmed.

And one thing keeps it from cutting you off: that guess's text decides
whether the pause was the end. "Can you do one thing?" or "...with the..."
gets a longer wait for the rest (sounds_unfinished); a finished request
ends as soon as its text is ready, no later than before.
"""

from __future__ import annotations

import queue
import re
import threading
import time
import warnings
from collections import deque
from contextlib import contextmanager

import numpy as np

# sounddevice's internal buffer reshaping (`data.shape = -1, channels`) uses
# an in-place assignment NumPy 2.5+ deprecates — fires on every audio block,
# harmless but floods the console. Not our code to fix; just silence it.
warnings.filterwarnings("ignore", category=DeprecationWarning, module="sounddevice")

SAMPLE_RATE = 16000
BLOCK = 1024  # ~64 ms per block
# JARVIS's voice keeps sounding (room echo, audio buffers) for a moment after
# playback ends. Audio from then is never treated as the user speaking.
HISTORY_SECONDS = 10.0  # audio kept in memory: the name is checked after it's been said
ECHO_SECONDS = 0.25
# Listening also takes up to this much audio from just before it started, so
# a word said a fraction early (with the ENTER press, or the instant JARVIS
# stops talking) isn't lost.
PREROLL_SECONDS = 0.5


def collapse_repeats(text: str) -> str:
    """Drop Whisper's looping failure on unclear audio: an immediate repeat
    of a sentence or of a run of up to three ("I'm going. I'm going."), and
    a word or short phrase over and over ("Okay, so, so, so, so, so, so, so,
    so," in the 2 Dec voice log). Real speech almost never repeats itself
    word for word like that."""
    out: list[str] = []
    for sentence in re.split(r"(?<=[.!?])\s+", text.strip()):
        out.append(sentence)
        for k in (1, 2, 3):
            if len(out) >= 2 * k and \
                    [s.lower() for s in out[-k:]] == [s.lower() for s in out[-2 * k:-k]]:
                del out[-k:]
                break
    return _collapse_word_loops(" ".join(out))


def _collapse_word_loops(text: str) -> str:
    """One word said four or more times in a row, or a phrase of two or
    three words said three or more times, kept once ("no, no, no" stays)."""
    tokens = text.split()
    plain = [re.sub(r"[^\w']", "", t.lower()) for t in tokens]
    kept: list[str] = []
    i = 0
    while i < len(tokens):
        for k, need in ((1, 4), (2, 3), (3, 3)):
            unit = plain[i:i + k]
            if len(unit) < k or not all(unit):
                continue
            reps = 1
            while plain[i + reps * k:i + (reps + 1) * k] == unit:
                reps += 1
            if reps >= need:
                kept.extend(tokens[i + (reps - 1) * k:i + reps * k])   # the last one
                i += reps * k
                break
        else:
            kept.append(tokens[i])
            i += 1
    return " ".join(kept)


# Whether a pause is the end of a request, read from the text Whisper wrote
# at that pause. Measured on this laptop (base + speech hint): finished
# requests always end in "." or "?", even "Yes." and "Okay."; speech cut off
# mid-sentence came back as "...with the...", "...some figures for?",
# "...because?", "...a document on UM.", "Can you do one thing?" or
# "Let's say for the development of the Jarvis.". Speech that sounds finished
# but isn't ("...cost end." for a trailing "and") can't be told apart.
_FILLERS = {"um", "umm", "uh", "uhh", "uhm", "er", "erm", "hmm", "mm", "hm"}
_ALWAYS_HANGING = {
    "the", "a", "an", "my", "your", "our", "their", "its",      # a noun must follow
    "and", "or", "but", "because", "nor", "plus", "although",   # a clause must follow
    "whereas", "unless", "whether", "which", "whose",
}
# "Are there any new", "show me the latest": of what?
_NOUN_TO_COME = {"new", "latest", "other", "any", "recent", "next", "more", "last"}
_BEFORE_A_NOUN = {"any", "the", "some", "a", "my", "have", "are", "there", "these", "those", "show", "find"}
# Fine at the end of a question that starts with a question word ("What is it
# made of?", "What is this for?"), hanging otherwise ("Can you add some
# figures for?").
_PREPOSITIONS = {"of", "for", "to", "with", "without", "from", "into", "onto", "about",
                 "at", "by", "than", "as", "via", "per", "including", "between",
                 "regarding", "if"}
_QUESTION_WORDS = {"what", "what's", "which", "who", "who's", "whom", "where", "where's",
                   "when", "why", "how", "how's"}
_OPENING = {"okay", "ok", "so", "and", "hey", "hi", "jarvis", "now", "please", "well", "then"}
# "so" at the end hangs ("Okay so.") except after these ("I think so.").
_SO_ENDS = {"think", "hope", "guess", "believe", "suppose", "expect", "say", "said",
            "told", "do", "did", "not", "imagine", "fear", "seems", "so", "why"}
# A lead-in: the request itself is still to come.
_LEAD_IN = re.compile(
    r"(\bone (more |last |small |quick )?thing"
    r"|\b(a|one) (small |quick )?(favou?r|question|request|doubt)"
    r"|\b(ask|tell|show) you (something|this)"
    r"|\blisten( to me)?|\byou know what|\bhere'?s the thing"
    r"|\b(the|my) (thing|question|problem|issue|idea|plan|requirement|point) is"
    r"|\bwhat i (want|need|mean) is)"
    r"( to you| for me| from you)?\W*$", re.I)
# A setup sentence ("Let's say I'm building a model.") before the question.
# Only a short one with no comma counts: "Let's say I give you a dataset,
# chart it." or a long sentence that goes on to the request is finished.
_SETUP = re.compile(r"^(let'?s say|let us say|say for example|suppose|supposing|imagine|"
                    r"assume|assuming|for example|for instance)\b,?", re.I)
_SETUP_WORDS = 15


def sounds_unfinished(text: str) -> bool:
    """True when text transcribed at a pause reads like the middle of a
    request, so listening should wait longer for the rest: a trailing
    "...", comma or dash; a dangling article, conjunction or preposition;
    "um"; a lead-in ("Can you do one thing?", "I have a question."); or a
    setup sentence ("Let's say ...") with no question after it."""
    t = text.strip()
    if not t:
        return False
    if t.endswith(("...", "…", ",", ";", ":", "-", "–", "—")):
        return True
    # A finished request always ends in a mark here (36 of 36 for Parakeet, and
    # Whisper base): "Tell me one thing, are there any new" was cut off (31 Dec).
    if len(t.split()) >= 5 and re.search(r"[a-z0-9]$", t, re.I):
        return True
    sentences = re.split(r"(?<=[.!?])\s+", t)
    last = sentences[-1]
    words = re.findall(r"[a-z0-9']+", last.lower())
    if not words:
        return False
    if _LEAD_IN.search(last):
        return True
    setup = _SETUP.match(last)
    if setup and last.endswith(".") and len(words) <= _SETUP_WORDS \
            and "," not in last[setup.end():]:
        return True
    end = words[-1]
    if end in _FILLERS:
        return True
    if len(words) == 1 and len(sentences) == 1:
        return False                 # a one-word answer: "And?", "So?", "Which?"
    if end in _ALWAYS_HANGING:
        return True
    if end in _NOUN_TO_COME:
        before = words[-2] if len(words) > 1 else ""
        return before in _BEFORE_A_NOUN
    if end in _PREPOSITIONS:
        first = next((w for w in words if w not in _OPENING), "")      # "Jarvis, what's my battery at?"
        return first not in _QUESTION_WORDS
    if end == "so":
        return len(words) < 2 or words[-2] not in _SO_ENDS
    return False


# Requests that are over when they sound over. Not the ones people go on to
# give details for ("Write a document on brake calipers. [pause] Include the
# load cases."), nor remarks: those keep the full voice.silence_seconds.
_ANSWERS = {"yes", "no", "yeah", "yep", "nope", "sure", "stop", "cancel", "thanks", "thank you",
            "yes please", "no thanks", "no thank you", "go ahead", "yes go ahead"}
_COURTESY = re.compile(r"^(?:(?:okay|ok|so|and|hey|hi|please|now|jarvis|can you|could you|"
                       r"will you|would you)\s+)+")
_COMMAND = re.compile(r"^(?:open|close|play|pause|stop|show|tell me|set|turn|mute|unmute|lock|"
                      r"read|skip|resume|remind me|check|what|what's|when|where|who|which|how|"
                      r"is|are|do|does|did)\b")
_TAKES_DETAIL = re.compile(r"\b(?:write|create|make|build|draft|prepare|design|plan|document|"
                           r"generate|compare|email|add|change|update|modify|fix)\b")
_QUICK_WORDS = 14


def clearly_finished(text: str) -> bool:
    """True for a short question, command or answer that's plainly complete,
    so listening can end after voice.quick_silence_seconds."""
    if not text.strip() or sounds_unfinished(text):
        return False
    words = _plain_words(text)
    plain = " ".join(words)
    if plain in _ANSWERS:
        return True
    if not 2 <= len(words) <= _QUICK_WORDS or _TAKES_DETAIL.search(plain):
        return False
    return bool(_COMMAND.match(_COURTESY.sub("", plain)))


def _plain_words(text: str) -> list[str]:
    return re.sub(r"[^\w\s']", " ", (text or "").lower()).split()


def own_words(heard: str, said: str) -> bool:
    """True when what Whisper heard after an interruption is mostly JARVIS's
    own voice: a run of `said`, what it was saying around then. A false
    alarm then (a noise, nothing), and the reply carries on. One or two
    words ("Stop.") always count as the user's."""
    h, s = _plain_words(heard), _plain_words(said)
    if len(h) < 3 or not s:
        return False
    import difflib

    m = difflib.SequenceMatcher(a=h, b=s, autojunk=False)
    return sum(b.size for b in m.get_matching_blocks()) >= 0.7 * len(h)


def strip_own_words(heard: str, said: str) -> str:
    """Drop a leading run of JARVIS's own words (two or more, as said) that
    Whisper caught under the start of an interruption: "the same stiffness.
    No, I meant the bracket." -> "No, I meant the bracket."."""
    tokens = (heard or "").split()
    plain = [re.sub(r"[^\w']", "", t.lower()) for t in tokens]
    said_text = " " + " ".join(_plain_words(said)) + " "
    for k in range(len(tokens) - 1, 1, -1):
        run = " ".join(p for p in plain[:k] if p)
        if run and f" {run} " in said_text:
            return " ".join(tokens[k:]).strip()
    return (heard or "").strip()


# Said over JARVIS to make it stop, not a request for the model: it just
# stops and listens again. "Let's stop." (the 4 Dec live test) went to the
# model as a request, hence the lead-ins.
_STOP_REQUEST = re.compile(
    r"^(?:(?:okay|ok|jarvis|please|hey|oh|no|yes|yeah|right|let'?s|let us|just|so|"
    r"(?:can|could|will|would) you|you can|you|i (?:said|told you|say)(?: you)?(?: to)?)\b[\s,.!]*)*"
    r"(?:stop(?: it| talking| there| now| that)?|wait(?: a (?:second|sec|minute|moment))?|hold on|"
    r"hang on|one (?:second|sec|moment|minute)|(?:that'?s )?enough|(?:be )?quiet|shut up|"
    r"pause|never ?mind|cancel(?: that| it)?|okay|ok|thanks|thank you|got it|alright|"
    r"all right|fine)\b"
    r"(?:[\s,.!]*\b(?:jarvis|please|now|thanks|thank you|okay|ok|stop|enough|for now|wait|"
    r"hold on|hang on))*"
    r"[\s.,!?]*$",
    re.I)
_FILLER_WORDS = {"um", "umm", "uh", "uhh", "uhm", "hmm", "mm", "mhm", "hm", "ah", "er", "erm", "oh"}


def is_stop_request(text: str) -> bool:
    """"Stop.", "Okay, okay.", "Wait, Jarvis.", "That's enough, thanks.",
    "Let's stop.", "Can you stop?"."""
    return bool(_STOP_REQUEST.match((text or "").strip()))


# What the word check (a short voiced sound over JARVIS that Silero didn't
# confirm) accepts: a stop word near the start, including how Whisper base
# misheard the user's own over JARVIS's voice on 4 Dec ("Stop." as "Strobe."
# and "Stroke", "Hold on." as "Hold up."; leftovers of JARVIS's words may
# follow: "Hold on, we'll take it."). Acknowledgements ("Thank you.", "Okay.")
# don't count: Whisper writes those for coughs and knocks.
_STOP_WORD = re.compile(
    r"^(?:(?:okay|ok|jarvis|please|hey|oh|no|just|let'?s|so)\b[\s,.!]*){0,2}"
    r"(?:stop\w*|stob|stoop|strobe|stroke|wait\w*|weight|hold on|hold up|hold it|hang on|"
    r"(?:that'?s )?enough|(?:be )?quiet|shut up|pause|cancel|no)\b", re.I)


def is_stop_word(text: str) -> bool:
    """True when a word check's text starts with a stop word: "Stop.",
    "Strobe.", "No, no.", "Hold on, we'll take it.", "Jarvis, wait."."""
    return bool(_STOP_WORD.match((text or "").strip()))


def own_stop_word(text: str, saying: str) -> bool:
    """Whether the stop word is in what JARVIS is saying at that moment: "with
    stops ready" came back as "Stop, right?" and it cut itself off (1 Jan).
    The start of a longer word counts ("waiting"), "no" in "know" doesn't."""
    m = _STOP_WORD.match((text or "").strip())
    if not m:
        return False
    word = re.sub(r"[^a-z' ]", "", m[0].lower()).split()[-1]
    word = {"stob": "stop", "stoop": "stop", "weight": "wait"}.get(word, word)
    stem = re.sub(r"(?:ping|ped|ing|ed|s)$", "", word) if len(word) > 4 else word
    return any(w == word or (len(stem) >= 4 and w.startswith(stem)) for w in _plain_words(saying))


# Said aside, not to stop anything: before JARVIS has said a word, "Thank
# you." is no interruption (and it's also what Whisper makes of a cough).
_ASIDE = re.compile(r"^(?:(?:okay|ok|oh|yes|yeah|right|jarvis)\b[\s,.!]*)*"
                    r"(?:okay|ok|thanks|thank you|thanks for watching|got it|alright|"
                    r"all right|fine|yes|yeah|sure|you|bye)\b(?:[\s,.!]*\b(?:jarvis|so much))*"
                    r"[\s.,!?]*$", re.I)


def is_aside(text: str) -> bool:
    """"Thank you.", "Okay.", "Got it, Jarvis.": acknowledgement, not a request."""
    return bool(_ASIDE.match((text or "").strip()))


def gibberish(text: str) -> bool:
    """"S7, S7, S7." or "5-5-5-5-5-5": what Whisper makes of a hum (30 Dec).
    One thing with a number in it, over and over and nothing else."""
    said = re.findall(r"[^\W_]+", (text or "").lower())
    return (len(set(said)) == 1 and any(c.isdigit() for c in said[0])
            and len(said) >= (4 if said[0].isdigit() else 3))


def one_phrase_over_and_over(text: str) -> bool:
    """"It's a little dirty. It's a little dirty, but it's a little dirty."
    (a December log): what Whisper makes of a noise or of JARVIS's own voice.
    Nearly all of it is one run of three or more words, three times."""
    words = _plain_words(text)
    for k in range(3, len(words) // 3 + 1):
        for i in range(len(words) - 3 * k + 1):
            unit, n, at = words[i:i + k], 0, 0
            while at <= len(words) - k:
                if words[at:at + k] == unit:
                    n, at = n + 1, at + k
                else:
                    at += 1
            if n >= 3 and n * k >= 0.8 * len(words):
                return True
    return False


def is_filler(text: str) -> bool:
    words = _plain_words(text)
    return bool(words) and all(w in _FILLER_WORDS for w in words)


def echoes_prompt(text: str, prompt: str) -> bool:
    """Whisper sometimes 'hears' its own prompt (the speech hint and
    vocabulary) in a cough or a burst of noise. True when the text is
    nothing but a run of three or more of the prompt's words."""
    def words(s: str) -> list[str]:
        return re.sub(r"[^\w\s]", " ", s.lower()).split()

    t, p = words(text), words(prompt)
    if len(t) < 3 or len(t) > len(p):
        return False
    return any(p[i:i + len(t)] == t for i in range(len(p) - len(t) + 1))


class SileroStream:
    """Speech probability for live mic audio, using the Silero VAD model that
    ships inside faster-whisper (no extra download). It runs one 512-sample
    window at a time and carries the model's state between calls, which gives
    exactly the same probabilities as faster-whisper's own whole-clip call.

    Why not a loudness threshold: a laptop mic's speech level and background
    noise overlap, and one noisy second at calibration set a threshold that
    normal speech never crossed. Silero tells voice from fan noise and
    key clicks regardless of mic gain."""

    def __init__(self):
        from faster_whisper.vad import get_vad_model

        self._session = get_vad_model().session
        self.reset()

    def reset(self) -> None:
        self._h = np.zeros((1, 1, 128), dtype="float32")
        self._c = np.zeros((1, 1, 128), dtype="float32")
        self._context = np.zeros(64, dtype="float32")
        self._pending = np.zeros(0, dtype="float32")

    def __call__(self, block: np.ndarray) -> float:
        """Highest speech probability among the complete windows in `block`."""
        self._pending = np.concatenate([self._pending, block.astype("float32").ravel()])
        best = 0.0
        while len(self._pending) >= 512:
            window, self._pending = self._pending[:512], self._pending[512:]
            x = np.concatenate([self._context, window])[None, :]
            prob, self._h, self._c = self._session.run(
                None, {"input": x, "h": self._h, "c": self._c})
            best = max(best, float(np.ravel(prob)[0]))
            self._context = window[-64:]
        return best


# A voice this far under the user's (-14 dB) is somebody else, or the room.
FAINT = 10 ** (-14 / 20)
NOISY_ROOM = 0.005      # -46 dBFS: this laptop's quiet room is about -53, a voice about -30
STANDS_OUT = 1.6        # +4 dB over the room: less than that and Whisper hears nothing in it either


class Endpointer:
    """Decides, one audio block at a time, when an utterance starts and ends.
    No audio I/O in here, so tests can feed it synthetic or recorded blocks.

    - `is_speech(block)` gives a speech probability (Silero) or True/False.
      A block is speech at `start_level` or above; once speech has started,
      `keep_level` (lower, as in Silero's own rule) is enough, so the quiet
      ends of words don't count as a pause.
    - Speech starts once `start_blocks` of the last 3 blocks are speech, so a
      single click (the Enter key in push mode) can't start it.
    - The ~0.3 s before the start is kept, so the first syllable isn't lost.
    - It ends after `silence_seconds` without speech (audio time, not wall
      clock), gives up if nobody speaks within `wait_seconds`, and stops
      at `max_seconds` of recording regardless (waiting isn't recording).
    - `room()`: how loud the room is by itself. Where it's near the user's own
      loudness (a car, a crowd), only what stands out from it is speech, or a
      crowd would start a recording and never let it end. A quiet room
      changes nothing. The caller may stop it sooner (listen()
      does at a pause once the words so far sound finished).
    - `quiet` (seconds since the last speech) and `last_speech` (which block
      that was) let the caller start transcribing at a pause, and tell
      whether anything was said since."""

    def __init__(self, is_speech, block_seconds: float, silence_seconds: float,
                 wait_seconds: float, max_seconds: float,
                 start_blocks: int = 2, preroll_blocks: int = 5,
                 start_level: float = 0.5, keep_level: float | None = None, room=None):
        self.is_speech = is_speech
        self.block_seconds = block_seconds
        self.silence_seconds = silence_seconds
        self.wait_seconds = wait_seconds
        self.max_seconds = max_seconds
        self.start_blocks = start_blocks
        self.start_level = start_level
        self.keep_level = start_level if keep_level is None else keep_level
        self._recent = deque(maxlen=3)
        self._preroll = deque(maxlen=preroll_blocks)
        self.chunks: list[np.ndarray] = []
        self.started = False
        self.elapsed = 0.0
        self.last_speech = -1        # index in chunks of the latest speech block
        self._quiet = 0.0
        self.confirmed = True        # see prime()
        self._confirm_left = 0.0
        self.best = 0.0              # the highest score of any block (for logs)
        self.hits = 0                # blocks that counted as speech
        self.last_loud = -1          # like last_speech, but not for a faint voice in the room
        self._since_loud = 0.0
        self._loudest = 0.0          # RMS of the user's voice, the median of 3 blocks at its loudest
        self._levels = deque(maxlen=3)
        self._room_level = room      # callable, or None
        self.room = 0.0
        self.length = 0.0            # seconds since speech started

    @property
    def quiet(self) -> float:
        """Seconds of silence since the last speech (0 before speech starts)."""
        return self._quiet if self.started else 0.0

    @property
    def since_loud(self) -> float:
        """Seconds since speech near the user's own loudness."""
        return self._since_loud if self.started else 0.0

    def _is_loud(self, block: np.ndarray) -> bool:
        """Speech in this block: as loud as the user, or a faint voice
        (FAINT below their loudest)? The median of three, so a cough or a
        click doesn't set the mark."""
        level = float(np.sqrt(np.mean(np.square(block)))) if len(block) else 0.0
        self._levels.append(level)
        if len(self._levels) == 3:
            self._loudest = max(self._loudest, sorted(self._levels)[1])
        return level >= self._loudest * FAINT

    def _stands_out(self, block: np.ndarray) -> bool:
        """Louder than the room? Always, in a quiet one."""
        if self._room_level is None:
            return True
        loud = float(np.sqrt(np.mean(np.square(block)))) if len(block) else 0.0
        if not self.started:
            self.room = float(self._room_level() or 0.0)
            return self.room < NOISY_ROOM or loud >= self.room * STANDS_OUT
        if self.room < NOISY_ROOM or self.room <= self._loudest * FAINT:
            return True
        # Nearer the user's voice than the room, in dB: a crowd has its own peaks.
        return loud >= self.room * (max(self._loudest, self.room) / self.room) ** 0.55

    def feed(self, block: np.ndarray) -> bool:
        """Take one block; True means stop recording now."""
        level = self.keep_level if self.started and self.confirmed else self.start_level
        score = float(self.is_speech(block))
        speech = score >= level and self._stands_out(block)
        self.best, self.hits = max(self.best, score), self.hits + speech
        self.elapsed += self.block_seconds
        self.length += self.block_seconds if self.started else 0.0
        if not self.confirmed:
            # primed by an interruption: real speech must follow soon
            self._recent.append(speech)
            if sum(self._recent) >= self.start_blocks:
                self.confirmed = True
            else:
                self._confirm_left -= self.block_seconds
                if self._confirm_left <= 0:
                    self.chunks.append(block)
                    return True
        if not self.started:
            self._preroll.append(block)
            self._recent.append(speech)
            if sum(self._recent) >= self.start_blocks:
                self.started = True
                self.chunks.extend(self._preroll)
                self.last_speech = self.last_loud = len(self.chunks) - 1
            elif self.elapsed >= self.wait_seconds:
                return True                      # nobody spoke
        else:
            self.chunks.append(block)
            self._since_loud += self.block_seconds
            if speech:
                self._quiet = 0.0
                self.last_speech = len(self.chunks) - 1
                if self._is_loud(block):
                    self._since_loud, self.last_loud = 0.0, self.last_speech
            else:
                self._quiet += self.block_seconds
            # Someone talking faintly in the room counts as speech to Silero:
            # after "Okay, wait." it kept a recording going for 20 s (28 Dec).
            if max(self._quiet, self._since_loud) >= self.silence_seconds:
                return True
        return self.length >= self.max_seconds

    def prime(self, audio: np.ndarray, block: int, confirm_seconds: float | None = None) -> None:
        """Start already recording, with `audio` as speech up to its end: an
        interruption EchoGuard caught while the user was mid-word. With
        `confirm_seconds`, speech (at start_level, as for any start) must
        follow within that long or recording stops there with `confirmed`
        False: a noise taken for a voice, or a short word already over. On
        4 Dec, typing after a false alarm kept one going for 11 s."""
        audio = np.asarray(audio, dtype="float32").ravel()
        self.chunks.extend(audio[i:i + block] for i in range(0, len(audio), block))
        if self.chunks:
            self.started = True
            for chunk in self.chunks:
                self._is_loud(chunk)
            self.last_speech = self.last_loud = len(self.chunks) - 1
            self._quiet = self._since_loud = 0.0
            self.length = len(audio) / block * self.block_seconds
            self.elapsed += self.length
            if confirm_seconds is not None:
                self.confirmed = False
                self._confirm_left = confirm_seconds
                self._recent.clear()

    def audio(self) -> np.ndarray | None:
        if not self.started or not self.chunks:
            return None
        return np.concatenate(self.chunks).ravel()


class Mic:
    """The microphone, opened once for the whole voice session.

    Opening a stream took 0.1 s each time and 0.4 s the first time in a
    process on this laptop, and anything said before the first block arrived
    was lost ("What's your functionality?" reached Whisper as
    "Functionality"). Kept open, listening starts at once and can include
    the moment just before it (PREROLL_SECONDS). The audio only passes
    through a ten-second ring buffer in memory: nothing is stored or sent
    anywhere, and only what's said after ENTER or the wake word is
    transcribed, locally. Windows shows the microphone as in use while voice
    mode runs.

    Every block is tagged `echo` while JARVIS is speaking and for
    ECHO_SECONDS after, so its own voice is never taken for the user's."""

    def __init__(self, speaker=None, block: int = BLOCK, stream_factory=None, unfiltered=False):
        # Without Windows' own noise filter, which takes a voice across the room
        # for background (core/distance.py)? True, False, or asked with the
        # microphone's name each time it's opened.
        self._want_unfiltered, self.unfiltered = unfiltered, unfiltered is True
        self._no_rumble = None
        self.speaker = speaker
        self.block = block
        self._history: deque = deque(maxlen=int(HISTORY_SECONDS * SAMPLE_RATE / block) + 1)
        self._readers: list[queue.Queue] = []
        self._loudness: deque = deque(maxlen=int(30 * SAMPLE_RATE / block))   # of every block but JARVIS's own
        self._lock = threading.Lock()
        self._start_lock = threading.Lock()
        self._stream = None
        self._factory = stream_factory   # tests pass a fake; default is sounddevice
        self._spoke_at = -1e9
        self.last_block_at = 0.0

    def start(self) -> None:
        """Open the stream if it isn't open, or reopen it if blocks stopped
        arriving (a headset unplugged, a driver hiccup)."""
        with self._start_lock:
            if self._stream is not None:
                if time.perf_counter() - self.last_block_at < 2.0:
                    return
                self._close_stream()
            if self._factory is not None:
                self._stream = self._factory(self._callback)
            else:
                import sounddevice as sd

                self._stream = self._open(sd)
            self.last_block_at = time.perf_counter()   # grace for the first block

    def _open(self, sd):
        how = dict(samplerate=SAMPLE_RATE, blocksize=self.block, channels=1, dtype="float32",
                   callback=self._callback)
        self._no_rumble, self.unfiltered = None, False
        extra = self._unfiltered_settings(sd) if self._want_unfiltered else None
        if extra is not None:
            try:
                self.unfiltered = True
                stream = sd.InputStream(**how, **extra)
                stream.start()
                return stream
            except Exception as e:
                self.unfiltered = False
                print(f"[ears] the microphone doesn't open without Windows' filter ({e}); using it as usual.")
        stream = sd.InputStream(**how)
        stream.start()
        return stream

    def _unfiltered_settings(self, sd) -> dict | None:
        """How to open Windows' default microphone without its filter; None to open it as usual."""
        try:
            from scipy.signal import butter     # here, not in the callback: the first import takes 1.5 s

            index, name = default_mic(sd)
            if callable(self._want_unfiltered) and not self._want_unfiltered(name):
                return None
            sos = butter(4, 150, "high", fs=SAMPLE_RATE, output="sos")
            self._no_rumble = [sos, np.zeros((sos.shape[0], 2))]
            settings = sd.WasapiSettings(auto_convert=True)
            settings._streaminfo.streamOption = 1       # AUDCLNT_STREAMOPTIONS_RAW; sounddevice has no name for it
            return {"device": index, "extra_settings": settings}
        except Exception as e:                          # not Windows, or another sounddevice
            if self._want_unfiltered is True:
                print(f"[ears] no way to open the microphone without Windows' filter here ({e}).")
            return None

    def _without_rumble(self, block: np.ndarray) -> np.ndarray:
        """Without the filter most of the room is under 150 Hz: out, across blocks without a seam."""
        from scipy.signal import butter, sosfilt

        if self._no_rumble is None:
            sos = butter(4, 150, "high", fs=SAMPLE_RATE, output="sos")
            self._no_rumble = [sos, np.zeros((sos.shape[0], 2))]
        out, self._no_rumble[1] = sosfilt(self._no_rumble[0], block, zi=self._no_rumble[1])
        return out.astype("float32")

    def restart(self) -> None:
        """Windows' default microphone changed (a headset, core/devices.py):
        open the new one. Whoever is listening carries on hearing it."""
        with self._start_lock:
            self._close_stream()
            if self._factory is None:
                import sounddevice as sd

                sd._terminate()             # PortAudio only looks for devices when it starts
                sd._initialize()
            with self._lock:
                self._loudness.clear()      # another microphone, another room noise
        self.start()

    def _callback(self, indata, frames, time_info, status) -> None:
        now = time.perf_counter()
        block = np.array(indata[:, 0] if np.ndim(indata) > 1 else indata,
                         dtype="float32", copy=True)
        if self.unfiltered:
            block = self._without_rumble(block)
        if self.speaker is not None and self.speaker.is_speaking.is_set():
            self._spoke_at = now
        item = (now, block, now - self._spoke_at < ECHO_SECONDS)
        with self._lock:
            self.last_block_at = now
            self._history.append(item)
            if not item[2]:
                self._loudness.append(float(np.sqrt(np.mean(np.square(block)))) if block.size else 0.0)
            for q in self._readers:
                q.put(item)

    @contextmanager
    def listening(self, preroll: float = 0.0, since: float | None = None):
        """A queue of (time, block, echo) from now on, starting with up to
        `preroll` seconds recorded just before, though never anything from
        before JARVIS last stopped talking. With `since`, it starts with every
        block that arrived after that time instead, echo or not: the user
        cutting in (what they said over JARVIS's voice is wanted)."""
        q: queue.Queue = queue.Queue()
        with self._lock:
            n = int(round(preroll * SAMPLE_RATE / self.block))
            if since is not None:
                for item in self._history:
                    if item[0] > since:
                        q.put(item)
            elif n > 0:
                recent = list(self._history)[-n:]
                start = 0
                for i in range(len(recent) - 1, -1, -1):
                    if recent[i][2]:
                        start = i + 1
                        break
                for item in recent[start:]:
                    q.put(item)
            self._readers.append(q)
        try:
            yield q
        finally:
            with self._lock:
                if q in self._readers:
                    self._readers.remove(q)

    def record(self, seconds: float) -> list[np.ndarray]:
        """The next `seconds` of audio, JARVIS's own voice left out."""
        out: list[np.ndarray] = []
        need = int(seconds * SAMPLE_RATE / self.block)
        deadline = time.perf_counter() + seconds + 2
        with self.listening() as q:
            while len(out) < need and time.perf_counter() < deadline:
                try:
                    _at, block, echo = q.get(timeout=0.5)
                except queue.Empty:
                    continue
                if not echo:
                    out.append(block)
        return out

    def level(self, seconds: float = 0.15) -> float:
        """Loudness (RMS) of the latest audio, whatever it is. Barge-in
        compares it with the noise floor while JARVIS talks."""
        n = max(1, int(round(seconds * SAMPLE_RATE / self.block)))
        with self._lock:
            recent = [b for _t, b, _e in list(self._history)[-n:]]
        if not recent:
            return 0.0
        audio = np.concatenate(recent)
        return float(np.sqrt(np.mean(audio ** 2)))

    def room(self) -> float:
        """How loud the room is by itself: the quietest fifth of the last half
        minute, JARVIS's voice left out. That's the gaps between the user's
        own words, not the words."""
        with self._lock:
            levels = list(self._loudness)
        return float(np.percentile(levels, 20)) if len(levels) >= 30 else 0.0

    def _close_stream(self) -> None:
        stream, self._stream = self._stream, None
        if stream is not None:
            try:
                stream.stop()
                stream.close()
            except Exception:
                pass

    def close(self) -> None:
        with self._start_lock:
            self._close_stream()


def default_mic(sd) -> tuple[int, str]:
    """Windows' default microphone by its full name (the usual way in cuts it at 31 letters)."""
    api = next(a for a in sd.query_hostapis() if a["name"] == "Windows WASAPI")
    return api["default_input_device"], sd.query_devices(api["default_input_device"])["name"]


class _Guess:
    """One speculative transcription, on its own thread. `key` is the
    Endpointer's last_speech when it started: if that has moved on by the
    time the pause is confirmed, the user said more and the guess is stale."""

    def __init__(self, key: int, transcribe, audio: np.ndarray):
        self.key = key
        self._text: str | None = None
        self._thread = threading.Thread(target=self._run, args=(transcribe, audio),
                                        daemon=True, name="stt-guess")
        self._thread.start()

    def _run(self, transcribe, audio) -> None:
        try:
            self._text = transcribe(audio)
        except Exception:
            self._text = None        # listen() transcribes again itself

    @property
    def running(self) -> bool:
        return self._thread.is_alive()

    def result(self, timeout: float = 30.0) -> str | None:
        """The text, waiting for it if needed; None if it failed."""
        self._thread.join(timeout)
        return None if self._thread.is_alive() else self._text


def left_at(voices):
    return None if voices is None else voices.left_at


EARLY_AFTER = (1.5, 3.0)        # seconds of speech


class _early:
    """Whose voice is it, asked while they're still talking (Phase 11): the
    computer is idle then, and the answer is there when the request is. After
    1.5 seconds of speech, and once more after 3. Only a "you" stands; anything
    else is judged again on the whole recording."""

    def __init__(self, voice_id):
        self.voice_id = voice_id if hasattr(voice_id, "submit") else None
        self.checks = []

    def look(self, seconds: float, audio) -> None:
        n = len(self.checks)
        if self.voice_id is None or n >= len(EARLY_AFTER) or seconds < EARLY_AFTER[n]:
            return
        try:
            self.checks.append(self.voice_id.submit(audio()))
        except Exception:
            self.voice_id = None        # never at the cost of listening

    def verdict(self):
        for f in self.checks:
            if f.done() and not f.exception() and f.result().who == "you":
                return f.result()
        return None


class NameGate:
    """Is this the start of something said to JARVIS? Three looks, cheapest
    first (29 Dec: the small wake model alone heard a bare "Jarvis" 3 times in
    10 and took "Hey Travis" for it 4 in 9; Whisper, asked for the name, heard
    29 of 30 and wasn't fooled once in 27):

    - the small wake model (openWakeWord, ~3% of a core) scores every block;
    - the voiceprint: talk clearly in someone else's voice isn't checked further,
      unless the small model half hears "Hey Jarvis";
    - Whisper writes the first words, and `called` looks for the name.

    After four misses in a row (a television, a meeting) only the owner's voice
    and what the small model half hears are checked, until the name is said or
    it's been quiet."""

    theirs = False          # the last one checked was somebody else
    yours = False           # the owner has just started talking over somebody else

    FIRST_WORDS = 2.2       # seconds of speech, if there's no pause sooner
    HALF_HEARD, HEARD = 0.06, 0.5
    TIRED, REST_SECONDS = 4, 60.0

    def __init__(self, called, scores, voice_id):
        self.called, self.scores, self.voice_id = called, scores, voice_id
        self.best, self.misses, self.missed_at = 0.0, 0, -1e9

    def begin(self) -> None:
        self.best = 0.0

    def hear(self, block: np.ndarray) -> None:
        self.best = max(self.best, self.scores(block))

    def missed(self) -> None:
        self.misses, self.missed_at = self.misses + 1, time.monotonic()

    def allow(self, audio: np.ndarray) -> bool:
        if self.best >= self.HEARD:
            return True
        if time.monotonic() - self.missed_at > self.REST_SECONDS:
            self.misses = 0
        if self.best >= self.HALF_HEARD or self.yours:
            return True
        tired = self.misses >= self.TIRED
        if self.voice_id is not None:
            try:
                who = self.voice_id.check(audio).who
                self.theirs = who == "not_you"
                return who == "you" or (who != "not_you" and not tired)
            except Exception:
                pass                # a doubt is worth a look
        return not tired

    def accept(self, text: str) -> bool:
        if self.called(text) is None:
            self.missed()
            return False
        self.misses = 0
        return True


class Ears:
    on_transcribing, _whispers = None, 0    # for one made without __init__ (tests)
    _sure: list = []                        # the last transcriptions, and whether Whisper was sure
    min_confidence = -0.9
    # core/parakeet.py, loaded by prepare(); None: Whisper alone, as before 31 Dec.
    parakeet = None
    # Its average log-probability: clear English never went under -0.14, with
    # noise 5 dB below the voice -0.21; spoken Hindi got -0.14 to -0.39.
    SECOND_LOOK = -0.2

    def __init__(self, cfg, speaker=None, mic: Mic | None = None):
        self.cfg = cfg
        self.speaker = speaker  # so we can ignore our own voice
        self.mode = cfg.get("wake_word.mode", "name")
        self.keyword = cfg.get("wake_word.keyword", "hey_jarvis")
        self.sensitivity = float(cfg.get("wake_word.sensitivity", 0.6))
        self.silence_seconds = float(cfg.get("voice.silence_seconds", 1.0))
        self.quick_silence = float(cfg.get("voice.quick_silence_seconds", 0.6))
        self.unfinished_silence = float(cfg.get("voice.unfinished_silence_seconds", 3.0))
        self.speculate_after = float(cfg.get("voice.speculate_after_seconds", 0.25))
        self.max_listen = float(cfg.get("voice.max_listen_seconds", 60))
        self.max_cut_in = float(cfg.get("voice.max_cut_in_seconds", 20))
        self.wait_for_speech = float(cfg.get("voice.wait_for_speech_seconds", 5))
        self.vad_threshold = float(cfg.get("voice.vad_threshold", 0.5))
        self.vad_keep = float(cfg.get("voice.vad_keep_threshold", 0.35))
        self.language = cfg.get("voice.language", "en")
        self.beam_size = int(cfg.get("voice.beam_size", 5))
        self.threads = int(cfg.get("voice.whisper_threads", 0) or 0)
        self.hint = str(cfg.get("voice.speech_hint", "") or "").strip()
        # The user's own places too: "Pune" came back "Kune", "Nagpur" "Nakura" (11 Dec).
        city = str(cfg.get("user.location", "") or "").split(",")[0].strip()
        vocab = [cfg.assistant_name, *(cfg.get("voice.vocabulary", []) or []),
                 city, *(cfg.get("user.places", []) or [])]
        self.hotwords = ", ".join(dict.fromkeys(str(v).strip() for v in vocab if v and str(v).strip()))

        from core.distance import without_filter
        self.mic = mic or Mic(speaker, unfiltered=lambda name: without_filter(cfg, name))
        # Called when the user starts speaking, and when they pause (probably
        # finished). jarvis.py warms the online voice and Gemini there: the
        # start gives them seconds of lead, the pause covers a long sentence.
        self.on_speech = None
        self.on_pause = None
        # Called with True when Whisper starts, False when it's done: the
        # monitor's window holds still meanwhile (skills/monitor.py's quiet).
        self.on_transcribing = None
        # The last listen(): speech_end (when the last word arrived),
        # heard (when its text was ready), both time.perf_counter(); and
        # whether the speculative guess was used.
        self.last_timing: dict = {}

        self._whisper = None
        self._whisper_lock = threading.Lock()
        self._oww_model = None
        self._vad: SileroStream | None = None
        self._vad_failed = False
        self.noise_floor = 0.006  # updated by calibrate()
        self._closing = threading.Event()

        # Interrupt by voice (core/echo.py): told what JARVIS plays (by the
        # Speaker) and fed every mic block (prepare()), it tells the user's
        # voice from JARVIS's own coming back through the speakers.
        # word_accept decides what a word check (a short voiced sound Silero
        # didn't confirm) must say to stop JARVIS; jarvis.py widens it to
        # yes/no while it asks a question.
        self.word_accept = is_stop_word
        self.saying = lambda: ""        # the sentences JARVIS is saying now (jarvis.py)
        self.word_log: deque = deque(maxlen=20)   # (time, text, sure, accepted) per word check
        # Know who's talking (Phase 8, core/speaker.py): jarvis.py sets
        # voice_id once the owner has enrolled. listen() keeps the audio it
        # heard, and take_voice() starts the check on it once Whisper is
        # done: run beside Whisper it cost Whisper 35-70 ms (15 Dec), while
        # after it, it fills the wait for Gemini, when the CPU is idle.
        # last_word_audio: what the last accepted word check heard.
        self.voice_id = None
        self.last_early = None
        self.last_audio: np.ndarray | None = None
        self.last_cut_in = False
        self.last_word_audio: np.ndarray | None = None
        self.cut_in_confirm = float(cfg.get("voice.cut_in_confirm_seconds", 0.7))
        self.guard = None
        if cfg.get("voice.barge_in", True):
            try:
                from core.echo import EchoGuard

                self.guard = EchoGuard(margin_db=float(cfg.get("voice.barge_in_margin_db", 12)),
                                       state_file=cfg.data_dir / "echo.json")
                if speaker is not None:
                    speaker.echo = self.guard
            except Exception as e:
                print(f"[ears] interrupt by voice unavailable ({e}).")
                self.guard = None

    # ------------------------------------------------------------------
    # Setup
    # ------------------------------------------------------------------
    def load_whisper(self):
        with self._whisper_lock:
            if self._whisper is None:
                from faster_whisper import WhisperModel

                size = self.cfg.get("voice.whisper_model", "base")
                print(f"[ears] loading whisper '{size}' (first run downloads it)...")
                self._whisper = WhisperModel(size, device="cpu", compute_type="int8",
                                             cpu_threads=self.threads)
                print("[ears] whisper ready.")
        return self._whisper

    def prepare(self) -> None:
        """Everything listening needs, done once at start-up so the first
        turn is as quick as the rest: the microphone (kept open from here
        on), the speech detector, the noise floor and Whisper, plus one
        throwaway transcription in the background, since the first one in
        a process is slower."""
        self.mic.start()
        self.speech_test()
        self.calibrate()
        self._start_guard()
        self.load_parakeet()

        def warm() -> None:
            try:
                model = self.load_whisper()     # beside Parakeet only a second opinion: nobody waits for it
                noise = np.random.default_rng(0).normal(0, 0.003, SAMPLE_RATE).astype("float32")
                segments, _ = model.transcribe(noise, language=self.language, beam_size=1,
                                               vad_filter=False, without_timestamps=True)
                list(segments)
            except Exception:
                pass

        if self.parakeet is None:
            self.load_whisper()
        threading.Thread(target=warm, daemon=True, name="whisper-warmup").start()

    def load_parakeet(self) -> None:
        """The first listener (voice.engine: parakeet), when its files are there."""
        from core import parakeet

        if self.parakeet is not None or str(self.cfg.get("voice.engine", "parakeet")) != "parakeet":
            return
        if not parakeet.ready(self.cfg):
            print("[ears] the new speech model isn't here yet (python jarvis.py --setup fetches it): Whisper for now.")
            return
        try:
            model = parakeet.Parakeet(self.cfg)
            model.hear(np.zeros(SAMPLE_RATE, dtype="float32"))      # the first one is slower
            self.parakeet = model
            print("[ears] speech to text: Parakeet, Whisper for what it isn't sure of.")
        except Exception as e:
            print(f"[ears] Parakeet unavailable ({e}): Whisper instead.")

    nearby = None                   # core/nearby.py: the places around home, set by jarvis.py

    def _local_names(self) -> list[str]:
        """Only for Parakeet: Whisper's list of names has to be short."""
        return self.nearby.names() if self.nearby is not None else []

    def _parakeet_hears(self, audio: np.ndarray) -> tuple[str, float | None] | None:
        """(words, score) or None when it isn't there, or has just failed."""
        if self.parakeet is None:
            return None
        try:
            with self._transcribing():
                text, score = self.parakeet.hear(audio, ", ".join([self.hotwords, *self._local_names()]))
            return collapse_repeats(text), score
        except Exception as e:
            print(f"[ears] Parakeet stopped working ({e}): Whisper from now on.")
            self.parakeet = None
            return None

    def _start_guard(self) -> None:
        """Feed the echo guard every mic block for the rest of the session:
        it keeps learning the room and JARVIS's own voice between turns and
        acts only while jarvis.py has it armed. Silero runs for it on the
        masked signal (JARVIS's echo taken out), and short voiced sounds get
        a word check here (_check_word). About 1.5 ms of work per 64 ms block
        on this laptop, on its own thread."""
        if self.guard is None:
            return
        try:
            self.guard.speech_prob = SileroStream()   # its own state, beside listen()'s
        except Exception:
            self.guard.speech_prob = None
        self.guard.on_check = self._check_word
        from core.echo import system_gain

        system_gain()                  # starts the volume reader: ready by the greeting

        def run() -> None:
            failed = False
            with self.mic.listening() as blocks:
                while not self._closing.is_set():
                    try:
                        at, block, _echo = blocks.get(timeout=0.5)
                    except queue.Empty:
                        continue
                    try:
                        self.guard.feed(at, block)
                    except Exception as e:
                        if not failed:
                            print(f"[ears] interrupt by voice stopped working ({e}).")
                        failed = True

        threading.Thread(target=run, daemon=True, name="echo-guard").start()

    def _check_word(self, audio: np.ndarray) -> None:
        """The guard heard a short voiced sound over JARVIS that Silero
        didn't call speech: a cough, or a quick "Stop." (Silero scored the
        user's own at 0.00). Whisper decides, on a thread of its own, while
        JARVIS carries on; the guard barges in only for what word_accept
        takes (a stop word) when Whisper is sure it heard words at all."""
        guard = self.guard

        def run() -> None:
            text, sure = "", False
            try:
                text, sure = self.transcribe_word(audio)
            except Exception:
                pass
            accepted = False
            if text and sure:
                try:
                    accepted = bool(self.word_accept(text)) and not self._own_word(text, audio)
                except Exception:
                    accepted = False
            log = getattr(self, "word_log", None)
            if log is not None:
                log.append((time.time(), text, sure, accepted))
            if accepted:
                self.last_word_audio = audio    # whose "Stop." / "Yes." was it?
            if guard is not None:
                guard.word_checked(text, accepted)

        threading.Thread(target=run, daemon=True, name="word-check").start()

    def _own_word(self, text: str, audio: np.ndarray) -> bool:
        """A stop word JARVIS is saying itself just now: the user's only if it sounds like them."""
        if not own_stop_word(text, self.saying()):
            return False
        if self.voice_id is None:
            return True
        odds = self.voice_id.check(audio, cut_in=True).odds
        return max(odds.values(), default=0.0) < 1.0

    @contextmanager
    def _transcribing(self):
        self._whispers += 1
        self._tell_transcribing(True)
        try:
            yield
        finally:
            self._whispers -= 1
            if self._whispers <= 0:     # a word check can overlap a request
                self._tell_transcribing(False)

    def _tell_transcribing(self, on: bool) -> None:
        try:
            if self.on_transcribing is not None:
                self.on_transcribing(on)
        except Exception as e:          # never at the cost of the words
            print(f"[ears] {e}")

    def transcribe_word(self, audio: np.ndarray) -> tuple[str, bool]:
        """A word check: Parakeet's words when it's sure, else Whisper's."""
        first = self._parakeet_hears(audio)
        if first is not None and first[0] and first[1] is not None and first[1] >= self.SECOND_LOOK:
            return first[0], True
        return self._whisper_word(audio)

    def _whisper_word(self, audio: np.ndarray) -> tuple[str, bool]:
        """A word check: (text, sure). No speech filter (Silero drops short
        words), no prompt or vocabulary (with a prompt of stop words, Whisper
        wrote "That's enough." for coughs and knocks), no random retries
        (temperature 0: same answer every time, and quicker). `sure`: Whisper
        thinks it heard speech and is confident in the words. On the 4 Dec
        recording the user's commands scored no-speech 0.14-0.28, average
        log-probability -0.6 to -1.1; noises 0.34-0.56 and -1.15 to -1.6."""
        model = self.load_whisper()
        with self._transcribing():
            segments, _info = model.transcribe(
                np.asarray(audio, dtype="float32"),
                language=self.language,
                beam_size=self.beam_size,
                temperature=0.0,
                vad_filter=False,
                without_timestamps=True,
                condition_on_previous_text=False,
            )
            segments = list(segments)
        text = collapse_repeats(" ".join(s.text.strip() for s in segments).strip())
        sure = bool(segments) and all(s.no_speech_prob <= 0.45 and s.avg_logprob >= -1.2
                                      for s in segments)
        return text, sure

    def _load_wake_model(self):
        if self._oww_model is not None:
            return self._oww_model
        from openwakeword.model import Model
        from openwakeword.utils import download_models

        try:
            # Best-effort — fetches missing files on a fresh install. If the
            # needed .onnx files are already cached (or the network/download
            # fails, e.g. a corporate proxy blocking github.com), skip it and
            # let Model() below use whatever's already on disk.
            download_models([self.keyword])
        except Exception:
            pass
        self._oww_model = Model(wakeword_models=[self.keyword], inference_framework="onnx")
        return self._oww_model

    def calibrate(self, seconds: float = 1.5) -> None:
        """Measure the room's background noise so we know what silence is.

        Uses the MEDIAN loudness of ~64 ms blocks, so a key press or a word
        during these seconds can't inflate it, and caps the result: one
        noisy second once set a threshold seven times too high, and every
        word after that counted as silence. Only the loudness fallback and
        voice barge-in use this; normal listening uses Silero (see
        SileroStream)."""
        try:
            self.mic.start()
            blocks = self.mic.record(seconds)
            if not blocks:
                raise RuntimeError("no audio from the microphone")
            rms = [float(np.sqrt(np.mean(b ** 2))) for b in blocks]
            self.noise_floor = float(min(max(0.004, np.median(rms) * 3.0), 0.03))
            print(f"[ears] noise floor set to {self.noise_floor:.4f}")
            if self.guard is not None:
                self.guard.learn_noise(blocks)
        except Exception as e:
            print(f"[ears] calibration skipped ({e}); using default threshold.")

    def speech_test(self):
        """The per-block 'is someone talking?' score used while recording:
        Silero's speech probability when it loads, otherwise True/False from
        loudness against the noise floor. speech_levels() says what counts."""
        if self._vad is None and not self._vad_failed:
            try:
                self._vad = SileroStream()
                print("[ears] speech detection: Silero VAD")
            except Exception as e:
                self._vad_failed = True
                print(f"[ears] Silero VAD unavailable ({e}); "
                      f"falling back to a loudness threshold.")
        if self._vad is not None:
            self._vad.reset()
            return self._vad
        floor = self.noise_floor
        return lambda block: float(np.sqrt(np.mean(block ** 2))) > floor

    def speech_levels(self) -> tuple[float, float]:
        """(start, keep): the speech_test() score that starts a recording,
        and the lower one that counts as still talking once it has started
        (voice.vad_keep_threshold; Silero's own rule is 0.15 below the
        start). The loudness fallback gives True/False, so 0.5 for both."""
        if self._vad is None:
            return 0.5, 0.5
        return self.vad_threshold, min(self.vad_threshold, self.vad_keep)

    def speech_detected(self, duration: float = 0.15, factor: float = 1.6) -> bool:
        """Quick peek: is someone talking right now? Used to let the user
        interrupt JARVIS mid-reply in wake-word/always mode. Not tuned
        against real playback echo yet — the mic may pick up JARVIS's own
        voice from the speakers and false-trigger; raise `factor` if so."""
        try:
            self.mic.start()
            return self.mic.level(duration) > self.noise_floor * factor
        except Exception:
            return False

    # ------------------------------------------------------------------
    # Wake word
    # ------------------------------------------------------------------
    def wait_for_wake(self) -> bool:
        """Push mode: block until ENTER. False on Ctrl-C."""
        if self.mode != "push":
            return True
        try:
            input("\n  [press ENTER to talk to Jarvis, Ctrl-C to quit] ")
            return True
        except (EOFError, KeyboardInterrupt):
            return False

    def called(self, text: str) -> str | None:
        """What was said to JARVIS after its name; None if it wasn't called."""
        from core.attention import called
        return called(text, self.cfg.assistant_name, self.spellings)

    def _from_name(self, text: str, gate, voices) -> str:
        """`text` from the name on, if somebody else's last words came before it:
        only when their voice and the owner's are both in the recording, or the
        small model clearly heard "Hey Jarvis"."""
        from core.attention import called_inside
        if self.called(text) is None and (gate.best >= gate.HEARD or (voices is not None and voices.mixed)):
            return called_inside(text, self.cfg.assistant_name, self.spellings) or text
        return text

    spellings: set = set()          # how Whisper writes the name when this user says it

    def wake_scores(self, block: np.ndarray) -> float:
        """The small wake model's score for "Hey Jarvis" so far (0 without it)."""
        if self._oww_failed:
            return 0.0
        try:
            model = self._load_wake_model()
            pcm = (np.clip(np.ravel(block), -1.0, 1.0) * 32767).astype(np.int16)
            self._oww_pending = np.concatenate([self._oww_pending, pcm])
            best = 0.0
            while len(self._oww_pending) >= 1280:       # 80 ms at a time
                piece, self._oww_pending = self._oww_pending[:1280], self._oww_pending[1280:]
                best = max(best, max(model.predict(piece).values(), default=0.0))
            return float(best)
        except Exception as e:
            print(f"[ears] the small wake model isn't available ({e}); the name still works.")
            self._oww_failed = True
            return 0.0

    _oww_failed, _oww_pending = False, np.zeros(0, dtype=np.int16)
    _gate = None

    def wait_for_name(self, give_up=None) -> str | None:
        """Standing by: wait until JARVIS is called. Returns what was said after
        the name in the same breath ('' for the name alone, or when `give_up()`
        says so: a key, something to announce); None on Ctrl-C.

        Nothing leaves this computer, and what wasn't for JARVIS isn't kept."""
        if self.mode == "push":
            return "" if self.wait_for_wake() else None
        if self.mode == "always":
            return ""
        if self._gate is None:
            self._gate = NameGate(self.called, lambda block: self.wake_scores(block), None)
        self._gate.voice_id = self.voice_id
        try:
            since = None
            while not self._closing.is_set():
                text = self.listen(wait=600, give_up=give_up, gate=self._gate, since=since)
                since = None
                if text is None:
                    since = self._let_them_finish(give_up)
                    if since is False:
                        return ""
                elif text:
                    after = self.called(text)
                    if after is None and len(text.split()) > 2:
                        return text     # called, but the name came out misspelt this time
                    return after or ""
                elif self.last_timing.get("gave_up"):
                    return ""
            return None
        except KeyboardInterrupt:
            return None

    def _let_them_finish(self, give_up=None, pause: float = 0.4, longest: float = 30.0):
        """What's being said isn't for JARVIS: wait for a pause in it, so it's
        checked once, not all the way through. If the small model hears "Hey
        Jarvis" in the middle, or the owner starts talking over them (their
        voiceprint, on the last second: 0.4 to 0.8 then, under 0.3 before, 29
        Dec), returns when to listen from; False when `give_up()` said so,
        else None."""
        voice = self.voice_id.follower() if hasattr(self.voice_id, "follower") else None
        last, since_look, others = np.zeros(0, np.float32), 0.0, self._gate.theirs
        self._gate.yours = self._gate.theirs = False
        test, (_start, keep) = self.speech_test(), self.speech_levels()
        room, quiet, gone = self.mic.room(), 0.0, 0.0
        with self.mic.listening() as blocks:
            while quiet < pause and gone < longest and not self._closing.is_set():
                if give_up is not None and give_up():
                    return False
                try:
                    at, block, echo = blocks.get(timeout=0.5)
                except queue.Empty:
                    continue
                gone += self.mic.block / SAMPLE_RATE
                loud = float(np.sqrt(np.mean(np.square(block))))
                talking = (not echo and float(test(block)) >= keep
                           and (room < NOISY_ROOM or loud >= room * STANDS_OUT))
                quiet = 0.0 if talking else quiet + self.mic.block / SAMPLE_RATE
                if not echo and self.wake_scores(block) >= NameGate.HEARD:
                    return at - 1.6         # "Hey Jarvis" takes about a second
                if voice is not None and not echo:
                    last = np.concatenate([last, np.ravel(block)])[-SAMPLE_RATE:]
                    since_look += self.mic.block / SAMPLE_RATE
                    if talking and since_look >= 0.3 and len(last) == SAMPLE_RATE:
                        since_look, score = 0.0, voice.score(last)
                        if score is not None and score < 0.3:
                            others = True
                        elif score is not None and score >= voice.accept and others:
                            self._gate.yours = True
                            return at - 1.3
        return None

    # ------------------------------------------------------------------
    # Recording + transcription
    # ------------------------------------------------------------------
    def transcribe(self, audio: np.ndarray) -> str:
        """Speech to text, on this computer: Parakeet, and Whisper too when it
        isn't sure (spoken Hindi, which Whisper puts into English). Two that
        heard much the same: the better listener's words. Two that didn't:
        Whisper's if it is sure, else neither was, and JARVIS asks again."""
        text = self._best_hearing(audio)
        return self.nearby.settle(text) if text and self.nearby is not None else text

    def _best_hearing(self, audio: np.ndarray) -> str:
        first = self._parakeet_hears(audio)
        if first is None:
            return self._whisper_hears(audio)[0]
        text, score = first
        self._score = score
        if not text or gibberish(text):
            return ""
        if score is None or score >= self.SECOND_LOOK:
            self._keep_sure(text, True)
            return text
        second, logprob = self._whisper_hears(audio)
        # An unclear "Hey Jarvis": often one of them writes the name, the other
        # "Hey Zaravis" or "He is Arvis" (2 to 3 calls in 24 were missed, 31 Dec).
        after = self.called(text)
        if after == "":
            self._keep_sure(text, True)
            return text
        if self.called(second) is not None and logprob is not None and logprob >= self.min_confidence:
            self._keep_sure(second, True)
            return second
        a, b = set(_plain_words(text)), set(_plain_words(second))
        if a and b and len(a & b) >= 0.5 * min(len(a), len(b)):
            self._keep_sure(text, True)
            return text
        if second and logprob is not None and logprob >= self.min_confidence:
            if after:                   # only the first one caught the name
                second = f"{self.cfg.assistant_name}, {second}"
                self._keep_sure(second, True)
            return second
        if not second and len(text.split()) <= 2:
            return ""                   # a faint "Mm-hmm." that Whisper calls silence
        self._keep_sure(text, False)
        return text

    def first_words(self, audio: np.ndarray) -> str:
        """Standing by: the first words, for the name in them. Parakeet didn't
        write it and wasn't sure, or made nothing out: Whisper has a look too
        (in a crowd Parakeet alone caught 43 calls of 48, Whisper 47, this 48).
        When it was sure, that stands: Whisper makes "Hey Jarvis" of a "Hey
        Travis" that Parakeet gets right at -0.02 to -0.16; real calls it
        missed were at -0.2 or empty (31 Dec)."""
        self._whisper_looked = (None, "")
        text = self.transcribe(audio)
        (looked, second), self._whisper_looked = self._whisper_looked, (None, "")
        if self.parakeet is None or self.called(text) is not None or (text and (self._score or 0) >= self.NAME_LOOK):
            return text
        if looked is not audio:
            second = self._whisper_hears(audio)[0]
        return second if self.called(second) is not None else text

    NAME_LOOK, _score = -0.17, None         # Parakeet's last score
    _whisper_looked: tuple = (None, "")     # the last recording Whisper heard, and its words

    def _whisper_hears(self, audio: np.ndarray) -> tuple[str, float | None]:
        """Whisper's words and its confidence in them.

        Whisper always works on a 30-second window, so every utterance
        costs about the same however short: on this laptop ~1 s with
        'base', ~3 s with 'small'. Beam search, the vocabulary (the
        assistant's name plus voice.vocabulary) and voice.speech_hint keep
        it accurate: on noisy technical requests the hint brought base's
        word errors from 14% down to small's 9%. No timestamps: not needed,
        and fewer tokens to decode."""
        model = self.load_whisper()
        with self._transcribing():
            segments, _info = model.transcribe(
                audio,
                language=self.language,
                beam_size=self.beam_size,
                vad_filter=True,
                without_timestamps=True,
                # Once. By default unclear speech is decoded up to five more times
                # at random temperatures: 2.5 s for 0.8, and the same words (28 Dec).
                temperature=0.0,
                condition_on_previous_text=False,
                initial_prompt=self.hint or None,
                hotwords=self.hotwords or None,
            )
            segments = list(segments)
        text = collapse_repeats(" ".join(s.text.strip() for s in segments).strip())
        logprob = float(np.mean([s.avg_logprob for s in segments])) if segments else None
        self._whisper_looked = (audio, text)
        if segments:
            self._note_sure(text, logprob)
        if echoes_prompt(text, f"{self.hotwords}. {self.hint}") or gibberish(text):
            return "", None
        return text, logprob

    def _note_sure(self, text: str, logprob: float) -> None:
        """Whisper's confidence in a transcription. On noisy test speech (29 Dec)
        nearly everything under -0.9 was words nobody had said (a car or a crowd
        as loud as the speaker), and most above -0.88 was right."""
        self._keep_sure(text, logprob >= self.min_confidence)

    def _keep_sure(self, text: str, sure: bool) -> None:
        self._sure = ([*self._sure, (text, sure)])[-6:]

    def _was_sure(self, text: str) -> bool:
        return next((sure for t, sure in reversed(self._sure) if t == text), True)

    def listen(self, lead_in: np.ndarray | None = None, since: float | None = None,
               give_up=None, wait: float | None = None, gate: "NameGate | None" = None) -> str | None:
        """Record one utterance and return the text ('' if nothing was said).

        `give_up()`, checked while nobody has started talking, ends listening
        at once with '' (a yes/no question: the echo guard's word check
        caught a short "Yes." that Silero never called speech), or because
        JARVIS has something to say (last_timing["gave_up"]).

        `wait`: how long nobody may speak (default voice.wait_for_speech_seconds;
        an open conversation waits minutes). With `gate`, only a request that
        starts with the name is recorded: its first words are checked as soon as
        there are some, and None comes back when they weren't for JARVIS.

        With `lead_in` (the user cut in: EchoGuard.capture()'s audio from
        just before they started) the recording is already under way: it
        starts with that audio and carries on with every block after
        `since`, JARVIS's echo tags ignored, since JARVIS has gone quiet.
        Speech must follow within voice.cut_in_confirm_seconds or it stops
        there; last_timing["confirmed"] says which (Endpointer.prime).

        Transcription starts speculatively once you've been quiet for
        voice.speculate_after_seconds. Talk again and that guess is dropped
        (a new one starts at your next pause); stay quiet and its text is
        used instead of a full transcription after the pause.

        The guess also decides when you've finished. After
        voice.silence_seconds of quiet, listening ends as soon as the guess
        is ready, if it sounds finished; a short, plainly complete request
        (clearly_finished) needs only voice.quick_silence_seconds. If it
        sounds unfinished
        (sounds_unfinished: "...with the...", "Can you do one thing?", a
        trailing "um"), listening waits up to
        voice.unfinished_silence_seconds for you to go on. A finished
        request waits no longer than before: its text was needed at that
        point anyway. One recording lasts at most voice.max_listen_seconds."""
        self.last_timing = {}
        self.last_audio, self.last_cut_in = None, False
        self.mic.start()
        speculating = self.speculate_after > 0
        patient = max(self.silence_seconds, self.unfinished_silence) if speculating \
            else self.silence_seconds
        test = self.speech_test()
        start_level, keep_level = self.speech_levels()
        cut_in = lead_in is not None and len(lead_in) > 0
        limit = min(self.max_cut_in, self.max_listen) if cut_in else self.max_listen
        ep = Endpointer(test, self.mic.block / SAMPLE_RATE, patient,
                        self.wait_for_speech if wait is None else wait, limit,
                        start_level=start_level, keep_level=keep_level,
                        room=getattr(self.mic, "room", None))
        guess: _Guess | None = None
        speech_end = None
        stop_words = None  # "Okay, wait.", heard before a faint voice that went on
        held = False       # the last pause ran long: what came before sounded unfinished
        if cut_in:
            ep.prime(lead_in, self.mic.block, confirm_seconds=self.cut_in_confirm)
            speech_end = time.perf_counter()
            self._notify(self.on_speech)
        # Wall-clock backstop in case the device stops delivering audio.
        patience = self.wait_for_speech if wait is None else wait
        deadline = time.perf_counter() + patience + limit + 3
        gave_up, passed, called = False, gate is None, None
        # Somebody else in the room: whose voice this is, checked as it goes on.
        # Not after a cut-in: JARVIS's own voice may be in the first of it.
        voices = (getattr(self.voice_id, "follower", lambda: None)()
                  if not cut_in and self.cfg.get("speaker.only_owner", True) else None)
        look, theirs, left = None, None, None
        early = _early(None if cut_in else self.voice_id)
        self.last_early = None
        if gate is not None:
            gate.begin()
        source = self.mic.listening(PREROLL_SECONDS) if since is None else self.mic.listening(since=since)
        echo_blocks = 0
        with source as blocks:
            while time.perf_counter() < deadline:
                if give_up is not None and not ep.started and give_up():
                    gave_up = True
                    break
                try:
                    at, block, echo = blocks.get(timeout=0.5)
                except queue.Empty:
                    continue
                if echo and not cut_in:
                    echo_blocks += 1
                    continue
                before, was_started = ep.last_speech, ep.started
                stop = ep.feed(block)
                if ep.last_speech != before:
                    speech_end, held = at, False      # you went on: a new pause to judge
                if gate is not None and not passed:
                    gate.hear(block)
                if ep.started and not was_started and passed:
                    self._notify(self.on_speech)
                if voices is not None and ep.started:
                    look = self._follow(voices, look, ep)
                    early.look(ep.hits * ep.block_seconds, lambda: self._yours(ep.audio(), voices))
                if ep.started and not passed:
                    # The first words: at the first pause, or after a while.
                    # Yours only, when you started over somebody else.
                    began, gone = voices.mine() if voices is not None else (0.0, None)
                    if guess is None and (ep.quiet >= self.speculate_after or left_at(voices) is not None
                                          or (len(ep.chunks) * ep.block_seconds - began >= 1.6 if began
                                              else ep.length >= gate.FIRST_WORDS)):
                        first = ep.audio()[int(max(0.0, began - 0.1) * SAMPLE_RATE):
                                           None if gone is None else int((gone + 0.1) * SAMPLE_RATE)]
                        if not gate.allow(first):
                            return None
                        guess = _Guess(ep.last_speech, self.first_words, first)
                    if guess is not None and (not guess.running or stop):
                        first_words = self._from_name(guess.result() or "", gate, voices)
                        if not gate.accept(first_words):
                            return None
                        passed, called = True, first_words
                        if left_at(voices) is not None:
                            left, theirs = left_at(voices), guess      # that was all of it
                        self._notify(self.on_speech)
                    elif not stop:
                        continue
                if voices is not None and ep.started:
                    if voices.left_at != left:              # you've stopped, and they go on; or you're back
                        left, theirs = voices.left_at, None
                    if left is not None and theirs is None:
                        theirs = _Guess(-1, self.transcribe, self._yours(ep.audio(), voices))
                    if theirs is not None and not theirs.running:
                        words = theirs.result(0) or ""
                        if (len(ep.chunks) * ep.block_seconds - left >= self.unfinished_silence
                                or not sounds_unfinished(words)):
                            break
                if stop:
                    if ep.length >= limit and max(ep.quiet, ep.since_loud) < ep.silence_seconds:
                        print(f"[ears] stopped at the {limit:.0f}-second limit for one request "
                              f"(voice.max_{'cut_in' if cut_in else 'listen'}_seconds)")
                    break
                if (ep.started and ep.quiet >= min(self.quick_silence, self.silence_seconds)
                        and guess is not None and guess.key == ep.last_speech
                        and not guess.running):
                    so_far = guess.result(0) or ""
                    if ep.quiet >= self.silence_seconds:
                        if not sounds_unfinished(so_far):
                            break
                        held = True
                    elif clearly_finished(so_far):
                        break
                if (cut_in and speculating and ep.confirmed and ep.since_loud >= self.speculate_after
                        and ep.quiet < self.speculate_after):
                    # The user has stopped and something faint goes on: is it a "wait"?
                    if guess is None or (guess.key < ep.last_loud and not guess.running):
                        guess = _Guess(ep.last_speech, self.transcribe, ep.audio())
                if (cut_in and guess is not None and guess.key >= ep.last_loud and not guess.running
                        and ep.since_loud >= self.silence_seconds
                        and is_stop_request(guess.result(0) or "")):
                    stop_words = guess.result(0)
                    break
                if (speculating and ep.started
                        and ep.quiet >= self.speculate_after
                        and (guess is None or (guess.key != ep.last_speech
                                               and not guess.running))):
                    self._notify(self.on_pause)
                    guess = _Guess(ep.last_speech, self.transcribe, ep.audio())

        ended = time.perf_counter()
        audio = ep.audio()
        if voices is not None and audio is not None and (voices.began_at or left is not None):
            audio = self._yours(audio, voices)
            if left is None:
                guess = None                    # it was made with their words in it
        if audio is not None and len(audio) >= SAMPLE_RATE * 0.3:
            self.last_audio, self.last_cut_in = audio, cut_in     # for take_voice()
            self.last_early = early
        if audio is None or len(audio) < SAMPLE_RATE * 0.3:
            # What it did hear, for data/confirmations.log when an answer is lost.
            self.last_timing = {"confirmed": ep.confirmed, "best": round(ep.best, 2),
                                "speech_blocks": ep.hits, "echo_blocks": echo_blocks,
                                "started": ep.started, "gave_up": gave_up}
            return ""
        text = stop_words if theirs is None else theirs.result()
        if text is None and guess is not None and guess.key == ep.last_speech:
            text = guess.result()
        guessed = text is not None
        if text is None:
            text = self.transcribe(audio)
        text = text or called or ""     # the name was heard: that much is certain
        if gate is not None:
            text = self._from_name(text, gate, voices)
        self.last_timing = {"speech_end": speech_end, "heard": time.perf_counter(),
                            "guessed": guessed, "held": held,
                            "transcribing": time.perf_counter() - ended,
                            "seconds": len(audio) / SAMPLE_RATE, "confirmed": ep.confirmed,
                            "sure": self._was_sure(text), "gave_up": False}
        return text

    def _follow(self, voices, look, ep):
        """The latest piece of the recording to `voices`, one at a time, on a
        thread: a check takes ~25 ms and the loop never waits for it."""
        if look is not None and look.is_alive():
            return look
        have, block = len(ep.chunks) * ep.block_seconds, ep.block_seconds
        if have < voices.WINDOW + 0.2 or have - voices.WINDOW < voices.looked + voices.STEP - 0.01:
            return look
        n = int(round(voices.WINDOW / block))
        piece = np.concatenate(ep.chunks[-n:]).ravel()
        look = threading.Thread(target=voices.look, args=(piece, have - voices.WINDOW), daemon=True, name="whose-voice")
        look.start()
        return look

    @staticmethod
    def _yours(audio: np.ndarray, voices) -> np.ndarray:
        """The recording without what somebody else said before and after you."""
        end = None if voices.left_at is None else int((voices.left_at + 0.1) * SAMPLE_RATE)
        return audio[int(voices.began_at * SAMPLE_RATE):end]

    def take_voice(self, judge: bool = True) -> dict | None:
        """Who said what the last listen() heard: {"early": a Verdict of "you"
        reached while they were still talking (or None), "verdict": a Future of
        a speaker.Verdict (None with judge=False: an answer, judged later
        with its request), "audio", "cut_in"}. Handed over once (None
        without voice ID or audio), so a later request can't pick up a
        stale one. The check starts here, after Whisper (see __init__)."""
        audio, self.last_audio = self.last_audio, None
        early, self.last_early = self.last_early, None
        if audio is None or self.voice_id is None:
            return None
        more = {"cut_in": True} if self.last_cut_in else {}
        return {"verdict": self.voice_id.submit(audio, **more) if judge else None,
                "audio": audio, "cut_in": self.last_cut_in,
                "early": early.verdict() if early is not None else None}

    def word_voice(self, judge: bool = True) -> dict | None:
        """The same for a request or answer the word check heard (a quick
        "Stop." or "Yes." over JARVIS): its short audio."""
        audio, self.last_word_audio = self.last_word_audio, None
        if audio is None or self.voice_id is None:
            return None
        return {"verdict": self.voice_id.submit(audio, cut_in=True) if judge else None,
                "audio": audio, "cut_in": True}

    @staticmethod
    def _notify(callback) -> None:
        if callback is not None:
            try:
                callback()
            except Exception:
                pass            # a warm-up problem must never stop listening

    def close(self):
        self._closing.set()
        if self.guard is not None:
            self.guard.save()           # this session's echo, a head start for the next
        self.mic.close()
        self._oww_model = None
