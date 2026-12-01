"""The outside world: search, read pages, weather, news."""

from __future__ import annotations

import requests

from skills.registry import integer, obj, s

UA = {"User-Agent": "Mozilla/5.0 (compatible; JarvisAssistant/1.0)"}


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
    """wttr.in — free, no API key, works worldwide."""
    try:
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
    except Exception as e:
        return f"Couldn't get the weather: {e}"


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
            obj({"location": s("The place the user named. If they named none, use "
                               "their home location from your context; if that "
                               "isn't set, leave this blank to auto-detect. Never "
                               "pick a city yourself.")}),
            get_weather)

    reg.add("get_news", "Latest news headlines, optionally on a topic.",
            obj({"topic": s("Topic, or blank for top stories."),
                 "max_results": integer("How many.")}), get_news)

    reg.add("define_word", "Look up a word's definition, part of speech, and "
            "synonyms. Use for 'what does X mean', 'define X', 'synonym for X'.",
            obj({"word": s("The word to look up.")}, ["word"]), define_word)
