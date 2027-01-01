"""The outside world: search, research papers, read pages, weather, news."""

from __future__ import annotations

import json
import re
import threading
import time
import xml.etree.ElementTree as ET
from datetime import datetime
from pathlib import Path

import requests

from core.cache import looks_failed
from core.config import Config
from skills.registry import boolean, integer, obj, s

UA = {"User-Agent": "Mozilla/5.0 (compatible; JarvisAssistant/1.0)"}
_cfg = Config()
# One session, so each search service's connection stays open between
# searches: through this network a fresh connection costs 0.5-2 s.
_session = requests.Session()
_session.headers.update(UA)

# Weather comes from Open-Meteo (free, no key, run as a proper service), with
# wttr.in as the backup. wttr.in alone was the source until it answered 500
# for every city on 1 Dec 2026; JARVIS then spent 20 s on web searches that
# failed too, before saying it couldn't get the weather.
_WMO = {0: "clear sky", 1: "mainly clear", 2: "partly cloudy", 3: "overcast",
        45: "fog", 48: "freezing fog", 51: "light drizzle", 53: "drizzle",
        55: "heavy drizzle", 56: "light freezing drizzle", 57: "freezing drizzle",
        61: "light rain", 63: "rain", 65: "heavy rain", 66: "light freezing rain",
        67: "freezing rain", 71: "light snow", 73: "snow", 75: "heavy snow",
        77: "snow grains", 80: "light rain showers", 81: "rain showers",
        82: "violent rain showers", 85: "light snow showers", 86: "heavy snow showers",
        95: "thunderstorm", 96: "thunderstorm with hail", 99: "thunderstorm with heavy hail"}
# Place name -> [latitude, longitude, label], kept in data/places.json: each
# Open-Meteo request costs ~1.5 s through the company proxy, and a known
# place (the home city, mostly) then needs one request instead of two.
_places: dict | None = None


def _places_file() -> Path:
    return Config().data_dir / "places.json"


def _ddgs():
    """The package got renamed mid-2025; support both names."""
    try:
        from ddgs import DDGS  # newer
        return DDGS
    except ImportError:
        from duckduckgo_search import DDGS  # older
        return DDGS


# ---- search services, tried in web.search_order ---------------------------
# Each returns a list of {title, body, url, date}, or None when it has no key
# (skipped quietly). Measured 2 Dec 2026 from the office network: Tavily,
# Brave and Serper all answer (a bad key came back in 1-2 s); ddgs found
# nothing again; Wikipedia's API answered in ~1 s.
#
# Tavily's free plan is 1,000 credits a month; a basic search costs one. Its
# own count (/usage) lags by minutes, so JARVIS counts too, in
# data/search_credits.json, and the higher of the two is believed.
WARN_AT, STOP_AT = (0.80, 0.90), 0.95   # of web.tavily_monthly_credits
_credits_lock = threading.RLock()
on_credits = None                       # jarvis.py: shows the alarm on the card


def _credits_file():
    return _cfg.data_dir / "search_credits.json"


def _month() -> str:
    return time.strftime("%Y-%m")


def _credits() -> dict:
    try:
        c = json.loads(_credits_file().read_text(encoding="utf-8"))
        if c["month"] == _month():
            return c
    except Exception:
        pass
    return {"month": _month(), "used": 0, "told": 0}


def _save_credits(c: dict) -> None:
    try:
        _credits_file().write_text(json.dumps(c), encoding="utf-8")
    except OSError:
        pass


def tavily_credits() -> tuple[int, int]:
    """(used this month, the month's limit)."""
    return _credits()["used"], int(_cfg.get("web.tavily_monthly_credits", 1000))


def _tavily_reported() -> int | None:
    """What Tavily says this account has used, or None."""
    try:
        r = requests.get("https://api.tavily.com/usage", timeout=12, headers={
            "Authorization": f"Bearer {_cfg.secret('TAVILY_API_KEY')}"})
        r.raise_for_status()
        return int(r.json()["account"]["plan_usage"])
    except Exception:
        return None


def sync_tavily() -> None:
    reported = _tavily_reported()
    with _credits_lock:
        c = _credits()
        if reported is not None and reported > c["used"]:
            c["used"] = reported
            _save_credits(c)


def _credit_level() -> int:
    used, limit = tavily_credits()
    return sum(used >= share * limit for share in (*WARN_AT, STOP_AT))


def _credit_alarm(at_start: bool = False) -> None:
    """Tell the user (on_credits: JARVIS's card) as each level is crossed,
    and at every start over the first one. Never the model: no tokens."""
    with _credits_lock:
        c, level, (used, limit) = _credits(), _credit_level(), tavily_credits()
        if not level or (not at_start and level <= c.get("told", 0)):
            return
        c["told"] = level
        _save_credits(c)
    text = f"Tavily: {used:,} of {limit:,} searches used this month"
    if used >= STOP_AT * limit:
        text += ". Free search until next month"
    if on_credits is not None:
        on_credits(text)


def check_credits_at_start() -> None:
    """In the background at start-up (jarvis.py)."""
    if _cfg.secret("TAVILY_API_KEY"):
        sync_tavily()
        _credit_alarm(at_start=True)


def _tavily(query: str, n: int, news: bool):
    key = _cfg.secret("TAVILY_API_KEY")
    if not key:
        return None
    with _credits_lock:
        c, (used, limit) = _credits(), tavily_credits()
        if used >= STOP_AT * limit:
            _credit_alarm()
            return None
        c["used"] += 1                  # before asking: one that fails may still cost
        _save_credits(c)
        _credit_alarm()
    body = {"query": query, "max_results": n, "search_depth": "basic", "include_answer": False}
    if news:
        body.update(topic="news", days=7)
    r = _session.post("https://api.tavily.com/search", json=body, timeout=12,
                      headers={"Authorization": f"Bearer {key}"})
    r.raise_for_status()
    return [{"title": h.get("title", ""), "body": h.get("content", ""), "url": h.get("url", ""),
             "date": h.get("published_date", "")} for h in r.json().get("results", [])]


def _brave(query: str, n: int, news: bool):
    key = _cfg.secret("BRAVE_API_KEY")
    if not key:
        return None
    r = _session.get("https://api.search.brave.com/res/v1/" + ("news" if news else "web") + "/search",
                     params={"q": query, "count": n}, timeout=12,
                     headers={"X-Subscription-Token": key, "Accept": "application/json"})
    r.raise_for_status()
    d = r.json()
    items = d.get("results", []) if news else d.get("web", {}).get("results", [])
    return [{"title": h.get("title", ""), "body": h.get("description", ""), "url": h.get("url", ""),
             "date": h.get("age", "")} for h in items]


def _serper(query: str, n: int, news: bool):
    key = _cfg.secret("SERPER_API_KEY")
    if not key:
        return None
    r = _session.post("https://google.serper.dev/" + ("news" if news else "search"),
                      json={"q": query, "num": n}, timeout=12, headers={"X-API-KEY": key})
    r.raise_for_status()
    d = r.json()
    return [{"title": h.get("title", ""), "body": h.get("snippet", ""), "url": h.get("link", ""),
             "date": h.get("date", "")} for h in d.get("news" if news else "organic", [])]


def _ddg(query: str, n: int, news: bool):
    DDGS = _ddgs()
    try:
        client = DDGS(timeout=8)
    except TypeError:                   # older versions take no timeout
        client = DDGS()
    with client as d:
        hits = list(d.news(query, max_results=n) if news else d.text(query, max_results=n))
    return [{"title": h.get("title", ""), "body": h.get("body", ""),
             "url": h.get("href") or h.get("url", ""), "date": h.get("date", "")} for h in hits]


def _wikipedia(query: str, n: int, news: bool):
    if news:
        return None                     # an encyclopaedia has no news
    r = _session.get("https://en.wikipedia.org/w/api.php", timeout=10,
                     params={"action": "query", "list": "search", "srsearch": query,
                             "srlimit": n, "format": "json"})
    r.raise_for_status()
    return [{"title": h["title"], "body": re.sub(r"<[^>]+>", "", h.get("snippet", "")),
             "url": "https://en.wikipedia.org/wiki/" + h["title"].replace(" ", "_"), "date": ""}
            for h in r.json().get("query", {}).get("search", [])]


_PROVIDERS = {"tavily": _tavily, "brave": _brave, "serper": _serper,
              "ddgs": _ddg, "wikipedia": _wikipedia}
DEFAULT_ORDER = ["tavily", "brave", "serper", "ddgs", "wikipedia"]
last_service = ""           # which one answered the last search (--setup shows it)


def search_services() -> list[str]:
    """The services that will actually be tried, in order (for --setup)."""
    keys = {"tavily": "TAVILY_API_KEY", "brave": "BRAVE_API_KEY", "serper": "SERPER_API_KEY"}
    return [n for n in (_cfg.get("web.search_order") or DEFAULT_ORDER)
            if n in _PROVIDERS and (n not in keys or _cfg.secret(keys[n]))]


def _search(query: str, n: int, news: bool = False) -> str:
    global last_service
    problems = []
    for name in _cfg.get("web.search_order") or DEFAULT_ORDER:
        fn = _PROVIDERS.get(name)
        if fn is None:
            continue
        try:
            hits = fn(query, n, news)
        except Exception as e:
            problems.append(f"{name}: {str(e)[:100]}")
            continue
        if hits is None:
            continue
        if hits:
            last_service = name
            found = "\n\n".join(
                f"{h['title']}" + (f" ({h['date']})" if h.get("date") else "")
                + f"\n{h['body']}\n{h['url']}" for h in hits[:n])
            if name == "wikipedia":
                # Without this the model rephrased a share-price search four
                # times (22 s), getting encyclopaedia articles every time.
                found = ("[Only Wikipedia answered: general web search isn't working "
                         "right now, so nothing live such as prices, "
                         "scores or today's news. Searching again won't change that.]\n\n"
                         + found)
            return found
        problems.append(f"{name}: nothing found")
    return (f"Nothing found for '{query}'" + (f" ({'; '.join(problems)})" if problems else "")
            + ". If this keeps happening, a search key in .env (TAVILY_API_KEY) fixes it.")


def web_search(query: str, max_results: int = 6) -> str:
    out = _search(query, max_results)
    return out if looks_failed(out) or out.startswith("Nothing found") else out + ONLY


ONLY = ("\n\n(Only what's written here is known. The rest, such as what a place or an evening is like, who is on, food or prices, "
        "isn't known: say so in a few words, never describe it.)")


# ---- research papers --------------------------------------------------------
# OpenAlex first: free, no key, ~1.5 s from here, and it covers arXiv's
# preprints as well as journals and conferences (engineering research is
# mostly the latter). arXiv's own API second: it answered once on 2 Dec 2026,
# then returned 403 to everything from this network (it allows one request
# every 3 s, and an office shares one address), so a refusal benches it.
_arxiv_off_until = 0.0


def _paper(title, date, authors, venue, abstract, link) -> str:
    who = ", ".join(a for a in authors[:3] if a) + (" et al." if len(authors) > 3 else "")
    abstract = " ".join((abstract or "").split())
    return (f"{' '.join((title or '').split())} ({date or 'undated'})"
            + (f", {who}" if who else "") + (f", {venue}" if venue else "")
            + (f"\n{abstract[:500]}{'...' if len(abstract) > 500 else ''}" if abstract else "")
            + f"\n{link}")


def _openalex(query: str, n: int, newest: bool) -> list[str]:
    from datetime import timedelta

    params = {"search": query, "per-page": n,
              "select": "id,title,publication_date,authorships,abstract_inverted_index,doi,primary_location"}
    if newest:
        # The most relevant from the last six months, then newest first.
        # Sorting the whole match by date surfaced unrelated papers (the
        # search matches loosely), and journals list issues months ahead,
        # so without an end date "newest" meant 2027.
        today = datetime.now()
        params["filter"] = (f"from_publication_date:{today - timedelta(days=180):%Y-%m-%d},"
                            f"to_publication_date:{today:%Y-%m-%d}")
    r = _session.get("https://api.openalex.org/works", params=params, timeout=15)
    r.raise_for_status()
    works = r.json().get("results", [])
    if newest:
        works.sort(key=lambda w: w.get("publication_date") or "", reverse=True)
    out = []
    for w in works:
        inverted = w.get("abstract_inverted_index") or {}
        words = sorted((i, word) for word, places in inverted.items() for i in places)
        loc = w.get("primary_location") or {}
        out.append(_paper(w.get("title"), w.get("publication_date"),
                          [(a.get("author") or {}).get("display_name", "")
                           for a in w.get("authorships") or []],
                          (loc.get("source") or {}).get("display_name", ""),
                          " ".join(word for _, word in words),
                          loc.get("landing_page_url") or w.get("doi") or w.get("id")))
    return out


def _arxiv(query: str, n: int, newest: bool) -> list[str]:
    global _arxiv_off_until
    import time as _time

    if _time.monotonic() < _arxiv_off_until:
        raise RuntimeError("refusing this network lately; skipped for now")
    words = [w for w in query.split() if w]
    r = _session.get("https://export.arxiv.org/api/query", timeout=15, params={
        "search_query": " AND ".join(f"all:{w}" for w in words), "start": 0,
        "max_results": n, "sortBy": "submittedDate" if newest else "relevance",
        "sortOrder": "descending"})
    if r.status_code in (403, 429, 503):
        _arxiv_off_until = _time.monotonic() + 1800
    r.raise_for_status()
    ns = {"a": "http://www.w3.org/2005/Atom"}
    return [_paper(e.findtext("a:title", "", ns), (e.findtext("a:published", "", ns) or "")[:10],
                   [a.findtext("a:name", "", ns) for a in e.findall("a:author", ns)],
                   "arXiv", e.findtext("a:summary", "", ns), e.findtext("a:id", "", ns))
            for e in ET.fromstring(r.content).findall("a:entry", ns)]


def search_papers(query: str, max_results: int = 5, newest_first: bool = False) -> str:
    query = " ".join((query or "").split())
    if not query:
        return "Say what to search for."
    n = max(1, min(int(max_results or 5), 15))
    problems = []
    for name, fn in (("OpenAlex", _openalex), ("arXiv", _arxiv)):
        try:
            found = fn(query, n, newest_first)
        except Exception as e:
            problems.append(f"{name}: {str(e)[:100]}")
            continue
        if found:
            return "\n\n".join(found)
        problems.append(f"{name}: nothing found")
    return f"No papers found for '{query}' ({'; '.join(problems)})."


def read_webpage(url: str, max_chars: int = 6000) -> str:
    if not url.startswith(("http://", "https://")):
        url = "https://" + url
    try:
        r = requests.get(url, headers=UA, timeout=25)
        r.raise_for_status()
    except Exception as e:
        return f"Couldn't fetch that page: {e}"
    try:
        from bs4 import BeautifulSoup

        soup = BeautifulSoup(r.text, "html.parser")
        for tag in soup(["script", "style", "nav", "footer", "header", "aside"]):
            tag.decompose()
        text = " ".join(soup.get_text(" ").split())
    except Exception:
        text = r.text
    return text[:max_chars] + ("\n...(truncated)" if len(text) > max_chars else "")


def get_weather(location: str = "") -> str:
    """Open-Meteo, then wttr.in: both free, no API key, worldwide."""
    # No place named: the user's base city from config.yaml, not wttr.in's
    # guess from the IP address, which on a company VPN is the VPN's city.
    location = (location or "").strip() or (Config().get("user.location") or "")
    problems, took = [], ""
    if location:
        location, took = _place_meant(location)
        try:
            report = _open_meteo(location)
            if report and took:
                report += took
            if report:
                return report
            problems.append(f"Open-Meteo doesn't know '{location}'")
        except Exception as e:
            problems.append(f"Open-Meteo: {e}")
    try:
        return _wttr(location) + took
    except Exception as e:
        problems.append(f"wttr.in: {e}")
    return "Couldn't get the weather (" + "; ".join(problems) + ")."


def _place_meant(location: str) -> tuple[str, str]:
    """A place no map knows, as the closest name around home ("Lonava"), and
    what to say about it. "Lonauda Jarvis": without JARVIS's own name."""
    try:
        from skills import maps

        location = maps._cleaned(location)
        first = location.split(",")[0].strip()
        known = _geocode(location)
        if known and maps._norm(known[2].split(",")[0]) == maps._norm(first):
            return location, ""
        if near := maps.near().closest(first):
            return near[0], (f" (Heard '{first}' and took it as {near[0]}, the closest name around here: name the place in your answer.)"
                             if near[0].lower() != first.lower() else "")
    except Exception as e:
        print(f"   [weather] {e}")
    return location, ""


def _load_places() -> dict:
    global _places
    if _places is None:
        try:
            _places = json.loads(_places_file().read_text(encoding="utf-8"))
        except Exception:
            _places = {}
    return _places


def settle_place(same: list[dict]) -> dict:
    """The best known of several places with one name in one country. India
    has two Mahabaleshwars of about 13,000 people, and the first listed isn't
    the hill station: the 28 Dec bike route went 100 km the wrong way. Unless
    the first is far bigger, OpenStreetMap's ranking decides (one request)."""
    first = same[0]
    mine, next_ = (max([int(r.get("population") or 0) for r in rs] or [0])
                   for rs in (same[:1], same[1:]))
    if len(same) < 2 or (mine and mine >= 5 * next_):
        return first
    from skills.maps import _nominatim

    for hit in _nominatim(f"{first.get('name')}, {first.get('country') or ''}".strip(", ")):
        try:
            lat, lon = float(hit["lat"]), float(hit["lon"])
        except (KeyError, TypeError, ValueError):
            continue
        near = [r for r in same if abs(r["latitude"] - lat) < 0.2 and abs(r["longitude"] - lon) < 0.2]
        if near:
            return min(near, key=lambda r: abs(r["latitude"] - lat) + abs(r["longitude"] - lon))
    return first


def _geocode(location: str) -> list | None:
    """[latitude, longitude, label] for a place, or None if unknown.
    "Pune, Maharashtra, India": looks up "Pune" and prefers a result whose
    state/country match the rest ("Paris, Texas" is not Paris, France)."""
    key = " ".join(location.lower().split())
    places = _load_places()
    if key in places:
        return places[key]
    name, *extras = [p.strip() for p in location.split(",") if p.strip()]
    r = requests.get("https://geocoding-api.open-meteo.com/v1/search",
                     params={"name": name, "count": 10, "language": "en"},
                     headers=UA, timeout=10)
    r.raise_for_status()
    results = r.json().get("results") or []
    if not results:
        from skills import maps         # it has never heard of Lonavala

        here = maps.near().exact(name)
        return list(maps._near_hit(here)) if here else None

    def fits(res: dict) -> bool:
        where = " ".join(str(res.get(k) or "") for k in
                         ("admin1", "admin2", "country", "country_code")).lower()
        return all(e.lower() in where for e in extras)

    best = next((res for res in results if fits(res)), results[0])
    try:
        from skills.maps import _norm

        best = settle_place([best] + [r for r in results if r is not best and fits(r)
                                      and _norm(r.get("name")) == _norm(best.get("name"))
                                      and r.get("country") == best.get("country")])
    except Exception:
        pass
    state = best.get("admin1") if best.get("admin1") != best.get("name") else None
    label = ", ".join(filter(None, [best.get("name"), state, best.get("country")]))
    places[key] = [best["latitude"], best["longitude"], label]
    try:
        _places_file().write_text(json.dumps(places, ensure_ascii=False, indent=1),
                                  encoding="utf-8")
    except Exception:
        pass                        # only the cache is lost
    return places[key]


def _clock(iso: str) -> str:
    """'2026-12-01T07:02' -> '07:02 AM' (the place's own local time)."""
    try:
        return datetime.fromisoformat(iso).strftime("%I:%M %p")
    except (TypeError, ValueError):
        return str(iso)


def _open_meteo(location: str) -> str | None:
    place = _geocode(location)
    if place is None:
        return None
    lat, lon, label = place
    r = requests.get("https://api.open-meteo.com/v1/forecast", params={
        "latitude": lat, "longitude": lon,
        "current": "temperature_2m,apparent_temperature,relative_humidity_2m,"
                   "weather_code,wind_speed_10m",
        "daily": "temperature_2m_max,temperature_2m_min,sunrise,sunset",
        "hourly": "temperature_2m,precipitation_probability",       # for the window (core/panels.py)
        "timezone": "auto", "forecast_days": 2}, headers=UA, timeout=10)
    r.raise_for_status()
    d = r.json()
    cur, day = d["current"], d["daily"]
    desc = _WMO.get(int(cur.get("weather_code", -1)), "conditions unknown")
    try:
        by = d.get("hourly") or {}
        hours = [{"at": at[11:16], "temp": temp, "rain": rain} for at, temp, rain in zip(
            by.get("time") or [], by.get("temperature_2m") or [], by.get("precipitation_probability") or [])
            if at >= str(cur.get("time") or "")[:13]]
        _show("weather", {"place": label, "about": desc, "now": cur["temperature_2m"], "feels": cur["apparent_temperature"],
                          "humidity": cur["relative_humidity_2m"], "wind": cur["wind_speed_10m"],
                          "min": day["temperature_2m_min"][0], "max": day["temperature_2m_max"][0],
                          "sunrise": _clock(day["sunrise"][0]), "sunset": _clock(day["sunset"][0]), "hours": hours})
    except (KeyError, TypeError, IndexError):
        pass                        # only the panel is lost
    return (f"{label}: {desc}, now {round(cur['temperature_2m'])}°C "
            f"(feels like {round(cur['apparent_temperature'])}°C), "
            f"humidity {round(cur['relative_humidity_2m'])}%, "
            f"wind {round(cur['wind_speed_10m'])} km/h. "
            f"Today's high {round(day['temperature_2m_max'][0])}°C, low {round(day['temperature_2m_min'][0])}°C, "
            f"sunrise {_clock(day['sunrise'][0])}, sunset {_clock(day['sunset'][0])}.")


def _wttr(location: str) -> str:
    url = f"https://wttr.in/{requests.utils.quote(location)}?format=j1"
    r = requests.get(url, headers=UA, timeout=20)
    r.raise_for_status()
    d = r.json()
    cur = d["current_condition"][0]
    area = d.get("nearest_area", [{}])[0]
    place = ", ".join(
        filter(None, [
            (area.get("areaName") or [{}])[0].get("value"),
            (area.get("country") or [{}])[0].get("value"),
        ])
    ) or location or "your area"
    today = d["weather"][0]
    _show("weather", {"place": place, "about": cur["weatherDesc"][0]["value"].lower(), "now": cur["temp_C"], "feels": cur["FeelsLikeC"],
                      "humidity": cur["humidity"], "wind": cur["windspeedKmph"], "min": today["mintempC"], "max": today["maxtempC"],
                      "sunrise": today["astronomy"][0]["sunrise"], "sunset": today["astronomy"][0]["sunset"]})
    return (
        f"{place}: {cur['weatherDesc'][0]['value']}, now {cur['temp_C']}°C "
        f"(feels like {cur['FeelsLikeC']}°C), humidity {cur['humidity']}%, "
        f"wind {cur['windspeedKmph']} km/h. "
        f"Today's high {today['maxtempC']}°C, low {today['mintempC']}°C, "
        f"sunrise {today['astronomy'][0]['sunrise']}, "
        f"sunset {today['astronomy'][0]['sunset']}."
    )


def get_news(topic: str = "top stories", max_results: int = 5) -> str:
    out = _search((topic or "").strip() or "top stories", max_results, news=True)
    if out.startswith("Nothing found"):
        return web_search(f"latest news {topic}", max_results)
    return out


def define_word(word: str) -> str:
    """Wiktionary's free definition API — no key needed."""
    import re

    try:
        url = f"https://en.wiktionary.org/api/rest_v1/page/definition/{requests.utils.quote(word)}"
        r = requests.get(url, headers=UA, timeout=15)
        if r.status_code == 404:
            return f"No dictionary entry found for '{word}'."
        r.raise_for_status()
        data = r.json()
    except Exception as e:
        return f"Couldn't look that up: {e}"

    entries = data.get("en") or next(iter(data.values()), [])
    if not entries:
        return f"No English definition found for '{word}'."

    lines = [word]
    for entry in entries[:4]:
        pos = entry.get("partOfSpeech", "")
        for d in entry.get("definitions", [])[:2]:
            text = re.sub(r"<[^>]+>", "", d.get("definition", "")).strip()
            if text:
                lines.append(f"- ({pos}) {text}")
    return "\n".join(lines)


_show = lambda *_a: False       # a panel in the window: the registry's, once registered


def register(reg) -> None:
    global _show
    _show = reg.show
    reg.add("web_search", "Search the web for anything current (news, prices, "
            "releases, recent events, live details) or that you don't reliably know. "
            "Don't search for well-known facts you're sure of: answering directly is "
            "seconds faster.",
            obj({"query": s("Search terms."),
                 "max_results": integer("How many results.")}, ["query"]),
            web_search)

    reg.add("search_papers", "Search research papers (arXiv preprints, journals, "
            "conferences): AI, machine learning, LLMs, agents, generative models, "
            "engineering, physics, maths, statistics, computer science. Returns "
            "titles, dates, authors, venue, abstracts and links. Use for 'latest "
            "papers on X', 'research about Y', 'find the paper that...'.",
            obj({"query": s("Topic keywords, e.g. the method or field."),
                 "max_results": integer("How many papers (up to 15)."),
                 "newest_first": boolean("Most recent first instead of most relevant.")},
                ["query"]),
            search_papers)

    reg.add("read_webpage", "Fetch a URL and return its readable text.",
            obj({"url": s("The page URL."),
                 "max_chars": integer("Cap on characters.")}, ["url"]),
            read_webpage)

    reg.add("get_weather", "Current weather and today's forecast for a place.",
            obj({"location": s("The place the user named, exactly as they said "
                               "it. If they named none, leave this blank: their "
                               "home city is used. Never pick a city yourself.")}),
            get_weather)

    reg.add("get_news", "Latest news headlines, optionally on a topic.",
            obj({"topic": s("Topic, or blank for top stories."),
                 "max_results": integer("How many.")}), get_news)

    reg.add("define_word", "Look up a word's definition, part of speech, and "
            "synonyms. Use for 'what does X mean', 'define X', 'synonym for X'.",
            obj({"word": s("The word to look up.")}, ["word"]), define_word)
