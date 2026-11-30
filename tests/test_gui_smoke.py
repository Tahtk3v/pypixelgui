import pytest

pytest.importorskip("PySide6.QtWidgets")


def test_window_builds(monkeypatch, tmp_path, qapp_env):
    from PySide6.QtWidgets import QApplication
    from pypixelgui.config import Settings
    from pypixelgui.device_manager import DeviceManager
    from pypixelgui.gui.main_window import MainWindow
    from fakes import FakeClient

    monkeypatch.setattr(Settings, "save", lambda self, path=None: tmp_path / "c.json")
    app = QApplication.instance() or QApplication([])
    manager = DeviceManager(client_factory=FakeClient)
    win = MainWindow(manager, Settings())
    manager.connect("AA").result(2)
    win._upsert_item("AA", "LED test")
    app.processEvents()
    win._update_controls()
    assert win.disconnect_btn.isEnabled()
    win.close()


@pytest.fixture
def qapp_env(monkeypatch):
    monkeypatch.setenv("QT_QPA_PLATFORM", "offscreen")


def test_theme_switch_and_scan_cleanup(monkeypatch, tmp_path, qapp_env):
    from PySide6.QtGui import QPalette
    from PySide6.QtWidgets import QApplication
    from pypixelgui.config import Settings
    from pypixelgui.device_manager import DeviceManager, FoundDevice
    from pypixelgui.gui.main_window import MainWindow, ADDR_ROLE
    from fakes import FakeClient

    monkeypatch.setattr(Settings, "save", lambda self, path=None: tmp_path / "c.json")
    app = QApplication.instance() or QApplication([])
    manager = DeviceManager(client_factory=FakeClient)
    win = MainWindow(manager, Settings())
    try:
        win.set_theme("dark")
        assert app.palette().color(QPalette.Window).lightness() < 80
        win.set_theme("light")
        assert app.palette().color(QPalette.Window).lightness() > 180
        win.set_theme("system")

        for a in ("GONE", "STAYS", "CONNECTED"):
            win._upsert_item(a, a)
        manager.connect("CONNECTED").result(2)
        win._on_device_event("scan_finished", {"devices": [FoundDevice("x", "STAYS")]})
        left = {win.device_list.item(i).data(ADDR_ROLE) for i in range(win.device_list.count())}
        assert left == {"STAYS", "CONNECTED"}  # connected displays don't advertise, so they stay
    finally:
        win.close()


def test_send_all_auto_connect_and_status(monkeypatch, tmp_path, qapp_env):
    import time
    from PySide6.QtWidgets import QApplication
    from pypixelgui.config import Settings, DeviceEntry
    from pypixelgui.device_manager import DeviceManager
    from pypixelgui.gui.main_window import MainWindow
    from fakes import FakeClient

    monkeypatch.setattr(Settings, "save", lambda self, path=None: tmp_path / "c.json")
    app = QApplication.instance() or QApplication([])
    manager = DeviceManager(client_factory=FakeClient)
    settings = Settings(devices=[DeviceEntry("AA", "Left"), DeviceEntry("BB", "Right")],
                        welcome_shown=True)
    win = MainWindow(manager, settings)
    try:
        deadline = time.time() + 3  # saved displays connect by themselves
        while not (manager.is_connected("AA") and manager.is_connected("BB")) and time.time() < deadline:
            app.processEvents()
            time.sleep(0.02)
        assert manager.is_connected("AA") and manager.is_connected("BB")
        win._update_controls()
        assert win.statusBar().currentMessage().startswith("2 displays connected")

        win.send_all.setChecked(True)
        assert settings.send_all
        assert sorted(win.targets()) == ["AA", "BB"]
        win._run("set_brightness", {"level": 30})
        deadline = time.time() + 3
        clients = {c.address: c for c in FakeClient.instances if c.address in ("AA", "BB")}
        while time.time() < deadline and not all(
                any(n == "set_brightness" for n, _ in c.calls) for c in clients.values()):
            time.sleep(0.02)
        assert all(any(n == "set_brightness" for n, _ in c.calls) for c in clients.values())
        assert "sending to all" in win.statusBar().currentMessage()

        win.send_all.setChecked(False)
        win.device_list.setCurrentRow(0)
        assert len(win.targets()) == 1
    finally:
        win.close()


def test_auto_connect_off(monkeypatch, tmp_path, qapp_env):
    from PySide6.QtWidgets import QApplication
    from pypixelgui.config import Settings, DeviceEntry
    from pypixelgui.device_manager import DeviceManager
    from pypixelgui.gui.main_window import MainWindow
    from fakes import FakeClient

    monkeypatch.setattr(Settings, "save", lambda self, path=None: tmp_path / "c.json")
    QApplication.instance() or QApplication([])
    manager = DeviceManager(client_factory=FakeClient)
    win = MainWindow(manager, Settings(devices=[DeviceEntry("CC", "x")], auto_connect=False,
                                       welcome_shown=True))
    try:
        import time
        time.sleep(0.3)
        assert not manager.is_connected("CC")
    finally:
        win.close()


def test_settings_roundtrip_new_fields(tmp_path):
    from pypixelgui.config import Settings
    s = Settings(auto_connect=False, send_all=True, welcome_shown=True)
    p = s.save(tmp_path / "c.json")
    t = Settings.load(p)
    assert (t.auto_connect, t.send_all, t.welcome_shown) == (False, True, True)
    assert Settings.load(tmp_path / "missing.json").auto_connect is True


def test_mqtt_values_box(monkeypatch, tmp_path, qapp_env):
    pytest.importorskip("pypixelgui_mqtt")
    from PySide6.QtWidgets import QApplication
    from pypixelgui.config import Settings
    from pypixelgui.device_manager import DeviceManager
    from pypixelgui.gui.main_window import MainWindow
    from pypixelgui.live import mqtt_values
    from fakes import FakeClient

    monkeypatch.setattr(Settings, "save", lambda self, path=None: tmp_path / "c.json")
    QApplication.instance() or QApplication([])
    mqtt_values.reset()
    win = MainWindow(DeviceManager(client_factory=FakeClient), Settings(welcome_shown=True))
    try:
        live = win.live_tab
        live._mqtt_add_row({"topic": "home/power", "label": "Power", "unit": "W"})
        entry = live._mqtt_entry()
        assert entry["steps"][0][0] == "mqtt"
        topics = [v["topic"] for v in entry["steps"][0][1]["values"]]
        assert topics == ["zigbee2mqtt/Living room sensor", "home/power"]
        win.show()
        win.tabs.setCurrentIndex(win.tabs.indexOf(live.parentWidget().parentWidget()))
        live._mqtt_refresh_now()
        assert "home/power" in mqtt_values.wanted()
        mqtt_values.update("home/power", b"230")
        live._mqtt_refresh_now()
        assert live.mqtt_table.item(1, 6).text() == "230W"
        live._mqtt_add_row({"topic": "bad/#"})
        assert live._mqtt_entry() is None
    finally:
        win.close()
        mqtt_values.reset()


def test_closed_window_never_pops_up_the_welcome(monkeypatch, tmp_path, qapp_env):
    """The first-run guide is modal; a closed window showing it would block forever."""
    import time
    from PySide6.QtWidgets import QApplication, QMessageBox
    from pypixelgui.config import Settings
    from pypixelgui.device_manager import DeviceManager
    from pypixelgui.gui.main_window import MainWindow
    from fakes import FakeClient

    monkeypatch.setattr(Settings, "save", lambda self, path=None: tmp_path / "c.json")
    shown = []
    monkeypatch.setattr(QMessageBox, "exec", lambda self: shown.append(self) or 0)
    app = QApplication.instance() or QApplication([])
    win = MainWindow(DeviceManager(client_factory=FakeClient), Settings())
    win.close()
    time.sleep(0.4)
    app.processEvents()
    assert shown == []
