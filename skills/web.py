"""The outside world: search, read pages, weather, news."""

from __future__ import annotations

import json
from datetime import datetime
from pathlib import Path

import requests

from core.config import Config
from skills.registry import integer, obj, s

UA = {"User-Agent": "Mozilla/5.0 (compatible; JarvisAssistant/1.0)"}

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


def web_search(query: str, max_results: int = 6) -> str:
    try:
        DDGS = _ddgs()
        with DDGS() as d:
            hits = list(d.text(query, max_results=max_results))
    except Exception as e:
        return f"Search failed: {e}"
    if not hits:
        return f"Nothing found for '{query}'."
    return "\n\n".join(
        f"{h.get('title','')}\n{h.get('body','')}\n{h.get('href','')}"
        for h in hits
    )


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
    problems = []
    if location:
        try:
            report = _open_meteo(location)
            if report:
                return report
            problems.append(f"Open-Meteo doesn't know '{location}'")
        except Exception as e:
            problems.append(f"Open-Meteo: {e}")
    try:
        return _wttr(location)
    except Exception as e:
        problems.append(f"wttr.in: {e}")
    return "Couldn't get the weather (" + "; ".join(problems) + ")."


def _load_places() -> dict:
    global _places
    if _places is None:
        try:
            _places = json.loads(_places_file().read_text(encoding="utf-8"))
        except Exception:
            _places = {}
    return _places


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
        return None

    def fits(res: dict) -> bool:
        where = " ".join(str(res.get(k) or "") for k in
                         ("admin1", "admin2", "country", "country_code")).lower()
        return all(e.lower() in where for e in extras)

    best = next((res for res in results if fits(res)), results[0])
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
        "timezone": "auto", "forecast_days": 1}, headers=UA, timeout=10)
    r.raise_for_status()
    d = r.json()
    cur, day = d["current"], d["daily"]
    desc = _WMO.get(int(cur.get("weather_code", -1)), "conditions unknown")
    return (f"{label}: {desc}, {round(cur['temperature_2m'])}°C "
            f"(feels like {round(cur['apparent_temperature'])}°C), "
            f"humidity {round(cur['relative_humidity_2m'])}%, "
            f"wind {round(cur['wind_speed_10m'])} km/h. "
            f"Today {round(day['temperature_2m_min'][0])}–{round(day['temperature_2m_max'][0])}°C, "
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
    return (
        f"{place}: {cur['weatherDesc'][0]['value']}, {cur['temp_C']}°C "
        f"(feels like {cur['FeelsLikeC']}°C), humidity {cur['humidity']}%, "
        f"wind {cur['windspeedKmph']} km/h. "
        f"Today {today['mintempC']}–{today['maxtempC']}°C, "
        f"sunrise {today['astronomy'][0]['sunrise']}, "
        f"sunset {today['astronomy'][0]['sunset']}."
    )


def get_news(topic: str = "top stories", max_results: int = 5) -> str:
    try:
        DDGS = _ddgs()
        with DDGS() as d:
            hits = list(d.news(topic, max_results=max_results))
    except Exception:
        return web_search(f"latest news {topic}", max_results)
    if not hits:
        return web_search(f"latest news {topic}", max_results)
    return "\n\n".join(
        f"{h.get('title','')} — {h.get('source','')}\n{h.get('body','')}"
        for h in hits
    )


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


def register(reg) -> None:
    reg.add("web_search", "Search the web. Use for anything current, factual or "
            "outside your knowledge.",
            obj({"query": s("Search terms."),
                 "max_results": integer("How many results.")}, ["query"]),
            web_search)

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
