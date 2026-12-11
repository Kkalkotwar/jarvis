/* JARVIS UI kit: custom elements for the pages JARVIS builds.
 *
 * skills/ui_builder.py inlines this file (and only the vendored libraries a
 * page uses: three.js r128, Leaflet 1.9.4, Chart.js 4.4.1) into every page,
 * so a page is one self-contained file that opens without the network,
 * apart from map tiles.
 *
 * Elements are defined as soon as this script runs (in <head>) and set
 * themselves up when the document has been parsed, so their children are
 * all there. Page scripts that touch components go in JV.ready(fn), which
 * runs after every component is ready. Errors in a component are reported
 * to window.__jv.errors, which JARVIS reads before showing the page.
 * No shadow DOM: page CSS and scripts can style and reach inside.
 */
(function () {
  "use strict";
  const JV = (window.JV = window.JV || {});
  const SVGNS = "http://www.w3.org/2000/svg";

  // ---------------------------------------------------------------- basics
  function report(err, where) {
    const msg = (where ? where + ": " : "") + (err && err.message ? err.message : String(err));
    try { (window.__jv = window.__jv || { errors: [] }).errors.push(msg); } catch (_) {}
    if (window.console) console.warn("[jv] " + msg);
  }
  JV.report = report;

  function whenParsed(fn) {
    if (document.readyState !== "loading") fn();
    else document.addEventListener("DOMContentLoaded", fn, { once: true });
  }
  const readyQueue = [];
  JV.ready = function (fn) {
    if (JV._ready) setTimeout(() => safe(fn), 0);
    else readyQueue.push(fn);
  };
  function safe(fn, where) { try { return fn(); } catch (e) { report(e, where || "JV.ready"); } }
  whenParsed(() => setTimeout(() => {
    JV._ready = true;
    readyQueue.splice(0).forEach(fn => safe(fn));
    window.dispatchEvent(new Event("jv-ready"));
  }, 0));

  const attr = (el, name, def) => (el.hasAttribute(name) ? el.getAttribute(name) : def);
  const num = (el, name, def) => {
    const v = parseFloat(attr(el, name, ""));
    return Number.isFinite(v) ? v : def;
  };
  /* An option given as JSON: an attribute, or a child
     <script type="application/json" data-for="name">. A child script with no
     data-for is the element's main data (`primary`: a chart's or map's data,
     a list's items, a timeline's events, a globe's points). */
  function json(el, name, def, primary) {
    let raw = el.hasAttribute(name) ? el.getAttribute(name) : null;
    if (raw == null) {
      const scripts = [...el.querySelectorAll(':scope > script[type="application/json"]')];
      const s = scripts.find(x => x.dataset.for === name) || (primary ? scripts.find(x => x.dataset.for === undefined) : null);
      if (s) raw = s.textContent;
    }
    if (raw == null || !raw.trim()) return def;
    try { return JSON.parse(raw); }
    catch (e) { report(e, "<" + el.localName + "> " + name + " is not valid JSON"); return def; }
  }
  JV.json = json;
  JV.data = id => { const s = document.getElementById(id); try { return s ? JSON.parse(s.textContent) : null; } catch (e) { report(e, "#" + id); return null; } };
  const cssVar = name => getComputedStyle(document.body).getPropertyValue("--jv-" + name).trim();
  JV.color = name => cssVar(name) || name;
  function h(tag, cls, html) {
    const e = document.createElement(tag);
    if (cls) e.className = cls;
    if (html != null) e.innerHTML = html;
    return e;
  }
  function esc(s) { return String(s == null ? "" : s).replace(/[&<>"]/g, c => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;" }[c])); }
  JV.esc = esc;
  JV.fmt = (n, d) => (typeof n === "number" ? n.toLocaleString(undefined, { maximumFractionDigits: d == null ? 1 : d, minimumFractionDigits: d || 0 }) : String(n));
  const palette = () => [cssVar("accent"), cssVar("accent-2"), cssVar("ok"), cssVar("warn"), cssVar("info"), cssVar("alert"), "#7fdbff", "#ff8fd8"];
  JV.palette = palette;
  function alpha(color, a) {
    const c = (color || "").trim();
    if (c.startsWith("#") && (c.length === 7 || c.length === 4)) {
      const n = c.length === 4 ? c.slice(1).split("").map(x => parseInt(x + x, 16)) : [1, 3, 5].map(i => parseInt(c.slice(i, i + 2), 16));
      return `rgba(${n[0]},${n[1]},${n[2]},${a})`;
    }
    return c;
  }
  JV.alpha = alpha;

  // One animation loop for every component; it rests while the window is hidden.
  const tickers = new Set();
  let last = performance.now();
  JV.tick = fn => { tickers.add(fn); return () => tickers.delete(fn); };
  (function loop(now) {
    const dt = Math.min(0.1, (now - last) / 1000);
    last = now;
    if (!document.hidden) tickers.forEach(fn => { try { fn(now / 1000, dt); } catch (e) { tickers.delete(fn); report(e, "animation"); } });
    requestAnimationFrame(loop);
  })(last);

  JV.toast = (msg, ms) => {
    const t = h("div", "jv-toast", esc(msg));
    document.body.appendChild(t);
    setTimeout(() => t.remove(), ms || 3500);
  };
  JV.type = (el, text, cps) => new Promise(done => {
    let i = 0;
    el.textContent = "";
    const step = () => { el.textContent = text.slice(0, ++i); if (i < text.length) setTimeout(step, 1000 / (cps || 45)); else done(); };
    step();
  });

  function countTo(el, from, to, decimals, ms) {
    const start = performance.now();
    const run = now => {
      const k = Math.min(1, (now - start) / (ms || 900));
      const e = 1 - Math.pow(1 - k, 3);
      el.textContent = JV.fmt(from + (to - from) * e, decimals);
      if (k < 1) requestAnimationFrame(run);
    };
    requestAnimationFrame(run);
  }

  // Elements: set up once the document is parsed; re-render on attribute changes.
  class Base extends HTMLElement {
    connectedCallback() {
      if (this._started) return;
      this._started = true;
      whenParsed(() => { safe(() => this.init(), "<" + this.localName + ">"); this._inited = true; });
    }
    attributeChangedCallback() { if (this._inited && this.update) safe(() => this.update(), "<" + this.localName + ">"); }
    init() {}
  }
  function define(name, cls) { if (!customElements.get(name)) customElements.define(name, cls); }

  function sized(el, fallback) {
    const hgt = attr(el, "height", null);
    if (hgt) el.style.setProperty("--h", /^\d+$/.test(hgt) ? hgt + "px" : hgt);
    else if (fallback) el.style.setProperty("--h", fallback);
  }

  // ---------------------------------------------------------------- backdrop
  JV.backdrop = function () {
    if (document.querySelector(".jv-backdrop")) return;
    const c = h("canvas", "jv-backdrop");
    document.body.prepend(c, h("div", "jv-scanlines"), h("div", "jv-vignette"));
    const g = c.getContext("2d");
    let w = 0, ht = 0, dpr = 1, acc = 0;
    const dots = Array.from({ length: 70 }, () => ({ x: Math.random(), y: Math.random(), v: 0.004 + Math.random() * 0.012, r: Math.random() * 1.4 + 0.3 }));
    const size = () => { dpr = Math.min(1.5, devicePixelRatio || 1); w = c.width = innerWidth * dpr; ht = c.height = innerHeight * dpr; c.style.width = innerWidth + "px"; c.style.height = innerHeight + "px"; };
    size();
    addEventListener("resize", size);
    JV.tick((t, dt) => {
      acc += dt;
      if (acc < 1 / 30) return;          // 30 frames a second is plenty for a backdrop
      acc = 0;
      const accent = cssVar("accent-rgb") || "0,229,255";
      g.clearRect(0, 0, w, ht);
      const step = 46 * dpr;
      g.lineWidth = 1;
      for (let x = 0, i = 0; x < w; x += step, i++) { g.strokeStyle = `rgba(${accent},${i % 5 ? 0.035 : 0.08})`; g.beginPath(); g.moveTo(x, 0); g.lineTo(x, ht); g.stroke(); }
      for (let y = 0, i = 0; y < ht; y += step, i++) { g.strokeStyle = `rgba(${accent},${i % 5 ? 0.035 : 0.08})`; g.beginPath(); g.moveTo(0, y); g.lineTo(w, y); g.stroke(); }
      const sy = ((t * 0.06) % 1.2 - 0.1) * ht;
      const grad = g.createLinearGradient(0, sy - 60 * dpr, 0, sy);
      grad.addColorStop(0, `rgba(${accent},0)`);
      grad.addColorStop(1, `rgba(${accent},0.06)`);
      g.fillStyle = grad;
      g.fillRect(0, sy - 60 * dpr, w, 60 * dpr);
      dots.forEach(d => {
        d.y -= d.v * 0.033;
        if (d.y < -0.02) { d.y = 1.02; d.x = Math.random(); }
        g.fillStyle = `rgba(${accent},${0.25 + 0.35 * Math.sin(t * 2 + d.x * 9) ** 2})`;
        g.beginPath(); g.arc(d.x * w, d.y * ht, d.r * dpr, 0, 6.283); g.fill();
      });
    });
  };

  // ---------------------------------------------------------------- app shell
  const LOGO = `<svg class="jv-logo" viewBox="0 0 40 40"><g fill="none" stroke="currentColor" style="color:var(--jv-accent)">
    <circle cx="20" cy="20" r="17" stroke-opacity=".35"/><circle cx="20" cy="20" r="13" stroke-dasharray="4 3" class="jv-spin"/>
    <circle cx="20" cy="20" r="6" stroke-width="2"/><circle cx="20" cy="20" r="2.5" fill="currentColor"/></g></svg>`;
  define("jv-app", class extends Base {
    init() {
      document.body.classList.add("jv");
      if (this.hasAttribute("theme")) document.body.dataset.theme = attr(this, "theme");
      const title = attr(this, "title", attr(this, "label", "JARVIS"));
      this.removeAttribute("title");
      const head = h("div", "jv-header");
      head.innerHTML = `${LOGO}<div><div class="jv-title">${esc(title)}</div>${this.hasAttribute("subtitle") ? `<div class="jv-subtitle">${esc(attr(this, "subtitle"))}</div>` : ""}</div>
        <div class="jv-spacer"></div><div class="jv-head-extra"></div><div class="jv-clock"></div>
        ${attr(this, "status", "ONLINE") ? `<div class="jv-status">${esc(attr(this, "status", "ONLINE"))}</div>` : ""}`;
      const body = h("div", "jv-body");
      while (this.firstChild) body.appendChild(this.firstChild);
      const extra = body.querySelector(':scope > [slot="header"]');
      if (extra) head.querySelector(".jv-head-extra").appendChild(extra);
      this.append(head, body);
      if (this.hasAttribute("footer")) this.appendChild(h("div", "jv-footer", esc(attr(this, "footer"))));
      const clock = head.querySelector(".jv-clock");
      const tickClock = () => { const d = new Date(); clock.textContent = d.toLocaleDateString(undefined, { day: "2-digit", month: "short" }).toUpperCase() + "  " + d.toLocaleTimeString(undefined, { hour12: false }); };
      tickClock(); setInterval(tickClock, 1000);
      if (!this.hasAttribute("plain")) JV.backdrop();
      this.querySelectorAll("jv-panel").forEach((p, i) => p.style.setProperty("--jv-delay", Math.min(i * 0.06, 0.9) + "s"));
    }
  });

  define("jv-grid", class extends Base {
    init() {
      if (this.hasAttribute("cols")) this.style.setProperty("--cols", attr(this, "cols"));
      if (this.hasAttribute("gap")) this.style.gap = attr(this, "gap") + "px";
      [...this.children].forEach(c => {
        if (c.hasAttribute("span")) c.style.setProperty("--span", c.getAttribute("span"));
        if (c.hasAttribute("rows")) c.style.setProperty("--rows", c.getAttribute("rows"));
      });
    }
  });

  define("jv-panel", class extends Base {
    init() {
      // "title" would also show as a browser tooltip over the whole panel.
      const title = attr(this, "title", attr(this, "label", ""));
      this.removeAttribute("title");
      const body = h("div", "jv-panel-body");
      while (this.firstChild) body.appendChild(this.firstChild);
      if (title || this.hasAttribute("tag")) {
        const head = h("div", "jv-panel-head", `<span>${esc(title)}</span>${this.hasAttribute("tag") ? `<span class="jv-tag">${esc(attr(this, "tag"))}</span>` : ""}`);
        this.appendChild(head);
      }
      this.appendChild(body);
      if (this.hasAttribute("height")) this.style.height = /^\d+$/.test(attr(this, "height")) ? attr(this, "height") + "px" : attr(this, "height");
    }
  });

  // ---------------------------------------------------------------- readouts
  function sparkline(values, color) {
    const v = values.filter(Number.isFinite);
    if (v.length < 2) return "";
    const lo = Math.min(...v), hi = Math.max(...v), span = hi - lo || 1;
    const pts = v.map((y, i) => `${(i / (v.length - 1)) * 100},${24 - ((y - lo) / span) * 20}`).join(" ");
    return `<svg class="jv-spark" viewBox="0 0 100 26" preserveAspectRatio="none"><polyline points="${pts}" fill="none" stroke="${color}" stroke-width="1.4" vector-effect="non-scaling-stroke"/>
      <polygon points="0,26 ${pts} 100,26" fill="${alpha(color, 0.12)}"/></svg>`;
  }
  define("jv-stat", class extends Base {
    static get observedAttributes() { return ["value", "delta", "spark", "label", "unit"]; }
    init() { this.update(true); }
    update(first) {
      const raw = attr(this, "value", "");
      const n = parseFloat(String(raw).replace(/,/g, ""));
      const isNum = Number.isFinite(n) && /^[\s\d.,+-]+$/.test(raw);
      const dec = num(this, "decimals", isNum && String(raw).includes(".") ? String(raw).split(".")[1].length : 0);
      const delta = attr(this, "delta", "");
      const spark = attr(this, "spark", "");
      this.innerHTML = `<div class="jv-stat-label">${esc(attr(this, "label", ""))}</div>
        <div><span class="jv-stat-value">${isNum ? JV.fmt(first ? 0 : n, dec) : esc(raw)}</span><span class="jv-stat-unit">${esc(attr(this, "unit", ""))}</span></div>
        ${delta ? `<div class="jv-stat-delta ${/^-|down/.test(delta) ? "down" : "up"}">${esc(delta)}</div>` : ""}
        ${spark ? sparkline(spark.split(/[ ,]+/).map(Number), cssVar("accent")) : ""}`;
      if (isNum) countTo(this.querySelector(".jv-stat-value"), first ? 0 : n, n, dec, first ? 1100 : 1);
    }
    set value(v) { this.setAttribute("value", v); }
    get value() { return attr(this, "value", ""); }
  });

  function arc(cx, cy, r, a0, a1) {
    const p = a => [cx + r * Math.cos(a), cy + r * Math.sin(a)];
    const [x0, y0] = p(a0), [x1, y1] = p(a1);
    return `M${x0},${y0} A${r},${r} 0 ${a1 - a0 > Math.PI ? 1 : 0} 1 ${x1},${y1}`;
  }
  define("jv-gauge", class extends Base {
    static get observedAttributes() { return ["value", "max", "min", "label", "unit"]; }
    init() {
      if (this.hasAttribute("size")) this.style.setProperty("--size", attr(this, "size") + "px");
      this._shown = num(this, "min", 0);
      this.innerHTML = `<svg viewBox="0 0 120 104"></svg><div class="jv-gauge-label"></div>`;
      this.update();
    }
    update() {
      const min = num(this, "min", 0), max = num(this, "max", 100), v = num(this, "value", min);
      const warn = num(this, "warn", Infinity), alert = num(this, "alert", Infinity);
      const color = v >= alert ? cssVar("alert") : v >= warn ? cssVar("warn") : cssVar("accent");
      const a0 = Math.PI * 0.75, a1 = Math.PI * 2.25;
      const svg = this.querySelector("svg");
      const dec = num(this, "decimals", Math.abs(max - min) <= 10 ? 1 : 0);
      let ticks = "";
      for (let i = 0; i <= 30; i++) {
        const a = a0 + ((a1 - a0) * i) / 30, r1 = i % 5 ? 47 : 44;
        ticks += `<line x1="${60 + r1 * Math.cos(a)}" y1="${56 + r1 * Math.sin(a)}" x2="${60 + 50 * Math.cos(a)}" y2="${56 + 50 * Math.sin(a)}" stroke="${alpha(cssVar("accent"), i % 5 ? 0.25 : 0.6)}" stroke-width="1"/>`;
      }
      svg.innerHTML = `${ticks}<path d="${arc(60, 56, 38, a0, a1)}" fill="none" stroke="${alpha(color, 0.12)}" stroke-width="7"/>
        <path class="jv-g-val" d="" fill="none" stroke="${color}" stroke-width="7" stroke-linecap="butt" style="filter:drop-shadow(0 0 4px ${color})"/>
        <circle cx="60" cy="56" r="27" fill="none" stroke="${alpha(color, 0.25)}" stroke-dasharray="2 4"/>
        <text x="60" y="60" text-anchor="middle" font-family="${cssVar("mono")}" font-size="17" fill="${cssVar("text")}" class="jv-g-num"></text>
        <text x="60" y="74" text-anchor="middle" font-size="8" fill="${cssVar("dim")}" letter-spacing="1">${esc(attr(this, "unit", ""))}</text>`;
      this.querySelector(".jv-gauge-label").textContent = attr(this, "label", "");
      const path = svg.querySelector(".jv-g-val"), txt = svg.querySelector(".jv-g-num");
      const from = this._shown, start = performance.now();
      const run = now => {
        const k = Math.min(1, (now - start) / 900), e = 1 - Math.pow(1 - k, 3);
        const cur = from + (v - from) * e;
        const f = Math.max(0.0001, Math.min(1, (cur - min) / (max - min || 1)));
        path.setAttribute("d", arc(60, 56, 38, a0, a0 + (a1 - a0) * f));
        txt.textContent = JV.fmt(cur, dec);
        this._shown = cur;
        if (k < 1) requestAnimationFrame(run);
      };
      requestAnimationFrame(run);
    }
    set value(v) { this.setAttribute("value", v); }
    get value() { return num(this, "value", 0); }
  });

  define("jv-ring", class extends Base {
    static get observedAttributes() { return ["value", "max", "label"]; }
    init() { if (this.hasAttribute("size")) this.style.setProperty("--size", attr(this, "size") + "px"); this.update(); }
    update() {
      const max = num(this, "max", 100), v = num(this, "value", 0), f = Math.max(0, Math.min(1, v / (max || 1)));
      const color = attr(this, "color", null) || cssVar("accent"), C = 2 * Math.PI * 40;
      const text = attr(this, "text", Math.round(f * 100) + "%");
      this.innerHTML = `<svg viewBox="0 0 100 100"><circle cx="50" cy="50" r="40" fill="none" stroke="${alpha(color, 0.12)}" stroke-width="8"/>
        <circle cx="50" cy="50" r="40" fill="none" stroke="${color}" stroke-width="8" stroke-dasharray="${C}" stroke-dashoffset="${C}"
          transform="rotate(-90 50 50)" style="transition:stroke-dashoffset 1.2s cubic-bezier(.2,.8,.2,1);filter:drop-shadow(0 0 4px ${color})"/>
        <circle cx="50" cy="50" r="31" fill="none" stroke="${alpha(color, 0.3)}" stroke-dasharray="1 3"/>
        <text x="50" y="55" text-anchor="middle" font-family="${cssVar("mono")}" font-size="16" fill="${cssVar("text")}">${esc(text)}</text></svg>
        <div class="jv-ring-label">${esc(attr(this, "label", ""))}</div>`;
      const c = this.querySelectorAll("circle")[1];
      requestAnimationFrame(() => requestAnimationFrame(() => c.setAttribute("stroke-dashoffset", C * (1 - f))));
    }
    set value(v) { this.setAttribute("value", v); }
  });

  define("jv-bar", class extends Base {
    static get observedAttributes() { return ["value", "max", "label"]; }
    init() { this.update(); }
    update() {
      const max = num(this, "max", 100), v = num(this, "value", 0);
      const shown = attr(this, "text", JV.fmt(v) + (this.hasAttribute("unit") ? " " + attr(this, "unit") : ""));
      this.innerHTML = `<div class="jv-bar-top"><span>${esc(attr(this, "label", ""))}</span><span>${esc(shown)}</span></div>
        <div class="jv-bar-track"><div class="jv-bar-fill"></div></div>`;
      const fill = this.querySelector(".jv-bar-fill");
      if (this.hasAttribute("color")) fill.style.background = attr(this, "color");
      requestAnimationFrame(() => requestAnimationFrame(() => (fill.style.width = Math.max(0, Math.min(100, (v / (max || 1)) * 100)) + "%")));
    }
    set value(v) { this.setAttribute("value", v); }
  });

  // ---------------------------------------------------------------- charts
  let chartThemed = false;
  function themeCharts() {
    if (chartThemed || !window.Chart) return;
    chartThemed = true;
    Chart.defaults.color = cssVar("dim");
    Chart.defaults.font.family = cssVar("font");
    Chart.defaults.font.size = 11;
    Chart.defaults.borderColor = alpha(cssVar("accent"), 0.1);
    Chart.defaults.plugins.legend.labels.boxWidth = 10;
    Chart.defaults.plugins.tooltip.backgroundColor = cssVar("panel-solid");
    Chart.defaults.plugins.tooltip.borderColor = cssVar("line-strong");
    Chart.defaults.plugins.tooltip.borderWidth = 1;
    Chart.defaults.plugins.tooltip.titleColor = cssVar("accent");
    Chart.defaults.plugins.tooltip.bodyColor = cssVar("text");
    Chart.defaults.animation.duration = 900;
  }
  define("jv-chart", class extends Base {
    init() {
      if (!window.Chart) { report("Chart.js isn't loaded", "<jv-chart>"); return; }
      themeCharts();
      sized(this);
      const data = json(this, "data", null, true) || {};
      const labels = json(this, "labels", null) || data.labels || [];
      let series = json(this, "series", null) || data.series || [];
      if (!Array.isArray(series)) series = [series];
      if (series.length && typeof series[0] === "number") series = [{ name: attr(this, "label", ""), data: series }];
      this.innerHTML = "";
      const canvas = h("canvas");
      this.appendChild(canvas);
      this.render(canvas, labels, series, json(this, "options", {}));
    }
    render(canvas, labels, series, extra) {
      const type = attr(this, "type", "line");
      const kind = type === "area" ? "line" : type;
      const colors = palette();
      const ctx = canvas.getContext("2d");
      const round = kind === "doughnut" || kind === "pie" || kind === "polarArea";
      const datasets = series.map((s, i) => {
        const col = s.color || colors[i % colors.length];
        const ds = { label: s.name || s.label || "", data: s.data || [], type: s.type, borderColor: col, backgroundColor: alpha(col, 0.18), borderWidth: 1.6, pointRadius: 0, pointHoverRadius: 4, tension: 0.35 };
        if (type === "area" || s.fill) {
          const g = ctx.createLinearGradient(0, 0, 0, this.clientHeight || 220);
          g.addColorStop(0, alpha(col, 0.35)); g.addColorStop(1, alpha(col, 0));
          ds.backgroundColor = g; ds.fill = true;
        }
        if (kind === "bar") { ds.backgroundColor = alpha(col, 0.55); ds.borderWidth = 1; ds.borderRadius = 2; }
        if (round) { ds.backgroundColor = (s.data || []).map((_, j) => alpha(colors[j % colors.length], 0.75)); ds.borderColor = cssVar("bg"); ds.borderWidth = 2; }
        if (kind === "radar") { ds.pointRadius = 2; ds.tension = 0; ds.backgroundColor = alpha(col, 0.15); }
        if (kind === "scatter") { ds.pointRadius = 3; ds.backgroundColor = col; }
        return ds;
      });
      const stacked = this.hasAttribute("stacked");
      const options = {
        responsive: true, maintainAspectRatio: false,
        plugins: { legend: { display: series.length > 1 || round, position: round ? "right" : "top" } },
        interaction: { mode: "index", intersect: false },
      };
      if (!round && kind !== "radar") options.scales = { x: { stacked, grid: { display: false } }, y: { stacked, beginAtZero: this.hasAttribute("zero") } };
      if (kind === "radar") options.scales = { r: { angleLines: { color: alpha(cssVar("accent"), 0.15) }, grid: { color: alpha(cssVar("accent"), 0.12) }, pointLabels: { color: cssVar("text") }, ticks: { display: false } } };
      if (round) options.cutout = kind === "doughnut" ? "68%" : undefined;
      if (this.hasAttribute("xlabel") && options.scales && options.scales.x) options.scales.x.title = { display: true, text: attr(this, "xlabel") };
      if (this.hasAttribute("ylabel") && options.scales && options.scales.y) options.scales.y.title = { display: true, text: attr(this, "ylabel") };
      this.chart = new Chart(ctx, { type: kind, data: { labels, datasets }, options: Object.assign(options, extra || {}) });
    }
    setData(labels, series) {
      if (!this.chart) return;
      this.chart.data.labels = labels;
      (series || []).forEach((s, i) => { if (this.chart.data.datasets[i]) this.chart.data.datasets[i].data = s.data || s; });
      this.chart.update();
    }
    push(label, values) {
      if (!this.chart) return;
      const c = this.chart, keep = num(this, "window", 60);
      c.data.labels.push(label);
      [].concat(values).forEach((v, i) => c.data.datasets[i] && c.data.datasets[i].data.push(v));
      if (c.data.labels.length > keep) { c.data.labels.shift(); c.data.datasets.forEach(d => d.data.shift()); }
      c.update("none");
    }
  });

  // ---------------------------------------------------------------- tables, lists
  define("jv-table", class extends Base {
    init() {
      const data = json(this, "data", null, true) || {};
      let cols = json(this, "columns", null) || data.columns;
      let rows = json(this, "rows", null) || data.rows || [];
      if (!cols && rows.length && !Array.isArray(rows[0])) cols = Object.keys(rows[0]);
      cols = (cols || []).map(c => (typeof c === "string" ? { key: c, label: c } : c));
      rows = rows.map(r => (Array.isArray(r) ? r : cols.map(c => r[c.key])));
      this._cols = cols; this._rows = rows; this._sort = -1; this._asc = false;
      this.render();
    }
    render() {
      const cols = this._cols, rows = this._rows.slice();
      if (this._sort >= 0) {
        const k = this._sort, dir = this._asc ? 1 : -1;
        rows.sort((a, b) => { const x = a[k], y = b[k]; return (typeof x === "number" && typeof y === "number" ? x - y : String(x).localeCompare(String(y))) * dir; });
      }
      const isNum = i => rows.length && rows.every(r => r[i] == null || typeof r[i] === "number");
      this.innerHTML = `<table class="jv-table"><thead><tr>${cols.map((c, i) => `<th data-i="${i}" class="${(isNum(i) ? "num " : "") + (i === this._sort ? "sorted" + (this._asc ? " asc" : "") : "")}">${esc(c.label)}</th>`).join("")}</tr></thead>
        <tbody>${rows.map(r => `<tr>${r.map((v, i) => `<td class="${isNum(i) ? "num" : ""}">${typeof v === "number" ? JV.fmt(v, 2) : esc(v)}</td>`).join("")}</tr>`).join("")}</tbody></table>`;
      this.querySelectorAll("th").forEach(th => th.addEventListener("click", () => {
        const i = +th.dataset.i;
        this._asc = this._sort === i ? !this._asc : false;
        this._sort = i;
        this.render();
      }));
    }
    setRows(rows) { this._rows = rows; this.render(); }
  });

  const STATUS = { ok: "ok", done: "ok", good: "ok", warn: "warn", warning: "warn", alert: "alert", bad: "alert", error: "alert", info: "info" };
  define("jv-item", class extends Base {
    static get observedAttributes() { return ["label", "value", "sub", "status"]; }
    init() { this._extra = this.innerHTML.trim(); this.update(); }
    update() {
      const st = STATUS[attr(this, "status", "")];
      if (st) this.style.setProperty("--dot", cssVar(st));
      if (this.hasAttribute("color")) this.style.setProperty("--dot", attr(this, "color"));
      this.innerHTML = `<span class="jv-item-dot"></span><div class="jv-item-main"><div class="jv-item-label">${esc(attr(this, "label", ""))}</div>
        ${this.hasAttribute("sub") ? `<div class="jv-item-sub">${esc(attr(this, "sub"))}</div>` : ""}${this._extra || ""}</div>
        ${this.hasAttribute("value") ? `<span class="jv-item-value">${esc(attr(this, "value"))}</span>` : ""}`;
    }
  });
  define("jv-list", class extends Base {
    init() {
      const items = json(this, "items", null, true);
      if (!items) return;
      this.innerHTML = "";
      items.forEach(it => {
        const e = document.createElement("jv-item");
        ["label", "sub", "value", "status", "color"].forEach(k => it[k] != null && e.setAttribute(k, it[k]));
        this.appendChild(e);
      });
    }
  });

  define("jv-event", class extends Base {
    init() {
      const text = this.innerHTML.trim();
      this.innerHTML = `${this.hasAttribute("time") ? `<div class="jv-event-time">${esc(attr(this, "time"))}</div>` : ""}
        <div class="jv-event-title">${esc(attr(this, "title", attr(this, "label", "")))}</div>${text ? `<div class="jv-event-text">${text}</div>` : ""}`;
      this.removeAttribute("title");
    }
  });
  define("jv-timeline", class extends Base {
    init() {
      const events = json(this, "events", null, true);
      if (!events) return;
      this.innerHTML = "";
      events.forEach(ev => {
        const e = document.createElement("jv-event");
        ["time", "status"].forEach(k => ev[k] != null && e.setAttribute(k, ev[k]));
        e.setAttribute("label", ev.title || ev.label || "");
        if (ev.text) e.textContent = ev.text;
        this.appendChild(e);
      });
    }
  });

  define("jv-log", class extends Base {
    init() {
      sized(this);
      let lines = json(this, "lines", null, true);
      if (!lines) lines = this.textContent.split("\n").map(s => s.trim()).filter(Boolean);
      this.innerHTML = "";
      const speed = num(this, "speed", 40), loop = this.hasAttribute("loop");
      let li = 0;
      const next = () => {
        if (li >= lines.length) { if (!loop) return; li = 0; this.innerHTML = ""; }
        const row = h("div", "jv-log-line"), caret = h("span", "jv-caret");
        this.appendChild(row);
        const text = String(lines[li++]);
        let i = 0;
        const step = () => {
          row.textContent = text.slice(0, ++i); row.appendChild(caret);
          this.scrollTop = this.scrollHeight;
          if (i < text.length) setTimeout(step, 1000 / speed);
          else { caret.remove(); setTimeout(next, 250 + Math.random() * 500); }
        };
        step();
      };
      next();
    }
    add(line) { const row = h("div", "jv-log-line"); row.textContent = line; this.appendChild(row); this.scrollTop = this.scrollHeight; }
  });

  define("jv-tabs", class extends Base {
    init() {
      const tabs = [...this.querySelectorAll(":scope > jv-tab")];
      const bar = h("div", "jv-tabbar");
      tabs.forEach((t, i) => {
        const b = h("button", "", esc(t.getAttribute("label") || t.getAttribute("title") || "Tab " + (i + 1)));
        t.removeAttribute("title");
        b.addEventListener("click", () => this.show(i));
        bar.appendChild(b);
      });
      this.prepend(bar);
      this._tabs = tabs; this._buttons = [...bar.children];
      this.show(0);
    }
    show(i) {
      this._tabs.forEach((t, j) => t.classList.toggle("on", i === j));
      this._buttons.forEach((b, j) => b.classList.toggle("on", i === j));
      // Charts and maps measure themselves; a hidden tab had no size.
      window.dispatchEvent(new Event("resize"));
    }
  });
  define("jv-tab", class extends Base {});

  define("jv-clock", class extends Base {
    init() {
      const zone = attr(this, "zone", undefined);
      const t = () => { try { this.textContent = new Date().toLocaleTimeString(undefined, { hour12: false, timeZone: zone }); } catch (e) { this.textContent = new Date().toLocaleTimeString(); } };
      t(); setInterval(t, 1000);
    }
  });
  define("jv-countdown", class extends Base {
    init() {
      const to = new Date(attr(this, "to", "")).getTime();
      const pad = n => String(n).padStart(2, "0");
      const t = () => {
        let s = Math.max(0, Math.floor((to - Date.now()) / 1000));
        const d = Math.floor(s / 86400); s %= 86400;
        this.textContent = (d ? d + "d " : "") + pad(Math.floor(s / 3600)) + ":" + pad(Math.floor((s % 3600) / 60)) + ":" + pad(s % 60);
      };
      if (!Number.isFinite(to)) { report("bad 'to' date", "<jv-countdown>"); return; }
      t(); setInterval(t, 1000);
    }
  });

  // ---------------------------------------------------------------- canvases
  function canvasIn(el) {
    sized(el);
    el.innerHTML = "";
    const c = h("canvas");
    el.appendChild(c);
    const g = c.getContext("2d");
    const fit = () => { const dpr = Math.min(1.5, devicePixelRatio || 1); c.width = Math.max(1, el.clientWidth * dpr); c.height = Math.max(1, el.clientHeight * dpr); };
    fit();
    new ResizeObserver(fit).observe(el);
    return [c, g];
  }
  define("jv-radar", class extends Base {
    init() {
      const [c, g] = canvasIn(this);
      let blips = json(this, "blips", null, true);
      if (!blips) blips = Array.from({ length: num(this, "count", 7) }, () => ({ a: Math.random() * 360, r: 0.2 + Math.random() * 0.75 }));
      blips.forEach(b => (b.glow = 0));
      const speed = num(this, "speed", 60);
      let ang = 0;
      JV.tick((t, dt) => {
        const w = c.width, ht = c.height, R = Math.min(w, ht) / 2 - 4, cx = w / 2, cy = ht / 2;
        const col = cssVar("accent-rgb") || "0,229,255";
        g.clearRect(0, 0, w, ht);
        g.strokeStyle = `rgba(${col},0.25)`; g.lineWidth = 1;
        for (let i = 1; i <= 4; i++) { g.beginPath(); g.arc(cx, cy, (R * i) / 4, 0, 6.283); g.stroke(); }
        g.beginPath(); g.moveTo(cx - R, cy); g.lineTo(cx + R, cy); g.moveTo(cx, cy - R); g.lineTo(cx, cy + R); g.stroke();
        ang = (ang + speed * dt) % 360;
        const a = (ang * Math.PI) / 180;
        for (let k = 0; k < 40; k++) {
          const aa = a - k * 0.018;
          g.strokeStyle = `rgba(${col},${0.5 * (1 - k / 40)})`;
          g.beginPath(); g.moveTo(cx, cy); g.lineTo(cx + R * Math.cos(aa), cy + R * Math.sin(aa)); g.stroke();
        }
        blips.forEach(b => {
          const ba = (((b.a % 360) + 360) % 360);
          const diff = (ang - ba + 360) % 360;
          if (diff < 4) b.glow = 1;
          b.glow = Math.max(0.3, b.glow - dt * 0.35);
          const bx = cx + R * b.r * Math.cos((ba * Math.PI) / 180), by = cy + R * b.r * Math.sin((ba * Math.PI) / 180);
          g.fillStyle = b.color || `rgba(${col},${b.glow})`;
          g.globalAlpha = b.color ? b.glow : 1;
          g.shadowColor = `rgba(${col},1)`; g.shadowBlur = 10 * b.glow;
          g.beginPath(); g.arc(bx, by, 3.6 * (window.devicePixelRatio || 1), 0, 6.283); g.fill();
          g.shadowBlur = 0;
          g.globalAlpha = 1;
          if (b.label && b.glow > 0.3) { g.fillStyle = `rgba(${col},${b.glow})`; g.font = `${11 * (devicePixelRatio || 1)}px ${cssVar("mono")}`; g.fillText(b.label, bx + 6, by - 6); }
        });
      });
    }
  });
  define("jv-wave", class extends Base {
    init() {
      const [c, g] = canvasIn(this);
      const bars = attr(this, "mode", "wave") === "bars";
      const amp = num(this, "amp", 0.7);
      JV.tick(t => {
        const w = c.width, ht = c.height, col = cssVar("accent");
        g.clearRect(0, 0, w, ht);
        if (bars) {
          const n = 48, bw = w / n;
          for (let i = 0; i < n; i++) {
            const v = Math.abs(Math.sin(t * 3 + i * 0.55) * Math.sin(t * 1.3 + i * 0.21)) * amp + 0.05;
            g.fillStyle = alpha(col, 0.35 + v * 0.6);
            g.fillRect(i * bw + 1, ht - v * ht, bw - 2, v * ht);
          }
          return;
        }
        [[1, 0.9], [0.6, 0.35], [0.35, 0.18]].forEach(([k, a], j) => {
          g.strokeStyle = alpha(col, a); g.lineWidth = j ? 1 : 1.6; g.beginPath();
          for (let x = 0; x <= w; x += 3) {
            const p = x / w;
            const y = ht / 2 + Math.sin(p * 18 + t * 4 * k + j) * Math.sin(p * 3.1 + t * 0.7) * ht * 0.32 * amp * k + Math.sin(p * 61 + t * 9) * ht * 0.03;
            x ? g.lineTo(x, y) : g.moveTo(x, y);
          }
          g.stroke();
        });
      });
    }
  });

  // ---------------------------------------------------------------- 3D scenes
  function glowTexture(THREE) {
    const c = document.createElement("canvas"); c.width = c.height = 64;
    const g = c.getContext("2d"), grad = g.createRadialGradient(32, 32, 0, 32, 32, 32);
    grad.addColorStop(0, "rgba(255,255,255,1)"); grad.addColorStop(0.25, "rgba(255,255,255,0.55)"); grad.addColorStop(1, "rgba(255,255,255,0)");
    g.fillStyle = grad; g.fillRect(0, 0, 64, 64);
    return new THREE.CanvasTexture(c);
  }
  /* JV.scene(el, setup): a Three.js scene in el, sized to it, with orbit
     controls. setup({THREE, scene, camera, renderer, controls, glow, color, el})
     may return tick(t, dt), called every frame while the scene is on screen. */
  JV.scene = function (el, setup) {
    const THREE = window.THREE;
    if (!THREE) { report("three.js isn't loaded", "JV.scene"); return null; }
    el.innerHTML = "";
    const renderer = new THREE.WebGLRenderer({ antialias: true, alpha: true });
    renderer.setPixelRatio(Math.min(1.5, devicePixelRatio || 1));
    el.appendChild(renderer.domElement);
    const scene = new THREE.Scene();
    const camera = new THREE.PerspectiveCamera(50, 1, 0.1, 2000);
    camera.position.set(0, 1.2, 6);
    let controls = null;
    if (THREE.OrbitControls) {
      controls = new THREE.OrbitControls(camera, renderer.domElement);
      controls.enableDamping = true;
      controls.autoRotate = el.getAttribute("autorotate") !== "false";
      controls.autoRotateSpeed = 0.8;
      controls.enableZoom = el.getAttribute("zoom") !== "false";
    }
    const fit = () => { const w = el.clientWidth || 300, ht = el.clientHeight || 200; renderer.setSize(w, ht, false); camera.aspect = w / ht; camera.updateProjectionMatrix(); };
    fit();
    new ResizeObserver(fit).observe(el);
    const tex = glowTexture(THREE);
    const color = new THREE.Color((el.getAttribute("color") || cssVar("accent") || "#00e5ff").trim());
    const glow = (col, size) => {
      const s = new THREE.Sprite(new THREE.SpriteMaterial({ map: tex, color: col || color, blending: THREE.AdditiveBlending, depthWrite: false, transparent: true }));
      s.scale.setScalar(size || 1);
      return s;
    };
    // Soft default lights: lit materials (Phong, Standard) are black without
    // any (a designer's "neural core" was, 10 Dec). Basic materials ignore them.
    scene.add(new THREE.AmbientLight(0xffffff, 0.55));
    const key = new THREE.PointLight(color, 1.3, 0);
    key.position.set(4, 5, 6);
    const rim = new THREE.DirectionalLight(0x4d7cff, 0.6);
    rim.position.set(-5, -2, -4);
    scene.add(key, rim);
    const api = { THREE, scene, camera, renderer, controls, glow, color, el };
    let tick = null;
    try { tick = setup(api); } catch (e) { report(e, "scene setup"); }
    let visible = true;
    new IntersectionObserver(es => (visible = es[0].isIntersecting)).observe(el);
    JV.tick((t, dt) => {
      if (!visible) return;
      if (tick) tick(t, dt);
      if (controls) controls.update();
      renderer.render(scene, camera);
    });
    el.three = api;
    return api;
  };

  const PRESETS = {
    reactor({ THREE, scene, glow, color, camera }) {
      camera.position.set(0, 0.6, 6.5);
      const add = (geo, opacity, wire) => { const m = new THREE.Mesh(geo, new THREE.MeshBasicMaterial({ color, wireframe: !!wire, transparent: true, opacity, blending: THREE.AdditiveBlending, depthWrite: false })); scene.add(m); return m; };
      const core = add(new THREE.SphereGeometry(0.55, 32, 32), 0.9);
      scene.add(glow(color, 3.2));
      const rings = [1.1, 1.55, 2.05].map((r, i) => { const m = add(new THREE.TorusGeometry(r, 0.025 + i * 0.008, 8, 120), 0.75); m.rotation.x = Math.PI / 2 + i * 0.35; return m; });
      const seg = new THREE.Group();
      for (let i = 0; i < 12; i++) { const b = add(new THREE.BoxGeometry(0.22, 0.08, 0.05), 0.85); const a = (i / 12) * Math.PI * 2; b.position.set(Math.cos(a) * 1.32, Math.sin(a) * 1.32, 0); b.rotation.z = a; scene.remove(b); seg.add(b); }
      scene.add(seg);
      const shell = add(new THREE.IcosahedronGeometry(2.6, 1), 0.12, true);
      const pts = new THREE.BufferGeometry(), N = 700, pos = new Float32Array(N * 3);
      for (let i = 0; i < N; i++) { const r = 2.2 + Math.random() * 1.6, a = Math.random() * 6.283, y = (Math.random() - 0.5) * 0.5; pos.set([Math.cos(a) * r, y, Math.sin(a) * r], i * 3); }
      pts.setAttribute("position", new THREE.BufferAttribute(pos, 3));
      const dust = new THREE.Points(pts, new THREE.PointsMaterial({ color, size: 0.03, transparent: true, opacity: 0.7, blending: THREE.AdditiveBlending, depthWrite: false }));
      scene.add(dust);
      return (t, dt) => {
        core.scale.setScalar(1 + Math.sin(t * 3) * 0.05);
        rings.forEach((r, i) => (r.rotation.z += dt * (0.4 + i * 0.25) * (i % 2 ? -1 : 1)));
        seg.rotation.z -= dt * 0.5;
        shell.rotation.y += dt * 0.08; shell.rotation.x += dt * 0.03;
        dust.rotation.y += dt * 0.12;
      };
    },
    globe({ THREE, scene, glow, color, el, camera }) {
      camera.position.set(0, 0.8, 5.4);
      const g = new THREE.Group(); scene.add(g);
      const R = 1.8;
      g.add(new THREE.Mesh(new THREE.SphereGeometry(R * 0.995, 48, 48), new THREE.MeshBasicMaterial({ color: 0x02121c, transparent: true, opacity: 0.85 })));
      const lines = [];
      for (let lat = -75; lat <= 75; lat += 15) for (let lon = 0; lon < 360; lon += 4) { lines.push(ll(lat, lon), ll(lat, lon + 4)); }
      for (let lon = 0; lon < 360; lon += 20) for (let lat = -88; lat < 88; lat += 4) { lines.push(ll(lat, lon), ll(lat + 4, lon)); }
      function ll(lat, lon, r) { const p = (90 - lat) * Math.PI / 180, q = (lon + 180) * Math.PI / 180, rr = r || R; return new THREE.Vector3(-rr * Math.sin(p) * Math.cos(q), rr * Math.cos(p), rr * Math.sin(p) * Math.sin(q)); }
      g.add(new THREE.LineSegments(new THREE.BufferGeometry().setFromPoints(lines), new THREE.LineBasicMaterial({ color, transparent: true, opacity: 0.22 })));
      const points = json(el, "points", null, true) || [];
      let prev = null;
      points.forEach(pt => {
        const v = ll(pt.lat, pt.lon, R * 1.01);
        const s = glow(new THREE.Color(pt.color || color), 0.32); s.position.copy(v); g.add(s);
        if (prev && el.getAttribute("arcs") !== "false") {
          const mid = prev.clone().add(v).multiplyScalar(0.5).normalize().multiplyScalar(R * 1.35);
          const curve = new THREE.QuadraticBezierCurve3(prev, mid, v);
          g.add(new THREE.Line(new THREE.BufferGeometry().setFromPoints(curve.getPoints(48)), new THREE.LineBasicMaterial({ color, transparent: true, opacity: 0.8 })));
        }
        prev = v;
      });
      const ring = new THREE.Mesh(new THREE.TorusGeometry(R * 1.35, 0.006, 6, 160), new THREE.MeshBasicMaterial({ color, transparent: true, opacity: 0.4 }));
      ring.rotation.x = Math.PI / 2.3; scene.add(ring);
      scene.add(glow(color, R * 3.4));
      return (t, dt) => { g.rotation.y += dt * 0.12; ring.rotation.z += dt * 0.2; };
    },
    wireframe({ THREE, scene, color, el }) {
      const shapes = { torusknot: () => new THREE.TorusKnotGeometry(1.1, 0.32, 140, 16), icosahedron: () => new THREE.IcosahedronGeometry(1.6, 1), box: () => new THREE.BoxGeometry(2, 2, 2, 3, 3, 3), sphere: () => new THREE.SphereGeometry(1.6, 24, 16), torus: () => new THREE.TorusGeometry(1.3, 0.45, 20, 60), octahedron: () => new THREE.OctahedronGeometry(1.7, 0) };
      const geo = (shapes[(el.getAttribute("shape") || "torusknot").toLowerCase()] || shapes.torusknot)();
      const m = new THREE.Mesh(geo, new THREE.MeshBasicMaterial({ color, transparent: true, opacity: 0.08, blending: THREE.AdditiveBlending, depthWrite: false }));
      const e = new THREE.LineSegments(new THREE.EdgesGeometry(geo, 1), new THREE.LineBasicMaterial({ color, transparent: true, opacity: 0.85 }));
      const grp = new THREE.Group(); grp.add(m, e); scene.add(grp);
      return (t, dt) => { grp.rotation.y += dt * 0.35; grp.rotation.x = Math.sin(t * 0.4) * 0.3; };
    },
    particles({ THREE, scene, color, camera }) {
      camera.position.set(0, 3.2, 5.5);
      const N = 9000, pos = new Float32Array(N * 3), col = new Float32Array(N * 3), inner = color.clone(), outer = new THREE.Color(cssVar("accent-2") || "#4d7cff");
      for (let i = 0; i < N; i++) {
        const r = Math.pow(Math.random(), 1.6) * 4, arm = (i % 3) * (Math.PI * 2 / 3), a = arm + r * 1.4 + (Math.random() - 0.5) * 0.5;
        pos.set([Math.cos(a) * r, (Math.random() - 0.5) * 0.25 * (1 - r / 4.5), Math.sin(a) * r], i * 3);
        const c = inner.clone().lerp(outer, r / 4); col.set([c.r, c.g, c.b], i * 3);
      }
      const geo = new THREE.BufferGeometry();
      geo.setAttribute("position", new THREE.BufferAttribute(pos, 3)); geo.setAttribute("color", new THREE.BufferAttribute(col, 3));
      const p = new THREE.Points(geo, new THREE.PointsMaterial({ size: 0.025, vertexColors: true, transparent: true, blending: THREE.AdditiveBlending, depthWrite: false }));
      scene.add(p);
      return (t, dt) => (p.rotation.y += dt * 0.08);
    },
    terrain({ THREE, scene, color, camera, controls }) {
      camera.position.set(0, 2.2, 6);
      if (controls) controls.autoRotate = false;
      const geo = new THREE.PlaneGeometry(20, 20, 70, 70); geo.rotateX(-Math.PI / 2);
      const mesh = new THREE.Mesh(geo, new THREE.MeshBasicMaterial({ color, wireframe: true, transparent: true, opacity: 0.45 }));
      scene.add(mesh);
      scene.fog = new THREE.Fog(0x02070d, 4, 16);
      const pos = geo.attributes.position, base = Float32Array.from(pos.array);
      return t => {
        for (let i = 0; i < pos.count; i++) {
          const x = base[i * 3], z = base[i * 3 + 2] + (t * 1.5) % 20;
          pos.array[i * 3 + 1] = Math.sin(x * 0.6 + z * 0.4) * 0.45 + Math.sin(x * 1.7 - z * 1.1) * 0.15 + Math.max(0, Math.sin(z * 0.25)) * Math.abs(x) * 0.12;
        }
        pos.needsUpdate = true;
      };
    },
  };
  JV.presets = PRESETS;
  define("jv-scene", class extends Base {
    init() {
      sized(this);
      const preset = PRESETS[(attr(this, "preset", "reactor") || "").toLowerCase()];
      if (!preset) { report("unknown preset '" + attr(this, "preset") + "'", "<jv-scene>"); return; }
      JV.scene(this, preset);
    }
  });

  // ---------------------------------------------------------------- maps
  const TILES = {
    // Keyless from a local page, all Esri: CARTO's basemaps answer "API KEY
    // REQUIRED" (10 Dec); OpenStreetMap's own tiles came back "Access blocked:
    // App is not following the tile usage policy" in JARVIS's window (11 Dec;
    // a page from file:// sends no Referer), and OpenTopoMap didn't answer.
    dark: { url: "https://server.arcgisonline.com/ArcGIS/rest/services/Canvas/World_Dark_Gray_Base/MapServer/tile/{z}/{y}/{x}", max: 16,
      attr: "Tiles &copy; Esri &mdash; Esri, HERE, Garmin, &copy; OpenStreetMap contributors",
      labels: "https://server.arcgisonline.com/ArcGIS/rest/services/Canvas/World_Dark_Gray_Reference/MapServer/tile/{z}/{y}/{x}" },
    street: { url: "https://server.arcgisonline.com/ArcGIS/rest/services/World_Street_Map/MapServer/tile/{z}/{y}/{x}", max: 18,
      attr: "Tiles &copy; Esri &mdash; Esri, HERE, Garmin, USGS, &copy; OpenStreetMap contributors" },
    terrain: { url: "https://server.arcgisonline.com/ArcGIS/rest/services/World_Topo_Map/MapServer/tile/{z}/{y}/{x}", max: 18,
      attr: "Tiles &copy; Esri &mdash; Esri, HERE, Garmin, USGS, NGA, &copy; OpenStreetMap contributors" },
    satellite: { url: "https://server.arcgisonline.com/ArcGIS/rest/services/World_Imagery/MapServer/tile/{z}/{y}/{x}", max: 19, attr: "Imagery &copy; Esri, Maxar, Earthstar Geographics",
      labels: "https://server.arcgisonline.com/ArcGIS/rest/services/Reference/World_Boundaries_and_Places/MapServer/tile/{z}/{y}/{x}" },
  };
  // What each kind of place looks like: colour, one-letter mark, name.
  const KINDS = {
    fuel: ["#ffb300", "F", "Fuel"], food: ["#3dff9a", "R", "Food"], hospital: ["#ff3d5a", "H", "Hospital"],
    clinic: ["#ff7a8f", "C", "Clinic"], water: ["#3db8ff", "W", "Water"], village: ["#c9b8ff", "v", "Village"],
    town: ["#e6dcff", "T", "Town"], city: ["#ffffff", "C", "City"], stay: ["#ff8fd8", "S", "Stay"],
    stop: ["#00e5ff", "", "Stop"], start: ["#3dff9a", "A", "Start"], end: ["#ff3d5a", "B", "End"], poi: ["#00e5ff", "", "Place"],
  };
  JV.kinds = KINDS;
  function popupHtml(p) {
    const k = KINDS[p.kind] || KINDS.poi;
    const rows = [];
    if (p.km != null) rows.push(`${JV.fmt(p.km, 0)} km along the route` + (p.off != null ? ` &middot; ${p.off < 1 ? Math.round(p.off * 1000) + " m" : JV.fmt(p.off, 1) + " km"} off it` : ""));
    if (p.detail) rows.push(esc(p.detail));
    return `<b>${esc(p.name || k[2])}</b><div class="jv-dim" style="font-size:11px;letter-spacing:.12em;text-transform:uppercase">${esc(k[2])}</div>${rows.map(r => `<div>${r}</div>`).join("")}`;
  }
  define("jv-map", class extends Base {
    init() {
      if (!window.L) { report("Leaflet isn't loaded", "<jv-map>"); return; }
      sized(this);
      const data = json(this, "data", null, true);
      this.innerHTML = "";
      const box = h("div"); box.style.cssText = "position:absolute;inset:0";
      this.appendChild(box);
      const center = (attr(this, "center", "20,78") || "").split(",").map(Number);
      const map = (this.map = L.map(box, { zoomControl: true, worldCopyJump: true, preferCanvas: false }).setView(center, num(this, "zoom", 5)));
      this._canvas = L.canvas({ padding: 0.4 });
      this._groups = {};
      this._counts = {};
      this._shown = new Set();
      const offered = (attr(this, "layers", "dark,street,terrain,satellite") || "").split(",").map(s => s.trim()).filter(s => TILES[s]);
      this.layer(attr(this, "layer", offered[0] || "dark"));
      if (offered.length > 1) {
        const bar = h("div", "jv-layers");
        offered.forEach(name => { const b = h("button", "", name); b.dataset.layer = name; b.onclick = () => this.layer(name); bar.appendChild(b); });
        this.appendChild(bar);
        L.DomEvent.disableClickPropagation(bar);
        this._layerBar = bar;
        this._markLayer();
      }
      new ResizeObserver(() => map.invalidateSize()).observe(this);
      if (data) this.setData(data);
    }
    layer(name) {
      const t = TILES[name] || TILES.dark;
      if (this._tiles) this.map.removeLayer(this._tiles);
      if (this._labels) { this.map.removeLayer(this._labels); this._labels = null; }
      this._tiles = L.tileLayer(t.url, { subdomains: t.sub || "abc", maxZoom: t.max, attribution: t.attr, detectRetina: false }).addTo(this.map);
      if (t.labels) this._labels = L.tileLayer(t.labels, { maxZoom: t.max, opacity: 0.85 }).addTo(this.map);
      this._tiles.bringToBack();
      this.classList.toggle("jv-dark-tiles", name === "dark");
      this._layer = name;
      this._markLayer();
    }
    _markLayer() { if (this._layerBar) [...this._layerBar.children].forEach(b => b.classList.toggle("on", b.dataset.layer === this._layer)); }
    // data: {route: {coordinates: [[lon, lat], ...]} or [[lat, lon], ...], places: [...], markers: [...], gmaps: url}
    setData(data) {
      const map = this.map;
      if (!map || !data) return;
      if (data.route) this.route(data.route);
      (data.markers || []).forEach(m => this.pin(m));
      if (data.places) this.addPlaces(data.places);
      if (data.gmaps) this.googleButton(data.gmaps);
      if (this._route) map.fitBounds(this._route.getBounds(), { padding: [30, 30] });
      else if (data.places && data.places.length) map.fitBounds(L.latLngBounds(data.places.map(p => [p.lat, p.lon])), { padding: [30, 30] });
    }
    // A route: [[lat, lon], ...], {latlngs: [[lat, lon], ...]}, or GeoJSON
    // ({type: "LineString", coordinates: [[lon, lat], ...]}).
    route(r) {
      const coords = Array.isArray(r) ? r : r.latlngs ? r.latlngs : (r.coordinates || []).map(c => [c[1], c[0]]);
      const color = cssVar("accent") || "#00e5ff";
      if (this._routeGlow) { this.map.removeLayer(this._routeGlow); this.map.removeLayer(this._route); }
      this._routeGlow = L.polyline(coords, { color, weight: 10, opacity: 0.18 }).addTo(this.map);
      this._route = L.polyline(coords, { color, weight: 3.5, opacity: 0.95, className: "jv-route" }).addTo(this.map);
      return this._route;
    }
    pin(m) {
      const k = KINDS[m.kind] || KINDS.stop;
      const label = m.label != null ? m.label : k[1];
      const icon = L.divIcon({ className: "", html: `<div class="jv-pin" style="--c:${m.color || k[0]}"><span>${esc(label)}</span></div>`, iconSize: [24, 24], iconAnchor: [12, 24], popupAnchor: [0, -24] });
      return L.marker([m.lat, m.lon], { icon, zIndexOffset: 1000 }).addTo(this.map).bindPopup(popupHtml(m));
    }
    addPlaces(list) {
      (list || []).forEach(p => {
        if (!Number.isFinite(p.lat) || !Number.isFinite(p.lon)) return;
        const kind = KINDS[p.kind] ? p.kind : "poi";
        if (!this._groups[kind]) { this._groups[kind] = L.layerGroup().addTo(this.map); this._shown.add(kind); }
        const k = KINDS[kind];
        L.circleMarker([p.lat, p.lon], { renderer: this._canvas, radius: kind === "village" ? 3.5 : 5.5, color: "#000", weight: 1, fillColor: k[0], fillOpacity: 0.95 })
          .bindPopup(popupHtml(p)).on("click", () => this.dispatchEvent(new CustomEvent("jv-place", { detail: p, bubbles: true })))
          .addTo(this._groups[kind]);
        this._counts[kind] = (this._counts[kind] || 0) + 1;
      });
      if (attr(this, "chips", "true") !== "false") this._chips();
      this.dispatchEvent(new CustomEvent("jv-places", { detail: { counts: this._counts }, bubbles: true }));
    }
    toggle(kind, on) {
      const g = this._groups[kind];
      if (!g) return;
      const show = on == null ? !this._shown.has(kind) : on;
      if (show) { g.addTo(this.map); this._shown.add(kind); } else { this.map.removeLayer(g); this._shown.delete(kind); }
      if (attr(this, "chips", "true") !== "false") this._chips();
    }
    _chips() {
      let bar = this.querySelector(".jv-map-chips");
      if (!bar) {
        bar = h("div", "jv-chips jv-map-chips");
        bar.style.cssText = "position:absolute;left:54px;top:10px;z-index:500;max-width:calc(100% - 330px)";
        this.appendChild(bar);
        L.DomEvent.disableClickPropagation(bar);
      }
      bar.innerHTML = "";
      Object.keys(this._counts).forEach(kind => {
        const k = KINDS[kind] || KINDS.poi, chip = h("span", "jv-chip" + (this._shown.has(kind) ? "" : " off"), `${esc(k[2])}<b>${this._counts[kind]}</b>`);
        chip.style.setProperty("--c", k[0]);
        chip.onclick = () => this.toggle(kind);
        bar.appendChild(chip);
      });
    }
    focus(lat, lon, zoom) { if (this.map) this.map.flyTo([lat, lon], zoom || 14, { duration: 0.8 }); }
    googleButton(url) {
      const a = h("a", "jv-button", "Open in Google Maps");
      a.href = url; a.target = "_blank"; a.rel = "noopener";
      a.style.cssText = "position:absolute;left:10px;bottom:22px;z-index:500;background:rgba(2,7,13,.85)";
      this.appendChild(a);
    }
  });

  // Moving dashes along a route line.
  const style = document.createElement("style");
  style.textContent = ".jv-route{stroke-dasharray:14 10;animation:jv-flow 1.6s linear infinite}@keyframes jv-flow{to{stroke-dashoffset:-24}}";
  document.head.appendChild(style);
})();
