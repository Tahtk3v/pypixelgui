# Using the app

## The window

- **Left**: your displays. *Scan* finds them, *Connect* (or double-click) connects.
  Under the list:
  - **Hold connection** keeps the display connected so phones can't take it over.
  - **Quick controls** – brightness and on/off, always at hand.
  - **Send to all connected displays** – everything you send goes to every connected
    display instead of just the selected one.
- **Right**: tabs for everything you can show.
- **Bottom**: a log of what happened, and a status bar saying how many displays are
  connected and where things are sent.

Displays you save (*Security → Save selected display*) connect by themselves when the
app starts. Turn that off under *View → Connect saved displays at start*.
*Help → Getting started* shows the quick guide again.

## What you can show

- **Presets** – one-click looks: `CYBER` (whole panel flashes yellow, then the
  text), `Rainbow welcome` (flowing rainbow text), `ALERT`, `ON AIR`, and pride
  flags (Rainbow, Progress, Trans, Bi, Pan, Lesbian, Non-binary, Ace, Intersex),
  all drawn at your display's exact resolution. Save your own from the Text or Image
  tab (**Save as preset…**); they appear at the top of the Presets tab.
- **Rotation** – a playlist of presets, each shown for as many seconds as you like,
  looping. Save rotations by name. Optionally loads everything into the display's
  slots first so switching is instant. Sending anything by hand stops the rotation.
- **Text** – colour, background, animation, speed, rainbow modes, custom fonts, save to slot.
- **Images & GIFs** with crop/fit and a preview at the display's resolution. Before
  uploading, animations are shrunk for the display: resized to its exact size, one
  small shared palette, repeated frames merged, and frames thinned out evenly if the
  file is over the **Max size** (default 150 KB). Big uploads take minutes over
  Bluetooth and make displays drop the connection, so a progress bar shows how far along it is.
- **Clock**, brightness, power, orientation, slots, scoreboard, timer.
- **Live** – show now, keep updated, or save as presets that fetch fresh data every
  time they're shown (so they work in rotations and from Home Assistant):
  - **Weather** – current + forecast for any place.
  - **Departures** – real-time Dutch buses, trams, metro and ferries (OVapi), with the
    vehicle type and platform when known; **trains with platforms** via the NS API
    (needs a free personal key from apiportal.ns.nl).
  - **Event schedules** – what's on now and next at BornHack, eth0, CCC Congress (38C3,
    39C3, 40C3…) and CCCamp, or any event that publishes a frab/pretalx `schedule.xml`,
    with the room and the event's own icon. *Rooms…* picks rooms from the schedule
    (Congress has hundreds); events that haven't started say when they start.
  - Text size and scroll speed (characters per second) adapt to the panel; panels two or
    more rows tall show rows (pages of departures/talks) instead of one scrolling line.
- **Combine displays** – put identical displays side by side or stacked and use them as one
  bigger display (Security → *Combine displays…*). Text, images, presets, live data,
  rotations and MQTT all work on the group; brightness and power go to every panel.
  Animations are restarted on all panels together after uploading (automatic on
  iLEDColor; on iPixel tick *start animations together* and pick a free slot).
- **Locking displays** – see [Keeping others off your display](locking.md).
- **MQTT / Home Assistant** – optional, see [Home Assistant & MQTT](home-assistant.md): displays and
  groups appear in Home Assistant automatically (light with presets as effects, message
  box, preset/rotation selects), with zigbee2mqtt-style JSON topics for everything else.
  Runs on a Raspberry Pi near the displays without the GUI – see
  [Home Assistant & MQTT](home-assistant.md).
- **MQTT values** – show sensor readings or any other value published on MQTT, several
  topics at once (Live tab, needs MQTT support). See
  [Show values from MQTT topics](home-assistant.md#show-values-from-mqtt-topics).
- **Live presets stay current** – while a weather, departure or schedule preset is shown
  it re-checks every few minutes and updates the display only when something changed.

## Supported displays

- **iPixel Color** displays, via [pypixelcolor](https://github.com/lucagoc/pypixelcolor).
- **iLEDColor** displays (badges, collars, backpacks, signs – names like `iledcolor-…`
  or `iledeyes-…`), via a built-in driver. Scanning reads each panel's size and colour
  format. Text, images, GIFs, presets, rotations, brightness, on/off and the display's
  password work; iPixel-only features (clock, slots, scoreboard, timer, orientation)
  are greyed out.

## Where live data comes from

- Weather: [Open-Meteo](https://open-meteo.com/) – free, no key, data licensed CC BY 4.0.
- Departures: [OVapi](https://ovapi.nl/) – free, no key; covers buses, trams, metro and
  ferries of all Dutch operators. The list of stops (~a few MB) is downloaded once and
  cached in the settings folder. Trains: [NS API](https://apiportal.ns.nl/) – free personal
  key (product "Ns-App"); paste it on the Live tab.
- Event schedules: frab XML exports (BornHack: `/bornhack-YYYY/program/frab.xml`,
  eth0: `content.eth0.nl/en/<edition>/public/schedule.xml`, Congress:
  `api.events.ccc.de/congress/YYYY/schedule.xml`, CCCamp: the event hub's export). Icons
  come from the event's website or hub (SVG icons are rendered too) and are cached in the
  settings folder.

## Settings

Everything is stored in one file, `config.json` – *Help → Open settings folder* opens it:

| System | Folder |
|---|---|
| macOS | `~/Library/Application Support/pypixelgui/` |
| Windows | `%APPDATA%\\pypixelgui\\` |
| Linux | `~/.config/pypixelgui/` |

Copy it to another computer (or to the Home Assistant add-on) to take your displays,
presets, rotations and groups with you.
