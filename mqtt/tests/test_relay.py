"""ESP32 relay transport, end to end against a simulated relay and displays."""

import base64
import json
import threading
import time

import pytest

from pypixelgui import transports
from pypixelgui.config import DeviceEntry, Settings
from pypixelgui.device_manager import DeviceManager
from pypixelgui.drivers import iledcolor_protocol as ilp
from pypixelgui_mqtt.relay import RelayError, RelayHub, make_address

IPIXEL_WRITE = "0000fa02-0000-1000-8000-00805f9b34fb"
IPIXEL_NOTIFY = "0000fa03-0000-1000-8000-00805f9b34fb"


class ILedPeripheral:
    """Answers like an iLEDColor panel."""
    mfg = {21505: bytes.fromhex("424402001000400300000900020094000000")}  # 64x16 RGB888
    name = "iledcolor-23D4"

    def __init__(self):
        self.received = bytearray()

    def write(self, uuid, data):
        cmd, body = data[1], data[4:-2]
        if cmd == ilp.CMD_FRAGMENT:
            self.received += body[6:]
            ack = bytes([0x54, 0, 0, 5]) + body[:4] + b"\x01"
            return [(ilp.CHAR_NOTIFY, ack + ilp.checksum(ack).to_bytes(2, "big"))]
        reply = {ilp.CMD_CONNECT: b"\x00\xba", ilp.CMD_VERIFY_PASSWORD: b"\x03"}.get(cmd, b"\x01")
        return [(ilp.CHAR_NOTIFY, ilp.build_frame(cmd, reply))]


class IPixelPeripheral:
    """Answers like an iPixel (pypixelcolor) display: device info, then one ack per window."""
    mfg = {}
    name = "LED_BLE_1"

    def __init__(self):
        self.writes = []
        self._window_left = 0

    def write(self, uuid, data):
        self.writes.append(bytes(data))
        if data[:4] == bytes([8, 0, 1, 0x80]):          # get device info
            return [(IPIXEL_NOTIFY, bytes([0, 0, 0, 0, 131, 0, 0, 0, 0, 0, 255]))]   # 64x16
        if len(data) >= 4 and data[2:4] == bytes([5, 0x80]):   # firmware version query
            return [(IPIXEL_NOTIFY, bytes([0] * 8))]
        if self._window_left == 0:                       # first chunk of a window: 2-byte LE length
            self._window_left = int.from_bytes(data[:2], "little")
        self._window_left -= len(data)
        if self._window_left <= 0:
            self._window_left = 0
            return [(IPIXEL_NOTIFY, bytes([5, 0, 0, 0, 3]))]   # window done (and all done)
        return []


class FakeRelay:
    """Implements the relay side of PROTOCOL.md, in-process."""

    def __init__(self, hub: RelayHub, relay_id: str, peripherals: dict):
        self.hub, self.id, self.peripherals = hub, relay_id, peripherals
        self.connected: set[str] = set()
        self.subscribed: set[tuple[str, str]] = set()
        self.commands = []
        #: Report UUIDs like NimBLE does for standard ones ("0xfa03"), as firmware 0.2.0 did.
        self.short_uuids = False

    def online(self):
        self.hub.handle(f"pypixel/relay/{self.id}/status", b"online")
        self._evt({"op": "hello", "fw": "test", "max_conn": 3})

    def _evt(self, evt):
        # deliver from another thread, like paho does
        threading.Thread(target=self.hub.handle,
                         args=(f"pypixel/relay/{self.id}/evt", json.dumps(evt).encode())).start()

    def on_cmd(self, payload: str):
        cmd = json.loads(payload)
        self.commands.append(cmd["op"])
        op, rid, addr = cmd["op"], cmd["id"], cmd.get("addr", "")
        reply = {"op": op, "id": rid, "ok": True}
        if op == "scan":
            reply["devices"] = [{"addr": mac, "name": p.name, "rssi": -50,
                                 "mfg": {str(k): base64.b64encode(v).decode() for k, v in p.mfg.items()}}
                                for mac, p in self.peripherals.items()]
        elif op == "connect":
            if addr not in self.peripherals:
                reply = {"op": op, "id": rid, "ok": False, "error": "not found"}
            else:
                self.connected.add(addr)
                reply["mtu"] = 247
        elif op == "disconnect":
            self.connected.discard(addr)
        elif op == "subscribe":
            (self.subscribed.add if cmd["on"] else self.subscribed.discard)((addr, cmd["uuid"]))
        elif op == "write":
            for uuid, data in self.peripherals[addr].write(cmd["uuid"], base64.b64decode(cmd["data"])):
                if (addr, uuid) in self.subscribed:
                    if self.short_uuids and uuid.endswith("-0000-1000-8000-00805f9b34fb"):
                        uuid = "0x" + uuid[4:8]
                    self._evt({"op": "notification", "addr": addr, "uuid": uuid,
                               "data": base64.b64encode(data).decode()})
            if not cmd.get("response"):
                return
        self._evt(reply)


@pytest.fixture
def setup():
    relays = {}

    def publish(topic, payload):
        relay_id = topic.split("/")[2]
        relays[relay_id].on_cmd(payload)
    hub = RelayHub(publish, "pypixel")
    hub.start()
    led, pix = ILedPeripheral(), IPixelPeripheral()
    relay = FakeRelay(hub, "hallway", {"AA:BB:CC:00:00:01": led, "AA:BB:CC:00:00:02": pix})
    relays["hallway"] = relay
    relay.online()
    time.sleep(0.05)
    manager = DeviceManager(scan_func=lambda t: transports.scan_all(t))
    yield manager, hub, relay, led, pix
    manager.shutdown()
    hub.stop()


def test_scan_through_relay(setup):
    manager, hub, relay, *_ = setup
    found = {d.address: d for d in manager.scan(1).result(10)}
    led = found[make_address("hallway", "AA:BB:CC:00:00:01")]
    assert led.kind == "iledcolor" and led.panel["width"] == 64
    assert found[make_address("hallway", "AA:BB:CC:00:00:02")].kind == "ipixel"


def test_iledcolor_through_relay(setup):
    manager, hub, relay, led, _ = setup
    addr = make_address("hallway", "AA:BB:CC:00:00:01")
    manager.scan(1).result(10)                      # learns the panel size
    manager.connect(addr).result(10)
    assert manager.device_info(addr).width == 64
    manager.run(addr, "send_text", {"text": "Hi via relay", "animation": "static"}).result(15)
    pkg = bytes(led.received)
    assert pkg and pkg[24 + 11] == ilp.TYPE_BITMAP   # a whole bitmap program arrived over the relay


@pytest.mark.parametrize("short_uuids", [False, True])
def test_ipixel_through_relay(setup, short_uuids):
    manager, hub, relay, _, pix = setup
    relay.short_uuids = short_uuids
    addr = make_address("hallway", "AA:BB:CC:00:00:02")
    manager.remember(addr, "ipixel")
    manager.connect(addr).result(20)
    info = manager.device_info(addr)
    assert (info.width, info.height) == (64, 16)
    manager.run(addr, "set_brightness", {"level": 40}).result(15)
    assert bytes([5, 0, 4, 0x80, 40]) in pix.writes
    from pypixelgui import presets
    before = len(pix.writes)
    manager.run_preset(addr, presets.find("CYBER")).result(30)   # GIF upload: several packets, window ack
    sent = b"".join(pix.writes[before:])
    assert len(pix.writes) - before > 2 and b"GIF89a" in sent


def test_offline_relay_and_lost_link(setup):
    manager, hub, relay, _, _ = setup
    with pytest.raises(RelayError, match="offline"):
        manager.connect(make_address("kitchen", "AA:BB:CC:00:00:09")).result(10)
    addr = make_address("hallway", "AA:BB:CC:00:00:01")
    manager.scan(1).result(10)
    manager.connect(addr).result(10)
    hub.handle("pypixel/relay/hallway/status", b"offline")   # relay lost power
    time.sleep(0.1)
    assert not manager.is_connected(addr)


def test_full_uuid():
    from pypixelgui_mqtt.relay import full_uuid
    assert full_uuid("0xFA03") == "0000fa03-0000-1000-8000-00805f9b34fb"
    assert full_uuid("fa02") == "0000fa02-0000-1000-8000-00805f9b34fb"
    assert full_uuid("0000FA03-0000-1000-8000-00805F9B34FB") == "0000fa03-0000-1000-8000-00805f9b34fb"
    assert full_uuid("6e400001-b5a3-f393-e0a9-e50e24dcca9e") == "6e400001-b5a3-f393-e0a9-e50e24dcca9e"
