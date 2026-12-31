"""The 'AI colour' on JARVIS's voice (Phase 6): a subtle effect that
suggests the films' AI without copying anyone's voice.

Three parts, all mild at the default strength (voice.ai_filter, 0.6, the
"light" version the user picked by ear on 10 Dec 2026):
  - EQ: rumble below ~110 Hz out, a little presence at 3.2 kHz, a little
    less boxiness at 350 Hz;
  - a faint doubled voice 11 and 17 ms behind (a slight sheen);
  - a short small-room reverb (110 ms).

Applied to every rendered sentence (Speaker.render): the clip is decoded
at 24 kHz, coloured and written as a WAV, and that WAV is what plays and
what the echo guard is told about (core/echo.py learns JARVIS's own sound,
whatever it is). Cost: ~15-25 ms a sentence here, done while the sentence
before it plays; only the first sentence of a reply waits for it.
"""

from __future__ import annotations

import wave
from pathlib import Path

import numpy as np

SR = 24000

_ROOM: dict[int, np.ndarray] = {}


def _room(sr: int, ms: float = 110.0) -> np.ndarray:
    """The reverb's impulse response: band-limited noise decaying over `ms`
    (fixed seed, so every sentence gets the same room)."""
    if sr not in _ROOM:
        from scipy import signal

        rng = np.random.default_rng(7)
        n = int(sr * ms / 1000)
        t = np.arange(n) / sr
        ir = rng.standard_normal(n) * np.exp(-t / (ms / 1000 / 5))
        b, a = signal.butter(2, [400, 6000], btype="band", fs=sr)
        ir = signal.lfilter(b, a, ir)
        ir[: int(sr * 0.004)] = 0                 # reflections start after 4 ms
        _ROOM[sr] = ir / np.sqrt(np.sum(ir ** 2))
    return _ROOM[sr]


def _peaking(f0: float, gain_db: float, q: float, sr: int):
    """A peaking EQ biquad (RBJ cookbook), as (b, a)."""
    a = 10 ** (gain_db / 40)
    w0 = 2 * np.pi * f0 / sr
    alpha = np.sin(w0) / (2 * q)
    b = np.array([1 + alpha * a, -2 * np.cos(w0), 1 - alpha * a])
    den = np.array([1 + alpha / a, -2 * np.cos(w0), 1 - alpha / a])
    return b / den[0], den / den[0]


_EQ: dict[tuple, np.ndarray] = {}


def _eq(sr: int, strength: float) -> np.ndarray:
    """The three EQ filters as one cascade (second-order sections)."""
    key = (sr, round(strength, 3))
    if key not in _EQ:
        from scipy import signal

        parts = [signal.butter(2, 110, btype="high", fs=sr, output="sos")]
        for f0, gain, q in ((3200, 2.5 * strength, 1.0), (350, -1.5 * strength, 1.2)):
            parts.append(signal.tf2sos(*_peaking(f0, gain, q, sr)))
        _EQ[key] = np.vstack(parts)
    return _EQ[key]


def colour(x: np.ndarray, sr: int = SR, strength: float = 0.6) -> np.ndarray:
    """The effect on mono float samples; the peak level is kept."""
    if strength <= 0 or len(x) == 0:
        return np.asarray(x, dtype=np.float32)
    from scipy import signal

    x = np.asarray(x, dtype=np.float64)
    peak = float(np.max(np.abs(x))) or 1.0
    dry = signal.sosfilt(_eq(sr, strength), x)
    y = dry.copy()
    for ms, db in ((11, -15), (17, -17)):
        d = int(sr * ms / 1000)
        if d < len(y):
            y[d:] += dry[:-d] * 10 ** (db / strength / 20)
    y += signal.oaconvolve(dry, _room(sr))[: len(y)] * (10 ** (-17 / 20) * strength)
    y *= peak / (float(np.max(np.abs(y))) or 1.0)
    return y.astype(np.float32)


def decode(path, sr: int = SR) -> np.ndarray:
    """A clip (a path, or a file-like object such as io.BytesIO) as mono
    float samples at `sr`. PyAV directly: faster-whisper's decode_audio took
    37 ms on a 6 s clip (it also runs gc.collect()), this 21 ms."""
    import av

    out = []
    resampler = None
    with av.open(path if hasattr(path, "read") else str(path)) as container:
        for frame in container.decode(audio=0):
            if (resampler is None and frame.sample_rate == sr
                    and frame.format.name in ("flt", "fltp") and len(frame.layout.channels) == 1):
                out.append(frame.to_ndarray().reshape(-1))      # Microsoft's: 24 kHz mono already
                continue
            if resampler is None:
                resampler = av.AudioResampler(format="flt", layout="mono", rate=sr)
            out.extend(f.to_ndarray().reshape(-1) for f in resampler.resample(frame))
        if resampler is not None:
            out.extend(f.to_ndarray().reshape(-1) for f in resampler.resample(None))
    return np.concatenate(out).astype(np.float32) if out else np.zeros(0, np.float32)


def warm(strength: float = 0.6) -> None:
    """Import scipy and PyAV and build the filters (2.5 s the first time),
    on a background thread at start-up, so no reply pays for it."""
    try:
        import av  # noqa: F401

        colour(np.zeros(SR // 10, dtype=np.float32) + 1e-3, SR, strength or 0.6)
    except Exception:
        pass


def write_wav(path: Path, x: np.ndarray, sr: int = SR) -> Path:
    x = np.clip(np.asarray(x, dtype=np.float32), -1.0, 1.0)
    with wave.open(str(path), "wb") as w:
        w.setnchannels(1)
        w.setsampwidth(2)
        w.setframerate(sr)
        w.writeframes((x * 32767).astype(np.int16).tobytes())
    return path


HEAD_KEEP = 0.05     # seconds of silence kept before the first word


def trim(x: np.ndarray, sr: int = SR, tail: float = 0.3, floor_db: float = -40.0) -> np.ndarray:
    """Cut the silence Microsoft's clips start and end with: 0.23 s before
    the first word and 0.83-0.89 s after the last (11 Dec). The start
    delayed every reply's first word; the end was dead air between
    sentences, and the mic is ignored while a clip plays (and 0.25 s after),
    so a quick "Yes" to "Shall I go ahead?" was never heard. Keeps HEAD_KEEP
    before and `tail` after (the room's decay included)."""
    if len(x) == 0:
        return x
    hop = max(1, sr // 100)
    n = len(x) // hop
    if n == 0:
        return x
    env = np.sqrt(np.mean(np.square(x[:n * hop].reshape(n, hop)), axis=1))
    loud = np.nonzero(env > env.max() * 10 ** (floor_db / 20))[0]
    if len(loud) == 0:
        return x
    a = max(0, loud[0] * hop - int(HEAD_KEEP * sr))
    b = min(len(x), (loud[-1] + 1) * hop + int(max(0.0, tail) * sr))
    return x[a:b]


def louder(x: np.ndarray, percent: int) -> np.ndarray:
    """A few percent louder or quieter (a feeling, core/mood.py), never clipped."""
    if not percent or len(x) == 0:
        return x
    peak = float(np.max(np.abs(x))) or 1.0
    return x * min(1 + percent / 100, max(1.0, 0.99 / peak))


def colour_bytes(audio: bytes, out: Path, strength: float, tail: float = 0.3, volume: int = 0) -> Path:
    """Colour an encoded clip held in memory (Microsoft's MP3) and write it
    as the WAV `out`, its silent start and end trimmed. Straight from
    memory: writing the MP3 and reading it back cost ~20 ms more a sentence
    here (the security software checks a file written and reopened at once)."""
    import io

    return write_wav(out, trim(louder(colour(decode(io.BytesIO(audio), SR), SR, strength), volume), SR, tail))


def colour_file(src: Path, strength: float, tail: float = 0.3, volume: int = 0) -> Path:
    """Colour a rendered clip (MP3 or WAV): writes `src` as a .wav beside it
    (replacing a WAV source), its silent start and end trimmed, and returns
    that path."""
    samples = decode(src, SR)
    out = src.with_suffix(".wav")
    write_wav(out, trim(louder(colour(samples, SR, strength), volume), SR, tail))
    if out != src:
        src.unlink(missing_ok=True)
    return out
