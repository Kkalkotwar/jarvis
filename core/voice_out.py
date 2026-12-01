"""JARVIS's voice.

Default: edge-tts — free Microsoft neural voices, no API key, sounds excellent.
Sentences go over one connection kept open (core/live_voice.py), which is
two to five times faster here than edge-tts's connection per sentence.
Optional: ElevenLabs, if you put a key in .env and want the movie-grade version.
Fallback: the computer's own voice (Windows SAPI, macOS `say`, Linux
espeak), so JARVIS still speaks when the online voice is down. Microsoft
periodically changes what its service accepts, and an out-of-date edge-tts
then gets "403 Invalid response status" until it's upgraded.
"""

from __future__ import annotations

import asyncio
import os
import re
import shutil
import subprocess
import tempfile
import threading
import time
from pathlib import Path

os.environ.setdefault("PYGAME_HIDE_SUPPORT_PROMPT", "1")  # no banner in the console

EDGE_RETRY_SECONDS = 600   # after edge-tts fails, use the system voice this long
# After the live connection (core/live_voice.py) fails this many sentences
# in a row, go without it this long.
LIVE_MAX_FAILURES = 3
LIVE_RETRY_SECONDS = 600
# Without the live connection, each sentence opens its own: ~0.85 s while
# recently used, ~3 s when cold, ~6 s on the first call in a process.
# EDGE_WARM_SECONDS is for the start-up warm-up only.
EDGE_WARM_SECONDS = 10
# How long it stays warm after a request finishes (1 Dec 2026, same
# sentence each time): right after 0.97 s, 1.5 s after 0.86 s, 4 s after
# 2.93 s, cold again. Likely the company proxy (a 1 ms TCP connect showed
# one intercepting) keeping its connection out to Microsoft only briefly.
# So without the live connection, jarvis.py keeps it warm with a request
# at least this often while a reply is on its way.
EDGE_STAYS_WARM_SECONDS = 1.5

# Hindi and Marathi share the Devanagari script; these common words tell
# them apart (plus ळ, frequent in Marathi and almost absent from Hindi).
_DEVANAGARI = re.compile(r"[ऀ-ॿ]")
_MARATHI_WORDS = {"आहे", "आहेत", "नाही", "मी", "मला", "तुम्ही", "तुम्हाला", "तुमच्या",
                  "आणि", "करू", "सांगा", "होय", "काय", "कसे", "आम्ही", "आपण",
                  "झाले", "केले", "आता", "मध्ये", "आहोत", "नको"}
_HINDI_WORDS = {"है", "हैं", "नहीं", "मैं", "मुझे", "आप", "आपको", "आपकी", "आपके",
                "और", "क्या", "कैसे", "हम", "हूँ", "हूं", "था", "थी", "गया", "किया",
                "अब", "का", "की", "के", "में", "से", "को"}


class Speaker:
    def __init__(self, cfg):
        self.cfg = cfg
        self.voice = cfg.get("voice.tts_voice", "en-GB-RyanNeural")
        # Devanagari sentences (Hindi or Marathi on request) go to these: the
        # English voice can't read that script at all.
        self.voices = {
            "hindi": cfg.get("voice.tts_voice_hindi", "hi-IN-MadhurNeural"),
            "marathi": cfg.get("voice.tts_voice_marathi", "mr-IN-ManoharNeural"),
        }
        self.rate = cfg.get("voice.tts_rate", "+0%")
        self.pitch = cfg.get("voice.tts_pitch", "+0Hz")
        self.enabled = bool(cfg.get("voice.enabled", True))

        self.eleven_key = cfg.secret("ELEVENLABS_API_KEY")
        self.eleven_voice = cfg.secret("ELEVENLABS_VOICE_ID")

        # True while audio is playing — the microphone checks this so
        # JARVIS never transcribes its own voice.
        self.is_speaking = threading.Event()

        self._mixer_ready = False
        self._lock = threading.Lock()
        self._edge_down_until = 0.0   # skip edge-tts until then (it just failed)
        self._proc = None             # a running macOS/Linux system-voice process
        self._last_edge = 0.0         # when edge-tts last finished a render
        self._warming = False
        self.last_route = None        # how the last sentence was made (--setup shows it)

        # One connection to Microsoft kept open between sentences: 0.35 to
        # 0.6 s a sentence instead of 0.9 to 3 s (see core/live_voice.py).
        self.live = None
        self._live_failures = 0
        self._live_off_until = 0.0
        if (self.enabled and cfg.get("voice.live_connection", True)
                and not (self.eleven_key and self.eleven_voice)):
            try:
                from core.live_voice import LiveVoice

                self.live = LiveVoice(float(cfg.get("voice.keep_connection_seconds", 300)))
            except Exception:
                self.live = None      # older/newer edge-tts: one connection per sentence

    # ------------------------------------------------------------------
    def _ensure_mixer(self) -> bool:
        if self._mixer_ready:
            return True
        try:
            import pygame

            pygame.mixer.init()
            self._mixer_ready = True
        except Exception as e:
            print(f"[voice] audio output unavailable ({e}); falling back to text.")
            self.enabled = False
        return self._mixer_ready

    # ------------------------------------------------------------------
    def voice_for(self, text: str) -> str:
        """The voice for one sentence: the configured English voice, unless
        the sentence is in Devanagari, which goes to the Hindi or Marathi
        voice (whichever language its words look like)."""
        if not _DEVANAGARI.search(text or ""):
            return self.voice
        words = set(re.findall(r"[ऀ-ॿ]+", text))
        marathi = len(words & _MARATHI_WORDS) + text.count("ळ")
        hindi = len(words & _HINDI_WORDS)
        return (self.voices["marathi"] if marathi > hindi else self.voices["hindi"]) or self.voice

    async def _edge_to_file(self, text: str, out_path: Path, voice: str | None = None) -> None:
        import edge_tts

        comm = edge_tts.Communicate(
            text, voice or self.voice, rate=self.rate, pitch=self.pitch
        )
        await comm.save(str(out_path))

    def _elevenlabs_to_file(self, text: str, out_path: Path) -> bool:
        import requests

        url = f"https://api.elevenlabs.io/v1/text-to-speech/{self.eleven_voice}"
        try:
            r = requests.post(
                url,
                headers={
                    "xi-api-key": self.eleven_key,
                    "Content-Type": "application/json",
                },
                json={
                    "text": text,
                    "model_id": "eleven_turbo_v2_5",
                    "voice_settings": {"stability": 0.45, "similarity_boost": 0.8},
                },
                timeout=45,
            )
            r.raise_for_status()
            out_path.write_bytes(r.content)
            return True
        except Exception as e:
            print(f"[voice] ElevenLabs failed ({e}); using the free voice.")
            return False

    @staticmethod
    def _sapi_to_file(text: str, out_path: Path) -> None:
        """Windows' built-in voice, rendered to a WAV file (no network)."""
        import comtypes
        import comtypes.client

        comtypes.CoInitialize()      # COM must be initialised on each thread
        try:
            voice = comtypes.client.CreateObject("SAPI.SpVoice")
            stream = comtypes.client.CreateObject("SAPI.SpFileStream")
            fmt = comtypes.client.CreateObject("SAPI.SpAudioFormat")
            fmt.Type = 22            # SAFT22kHz16BitMono
            stream.Format = fmt
            stream.Open(str(out_path), 3)   # SSFMCreateForWrite
            voice.AudioOutputStream = stream
            voice.Speak(text)
            stream.Close()
        finally:
            comtypes.CoUninitialize()

    def render(self, text: str, base: Path) -> Path:
        """Turn text into an audio file next to `base` (no extension) and
        return its path. Tries ElevenLabs (if set up), then Microsoft's voice
        (over the live connection, else a connection of its own), then the
        Windows voice. Raises if none of them work."""
        if self.eleven_key and self.eleven_voice:
            out = base.with_suffix(".mp3")
            if self._elevenlabs_to_file(text, out):
                self.last_route = "elevenlabs"
                return out
        if time.time() >= self._edge_down_until:
            out = base.with_suffix(".mp3")
            voice = self.voice_for(text)
            if self._live_ready():
                try:
                    out.write_bytes(self.live.synthesize(text, voice, self.rate, self.pitch))
                    self._live_failures = 0
                    self._last_edge = time.time()
                    self.last_route = "live"
                    return out
                except Exception as e:
                    self._live_failed(e)
            try:
                asyncio.run(self._edge_to_file(text, out, voice))
                self._last_edge = time.time()
                self.last_route = "edge"
                return out
            except Exception as e:
                self._edge_down_until = time.time() + EDGE_RETRY_SECONDS
                print(f"[voice] Microsoft's online voice failed ({str(e)[:90]}). "
                      f"Using this computer's voice for the next "
                      f"{EDGE_RETRY_SECONDS // 60} minutes. If this keeps "
                      f"happening, run: pip install -U edge-tts")
        if os.name == "nt":
            out = base.with_suffix(".wav")
            self._sapi_to_file(text, out)
            self.last_route = "system"
            return out
        raise RuntimeError("the online voice is unavailable")

    def _live_ready(self) -> bool:
        return self.live is not None and time.time() >= self._live_off_until

    def _live_failed(self, exc: Exception) -> None:
        """A sentence the live connection couldn't make goes the old way.
        A text too long for one request isn't the connection's fault; a few
        failures in a row (Microsoft changed something?) bench it."""
        from core.live_voice import TooLong

        if isinstance(exc, TooLong):
            return
        self._live_failures += 1
        if self._live_failures >= LIVE_MAX_FAILURES:
            self._live_failures = 0
            self._live_off_until = time.time() + LIVE_RETRY_SECONDS
            print(f"[voice] the open connection to Microsoft's voice keeps failing "
                  f"({str(exc)[:80]}); opening one per sentence for the next "
                  f"{LIVE_RETRY_SECONDS // 60} minutes, which is slower.")

    @property
    def needs_warm_loop(self) -> bool:
        """True when sentences open their own connection, which goes cold
        within seconds and needs jarvis.py's repeated warm-ups. The live
        connection stays warm by itself."""
        return not self._live_ready()

    def open_connection(self) -> None:
        """Have the live connection open before a reply needs it (when a
        conversation starts). Returns at once; does nothing without it."""
        if self.enabled and self._live_ready() and time.time() >= self._edge_down_until:
            self.live.open()

    def close(self) -> None:
        if self.live is not None:
            self.live.close()

    def warm_up(self, max_idle: float = EDGE_WARM_SECONDS) -> None:
        """Make the next sentence fast. With the live connection, that's
        opening it. Without, if the online voice has been idle over
        `max_idle` seconds, render a throwaway word in the background so the
        next real sentence takes ~0.9 s instead of ~2.9 (jarvis.py's
        _keep_voice_warm repeats this, with max_idle=EDGE_STAYS_WARM_SECONDS,
        until the reply's first sentence is being synthesised)."""
        if self._live_ready():
            self.open_connection()
            return
        if (not self.enabled or self._warming or (self.eleven_key and self.eleven_voice)
                or time.time() - self._last_edge < max_idle
                or time.time() < self._edge_down_until):
            return
        self._warming = True

        def run() -> None:
            out = Path(tempfile.gettempdir()) / f"jarvis_warmup_{os.getpid()}.mp3"
            try:
                asyncio.run(self._edge_to_file("Ready.", out))
                self._last_edge = time.time()
            except Exception:
                pass              # a real render will fall back and report it
            finally:
                self._warming = False
                try:
                    out.unlink(missing_ok=True)
                except Exception:
                    pass

        threading.Thread(target=run, daemon=True, name="tts-warmup").start()

    def _say_with_system_voice(self, text: str) -> bool:
        """macOS / Linux fallback: speak through `say` or espeak directly."""
        exe = shutil.which("say") or shutil.which("espeak-ng") or shutil.which("espeak")
        if not exe:
            return False
        self.is_speaking.set()
        try:
            self._proc = subprocess.Popen([exe, text])
            self._proc.wait()
        finally:
            self._proc = None
            self.is_speaking.clear()
        return True

    # ------------------------------------------------------------------
    def say(self, text: str) -> None:
        """Speak the text. Blocks until finished, so replies don't overlap."""
        text = (text or "").strip()
        if not text:
            return

        if not self.enabled or not self._ensure_mixer():
            return

        with self._lock:
            base = Path(tempfile.gettempdir()) / f"jarvis_tts_{os.getpid()}"
            audio = None
            try:
                try:
                    audio = self.render(text, base)
                except Exception as e:
                    if not self._say_with_system_voice(text):
                        print(f"[voice] couldn't speak that ({e}).")
                    return

                self.is_speaking.set()
                self.play_file(audio)
            except Exception as e:
                print(f"[voice] couldn't speak that ({e}).")
            finally:
                self.is_speaking.clear()
                if audio is not None:
                    try:
                        audio.unlink(missing_ok=True)
                    except Exception:
                        pass

    def play_file(self, audio: Path) -> None:
        """Play one rendered file, blocking until it ends or stop() cuts it
        off. The caller holds self._lock and manages is_speaking."""
        import pygame

        pygame.mixer.music.load(str(audio))
        pygame.mixer.music.play()
        while pygame.mixer.music.get_busy():
            pygame.time.Clock().tick(30)
        pygame.mixer.music.unload()

    def stop(self) -> None:
        try:
            import pygame

            pygame.mixer.music.stop()
        except Exception:
            pass
        proc = self._proc
        if proc is not None:
            try:
                proc.terminate()
            except Exception:
                pass
        self.is_speaking.clear()


class SpeechQueue:
    """Speaks sentences in order as they arrive (Phase 2, streaming replies).

    One worker turns sentence N+1 into audio while the other plays sentence
    N, so a reply starts talking as soon as its first sentence exists and
    has no gaps between sentences. Microsoft's voice takes about a second
    per sentence, less than a sentence takes to say, so synthesis keeps
    ahead of playback.

    stop() drops everything queued and cuts off the current sentence (for
    interrupting). Speaker.is_speaking stays set from the first queued
    sentence until the last one finishes, gaps included, so the wake word
    never hears JARVIS between sentences.

    on_start, if set, is called with each sentence's text the moment it
    starts playing: jarvis.py prints it there, so the text on screen keeps
    pace with the voice instead of appearing after the whole reply."""

    def __init__(self, speaker: Speaker):
        import queue

        self.speaker = speaker
        self._texts: queue.Queue = queue.Queue()
        self._audio: queue.Queue = queue.Queue()
        self._lock = threading.Lock()
        self._generation = 0        # bumped by stop(); older items are dropped
        self._pending = 0
        self._idle = threading.Event()
        self._idle.set()
        self._count = 0
        self.turn_started: float | None = None   # perf_counter() at start_turn()
        self.first_audio: float | None = None    # start_turn() -> first sentence playing
        self.on_start = None
        threading.Thread(target=self._render_loop, daemon=True, name="tts-render").start()
        threading.Thread(target=self._play_loop, daemon=True, name="tts-play").start()

    @property
    def busy(self) -> bool:
        return not self._idle.is_set()

    def start_turn(self) -> None:
        """Start the clock for first_audio (time to the first spoken word)."""
        self.turn_started = time.perf_counter()
        self.first_audio = None

    def say(self, text: str, audio: Path | None = None, keep: bool = False) -> bool:
        """Queue one sentence. `audio` is a file already rendered for it (a
        cached acknowledgement), kept afterwards if `keep`. Returns False
        when there's no voice to speak with, so the caller can show the
        text instead."""
        text = (text or "").strip()
        if not text or not self.speaker.enabled or not self.speaker._ensure_mixer():
            return False
        with self._lock:
            self._pending += 1
            self._idle.clear()
            generation = self._generation
        self.speaker.is_speaking.set()
        self._texts.put((generation, text, audio, keep))
        return True

    def wait_idle(self, timeout: float | None = None) -> bool:
        return self._idle.wait(timeout)

    def stop(self) -> None:
        with self._lock:
            self._generation += 1
        self.speaker.stop()

    def _finished_one(self) -> None:
        with self._lock:
            self._pending = max(0, self._pending - 1)
            if self._pending == 0:
                self._idle.set()
                self.speaker.is_speaking.clear()

    def _render_loop(self) -> None:
        while True:
            generation, text, audio, keep = self._texts.get()
            if generation != self._generation:
                self._finished_one()
                continue
            if audio is None:
                self._count += 1
                base = Path(tempfile.gettempdir()) / f"jarvis_tts_{os.getpid()}_{self._count}"
                keep = False
                try:
                    audio = self.speaker.render(text, base)
                except Exception:
                    audio = None       # the play loop tries the system voice instead
            self._audio.put((generation, audio, text, keep))

    def _play_loop(self) -> None:
        while True:
            generation, audio, text, keep = self._audio.get()
            try:
                if generation == self._generation:
                    if self.first_audio is None and self.turn_started is not None:
                        self.first_audio = time.perf_counter() - self.turn_started
                    if self.on_start is not None:
                        try:
                            self.on_start(text)
                        except Exception:
                            pass
                    with self.speaker._lock:
                        self.speaker.is_speaking.set()
                        if audio is not None:
                            self.speaker.play_file(audio)
                        elif not self.speaker._say_with_system_voice(text):
                            print("[voice] couldn't speak that sentence.")
            except Exception as e:
                print(f"[voice] couldn't speak that ({e}).")
            finally:
                if audio is not None and not keep:
                    try:
                        audio.unlink(missing_ok=True)
                    except Exception:
                        pass
                self._finished_one()
