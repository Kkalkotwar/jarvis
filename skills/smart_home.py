"""Lights, fans, AC, plugs, TV — via Home Assistant's REST API.

Home Assistant is the free open-source hub that speaks to almost every
smart device made. Install it, add your devices, generate a long-lived
token, put it in .env, and JARVIS controls your room.
"""

from __future__ import annotations

import requests

from core.config import Config
from skills.registry import num, obj, s

_cfg = Config()


def _ha(path: str, method: str = "GET", payload: dict | None = None):
    base = _cfg.secret("HOME_ASSISTANT_URL").rstrip("/")
    token = _cfg.secret("HOME_ASSISTANT_TOKEN")
    if not base or not token:
        raise RuntimeError(
            "Home Assistant isn't configured. Add HOME_ASSISTANT_URL and "
            "HOME_ASSISTANT_TOKEN to your .env file."
        )
    r = requests.request(
        method, f"{base}/api/{path}",
        headers={"Authorization": f"Bearer {token}",
                 "Content-Type": "application/json"},
        json=payload, timeout=15,
    )
    r.raise_for_status()
    return r.json() if r.text.strip() else {}


def list_devices(area_or_type: str = "") -> str:
    try:
        states = _ha("states")
    except Exception as e:
        return str(e)
    needle = area_or_type.lower().strip()
    rows = []
    for st in states:
        eid = st["entity_id"]
        domain = eid.split(".")[0]
        if domain not in {"light", "switch", "fan", "climate", "media_player",
                          "cover", "sensor", "binary_sensor", "lock", "scene"}:
            continue
        friendly = st.get("attributes", {}).get("friendly_name", eid)
        if needle and needle not in eid.lower() and needle not in friendly.lower():
            continue
        rows.append(f"{friendly}  [{eid}]  = {st['state']}")
    return "\n".join(rows[:120]) if rows else "No matching devices found."


def control_device(entity_id: str, action: str, brightness: float = -1,
                   temperature: float = -1) -> str:
    domain = entity_id.split(".")[0]
    service = {"on": "turn_on", "off": "turn_off",
               "toggle": "toggle"}.get(action, action)
    data: dict = {"entity_id": entity_id}
    if brightness >= 0 and domain == "light":
        data["brightness_pct"] = max(0, min(100, int(brightness)))
    if temperature >= 0 and domain == "climate":
        service, data = "set_temperature", {"entity_id": entity_id,
                                            "temperature": temperature}
    try:
        _ha(f"services/{domain}/{service}", "POST", data)
        return f"{entity_id} → {action}."
    except Exception as e:
        return f"Couldn't control {entity_id}: {e}"


def run_scene(scene_id: str) -> str:
    try:
        _ha("services/scene/turn_on", "POST", {"entity_id": scene_id})
        return f"Activated {scene_id}."
    except Exception as e:
        return f"Couldn't activate that scene: {e}"


def register(reg) -> None:
    reg.add("list_devices", "List smart-home devices and their current state. "
            "Call this first to learn the real entity ids.",
            obj({"area_or_type": s("Filter, e.g. 'bedroom' or 'light'.")}),
            list_devices)

    reg.add("control_device", "Turn a smart device on/off, dim a light, or set "
            "an AC temperature.",
            obj({"entity_id": s("Exact entity id, e.g. 'light.bedroom'."),
                 "action": s("What to do.", ["on", "off", "toggle"]),
                 "brightness": num("Light brightness 0-100."),
                 "temperature": num("Target temperature for climate devices.")},
                ["entity_id", "action"]), control_device)

    reg.add("run_scene", "Activate a Home Assistant scene, e.g. 'scene.movie_night'.",
            obj({"scene_id": s("The scene entity id.")}, ["scene_id"]), run_scene)
