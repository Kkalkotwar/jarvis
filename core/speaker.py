"""Know who's talking (Phase 8): the owner's voiceprint, checked on this laptop.

Every request is compared with the owner's voiceprint and comes out as
"you", "not you" or "not sure" (too short, or too far from both to tell).
Only the risky steps that already ask "Shall I go ahead?" need the owner's
voice (jarvis.py's confirm()); everything else works for anyone, as before.
Nothing leaves the laptop, like the wake word and Whisper.

How: a speaker-embedding model (ONNX, run by onnxruntime, no PyTorch) turns
a stretch of speech into a vector, and the cosine between two vectors says
how alike the voices are. Its input is 80 log-mel filterbank features
computed here the way Kaldi computes them (25 ms frames 10 ms apart, the
mean taken out per utterance), which is what the models were trained on.
Silence and the room between words are dropped first (`speech_only`): they
pull every voice towards the same vector.

The voiceprint is the mean of the enrolment sentences (`--enrol-voice`)
blended with turns where JARVIS was confident it was the owner (learning,
`speaker.learn`): a cold, another room or another microphone then drift
the voiceprint along with the voice. Learning never takes more than half
of it, and only from long requests scored well above `accept`, so a
stranger can't teach it their voice.

Measured 15 Dec 2026 (the user's 4 Dec recordings, enrolled from only 2.7 s
of their reading, against 26 real people from LibriSpeech, 48 Microsoft
voices and JARVIS's own voice, all through the laptop's room noise at the
user's level; 515 tries by others): WeSpeaker ResNet34-LM kept every other
voice under 0.27 (none at 0.30 or more; JARVIS's own under 0.14), while the
user's clean speech of a second or more scored 0.40 to 0.62, and two short
commands together 0.35 to 0.80. Hence accept 0.40, reject 0.20. The three
other models of the same size did worse on the user's voice over JARVIS
(CAM++) or were slower (ERes2Net). A check costs ~30 ms per second of
speech on two threads (85 ms for a 2.6 s request). Run beside Whisper it
slowed Whisper by 35-70 ms (4-7%), so it starts once Whisper is done and
runs while Gemini thinks, when the CPU is idle: nothing waits on it until a
confirmation, a second or more later. Short clips are what's
hard: "No, no." (0.4 s) scored 0.12, so under `min_seconds` nothing is
called "not you". The user's voice over JARVIS (raw mic) scored 0.16-0.36,
so jarvis.py never takes "not you" from a cut-in either.

The first live test (16 Dec, a real second person in the same room, the
owner enrolled from 9 lines that morning) moved the line: the guest scored
0.30-0.38 over 0.9-3.6 s, higher than any recorded voice had (the same
room and microphone pull voices together), while the owner's requests of
a second or more scored 0.48-0.81. Hence accept 0.45. It also showed the
gap in judging a "yes" together with its request: the owner's request
outweighs a short yes, so another person's "yes" to it passed as the
owner's (on recordings: 60 of 60). An approval is now judged on the answer
alone (`approves`), never the request, and must be long enough to tell
anyone by (`approve_seconds`): a lone "Yes." (0.3-0.5 s) never approves
by itself, so jarvis.py asks for "yes, go ahead". The owner's own short
answers on their own scored 0.39-0.70 (a second each), two together
0.43-0.70 (tenth percentile up); others' answers stayed under 0.27 at
every length on recordings, and the real guest under 0.38.
"""
from __future__ import annotations

import hashlib
import threading
import time
from concurrent.futures import Future, ThreadPoolExecutor
from dataclasses import dataclass, field
from pathlib import Path

import numpy as np

from core import address, likely

SAMPLE_RATE = 16000

# Speaker-embedding models published by the sherpa-onnx project (k2-fsa) as
# plain ONNX files. window / scale: how each was trained (WeSpeaker: Hamming
# window, samples scaled to 16-bit range; 3D-Speaker: Kaldi's default
# "povey" window, samples as they are). Only the one in config.yaml is
# downloaded; the others are what was measured against it.
_BASE = "https://github.com/k2-fsa/sherpa-onnx/releases/download/speaker-recongition-models/"
MODELS = {
    "wespeaker_en_voxceleb_resnet34_LM": {
        "sha256": "ce2c5db3fb2c438f1d58de35577c951bc27ea0d41ef74968de4a480a1a59e39b",
        "window": "hamming", "scale": 32768.0, "mb": 26.5},
    "wespeaker_en_voxceleb_CAM++_LM": {
        "sha256": "0be5daa2973ccf935ff75016ac908e78a2b8bba6b0d92a4d51474a6f4e767704",
        "window": "hamming", "scale": 32768.0, "mb": 29.3},
    "3dspeaker_speech_campplus_sv_en_voxceleb_16k": {
        "sha256": "98daf9bcf1c8abf3db374fec4c27a5eda7c58705bb3f180d057b085a72a88bb5",
        "window": "povey", "scale": 1.0, "mb": 29.6},
    "3dspeaker_speech_eres2net_sv_en_voxceleb_16k": {
        "sha256": "c4947caf150b8502fdd75bbe4089b971ab1ec42e90ee3ba547faca2cde44d9ee",
        "window": "povey", "scale": 1.0, "mb": 26.5},
}
DEFAULT_MODEL = "wespeaker_en_voxceleb_resnet34_LM"

YOU, NOT_YOU, UNSURE, OFF = "you", "not_you", "unsure", "off"


# ----------------------------------------------------------------------
# Features
# ----------------------------------------------------------------------
_FRAME, _SHIFT, _NFFT, _BINS = 400, 160, 512, 80
_MEL_CACHE: dict = {}
_WIN_CACHE: dict = {}


def _mel(f):
    return 1127.0 * np.log(1.0 + np.asarray(f, dtype=np.float64) / 700.0)


def _mel_banks(low: float = 20.0, high: float = SAMPLE_RATE / 2) -> np.ndarray:
    """Kaldi's triangular mel filters over the 256 FFT bins below Nyquist."""
    key = (low, high)
    if key not in _MEL_CACHE:
        lo, hi = _mel(low), _mel(high)
        delta = (hi - lo) / (_BINS + 1)
        freqs = np.arange(_NFFT // 2) * SAMPLE_RATE / _NFFT
        m = _mel(freqs)
        banks = np.zeros((_BINS, _NFFT // 2 + 1))
        for b in range(_BINS):
            left, centre, right = lo + b * delta, lo + (b + 1) * delta, lo + (b + 2) * delta
            up = (m - left) / (centre - left)
            down = (right - m) / (right - centre)
            w = np.where(m <= centre, up, down)
            banks[b, : _NFFT // 2] = np.where((m > left) & (m < right), w, 0.0)
        _MEL_CACHE[key] = banks.T.astype(np.float32)        # (257, 80)
    return _MEL_CACHE[key]


def _window(kind: str) -> np.ndarray:
    if kind not in _WIN_CACHE:
        n = np.arange(_FRAME)
        hann = 0.5 - 0.5 * np.cos(2 * np.pi * n / (_FRAME - 1))
        if kind == "hamming":
            w = 0.54 - 0.46 * np.cos(2 * np.pi * n / (_FRAME - 1))
        elif kind == "hann":
            w = hann
        else:                                               # Kaldi's "povey"
            w = hann ** 0.85
        _WIN_CACHE[kind] = w.astype(np.float32)
    return _WIN_CACHE[kind]


def fbank(audio: np.ndarray, window: str = "povey", scale: float = 1.0) -> np.ndarray:
    """80 log-mel filterbank features, (frames, 80), as Kaldi computes them
    (torchaudio.compliance.kaldi.fbank's defaults with dither 0): 25 ms
    frames every 10 ms (snip_edges), each with its DC offset removed,
    pre-emphasis 0.97, the window, a 512-point power spectrum, mel filters
    from 20 Hz to 8 kHz, the log. Then the utterance's mean is taken out of
    each feature, as both model families did in training."""
    x = np.asarray(audio, dtype=np.float32) * np.float32(scale)
    if len(x) < _FRAME:
        return np.zeros((0, _BINS), dtype=np.float32)
    n = 1 + (len(x) - _FRAME) // _SHIFT
    idx = np.arange(_FRAME)[None, :] + _SHIFT * np.arange(n)[:, None]
    frames = x[idx]
    frames = frames - frames.mean(axis=1, keepdims=True)
    pre = np.empty_like(frames)
    pre[:, 1:] = frames[:, 1:] - 0.97 * frames[:, :-1]
    pre[:, 0] = frames[:, 0] - 0.97 * frames[:, 0]
    spec = np.fft.rfft(pre * _window(window), n=_NFFT, axis=1)
    power = (spec.real ** 2 + spec.imag ** 2).astype(np.float32)
    feats = np.log(np.maximum(power @ _mel_banks(), np.finfo(np.float32).eps))
    return (feats - feats.mean(axis=0, keepdims=True)).astype(np.float32)


def speech_only(audio: np.ndarray, frame: int = 320) -> tuple[np.ndarray, float]:
    """The voiced part of a recording and its length in seconds. listen()'s
    audio carries half a second of room before the words and up to a second
    after; those frames would pull every voice towards the same vector. Kept:
    20 ms frames within 35 dB of the loudest and 6 dB over the room, plus a
    frame either side. The room is the quietest tenth of the clip; in a clip
    that is nearly all speech (a word check's), that is speech too, so the
    cut never rises above 10 dB under the loudest frames."""
    x = np.asarray(audio, dtype=np.float32)
    n = len(x) // frame
    if n < 3:
        return x, len(x) / SAMPLE_RATE
    f = x[: n * frame].reshape(n, frame)
    db = 10 * np.log10(np.mean(f * f, axis=1) + 1e-12)
    floor, peak = np.percentile(db, 10), np.percentile(db, 95)
    keep = db > max(peak - 35.0, min(floor + 6.0, peak - 10.0))
    keep = keep | np.roll(keep, 1) | np.roll(keep, -1)
    voiced = f[keep].reshape(-1)
    return voiced, len(voiced) / SAMPLE_RATE


# ----------------------------------------------------------------------
# The model
# ----------------------------------------------------------------------
class Embedder:
    """One ONNX speaker-embedding model: audio in, a unit vector out."""

    def __init__(self, path: Path, window: str = "povey", scale: float = 1.0, threads: int = 2):
        import onnxruntime as ort

        opts = ort.SessionOptions()
        opts.intra_op_num_threads = threads      # Whisper has the other cores
        opts.inter_op_num_threads = 1
        self.session = ort.InferenceSession(str(path), sess_options=opts,
                                            providers=["CPUExecutionProvider"])
        self.input = self.session.get_inputs()[0].name
        self.window, self.scale = window, scale
        self._lock = threading.Lock()

    def __call__(self, audio: np.ndarray) -> np.ndarray:
        feats = fbank(audio, self.window, self.scale)
        if len(feats) < 10:
            raise ValueError("too little audio for a voiceprint")
        with self._lock:
            out = self.session.run(None, {self.input: feats[None]})[0][0]
        v = np.asarray(out, dtype=np.float32).reshape(-1)
        return v / (np.linalg.norm(v) + 1e-9)


def model_path(cfg, name: str | None = None) -> Path:
    name = name or cfg.get("speaker.model", DEFAULT_MODEL)
    return cfg.data_dir / "models" / "speaker" / f"{name}.onnx"


def _sha256(path: Path) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def download_model(cfg, name: str | None = None, progress=print) -> tuple[bool, str]:
    """Fetch the model once (into data/models/speaker), checked against its
    SHA-256. Only --enrol-voice calls this; nothing downloads mid-session."""
    import requests

    name = name or cfg.get("speaker.model", DEFAULT_MODEL)
    info = MODELS.get(name)
    if info is None:
        return False, f"unknown voiceprint model '{name}' (speaker.model)"
    path = model_path(cfg, name)
    if path.exists() and (not info["sha256"] or _sha256(path) == info["sha256"]):
        return True, f"{name} is ready"
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(".part")
    try:
        progress(f"  downloading the voiceprint model ({info['mb']:.0f} MB, once)...")
        with requests.get(_BASE + name + ".onnx", stream=True, timeout=30) as r:
            r.raise_for_status()
            with open(tmp, "wb") as f:
                for chunk in r.iter_content(1 << 20):
                    f.write(chunk)
        got = _sha256(tmp)
        if info["sha256"] and got != info["sha256"]:
            tmp.unlink(missing_ok=True)
            return False, f"the download didn't match its checksum ({got[:12]}...)"
        tmp.replace(path)
        return True, f"{name} downloaded"
    except Exception as e:
        tmp.unlink(missing_ok=True)
        return False, f"couldn't download the voiceprint model: {e}"


# ----------------------------------------------------------------------
# Verdicts and the voiceprint
# ----------------------------------------------------------------------
@dataclass
class Verdict:
    who: str                    # YOU, NOT_YOU, UNSURE or OFF (no voiceprint)
    score: float = 0.0          # cosine with the voiceprint
    seconds: float = 0.0        # speech judged, silence left out
    ms: float = 0.0             # time to judge it
    vec: np.ndarray | None = field(default=None, repr=False)
    person: int | None = None   # YOU, but the card of somebody trusted, not the owner
    odds: dict | None = field(default=None, repr=False)     # card (None: the owner) -> core/likely.py: ratio
    woman: float | None = None  # how much it sounds like a woman's voice (address.sounds_like)
    loud: float = 0.0           # of the speech, in dBFS: how far away they were (the log)

    @property
    def label(self) -> str:
        """The HUD's mark in place of "You:" (Hud.voice)."""
        return {YOU: "you", NOT_YOU: "guest", UNSURE: "unsure"}.get(self.who, "")

    def describe(self) -> str:
        return f"{self.who} {self.score:+.2f} over {self.seconds:.1f} s"


OFF_VERDICT = Verdict(OFF)


YES_MARGIN = 0.05           # how clear of the approval bar "yes, go ahead" must be


def _mean(vectors: np.ndarray) -> np.ndarray:
    v = np.mean(vectors, axis=0)
    return v / (np.linalg.norm(v) + 1e-9)


def _blend(enrolled: np.ndarray, learned, full: int) -> np.ndarray:
    """The enrolment mean, with up to half of the mean of `learned` turns
    (all of that half from `full` turns on)."""
    v = _mean(enrolled)
    if len(learned):
        share = 0.5 * min(1.0, len(learned) / full)
        v = (1 - share) * v + share * _mean(learned)
        v = v / (np.linalg.norm(v) + 1e-9)
    return v.astype(np.float32)


class Follower:
    """Whose voice a recording is in, as it goes on (29 Dec: one person talking
    in the background kept a request open for up to 32 s and got into its
    words). 0.8 s at a time, every 0.3 s, about 25 ms of work: the owner scored
    0.46 to 0.73 on that little, a talker 10 dB under them barely changed it,
    and other voices stayed under 0.21 mostly.

    It judges only a change: until the owner has been heard in this recording
    (`accept` or more), it says nothing."""

    WINDOW, STEP = 0.8, 0.3
    GONE, OTHER = 0.5, 0.35         # under half the owner's best here, and under this
    MIXED, AS_LOUD = 0.15, 0.7      # unless it's as loud as they were and not clearly another's: both at once
    ALIKE, QUIETER = 0.8, 0.4       # or a weaker match that's also 8 dB quieter (a voice much like theirs)
    FAR_QUIETER = 4.0               # seconds that quiet without a break: someone else, however alike

    def __init__(self, score, accept: float = 0.45):
        self.score, self.accept = score, accept
        self.best, self.loudest, self.looked = 0.0, 0.0, -1.0
        self.began_at = 0.0             # seconds into the recording the owner starts
        self.left_at = None             # ... and has stopped, while somebody else goes on
        self._last_yours, self._others = 0.0, 0
        self._top, self._quiet_from = 0.0, None     # the owner's loudest; since when it's been far under that
        self._seen: list[tuple] = []

    def look(self, audio: np.ndarray, start: float) -> None:
        """The recording's `WINDOW` seconds from `start`."""
        score = self.score(audio)
        self.looked = start
        if score is None:
            return
        loud = float(np.sqrt(np.mean(np.square(audio))))
        self._seen.append((start, score, loud))
        if score > self.best:
            self.best, self.loudest = score, loud
        if self.best < self.accept:
            return
        other = lambda s, l: ((s < self.best * self.GONE and s < self.OTHER
                               and (s < self.MIXED or l < self.loudest * self.AS_LOUD))
                              or (s < self.best * self.ALIKE and l < self.loudest * self.QUIETER))
        if other(score, loud):
            self._others += 1
            if self._others >= 2:
                self.left_at = self._last_yours
        else:
            # a window that's only partly theirs scores lower: count that part
            self._others, self.left_at = 0, None
            self._last_yours = start + self.WINDOW * min(1.0, score / self.best / 0.6)
        if score >= self.accept:
            self._top = max(self._top, loud)
        if loud >= self._top * self.QUIETER:
            self._quiet_from = None
        elif self._quiet_from is None:
            self._quiet_from = start
        if self._quiet_from is not None and start - self._quiet_from >= self.FAR_QUIETER and self.left_at is None:
            self.left_at = self._quiet_from + self.WINDOW / 2
        first = next((i for i, (_at, s, l) in enumerate(self._seen) if not other(s, l)), 0)
        self.began_at = self._seen[first][0] if first >= 2 else 0.0
        self._first = self._seen[first][0] if first else 0.0

    _first = 0.0

    @property
    def mixed(self) -> bool:
        """The owner's voice and clearly somebody else's are both in it."""
        return self.best >= self.accept and any(s < self.OTHER for _at, s, _l in self._seen)

    def mine(self) -> tuple:
        """(from, to) of the owner's part so far, on less evidence: enough to
        look for the name in. `to` is None while they're still talking."""
        return self._first, self._last_yours if self._others else None


class VoiceID:
    """The owner's voiceprint, and the check against it. Threads: submit()
    runs checks on a worker of its own (Ears.take_voice starts one once
    Whisper is done); everything else is quick and may be called from any
    thread."""

    MAX_LEARNED = 60            # turns kept for learning (the newest)
    FULL_LEARNED = 20           # learned turns for learning's full half share

    def __init__(self, cfg, embedder=None):
        self.cfg = cfg
        get = cfg.get
        self.enabled = bool(get("speaker.enabled", True))
        self.model = str(get("speaker.model", DEFAULT_MODEL))
        self.accept = float(get("speaker.accept", 0.45))
        self.reject = float(get("speaker.reject", 0.20))
        self.min_seconds = float(get("speaker.min_seconds", 1.0))
        self.short_accept = float(get("speaker.short_accept", 0.50))
        # A risky step's approval: the answer alone, at least this score
        # over at least this much speech (approves()).
        self.approve = float(get("speaker.approve", 0.45))
        self.approve_seconds = float(get("speaker.approve_seconds", 0.7))
        self.learning = bool(get("speaker.learn", True))
        self.learn_score = float(get("speaker.learn_score", 0.55))
        self.learn_seconds = float(get("speaker.learn_seconds", 2.0))
        self.profile_file = cfg.data_dir / "voiceprint.npz"
        self.log_file = cfg.data_dir / "speaker.log"
        self._embedder = embedder
        self._load_lock = threading.Lock()
        self._lock = threading.Lock()
        self._file_lock = threading.Lock()
        self._save_queued = False
        self._pool: ThreadPoolExecutor | None = None
        self.enrolled: np.ndarray | None = None      # (n, d) unit vectors
        self.learned: list[np.ndarray] = []
        self.enrolled_at = ""
        # "Yes, go ahead." said by the owner (enrol_yes): approvals only.
        self.yes: np.ndarray | None = None
        self.yes_used = False
        self._print: np.ndarray | None = None
        self.load_profile()

    # -- state ----------------------------------------------------------
    @property
    def ready(self) -> bool:
        """Checks happen: switched on, enrolled, and the model is here."""
        return (self.enabled and self.enrolled is not None
                and (self._embedder is not None or model_path(self.cfg, self.model).exists()))

    def load_profile(self) -> None:
        try:
            if not self.profile_file.exists():
                return
            with np.load(self.profile_file, allow_pickle=False) as z:
                if str(z["model"]) != self.model:
                    print(f"[voice id] the voiceprint was made with {z['model']}, not "
                          f"{self.model}: enrol again (python jarvis.py --enrol-voice).")
                    return
                self.enrolled = z["enrolled"].astype(np.float32)
                self.learned = [v.astype(np.float32) for v in z["learned"]]
                self.enrolled_at = str(z["enrolled_at"])
                if "yes" in z and len(z["yes"]):            # not in files from before
                    self.yes, self.yes_used = z["yes"].astype(np.float32), bool(z["yes_used"])
            self._print = None
        except Exception as e:
            print(f"[voice id] couldn't read the voiceprint ({e}).")
            self.enrolled = None

    def save_profile(self) -> None:
        with self._lock:
            if self.enrolled is None:
                return
            learned = np.array(self.learned, dtype=np.float32).reshape(-1, self.enrolled.shape[1])
            enrolled, at = self.enrolled.copy(), self.enrolled_at
            yes = np.zeros((0, enrolled.shape[1]), np.float32) if self.yes is None else self.yes
            used = self.yes_used
        with self._file_lock:
            tmp = self.profile_file.with_name("voiceprint.tmp.npz")
            np.savez(tmp, model=np.array(self.model), enrolled=enrolled, learned=learned,
                     enrolled_at=np.array(at), yes=yes, yes_used=np.array(used))
            tmp.replace(self.profile_file)

    def embedder(self):
        with self._load_lock:
            if self._embedder is None:
                info = MODELS.get(self.model, {"window": "povey", "scale": 1.0})
                self._embedder = Embedder(model_path(self.cfg, self.model),
                                          info["window"], info["scale"])
        return self._embedder

    def voiceprint(self) -> np.ndarray:
        """The enrolment mean, blended with up to half of the learned turns'."""
        with self._lock:
            if self._print is None:
                self._print = _blend(self.enrolled, self.learned, self.FULL_LEARNED)
            return self._print

    # -- judging --------------------------------------------------------
    def judge(self, vec: np.ndarray, seconds: float, cut_in: bool = False) -> Verdict:
        """Whose voice, by itself: you when it's far likelier the owner's (or
        somebody's with the owner's access: `person`) than a stranger's, not
        you when it's the other way round, else not sure (core/likely.py).
        Under `min_seconds` of speech nothing counts as not you: a lone "Yes."
        is too short to refuse anyone by. What was said before it is added by
        guests.Room, from `odds`."""
        owner = float(np.dot(vec, self.voiceprint()))
        seen = {None: owner, **self._scores(vec)}
        odds = {pid: likely.ratio(s, seconds, self.quality(pid), cut_in) for pid, s in seen.items()}
        ids, strangers = self._trusted_ids(), likely.STRANGER
        for pid in [p for p in odds if p is not None and p not in ids]:     # known, but no more than a guest
            strangers += likely.STRANGER * odds.pop(pid)
        known = {pid: r * (1.0 if pid is None else likely.STRANGER) for pid, r in odds.items()}
        pid = max(known, key=known.get)
        sure = sum(known.values()) / (sum(known.values()) + strangers)
        who = YOU if sure >= likely.SURE else NOT_YOU if sure <= likely.NEVER and seconds >= self.min_seconds else UNSURE
        # Whose score is told: theirs, if it's theirs.
        odds = {p: r * likely.STRANGER / strangers for p, r in odds.items()}
        return Verdict(who, seen[pid], seconds, vec=vec, person=pid if who == YOU else None, odds=odds)

    trusted = staticmethod(lambda: ())      # the cards with the owner's access (jarvis.py)

    def _trusted_ids(self) -> set:
        try:
            return set(self.trusted())
        except Exception as e:              # nobody then, never a wrong somebody
            print(f"[voice id] couldn't read who is trusted ({e}).")
            return set()

    def _scores(self, vec: np.ndarray) -> dict:
        """card: its score, for everybody whose voice is kept."""
        return {pid: float(np.dot(vec, known[1])) for pid, known in self._known().items() if known[0].exists()}

    def quality(self, pid: int | None = None) -> float:
        """How good the kept voice is (core/likely.py): the owner's, or a card's."""
        if pid is None:
            return likely.quality(len(self.enrolled), len(self.learned), owner=True)
        return likely.quality(*self._known()[pid][2:])

    def _nearest_trusted(self, vec: np.ndarray) -> tuple:
        ids = self._trusted_ids()
        scores = [(s, pid) for pid, s in self._scores(vec).items() if pid in ids] if ids else []
        return max(scores) if scores else (0.0, None)

    def check(self, *audios: np.ndarray, cut_in: bool = False) -> Verdict:
        """Judge one recording, or several of the same person together (a
        request and its "yes": the longer, the surer)."""
        if not self.ready:
            return OFF_VERDICT
        started = time.perf_counter()
        parts = [speech_only(a)[0] for a in audios if a is not None and len(a)]
        if not parts:
            return Verdict(UNSURE)
        speech = np.concatenate(parts)
        seconds = len(speech) / SAMPLE_RATE
        try:
            vec = self.embedder()(speech)
        except Exception as e:
            print(f"[voice id] couldn't check the voice ({e}).")
            return Verdict(UNSURE, seconds=seconds)
        v = self.judge(vec, seconds, cut_in)
        if (v.who != YOU or v.person is not None) and seconds >= 0.8:     # Sir or Ma'am? (core/address.py)
            try:
                v.woman = address.sounds_like(vec, address.pitch(speech), self.model)
            except Exception as e:
                print(f"[voice id] couldn't tell how to address them ({e}).")
        v.ms = (time.perf_counter() - started) * 1000
        v.loud = 10 * float(np.log10(np.mean(np.square(speech, dtype=np.float64)) + 1e-12))
        return v

    # -- visitors, who agreed to it (Phase 11) --------------------------
    VISITOR = 0.50              # a visitor is named from this score...
    VISITOR_CLEAR = 0.10        # ...this far above everybody else, the owner included
    _visitors: dict | None = None

    def add_visitor(self, pid: int, sentences: list[np.ndarray]) -> bool:
        """Keep a visitor's voice under their card's number: a few numbers,
        never the recording. False: too little was said."""
        clips = [speech_only(a) for a in sentences]
        vecs = [self.embedder()(x) for x, seconds in clips if seconds >= 1.0]
        if len(vecs) < 3:
            return False
        folder = self.cfg.data_dir / "voices"
        folder.mkdir(exist_ok=True)
        np.savez(folder / f"{int(pid)}.npz", model=np.array(self.model), voice=np.array(vecs, dtype=np.float32))
        self._visitors = None
        return True

    def visitor(self, vec: np.ndarray) -> int | None:
        """Whose card this voice belongs to; None unless it's clear. It only
        gives a guest a name, never anything more."""
        scores = sorted(((s, pid) for pid, s in self._scores(vec).items()), reverse=True)
        if not scores or scores[0][0] < self.VISITOR:
            return None
        next_best = max([s for s, _ in scores[1:]] + [float(np.dot(vec, self.voiceprint()))])
        return scores[0][1] if scores[0][0] >= next_best + self.VISITOR_CLEAR else None

    def knows(self, pid: int) -> bool:
        """Whether this card's voice is kept."""
        return pid in self._known() and self._known()[pid][0].exists()

    def _known(self) -> dict:
        """card id: (its file, its voiceprint, sentences kept, turns learned)."""
        if self._visitors is None:
            known = {}
            for path in (self.cfg.data_dir / "voices").glob("*.npz"):
                try:
                    with np.load(path, allow_pickle=False) as z:
                        if str(z["model"]) == self.model:
                            learned = z["learned"] if "learned" in z else ()
                            # Four sentences said in one sitting: what's learned since
                            # counts as much as they do from as many turns on.
                            known[int(path.stem)] = (path, _blend(z["voice"], learned, len(z["voice"])),
                                                     len(z["voice"]), len(learned))
                except Exception as e:
                    print(f"[voice id] couldn't read a visitor's voice ({e}).")
            self._visitors = known
        return self._visitors

    def _learn_trusted(self, verdict: Verdict) -> None:
        """A trusted person's clear turns refine their voiceprint, as the owner's do."""
        path = self.cfg.data_dir / "voices" / f"{int(verdict.person)}.npz"
        with self._file_lock:
            if not path.exists():
                return
            with np.load(path, allow_pickle=False) as z:
                kept = {k: z[k] for k in z.files}
            learned = [*kept.get("learned", ()), verdict.vec.astype(np.float32)][-self.MAX_LEARNED:]
            tmp = path.with_suffix(".tmp")
            with open(tmp, "wb") as f:
                np.savez(f, **{**kept, "learned": np.array(learned, dtype=np.float32)})
            tmp.replace(path)
        self._visitors = None

    def follower(self) -> "Follower | None":
        """For one recording: when the owner stops and someone else goes on."""
        return Follower(self._score, self.accept - 0.05) if self.ready else None

    def _score(self, audio: np.ndarray) -> float | None:
        speech, seconds = speech_only(audio)
        if seconds < 0.35:
            return None
        try:
            vec = self.embedder()(speech)
            return max(float(np.dot(vec, self.voiceprint())), self._nearest_trusted(vec)[0])
        except Exception:
            return None

    def approves(self, *audios: np.ndarray) -> Verdict:
        """Was this answer the owner's, on its own? Only the answers given
        to the question go in, never the request: judged together, the
        owner's long request outweighed anyone's short "yes" to it (16 Dec).
        you: `approve` or more over `approve_seconds` of speech or more;
        not you: under `reject` over `min_seconds`; else not sure (a lone
        "Yes." always is: too short to tell anyone by)."""
        v = self.check(*audios)
        if v.who == OFF:
            return v
        if self.yes_used and self.yes is not None and v.vec is not None:
            v.score = max(v.score, float(np.dot(v.vec, _mean(self.yes))))
        mine = v.person is None and v.score >= self.approve
        if v.seconds >= self.approve_seconds and (mine or self._theirs(v)):
            who = YOU
        elif v.seconds >= self.min_seconds and v.score < self.reject:
            who = NOT_YOU
        else:
            who = UNSURE
        return Verdict(who, v.score, v.seconds, v.ms, v.vec, v.person if who == YOU else None)

    def approves_request(self, verdict: Verdict | None) -> bool:
        """A request that is itself proof enough of the owner's voice (for
        "yes for everything", which skips the question): judged you, at
        `approve` or more, over `approve_seconds` of speech."""
        return (verdict is not None and verdict.who == YOU and verdict.seconds >= self.approve_seconds
                and (verdict.score >= self.approve if verdict.person is None else self._theirs(verdict)))

    def _bar(self, pid: int | None, bar: float) -> float:
        """One of the owner's bars, for a voice known less well than theirs."""
        return bar if pid is None else bar * max(0.8, self.quality(pid))

    def _theirs(self, v: Verdict) -> bool:
        """Clear enough to approve a risky step: somebody trusted's."""
        return v.who == YOU and v.person is not None and v.score >= self._bar(v.person, self.approve)

    def submit(self, audio: np.ndarray, cut_in: bool = False) -> Future:
        """check(audio) on the worker, so the caller never waits for it."""
        if self._pool is None:
            self._pool = ThreadPoolExecutor(max_workers=1, thread_name_prefix="voice-id")
        return self._pool.submit(self.check, audio, cut_in=cut_in)

    # -- learning -------------------------------------------------------
    def consider(self, verdict: Verdict) -> bool:
        """Learn from a turn JARVIS is confident was the owner's: a long
        request (`learn_seconds`) scored at `learn_score` or more. Only
        requests listened to normally get here (no JARVIS echo in them)."""
        if (not self.learning or verdict.who != YOU or verdict.vec is None or verdict.seconds < self.learn_seconds
                or verdict.score < self._bar(verdict.person, self.learn_score)
                or not self._clearly(verdict)):
            return False
        if verdict.person is not None:
            threading.Thread(target=self._learn_trusted, args=(verdict,), daemon=True, name="voice-id-save").start()
            return True
        with self._lock:
            self.learned.append(verdict.vec.astype(np.float32))
            del self.learned[: -self.MAX_LEARNED]
            self._print = None
            if self._save_queued:           # one save covers a burst
                return True
            self._save_queued = True
        threading.Thread(target=self._save_quietly, daemon=True, name="voice-id-save").start()
        return True

    def _clearly(self, v: Verdict) -> bool:
        """Theirs and nobody else's JARVIS knows: what's learned stays learned."""
        seen = {None: float(np.dot(v.vec, self.voiceprint())), **self._scores(v.vec)}
        return all(v.score >= s + self.VISITOR_CLEAR for pid, s in seen.items() if pid != v.person)

    def _save_quietly(self) -> None:
        time.sleep(0.3)
        with self._lock:
            self._save_queued = False
        try:
            self.save_profile()
        except Exception as e:
            print(f"[voice id] couldn't save the voiceprint ({e}).")

    # -- enrolment ------------------------------------------------------
    def enrol(self, sentences: list[np.ndarray], short: list[np.ndarray] = ()) -> dict:
        """A new voiceprint from the enrolment sentences (each at least a
        second of speech). Learned turns are cleared: they belonged to the
        old one. Returns how well the sentences agree with each other (each
        against the rest) and how the short answers score, for the report."""
        emb = self.embedder()
        vecs, lengths = [], []
        for a in sentences:
            speech, seconds = speech_only(a)
            if seconds >= 1.0:
                vecs.append(emb(speech))
                lengths.append(seconds)
        if len(vecs) < 3:
            raise ValueError(f"only {len(vecs)} sentences had enough speech; at least 3 are needed")
        m = np.array(vecs, dtype=np.float32)
        loo = []
        for i in range(len(m)):
            rest = np.delete(m, i, axis=0).mean(axis=0)
            loo.append(float(np.dot(m[i], rest / (np.linalg.norm(rest) + 1e-9))))
        with self._lock:
            self.enrolled, self.learned, self._print = m, [], None
            self.yes, self.yes_used = None, False
            self.enrolled_at = time.strftime("%Y-%m-%d %H:%M")
        shorts = []
        for a in short:
            speech, seconds = speech_only(a)
            if seconds >= 0.2:
                shorts.append(round(float(np.dot(emb(speech), self.voiceprint())), 2))
        self.save_profile()
        return {"sentences": len(m), "seconds": round(sum(lengths), 1),
                "agreement": [round(x, 2) for x in loo], "short": shorts}

    def enrol_yes(self, takes: list[np.ndarray], guest: list[np.ndarray] = ()) -> dict:
        """A voiceprint of the owner's "Yes, go ahead.", for approvals: so
        short a phrase scores lower against ordinary speech. The same words
        also make other people sound more alike, so it's used only when the
        owner's takes agree clearly above the bar (YES_MARGIN) and a guest
        saying them stays as clearly below it; until then it's only kept.
        Returns the scores and why it isn't used."""
        emb = self.embedder()

        def vectors(clips):
            parts = [speech_only(a) for a in clips if a is not None]
            return np.array([emb(x) for x, seconds in parts if seconds >= self.approve_seconds],
                            dtype=np.float32)

        mine, theirs = vectors(takes), vectors(guest)
        if len(mine) < 3:
            raise ValueError(f"only {len(mine)} takes had enough speech; at least 3 are needed")
        own = [float(np.dot(mine[i], _mean(np.delete(mine, i, axis=0)))) for i in range(len(mine))]
        others = [float(np.dot(v, _mean(mine))) for v in theirs]
        why = ""
        if min(own) < self.approve + YES_MARGIN:
            why = "your takes differ too much from each other"
        elif len(others) < 2:
            why = "nobody else has tried it yet"
        elif max(others) > self.approve - YES_MARGIN:
            why = "it can't tell your guest's from yours clearly enough"
        with self._lock:
            self.yes, self.yes_used = mine, not why
        self.save_profile()
        return {"used": not why, "why": why, "own": [round(x, 2) for x in own],
                "guest": [round(x, 2) for x in others]}

    # -- the record -----------------------------------------------------
    def log(self, context: str, verdict: Verdict, text: str = "") -> None:
        """data/speaker.log: one line per decision, so a wrong call can be
        traced (like confirmations.log)."""
        if verdict.who == OFF:
            return
        try:
            with open(self.log_file, "a", encoding="utf-8") as f:
                who = verdict.who + (f" (person {verdict.person})" if verdict.person is not None else "")
                f.write(f"{time.strftime('%Y-%m-%d %H:%M:%S')}\t{context}\t{who}\t"
                        f"{verdict.score:.3f}\t{verdict.seconds:.1f} s\t{verdict.ms:.0f} ms\t"
                        f"{text[:80]!r}" + (f"\t{verdict.loud:.0f} dB" if verdict.loud else "") + "\n")
        except Exception:
            pass

    def warm(self) -> None:
        """Load the model and run it once, off the start-up path (the first
        run in a process is the slow one)."""
        if not self.ready:
            return

        def run() -> None:
            try:
                self.embedder()(np.random.default_rng(0).normal(0, 0.01, SAMPLE_RATE * 2)
                                .astype(np.float32))
            except Exception as e:
                print(f"[voice id] the voiceprint model didn't load ({e}).")

        threading.Thread(target=run, daemon=True, name="voice-id-warm").start()
