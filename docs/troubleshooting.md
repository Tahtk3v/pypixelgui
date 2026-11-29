# Troubleshooting

**Scan finds nothing**
- Close the phone app (and other computers' apps) – a display that is connected to
  something else doesn't show up.
- Move closer; Bluetooth LE reaches ~10 m, less through walls.
- macOS: allow Bluetooth for the app (System Settings → Privacy & Security → Bluetooth).
- Linux: your user must be allowed to use Bluetooth (usually the `bluetooth` group);
  `bluetoothctl show` should say `Powered: yes`.

**It connects, then drops**
- Big GIFs take minutes over Bluetooth. Lower *Max size* on the Image tab.
- Tick *Hold connection* – the app then reconnects within seconds.

**Weather / emoji fail with `CERTIFICATE_VERIFY_FAILED`** (macOS python.org Python)
- Update with the installer; the app ships its own certificates now. Or run
  *Install Certificates.command* in your Python folder.

**Home Assistant doesn't show the displays**
- The bridge and Home Assistant must use the same MQTT broker; check the bridge log for
  `connected to broker`.
- Displays must be *saved* (or *Add displays automatically* on) to be reachable from MQTT.

**Where are my settings / logs?** *Help → Open settings folder* in the app. The bridge
logs to the terminal, `journalctl -u pypixelgui-bridge` on a Pi, or the add-on's *Log* tab.

## Platform notes

- **Linux**: needs BlueZ; your user must be allowed to use Bluetooth (usually the `bluetooth` group).
- **macOS**: the first scan triggers a Bluetooth permission prompt for your terminal/Python.
  If you use the python.org installer, the app falls back to the `certifi` certificate
  bundle so emoji in text can still be downloaded (otherwise they fail with
  `CERTIFICATE_VERIFY_FAILED`).
  macOS hides real Bluetooth addresses, so devices show up as UUIDs – that's normal.
- **Windows 10/11**: works with the built-in Bluetooth stack.
