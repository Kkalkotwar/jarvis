"""Is JARVIS being spoken to? (29 Dec 2026)

A conversation used to need ENTER, and ended after five quiet seconds. Now the
name opens it and it stays open for minutes, so this decides what counts:

- `called(text, name)`: did they say the name first ("Jarvis, open Chrome.")?
  Whisper spells it as it hears it (an Indian "Jarvis" can come out as "Jarwis"
  or "Jarves"), so near spellings count, and the ones the user taught it
  (`--teach-name`, data/name_spellings.json).
- `Attention`: how long the conversation has left, and for each thing heard in
  it: answer, ignore, ask again, or pause.

No audio, no model, no clock of its own: times are passed in.
"""
from __future__ import annotations

import difflib
import json
import re
from dataclasses import dataclass

# What people (and Whisper: "He Jarvis", "He's Jarvis") put before the name.
_BEFORE = {"hey", "hi", "hello", "hay", "he", "he's", "a", "ay", "ok", "okay", "oh", "yo", "so", "and",
           "yes", "yeah", "um", "uh", "dear", "good", "morning", "evening", "afternoon", "night"}
# "Jarvis" the ways it gets written: Jarvis, Jaarvis, Jarwis, Jervis, Jarves, Garvis, Jharvis, Javis.
_JARVIS = re.compile(r"(?:j|g|dj|jh|zh?)[aeou]+r+h?[vwbf]+h?[aeiouy]+(?:s|z|ss|sh|se|ce|st)|ja+[vw]is")
_NOT_IT = {"gives", "jars", "journeys", "service", "services", "harvest", "george's"}

_TIME = (r"(?:for |just )*(?:(?:a|an|one|two|three|four|five|ten|fifteen|twenty|thirty|\d+|some|a few|a couple of) )?"
         r"(?:minutes?|moments?|seconds?|secs?|mins?|bit|while|hours?)")
_BACK = rf"(?:(?:i'll|i will) be (?:right |just )?back|be right back)(?: soon| shortly| in {_TIME})?"
_PAUSE = re.compile(r"(?:(?:please|just|ok|okay|so|and|wait) )*(?:(?:hold on|hang on|give me|one|just|stop listening|"
                    r"don't listen|do not listen|go to sleep|be quiet|mute|pause)"
                    rf"(?: {_TIME})?|wait {_TIME}|{_BACK})(?: please)?(?: {_BACK})?")
_NEEDS_TIME = re.compile(r"(?:give me|one|just)$")       # "One." or "Give me." alone is no pause


_ASKING = re.compile(r"\?$|\b(?:tell me|do one thing|show me|can you|could you|will you)\b|^(?:\W*(?:ok|okay|so|and|now|please|then)\b\W*)*"
                     r"(?:open|close|play|set|turn|read|check|find|search|remind|what|when|where|which|how|why|is there|are there)\b", re.I)


def _words(text: str) -> list[str]:
    return re.sub(r"[^\w\s']", " ", text.lower().replace("’", "'")).split()


def _is_name(word: str, name: str, spellings) -> bool:
    word = re.sub(r"'s?$", "", word)
    if word == name or word in spellings:
        return True
    if word in _NOT_IT or len(word) < 4:
        return False
    if name == "jarvis":
        return bool(_JARVIS.fullmatch(word))
    return len(name) >= 5 and difflib.SequenceMatcher(None, word, name).ratio() >= 0.83


def called(text: str, name: str, spellings=()) -> str | None:
    """The words after the name if `text` starts with it (give or take "hey",
    "okay"), '' for the name alone; None when it isn't being called."""
    name = name.lower()
    tokens = [(m.group(), m.end()) for m in re.finditer(r"[\w']+", text.replace("’", "'"))]
    end, i, before = None, 0, 0
    while i < len(tokens):
        word = tokens[i][0].lower()
        if _is_name(word, name, spellings):
            end = tokens[i][1]
        elif (i + 1 < len(tokens) and len(word) <= 4
              and _is_name(word + tokens[i + 1][0].lower(), name, spellings)):
            i += 1                          # "Jar vis"
            end = tokens[i][1]
        elif end is None and word in _BEFORE and before < 3:
            before += 1
        else:
            break
        i += 1
    if end is None:
        return None
    return re.sub(r"^[\s,.!?;:'\-–—]+", "", text.replace("’", "'")[end:]).strip()


def called_inside(text: str, name: str, spellings=()) -> str | None:
    """`text` from the name on, when the name opens a later part of it ("Harvest
    festival. Jarvis, ..."): somebody else's last words, then the user's."""
    for m in re.finditer(r"[.,!?;:]\s+", text):
        if called(text[m.end():], name, spellings) is not None:
            return text[m.end():]
    return None


def load_spellings(path) -> set[str]:
    try:
        return {str(w).lower() for w in json.loads(path.read_text(encoding="utf-8"))}
    except (OSError, ValueError):
        return set()


def new_spelling(text: str, name: str, spellings=()) -> str | None:
    """What Whisper wrote when the user said only the name, if it's a word JARVIS
    doesn't take for its name yet (one or two words, nothing everyday)."""
    words = [w for w in _words(text) if w not in _BEFORE]
    if len(words) != 1 or len(words[0]) < 4 or called(text, name, spellings) is not None:
        return None
    return None if words[0] in _NOT_IT | {"thank", "thanks", "bye", "please", "yeah", "what"} else words[0]


@dataclass
class Decision:
    action: str             # answer | ignore | again | pause
    text: str               # the request, without the name
    aside: bool = False     # perhaps said to somebody else: the model decides, in the same request


ASK_AGAIN_EVERY = 120       # seconds between two "I didn't catch that", unless it's called by name


class Attention:
    def __init__(self, cfg, voiceprint: bool = False, spellings=()):
        self.name = str(cfg.assistant_name).lower()
        self.voiceprint = voiceprint            # the owner has enrolled: `who` means something
        self.spellings = set(spellings)
        self.stay = 60 * float(cfg.get("voice.conversation_minutes", 5))
        self.fresh = float(cfg.get("voice.reply_window_seconds", 15))
        self._last = self._reply = -1e9
        self._asked_again = False
        self._asked_at = -1e9               # when it last asked to hear something again

    def open(self, now: float) -> None:
        self._last = self._reply = now
        self._asked_again = False

    def active(self, now: float) -> None:
        self._last = max(self._last, now)

    def replied(self, now: float) -> None:
        """JARVIS has just finished speaking: what comes next is likely for it."""
        self._reply = now
        self.active(now)

    def left(self, now: float) -> float:
        return max(0.0, self._last + self.stay - now)

    def decide(self, text: str, who: str, sure: bool, now: float, guest: bool = False) -> Decision:
        """`who`: a speaker.Verdict's (you / not_you / unsure / off); `sure`: whether
        Whisper was confident of the words; `guest`: JARVIS has just answered one
        (core/guests.py), so what somebody else says next is for it too."""
        rest = called(text, self.name, self.spellings)
        named = rest is not None
        words = rest if named else text
        plain = " ".join(w for w in _words(words) if not _is_name(w, self.name, self.spellings))
        fresh = now - self._reply <= self.fresh
        if not named and ((who == "not_you" and not guest) or (who != "you" and not fresh)):
            return Decision("ignore", words)
        if _PAUSE.fullmatch(plain) and not _NEEDS_TIME.search(plain):
            return Decision("pause", words)
        if now - self._asked_at > ASK_AGAIN_EVERY:
            self._asked_again = False
        if not sure and not self._asked_again:
            if not named and now - self._asked_at < ASK_AGAIN_EVERY:
                # Eight times in half an hour, mostly for talk beside it (30 Dec):
                # the model sees the words and may stay quiet.
                self.active(now)
                return Decision("answer", words, aside=True)
            self._asked_again, self._asked_at = True, now
            return Decision("again", words)
        self._asked_again = not sure and self._asked_again
        self.active(now)
        # The owner asking for something is asking JARVIS (31 Dec: "Okay, do one
        # thing, or tell me." was let go as said to somebody else).
        asking = who == "you" and bool(_ASKING.search(words.strip()))
        return Decision("answer", words, aside=not named and not fresh and not asking)
