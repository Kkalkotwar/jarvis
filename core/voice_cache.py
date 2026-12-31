"""Layer 1 of the cache (Phase 9): spoken lines played from disk.

12% of JARVIS's replies (53 of 456 by 17 Dec) open with a sentence it has
said before ("Understood, Boss.", "Done, Sir."), and each costs 0.35-0.6 s
from Microsoft's voice. A sentence is kept once it has been spoken twice;
fixed lines written in code (the acknowledgements, "To be sure it's you...",
the start-up line) are kept the first time (`pin`).

The key is the exact text plus everything that changes the sound (voice,
rate, pitch, the AI colour, the gap after it): a setting changed is a new
key, never a wrong clip. Only clips made by the voice the key names, over
Microsoft's service, are kept: a backup voice's clip or the Windows voice's
never stands in for the real one.

The index lives in memory (a hit is a dict lookup and one stat of the file);
every change is written through Store.write, off the reply path. At most
`max_clips` clips: the least recently used go first, never one played in
the last two minutes (it may still be queued or playing)."""

from __future__ import annotations

import hashlib
import json
import threading
import time
from pathlib import Path

RECENT_SECONDS = 120        # a clip used this recently is never evicted
SEEN_MAX = 5000             # sentences remembered as said once
ORPHAN_AGE_SECONDS = 60     # files with no entry, older than this, are removed at start


class VoiceClips:
    def __init__(self, store, folder: Path, max_clips: int = 500):
        self.store = store
        self.folder = Path(folder)
        self.folder.mkdir(parents=True, exist_ok=True)
        self.max_clips = max(1, int(max_clips))
        self.clock = time.time
        self.hits = 0
        self._lock = threading.Lock()
        self._index: dict[str, list] = {}       # key -> [file name, last used, uses]
        self._names: set[str] = set()
        self._seen: dict[str, list] = {}        # key -> [count, last seen]
        store.write("CREATE TABLE IF NOT EXISTS clips "
                    "(key TEXT PRIMARY KEY, file TEXT, last_used REAL, uses INTEGER)")
        store.write("CREATE TABLE IF NOT EXISTS seen "
                    "(key TEXT PRIMARY KEY, count INTEGER, last REAL)")
        store.flush()
        for key, name, last, uses in store.rows("SELECT key, file, last_used, uses FROM clips"):
            if (self.folder / name).exists():
                self._index[key] = [name, last, uses]
                self._names.add(name)
            else:
                store.write("DELETE FROM clips WHERE key = ?", (key,))
        for key, count, last in store.rows("SELECT key, count, last FROM seen"):
            self._seen[key] = [count, last]
        threading.Thread(target=self._remove_orphans, daemon=True, name="voice-cache-tidy").start()

    # ------------------------------------------------------------------
    @staticmethod
    def key(text: str, voice: str, rate: str, pitch: str, fx: float, gap: float, volume: int = 0) -> str:
        raw = json.dumps([text, voice, str(rate), str(pitch),
                          round(float(fx or 0), 3), round(float(gap or 0), 3), *([volume] if volume else [])],
                         ensure_ascii=False)
        return hashlib.sha1(raw.encode("utf-8")).hexdigest()[:24]

    def get(self, key: str) -> Path | None:
        """The kept clip, or None. A clip whose file has gone (cleared,
        OneDrive) is dropped and will be kept again the next time it's made."""
        with self._lock:
            entry = self._index.get(key)
            if entry is None:
                return None
            path = self.folder / entry[0]
            now = self.clock()
            if not path.exists():
                self._drop(key)
                self._seen[key] = [1, now]
                return None
            entry[1] = now
            entry[2] += 1
            self.hits += 1
        self.store.write("UPDATE clips SET last_used = ?, uses = uses + 1 WHERE key = ?",
                         (now, key))
        self.store.bump("voice")
        return path

    def wants(self, key: str, pin: bool = False) -> Path | None:
        """Where to render this sentence if it should be kept now (a fixed
        line, or one said before), as a base path with no suffix; else None,
        and this sighting is counted."""
        if pin:
            return self.folder / key
        with self._lock:
            now = self.clock()
            seen = self._seen.get(key)
            if seen is not None and seen[0] >= 1:
                return self.folder / key
            self._seen[key] = [1, now]
            stale = []
            if len(self._seen) > SEEN_MAX:
                stale = sorted(self._seen, key=lambda k: self._seen[k][1])[:SEEN_MAX // 10]
                for k in stale:
                    self._seen.pop(k, None)
        self.store.write("INSERT OR REPLACE INTO seen(key, count, last) VALUES (?, 1, ?)",
                         (key, now))
        for k in stale:
            self.store.write("DELETE FROM seen WHERE key = ?", (k,))
        return None

    def add(self, key: str, path: Path) -> None:
        path = Path(path)
        with self._lock:
            now = self.clock()
            old = self._index.get(key)
            if old is not None and old[0] != path.name:
                self._names.discard(old[0])
            self._index[key] = [path.name, now, 0]
            self._names.add(path.name)
            self._seen.pop(key, None)
            gone = self._evict(keep=key, now=now)
        self.store.write("INSERT OR REPLACE INTO clips(key, file, last_used, uses) "
                         "VALUES (?, ?, ?, 0)", (key, path.name, now))
        self.store.write("DELETE FROM seen WHERE key = ?", (key,))
        for k, name in gone:
            try:
                (self.folder / name).unlink(missing_ok=True)
            except Exception:
                pass            # in use: its orphan file goes at the next start

    def owns(self, path: Path) -> bool:
        """A kept clip: never deleted after playing."""
        return Path(path).name in self._names

    def size(self) -> int:
        return len(self._index)

    # ------------------------------------------------------------------
    def _drop(self, key: str) -> None:
        entry = self._index.pop(key, None)
        if entry is not None:
            self._names.discard(entry[0])
            self.store.write("DELETE FROM clips WHERE key = ?", (key,))

    def _evict(self, keep: str, now: float) -> list[tuple[str, str]]:
        gone = []
        while len(self._index) > self.max_clips:
            candidates = [k for k, e in self._index.items()
                          if k != keep and now - e[1] >= RECENT_SECONDS]
            if not candidates:
                break
            oldest = min(candidates, key=lambda k: self._index[k][1])
            gone.append((oldest, self._index[oldest][0]))
            self._drop(oldest)
        return gone

    def _remove_orphans(self) -> None:
        """Files with no entry (a clip evicted while it was playing, a crash
        between writing and recording it). Only older ones: a clip being
        made right now has no entry yet."""
        try:
            cutoff = time.time() - ORPHAN_AGE_SECONDS
            for f in self.folder.iterdir():
                if f.name not in self._names and f.stat().st_mtime < cutoff:
                    f.unlink(missing_ok=True)
        except Exception:
            pass
