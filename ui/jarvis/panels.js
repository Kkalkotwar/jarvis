/* The work's panels in JARVIS's window (skills/monitor.py): steps, code, gauges, the
   box to change a build, and jvMonitor.update(batch), the one way anything about the
   work gets in. Every text goes in as text: a build's code can hold anything. */
(function () {
  "use strict";
  const $ = id => document.getElementById(id);
  const make = (tag, cls, text) => { const e = document.createElement(tag); if (cls) e.className = cls; if (text != null) e.textContent = text; return e; };
  const DOING = { Write: ["Writing", "Wrote"], Edit: ["Changing", "Changed"], Read: ["Reading", "Read"], Glob: ["Looking for files", "Looked for files"], Grep: ["Searching", "Searched"], Bash: ["Running a command", "Ran a command"], PowerShell: ["Running a command", "Ran a command"] };
  const TEXT_LINES = 4000;
  const steps = new Map(), order = [];
  let build = null, live = null, picked = null, shown = 0, wire = null;

  // the 3D core comes the first time the window is opened (shell.js); without it these do nothing
  const still = { clear() {}, step() {}, code() {}, file() {}, mark() {}, pick() {}, setBusy() {}, setPace() {}, where: () => null, level: "none", drawn: 0, cost: 0 };
  let holo = still, offset = 0;
  const clockNow = () => Date.now() / 1000 + offset;

  const span = s => { s = Math.max(0, Math.round(s)); const h = Math.floor(s / 3600), m = Math.floor(s / 60) % 60; return (h ? h + ":" + String(m).padStart(2, "0") : m) + ":" + String(s % 60).padStart(2, "0"); };
  const took = s => s < 1 ? "under 1 s" : s < 60 ? Math.round(s) + " s" : Math.floor(s / 60) + " min " + Math.round(s % 60) + " s";
  const count = n => Number(n || 0).toLocaleString("en-US");
  const isLive = () => !!build && build.id === "live";
  const brief = s => s < 10 ? s.toFixed(1) + " s" : took(s);
  const at = t => new Date(t * 1000).toLocaleTimeString("en-GB", { hour: "2-digit", minute: "2-digit" });
  const verb = s => { if (s.label) return s.label; const v = DOING[s.tool] || [s.tool, s.tool]; return v[s.status === "running" ? 0 : 1] + (s.path && !/files|command/.test(v[0]) ? " " + s.path : ""); };

  // ------------------------------------------------------------- the steps
  function row(s) {
    let li = s.row;
    if (!li) { li = s.row = make("li"); li.tabIndex = 0; li.onclick = () => pick(s.id); li.onkeydown = e => { if (e.key === "Enter") li.onclick(); };
      if (s.opens != null) { li.onclick = () => call("show_item", s.opens); li.title = "Show this build"; }
      const mates = s.root ? order.filter(x => x.row && x !== s && (x.root === s.root || x.id === s.root)) : [];
      if (mates.length) mates[mates.length - 1].row.after(li); else $("list").appendChild(li); }
    li.className = s.status + (picked === s.id ? " on" : "") + (s.label ? s.root ? " child" : " root" : "");
    li.textContent = "";
    li.append(make("i"), make("b", "", verb(s)));
    const lines = [s.added && "+" + count(s.added), s.removed && "−" + count(s.removed)].filter(Boolean).join(" ");
    li.append(make("em", "", s.label && !s.root ? at(s.started) : lines || (s.ended ? brief(s.ended - s.started) : "")));
    const more = s.error || (/\w/.test(s.note) && s.tool !== "Write" && (s.kind !== "model" || s.status === "failed") ? s.note : "");
    if (more) li.append(make("p", "", more));
    sift(s);
  }
  function sift(s) {
    const words = $("find").value.trim().toLowerCase(), only = $("only").value;
    const has = !words || [verb(s), s.note, s.error, s.text].join(" ").toLowerCase().includes(words);
    s.row.hidden = !(has && (!only || (only === "bad" ? s.status === "failed" || s.status === "stopped" : s.added || s.removed || s.tool === "Write" || s.tool === "Edit")));
  }
  const siftAll = () => order.forEach(sift);
  $("find").oninput = siftAll; $("only").onchange = siftAll;
  const follow = (el, change) => { const end = el.scrollHeight - el.scrollTop - el.clientHeight < 60; change(); if (end) { el.scrollTop = el.scrollHeight; if (el.id === "list") whole(); } };
  // the newest steps at the end, and the first one showing never sliced in half
  function whole() {
    const L = $("list"); L.style.paddingBottom = 0; if (L.scrollHeight <= L.clientHeight + 1) return;
    const end = L.scrollHeight - L.clientHeight, from = L.getBoundingClientRect().top - L.scrollTop, at = e => e.getBoundingClientRect().top - from;
    const li = [...L.children].find(e => e.offsetHeight && at(e) >= end - .5); if (!li) return;
    const top = Math.ceil(at(li)); L.style.paddingBottom = Math.max(0, top - end + 1) + "px"; L.scrollTop = top;
  }

  // between two steps it thinks, for minutes at times: say so, and for how long
  let pause = null, waiting = null;
  function thinking(p) {
    pause = p;
    if (!p) { if (waiting) waiting.remove(); waiting = null; return; }
    if (!waiting) { waiting = make("li", "waiting"); waiting.append(make("i"), make("b", "", steps.size ? "Working out the next change" : "Planning"), make("em"), make("p")); }
    follow($("list"), () => $("list").append(waiting)); tick();
  }
  function tick() {
    if (!pause) return;
    waiting.children[2].textContent = span(clockNow() - pause.since);
    waiting.children[3].textContent = pause.tokens ? count(pause.tokens) + " tokens of thought so far" : "";
  }
  const last = () => { if (waiting) $("list").append(waiting); };

  // -------------------------------------------------------------- the code
  function sheet(name, note) { $("file").textContent = name; $("count").textContent = note || ""; }
  function newFile(s, aside) {
    live = { step: s, lines: 1 };
    const sh = $("sheet"); sh.textContent = "";
    const g = make("pre"), t = make("pre"); g.id = "gutter"; g.textContent = "1"; t.id = "text"; sh.append(g, t);
    if (!aside) holo.code("", true);
  }
  function sofar(f) {                         // a build that carries on: the page before its first change
    const lines = f.text.split("\n"), sh = $("sheet"), g = make("pre"), t = make("pre"); sh.textContent = ""; live = null;
    g.id = "gutter"; t.id = "text"; g.textContent = lines.slice(0, TEXT_LINES).map((_, i) => i + 1).join("\n"); t.textContent = lines.slice(0, TEXT_LINES).join("\n");
    sh.append(g, t); sheet(f.path, count(lines.length) + " lines, before its changes"); holo.file(f.text);
  }
  function typed(s, text, aside) {           // aside: an edit being typed, not the whole file
    if (!live || live.step !== s) newFile(s, aside);
    const t = $("text"), g = $("gutter"), more = text.split("\n").length - 1;
    follow($("sheet"), () => {
      if (text.length < 4000) { const bit = make("span", "new", text); t.append(bit); setTimeout(() => bit.isConnected && bit.replaceWith(text), 1600); }
      else t.append(text);
      if (more) { let nums = ""; for (let i = 1; i <= more; i++) nums += "\n" + (live.lines + i); g.append(nums); live.lines += more; }
      while (t.childNodes.length > 400) t.normalize();
    });
    if (live.lines > TEXT_LINES * 1.5) trim(t, g);
    t.classList.toggle("typing", s.status === "running");
    sheet(s.path || "A new file", count(live.lines) + (live.lines === 1 ? " line" : " lines"));
    if (!aside) holo.code(text, false);
  }
  // on the drum: a bar for every twentieth of a second a step took, long for thinking, short for doing
  function worked(s) {
    const n = Math.max(1, Math.min(400, Math.round((s.ended - s.started) * 20))), full = s.kind === "model" ? 62 : s.kind === "stage" ? 44 : 24;
    let text = ""; for (let i = 0; i < n; i++) text += "x".repeat(full + (i * 37 + s.id * 11) % 34) + "\n";
    return text;
  }
  // JARVIS's own work: the picked request, else the latest, as bars over its time
  function flow() {
    const own = picked != null && steps.get(picked), roots = order.filter(s => !s.root && s.opens == null);
    const root = own ? own.root ? steps.get(own.root) : own : roots.filter(s => s.status === "running").pop() || roots[roots.length - 1];
    const sh = $("sheet"); sh.textContent = ""; live = null;
    if (!root) { sheet("Nothing yet"); return; }
    const end = root.ended || clockNow(), all = Math.max(0.05, end - root.started), box = make("div", "flow");
    const kids = order.filter(s => s.root === root.id);
    sheet(root.label, brief(all));
    if (root.note) box.append(make("p", "", root.note));
    kids.forEach(s => {
      const leg = make("div", "leg " + s.status), bar = make("div"), long = (s.ended || end) - s.started;
      bar.style.setProperty("--at", Math.max(0, Math.min(99, (s.started - root.started) / all * 100)) + "%"); bar.style.setProperty("--len", Math.max(0, Math.min(100, long / all * 100)) + "%");
      leg.append(make("b", "", s.label), make("span", "", brief(long)), bar); if (s.note) leg.append(make("small", "", s.note)); box.append(leg);
    });
    sh.append(box);
  }
  function trim(t, g) {                       // very long files: the panel keeps the newest lines
    t.textContent = t.textContent.split("\n").slice(-TEXT_LINES).join("\n");
    g.textContent = g.textContent.split("\n").slice(-TEXT_LINES).join("\n");
  }
  function diffRows(diff) {
    const box = make("div", "diff");
    diff.slice(0, 600).forEach(d => box.append(make("div", d[0] === "+" ? "add" : d[0] === "-" ? "cut" : "", (d[0] === "-" ? "−" : d[0]) + " " + d.slice(1))));
    return box;
  }
  function edited(s, change) {                // an edit: its lines, and where they are on the drum
    const sh = $("sheet"); sh.textContent = ""; sh.append(diffRows(change.diff)); sh.scrollTop = 0;
    live = null; sheet(s.path, "+" + count(s.added) + "  −" + count(s.removed));
    if (change.file) holo.file(change.file);
    (change.places || []).forEach(p => holo.mark(p.line, p.marks));
  }

  // ------------------------------------------------------------ one step's details
  async function pick(id) {
    const s = id != null ? steps.get(id) : null;
    const before = picked != null && steps.get(picked); picked = s ? id : null;
    if (before) row(before); if (s) { row(s); s.row.scrollIntoView({ block: "nearest" }); }
    holo.pick(picked);
    if (isLive()) { $("about").hidden = $("back").hidden = true; $("sheet").hidden = $("count").hidden = false; flow(); return; }
    $("about").hidden = !s; $("back").hidden = !s; $("sheet").hidden = !!s; $("count").hidden = !!s;
    if (!s) { if (live) sheet(live.step.path || "A new file", count(live.lines) + " lines"); else if ($("sheet").querySelector(".diff")) { const e = order.filter(x => x.tool === "Edit").pop(); if (e) sheet(e.path, ""); } return; }
    $("file").textContent = verb(s);
    const box = $("about"); box.textContent = "";
    const dl = make("dl"), fact = (k, v) => { if (v) dl.append(make("dt", "", k), make("dd", "", v)); };
    fact("Started", new Date(s.started * 1000).toLocaleTimeString("en-US", { hour: "numeric", minute: "2-digit", second: "2-digit" }));
    fact("Took", s.ended ? took(s.ended - s.started) : "Still going"); fact("File", s.path); fact("Looked for", /Glob|Grep/.test(s.tool) ? s.note : "");
    fact("Changed", s.added || s.removed ? count(s.added) + " lines added, " + count(s.removed) + " removed" : ""); fact("Problem", s.error);
    box.append(dl);
    const more = await call("step_details", build.id, id);
    if (picked !== id || !more) return;
    if (more.before) box.append(make("h3", "", "What it said first"), make("p", "", more.before));
    if (more.diff && more.diff.length) box.append(make("h3", "", "What changed"), diffRows(more.diff));
    else if (more.code) box.append(make("h3", "", "The file"), make("pre", "", more.code));
  }
  $("back").onclick = () => pick(null);

  // --------------------------------------------------------------- the foot
  function gauges(g) {
    document.querySelectorAll(".g").forEach(e => { const v = g[e.dataset.g]; if (!v) return; e.querySelector("s").style.width = Math.min(100, v.share * 100) + "%"; e.querySelector("b").textContent = v.text; });
  }
  const call = (name, ...args) => window.hud.call(name, ...args);     // the page's buttons: Python, through pywebview
  let answer = 0;                             // what came of a button: in the box, for a moment
  const say = text => { const w = $("words"), usual = "Type a change for this build, or just say it"; clearTimeout(answer); w.placeholder = text || usual; if (text) answer = setTimeout(() => { w.placeholder = usual; }, 6000); };
  $("ask").onsubmit = async e => {
    e.preventDefault(); const words = $("words").value.trim(); if (!words || !build) return;
    $("send").disabled = true; $("words").value = ""; say(await call("redirect_build", build.id, words)); tidy();
  };
  let sure = 0;
  $("stop").onclick = async () => {
    const b = $("stop");
    if (!sure) { b.textContent = "Yes, stop it"; b.classList.add("sure"); sure = setTimeout(() => { sure = 0; b.textContent = "Stop build"; b.classList.remove("sure"); }, 4000); return; }
    clearTimeout(sure); sure = 0; b.textContent = "Stop build"; b.classList.remove("sure"); say(await call("stop_build", build.id));
  };
  function tidy() { const on = !!build && build.status === "running" && build.steerable !== false; $("send").disabled = $("stop").disabled = $("words").disabled = !on; $("ask").hidden = !on; }
  function clock() {
    if (!build) return;
    if (!build.started) { $("clock").textContent = ""; wire = null; return; }
    const end = build.ended || clockNow();
    wire = wire || $("clock").appendChild(document.createTextNode("")) && $("clock").firstChild;
    wire.data = span(end - build.started);
  }
  let hushed = false;                         // JARVIS is working out what was said: nothing moves
  setInterval(() => { if (!hushed && build && !build.ended && build.started) { clock(); tick(); if (isLive() && build.status === "running") flow(); } }, 250);
  $("which").onchange = e => { call("show_item", e.target.value); e.target.blur(); };

  // ---------------------------------------------------------- what comes in
  function start(b) {
    steps.clear(); order.length = 0; thinking(null); $("list").textContent = ""; live = null; pick(null); holo.clear(); say("");
    const sh = $("sheet"); sh.textContent = ""; sheet(b.id === "live" ? "Nothing yet" : "No code yet"); sh.scrollTop = 0;
    $("only").options[1].hidden = b.id === "live"; $("only").value = ""; $("which").value = b.id;
  }
  // for the ring round the core: how each step so far went (the latest request's, for JARVIS's own work)
  function doneSoFar() {
    if (!isLive()) return order.map(s => s.status);
    const root = order.filter(s => !s.root && s.opens == null).pop(); return root ? order.filter(s => s.root === root.id).map(s => s.status) : [];
  }
  const atEnd = () => { const L = $("list"); return L.scrollHeight - L.scrollTop - L.clientHeight < 60; };
  window.jvMonitor = {
    update(b) {
      const end = atEnd();
      if (b.clock) { offset = b.clock - Date.now() / 1000; if (holo.setClock) holo.setClock(b.clock); }
      if (b.build || b.steps) window.hud.work(!(b.build || build || {}).empty);
      if (b.build) {
        const fresh = !build || build.id !== b.build.id || b.restart;
        build = b.build;
        if (fresh) start(build);
        $("name").textContent = build.name; $("state").textContent = build.now;
        if (build.ended) clock();
        $("tokens").textContent = build.sum || (build.tokens ? count(build.tokens) + " tokens written" : "");
        holo.setBusy(build.status === "running"); tidy();
      }
      if (b.demo) $("doing").textContent = "Demo: a build from before, faster";
      if (b.steps) follow($("list"), () => b.steps.forEach(x => {
        let s = steps.get(x.id); if (!s) { s = Object.assign({}, x); steps.set(x.id, s); order.push(s); } else Object.assign(s, x);
        row(s); holo.step(s);
        if (s.label && s.ended && !s.drawn) { s.drawn = true; if (s.root) holo.code(worked(s), false); }
        if (s.status !== "running" && live && live.step === s) $("text").classList.remove("typing");
        if (picked === s.id && s.ended) pick(s.id);
        last();
      }));
      if (b.thinking !== undefined) thinking(b.thinking);
      if (b.file) sofar(b.file);
      if (isLive() && (b.steps || b.restart)) flow();
      if (b.which) {
        const w = $("which"); w.textContent = ""; w.hidden = false;
        b.which.forEach(o => { const e = make("option", "", o.label); e.value = o.id; w.append(e); }); if (build) w.value = build.id;
      }
      if (b.typed) typed(steps.get(b.typed.step), b.typed.text, b.typed.aside);
      if (b.change) edited(steps.get(b.change.step), b.change);
      if (b.said) { say(b.said); const li = make("li", "said"); li.append(make("i"), make("b", "", b.said)); li.title = b.said; const s = { id: "said" + order.length, tool: "", text: b.said, row: li, status: "" }; follow($("list"), () => { $("list").append(li); last(); }); order.said = (order.said || []).concat(s); }
      if (b.steps || b.build) window.hud.ring(doneSoFar());
      if (b.gauges) gauges(b.gauges);
      if (b.plan != null) { $("plan").textContent = ""; b.plan.forEach(p => $("plan").append(make("div", "", p))); }
      if (end) whole();                       // after everything that changes the panel's height
      return true;
    },
    pick, busy: () => !!build, refit() { if (atEnd() || !picked) whole(); },
    get holo() { return holo === still ? null : holo; },
    back() { if (picked == null) return false; pick(null); return true; },
    deepen(stage) {                           // the 3D core, on what the panels already have
      holo = window.JarvisHologram(stage, { effects: document.documentElement.dataset.effects || "auto", onPick: id => pick(id) });
      holo.setClock(clockNow()); order.forEach(s => holo.step(s)); if (build) holo.setBusy(build.status === "running");
      return true;
    },
    pace(on) { hushed = !on; holo.setPace(on ? 31 : 0); },
  };
  tidy();
  $("find").addEventListener("input", () => (order.said || []).forEach(s => { s.row.hidden = !!$("find").value.trim() && !s.text.toLowerCase().includes($("find").value.trim().toLowerCase()); }));
})();
