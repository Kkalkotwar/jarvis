/* JARVIS's one window: how it fits the screen, the core that shows the state, the
   words, and what the voice loop sends (core/hud.py). The work's panels are
   panels.js; the living brain is brain.js (with hologram.js for a build), loaded the
   first time the window is opened up, so the small card stays light.

   One number sets every size (the root font size), worked out from the window. */
(function () {
  "use strict";
  const $ = id => document.getElementById(id), B = document.body, root = document.documentElement;
  const T = Math.PI * 2, STILL = matchMedia("(prefers-reduced-motion: reduce)").matches;
  let CY, PALE, HOT, MID, GLOW;                 // the theme's, from page.html
  function dye() { const c = getComputedStyle(B), v = n => c.getPropertyValue(n).replace(/\s/g, ""); CY = v("--cyan"); PALE = v("--pale"); HOT = v("--hot"); MID = v("--mid"); GLOW = [v("--glow"), v("--glow2"), v("--base")]; }
  dye();
  const LABELS = { starting: "Warming up", idle: "Standing by", listening: "Listening", thinking: "Thinking", speaking: "Speaking" };
  const S = { view: { state: "starting" }, far: false, zoom: 1, hide: false, work: [], loaded: false, deep: false, hushed: false };
  const levels = new Array(64).fill(0);
  let rem = 14, size = 0, brain = null;

  // ------------------------------------------------------------- the fit
  function fit() {
    const w = innerWidth, h = innerHeight, m = Math.min(w, h), card = h < 220, tall = !card && w / h < .95;
    const far = S.far && !card, zoom = card ? 1 : S.zoom;
    const small = !card && !far && (w < 900 * zoom || h < 560 * zoom);
    for (const [name, on] of Object.entries({ card, tall, small, far, hidewords: S.hide, "pywebview-drag-region": card })) B.classList.toggle(name, on);
    rem = card ? 14 * Math.min(1.4, w / 460) : far ? Math.max(17, m * .029) * Math.min(1.35, zoom)
      : Math.min(34, Math.max(13, 14.5 * Math.sqrt(Math.min(w / 1280, h / 800) * (tall ? 1.6 : 1))) * zoom);
    root.style.fontSize = rem + "px"; B.classList.toggle("tight", w / rem < 105); B.classList.toggle("narrow", w / rem < 64);
    B.style.setProperty("--al", !card && !$("alert").hidden ? $("alert").offsetTop + $("alert").offsetHeight + rem * .5 + "px" : "0px");
    if (window.hud && hud.cards) hud.cards.fit(); if (window.hud && hud.home) hud.home.fit(); split(); depth(); place(); frames(); dial();
    if (window.jvMonitor) jvMonitor.refit();
  }
  // the hairline frames round the panels
  const frame = p => p.insertAdjacentHTML("beforeend", '<svg class="edge" aria-hidden="true"><polygon/><path/></svg>');
  document.querySelectorAll(".panel").forEach(frame);
  function frames() {
    document.querySelectorAll(".panel").forEach(p => {
      const W = p.clientWidth, H = p.clientHeight; if (!W) return;
      const c = parseFloat(getComputedStyle(p).getPropertyValue("--c")) * rem;
      p.querySelector(".edge>polygon").setAttribute("points", `${c},0 ${W},0 ${W},${H - c} ${W - c},${H} 0,${H} 0,${c}`);
      p.querySelector(".edge>path").setAttribute("d", `M0 ${c + rem} V${c} L${c} 0 H${c + rem * 2.2}`);
    });
  }
  const sized = new ResizeObserver(frames); for (const id of ["left", "right"]) sized.observe($(id));

  // where the core goes: the room the words leave; in the card, the left end
  let words = -1;
  function place() {
    const card = B.classList.contains("card"), M = $("mid").getBoundingClientRect(), d = devicePixelRatio || 1;
    const text = card ? 0 : words = ["you", "say"].reduce((a, id) => a + $(id).offsetHeight, 0) + rem * 1.4;
    // the words may take up to three lines: leave their room, so the core doesn't jump about as JARVIS talks
    const room = card || B.classList.contains("hidewords") ? text : Math.max(text, rem * 8.2);
    if (brain && !card) brain.place({ left: M.left, top: M.top, right: M.right, bottom: M.bottom - room }, !B.classList.contains("nowork") || M.width < rem * 40 || M.height - room < rem * 18);
    size = Math.max(60, Math.floor(card ? innerHeight * .9 : Math.min(M.width, M.height - room)));
    const o = $("orb"), cx = card ? innerHeight * .52 + rem * .4 - M.left : M.width / 2, cy = card ? innerHeight / 2 - M.top : (M.height - room) / 2;
    Object.assign(o.style, { width: size + "px", height: size + "px", left: cx - size / 2 + "px", top: cy - size / 2 + "px" });
    for (const id of ["dial", "wave", "spin", "heart"]) { const c = $(id); if (c.width !== Math.round(size * d)) c.width = c.height = Math.round(size * d); }
    const b = $("bg"), x = b.getContext("2d"), X = cx + M.left, Y = cy + M.top; b.width = innerWidth; b.height = innerHeight;
    const g = x.createRadialGradient(X, Y, 0, X, Y, Math.max(size * 1.3, innerWidth * .5));
    g.addColorStop(0, GLOW[0]); g.addColorStop(.35, GLOW[1]); g.addColorStop(1, GLOW[2]); x.fillStyle = g; x.fillRect(0, 0, innerWidth, innerHeight);
    if (!card) { x.strokeStyle = `rgba(${PALE},.045)`; for (let i = 0; i < innerWidth; i += rem * 3) { x.beginPath(); x.moveTo(i, 0); x.lineTo(i, innerHeight); x.stroke(); } for (let i = 0; i < innerHeight; i += rem * 3) { x.beginPath(); x.moveTo(0, i); x.lineTo(innerWidth, i); x.stroke(); } }
    spin(); heart(); wave();
  }
  const refit = () => { if (!B.classList.contains("card")) { const t = ["you", "say"].reduce((a, id) => a + $(id).offsetHeight, 0) + rem * 1.4; if (t > rem * 8.2 && Math.abs(t - words) > 1 || words > rem * 8.2 && t !== words) { place(); dial(); } } };

  // ------------------------------------------------------------ the core
  function pen(id) { const c = $(id), x = c.getContext("2d"), R = c.width / 2 * .96; x.setTransform(1, 0, 0, 1, 0, 0); x.clearRect(0, 0, c.width, c.height); x.translate(c.width / 2, c.width / 2); x.globalCompositeOperation = "lighter"; return [x, R]; }
  function arc(x, R, r, a, z, w, col, glow) { x.beginPath(); x.arc(0, 0, R * r, a * T - T / 4, z * T - T / 4); x.lineWidth = Math.max(.8, R * w); x.strokeStyle = col; x.shadowColor = `rgb(${CY})`; x.shadowBlur = (glow || 0) * R; x.stroke(); x.shadowBlur = 0; }
  const tint = () => B.classList.contains("failed") ? "255,77,99" : B.classList.contains("asking") ? "255,176,32" : CY;
  // the outer ring: one arc for each step so far; the rest stays dark, because nobody knows how many there will be
  function dial() {
    const [x, R] = pen("dial"), n = S.work.length, wide = Math.min(1 / 30, .97 / Math.max(1, n)), c = tint();
    for (let i = 0; i < 180; i++) { const a = i / 180 * T, l = i % 15 ? i % 5 ? .016 : .032 : .055; x.beginPath(); x.moveTo(Math.cos(a) * R * .99, Math.sin(a) * R * .99); x.lineTo(Math.cos(a) * R * (.99 - l), Math.sin(a) * R * (.99 - l)); x.lineWidth = Math.max(.6, R * .004); x.strokeStyle = i % 5 ? `rgba(${PALE},.35)` : `rgba(${HOT},.8)`; x.stroke(); }
    arc(x, R, .915, .02, .30, .006, `rgba(${PALE},.7)`); arc(x, R, .915, .36, .61, .006, `rgba(${PALE},.35)`); arc(x, R, .915, .7, .97, .006, `rgba(${PALE},.55)`);
    arc(x, R, .855, n * wide + .005, .999, .035, c === CY ? `rgba(${PALE},.10)` : `rgba(${c},.5)`);
    S.work.forEach((s, i) => arc(x, R, .855, i * wide, (i + 1) * wide - Math.min(.004, wide * .25), .035, s === "running" ? "#fff" : s === "failed" ? "#ff4d63" : s === "stopped" ? "#ffb020" : `rgba(${CY},.78)`, s === "running" ? .12 : .03));
    arc(x, R, .575, 0, 1, .005, `rgba(${c},.6)`);
  }
  function spin() {
    const [x, R] = pen("spin"), c = tint();
    for (let i = 0; i < 10; i++) { arc(x, R, .47, i / 10 + .012, (i + 1) / 10 - .012, .10, c === CY ? `rgba(${MID},.32)` : `rgba(${c},.28)`); arc(x, R, .40, i / 10 + .02, (i + 1) / 10 - .02, .012, `rgba(${HOT},.9)`, .05); }
    arc(x, R, .31, .08, .42, .02, `rgba(${PALE},.8)`, .04); arc(x, R, .31, .55, .93, .02, `rgba(${PALE},.5)`);
  }
  function heart() {
    const [x, R] = pen("heart"), k = x.createRadialGradient(0, 0, 0, 0, 0, R * .30), c = tint();
    k.addColorStop(0, "#fff"); k.addColorStop(.25, c === CY ? `rgba(${HOT},.95)` : `rgba(${c},.95)`); k.addColorStop(.55, `rgba(${c},.35)`); k.addColorStop(1, `rgba(${c},0)`); x.fillStyle = k; x.beginPath(); x.arc(0, 0, R * .30, 0, T); x.fill();
  }
  // the voice, yours or JARVIS's: the newest sound at the top, running down both sides
  function wave() {
    const [x, R] = pen("wave"), n = levels.length; x.strokeStyle = `rgba(${tint() === CY ? HOT : tint()},.85)`; x.lineWidth = Math.max(1, R * .013);
    x.beginPath();
    for (let i = 0; i < n * 2; i++) { const v = levels[i < n ? n - 1 - i : i - n], a = (i + .5) / (n * 2) * T - T / 4, r0 = R * .60, r1 = r0 + R * (.012 + v * .2); x.moveTo(Math.cos(a) * r0, Math.sin(a) * r0); x.lineTo(Math.cos(a) * r1, Math.sin(a) * r1); }
    x.stroke();
  }

  // --------------------------------------------- the living brain, when open
  const opened = () => !B.classList.contains("card"), LOOKS = root.dataset.effects || "auto";
  function load() {                             // its scripts sit in the page as text until now
    if (!opened()) { S.loaded = false; return; }
    try { document.querySelectorAll('script[type="text/later"]').forEach(t => { const s = document.createElement("script"); s.textContent = t.textContent; document.head.append(s); t.remove(); });
      if (!brain) {
        brain = window.JarvisBrain($("stage"), { parts: window.JARVIS_PARTS, neurons: LOOKS === "light" ? 400 : 1500, bloom: LOOKS !== "light" });
        brain.grow(S.view.state === "starting" ? 4 : .9); brain.theme(B.dataset.theme || "cyan"); if (window.jvMonitor) jvMonitor.deepen(brain); inside(S.view);
      }
      S.deep = true; place(); }
    catch (e) { S.deep = false; $("stage").textContent = ""; brain = null; if (!/WebGL/i.test(e.message)) (window.__jv && __jv.errors || []).push("3D: " + e.message); }
    depth();
  }
  // what the brain shows: only what JARVIS really does (core/mindmap.py)
  function inside(v) {
    const b = v.brain; if (!brain || !b) return;
    brain.memories(b.memories || 0); brain.light(b.light, { into: b.into }); brain.state(b.state); brain.mood(b.mood); brain.battery(b.battery);
    brain.alert(!!v.alert || B.classList.contains("asking")); if (v.state !== "starting") brain.grown();
  }
  function depth() {
    const open = opened();
    if (open && !S.loaded) { S.loaded = true; setTimeout(load, 450); }      // the window first, then the core
    B.classList.toggle("deep", open && S.deep);
    if (brain) brain.pace(open && !S.hushed ? 30 : 0); if (window.jvMonitor) jvMonitor.hush(S.hushed);
  }

  // ----------------------------------------- the words, never cut off
  // a sentence too long for its place is shown in parts, about as fast as it's said
  const said = { all: "", parts: [], at: 0, timer: 0 }, PACE = 15;           // letters a second
  function split() {
    const e = $("say"), all = said.all, words = all.split(/\s+/).filter(Boolean), over = () => e.scrollHeight > e.clientHeight + 2;
    const shown = said.parts.slice(0, said.at).join(" ").length;
    clearTimeout(said.timer); e.hidden = !all; e.textContent = all; said.parts = [all]; said.at = 0;
    if (!all || !e.offsetWidth || !over()) return;
    said.parts = [];
    for (let i = 0; i < words.length;) {
      let lo = 1, hi = words.length - i;
      while (lo < hi) { const n = (lo + hi + 1) >> 1; e.textContent = words.slice(i, i + n).join(" "); if (over()) hi = n - 1; else lo = n; }
      if (i + lo < words.length) best: for (const [stop, least] of [[/[.?!\u0964]$/, .4], [/[,;:]$/, .55]]) for (let n = lo; n > lo * least; n--) if (stop.test(words[i + n - 1])) { lo = n; break best; }
      said.parts.push(words.slice(i, i + lo).join(" ")); i += lo;
    }
    let sum = 0; while (said.at < said.parts.length - 1 && (sum += said.parts[said.at].length + 1) <= shown) said.at++;
    part();
  }
  function part() {
    const p = said.parts[said.at]; $("say").textContent = p; refit();
    if (said.at < said.parts.length - 1) said.timer = setTimeout(() => { said.at++; part(); }, p.length / PACE * 1000);
  }

  // ------------------------------------------------------- what comes in
  const text = (id, s) => { const e = $(id); if (e.textContent !== s) e.textContent = s; };
  function show(v) {
    S.view = v;
    const work = v.work || null, asking = /^(yes or no|say 'yes)/.test(v.note || ""), before = tint();
    for (const c of ["starting", "idle", "listening", "thinking", "speaking"]) B.classList.toggle(c, v.state === c);
    B.classList.toggle("asking", asking); B.classList.toggle("failed", !!v.failed);
    const notice = v.alert || ""; if (notice !== $("alert").textContent) setTimeout(fit); B.classList.toggle("alerting", !!v.alert); $("alert").hidden = !v.alert; $("alert").className = v.failed ? "bad" : ""; text("alert", v.alert || "");
    const label = asking ? "Yes or no?" : LABELS[v.state] || v.state, now = v.tool || (asking ? "" : v.note) || (work && work.now ? work.now : "");
    text("now", now ? label + ": " + now[0].toLowerCase() + now.slice(1) : label);
    text("doing", label + (v.tool ? ". " + v.tool + "." : ".") + (work && work.about ? " " + work.about + "." : ""));
    const mark = v.you ? v.who || "" : "";
    $("who").hidden = !mark; $("who").className = "who " + mark; text("who", { you: "you", guest: "guest", unsure: "not sure who" }[mark] || "");
    $("you").hidden = !v.you; text("heard", v.you ? (mark ? "" : "You: ") + v.you : ""); if (said.all !== (v.reply || "")) { said.all = v.reply || ""; said.parts = []; said.at = 0; split(); }
    if (hud.home) hud.home.set(v.home); inside(v);
    const steps = work ? work.steps || [] : [];
    if (B.classList.contains("card") || !window.jvMonitor || !jvMonitor.busy()) ring(steps);
    if (v.state !== "listening" && v.state !== "speaking" && levels.some(l => l)) { levels.fill(0); root.style.setProperty("--lvl", 0); wave(); }
    if (tint() !== before) { dial(); spin(); heart(); wave(); }
    refit();
  }
  function ring(steps) { if (steps.join() !== S.work.join()) { S.work = steps.slice(-400); dial(); } }
  function clock() { const d = new Date(); text("time", d.toLocaleTimeString("en-GB", { hour: "2-digit", minute: "2-digit" })); text("date", d.toLocaleDateString("en-GB", { weekday: "long", day: "numeric", month: "long" })); }
  setInterval(clock, 5000); clock();

  function call(name, ...args) { const api = window.pywebview && window.pywebview.api; return api && api[name] ? api[name](...args).catch(() => null) : Promise.resolve(null); }
  let down = null;                              // the card: a click opens it, a drag moves it
  addEventListener("mousedown", e => { down = B.classList.contains("card") ? [e.screenX, e.screenY] : null; });
  addEventListener("mouseup", e => { if (down && Math.hypot(e.screenX - down[0], e.screenY - down[1]) < 5) call("open_up"); down = null; });
  $("corner").onclick = () => call("to_corner");
  addEventListener("keydown", e => { if (e.key === "Escape" && !B.classList.contains("card") && !(window.hud.cards && hud.cards.back()) && !(window.jvMonitor && jvMonitor.back())) call("to_corner"); });

  // depth: the panels at three distances, shifting a little against the pointer; never tilted
  let looked = 0;
  function lean(x, y) {
    if (STILL || S.hushed || !opened()) return; cancelAnimationFrame(looked);
    looked = requestAnimationFrame(() => document.querySelectorAll(".glass:not(.go), #home, #recent, #left, #right").forEach(e => {
      const near = e.classList.contains("glass") ? [1, .66][+e.style.order - 1] || .33 : /left|right/.test(e.id) ? .66 : .33;
      e.style.translate = `${Math.round(-x * rem * .8 * near)}px ${Math.round(-y * rem * .5 * near)}px`;
    }));
  }
  addEventListener("pointermove", e => lean(e.clientX / innerWidth * 2 - 1, e.clientY / innerHeight * 2 - 1));
  document.addEventListener("pointerleave", () => lean(0, 0));

  window.hud = {
    call,
    theme(n) { if (!["cyan", "red", "calm"].includes(n)) return; B.dataset.theme = n; dye(); if (brain) brain.theme(n); place(); dial(); },
    update(v, level) {
      if (v) show(v);
      if (level != null) { levels.push(level); levels.shift(); root.style.setProperty("--lvl", level); if (brain) brain.level(level); if (!S.hushed && !B.classList.contains("deep")) wave(); }
      return true;
    },
    // how it's shown on this screen; `from`: the card's place in it, to grow out of
    arrange(o) {
      Object.assign(S, o); fit();
      if (o.from && !B.classList.contains("card")) { const r = $("orb").getBoundingClientRect(), f = o.from; root.style.setProperty("--fx", f[0] - (r.left + r.width / 2) + "px"); root.style.setProperty("--fy", f[1] - (r.top + r.height / 2) + "px"); root.style.setProperty("--fs", f[2] / r.width); B.classList.add("grow"); setTimeout(() => B.classList.remove("grow"), 800); }
      return [innerWidth, innerHeight];
    },
    hush(on) { S.hushed = !!on; B.classList.toggle("hush", S.hushed); depth(); },
    work(on) { if (B.classList.contains("nowork") === !!on) { B.classList.toggle("nowork", !on); fit(); } },
    frame(p) { frame(p); sized.observe(p); },
    ring, fit, pieces: () => said.parts, get brain() { return brain; },
  };
  addEventListener("resize", fit); fit();
  document.fonts && document.fonts.ready.then(fit);
})();
