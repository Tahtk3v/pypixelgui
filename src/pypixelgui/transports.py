"""Pluggable Bluetooth transports.

Normally displays are reached with the computer's own Bluetooth (bleak). Other
modules can register a *transport* for addresses with a prefix – for example
the MQTT add-on's ESP32 relays (``relay:<relay-id>/<MAC>``), which forward
Bluetooth messages for displays out of this computer's range.

A transport provides a bleak-like client (``connect``, ``disconnect``,
``is_connected``, ``write_gatt_char``, ``start_notify``, ``stop_notify``,
``mtu_size``) and an optional scan. pypixelcolor creates its own BleakClient,
so :func:`install` swaps the class it uses for a factory that picks the right
transport by address.
"""

from __future__ import annotations

import asyncio
import logging
from typing import Any, Awaitable, Callable, Protocol

log = logging.getLogger(__name__)


class Transport(Protocol):
    prefix: str  # e.g. "relay:"

    def client(self, address: str, disconnected_callback=None) -> Any: ...

    async def scan(self, timeout: float) -> list: ...  # FoundDevice objects


_transports: dict[str, Transport] = {}
_installed = False


def register(transport: Transport) -> None:
    _transports[transport.prefix] = transport
    install()


def unregister(prefix: str) -> None:
    _transports.pop(prefix, None)


def for_address(address: str) -> Transport | None:
    for prefix, t in _transports.items():
        if address.startswith(prefix):
            return t
    return None


def registered() -> list[Transport]:
    return list(_transports.values())


def ble_client(address: str, disconnected_callback=None, **kwargs) -> Any:
    """A Bluetooth client for ``address`` – a registered transport's, or bleak's."""
    t = for_address(address)
    if t is not None:
        return t.client(address, disconnected_callback)
    from bleak import BleakClient
    return BleakClient(address, disconnected_callback=disconnected_callback, **kwargs)


async def scan_all(timeout: float) -> list:
    """Displays seen by every registered transport (failures are logged and skipped)."""
    if not _transports:
        return []
    results = await asyncio.gather(*(t.scan(timeout) for t in _transports.values()), return_exceptions=True)
    found = []
    for t, r in zip(list(_transports.values()), results):
        if isinstance(r, Exception):
            log.warning("scan via %s failed: %s", t.prefix, r)
        else:
            found.extend(r)
    return found


def install() -> None:
    """Make pypixelcolor create its Bluetooth clients through :func:`ble_client`."""
    global _installed
    if _installed:
        return
    try:
        from pypixelcolor.lib import device_session
    except ImportError:
        return

    class _Factory:
        """Stands in for ``BleakClient`` inside pypixelcolor."""
        def __new__(cls, address, *args, **kwargs):
            return ble_client(address, *args, **kwargs)

    device_session.BleakClient = _Factory
    _installed = True
