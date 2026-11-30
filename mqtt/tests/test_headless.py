import json

import pytest

from pypixelgui.config import DeviceEntry, Settings
from pypixelgui.device_manager import FoundDevice
from pypixelgui_mqtt import headless
from pypixelgui_mqtt.bridge import MqttSettings


@pytest.fixture
def cfg(tmp_path, monkeypatch):
    path = tmp_path / "config.json"

    class FakeManager:  # scan without Bluetooth
        def __init__(self, *a, **k):
            pass

        def scan(self, seconds):
            class F:
                def result(self, timeout=None):
                    return [FoundDevice("iledcolor-23D4", "AA:BB", kind="iledcolor",
                                        panel={"width": 64, "height": 16, "color_type": 3}),
                            FoundDevice("LED_BLE_1", "CC:DD")]
            return F()

        def shutdown(self):
            pass
    monkeypatch.setattr("pypixelgui.device_manager.DeviceManager", FakeManager)
    return path


def run(path, *argv):
    return headless.main(["--config", str(path), *argv])


def test_setup_from_a_terminal(cfg, capsys):
    assert run(cfg, "scan") == 0
    assert "iledcolor-23D4" in capsys.readouterr().out
    assert run(cfg, "add", "AA:BB", "--name", "Window") == 0
    assert run(cfg, "add", "CC:DD") == 0
    assert run(cfg, "mqtt", "--host", "homeassistant.local", "--username", "mqtt", "--password", "pw",
               "--no-ha-discovery") == 0
    s = Settings.load(cfg)
    window = s.find("AA:BB")
    assert window.kind == "iledcolor" and window.panel["width"] == 64 and window.hold
    assert s.find("CC:DD").kind == "ipixel"
    m = MqttSettings.from_settings(s)
    assert (m.host, m.username, m.ha_discovery, m.enabled) == ("homeassistant.local", "mqtt", False, True)
    assert run(cfg, "list") == 0
    assert "window" in capsys.readouterr().out
    assert run(cfg, "remove", "window") == 0
    assert Settings.load(cfg).find("AA:BB") is None


def test_iledcolor_needs_to_be_seen(cfg, capsys):
    assert run(cfg, "add", "EE:FF", "--kind", "iledcolor") == 1


def test_run_without_displays_explains(cfg, capsys):
    assert run(cfg) == 2
    assert "scan" in capsys.readouterr().err


def test_env_overrides_for_containers():
    cfg = headless._env_overrides(MqttSettings(), {
        "PYPIXELGUI_MQTT_HOST": "core-mosquitto", "PYPIXELGUI_MQTT_PORT": "1884",
        "PYPIXELGUI_MQTT_TLS": "1", "PYPIXELGUI_MQTT_HA_DISCOVERY": "0", "PYPIXELGUI_MQTT_USERNAME": ""})
    assert (cfg.host, cfg.port, cfg.tls, cfg.ha_discovery, cfg.username) == ("core-mosquitto", 1884, True, False, "")


def test_startup_discovery_auto_adds_and_learns_panels(cfg, tmp_path):
    import threading
    s = Settings(devices=[DeviceEntry(address="AA:BB", name="Window", kind="iledcolor", hold=True)])  # size unknown

    class Bridge:
        published = 0

        def publish_all(self):
            Bridge.published += 1

    class M:
        hints = {}
        held = set()

        def scan(self, seconds):
            class F:
                def result(self, timeout=None):
                    return [FoundDevice("iledcolor-23D4", "AA:BB", kind="iledcolor",
                                        panel={"width": 64, "height": 16, "color_type": 3}),
                            FoundDevice("LED_BLE_1", "CC:DD")]
            return F()

        def remember(self, address, kind, panel, password):
            M.hints[address] = (kind, panel)

        def set_hold(self, address, on):
            M.held.add(address)

    stop = threading.Event()
    import pypixelgui_mqtt.headless as h
    orig = h.threading.Event.wait
    h.threading.Event.wait = lambda self, t=None: False  # skip the start-up delay
    try:
        headless._discover(M(), s, Bridge(), cfg, True, stop)
    finally:
        h.threading.Event.wait = orig
    saved = Settings.load(cfg)
    assert saved.find("AA:BB").panel["width"] == 64           # learned the size
    assert saved.find("CC:DD") is not None                   # auto-added
    assert M.held == {"AA:BB", "CC:DD"} and Bridge.published == 1


def test_home_assistant_addon_options(cfg, tmp_path):
    opts = tmp_path / "options.json"
    opts.write_text(json.dumps({"auto_add_displays": True, "base_topic": "leds", "allow_clear": True,
                                "ns_api_key": "k", "log_level": "info",
                                "displays": [{"address": "AA:BB", "name": "Kitchen", "type": "iledcolor"},
                                             {"address": "relay:hallway/CC:DD"}]}))
    assert run(cfg, "apply-options", str(opts)) == 0
    s = Settings.load(cfg)
    assert s.find("AA:BB").kind == "iledcolor" and s.find("AA:BB").hold
    assert s.find("relay:hallway/CC:DD").kind == "ipixel"
    m = MqttSettings.from_settings(s)
    assert (m.base_topic, m.allow_destructive, s.api_keys["ns"]) == ("leds", True, "k")
    assert run(cfg, "apply-options", str(opts)) == 0      # idempotent
    assert len(Settings.load(cfg).devices) == 2
