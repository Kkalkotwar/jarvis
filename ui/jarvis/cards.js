/* A glass panel for every answer (core/panels.py): set(list) draws exactly the panels
   that are open, the newest last. As many as there is room for, three at most, are shown
   whole; older ones go small, as a name to press. Every text goes in as text. A page in a
   panel is a stranger to this one: they only write to each other (skills/visuals.py). */
(function () {
  "use strict";
  const $ = id => document.getElementById(id), B = document.body, box = $("cards"), small = $("small");
  const make = (tag, cls, text) => { const e = document.createElement(tag); if (cls) e.className = cls; if (text != null) e.textContent = text; return e; };
  const SVG = (tag, at, text) => { const e = document.createElementNS("http://www.w3.org/2000/svg", tag); for (const k in at) e.setAttribute(k, at[k]); if (text != null) e.textContent = text; return e; };
  const WIDE = { chart: 1, picture: 1, camera: 1, page: 1, route: 1 }, MOST = 3;
  // the reference palette's dark steps, checked on this glass (dataviz; tests/test_living.py)
  const HUES = ["#338ced", "#e76624", "#00a888", "#d28e05", "#e24d8b", "#0aac23"];
  const cards = new Map(), said = new Map();
  let now = [];

  // ---------------------------------------------------------- what's in them
  const DRAW = {
    weather(b, d) {
      const top = b.appendChild(make("div", "sky")); top.append(make("strong", "", d.now + "°"));
      const more = top.appendChild(make("div")); more.append(make("b", "", d.about));
      const facts = [d.feels != null && "Feels like " + d.feels + "°", d.max != null && d.min + "° to " + d.max + "°", d.humidity != null && "Humidity " + d.humidity + "%", d.wind != null && "Wind " + d.wind + " km/h"].filter(Boolean);
      more.append(make("span", "", facts.join(", ")));
      if (d.hours.length > 1) {
        const row = b.appendChild(make("div", "hours")), t = d.hours.map(h => h.temp), low = Math.min(...t), span = Math.max(1, Math.max(...t) - low);
        d.hours.forEach(h => { const c = row.appendChild(make("div")); c.append(make("i", "", h.temp + "°")); const s = c.appendChild(make("s")); s.style.setProperty("--up", (h.temp - low) / span); c.append(make("em", h.rain >= 20 ? "wet" : "", h.rain >= 20 ? h.rain + "%" : ""), make("small", "", h.at.slice(0, 2))); });
      }
      if (d.sunrise) b.append(make("p", "quiet", "Sunrise " + d.sunrise + ", sunset " + d.sunset));
    },
    list(b, d) {
      const ol = b.appendChild(make("ol", "rows"));
      d.items.forEach(i => { const li = ol.appendChild(make("li", i.state)); if (i.when) li.append(make("small", "", i.when)); li.append(make("b", "", i.text)); if (i.note) li.append(make("span", "", i.note)); });
      if (d.more) b.append(make("p", "quiet", "and " + d.more + " more"));
    },
    text(b, d) { b.append(make("div", "prose", d.text)); },
    sources(b, d) {
      const ol = b.appendChild(make("ol", "rows"));
      d.items.forEach(i => { const li = ol.appendChild(make("li")); li.append(make("small", "", [i.from, i.date].filter(Boolean).join(", "))); const t = li.appendChild(make(i.url ? "button" : "b", "", i.title)); if (i.url) t.onclick = () => hud.call("open_link", i.url); if (i.note) li.append(make("span", "", i.note)); });
    },
    person(b, d) { if (d.about) b.append(make("p", "about", d.about[0].toUpperCase() + d.about.slice(1))); d.lines.forEach(l => b.append(make("p", "", l))); },
    picture(b, d) { const i = b.appendChild(make("img")); i.alt = d.title; i.onload = () => fit(); i.src = d.src; },
    page(b, d, key) {
      const f = b.appendChild(make("iframe")); f.title = d.title; said.delete(key);
      f.setAttribute("sandbox", "allow-scripts allow-same-origin allow-popups allow-popups-to-escape-sandbox allow-forms allow-modals allow-downloads allow-pointer-lock");
      f.onload = () => { if (!d.id) said.set(key, { id: "", ready: "complete", errors: [], content: 1 }); f.ready = true; (f.post || []).forEach(s => f.contentWindow.postMessage({ jv: s }, "*")); f.post = []; };
      f.src = d.src;
    },
    chart(b, d) { b.append(make("div", "plot")); if (d.series.length > 1) { const l = b.appendChild(make("div", "legend")); d.series.forEach((s, i) => { const e = l.appendChild(make("span")); const k = e.appendChild(make("i")); k.style.background = HUES[i]; e.append(s.name); }); } b.append(numbers(d)); },
  };
  DRAW.route = DRAW.page; DRAW.camera = DRAW.picture;
  addEventListener("message", e => {            // how a page inside is doing: only from a panel's own frame
    const jv = e.data && e.data.jv; if (!jv || typeof jv !== "object") return;
    for (const [key, c] of cards) { const f = c.querySelector("iframe"); if (f && f.contentWindow === e.source) said.set(key, { id: String(jv.id), ready: String(jv.ready), errors: (Array.isArray(jv.errors) ? jv.errors : []).slice(0, 8).map(x => String(x).slice(0, 300)), content: Number(jv.content) || 0 }); }
  });

  // ------------------------------------------------------------------ charts
  const short = v => { const a = Math.abs(v); return a >= 1e9 ? +(v / 1e9).toPrecision(3) + "B" : a >= 1e6 ? +(v / 1e6).toPrecision(3) + "M" : a >= 1e4 ? +(v / 1e3).toPrecision(3) + "k" : String(+v.toPrecision(4)); };
  function numbers(d) {                         // the same, as a table, for a screen reader
    const t = make("table", "unseen"), row = (cells, tag) => { const r = t.appendChild(make("tr")); cells.forEach(c => r.append(make(tag, "", c == null ? "" : c))); };
    row([d.xlabel || "", ...d.series.map(s => s.name)], "th"); d.x.slice(0, 60).forEach((x, i) => row([x, ...d.series.map(s => s.values[i])], "td")); return t;
  }
  function plot(card) {
    const d = card.data, host = card.querySelector(".plot"); if (!host) return;
    host.textContent = ""; const W = host.clientWidth, H = host.clientHeight, rem = parseFloat(getComputedStyle(document.documentElement).fontSize); if (W < 40 || H < 40) return;
    const all = d.series.flatMap(s => s.values).filter(v => v != null), bars = d.type === "bar", dots = d.type === "scatter";
    let lo = Math.min(...all), hi = Math.max(...all); if (bars) { lo = Math.min(0, lo); hi = Math.max(0, hi); } if (lo === hi) { hi += 1; if (!bars) lo -= 1; }
    const raw = (hi - lo) / Math.max(2, Math.min(5, Math.floor(H / rem / 3.2))), p = 10 ** Math.floor(Math.log10(raw)), step = [1, 2, 2.5, 5, 10].find(m => m * p >= raw * .999) * p;
    lo = Math.floor(lo / step + 1e-9) * step; hi = Math.ceil(hi / step - 1e-9) * step;
    const s = host.appendChild(SVG("svg", { viewBox: `0 0 ${W} ${H}`, width: W, height: H, role: "img", "aria-label": d.title })), f = rem * .8, ticks = [];
    for (let v = lo; v <= hi + step / 2; v += step) ticks.push(v);
    const L = Math.max(...ticks.map(t => short(t).length)) * f * .58 + f, R = W - f * .8, T = d.ylabel ? f * 2 : f * .8, D = H - f * (d.xlabel ? 3.1 : 1.8);
    const y = v => D - (v - lo) / (hi - lo) * (D - T), n = d.x.length, number = d.x.every(v => typeof v === "number"), x0 = number ? Math.min(...d.x) : 0, x1 = number ? Math.max(...d.x) : 1, slot = (R - L) / n;
    const x = i => bars ? L + slot * (i + .5) : number && x1 > x0 ? L + (d.x[i] - x0) / (x1 - x0) * (R - L) : L + (R - L) * (n > 1 ? i / (n - 1) : .5);
    if (d.ylabel) s.append(SVG("text", { x: 0, y: f, class: "unit" }, d.ylabel));
    ticks.forEach(t => { s.append(SVG("line", { x1: L, x2: R, y1: y(t), y2: y(t), class: t === 0 ? "zero" : "grid" }), SVG("text", { x: L - f * .6, y: y(t) + f * .35, "text-anchor": "end" }, short(t))); });
    const label = i => typeof d.x[i] === "number" ? short(d.x[i]) : String(d.x[i]), wide = Math.max(...d.x.map((_, i) => label(i).length)), fits = Math.max(1, Math.floor((R - L) / (Math.min(wide, 12) * f * .56 + f))), every = Math.max(1, Math.ceil(n / fits));
    let edge = -1e9;
    for (let i = 0; i < n; i += every) { const t = label(i), cut = t.length > 12 ? t.slice(0, 11) + "…" : t, half = cut.length * f * .28, at = Math.min(R - half, Math.max(half, x(i))); if (at - half < edge + f * .4) continue; edge = at + half; s.append(SVG("text", { x: at, y: D + f * 1.4, "text-anchor": "middle" }, cut)); }
    if (d.xlabel) s.append(SVG("text", { x: (L + R) / 2, y: H - f * .3, "text-anchor": "middle", class: "unit" }, d.xlabel));
    d.series.forEach((line, k) => {
      const hue = HUES[k];
      if (bars) { const w = Math.max(1, Math.min(rem * 2.6, (slot * .74 - 2 * (d.series.length - 1)) / d.series.length)), all = d.series.length * (w + 2) - 2;
        line.values.forEach((v, i) => { if (v == null) return; const X = x(i) - all / 2 + k * (w + 2), a = y(Math.max(0, v)), h = Math.abs(y(v) - y(0)), r = Math.min(4, w / 2, h); s.append(SVG("path", { fill: hue, d: v >= 0 ? `M${X} ${a + h}V${a + r}q0 ${-r} ${r} ${-r}h${w - 2 * r}q${r} 0 ${r} ${r}V${a + h}z` : `M${X} ${a}V${a + h - r}q0 ${r} ${r} ${r}h${w - 2 * r}q${r} 0 ${r} ${-r}V${a}z` })); }); }
      else if (dots) line.values.forEach((v, i) => v != null && s.append(SVG("circle", { cx: x(i), cy: y(v), r: 4, fill: hue, "fill-opacity": .75 })));
      else { let path = "", pen = "M"; line.values.forEach((v, i) => { if (v == null) { pen = "M"; return; } path += pen + x(i).toFixed(1) + " " + y(v).toFixed(1); pen = "L"; }); s.append(SVG("path", { d: path, fill: "none", stroke: hue, "stroke-width": 2, "stroke-linejoin": "round", "stroke-linecap": "round" }));
        if (n <= 30) line.values.forEach((v, i) => v != null && s.append(SVG("circle", { cx: x(i), cy: y(v), r: 4, fill: hue, class: "ring" }))); }
    });
    const hair = s.appendChild(SVG("line", { y1: T, y2: D, class: "hair", visibility: "hidden" })), tip = host.appendChild(make("div", "tip")); tip.hidden = true;
    host.onpointermove = e => {
      const px = e.clientX - host.getBoundingClientRect().left; let i = 0; for (let k = 1; k < n; k++) if (Math.abs(x(k) - px) < Math.abs(x(i) - px)) i = k;
      hair.setAttribute("x1", x(i)); hair.setAttribute("x2", x(i)); hair.setAttribute("visibility", "visible"); tip.hidden = false; tip.textContent = "";
      tip.append(make("b", "", label(i))); d.series.forEach((l, k) => { const r = tip.appendChild(make("div")), c = r.appendChild(make("i")); c.style.background = HUES[k]; r.append((d.series.length > 1 ? l.name + " " : "") + (l.values[i] == null ? "none" : l.values[i].toLocaleString("en-US"))); });
      tip.style.left = Math.min(W - tip.offsetWidth, Math.max(0, x(i) + (x(i) > W / 2 ? -tip.offsetWidth - 8 : 8))) + "px"; tip.style.top = T + "px";
    };
    host.onpointerleave = () => { tip.hidden = true; hair.setAttribute("visibility", "hidden"); };
  }

  // ------------------------------------------------------------- the panels
  const ICONS = { keep: "M5 2h6l-1 5 2 2H4l2-2zM8 9v5", bigger: "M9 2h5v5M7 14H2V9", close: "M3 3l10 10M13 3L3 13" };
  function button(key, what, name) { const b = make("button"); b.type = "button"; b.title = name; b.setAttribute("aria-label", name); const s = SVG("svg", { viewBox: "0 0 16 16" }); s.append(SVG("path", { d: ICONS[what] })); b.append(s); b.onclick = () => hud.call("panel_do", key, what === "bigger" && cards.get(key).size === 2 ? "smaller" : what); return b; }
  function build(p) {
    const c = make("article", "tile panel glass " + p.kind + (WIDE[p.kind] ? " wide" : "")), h = c.appendChild(make("header")); c.data = p;
    h.append(make("h2", "", p.title), button(p.key, "keep", "Keep this open")); if (WIDE[p.kind]) h.append(button(p.key, "bigger", "Bigger")); h.append(button(p.key, "close", "Close"));
    DRAW[p.kind](c.appendChild(make("div", "in")), p, p.key);
    let last = 0; c.onpointerenter = c.onpointerdown = () => { if (Date.now() - last > 10000) { last = Date.now(); hud.call("panel_do", p.key, "used"); } };
    hud.frame(c); return c;
  }
  const same = p => JSON.stringify(Object.assign({}, p, { pinned: 0, size: 0 }));
  function set(list) {
    now = list; const keys = new Set(list.map(p => p.key));
    for (const [key, c] of cards) if (!keys.has(key)) { cards.delete(key); said.delete(key); leave(c); }
    list.forEach(p => {
      if (!DRAW[p.kind]) return;
      let c = cards.get(p.key);
      if (!c || c.same !== same(p)) { const old = c; c = build(p); c.same = same(p); if (old) old.replaceWith(c); else { box.insertBefore(c, small); c.classList.add("come"); setTimeout(() => c.classList.remove("come"), 700); } cards.set(p.key, c); }
      c.size = p.size; c.classList.toggle("kept", p.pinned); c.querySelector("header button").setAttribute("aria-pressed", p.pinned);
    });
    fit(); return true;
  }
  function leave(c) {                           // out of the way at once, gone in a moment
    const r = c.getBoundingClientRect(); if (!r.width) { c.remove(); return; }
    c.classList.add("go"); Object.assign(c.style, { translate: "none", position: "fixed", left: r.left + "px", top: r.top + "px", width: r.width + "px", height: r.height + "px" }); document.body.append(c); setTimeout(() => c.remove(), 320);
  }
  // the newest whole; the ones before it while there's room; the rest by name
  const cut = c => { const i = c.querySelector(".in"); return i.scrollHeight > i.clientHeight + 2; };
  let busy = false;
  function fit() {
    if (busy) return; busy = true;
    const list = now.filter(p => cards.has(p.key)), last = list[list.length - 1], on = list.length > 0 && !B.classList.contains("card");
    const whole = on && last.size === 2, big = on && list.slice(-MOST).some(p => p.size > 0);
    const was = ["withcards", "bigcards", "wholecard"].map(c => B.classList.contains(c)).join();
    B.classList.toggle("withcards", on); B.classList.toggle("bigcards", big && !whole); B.classList.toggle("wholecard", whole);
    let show = whole ? 1 : Math.min(MOST, list.length);
    const lay = n => {
      small.textContent = "";
      list.forEach((p, i) => { const c = cards.get(p.key), full = i >= list.length - n; c.hidden = !full; c.style.order = list.length - i; if (!full) { const b = small.appendChild(make("button", "push", p.title)); b.type = "button"; b.onclick = () => hud.call("panel_do", p.key, "front"); } });
      small.hidden = !small.firstChild;
    };
    if (on) { lay(show); while (show > 1 && list.slice(-show).some(p => { const c = cards.get(p.key); return cut(c) || WIDE[p.kind] && c.clientHeight < parseFloat(getComputedStyle(document.documentElement).fontSize) * 12; })) lay(--show); }
    busy = false;
    if (was !== ["withcards", "bigcards", "wholecard"].map(c => B.classList.contains(c)).join()) hud.fit(); else cards.forEach(c => { if (!c.hidden) { plot(c); c.classList.toggle("more", !WIDE[c.data.kind] && cut(c)); } });
  }
  window.hud.cards = {
    set, fit, page: key => said.get(key) || null,
    tell(key, script) { const c = cards.get(key), f = c && c.querySelector("iframe"); if (!f) return; if (f.ready) f.contentWindow.postMessage({ jv: script }, "*"); else (f.post = f.post || []).push(script); },
    back() { const p = now[now.length - 1]; if (!p || p.size !== 2) return false; hud.call("panel_do", p.key, "smaller"); return true; },
  };
})();
