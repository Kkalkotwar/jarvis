"""Lets JARVIS actually show things — 3D models, charts, generated UIs —
in a dedicated window, not just describe them in words.

Every page gets JARVIS's UI kit (ui/kit: jv-* components and the sci-fi
look) and only the libraries it uses (ui/vendor: three.js, Leaflet,
Chart.js), inlined, so a saved page is one self-contained file that opens
offline (map tiles aside). JARVIS's windows run in private mode, so a CDN
copy was downloaded again for every page; inlining from disk loads a
974 KB page in 0.74 s once WebView2 is warm (10 Dec).

Pages are saved to data/visuals/<name>.html (and the model-written source
to <name>.src.html when it differs), so they can be refined later. One
window per name: showing a name again reloads its window instead of
stacking a new one (on 10 Dec a map refined three times left three).

Every page reports its JavaScript errors to window.__jv.errors (a small
script placed before anything else); present() reads them back once the
page has loaded, so the model hears what broke and can fix it.

jarvis.py's entry point keeps pywebview's event loop running on the main
thread for the whole session (it must — pywebview refuses anything else),
so by the time this runs, webview.create_window() just works."""

from __future__ import annotations

import functools
import json
import re
import threading
import time
import uuid
from pathlib import Path

from core.config import Config
from skills.registry import obj, s

_cfg = Config()

# Brain._run_tool() caps tool results at 12,000 chars. Stay under it so a
# source read is never silently cut in half — a truncated HTML document
# would produce broken output on the next edit.
MAX_SOURCE_CHARS = 11000

UI_DIR = Path(__file__).resolve().parent.parent / "ui"

# First script on every page: collects errors for present(). Failed images
# (map tiles while offline) aren't errors; failed scripts and stylesheets are.
COLLECTOR = (
    "<script>window.__jv={errors:[],id:'%s'};"
    "addEventListener('error',function(e){var t=e.target;"
    "if(t&&t!==window&&!(t instanceof HTMLScriptElement||t instanceof HTMLLinkElement))return;"
    "__jv.errors.push(t&&t!==window?'could not load '+(t.src||t.href):(e.message||'script error'))},true);"
    "addEventListener('unhandledrejection',function(e){"
    "__jv.errors.push('promise: '+((e.reason&&e.reason.message)||e.reason))});"
    # inside a panel of JARVIS's window (ui/jarvis/cards.js) the two are strangers to
    # each other, so the page tells how it's doing and takes its live updates by post
    "if(parent!==window){__jv.say=function(){parent.postMessage({jv:{id:__jv.id,ready:document.readyState,errors:__jv.errors.slice(0,8),"
    "content:document.body?document.body.innerText.trim().length+document.querySelectorAll('canvas,svg,img,video,jv-panel,jv-map,jv-scene,jv-chart').length:0}},'*')};"
    "addEventListener('load',function(){[50,600,1500,4000].forEach(function(t){setTimeout(__jv.say,t)})});"
    "addEventListener('message',function(e){if(e.source===parent&&e.data&&typeof e.data.jv==='string'){try{(0,eval)(e.data.jv)}catch(x){__jv.errors.push(x.message)}__jv.say()}})}"
    "</script>")

# Which library a page needs, told by what it uses (or a CDN tag for it).
# Any mention counts: a page may create its components in script
# (createElement("jv-chart")), and then had no chart library (10 Dec).
_LIBS = (
    ("leaflet", re.compile(r"\bjv-map\b|\bL\.(?:map|tileLayer|marker|circleMarker|polyline|geoJSON|latLng|divIcon)\("),
     ["vendor/leaflet.css"], ["vendor/leaflet.js"]),
    ("three", re.compile(r"\bjv-scene\b|\bTHREE\.|\bJV\.scene\("), [],
     ["vendor/three.min.js", "vendor/OrbitControls.js"]),
    ("bloom", re.compile(r"\bTHREE\.EffectComposer\b|\bT\.EffectComposer\b"), [],     # after three
     [f"vendor/postprocessing/{n}.js" for n in ("CopyShader", "LuminosityHighPassShader", "EffectComposer",
                                                "RenderPass", "ShaderPass", "UnrealBloomPass")]),
    ("chart", re.compile(r"\bjv-chart\b|\bnew Chart\("), [], ["vendor/chart.umd.js"]),
)
_CDN_TAGS = {
    "leaflet": re.compile(r"<script\b[^>]*\bsrc=[\"'][^\"']*leaflet(?:-src)?(?:\.min)?\.js[^\"']*[\"'][^>]*>\s*</script>"
                          r"|<link\b[^>]*\bhref=[\"'][^\"']*leaflet(?:\.min)?\.css[^\"']*[\"'][^>]*>", re.I),
    "three": re.compile(r"<script\b[^>]*\bsrc=[\"'][^\"']*(?:three(?:\.min)?\.js|OrbitControls\.js)[^\"']*[\"'][^>]*>\s*</script>", re.I),
    "chart": re.compile(r"<script\b[^>]*\bsrc=[\"'][^\"']*chart(?:\.umd)?(?:\.min)?\.js[^\"']*[\"'][^>]*>\s*</script>", re.I),
}


def _visuals_dir() -> Path:
    d = _cfg.data_dir / "visuals"
    d.mkdir(parents=True, exist_ok=True)
    return d


def _slug(text: str) -> str:
    out = re.sub(r"[^a-z0-9]+", "-", (text or "").lower()).strip("-")
    return out[:60].strip("-") or "untitled"


def page_path(name: str) -> Path:
    return _visuals_dir() / f"{_slug(name)}.html"


def source_path(name: str) -> Path:
    return _visuals_dir() / f"{_slug(name)}.src.html"


@functools.lru_cache(maxsize=None)
def _asset(rel: str) -> str:
    text = (UI_DIR / rel).read_text(encoding="utf-8")
    # Inlined, a literal "</script" anywhere in a library would end its tag.
    return text.replace("</script", "<\\/script") if rel.endswith(".js") else text


def strip_fences(html: str) -> str:
    """A model's page without markdown fences or chatter around it."""
    t = (html or "").strip()
    m = re.search(r"```(?:html)?\s*\n(.*?)\n```", t, re.S | re.I)
    if m and ("<" in m.group(1)):
        t = m.group(1).strip()
    start = re.search(r"<!doctype|<html|<jv-app|<head|<body|<div|<style|<main|<section", t, re.I)
    return t[start.start():] if start and start.start() < 400 else t


def libraries_used(html: str) -> list[str]:
    return [name for name, rx, _css, _js in _LIBS
            if rx.search(html) or (name in _CDN_TAGS and _CDN_TAGS[name].search(html))]


def assemble(html: str, title: str = "JARVIS", kit: bool = True) -> str:
    """The page as one self-contained document: error collector first, then
    the kit's CSS, the libraries it uses and the kit's script, inlined in
    <head>. CDN tags for those libraries are dropped (no double loading)."""
    html = strip_fences(html)
    if not kit:
        return html
    used = libraries_used(html)
    for name in used:
        if name not in _CDN_TAGS:
            continue
        html = _CDN_TAGS[name].sub("", html)
    css = [_asset(c) for name, _rx, cs, _js in _LIBS if name in used for c in cs]
    css.append(_asset("kit/jarvis-kit.css"))
    js = [_asset(j) for name, _rx, _cs, js_ in _LIBS if name in used for j in js_]
    js.append(_asset("kit/jarvis-kit.js"))
    head = (COLLECTOR % uuid.uuid4().hex
            + "<style>\n" + "\n".join(css) + "\n</style>\n"
            + "".join(f"<script>\n{x}\n</script>\n" for x in js))
    if not re.search(r"<meta[^>]+charset", html, re.I):
        head = '<meta charset="utf-8">' + head
    if not re.search(r"<title>", html, re.I):
        head += f"<title>{title}</title>"
    if re.search(r"<head\b[^>]*>", html, re.I):
        return re.sub(r"<head\b[^>]*>", lambda m: m.group(0) + head, html, count=1, flags=re.I)
    if re.search(r"<html\b[^>]*>", html, re.I):
        return re.sub(r"<html\b[^>]*>", lambda m: m.group(0) + "<head>" + head + "</head>",
                      html, count=1, flags=re.I)
    return f"<!doctype html><html><head>{head}</head><body>{html}</body></html>"


def save_page(name: str, html: str, title: str, kit: bool = True,
              keep_source: bool = True) -> Path:
    """Write the assembled page (and the model's own source, which is what
    gets edited next time)."""
    path = page_path(name)
    if kit and keep_source:
        source_path(name).write_text(strip_fences(html), encoding="utf-8")
    path.write_text(assemble(html, title, kit), encoding="utf-8")
    return path


# ----------------------------------------------------------------------
# windows
# ----------------------------------------------------------------------
_windows: dict[str, object] = {}       # name -> the window showing it
_titles: dict[str, str] = {}           # name -> what it's called
_wlock = threading.Lock()
_spare: list = []                      # a warmed hidden window, used next
_last: list = ["", 0.0]                # the page put on screen last, and when

PROBE_JS = ("JSON.stringify({id: window.__jv ? __jv.id : null, ready: document.readyState, "
            "errors: (window.__jv ? __jv.errors : ['the page never started']).slice(0, 8), "
            "content: document.body ? document.body.innerText.trim().length + document.querySelectorAll("
            "'canvas,svg,img,video,jv-panel,jv-map,jv-scene,jv-chart').length : 0})")


def _size() -> tuple[int, int]:
    return (int(_cfg.get("ui.window_width", 1100)), int(_cfg.get("ui.window_height", 720)))


def _new_window(title: str, url: str, hidden: bool, size: tuple[int, int] | None = None):
    import webview
    w, h = size or _size()
    return webview.create_window(title, url=url, width=w, height=h, hidden=hidden,
                                 background_color="#02070d",
                                 maximized=bool(_cfg.get("ui.maximized", False)) and not hidden)


def _page_id(path: Path) -> str | None:
    m = re.search(r"window\.__jv=\{errors:\[\],id:'([0-9a-f]+)'", path.read_text(encoding="utf-8")[:4000])
    return m.group(1) if m else None


def _probe(window) -> dict:
    try:
        raw = window.evaluate_js(PROBE_JS)
        return json.loads(raw) if isinstance(raw, str) else (raw or {})
    except Exception:
        return {}


def _wait_loaded(window, page_id: str | None, timeout: float = 20.0) -> dict:
    """Wait until `window` shows the page with this id and it has loaded."""
    end = time.monotonic() + timeout
    while time.monotonic() < end:
        info = _probe(window)
        if info.get("ready") == "complete" and (page_id is None or info.get("id") == page_id):
            return info
        time.sleep(0.1)
    return {}


def page_errors(window, page_id: str | None, settle: float = 1.0) -> list[str]:
    """What the page reported once loaded and given `settle` seconds to run
    its set-up and first frames. Empty means it ran cleanly."""
    if not _wait_loaded(window, page_id):
        return ["the page didn't finish loading within 20 seconds"]
    time.sleep(settle)
    info = _probe(window)
    errors = list(info.get("errors") or [])
    if not info.get("content"):
        errors.append("the page shows nothing")
    return errors


def window_of(name: str):
    """The window showing `name`, or None."""
    with _wlock:
        return _windows.get(name)


def _take_window(title: str, url: str, hidden: bool, size: tuple[int, int] | None = None):
    """The warmed spare if there is one (loaded with this page), else a new
    window. The first WebView2 window in a process took 6.6 s to load, the
    next 0.74 s (10 Dec)."""
    with _wlock:
        spare = _spare.pop() if _spare else None
    if spare is not None:
        try:
            spare.set_title(title)
            spare.load_url(url)
            if size:
                spare.resize(*size)
            if not hidden:
                spare.show()
            return spare
        except Exception:
            pass
    return _new_window(title, url, hidden, size)


INSIDE_WAIT = 15.0          # seconds a page inside JARVIS's window gets to say it runs


def _inside(name: str, path: Path, title: str, kind: str, private: bool, settle: float) -> list[str] | None:
    """Show the page as a panel in JARVIS's window, when that's opened up. The
    errors it reported; None: it has to go in a window of its own."""
    from core import hud
    there = hud.current
    if there is None or not there.showing:
        return None
    page_id = _page_id(path)
    if page_id and "parent!==window" not in path.read_text(encoding="utf-8")[:4000]:
        page_id = None                      # saved before pages could report from inside a panel
    if not there.panel(kind, {"title": title, "path": path, "id": page_id}, name, private):
        return None
    said, end = None, time.monotonic() + INSIDE_WAIT
    while time.monotonic() < end and there.showing:
        said = there.page_says(name)
        if said and said.get("ready") == "complete" and (page_id is None or said.get("id") == page_id):
            break
        said = None
        time.sleep(0.1)
    if said is not None and page_id is not None:
        time.sleep(settle)
        said = there.page_says(name) or said
    errors = list((said or {}).get("errors") or [])
    if said is None or any(re.search(r"SecurityError|cross-origin|sandbox|Blocked a frame", str(e)) for e in errors):
        there.shelf.remove(name)            # it doesn't run in there
        return None
    if page_id is not None and not said.get("content"):
        errors.append("the page shows nothing")
    with _wlock:                            # not on the screen twice
        old = _windows.pop(name, None)
    _shut(old)
    return errors


def _shut(window) -> None:
    try:
        if window is not None:
            window.destroy()
    except Exception:
        pass


def enlarge_latest(within: float = 120.0) -> bool:
    """"Make it bigger", just after a page came up: that page fills the
    screen. False: none came up lately, or it's been closed."""
    window = window_of(_last[0]) if time.monotonic() - _last[1] <= within else None
    if window is None:
        return False
    try:
        window.maximize()
        return True
    except Exception:
        return False


def close_page(words: str) -> str:
    """Close the page those words name ("bench press dashboard"), or with no
    words the one that came up last. Its title; "" when there's no such page.
    On 31 Dec "close this dashboard" looked for a program of that name, found
    none, and JARVIS said it was closed."""
    said = {w for w in re.findall(r"\w+", words.lower()) if w not in _ANY_PAGE}
    with _wlock:
        names = list(_windows)
        if not words.strip():
            name = _last[0] if _last[0] in names else ""
        else:
            named = {n: set(re.findall(r"\w+", f"{n.replace('-', ' ')} {_titles.get(n, '')}".lower())) for n in names}
            fits = [n for n in names if said and said <= named[n]]
            if not said and names:                          # "close the page"
                fits = [_last[0]] if _last[0] in names else names[-1:]
            name = _last[0] if _last[0] in fits else fits[-1] if fits else ""
        window = _windows.pop(name, None)
    if window is None:
        return ""
    _shut(window)
    return _titles.get(name) or name.replace("-", " ")


_ANY_PAGE = {"page", "window", "tab", "screen", "display", "the", "a", "my", "your"}


def _track(name: str, window) -> None:
    with _wlock:
        _windows[name] = window

    def gone(*_a):
        with _wlock:
            if _windows.get(name) is window:
                _windows.pop(name, None)
    try:
        window.events.closed += gone
    except Exception:
        pass


def open_hidden(name: str, path: Path, title: str):
    """Load a page in a hidden window for checking; reveal() shows it."""
    return _take_window(title, path.resolve().as_uri(), hidden=True)


def reveal(name: str, window, path: Path, title: str = "") -> None:
    """Show a checked page: as a panel in JARVIS's window when that's opened up,
    in the window already showing `name` (reloaded), else in the checking window
    itself."""
    _last[:] = name, time.monotonic()
    _titles[name] = title or name.replace("-", " ").capitalize()
    if _inside(name, path, title or name.replace("-", " ").capitalize(), "page", False, 0) is not None:
        _shut(window)
        return
    with _wlock:
        current = _windows.get(name)
    if current is not None and current is not window:
        try:
            current.load_url(path.resolve().as_uri())
            current.show()
            current.restore()
            try:
                window.destroy()
            except Exception:
                pass
            return
        except Exception:
            pass                                    # closed meanwhile: use the new one
    window.show()
    _track(name, window)


_ESRI = "https://server.arcgisonline.com/ArcGIS/rest/services/%s/MapServer/tile/{z}/{y}/{x}"
_REFUSED_TILES = re.compile(    # they answer a page like JARVIS's with "Access blocked" or nothing
    r"""https?://[^"'`\s/]*(?:tile\.openstreetmap\.(?:org|de)|tile\.osm\.org|(opentopomap\.org)|cartocdn\.com|cartodb-basemaps[^"'`\s/]*)"""
    r"""/([^"'`\s]*?)\{z\}/\{x\}/\{y\}[^"'`\s]*""", re.I)


def _freshen(path: Path) -> None:
    """Maps that refuse JARVIS, moved to the ones it uses: in pages saved
    before 11 December, or built with a map of their own."""
    def ours(m) -> str:
        return _ESRI % ("World_Topo_Map" if m.group(1) else "Canvas/World_Dark_Gray_Base" if "dark" in m.group(2).lower() else "World_Street_Map")
    try:
        old = path.read_bytes().decode("utf-8")
        if (new := _REFUSED_TILES.sub(ours, old)) != old:
            path.write_bytes(new.encode("utf-8"))
    except (OSError, UnicodeError) as e:        # it's shown as it is
        print(f"  [screens] {path.name}: {e}")


def present(name: str, path: Path, title: str, wait_errors: bool = True,
            size: tuple[int, int] | None = None, kind: str = "page", private: bool = False) -> list[str]:
    """Put a saved page on screen and return the errors it reported (when
    wait_errors): as a panel in JARVIS's window when that's opened up, else in
    the window for `name`."""
    _freshen(path)
    url = path.resolve().as_uri()
    _last[:] = name, time.monotonic()
    _titles[name] = title
    errors = _inside(name, path, title, kind, private, 0.6 if wait_errors else 0)
    if errors is not None:
        return errors if wait_errors else []
    with _wlock:
        current = _windows.get(name)
    window = None
    if current is not None:
        try:
            current.set_title(title)
            current.load_url(url)
            current.show()
            window = current
        except Exception:
            window = None
    if window is None:
        window = _take_window(title, url, hidden=False, size=size)
        _track(name, window)
    return page_errors(window, _page_id(path), settle=0.6) if wait_errors else []


def run_js(name: str, js: str):
    """Run script in the page showing `name` (a live update: places arriving
    on a route map). Nothing happens if that window was closed."""
    with _wlock:
        window = _windows.get(name)
    if window is not None:
        return window.evaluate_js(js)
    from core import hud
    if hud.current is not None and hud.current.showing and hud.current.shelf.has(name):
        hud.current.tell_page(name, js)
    return None


def html_escape(text: str) -> str:
    import html
    return html.escape(str(text), quote=True)


def prewarm(delay: float = 25.0) -> None:
    """A hidden window, created a little after start-up, for the next page:
    the first WebView2 window in a process costs ~6 s, later ones under 1 s."""
    def go() -> None:
        time.sleep(delay)
        try:
            blank = _visuals_dir() / "_blank.html"
            blank.write_text("<!doctype html><html><body style='background:#02070d'></body></html>",
                             encoding="utf-8")
            w = _new_window("JARVIS", blank.resolve().as_uri(), hidden=True)
            with _wlock:
                _spare.append(w)
        except Exception as e:
            print(f"  [visuals] couldn't warm a window: {e}")
    threading.Thread(target=go, daemon=True, name="visuals-prewarm").start()


# ----------------------------------------------------------------------
# the tools
# ----------------------------------------------------------------------
def show_visual(html: str, title: str = "JARVIS Display", name: str = "",
                width: int = 0, height: int = 0, kit: bool = True) -> str:
    """Quick visuals the everyday model writes itself (kit=False: a page
    built elsewhere, shown exactly as it is, e.g. an advanced build)."""
    try:
        handle = _slug(name or title)
        if kit and (route := _route_page(f"{handle} {title}")):
            # 1 Jan: the real route map was written over, twice, with a page that had no map.
            return _again(route) + (" That's the route map plan_route made, with its real map and stops; your page was "
                                    "NOT used, it would have replaced it. To change the route, call plan_route again.")
        path = save_page(handle, html, title, kit=kit)
        # A page shown as it is has no error collector to ask.
        errors = present(handle, path, title, wait_errors=kit)
        if errors:
            return (f"Displayed as '{handle}', but the page reported: {'; '.join(errors)}. "
                    f"Fix it: show_visual again with name='{handle}' and the corrected page.")
        return (f"Displayed, saved as '{handle}'. To change it: read_visual('{handle}'), "
                f"edit that source, then show_visual again with name='{handle}'.")
    except Exception as e:
        return f"Couldn't display that: {e}"


def _pages() -> list[Path]:
    """The pages made so far, the newest first."""
    return sorted((p for p in _visuals_dir().glob("*.html") if not p.name.endswith(".src.html") and not p.name.startswith("_")),
                  key=lambda p: p.stat().st_mtime, reverse=True)


_FILLER = {"the", "a", "an", "my", "your", "that", "this", "to", "from", "of", "for", "and", "you", "made", "prepared", "page", "map", "maps",
           "route", "plan", "bike", "trip", "visual", "dashboard", "screen", "again", "back", "with", "in", "on"}


def _words(text: str) -> set[str]:
    return {w for w in re.findall(r"[^\W_]+", (text or "").lower()) if w not in _FILLER}


def _route_page(words: str) -> Path | None:
    """The route map these words are about, made in the last two days."""
    said = _words(words)
    return next((p for p in _pages() if p.name.startswith("route-") and time.time() - p.stat().st_mtime < 172800
                 and (places := _words(p.stem)) and places <= said), None)


def _again(path: Path) -> str:
    title = _titles.get(path.stem) or path.stem.replace("-", " ")
    kind = "route" if path.name.startswith("route-") else "page"
    present(path.stem, path, title, wait_errors=False, kind=kind)
    return f"On screen again: '{path.stem}', as it was made."


def show_page(name: str = "") -> str:
    """One made earlier, put back on screen exactly as it was."""
    try:
        pages = _pages()
        if not pages:
            return "NOT shown: no page has been made yet."
        said, kind = _words(name.replace("-", " ")), re.search(r"\b(?:map|route|trip|ride)\b", name, re.I)
        pool = [p for p in pages if p.name.startswith("route-")] or pages if kind else pages
        if said:
            fits = [(len(said & (_words(p.stem) | _words(_titles.get(p.stem, "")))), p) for p in pool]
            most = max(n for n, _p in fits)
            page = next((p for n, p in fits if n == most), None) if most else None
        else:
            page = next((p for p in pool if p.stem == _last[0]), pool[0])
        if page is None:
            return f"NOT shown: no page called '{name}'. The latest are: {', '.join(p.stem for p in pages[:6])}."
        return _again(page)
    except Exception as e:
        return f"Couldn't show that: {e}"


def list_visuals() -> str:
    """List the visuals you've already built and saved, by name. Use this
    when the user refers back to something you made earlier."""
    items = sorted(p for p in _visuals_dir().glob("*.html")
                   if not p.name.endswith(".src.html") and not p.name.startswith("_"))
    if not items:
        return "Nothing saved yet."
    return "\n".join(f"{p.stem}  ({p.stat().st_size // 1024} KB)" for p in items)


def read_visual(name: str) -> str:
    """Get back the HTML source of a visual you saved earlier, so you can
    modify it instead of rebuilding from scratch. Use this whenever the
    user asks to change something you already showed them."""
    handle = _slug(name)
    path = source_path(handle)
    if not path.is_file():
        path = page_path(handle)
    if not path.is_file():
        return (f"No saved visual called '{handle}'. "
                f"Use list_visuals to see what exists.")
    src = path.read_text(encoding="utf-8", errors="replace")
    if len(src) > MAX_SOURCE_CHARS:
        return (f"'{handle}' is {len(src)} characters, too big to hand back intact. "
                f"Change it with build_ui(name='{handle}', request='<the change>') instead.")
    return src


QUICK_DESCRIPTION = (
    "Write a SMALL visual yourself and show it at once in its own window: one chart, a "
    "simple shape or diagram, a quick mock-up. For a UI, dashboard, HUD, app screen or "
    "anything with several parts, use build_ui instead (a stronger designer). JARVIS's UI "
    "kit is preloaded, so short markup looks good: <jv-app title> page shell, <jv-panel "
    "title>, <jv-grid cols=12> with span= on children, <jv-stat label value unit>, "
    "<jv-gauge label value max>, <jv-chart type labels='[..]' series='[{\"name\",\"data\"}]'>, "
    "<jv-scene preset=reactor|globe|wireframe|particles|terrain>. Three.js (THREE), Chart.js "
    "and Leaflet (L) are built in: never add script tags for them. Pass the same name to "
    "replace an earlier version; the result says if the page reported errors.")


def register(reg) -> None:
    reg.add("show_visual", QUICK_DESCRIPTION,
            obj({"html": s("The page: a full HTML document or just the body markup."),
                 "title": s("Window title."),
                 "name": s("Save handle. Reuse an earlier one to replace it.")}, ["html"]),
            show_visual)

    reg.add("show_page",
            "Put a page you made earlier back on screen just as it was: a route map, a dashboard, a visual. Use for "
            "'bring it back', 'open the map you prepared', 'I can't see it, show it again'. Never rebuild a page for that.",
            obj({"name": s("Which one, in the user's words ('the map', 'Pune route'). Blank = the latest.")}), show_page)

    reg.add("list_visuals", list_visuals.__doc__, obj({}), list_visuals)

    reg.add("read_visual", read_visual.__doc__,
            obj({"name": s("The save handle of the visual.")}, ["name"]),
            read_visual)
