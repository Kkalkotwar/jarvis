"""Who is being spoken to, and what to call them (30 Dec, the user: "if it's a
male voice say sir, if it's female say ma'am"). JARVIS called everybody Sir.

What's known beats what's heard: what they asked to be called, then who they
are to the owner (a wife, a brother), and only then how the voice sounds. A voice
in between gets no title at all, rather than a wrong one.

No model, no network: a few milliseconds of NumPy on a request that isn't the
owner's.
"""
from __future__ import annotations

import functools
import re
from pathlib import Path
from typing import NamedTuple

import numpy as np

SIR, MAAM = "Sir", "Ma'am"
DEVANAGARI = {"sir": "सर", "ma'am": "मैम", "boss": "बॉस"}

class Speaking(NamedTuple):
    """Somebody other than the owner. `trusted`: they have the owner's access."""
    name: str = ""
    title: str = ""
    trusted: bool = False
    relation: str = ""


_WOMAN = re.compile(r"\b(?:wife|mother|mom|mum|mummy|sister|daughter|aunt|auntie|niece|girlfriend|fianc[eé]e|"
                    r"grandmother|grandma|granddaughter|\w+-in-law's wife)\b", re.I)
_MAN = re.compile(r"\b(?:husband|father|dad|daddy|papa|brother|son|uncle|nephew|boyfriend|fianc[eé]|"
                  r"grandfather|grandpa|grandson)\b", re.I)


def title_of(card: dict | None) -> str:
    """From what the card says: their own wish first, then the relation."""
    if not card:
        return ""
    if card.get("title"):
        return card["title"]
    relation = str(card.get("relation") or "")
    if _WOMAN.search(relation):
        return MAAM
    return SIR if _MAN.search(relation) else ""


_MAAM_WORD = r"(?:ma'?am|mam|madam|madame|miss|मैम|मैडम)"
_SIR_WORD = r"(?:sir|सर)"
_CALL = r"\b(?:call|address) me(?: as)? (?:a )?"
_SAID = (
    (MAAM, re.compile(rf"{_CALL}{_MAAM_WORD}\b|\bnot (?:a )?{_SIR_WORD}\W+(?:\w+\W+){{0,3}}?{_MAAM_WORD}\b|"
                      r"\bi(?:'?m| am) (?:a |not a man\W+)?(?:woman|lady|girl|female)\b|"
                      rf"{_MAAM_WORD} (?:बोलो|बुलाओ|कहो|बोलिए|कहिए)", re.I)),
    (SIR, re.compile(rf"{_CALL}{_SIR_WORD}\b|\bnot (?:a )?{_MAAM_WORD}\W+(?:\w+\W+){{0,3}}?{_SIR_WORD}\b|"
                     r"\bi(?:'?m| am) (?:a |not a woman\W+)?(?:man|boy|guy|male)\b(?! of)|"
                     rf"{_SIR_WORD} (?:बोलो|बुलाओ|कहो|बोलिए|कहिए)", re.I)),
)


def title_said(text: str) -> str:
    """"Call me ma'am", "I'm not sir, I'm madam", or ""."""
    text = (text or "").replace("’", "'")
    if re.search(r"\b(?:don'?t|do not|stop|never) (?:call|address)", text, re.I) and not re.search(
            r"\b(?:but|instead|rather|call me)\b.*", re.sub(r"^.*?(?:don'?t|do not|stop|never) (?:call|address)\w* me \w+", "", text, flags=re.I), re.I):
        return ""
    for title, words in _SAID:
        if words.search(text):
            return title
    return ""


def title_for(text: str, name: str) -> str:
    """What the owner says somebody is to be called: "answer Priya with ma'am",
    "call Priya madam"; else ""."""
    text, name = (text or "").replace("\u2019", "'"), re.escape(name.split(" ")[0]) if name else ""
    if not name or not re.search(rf"\b{name}\b(?!'s)", text, re.I) or re.search(r"\b(?:don'?t|do not|never|stop)\b", text, re.I):
        return ""
    if not re.search(r"\b(?:call|address|say|saying|reply|replying|answer|answering|refer|use|greet)\b", text, re.I):
        return ""
    said = [t for t, word in ((MAAM, _MAAM_WORD), (SIR, _SIR_WORD)) if re.search(rf"(?<!\w){word}(?!\w)", text, re.I)]
    return said[0] if len(said) == 1 else ""


# A title used to speak to somebody ("Right away, Sir."), never one talked about
# ("I'll call her ma'am", "Sir Isaac Newton", "Madam Tussauds").
_TO_THEM = (r"(?:(?P<open>(?:^|[.!?\u0964]\s+|\n\s*))|(?P<after>[,;\u2014\u2013]\s*|\b(?:hello|hi|hey|yes|no|right|thanks|thank you|okay|ok|sorry|"
            r"welcome|understood|certainly|sure|of course|good (?:morning|afternoon|evening|night))\s+))"
            r"(?P<title>{words})(?(open)(?=\s*[,\u2014\u2013])|(?=\s*(?:[,.!?;:\u2014\u2013\u2026\u0964\n]|-\s|$)))")
_WRONG = {"sir": re.compile(_TO_THEM.format(words="ma['\u2019]?am|madam|mam|\u092e\u0948\u092e|\u092e\u0948\u0921\u092e"), re.I),
          "ma'am": re.compile(_TO_THEM.format(words="sir|\u0938\u0930"), re.I)}


def right_title(text: str, title: str) -> str:
    """A reply with the title of whoever is being spoken to. The voice says who
    that is; the model went by what was talked about, and called the owner
    "ma'am" for ten replies after one about his wife (1 Jan)."""
    wrong = _WRONG.get((title or "").lower())
    if wrong is None or not text:
        return text

    def put(m: re.Match) -> str:
        own = DEVANAGARI[title.lower()] if ord(m["title"][0]) > 0x900 else title
        return (m["open"] or m["after"] or "") + own
    return wrong.sub(put, text)


# The end of a piece that may turn out to be a title, or is one whose next
# character isn't here yet.
_HOLD = re.compile(r"(?<![\w'\u2019])(?:m(?:a(?:d(?:a(?:m\s?-?)?)?|['\u2019]?(?:a(?:m\s?-?)?)?|m\s?-?)?)?|s(?:i(?:r\s?-?)?)?|"
                   r"\u092e\S{0,3}|\u0938\u0930?)$", re.I)


class Titles:
    """right_title() for a reply that arrives in pieces: feed() passes it on at
    once, all but a last word that may be a title."""

    def __init__(self, title: str, emit):
        self.title, self.emit = title, emit
        self._held, self._before = "", ""       # not passed on yet; the last of what was
        self._on = (title or "").lower() in _WRONG

    def feed(self, text: str) -> None:
        if not self._on:
            self.emit(text)
            return
        text, self._held = self._held + text, ""
        if m := _HOLD.search(text):
            text, self._held = text[:m.start()], text[m.start():]
        self._pass(text)

    def flush(self) -> None:
        text, self._held = self._held, ""
        self._pass(text)

    def _pass(self, text: str) -> None:
        if text:
            text = right_title(self._before + text, self.title)[len(self._before):]
            whole = self._before + text
            self._before = whole if len(whole) <= 40 else "\0" + whole[-39:]     # \0: not the start of anything
            self.emit(text)


def pitch(audio: np.ndarray, rate: int = 16000) -> float:
    """How high a voice is, in Hz: the median over its steady vowels; 0.0 when
    there's too little of one to tell."""
    x = np.asarray(audio, dtype=np.float32).reshape(-1)[: rate * 6]     # six seconds say enough
    size, hop = int(rate * 0.040), int(rate * 0.020)
    if len(x) < size * 5:
        return 0.0
    frames = np.lib.stride_tricks.sliding_window_view(x, size)[::hop]
    frames = frames - frames.mean(axis=1, keepdims=True)
    loud = np.sqrt((frames ** 2).mean(axis=1))
    frames = frames[loud > max(1e-4, 0.25 * np.percentile(loud, 90))]
    if not len(frames):
        return 0.0
    window = np.hanning(size).astype(np.float32)
    n = 2 * size
    f = np.fft.rfftfreq(n, 1 / rate)
    keep = (f > 60) & (f < 900)             # the voice's own hum, not its hiss
    power = np.abs(np.fft.rfft(frames * window, n)) ** 2 * keep
    auto = np.fft.irfft(power, n)[:, :size]
    own = np.fft.irfft(np.abs(np.fft.rfft(window, n)) ** 2, n)[:size]
    auto = auto / (auto[:, :1] + 1e-12) / (own / own[0] + 1e-6)
    low, high = int(rate / 400), int(rate / 70)
    part = auto[:, low:high]
    best = part.max(axis=1)
    peaks = (part[:, 1:-1] >= part[:, :-2]) & (part[:, 1:-1] >= part[:, 2:]) & (part[:, 1:-1] >= 0.88 * best[:, None])
    good = (best > 0.6) & peaks.any(axis=1)     # the first strong peak: never an octave too low
    if good.sum() < 10:
        return 0.0
    return float(np.median(rate / (low + 1 + peaks[good].argmax(axis=1))))


@functools.lru_cache(maxsize=1)
def _weights():
    with np.load(Path(__file__).with_name("voice_title.npz"), allow_pickle=False) as z:
        return str(z["model"]), z["weights"], float(z["bias"])


def sounds_like(vec: np.ndarray, hz: float, model: str) -> float | None:
    """How much a voice sounds like a woman's, 0 to 1, from its voiceprint
    vector and pitch; None for a speaker model this wasn't made for.

    core/voice_title.npz: a logistic fit on 66 speakers of LibriSpeech (CC BY
    4.0), half of them women, clean, noisy and as short as 1.3 s. On speakers it
    hadn't heard (30 Dec): wrong 4%, no title 11%; pitch alone called three of
    eleven women Sir. Microsoft's Indian voices all came out right."""
    made_for, weights, bias = _weights()
    if model != made_for or len(vec) + 1 != len(weights):
        return None
    height = float(np.clip(np.log2(hz / 157) * 2.2, -1.6, 1.6)) * 0.5 if hz > 0 else 0.0
    return float(1 / (1 + np.exp(-(float(np.dot(weights[:-1], vec)) + float(weights[-1]) * height + bias))))


def title_heard(heard: list[float]) -> str:
    """The title for a voice, over its last few requests."""
    if not heard:
        return ""
    woman = float(np.mean(heard))
    return MAAM if woman > 0.7 else SIR if woman < 0.3 else ""


def tidy(text: str) -> str:
    """A line written with an address that turned out empty: "Sorry, , I lost"
    and "Still here, ." read as they should."""
    text = re.sub(r",\s*(?=[,.!?।])", "", text)
    text = re.sub(r"^\s*,\s*(\w)", lambda m: m.group(1).upper(), text)
    return re.sub(r"([.!?]\s+),\s*(\w)", lambda m: m.group(1) + m.group(2).upper(), text)
