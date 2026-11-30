"""Browse what's on the MQTT broker and tick the values to show on a display."""

from __future__ import annotations

import json
import threading
from typing import Any

from PySide6.QtCore import QObject, Qt, QTimer, Signal
from PySide6.QtWidgets import (
    QDialog, QDialogButtonBox, QHBoxLayout, QLabel, QLineEdit, QTreeWidget, QTreeWidgetItem, QVBoxLayout,
)

from .bridge import MqttSettings

MAX_TOPICS = 5000
#: Friendly label, unit and decimals for common sensor fields (zigbee2mqtt, Tasmota, ESPHome…).
KNOWN = {
    "temperature": ("Temp", "°C", 1), "humidity": ("Hum", "%", 0), "pressure": ("hPa", " hPa", 0),
    "power": ("Power", "W", 0), "energy": ("Energy", "kWh", 1), "voltage": ("V", "V", 0),
    "current": ("A", "A", 1), "battery": ("Batt", "%", 0), "illuminance": ("Lux", " lx", 0),
    "illuminance_lux": ("Lux", " lx", 0), "co2": ("CO2", "ppm", 0), "pm25": ("PM2.5", "", 0),
    "occupancy": ("Occ", "", None), "contact": ("Door", "", None), "state": ("", "", None),
    "linkquality": ("LQI", "", 0),
}
COLOURS = {"temperature": "ffaa33", "power": "33ff33", "energy": "33ff33", "humidity": "66ccff",
           "battery": "ffdd55", "co2": "ff8833"}


def flatten(payload: str, max_fields: int = 60) -> list[tuple[str, Any]]:
    """Fields of a JSON payload as (dotted key, value); a plain payload is [("", text)]."""
    try:
        data = json.loads(payload)
    except (ValueError, TypeError):
        return [("", payload)]
    if not isinstance(data, (dict, list)):
        return [("", data)]
    out: list[tuple[str, Any]] = []

    def walk(value, prefix, depth):
        if len(out) >= max_fields:
            return
        if isinstance(value, dict) and depth < 4:
            for k, v in value.items():
                walk(v, f"{prefix}.{k}" if prefix else str(k), depth + 1)
        elif isinstance(value, list) and depth < 4 and len(value) <= 10:
            for i, v in enumerate(value):
                walk(v, f"{prefix}.{i}" if prefix else str(i), depth + 1)
        else:
            out.append((prefix, value))
    walk(data, "", 0)
    return out


def guess(topic: str, key: str) -> dict:
    """A value row for the Live tab, with a sensible label/unit for well-known fields."""
    last = (key.rsplit(".", 1)[-1] if key else topic.rstrip("/").rsplit("/", 1)[-1])
    label, unit, decimals = KNOWN.get(last.lower(), (last[:10], "", None))
    if key == "" and label == "":
        label = topic.rstrip("/").rsplit("/", 2)[-2][:10] if "/" in topic else topic[:10]
    if last.lower() == "state" and "/" in topic:  # e.g. homeassistant statestream …/sensor_x/state
        label = topic.rstrip("/").rsplit("/", 2)[-2][:10]
    return {"topic": topic, "key": key, "label": label, "unit": unit, "decimals": decimals,
            "color": COLOURS.get(last.lower(), "ffffff")}


def short(value: Any) -> str:
    text = value if isinstance(value, str) else json.dumps(value, ensure_ascii=False)
    return text if len(text) <= 60 else text[:57] + "…"


class _Inbox(QObject):
    status = Signal(str)


class TopicBrowserDialog(QDialog):
    """Listens to everything on the broker (``#``) while open; tick topics or JSON fields."""

    def __init__(self, parent, settings):
        super().__init__(parent)
        self.setWindowTitle("Pick MQTT values")
        self.resize(760, 560)
        self.cfg = MqttSettings.from_settings(settings)
        self._messages: dict[str, str] = {}
        self._lock = threading.Lock()
        self._items: dict[str, QTreeWidgetItem] = {}  # topic path → item
        self._fields: dict[tuple[str, str], QTreeWidgetItem] = {}
        self._dirty: set[str] = set()
        self._inbox = _Inbox()
        lay = QVBoxLayout(self)
        self.state = QLabel(f"Connecting to {self.cfg.host}:{self.cfg.port}…")
        self._inbox.status.connect(self.state.setText)
        lay.addWidget(self.state)
        row = QHBoxLayout()
        self.filter = QLineEdit(placeholderText="Filter, e.g. temperature or zigbee2mqtt/kitchen")
        self.filter.textChanged.connect(self._apply_filter)
        row.addWidget(self.filter)
        lay.addLayout(row)
        self.tree = QTreeWidget()
        self.tree.setHeaderLabels(["Topic / field", "Latest value"])
        self.tree.setColumnWidth(0, 380)
        lay.addWidget(self.tree, 1)
        hint = QLabel("Tick what you want to show. Values keep coming in while this window is open.")
        lay.addWidget(hint)
        buttons = QDialogButtonBox(QDialogButtonBox.Ok | QDialogButtonBox.Cancel)
        buttons.button(QDialogButtonBox.Ok).setText("Add ticked values")
        buttons.accepted.connect(self.accept)
        buttons.rejected.connect(self.reject)
        lay.addWidget(buttons)
        self._timer = QTimer(self, interval=500, timeout=self._update_tree)
        self._timer.start()
        self._client = None
        self._connect()

    # --- MQTT (paho thread) -------------------------------------------------------------

    def _connect(self) -> None:
        try:
            import paho.mqtt.client as mqtt
        except ImportError:
            self.state.setText("MQTT support isn't installed (paho-mqtt).")
            return
        import ssl
        c = mqtt.Client(mqtt.CallbackAPIVersion.VERSION2, client_id=f"{self.cfg.client_id}-browser")
        if self.cfg.username:
            c.username_pw_set(self.cfg.username, self.cfg.password or None)
        if self.cfg.tls:
            c.tls_set(ca_certs=self.cfg.ca_certs or None, cert_reqs=ssl.CERT_REQUIRED)
        c.on_connect = self._on_connect
        c.on_message = self._on_message
        c.on_disconnect = lambda *a, **k: self._inbox.status.emit("Disconnected – retrying…")
        self._client = c
        try:
            c.connect_async(self.cfg.host, int(self.cfg.port), keepalive=30)
            c.loop_start()
        except Exception as e:
            self.state.setText(f"Couldn't connect: {e}")

    def _on_connect(self, client, userdata, flags, reason_code, properties=None):
        if getattr(reason_code, "is_failure", False):
            self._inbox.status.emit(f"The broker refused the connection: {reason_code}")
            return
        client.subscribe("#", qos=0)
        self._inbox.status.emit(f"Listening on {self.cfg.host} – retained values appear right away, "
                                "others when they're next sent.")

    def _on_message(self, client, userdata, msg):
        if msg.topic.startswith("$"):
            return
        text = msg.payload.decode("utf-8", "replace")[:4096]
        with self._lock:
            if msg.topic not in self._messages and len(self._messages) >= MAX_TOPICS:
                return
            self._messages[msg.topic] = text
            self._dirty.add(msg.topic)

    # --- tree (GUI thread) ----------------------------------------------------------------

    def _node(self, topic: str) -> QTreeWidgetItem:
        if topic in self._items:
            return self._items[topic]
        parent_path, _, name = topic.rpartition("/")
        parent = self._node(parent_path) if parent_path else self.tree.invisibleRootItem()
        item = QTreeWidgetItem([name or "/"])
        item.setData(0, Qt.UserRole, (topic, None))
        parent.addChild(item)
        self._items[topic] = item
        return item

    def _update_tree(self) -> None:
        with self._lock:
            dirty, self._dirty = self._dirty, set()
            updates = {t: self._messages[t] for t in dirty}
        for topic, payload in sorted(updates.items()):
            node = self._node(topic)
            fields = flatten(payload)
            if fields == [("", fields[0][1])] and len(fields) == 1:
                node.setText(1, short(fields[0][1]))
                if not node.flags() & Qt.ItemIsUserCheckable:
                    node.setFlags(node.flags() | Qt.ItemIsUserCheckable)
                    node.setCheckState(0, Qt.Unchecked)
                node.setData(0, Qt.UserRole, (topic, ""))
                continue
            node.setText(1, "{…}")
            for key, value in fields:
                item = self._fields.get((topic, key))
                if item is None:
                    item = QTreeWidgetItem([key, ""])
                    item.setFlags(item.flags() | Qt.ItemIsUserCheckable)
                    item.setCheckState(0, Qt.Unchecked)
                    item.setData(0, Qt.UserRole, (topic, key))
                    node.addChild(item)
                    self._fields[(topic, key)] = item
                item.setText(1, short(value))
        if updates and self.filter.text():
            self._apply_filter(self.filter.text())
        n = len(self._messages)
        if n and "Listening" in self.state.text():
            self.state.setText(self.state.text().split(" · ")[0] + f" · {n} topics")

    def _apply_filter(self, text: str) -> None:
        text = text.strip().lower()

        def visit(item: QTreeWidgetItem, path: str) -> bool:
            topic, key = item.data(0, Qt.UserRole) or (path, None)
            label = f"{topic}/{key}" if key else str(topic)
            match = not text or text in label.lower() or text in item.text(1).lower()
            child_match = False
            for i in range(item.childCount()):
                child_match |= visit(item.child(i), path)
            item.setHidden(not (match or child_match))
            if text and child_match:
                item.setExpanded(True)
            return match or child_match

        root = self.tree.invisibleRootItem()
        for i in range(root.childCount()):
            visit(root.child(i), "")

    def selected(self) -> list[dict]:
        out = []

        def visit(item: QTreeWidgetItem):
            if item.flags() & Qt.ItemIsUserCheckable and item.checkState(0) == Qt.Checked:
                topic, key = item.data(0, Qt.UserRole)
                out.append(guess(topic, key or ""))
            for i in range(item.childCount()):
                visit(item.child(i))
        visit(self.tree.invisibleRootItem())
        return out

    def done(self, result: int) -> None:
        self._timer.stop()
        if self._client is not None:
            client, self._client = self._client, None
            try:
                client.disconnect()
                client.loop_stop()
            except Exception:
                pass
        super().done(result)
