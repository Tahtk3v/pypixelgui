# ESP32 relay protocol (v1)

An ESP32 relay forwards Bluetooth LE traffic between the pypixelgui MQTT bridge
and LED displays near it. It knows nothing about displays: the bridge sends
ready-made Bluetooth writes and gets notifications back. All messages are JSON
on MQTT; binary data is base64.

`<base>` is the bridge's base topic (default `pypixel`), `<id>` the relay's
name (default `relay-<last 6 hex digits of its MAC>`).

| Topic | Direction | Payload |
|---|---|---|
| `<base>/relay/<id>/status` | relay → bridge | `online` / `offline` – retained; `offline` is the MQTT last will |
| `<base>/relay/<id>/cmd` | bridge → relay | a command |
| `<base>/relay/<id>/evt` | relay → bridge | a reply or an event |

Every command has `op` and `id` (a number). The relay answers with an event
with the same `op` and `id`, `ok: true|false` and, on failure, `error`.
Bluetooth addresses are `AA:BB:CC:DD:EE:FF`; characteristic UUIDs are the full
128-bit form in lower case.

## Commands

| op | fields | reply fields |
|---|---|---|
| `scan` | `seconds` | `devices`: `[{addr, name, rssi, mfg: {"<company id>": "<base64>"}}]` |
| `connect` | `addr` | `mtu` (negotiated ATT MTU) |
| `disconnect` | `addr` | – |
| `subscribe` | `addr`, `uuid`, `on` (bool) | – |
| `write` | `addr`, `uuid`, `data`, `response` (bool) | only when `response` is true – or on failure |

`write` with `response: false` is fire-and-forget: the relay replies only if
it fails (`id` is 0 then). Commands for one display are handled in order.

## Events

| op | fields | when |
|---|---|---|
| `hello` | `fw`, `mac`, `max_conn` | after connecting to MQTT |
| `notification` | `addr`, `uuid`, `data` | a subscribed characteristic changed |
| `disconnected` | `addr`, `reason` | the Bluetooth link to a display dropped |

Manufacturer data in scan results is keyed by the 16-bit company id (decimal
string) with the bytes after it, the way bleak reports it.
