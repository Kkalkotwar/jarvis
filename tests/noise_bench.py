"""How well JARVIS hears in noise, on the real listening code (29 Dec 2026):
the speech detector, when a request ends, the name, Whisper. Not a pass/fail test.

    python tests/noise_bench.py requests car traffic     # some of: requests, name, talk
    python tests/noise_bench.py name crowd --model small # then the noises (default: all)
    python tests/noise_bench.py requests name far        # from 0.5, 1, 2 and 3 metres, in a room

The clips are Microsoft's voices (Indian, British, American, Hindi and Marathi ones
speaking English), made once into data/bench/; the noises are made here. Sound is
handed over as fast as it's used and stops while Whisper works, so a run takes
seconds and "ended after" is in seconds of sound, Whisper's own time left out.
Nothing is played or recorded.
"""
import argparse
import asyncio
import os
import re
import sys
import threading
import time
import types
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
os.chdir(ROOT)
sys.stdout.reconfigure(encoding="utf-8")

import numpy as np
from scipy.signal import butter, fftconvolve, sosfilt

SR, BLOCK = 16000, 1024
VOICES = ["en-IN-NeerjaNeural", "en-IN-PrabhatNeural", "hi-IN-SwaraNeural", "hi-IN-MadhurNeural",
          "mr-IN-AarohiNeural", "mr-IN-ManoharNeural", "en-GB-SoniaNeural", "en-US-GuyNeural"]
REQUESTS = {"battery": "What's my battery at?", "report": "Please send the report before the meeting on Friday.",
            "chrome": "Open Chrome and search for flights to Delhi."}
NAMES = {"name": "Jarvis.", "hey": "Hey Jarvis.", "breath": "Jarvis, what's the weather like today?"}
TALK = {"t1": "Hey Travis, how was the service at that new place?", "t2": "I was telling my friend about the harvest festival.",
        "t3": "No, the charges apply from Monday, she said so in the meeting.",
        "t4": "He was nervous about the job, so we talked for an hour and then went home.",
        "t5": "Did you see the match yesterday? It was over in twenty minutes."}
NOISES = ("car", "traffic", "wind", "music", "crowd", "talker")
LEVELS = (15, 10, 5, 0)             # how much louder the voice is than the noise, in dB
METRES = (0.5, 1, 2, 3)             # "far": how far the speaker is from the microphone
rng = np.random.default_rng(7)


def clips(lines) -> dict:
    """{(voice, line): 16 kHz audio}, made on the first run. A voice that fails is left out."""
    import edge_tts

    from core.voice_fx import decode
    folder = ROOT / "data" / "bench"
    folder.mkdir(parents=True, exist_ok=True)

    async def make(voice, key, text, gate):
        path, failed = folder / f"{voice}_{key}.mp3", folder / f"{voice}_{key}.none"
        if failed.exists() or (path.exists() and path.stat().st_size):
            return
        async with gate:
            try:
                await asyncio.wait_for(edge_tts.Communicate(text, voice).save(str(path)), 20)
            except Exception:
                failed.touch()                  # delete data/bench/*.none to try those again
                path.unlink(missing_ok=True)

    async def all_of_them():
        gate = asyncio.Semaphore(4)
        await asyncio.gather(*(make(v, k, t, gate) for v in VOICES for k, t in lines.items()))
    asyncio.run(all_of_them())
    out = {}
    for v in VOICES:
        for k in lines:
            path = folder / f"{v}_{k}.mp3"
            if path.exists():
                a = np.asarray(decode(str(path), SR), dtype=np.float32)
                loud = np.flatnonzero(np.abs(a) > 0.01)
                if len(loud):
                    out[v, k] = a[max(0, loud[0] - 800): loud[-1] + 800]
    return out


def level(a) -> float:
    a = a[np.abs(a) > 0.01]
    return float(np.sqrt(np.mean(a ** 2))) if len(a) else 1e-3


def noise(kind: str, n: int, talk: list) -> np.ndarray:
    """`n` samples of it, at a level of 1."""
    t, white = np.arange(n) / SR, rng.normal(0, 1, n)
    band = lambda lo, hi, x: sosfilt(butter(2, [lo, hi], "band", fs=SR, output="sos"), x)
    if kind in ("car", "traffic"):
        z = band(30, 400, white) + 0.12 * rng.normal(0, 1, n)
        if kind == "traffic":                               # others passing, and horns
            z = z + band(300, 3000, rng.normal(0, 1, n)) * (0.5 + 0.5 * np.sin(2 * np.pi * t / 4 + rng.uniform(0, 6)))
            for at in np.arange(rng.uniform(0, 2), n / SR, 2.7):
                on = (t > at) & (t < at + 0.5)
                z = z + on * 1.2 * (np.sin(2 * np.pi * 420 * t) + np.sin(2 * np.pi * 510 * t))
    elif kind == "wind":
        gusts = np.interp(t, np.arange(0, n / SR + 1, 0.4), rng.uniform(0.1, 1, int(n / SR / 0.4) + 4)[: len(np.arange(0, n / SR + 1, 0.4))])
        z = band(20, 250, white) * gusts ** 2 * 3 + 0.05 * rng.normal(0, 1, n)
    elif kind == "music":
        z, beat = np.zeros(n), 0.5
        for i in range(int(n / SR / beat) + 1):
            on = np.clip(t - i * beat, 0, None)
            shape = np.where((t >= i * beat), np.exp(-on * 3), 0)
            for f in rng.choice([196, 247, 294, 330, 392, 494, 587], 3, False):
                z += shape * sum(np.sin(2 * np.pi * f * h * t) / h for h in (1, 2, 3, 4))
            z += np.where((t >= i * beat), np.exp(-on * 25), 0) * 4 * np.sin(2 * np.pi * 60 * t)
    else:
        z = np.zeros(n)
        for i in rng.choice(len(talk), 8 if kind == "crowd" else 1, False):
            z += np.resize(np.roll(talk[i] / level(talk[i]), rng.integers(len(talk[i]))), n)
    return z / (np.std(z) + 1e-9)


def far(voice, metres: float, echo: float = 0.6) -> np.ndarray:
    """The voice from that far away, in a 4 x 3.5 x 2.8 m room that rings for `echo`
    seconds (tiles, bare walls). The direct sound halves with every doubling of the
    distance; what the walls send back is as loud everywhere. At half a metre it's
    as loud as the user reading at the laptop was (3 Dec: -30.5 dBFS, the room -53)."""
    n = int(echo * SR)
    tail = np.random.default_rng(3).normal(0, 1, n) * 10 ** (-3 * np.arange(n) / n)
    tail[: int(0.004 * SR)] = 0
    same_loudness = 0.057 * np.sqrt(4 * 3.5 * 2.8 / echo)        # where direct and echo are equal
    tail *= 1 / same_loudness / np.sqrt(np.sum(tail ** 2))
    tail[0] = 1 / metres
    out = fftconvolve(np.concatenate([voice, np.zeros(n // 2)]), tail)[: len(voice) + n // 2]
    return out * 0.03 * 0.5 / level(voice)


def hum(n: int) -> np.ndarray:
    """The room itself: a fan and the laptop, more low than high."""
    white = rng.normal(0, 1, n)
    z = sosfilt(butter(1, 400, "low", fs=SR, output="sos"), white) * 3 + 0.35 * white
    return z / np.std(z) * 0.0022


class Scene:
    """Real Ears on a microphone that plays `audio`."""

    def __init__(self, cfg, model: str = "", clean=None, threads: int = 4):
        from core.voice_in import Ears, Mic
        flag = types.SimpleNamespace(is_speaking=threading.Event())
        self.hold = {}
        self.mic = Mic(flag, stream_factory=lambda cb: self.hold.setdefault("cb", cb))
        self.ears = Ears(cfg, speaker=flag, mic=self.mic)
        self.ears.mode, self.ears.threads, self.clean = "name", threads, clean
        if model:
            from faster_whisper import WhisperModel
            self.ears._whisper = WhisperModel(model, device="cpu", compute_type="int8",
                                              cpu_threads=threads)
        if not model:                       # --model names a Whisper to compare with
            self.ears.load_parakeet()
        self.ears.load_whisper()
        if clean is not None:
            plain = self.ears.transcribe
            self.ears.transcribe = lambda audio: plain(clean(audio))
        self.mic.start()

    def play(self, audio, listen):
        """(what `listen` returned, blocks played by then)."""
        played, done = [0], threading.Event()
        with self.mic._lock:
            self.mic._history.clear()
            self.mic._loudness.clear()
        self.ears._gate = None

        def feed():
            for i in range(0, len(audio) - BLOCK + MORE + QUIET, BLOCK):
                while not done.is_set():                    # everything so far is used up
                    readers = list(self.mic._readers)
                    if i < ROOM or (readers and not self.ears._whispers and all(q.empty() for q in readers)
                                    and not any(t.name == "whose-voice" for t in threading.enumerate())):
                        break
                    time.sleep(0.0005)
                if done.is_set():
                    return
                if i < len(audio) - BLOCK:
                    now = audio[i:i + BLOCK]
                elif i < len(audio) - BLOCK + MORE:         # the room goes on as it was
                    at = len(audio) - tail + (i - len(audio)) % (tail - BLOCK)
                    now = audio[at:at + BLOCK]
                else:
                    now = np.zeros(BLOCK)
                self.hold["cb"](now.astype(np.float32).reshape(-1, 1), BLOCK, None, None)
                played[0] = i // BLOCK + 1
                time.sleep(0.0007)
            stop.set()
        stop, tail = threading.Event(), 3 * SR
        t = threading.Thread(target=feed, daemon=True)
        t.start()
        while played[0] < ROOM // BLOCK:
            time.sleep(0.001)
        got = listen(stop.is_set)
        at = played[0]
        done.set()
        t.join(5)
        return got, at


MORE, QUIET = 25 * SR, 8 * SR         # noise after a scene, then silence, for a request that won't end
ROOM = 45 * BLOCK                   # ~3 s of the room before anyone speaks


def scene(voice, kind, snr, talk, after=6.0):
    """The voice at a laptop microphone's usual level with the noise `snr` dB under it ("far": from `snr` metres)."""
    if kind == "far":
        voice = far(voice, snr)
        x = np.concatenate([np.zeros(ROOM + 4 * BLOCK), voice, np.zeros(int(after * SR))])
        return np.clip(x + hum(len(x)), -1, 1), (ROOM + 4 * BLOCK + len(voice) - int(0.3 * SR)) / BLOCK
    voice = voice * (0.05 / level(voice))
    x = np.concatenate([np.zeros(ROOM + 4 * BLOCK), voice, np.zeros(int(after * SR))])
    z = noise(kind, len(x), talk) * 0.05 * 10 ** (-snr / 20) if kind != "quiet" else 0
    return np.clip(x + z + rng.normal(0, 0.0008, len(x)), -1, 1), (ROOM + 4 * BLOCK + len(voice)) / BLOCK


def gtcrn(path: str):
    """The GTCRN speech cleaner (sherpa-onnx's export), as a function of 16 kHz audio."""
    import onnxruntime as ort
    net = ort.InferenceSession(path, providers=["CPUExecutionProvider"])
    shapes = {i.name: i.shape for i in net.get_inputs()}
    first, *kept = [i.name for i in net.get_inputs()]
    win = np.hanning(513)[:512] ** 0.5

    def clean(x):
        x = np.pad(np.asarray(x, dtype=np.float32), (512, 512))
        out, state = np.zeros(len(x) + 512), {k: np.zeros(shapes[k], np.float32) for k in kept}
        for i in range(0, len(x) - 512, 256):
            f = np.fft.rfft(x[i:i + 512] * win)
            y, *new = net.run(None, {first: np.stack([f.real, f.imag], -1).astype(np.float32)[None, :, None], **state})
            state = dict(zip(kept, new))
            y = y.reshape(257, 2)
            out[i:i + 512] += np.fft.irfft(y[:, 0] + 1j * y[:, 1]) * win
        return out[512:len(x) - 512].astype(np.float32)
    return clean


def voiceprints(cfg, clips) -> dict:
    """Each voice enrolled from its other clips, as the owner would be."""
    from core.speaker import VoiceID, speech_only
    model, out = VoiceID(cfg), {}
    try:
        embed = model.embedder()
    except Exception:
        print("  (no voiceprint model here: python jarvis.py --enrol-voice fetches it)")
        return {}
    for v in VOICES:
        vecs = [embed(speech_only(x)[0]) for (w, _k), x in clips.items() if w == v]
        if vecs:
            out[v] = VoiceID(cfg, embedder=embed)
            out[v].enrolled, out[v].learned, out[v]._print = np.array(vecs), [], None
    return out


words = lambda t: re.sub(r"[^a-z' ]", " ", t.lower().replace("’", "'")).split()


def wrong(ref, heard) -> float:
    r, h = words(ref), words(heard)
    d = list(range(len(h) + 1))
    for i, a in enumerate(r, 1):
        prev, d[0] = d[0], i
        for j, b in enumerate(h, 1):
            prev, d[j] = d[j], min(d[j] + 1, d[j - 1] + 1, prev + (a != b))
    return min(1.0, d[-1] / len(r))


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("what", nargs="+")
    ap.add_argument("--model", default="")
    ap.add_argument("--each", type=int, default=8, help="clips per row")
    ap.add_argument("--threads", type=int, default=4, help="for Whisper; several runs can go side by side")
    ap.add_argument("--levels", type=int, nargs="+", default=list(LEVELS))
    ap.add_argument("--filter", default="", help="a GTCRN .onnx noise filter to try before Whisper")
    ap.add_argument("--no-voiceprint", action="store_true")
    ap.add_argument("-v", action="store_true")
    a = ap.parse_args()
    from core.config import Config
    from core.voice_in import Ears
    cfg = Config()
    kinds = [w for w in a.what if w in NOISES or w == "far"] or list(NOISES)
    rows_of = lambda: [("quiet", 0)] * (kinds != ["far"]) + [(k, l) for k in kinds for l in (METRES if k == "far" else a.levels)]
    talk_clips = clips(TALK)
    talk = list(talk_clips.values())
    s = Scene(cfg, a.model, clean=gtcrn(a.filter) if a.filter else None, threads=a.threads)
    owners = {} if a.no_voiceprint else voiceprints(cfg, {**talk_clips, **clips(NAMES)})
    began = time.time()
    if "requests" in a.what:
        made = list(clips(REQUESTS).items())
        for kind, snr in rows_of():
            rows = []
            for i in rng.permutation(len(made))[:a.each]:
                (v, key), voice = made[i]
                audio, end = scene(voice, kind, snr, [x for (w, _), x in talk_clips.items() if w != v])
                s.ears.voice_id = owners.get(v)
                got, at = s.play(audio, lambda stop: s.ears.listen(give_up=stop))
                rows.append((wrong(REQUESTS[key], got or ""), (at - end) * BLOCK / SR,
                             s.ears.last_timing.get("sure", True), bool(got)))
                if a.v:
                    print("     ", rows[-1], got, flush=True)
            bad = [r for r in rows if r[0] > 0.25]
            print(f"  requests {kind:8}{snr:3} {"m " if kind == "far" else "dB"}  words wrong {np.mean([r[0] for r in rows]) * 100:3.0f}%   ended after "
                  f"{np.median([r[1] for r in rows]):4.1f} s (worst {max(r[1] for r in rows):4.1f})   badly heard "
                  f"{len(bad)}/{len(rows)}, of which taken as right {sum(r[2] and r[3] for r in bad)}", flush=True)
    if "name" in a.what:
        made = list(clips(NAMES).items())
        for kind, snr in rows_of():
            hit, n = 0, 0
            for i in rng.permutation(len(made))[:a.each]:
                (v, key), voice = made[i]
                audio, _end = scene(voice, kind, snr, [x for (w, _), x in talk_clips.items() if w != v], after=4)
                box = {}

                def listen(stop):
                    r = s.ears.wait_for_name(give_up=stop)
                    box["called"] = not s.ears.last_timing.get("gave_up") and not stop()
                    return r
                s.ears.voice_id = owners.get(v)
                got, _at = s.play(audio, listen)
                n, hit = n + 1, hit + box["called"]
                if a.v:
                    print("     ", key, v, box, repr(got), flush=True)
            print(f"  name     {kind:8}{snr:3} {"m " if kind == "far" else "dB"}  heard {hit}/{n}", flush=True)
    if "talk" in a.what:                # ordinary talk that must not wake it
        gap = np.zeros(int(1.2 * SR))
        woke, seconds = [], 0.0
        for v in VOICES:
            parts = [x for (w, _), x in talk_clips.items() if w == v]
            if not parts:
                continue
            voice = np.concatenate([np.concatenate([p, gap]) for p in parts])
            audio, _end = scene(voice, "quiet", 0, talk, after=2)
            seconds += len(voice) / SR
            s.ears._whispers = 0
            box = {}

            def listen(stop):
                r = s.ears.wait_for_name(give_up=stop)
                box["called"] = not s.ears.last_timing.get("gave_up") and not stop()
                return r
            got, _at = s.play(audio, listen)
            if box["called"]:
                woke.append((v, got))
        print(f"  talk     {seconds:.0f} s of other talk: woke {len(woke)} times {woke or ''}", flush=True)
    print(f"  ({time.time() - began:.0f} s)", flush=True)
    os._exit(0)


if __name__ == "__main__":
    main()
