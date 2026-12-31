"""Image generation — concept art, textures, reference images.

Uses Gemini's image models. These need billing enabled on the AI Studio
project; on the free tier every call comes back 429 quota-exceeded, which
is surfaced to the user as a plain sentence rather than a crash."""

from __future__ import annotations

import re
import time
from pathlib import Path

from core.config import Config
from skills.registry import boolean, obj, s

_cfg = Config()


def _images_dir() -> Path:
    d = _cfg.data_dir / "images"
    d.mkdir(parents=True, exist_ok=True)
    return d


def _slug(text: str) -> str:
    out = re.sub(r"[^a-z0-9]+", "-", (text or "").lower()).strip("-")
    return (out or "image")[:60]


def generate_image(prompt: str, name: str = "", show: bool = True) -> str:
    """Generate an actual image from a description — concept art, a texture,
    a reference picture, a logo. Use when the user wants to SEE something
    imagined rather than a chart or 3D model (those are show_visual). The
    image is saved to data/images/ and, unless show is false, opened in a
    window so they can look at it. Not for figures in Word documents: those
    are computed (```figure blocks, fill_figure_slots)."""
    if _cfg.service == "openrouter":     # no service for pictures chosen yet (31 Dec 2026)
        return ("NOT DONE: creating pictures isn't set up at the moment. Tell the user so in one short "
                "sentence, and don't try another way unless they ask.")
    try:
        from google import genai
        from google.genai import types

        # Images take longer than chat, but never wait forever: a busy
        # model can otherwise leave the request hanging indefinitely.
        client = genai.Client(api_key=_cfg.secret("GEMINI_API_KEY"),
                              http_options={"timeout": 120_000})
        resp = client.models.generate_content(
            model=_cfg.get("assistant.image_model", "gemini-3.1-flash-image"),
            contents=prompt,
            # Without this the SDK prints an "automatic function calling"
            # warning on every call.
            config=types.GenerateContentConfig(
                automatic_function_calling=types.AutomaticFunctionCallingConfig(disable=True)),
        )
    except Exception as e:
        msg = str(e)
        if "RESOURCE_EXHAUSTED" in msg or "429" in msg:
            return ("Image generation needs billing enabled on the Gemini API "
                    "project — the free tier has no quota for it.")
        return f"Couldn't generate that image: {e}"

    if not resp.candidates:
        return "The image model returned nothing."

    data = mime = None
    for part in resp.candidates[0].content.parts or []:
        inline = getattr(part, "inline_data", None)
        if inline and inline.data:
            data, mime = inline.data, inline.mime_type or "image/png"
            break
    if not data:
        return f"No image came back. The model said: {(resp.text or '')[:200]}"

    ext = "png" if "png" in mime else ("jpg" if "jpe" in mime else "png")
    path = _images_dir() / f"{_slug(name or prompt)}-{int(time.time())}.{ext}"
    path.write_bytes(data)

    if show and not _panel("picture", {"title": name or prompt, "path": path}):
        try:
            import base64

            import webview

            b64 = base64.standard_b64encode(data).decode()
            webview.create_window(
                name or "Generated Image",
                html=("<body style='margin:0;background:#000;display:flex;"
                      "align-items:center;justify-content:center;height:100vh'>"
                      f"<img src='data:{mime};base64,{b64}' "
                      "style='max-width:100%;max-height:100%'></body>"),
                width=900, height=900, background_color="#000000")
        except Exception as e:
            return f"Saved to {path}, but couldn't open a window for it: {e}"

    return f"Generated and saved to {path}."


_panel = lambda *_a: False      # a panel in JARVIS's window, when that's open


def register(reg) -> None:
    global _panel
    _panel = reg.show
    reg.add("generate_image", generate_image.__doc__,
            obj({"prompt": s("What the image should show. Be descriptive."),
                 "name": s("Short name for the file and window title."),
                 "show": boolean("Set false to save without opening a window.")},
                ["prompt"]),
            generate_image)
