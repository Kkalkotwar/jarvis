/* What's beside the brain while nothing is running (core/home.py): quiet words, no
   boxes. Only what's known is there; what doesn't fit goes from the end. */
(function () {
  "use strict";
  const $ = id => document.getElementById(id), B = document.body, left = $("home"), right = $("recent");
  const make = (tag, cls, text) => { const e = document.createElement(tag); if (cls) e.className = cls; if (text != null) e.textContent = text; return e; };
  let was = "null";
  function rows(title, items, none) {
    const s = make("section"); s.append(make("h2", "", title));
    if (!items.length) { s.append(make("p", "quiet", none)); return s; }
    const ol = s.appendChild(make("ol", "rows"));
    items.forEach(i => { const li = ol.appendChild(make("li", i.state)); if (i.when) li.append(make("small", "", i.when)); li.append(make("b", "", i.text)); if (i.note) li.append(make("span", "", i.note)); });
    return s;
  }
  function set(h) {
    const now = JSON.stringify(h || null); if (now === was) return; was = now; h = h || {};
    left.textContent = right.textContent = "";
    if (h.weather) {
      const w = h.weather, s = left.appendChild(make("section", "sky")), more = make("div");
      s.append(make("strong", "", w.now + "°"), more); more.append(make("b", "", w.about || w.title));
      more.append(make("span", "", [w.about && w.title, w.max != null && w.min + "° to " + w.max + "°"].filter(Boolean).join(", ")));
    }
    if (h.today) left.append(rows("Coming up", h.today, "Nothing in the calendar for the next day."));
    if (h.reminders) right.append(rows("Reminders", h.reminders));
    if (h.asked) right.append(rows("You asked", h.asked.map(text => ({ text }))));
    if (h.battery) right.append(make("p", "quiet", "Battery " + h.battery.percent + "%" + (h.battery.plugged ? ", charging or full" : "")));
    window.hud.fit();
  }
  function fit() {                              // shell.js, after the panels: is there room, and for how much
    const has = c => B.classList.contains(c), room = !has("card") && has("nowork") && !has("wholecard");
    const beside = !has("withcards") || !["tight", "small", "far", "tall"].some(has);
    B.classList.toggle("athome", room && beside && !!(left.firstChild || right.firstChild));
    if (!has("athome")) return;
    for (const side of [left, right]) {
      const all = [...side.querySelectorAll("li, section, p")]; all.forEach(e => { e.hidden = false; });
      if (!side.offsetWidth) continue;
      const lists = [...side.querySelectorAll("li")];
      while (side.scrollHeight > side.clientHeight + 1 && lists.length) {        // the longest list gives way first
        const open = [...side.querySelectorAll("ol")].map(o => [...o.children].filter(l => !l.hidden)).filter(l => l.length).sort((a, b) => b.length - a.length)[0];
        if (!open) break; open[open.length - 1].hidden = true; if (open.length === 1) open[0].closest("section").hidden = true;
      }
    }
  }
  window.hud.home = { set, fit };
})();
