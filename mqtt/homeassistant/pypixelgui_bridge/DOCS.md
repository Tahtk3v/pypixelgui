# pypixelgui bridge

Shows text, images, presets, weather, Dutch public transport departures and
event schedules on **iPixel Color** and **iLEDColor** Bluetooth LED displays,
controlled from Home Assistant.

## Setup

1. Install and start the **Mosquitto broker** add-on (if you haven't already) and
   enable the MQTT integration.
2. Install this add-on and start it. With *Add displays automatically* on, every
   display within Bluetooth range is found and added.
3. The displays appear under *Settings → Devices & services → MQTT*.

Close the phone app first – the displays accept one Bluetooth connection at a time.

## Displays out of Bluetooth range

Flash an ESP32 (an ESP32-C6 works well) with the relay firmware from
`mqtt/esp32-relay` in the repository, place it near the displays and point it at
the same MQTT broker. Displays it can see are found and added like nearby ones.

## In Home Assistant

Each display (and each display group) gets:

- a **light**: on/off, brightness, and *effect* = any preset
- a **Message** text box – type something and it appears on the display
- **Preset** and **Rotation** selects
- a **Hold connection** switch (keeps phones from taking over the display)
- a **Bluetooth** connectivity sensor

Example automation action:

```yaml
action: light.turn_on
target: {entity_id: light.led_ble_1}
data: {effect: "CYBER"}
```

## Presets, rotations and groups

This includes presets that show values from MQTT topics (Live tab → *MQTT values*):
the add-on subscribes to those topics on the same broker. Make them in the desktop app (pypixelgui), then copy its settings file
`config.json` – *Help → Open settings folder* in the app; on a Mac it's
`~/Library/Application Support/pypixelgui/`, on Windows `%APPDATA%\pypixelgui\`,
on Linux `~/.config/pypixelgui/` – to
`/addon_configs/<id>_pypixelgui_bridge/pypixelgui/config.json` (e.g. with the
Samba or File editor add-on) and restart the add-on.
