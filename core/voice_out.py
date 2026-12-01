"""JARVIS's voice.

Default: edge-tts — free Microsoft neural voices, no API key, sounds excellent.
Optional: ElevenLabs, if you put a key in .env and want the movie-grade version.
Fallback: the computer's own voice (Windows SAPI, macOS `say`, Linux
espeak), so JARVIS still speaks when the online voice is down. Microsoft
periodically changes what its service accepts, and an out-of-date edge-tts
then gets "403 Invalid response status" until it's upgraded.
"""

from __future__ import annotations

import asyncio
import os
import shutil
import subprocess
import tempfile
import threading
import time
from pathlib import Path

os.environ.setdefault("PYGAME_HIDE_SUPPORT_PROMPT", "1")  # no banner in the console

EDGE_RETRY_SECONDS = 600   # after edge-tts fails, use the system voice this long


class Speaker:
    def __init__(self, cfg):
        self.cfg = cfg
        self.voice = cfg.get("voice.tts_voice", "en-GB-RyanNeural")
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
    async def _edge_to_file(self, text: str, out_path: Path) -> None:
        import edge_tts

        comm = edge_tts.Communicate(
            text, self.voice, rate=self.rate, pitch=self.pitch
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
        return its path. Tries ElevenLabs (if set up), then edge-tts, then
        the Windows voice. Raises if none of them work."""
        if self.eleven_key and self.eleven_voice:
            out = base.with_suffix(".mp3")
            if self._elevenlabs_to_file(text, out):
                return out
        if time.time() >= self._edge_down_until:
            out = base.with_suffix(".mp3")
            try:
                asyncio.run(self._edge_to_file(text, out))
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
            return out
        raise RuntimeError("the online voice is unavailable")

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

                import pygame

                self.is_speaking.set()
                pygame.mixer.music.load(str(audio))
                pygame.mixer.music.play()
                while pygame.mixer.music.get_busy():
                    pygame.time.Clock().tick(30)
                pygame.mixer.music.unload()
            except Exception as e:
                print(f"[voice] couldn't speak that ({e}).")
            finally:
                self.is_speaking.clear()
                if audio is not None:
                    try:
                        audio.unlink(missing_ok=True)
                    except Exception:
                        pass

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
