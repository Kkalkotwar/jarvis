"""JARVIS's three small sounds (Phase 14): it's listening, something is finished,
something needs you. Made here, so there's no licence to check.

Each is under 0.2 s, quiet, and all of it above 1.5 kHz: a voice's pitch is far lower,
so the echo guard (core/echo.py) and Silero never take one for somebody talking. They
are played by the voice's own player (Speaker.chime), which tells the guard first."""
from __future__ import annotations

import wave
from pathlib import Path

RATE, PEAK = 24000, 0.08
# (starts at, Hz, how loud, how fast it fades): glass, not a beep
NAMES = {
    "listening": ((0.0, 1760, .8, .035), (0.055, 2637, 1.0, .030)),
    "done": ((0.0, 2637, .8, .030), (0.050, 1760, 1.0, .038), (0.050, 3520, .3, .020)),
    "alert": ((0.0, 2093, 1.0, .022), (0.085, 2093, 1.0, .030), (0.085, 3136, .4, .020)),
}


def make(name: str):
    import numpy as np

    n = int(RATE * 0.19)
    t, x = np.arange(n) / RATE, np.zeros(n)
    for start, hz, loud, fades in NAMES[name]:
        u = np.clip(t - start, 0, None)
        x += loud * np.sin(2 * np.pi * hz * u) * np.exp(-u / fades) * np.clip(u / 0.004, 0, 1)
    x *= np.clip((t[-1] - t) / 0.02, 0, 1)
    return (x / np.abs(x).max() * PEAK * 32767).astype("<i2")


def path(name: str, folder: Path) -> Path:
    """The sound as a file to play, made the first time."""
    file = Path(folder) / f"{name}.wav"
    if not file.is_file():
        file.parent.mkdir(parents=True, exist_ok=True)
        with wave.open(str(file), "wb") as w:
            w.setnchannels(1), w.setsampwidth(2), w.setframerate(RATE)
            w.writeframes(make(name).tobytes())
    return file
