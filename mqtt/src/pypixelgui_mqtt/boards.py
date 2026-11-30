"""ESP32 boards running the pypixelgui firmware (``mqtt/esp32-relay``).

A board is a Bluetooth relay for the bridge *and* can run displays by itself: it
keeps them connected and shows presets – MQTT values, weather, Dutch departures,
a clock, text – also while no computer is on. Displays and groups it runs, and
what they show, come from one retained MQTT message the app publishes::

    <base>/relay/<board id>/config

This module turns the app's saved displays, groups, presets and rotations into
that message, and knows which presets a board can draw by itself.
"""

from __future__ import annotations

import json
from dataclasses import dataclass, field

from pypixelgui import groups as groups_mod
from pypixelgui import rotation as rotation_mod
from pypixelgui.config import Settings

from .relay import make_address, split_address

#: The board's own presets, always available.
BUILTIN = [{"name": "Clock", "kind": "clock", "style": 1, "show_date": True, "format_24": True}]
#: The prebuilt firmware per chip, published by CI on every change to main.
FIRMWARE_URL = "https://github.com/Tahtk3v/pypixelgui/releases/download/esp32-firmware/pypixel-board-{env}.bin"
CHIP_ENVS = {"ESP32-C6": "esp32-c6", "ESP32-S3": "esp32-s3", "ESP32-C3": "esp32-c3", "ESP32": "esp32"}
#: Bluetooth links per board (the firmware's limit).
MAX_DISPLAYS = 3
#: POSIX time zones for the board's clock (it has no time zone database).
TIME_ZONES = {
    "Europe/Amsterdam": "CET-1CEST,M3.5.0,M10.5.0/3", "Europe/Brussels": "CET-1CEST,M3.5.0,M10.5.0/3",
    "Europe/Berlin": "CET-1CEST,M3.5.0,M10.5.0/3", "Europe/Copenhagen": "CET-1CEST,M3.5.0,M10.5.0/3",
    "Europe/Paris": "CET-1CEST,M3.5.0,M10.5.0/3", "Europe/London": "GMT0BST,M3.5.0/1,M10.5.0",
    "UTC": "UTC0",
}


def config_topic(base: str, board_id: str) -> str:
    return f"{base.strip('/')}/relay/{board_id}/config"


def env_for_chip(chip: str) -> str | None:
    """esptool's chip name ("ESP32-C6 (QFN40) (revision v0.1)", "ESP32-C6") → firmware build."""
    name = chip.upper().split(" (")[0].strip()
    return CHIP_ENVS.get(name)


def firmware_url(env: str) -> str:
    return FIRMWARE_URL.format(env=env)


# --- presets ------------------------------------------------------------------------------

def board_preset(entry: dict) -> tuple[dict | None, str]:
    """A saved preset as the board draws it, or (None, why not)."""
    steps = entry.get("steps") or []
    if len(steps) != 1:
        return None, "made of several steps"
    command, params = steps[0][0], dict(steps[0][1])
    name = entry.get("name", "")
    if command == "mqtt":
        return {"name": name, "kind": "values", "values": params.get("values", []),
                "page_seconds": 4}, ""
    if command == "weather":
        return {"name": name, "kind": "weather", "latitude": params.get("latitude"),
                "longitude": params.get("longitude"), "label": params.get("label", ""),
                "forecast_days": int(params.get("forecast_days", 2)),
                "refresh": max(300, int(params.get("refresh") or 600))}, ""
    if command == "transit":
        if params.get("source") == "ns":
            return None, "NS trains need the app (API key)"
        return {"name": name, "kind": "transit", "stop": params.get("stop", ""),
                "lines": params.get("lines") or [], "count": int(params.get("count", 3)),
                "label": params.get("label", ""), "refresh": max(30, int(params.get("refresh") or 60))}, ""
    if command == "send_text":
        color = str(params.get("color") or "ffffff").lstrip("#")
        if params.get("rainbow_mode"):
            return None, "rainbow text needs the app"
        return {"name": name, "kind": "text", "text": params.get("text", ""), "color": color}, ""
    if command == "schedule":
        return None, "event schedules need the app"
    if command in ("image_file", "send_image", "send_image_b64"):
        return None, "pictures need the app (save them to a slot instead)"
    return None, "needs the app"


def board_presets(saved: list[dict]) -> tuple[list[dict], dict[str, str]]:
    """(presets a board can show, {name: why not} for the others). Includes the built-in clock."""
    ok, skipped = list(BUILTIN), {}
    for entry in saved or []:
        p, why = board_preset(entry)
        if p is None:
            skipped[entry.get("name", "?")] = why
        else:
            ok.append(p)
    return ok, skipped


# --- displays and groups on a board -------------------------------------------------------

@dataclass
class BoardTarget:
    alias: str
    name: str
    address: str  # the app's address: relay:<board>/<MAC> or group:<alias>
    members: list[tuple[str, str]] = field(default_factory=list)  # (MAC, Bluetooth name)
    cols: int = 1
    rows: int = 1


def board_targets(settings: Settings, board_id: str) -> list[BoardTarget]:
    """Saved displays reached through this board, and groups made only of them."""
    out: list[BoardTarget] = []
    on_board = {}
    for d in settings.devices:
        relay, mac = split_address(d.address)
        if relay == board_id and d.kind == "ipixel":
            on_board[d.address] = d
            out.append(BoardTarget(d.alias, d.name or d.alias, d.address, [(mac, d.name)]))
    for g in settings.groups:
        spec = groups_mod.GroupSpec.from_dict(g)
        if spec.members and all(m in on_board for m in spec.members):
            out.append(BoardTarget(spec.alias, spec.name, spec.address,
                                   [(split_address(m)[1], on_board[m].name) for m in spec.members],
                                   spec.cols, spec.rows))
    return out


def build_config(settings: Settings, board_id: str, plan: dict) -> dict:
    """The retained config message for a board.

    ``plan``::

        {"targets": {"<alias>": {"width": 64, "height": 16, "show": "Clock",
                                 "rotation": "<saved rotation name or empty>"}},
         "ha_discovery": true, "tz": "Europe/Amsterdam", "lang": "nl"}

    Each display is ``width``×``height``; a group is ``cols``×``rows`` of them.
    Targets not in the plan are left alone by the board.
    """
    presets, _skipped = board_presets(settings.presets)
    by_name = {p["name"].lower(): p for p in presets}
    targets, used = [], {}
    for t in board_targets(settings, board_id):
        choice = (plan.get("targets") or {}).get(t.alias)
        if choice is None:
            continue
        for mac, _ in t.members:
            if mac in used:
                raise ValueError(f"{t.name} and {used[mac]} share a display – pick one of them")
            used[mac] = t.name
        if len(used) > MAX_DISPLAYS:
            raise ValueError(f"a board can run at most {MAX_DISPLAYS} displays")
        pw, ph = int(choice.get("width", 64)), int(choice.get("height", 16))
        members = [{"addr": mac, "name": ble, "x": (i % t.cols) * pw, "y": (i // t.cols) * ph,
                    "width": pw, "height": ph} for i, (mac, ble) in enumerate(t.members)]
        rotation = []
        if choice.get("rotation"):
            entry = rotation_mod.find(choice["rotation"], settings.rotations)
            for item in (entry or {}).get("items", []):
                if str(item.get("preset", "")).lower() in by_name:
                    rotation.append({"preset": by_name[str(item["preset"]).lower()]["name"],
                                     "seconds": float(item.get("seconds", rotation_mod.DEFAULT_SECONDS))})
        show = choice.get("show", "")
        if show and show.lower() not in by_name:
            raise ValueError(f"{t.name}: the board can't show “{show}” by itself")
        targets.append({"alias": t.alias, "name": t.name, "width": pw * t.cols, "height": ph * t.rows,
                        "members": members, "presets": presets,
                        "show": by_name[show.lower()]["name"] if show else "", "rotation": rotation})
    tz = plan.get("tz") or "Europe/Amsterdam"
    return {"version": 1, "targets": targets, "ha_discovery": bool(plan.get("ha_discovery", True)),
            "ha_prefix": plan.get("ha_prefix", "homeassistant"), "lang": plan.get("lang", "nl"),
            "tz": TIME_ZONES.get(tz, tz if "/" not in tz else TIME_ZONES["Europe/Amsterdam"])}


def dumps(config: dict) -> str:
    return json.dumps(config, ensure_ascii=False, separators=(",", ":"))


def relay_address(board_id: str, mac: str) -> str:
    return make_address(board_id, mac)
