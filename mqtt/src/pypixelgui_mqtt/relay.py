"""ESP32 Bluetooth relays: reach displays through an ESP32 (e.g. an ESP32-C6)
on Wi-Fi instead of this computer's own Bluetooth.

The relay is deliberately simple – it only forwards Bluetooth messages. All
drawing, presets and live data stay in the bridge. Protocol (JSON over MQTT,
see ``mqtt/esp32-relay/PROTOCOL.md``):

    <base>/relay/<id>/status   online | offline   (relay → bridge, retained, LWT)
    <base>/relay/<id>/cmd      {"op": ..., "id": n, ...}   (bridge → relay)
    <base>/relay/<id>/evt      {"op": ..., "id": n, "ok": true, ...}   (relay → bridge)

Displays behind a relay get addresses like ``relay:<id>/AA:BB:CC:DD:EE:FF`` and
work everywhere a normal address does (GUI, groups, presets, Home Assistant).
"""

from __future__ import annotations

import asyncio
import base64
import itertools
import json
import logging
import threading
from typing import Any, Callable

from pypixelgui import transports
from pypixelgui.device_manager import FoundDevice, classify

log = logging.getLogger(__name__)

PREFIX = "relay:"
TIMEOUTS = {"connect": 25.0, "disconnect": 8.0, "write": 8.0, "subscribe": 8.0}


def make_address(relay_id: str, mac: str) -> str:
    return f"{PREFIX}{relay_id}/{mac.upper()}"


def split_address(address: str) -> tuple[str, str]:
    relay_id, _, mac = address[len(PREFIX):].partition("/")
    return relay_id, mac


BASE_UUID_TAIL = "-0000-1000-8000-00805f9b34fb"


def full_uuid(uuid: Any) -> str:
    """The 128-bit form of a UUID. Boards may report standard Bluetooth UUIDs in short
    form ("0xfa03"); the app always uses the full form ("0000fa03-0000-1000-8000-…")."""
    text = str(uuid).strip().lower()
    short = text[2:] if text.startswith("0x") else text
    if len(short) == 4 and all(c in "0123456789abcdef" for c in short):
        return f"0000{short}{BASE_UUID_TAIL}"
    if len(short) == 8 and all(c in "0123456789abcdef" for c in short):
        return f"{short}{BASE_UUID_TAIL}"
    return text


class RelayError(RuntimeError):
    pass


class RelayHub:
    """Talks to every relay through the bridge's MQTT connection and registers the
    ``relay:`` transport. ``publish(topic, payload)`` must be thread-safe (paho's is)."""

    prefix = PREFIX

    def __init__(self, publish: Callable[[str, str], None], base_topic: str):
        self._publish = publish
        self.base = base_topic.strip("/")
        self.online: dict[str, dict] = {}       # relay id → hello info
        self._ids = itertools.count(1)
        self._pending: dict[int, tuple[asyncio.AbstractEventLoop, asyncio.Future]] = {}
        self._clients: dict[str, "RelayClient"] = {}  # address → connected client
        self._lock = threading.Lock()

    # --- wiring ------------------------------------------------------------------

    def topics(self) -> list[str]:
        return [f"{self.base}/relay/+/status", f"{self.base}/relay/+/evt"]

    def start(self) -> None:
        transports.register(self)

    def stop(self) -> None:
        transports.unregister(PREFIX)
        with self._lock:
            pending, self._pending = dict(self._pending), {}
        for loop, fut in pending.values():
            loop.call_soon_threadsafe(_fail, fut, RelayError("MQTT bridge stopped"))

    def handle(self, topic: str, payload: bytes) -> bool:
        """Route a relay message (called from paho's thread). True if it was one."""
        parts = topic.split("/")
        base = self.base.split("/")
        if parts[:len(base)] != base or len(parts) != len(base) + 3 or parts[len(base)] != "relay":
            return False
        relay_id, kind = parts[len(base) + 1], parts[len(base) + 2]
        if kind == "status":
            state = payload.decode(errors="ignore").strip().lower()
            if state == "online":
                self.online.setdefault(relay_id, {})
            else:
                self.online.pop(relay_id, None)
                self._relay_gone(relay_id)
            return True
        if kind != "evt":
            return False
        try:
            evt = json.loads(payload.decode("utf-8"))
        except ValueError:
            log.warning("relay %s sent invalid JSON", relay_id)
            return True
        self._event(relay_id, evt)
        return True

    # --- requests ------------------------------------------------------------------

    async def request(self, relay_id: str, op: str, timeout: float | None = None, **fields) -> dict:
        if relay_id not in self.online:
            raise RelayError(f"relay “{relay_id}” is offline")
        loop = asyncio.get_running_loop()
        fut = loop.create_future()
        rid = next(self._ids)
        with self._lock:
            self._pending[rid] = (loop, fut)
        self._publish(f"{self.base}/relay/{relay_id}/cmd", json.dumps({"op": op, "id": rid, **fields}))
        try:
            reply = await asyncio.wait_for(fut, timeout or TIMEOUTS.get(op, 10.0))
        except asyncio.TimeoutError:
            raise RelayError(f"relay “{relay_id}” didn't answer ({op})") from None
        finally:
            with self._lock:
                self._pending.pop(rid, None)
        if not reply.get("ok", False):
            raise RelayError(f"relay “{relay_id}”: {reply.get('error') or op + ' failed'}")
        return reply

    def send(self, relay_id: str, op: str, **fields) -> None:
        """Fire-and-forget (write without response)."""
        self._publish(f"{self.base}/relay/{relay_id}/cmd", json.dumps({"op": op, "id": 0, **fields}))

    def _event(self, relay_id: str, evt: dict) -> None:
        op = evt.get("op")
        if op == "hello":
            self.online[relay_id] = evt
            return
        if op == "notification":
            client = self._clients.get(make_address(relay_id, evt.get("addr", "")))
            if client is not None:
                client._notification(evt.get("uuid", ""), base64.b64decode(evt.get("data", "")))
            return
        if op == "disconnected":
            client = self._clients.pop(make_address(relay_id, evt.get("addr", "")), None)
            if client is not None:
                client._lost()
            return
        rid = evt.get("id")
        with self._lock:
            waiting = self._pending.get(rid)
        if waiting is not None:
            loop, fut = waiting
            loop.call_soon_threadsafe(_resolve, fut, evt)
        elif not evt.get("ok", True):
            log.warning("relay %s: %s failed: %s", relay_id, op, evt.get("error"))

    def _relay_gone(self, relay_id: str) -> None:
        for address in [a for a in self._clients if split_address(a)[0] == relay_id]:
            client = self._clients.pop(address)
            client._lost()

    # --- transport interface ---------------------------------------------------------

    def client(self, address: str, disconnected_callback=None) -> "RelayClient":
        return RelayClient(self, address, disconnected_callback)

    async def scan(self, timeout: float) -> list[FoundDevice]:
        async def one(relay_id):
            reply = await self.request(relay_id, "scan", timeout=timeout + 10, seconds=timeout)
            out = []
            for d in reply.get("devices", []):
                mfg = {int(cid): base64.b64decode(data) for cid, data in (d.get("mfg") or {}).items()}
                kind = classify(d.get("name", ""), mfg)
                if kind:
                    out.append(FoundDevice(name=d.get("name") or "LED display",
                                           address=make_address(relay_id, d["addr"]), rssi=d.get("rssi"),
                                           kind=kind[0], panel=kind[1]))
            return out
        results = await asyncio.gather(*(one(r) for r in list(self.online)), return_exceptions=True)
        found = []
        for r in results:
            if isinstance(r, Exception):
                log.warning("relay scan failed: %s", r)
            else:
                found.extend(r)
        return found


def _resolve(fut: asyncio.Future, value) -> None:
    if not fut.done():
        fut.set_result(value)


def _fail(fut: asyncio.Future, exc: Exception) -> None:
    if not fut.done():
        fut.set_exception(exc)


class RelayClient:
    """Bleak-like client whose Bluetooth traffic goes through a relay."""

    def __init__(self, hub: RelayHub, address: str, disconnected_callback=None):
        self.hub = hub
        self.address = address
        self.relay_id, self.mac = split_address(address)
        self._disconnected_callback = disconnected_callback
        self._handlers: dict[str, Callable] = {}
        self._loop: asyncio.AbstractEventLoop | None = None
        self.is_connected = False
        self.mtu_size = 23

    async def connect(self, **_ignored) -> bool:
        self._loop = asyncio.get_running_loop()
        reply = await self.hub.request(self.relay_id, "connect", addr=self.mac)
        self.mtu_size = int(reply.get("mtu") or 23)
        self.is_connected = True
        self.hub._clients[self.address] = self
        return True

    async def disconnect(self) -> bool:
        self.hub._clients.pop(self.address, None)
        was = self.is_connected
        self.is_connected = False
        if was:
            try:
                await self.hub.request(self.relay_id, "disconnect", addr=self.mac)
            except RelayError as e:
                log.debug("relay disconnect: %s", e)
        return True

    async def write_gatt_char(self, char_specifier: Any, data: bytes, response: bool = False) -> None:
        if not self.is_connected:
            raise RelayError(f"{self.address} is not connected")
        fields = {"addr": self.mac, "uuid": str(char_specifier), "data": base64.b64encode(bytes(data)).decode(),
                  "response": bool(response)}
        if response:
            await self.hub.request(self.relay_id, "write", **fields)
        else:
            self.hub.send(self.relay_id, "write", **fields)

    async def start_notify(self, char_specifier: Any, callback: Callable, **_ignored) -> None:
        uuid = full_uuid(char_specifier)
        self._handlers[uuid] = callback
        await self.hub.request(self.relay_id, "subscribe", addr=self.mac, uuid=uuid, on=True)

    async def stop_notify(self, char_specifier: Any) -> None:
        uuid = full_uuid(char_specifier)
        self._handlers.pop(uuid, None)
        await self.hub.request(self.relay_id, "subscribe", addr=self.mac, uuid=uuid, on=False)

    # --- from the hub (paho thread) -----------------------------------------------------

    def _notification(self, uuid: str, data: bytes) -> None:
        handler = self._handlers.get(full_uuid(uuid))
        if handler is not None and self._loop is not None:
            self._loop.call_soon_threadsafe(handler, None, bytearray(data))

    def _lost(self) -> None:
        self.is_connected = False
        if self._disconnected_callback is not None and self._loop is not None:
            self._loop.call_soon_threadsafe(self._disconnected_callback, self)
