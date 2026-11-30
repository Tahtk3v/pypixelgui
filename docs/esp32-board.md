# ESP32 board: keep displays running without a computer

An ESP32 (≈ €5; an **ESP32-C6** works well) placed near your displays keeps them
running **by itself** – also when your laptop is off:

- the **clock**
- **MQTT values** – sensor readings and anything else on your broker
- **weather** (Open-Meteo) and **Dutch departures** (OVapi)
- **text**, and the display's **saved slots**
- a **rotation** through any of these
- on single displays **and on combined displays** (e.g. two 64×16 panels as one 128×16)

It also takes commands over MQTT and from Home Assistant (on/off, brightness, text,
preset), with or without the app running.

While the app is running, the board's displays work like any other display in the app –
they show up in the display list as `relay:<board>/<address>` and everything works on
them (pictures, flags, schedules…). When you close the app, the board takes over again
and shows what you chose for it.

```
                     ┌── app on your laptop (when it's on: in charge)
 displays ))) ESP32 ─┤
                     └── MQTT broker ── Home Assistant / Node-RED / sensors
```

## 1. Put the firmware on it (from the app)

You need MQTT set up on the **MQTT** tab first (the board uses the same broker).

1. Plug the ESP32 into your computer with a USB cable (a data cable, not charge-only).
2. **MQTT tab → ESP32 boards → Set up an ESP32 (USB)…**
3. Pick the USB port, fill in your **Wi-Fi** name and password (ESP32s only do 2.4 GHz)
   and optionally a name for the board, e.g. `hallway`.
4. **Flash & set up.** The app finds out which ESP32 it is, downloads the right firmware,
   writes it, sends the Wi-Fi and MQTT settings and waits until the board is online
   (about a minute).

On Linux your user needs access to USB serial ports:

```bash
sudo usermod -aG dialout $USER
```

(log out and in again afterwards). If the app can't talk to the board, hold its **BOOT**
button while plugging it in and try again.

## 2. Find and save its displays

1. Put the board near the displays and power it (any USB charger).
2. Close the phone app, then click **Scan** in the app. Displays the board can see appear
   as `relay:hallway/…`.
3. Connect them and save them (**Security → Save selected display**). Want two panels as
   one? Combine them (**Security → Combine displays…**) like any other displays.

## 3. Choose what it shows

**MQTT tab → pick the board → What it shows…**

- Tick the displays/groups the board should run (at most 3 displays per board).
- Check the size of one display (64×16 for most panels).
- **Show**: a preset, e.g. *Clock* or one of your MQTT-values, weather or departure presets.
  **Or rotation**: one of your saved rotations (only the presets the board can draw are used).
- **Send to board.**

The board can draw: the clock, MQTT values, weather, departures (OVapi; not NS trains) and
plain text. Pictures, flags, CYBER/rainbow effects and event schedules need the app – for
pictures, save them to a display slot from the app, then the board can switch to that slot.

When you change a preset that the board uses (e.g. add an MQTT value), the app sends the
new version to the board automatically while MQTT is running.

## Controlling it

Same topics as the app, also when the app is off:

```bash
mosquitto_pub -t pypixel/hallway-sign/set -m '{"state":"ON","brightness":120}'
```

```bash
mosquitto_pub -t pypixel/hallway-sign/set/send_text -m 'Back in 5 minutes'
```

```bash
mosquitto_pub -t pypixel/hallway-sign/set/preset -m Clock
```

```bash
mosquitto_pub -t pypixel/hallway-sign/set/rotation -m start
```

In Home Assistant the displays stay available while the board is online: a light (on/off,
brightness, *effect* = the board's presets) and a message box.

## Without the app

- **Setup without the app**: flash with PlatformIO (`mqtt/esp32-relay/README.md`); the board
  opens a Wi-Fi network `pypixel-relay-xxxxxx` with a setup page.
- **Change Wi-Fi later**: run *Set up an ESP32* again with *only send the settings* ticked,
  or hold **BOOT** while powering it up to get the setup page.
- What the board runs is one retained MQTT message, `pypixel/relay/<board>/config` – see
  [PROTOCOL.md](../mqtt/esp32-relay/PROTOCOL.md).
