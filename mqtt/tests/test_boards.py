import json

import pytest

from pypixelgui.config import DeviceEntry, Settings
from pypixelgui_mqtt import boards, flasher, ha
from pypixelgui_mqtt.relay import make_address

B = "hallway"


def _settings():
    a, b, c = (make_address(B, m) for m in ("AA:00:00:00:00:01", "AA:00:00:00:00:02", "AA:00:00:00:00:03"))
    return Settings(
        devices=[DeviceEntry(a, "LED_BLE_1", alias="left"), DeviceEntry(b, "LED_BLE_2", alias="right"),
                 DeviceEntry(c, "LED_BLE_3", alias="door"), DeviceEntry("11:22:33:44:55:66", "LED_BLE_9")],
        groups=[{"name": "Wide", "alias": "wide", "cols": 2, "rows": 1, "members": [a, b]}],
        presets=[
            {"name": "Home", "steps": [["mqtt", {"values": [{"topic": "z/s", "key": "temperature"}]}]]},
            {"name": "Weer", "steps": [["weather", {"latitude": 52.1, "longitude": 5.1, "label": "Utrecht"}]]},
            {"name": "Bus", "steps": [["transit", {"stop": "utvaar", "count": 2}]]},
            {"name": "Trein", "steps": [["transit", {"stop": "UT", "source": "ns"}]]},
            {"name": "Hi", "steps": [["send_text", {"text": "Hallo", "color": "#ff00ff"}]]},
            {"name": "Rainbow", "steps": [["send_text", {"text": "x", "color": "ffffff", "rainbow_mode": 2}]]},
            {"name": "Pic", "steps": [["image_file", {"file": "a.png"}]]},
        ],
        rotations=[{"name": "Lobby", "items": [{"preset": "Home", "seconds": 10}, {"preset": "Pic", "seconds": 5},
                                               {"preset": "Clock", "seconds": 20}]}],
    )


def test_presets_the_board_can_show():
    ok, skipped = boards.board_presets(_settings().presets)
    names = [p["name"] for p in ok]
    assert names == ["Clock", "Home", "Weer", "Bus", "Hi"]
    assert set(skipped) == {"Trein", "Rainbow", "Pic"}
    hi = next(p for p in ok if p["name"] == "Hi")
    assert hi == {"name": "Hi", "kind": "text", "text": "Hallo", "color": "ff00ff"}
    bus = next(p for p in ok if p["name"] == "Bus")
    assert bus["kind"] == "transit" and bus["stop"] == "utvaar" and bus["count"] == 2


def test_targets_on_a_board():
    targets = boards.board_targets(_settings(), B)
    assert [t.alias for t in targets] == ["left", "right", "door", "wide"]
    wide = targets[-1]
    assert (wide.cols, wide.rows) == (2, 1) and [m for m, _ in wide.members] == ["AA:00:00:00:00:01", "AA:00:00:00:00:02"]


def test_build_config_group_and_rotation():
    plan = {"targets": {"wide": {"width": 64, "height": 16, "rotation": "Lobby"},
                        "door": {"width": 32, "height": 32, "show": "weer"}},
            "ha_discovery": False, "lang": "en", "tz": "Europe/Amsterdam"}
    cfg = boards.build_config(_settings(), B, plan)
    json.loads(boards.dumps(cfg))  # serialisable
    by = {t["alias"]: t for t in cfg["targets"]}
    wide = by["wide"]
    assert (wide["width"], wide["height"]) == (128, 16)
    assert [(m["addr"], m["x"], m["y"]) for m in wide["members"]] == [("AA:00:00:00:00:01", 0, 0),
                                                                     ("AA:00:00:00:00:02", 64, 0)]
    assert wide["rotation"] == [{"preset": "Home", "seconds": 10.0}, {"preset": "Clock", "seconds": 20.0}]  # Pic dropped
    assert by["door"]["show"] == "Weer" and by["door"]["width"] == 32
    assert cfg["tz"] == "CET-1CEST,M3.5.0,M10.5.0/3" and cfg["lang"] == "en" and cfg["ha_discovery"] is False


def test_build_config_limits():
    s = _settings()
    with pytest.raises(ValueError, match="share a display"):
        boards.build_config(s, B, {"targets": {"wide": {}, "left": {}}})
    s.devices.append(DeviceEntry(make_address(B, "AA:00:00:00:00:04"), "LED_BLE_4", alias="back"))
    with pytest.raises(ValueError, match="at most 3"):
        boards.build_config(s, B, {"targets": {"wide": {}, "back": {}, "door": {}}})
    with pytest.raises(ValueError, match="by itself"):
        boards.build_config(s, B, {"targets": {"door": {"show": "Pic"}}})
    assert boards.build_config(s, "other-board", {"targets": {"door": {}}})["targets"] == []


def test_chip_names():
    assert boards.env_for_chip("ESP32-C6 (QFN40) (revision v0.1)") == "esp32-c6"
    assert boards.env_for_chip("ESP32") == "esp32"
    assert boards.env_for_chip("ESP8266") is None
    assert boards.firmware_url("esp32-c3").endswith("/esp32-firmware/pypixel-board-esp32-c3.bin")


def test_ha_availability_includes_boards():
    t = ha.Target("wide", "Wide", "Group", boards=("hallway",))
    cfgs = ha.configs(t, "pypixel", "homeassistant", ["Clock"], [])
    light = cfgs["homeassistant/light/pypixelgui_wide/light/config"]
    assert light["availability_mode"] == "any"
    assert {"topic": "pypixel/relay/hallway/status"} in light["availability"]
    plain = ha.configs(ha.Target("x", "X", "m"), "pypixel", "homeassistant", [], [])
    assert "availability_mode" not in plain["homeassistant/light/pypixelgui_x/light/config"]


def test_bridge_publishes_board_config_and_board_availability():
    from types import SimpleNamespace
    from pypixelgui.device_manager import DeviceManager
    from pypixelgui_mqtt.bridge import MqttBridge
    from fakes import FakeClient

    published = []

    class Mqtt:
        def __getattr__(self, name):
            return lambda *a, **k: None

        def publish(self, topic, payload=None, qos=0, retain=False):
            published.append((topic, payload, retain))
            return SimpleNamespace(wait_for_publish=lambda *_: None)

    mqtt = Mqtt()
    s = _settings()
    manager = DeviceManager(client_factory=FakeClient)
    bridge = MqttBridge(manager, s, client_factory=lambda: mqtt)
    bridge.start()
    try:
        bridge.connected = True
        cfg = boards.build_config(s, B, {"targets": {"door": {}}})
        bridge.publish_board_config(B, cfg)
        topic, payload, retain = published[-1]
        assert topic == "pypixel/relay/hallway/config" and retain
        assert json.loads(payload)["targets"][0]["alias"] == "door"
        targets = {addr: t for _alias, addr, t in bridge.targets()}
        assert targets["group:wide"].boards == ("hallway",) and targets["11:22:33:44:55:66"].boards == ()
    finally:
        bridge.stop()
        manager.shutdown()


class FakeSerial:
    """A board on a serial port: answers INFO and CONFIG like the firmware."""

    def __init__(self, replies):
        self.replies = replies
        self.sent = []
        self.out = b"ESP-ROM:esp32c6\r\nboot log\r\n"

    def __enter__(self):
        return self

    def __exit__(self, *a):
        pass

    def write(self, data):
        self.sent.append(data.decode())
        line = data.decode().strip()
        cmd = line.split(" ", 1)[0]
        self.out += ("PYPIXEL " + json.dumps(self.replies[cmd](line)) + "\r\n").encode()

    def flush(self):
        pass

    def read(self, n):
        chunk, self.out = self.out[:n], self.out[n:]
        return chunk


def test_provision_over_serial(monkeypatch):
    got = {}

    def config(line):
        got.update(json.loads(line[len("CONFIG "):]))
        return {"ok": True, "id": got.get("id") or "relay-abcdef"}

    fake = FakeSerial({"CONFIG": config, "INFO": lambda _: {"fw": "0.2.0", "id": "relay-abcdef", "mqtt": True}})
    monkeypatch.setattr(flasher, "_open", lambda port: fake)
    reply = flasher.provision("/dev/ttyX", {"wifi_ssid": "Home", "wifi_pass": "pw", "host": "mqtt.lan"})
    assert reply["ok"] and got["wifi_ssid"] == "Home" and got["host"] == "mqtt.lan"
    assert flasher.board_info("/dev/ttyX")["fw"] == "0.2.0"
    monkeypatch.setattr(flasher.time, "sleep", lambda s: None)
    assert flasher.wait_online("/dev/ttyX")["mqtt"] is True


def test_provision_refused(monkeypatch):
    fake = FakeSerial({"CONFIG": lambda _: {"ok": False, "error": "bad JSON"}})
    monkeypatch.setattr(flasher, "_open", lambda port: fake)
    with pytest.raises(flasher.FlashError, match="bad JSON"):
        flasher.provision("/dev/ttyX", {})


def test_flash_runs_esptool_and_reports_progress(monkeypatch, tmp_path):
    esptool = pytest.importorskip("esptool")  # not in the headless bridge install
    calls, progress = [], []

    def fake_main(args):
        calls.append(args)
        print("Writing at 0x00010000 [=====     ]  50.0% 900000/1800000 bytes...")
        print("Writing at 0x001c0000 [==========] 100.0% 1800000/1800000 bytes...")

    monkeypatch.setattr(esptool, "main", fake_main)
    image = tmp_path / "fw.bin"
    image.write_bytes(b"x")
    flasher.flash("/dev/ttyX", image, lambda pct, msg: progress.append(pct))
    args = calls[0]
    assert args[:2] == ["--port", "/dev/ttyX"] and args[-2:] == ["0x0", str(image)]
    assert "detect" in args and 50 in progress and progress[-1] == 100


def test_flash_error_is_readable(monkeypatch, tmp_path):
    esptool = pytest.importorskip("esptool")

    def fail(args):
        print("A fatal error occurred: Failed to connect to ESP32-C6: No serial data received.")
        raise SystemExit(2)

    monkeypatch.setattr(esptool, "main", fail)
    with pytest.raises(flasher.FlashError, match="Failed to connect"):
        flasher.flash("/dev/ttyX", tmp_path / "fw.bin")


def test_flash_without_esptool_says_so(monkeypatch, tmp_path):
    import sys
    monkeypatch.setitem(sys.modules, "esptool", None)  # like the headless bridge install
    with pytest.raises(flasher.FlashError, match="needs esptool"):
        flasher.flash("/dev/ttyX", tmp_path / "fw.bin")


def test_board_dialogs(monkeypatch, tmp_path):
    pytest.importorskip("PySide6.QtWidgets")
    monkeypatch.setenv("QT_QPA_PLATFORM", "offscreen")
    from PySide6.QtWidgets import QApplication
    from pypixelgui.device_manager import DeviceManager
    from pypixelgui.gui.main_window import MainWindow
    from pypixelgui_mqtt import board_dialogs
    from fakes import FakeClient

    monkeypatch.setattr(Settings, "save", lambda self, path=None: tmp_path / "c.json")
    QApplication.instance() or QApplication([])
    s = _settings()
    s.welcome_shown = True
    s.auto_connect = False
    win = MainWindow(DeviceManager(client_factory=FakeClient), s)
    try:
        monkeypatch.setattr(flasher, "list_ports", lambda: [("/dev/ttyACM0", "USB JTAG/serial debug unit")])
        setup = board_dialogs.SetupBoardDialog(win)
        assert setup.port.currentData() == "/dev/ttyACM0"

        sent = []
        bridge = type("B", (), {"publish_board_config": lambda self, b, c: sent.append((b, c))})()
        dlg = board_dialogs.BoardContentDialog(win, bridge, B)
        assert [t.alias for t, *_ in dlg.rows] == ["left", "right", "door", "wide"]
        assert [t.alias for t, run, *_ in dlg.rows if run.isChecked()] == ["door", "wide"]  # no doubles
        for t, run, sw, sh, show, rot in dlg.rows:  # run just the group, showing the clock
            run.setChecked(t.alias == "wide")
        dlg._save()
        board, cfg = sent[0]
        assert board == B and [t["alias"] for t in cfg["targets"]] == ["wide"]
        assert cfg["targets"][0]["show"] == "Clock"
        assert board_dialogs.plans(s)[B]["targets"]["wide"]["width"] == 64  # nothing connected: the 64x16 default
    finally:
        win.close()


def test_opening_the_port_does_not_reset_the_board(monkeypatch):
    """USB-serial boards reset when RTS is on and DTR off; toggling the lines one by one
    on open caused exactly that, so every status check restarted the board."""
    serial = pytest.importorskip("serial")  # not in the headless bridge install

    class Port:
        def __init__(self):
            self.changes = []

        def __setattr__(self, name, value):
            if name in ("dtr", "rts"):
                self.changes.append((name, value))
            object.__setattr__(self, name, value)

        def open(self):
            pass

    monkeypatch.setattr(serial, "Serial", Port)
    port = flasher._open("/dev/ttyUSB0")
    assert port.changes == []


def test_wait_online_explains_mqtt_failures(monkeypatch):
    class Board(FakeSerial):
        def write(self, data):
            self.sent.append(data.decode())
            self.out += (b"MQTT connect to mqtt.example failed (-2), retrying\r\n"
                         b'PYPIXEL {"wifi": true, "mqtt": false, "host": "mqtt.example"}\r\n')

    board = Board({})
    monkeypatch.setattr(flasher, "_open", lambda port: board)
    monkeypatch.setattr(flasher.time, "sleep", lambda s: None)
    progress = []
    with pytest.raises(flasher.FlashError, match="couldn't open a connection"):
        flasher.wait_online("/dev/ttyUSB0", timeout=0.5, progress=lambda p, m: progress.append(m))
    assert any("MQTT connect" in m for m in progress)
