"""Phase 14, the living screen: which neurons light up for what JARVIS really does,
the brain itself (the real page, in Edge), and the panels. No network, no model.
`python tests/test_living.py 1 2` runs only those parts; 3, 5, 7 and 9 need Edge."""
import asyncio
import importlib
import json
import os
import sys
import tempfile
import time
import types
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
os.chdir(ROOT)
os.environ.update(OPENROUTER_API_KEY="", GEMINI_API_KEY="test", JARVIS_SERVICE="google")     # no real key here
try:
    sys.stdout.reconfigure(encoding="utf-8")
except Exception:
    pass

ONLY = "".join(sys.argv[1:])
FAILED = []


def part(n):
    return not ONLY or str(n) in ONLY


def check(name, ok, detail=""):
    print(f"  {'PASS' if ok else 'FAIL'}  {name}" + (f"   {detail}" if detail != "" and not ok else ""), flush=True)
    if not ok:
        FAILED.append(name)


def until(ok, seconds=4):
    end = time.time() + seconds
    while time.time() < end and not ok():
        time.sleep(0.01)
    return bool(ok())


from core import mindmap
from core.config import Config
from core.memory import Memory
from skills.registry import SKILL_MODULES, Registry

if part(1):
    print("=== 1. which part of the brain ===")
    reg = Registry(Config(), Memory(Path(tempfile.mkdtemp()) / "t.db"))
    reg.load_all()
    for key, path in SKILL_MODULES.items():         # signed in or not
        if key not in reg.loaded:
            try:
                importlib.import_module(path).register(reg)
            except Exception:
                pass
    names = set(reg.names()) | {"more_tools", "set_reply_language", "drop_checked_answer"}
    check("every tool has a part of its own", not (names - set(mindmap.TOOLS)), names - set(mindmap.TOOLS))
    check("...one that exists, or the core itself", set(mindmap.TOOLS.values()) <= set(mindmap.GROUPS) | {"core"},
          set(mindmap.TOOLS.values()) - set(mindmap.GROUPS))
    check("a tool nobody has listed yet lights the core, not somewhere wrong", mindmap.group_of("brand_new_tool") == "core")
    check("the ones the user will try", [mindmap.group_of(t) for t in ("get_weather", "get_calendar_events", "plan_route", "define_word", "remember", "get_emails")]
          == ["weather", "calendar", "maps", "search", "memory", "mail"])

    L = mindmap.Lights()
    shown = lambda state, **k: L.now(state, **k)
    check("standing by: nothing lit", shown("idle") == {"state": "rest", "light": {}, "into": ""}, shown("idle"))
    check("it hears you: the voice, running in", shown("listening") == {"state": "listen", "light": {"voice": 1}, "into": "voice"}, shown("listening"))
    L.turn()
    check("the model thinks, no tool yet: the core alone", shown("thinking") == {"state": "understand", "light": {}, "into": ""}, shown("thinking"))
    L.tool("get_calendar_events")
    check("a tool: its part, fully", shown("thinking") == {"state": "work", "light": {"calendar": 1}, "into": ""}, shown("thinking"))
    L.done("get_calendar_events")
    check("...done, and it thinks on: faint", shown("thinking") == {"state": "understand", "light": {"calendar": mindmap.USED}, "into": ""}, shown("thinking"))
    L.tool("get_weather")
    got = shown("thinking")
    check("a second one: full, the first stays faint, in the order they ran", list(got["light"].items()) == [("calendar", mindmap.USED), ("weather", 1)], got)
    L.tool("web_search")
    check("two at the same time: both", shown("thinking")["light"] == {"calendar": mindmap.USED, "weather": 1, "search": 1}, shown("thinking"))
    L.done("web_search"); L.done("get_weather")
    check("it answers: the voice, and what it used faintly", shown("speaking") == {"state": "speak", "into": "",
          "light": {"voice": 1, "calendar": mindmap.USED, "weather": mindmap.USED, "search": mindmap.USED}}, shown("speaking"))
    L.turn()
    check("the next request starts dark", shown("thinking")["light"] == {})
    L.remembered("memory")
    check("remembered facts went with it: memory, faintly", shown("thinking")["light"] == {"memory": mindmap.USED})
    L.tool("get_weather")
    check("a word said while a tool runs: the tool's part stays at work, the voice faint",
          shown("speaking") == {"state": "work", "light": {"memory": mindmap.USED, "weather": 1, "voice": mindmap.USED}, "into": ""}, shown("speaking"))
    L.done()
    check("whatever ran is over when the turn is", shown("thinking")["light"] == {"memory": mindmap.USED, "weather": mindmap.USED})
    L.turn(); L.tool("solve_carefully")
    check("a hard problem is worked out in the core itself", shown("thinking") == {"state": "understand", "light": {}, "into": ""}, shown("thinking"))
    L.turn()
    check("a build in the background: faint until it's done", shown("idle", behind="builds") == {"state": "rest", "light": {"builds": mindmap.USED}, "into": ""}
          and shown("idle")["light"] == {}, shown("idle", behind="builds"))
    check("what's worked on out of sight has its part too", [mindmap.behind(x) for x in ("document 'Tea'", "figures for tea", "stops along Pune to Nashik", "Solar display")]
          == ["documents", "documents", "maps", "screens"])
    check("a lit part always has a name to light", all(mindmap.GROUPS[g] for g in mindmap.GROUPS) and mindmap.GROUPS["calendar"] == "Calendar")

if part(2):
    print("=== 2. what the window is told ===")
    import re
    import threading

    from core import hud as H

    class Page:
        """A window that keeps what it's sent."""
        def __init__(self):
            self.js = []
            self.events = types.SimpleNamespace(loaded=threading.Event(), closed=[])
            self.events.loaded.set()

        def run_js(self, script):
            self.js.append(script)

        def brains(self):
            views = [json.loads(re.search(r"hud\.update\((.*), (?:null|[\d.]+)\)$", s).group(1)) for s in self.js if "hud.update" in s]
            return [v["brain"] for v in views if v]

    talks, felt, facts, work = [False], {}, [12], [None]
    page = Page()
    h = H.Hud(None, enabled=True, window_factory=lambda **_: page, speaking=lambda: talks[0],
              feelings=lambda: felt, memories=lambda: facts[0], work=lambda: work[0])
    h.POLL_MIND = 0.2
    h.start(); h.opened.wait(5)
    last = lambda: page.brains()[-1] if page.brains() else {}
    h.idle(""); check("standing by: at rest, with as many memories as there are", until(lambda: last().get("memories") == 12) and last()["state"] == "rest" and not last()["light"], last())
    h.listening(); check("listening: the voice", until(lambda: last()["light"] == {"voice": 1} and last()["into"] == "voice"), last())
    h.thinking(); check("thinking: the core alone", until(lambda: last()["state"] == "understand" and not last()["light"]), last())
    h.tool("get_calendar_events"); check("a tool lights its part", until(lambda: last()["light"] == {"calendar": 1}), last())
    h.tool_done("get_calendar_events"); h.tool("get_weather")
    check("the next one: that part, the first faint", until(lambda: last()["light"] == {"calendar": 0.4, "weather": 1}), last())
    n = len(page.brains()); h.tool("set_reminder"); h.tool_done("set_reminder"); h.tool("list_reminders")
    check("...also when only the light changes", until(lambda: len(page.brains()) > n))
    h.tool_done(); talks[0] = True; h.subtitle("No umbrella needed, Sir.")
    check("speaking: the voice, the rest faint", until(lambda: last()["state"] == "speak" and last()["light"] == {"voice": 1, "calendar": 0.4, "weather": 0.4}), last())
    talks[0] = False; h.thinking(); h.remembered("memory")
    check("facts that went with the request", until(lambda: last()["light"] == {"memory": 0.4}), last())
    facts[0] = 13; check("a new memory: one more", until(lambda: last()["memories"] == 13), last())
    for feelings, tone in (({"joy": 0.7}, ["gold", 0.7]), ({"grief": 0.8, "joy": 0.2}, ["blue", 0.8]), ({"anger": 0.5}, ["red", 0.5]), ({"worry": 0.4}, ["violet", 0.4]), ({"joy": 0.14}, None), ({}, None)):
        felt.clear(); felt.update(feelings)
        check(f"its mood, {feelings or 'calm'}: {tone}", until(lambda: last()["mood"] == tone), last())
    work[0] = {"about": "Building the tea page", "now": "Writing", "steps": [], "part": "builds"}; h.idle("")
    check("a build out of sight: faint", until(lambda: last()["light"] == {"builds": 0.4}, 3), last())
    work[0] = None; check("...until it's done", until(lambda: last()["light"] == {}, 3), last())
    n = len(page.js); time.sleep(1.2)
    check("nothing changes: nothing sent", len(page.js) == n, page.js[n:])
    H.Hud._battery = staticmethod(lambda: True); h._polled = -1e9
    check("on battery: said, so it rests slower", until(lambda: last().get("battery") is True), last())
    h.close()
    broken = H.Hud(None, enabled=True, window_factory=lambda **_: page, feelings=lambda: 1 / 0, memories=lambda: 1 / 0)
    broken.POLL_MIND = 0.1; broken.start(); broken.opened.wait(5); time.sleep(0.4); broken.thinking()
    check("a mood that can't be read costs nothing", until(lambda: last()["state"] == "understand") and broken.alive)
    broken.close()

    from skills import monitor
    from core import background
    was = monitor.claude_code.running_jobs, background.running
    monitor.claude_code.running_jobs, background.running = lambda: [], lambda: ["document 'Tea'"]
    check("the card's work says which part it is", monitor.card_work()["part"] == "documents", monitor.card_work())
    monitor.claude_code.running_jobs, background.running = was


if part(3):
    print("=== 3. the living brain (the real page, in Edge) ===")
    from edge import EDGE, Browser, ascii_js
    from core import window as W

    SHOTS = os.environ.get("SHOTS")

    def view(state="idle", brain_state="rest", light=None, into="", mood=None, memories=12, **more):
        return {"state": state, "you": "", "reply": "", **more,
                "brain": {"state": brain_state, "light": light or {}, "into": into, "mood": mood, "memories": memories, "battery": False}}

    async def brain_page(port, page=None, w=1280, h=800, scale=1.0, first=None, before=""):
        page = page or W.page().replace('data-effects="auto"', 'data-effects="full"')
        if before:                  # in the page, ahead of its own scripts: run after them, the 3D had sometimes begun
            assert "<head>" in page
            page = page.replace("<head>", f"<head><script>{before}</script>", 1)
        b = Browser(page, port)
        await b.__aenter__()
        await b.size(w, h, scale)
        await b.open()
        await b.js(f"hud.arrange({{far:false,zoom:1}}); hud.work(false); hud.update({ascii_js(first or view())}, null)")
        return b

    async def info(b):
        return json.loads(await b.js("JSON.stringify(hud.brain ? hud.brain.info() : {})"))

    async def ready(b, seconds=8):
        end = time.time() + seconds
        while time.time() < end:
            if (await info(b)).get("birth") == 1:
                return True
            await asyncio.sleep(0.1)
        return False

    async def told(b, v, wait=1.6):
        await b.js(f"hud.update({ascii_js(v)}, null)")
        await asyncio.sleep(wait)
        return await info(b)

    names = list(mindmap.GROUPS)

    async def parts_light(port):
        b = await brain_page(port)
        check("opened, with nothing running: the brain is there, no error", await ready(b) and await b.js("document.body.classList.contains('deep') && !__jv.errors.length"), await b.js("JSON.stringify(__jv.errors)"))
        got = await info(b)
        check("each part has its own neurons, as many as the others", got["each"][0] == 62 and len(set(got["each"])) == 1 and min(got["ways"]) >= 40, (got["each"], got["ways"]))
        check("at rest every name is dim, and no part is lit", got["named"] == [] and got["faint"] == [] and all(n <= 4 for n in got["lit"].values()), got)
        wrong, seen = [], {}
        for group in names:
            got = await told(b, view("thinking", "work", {group: 1}), 1.5)
            seen[group] = got["ids"]
            if set(got["lit"]) != {group} or got["lit"][group] < 40 or set(got["sparks"]) - {group} or not got["sparks"] or got["strays"] or got["named"] != [mindmap.GROUPS[group]]:
                wrong.append((group, got["lit"], got["sparks"], got["strays"], got["named"]))
        check("each part: every lit neuron and every spark belongs to it, and only its name is lit", not wrong, wrong[:3])
        if SHOTS:
            await b.shot(Path(SHOTS) / "work-laptop.png")
        got = await told(b, view("thinking", "work", {"voice": 1}), 1.5)
        again = await told(b, view("thinking", "work", {"weather": 1}), 1.6)
        check("the same work twice: the same neurons", len(set(again["ids"]) ^ set(seen["weather"])) <= 3, len(set(again["ids"]) ^ set(seen["weather"])))
        await b.__aexit__()

    async def step_by_step(port):
        b = await brain_page(port)
        await ready(b)
        got = await told(b, view("listening", "listen", {"voice": 1}, "voice"))
        check("it hears you: the voice", set(got["lit"]) == {"voice"} and set(got["sparks"]) == {"voice"}, (got["lit"], got["sparks"]))
        got = await told(b, view("thinking", "understand"), 2.2)
        check("it thinks: the core alone", got["lit"] == {} and got["sparks"] == {} and got["dim"] < .5, got)
        await told(b, view("thinking", "work", {"calendar": 1}), 1)
        got = await told(b, view("thinking", "work", {"calendar": .4, "weather": 1}))
        check("a second tool: full, the first faint", got["named"] == ["Weather"] and got["faint"] == ["Calendar"] and set(got["lit"]) <= {"calendar", "weather"}, got["lit"])
        if SHOTS:
            await b.shot(Path(SHOTS) / "two.png")
        got = await told(b, view("speaking", "speak", {"voice": 1, "calendar": .4, "weather": .4}, reply="No umbrella needed, Sir. It stays dry until five."))
        check("it answers: the voice, and both faintly", got["named"] == ["Voice"] and sorted(got["faint"]) == ["Calendar", "Weather"], got)
        if SHOTS:
            await b.shot(Path(SHOTS) / "speak.png")
        colours = {}
        for tone in (None, "gold", "blue", "red", "violet"):
            colours[tone] = (await told(b, view("idle", mood=[tone, 1] if tone else None), 2.6))["colour"]
            if SHOTS:
                await b.shot(Path(SHOTS) / f"mood-{tone}.png")
        amber = (await told(b, view("idle", alert="The battery is low"), 2))["colour"]
        far = lambda x, y: max(abs(p - q) for one, two in zip(x, y) for p, q in zip(one, two))
        check("each mood has its own colour, an alert another", all(far(colours[a], colours[c]) > .15 for a in colours for c in colours if a != c)
              and all(far(amber, c) > .25 for c in colours.values()), (colours, amber))
        check("anger is in the core alone, the web stays as it was", far(colours["red"][:1], colours[None][:1]) < .02 and colours["red"][2][0] > .9, colours["red"])
        await told(b, view(memories=12), .3)
        was = (await info(b))["alive"]
        got = await told(b, view(memories=13), .3)
        check("a new memory: one more neuron", got["alive"] in (was, was + 1) and "memory" in got["lit"], (was, got["alive"], got["lit"]))
        few, many = (await told(b, view(memories=1), .3))["alive"], (await told(b, view(memories=900), .3))["alive"]
        check("...up to a limit", few <= 2 and 36 <= many <= 40, (few, many))
        await b.js("hud.hush(true)"); await asyncio.sleep(.1)
        n = (await info(b))["drawn"]; await asyncio.sleep(.6)
        check("held still: not one picture more", (await info(b))["drawn"] == n)
        await b.js("hud.hush(false)"); await asyncio.sleep(.5)
        check("...then it goes on", (await info(b))["drawn"] > n + 5)
        await b.size(460, 150); await b.js("hud.arrange({far:false})"); await asyncio.sleep(.2)
        n = (await info(b))["drawn"]; await asyncio.sleep(.5)
        check("back in the card: nothing is drawn, the flat ring is there", (await info(b))["drawn"] == n and await b.js("!document.body.classList.contains('deep')"))
        await b.__aexit__()

    NAMES = """(() => { const bad=[], l=[...document.querySelectorAll('#names div')].filter(e=>!e.classList.contains('off')).map(e=>[e.textContent,e.getBoundingClientRect()]);
      l.forEach(([n,r],i)=>{ if(r.left<0||r.top<0||r.right>innerWidth||r.bottom>innerHeight) bad.push(n+' off screen'); l.slice(0,i).forEach(([m,s])=>{ if(r.left<s.right-1&&s.left<r.right-1&&r.top<s.bottom-1&&s.top<r.bottom-1) bad.push(n+' over '+m) });
        [...document.querySelectorAll('.panel,#top .l,#top .r,#you,#say')].filter(e=>e.offsetWidth).forEach(e=>{const s=e.getBoundingClientRect(); if(r.left<s.right-1&&s.left<r.right-1&&r.top<s.bottom-1&&s.top<r.bottom-1) bad.push(n+' over '+(e.id||'the top'))}) });
      return JSON.stringify([l.length,bad]) })()"""
    BUILD = {"restart": True, "clock": time.time(), "build": {"id": 7, "name": "Solar tracker page", "status": "running", "now": "Writing index.html", "started": time.time() - 60, "ended": None, "tokens": 41200, "steerable": True},
             "steps": [{"id": f"s{i}", "tool": "Write", "path": f"part{i}.js", "status": "running" if i == 7 else "done", "started": time.time() - 60 + i * 7, "ended": None if i == 7 else time.time() - 54 + i * 7, "added": 40, "removed": 0, "note": "", "error": ""} for i in range(8)],
             "typed": {"step": "s7", "text": "".join(f"  <section id='part{i}' class='panel wide'><h1>Where is the sun at {i} o'clock?</h1>\n    <p>{'word ' * (i % 9)}</p>\n  </section>\n" for i in range(330))}}

    async def names_and_builds(port):
        b = await brain_page(port)
        await ready(b)
        bad = {}
        for size, w, h, far_, scale in (("laptop", 1280, 800, 0, 1), ("full hd", 1920, 1080, 0, 1), ("tv", 1280, 720, 1, 1.5), ("turned", 800, 1280, 0, 1), ("phone-shaped", 412, 860, 0, 1.5), ("small", 800, 500, 0, 1), ("wide", 2560, 1080, 0, .6)):
            await b.size(w, h, scale)
            await b.js(f"hud.arrange({{far:{'true' if far_ else 'false'},zoom:1}}); hud.update({ascii_js(view('speaking', 'speak', {'voice': 1, 'calendar': .4, 'weather': .4}, you='Do I need an umbrella for my meeting?', reply='No umbrella needed, Sir. It stays dry until five.'))}, null)")
            for _ in range(5):
                await asyncio.sleep(.3)
                count, wrong = json.loads(await b.js(NAMES))
                if wrong or not count:
                    bad.setdefault(size, []).extend(wrong or ["no names"])
            if SHOTS:
                await b.shot(Path(SHOTS) / f"names-{size}.png")
        check("the names: on the screen, none over another, a panel or the words, on 7 screens", not bad, bad)
        for size, w, h, far_, scale in (("laptop", 1280, 800, 0, 1), ("tv", 1280, 720, 1, 1.5)):
            await b.size(w, h, scale)
            await b.js(f"hud.arrange({{far:{'true' if far_ else 'false'},zoom:1}}); hud.update({ascii_js(view('idle', 'rest', {'builds': .4}))}, null); jvMonitor.update({ascii_js(BUILD)}); 1")
            await asyncio.sleep(2.5)
            count, wrong = json.loads(await b.js(NAMES))
            check(f"a build, {size}: its drum round the brain, only the lit name", count == 1 and not wrong and await b.js("hud.brain.extras.children[0].visible"), (count, wrong))
            if SHOTS:
                await b.shot(Path(SHOTS) / f"build-{size}.png")
        await b.js("jvMonitor.update({restart:true,build:{id:'live',name:'What I am doing',status:'running',now:'',started:0,ended:null,tokens:0,steerable:false,empty:false},steps:[]}); 1")
        check("JARVIS's own work: no drum, the brain says it", await b.js("!hud.brain.extras.children[0].visible") and not json.loads(await b.js("JSON.stringify(__jv.errors)")), await b.js("JSON.stringify(__jv.errors)"))
        await b.__aexit__()

    async def machines(port):
        SLOW = "window.__slow=true;const raf=requestAnimationFrame;window.requestAnimationFrame=f=>raf(t=>{if(window.__slow){const e=performance.now()+110;while(performance.now()<e);}f(t)});1"
        b = await brain_page(port, before=SLOW)
        end = time.time() + 25
        while time.time() < end and (await info(b)).get("neurons") != 800:
            await asyncio.sleep(.2)
        got = await info(b)
        check("a slow machine: fewer neurons", got.get("neurons") == 800, got.get("neurons"))
        await b.js("window.__slow=false")
        got = await told(b, view("thinking", "work", {"mail": 1}), 3)
        check("...once, not back and forth, and the parts still work", got["neurons"] == 800 and set(got["lit"]) == {"mail"} and got["each"][0] == 34, (got["neurons"], got["lit"], got["each"]))
        await b.__aexit__()
        none = "const was=HTMLCanvasElement.prototype.getContext;HTMLCanvasElement.prototype.getContext=function(k,...a){return /webgl/.test(k)?null:was.call(this,k,...a)};1"
        b = await brain_page(port + 20, before=none)
        await asyncio.sleep(1.2)
        check("no 3D on the machine: the flat core, and nothing breaks", await b.js("!document.body.classList.contains('deep') && !hud.brain && !__jv.errors.length && getComputedStyle(document.getElementById('heart')).opacity=='1'"),
              await b.js("JSON.stringify([document.body.className, __jv.errors])"))
        await b.__aexit__()

    if EDGE:
        async def everything():
            for pair in ((parts_light, machines), (step_by_step, names_and_builds)):       # two at a time: they all draw
                for got in await asyncio.gather(*(asyncio.wait_for(job(9361 + i), 60) for i, job in enumerate(pair)), return_exceptions=True):
                    if isinstance(got, BaseException):
                        check("the browser part ran to its end", False, repr(got))
        asyncio.run(everything())
    else:
        print("  (no Edge here: left out)")


if part(4):
    print("=== 4. a panel for every answer ===")
    import re
    import threading

    from core import hud as H
    from core import panels as P
    from core.brain import Brain
    from core.cache import Cache, Store

    HOURS = [{"at": f"{h:02}:00", "temp": 20 + h % 9 + .4, "rain": h * 3} for h in range(24)]
    WEATHER = {"place": "Pune, Maharashtra, India", "now": 24.4, "feels": 25.1, "about": "partly cloudy", "min": 17.2, "max": 29.6,
               "humidity": 48, "wind": 9.3, "sunrise": "07:03 AM", "sunset": "06:07 PM", "hours": HOURS}
    got = P.panel("weather", WEATHER)
    check("weather: whole numbers, twelve hours, a short place", got["now"] == 24 and got["max"] == 30 and len(got["hours"]) == 12 and got["title"] == "Pune", got)
    check("weather with no temperature is no panel", P.panel("weather", {"place": "Pune"}) is None)
    got = P.panel("list", {"title": "Calendar", "items": [{"when": f"{i} am", "text": "word " * 60, "note": "x"} for i in range(11)]})
    check("a list: eight, the rest counted, long ones cut", len(got["items"]) == 8 and got["more"] == 3 and all(len(i["text"]) <= 140 for i in got["items"]), got)
    check("nothing in it, or not a kind: no panel", P.panel("list", {"title": "Tasks", "items": []}) is None and P.panel("nonsense", {"title": "x"}) is None
          and P.panel("text", {"title": "x", "text": "  "}) is None and P.panel("list", None) is None)
    got = P.panel("chart", {"title": "Sales", "type": "line", "x": list(range(5000)), "series": {"a": [float(i) for i in range(5000)], "b": [1.0] * 5000}})
    check("a chart: thinned out, from its first point to its last", len(got["x"]) <= 241 and got["series"][0]["values"][0] == 0 and got["series"][0]["values"][-1] == 4999, len(got["x"]))
    check("...numbers that aren't numbers leave a gap", P.panel("chart", {"title": "t", "type": "line", "x": [1, 2], "series": {"a": [1, float("nan")]}})["series"][0]["values"] == [1, None])
    check("a picture that isn't there is no panel", P.panel("picture", {"title": "x", "path": "nowhere.png"}) is None)
    found = ("Rain today (2026-12-30)\nIt rains in Pune.\nhttps://www.example.com/a/b\n\n<script>alert(1)</script>\nSome text\nhttps://news.example.org/x")
    kind, data = P.from_text("web_search", {"query": "rain in Pune"}, found)
    got = P.panel(kind, data)
    check("what a search found: title, site, date, link", kind == "sources" and got["title"] == "rain in Pune" and got["items"][0] ==
          {"title": "Rain today", "from": "example.com", "date": "2026-12-30", "note": "It rains in Pune.", "url": "https://www.example.com/a/b"}, got)
    check("a search that found nothing: none", P.from_text("web_search", {"query": "x"}, "Nothing found for 'x'.") is None)
    kind, data = P.from_text("define_word", {"word": "serene"}, "serene\n- (Adjective) Calm, peaceful.\n- (Verb) To make calm.")
    check("a definition is a text", kind == "text" and data["title"] == "serene" and "Calm, peaceful." in data["text"], data)

    for words, want in {"Close that.": ("close", ""), "Jarvis, close everything": ("close", "everything"), "close all the panels": ("close", "everything"), "Close the weather, please.": ("close", "weather"),
                        "keep that": ("keep", ""), "Keep the map open.": ("keep", "map"), "make the map bigger": ("bigger", "map"), "Make the weather smaller": ("smaller", "weather"),
                        "make the map full screen": ("bigger", "map"), "bring back the weather": ("back", "weather"), "Show me the weather again.": ("back", "weather"), "bring that back": ("back", ""),
                        "close Chrome and open the map": None, "keep that in mind": None, "what's the weather": None, "remember to close the door": None, "make it bigger": None}.items():
        check(f"'{words}': {want}", P.asked(words) == want, P.asked(words))

    clock = [1000.0]
    s = P.Shelf(clock=lambda: clock[0])
    add = lambda kind, title, private=False, key="", **d: s.add({"kind": kind, "title": title, **d}, key, private)
    keys = lambda: [p["title"] for p in s.view()]
    add("weather", "Pune"); add("list", "Calendar", True); add("route", "Pune to Nashik", key="route-pune-nashik"); add("text", "serene")
    check("newest last, all there", keys() == ["Pune", "Calendar", "Pune to Nashik", "serene"], keys())
    add("weather", "Pune", now=30); check("the same again: replaced, not twice", keys().count("Pune") == 1 and keys()[-1] == "Pune", keys())
    check("found by what it is, or by its title", [s.do(*a) is not None for a in (("keep", "calendar"), ("keep", "chrome"))] == [True, False])
    clock[0] += 119; s.tick(False); check("two minutes: still there", len(keys()) == 4)
    s.tick(True); clock[0] += 60; s.tick(False); check("...counted from the end of the answer", "Pune" in keys(), keys())
    clock[0] += 70; s.tick(False)
    check("then gone, but not the kept one, nor the map", keys() == ["Calendar", "Pune to Nashik"], keys())
    check("brought back", s.do("back", "weather") is not None and keys()[-1] == "Pune" and s.view()[-1]["now"] == 30, keys())
    s.do("bigger", "map"); check("bigger", next(p for p in s.view() if p["kind"] == "route")["size"] == 2)
    s.do("smaller", "map"); s.do("smaller", "map"); check("...and smaller", next(p for p in s.view() if p["kind"] == "route")["size"] == 0)
    s.do("close", ""); check("'close that' is the one just talked about", keys() == ["Calendar", "Pune"], keys())
    s.do("back", "map"); s.do("close", "weather")
    s.guest(); check("a guest talks: nothing private is left", keys() == ["Pune to Nashik"], keys())
    s.do("close", "everything"); check("everything", keys() == [])
    check("nothing to close: somebody else's question", s.do("close", "") is None)
    s.do("back", ""); check("'bring that back' is the last one closed", keys() == ["Pune to Nashik"], keys())

    # the tools' side
    reg = Registry(Config(), Memory(Path(tempfile.mkdtemp()) / "t.db"))
    seen = []
    looked = [0]

    def get_weather(location=""):
        looked[0] += 1
        reg.show("weather", {**WEATHER, "place": location or "Pune"})
        return "Pune: 24°C."
    from skills.registry import obj
    reg.add("get_weather", "x", obj({}), get_weather)
    reg.add("web_search", "x", obj({}), lambda query: found)
    check("no window: the same words, no error", get_weather() == "Pune: 24°C.")
    cfg = Config(); store = Store(Path(tempfile.mkdtemp()) / "c.db"); cache = Cache(cfg, store)
    b = Brain(cfg, reg, reg.memory, verbose=False, cache=cache)
    reg.on_show = lambda kind, data, key, tool: seen.append((kind, data.get("place") or data.get("title"), tool)) or True
    looked[0] = 0; cache.refresh_once(reg)
    check("looked up in the background: nothing on the screen", looked[0] == 1 and not seen, (looked, seen))
    out = b._run_tool("get_weather", {})
    check("...asked for after that: from the cache, with its panel", "Looked up" in out and looked[0] == 1 and seen == [("weather", "Pune", "get_weather")], (out, seen))
    seen.clear(); b._run_tool("web_search", {"query": "rain"}); b._run_tool("web_search", {"query": "rain"})
    check("a search, and the same one from the cache: both times", seen == [("sources", "rain", "web_search")] * 2, seen)
    reg.on_show = lambda *a: 1 / 0
    check("a window that breaks doesn't break the answer", "Looked up" in b._run_tool("get_weather", {}))
    store.close()

    # the window's side
    class Page4:
        def __init__(self):
            self.js = []; self.events = types.SimpleNamespace(loaded=threading.Event(), closed=[]); self.events.loaded.set()

        def run_js(self, script):
            self.js.append(script)

        def evaluate_js(self, script):
            return self.answer(script) if "hud.cards.page" in script else "[]"

        def sets(self):
            return [json.loads(re.search(r"hud\.cards\.set\((.*)\)$", x).group(1)) for x in self.js if "hud.cards.set" in x]
    page = Page4(); page.answer = lambda _s: json.dumps({"id": "abc", "ready": "complete", "errors": [], "content": 9})
    talks = [False]
    h = H.Hud(None, enabled=True, window_factory=lambda **_: page, speaking=lambda: talks[0]); h.start(); h.opened.wait(5)
    check("the small card: kept, not on the screen", h.panel("weather", WEATHER) is False and not page.sets())
    h.open_full(); check("opened up: there it is", until(lambda: page.sets() and page.sets()[-1][0]["title"] == "Pune"), page.sets())
    check("open: on the screen at once", h.panel("text", {"title": "serene", "text": "calm"}) is True and until(lambda: len(page.sets()[-1]) == 2))
    check("by voice", h.obey(("close", "")) == "Closed." and until(lambda: len(page.sets()[-1]) == 1) and h.obey(("close", "chrome")) is None)
    h.to_card(); time.sleep(.3); check("in the corner, 'close that' isn't about a panel", h.obey(("close", "")) is None)
    h.open_full(); time.sleep(.3)

    from skills import visuals as V
    V._visuals_dir = lambda d=Path(tempfile.mkdtemp()): d
    H.current, was_cur = h, H.current
    own = []
    V._take_window = lambda *a, **k: own.append(a) or types.SimpleNamespace(events=types.SimpleNamespace(closed=[]), evaluate_js=lambda _j: json.dumps({"id": None, "ready": "complete", "errors": [], "content": 1}))
    path = V.save_page("route-a-b", "<h1>Hello</h1>", "A to B")
    pid = V._page_id(path)
    page.answer = lambda _s: json.dumps({"id": pid, "ready": "complete", "errors": ["map broke"], "content": 9})
    errors = V.present("route-a-b", path, "A to B", kind="route")
    check("a route opens inside, and its faults are still told", errors == ["map broke"] and not own and page.sets()[-1][-1]["kind"] == "route" and pid in page.sets()[-1][-1]["src"], (errors, own))
    V.run_js("route-a-b", "jvRoute.setStatus('2 of 3')")
    check("its live updates reach the panel", any("hud.cards.tell(\"route-a-b\"" in x and "jvRoute.setStatus" in x for x in page.js), page.js[-1])
    old = V.save_page("old", "<h1>Old</h1>", "Old"); old.write_text(old.read_text(encoding="utf-8").replace("if(parent!==window)", "if(false)"), encoding="utf-8")
    page.answer = lambda _s: json.dumps({"id": "", "ready": "complete", "errors": [], "content": 1})
    t0 = time.monotonic(); V.INSIDE_WAIT = 3; V.present("old", old, "Old")
    check("a page saved before it could report: inside, no waiting for word from it", not own and time.monotonic() - t0 < 1.5 and until(lambda: page.sets()[-1][-1]["key"] == "old"), own)
    tiles = """street: "https://tile.openstreetmap.org/{z}/{x}/{y}.png", t: 'https://{s}.tile.opentopomap.org/{z}/{x}/{y}.png', d: "https://{s}.basemaps.cartocdn.com/dark_all/{z}/{x}/{y}{r}.png",
        l: "https://cartodb-basemaps-a.global.ssl.fastly.net/light_all/{z}/{x}/{y}.png" "https://www.openstreetmap.org/copyright" """
    old.write_text(old.read_text(encoding="utf-8").replace("</body>", f"<script>{tiles}</script></body>"), encoding="utf-8")
    V.present("old", old, "Old"); now = old.read_text(encoding="utf-8")
    check("...and its maps are moved off the servers that refuse JARVIS", all(x not in now for x in ("tile.openstreetmap", "opentopomap", "cartocdn", "cartodb")) and all(
        f"services/{x}/MapServer/tile/{{z}}/{{y}}/{{x}}" in now for x in ("World_Street_Map", "World_Topo_Map", "Canvas/World_Dark_Gray_Base")) and "openstreetmap.org/copyright" in now, now[-900:])
    stamp = old.stat().st_mtime_ns; V.present("old", old, "Old"); check("...once", old.stat().st_mtime_ns == stamp)
    page.answer = lambda _s: json.dumps(None); V.INSIDE_WAIT = .5
    V.present("odd", V.save_page("odd", "<h1>Odd</h1>", "Odd"), "Odd")
    check("a page that won't run inside: in a window of its own, as before", len(own) == 1 and until(lambda: all(p["key"] != "odd" for p in page.sets()[-1])), own)
    h.to_card(); time.sleep(.3)
    V.present("route-a-b", path, "A to B", kind="route")
    check("only the small card on the screen: its own window, as before", len(own) == 2, own)
    H.current = was_cur; h.close()

    # what each tool hands over
    import datetime as dt
    from skills import briefing, data_science, google_services as G, imagery, web
    reg = Registry(Config(), Memory(Path(tempfile.mkdtemp()) / "t.db")); reg.load_all()
    if "google" not in reg.loaded:
        G.register(reg)
    seen = []
    reg.on_show = lambda kind, data, key, tool: seen.append(P.panel(kind, data)) or True

    def run(tool, **args):
        seen.clear()
        with reg.watching(tool):
            return reg.get(tool)["handler"](**args)

    day = dt.date.today()
    stamps = [f"{day + dt.timedelta(days=d)}T{h:02}:00" for d in (0, 1) for h in range(24)]
    asked_for = {}
    meteo = {"current": {"time": f"{day}T18:15", "temperature_2m": 24.4, "apparent_temperature": 25, "relative_humidity_2m": 40, "weather_code": 2, "wind_speed_10m": 8},
             "daily": {"temperature_2m_max": [29.6, 31], "temperature_2m_min": [17.2, 18], "sunrise": [f"{day}T07:03"] * 2, "sunset": [f"{day}T18:07"] * 2},
             "hourly": {"time": stamps, "temperature_2m": [float(i) for i in range(48)], "precipitation_probability": [None] + [5] * 47}}
    was = web._geocode, web.requests.get
    web._geocode = lambda _l: (18.5, 73.8, "Pune, Maharashtra, India")
    web.requests.get = lambda _u, params=None, **_k: asked_for.update(params) or types.SimpleNamespace(raise_for_status=lambda: None, json=lambda: meteo)
    out = run("get_weather", location="Pune")
    check("the weather, from this hour on, past midnight", seen and seen[0]["now"] == 24 and [h["at"] for h in seen[0]["hours"]][:7] == ["18:00", "19:00", "20:00", "21:00", "22:00", "23:00", "00:00"] and len(seen[0]["hours"]) == 12, seen)
    check("...and the words are what they were", out.startswith("Pune, Maharashtra, India: partly cloudy, now 24°C (feels like 25°C), humidity 40%, wind 8 km/h. Today's high 30°C, low 17°C, sunrise 07:03 AM"), out)
    web._geocode, web.requests.get = was

    was = G._events, G._messages, G._tasks
    G._events = lambda *a, **k: [{"title": "Review", "time": "Wednesday 30 December, 6 pm to 7 pm", "location": "Room 4", "reminder": "", "start": "", "end": ""}]
    G._messages = lambda *a, **k: [{"id": "1", "from": "Rahul", "to": "x", "subject": "Lunch?", "snippet": "...", "sent_only": False}]
    G._tasks = lambda *a, **k: [{"title": "Pay rent", "done": False, "due": "2020-01-01"}, {"title": "Old", "done": True, "due": ""}]
    run("get_calendar_events"); check("meetings", seen and (seen[0]["title"], seen[0]["items"][0]["text"], seen[0]["items"][0]["note"]) == ("Calendar", "Review", "Room 4"), seen)
    run("get_emails"); check("emails", seen and (seen[0]["title"], seen[0]["items"][0]["text"], seen[0]["items"][0]["note"]) == ("Email", "Lunch?", "Rahul"), seen)
    run("list_tasks"); check("tasks: late and done ones marked", seen and [i["state"] for i in seen[0]["items"]] == ["late", "done"], seen)
    G._events, G._messages, G._tasks = was
    reg.memory.add_reminder("Call mother", time.time() + 3600)
    run("list_reminders"); check("reminders", seen and seen[0]["title"] == "Reminders" and seen[0]["items"][0]["text"] == "Call mother", seen)
    run("remember_person", name="Rahul", relation="brother", birthday="07-02", note="He likes chess.")
    check("a person's card", seen and (seen[0]["title"], seen[0]["about"]) == ("Rahul", "brother") and "He likes chess." in seen[0]["lines"] and "2 July" in " ".join(seen[0]["lines"]), seen)
    csv = Path(tempfile.mkdtemp()) / "s.csv"; csv.write_text("month,sales\nJan,3\nFeb,5\n")
    was_ok, data_science.path_is_allowed = data_science.path_is_allowed, lambda *a: (True, "")
    from skills import documents
    documents._media_dir = lambda d=Path(tempfile.mkdtemp()): d
    opened = []; was_show, data_science._show = data_science._show, lambda *a: opened.append(a) or True
    out = run("chart_data", path=str(csv), y="sales", x="month", kind="bar")
    check("a chart: in the panel, not in a viewer as well", seen and seen[0]["type"] == "bar" and seen[0]["series"][0]["values"] == [5, 3] and not opened and "shown on screen" in out, (out, seen, opened))
    reg.on_show = lambda *a: False
    run("chart_data", path=str(csv), y="sales", x="month"); check("...only the small card: the viewer, as before", len(opened) == 1)
    data_science._show, data_science.path_is_allowed = was_show, was_ok
    out = []
    reg.on_show = lambda kind, data, key, tool: out.append((kind, data)) or True
    was = briefing._gather, briefing.looks_failed
    briefing._gather = lambda sources, _s: ({"the weather": "Pune: 24°C.", "reminders": "6 pm Call mother"}, {})
    run("morning_briefing"); check("the briefing, in one panel", out and out[0][0] == "list" and [i["when"] for i in out[0][1]["items"]] == ["Weather", "Reminders"], out)
    briefing._gather = was[0]


if part(5):
    print("=== 5. the panels on the real page, in Edge ===")
    from edge import EDGE, SIZES, Browser, ascii_js
    from core import panels as P
    from core import window as W
    from skills import visuals as V

    SHOTS = os.environ.get("SHOTS")
    TMP = Path(tempfile.mkdtemp())
    V._visuals_dir = lambda: TMP
    from PIL import Image
    Image.new("RGB", (900, 500), "#205060").save(TMP / "p.png")
    hours = [{"at": f"{(18 + i) % 24:02}:00", "temp": 25 - i % 9, "rain": 0 if i < 6 else 45} for i in range(12)]
    LONG = "Compare the load cases of the brake caliper report with the ones in the new document and tell me which"
    route = V.save_page("route-a-b", "<div id='x' style='color:#fff'>Map</div><script>window.jvRoute={setStatus:function(s){document.getElementById('x').textContent=s}}</script>", "A to B")
    faulty = V.save_page("faulty", "<h1>x</h1><script>nothing.here()</script>", "Faulty")
    KINDS = {
        "weather": {"place": "Pune, Maharashtra, India", "now": 24, "feels": 25, "about": "partly cloudy", "min": 17, "max": 30, "humidity": 48, "wind": 9, "sunrise": "07:03 AM", "sunset": "06:07 PM", "hours": hours},
        "list": {"title": "Calendar", "items": [{"when": f"Wednesday 30 December, {i} pm to {i + 1} pm", "text": LONG if i == 2 else "Review of the solar tracker", "note": "Room 4", "state": ["", "late", "done"][i % 3]} for i in range(1, 11)]},
        "text": {"title": "serene", "text": "(Adjective) Calm, peaceful, unruffled.\n" * 30},
        "sources": {"title": LONG, "items": [{"title": LONG, "from": "example.com", "date": "2026-12-30", "note": LONG * 3, "url": f"https://example.com/{i}"} for i in range(6)]},
        "person": {"title": "Rahul", "about": "brother", "lines": ["Birthday 2 July", "He likes chess."]},
        "picture": {"title": "A workshop at night", "path": TMP / "p.png"},
        "route": {"title": "Pune to Nashik", "path": route, "id": V._page_id(route)},
        "page": {"title": "Faulty", "path": faulty, "id": V._page_id(faulty)},
        "chart": {"title": "Sales and returns by month", "type": "bar", "x": [f"{m} 2026" for m in "January February March April May June July August September October".split()],
                  "series": {"Sales": [31000, 28500, 40200, 39100, 45800, 47000, 43300, 49900, 52000, 51000], "Returns": [-1200, -900, -2100, -1700, -1900, -2600, -1500, -2200, -1800, -2000]}, "xlabel": "month", "ylabel": "rupees"},
        "chart2": {"title": "Temperature", "type": "line", "x": list(range(24)), "series": {"Pune": [17 + abs(12 - i) * -1 + 12 for i in range(24)], "Nashik": [14 + abs(12 - i) * -1 + 12 for i in range(24)], "Mumbai": [25.5] * 24}, "xlabel": "hour", "ylabel": "°C"},
        "chart3": {"title": "Load and stress", "type": "scatter", "x": [i * 1.7 for i in range(60)], "series": {"stress": [(i * 37 % 50) / 7 for i in range(60)]}},
    }

    def opened(*names, size=None):
        s = P.Shelf()
        for n in names:
            made = P.panel(n.rstrip("23"), KINDS[n]); assert made, n
            s.add(made, n)
        if size is not None:
            s._open[-1]["size"] = size
        return f"hud.cards.set({ascii_js(s.view())})"

    CHECK = r"""(() => { const bad=[], $=s=>[...document.querySelectorAll(s)], on=e=>e.offsetWidth>0&&e.offsetHeight>0, box=e=>e.getBoundingClientRect(), rem=parseFloat(getComputedStyle(document.documentElement).fontSize);
      const cards=$('#cards .glass').filter(on), tiles=[...cards,...$('#top,#left,#foot,#say,#you,#small,#alert').filter(on)];
      if(!cards.length) bad.push('no panel');
      tiles.forEach((e,i)=>{const r=box(e), n=e.id||e.dataset.k||e.querySelector('h2').textContent.slice(0,12); if(r.left<-1||r.top<-1||r.right>innerWidth+1||r.bottom>innerHeight+1) bad.push(n+' off screen');
        tiles.slice(0,i).forEach(o=>{const s=box(o); if(r.left<s.right-1&&s.left<r.right-1&&r.top<s.bottom-1&&s.top<r.bottom-1) bad.push(n+' over '+(o.id||o.querySelector('h2').textContent.slice(0,12)))})});
      cards.forEach(c=>{const i=c.querySelector('.in'), n=c.className.split(' ')[3], r=box(i); if(c.classList.contains('wide')&&(r.height<rem*7||r.width<rem*14)) bad.push(n+' too small '+Math.round(r.width/rem)+'x'+Math.round(r.height/rem));
        if(i.scrollHeight>i.clientHeight+2&&(cards.length>1||c.classList.contains('wide'))) bad.push(n+' cut off');
        if(i.scrollWidth>i.clientWidth+2) bad.push(n+' wider than its panel'); if(r.height<rem*2.5) bad.push(n+' squeezed');
        c.querySelectorAll('.hours div').forEach(d=>{if(d.scrollWidth>d.clientWidth+1) bad.push('an hour cut')});
        const t=[...c.querySelectorAll('.plot text:not(.unit)')].map(box); t.forEach((a,k)=>{const p=box(c.querySelector('.plot')); if(a.left<p.left-1||a.right>p.right+1||a.bottom>p.bottom+1||a.top<p.top-1) bad.push(n+' label outside'); t.slice(0,k).forEach(b=>{if(a.left<b.right-1&&b.left<a.right-1&&a.top<b.bottom-1&&b.top<a.bottom-1) bad.push(n+' labels overlap')})})});
      return JSON.stringify({n:cards.length,small:$('#small button').filter(on).length,bad:[...new Set(bad)],errors:__jv.errors})})()"""
    SAYS = {"state": "speaking", "who": "you", "you": "What's the weather like, and what is on my calendar tomorrow?", "reply": "Twenty-four degrees and dry until five, Sir. Your first meeting is the review at two, in room four."}
    PAGE = W.page().replace('data-effects="auto"', 'data-effects="light"')
    SETS = [("weather",), ("list",), ("text",), ("sources",), ("person",), ("picture",), ("route",), ("chart",), ("chart2",), ("chart3",), ("weather", "list"), ("weather", "person", "text"), ("list", "weather", "route"), ("text", "person", "weather", "chart2")]

    async def fits(sizes, port):
        async with Browser(PAGE, port) as b:
            await b.size(1280, 800); await b.open()
            if not SHOTS:
                await b.js("hud.hush(true)")        # the brain needn't draw for this: three times as quick
            for name, w, h, far, scale in sizes:
                bad = []
                await b.size(w, h, scale)
                await b.js(f"hud.arrange({{far:{'true' if far else 'false'},zoom:1}}); hud.update({ascii_js(SAYS)}, null); 1")
                if name == "card":
                    await b.js(opened("weather"))
                    check("the small card shows no panel", await b.js("document.querySelector('#cards').offsetWidth === 0"))
                    continue
                for work in (False, True):
                    await b.js(f"hud.work({'true' if work else 'false'}); 1")
                    for names in SETS if not work else SETS[-3:]:
                        for size in ((None, 2) if names[-1] in ("route", "chart") and len(names) == 1 else (None,)):
                            await b.js("hud.cards.set([])"); await b.js(opened(*names, size=size))
                            got = json.loads(await b.js(f"new Promise(r=>requestAnimationFrame(()=>requestAnimationFrame(()=>{{document.getAnimations().forEach(a=>{{try{{a.finish()}}catch(e){{}}}});r({CHECK})}})))"))
                            bad += [f"{'+'.join(names)}{' whole' if size else ''}{' with work' if work else ''}: {x}" for x in got["bad"] + got["errors"]]
                            if got["n"] + got["small"] != len(names):
                                bad.append(f"{names}: {got['n']} and {got['small']}")
                            if SHOTS and names in (("weather", "person", "text"), ("list", "weather", "route"), ("chart",), ("chart2",)) and name in ("laptop", "tv", "phone-shaped", "full hd"):
                                await asyncio.sleep(.7); await b.shot(Path(SHOTS) / f"cards-{name}-{'-'.join(names)}-{size or 0}-{int(work)}.png")
                check(f"panels on {name}, {w} x {h}", not bad, "; ".join(dict.fromkeys(bad))[:600])

    async def behaves(port):
        async with Browser(PAGE, port) as b:
            await b.size(1920, 1080); await b.open()
            await b.js("window.calls=[]; window.pywebview={api:new Proxy({}, {get:(_,n)=>(...a)=>{calls.push([n,...a]);return Promise.resolve(null)}})}; hud.arrange({far:false,zoom:1}); 1")
            await b.js(opened("person", "weather", "list", "text")); await asyncio.sleep(.3)
            got = json.loads(await b.js(CHECK))
            check("four answers: never more than three whole, the oldest small", got["n"] <= 3 and got["n"] + got["small"] == 4 and got["small"] >= 1 and (await b.js("document.querySelector('#small button').textContent")) == "Rahul", got)
            await b.js("document.querySelector('#small button').click(); 1")
            check("a small one, pressed: asks for its place back", json.loads(await b.js("JSON.stringify(calls.at(-1))")) == ["panel_do", "person", "front"], await b.js("JSON.stringify(calls)"))
            made = P.panel("sources", {"title": "<img src=x onerror=alert(1)>", "items": [{"title": "<script>window.hit=1</script>", "url": "javascript:window.hit=1", "note": "<b>x</b>"}, {"title": "ok", "url": "https://example.com/x"}]})
            s = P.Shelf(); s.add(made); s.add(P.panel("text", {"title": "t", "text": "<script>window.hit=1</script>"}))
            await b.js(f"hud.cards.set({ascii_js(s.view())})")
            check("<script> in it is shown as text, and never run", await b.js("!window.hit && !document.querySelector('#cards img, #cards script') && document.querySelector('.prose').textContent.includes('<script>') && document.querySelector('.rows b').textContent.startsWith('<script>')"))
            await b.js("[...document.querySelectorAll('.rows button')].find(e=>e.textContent=='ok').click(); 1")
            check("a source opens by its address", json.loads(await b.js("JSON.stringify(calls.at(-1))")) == ["open_link", "https://example.com/x"])
            await b.js(opened("route")); await b.js("hud.cards.tell('route', \"jvRoute.setStatus('2 of 3 stretches loaded'); __jv.errors.push(document.getElementById('x').textContent)\"); 1")
            for _ in range(200):
                got = json.loads(await b.js("JSON.stringify(hud.cards.page('route'))")) or {}
                if got.get("errors"):
                    break
                await asyncio.sleep(.1)
            check("a route inside: says it runs, and its updates arrive, even early ones", got.get("id") == V._page_id(route) and got.get("ready") == "complete" and got.get("errors") == ["2 of 3 stretches loaded"], got)
            await b.js(opened("page"))
            for _ in range(200):
                got = json.loads(await b.js("JSON.stringify(hud.cards.page('page'))")) or {}
                if got:
                    break
                await asyncio.sleep(.1)
            check("a page with a fault says so", "nothing is not defined" in " ".join(got.get("errors", [])), got)
            await b.js("window.postMessage({jv:{id:'faked',errors:[]}}, '*'); 1"); await asyncio.sleep(.2)
            check("nobody else can speak for it", json.loads(await b.js("JSON.stringify(hud.cards.page('page'))"))["id"] != "faked")
            await b.js(opened("chart2")); await asyncio.sleep(.2)
            tip = await b.js("(()=>{const p=document.querySelector('.plot'),r=p.getBoundingClientRect();p.onpointermove({clientX:r.left+r.width/2});return document.querySelector('.tip').textContent})()")
            check("pointing at a chart: the numbers there", "Pune" in tip and "Mumbai 25.5" in tip, tip)
            check("...and all of them for a screen reader", await b.js("document.querySelectorAll('.unseen tr').length") == 25)
            await b.js("hud.cards.set([]); 1"); await asyncio.sleep(.5)
            check("all closed: gone, and the brain has its room back", await b.js("!document.querySelector('.glass') && !document.body.classList.contains('withcards')"))
            validator = os.environ.get("PALETTE")       # dataviz's validate_palette.js, when there is one
            if validator:
                code = Path(validator).read_text(encoding="utf-8").replace("export ", "")
                code = code[:code.index("async function runCli") if "async function runCli" in code else code.index("function runCli")]
                print(await b.js(f"(()=>{{{code};return JSON.stringify([validate({json.dumps(['#338ced','#e76624','#00a888','#d28e05','#e24d8b','#0aac23'])},{{mode:'dark',surface:'#061a24'}})])}})()"))
            check("no page errors", await b.js("JSON.stringify(__jv.errors)") == "[]", await b.js("JSON.stringify(__jv.errors)"))

    if EDGE:
        async def everything():
            for got in await asyncio.gather(*(asyncio.wait_for(job, 100) for job in (fits(SIZES[::2], 9371), fits(SIZES[1::2], 9372), behaves(9373))), return_exceptions=True):
                if isinstance(got, BaseException):
                    check("the browser part ran to its end", False, repr(got))
        asyncio.run(everything())
    else:
        print("  (no Edge here: left out)")


if part(6):
    print("=== 6. the home view: only what's known ===")
    from core import home, window
    from core.cache import Cache, Store

    TMP = Path(tempfile.mkdtemp())
    clock = [time.time()]
    mem = Memory(TMP / "h.db")
    cache = Cache(Config(), Store(TMP / "c.db")); cache.clock = lambda: clock[0]
    reg = Registry(Config(), mem)
    look = {"weather": 0, "calendar": 0}
    MEETINGS = [{"when": "Wednesday 30 December, 2 pm to 3 pm", "text": "Review", "note": "Room 4"}]

    def weather(location=""):
        look["weather"] += 1
        reg.show("weather", {"place": "Pune, India", "now": 24.3, "min": 17, "max": 30, "about": "partly cloudy"})
        return "Pune: 24 degrees."

    def calendar(days_ahead=1, query=""):
        look["calendar"] += 1
        if MEETINGS is None:
            return "Google isn't signed in yet. In a terminal: python jarvis.py --google-signin"
        if not MEETINGS:
            return "Nothing on the calendar for the next 1 day(s)."
        reg.show("list", {"title": "Calendar", "items": MEETINGS})
        return "2 pm: Review"

    home.battery = lambda: None
    see = lambda **k: home.view(cache, reg, mem, **k)
    check("nothing known: nothing at all", see() == {}, see())
    reg.add("get_weather", "w", {}, weather); reg.add("get_calendar_events", "c", {}, calendar)
    check("it never looks anything up itself", see() == {} and look == {"weather": 0, "calendar": 0})
    cache.refresh_once(reg)
    got = see()
    check("the weather, as it was looked up in the background", got.get("weather", {}).get("now") == 24 and got["weather"]["title"] == "Pune", got)
    check("...and what's in the calendar", got.get("today") == [{"when": MEETINGS[0]["when"], "text": "Review", "note": "Room 4", "state": ""}], got)
    clock[0] += 3600
    check("an old reading isn't shown", see() == {}, see())
    MEETINGS = []; cache.refresh_once(reg)
    check("a free day is known too", see().get("today") == [], see())
    before = dict(look); cache.refresh_once(reg)
    check("...and isn't looked up again for it", look == before, look)
    clock[0] += 3600; MEETINGS = None; cache.refresh_once(reg)
    check("not signed in: no calendar", "today" not in see() and "weather" in see(), see())
    reg2 = Registry(Config(), mem); reg2.add("get_weather", "w", {}, weather); reg, was = reg2, reg
    check("after a restart the words are known, the numbers not: not shown", "weather" not in see())
    cache.refresh_once(reg, first=True)
    check("...so the first look fetches them", see().get("weather", {}).get("now") == 24, see())
    n = look["weather"]; cache.refresh_once(reg)
    check("...and only the first", look["weather"] == n)

    with reg.watching("get_weather", "k"):
        reg.show("weather", {"place": "Pune", "now": 20})
    with reg.watching("get_weather", "k", quiet=True):
        check("while it's looked up again, the last one stays", len(reg.kept("k")) == 1)
    check("...and goes when there's none any more", reg.kept("k") == [])

    for i, words in enumerate(["What's the weather like?", "Yes.", "Open Spotify", "open spotify", "Plan a route to Nashik", "How big is the moon?"]):
        mem.log_turn("user", words); mem.log_turn("assistant", "Done, Sir.")
    check("the last three things asked, the newest first, no yes and no repeats", see().get("asked") == ["How big is the moon?", "Plan a route to Nashik", "open spotify"], see().get("asked"))
    mem.add_reminder("Call mother", time.time() + 3600); mem.add_reminder("Old one", time.time() - 60); mem.add_reminder("Next year", time.time() + 400 * 86400)
    check("reminders of the next week", [r["text"] for r in see().get("reminders", [])] == ["Old one", "Call mother"], see().get("reminders"))
    home.battery = lambda: {"percent": 81, "plugged": True}
    check("the battery", see()["battery"] == {"percent": 81, "plugged": True})
    check("with a guest: only the weather and the battery", set(see(private=False)) == {"weather", "battery"}, see(private=False))

    from core.hud import Hud
    asked = []

    class Page:
        def __init__(self):
            self.sent = []
            self.events = types.SimpleNamespace(loaded=types.SimpleNamespace(wait=lambda _s: True), closed=[])
        def run_js(self, script):
            self.sent.append(script)
        def evaluate_js(self, script):
            return "null"
    page = Page()
    hud = Hud(enabled=True, window_factory=lambda **k: page, home=lambda private: asked.append(private) or ({"weather": {"now": 24}, "asked": ["x"]} if private else {"weather": {"now": 24}}))
    hud.start(); hud.idle(); until(lambda: hud.opened.is_set()); time.sleep(.3)
    check("the small card asks for none of it", not asked and not hud.view().get("home"), asked)
    hud.open_full()
    check("opened up: it's there at once", until(lambda: (hud.view().get("home") or {}).get("asked") == ["x"], 1), hud.view())
    hud.guest()
    check("somebody else talks: private things go at once", hud.view()["home"] == {"weather": {"now": 24}}, hud.view()["home"])
    hud.words(False); asked.clear()
    check("'hide my words' hides them as well", until(lambda: asked and asked[-1] is False, 3), asked)
    hud.close()

    cache.forget_tool("get_calendar_events")
    check("a changed calendar is read again soon", cache.look_now.is_set())
    check("it's packed into the page", "hud.home" in window.page())


if part(7):
    print("=== 7. the home view on the real page, in Edge ===")
    from edge import EDGE, SIZES, Browser, ascii_js
    from core import window as W

    SHOTS = os.environ.get("SHOTS")
    LONG = "Compare the load cases of the brake caliper report with the ones in the new document and tell me which is right"
    FULL = {"weather": {"title": "Pune", "now": 24, "min": 17, "max": 30, "about": "partly cloudy", "hours": []},
            "today": [{"when": f"Wednesday 30 December, {i} pm to {i + 1} pm", "text": LONG if i == 2 else "Review of the solar tracker", "note": "Room 4", "state": ""} for i in range(1, 7)],
            "reminders": [{"when": "Wed 30 Dec, 18:00", "text": "Call mother"}, {"when": "Thu 31 Dec, 09:00", "text": LONG}],
            "asked": [LONG, "How big is the moon?", "Open Spotify"], "battery": {"percent": 81, "plugged": False}}
    CHECK = r"""(() => { const bad=[], $=s=>[...document.querySelectorAll(s)], on=e=>e.offsetWidth>0&&e.offsetHeight>0, box=e=>e.getBoundingClientRect(), rem=parseFloat(getComputedStyle(document.documentElement).fontSize);
      const parts=$('#home,#recent').filter(on), tiles=[...parts,...$('#top,#foot,#say,#you,#left,#right,#cards .glass').filter(on)];
      tiles.forEach((e,i)=>{const r=box(e), n=e.id||'panel'; if(r.left<-1||r.top<-1||r.right>innerWidth+1||r.bottom>innerHeight+1) bad.push(n+' off screen');
        tiles.slice(0,i).forEach(o=>{const s=box(o); if(r.left<s.right-1&&s.left<r.right-1&&r.top<s.bottom-1&&s.top<r.bottom-1) bad.push(n+' over '+(o.id||'panel'))})});
      parts.forEach(p=>{if(p.scrollHeight>p.clientHeight+2) bad.push(p.id+' cut off'); if(p.scrollWidth>p.clientWidth+2) bad.push(p.id+' too wide'); if(!p.textContent.trim()) bad.push(p.id+' empty');
        p.querySelectorAll('section').forEach(s=>{if(on(s)&&s.querySelector('h2')&&!s.querySelector('li:not([hidden]),p')) bad.push('a heading alone')})});
      const mid=box(document.querySelector('#mid')); if(parts.length&&mid.width<rem*17) bad.push('no room for the brain '+Math.round(mid.width/rem));
      return JSON.stringify({parts:parts.map(p=>p.id),text:parts.map(p=>p.innerText).join('\n'),bad:[...new Set(bad)],errors:__jv.errors})})()"""
    PAGE = W.page().replace('data-effects="auto"', 'data-effects="light"')
    VIEW = {"state": "idle", "you": "What's the weather like?", "reply": "Twenty-four degrees and dry until five, Sir."}
    CARD = [{"key": "a", "pinned": False, "size": 0, "kind": "text", "title": "serene", "text": "Calm, peaceful."}]

    async def fits(sizes, port, more):
        async with Browser(PAGE, port) as b:
            await b.size(1280, 800); await b.open()
            if not SHOTS:
                await b.js("hud.hush(true)")
            async def put(home, cards=(), work=False):
                await b.js(f"hud.work({'true' if work else 'false'}); hud.cards.set({ascii_js(list(cards))}); hud.update({ascii_js({**VIEW, 'home': home})}, null); 1")
                return json.loads(await b.js(f"new Promise(r=>requestAnimationFrame(()=>requestAnimationFrame(()=>{{document.getAnimations().forEach(a=>{{try{{a.finish()}}catch(e){{}}}});r({CHECK})}})))"))
            for name, w, h, far, scale in sizes:
                await b.size(w, h, scale); await b.js(f"hud.arrange({{far:{'true' if far else 'false'},zoom:1}}); 1")
                got = await put(FULL)
                if name == "card":
                    check("the small card shows none of it", got["parts"] == [], got); continue
                check(f"home on {name}, {w} x {h}", "home" in got["parts"] and "24°" in got["text"] and not got["bad"] + got["errors"], got)
                if SHOTS:
                    await asyncio.sleep(1.2); await b.shot(Path(SHOTS) / f"home-{name}.png")
                got = await put(FULL, CARD)
                check(f"...with an answer beside it on {name}", not got["bad"] + got["errors"], got)
            if more:
                await b.size(1920, 1080); await b.js("hud.arrange({far:false,zoom:1}); 1")
                got = await put({})
                check("nothing known: only the brain and the clock", got["parts"] == [] and await b.js("!document.body.classList.contains('athome') && document.querySelector('#time').textContent.length === 5"), got)
                got = await put({"weather": FULL["weather"], "battery": FULL["battery"]})
                check("no calendar known: no box for it", "Coming up" not in got["text"] and "24°" in got["text"] and "81%" in got["text"], got)
                got = await put({"today": []})
                check("a free day says so", "Nothing in the calendar" in got["text"] and got["parts"] == ["home"], got)
                got = await put(FULL, work=True)
                check("a build running: its steps, not this", got["parts"] == [], got)
                got = await put({**FULL, "asked": ["<img src=x onerror=window.hit=1>"]})
                check("<script> in it is only text", "<img" in got["text"] and not await b.js("!!window.hit"), got["text"])
                got = await put(None)
                check("gone: gone", got["parts"] == [], got)

    if EDGE:
        async def everything():
            for got in await asyncio.gather(*(asyncio.wait_for(job, 90) for job in (fits(SIZES[::2], 9381, True), fits(SIZES[1::2], 9382, False))), return_exceptions=True):
                if isinstance(got, BaseException):
                    check("the browser part ran to its end", False, repr(got))
        asyncio.run(everything())
    else:
        print("  (no Edge here: left out)")


if part(8):
    print("=== 8. sounds and themes: what they do, what you can say ===")
    import numpy as np

    from core import echo, sounds, voice_fx, window
    from core.voice_out import Speaker

    TMP = Path(tempfile.mkdtemp())
    for name in sounds.NAMES:
        path = sounds.path(name, TMP)
        x = voice_fx.decode(path, 16000)
        check(f"'{name}': under 0.2 s and quiet", len(x) / 16000 < 0.2 and 0.02 < np.abs(x).max() <= 0.1, (len(x) / 16000, float(np.abs(x).max())))
        check("...starts and ends without a click", abs(x[0]) < 0.004 and np.abs(x[-40:]).max() < 0.004)
        w = np.abs(np.fft.rfft(x)); f = np.fft.rfftfreq(len(x), 1 / 16000)
        check("...above a voice's pitch, so never taken for one", w[f < 1300].max() < 0.05 * w.max())
        check("...made once", sounds.path(name, TMP) == path and path.stat().st_mtime == path.stat().st_mtime)
    check("three different ones", len({sounds.path(n, TMP).read_bytes() for n in sounds.NAMES}) == 3)

    try:
        from core.voice_in import SileroStream
        silero = SileroStream()
    except Exception:
        silero = None
    rng = np.random.default_rng(4)
    for name in sounds.NAMES:
        x = voice_fx.decode(sounds.path(name, TMP), 16000)
        for level, gain in (("quiet", 0.1), ("full", 1.0)):
            n = 6 * 16000; heard = rng.normal(0, 10 ** (-55 / 20), n).astype("float32")
            for t in (2.0, 3.5):                # the speakers bend it a little on the way to the microphone
                a = int((t + .085) * 16000); heard[a:a + len(x)] += (np.tanh(6 * x * gain) / 6 * .5).astype("float32")
            best = 0.0
            if silero:
                silero.reset()
                best = max(silero(heard[i:i + 1024]) for i in range(0, n - 1024, 1024))
            events, now = [], [0.0]
            g = echo.EchoGuard(speech_prob=lambda b: best)
            g.learn_noise([rng.normal(0, 10 ** (-55 / 20), 16000).astype("float32")])
            g.on_duck, g.on_barge, g.on_check = lambda: events.append("duck"), lambda: events.append("barge"), lambda a: events.append("check")
            g.arm(); told = 0
            for i in range(n // 1024):
                at = 100 + (i + 1) * 1024 / 16000
                if told < 2 and at >= 100 + (2.0, 3.5)[told]:
                    g.clip_pending(100 + (2.0, 3.5)[told]); g.clip_started(x, 100 + (2.0, 3.5)[told], gain); told += 1
                g.feed(at, heard[i * 1024:(i + 1) * 1024])
            check(f"'{name}' at {level} volume: nobody is taken to be talking", not events and best < 0.35, (events, best))

    told = []
    class Mixer:
        def __init__(self): self.log = []
    sp = Speaker.__new__(Speaker)
    import threading
    sp._lock, sp.enabled, sp.sounds, sp.sounds_dir = threading.Lock(), True, True, TMP
    sp._ensure_mixer = lambda: True
    sp.is_speaking = threading.Event()
    sp.play_file = lambda f: told.append((f.name, sp.is_speaking.is_set()))
    sp.chime("done")
    check("a sound goes the voice's way, so the echo guard is told", told == [("done.wav", False)], told)
    with sp._lock:
        t0 = time.perf_counter(); sp.chime("alert")
        check("the voice is talking: no sound, and no wait", len(told) == 1 and time.perf_counter() - t0 < .05)
    sp.sounds = False; sp.chime("done"); check("switched off: nothing", len(told) == 1)
    sp.sounds = True; sp.play_file = lambda f: 1 / 0; sp.chime("done")
    check("a sound that fails costs nothing, and lets go", not sp._lock.locked())

    for text, want in {"No sounds, please.": ("sounds", "off"), "Turn off the sounds": ("sounds", "off"), "Jarvis, turn the sounds back on.": ("sounds", "on"), "Sounds on": ("sounds", "on"), "Stop making those sounds": ("sounds", "off"),
                       "Change to the red theme": ("theme", "red"), "Switch to the calm theme, please.": ("theme", "calm"), "red and gold theme": ("theme", "red"), "Use the Iron Man colours": ("theme", "red"), "Go back to the blue theme": ("theme", "cyan"), "Change the theme to calm": ("theme", "calm"), "Normal colours, please": ("theme", "cyan"),
                       "Turn off the sound": None, "That sounds good": None, "What's a good theme for a party?": None, "Change to the red bus": None, "Make a page with a red theme": None}.items():
        check(f"{text!r}: {want}", window.asked(text) == want, window.asked(text))

    from core.hud import Hud
    class Page:
        def __init__(self):
            self.sent = []
            self.events = types.SimpleNamespace(loaded=types.SimpleNamespace(wait=lambda _s: True), closed=[])
        def run_js(self, script): self.sent.append(script)
        def evaluate_js(self, script): return "null"
    page = Page(); hud = Hud(enabled=True, window_factory=lambda **k: page, theme="calm"); hud.start()
    check("the theme kept from last time", until(lambda: 'hud.theme("calm")' in page.sent), page.sent[:3])
    hud.wear("red"); check("another one, at once", until(lambda: 'hud.theme("red")' in page.sent), page.sent)
    hud.close()
    check("a theme that isn't one: the usual", Hud(enabled=False, theme="puce").theme == "cyan")

    import jarvis as jv
    mem = Memory(TMP / "j.db"); worn, said, played = [], [], []
    def made():
        j = jv.Jarvis.__new__(jv.Jarvis)
        j.cfg, j.memory, j.room, j.voice, j._pending_voice = Config(), mem, None, None, None
        j.registry = types.SimpleNamespace(loaded={"monitor"}); j.brain = types.SimpleNamespace(think=lambda *a, **k: said.append("MODEL") or "x")
        j.speaker = types.SimpleNamespace(sounds=True, chime=played.append); j.speech = None; j.learner = None; j.text_mode = False; j.ears = None
        j.hud = types.SimpleNamespace(wear=worn.append, obey=lambda o: None); j.say = lambda t, pin=False: said.append(t) or True
        return j
    jv.hud_module.current = None
    j = made(); j.handle("Change to the red theme."); j.handle("No sounds.")
    check("said, done, without the model", worn == ["red"] and j.speaker.sounds is False and "MODEL" not in said and len(said) == 2, (worn, said))
    check("...and kept for the next time", j._kept_look() == ("red", False), j._kept_look())
    j.handle("Sounds on."); check("on again", j.speaker.sounds is True and j._kept_look() == ("red", True))


if part(9):
    print("=== 9. themes, depth and fewer movements, in Edge ===")
    from edge import EDGE, Browser, ascii_js
    from core import window as W

    SHOTS = os.environ.get("SHOTS")
    PAGE = W.page().replace('data-effects="auto"', 'data-effects="light"')
    CARDS = [{"key": k, "pinned": False, "size": 0, "kind": "text", "title": k, "text": "Calm, peaceful."} for k in ("one", "two", "three")]
    HOME = {"weather": {"title": "Pune", "now": 24, "min": 17, "max": 30, "about": "partly cloudy"}, "today": [{"when": "2 pm", "text": "Review", "note": "Room 4"}], "battery": {"percent": 81, "plugged": False}}
    SAYS = {"state": "speaking", "you": "What's the weather like?", "who": "you", "reply": "Twenty-four degrees and dry until five, Sir.", "brain": {"state": "speak", "light": {"voice": 1, "weather": .4}, "into": "", "mood": None, "memories": 9, "battery": False}}

    # every colour words are written in, against the lightest thing that can be behind them
    CONTRAST = r"""(() => { const st=getComputedStyle(document.body), num=v=>{const c=document.createElement('canvas').getContext('2d',{willReadFrequently:true}); c.fillStyle=v; c.fillRect(0,0,1,1); return [...c.getImageData(0,0,1,1).data]}, v=n=>st.getPropertyValue(n).trim();
      const lum=c=>{const f=c.slice(0,3).map(x=>{x/=255;return x<=.04045?x/12.92:((x+.055)/1.055)**2.4});return .2126*f[0]+.7152*f[1]+.0722*f[2]}, ratio=(a,b)=>{const [x,y]=[lum(a),lum(b)].sort((p,q)=>q-p);return (x+.05)/(y+.05)};
      const over=(rgb,a,under)=>rgb.map((x,i)=>x*a+under[i]*(1-a)), glow=num(v('--glow')), deep=v('--deep').split(',').map(Number), panel=over(deep,.42,glow), out={};
      for(const t of ['--ink','--quiet','--soft','--cy']) { out[t+' on glass']=ratio(num(v(t)),panel); out[t+' on the ground']=ratio(num(v(t)),glow); }
      out['dark on amber']=ratio(num('#1d1000'),num(v('--amber'))); out['mark']=ratio(num('#01121a'),num(v('--cy')));
      return JSON.stringify(out)})()"""

    async def looks(port):
        async with Browser(PAGE, port) as b:
            await b.size(1920, 1080); await b.open()
            await b.js(f"hud.arrange({{far:false,zoom:1}}); hud.update({ascii_js(SAYS)}, .3); 1"); seen = {}
            for _ in range(80):
                if await b.js("!!hud.brain"): break
                await asyncio.sleep(.1)
            for theme in ("cyan", "red", "calm"):
                await b.js(f"hud.theme('{theme}'); 1"); await asyncio.sleep(2.2)
                got = json.loads(await b.js(CONTRAST)); low = {k: round(v, 2) for k, v in got.items() if v < 4.5}
                check(f"every word can be read, {theme}", not low, low)
                seen[theme] = json.loads(await b.js("JSON.stringify([getComputedStyle(document.body).getPropertyValue('--cy'), hud.brain.info().colour])"))
                if SHOTS:
                    await b.js(f"hud.update({ascii_js({**SAYS, 'home': HOME})}, .3); hud.cards.set({ascii_js(CARDS[:1])}); 1"); await asyncio.sleep(1); await b.shot(Path(SHOTS) / f"theme-{theme}.png"); await b.js("hud.cards.set([]); 1")
            check("three looks, the brain's light too", len({json.dumps(x) for x in seen.values()}) == 3 and len({x[0] for x in seen.values()}) == 3, seen)
            await b.js("hud.theme('puce'); 1"); check("one that isn't there changes nothing", await b.js("document.body.dataset.theme") == "calm")
            await b.js(f"hud.theme('cyan'); hud.cards.set({ascii_js(CARDS)}); 1"); await asyncio.sleep(.8)
            WHERE = "JSON.stringify([...document.querySelectorAll('#cards .glass')].sort((a,b)=>a.style.order-b.style.order).map(e=>{const r=e.getBoundingClientRect();return [r.left,r.top,r.width]}))"
            await b.js("dispatchEvent(new PointerEvent('pointermove',{clientX:960,clientY:540})); 1"); await asyncio.sleep(.7); a = json.loads(await b.js(WHERE))
            await b.js("dispatchEvent(new PointerEvent('pointermove',{clientX:0,clientY:0})); 1"); await asyncio.sleep(.7); z = json.loads(await b.js(WHERE))
            moved = [abs(p[0] - q[0]) for p, q in zip(a, z)]
            check("three distances: the newest answer moves the most, all of them a little", len(moved) == 3 and moved[0] > moved[1] > moved[2] > .5 and moved[0] < 16, moved)
            check("...and nothing is tilted or stretched", all(p[2] == q[2] for p, q in zip(a, z)) and await b.js("[...document.querySelectorAll('#cards *, #say, #home *')].every(e=>!/3d|rotate|skew/.test(getComputedStyle(e).transform))"))
            check("no page errors", await b.js("JSON.stringify(__jv.errors)") == "[]", await b.js("JSON.stringify(__jv.errors)"))

    async def still(port):
        async with Browser(PAGE, port) as b:
            await b.ask("Emulation.setEmulatedMedia", features=[{"name": "prefers-reduced-motion", "value": "reduce"}])
            await b.size(1280, 800); await b.open()
            await b.js(f"hud.arrange({{far:false,zoom:1}}); hud.update({ascii_js({**SAYS, 'state': 'starting', 'brain': {**SAYS['brain'], 'state': 'rest', 'light': {}}})}, null); 1")
            for _ in range(80):
                if await b.js("!!hud.brain"): break
                await asyncio.sleep(.1)
            check("fewer movements: no start-up film", await b.js("hud.brain.info().birth") == 1)
            await asyncio.sleep(1); info = json.loads(await b.js("JSON.stringify(hud.brain.info())"))
            check("...a brain that keeps still", info["sparks"] == {}, info["sparks"])
            await b.js(f"hud.cards.set({ascii_js(CARDS)}); 1"); await asyncio.sleep(.3)
            left = "document.querySelector('#cards .glass').getBoundingClientRect().left"
            a = await b.js(left); await b.js("dispatchEvent(new PointerEvent('pointermove',{clientX:0,clientY:0})); 1"); await asyncio.sleep(.4)
            check("...and panels that stay where they are", await b.js(left) == a)

    async def film(port):
        async with Browser(PAGE, port) as b:
            await b.size(1280, 800); await b.open()
            await b.js("hud.arrange({far:false,zoom:1}); hud.update({state:'starting',brain:{state:'rest',light:{},into:'',mood:null,memories:9,battery:false}}, null); 1")
            for _ in range(80):
                if await b.js("!!hud.brain"): break
                await asyncio.sleep(.05)
            t0 = time.time(); first = await b.js("hud.brain.info().birth")
            check("starting up: the web grows from the core", first < .5, first)
            await b.js("hud.update({state:'listening',brain:{state:'listen',light:{voice:1},into:'voice',mood:null,memories:9,battery:false}}, .2); 1")
            while time.time() - t0 < 4 and await b.js("hud.brain.info().birth") < 1:
                await asyncio.sleep(.05)
            check("...and is there as soon as JARVIS is", time.time() - t0 < 1.6, time.time() - t0)

    if EDGE:
        async def everything():
            for got in await asyncio.gather(*(asyncio.wait_for(job, 90) for job in (looks(9385), still(9386), film(9387))), return_exceptions=True):
                if isinstance(got, BaseException):
                    check("the browser part ran to its end", False, repr(got))
        asyncio.run(everything())
    else:
        print("  (no Edge here: left out)")


print()
print("ALL GREEN" if not FAILED else f"{len(FAILED)} FAILED: {FAILED}", flush=True)
os._exit(bool(FAILED))
