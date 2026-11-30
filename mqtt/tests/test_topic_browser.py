import pytest

pytest.importorskip("PySide6.QtWidgets")

from pypixelgui_mqtt.topic_browser import flatten, guess  # noqa: E402


def test_flatten():
    assert flatten('{"temperature": 21.5, "nested": {"a": [1, 2]}, "ok": true}') == [
        ("temperature", 21.5), ("nested.a.0", 1), ("nested.a.1", 2), ("ok", True)]
    assert flatten("230") == [("", 230)]
    assert flatten("on") == [("", "on")]


def test_guess_labels_and_units():
    assert guess("zigbee2mqtt/kitchen", "temperature") == {
        "topic": "zigbee2mqtt/kitchen", "key": "temperature", "label": "Temp", "unit": "°C", "decimals": 1,
        "color": "ffaa33"}
    assert guess("home/power", "")["label"] == "power"[:10] or guess("home/power", "")["unit"] == "W"
    assert guess("homeassistant/sensor/outdoor/state", "")["label"] == "outdoor"


def test_browser_tree_and_selection(monkeypatch, qapp_env):
    from PySide6.QtCore import Qt
    from PySide6.QtWidgets import QApplication
    from pypixelgui.config import Settings
    from pypixelgui_mqtt import topic_browser

    QApplication.instance() or QApplication([])
    monkeypatch.setattr(topic_browser.TopicBrowserDialog, "_connect", lambda self: None)
    dlg = topic_browser.TopicBrowserDialog(None, Settings())
    try:
        for topic, payload in (("zigbee2mqtt/kitchen", b'{"temperature": 20.5, "humidity": 40}'),
                               ("home/power", b"230"), ("$SYS/broker/uptime", b"1")):
            dlg._on_message(None, None, type("M", (), {"topic": topic, "payload": payload})())
        dlg._update_tree()
        assert "$SYS/broker/uptime" not in dlg._items
        dlg._fields[("zigbee2mqtt/kitchen", "temperature")].setCheckState(0, Qt.Checked)
        dlg._items["home/power"].setCheckState(0, Qt.Checked)
        picked = dlg.selected()
        assert [(p["topic"], p["key"]) for p in picked] == [("home/power", ""), ("zigbee2mqtt/kitchen", "temperature")]
        assert dlg._items["home/power"].text(1) == "230"
        dlg.filter.setText("humid")
        assert dlg._items["home/power"].isHidden()
        assert not dlg._fields[("zigbee2mqtt/kitchen", "humidity")].isHidden()
    finally:
        dlg.done(0)


@pytest.fixture
def qapp_env(monkeypatch):
    monkeypatch.setenv("QT_QPA_PLATFORM", "offscreen")
