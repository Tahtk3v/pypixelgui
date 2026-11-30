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
string) with the bytes after it, the way bleak reports it. Displays the board holds
itself don't advertise; scan results list them too, with `"held": true`.

# Standalone mode (v2)

The board can run displays by itself. What it runs is one **retained** message the app
publishes on `<base>/relay/<id>/config`:

```json
{"version": 1, "lang": "nl", "tz": "CET-1CEST,M3.5.0,M10.5.0/3",
 "ha_discovery": true, "ha_prefix": "homeassistant",
 "targets": [{
   "alias": "wide", "name": "Wide", "width": 128, "height": 16,
   "members": [{"addr": "AA:..:01", "name": "LED_BLE_1", "x": 0, "y": 0, "width": 64, "height": 16},
               {"addr": "AA:..:02", "name": "LED_BLE_2", "x": 64, "y": 0, "width": 64, "height": 16}],
   "presets": [{"name": "Clock", "kind": "clock", "style": 1, "show_date": true, "format_24": true},
               {"name": "Home", "kind": "values", "page_seconds": 4,
                "values": [{"topic": "zigbee2mqtt/kitchen", "key": "temperature", "label": "Temp",
                            "unit": "°C", "decimals": 1, "color": "ffaa33"}]},
               {"name": "Weer", "kind": "weather", "latitude": 52.09, "longitude": 5.12,
                "label": "Utrecht", "forecast_days": 2, "refresh": 600},
               {"name": "Bus", "kind": "transit", "stop": "<OVapi stop area code>", "lines": [],
                "count": 3, "label": "", "refresh": 60},
               {"name": "Hi", "kind": "text", "text": "Hallo", "color": "ff00ff"}],
   "show": "Clock",
   "rotation": [{"preset": "Home", "seconds": 20}, {"preset": "Clock", "seconds": 10}]}]}
```

A target is one display or a group drawn as one picture and cut into one part per
display (`members` with their position). At most 3 displays per board.

- **Who's in charge**: the board, except for targets with a display the bridge has
  connected through `connect` (until `disconnect`, the link drops, or
  `<base>/bridge/status` goes `offline`). Then the board shows `show`/`rotation` again.
- **Commands** (while the board is in charge), like the bridge: `<base>/<alias>/set` with
  JSON `state`, `brightness` (0–255), `text`, `color`, `effect`/`preset`, `rotation`; and
  `<base>/<alias>/set/<command>` for `send_text`, `set_brightness`, `set_power`,
  `show_slot`, `preset`, `rotation` (`start`/`stop`).
- **State**: `<base>/<alias>` (JSON, retained, with `"controller": "<id>"`) and
  `<base>/<alias>/status`.
- **Home Assistant**: with `ha_discovery`, the board publishes a light and a message text
  entity per target while the bridge is offline; availability is the board's or the
  bridge's status (`availability_mode: any`).
- Pictures are drawn on the board (Unifont 8×16) and uploaded as GIFs; a display only gets a
  new upload when its part of the picture changed.

## USB setup

At 115200 baud, one line per command; replies start with `PYPIXEL `:

| Send | Reply |
|---|---|
| `INFO` | `{"fw", "id", "mac", "chip", "wifi", "ssid", "mqtt", "host"}` |
| `CONFIG {"wifi_ssid", "wifi_pass", "host", "port", "user", "pass", "base", "id"}` | `{"ok": true, "id"}`, then the board restarts |
