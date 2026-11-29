# Installing by hand & development

## Installer options

```bash
./install.sh --help
```

| Option | |
|---|---|
| `--with-mqtt` | also install MQTT / Home Assistant support (MQTT tab) |
| `--bridge` | headless MQTT bridge only (Raspberry Pi etc.), runs as a service at boot |
| `--auto-add` | with `--bridge`: add every display found automatically |
| `--no-launcher` | don't add an app/menu entry |

On Windows: `$env:PYPIXELGUI_MQTT = "1"` before the install command adds MQTT support.
Run from a clone, the installers make an editable install in `.venv`.

## With pip

```bash
pip install .
```

```bash
pip install ./mqtt
```

Then run `pypixelgui` (or `python -m pypixelgui`), and `pypixelgui-bridge` for the
headless bridge.

## Tests

```bash
pip install -e ".[dev]" -e ./mqtt
```

```bash
QT_QPA_PLATFORM=offscreen pytest tests mqtt/tests
```

Tests use a fake Bluetooth client, so no hardware is needed. CI also compiles the ESP32
relay firmware for all four boards.

## Code layout

```
src/pypixelgui/
  commands.py        command schema + validation shared by GUI and add-ons
  device_manager.py  BLE connections on a background asyncio loop, hold/reconnect
  presets.py         built-in & saved presets, flag rendering
  render.py          text effects (flash, rainbow, scrolling) drawn as GIFs
  media.py           shrinks images/GIFs for a display before upload
  drivers/           iLEDColor protocol (pure, tested against published vectors) + BLE client
  rotation.py        saved rotations
  groups.py          several displays as one (virtual device "group:<alias>")
  live/              weather (Open-Meteo) and NL departures (OVapi)
  config.py          JSON settings in the per-user config dir
  gui/               PySide6 window
mqtt/                pypixelgui-mqtt add-on (separate package – can move to its own repo)
```

Add-ons register GUI tabs through the `pypixelgui.tabs` entry point group
(a callable taking the main window and returning a `QWidget`), and keep their
settings under `plugins["<name>"]` in the shared config file.

## Development

```bash
pip install -e ".[dev]" -e ./mqtt
```

```bash
QT_QPA_PLATFORM=offscreen pytest tests mqtt/tests
```

Tests use a fake BLE client, so no hardware is needed.
