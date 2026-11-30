# Keeping others off your display

These displays have no access control of their own as far as pypixelcolor knows:
anyone nearby with the iPixel app can connect. The app gives you three layers:

1. **Hold connection** (checkbox next to the device list, or *Security → Hold*).
   The app keeps the Bluetooth link open and reconnects within seconds if it
   drops. These displays accept one BLE connection at a time, so while it's held,
   phones and other apps can't connect. Displays marked *Hold* under **Security**
   are grabbed automatically on start-up – run the app (or the headless MQTT bridge)
   on an always-on machine near the display to keep it locked.
2. **Only allow connecting to saved displays** (Security tab) – stops the app
   from being pointed at random displays.
3. **Remote access is allow-listed** – the MQTT add-on can only reach saved
   displays (by alias, never by raw address), cannot read local files or fonts,
   and refuses `clear`/`delete` unless you enable it.

**Device-side password:** iLEDColor displays can store a 6-character password
(Security tab). Testers found it protects the display's settings but, on their units,
did not block new pictures from being sent, and it travels unencrypted – so it's a
deterrent, not a lock; Hold is what keeps others out. For iPixel displays the
password flag is shown in the device info panel, but that part of the protocol
isn't implemented in pypixelcolor yet. Once someone captures the
BLE packets for setting/entering it (see pypixelcolor's
[BLE logging guide](https://github.com/lucagoc/pypixelcolor/wiki/Tutorials#getting-ble-logs-from-an-android-device)),
it can be added as a command there and exposed here – that would be the only
lock that survives the controlling machine being switched off.
