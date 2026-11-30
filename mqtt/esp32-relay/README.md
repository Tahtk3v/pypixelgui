# ESP32 board firmware

**Easiest: set it up from the app** – MQTT tab → *Set up an ESP32 (USB)…*; see
[docs/esp32-board.md](../../docs/esp32-board.md). This page is for building and flashing it
yourself.

The firmware is a Bluetooth **relay** for the bridge, and runs displays **by itself**
(clock, MQTT values, weather, departures, text, rotations, combined displays) when no
computer is on – see PROTOCOL.md for the config message.

Put a cheap ESP32 near your displays and the pypixelgui bridge (or the Home
Assistant add-on) can reach them over Wi-Fi – no Bluetooth needed on the
computer running the bridge, and displays can be anywhere in the house.

The relay only forwards Bluetooth messages; drawing, presets and live data all
happen in the bridge. Protocol: [PROTOCOL.md](PROTOCOL.md).

## Boards

Any ESP32 with Bluetooth LE: **ESP32-C6** (recommended – e.g. ESP32-C6-DevKitC-1,
Seeed XIAO ESP32C6), ESP32-S3, ESP32-C3 or the original ESP32. One relay handles
up to 3 displays at the same time.

## Flash it

With [PlatformIO](https://platformio.org/install) (VS Code extension or `pip install platformio`):

```bash
cd mqtt/esp32-relay
pio run -e esp32-c6 -t upload
```

Use `-e esp32-s3`, `-e esp32-c3` or `-e esp32` for other boards. With the Arduino
IDE instead: install the ESP32 boards (v3.x) and the libraries NimBLE-Arduino,
PubSubClient, ArduinoJson and WiFiManager, then open `src/main.cpp`.

## Set it up

1. Power it up. It opens a Wi-Fi network called **pypixel-relay-xxxxxx**.
2. Connect to it with your phone; a setup page opens (or go to http://192.168.4.1).
3. Pick your Wi-Fi and fill in the MQTT broker – the same one the bridge uses
   (for Home Assistant: its address, and the MQTT user you made for the bridge).
4. Save. The relay joins your Wi-Fi and shows up in the bridge's log.

To change the settings later, hold the **BOOT** button while powering it up.

## Use it

Scan in the desktop app (with the MQTT tab running) or `pypixelgui-bridge scan`:
displays seen by a relay appear as `relay:<relay name>/<address>`. Save them like
any other display – presets, groups, rotations and Home Assistant all work.
