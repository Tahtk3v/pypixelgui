# Home Assistant & MQTT

Both are optional. MQTT lets other things control your displays and lets your displays
show values from MQTT topics. Home Assistant can then find the displays by itself, but you
can also leave it out and use plain MQTT (Node-RED, scripts, `mosquitto_pub`):

- installer: answer *no* to "Show the displays in Home Assistant", or pass `--no-home-assistant`
- desktop app: untick *Home Assistant discovery* on the MQTT tab
- Raspberry Pi: `pypixelgui-bridge mqtt --no-ha-discovery`

pypixelgui talks to Home Assistant over **MQTT**, the same way zigbee2mqtt does: a
"bridge" sits near the displays, holds their Bluetooth connections and publishes them
to your MQTT broker. Home Assistant finds them by itself.

```
 LED displays ))) Bluetooth ))) bridge ──MQTT──► broker (Mosquitto) ◄── Home Assistant
                                  ▲
 far-away displays ))) ESP32 relay ┘ (over Wi-Fi)
```

Every display (and every combined group) appears in Home Assistant as a device with:

| Entity | What it does |
|---|---|
| Light | on/off, brightness; **effect** = any preset (CYBER, flags, your own, weather, departures) |
| Text "Message" | type a message, it appears on the display |
| Select "Preset" / "Rotation" | pick a preset, or start a saved rotation |
| Switch "Hold connection" | keep the display connected so phones can't take over |
| Binary sensor "Bluetooth" | whether the display is connected |

Before you start: install the **Mosquitto broker** add-on in Home Assistant (*Settings →
Add-ons*) and turn on the MQTT integration. For a bridge outside Home Assistant, make an
HA user for it (*Settings → People → Users*) – that's its MQTT login.

## The add-on (easiest)

For Home Assistant OS or Supervised, when the HA machine is within Bluetooth range of
the displays (or you use an ESP32 relay).

1. *Settings → Add-ons → Add-on store → ⋮ → Repositories*, add
   `https://github.com/Tahtk3v/pypixelgui`.
2. Install **pypixelgui bridge**, start it.
3. With *Add displays automatically* on (the default), every display in range is found
   and appears under *Settings → Devices & services → MQTT*.

The add-on's *Documentation* tab has the details, like using presets and groups you made
in the desktop app.

## A Raspberry Pi as bridge

For when Home Assistant is too far from the displays, or doesn't run the Supervisor.
On the Pi (Raspberry Pi OS; any Linux box with Bluetooth works):

```bash
curl -fsSL https://raw.githubusercontent.com/Tahtk3v/pypixelgui/main/install.sh | bash -s -- --bridge
```

It asks for your broker, whether to use Home Assistant, and whether to add every display it
finds. That's it – it starts at boot, adds displays it finds and holds them. Without
`--auto-add`, add them yourself with `pypixelgui-bridge scan` and
`pypixelgui-bridge add <address> --name "Desk sign"`. Logs:
`journalctl -u pypixelgui-bridge -f`. Docker and manual setups:
[mqtt/docs/sbc.md](../mqtt/docs/sbc.md).

## The desktop app as bridge

Answer *yes* to MQTT when the installer asks (and give it your broker), or install with
`--with-mqtt`. The **MQTT** tab then connects when the app starts. Works while the app is open.

## Displays out of Bluetooth range: ESP32 board

Put an ESP32-C6 (≈ €5) next to the displays; the bridge reaches them through it over
Wi-Fi, and the board keeps them running by itself (clock, MQTT values, weather,
departures, rotations) when no computer is on. Set it up from the app over USB:
[docs/esp32-board.md](esp32-board.md).

## Show values from MQTT topics

Temperatures, power use, door states, a counter – anything published on MQTT can be shown
on a display. On the **Live** tab, under **MQTT values**, add one row per value:

| Column | Example | |
|---|---|---|
| Topic | `zigbee2mqtt/Living room sensor` | exact topic (no `+`/`#`) |
| JSON key | `temperature` | field to show from a JSON message; dotted paths like `state.value` or `sensors.0.temp` work; empty = whole message |
| Label | `Temp` | shown before the value |
| Unit | `°C` | shown after it |
| Decimals | `1` | rounds numbers; empty keeps them as they are |
| Colour | `ffaa33` | colour of the value |

Easiest: **Browse broker…** shows everything on your broker as a tree – including the
fields inside JSON messages – with the latest values coming in live. Tick what you want and
click *Add ticked values*; labels and units are filled in for common sensors (temperature,
humidity, power, energy, battery…).

The *Now* column shows the latest value as it arrives, so you can check you've got the
right topic. Add as many values as you like – several from the same topic is fine. Then
*Show now*, *Keep updated*, or *Save as preset* to use it in rotations and from Home
Assistant. A short line stays still on a 64×16 panel; longer ones scroll, and taller panels
show one value per row. The display only gets a new picture when a value changes (checked
every 10 seconds by default).

Values arrive through the bridge's MQTT connection: the desktop app's MQTT tab, the
Raspberry Pi bridge, or the Home Assistant add-on – it subscribes to the topics your saved
presets use. Displays reached through an ESP32 relay show them just the same (the relay only
carries the Bluetooth link; the bridge draws the picture). Home Assistant entities can be
published to MQTT with its [MQTT Statestream](https://www.home-assistant.io/integrations/mqtt_statestream/)
integration, e.g. `homeassistant/sensor/outdoor_temperature/state`.

## Automations

```yaml
action: light.turn_on
target: {entity_id: light.desk_sign}
data: {effect: "CYBER"}
```

```yaml
action: text.set_value
target: {entity_id: text.desk_sign_message}
data: {value: "Dinner's ready!"}
```

## Node-RED and other MQTT tools

Topics, payloads and security notes: [mqtt/README.md](../mqtt/README.md).
