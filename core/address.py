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
