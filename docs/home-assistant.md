# Home Assistant & MQTT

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
curl -fsSL https://raw.githubusercontent.com/Tahtk3v/pypixelgui/main/install.sh | bash -s -- --bridge --auto-add
```

```bash
pypixelgui-bridge mqtt --host <home assistant address> --username <user> --password <password>
```

```bash
sudo systemctl restart pypixelgui-bridge
```

That's it – it starts at boot, adds displays it finds and holds them. Without
`--auto-add`, add them yourself with `pypixelgui-bridge scan` and
`pypixelgui-bridge add <address> --name "Desk sign"`. Logs:
`journalctl -u pypixelgui-bridge -f`. Docker and manual setups:
[mqtt/docs/sbc.md](../mqtt/docs/sbc.md).

## The desktop app as bridge

Install with MQTT support (`… | bash -s -- --with-mqtt`, or on Windows
`$env:PYPIXELGUI_MQTT = "1"` first), open the **MQTT** tab, fill in the broker and press
*Save & start*. Works while the app is open.

## Displays out of Bluetooth range: ESP32 relay

Put an ESP32-C6 (≈ €5) next to the displays; the bridge reaches them through it over
Wi-Fi. Flashing and setup: [mqtt/esp32-relay/README.md](../mqtt/esp32-relay/README.md).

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
