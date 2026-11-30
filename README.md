# pypixelgui

A desktop app (macOS, Windows, Linux) for Bluetooth LED displays – **iPixel Color**
panels and **iLEDColor** badges and signs. Show text, pictures, GIFs, pride flags,
weather, Dutch train/bus departures and hacker-camp schedules, run a playlist, combine
panels into one big display – and control it all from **Home Assistant** if you like.

![](src/pypixelgui/gui/icon.png)

## Install

**Mac or Linux** – open Terminal and paste:

```bash
curl -fsSL https://raw.githubusercontent.com/Tahtk3v/pypixelgui/main/install.sh | bash
```

**Windows** – open PowerShell and paste:

```powershell
irm https://raw.githubusercontent.com/Tahtk3v/pypixelgui/main/install.ps1 | iex
```

The installer runs in the terminal and asks a few questions – whether you want MQTT
(for Home Assistant, Node-RED or an ESP32 relay), your broker, and whether displays
should show up in Home Assistant. Press Enter for the suggested answer. Then start it
with:

```bash
pypixelgui
```

It needs Python 3.10 or newer ([python.org](https://www.python.org/downloads/); on
Windows also `winget install Python.Python.3.12`) and puts everything in its own folder.
Update with `pypixelgui-update` – your settings are kept.

## First use

1. **Close the phone app** – a display accepts one Bluetooth connection at a time.
2. Click **Scan**, pick your display, click **Connect**.
3. Click a **preset** – or type something on the **Text** tab.

Saved displays connect by themselves next time. Got several? Tick **Send to all
connected displays**. More: **[docs/using-the-app.md](docs/using-the-app.md)**.

## MQTT and Home Assistant (both optional)

The app works fine on its own. Add MQTT to control displays from elsewhere and to show
values from MQTT topics (sensors, power use, anything) on them. Home Assistant is optional
on top of that; plain MQTT works too.

Pick whichever fits:

| You have… | Do this |
|---|---|
| Home Assistant OS / Supervised | Install the **add-on**: [docs/home-assistant.md](docs/home-assistant.md#the-add-on-easiest) |
| A Raspberry Pi near the displays | Run the installer with `--bridge --auto-add` – [docs/home-assistant.md](docs/home-assistant.md#a-raspberry-pi-as-bridge) |
| The desktop app running anyway | Answer *yes* to MQTT in the installer; the **MQTT** tab connects |
| No Home Assistant, just MQTT | Answer *no* to Home Assistant in the installer (or `--no-home-assistant`) |
| Displays out of range, or running without a computer | An **ESP32 board**, set up from the app: [docs/esp32-board.md](docs/esp32-board.md) |

Displays then appear in Home Assistant by themselves: a light (presets as effects),
a message box, preset and rotation selects and a "hold connection" switch.

## Documentation

- [Using the app](docs/using-the-app.md) – presets, text, images, live data, rotations, combining displays
- [Home Assistant & MQTT](docs/home-assistant.md) – add-on, Raspberry Pi, showing MQTT values, topics
- [ESP32 board](docs/esp32-board.md) – keep displays running without a computer (clock, values, weather, departures)
- [Keeping others off your display](docs/locking.md)
- [Troubleshooting](docs/troubleshooting.md)
- [Installing by hand & development](docs/development.md)

Built on [pypixelcolor](https://github.com/lucagoc/pypixelcolor); see
[THIRD_PARTY_NOTICES.md](THIRD_PARTY_NOTICES.md) for the projects the iLEDColor protocol comes from.
