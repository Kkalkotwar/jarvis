"""JARVIS's ears: wake word detection + speech-to-text.

Wake word  -> openWakeWord (pretrained "hey_jarvis" model), fully local and free.
Transcribe -> faster-whisper, running locally on your CPU. Free and private.
"""

from __future__ import annotations

import queue
import sys
import time
import warnings

import numpy as np

# sounddevice's internal buffer reshaping (`data.shape = -1, channels`) uses
# an in-place assignment NumPy 2.5+ deprecates — fires on every audio block,
# harmless but floods the console. Not our code to fix; just silence it.
warnings.filterwarnings("ignore", category=DeprecationWarning, module="sounddevice")

SAMPLE_RATE = 16000
BLOCK = 1024  # ~64 ms per block


def collapse_repeats(text: str) -> str:
    """Drop an immediate repeat of a sentence, or of a run of up to three:
    Whisper's looping failure on unclear audio ("I'm going. I'm going.").
    Real speech almost never repeats itself word for word like that."""
    import re

    out: list[str] = []
    for sentence in re.split(r"(?<=[.!?])\s+", text.strip()):
        out.append(sentence)
        for k in (1, 2, 3):
            if len(out) >= 2 * k and \
                    [s.lower() for s in out[-k:]] == [s.lower() for s in out[-2 * k:-k]]:
                del out[-k:]
                break
    return " ".join(out)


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


class Endpointer:
    """Decides, one audio block at a time, when an utterance starts and ends.
    No audio I/O in here, so tests can feed it synthetic or recorded blocks.

    - Speech starts once `start_blocks` of the last 3 blocks are speech, so a
      single click (the Enter key in push mode) can't start it.
    - The ~0.3 s before the start is kept, so the first syllable isn't lost.
    - It ends after `silence_seconds` without speech (audio time, not wall
      clock), gives up if nobody speaks within `wait_seconds`, and stops
      at `max_seconds` regardless."""

    def __init__(self, is_speech, block_seconds: float, silence_seconds: float,
                 wait_seconds: float, max_seconds: float,
                 start_blocks: int = 2, preroll_blocks: int = 5):
        from collections import deque

        self.is_speech = is_speech
        self.block_seconds = block_seconds
        self.silence_seconds = silence_seconds
        self.wait_seconds = wait_seconds
        self.max_seconds = max_seconds
        self.start_blocks = start_blocks
        self._recent = deque(maxlen=3)
        self._preroll = deque(maxlen=preroll_blocks)
        self.chunks: list[np.ndarray] = []
        self.started = False
        self.elapsed = 0.0
        self._quiet = 0.0

    def feed(self, block: np.ndarray) -> bool:
        """Take one block; True means stop recording now."""
        speech = bool(self.is_speech(block))
        self.elapsed += self.block_seconds
        if not self.started:
            self._preroll.append(block)
            self._recent.append(speech)
            if sum(self._recent) >= self.start_blocks:
                self.started = True
                self.chunks.extend(self._preroll)
            elif self.elapsed >= self.wait_seconds:
                return True                      # nobody spoke
        else:
            self.chunks.append(block)
            self._quiet = 0.0 if speech else self._quiet + self.block_seconds
            if self._quiet >= self.silence_seconds:
                return True
        return self.elapsed >= self.max_seconds

    def audio(self) -> np.ndarray | None:
        if not self.started or not self.chunks:
            return None
        return np.concatenate(self.chunks).ravel()


class Ears:
    def __init__(self, cfg, speaker=None):
        self.cfg = cfg
        self.speaker = speaker  # so we can ignore our own voice
        self.mode = cfg.get("wake_word.mode", "openwakeword")
        self.keyword = cfg.get("wake_word.keyword", "hey_jarvis")
        self.sensitivity = float(cfg.get("wake_word.sensitivity", 0.6))
        self.silence_seconds = float(cfg.get("voice.silence_seconds", 1.2))
        self.max_listen = float(cfg.get("voice.max_listen_seconds", 15))
        self.wait_for_speech = float(cfg.get("voice.wait_for_speech_seconds", 5))
        self.vad_threshold = float(cfg.get("voice.vad_threshold", 0.5))
        self.language = cfg.get("voice.language", "en")
        self.beam_size = int(cfg.get("voice.beam_size", 5))
        vocab = [cfg.assistant_name, *(cfg.get("voice.vocabulary", []) or [])]
        self.hotwords = ", ".join(dict.fromkeys(str(v) for v in vocab if v))

        self._whisper = None
        self._oww_model = None
        self._vad: SileroStream | None = None
        self._vad_failed = False
        self.noise_floor = 0.006  # updated by calibrate()

    # ------------------------------------------------------------------
    # Setup
    # ------------------------------------------------------------------
    def load_whisper(self):
        if self._whisper is None:
            from faster_whisper import WhisperModel

            size = self.cfg.get("voice.whisper_model", "base")
            print(f"[ears] loading whisper '{size}' (first run downloads it)...")
            self._whisper = WhisperModel(size, device="cpu", compute_type="int8")
            print("[ears] whisper ready.")
        return self._whisper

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
        import sounddevice as sd

        try:
            audio = sd.rec(int(seconds * SAMPLE_RATE), samplerate=SAMPLE_RATE,
                           channels=1, dtype="float32")
            sd.wait()
            usable = audio[: len(audio) // BLOCK * BLOCK].reshape(-1, BLOCK)
            rms = np.sqrt((usable ** 2).mean(axis=1))
            self.noise_floor = float(min(max(0.004, np.median(rms) * 3.0), 0.03))
            print(f"[ears] noise floor set to {self.noise_floor:.4f}")
        except Exception as e:
            print(f"[ears] calibration skipped ({e}); using default threshold.")

    def speech_test(self):
        """The per-block 'is someone talking?' check used while recording:
        Silero when it loads, otherwise loudness against the noise floor."""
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
            vad, threshold = self._vad, self.vad_threshold
            return lambda block: vad(block) >= threshold
        floor = self.noise_floor
        return lambda block: float(np.sqrt(np.mean(block ** 2))) > floor

    def speech_detected(self, duration: float = 0.15, factor: float = 1.6) -> bool:
        """Quick peek: is someone talking right now? Used to let the user
        interrupt JARVIS mid-reply in wake-word/always mode. Not tuned
        against real playback echo yet — the mic may pick up JARVIS's own
        voice from the speakers and false-trigger; raise `factor` if so."""
        import sounddevice as sd

        try:
            audio = sd.rec(int(duration * SAMPLE_RATE), samplerate=SAMPLE_RATE,
                           channels=1, dtype="float32")
            sd.wait()
            rms = float(np.sqrt(np.mean(audio ** 2)))
            return rms > self.noise_floor * factor
        except Exception:
            return False

    # ------------------------------------------------------------------
    # Wake word
    # ------------------------------------------------------------------
    def wait_for_wake(self) -> bool:
        """Block until the wake word is heard. Returns False on Ctrl-C."""
        if self.mode == "push":
            try:
                input("\n  [press ENTER to talk to Jarvis, Ctrl-C to quit] ")
                return True
            except (EOFError, KeyboardInterrupt):
                return False

        if self.mode == "always":
            return True

        import sounddevice as sd

        model = self._load_wake_model()
        chunk_size = 1280  # openWakeWord: 16kHz mono int16, 80ms chunks
        try:
            with sd.InputStream(
                samplerate=16000,
                blocksize=chunk_size,
                dtype="int16",
                channels=1,
            ) as stream:
                while True:
                    data, _ = stream.read(chunk_size)
                    # Don't wake on our own voice coming out of the speakers.
                    if self.speaker is not None and self.speaker.is_speaking.is_set():
                        continue
                    scores = model.predict(data[:, 0])
                    if max(scores.values(), default=0.0) >= self.sensitivity:
                        return True
        except KeyboardInterrupt:
            return False

    # ------------------------------------------------------------------
    # Recording + transcription
    # ------------------------------------------------------------------
    def record_until_silence(self) -> np.ndarray | None:
        """Record from the mic, stopping once you've stopped talking.
        None if nobody spoke within voice.wait_for_speech_seconds."""
        import sounddevice as sd

        q: "queue.Queue[np.ndarray]" = queue.Queue()

        def cb(indata, frames, time_info, status):
            q.put(indata[:, 0].copy())

        ep = Endpointer(self.speech_test(), BLOCK / SAMPLE_RATE,
                        self.silence_seconds, self.wait_for_speech, self.max_listen)
        # Wall-clock backstop in case the device stops delivering audio.
        deadline = time.time() + self.max_listen + 3
        with sd.InputStream(samplerate=SAMPLE_RATE, blocksize=BLOCK,
                            channels=1, dtype="float32", callback=cb):
            while time.time() < deadline:
                try:
                    block = q.get(timeout=0.5)
                except queue.Empty:
                    continue
                if ep.feed(block):
                    break
        return ep.audio()

    def transcribe(self, audio: np.ndarray) -> str:
        """Speech to text. Beam search and a vocabulary hint (the assistant's
        name plus voice.vocabulary) fixed mishearings like 'jealous' for
        'Jarvis' and 'genocide' for 'generative design'; on this laptop they
        cost about 0.2 to 1 s per sentence."""
        model = self.load_whisper()
        segments, _info = model.transcribe(
            audio,
            language=self.language,
            beam_size=self.beam_size,
            vad_filter=True,
            condition_on_previous_text=False,
            hotwords=self.hotwords or None,
        )
        return collapse_repeats(" ".join(s.text.strip() for s in segments).strip())

    def listen(self) -> str:
        """Record one utterance and return the text. '' if nothing was said."""
        audio = self.record_until_silence()
        if audio is None or len(audio) < SAMPLE_RATE * 0.3:
            return ""
        return self.transcribe(audio)

    def close(self):
        self._oww_model = None
