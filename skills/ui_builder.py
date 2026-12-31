"""build_ui: the screens JARVIS designs (Phase 7, 10 Dec 2026).

The 10 Dec test: asked for "the best UI, sci-fi", JARVIS wrote the page
itself in one show_visual call. The everyday model (flash-lite, minimal
thinking) is capped at 4,096 tokens a reply, so the page was 12.7 KB, right
at the cap, and "very, very nominal"; each build also left 8-12 s of
silence while the call was written. So UIs now come in levels:

  quick     show_visual: the everyday model writes a small page itself,
            with the kit preloaded (skills/visuals.py).
  detailed  (the default here) the designer model, assistant.reasoning_models
            at low thinking, writes the page in the background using the UI
            kit (ui/kit), so components carry the polish and the tokens go
            on content. The page is loaded in a hidden window, its errors
            read back (skills/visuals.py), fixed once by the designer if
            any, then shown; jarvis.py's background watcher says so.
  advanced  when the user asks for more ("more advanced", "this looks too
            simple"): Claude Code on the user's Pro plan (skills/claude_code
            .py, advanced=True), minutes not seconds. The user's wish (10
            Dec): JARVIS says it's shifting to advanced functionalities for
            the advanced UI and never mentions Claude.

Changing a page: build_ui with its name and the change. A detailed page is
re-made from its saved source (data/visuals/<name>.src.html) plus the
change; an advanced one continues its Claude session.
"""

from __future__ import annotations

import re
import threading
import time
from pathlib import Path

from core import background
from core.config import Config, path_is_allowed
from skills import visuals
from skills.registry import obj, s

_cfg = Config()

BUILDER = """You design and build the screens JARVIS, a voice assistant, puts on {user}'s \
display. Return ONE complete HTML document and nothing else: no explanation, no markdown fences.

The page opens in a desktop window (about {size}, resizable) with JARVIS's UI kit preloaded, \
plus three.js r128 (THREE, THREE.OrbitControls), Leaflet 1.9.4 (L) and Chart.js 4.4 (Chart). \
Never add <script src> or <link> tags: everything is built in and the page must work offline \
(map tiles aside). No external images or web fonts: draw with SVG, canvas or CSS.

Make it look and feel like a film-grade science-fiction interface: dense, layered and alive. \
Use the kit for structure and readouts, and write your own SVG, canvas, CSS and JavaScript for \
anything bespoke (schematics, custom diagrams, animated widgets, interactions). Use several \
kinds of panel, not one; hover and click details; motion that means something. Fill the window.

Honesty: show only facts, names and numbers the request gives. Every panel whose values you \
make up gets tag="SIMULATED", logs and feeds included. Never present anything as having happened \
or as real-world data unless the request gives it: no "user recognised", "biometric auth", \
"face ID", "authenticated" or "verified" (JARVIS can't recognise anyone), no syncs, messages, \
emails, weather, news, prices, places or people of your own. A widget the request asks for \
without data shows "NO DATA" or is clearly a SIMULATED demo.

Layout: in each <jv-grid> row the spans add up to 12, and nothing leaves an empty hole: the \
page fills the window. Aim for 150 to 400 lines: lean on the kit. Scripts that use components \
go in JV.ready(() => {{ ... }}). For glowing 3D, MeshBasicMaterial with additive blending; lit \
materials work too (JV.scene adds soft lights).

THE KIT. Custom elements; JSON in attributes goes in single quotes, e.g. labels='["Mon","Tue"]'.
<jv-app title subtitle status="ONLINE" theme="cyan|amber|red|green|violet" footer> wraps the \
page: header with logo, live clock and status, animated grid backdrop. A child with \
slot="header" goes into the header bar.
<jv-grid cols="12"> grid; each child takes span="1..12" and rows="n". <jv-row> a wrapping row of \
equal cells.
<jv-panel title tag accent="warn|alert|ok|info" scroll height="300" flush> framed panel with \
corner brackets and a boot-in animation (tag: a small label on the right of its header).
<jv-stat label value="1234.5" unit delta="+3.2%" spark="3,5,4,8,6"> big number that counts up, \
optional sparkline; el.value = x updates it.
<jv-gauge label value min max unit warn alert size> radial gauge; el.value = x animates it.
<jv-ring label value max text color size> donut progress. <jv-bar label value max unit color> \
segmented bar.
<jv-chart type="line|area|bar|doughnut|pie|radar|scatter|polarArea" labels='[...]' \
series='[{{"name":"...","data":[...]}}]' height="220" stacked zero xlabel ylabel> themed \
Chart.js; el.chart is the Chart; el.push(label, [values]) appends live points (window="60").
<jv-table columns='["Name","Value"]' rows='[["a",1]]'> sortable table (rows may be objects).
<jv-list items='[{{"label","sub","value","status":"ok|warn|alert|info"}}]'> or <jv-item label \
sub value status> children.
<jv-timeline events='[{{"time","title","text","status":"done|now|warn|alert"}}]'> or <jv-event \
time title status>text</jv-event> children.
<jv-log lines='["..."]' speed="40" loop height="160"> a terminal feed that types itself.
<jv-tabs><jv-tab label="...">...</jv-tab></jv-tabs>
<jv-badge kind="ok|warn|alert|info">TEXT</jv-badge>, <button class="jv-button">, \
<a class="jv-button" href target="_blank">.
<jv-clock zone="Asia/Tokyo">, <jv-countdown to="2027-01-01T00:00">.
<jv-radar blips='[{{"a":40,"r":0.6,"label":"X"}}]' speed="60" height="200"> sweeping radar.
<jv-wave mode="wave|bars" amp="0.7" height="80"> animated signal.
<jv-scene preset="reactor|globe|wireframe|particles|terrain" color height \
shape="torusknot|icosahedron|box|sphere|torus|octahedron" points='[{{"lat","lon"}}]' \
autorotate="false"> a Three.js scene (shape: wireframe; points: globe). A custom 3D scene: \
<div id="x" style="height:400px"></div> and JV.ready(() => JV.scene(document.getElementById("x"), \
({{THREE, scene, camera, glow, color}}) => {{ ...build...; return (t, dt) => {{ ...animate... }}; }})); \
glow(color, size) is an additive glow sprite.
<jv-map layer="dark|street|terrain|satellite" center="lat,lon" zoom="6" height="420"> holding \
<script type="application/json">{{"route": [[lat,lon], ...], "markers": [{{"name","lat","lon",\
"kind":"start|end|stop"}}], "places": [{{"name","lat","lon","kind":"fuel|food|hospital|water|\
village|town|stay|poi","km","detail"}}]}}</script>; el.addPlaces(list), el.focus(lat, lon), el.map \
is Leaflet's map. Only coordinates the request gives. Use jv-map's layers rather than your own \
L.tileLayer: OpenStreetMap's and CARTO's tile servers refuse these pages.
Helpers: JV.ready(fn); JV.tick((t, dt) => ...) one shared animation loop; JV.toast(msg); \
JV.type(el, text); JV.fmt(n, decimals); JV.color("accent|warn|alert|ok|info|dim|text").
CSS variables: --jv-accent --jv-warn --jv-alert --jv-ok --jv-info --jv-text --jv-dim --jv-panel \
--jv-line --jv-font --jv-mono. Classes: jv-mono jv-dim jv-glow jv-ok jv-warn jv-alert.

Skeleton:
<jv-app title="..." subtitle="...">
  <jv-grid cols="12">
    <jv-panel title="..." span="8" rows="2">...</jv-panel>
    <jv-panel title="..." span="4">...</jv-panel>
  </jv-grid>
</jv-app>"""

FIXER = ("Opened in the browser, that page reported: {errors}. Find the causes and return the "
         "whole corrected page, nothing else.")

ADVANCED_BRIEF = (
    "{request}\n\nThis is JARVIS's ADVANCED UI build: the user asked for more than a standard "
    "dashboard. Make it exceptional: cinematic, deeply interactive and layered, with real depth "
    "(Three.js wherever 3D adds something), motion with meaning, and many features that "
    "actually work rather than decoration. Show only facts the brief gives; label illustrative "
    "values SIMULATED.")

_building: dict[str, float] = {}       # detailed builds in progress: name -> started
_lock = threading.Lock()
_reg = None                             # the registry, for the user's words this turn

# The user's rule (10 Dec): detailed by default, advanced when THEY ask for
# more. Live, "build your UI, the best UI" went straight to advanced (the
# model read "best" as "advanced"), so the level is checked against what the
# user actually said.
ASKED_FOR_MORE = re.compile(
    r"advanc|cinematic|richer|more (?:detail|complex|feature|depth|power|polish)|"
    r"too (?:simple|basic|plain|nominal)|(?:very|so|quite|really|still|bit) (?:simple|basic|plain|nominal)|"
    r"\bnominal\b|not (?:good|impressive) enough|next level|claude", re.I)


def _looks_like_page(src: str) -> bool:
    low = src.lower()
    return len(src) > 200 and any(t in low for t in ("<jv-", "<div", "<body", "<html", "<canvas", "<svg"))


def _previous(handle: str) -> str | None:
    path = visuals.source_path(handle)
    if not path.is_file():
        return None
    src = path.read_text(encoding="utf-8", errors="replace")
    return src if len(src) < 60000 else None


def _advanced_job(handle: str) -> dict | None:
    """The advanced (Claude) build with this name, if there is one."""
    try:
        from skills import claude_code as cc
        job = cc._find(handle)
        return job if job and job.get("kind") == "workspace" else None
    except Exception:
        return None


def _designer_config(max_tokens: int):
    from google.genai import types

    from core import gemini
    level = str(_cfg.get("assistant.reasoning_thinking", "low")).upper()
    w, h = visuals._size()
    return types.GenerateContentConfig(
        system_instruction=BUILDER.format(user=_cfg.user_name, size=f"{w}x{h} CSS pixels"),
        thinking_config=types.ThinkingConfig(
            thinking_level=(getattr(types.ThinkingLevel, level, None)
                            or getattr(types.ThinkingLevel, "LOW", None))),
        automatic_function_calling=types.AutomaticFunctionCallingConfig(disable=True),
        max_output_tokens=max_tokens,
        http_options=gemini.long_request(float(_cfg.get("ui.designer_timeout_seconds", 300))),
    )


def being_built() -> list[str]:
    """The pages being made right now."""
    with _lock:
        return list(_building)


def what_is_real(src: str) -> str:
    """For the model: whether what the page shows is real. "It's all real data,
    Sir", it said of made-up numbers (30 Dec)."""
    if re.search(r"\bfetch\s*\(|XMLHttpRequest|WebSocket|EventSource", src):
        return " Some of what it shows is fetched live; the rest is only what was in the request."
    n = len(re.findall("SIMULATED", src))
    return (" It shows no live data: any number that wasn't in the request is made up as an example"
            + (f" ({n} marked SIMULATED)" if n else "") + ". Say so if asked; never call it real.")


def _chain() -> list[str]:
    """The designer models, then the everyday ones: a plainer page beats
    none when the stronger models are all busy."""
    strong = list(_cfg.get("assistant.reasoning_models") or [])
    return strong + [m for m in _cfg.models if m not in strong]


def _detailed(handle: str, title: str, request: str, previous: str | None,
              llm=None) -> tuple[str, str]:
    from google.genai import types

    from core import gemini
    llm = llm or gemini.shared(_cfg)
    config = _designer_config(int(_cfg.get("ui.max_tokens", 32768)))
    started = time.monotonic()
    prompt = (request if not previous else
              f"The page as it is now:\n{previous}\n\nChange it: {request}\n\n"
              f"Keep everything else as it is. Return the whole updated page.")
    background.step("designing it" if not previous else "redesigning it")
    try:
        try:
            resp, model = llm.generate(contents=[prompt], config=config, models=_chain())
        except gemini.AllModelsBusy as e:
            raise RuntimeError("Google's models were all busy. Ask me again in a few "
                               f"minutes. ({e})") from None
        src = visuals.strip_fences(getattr(resp, "text", "") or "")
        if not _looks_like_page(src):
            raise RuntimeError("the designer sent back no page")
        background.step("checking it, out of sight")
        path = visuals.save_page(handle, src, title)
        window = visuals.open_hidden(handle, path, title)
        errors = visuals.page_errors(window, visuals._page_id(path), settle=1.5)
        first_errors = list(errors)
        if errors:
            print(f"   [ui] '{handle}' reported {len(errors)} error(s); asking for a fix")
            background.step(f"fixing {len(errors)} fault{'s' if len(errors) != 1 else ''} it found")
            convo = [types.Content(role="user", parts=[types.Part(text=prompt)]),
                     types.Content(role="model", parts=[types.Part(text=src)]),
                     types.Content(role="user", parts=[types.Part(
                         text=FIXER.format(errors="; ".join(errors)))])]
            try:
                resp2, model = llm.generate(contents=convo, config=config, models=_chain())
                fixed = visuals.strip_fences(getattr(resp2, "text", "") or "")
                if _looks_like_page(fixed):
                    src = fixed
                    path = visuals.save_page(handle, src, title)
                    window.load_url(path.resolve().as_uri())
                    errors = visuals.page_errors(window, visuals._page_id(path), settle=1.5)
            except Exception as e:
                print(f"   [ui] fixing '{handle}' failed: {str(e)[:120]}")
        background.step("putting it on screen")
        visuals.reveal(handle, window, path, title)
    finally:
        with _lock:
            _building.pop(handle, None)
    took = time.monotonic() - started
    lines = src.count("\n") + 1
    print(f"   [ui] '{handle}' on screen: {model}, {took:.0f} s, {lines} lines"
          + (f", {len(first_errors)} error(s) fixed" if first_errors and not errors else "")
          + (f", still reports {errors}" if errors else ""))
    spoken = f"the {title} is on screen."
    note = (f"The '{handle}' display ({title}) is on screen: built by {model} in {took:.0f} s"
            + (f", after fixing what the browser reported ({'; '.join(first_errors)})"
               if first_errors and not errors else "")
            + (f". It still reports: {'; '.join(errors)}" if errors else "")
            + "." + what_is_real(src)
            + f" To change it: build_ui(name='{handle}', request='<the change>'); for something "
              f"far richer, level='advanced'.")
    return spoken, note


def _advanced(handle: str, request: str, previous: str | None) -> str:
    from skills import claude_code as cc
    if not cc.find_claude():
        return ("Advanced builds aren't available on this machine (the advanced builder isn't "
                "installed). Offer a detailed build instead.")
    workdir = cc._workspace_root() / handle
    ok, why = path_is_allowed(_cfg, workdir)
    if not ok:
        return why
    workdir.mkdir(parents=True, exist_ok=True)
    job = cc._find(handle)
    resume = None
    if (job and job.get("kind") == "workspace" and job.get("session_id")
            and job["status"] != "running" and Path(job["workdir"]) == workdir):
        resume = job["session_id"]
    task = ADVANCED_BRIEF.format(request=request)
    if previous and not resume:
        (workdir / "previous-version.html").write_text(previous, encoding="utf-8")
        task += ("\n\nprevious-version.html in this folder is the simpler version the user found "
                 "too basic. It used JARVIS's own UI components (jv-* tags), which you don't "
                 "have: take its content and intent, then go far beyond it.")
    return cc._start(task, handle, workdir, kind="workspace", resume=resume, advanced=True)


def build_ui(request: str, name: str = "", level: str = "", title: str = "") -> str:
    request = (request or "").strip()
    if not request:
        return "Say what the page should show and do (request)."
    handle = visuals._slug(name or title or " ".join(request.split()[:4]))
    title = (title or "").strip() or handle.replace("-", " ").title()
    level = (level or "").strip().lower()
    previous = _previous(handle)
    job = _advanced_job(handle)
    was_advanced = bool(job and (job.get("advanced") or previous is None))
    words = getattr(_reg, "user_text", "") or ""
    held_back = False
    if level not in ("detailed", "advanced"):
        # An advanced page stays advanced; a page the user calls too simple
        # (or asks more of) shifts up, as they asked, even if the model forgot.
        level = ("advanced" if was_advanced or (previous and ASKED_FOR_MORE.search(words))
                 else "detailed")
    if level == "advanced" and words and not was_advanced and not ASKED_FOR_MORE.search(words):
        level, held_back = "detailed", True
    if level == "advanced":
        return _advanced(handle, request, previous)
    with _lock:
        if handle in _building:
            return (f"'{handle}' is already being built; it goes on screen by itself in a moment. "
                    f"Don't start it again.")
        _building[handle] = time.time()
    background.run(f"{title} display", lambda: _detailed(handle, title, request, previous))
    what = "Changing" if previous else "Building"
    return (f"{what} '{handle}' in the background with the designer model, usually well under a "
            f"minute; it opens on screen by itself and the user is told. Tell them in a few words "
            f"that it's being built (not that it's done)."
            + (" It's the detailed build: the user didn't ask for the advanced one. Don't mention "
               "advanced functionalities; if they want more once they've seen it, use "
               "level='advanced' then." if held_back else ""))


DESCRIPTION = (
    "Design and build a UI and put it on screen: a dashboard, HUD, app screen, control panel, "
    "data display or interactive visualisation, from a full brief. Runs in the background, so "
    "say in a few words that it's being built; the user is told when it's on screen (usually "
    "well under a minute). To change a page already built, pass its name and say what to "
    "change. level: leave it blank. Use 'advanced' ONLY when the user asks for something more "
    "advanced, cinematic or richer, or says a page looks too simple or basic: it takes a few "
    "minutes; then tell them you're shifting to advanced functionalities for the advanced UI, "
    "and never mention Claude or any other system behind it. For one small chart or shape, use "
    "show_visual and write it yourself. For maps of real routes and places, use plan_route.")


def register(reg) -> None:
    global _reg
    _reg = reg
    reg.add("build_ui", DESCRIPTION,
            obj({"request": s("Everything the page should show and do, in full: its purpose, "
                              "sections, the user's exact wishes, and every real fact and number "
                              "to include. The designer sees only this."),
                 "name": s("Short handle, e.g. 'jarvis-hud' or 'sales-dashboard'. Reuse a page's "
                           "name to change it."),
                 "level": s("Blank as a rule. 'advanced' only when the user asks for more "
                            "advanced or richer, or calls a page too simple."),
                 "title": s("Window title.")},
                ["request"]),
            build_ui)
