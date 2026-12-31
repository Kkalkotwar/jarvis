"""Speech to text on this computer: NVIDIA's Parakeet TDT 0.6B v2 (English,
CC-BY-4.0), run by sherpa-onnx.

Measured on this laptop against Whisper base, which it replaced on 31 Dec 2026
(36 to 40 recordings of Indian speakers of English, Common Voice):

                       words wrong            time for 1.5 s / 2.5 s / 5 s of speech
                       quiet   noise (10 dB)
    Whisper base       12.4%   22.2%          ~1.2 s, however short
    Parakeet           6.2%    6.9%           0.31 / 0.47 / 0.94 s (4 threads; 8 are slower)

Whisper always works through a 30-second window; this takes as long as the
speech is. It writes nothing for noise (Whisper: "Thank you."). It only knows
English: spoken Hindi comes out as a guess with a low score, and then Whisper is
asked too (core/voice_in.py).

The files (662 MB) go into ~/.cache/jarvis/parakeet once, by `--setup`: not into
data/, which OneDrive may be syncing.
"""
from __future__ import annotations

import hashlib
import threading
from pathlib import Path

import numpy as np

SAMPLE_RATE = 16000
FILES = {
    "encoder.int8.onnx": "928beda4b0aeebed5f577a60d7047a798228073fc3d32782ed3e7526f5760353",
    "decoder.int8.onnx": "4d097bae3bac5c96018d5293ba39f1b657296102b142affda40378f38b020f41",
    "joiner.int8.onnx": "77a29f3e5ac7d37074e0af465391b80f314015d5b97f0f90c6c7767f1d56f428",
    "tokens.txt": "ec182b70dd42113aff6c5372c75cac58c952443eb22322f57bbd7f53977d497d",
}
_BASE = "https://huggingface.co/csukuangfj/sherpa-onnx-nemo-parakeet-tdt-0.6b-v2-int8/resolve/main/"
NAME_BOOST = 1.5            # how much likelier the names to expect are made
NO_WORDS = -0.9             # half a second of silence: "Okay." at -1.4; real speech, Hindi too: over -0.4


def folder(cfg) -> Path:
    kept = cfg.get("voice.parakeet_folder", "")
    return Path(kept).expanduser() if kept else Path.home() / ".cache" / "jarvis" / "parakeet"


def ready(cfg) -> bool:
    return all((folder(cfg) / name).exists() for name in FILES)


def _sha256(path: Path) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def download(cfg, progress=print) -> tuple[bool, str]:
    """Fetch what's missing, each file checked against its SHA-256. Only
    --setup calls this: nothing downloads while JARVIS is in use."""
    import requests

    folder(cfg).mkdir(parents=True, exist_ok=True)
    for name, wanted in FILES.items():
        path = folder(cfg) / name
        if path.exists() and _sha256(path) == wanted:
            continue
        part = path.with_name(name + ".part")
        try:
            if name.startswith("encoder"):
                progress("  downloading the speech model (662 MB, once)...")
            with requests.get(_BASE + name, stream=True, timeout=60) as r:
                r.raise_for_status()
                with open(part, "wb") as f:
                    for chunk in r.iter_content(1 << 20):
                        f.write(chunk)
            if _sha256(part) != wanted:
                part.unlink(missing_ok=True)
                return False, f"{name} didn't match its checksum"
            part.replace(path)
        except Exception as e:
            part.unlink(missing_ok=True)
            return False, f"couldn't download {name}: {str(e)[:120]}"
    return True, "ready"


class Parakeet:
    def __init__(self, cfg):
        import sherpa_onnx

        here = folder(cfg)
        # What the names to expect are cut into: the model's own pieces of words.
        vocab, names = here / "bpe.vocab", here / "names.txt"
        if not vocab.exists():
            pieces = [line.rsplit(" ", 1) for line in (here / "tokens.txt").read_text(encoding="utf-8").splitlines() if " " in line]
            vocab.write_text("".join(f"{piece}\t{-int(i)}\n" for piece, i in pieces), encoding="utf-8")
        names.write_text(f"{str(cfg.assistant_name).capitalize()}\n", encoding="utf-8")
        self._lock = threading.Lock()
        self._model = sherpa_onnx.OfflineRecognizer.from_transducer(
            encoder=str(here / "encoder.int8.onnx"), decoder=str(here / "decoder.int8.onnx"),
            joiner=str(here / "joiner.int8.onnx"), tokens=str(here / "tokens.txt"), model_type="nemo_transducer",
            num_threads=int(cfg.get("voice.parakeet_threads", 4)), decoding_method="modified_beam_search",
            modeling_unit="bpe", bpe_vocab=str(vocab), hotwords_file=str(names), hotwords_score=NAME_BOOST)

    def hear(self, audio: np.ndarray, names: str = "") -> tuple[str, float | None]:
        """(the words, how sure: the average log-probability of its pieces,
        0 = certain; None when there were no words). `names`: "Jarvis, Gmail"."""
        expected = "/".join(n.strip() for n in names.split(",") if n.strip())
        with self._lock:                # one at a time: two at once are slower than one after the other
            stream = self._model.create_stream(hotwords=expected) if expected else self._model.create_stream()
            stream.accept_waveform(SAMPLE_RATE, np.asarray(audio, dtype="float32"))
            self._model.decode_stream(stream)
            said = stream.result
        text, scores = said.text.strip(), list(getattr(said, "ys_log_probs", None) or [])
        if not text:
            return "", None
        score = float(np.mean(scores)) if scores else 0.0
        return (text, score) if score >= NO_WORDS else ("", None)
