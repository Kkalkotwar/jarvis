"""The names of the places around the user's home (1 Jan 2027).

"Hinjawadi", "Punawale" and "Lonavala" came out as "Hindiwadi", "Puneule" and
"Lonava", and then no map or weather service knew them. So the towns, suburbs
and nearby villages around user.location are fetched once (one request to
OpenStreetMap, no key) and kept in data/nearby.json. They help three times:

- the speech model expects them (core/voice_in.py): on 32 test sentences the
  place was right 19 times instead of 3, in the same time, and none of 160
  names turned up in ordinary speech that didn't say it;
- what it still writes nearly right is put right (settle): only when all but
  certain. Looser matching made "Patan" of "Python";
- the map and weather tools, which know the word is a place, take the closest
  name (closest) and say so.

Nothing the user says leaves the machine for this."""

from __future__ import annotations

import difflib
import json
import math
import re
import threading

SURE = 0.92             # settle: 0 wrong changes in 960 real sentences (0.85: "Python", "Star", "Punek")
CLOSE = 0.66            # closest: for a word that is a place for certain
MOST = 200              # names the speech model is given
QUERY = """[out:json][timeout:25];(
nwr["place"~"^(city|town|suburb|village)$"]["name"](around:18000,{lat},{lon});
nwr["place"~"^(city|town|suburb)$"]["name"](around:30000,{lat},{lon});
node["place"~"^(city|town)$"]["name"](around:110000,{lat},{lon}););out tags center;"""

# One sound, several spellings: what English writes differently for the same Indian name.
_ALIKE = (("ph", "f"), ("w", "v"), ("ee", "i"), ("oo", "u"), ("aa", "a"), ("gaon", "gao"), ("gav", "gao"), ("gam", "gao"), ("kh", "k"), ("gh", "g"), ("th", "t"),
          ("dh", "d"), ("bh", "b"), ("ch", "c"), ("sh", "s"), ("jh", "j"), ("z", "j"), ("y", "i"))
_SPELLED = re.compile(r"(?<![\w'’])[B-HJ-Z](?: [A-Z]){0,3} [B-HJ-Z](?![\w'’])")
_WORD = re.compile(r"[A-Za-z][A-Za-z'’-]*")


def key(name: str) -> str:
    k = re.sub(r"[^a-z]", "", str(name or "").lower())
    for a, b in _ALIKE:
        k = k.replace(a, b)
    return k


class Nearby:
    def __init__(self, cfg):
        self.cfg, self._lock = cfg, threading.Lock()
        self.home = str(cfg.get("user.location", "") or "").strip()
        self._file = cfg.data_dir / "nearby.json"
        try:
            kept = json.loads(self._file.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            kept = {}
        kept = kept if kept.get("home") == self.home else {"used": kept.get("used", [])}     # moved house
        self._places = [tuple(p) for p in kept.get("places", [])]
        self._used = list(kept.get("used", []))
        self._index()

    def _index(self) -> None:
        self._keys = [(key(p[0]), p) for p in self._places]
        # "Talegaon Dabhade" is called Talegaon.
        self._short = {p[0].split()[0]: p for p in reversed(self._places) if " " in p[0] and len(p[0].split()[0]) > 7 and p[1] in ("town", "city")}
        self._keys_loose = self._keys + [(key(n), p) for n, p in self._short.items()]
        self._exact = {p[0].lower(): p for p in self._places}

    def _save(self) -> None:
        try:
            self._file.write_text(json.dumps({"home": self.home, "places": self._places, "used": self._used}, ensure_ascii=False), encoding="utf-8")
        except OSError as e:
            print(f"   [places] {e}")

    def keep(self, places: list[tuple]) -> None:
        """[(name, kind, lat, lon)]"""
        with self._lock:
            self._places = [tuple(p) for p in places][:MOST]
            self._index()
            self._save()

    def fetch(self, servers, locate) -> None:
        """Once, in the background. `servers(query, first)`: an Overpass query's
        elements; `locate(place)`: (lat, lon, label)."""
        if self._places or not self.home:
            return
        try:
            home = locate(self.home)
            if not home:
                return
            found: dict[str, tuple] = {}
            for e in servers(QUERY.format(lat=home[0], lon=home[1]), 1):
                tags, at = e.get("tags") or {}, e.get("center") or e
                name = str(tags.get("name:en") or tags.get("name") or "").strip()
                if not re.fullmatch(r"[A-Za-z][A-Za-z .'-]{3,}", name) or "lat" not in at:
                    continue
                away = math.hypot((at["lat"] - home[0]) * 111, (at["lon"] - home[1]) * 111 * math.cos(math.radians(home[0])))
                if tags.get("place") == "village" and away > 20 or away > 115:
                    continue
                if name not in found or away < found[name][4]:
                    found[name] = (name, tags.get("place"), at["lat"], at["lon"], away)
            near = sorted(found.values(), key=lambda p: p[4] * {"city": .2, "town": .5, "suburb": .5}.get(p[1], 1))[:MOST]
            if near:
                self.keep([p[:4] for p in near])
                print(f"   [places] {len(near)} names around {self.home.split(',')[0]} kept: heard and found better from now on.")
        except Exception as e:                  # tried again at the next start
            print(f"   [places] not fetched ({str(e)[:100]})")

    @property
    def places(self) -> list[tuple]:
        return self._places

    def names(self) -> list[str]:
        return list(dict.fromkeys([*self._used, *(p[0] for p in self._places), *self._short]))

    def used(self, place: str) -> None:
        """A place the map found for the user: expected by name from now on."""
        name = str(place or "").split(",")[0].strip()
        if not re.fullmatch(r"[A-Za-z][A-Za-z0-9 .'-]{2,40}", name) or name.lower() in self._exact:
            return
        with self._lock:
            if name.lower() not in (u.lower() for u in self._used):
                self._used = [name, *self._used][:30]
                self._save()

    def exact(self, name: str) -> tuple | None:
        """(name, kind, lat, lon)"""
        return self._exact.get(" ".join(str(name or "").lower().split()))

    def closest(self, name: str, sure: float = CLOSE) -> tuple | None:
        """(name, kind, lat, lon) nearest in sound to a place's name, or None."""
        if here := self.exact(name):
            return here
        k, best, score = key(name), None, 0.0
        if len(k) < 5:
            return None
        for q, place in (self._keys if sure >= SURE else self._keys_loose):
            if q[:1] == k[:1] and len(q) > 3 and min(len(q), len(k)) > 0.6 * max(len(q), len(k)):      # "Puneule" isn't "Pune"
                r = difflib.SequenceMatcher(None, k, q, autojunk=False).ratio()
                if r > score:
                    best, score = place, r
        return best if score >= sure else None

    def settle(self, text: str) -> str:
        """A transcript with the local names it nearly got right put right, and
        "F C Road" written as one."""
        text = _SPELLED.sub(lambda m: m[0].replace(" ", ""), text or "")
        words, done = list(_WORD.finditer(text)), len(text) + 1
        for i in range(len(words) - 1, -1, -1):             # from the end: places before it stay put
            for size in (2, 1):
                part = words[i:i + size]
                if len(part) < size or part[-1].end() > done or not all(w[0][0].isupper() for w in part) or i == 0 and size == 1:
                    continue
                said = text[part[0].start():part[-1].end()]
                if said.lower() in self._exact or said in self._short:
                    break
                if (hit := self.closest(said, SURE)) and len(said) > 4:
                    text, done = text[:part[0].start()] + hit[0] + text[part[-1].end():], part[0].start()
                    break
        return text


_shared: list = [None]


def shared(cfg=None) -> Nearby:
    if _shared[0] is None:
        if cfg is None:
            from core.config import Config
            cfg = Config()
        _shared[0] = Nearby(cfg)
    return _shared[0]
