"""MQTT settings tab, registered with the GUI via the ``pypixelgui.tabs`` entry point."""

from __future__ import annotations

from PySide6.QtCore import QObject, QTimer, Signal
from PySide6.QtWidgets import (
    QCheckBox, QFormLayout, QGroupBox, QHBoxLayout, QLabel, QLineEdit, QListWidget, QListWidgetItem, QPushButton,
    QScrollArea, QSpinBox, QVBoxLayout, QWidget,
)

from .bridge import MqttBridge, MqttSettings


class _Status(QObject):
    changed = Signal(str)


class MqttTab(QWidget):
    title = "MQTT"

    def __init__(self, window):
        super().__init__()
        self.window = window
        self.bridge: MqttBridge | None = None
        self._status = _Status()
        self._status.changed.connect(self._show_status)

        m = MqttSettings.from_settings(window.settings)
        outer = QVBoxLayout(self)
        outer.setContentsMargins(0, 0, 0, 0)
        scroll = QScrollArea(widgetResizable=True)
        inner = QWidget()
        scroll.setWidget(inner)
        outer.addWidget(scroll)
        lay = QVBoxLayout(inner)
        intro = QLabel(
            "Control saved displays and groups from Home Assistant (they appear automatically with "
            "discovery on), zigbee2mqtt-style JSON on <code>&lt;base&gt;/&lt;alias&gt;/set</code>, or "
            "Node-RED. Single commands: "
            "<code>&lt;base&gt;/&lt;alias&gt;/set/&lt;command&gt;</code>, e.g. "
            "<code>pypixel/desk/set/send_text</code> or <code>pypixel/desk/set/preset</code> "
            "with payload <code>CYBER</code>. Only displays saved under <i>Security</i> are reachable.")
        intro.setWordWrap(True)
        lay.addWidget(intro)
        form = QFormLayout()
        self.host = QLineEdit(m.host)
        self.port = QSpinBox(minimum=1, maximum=65535, value=m.port)
        self.user = QLineEdit(m.username)
        self.password = QLineEdit(m.password, echoMode=QLineEdit.Password)
        self.tls = QCheckBox("Use TLS", checked=m.tls)
        self.ca = QLineEdit(m.ca_certs, placeholderText="System CAs")
        self.base = QLineEdit(m.base_topic)
        self.client_id = QLineEdit(m.client_id)
        self.destructive = QCheckBox("Allow clear/delete over MQTT", checked=m.allow_destructive)
        self.ha = QCheckBox("Home Assistant discovery (displays appear in HA automatically)",
                            checked=m.ha_discovery)
        self.ha_prefix = QLineEdit(m.ha_prefix)
        self.autostart = QCheckBox("Start with the app", checked=m.enabled)
        for label, widget in (("Broker host", self.host), ("Port", self.port), ("Username", self.user),
                              ("Password", self.password), ("", self.tls), ("CA file", self.ca),
                              ("Base topic", self.base), ("Client ID", self.client_id),
                              ("", self.destructive), ("", self.ha), ("Discovery prefix", self.ha_prefix),
                              ("", self.autostart)):
            form.addRow(label, widget)
        row = QHBoxLayout()
        start = QPushButton("Save && start")
        start.clicked.connect(self.start)
        stop = QPushButton("Stop")
        stop.clicked.connect(self.stop)
        row.addWidget(start)
        row.addWidget(stop)
        row.addStretch()
        form.addRow(row)
        self.status = QLabel("Stopped")
        form.addRow("Status", self.status)
        lay.addLayout(form)
        lay.addWidget(self._boards_box())
        lay.addStretch()
        self._boards_timer = QTimer(self, interval=3000, timeout=self._refresh_boards)
        self._boards_timer.start()
        if m.enabled:
            self.start()

    # --- ESP32 boards ------------------------------------------------------------------

    def _boards_box(self) -> QGroupBox:
        box = QGroupBox("ESP32 boards")
        v = QVBoxLayout(box)
        hint = QLabel(
            "An ESP32 near your displays keeps them running by itself – clock, MQTT values, weather, "
            "departures, text, rotations, also for combined displays – while this computer is off. "
            "While the app runs, the board's displays work like any other display here.")
        hint.setWordWrap(True)
        v.addWidget(hint)
        self.board_list = QListWidget()
        self.board_list.setMaximumHeight(110)
        v.addWidget(self.board_list)
        row = QHBoxLayout()
        setup = QPushButton("Set up an ESP32 (USB)…")
        setup.clicked.connect(self._setup_board)
        self.content_btn = QPushButton("What it shows…")
        self.content_btn.clicked.connect(self._board_content)
        scan = QPushButton("Find its displays (Scan)")
        scan.clicked.connect(lambda: self.window._scan())
        for b in (setup, self.content_btn, scan):
            row.addWidget(b)
        row.addStretch()
        v.addLayout(row)
        self._refresh_boards()
        return box

    def _refresh_boards(self) -> None:
        if not self.isVisible() and self.board_list.count():
            return
        from .board_dialogs import plans
        online = self.bridge.boards() if self.bridge else {}
        known = set(online) | set(plans(self.window.settings))
        current = self.board_list.currentItem().data(0x0100) if self.board_list.currentItem() else None
        self.board_list.clear()
        for board_id in sorted(known):
            info = online.get(board_id)
            n = len((plans(self.window.settings).get(board_id) or {}).get("targets") or {})
            state = (f"online · firmware {info.get('fw', '?')}" if info is not None else "offline")
            runs = f" · runs {n} display{'s' if n != 1 else ''} by itself" if n else ""
            item = QListWidgetItem(f"{board_id} – {state}{runs}")
            item.setData(0x0100, board_id)
            self.board_list.addItem(item)
            if board_id == current:
                self.board_list.setCurrentItem(item)
        if not known:
            self.board_list.addItem("No boards yet" + ("" if self.bridge else " – start MQTT above first"))
        self.content_btn.setEnabled(self.bridge is not None and bool(known))

    def _setup_board(self) -> None:
        from .board_dialogs import SetupBoardDialog
        SetupBoardDialog(self.window).exec()
        self._refresh_boards()

    def _board_content(self) -> None:
        from .board_dialogs import BoardContentDialog
        item = self.board_list.currentItem() or self.board_list.item(0)
        board_id = item.data(0x0100) if item else None
        if not board_id or self.bridge is None:
            return
        BoardContentDialog(self.window, self.bridge, board_id).exec()
        self._refresh_boards()

    def _collect(self) -> MqttSettings:
        return MqttSettings(
            enabled=self.autostart.isChecked(), host=self.host.text().strip() or "localhost",
            port=self.port.value(), username=self.user.text(), password=self.password.text(),
            tls=self.tls.isChecked(), ca_certs=self.ca.text().strip(),
            client_id=self.client_id.text().strip() or "pypixelgui",
            base_topic=self.base.text().strip().strip("/") or "pypixel",
            allow_destructive=self.destructive.isChecked(), ha_discovery=self.ha.isChecked(),
            ha_prefix=self.ha_prefix.text().strip().strip("/") or "homeassistant")

    def start(self) -> None:
        self._collect().store(self.window.settings)
        self.window.save_settings()
        self.stop()
        self.bridge = MqttBridge(self.window.manager, self.window.settings, on_status=self._status.changed.emit)
        try:
            self.bridge.start()
        except Exception as e:
            self.bridge = None
            self._show_status(f"Error: {e}")

    def stop(self) -> None:
        if self.bridge:
            self.bridge.stop()
            self.bridge = None

    shutdown = stop

    def settings_changed(self) -> None:
        """Presets, rotations, displays or groups changed: refresh HA entities and state."""
        if self.bridge is not None:
            self.bridge.publish_all()
            from .board_dialogs import publish_plans
            publish_plans(self.bridge, self.window.settings, self.window.log)

    def _show_status(self, text: str) -> None:
        self.status.setText(text)
        self.window.log(f"MQTT: {text}")


def create_tab(window) -> MqttTab:
    return MqttTab(window)
