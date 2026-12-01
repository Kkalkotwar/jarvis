"""Lets JARVIS actually show things — 3D models, charts, generated UIs —
in a dedicated window, not just describe them in words.

Everything shown is also saved to data/visuals/ so it can be refined later
("make it lighter", "widen the wingspan") instead of regenerated from
scratch — the conversation's context window eventually trims away the
original HTML, the files don't.

jarvis.py's entry point keeps pywebview's event loop running on the main
thread for the whole session (it must — pywebview refuses anything else),
so by the time this runs, webview.create_window() just works."""

from __future__ import annotations

import re
from pathlib import Path

from core.config import Config
from skills.registry import integer, obj, s

_cfg = Config()

# Brain._run_tool() caps tool results at 12,000 chars. Stay under it so a
# source read is never silently cut in half — a truncated HTML document
# would produce broken output on the next edit.
MAX_SOURCE_CHARS = 11000


def _visuals_dir() -> Path:
    d = _cfg.data_dir / "visuals"
    d.mkdir(parents=True, exist_ok=True)
    return d


def _slug(text: str) -> str:
    out = re.sub(r"[^a-z0-9]+", "-", (text or "").lower()).strip("-")
    return out or "untitled"


def show_visual(html: str, title: str = "JARVIS Display", name: str = "",
                width: int = 1000, height: int = 750) -> str:
    """Render self-contained HTML (inline CSS/JS; you may pull in CDN
    libraries like Three.js for 3D or Chart.js for graphs via <script src>)
    in its own dedicated window. Use for anything visual: 3D models,
    diagrams, charts, generated UIs, mockups, small games. Write fully
    self-contained HTML — no external file dependencies except CDN scripts.
    Default to a dark, sci-fi HUD aesthetic (near-black background, neon
    cyan/blue glowing accents, monospace font, subtle grid lines) unless
    asked for something else. Everything you show here is saved and can be
    refined later — pass the same 'name' to replace an earlier version."""
    try:
        import webview

        handle = _slug(name or title)
        (_visuals_dir() / f"{handle}.html").write_text(html, encoding="utf-8")

        webview.create_window(title, html=html, width=width, height=height,
                              background_color="#000000")
        return (f"Displayed, saved as '{handle}'. To refine it later: "
                f"read_visual('{handle}'), edit that source, then show_visual "
                f"again with name='{handle}'.")
    except Exception as e:
        return f"Couldn't display that: {e}"


def list_visuals() -> str:
    """List the visuals you've already built and saved, by name. Use this
    when the user refers back to something you made earlier."""
    items = sorted(_visuals_dir().glob("*.html"))
    if not items:
        return "Nothing saved yet."
    return "\n".join(f"{p.stem}  ({p.stat().st_size} bytes)" for p in items)


def read_visual(name: str) -> str:
    """Get back the HTML source of a visual you saved earlier, so you can
    modify it instead of rebuilding from scratch. Use this whenever the
    user asks to change something you already showed them."""
    handle = _slug(name)
    path = _visuals_dir() / f"{handle}.html"
    if not path.is_file():
        return (f"No saved visual called '{handle}'. "
                f"Use list_visuals to see what exists.")
    src = path.read_text(encoding="utf-8", errors="replace")
    if len(src) > MAX_SOURCE_CHARS:
        return (f"'{handle}' is {len(src)} characters — too big to hand back "
                f"intact. Ask the user which specific part to change and "
                f"rebuild just that, or regenerate the whole thing fresh.")
    return src


def register(reg) -> None:
    reg.add("show_visual", show_visual.__doc__,
            obj({"html": s("Fully self-contained HTML document to render."),
                 "title": s("Window title."),
                 "name": s("Save handle. Reuse an earlier one to replace it."),
                 "width": integer("Window width in pixels."),
                 "height": integer("Window height in pixels.")}, ["html"]),
            show_visual)

    reg.add("list_visuals", list_visuals.__doc__, obj({}), list_visuals)

    reg.add("read_visual", read_visual.__doc__,
            obj({"name": s("The save handle of the visual.")}, ["name"]),
            read_visual)
