"""How likely is it that a voice is somebody's JARVIS knows (1 Jan 2027).

One bar for everybody (0.45, and "not sure" below it) made the owner a guest
after every short word, and the person with the same access never more than
"not sure": half a second of his own voice scores about 0.33 and ten seconds
0.81, and a voice kept from four sentences said in another room scores a
quarter lower throughout. So a score is weighed against what it should be:

    how often the person themselves would score this, over this much speech
    ---------------------------------------------------------------------
    how often a stranger would

Measured on the owner's 430 requests (16 Dec to 1 Jan, off the curve by 0.01 on
average), 82 strangers in 788 pieces of 0.5 to 4 s, and the two people who
really were strangers to it. From 1 to 3 m away a voice scores about a fifth
lower; that is still judged right (92 to 100%, tests/noise_bench.py: far), and
allowing more for it let the real guest of 16 Dec in. What was said before it (who spoke last, who is
expected) is added by core/guests.py: `Room`.

No audio, no model, no clock.
"""
from __future__ import annotations

import math

_SECONDS = (0.3, 0.5, 0.8, 1.25, 1.75, 2.5, 4.0, 6.0)
_SCORE = (0.27, 0.36, 0.51, 0.61, 0.65, 0.70, 0.75, 0.81)       # the same person, a well-known voice
_SPREAD = (0.095, 0.095, 0.105, 0.09, 0.085, 0.08, 0.075, 0.065)
FRESH = 0.74            # the part of that a voice kept from four sentences reaches
STRANGER = 0.3          # how much likelier the owner is than a stranger, before anything is known: 1 to this
SURE, NEVER = 0.9, 0.1


def _at(x: float, xs: tuple, ys: tuple) -> float:
    if x <= xs[0]:
        return ys[0]
    for x0, x1, y0, y1 in zip(xs, xs[1:], ys, ys[1:]):
        if x <= x1:
            return y0 + (y1 - y0) * (x - x0) / (x1 - x0)
    return ys[-1]


def _bell(x: float, middle: float, spread: float) -> float:
    return math.exp(-0.5 * ((x - middle) / spread) ** 2) / (spread * 2.5066)


def expected(seconds: float, quality: float = 1.0) -> float:
    """What somebody's own voice scores over this much speech."""
    return _at(seconds, _SECONDS, _SCORE) * quality


def ratio(score: float, seconds: float, quality: float = 1.0, cut_in: bool = False) -> float:
    """How many times likelier this score is from the person themselves than
    from a stranger. `cut_in`: JARVIS's own voice is under it and pulls it down."""
    middle, spread = expected(seconds, quality), _at(seconds, _SECONDS, _SPREAD)
    if quality < 0.9:
        spread = max(spread, 0.10)          # few sentences: less is known about them
    if cut_in:
        middle, spread = middle * 0.7, 0.15
    # Strangers score about 0.07; three in a hundred sound a good deal like them.
    stranger = 0.97 * _bell(score, 0.07, 0.115) + 0.03 * _bell(score, 0.40, 0.12)
    own = _bell(min(score, middle), middle, spread)     # better than expected is no worse
    return min(own / max(stranger, 1e-9), 1e6)


def quality(sentences: int, learned: int, owner: bool = False) -> float:
    """How good a kept voice is, by what it was made from."""
    if owner:
        return 0.92 + 0.08 * min(1.0, learned / 20)
    return FRESH + 0.2 * min(1.0, learned / 8)
