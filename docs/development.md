# Installing by hand & development

## Installer options

```bash
./install.sh --help
```

The installers ask their questions in the terminal; options answer them up front
(handy for scripts), and `-y` takes the defaults for whatever is left.

| Option | |
|---|---|
| `--with-mqtt` / `--no-mqtt` | with or without MQTT support (MQTT tab, `pypixelgui-bridge`) |
| `--broker HOST` | MQTT broker; with `--port`, `--username`, `--password` |
| `--no-home-assistant` | plain MQTT, no Home Assistant discovery |
| `--bridge` | headless MQTT bridge only (Raspberry Pi etc.), runs as a service at boot |
| `--auto-add` | with `--bridge`: add every display found automatically |
| `--launcher` / `--no-launcher` | also add an app (macOS) or menu entry (Linux; on by default there) |
| `-y`, `--yes` | don't ask |

Commands land in `~/.local/bin` (added to your PATH if needed): `pypixelgui`,
`pypixelgui-update`, and with MQTT `pypixelgui-bridge`.

On Windows, set environment variables before the install command instead:
`PYPIXELGUI_MQTT` (`1`/`0`), `PYPIXELGUI_BROKER` (+ `_PORT`, `_USER`, `_PASSWORD`),
`PYPIXELGUI_HOME_ASSISTANT=0`, `PYPIXELGUI_SHORTCUT=1` (Start menu entry), `PYPIXELGUI_YES=1`.
Commands go to `%LOCALAPPDATA%\pypixelgui\bin`, which is added to your PATH.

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
