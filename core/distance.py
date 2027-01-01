"""Hearing from further away (1 Jan 2027).

"Close to the laptop it gets almost everything; from a metre away it doesn't."
Windows runs a noise filter on a laptop's microphone before any program hears
it. On the user's (IntelliGo on Intel's microphone array) it takes the room 21 dB
down. Filters like it are made for calls: what isn't close counts as background.
JARVIS can open the microphone without it (core/voice_in.py: Mic).

Which way hears the user better only their own voice can say, so
`python jarvis.py --check-distance` listens both ways at once while they read six
lines, from the chair to two metres away, and keeps the better way for that
microphone (data/mic.json). No sound is kept.
"""
from __future__ import annotations

import json

SPOTS = (("Sit at the laptop as usual.",
          ("What's the weather like in Pune today?", "Open my calendar and read the meetings for Friday.")),
         ("Now one big step back, about a metre.",
          ("Remind me to call the bank after lunch.", "How far is Mumbai from here by road?")),
         ("And once more, about two metres away.",
          ("Play some quiet music and turn the volume down.", "Please send the report before the meeting on Monday.")))
SECONDS = 6.0           # for one line, from the moment it's shown
BETTER = 0.05           # this many of the words, or it isn't worth a change
_RUMBLE = 150           # Hz: without the filter, most of what's left of the room is under this


def _file(cfg):
    return cfg.data_dir / "mic.json"


def without_filter(cfg, device: str) -> bool:
    """Whether to open this microphone without Windows' filter."""
    wanted = cfg.get("voice.mic_filter", "auto")
    if wanted in (False, "off"):            # YAML reads a bare off as False
        return True
    if wanted in (True, "on"):
        return False
    try:
        return json.loads(_file(cfg).read_text(encoding="utf-8")).get(device) == "off"
    except (OSError, ValueError, AttributeError):
        return False


def tried(cfg, device: str) -> bool:
    """Has --check-distance been run with this microphone?"""
    try:
        return device in json.loads(_file(cfg).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return False


def keep(cfg, device: str, way: str) -> None:
    try:
        known = json.loads(_file(cfg).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        known = {}
    _file(cfg).write_text(json.dumps({**known, device: way}, indent=1), encoding="utf-8")


def wrong(asked: str, heard: str) -> float:
    """The part of the words that were missed or heard as others."""
    import difflib
    import re

    a, b = (re.sub(r"[^a-z' ]", " ", t.lower().replace("’", "'")).split() for t in (asked, heard or ""))
    same = sum(m.size for m in difflib.SequenceMatcher(None, a, b, autojunk=False).get_matching_blocks())
    return 1 - same / max(1, len(a))


def run(cfg, hear, words, score, tell, device: str) -> str | None:
    """The guided check. `hear(line, seconds)` gives {"on": audio, "off": audio}
    of the same moment, `words(audio)` what was said, `score(audio)` how much it
    sounds like the owner. Returns the way kept, None if nothing was heard."""
    missed = {"on": [], "off": []}          # one (near, words missed) per line
    for n, (spot, lines) in enumerate(SPOTS):
        tell(spot + (" Read each line aloud, in your normal voice, when it shows." if n == 0 else ""))
        for line in lines:
            got = hear(line, SECONDS)
            for way, name in (("on", "with Windows' filter"), ("off", "without it")):
                said = words(got[way]) if way in got else ""
                part, like = wrong(line, said), score(got[way]) if way in got else None
                missed[way].append((n == 0, part))
                print(f"      {name:21} {100 - part * 100:3.0f}% of the words" + (f", your voice {like:+.2f}" if like is not None else "")
                      + f":  {said or '(nothing)'}")
    def mean(way, near):
        parts = [p for is_near, p in missed[way] if is_near == near]
        return sum(parts) / len(parts)
    if all(p > 0.8 for way in missed for _near, p in missed[way]):
        print("\n  Hardly anything came through either way, so nothing was changed. Is this the right microphone?\n")
        return None
    better = mean("on", False) - mean("off", False) >= BETTER and mean("off", True) - mean("on", True) < BETTER
    way = "off" if better else "on"
    keep(cfg, device, way)
    print(f"\n  From a metre or more: {100 - mean('on', False) * 100:.0f}% of the words with Windows' filter, "
          f"{100 - mean('off', False) * 100:.0f}% without it.")
    print("  JARVIS listens without the filter from now on, on this microphone.\n" if way == "off" else
          "  JARVIS keeps listening through Windows' filter.\n")
    return way


def check(cfg) -> None:
    """`python jarvis.py --check-distance`."""
    import time

    import numpy as np
    import sounddevice as sd

    from core.enrol import _speaker, _tell
    from core.speaker import VoiceID
    from core.voice_in import SAMPLE_RATE, Ears, Mic, default_mic

    _index, device = default_mic(sd)
    both = {"on": Mic(), "off": Mic(unfiltered=True)}
    both["off"].start()
    if not both["off"].unfiltered:
        both["off"].close()
        print("\n  This microphone can't be opened without Windows' filter, so there's nothing to choose.\n")
        return
    both["on"].start()
    speaker, voice = _speaker(cfg), VoiceID(cfg)
    ears = Ears(cfg, speaker=speaker, mic=both["on"])
    print("  warming up...")
    ears.load_parakeet()
    ears.load_whisper()

    def hear(line, seconds):
        print(f"\n      >>  {line}", flush=True)
        since = time.perf_counter()
        time.sleep(seconds)
        out = {}
        for way, mic in both.items():
            with mic.listening(since=since) as q:
                blocks = []
                while not q.empty():
                    blocks.append(q.get()[1])
            out[way] = np.concatenate(blocks) if blocks else np.zeros(SAMPLE_RATE, np.float32)
        return out
    try:
        run(cfg, hear, words=lambda a: ears.transcribe(a) or "",
            score=lambda a: voice.check(a).score if voice.ready else None,
            tell=lambda text: _tell(speaker, text), device=device)
    except KeyboardInterrupt:
        print("\n  Stopped; nothing was changed.")
    finally:
        for mic in both.values():
            mic.close()
        if speaker is not None:
            speaker.close()
