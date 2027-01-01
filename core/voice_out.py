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
from types import SimpleNamespace

os.environ.setdefault("PYGAME_HIDE_SUPPORT_PROMPT", "1")  # no banner in the console

EDGE_RETRY_SECONDS = 600   # after Microsoft refuses edge-tts (403), system voice this long
EDGE_BLIP_SECONDS = 120    # after a connection error or timeout, this long
# Microsoft's voices fail one at a time. On 2 Dec 2026 the Hindi voice
# (hi-IN-MadhurNeural) failed a third of sentences, whatever the speed and
# pitch: no audio, or Microsoft closing the connection after ~3 s. Brian (a
# multilingual voice that reads Hindi and Marathi) and Swara answered all 24
# of the same sentences. Benching the whole online voice for that had left
# every Hindi reply silent (Windows has no Hindi voice) and English robotic.
# So each language has backup voices (voice.tts_backup_voices): a sentence
# one voice can't make goes straight to the next, and the voice that failed
# rests for VOICE_REST_SECONDS, doubling while it keeps failing.
VOICE_REST_SECONDS = 300
VOICE_REST_MAX = 3600
DEFAULT_BACKUP_VOICES = {
    "english": ["en-GB-ThomasNeural"],
    "hindi": ["en-US-BrianMultilingualNeural", "en-AU-WilliamMultilingualNeural"],
    "marathi": ["en-US-BrianMultilingualNeural", "en-AU-WilliamMultilingualNeural"],
}
# Sentences in a row that no voice could make before Microsoft's service
# counts as down (it changed something), not one voice being busy.
NO_AUDIO_MAX = 3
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
# With no telling word ("नक्कीच बॉस." was read by the Hindi voice before
# नक्कीच was listed), the sentence's end decides: Hindi ends with the danda,
# Gemini's Marathi with a full stop; then the previous sentence's language.
_DEVANAGARI = re.compile(r"[ऀ-ॿ]")
_MARATHI_WORDS = {"आहे", "आहेत", "आहात", "आहोत", "आहेस", "नाही", "मी", "मला", "तुम्ही",
                  "तुम्हाला", "तुमच्या", "तुमचा", "तुमची", "तुमचे", "आणि", "करू", "सांगा",
                  "होय", "काय", "कसे", "कसा", "कशी", "आम्ही", "आपण", "आपल्याला", "आपला",
                  "आपली", "आपले", "आपल्या", "माझा", "माझी", "माझे", "माझ्या", "झाले",
                  "केले", "आता", "आतापासून", "मध्ये", "नको", "नक्कीच", "नक्की", "मदत",
                  "बोलूया", "बोला", "बोलत", "मराठीत", "करतो", "करते", "सांगतो", "काही",
                  "खूप", "पाहिजे", "शकतो", "शकते", "चला", "होईल", "हवी", "हवे"}
_HINDI_WORDS = {"है", "हैं", "नहीं", "मैं", "मुझे", "आप", "आपको", "आपकी", "आपके",
                "और", "क्या", "कैसे", "हम", "हूँ", "हूं", "था", "थी", "गया", "किया",
                "अब", "का", "की", "के", "में", "से", "को", "हाँ", "हां", "जी", "भी",
                "लिए", "सकता", "सकती", "सकते", "रहा", "रही", "रहे", "बताइए", "करूँगा",
                "करूंगा", "मदद", "हिंदी"}


class NoSystemVoice(RuntimeError):
    """The computer's own voice can't read this text (no voice installed
    for its language)."""


class KokoroVoice:
    """The offline backup voice (Phase 6): Kokoro-82M on this laptop, a
    natural British voice instead of the robotic Windows one when
    Microsoft's voices don't answer. English only.

    Too slow to be the main voice here (measured 10 Dec 2026, fp32 model,
    bm_george: ~2.2 s a sentence against Ryan's ~0.9 s over the open
    connection; ~0.6x real time, so a reply keeps flowing once it starts;
    the int8 model was 2.2x real time, slower than playback). Loading takes
    ~2 s and ~400 MB of memory, so it's loaded on a background thread a
    while after start-up (voice.backup_load_after_seconds), not on demand.
    Files: data/models/kokoro/ (see --setup), package kokoro-onnx."""

    def __init__(self, cfg):
        from core.config import ROOT

        folder = Path(str(cfg.get("voice.kokoro_folder", "") or (ROOT / "data" / "models" / "kokoro")))
        self.model = folder / "kokoro-v1.0.onnx"
        self.voices = folder / "voices-v1.0.bin"
        self.voice = str(cfg.get("voice.kokoro_voice", "bm_george"))
        self.speed = float(cfg.get("voice.kokoro_speed", 1.0))
        self._engine = None
        self._lock = threading.Lock()
        self.failed: str | None = None

    def installed(self) -> bool:
        import importlib.util

        return (self.model.exists() and self.voices.exists()
                and importlib.util.find_spec("kokoro_onnx") is not None)

    @property
    def ready(self) -> bool:
        return self._engine is not None

    def load(self) -> bool:
        with self._lock:
            if self._engine is not None or self.failed:
                return self._engine is not None
            try:
                from kokoro_onnx import Kokoro

                self._engine = Kokoro(str(self.model), str(self.voices))
                self._engine.create("Ready.", voice=self.voice, lang="en-gb")   # warm
            except Exception as e:
                self.failed = f"{type(e).__name__}: {e}"
                self._engine = None
            return self._engine is not None

    def to_file(self, text: str, out_path: Path, fx: float = 0.0) -> Path:
        """One sentence as a WAV, with the AI colour at strength `fx`."""
        from core import voice_fx

        with self._lock:
            samples, sr = self._engine.create(text, voice=self.voice, speed=self.speed,
                                              lang="en-gb")
        return voice_fx.write_wav(out_path, voice_fx.colour(samples, sr, fx), sr)


def _no_audio(exc: Exception) -> bool:
    """Microsoft answered but sent no audio: edge-tts's NoAudioReceived, or
    the live connection's 'Microsoft sent no audio'."""
    return type(exc).__name__ == "NoAudioReceived" or "no audio" in str(exc).lower()


def _voice_trouble(exc: Exception) -> bool:
    """A failure of the voice asked for rather than of the service: no
    audio, or Microsoft closing the connection on that request (what the
    failing Hindi voice did). Another voice may well answer."""
    return _no_audio(exc) or "closed the voice connection" in str(exc).lower()


class Speaker:
    def __init__(self, cfg):
        self.cfg = cfg
        self.voice = cfg.get("voice.tts_voice", "en-GB-RyanNeural")
        # Devanagari sentences (Hindi or Marathi on request) go to these: the
        # English voice can't read that script at all.
        self.voices = {
            "english": self.voice,
            "hindi": cfg.get("voice.tts_voice_hindi", "mr-IN-ManoharNeural"),
            "marathi": cfg.get("voice.tts_voice_marathi", "mr-IN-ManoharNeural"),
        }
        backups = cfg.get("voice.tts_backup_voices", None)
        if not isinstance(backups, dict):
            backups = DEFAULT_BACKUP_VOICES
        self.backups = {lang: [str(v) for v in (backups.get(lang) or []) if v]
                        for lang in self.voices}
        # The language replies are in (Brain.language), once jarvis.py
        # connects it: Devanagari is then read in that language's voice.
        self.language_source = None
        self._resting: dict[str, float] = {}   # voice -> not tried first until then
        self._strikes: dict[str, int] = {}     # voice -> failures this session
        self.rate = cfg.get("voice.tts_rate", "+0%")
        self.pitch = cfg.get("voice.tts_pitch", "+0Hz")
        self.enabled = bool(cfg.get("voice.enabled", True))
        # The "AI colour" (core/voice_fx.py): 0 = off.
        self.fx = max(0.0, float(cfg.get("voice.ai_filter", 0) or 0))
        # Silence kept after each sentence (voice_fx.trim, on coloured clips).
        self.gap = max(0.0, float(cfg.get("voice.sentence_gap_seconds", 0.3)))
        # The offline backup when Microsoft's voices don't answer: Kokoro
        # (voice.backup_voice: kokoro), loaded by prepare_extras(); Windows'
        # own voice if it's missing or not loaded yet.
        self.kokoro = None
        if self.enabled and str(cfg.get("voice.backup_voice", "kokoro")).lower() == "kokoro":
            k = KokoroVoice(cfg)
            if k.installed():
                self.kokoro = k

        self.eleven_key = cfg.secret("ELEVENLABS_API_KEY")
        self.eleven_voice = cfg.secret("ELEVENLABS_VOICE_ID")

        # True while audio is playing — the microphone checks this so
        # JARVIS never transcribes its own voice.
        self.is_speaking = threading.Event()
        # Interrupt by voice (core/echo.py): Ears sets `echo` to its
        # EchoGuard, which is told what plays and when. _gain is JARVIS's own
        # playback volume, lowered while it checks it heard the user (pygame
        # resets it at every load, so it's applied each time).
        self.echo = None
        self._gain = 1.0
        self._paused = threading.Event()
        self._decoded: dict = {}      # path -> samples, for clips played again (acks)

        self._mixer_ready = False
        self.sounds = bool(cfg.get("window.sounds", True))      # core/sounds.py
        self.sounds_dir = cfg.data_dir / "sounds"
        self._lock = threading.Lock()
        self._edge_down_until = 0.0   # skip edge-tts until then (it just failed)
        self._no_audio = 0            # sentences in a row no voice could make
        self._last_indic = None       # language of the last Devanagari sentence
        self._warned: dict[str, float] = {}   # voice warning -> when last printed
        self._proc = None             # a running macOS/Linux system-voice process
        self._last_edge = 0.0         # when edge-tts last finished a render
        self._warming = False
        self.last_route = None        # how the last sentence was made (--setup shows it)
        self.last_voice = None        # and which Microsoft voice made it
        # The same, per thread: sentences, acknowledgements and say() render
        # on different threads, and the voice cache must know which voice
        # made THIS clip before keeping it (core/voice_cache.py).
        self._made = threading.local()
        # Layer 1 of the cache (Phase 9): sentences said before play from
        # disk. Set by jarvis.py; None (tests, --setup) renders as before.
        self.clips = None

        # One connection to Microsoft kept open between sentences: 0.35 to
        # 0.6 s a sentence instead of 0.9 to 3 s (see core/live_voice.py).
        self.live = None
        self._live_failures = 0
        self._live_off_until = 0.0
        if (self.enabled and cfg.get("voice.live_connection", True)
                and not (self.eleven_key and self.eleven_voice)):
            try:
                from core.live_voice import LiveVoice, TwoLines

                keep, after = float(cfg.get("voice.keep_connection_seconds", 300)), float(cfg.get("voice.second_line_after_seconds", 0.35))
                self.live = TwoLines(LiveVoice(keep), LiveVoice(keep), after) if after > 0 else LiveVoice(keep)
            except Exception:
                self.live = None      # older/newer edge-tts: one connection per sentence

    # ------------------------------------------------------------------
    def prepare_extras(self, quiet=None, every: float = 1.0) -> None:
        """At voice-mode start-up, on background threads: the AI colour's
        imports (~2.5 s the first time, done well before the first sentence)
        and, voice.backup_load_after_seconds later, the Kokoro backup voice
        (2-13 s, ~400 MB), so neither lands on a reply. With `quiet()`, the
        backup voice also waits until that's true: loading it made Whisper
        take 2.2 s instead of 0.8, on the first request (28 Dec)."""
        if not self.enabled:
            return
        if self.fx > 0:
            from core import voice_fx

            threading.Thread(target=voice_fx.warm, args=(self.fx,), daemon=True,
                             name="voice-fx-warm").start()
        if self.kokoro is not None:
            def load() -> None:
                time.sleep(float(self.cfg.get("voice.backup_load_after_seconds", 20)))
                while quiet is not None and not quiet():
                    time.sleep(every)
                self.kokoro.load()

            threading.Thread(target=load, daemon=True, name="kokoro-load").start()

    def follow_device(self) -> None:
        """Windows' default speakers changed: play the next sentence there."""
        end = time.monotonic() + 60
        while self.is_speaking.is_set() and time.monotonic() < end:
            time.sleep(0.1)
        try:
            import pygame

            if self._mixer_ready:
                pygame.mixer.quit()
                self._mixer_ready = False
                self._ensure_mixer()
        except Exception as e:
            print(f"[voice] couldn't move to the new speakers ({e})")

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
    def language_of(self, text: str) -> str:
        """english, hindi or marathi: how one sentence is to be spoken.
        Devanagari follows the language the user chose (Brain.language, via
        language_source). Otherwise its words decide; with no telling word,
        a danda means Hindi, then the previous Devanagari sentence's
        language carries on, then a full stop means Marathi."""
        if not _DEVANAGARI.search(text or ""):
            return "english"
        chosen = None
        if callable(self.language_source):
            try:
                chosen = self.language_source()
            except Exception:
                chosen = None
        if chosen in ("hindi", "marathi"):
            lang = chosen
        else:
            words = set(re.findall(r"[ऀ-ॿ]+", text))
            marathi = len(words & _MARATHI_WORDS) + text.count("ळ")
            hindi = len(words & _HINDI_WORDS)
            end = text.rstrip()[-1:]
            if marathi != hindi:
                lang = "marathi" if marathi > hindi else "hindi"
            elif end == "।":
                lang = "hindi"
            elif self._last_indic:
                lang = self._last_indic
            else:
                lang = "marathi" if end == "." else "hindi"
        self._last_indic = lang
        return lang

    def voice_for(self, text: str) -> str:
        """The first-choice voice for one sentence."""
        return self.voices.get(self.language_of(text)) or self.voice

    def voice_chain(self, text: str) -> list[str]:
        """The voices to try for one sentence, in order: its language's own,
        then that language's backups. A voice resting after a failure goes
        to the back, still there as a last resort."""
        lang = self.language_of(text)
        chain = list(dict.fromkeys(
            v for v in [self.voices.get(lang) or self.voice, *self.backups.get(lang, [])] if v))
        now = time.time()
        ready = [v for v in chain if self._resting.get(v, 0.0) <= now]
        return ready + [v for v in chain if v not in ready]

    async def _edge_to_file(self, text: str, out_path: Path, voice: str | None = None) -> None:
        import edge_tts

        comm = edge_tts.Communicate(
            text, voice or self.voice, rate=self._manner().rate, pitch=self.pitch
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
        """Windows' built-in voice, rendered to a WAV file (no network).
        Devanagari needs a Hindi or Marathi voice; without one (this laptop
        has only English ones) it raises NoSystemVoice rather than writing
        an empty file, which pygame rejects as 'Bad WAV file'."""
        import comtypes
        import comtypes.client

        comtypes.CoInitialize()      # COM must be initialised on each thread
        try:
            voice = comtypes.client.CreateObject("SAPI.SpVoice")
            if _DEVANAGARI.search(text):
                for lcid in ("439", "44E"):       # Hindi, Marathi
                    found = voice.GetVoices(f"Language={lcid}")
                    if found.Count:
                        voice.Voice = found.Item(0)
                        break
                else:
                    raise NoSystemVoice("Windows has no Hindi or Marathi voice to fall back on")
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
        if out_path.stat().st_size <= 64:   # a WAV header and nothing else
            raise NoSystemVoice("the Windows voice made no audio for that")

    def _manner(self) -> "SimpleNamespace":
        """How this thread's sentence is said: its feeling's (render), or as
        always. The pitch isn't in it: that never changes."""
        m = getattr(getattr(self, "_made", None), "manner", None)
        if m is None:
            return SimpleNamespace(rate=getattr(self, "rate", "+0%"), volume=0, gap=getattr(self, "gap", 0.3))
        return SimpleNamespace(rate=f"{m.rate:+d}%", volume=m.volume, gap=m.gap)

    def render(self, text: str, base: Path, pin: bool = False, manner=None) -> Path:
        """_render, said with a feeling (`manner`, a core.mood.Manner)."""
        if manner is None:
            return self._render(text, base, pin)
        self._made.manner = manner
        try:
            return self._render(text, base, pin)
        finally:
            self._made.manner = None

    def _render(self, text: str, base: Path, pin: bool = False) -> Path:
        """Turn text into an audio file next to `base` (no extension) and
        return its path. With the voice cache (self.clips, Phase 9): a
        sentence said before comes from disk; one said for the second time,
        or a fixed line (`pin`), is made into the cache's folder and kept,
        if the language's own voice made it over Microsoft's service.
        keeps() says which files must not be deleted after playing."""
        clips = getattr(self, "clips", None)
        if clips is None:
            return self._render_coloured(text, base)
        voice = self.voices.get(self.language_of(text)) or self.voice
        how = self._manner()
        key = clips.key(text, voice, how.rate, self.pitch, self.fx, how.gap, how.volume)
        hit = clips.get(key)
        if hit is not None:
            self.last_route = "cache"
            return hit
        target = clips.wants(key, pin)
        self._made.route = self._made.voice = None
        out = self._render_coloured(text, target or base)
        if (target is not None and getattr(self._made, "route", None) in ("live", "edge")
                and getattr(self._made, "voice", None) == voice):
            clips.add(key, out)
        return out

    def keeps(self, path: Path) -> bool:
        """A clip the voice cache keeps: play it, never delete it."""
        clips = getattr(self, "clips", None)
        return clips is not None and path is not None and clips.owns(path)

    def _made_by(self, route: str, voice: str | None = None) -> None:
        """Record how this thread's clip was made (and the last one overall)."""
        made = getattr(self, "_made", None)
        if made is not None:
            made.route, made.voice = route, voice
        self.last_route = route
        if voice is not None:
            self.last_voice = voice

    def _render_coloured(self, text: str, base: Path) -> Path:
        """_render_raw, then the AI colour (voice.ai_filter,
        core/voice_fx.py) as a WAV. If colouring fails the plain clip is
        used: a sentence is never lost to the effect."""
        out, coloured = self._render_raw(text, base)
        if self.fx > 0 and not coloured:
            try:
                from core import voice_fx

                return voice_fx.colour_file(out, self.fx, self._manner().gap, self._manner().volume)
            except Exception as e:
                self.warn(f"the AI colour failed ({type(e).__name__}: {e}); plain voice",
                          key="fx")
        return out

    def _render_raw(self, text: str, base: Path) -> tuple[Path, bool]:
        """Tries ElevenLabs (if set up), then Microsoft's voices (over the
        live connection, else a connection of its own), then the offline
        voices: Kokoro (English, once loaded), then the Windows voice.
        Raises if none of them work. Returns the file and whether it already
        has the AI colour (the open connection's audio and Kokoro's are
        coloured in memory, before anything is written).

        Microsoft's voices are tried in voice_chain() order. One that sends
        no audio, or has Microsoft close the connection, hands the sentence
        straight to the next (no retry of a voice that just failed: each
        failure costs ~3 s) and rests (_rest). Only when no voice answers
        does the connection or the whole service get blamed: a refusal (403,
        edge-tts needs upgrading) benches it for EDGE_RETRY_SECONDS, an
        outage for EDGE_BLIP_SECONDS, NO_AUDIO_MAX silent sentences in a row
        for EDGE_RETRY_SECONDS."""
        if self.eleven_key and self.eleven_voice:
            out = base.with_suffix(".mp3")
            if self._elevenlabs_to_file(text, out):
                self._made_by("elevenlabs")
                return out, False
        if time.time() >= self._edge_down_until:
            from core.live_voice import TooLong

            out = base.with_suffix(".mp3")
            chain = self.voice_chain(text)
            failed: list[tuple[str, Exception]] = []
            if self._live_ready():
                too_long = False
                for voice in chain:
                    try:
                        audio = self.live.synthesize(text, voice, self._manner().rate, self.pitch)
                    except TooLong:
                        too_long = True             # edge-tts splits long text itself
                        break
                    except Exception as e:
                        failed.append((voice, e))
                        if _voice_trouble(e):
                            continue                # that voice; the next may answer
                        break                       # the connection itself: hung, refused
                    out, coloured = self._save_clip(audio, out)
                    self._made_it(voice, failed, "live")
                    return out, coloured
                if failed and not too_long:
                    self._live_failed(failed[-1][1])
            # One connection per sentence: the voices the open connection
            # didn't get to, or, when it failed them all, the first choice.
            tried = {v for v, _e in failed}
            for voice in [v for v in chain if v not in tried] or chain[:1]:
                try:
                    asyncio.run(self._edge_to_file(text, out, voice))
                except Exception as e:
                    failed.append((voice, e))
                    try:
                        out.unlink(missing_ok=True)     # empty, or half a sentence
                    except OSError:
                        pass
                    if _voice_trouble(e):
                        continue
                    break                           # refused or unreachable: no voice will do
                self._made_it(voice, failed, "edge")
                return out, False
            self._nothing_made(failed)
        if (self.kokoro is not None and self.kokoro.ready
                and self.language_of(text) == "english"):
            try:
                out = self.kokoro.to_file(text, base.with_suffix(".wav"), self.fx)
                self._made_by("kokoro")
                return out, True
            except Exception as e:
                self.warn(f"the offline voice (Kokoro) failed ({type(e).__name__}: {e}); "
                          f"using this computer's voice", key="kokoro")
        if self.kokoro is not None and not self.kokoro.ready and not self.kokoro.failed:
            # Needed now, and still waiting for a quiet moment: the next sentences get it.
            threading.Thread(target=self.kokoro.load, daemon=True, name="kokoro-load").start()
        if os.name == "nt":
            out = base.with_suffix(".wav")
            try:
                self._sapi_to_file(text, out)
            except NoSystemVoice as e:
                out.unlink(missing_ok=True)
                raise NoSystemVoice(f"Microsoft's voices didn't answer, and {e}; "
                                    f"the reply is on screen") from e
            self._made_by("system")
            return out, False
        raise RuntimeError("the online voice is unavailable")

    def _save_clip(self, audio: bytes, out: Path) -> tuple[Path, bool]:
        """Microsoft's MP3 bytes to a file to play: coloured (voice.ai_filter,
        0 = not at all) and its silent start and end cut, straight from
        memory into a WAV (no MP3 written and read back, ~20 ms a sentence
        here); the MP3 as it came if that fails. Returns the file and
        whether that's done."""
        try:
            from core import voice_fx

            how = self._manner()
            return voice_fx.colour_bytes(audio, out.with_suffix(".wav"), self.fx, how.gap,
                                         **({"volume": how.volume} if how.volume else {})), True
        except Exception as e:
            self.warn(f"the AI colour failed ({type(e).__name__}: {e}); plain voice",
                      key="fx")
        out.write_bytes(audio)
        return out, False

    def _made_it(self, voice: str, failed: list, route: str) -> None:
        """`voice` made the sentence over `route`; the voices that failed
        before it, on a connection that works, rest."""
        for other, exc in failed:
            if other != voice and _voice_trouble(exc):
                self._rest(other, exc, voice)
        # Its strikes stay: a voice failing a third of the time (Madhur, 2 Dec)
        # would otherwise cost a ~3 s stall every few minutes, forever.
        self._resting.pop(voice, None)
        if route == "live":
            self._live_failures = 0
        self._no_audio = 0
        self._last_edge = time.time()
        self._made_by(route, voice)

    def _rest(self, voice: str, exc: Exception, instead: str) -> None:
        """Try `voice` last for a while: VOICE_REST_SECONDS, doubling with
        each failure this session, up to VOICE_REST_MAX."""
        strikes = self._strikes.get(voice, 0) + 1
        self._strikes[voice] = strikes
        seconds = min(VOICE_REST_MAX, VOICE_REST_SECONDS * 2 ** (strikes - 1))
        self._resting[voice] = time.time() + seconds
        why = "sent no audio" if _no_audio(exc) else "dropped the connection"
        self.warn(f"Microsoft's voice {voice} {why}; using {instead} instead for "
                  f"{max(1, seconds // 60)} minutes.", key=f"rest:{voice}")

    def _nothing_made(self, failed: list) -> None:
        """No Microsoft voice could make the sentence. Decide whether the
        next sentence should try Microsoft again."""
        if failed and all(_voice_trouble(e) for _v, e in failed):
            self._no_audio += 1
            if self._no_audio < NO_AUDIO_MAX:
                self.warn("Microsoft's voices sent no audio for that sentence; trying "
                          "again on the next one.", key="no-audio")
                return
            self._no_audio = 0
            wait, why = EDGE_RETRY_SECONDS, "sent no audio for several sentences in a row"
        elif any("403" in str(e) for _v, e in failed):
            exc = next(e for _v, e in failed if "403" in str(e))
            wait, why = EDGE_RETRY_SECONDS, f"refused the request ({str(exc)[:60]})"
        else:
            exc = failed[-1][1] if failed else "no voice to try"
            wait, why = EDGE_BLIP_SECONDS, f"didn't answer ({str(exc)[:60]})"
        self._edge_down_until = time.time() + wait
        print(f"[voice] Microsoft's online voice {why}. Using this computer's voice "
              f"for the next {max(1, wait // 60)} minutes"
              + (". If this keeps happening, run: pip install -U edge-tts"
                 if wait == EDGE_RETRY_SECONDS else "."))

    def warn(self, message: str, key: str | None = None) -> None:
        """Print a voice problem once a minute at most: every sentence of a
        reply failing the same way would otherwise print it each time."""
        key = key or message
        now = time.time()
        if now - self._warned.get(key, 0.0) < 60:
            return
        self._warned[key] = now
        print(f"[voice] {message}")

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
    def say(self, text: str, pin: bool = False) -> None:
        """Speak the text. Blocks until finished, so replies don't overlap.
        `pin`: a fixed line, kept by the voice cache the first time."""
        text = (text or "").strip()
        if not text:
            return

        if not self.enabled or not self._ensure_mixer():
            return

        stops = self._stops
        with self._lock:
            base = Path(tempfile.gettempdir()) / f"jarvis_tts_{os.getpid()}"
            audio = None
            try:
                try:
                    audio = self.render(text, base, pin=True) if pin else self.render(text, base)
                except Exception as e:
                    if not self._say_with_system_voice(text):
                        self.warn(f"couldn't speak that ({e}).", key="couldn't speak")
                    return

                while self._paused.is_set() and self._stops == stops:
                    time.sleep(0.02)        # the user started talking just before it
                if self._stops != stops:
                    return                  # stopped while it was still being made
                self.is_speaking.set()
                self.play_file(audio)
            except Exception as e:
                print(f"[voice] couldn't speak that ({e}).")
            finally:
                self.is_speaking.clear()
                if audio is not None and not self.keeps(audio):
                    try:
                        audio.unlink(missing_ok=True)
                    except Exception:
                        pass

    def play_file(self, audio: Path) -> None:
        """Play one rendered file, blocking until it ends or stop() cuts it
        off; pause() holds it here until resume() or stop(). The caller holds
        self._lock and manages is_speaking."""
        import pygame

        pygame.mixer.music.load(str(audio))
        pygame.mixer.music.set_volume(self._gain)       # a load resets it to full
        t_call = time.perf_counter()
        if self.echo is not None:
            self.echo.clip_pending(t_call)              # no decisions till it knows what
        pygame.mixer.music.play()
        self._tell_echo(audio, t_call)
        # get_busy() is False while paused (pygame 2), hence the flag
        while pygame.mixer.music.get_busy() or self._paused.is_set():
            pygame.time.Clock().tick(30)
        pygame.mixer.music.unload()
        if self.echo is not None:
            self.echo.clip_ended(time.perf_counter())

    def chime(self, name: str) -> None:
        """One of the small sounds (core/sounds.py), unless something is being
        said: a sound never makes the voice wait. is_speaking stays off, since
        the microphone ignores what it hears while that's set."""
        if not (self.sounds and self.enabled and self._ensure_mixer() and self._lock.acquire(blocking=False)):
            return
        try:
            from core import sounds

            self.play_file(sounds.path(name, self.sounds_dir))
        except Exception as e:
            print(f"[voice] no sound ({e})")
        finally:
            self._lock.release()

    def _tell_echo(self, audio: Path, t_call: float) -> None:
        """Tell the echo guard what just started playing. Decoding at 16 kHz
        takes 13-19 ms here, after play(), so it never delays the voice;
        its echo reaches the mic ~85 ms after play()."""
        if self.echo is None:
            return
        try:
            key = (str(audio), audio.stat().st_mtime)
            samples = self._decoded.get(key)
            if samples is None:
                from core import voice_fx       # PyAV directly: no gc.collect()

                samples = voice_fx.decode(audio, 16000)
                if len(self._decoded) > 16:
                    self._decoded.clear()
                self._decoded[key] = samples
            from core.echo import system_gain

            self.echo.clip_started(samples, t_call, system_gain())
        except Exception:
            self.echo.clip_unknown(t_call)
            return
        self._shape_of(samples, t_call)

    _shape = None                       # (when it began, its loudness every 1/15 s)

    def _shape_of(self, samples, began: float) -> None:
        import numpy as np

        n = len(samples) // 1067
        rms = np.sqrt(np.mean(np.square(np.asarray(samples[:n * 1067], np.float32).reshape(n, 1067)), axis=1))
        self._shape = began, np.clip((20 * np.log10(rms + 1e-6) + 45) / 35, 0, 1).round(3).tolist()

    def level(self, now: float | None = None) -> float:
        """How loud JARVIS's voice is right now, 0..1, for the window's waves."""
        if self._shape is None:
            return 0.0
        began, shape = self._shape
        i = int(((time.perf_counter() if now is None else now) - began) * 15)
        return shape[i] if 0 <= i < len(shape) else 0.0

    def duck(self, gain: float) -> None:
        """JARVIS's own volume: lowered (0.25) while it checks it heard the
        user talk over it, back to 1.0 after."""
        self._gain = float(gain)
        try:
            import pygame

            pygame.mixer.music.set_volume(self._gain)
        except Exception:
            pass
        if self.echo is not None:
            self.echo.set_gain(self._gain, time.perf_counter())

    def pause(self) -> None:
        """Hold the sentence playing now (the user is talking over it)."""
        self._paused.set()                 # first: play_file must not take it as the end
        try:
            import pygame

            pygame.mixer.music.pause()
        except Exception:
            pass
        if self.echo is not None:
            self.echo.paused(time.perf_counter())

    def resume(self) -> None:
        """Carry on where pause() stopped, at full volume."""
        if not self._paused.is_set():
            return
        self.duck(1.0)
        try:
            import pygame

            pygame.mixer.music.unpause()
        except Exception:
            pass
        if self.echo is not None:
            self.echo.resumed(time.perf_counter())
        self._paused.clear()

    # Counts stop() calls: a sentence still being made when JARVIS was told to
    # stop must not play once it's ready (28 Dec: a whole route summary did,
    # over the user, and was then heard as their request).
    _stops = 0

    def stop(self) -> None:
        self._stops += 1
        self._paused.clear()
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
        if self.echo is not None:
            self.echo.stopped(time.perf_counter())
        if self._gain != 1.0:
            self.duck(1.0)


class SpeechQueue:
    """Speaks sentences in order as they arrive (Phase 2, streaming replies).

    One worker turns sentence N+1 into audio while the other plays sentence
    N, so a reply starts talking as soon as its first sentence exists and
    has no gaps between sentences. Microsoft's voice takes about a second
    per sentence, less than a sentence takes to say, so synthesis keeps
    ahead of playback.

    stop() drops everything queued and cuts off the current sentence (for
    interrupting). pause() holds the reply where it is while JARVIS listens
    to the user cutting in; resume() carries on if that was nothing.
    Speaker.is_speaking stays set from the first queued sentence until the
    last one finishes, gaps included, so the wake word never hears JARVIS
    between sentences.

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
        self._go = threading.Event()   # cleared while paused
        self._go.set()
        self._count = 0
        self.turn_started: float | None = None   # perf_counter() at start_turn()
        self.first_audio: float | None = None    # start_turn() -> first sentence playing
        self.first_render: float | None = None   # seconds to make the turn's first sentence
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
        self.first_render = None
        self._last_text = ""

    _last_text = ""             # this turn's last sentence, without its marks

    def say(self, text: str, audio: Path | None = None, keep: bool = False, manner=None) -> bool:
        """Queue one sentence. `audio` is a file already rendered for it (a
        cached acknowledgement), kept afterwards if `keep`; `manner`, how it
        feels (core/mood.py), None as always. Returns False
        when there's no voice to speak with, so the caller can show the
        text instead."""
        text = (text or "").strip()
        if not text or not self.speaker.enabled or not self.speaker._ensure_mixer():
            return False
        plain = re.sub(r"\W+", " ", text).strip().lower()
        if plain and plain == self._last_text:
            return True             # "Noted, Sir." before the tool and again after it (31 Dec)
        self._last_text = plain
        with self._lock:
            self._pending += 1
            self._idle.clear()
            generation = self._generation
        self.speaker.is_speaking.set()
        self._texts.put((generation, text, audio, keep, manner))
        return True

    def wait_idle(self, timeout: float | None = None) -> bool:
        return self._idle.wait(timeout)

    def stop(self) -> None:
        with self._lock:
            self._generation += 1
        self.speaker.stop()
        self._go.set()

    def pause(self) -> None:
        """Hold the reply: the sentence playing now pauses and the next one
        waits, until resume() or stop()."""
        self._go.clear()
        pause = getattr(self.speaker, "pause", None)
        if callable(pause):
            pause()

    def resume(self) -> None:
        resume = getattr(self.speaker, "resume", None)
        if callable(resume):
            resume()
        self._go.set()

    @property
    def paused(self) -> bool:
        return not self._go.is_set()

    def _warn(self, message: str) -> None:
        warn = getattr(self.speaker, "warn", None)
        if callable(warn):
            warn(message, key="couldn't speak")
        else:
            print(f"[voice] {message}")

    def _finished_one(self) -> None:
        with self._lock:
            self._pending = max(0, self._pending - 1)
            if self._pending == 0:
                self._idle.set()
                self.speaker.is_speaking.clear()

    def _render_loop(self) -> None:
        while True:
            generation, text, audio, keep, manner = self._texts.get()
            if generation != self._generation:
                self._finished_one()
                continue
            error = None
            if audio is not None and not Path(audio).exists():
                # A pre-rendered clip (an acknowledgement the voice cache
                # kept) evicted or cleared since: make it again, never silence.
                audio = None
            if audio is None:
                self._count += 1
                base = Path(tempfile.gettempdir()) / f"jarvis_tts_{os.getpid()}_{self._count}"
                keep = False
                begun = time.perf_counter()
                try:
                    audio = (self.speaker.render(text, base) if manner is None
                             else self.speaker.render(text, base, manner=manner))
                    if self.first_render is None:
                        self.first_render = time.perf_counter() - begun
                    # A clip the voice cache keeps is played, never deleted.
                    keeps = getattr(self.speaker, "keeps", None)
                    keep = bool(keeps(audio)) if callable(keeps) else False
                except Exception as e:
                    audio, error = None, e   # the play loop tries the system voice instead
            self._audio.put((generation, audio, text, keep, error))

    def _play_loop(self) -> None:
        while True:
            generation, audio, text, keep, error = self._audio.get()
            self._go.wait()                # paused: the user may be cutting in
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
                            self._warn(f"couldn't speak that ({error or 'no voice'}).")
            except Exception as e:
                self._warn(f"couldn't speak that ({e}).")
            finally:
                if audio is not None and not keep:
                    try:
                        audio.unlink(missing_ok=True)
                    except Exception:
                        pass
                self._finished_one()
