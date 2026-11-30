"""Dialogs for ESP32 boards: set one up over USB, and choose what it shows by itself."""

from __future__ import annotations

import socket
import threading
from pathlib import Path

from PySide6.QtCore import QObject, Signal
from PySide6.QtWidgets import (
    QCheckBox, QComboBox, QDialog, QDialogButtonBox, QFileDialog, QFormLayout, QGridLayout, QGroupBox,
    QHBoxLayout, QLabel, QLineEdit, QMessageBox, QPlainTextEdit, QProgressBar, QPushButton, QSpinBox,
    QVBoxLayout,
)

from . import boards, flasher
from .bridge import MqttSettings

PLANS_KEY = "mqtt_boards"  # settings.plugins[PLANS_KEY][board id] = plan (see boards.build_config)


def plans(settings) -> dict:
    return settings.plugins.setdefault(PLANS_KEY, {})


def publish_plans(bridge, settings, log=None) -> None:
    """Send every board its config again (after presets, displays or groups changed)."""
    for board_id, plan in plans(settings).items():
        try:
            bridge.publish_board_config(board_id, boards.build_config(settings, board_id, plan))
        except Exception as e:  # a board config that no longer fits shouldn't break the rest
            if log:
                log(f"Board {board_id}: {e}")


def _lan_ip() -> str | None:
    """This computer's address on the local network (what a board must use instead of localhost)."""
    try:
        with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as s:
            s.connect(("192.0.2.1", 9))  # no packet is sent for UDP connect
            return s.getsockname()[0]
    except OSError:
        return None


class _Signals(QObject):
    progress = Signal(int, str)
    done = Signal(bool, str)


class SetupBoardDialog(QDialog):
    """Flash the firmware onto an ESP32 over USB and give it Wi-Fi and MQTT settings."""

    def __init__(self, window):
        super().__init__(window)
        self.window = window
        self.setWindowTitle("Set up an ESP32")
        self.resize(560, 520)
        self._sig = _Signals()
        self._sig.progress.connect(self._on_progress)
        self._sig.done.connect(self._on_done)
        lay = QVBoxLayout(self)
        intro = QLabel(
            "Plug an ESP32 (ESP32-C6, S3, C3 or classic) into this computer with a USB cable. "
            "The app puts the pypixelgui firmware on it and connects it to your Wi-Fi and MQTT broker. "
            "Afterwards it runs displays near it by itself – also when this computer is off.")
        intro.setWordWrap(True)
        lay.addWidget(intro)
        form = QFormLayout()
        row = QHBoxLayout()
        self.port = QComboBox()
        refresh = QPushButton("Refresh")
        refresh.clicked.connect(self._fill_ports)
        row.addWidget(self.port, 1)
        row.addWidget(refresh)
        form.addRow("USB port", row)
        self.ssid = QLineEdit(placeholderText="Your Wi-Fi network (2.4 GHz)")
        self.wifi_pass = QLineEdit(echoMode=QLineEdit.Password)
        self.board_name = QLineEdit(placeholderText="e.g. hallway (empty: relay-xxxxxx)")
        form.addRow("Wi-Fi name", self.ssid)
        form.addRow("Wi-Fi password", self.wifi_pass)
        form.addRow("Board name", self.board_name)
        self.only_settings = QCheckBox("The firmware is already on it – only send the settings")
        form.addRow("", self.only_settings)
        frow = QHBoxLayout()
        self.fw_file = QLineEdit(placeholderText="Downloaded automatically for your board")
        pick = QPushButton("Choose…")
        pick.clicked.connect(self._pick_file)
        frow.addWidget(self.fw_file, 1)
        frow.addWidget(pick)
        form.addRow("Firmware file", frow)
        lay.addLayout(form)
        m = MqttSettings.from_settings(window.settings)
        self.mqtt = m
        broker = QLabel(f"MQTT broker: <b>{m.host}:{m.port}</b>, base topic <b>{m.base_topic}</b> "
                        "(from the MQTT tab)")
        lay.addWidget(broker)
        self.bar = QProgressBar(maximum=100)
        lay.addWidget(self.bar)
        self.log = QPlainTextEdit(readOnly=True)
        lay.addWidget(self.log, 1)
        buttons = QDialogButtonBox()
        self.go = buttons.addButton("Flash && set up", QDialogButtonBox.AcceptRole)
        self.go.clicked.connect(self._start)
        buttons.addButton(QDialogButtonBox.Close).clicked.connect(self.reject)
        lay.addWidget(buttons)
        self._fill_ports()
        self.result_info: dict | None = None

    def _fill_ports(self) -> None:
        self.port.clear()
        try:
            ports = flasher.list_ports()
        except Exception as e:
            self._say(f"Couldn't list USB ports: {e}")
            ports = []
        for device, desc in ports:
            self.port.addItem(f"{device} – {desc}", device)
        if not ports:
            self.port.addItem("No USB serial ports found – plug the board in and click Refresh", None)

    def _pick_file(self) -> None:
        path, _ = QFileDialog.getOpenFileName(self, "Firmware", "", "Firmware (*.bin)")
        if path:
            self.fw_file.setText(path)

    def _say(self, text: str) -> None:
        self.log.appendPlainText(text)

    def _on_progress(self, pct: int, text: str) -> None:
        if pct >= 0:
            self.bar.setValue(pct)
        if text and (not self.log.toPlainText().endswith(text)):
            self._say(text)

    def _on_done(self, ok: bool, text: str) -> None:
        self.go.setEnabled(True)
        self._say(text)
        if ok:
            self.bar.setValue(100)
            QMessageBox.information(self, "Board ready", text)

    def _start(self) -> None:
        port = self.port.currentData()
        if not port:
            return self._say("Choose the USB port first.")
        if not self.ssid.text().strip():
            return self._say("Fill in the Wi-Fi name.")
        host = self.mqtt.host
        if host in ("localhost", "127.0.0.1", "::1"):
            lan = _lan_ip()
            if not lan:
                return self._say("The MQTT broker is set to localhost, which the board can't reach. "
                                 "Use this computer's network address on the MQTT tab.")
            self._say(f"The broker is on this computer: the board will use {lan}.")
            host = lan
        settings = {"wifi_ssid": self.ssid.text().strip(), "wifi_pass": self.wifi_pass.text(),
                    "host": host, "port": self.mqtt.port, "user": self.mqtt.username,
                    "pass": self.mqtt.password, "base": self.mqtt.base_topic,
                    "id": self.board_name.text().strip()}
        if self.mqtt.tls:
            self._say("Note: the board connects without TLS – use a broker port without TLS for it.")
        fw = self.fw_file.text().strip()
        only_settings = self.only_settings.isChecked()
        self.go.setEnabled(False)
        self.bar.setValue(0)

        def work():
            progress = self._sig.progress.emit
            try:
                if not only_settings:
                    image = Path(fw) if fw else None
                    if image is None:
                        progress(-1, f"Looking at the board on {port}…")
                        chip = flasher.detect_chip(port)
                        env = boards.env_for_chip(chip)
                        if not env:
                            raise flasher.FlashError(f"{chip} isn't supported (ESP32-C6, S3, C3 or classic ESP32).")
                        progress(-1, f"Found an {chip}.")
                        image = flasher.download_firmware(env, progress=progress)
                    flasher.flash(port, image, progress)
                reply = flasher.provision(port, settings, progress=progress)
                info = flasher.wait_online(port, progress=progress)
                self.result_info = info
                self._sig.done.emit(True, f"Board “{info.get('id') or reply.get('id')}” is online "
                                          f"(firmware {info.get('fw')}).\n\nNext: click Scan in the main window – "
                                          "displays near the board show up as relay:… – connect and save them, "
                                          "then choose what the board shows on the MQTT tab.")
            except Exception as e:
                self._sig.done.emit(False, f"Stopped: {e}")

        threading.Thread(target=work, daemon=True).start()


class BoardContentDialog(QDialog):
    """Which displays and groups a board runs by itself, and what it shows on them."""

    def __init__(self, window, bridge, board_id: str):
        super().__init__(window)
        self.window, self.bridge, self.board_id = window, bridge, board_id
        self.setWindowTitle(f"What board “{board_id}” shows")
        self.resize(720, 460)
        settings = window.settings
        plan = plans(settings).get(board_id, {})
        lay = QVBoxLayout(self)
        intro = QLabel(
            "The board keeps these displays connected and shows what you pick here – also when this "
            "computer is off. While the app uses a display it's in charge; when the app closes, the "
            "board takes over again. Home Assistant and MQTT commands keep working either way.")
        intro.setWordWrap(True)
        lay.addWidget(intro)
        self.targets = boards.board_targets(settings, board_id)
        presets, skipped = boards.board_presets(settings.presets)
        preset_names = [p["name"] for p in presets]
        names_lower = {n.lower() for n in preset_names}
        rotations = [r["name"] for r in settings.rotations
                     if any(str(i.get("preset", "")).lower() in names_lower for i in r.get("items", []))]
        box = QGroupBox("Displays on this board")
        grid = QGridLayout(box)
        for c, h in enumerate(("Run on the board", "Size of one display", "Show", "or rotation")):
            grid.addWidget(QLabel(f"<b>{h}</b>"), 0, c)
        self.rows = []
        # Without a saved plan: groups first, then displays not in a group, up to the limit.
        default, taken = set(), set()
        for t in sorted(self.targets, key=lambda t: -len(t.members)):
            macs = {m for m, _ in t.members}
            if not macs & taken and len(taken | macs) <= boards.MAX_DISPLAYS:
                default.add(t.alias)
                taken |= macs
        if not self.targets:
            grid.addWidget(QLabel(
                f"No saved displays on this board yet. Click <b>Scan</b>, connect the displays that show "
                f"up as <code>relay:{board_id}/…</code> and save them (Security tab). Groups of them work too."),
                1, 0, 1, 4)
        for r, t in enumerate(self.targets, start=1):
            chosen = (plan.get("targets") or {}).get(t.alias, {})
            run = QCheckBox(f"{t.name}" + (f"  ({t.cols}×{t.rows} group)" if len(t.members) > 1 else ""))
            run.setChecked(t.alias in (plan.get("targets") or {}) if plan else t.alias in default)
            w, h = self._size_guess(t, chosen)
            size = QHBoxLayout()
            sw = QSpinBox(minimum=8, maximum=256, value=w, suffix=" px")
            sh = QSpinBox(minimum=8, maximum=256, value=h, suffix=" px")
            size.addWidget(sw)
            size.addWidget(QLabel("×"))
            size.addWidget(sh)
            show = QComboBox()
            show.addItem("— (leave it as it is)", "")
            for n in preset_names:
                show.addItem(n, n)
            idx = show.findData(chosen.get("show", "Clock" if not chosen else ""))
            show.setCurrentIndex(max(0, idx))
            rot = QComboBox()
            rot.addItem("—", "")
            for n in rotations:
                rot.addItem(n, n)
            rot.setCurrentIndex(max(0, rot.findData(chosen.get("rotation", ""))))
            grid.addWidget(run, r, 0)
            grid.addLayout(size, r, 1)
            grid.addWidget(show, r, 2)
            grid.addWidget(rot, r, 3)
            self.rows.append((t, run, sw, sh, show, rot))
        lay.addWidget(box)
        if skipped:
            note = QLabel("Can't run on the board by itself: " +
                          "; ".join(f"<i>{n}</i> ({why})" for n, why in skipped.items()))
            note.setWordWrap(True)
            lay.addWidget(note)
        opts = QFormLayout()
        m = MqttSettings.from_settings(settings)
        self.ha = QCheckBox("Show them in Home Assistant while the app is off",
                            checked=plan.get("ha_discovery", m.ha_discovery))
        self.lang = QComboBox()
        self.lang.addItems(["nl", "en"])
        self.lang.setCurrentText(plan.get("lang", "nl"))
        opts.addRow("", self.ha)
        opts.addRow("Language (weather, departures)", self.lang)
        lay.addLayout(opts)
        lay.addStretch()
        buttons = QDialogButtonBox(QDialogButtonBox.Save | QDialogButtonBox.Cancel)
        buttons.button(QDialogButtonBox.Save).setText("Send to board")
        buttons.accepted.connect(self._save)
        buttons.rejected.connect(self.reject)
        lay.addWidget(buttons)

    def _size_guess(self, t, chosen: dict) -> tuple[int, int]:
        if chosen.get("width"):
            return int(chosen["width"]), int(chosen["height"])
        from .relay import make_address
        for mac, _name in t.members:
            info = self.window.manager.device_info(make_address(self.board_id, mac))
            if info is not None and getattr(info, "width", 0):
                return int(info.width), int(info.height)
        return 64, 16

    def plan(self) -> dict:
        return {"targets": {t.alias: {"width": sw.value(), "height": sh.value(), "show": show.currentData(),
                                      "rotation": rot.currentData()}
                            for t, run, sw, sh, show, rot in self.rows if run.isChecked()},
                "ha_discovery": self.ha.isChecked(), "lang": self.lang.currentText(),
                "tz": _local_zone()}

    def _save(self) -> None:
        plan = self.plan()
        try:
            config = boards.build_config(self.window.settings, self.board_id, plan)
        except ValueError as e:
            QMessageBox.warning(self, "Can't send this", str(e))
            return
        try:
            self.bridge.publish_board_config(self.board_id, config)
        except RuntimeError as e:
            QMessageBox.warning(self, "Not sent", f"{e} – start MQTT on the MQTT tab first.")
            return
        plans(self.window.settings)[self.board_id] = plan
        self.window.save_settings()
        n = len(config["targets"])
        self.window.log(f"Board {self.board_id}: runs {n} display{'s' if n != 1 else ''} by itself now")
        self.accept()


def _local_zone() -> str:
    """IANA name of this computer's time zone if we can tell, else Europe/Amsterdam."""
    try:
        import time
        from pathlib import Path as _P
        link = _P("/etc/localtime").resolve()
        if "zoneinfo/" in str(link):
            return str(link).split("zoneinfo/", 1)[1]
        if time.tzname and time.tzname[0] in ("CET", "CEST"):
            return "Europe/Amsterdam"
    except OSError:
        pass
    return "Europe/Amsterdam"

