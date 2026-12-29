"""The one JARVIS window (29 Dec): where it goes, on which screen, and that the
page fits every screen. The page parts need Edge; no network, no model."""
import os
import sys
import threading
import time
import types
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
os.chdir(ROOT)
try:
    sys.stdout.reconfigure(encoding="utf-8")
except Exception:
    pass

FAILED = []


def check(name, ok, detail=""):
    print(f"  {'PASS' if ok else 'FAIL'}  {name}" + (f"   {detail}" if detail != "" and not ok else ""), flush=True)
    if not ok:
        FAILED.append(name)


print("=== 1. screens ===")
from core.window import Screen, card_place, edid_inches, far, pick_screen

laptop = Screen("eDP", (0, 0, 1920, 1200), (0, 0, 1920, 1128), 1.5, 14.0, True)
desk = Screen("DELL", (1920, 0, 4480, 1440), (1920, 0, 4480, 1400), 1.0, 27.0, False)
tv = Screen("TV", (1920, 0, 5760, 2160), (1920, 0, 5760, 2100), 2.0, 55.0, False)
beam = Screen("PROJ", (-1280, 0, 0, 800), (-1280, 0, 0, 760), 1.0, 0.0, False)
check("a laptop and a desk monitor are read from close by", not far(laptop) and not far(desk))
check("a TV is read from across the room", far(tv))
check("...and so is an external screen that doesn't say how big it is", far(beam))
check("the only screen, size unknown, isn't taken for a projector", not far(laptop._replace(inches=0.0)))
check("the card sits in its corner, clear of the taskbar",
      card_place(laptop, 460, 150, "bottom-right") == (1920 - 690 - 18, 1128 - 225 - 18, 690, 225),
      card_place(laptop, 460, 150, "bottom-right"))
check("...top left too, on a screen left of the first", card_place(beam, 460, 150, "top-left") == (-1268, 12, 460, 150))
check("a tiny screen still holds the whole card",
      (lambda r: r[0] >= 0 and r[2] <= 400)(card_place(laptop._replace(area=(0, 0, 400, 300), work=(0, 0, 400, 260), scale=1.0), 460, 150, "bottom-right")))
every = [laptop, desk, tv]
check("'the TV' is the biggest far screen", pick_screen(every, "TV") is tv and pick_screen([laptop, beam], "the projector") is beam)
check("'the other screen' is the one it isn't on", pick_screen([laptop, desk], "other", now=laptop) is desk)
check("'back to the laptop' is the first screen", pick_screen(every, "laptop", now=tv) is laptop)
check("no TV plugged in: none, not a guess", pick_screen([laptop, desk], "tv") is None and pick_screen([laptop], "other", now=laptop) is None)
edid = bytearray(128); edid[21], edid[22] = 121, 68
check("a screen's own size is read from its details", round(edid_inches(bytes(edid))) == 55 and edid_inches(b"") == 0.0)


import asyncio
import base64
import json
import subprocess
import tempfile

from core import window as W

print("=== 3. one window: the card, the whole screen, other screens ===")
import re

from core import hud as H

ONLY = set(sys.argv[1:])


class Hook(list):
    def __iadd__(self, fn):
        self.append(fn)
        return self


class Win:
    """A window that keeps the scripts it was sent and answers for its size."""

    def __init__(self, desk):
        self.desk, self.js, self.exposed, self.closed = desk, [], {}, False
        self.events = types.SimpleNamespace(loaded=threading.Event(), closed=Hook())
        self.events.loaded.set()

    def run_js(self, script):
        if self.closed:
            raise RuntimeError("closed")
        self.js.append((time.monotonic(), script))

    def evaluate_js(self, script):
        self.run_js(script)
        return self.desk.box[3] if "innerHeight" in script else "[]" if "errors" in script else None

    def expose(self, *fns):
        self.exposed.update({f.__name__: f for f in fns})

    def destroy(self):
        self.closed = True
        [f() for f in self.events.closed]

    def sent(self, word):
        return [s for _t, s in self.js if word in s]


class Desk:
    """The screens and the window on them, pretended."""

    def __init__(self, *screens):
        self.all, self.box, self.log, self.hidden, self.front = list(screens), (0, 0, 460, 150), [], False, 7

    def screens(self): return list(self.all)
    def layout(self): return tuple(s.area for s in self.all)
    def hwnd(self, window): return 99
    def rect(self, handle): return self.box
    def foreground(self): return self.front
    def give_back_focus(self, previous): self.log.append(("focus", previous))
    def corners(self, handle, on): self.log.append(("corners", on))
    def opacity(self, handle, share): self.log.append(("opacity", round(share, 2)))
    def activates(self, handle, on): self.log.append(("activates", on))
    def covered(self, handle, box): return self.hidden

    def place(self, handle, box, on_top):
        self.box = tuple(box)
        self.log.append(("place", tuple(box), on_top))

    def places(self):
        return [x[1:] for x in self.log if x[0] == "place"]


class Cfg(dict):
    def get(self, key, default=None): return dict.get(self, key, default)


def until(ok, seconds=4):
    end = time.time() + seconds
    while time.time() < end and not ok():
        time.sleep(0.01)
    return bool(ok())


def made(*screens, **kw):
    desk = Desk(*screens)
    win = Win(desk)
    kept = Path(tempfile.mkdtemp()) / "window.json"
    h = H.Hud(Cfg(kw.pop("cfg", {})), enabled=True, window_factory=lambda **_: win, desk=desk, keep=kept, **kw)
    h.start()
    h.opened.wait(5)
    return h, win, desk


CARD = card_place(laptop, 460, 150, "bottom-right")
FULL = (0, 0, 1920, 1128)
h, win, desk = made(laptop)
check("it opens as the card in its corner, on top, the keyboard given back", until(lambda: desk.places()) and desk.places()[-1] == (CARD, True)
      and ("focus", 7) in desk.log, desk.log)
h.idle("say 'Jarvis'"); until(lambda: ("opacity", 0.6) in desk.log)
desk.log.clear()
t = time.perf_counter(); h.open_full(); took = time.perf_counter() - t
check("asked to open up: the asking never waits", took < 0.005 and h.wanted == "full", took)
until(lambda: win.sent("hud.arrange") and ("opacity", 1) in desk.log)
check("...the whole screen but the taskbar, others may cover it, no keyboard taken", desk.places()[-1] == (FULL, False)
      and ("focus", 7) in desk.log and ("activates", True) in desk.log, desk.log)
fades = [x[1] for x in desk.log if x[0] == "opacity"]
at = next(i for i, x in enumerate(desk.log) if x[0] == "place")
check("...faded out before it moves, in after", ("opacity", 0) in desk.log[:at] and fades[-1] == 1, desk.log)
check("...standing by doesn't make it see-through", not h.view()["reply"] and fades[-1] == 1)
grow = json.loads(re.search(r"arrange\((\{.*\})\)", win.sent("hud.arrange")[-1]).group(1))
check("...and the ring grows out of the card's place", grow["far"] is False and 800 < grow["from"][0] < 1280 and grow["from"][1] > 550, grow)

desk.box = FULL; h.to_card(); until(lambda: desk.places()[-1][1])
check("back to the card: the same corner, on top again, see-through again", desk.places()[-1] == (CARD, True) and ("activates", False) in desk.log
      and until(lambda: desk.log[-1] == ("opacity", 0.6)), desk.log[-6:])
desk.box = (300, 200, 690, 225)                         # dragged somewhere else
h.open_full(); until(lambda: desk.box == FULL); h.to_card()
check("...or where it was dragged to", until(lambda: desk.box == (300, 200, 690, 225)), desk.box)

h.open_full(); until(lambda: desk.box == FULL); desk.hidden = True
check("another program in front of it: the card comes back by itself", until(lambda: desk.box == (300, 200, 690, 225)) and h.wanted == "card", desk.box)
desk.hidden = False
win.exposed["open_up"](); check("a click on the card opens it", until(lambda: desk.box == FULL))
win.exposed["to_corner"](); check("the corner button puts it back", until(lambda: desk.box[2] == 690))

print("  -- other screens")
check("no TV plugged in: says so, nothing moves", "no" in h.move("the TV").lower() and h.wanted == "card")
desk.all = [laptop, tv]
said = h.move("the TV")
check("'put it on the TV'", until(lambda: desk.box == (1920, 0, 3840, 2100)), (said, desk.box))
check("...read from the sofa: big text", '"far": true' in win.sent("hud.arrange")[-1], win.sent("hud.arrange")[-1])
h.bigger(1); until(lambda: '"zoom": 1.15' in win.sent("hud.arrange")[-1])
check("'bigger'", '"zoom": 1.15' in win.sent("hud.arrange")[-1], win.sent("hud.arrange")[-1])
h.move("back to the laptop")
check("'back to the laptop': the card, there", until(lambda: desk.box[0] < 1920 and desk.box[2] == 690), desk.box)
h.move("the TV"); until(lambda: desk.box[0] == 1920)
check("the TV keeps its own size, the next time too", until(lambda: '"zoom": 1.15' in win.sent("hud.arrange")[-1])
      and "1.15" in h.keep.read_text())
desk.all = [laptop]
check("the TV is unplugged: the card, on the laptop", until(lambda: desk.box[0] >= 0 and desk.box[0] + desk.box[2] <= 1920 and desk.box[2] < 1000, 6) and h.wanted == "card", desk.box)
desk.all = [laptop._replace(area=(0, 0, 1280, 800), work=(0, 0, 1280, 752), scale=1.0)]
check("the resolution changes: the card is back inside the screen", until(lambda: desk.box[0] + desk.box[2] <= 1280 and desk.box[1] + desk.box[3] <= 752, 6), desk.box)
h.words(False)
check("'hide my words'", until(lambda: '"hide": true' in win.sent("hud.arrange")[-1]), win.sent("hud.arrange")[-1])
h.words(True)
check("'show my words'", until(lambda: '"hide": false' in win.sent("hud.arrange")[-1]))
win.destroy(); h._thread.join(3)
check("closed by hand: everything still answers", not h._thread.is_alive() and h.open_full() is None and not h.alive)

print("  -- what it's sent")
levels = {"mic": 0.003}
h, win, desk = made(laptop, level=lambda: levels["mic"], voice_level=lambda: 0.5, speaking=lambda: levels.get("talk", False))
H.CALM_AFTER, was = 0.6, H.CALM_AFTER
h.listening(); time.sleep(1.4)
n = len(win.js); time.sleep(1.0); calm = len(win.js) - n
levels["mic"] = 0.05; time.sleep(0.12); quick = len(win.js) - n - calm
time.sleep(0.5); loud = len(win.js) - n - calm
check("a quiet room, listening on: hardly anything sent", calm <= 3, calm)
check("...and the first sound is shown at once", quick >= 1 and loud >= 6, (quick, loud))
H.CALM_AFTER = was
levels["talk"] = True; h.thinking(); time.sleep(0.6)
check("JARVIS's own voice moves the waves too", len([s for s in win.sent("hud.update") if s.endswith("0.5)")]) >= 4)
levels["talk"] = False
work = {"about": "Building the tea page", "now": "Writing index.html", "steps": ["done", "running"]}
h.close()
h, win, desk = made(laptop, work=lambda: work)
check("a build shows on the card: what it's doing, a mark for each step", until(lambda: win.sent('"Writing index.html"')) and '["done", "running"]' in win.sent("Writing")[-1])
n = len(win.js); time.sleep(1.3)
check("...sent once, not every second", len(win.js) == n)
h.failed("Google didn't answer. Say it again in a moment.")
check("something failed: red, and it says what", until(lambda: win.sent('"failed": true')) and "Google didn" in win.sent('"failed": true')[-1])
h.listening()
check("...until the next request", until(lambda: '"failed": false' in win.sent("hud.update")[-1]))
h.subtitle("word " * 200)
check("a long sentence goes whole", until(lambda: "word " * 150 in win.sent("hud.update")[-1]))

print("  -- still while Whisper works")
h.open_full(); until(lambda: desk.box == FULL); time.sleep(0.2)
t = time.perf_counter(); h.quiet(5); took = time.perf_counter() - t
until(lambda: win.sent("hush(true)")); n = len(win.js); h.subtitle("Later."); time.sleep(0.6)
check("open: it holds still at once, and nothing is sent", took < 0.005 and len(win.js) == n and h.still, win.js[n:])
h.quiet(0)
check("...then carries on, with what it missed", until(lambda: "Later." in win.sent("hud.update")[-1]) and win.sent("hush(false)") and not h.still)
h.quiet(0.3); until(lambda: h.still)
check("...by itself if nobody says so", until(lambda: len(win.sent("hush(false)")) == 2, 2))
h.close()

print("  -- without voice mode's card (text mode, the demo)")
h, win, desk = made(laptop, stay=False)
h.open_full(); until(lambda: desk.box == FULL); desk.hidden = True; time.sleep(1.2)
check("other programs may cover it: it stays", desk.box == FULL and h.alive)
win.exposed["to_corner"]()
check("its corner button closes it", until(lambda: win.closed and not h.alive))

print("  -- what you can say")
for words, order in {"Open up.": ("open", ""), "Jarvis, open up": ("open", ""), "show me what you're doing": ("open", ""), "Minimise.": ("card", ""), "minimize yourself": ("card", ""),
                     "go back to the corner": ("card", ""), "Put it on the TV.": ("move", "tv"), "put yourself on the projector": ("move", "projector"), "show this on the other screen": ("move", "other screen"),
                     "Back to the laptop.": ("move", "back to the laptop"), "make it bigger": ("bigger", ""), "a bit smaller": ("smaller", ""), "Hide my words": ("hide", ""), "show my words again please": ("show", ""),
                     "could you make the text bigger?": ("bigger", ""), "full screen": ("open", ""),
                     # 29 Dec, live: "Okay, make a full screen." reached the model, which pressed F11 in another program
                     "Okay, make a full screen.": ("open", ""), "Make it full screen.": ("open", ""), "make the screen full": ("open", ""), "Make this window full screen": ("open", ""),
                     "Open in full screen.": ("open", ""), "go to full screen mode": ("open", ""), "show it in full screen": ("open", ""), "Maximise.": ("open", ""), "maximize the window": ("open", ""),
                     "fill the screen": ("open", ""), "use the whole screen": ("open", ""), "Jarvis, I want you full screen": ("open", ""), "Make the screen big.": ("bigger", ""), "make the screen bigger": ("bigger", ""),
                     "Make it big.": ("bigger", ""), "make your window bigger": ("bigger", ""), "make it even bigger": ("bigger", ""), "increase the screen size": ("bigger", ""), "enlarge the window": ("bigger", ""),
                     "Exit full screen.": ("card", ""), "close the full screen": ("card", ""), "Make it small.": ("card", ""), "make the screen small again": ("card", "")}.items():
    check(f"'{words}'", W.asked(words, "jarvis") == order, W.asked(words, "jarvis"))
for words in ("open up chrome", "open the document", "put it on my calendar", "make the logo bigger", "show me the weather on the TV", "minimise the cost of the bracket", "go back", "show me what you're doing tomorrow",
              "is the TV on?", "hide the file", "put it on the desktop", "make it bigger and add a chart", "why is the other screen black?",
              "maximise the stiffness", "make a big screen for the shop", "make the full report", "increase the size of the font in the document", "play the video in full screen", "make the globe full screen", "make a small website"):
    check(f"'{words}' isn't about the window", W.asked(words, "jarvis") is None, W.asked(words, "jarvis"))


print("=== 4. the voice loop and the window ===")
import numpy as np

import jarvis as jv
from core.voice_out import Speaker
from skills import monitor

spk = Speaker.__new__(Speaker)
check("JARVIS's own voice, how loud now: nothing playing", spk.level() == 0.0)
rate = 16000
clip = np.concatenate([np.zeros(rate), 0.3 * np.sin(np.arange(rate) * 0.1)]).astype(np.float32)
t = time.perf_counter(); spk._shape_of(clip, t); took = time.perf_counter() - t
check("...a silent second, then a loud one", spk.level(t + 0.5) == 0.0 and spk.level(t + 1.5) > 0.8 and spk.level(t + 5) == 0.0, spk.level(t + 1.5))
check("...worked out in under 5 ms", took < 0.005, took)

said, thought, obeyed = [], [], []
j = jv.Jarvis.__new__(jv.Jarvis)
j.cfg = types.SimpleNamespace(assistant_name="Jarvis", get=lambda k, d=None: d, skill_enabled=lambda k: True, address=lambda: "Sir", address_as="Sir")
j.text_mode, j.speech, j.ears, j.voice, j.learner = False, None, None, None, None
j._pending_voice, j._correction = {"audio": None}, None
j.say = lambda text, pin=False: said.append((text, pin))
j.brain = types.SimpleNamespace(think=lambda text: thought.append(text) or "Fine.")
j._print_timing = lambda: None
real, monitor.obey = monitor.obey, lambda order: obeyed.append(order) or "On the TV."
check("'put it on the TV': done at once, the model never asked", j.handle("Put it on the TV.") == "continue"
      and obeyed == [("move", "tv")] and said == [("On the TV.", True)] and not thought and j._pending_voice is None, (obeyed, said, thought))
monitor.obey = lambda order: None
said.clear(); j._follow_voice = lambda text: None
j.handle("Make it bigger.")
check("...not about the window after all: the model gets it", thought == ["Make it bigger."] and said == [("Fine.", False)], (thought, said))
monitor.obey = real


print("=== 2. the page fits every screen ===")
EDGE = next((p for p in (r"C:\Program Files (x86)\Microsoft\Edge\Application\msedge.exe",
                         r"C:\Program Files\Microsoft\Edge\Application\msedge.exe") if os.path.exists(p)), None)
# every tile inside the screen, none over another, no line of text cut in half
FITS = """(() => { const B=document.body, bad=[], q=s=>document.querySelector(s), box=e=>e.getBoundingClientRect(), on=e=>e&&e.offsetWidth&&e.offsetHeight;
 const t=[...document.querySelectorAll(".tile")].filter(on), card=B.classList.contains("card");
 t.forEach((e,i)=>{ const r=box(e); if(r.left<-.5||r.top<-.5||r.right>innerWidth+.5||r.bottom>innerHeight+.5) bad.push(e.id+" off screen "+[r.left,r.top,r.right,r.bottom].map(Math.round));
  if(e.id!="mid"&&(e.scrollWidth>e.clientWidth+1||e.scrollHeight>e.clientHeight+1)) bad.push(e.id+" overflows "+[e.scrollWidth,e.clientWidth,e.scrollHeight,e.clientHeight]);
  t.slice(0,i).forEach(f=>{const s=box(f); if(r.left<s.right-.5&&s.left<r.right-.5&&r.top<s.bottom-.5&&s.top<r.bottom-.5) bad.push(e.id+" over "+f.id)}) });
 const M=box(q("#mid")), o=box(q("#orb")), y=[q("#you"),q("#say"),q("#now")].filter(on).map(box);
 y.forEach(r=>{ if(card? o.right>r.left+1 : o.bottom>r.top+1) bad.push("the core over the words"); if(r.bottom>innerHeight+.5||r.right>innerWidth+.5||r.top<-.5||r.top<M.top-.5) bad.push("words off their place") });
 if(o.left<-1||o.top<-1||o.right>innerWidth+1||(o.width<90&&!card)) bad.push("core "+Math.round(o.width)+" at "+Math.round(o.left)+","+Math.round(o.top));
 const a=q("#alert"); if(on(a)){ const r=box(a); if(r.left<-.5||r.right>innerWidth+.5||r.top<-.5) bad.push("alert off screen"); if(card) y.forEach(s=>{if(s.top<r.bottom-1)bad.push("alert over the words")}) }
 const L=q("#list"); if(on(L)){ const lb=box(L); [...L.children].filter(on).forEach(e=>{const b=box(e); if(b.bottom>lb.top+1&&b.top<lb.top-1.5) bad.push("step cut at the top: "+e.textContent.slice(0,30))});
  const now=L.querySelector(".running,.waiting"); if(now){const b=box(now); if(b.top<lb.top-1.5||b.bottom>lb.bottom+1.5) bad.push("the running step is out of sight")} if(lb.height<20) bad.push("no room for the steps") }
 if(on(a)&&!card){ const r=box(a); ["#time","#date","#doing","#top .l b","#corner"].map(q).filter(on).forEach(e=>{ const g=document.createRange(); g.selectNodeContents(e); const s=g.getBoundingClientRect(); if(r.left<s.right&&s.left<r.right&&r.top<s.bottom-1&&s.top<r.bottom-1) bad.push("the notice covers "+(e.id||"the name")) }) }
 const S=q("#say"); if(on(S)&&S.scrollHeight>S.clientHeight+2) bad.push("the words are cut off");
 document.querySelectorAll("#state,#left h2,#right h2,#clock,#file,#count,.push,#sums div").forEach(e=>{ if(on(e)&&e.textContent.trim()&&e.offsetHeight<parseFloat(getComputedStyle(e).lineHeight)*.95) bad.push("half a line: "+(e.id||e.tagName)) });
 for(const id of ["#ask","#words","#stop"]){const e=q(id); if(on(e)){const r=box(e); if(r.right>innerWidth||r.width<(id=="#words"?110:20)) bad.push(id+" squeezed to "+Math.round(r.width))}}
 const rem=parseFloat(getComputedStyle(document.documentElement).fontSize); if(B.classList.contains("far")&&rem<Math.min(innerWidth,innerHeight)*.0278) bad.push("too small to read from afar "+rem);
 return JSON.stringify({cls:B.className,rem,core:Math.round(o.width),errors:__jv.errors,bad}) })()"""
SIZES = [("card", 460, 150, 0, 1.5), ("laptop", 1280, 800, 0, 1.5), ("full hd", 1920, 1080, 0, 1), ("tv", 1280, 720, 1, 1.5),
         ("projector", 1024, 768, 1, 1), ("turned", 800, 1280, 0, 1), ("phone-shaped", 412, 860, 0, 1.5), ("half", 700, 760, 0, 1),
         ("small", 800, 500, 0, 1), ("wide", 2560, 1080, 0, .6), ("4k desk", 2560, 1440, 0, .6), ("old", 1024, 768, 0, 1),
         ("tv full hd", 1920, 1080, 1, 1), ("old projector", 800, 600, 1, 1)]
SHORT = {"state": "listening", "you": "", "reply": "Yes, Sir?"}
LONG = {"state": "speaking", "who": "unsure", "tool": "Searching our conversations", "alert": "The free web searches are nearly used up: 912 of 1,000 this month",
        "you": "Could you go through every report I have written about the brake caliper since October, compare the load cases with the ones in the new document, and tell me where the numbers no longer agree?",
        "reply": "I have been through eleven reports, Sir. Three of them use the old clamping force of thirty-five thousand newtons, and the October one also has the wrong disc diameter, so its stresses come out about nine percent too high. Shall I"}
HINDI = {"state": "speaking", "who": "you", "you": "मुझे कल की बैठक के बारे में बताओ और पुणे का मौसम भी देखो, और हाँ, ट्रेन का समय भी",
         "reply": "कल सुबह दस बजे आपकी बैठक है, सर, और उसके बाद पूरा दिन खाली है। पुणे में हल्की बारिश हो सकती है, इसलिए छाता साथ रखिए।"}
STATES = {"asking": {"state": "listening", "note": "yes or no?", "reply": "This will delete old-report.docx from your Desktop. Shall I go ahead? If so, say: yes, go ahead."},
          "failed": {"state": "idle", "failed": True, "alert": "Google didn't answer. Say it again in a moment.", "reply": "Something went wrong on my end. Try me again."}}
now = 1798540000.0
STEPS = [{"id": f"s{i}", "tool": t, "path": p, "status": "done", "started": now - 300 + i * 9, "ended": now - 293 + i * 9, "added": a, "removed": r, "note": n, "error": e}
         for i, (t, p, a, r, n, e) in enumerate([
             ("Read", "brief.md", 0, 0, "", ""), ("Glob", "", 0, 0, "**/*.css", ""), ("Write", "styles.css", 212, 0, "", ""),
             ("Bash", "", 0, 0, "python -m http.server 8000 --directory /a/very/long/path/that/does/not/fit/in/the/panel", "It stopped with code 1: the address is already in use by another program"),
             ("Edit", "a-component-with-a-remarkably-long-file-name.module.css", 14, 9, "", "")] * 5)]
STEPS[3]["status"] = "failed"
STEPS.append({"id": "last", "tool": "Write", "path": "index.html", "status": "running", "started": now - 20, "ended": None, "added": 0, "removed": 0, "note": "", "error": ""})
CODE = "".join(f"  <section id=\"part{i}\" class=\"panel wide\"><h1>Where is the sun at {i} o'clock?</h1></section>\n" for i in range(70))
BATCH = {"restart": True, "clock": now, "build": {"id": 7, "name": "Solar tracker page for the roof of the workshop, advanced build", "status": "running", "now": "Writing index.html", "started": now - 300, "ended": None, "tokens": 41200, "steerable": True},
         "steps": STEPS, "typed": {"step": "last", "text": CODE}, "which": [{"id": "live", "label": "What I'm doing"}, {"id": 7, "label": "Solar tracker page"}],
         "gauges": {k: {"share": .4, "text": t} for k, t in (("cpu", "100%"), ("ram", "61%"), ("disk", "118"), ("net", "0.4"))},
         "plan": ["13% of the 5-hour limit used", "17% of the weekly limit used"]}


class Browser:
    """The page in Edge, out of sight, at any size."""

    def __init__(self, html, port=9347):
        self.dir = Path(tempfile.mkdtemp(prefix="jarvis_window_"))
        (self.dir / "page.html").write_text(html, encoding="utf-8")
        self.port, self.n = port, 0

    async def __aenter__(self):
        import aiohttp
        self.proc = subprocess.Popen([EDGE, "--headless=new", f"--remote-debugging-port={self.port}", f"--user-data-dir={self.dir / 'edge'}",
                                      "--hide-scrollbars", "--ignore-gpu-blocklist", "--use-angle=d3d11", "--enable-gpu", "about:blank"],
                                     stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        self.http = aiohttp.ClientSession()
        for _ in range(100):
            try:
                tabs = await (await self.http.get(f"http://127.0.0.1:{self.port}/json")).json()
                break
            except Exception:
                await asyncio.sleep(0.1)
        self.ws = await self.http.ws_connect([t for t in tabs if t["type"] == "page"][0]["webSocketDebuggerUrl"], max_msg_size=0)
        return self

    async def __aexit__(self, *_):
        try:
            await asyncio.wait_for(self.ask("Browser.close"), 3)
        except Exception:
            pass
        await self.http.close()
        self.proc.kill()

    async def ask(self, method, **params):
        self.n += 1
        await self.ws.send_json({"id": self.n, "method": method, "params": params})
        while True:
            got = json.loads((await asyncio.wait_for(self.ws.receive(), 30)).data)
            if got.get("id") == self.n:
                return got.get("result") or got

    async def js(self, code):
        r = await self.ask("Runtime.evaluate", expression=code, awaitPromise=True)
        return r["result"].get("value", r.get("exceptionDetails"))

    async def size(self, w, h, scale=1.0):
        await self.ask("Emulation.setDeviceMetricsOverride", width=w, height=h, deviceScaleFactor=scale, mobile=False)

    async def open(self):
        await self.ask("Page.navigate", url=(self.dir / "page.html").as_uri())
        for _ in range(100):
            if await self.js("document.readyState==='complete' && !!window.jvMonitor"):
                return
            await asyncio.sleep(0.05)

    async def shot(self, path):
        Path(path).write_bytes(base64.b64decode((await self.ask("Page.captureScreenshot"))["data"]))


ascii_js = lambda v: json.dumps(v).replace("</", "<\\/")


PAGE = W.page().replace('data-effects="auto"', 'data-effects="light"')


async def fits(sizes, port, shots=None):
    async with Browser(PAGE, port) as b:
        await b.size(460, 150)
        await b.open()
        check("the card loads no 3D", await b.js("!window.THREE && document.querySelectorAll('script[type=\"text/later\"]').length") == len(W.LATER))
        for name, w, h, far, scale in sizes:
            bad, last = [], {}
            await b.size(w, h, scale)
            for work in (False, True):
                await b.js(f"hud.arrange({{far:{'true' if far else 'false'},zoom:1}}); " + (f"jvMonitor.update({ascii_js(BATCH)}); 1" if work else "hud.work(false); 1"))
                for said, view in {"short": SHORT, "long": LONG, "hindi": HINDI, **STATES}.items():
                    await b.js(f"hud.update({ascii_js(view)}, null)")
                    last = json.loads(await b.js(f"new Promise(r=>requestAnimationFrame(()=>requestAnimationFrame(()=>r({FITS}))))"))
                    bad += [f"{said}{' with work' if work else ''}: {x}" for x in last["bad"] + last["errors"]]
                    if view["reply"].split() != " ".join(json.loads(await b.js("JSON.stringify(hud.pieces())"))).split():
                        bad.append(f"{said}: some of the words are never shown")
                    if shots and (said == "long" or (said == "asking" and not work)):
                        await b.shot(Path(shots) / f"{name}-{said}-{int(work)}.png")
            check(f"{name}, {w} x {h}{' from afar' if far else ''}: {last.get('cls')}", not bad, "; ".join(dict.fromkeys(bad))[:420])


async def in_parts(port):
    async with Browser(PAGE, port) as b:
        await b.size(460, 150)
        await b.open()
        await b.js(f"hud.arrange({{far:false}}); hud.update({ascii_js(LONG)}, null)")
        first = await b.js("document.getElementById('say').textContent")
        started, seen = time.time(), {first}
        while time.time() - started < 20 and not first.endswith("Shall I"):
            await asyncio.sleep(0.1)
            first = await b.js("document.getElementById('say').textContent")
            seen.add(first)
        took = time.time() - started
        check("a sentence too long for the card is shown in parts, in step with the voice", len(seen) > 1 and 8 < took < 16, (len(seen), took))
        await b.js(f"hud.update({ascii_js(SHORT)}, null)")
        await asyncio.sleep(1.5)
        check("...and the next one replaces it", await b.js("document.getElementById('say').textContent") == "Yes, Sir?")


if ONLY and "2" not in ONLY:
    print("  (left out)")
elif EDGE:
    async def everything():                      # three browsers at once: a third of the wait
        shots = os.environ.get("SHOTS")
        await asyncio.gather(*(fits(SIZES[i::3], 9347 + i, shots) for i in range(3)), in_parts(9350))
    asyncio.run(everything())
else:
    print("  (no Edge here: the page's fit isn't checked)")

print()
print("ALL GREEN" if not FAILED else f"{len(FAILED)} FAILED: {FAILED}", flush=True)
os._exit(bool(FAILED))
