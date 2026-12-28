"""Hearing the user over JARVIS's own voice: interrupt by voice (Phase 4).

The microphone hears JARVIS's voice from the laptop speakers, and Silero
counts that as speech like any other (94% of its frames, measured), so
"someone is talking" can't tell an interruption from JARVIS's own reply.
What can: JARVIS knows exactly what it is playing and when. EchoGuard keeps
that as a reference, predicts how loud JARVIS's own voice can be at the mic
in each frequency band at each moment, and treats only sound well above
that as somebody else.

Measured on this laptop (3 Dec 2026, real recordings, volume 66%):
- JARVIS's voice reached the mic at -33 dBFS, the user reading normally at
  -30.5 dBFS, the room at -53. The echo arrives 76-89 ms after pygame's
  play() (it varies by session and by a few ms per sentence), and the
  speakers run 0.09% fast against the mic (separate clocks).
- A linear echo canceller removes only 6-8 dB here, even with the drift
  corrected (the speakers distort), so this works on energy instead: a
  bound per band = the typical echo (learned live, per band) x 12 dB, since
  the echo's loudest 3% sits 10-13 dB above its typical level in every
  band. It needs no sample-exact alignment and doesn't care about the
  drift: the reference is max-held over -48..+32 ms.
- The typical echo differs by session (up to 10 dB in the high bands
  between two runs: the lid angle, most likely), so it's learned from
  JARVIS's own speech every session (the greeting is enough), starting on
  the loud side (_load), and again after a false alarm (relearn). The Windows volume is read at every sentence, so turning
  JARVIS up doesn't make its own voice look like the user's.

Louder than the echo isn't enough: it must be a voice (4 Dec 2026). The first
live test cut in on typing, taps on the laptop and the table, and coughs,
and Whisper made words of them ("boy.", "Timing.", "Third."), which went to
the model as requests. A recording of the user's own noises (volume 100%:
JARVIS at -27.5 dBFS at the mic; coughs -20 dBFS, peaking near full scale;
key clicks and knocks peaking at -5 to -7 dBFS) showed what tells them apart:
- Voicing: the user's vowels have a steady pitch (normalised autocorrelation
  below 1.5 kHz, Boersma's method, over 0.8 for 4-9 frames in a row per
  phrase). Typing, taps, knocks and desk noises: 2 frames at most.
- Silero on the masked signal: the mic with every FFT bin under JARVIS's
  predicted echo zeroed. It rejected the echo, typing and taps completely
  (no window over 0.5) and confirmed the user's phrases; coughs got 3 at most.
  Silero on the raw mic is useless while JARVIS talks (everything is speech).
- Coughs are partly voiced (4-8 frames of steady pitch) and a loud cough
  lets JARVIS's voice under it through the mask, so neither test alone was
  enough: what is, is the frames that are voiced AND that Silero calls
  speech ("both"): the user's phrases 4 or more (31 of 32 runs), coughs 3 at
  most, knocks none.
- Short commands ("Stop.", "Wait.") are a problem for Silero even with
  nothing playing (the user's "Stop." scored 0.00, "Wait." 0.18). A short,
  voiced sound Silero doesn't confirm gets a word check instead: Whisper on
  the masked audio, in the background, with JARVIS still talking (on_check
  -> word_checked); only a stop word (the caller decides) stops it.

So, per 16 ms frame: the excess over the bound (a CUSUM), voicing with a
steady pitch, and Silero on the masked signal. While JARVIS plays:
1. two "both" frames and enough excess -> duck: JARVIS's voice drops to a
   quarter, a sign to the user that they've been heard;
2. four -> barge-in (on_barge: jarvis.py pauses the reply and listens), or
   nothing within CONFIRM_SECONDS -> volume back.
3. A sound that ends with 4+ steady voiced frames (a run of 3) but no
   confirmation -> word check, no duck: a cough changes nothing audible.
With nothing playing (JARVIS thinking, or between sentences) Silero on the
raw mic is reliable: speech confirmed by Silero (H_QUIET) and voiced.
Closed loop on the recording (each noise added at its real level to JARVIS
talking, ducking applied): 148 runs of typing, taps, knocks, coughs and desk
noises, no barge-in (6 coughs ducked for a moment); the user's phrases all
stopped it except a "Stop." that's nearly all hiss (Whisper hears no speech
in it either).

capture() hands listening the masked audio from just before the user
started, so what JARVIS was saying doesn't come back as words.

Plain numpy over 16 kHz audio and perf_counter() times, no audio I/O, so
tests feed it synthetic signals. core/voice_in.py feeds it the microphone
for the whole voice session (Ears.prepare), runs Silero for it and the word
check; jarvis.py arms it while JARVIS talks or thinks; core/voice_out.py
tells it what's playing.
"""

from __future__ import annotations

import json
import threading
import time
from collections import deque
from pathlib import Path

import numpy as np

SR = 16000
HOP = 256                    # 16 ms between frames
N = 512                      # 32 ms analysis window
EDGES = [200, 400, 600, 800, 1000, 1250, 1600, 2000, 2500, 3150, 4000, 5000, 6300]
NB = len(EDGES) - 1
LOW_BANDS = 5                # 200-1250 Hz: voicing counts only when one of these is over its bound
MAXHOLD_BACK, MAXHOLD_FWD = 3, 2     # frames: the echo may come 48 ms late, 32 early
MARGIN_DB = 12.0             # the bound: typical echo + this
CAUTION_DB = 6.0             # extra, until this session's echo has been learned
TOP = 4                      # a frame's score: mean excess of its 4 most-over-bound bands
CLIP = 12.0                  # no single frame counts for more than this (dB)
K1, H1 = 3.0, 16.0           # the excess CUSUM (dB per frame, dB): enough to duck
H_QUIET = 40.0               # nothing playing: ~0.1 s of clear speech Silero agrees with
VOICED = 0.75                # periodicity that counts as voiced
LAG_MIN, LAG_MAX = 40, 200   # pitch periods searched: 2.5-12.5 ms (400-80 Hz)
VOICE_CUT = 1500.0           # voicing is measured below this (Hz)
PITCH_STEADY = 0.15          # a voiced run's pitch may move this much per frame
SPEECH_P = 0.5               # Silero's speech threshold (on the masked signal)
DUCK_BOTH = 2                # "both" frames (voiced, steady, Silero agrees) to duck
BARGE_BOTH = 4               # ... to barge in
WORD_VOICED = 4              # an unconfirmed sound with this many steady voiced frames
WORD_RUN = 3                 # (a run of this many) gets a word check
WORD_END_FRAMES = 10         # 160 ms under the bound: the sound has ended
# Waiting for a yes or no with nothing playing (quiet_words): any sound this
# loud for this long gets a word check, voiced or not. The user's recorded
# "Stop." was 20-26 dB over the room for ~0.25 s but never steadily voiced
# (periodicity 0.34-0.81) and Silero gave it 0.27: neither rule saw it.
QUIET_WORD_DB = 10.0
QUIET_WORD_FRAMES = 6        # ~0.1 s; a knock or a key is 1-3 frames
EVENT_MAX_SECONDS = 1.5      # a sound this long is judged even if it goes on
CONFIRM_SECONDS = 0.6        # ducked: barge in within this, or the volume comes back
CHECK_SECONDS = 3.0          # a word check that takes longer than this is dropped
HOLD_SECONDS = 0.4           # after a duck that came to nothing, no new one for this long
MAX_LEAD_SECONDS = 0.6       # the onset is never put further back than this before the alarm
ONSET_GAP_SECONDS = 0.3      # evidence gone this long: a later rise is a new onset
DELAY_PRIOR = 0.085          # play() -> echo at the mic, before this session measures it
PREROLL = 0.2                # capture() starts this long before the onset
KAPPA_INIT_DB = -6.0         # typical echo before anything's known: on the loud side
LEARN_FAST, LEARN = 0.15, 0.05   # median-tracking steps (natural log): first frames, then
CALIBRATED_FRAMES = 120      # echo frames until this session's echo counts as learned
NOISE_STEP = 0.05
HISTORY_SECONDS = 3.0

_FREQS = np.fft.rfftfreq(N, 1 / SR)
_BAND_ROWS = np.stack([(_FREQS >= lo) & (_FREQS < hi)
                       for lo, hi in zip(EDGES[:-1], EDGES[1:])]).astype(np.float64)
_WINDOW = np.hanning(N)
_BAND_OF = np.full(len(_FREQS), -1)
for _b, (_lo, _hi) in enumerate(zip(EDGES[:-1], EDGES[1:])):
    _BAND_OF[(_FREQS >= _lo) & (_FREQS < _hi)] = _b
_IN_BAND = _BAND_OF >= 0
_BAND_IDX = np.clip(_BAND_OF, 0, None)
_NBINS = np.array([(_BAND_OF == b).sum() for b in range(NB)], dtype=np.float64)
_BELOW = _FREQS < EDGES[0]
_FIRST_BAND = _BAND_OF == 0
_VNF = 1024                  # zero-padded: linear autocorrelation up to LAG_MAX
_VKEEP = (np.fft.rfftfreq(_VNF, 1 / SR) <= VOICE_CUT).astype(np.float64)
_WAC = np.fft.irfft(np.abs(np.fft.rfft(_WINDOW, _VNF)) ** 2, _VNF)[:LAG_MAX + 1]
_WAC = _WAC / _WAC[0]        # the window's own autocorrelation, divided out


def band_energies(frames: np.ndarray) -> np.ndarray:
    """(n, N) audio frames -> (n, NB) energy per band."""
    spec = np.abs(np.fft.rfft(frames * _WINDOW, axis=1)) ** 2
    return spec @ _BAND_ROWS.T + 1e-12


def frames_of(x: np.ndarray) -> np.ndarray:
    """All complete analysis windows of x, HOP apart, as (n, N)."""
    n = (len(x) - N) // HOP + 1
    if n <= 0:
        return np.zeros((0, N))
    idx = np.arange(N)[None, :] + HOP * np.arange(n)[:, None]
    return np.asarray(x, dtype=np.float64)[idx]


def voicing(frames: np.ndarray) -> tuple[np.ndarray, np.ndarray]:
    """(n, N) frames -> (periodicity 0..1, pitch period in samples) for each:
    the normalised autocorrelation of the audio below 1.5 kHz, corrected for
    the window (Boersma's method), at its best lag from 2.5 to 12.5 ms.
    Vowels score 0.8-1.0; clicks, knocks and breath noise stay low."""
    x = frames - frames.mean(axis=1, keepdims=True)
    s = np.abs(np.fft.rfft(x * _WINDOW, _VNF, axis=1)) ** 2 * _VKEEP
    ac = np.fft.irfft(s, _VNF, axis=1)[:, :LAG_MAX + 1]
    zero = ac[:, :1]
    r = np.where(zero > 1e-12, ac / np.maximum(zero, 1e-12), 0.0) / _WAC
    k = LAG_MIN + np.argmax(r[:, LAG_MIN:], axis=1)
    return np.minimum(r[np.arange(len(r)), k], 1.0), k


def gcc_phat(ref: np.ndarray, seg: np.ndarray, max_lag: int) -> tuple[int, float]:
    """Where `ref` starts inside `seg` (0..max_lag), and how sharp that is
    (peak over median; above ~6 is a real match)."""
    n = len(ref) + len(seg)
    nfft = 1 << (n - 1).bit_length()
    cross = np.fft.rfft(seg, nfft) * np.conj(np.fft.rfft(ref, nfft))
    cross /= np.abs(cross) + 1e-12
    cc = np.fft.irfft(cross, nfft)[:max_lag + 1]
    k = int(np.argmax(cc))
    return k, float(cc[k] / (np.median(np.abs(cc)) + 1e-12))


class _Clip:
    """One sentence as played, and where its echo lands in mic samples."""

    def __init__(self, samples: np.ndarray, t_call: float, shift: int):
        self.samples = samples           # 16 kHz, already scaled by the system volume
        self.t_call = t_call             # perf_counter() at play()
        self.shift = shift               # play() -> echo, in samples
        self.cut: float | None = None    # playback stopped/paused at this time
        self.start = self.end = 0        # mic sample indices, set by EchoGuard._place
        self.aligned = False


class EchoGuard:
    """Decides, frame by frame, whether the user is talking over JARVIS.

    Reference side (the playback thread): clip_started(), clip_ended(),
    paused(), resumed(), stopped(), set_gain(). Mic side (one thread):
    feed(time, block), for the whole session. Only while `armed` does it
    act: on_duck / on_unduck / on_barge run on the mic thread (on_barge on
    the word check's thread when that's what decided), and `barged` stays
    set from a barge-in until reset(). on_check(audio) asks for a word check
    of a short voiced sound (masked audio); the answer comes back through
    word_checked(text, accepted), and an accepted one barges in with the
    text in `heard`."""

    def __init__(self, speech_prob=None, margin_db: float = MARGIN_DB,
                 state_file: Path | None = None):
        self.speech_prob = speech_prob            # audio -> 0..1 (Silero), or None
        self.margin = 10 ** (margin_db / 10)
        self.state_file = state_file
        self.on_duck = None
        self.on_unduck = None
        self.on_barge = None
        self.on_check = None
        self.armed = False
        self.quiet_words = False                  # a yes/no question waits: QUIET_WORD_*
        self.barged = threading.Event()
        self.why: dict = {}                       # what set off the last barge-in (cutins.log)
        self._was_playing = False
        self.barged_at = 0.0                      # perf_counter() of the last barge-in
        self.heard: str | None = None             # what a word check heard (that barge-in)
        self._lock = threading.RLock()
        self.kappa = np.full(NB, 10 ** (KAPPA_INIT_DB / 10))
        self.noise = np.full(NB, 1e-6)
        self._noise_known = False
        self.delay = int(DELAY_PRIOR * SR)
        self._delays: deque = deque(maxlen=5)
        self._seen = 0                            # echo frames learned from, this session
        self._load()
        # the microphone's timeline
        self._n = 0                               # mic samples received
        self._t0: float | None = None             # perf time of mic sample 0 (smoothed)
        self._last_at = 0.0
        self._hist = np.zeros(int(HISTORY_SECONDS * SR), dtype=np.float32)
        self._mhist = np.zeros(int(HISTORY_SECONDS * SR), dtype=np.float32)  # masked
        self._final = 0                           # the masked history is complete up to here
        self._sil_pos = 0                         # ... and given to Silero up to here
        self._f = 0                               # next frame to analyse
        self._prob = 0.0                          # Silero's latest window
        # what's playing
        self._clips: list[_Clip] = []
        self._gains: list[tuple[float, float]] = []   # (time, playback gain)
        self._playing = False
        self._blind = False                       # playing something with no reference
        self._blind_until = -1.0                  # time: no decisions before it
        self._pause: tuple[_Clip, float] | None = None
        # the decision
        self.stage = "idle"                       # idle | ducked | checking | barged
        self._s1 = 0.0
        self._rise: int | None = None             # frame the evidence started building
        self._zero_since = 0                      # frame the evidence last fell to nothing
        self.onset: int | None = None             # mic index where the user started
        self._deadline = 0
        self._hold_until = 0
        self._check_ducked = False
        self._vrun = 0                            # steady voiced frames in a row
        self._vlag = 0
        self._ev: dict | None = None              # the sound in progress
        self.last_score = 0.0

    # ------------------------------------------------------------------
    # The microphone's clock: mic sample index <-> time.perf_counter()
    # ------------------------------------------------------------------
    def index_at(self, t: float) -> int:
        return 0 if self._t0 is None else int(round((t - self._t0) * SR))

    def _place(self, c: _Clip) -> None:
        c.start = self.index_at(c.t_call) + c.shift
        c.end = c.start + len(c.samples)
        if c.cut is not None:
            c.end = min(c.end, max(c.start, self.index_at(c.cut) + self.delay))

    # ------------------------------------------------------------------
    # Reference side
    # ------------------------------------------------------------------
    def clip_started(self, samples: np.ndarray, t_call: float, system_gain: float = 1.0) -> None:
        """A sentence started playing at t_call (perf_counter at play()).
        `samples`: the file decoded at 16 kHz mono; `system_gain`: the
        Windows volume as an amplitude (1.0 when unknown)."""
        x = np.asarray(samples, dtype=np.float32) * np.float32(system_gain)
        with self._lock:
            c = _Clip(x, t_call, self.delay)
            self._place(c)
            self._clips.append(c)
            self._playing, self._blind = True, False
            keep = self._n - int(HISTORY_SECONDS * SR)
            self._clips = [k for k in self._clips if k.end > keep][-12:]

    def clip_pending(self, t_call: float) -> None:
        """A sentence is about to play; its samples follow (clip_started)
        once decoded, ~20 ms later. Until then no decisions: its echo,
        arriving with nothing to explain it, would look like the user."""
        with self._lock:
            self._playing, self._blind = True, True

    def clip_unknown(self, t_call: float) -> None:
        """Something is playing that couldn't be decoded: no decisions
        until it ends."""
        with self._lock:
            self._playing, self._blind = True, True

    def clip_ended(self, t: float) -> None:
        with self._lock:
            self._playing = False
            if self._blind:
                self._blind = False
                self._blind_until = t + self.delay / SR + 0.1

    def stopped(self, t: float) -> None:
        """Playback was cut off at t: its echo stops ~delay later."""
        with self._lock:
            for c in self._clips:
                c.cut = t if c.cut is None else min(c.cut, t)
                self._place(c)
            self._pause = None
            self.clip_ended(t)

    def paused(self, t: float) -> None:
        with self._lock:
            cut = self.index_at(t) + self.delay
            live = [c for c in self._clips if c.start <= cut < c.end]
            self._pause = (live[-1], cut - live[-1].start) if live else None
            for c in self._clips:
                c.cut = t if c.cut is None else min(c.cut, t)
                self._place(c)
            self._playing = False

    def resumed(self, t: float) -> None:
        """Playback resumed where it paused: the rest of that clip again."""
        with self._lock:
            if self._pause is not None:
                clip, done = self._pause
                rest = clip.samples[max(0, int(done)):]
                if len(rest):
                    c = _Clip(rest, t, self.delay)
                    c.aligned = True             # pause/resume lands close enough
                    self._place(c)
                    self._clips.append(c)
            self._pause = None
            self._playing = True

    def set_gain(self, gain: float, t: float) -> None:
        """JARVIS's own playback volume changed (ducking) at t."""
        with self._lock:
            self._gains = (self._gains + [(t, float(gain))])[-8:]

    def reference(self, i0: int, n: int) -> np.ndarray:
        """What the mic should be hearing of JARVIS from index i0 for n
        samples (before the room and speakers shape it), gains applied."""
        out = np.zeros(n, dtype=np.float32)
        with self._lock:
            for c in self._clips:
                a, b = max(i0, c.start), min(i0 + n, c.end)
                if a < b:
                    out[a - i0:b - i0] += c.samples[a - c.start:b - c.start]
            gains = [(self.index_at(t) + self.delay, g) for t, g in self._gains]
        if gains and np.any(out):
            g = np.ones(n, dtype=np.float32)
            for at, gain in sorted(gains):
                g[min(n, max(0, at - i0)):] = gain
            out *= g
        return out

    # ------------------------------------------------------------------
    # Mic side
    # ------------------------------------------------------------------
    def learn_noise(self, blocks) -> None:
        """The room's noise per band, from quiet audio (Ears.calibrate): the
        median frame, leaving out digital silence (a stream's first blocks
        can be zeros, and a floor that low makes the room itself look like
        someone talking)."""
        x = np.concatenate([np.asarray(b, dtype=np.float64).ravel() for b in blocks]) \
            if len(blocks) else np.zeros(0)
        fr = frames_of(x)
        if len(fr):
            fr = fr[np.mean(fr ** 2, axis=1) > 1e-10]
        if len(fr) >= 4:
            self.noise = np.median(band_energies(fr), axis=0)
            self._noise_known = True

    def feed(self, at: float, block: np.ndarray) -> None:
        """One microphone block; `at` = perf_counter() when it arrived."""
        block = np.asarray(block, dtype=np.float32).ravel()
        n = len(block)
        with self._lock:
            guess = at - (self._n + n) / SR
            if self._t0 is None or abs(guess - self._t0) > 0.05:
                self._t0 = guess          # the first block, or the stream restarted
                for c in self._clips:
                    self._place(c)
            else:
                self._t0 += 0.02 * (guess - self._t0)
            self._last_at = at
            self._hist = np.roll(self._hist, -n)
            self._hist[-n:] = block
            self._mhist = np.roll(self._mhist, -n)
            self._mhist[-n:] = 0.0
            self._n += n
        self._align()
        lo = self._n - len(self._hist)
        first = max(self._f, -(-lo // HOP))
        last = (self._n - N) // HOP           # frames whose window is complete
        if last < first:
            return
        idx = np.arange(N)[None, :] + HOP * np.arange(first, last + 1)[:, None]
        x = self._hist[idx - lo].astype(np.float64)
        spec = np.fft.rfft(x * _WINDOW, axis=1)
        power = np.abs(spec) ** 2
        mic = power @ _BAND_ROWS.T + 1e-12
        periodic, period = voicing(x)
        nfr = last - first + 1 + MAXHOLD_BACK + MAXHOLD_FWD
        ref = self.reference((first - MAXHOLD_BACK) * HOP, (nfr - 1) * HOP + N)
        ref_power = np.abs(np.fft.rfft(frames_of(ref) * _WINDOW, axis=1)) ** 2
        X = ref_power @ _BAND_ROWS.T + 1e-12
        width = MAXHOLD_BACK + MAXHOLD_FWD + 1
        with self._lock:
            for j, f in enumerate(range(first, last + 1)):
                self._frame(f, lo, mic[j], X[j:j + width].max(axis=0), power[j],
                            ref_power[j:j + width].max(axis=0), spec[j],
                            float(periodic[j]), int(period[j]))
            self._f = last + 1

    def _frame(self, f: int, lo: int, R: np.ndarray, Xm: np.ndarray, P: np.ndarray,
               Pm: np.ndarray, spec: np.ndarray, periodic: float, period: int) -> None:
        if not self._noise_known:
            self.noise = R.copy()
            self._noise_known = True
        caution = 1.0 if self._seen >= CALIBRATED_FRAMES else 10 ** (CAUTION_DB / 10)
        k = self.kappa * self.margin * caution
        echo = k * Xm
        z = 10 * np.log10(R / (echo + 2 * self.noise))
        score = float(np.sort(z)[-TOP:].mean())
        self.last_score = score
        echoing = float(echo.sum()) > float(self.noise.sum())
        self._mask(f, lo, spec, P, Pm, k, echoing)
        voiced = periodic >= VOICED and score > 0 and float(z[:LOW_BANDS].max()) > 0
        if voiced:
            steady = self._vrun > 0 and abs(period - self._vlag) <= PITCH_STEADY * self._vlag
            self._vrun = self._vrun + 1 if steady else 1
            self._vlag = period
        else:
            self._vrun = 0
        steady_voice = self._vrun >= 2
        # Silero on the masked signal; without Silero, steady voicing alone
        speech = self._prob >= SPEECH_P if self.speech_prob is not None else steady_voice
        playing = self._playing or echoing
        blind = self._blind or self.time_of_frame(f) < self._blind_until
        x = min(score, CLIP)
        if playing:
            x = x if voiced else min(x, 0.0)          # over JARVIS: voiced sound only
        elif not speech:
            x = min(x, 0.0)                           # nothing playing: only speech counts
        if blind:
            x = min(x, 0.0)                           # playing something it can't hear
        was = self._s1
        self._s1 = max(0.0, self._s1 + x - K1) if f >= self._hold_until else 0.0
        if self._s1 > 0 and self._rise is None:
            self._rise = f
        elif self._s1 == 0:
            if was > 0:
                self._zero_since = f
            elif f - self._zero_since > ONSET_GAP_SECONDS * SR / HOP:
                self._rise = None
        # the sound in progress: frames over the bound, gaps under WORD_END_FRAMES
        ev = self._ev
        if score > K1 and not blind:
            if ev is None:
                ev = self._ev = {"start": f, "last": f, "voiced": 0, "both": 0, "run": 0,
                                 "loud": 0, "checked": False}
            ev["last"] = f
            if score > QUIET_WORD_DB:
                ev["loud"] += 1
        if ev is not None and steady_voice:
            ev["voiced"] += 1
            ev["run"] = max(ev["run"], self._vrun)
            if speech:
                ev["both"] += 1
        if self.stage == "idle" and self._s1 < H1 / 2 and f >= self._hold_until:
            self._learn(R, Xm, echoing)
        ended = ev is not None and (f - ev["last"] > WORD_END_FRAMES
                                    or f - ev["start"] > EVENT_MAX_SECONDS * SR / HOP)
        if self.armed:
            self._decide(f, ev, ended, playing)
        if ended:
            self._ev = None

    def _decide(self, f: int, ev: dict | None, ended: bool, playing: bool) -> None:
        both = ev["both"] if ev is not None else 0
        self._was_playing = playing
        if self.stage == "idle":
            if playing and self._s1 > H1 and both >= DUCK_BOTH:
                self._set_onset(f)
                self.stage = "ducked"
                self._deadline = f + int(CONFIRM_SECONDS * SR / HOP)
                self._call(self.on_duck)
            elif not playing and self._s1 > H_QUIET and both >= DUCK_BOTH:
                self._set_onset(f)
                self._barge()
                return
        if self.stage in ("ducked", "checking"):
            if both >= BARGE_BOTH:
                self._barge()
                return
            if f > self._deadline:
                self._release(f)
        if (ended and self.stage in ("idle", "ducked") and not ev["checked"]
                and ((ev["voiced"] >= WORD_VOICED and ev["run"] >= WORD_RUN)
                     or (self.quiet_words and not playing
                         and ev["loud"] >= QUIET_WORD_FRAMES))):
            ev["checked"] = True
            if self.stage == "idle":
                self._set_onset(ev["start"])
            self._check(f)

    def _mask(self, f: int, lo: int, spec: np.ndarray, P: np.ndarray, Pm: np.ndarray,
              k: np.ndarray, echoing: bool) -> None:
        """Add frame f of the masked signal to the masked history: the mic
        with every FFT bin under JARVIS's predicted echo zeroed (all of it
        while nothing plays), overlap-added. Then give Silero every complete
        512 samples of it, while armed."""
        if echoing:
            e_bin = np.where(_IN_BAND, k[_BAND_IDX] * Pm, 0.0)
            n_bin = np.where(_IN_BAND, self.noise[_BAND_IDX] / _NBINS[_BAND_IDX], 0.0)
            g = np.where(_IN_BAND & (P > e_bin + 2 * n_bin), 1.0, 0.0)
            g[_BELOW] = g[_FIRST_BAND].mean()        # under 200 Hz: as the band above
            y = np.fft.irfft(spec * g, N)
        else:
            y = np.fft.irfft(spec, N)
        a = f * HOP - lo
        if a >= 0:
            self._mhist[a:a + N] += y.astype(np.float32)
        self._final = (f + 1) * HOP
        if self.speech_prob is None or not self.armed:
            self._sil_pos = self._final
            self._prob = 0.0
            return
        if self._sil_pos < lo or self._final - self._sil_pos > SR:
            self._sil_pos = max(lo, self._final - 512)
        while self._final - self._sil_pos >= 512:
            s = self._sil_pos - lo
            try:
                self._prob = float(self.speech_prob(self._mhist[s:s + 512]))
            except Exception:
                self._prob = 0.0
            self._sil_pos += 512

    def _set_onset(self, f: int) -> None:
        rise = self._rise if self._rise is not None else f
        start = min(rise, self._ev["start"]) if self._ev is not None else rise
        self.onset = max(start, f - int(MAX_LEAD_SECONDS * SR / HOP)) * HOP

    def _check(self, f: int) -> None:
        """A short voiced sound Silero didn't confirm: a word check."""
        if self.on_check is None:
            self._release(f)
            return
        self._check_ducked = self.stage == "ducked"
        self.stage = "checking"
        self._deadline = f + int(CHECK_SECONDS * SR / HOP)
        audio, _since = self.capture()
        self._call(self.on_check, audio)

    def word_checked(self, text: str, accepted: bool) -> None:
        """The word check's answer: accepted (a stop word) barges in."""
        with self._lock:
            if self.stage != "checking" or not self.armed:
                return
            if accepted:
                self.heard = text
                self._barge()
            else:
                self._release(self._f)

    def _release(self, f: int) -> None:
        ducked = self.stage == "ducked" or (self.stage == "checking" and self._check_ducked)
        self.stage = "idle"
        self._s1 = 0.0
        self._rise = None
        self._check_ducked = False
        self._hold_until = f + int(HOLD_SECONDS * SR / HOP)
        if ducked:
            self._call(self.on_unduck)

    def time_of_frame(self, f: int) -> float:
        return (self._t0 or 0.0) + (f * HOP + N) / SR

    def _learn(self, R: np.ndarray, Xm: np.ndarray, echoing: bool) -> None:
        """Track this session's typical echo per band and the room noise
        while nothing plays, both as running medians: the odd frame of the
        user's voice barely moves them."""
        strong = self.kappa * Xm > 4 * self.noise
        if np.any(strong):
            ratio = np.maximum(R - self.noise, 1e-14) / np.maximum(Xm, 1e-14)
            step = LEARN_FAST if self._seen < CALIBRATED_FRAMES else LEARN
            up = np.sign(np.log(ratio) - np.log(self.kappa))
            self.kappa = np.where(strong, self.kappa * np.exp(step * up), self.kappa)
            self._seen += 1
        elif not echoing and self._prob < 0.5 and float(Xm.max()) < 1e-9:
            self.noise *= np.exp(NOISE_STEP * np.sign(np.log(R / self.noise)))

    def _align(self) -> None:
        """Once a clip's first second is in, find exactly where its echo
        landed (GCC-PHAT), and keep the session's play()-to-echo delay."""
        with self._lock:
            pending = [c for c in self._clips if not c.aligned
                       and len(c.samples) >= SR and self._n >= c.start + SR + 1600]
            lo_hist = self._n - len(self._hist)
            segs = []
            for c in pending:
                c.aligned = True
                lo = c.start - 800
                if lo >= lo_hist:
                    segs.append((c, lo, self._hist[lo - lo_hist: lo - lo_hist + SR + 1600].copy()))
        for c, lo, seg in segs:
            k, sharp = gcc_phat(c.samples[:SR].astype(np.float64), seg.astype(np.float64), 1600)
            if sharp < 6:
                continue
            with self._lock:
                moved = lo + k - c.start
                c.shift += moved
                self._place(c)
                self._delays.append(c.shift)
                self.delay = int(np.median(self._delays))

    def _barge(self) -> None:
        ev = self._ev or {}
        self.why = {"playing": self._was_playing, "level": round(float(self._s1), 1),
                    "voiced": ev.get("voiced", 0), "both": ev.get("both", 0),
                    "silero": round(float(self._prob), 2),
                    **({"word check": True} if self.heard else {})}
        self.stage = "barged"
        self.barged_at = time.perf_counter()
        self.barged.set()
        self._call(self.on_barge)

    @staticmethod
    def _call(callback, *args) -> None:
        if callback is not None:
            try:
                callback(*args)
            except Exception:
                pass

    # ------------------------------------------------------------------
    def arm(self) -> None:
        """Start acting on what it hears (a turn: JARVIS thinking or talking)."""
        with self._lock:
            self.reset()
            self.armed = True

    def disarm(self) -> None:
        with self._lock:
            self.armed = False
            self.reset()

    def reset(self) -> None:
        """Back to watching: a new turn, or carrying on after a false alarm."""
        with self._lock:
            self.stage = "idle"
            self._s1 = 0.0
            self._rise = None
            self.onset = None
            self.heard = None
            self._ev = None
            self._check_ducked = False
            self.barged.clear()

    def relearn(self) -> None:
        """What stopped JARVIS may have been its own voice, louder than it
        expects (headphones unplugged, say), and it learns nothing from sound
        it takes for the user: expect a loud echo again, and learn from there."""
        with self._lock:
            self.kappa = np.maximum(self.kappa, 10 ** (KAPPA_INIT_DB / 10))
            self._seen = 0

    def capture(self) -> tuple[np.ndarray, float]:
        """The audio from just before the user started talking until now,
        with JARVIS's echo masked out (the last few ms, not masked yet, as
        heard), and the time the last block of it arrived: listening carries
        on with the blocks after that."""
        with self._lock:
            lo = self._n - len(self._hist)
            start = self.onset if self.onset is not None else self._n - int(0.5 * SR)
            start = max(lo, start - int(PREROLL * SR))
            final = max(start, min(self._final, self._n))
            out = np.concatenate([self._mhist[start - lo:final - lo], self._hist[final - lo:]])
            return out.copy(), self._last_at

    @property
    def calibrated(self) -> bool:
        return self._seen >= CALIBRATED_FRAMES

    # ------------------------------------------------------------------
    def _load(self) -> None:
        """Last session's delay, and its echo only where that was louder than
        the usual start. A quieter one isn't believed: saved on headphones or
        at a low volume (-49 to -72 dB, 18 Dec), it made JARVIS's voice on the
        speakers look like the user, and JARVIS cut off its own greeting before
        it could learn better (28 Dec). Learning down takes a second or two."""
        try:
            data = json.loads(self.state_file.read_text()) if self.state_file else None
            kappa = np.array(data["kappa_db"], dtype=np.float64) if data else None
            if kappa is not None and kappa.shape == (NB,):
                self.kappa = np.maximum(self.kappa, 10 ** (kappa / 10))
                self.delay = int(float(data.get("delay_ms", DELAY_PRIOR * 1000)) * SR / 1000)
        except Exception:
            pass

    def save(self) -> None:
        if not self.state_file or self._seen < CALIBRATED_FRAMES:
            return
        try:
            self.state_file.parent.mkdir(parents=True, exist_ok=True)
            self.state_file.write_text(json.dumps({
                "kappa_db": [round(float(10 * np.log10(k)), 2) for k in self.kappa],
                "delay_ms": round(self.delay * 1000 / SR, 1),
                "saved": time.strftime("%Y-%m-%d %H:%M"),
            }))
        except Exception:
            pass


# ----------------------------------------------------------------------
# The Windows volume, so the reference follows the volume slider
# ----------------------------------------------------------------------
_volume = {"gain": 1.0, "watcher": None, "read": False}     # read: it has been, once


def system_gain() -> float:
    """The speakers' master volume as an amplitude factor (0 when muted;
    1.0 when it can't be read: not Windows, no pycaw). Returns at once: a
    thread of its own reads it twice a second, because reading it on the
    playback thread cost 130 ms the first time (COM set-up)."""
    if _volume["watcher"] is None:
        _volume["watcher"] = threading.Thread(target=_watch_volume, daemon=True,
                                              name="volume-watch")
        _volume["watcher"].start()
    return _volume["gain"]


def _watch_volume() -> None:
    try:
        import comtypes
        from pycaw.pycaw import AudioUtilities

        comtypes.CoInitialize()
    except Exception:
        return                                      # not Windows: stays 1.0
    ep, since = None, 0.0
    while True:
        try:
            if ep is None or time.monotonic() - since > 30:   # headphones plugged in...
                dev = AudioUtilities.GetSpeakers()
                ep = getattr(dev, "EndpointVolume", None)
                if ep is None:                                # older pycaw
                    from ctypes import POINTER, cast

                    from comtypes import CLSCTX_ALL
                    from pycaw.pycaw import IAudioEndpointVolume

                    ep = cast(dev.Activate(IAudioEndpointVolume._iid_, CLSCTX_ALL, None),
                              POINTER(IAudioEndpointVolume))
                since = time.monotonic()
            _volume["gain"] = 0.0 if ep.GetMute() else float(10 ** (ep.GetMasterVolumeLevel() / 20))
            _volume["read"] = True
        except Exception:
            ep = None
        time.sleep(0.5)
