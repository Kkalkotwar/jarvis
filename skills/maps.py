"""Real maps: road routes and the places along them (Phase 7, 10 Dec 2026).

On 10 Dec the user asked for a bike route from Pune to their home town with
fuel, food, hospitals, water and villages "in a UI". JARVIS drew an SVG line
with dots and invented the stops ("HP & BPCL bunks on NH60"). Here every
line and place comes from data:

- the route from Valhalla (maps.router), whose motorcycle mode obeys the
  roads that ban two-wheelers (Indian expressways: on Mumbai-Pune it kept
  to the old NH4 through Lonavala, its car mode took the expressway;
  0.5 s). OSRM is the backup, for car roads only.
- places from OpenStreetMap through Overpass, one box per ~60 km of route,
  filtered by distance from the road here (box queries return what corridor
  queries miss, and the servers here take 14-36 s a piece, so the map opens
  with the route first and places arrive piece by piece, nearest first).
  OpenStreetMap misses many Indian pumps and dhabas: the page and the
  summary say so, and every leg has Google Maps buttons for Google's own
  listings. With maps.places: google and a key, Google's Places API is used
  instead (written to its documentation, untested until a key exists).
- elevation and weather from Open-Meteo, overnight towns from Nominatim.

The page is built here from the kit (no model writes it), saved like any
visual, and updated live in its window. Results are cached in data/routes.
"""

from __future__ import annotations

import difflib
import hashlib
import json
import math
import re
import threading
import time
import unicodedata
from pathlib import Path
from urllib.parse import quote_plus

import requests

from core import background
from core.config import Config
from skills import visuals
from skills.registry import integer, obj, s

_cfg = Config()
_session = requests.Session()
_session.headers["User-Agent"] = "JarvisAssistant/1.0 (personal voice assistant)"
_lock = threading.Lock()
_running: dict[str, float] = {}           # route key -> started (places being fetched)
_bench: dict[str, float] = {}             # Overpass server -> resting until

VEHICLES = {
    # name: (Valhalla costing, OSRM backup allowed, Google travelmode, words)
    "motorbike": ("motorcycle", False, "two-wheeler", "motorbike"),
    "scooter": ("motor_scooter", False, "two-wheeler", "scooter"),
    "car": ("auto", True, "driving", "car"),
    "bicycle": ("bicycle", False, "bicycling", "bicycle"),
}
ALIASES = {"bike": "motorbike", "motorcycle": "motorbike", "two-wheeler": "motorbike",
           "two wheeler": "motorbike", "moped": "scooter", "cycle": "bicycle",
           "auto": "car", "drive": "car", "driving": "car"}
DAY_KM = {"motorbike": 350, "scooter": 250, "car": 600, "bicycle": 90}

# What each kind is, how far off the road it may be (km), its OSM tags.
KINDS = {
    "fuel": 1.5, "food": 1.0, "hospital": 3.0, "clinic": 2.0, "water": 1.5,
    "village": 2.0, "town": 5.0, "city": 8.0, "stay": 2.0,
}
WORDS = {"fuel": "fuel stations", "food": "places to eat", "hospital": "hospitals",
         "clinic": "clinics", "water": "water points and lakes", "village": "villages",
         "town": "towns", "city": "cities", "stay": "places to stay"}
OVERPASS_QUERY = """[out:json][timeout:50][bbox:{bbox}];(
nw["amenity"~"^(fuel|restaurant|fast_food|cafe|food_court|hospital|clinic|doctors|drinking_water)$"];
nw["natural"="water"]["name"];
node["place"~"^(village|town|city)$"];
nw["tourism"~"^(hotel|motel|guest_house)$"];
);out center 4000;"""


# ----------------------------------------------------------------------
# geometry
# ----------------------------------------------------------------------
def haversine(a, b) -> float:
    """Kilometres between (lat, lon) points."""
    la1, lo1, la2, lo2 = map(math.radians, (a[0], a[1], b[0], b[1]))
    h = math.sin((la2 - la1) / 2) ** 2 + math.cos(la1) * math.cos(la2) * math.sin((lo2 - lo1) / 2) ** 2
    return 12742 * math.asin(math.sqrt(min(1.0, h)))


def decode_polyline(enc: str, precision: int = 6) -> list[tuple[float, float]]:
    """Google's encoded-polyline format (Valhalla uses precision 6)."""
    coords, idx, lat, lon, f = [], 0, 0, 0, 10 ** precision
    while idx < len(enc):
        vals = []
        for _ in (0, 1):
            shift = result = 0
            while True:
                b = ord(enc[idx]) - 63
                idx += 1
                result |= (b & 0x1F) << shift
                shift += 5
                if b < 0x20:
                    break
            vals.append(~(result >> 1) if result & 1 else result >> 1)
        lat += vals[0]
        lon += vals[1]
        coords.append((lat / f, lon / f))
    return coords


def encode_polyline(coords, precision: int = 5) -> str:
    out, plat, plon, f = [], 0, 0, 10 ** precision
    for lat, lon in coords:
        for v, prev in ((round(lat * f), plat), (round(lon * f), plon)):
            d = v - prev
            d = ~(d << 1) if d < 0 else d << 1
            while d >= 0x20:
                out.append(chr((0x20 | (d & 0x1F)) + 63))
                d >>= 5
            out.append(chr(d + 63))
        plat, plon = round(lat * f), round(lon * f)
    return "".join(out)


class Line:
    """A route: its points, the km at each, and a thinned copy (a point
    every ~0.5 km) for measuring how far a place is from the road."""

    def __init__(self, coords):
        self.coords = [tuple(c) for c in coords]
        self.km = [0.0]
        for a, b in zip(self.coords, self.coords[1:]):
            self.km.append(self.km[-1] + haversine(a, b))
        self.total = self.km[-1]
        self.thin, self.thin_km = [self.coords[0]], [0.0]
        for c, k in zip(self.coords[1:], self.km[1:]):
            if k - self.thin_km[-1] >= 0.5:
                self.thin.append(c)
                self.thin_km.append(k)
        if self.thin[-1] != self.coords[-1]:
            self.thin.append(self.coords[-1])
            self.thin_km.append(self.total)

    def at(self, km: float) -> tuple[float, float]:
        i = min(range(len(self.thin_km)), key=lambda j: abs(self.thin_km[j] - km))
        return self.thin[i]

    def nearest(self, p, lo: int = 0, hi: int | None = None) -> tuple[float, float]:
        """(km along the route, km off it) for a place."""
        hi = len(self.thin) if hi is None else hi
        best, best_i = 1e9, lo
        for i in range(lo, hi):
            d = haversine(p, self.thin[i])
            if d < best:
                best, best_i = d, i
        return self.thin_km[best_i], best

    def pieces(self, length: float = 60.0) -> list[tuple[int, int]]:
        """Index ranges into `thin`, each about `length` km of road."""
        out, start = [], 0
        for i, k in enumerate(self.thin_km):
            if k - self.thin_km[start] >= length:
                out.append((start, i + 1))
                start = i
        if start < len(self.thin) - 1 or not out:
            out.append((start, len(self.thin)))
        return out

    def sample(self, n: int) -> list[tuple[float, tuple[float, float]]]:
        step = self.total / max(1, n - 1)
        return [(round(i * step, 1), self.at(i * step)) for i in range(n)]


# ----------------------------------------------------------------------
# services
# ----------------------------------------------------------------------
def find_place(name: str) -> tuple[float, float, str] | None:
    """(lat, lon, label): Open-Meteo's place search (cached, shared with the
    weather), then Nominatim for addresses and landmarks."""
    name = (name or "").strip()
    if not name or name.lower() in ("here", "home", "my location", "current location", "me"):
        name = _cfg.get("user.location", "") or ""
    m = re.match(r"^\s*(-?\d+(?:\.\d+)?)\s*,\s*(-?\d+(?:\.\d+)?)\s*$", name)
    if m:
        return float(m.group(1)), float(m.group(2)), name
    try:
        from skills.web import _geocode
        hit = _geocode(name)
        rest = [p.strip().lower() for p in name.split(",")[1:] if p.strip()]
        # "Blue Ridge, Hinjawadi" is not the town in Georgia: it takes the first of that name.
        if hit and (not rest or any(p in hit[2].lower() for p in rest)):
            return float(hit[0]), float(hit[1]), hit[2]
    except Exception:
        pass
    try:
        r = _session.get("https://nominatim.openstreetmap.org/search",
                         params={"q": name, "format": "json", "limit": 1}, timeout=10)
        r.raise_for_status()
        hits = r.json()
        if hits:
            label = ", ".join(hits[0].get("display_name", name).split(", ")[:3])
            return float(hits[0]["lat"]), float(hits[0]["lon"]), label
    except Exception:
        pass
    return None


# Place names in a spoken request (11 Dec): Whisper heard "Pune" as "Kune" (a
# village near Lonavala, so the ride started there) and "Nagpur" as "Nakura"
# (taken as a town in Iran: 5,000 km) and "Nakhpur". Both searches also match
# loosely: Open-Meteo's first "Kune" is Xinyuan, China, and its "Pen" is Penza;
# Nominatim's "Nakura, India" is Nagore. So names are matched exactly, in the
# user's own country when the trip is there, and a small or unknown place that
# sounds like one of the user's usual places (user.location's city plus
# user.places) is taken as that place, with a note the model can pass on.
SMALL_POPULATION = 50_000
SOUNDS_LIKE = 0.65               # difflib ratio: Kune/Pune 0.75, Nakura/Nagpur 0.67
_MAJOR = {"PPLC", "PPLA", "PPLA2"}
_SETTLEMENT = {"city", "town", "village", "municipality", "hamlet", "suburb", "borough",
               "county", "district", "state_district", "locality", "isolated_dwelling"}
_HERE = ("here", "home", "my location", "current location", "me")
_COORDS = re.compile(r"^\s*-?\d+(?:\.\d+)?\s*,\s*-?\d+(?:\.\d+)?\s*$")
_searches: dict = {}
_nominatim_lock = threading.Lock()
_nominatim_last = [0.0]


def _norm(text) -> str:
    t = unicodedata.normalize("NFKD", str(text or ""))
    t = "".join(c for c in t if not unicodedata.combining(c)).lower()
    return " ".join(re.sub(r"[^a-z0-9 ]+", " ", t).split())


def _home_country() -> str:
    parts = [p.strip() for p in str(_cfg.get("user.location", "") or "").split(",") if p.strip()]
    return parts[-1] if len(parts) > 1 else ""


def usual_places() -> list[str]:
    """The user's own places: user.location's city, then user.places."""
    city = str(_cfg.get("user.location", "") or "").split(",")[0].strip()
    more = [str(p).strip() for p in (_cfg.get("user.places", []) or [])]
    return list(dict.fromkeys(p for p in [city, *more] if p))


def sounds_like(name: str, places: list[str]) -> str:
    """The usual place a misheard name is closest to, or ''."""
    n, best, score = _norm(name), "", 0.0
    for p in places:
        q = _norm(p)
        if q and q != n:
            r = difflib.SequenceMatcher(None, n, q).ratio()
            if r > score:
                best, score = p, r
    return best if score >= SOUNDS_LIKE else ""


def _place_search(name: str) -> list[dict]:
    key = _norm(name)
    if key not in _searches:
        try:
            r = _session.get("https://geocoding-api.open-meteo.com/v1/search",
                             params={"name": name, "count": 20, "language": "en"}, timeout=10)
            r.raise_for_status()
            _searches[key] = r.json().get("results") or []
        except Exception:
            return []
    return _searches[key]


def near():
    from core import nearby
    return nearby.shared(_cfg)


def _around_home() -> dict:
    """Nominatim's own way to prefer what's near the user's home: one request
    finds "FC Road" in Pune and "Taj Mahal" in Agra."""
    try:
        from skills.web import _geocode
        lat, lon = _geocode(str(_cfg.get("user.location", "") or ""))[:2]
        return {"viewbox": f"{lon - .4:.2f},{lat + .4:.2f},{lon + .4:.2f},{lat - .4:.2f}"}
    except Exception:
        return {}


def _nominatim(q: str, around: bool = False) -> list[dict]:
    extra = _around_home() if around else {}
    with _nominatim_lock:                  # their policy: one request a second
        wait = 1.05 - (time.time() - _nominatim_last[0])
        if wait > 0:
            time.sleep(wait)
        try:
            r = _session.get("https://nominatim.openstreetmap.org/search",
                             params={"q": q, "format": "jsonv2", "limit": 5, **extra},
                             headers={"Accept-Language": "en"}, timeout=10)
            r.raise_for_status()
            return r.json()
        except Exception:
            return []
        finally:
            _nominatim_last[0] = time.time()


def _in(res: dict, country: str) -> bool:
    c = _norm(country)
    return bool(c) and c in (_norm(res.get("country")), _norm(res.get("country_code")))


def _label(res: dict) -> str:
    state = res.get("admin1") if res.get("admin1") != res.get("name") else None
    return ", ".join(filter(None, [res.get("name"), state, res.get("country")]))


def _at_home(name: str, country: str) -> bool:
    raw = (name or "").strip()
    if not raw or raw.lower() in _HERE:
        return True
    first = raw.split(",")[0].strip()
    if any(_norm(p) == _norm(first) for p in usual_places()):
        return True
    return any(_norm(r.get("name")) == _norm(first) and _in(r, country)
               for r in _place_search(first))


def resolve_place(name: str, home: bool) -> tuple[tuple | None, str]:
    """((lat, lon, label) or None, a note for the model). With home=True the
    trip is in the user's country: only places there count, and a small or
    unknown one that sounds like a usual place becomes that place."""
    raw = _cleaned(name)
    parts = [p.strip() for p in raw.split(",") if p.strip()]
    if not parts or raw.lower() in _HERE or _COORDS.match(raw):
        return find_place(raw), ""
    if len(parts) > 1:                     # "Kune, Maharashtra": the user was specific
        return _precise(raw, parts)
    first = parts[0]
    country = _home_country() if home else ""
    usual = usual_places()
    same = next((p for p in usual if _norm(p) == _norm(first)), "")
    if same:
        return find_place(f"{same}, {country}" if country else same), ""
    exact = [r for r in _place_search(first) if _norm(r.get("name")) == _norm(first)]
    pool = [r for r in exact if _in(r, country)] if country else exact
    from skills.web import settle_place

    best = settle_place([r for r in pool if r.get("country") == pool[0].get("country")]) \
        if pool else None
    if best and ((best.get("population") or 0) >= SMALL_POPULATION
                 or best.get("feature_code") in _MAJOR):
        return (best["latitude"], best["longitude"], _label(best)), ""
    like = sounds_like(first, usual)
    if like:
        hit = find_place(f"{like}, {country}" if country else like)
        if hit:
            also = ""
            if best:
                where = best.get("admin1") or best.get("country") or ""
                also = (f" There is also a small place called {best.get('name')}"
                        + (f" in {where}" if where else "") + ": if that's the one they "
                        f"meant, call again with '{first}, {where}'.")
            return hit, (f"Heard '{first}' and took it as {like}, the user's usual place that "
                         f"sounds like it (speech recognition mishears names).{also}")
    here = near().closest(first) if home else None
    if here:
        return _near_hit(here), ("" if _norm(here[0]) == _norm(first) else
                                 f"Heard '{first}' and took it as {here[0]}, the place near the user's home that sounds like it.")
    if best:
        return (best["latitude"], best["longitude"], _label(best)), ""
    if not country:
        return find_place(raw), ""
    # Towns and villages only: "Lisbon, India" is otherwise a lane in Shastri Nagar.
    answers = _nominatim(f"{first}, {country}")
    # A sight or a building is a place to go too ("Statue of Unity", 1 Jan), by its full name.
    sights = [r for r in answers if " " in first and _norm(r.get("name")) == _norm(first)
              and r.get("addresstype") not in _WAYS]
    hits = sights[:1] or [r for r in answers
            if r.get("addresstype") in _SETTLEMENT
            and difflib.SequenceMatcher(None, _norm(first), _norm(r.get("name"))).ratio() >= 0.8]
    hits.sort(key=lambda r: _norm(r.get("name")) != _norm(first))
    if hits:
        label = ", ".join(hits[0].get("display_name", first).split(", ")[:3])
        return (float(hits[0]["lat"]), float(hits[0]["lon"]), label), ""
    if exact:
        where = list(dict.fromkeys(r.get("country") for r in exact if r.get("country")))[:3]
        return None, (f"Couldn't find '{first}' in {country}; places with that name are in "
                      f"{', '.join(where)}. Ask the user which place they meant (it may have been "
                      f"misheard); for one abroad, call again with its country, e.g. "
                      f"'{first}, {where[0]}'.")
    if area := _area_in(first):
        return _near_hit(area), _inexact(raw, area[0])
    return None, ""


INEXACT = "Not on the map by itself:"
_WAYS = {"road", "primary", "secondary", "tertiary", "residential", "railway", "highway", "service", "unclassified", "trunk"}


def _inexact(asked: str, took: str) -> str:
    return (f"{INEXACT} '{asked}', so the route uses {took}. Say that in a few words; the Google Maps link "
            f"has the full name and finds the exact spot.")


def maps_name(asked: str, hit: tuple, note: str) -> str:
    """What Google Maps is asked for: it knows buildings OpenStreetMap doesn't."""
    return _cleaned(asked) if note.startswith(INEXACT) else hit[2]


def _cleaned(name: str) -> str:
    """Without the model's question marks and JARVIS's own name ("Lonauda Jarvis")."""
    out = " ".join(re.sub(r"[?!]", " ", str(name or "")).split()).strip(" ,.")
    own = re.escape(str(_cfg.get("assistant.name", "Jarvis")))
    return re.sub(rf"(?i)[\s,]+{own}$", "", out) or out


def _near_hit(place: tuple) -> tuple:
    city = str(_cfg.get("user.location", "") or "").split(",")
    return float(place[2]), float(place[3]), ", ".join([place[0], *(p.strip() for p in city[1 if place[1] in ("town", "city") else 0:])])


def _area_in(words: str) -> tuple | None:
    """A place near home among these words: "Punawale Lakeview Horizon"."""
    names = re.findall(r"[A-Za-z]{5,}", words)
    return next((p for n in names if (p := near().exact(n))), None) or next((p for n in names if (p := near().closest(n, 0.8))), None)


def _precise(raw: str, parts: list[str]) -> tuple[tuple | None, str]:
    """A name with its area: as it stands; the same name without the street in
    between, the one nearest that street; else the area it's in."""
    if here := near().exact(parts[0]):
        return _near_hit(here), ""
    if hit := find_place(raw):
        return hit, ""
    first, last = parts[0], parts[-1]
    if len(parts) > 2:
        same = [h for h in _nominatim(f"{first}, {last}") if _norm(h.get("name")) == _norm(first)]
        if same:
            street = next(iter(_nominatim(f"{parts[-2]}, {last}")), None) if len(same) > 1 else None
            if street:
                there = float(street["lat"]), float(street["lon"])
                same.sort(key=lambda h: haversine(there, (float(h["lat"]), float(h["lon"]))))
            h = same[0]
            return (float(h["lat"]), float(h["lon"]), ", ".join([first, *_area(h)[:3]])), \
                f"No {first} on the map in {parts[-2]}: took the one in {', '.join(_area(h)[:3])}. Say so in a few words."
    whole = {_norm(p) for p in usual_places()}
    for part in parts[1:] + parts[:1]:
        area = near().exact(part) or _area_in(part)
        if area and _norm(area[0]) not in whole:
            return _near_hit(area), _inexact(raw, area[0])
    for i in range(1, len(parts) - (_norm(last) in whole)):       # all of Pune isn't an area
        if hit := find_place(", ".join(parts[i:])):
            return hit, _inexact(raw, hit[2].split(",")[0])
    return None, ""


def _area(hit: dict) -> list[str]:
    """Where a find is, the way a person says it: "Koregaon Park", "Pune"."""
    home = _norm(_home_country())
    parts = [p.strip() for p in str(hit.get("display_name") or "").split(",")]
    parts = [re.sub(r" District$", "", p) for p in parts]
    return list(dict.fromkeys(p for p in parts[1:] if p and _norm(p) not in (home, _norm(hit.get("name")))
                              and not re.search(r"\d{3,}|district|^ward\b|^\d+$", p, re.I)))


def where_is(place: str, keep: bool = True) -> str:
    """One request to OpenStreetMap, in about a second."""
    asked = _cleaned(place)
    if not asked:
        return "NOT FOUND: no place was named. Ask which one."
    country, took = _home_country(), ""
    def look(name: str) -> list[dict]:
        # Something small by that name abroad isn't it: "EPC Road" is a lane in South Sudan.
        return [h for h in _nominatim(name, around=True) if not country or float(h.get("importance") or 0.5) > 0.3
                or _norm(country) in _norm(h.get("display_name"))]
    try:
        hits = look(asked) or ("," in asked and look(asked.split(",")[0])) or []
        if not hits and (near_by := near().closest(asked.split(",")[0]) or _area_in(asked)):
            took = f"Heard '{asked}', which isn't on the map; the closest name around here is {near_by[0]}. "
            hits = look(near_by[0])
    except Exception as e:
        return f"Couldn't look it up just now ({e}). Say so; never guess where it is."
    if not hits:
        return (f"NOT FOUND: '{asked}' isn't on the map. Say you can't find it, and ask whether the name was heard right. "
                "Never guess where it is.")
    found = {}
    for h in hits:
        found.setdefault(", ".join(_area(h)[:4]), h)
    lines = [f"{h.get('name') or asked} ({str(h.get('addresstype') or 'place').replace('_', ' ')}): {area}" for area, h in list(found.items())[:3]]
    if keep and not took:
        near().used(asked)
    return (took + "On the map: " + "; ".join(lines) + ". Say only this about it: what it's like, what's on there and how busy "
            "it is aren't here. For opening hours or what's on, search the web.")


def _valhalla(points, vehicle: str) -> dict:
    costing = VEHICLES[vehicle][0]
    body = {"locations": [{"lat": p[0], "lon": p[1]} for p in points], "costing": costing,
            "units": "kilometers", "directions_options": {"units": "kilometers"}}
    r = _session.post(_cfg.get("maps.router", "https://valhalla1.openstreetmap.de").rstrip("/") + "/route",
                      json=body, timeout=40)
    data = r.json()
    if "trip" not in data:
        raise RuntimeError(str(data.get("error") or data)[:160])
    coords, roads = [], {}
    for leg in data["trip"]["legs"]:
        coords.extend(decode_polyline(leg["shape"]))
        for man in leg.get("maneuvers", []):
            for name in man.get("street_names", [])[:1]:
                roads[name] = roads.get(name, 0.0) + float(man.get("length") or 0)
    summary = data["trip"]["summary"]
    return {"coords": coords, "km": float(summary["length"]), "hours": float(summary["time"]) / 3600,
            "roads": sorted(roads.items(), key=lambda kv: -kv[1])[:6], "router": "Valhalla"}


def _osrm(points) -> dict:
    base = _cfg.get("maps.router_backup", "https://router.project-osrm.org").rstrip("/")
    where = ";".join(f"{p[1]},{p[0]}" for p in points)
    r = _session.get(f"{base}/route/v1/driving/{where}",
                     params={"overview": "full", "geometries": "geojson"}, timeout=40)
    data = r.json()
    if data.get("code") != "Ok":
        raise RuntimeError(data.get("message") or data.get("code"))
    rt = data["routes"][0]
    return {"coords": [(c[1], c[0]) for c in rt["geometry"]["coordinates"]],
            "km": rt["distance"] / 1000, "hours": rt["duration"] / 3600, "roads": [],
            "router": "OSRM"}


def road_route(points, vehicle: str) -> dict:
    try:
        return _valhalla(points, vehicle)
    except Exception as e:
        first = f"{type(e).__name__}: {e}"
    route = _osrm(points)                     # raises if this fails too
    route["warning"] = (f"Valhalla was unavailable ({first[:80]}), so this is a car route "
                        + ("and may use roads where two-wheelers are banned, such as expressways."
                           if not VEHICLES[vehicle][1] else "."))
    return route


def _overpass(bbox: str, first: int = 0) -> list[dict]:
    return ask_overpass(OVERPASS_QUERY.format(bbox=bbox), first)


def ask_overpass(query: str, first: int = 0) -> list[dict]:
    """A query's answer, from the first Overpass server that answers
    (starting at server number `first`, so two fetches at once go to
    different servers). A server that fails rests for a while."""
    servers = list(_cfg.get("maps.overpass_servers") or [
        "https://maps.mail.ru/osm/tools/overpass/api/interpreter",
        "https://overpass-api.de/api/interpreter",
        "https://overpass.private.coffee/api/interpreter"])
    servers = servers[first % len(servers):] + servers[:first % len(servers)]
    problems = []
    deadline = time.monotonic() + float(_cfg.get("maps.piece_timeout_seconds", 180))
    for attempt in range(3):
        # Measured 10 Dec: a busy server's first answer is often "too many
        # requests" or an error page, and the same query works seconds later.
        usable = [u for u in servers if _bench.get(u, 0) <= time.time()] or servers
        for url in usable:
            if time.monotonic() > deadline:
                break
            try:
                r = _session.post(url, data={"data": query}, timeout=70)
                if "json" in r.headers.get("content-type", ""):
                    return r.json().get("elements", [])
                problems.append(f"{url.split('/')[2]} {r.status_code}")
                _bench[url] = time.time() + (15 if r.status_code in (429, 504) else 90)
            except Exception as e:
                problems.append(f"{url.split('/')[2]} {type(e).__name__}")
                _bench[url] = time.time() + 90
        if time.monotonic() > deadline:
            break
        time.sleep(4 * (attempt + 1))
    raise RuntimeError("; ".join(problems[-3:]) or "no Overpass server answered")


def _kind(tags: dict) -> str | None:
    a, place = tags.get("amenity"), tags.get("place")
    if a == "fuel":
        return "fuel"
    if a in ("restaurant", "fast_food", "cafe", "food_court"):
        return "food"
    if a == "hospital":
        return "hospital"
    if a in ("clinic", "doctors"):
        return "clinic"
    if a == "drinking_water" or tags.get("natural") == "water":
        return "water"
    if place in ("village", "town", "city"):
        return place
    if tags.get("tourism") in ("hotel", "motel", "guest_house"):
        return "stay"
    return None


def _detail(kind: str, tags: dict) -> str:
    bits = []
    if kind == "fuel":
        bits.append(tags.get("brand") or tags.get("operator") or "")
    if kind == "food":
        bits.append((tags.get("cuisine") or "").replace(";", ", ").replace("_", " "))
    if kind == "water":
        bits.append("drinking water" if tags.get("amenity") == "drinking_water" else
                    tags.get("water", "lake").replace("_", " "))
    if kind in ("village", "town", "city") and tags.get("population"):
        bits.append(f"population {tags['population']}")
    if tags.get("opening_hours") == "24/7":
        bits.append("open 24 hours")
    return ", ".join(b for b in bits if b)


# Through a city a 3 km radius holds hundreds of hospitals (613 on Mumbai to
# Nashik, 10 Dec), which buries the useful ones: per 5 km of road, keep the
# ones nearest the road. Fuel, water and villages are all kept.
KEEP_PER_5KM = {"food": 3, "stay": 3, "hospital": 2, "clinic": 2}


def thin_places(places: list[dict]) -> list[dict]:
    bins: dict[tuple, list] = {}
    kept = []
    for p in places:
        if p["kind"] in KEEP_PER_5KM:
            bins.setdefault((p["kind"], int(p["km"] // 5)), []).append(p)
        else:
            kept.append(p)
    for (kind, _bin), group in bins.items():
        group.sort(key=lambda p: (not p.get("name"), p["off"]))
        kept.extend(group[:KEEP_PER_5KM[kind]])
    return sorted(kept, key=lambda p: p["km"])


def places_in_piece(line: Line, lo: int, hi: int, server: int = 0) -> list[dict]:
    pts = line.thin[lo:hi]
    pad = 0.05                                 # ~5 km: the widest radius (cities)
    bbox = (f"{min(p[0] for p in pts) - pad:.4f},{min(p[1] for p in pts) - pad:.4f},"
            f"{max(p[0] for p in pts) + pad:.4f},{max(p[1] for p in pts) + pad:.4f}")
    found = []
    for el in _overpass(bbox, server):
        tags = el.get("tags") or {}
        kind = _kind(tags)
        lat = el.get("lat") or (el.get("center") or {}).get("lat")
        lon = el.get("lon") or (el.get("center") or {}).get("lon")
        if not kind or lat is None:
            continue
        if kind == "water" and tags.get("natural") == "water" and not tags.get("name"):
            continue
        # The whole route, not just this piece: a box also holds road that
        # belongs to the pieces either side.
        km, off = line.nearest((lat, lon), max(0, lo - 40), min(len(line.thin), hi + 40))
        if off > KINDS[kind]:
            continue
        name = tags.get("name:en") or tags.get("name") or ""
        if kind in ("village", "town", "city") and not name:
            continue
        found.append({"id": f"{el.get('type', 'n')[0]}{el.get('id')}", "kind": kind,
                      "name": name, "lat": round(lat, 6), "lon": round(lon, 6),
                      "km": round(km, 1), "off": round(off, 2), "detail": _detail(kind, tags)})
    return thin_places(found)


def _google_places(line: Line) -> list[dict]:
    """Google's Places API (New), Text Search along the route. Needs
    GOOGLE_MAPS_API_KEY and billing. Written to Google's documentation
    (searchAlongRouteParameters); not yet run against the real service."""
    key = _cfg.secret("GOOGLE_MAPS_API_KEY")
    if not key:
        raise RuntimeError("GOOGLE_MAPS_API_KEY isn't set in .env")
    step = max(1, len(line.thin) // 400)
    enc = encode_polyline(line.thin[::step] + [line.thin[-1]])
    out = []
    for kind, text in (("fuel", "petrol pump"), ("food", "restaurant dhaba"),
                       ("hospital", "hospital"), ("stay", "hotel")):
        token = None
        for _page in range(3):
            body = {"textQuery": text, "pageSize": 20,
                    "searchAlongRouteParameters": {"polyline": {"encodedPolyline": enc}}}
            if token:
                body["pageToken"] = token
            r = _session.post("https://places.googleapis.com/v1/places:searchText", json=body, timeout=20,
                              headers={"X-Goog-Api-Key": key, "X-Goog-FieldMask":
                                       "places.id,places.displayName,places.location,places.rating,"
                                       "places.userRatingCount,places.formattedAddress,nextPageToken"})
            r.raise_for_status()
            data = r.json()
            for p in data.get("places", []):
                lat, lon = p["location"]["latitude"], p["location"]["longitude"]
                km, off = line.nearest((lat, lon))
                rating = (f"rated {p['rating']} ({p.get('userRatingCount', 0)})"
                          if p.get("rating") else "")
                out.append({"id": "g" + p["id"], "kind": kind,
                            "name": (p.get("displayName") or {}).get("text", ""),
                            "lat": lat, "lon": lon, "km": round(km, 1), "off": round(off, 2),
                            "detail": rating})
            token = data.get("nextPageToken")
            if not token:
                break
    return out


def _town_near(lat: float, lon: float) -> str:
    try:
        r = _session.get("https://nominatim.openstreetmap.org/reverse",
                         params={"lat": lat, "lon": lon, "zoom": 10, "format": "json"}, timeout=10)
        a = r.json().get("address", {})
        return (a.get("city") or a.get("town") or a.get("village") or a.get("county")
                or a.get("state_district") or "")
    except Exception:
        return ""


def _elevation(line: Line) -> dict:
    pts = line.sample(100)
    r = _session.get("https://api.open-meteo.com/v1/elevation", timeout=15, params={
        "latitude": ",".join(f"{p[1][0]:.4f}" for p in pts),
        "longitude": ",".join(f"{p[1][1]:.4f}" for p in pts)})
    r.raise_for_status()
    metres = [round(m) for m in r.json()["elevation"]]
    climb = sum(max(0, b - a) for a, b in zip(metres, metres[1:]))
    top = max(range(len(metres)), key=lambda i: metres[i])
    return {"km": [p[0] for p in pts], "m": metres, "climb": round(climb),
            "highest": metres[top], "highest_km": pts[top][0], "lowest": min(metres)}


def _weather(spots: list[dict]) -> list[dict]:
    from skills.web import _WMO
    r = _session.get("https://api.open-meteo.com/v1/forecast", timeout=15, params={
        "latitude": ",".join(f"{s['lat']:.3f}" for s in spots),
        "longitude": ",".join(f"{s['lon']:.3f}" for s in spots),
        "daily": "temperature_2m_max,temperature_2m_min,precipitation_probability_max,weather_code",
        "forecast_days": 3, "timezone": "auto"})
    r.raise_for_status()
    data = r.json()
    data = data if isinstance(data, list) else [data]
    out = []
    for spot, d in zip(spots, data):
        days = d.get("daily", {})
        for i, date in enumerate(days.get("time", [])[:3]):
            out.append({"place": spot["name"], "date": date,
                        "max": round(days["temperature_2m_max"][i]),
                        "min": round(days["temperature_2m_min"][i]),
                        "rain": days["precipitation_probability_max"][i],
                        "sky": _WMO.get(days["weather_code"][i], "")})
    return out


# ----------------------------------------------------------------------
# the plan
# ----------------------------------------------------------------------
def _gmaps_dir(origin: str, dest: str, via: list[str], mode: str) -> str:
    url = (f"https://www.google.com/maps/dir/?api=1&origin={quote_plus(origin)}"
           f"&destination={quote_plus(dest)}&travelmode={mode}")
    return url + (f"&waypoints={quote_plus('|'.join(via))}" if via else "")


def gmaps_search(query: str) -> str:
    return f"https://www.google.com/maps/search/?api=1&query={quote_plus(query)}"


def _days(line: Line, hours: float, day_km: float, names: list[str]) -> list[dict]:
    n = max(1, math.ceil(line.total / day_km - 0.15))   # a 370 km ride is still one day
    out, start = [], 0.0
    for d in range(n):
        end = line.total if d == n - 1 else line.total * (d + 1) / n
        lat, lon = line.at(end)
        name = names[d] if d < len(names) and names[d] else f"around km {end:.0f}"
        out.append({"day": d + 1, "from_km": round(start), "to_km": round(end),
                    "km": round(end - start), "hours": round(hours * (end - start) / line.total, 1),
                    "end": name, "lat": lat, "lon": lon})
        start = end
    return out


def _cache_file(key: str) -> Path:
    d = _cfg.data_dir / "routes"
    d.mkdir(parents=True, exist_ok=True)
    return d / f"{key}.json"


def _slug(text: str) -> str:
    return re.sub(r"[^a-z0-9]+", "-", text.lower()).strip("-")[:50] or "route"


def _speak_km(km: float) -> str:
    return f"{km:,.0f} kilometres"


def _summary(plan: dict) -> str:
    places = plan.get("places") or []
    counts = {}
    for p in places:
        counts[p["kind"]] = counts.get(p["kind"], 0) + 1
    parts = [f"{counts[k]} {WORDS[k]}" for k in ("fuel", "food", "hospital", "stay", "water")
             if counts.get(k)]
    fuel = sorted(p["km"] for p in places if p["kind"] == "fuel")
    gap = ""
    if fuel:
        marks = [0.0] + fuel + [plan["km"]]
        i = max(range(len(marks) - 1), key=lambda j: marks[j + 1] - marks[j])
        g = marks[i + 1] - marks[i]
        if g > 60:
            where = f"after kilometre {marks[i]:.0f}" if i else "from the start"
            gap = (f" OpenStreetMap shows no fuel for {_speak_km(g)} {where}; it misses many pumps, "
                   f"so check Google Maps before that stretch.")
    elif plan.get("provider") == "OpenStreetMap":
        gap = " OpenStreetMap lists no fuel stations on this road; use the Google Maps buttons for fuel."
    days = plan.get("days") or []
    day_line = ""
    if len(days) > 1:
        day_line = " " + " ".join(f"Day {d['day']} ends at {d['end']}." for d in days[:-1])
    wx = plan.get("weather") or []
    wx_line = ""
    if wx:
        hi = max(w["max"] for w in wx)
        rain = max(w["rain"] or 0 for w in wx)
        wx_line = f" Up to {hi} degrees along the way" + (f", with up to {rain} percent chance of rain." if rain >= 30 else ", little chance of rain.")
    found = ", ".join(parts) if parts else "few places"
    return (f"the stops along your route are on the map: {found}.{gap}{day_line}{wx_line}").strip()


def _push(name: str, js: str) -> None:
    try:
        visuals.run_js(name, js)
    except Exception:
        pass


def _enrich(key: str, name: str, plan: dict, title: str, path: Path) -> tuple[str, str]:
    """Background: names for the overnight stops, elevation, weather, then
    places piece by piece (nearest first), pushed into the open page."""
    line = Line(plan["route"])
    started = time.monotonic()
    try:
        names = []
        if len(plan["days"]) > 1:
            background.step("naming the overnight stops")
        for d in plan["days"][:-1]:
            names.append(_town_near(d["lat"], d["lon"]))
            time.sleep(1.0)                       # Nominatim: one request a second
        plan["days"] = _days(line, plan["hours"], plan["day_km"], names + [plan["dest"]])
        _push(name, f"jvRoute.setDays({json.dumps(plan['days'])})")
        background.step("measuring the climbs")
        try:
            plan["elevation"] = _elevation(line)
            _push(name, f"jvRoute.setElevation({json.dumps(plan['elevation'])})")
        except Exception as e:
            print(f"   [maps] elevation: {e}")
        background.step("checking the weather on the way")
        try:
            spots = ([{"name": plan["origin"], "lat": line.coords[0][0], "lon": line.coords[0][1]}]
                     + [{"name": d["end"], "lat": d["lat"], "lon": d["lon"]} for d in plan["days"]])
            plan["weather"] = _weather(spots)
            _push(name, f"jvRoute.setWeather({json.dumps(plan['weather'])})")
        except Exception as e:
            print(f"   [maps] weather: {e}")

        seen, failed = set(), 0
        background.step("finding places to stop")
        if plan["provider"] == "Google":
            try:
                found = _google_places(line)
                plan["places"] = found
                _push(name, f"jvRoute.addPlaces({json.dumps(found)})")
            except Exception as e:
                print(f"   [maps] Google places failed ({e}); using OpenStreetMap")
                plan["provider"] = "OpenStreetMap"
        if plan["provider"] == "OpenStreetMap":
            from concurrent.futures import ThreadPoolExecutor, as_completed
            pieces = line.pieces(float(_cfg.get("maps.piece_km", 60)))
            # Two stretches at a time, each from a different server, nearest first.
            with ThreadPoolExecutor(max_workers=2) as pool:
                jobs = {pool.submit(places_in_piece, line, lo, hi, n % 2): n
                        for n, (lo, hi) in enumerate(pieces)}
                done = 0
                background.step(f"finding places to stop: stretch 1 of {len(pieces)}")
                for n, job in enumerate(as_completed(jobs), 1):
                    if n < len(pieces):
                        background.step(f"finding places to stop: stretch {n + 1} of {len(pieces)}")
                    try:
                        found = [p for p in job.result() if p["id"] not in seen]
                    except Exception as e:
                        failed += 1
                        print(f"   [maps] stretch {jobs[job] + 1}/{len(pieces)} failed: {str(e)[:120]}")
                        continue
                    done += 1
                    seen.update(p["id"] for p in found)
                    plan["places"].extend(found)
                    _push(name, f"jvRoute.addPlaces({json.dumps(found)}); jvRoute.setStatus("
                                f"{json.dumps(f'{done} of {len(pieces)} stretches loaded')})")
        plan["complete"] = failed == 0
        plan["places"].sort(key=lambda p: p["km"])
        _cache_file(key).write_text(json.dumps(plan), encoding="utf-8")
        visuals.save_page(name, page_html(plan), title, keep_source=False)   # reopen with everything
        status = ("all stretches loaded" if not failed else
                  f"{failed} stretch{'es' if failed > 1 else ''} couldn't be loaded")
        _push(name, f"jvRoute.setStatus({json.dumps(status)})")
    finally:
        with _lock:
            _running.pop(key, None)
    took = time.monotonic() - started
    spoken = _summary(plan) + (" A few stretches couldn't be loaded; ask me again later to fill them in."
                               if failed else "")
    note = (f"Route '{name}' is complete on screen ({len(plan['places'])} places from "
            f"{plan['provider']}, {took:.0f} s). {spoken} Google Maps for the whole route: "
            f"{plan['gmaps']}")
    return spoken, note


def plan_route(origin: str, destination: str, via: str = "", vehicle: str = "car",
               daily_km: int = 0) -> str:
    try:
        vehicle = (vehicle or "car").strip().lower()
        vehicle = ALIASES.get(vehicle, vehicle)
        if vehicle not in VEHICLES:
            vehicle = "car"
        stops = [p.strip() for p in re.split(r"[;|]", via or "") if p.strip()]
        names = [origin or "", *stops, destination or ""]
        country = _home_country()
        home = bool(country) and any(_at_home(n, country) for n in names)
        found, notes, spoken = [], [], []
        for n in names:
            hit, note = resolve_place(n, home)
            if hit:
                near().used(_cleaned(n) if note.startswith(INEXACT) or not note else "")
            if hit is None:
                return note or (f"Couldn't find '{n or 'the start'}' on the map. Ask for a nearby "
                                f"town or the full name.")
            found.append(hit)
            spoken.append(maps_name(n, hit, note))
            if note:
                notes.append(note)
        said = " ".join(notes) + (" Say which place you took it as. " if notes else "")
        labels = [f[2].split(",")[0] for f in found]
        key = hashlib.sha1("|".join([vehicle, *[f"{f[0]:.3f},{f[1]:.3f}" for f in found]])
                           .encode()).hexdigest()[:16]
        name = "route-" + _slug("-".join([labels[0], labels[-1]]))
        title = f"{labels[0]} to {labels[-1]}"
        day_km = float(daily_km or _cfg.get(f"maps.day_km.{vehicle}", DAY_KM[vehicle]))

        cached = None
        try:
            cached = json.loads(_cache_file(key).read_text(encoding="utf-8"))
        except Exception:
            pass
        if cached and cached.get("complete") and cached.get("day_km") == day_km:
            plan = cached
        else:
            route = road_route([(f[0], f[1]) for f in found], vehicle)
            line = Line(route["coords"])
            hours = route["hours"]
            places_from = _cfg.get("maps.places", "osm")
            plan = {"key": key, "origin": labels[0], "dest": labels[-1], "via": labels[1:-1],
                    "vehicle": vehicle, "km": round(route["km"], 1), "hours": round(hours, 1),
                    "roads": route["roads"], "router": route["router"],
                    "warning": route.get("warning", ""), "day_km": day_km,
                    "route": [(round(a, 5), round(b, 5)) for a, b in line.coords],
                    "days": _days(line, hours, day_km, [""] * 50), "places": [],
                    "provider": "Google" if places_from == "google" else "OpenStreetMap",
                    "complete": False}
            plan["days"][-1]["end"] = labels[-1]
        plan["gmaps"] = _gmaps_dir(spoken[0], spoken[-1], spoken[1:-1],
                                   VEHICLES[vehicle][2])
        path = visuals.save_page(name, page_html(plan), title, keep_source=False)
        errors = visuals.present(name, path, title, kind="route")
        if errors:
            print(f"   [maps] the route page reported: {errors}")

        roads = ", ".join(r for r, _km in plan["roads"][:3])
        days = plan["days"]
        head = (f"On screen: {title}, {plan['km']:.0f} km by {VEHICLES[vehicle][3]}"
                + (" (roads where two-wheelers are banned, such as expressways, avoided)"
                   if vehicle in ("motorbike", "scooter") and plan["router"] == "Valhalla" else "")
                + f", about {plan['hours']:.0f} hours of {'driving' if vehicle == 'car' else 'riding'}"
                + (f", mostly {roads}" if roads else "")
                + (f". Suggested {len(days)} days of about {days[0]['km']} km." if len(days) > 1 else ".")
                + (f" Warning: {plan['warning']}" if plan.get("warning") else ""))
        head = said + head
        if plan.get("complete"):
            return (head + " " + _summary(plan)[0].upper() + _summary(plan)[1:]
                    + f" Google Maps for the whole route: {plan['gmaps']}")
        with _lock:
            busy = key in _running
            _running.setdefault(key, time.time())
        if not busy:
            background.run(f"stops along {title}", lambda: _enrich(key, name, plan, title, path))
        return (head + f" Fuel, food, hospitals, water, villages and places to stay from "
                f"{plan['provider']} are being added along the route, nearest first, usually within "
                f"a minute or two; the user is told when they're all in. Say what you know now in a "
                f"sentence or two. The page has Google Maps buttons for Google's own listings; to "
                f"open the whole route in Google Maps: open_url('{plan['gmaps']}').")
    except Exception as e:
        return f"Couldn't plan that route: {e}"


# ----------------------------------------------------------------------
# the page
# ----------------------------------------------------------------------
PAGE = r"""<jv-app title="__TITLE__" subtitle="__SUBTITLE__" status="ROUTE" footer="__FOOTER__">
<jv-grid cols="12">
  <jv-panel title="Route" tag="__ROUTER__" span="8" rows="3" flush><jv-map id="map" layer="street" height="600" chips="false"></jv-map></jv-panel>
  <jv-panel title="Journey" span="4">
    <jv-row><jv-stat label="Distance" value="__KM__" unit="km"></jv-stat><jv-stat label="Riding" value="__HOURS__" unit="h"></jv-stat>
    <jv-stat label="Days" value="__DAYS__"></jv-stat></jv-row>
    <div id="roads" class="jv-dim" style="font-size:12px;margin:6px 0 10px"></div>
    <div id="warn" class="jv-warn" style="font-size:12px"></div>
    <a class="jv-button" id="gm" target="_blank">Whole route in Google Maps</a>
  </jv-panel>
  <jv-panel title="Day by day" span="4" scroll height="200"><jv-timeline id="days"></jv-timeline></jv-panel>
  <jv-panel title="Along the way" id="along" tag="loading" span="4" scroll height="236">
    <div class="jv-chips" id="kinds" style="margin-bottom:6px"></div><div id="stops"></div></jv-panel>
  <jv-panel title="Elevation" id="elev" tag="loading" span="8"><div class="jv-dim" id="elevnote" style="font-size:12px"></div></jv-panel>
  <jv-panel title="Weather on the way" span="4" scroll height="210"><div id="wx" class="jv-dim">loading</div></jv-panel>
</jv-grid></jv-app>
<script>
const D = __DATA__;
JV.ready(() => {
  const map = document.getElementById("map");
  map.setData({route: {latlngs: D.route}, markers: D.markers});
  document.getElementById("gm").href = D.gmaps;
  document.getElementById("roads").textContent = D.roads.length ? "Mostly " + D.roads.map(r => r[0]).slice(0, 4).join(", ") : "";
  document.getElementById("warn").textContent = D.warning || "";
  const shown = new Set(Object.keys(JV.kinds)), all = [];
  const along = document.getElementById("along");
  const tag = t => { const el = along.querySelector(".jv-tag"); if (el) el.textContent = t; };
  function renderStops() {
    const box = document.getElementById("stops"), counts = {};
    all.forEach(p => counts[p.kind] = (counts[p.kind] || 0) + 1);
    const chips = document.getElementById("kinds");
    chips.innerHTML = "";
    Object.keys(counts).forEach(k => {
      const c = document.createElement("span"), meta = JV.kinds[k] || JV.kinds.poi;
      c.className = "jv-chip" + (shown.has(k) ? "" : " off");
      c.style.setProperty("--c", meta[0]);
      c.innerHTML = JV.esc(meta[2]) + "<b>" + counts[k] + "</b>";
      c.onclick = () => { shown.has(k) ? shown.delete(k) : shown.add(k); map.toggle(k, shown.has(k)); renderStops(); };
      chips.appendChild(c);
    });
    const rows = all.filter(p => shown.has(p.kind) && !["village", "town", "city"].includes(p.kind)).slice(0, 400);
    box.innerHTML = rows.map((p, i) => `<jv-item data-i="${i}" label="${JV.esc(p.name || (JV.kinds[p.kind] || JV.kinds.poi)[2])}"
      sub="${JV.esc((JV.kinds[p.kind] || JV.kinds.poi)[2] + (p.detail ? " · " + p.detail : "") + (p.off != null ? " · " + (p.off < 1 ? Math.round(p.off * 1000) + " m off" : p.off.toFixed(1) + " km off") : ""))}"
      value="km ${Math.round(p.km)}" color="${(JV.kinds[p.kind] || JV.kinds.poi)[0]}" style="cursor:pointer"></jv-item>`).join("");
    box.querySelectorAll("jv-item").forEach(el => el.onclick = () => { const p = rows[+el.dataset.i]; map.focus(p.lat, p.lon, 15); });
  }
  window.jvRoute = {
    addPlaces(list) { if (!list.length) return; all.push(...list); all.sort((a, b) => a.km - b.km); map.addPlaces(list); renderStops(); },
    setStatus(text) { tag(text); },
    setDays(days) {
      const tl = document.getElementById("days");
      tl.innerHTML = "";
      days.forEach(d => {
        const e = document.createElement("jv-event");
        e.setAttribute("time", "DAY " + d.day + " · " + d.km + " KM · ~" + d.hours + " H");
        e.setAttribute("label", "km " + d.from_km + " to " + d.to_km + ": overnight at " + d.end);
        e.setAttribute("status", d.day === days.length ? "done" : "now");
        const q = encodeURIComponent, near = d.lat.toFixed(4) + "," + d.lon.toFixed(4);
        e.innerHTML = ["petrol pump", "dhaba restaurant", "hotel", "hospital"].map((w, i) =>
          `<a class="jv-button" style="padding:3px 8px;font-size:10px;margin:4px 4px 0 0" target="_blank"
            href="https://www.google.com/maps/search/?api=1&query=${q(w + " near " + (d.end.startsWith("around") ? near : d.end))}">${["Fuel", "Food", "Stay", "Hospital"][i]}</a>`).join("");
        tl.appendChild(e);
        if (d.day < days.length) map.pin({name: "Day " + d.day + " overnight: " + d.end, lat: d.lat, lon: d.lon, kind: "stay", label: String(d.day)});
      });
    },
    setElevation(e) {
      const panel = document.getElementById("elev");
      panel.querySelector(".jv-tag") && (panel.querySelector(".jv-tag").textContent = "climb " + e.climb + " m");
      document.getElementById("elevnote").textContent = "Highest " + e.highest + " m at km " + Math.round(e.highest_km) + " · lowest " + e.lowest + " m · " + e.climb + " m of climbing";
      const c = document.createElement("jv-chart");
      c.setAttribute("type", "area"); c.setAttribute("height", "150"); c.setAttribute("xlabel", "km"); c.setAttribute("ylabel", "metres");
      c.setAttribute("labels", JSON.stringify(e.km.map(k => Math.round(k))));
      c.setAttribute("series", JSON.stringify([{name: "Elevation", data: e.m}]));
      document.getElementById("elevnote").after(c);
    },
    setWeather(w) {
      const box = document.getElementById("wx");
      box.className = "";
      box.innerHTML = w.map(x => `<jv-item label="${JV.esc(x.place)} · ${JV.esc(x.date.slice(5))}" sub="${JV.esc(x.sky)}${x.rain != null ? " · rain " + x.rain + "%" : ""}"
        value="${x.max}° / ${x.min}°" status="${x.rain >= 50 ? "warn" : "ok"}"></jv-item>`).join("");
    },
  };
  jvRoute.setDays(D.days);
  if (D.places.length) jvRoute.addPlaces(D.places);
  if (D.elevation) jvRoute.setElevation(D.elevation);
  if (D.weather) jvRoute.setWeather(D.weather);
  tag(D.complete ? "all stretches loaded" : "loading");
});
</script>"""


def page_html(plan: dict) -> str:
    line_start, line_end = plan["route"][0], plan["route"][-1]
    markers = [{"name": plan["origin"], "lat": line_start[0], "lon": line_start[1], "kind": "start"},
               {"name": plan["dest"], "lat": line_end[0], "lon": line_end[1], "kind": "end"}]
    data = dict(plan, markers=markers)
    data.pop("key", None)
    payload = json.dumps(data).replace("</", "<\\/")
    vehicle = VEHICLES[plan["vehicle"]][3]
    subs = {
        "__TITLE__": f"{plan['origin']} to {plan['dest']}",
        "__SUBTITLE__": f"{vehicle} route · {plan['km']:.0f} km · about {plan['hours']:.0f} h",
        "__FOOTER__": (f"Route: {plan['router']} · Places: {plan['provider']}"
                       + (" (misses many pumps and dhabas: use the Google Maps buttons)"
                          if plan["provider"] == "OpenStreetMap" else "")
                       + " · Elevation and weather: Open-Meteo"),
        "__ROUTER__": plan["router"], "__KM__": f"{plan['km']:.0f}", "__HOURS__": f"{plan['hours']:.1f}",
        "__DAYS__": str(len(plan["days"])),
    }
    html = PAGE
    for k, v in subs.items():
        html = html.replace(k, visuals.html_escape(v))
    return html.replace("__DATA__", payload)


def register(reg) -> None:
    reg.add("plan_route",
            "Plan a real road trip and show it on a live map: the actual route (two-wheelers kept "
            "off expressways), distance, riding time, main roads, a day-by-day split with "
            "overnight towns, elevation, weather, and real fuel stations, food, hospitals, water, "
            "villages and places to stay along the way, with Google Maps buttons. Use for any "
            "route, trip, ride or 'map from A to B', and for changes to one ('add terrain', 'show "
            "petrol pumps'): call it again with the same places. Never draw a route yourself.",
            obj({"origin": s("Where the trip starts: a town, city or address. Blank = the user's "
                             "home city."),
                 "destination": s("Where it ends."),
                 "via": s("Places to pass through, separated by ';'. Optional."),
                 "vehicle": s("motorbike (bike, scooter: kept off roads that ban two-wheelers), "
                              "car or bicycle."),
                 "daily_km": integer("Kilometres a day when splitting into days. Optional.")},
                ["destination"]),
            plan_route)

    reg.add("where_is",
            "Where a place is: its area and city, from the map, in a second. Use for 'where is FC Road', "
            "'where's that bakery', an address. Never say where something is without it.",
            obj({"place": s("The name, with its city if they said one.")}, ["place"]), lambda place: where_is(place, keep=reg.is_owner()))
