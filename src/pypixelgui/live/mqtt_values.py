"""Show values from MQTT topics on a display: sensor readings, states, counters…

Each value is ``{"topic", "key", "label", "unit", "decimals", "color"}``:

- ``topic`` – an exact MQTT topic, e.g. ``zigbee2mqtt/Living room sensor``
- ``key`` – for JSON payloads, which field to show: ``temperature``, or a dotted
  path like ``state.value`` / ``sensors.0.temp``; empty shows the payload as is
- ``label`` (shown before the value), ``unit`` (after it), ``decimals`` (rounding
  numbers; empty keeps them as received), ``color`` (hex)

This module only keeps the latest payload per topic. Whatever owns the MQTT
connection (the pypixelgui-mqtt bridge, in the GUI's MQTT tab, on a Raspberry Pi
or in the Home Assistant add-on) registers a *subscriber* and feeds incoming
messages to :func:`update`. A preset showing these values just reads the cache,
so redrawing it is cheap and it can re-check every few seconds.
"""

from __future__ import annotations

import json
import threading
import time
from dataclasses import dataclass
from typing import Any, Callable, Iterable

from .. import render

NO_VALUE = "–"

_lock = threading.Lock()
_values: dict[str, tuple[str, float]] = {}
_wanted: set[str] = set()
_subscriber: Callable[[str], None] | None = None


@dataclass
class Value:
    topic: str
    key: str = ""
    label: str = ""
    unit: str = ""
    decimals: int | None = None
    color: str = "ffffff"

    @classmethod
    def from_dict(cls, d: dict) -> "Value":
        dec = d.get("decimals")
        return cls(topic=str(d.get("topic", "")).strip(), key=str(d.get("key") or "").strip(),
                   label=str(d.get("label") or ""), unit=str(d.get("unit") or ""),
                   decimals=None if dec in (None, "") else int(dec),
                   color=str(d.get("color") or "ffffff").lstrip("#"))


def valid_topic(topic: str) -> bool:
    """Exact topics only: wildcards would mix several sensors into one value."""
    return bool(topic) and "+" not in topic and "#" not in topic


# --- cache and subscriptions --------------------------------------------------------

def set_subscriber(fn: Callable[[str], None] | None) -> None:
    """Called with each topic that should be subscribed (now and whenever a new one is wanted)."""
    global _subscriber
    with _lock:
        _subscriber = fn
        topics = sorted(_wanted)
    if fn is not None:
        for t in topics:
            fn(t)


def clear_subscriber(fn: Callable[[str], None]) -> None:
    global _subscriber
    with _lock:
        if _subscriber is fn:
            _subscriber = None


def want(topics: Iterable[str]) -> None:
    new = []
    with _lock:
        for t in topics:
            if valid_topic(t) and t not in _wanted:
                _wanted.add(t)
                new.append(t)
        fn = _subscriber
    if fn is not None:
        for t in new:
            fn(t)


def wanted() -> set[str]:
    with _lock:
        return set(_wanted)


def update(topic: str, payload: bytes | str) -> bool:
    """Store a message; returns whether the topic is one we're showing."""
    with _lock:
        if topic not in _wanted:
            return False
        text = payload.decode("utf-8", "replace") if isinstance(payload, (bytes, bytearray)) else str(payload)
        _values[topic] = (text, time.time())
        return True


def raw(topic: str) -> str | None:
    with _lock:
        v = _values.get(topic)
        return v[0] if v else None


def reset() -> None:
    """Forget everything (tests)."""
    global _subscriber
    with _lock:
        _values.clear()
        _wanted.clear()
        _subscriber = None


def topics_in(saved_presets: list[dict]) -> set[str]:
    """Topics used by saved MQTT-value presets."""
    out = set()
    for entry in saved_presets or []:
        for command, params in entry.get("steps", []):
            if command == "mqtt":
                out.update(v.get("topic", "") for v in params.get("values", []))
    return {t for t in out if valid_topic(t)}


# --- turning payloads into text ----------------------------------------------------

def extract(payload: str, key: str = "") -> Any:
    """The value at ``key`` (dotted path, list indexes allowed) of a JSON payload,
    or the payload itself. None if the key isn't there."""
    try:
        data: Any = json.loads(payload)
    except (json.JSONDecodeError, TypeError):
        data = payload
    if not key:
        return data
    for part in key.split("."):
        if isinstance(data, dict) and part in data:
            data = data[part]
        elif isinstance(data, list) and part.lstrip("-").isdigit() and -len(data) <= int(part) < len(data):
            data = data[int(part)]
        else:
            return None
    return data


def format_value(value: Any, decimals: int | None = None) -> str:
    if value is None:
        return NO_VALUE
    if isinstance(value, bool):
        return "ON" if value else "OFF"
    if isinstance(value, (int, float)):
        if decimals is None:
            return f"{value:g}" if isinstance(value, float) else str(value)
        return f"{value:.{max(0, decimals)}f}"
    if isinstance(value, str):
        s = value.strip()
        if decimals is not None:
            try:
                return f"{float(s):.{max(0, decimals)}f}"
            except ValueError:
                pass
        return s or NO_VALUE
    return json.dumps(value, separators=(",", ":"))


def text_of(v: Value) -> str:
    """What to show for one value right now, e.g. ``21.5°C`` or ``–`` before the first message."""
    payload = raw(v.topic)
    if payload is None:
        return NO_VALUE
    s = format_value(extract(payload, v.key), v.decimals)
    return s if s == NO_VALUE else s + v.unit


# --- drawing ---------------------------------------------------------------------

LABEL_COLOUR = "999999"


def frames(values: list[Value], width: int, height: int, title: str = "", speed="normal",
           layout: str = "auto") -> list[render.Frame]:
    """One scrolling line (``Temp 21.5°C  Power 230W``), or one row per value on taller panels."""
    size = render.font_for(width, height)
    one_line = []
    if title:
        one_line.append(render.text_segment(title, "ffaa00", height, size))
    items: list[list[render.Row]] = []
    h = render.ROW_HEIGHT
    for v in values:
        txt = text_of(v)
        if v.label:
            one_line.append(render.text_segment(v.label, LABEL_COLOUR, height, size))
        one_line.append(render.text_segment(txt, v.color, height, size))
        items.append([render.Row(body=[render.text_segment(v.label, LABEL_COLOUR, h)] if v.label else [],
                                 right=[render.text_segment(txt, v.color, h)])])
    if not one_line:
        one_line.append(render.text_segment(NO_VALUE, LABEL_COLOUR, height, size))
    # a single short line that fits is shown still, not scrolled
    if layout != "rows" and (height // h < 2 or layout == "line"):
        strip_w = sum(s.width for s in one_line) + 4 * (len(one_line) - 1)
        if strip_w <= width:
            from PIL import Image
            im = Image.new("RGB", (width, height))
            x = (width - strip_w) // 2
            for s in one_line:
                im.paste(s, (x, 0))
                x += s.width + 4
            return [(im, 1000)]
    return render.layout(one_line, items, width, height, layout, speed, size)
