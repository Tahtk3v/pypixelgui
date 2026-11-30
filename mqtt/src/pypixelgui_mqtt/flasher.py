"""Flash and set up a pypixelgui ESP32 board over USB.

1. ``detect_chip(port)`` – which ESP32 is plugged in (esptool)
2. ``download_firmware(env)`` – the prebuilt firmware for it (GitHub release, built by CI)
3. ``flash(port, image)`` – write it (esptool)
4. ``provision(port, settings)`` – send Wi-Fi and MQTT settings over the USB serial
   line (``CONFIG {json}``); the board saves them and restarts.
"""

from __future__ import annotations

import contextlib
import io
import json
import re
import tempfile
import time
from pathlib import Path
from typing import Callable

from . import boards

Progress = Callable[[int, str], None]  # (percent or -1, message)


class FlashError(RuntimeError):
    pass


def _esptool():
    try:
        import esptool
    except ImportError as e:  # pragma: no cover - esptool is a dependency
        raise FlashError("Flashing needs esptool: pip install esptool") from e
    return esptool


def list_ports() -> list[tuple[str, str]]:
    """(device, description) of USB serial ports, ESP32-looking ones first."""
    from serial.tools import list_ports as lp
    ports = [p for p in lp.comports() if p.vid is not None]
    espressif = {0x303A}  # native USB (C3/C6/S3)
    bridges = {0x10C4, 0x1A86, 0x0403}  # CP210x, CH34x, FTDI
    ports.sort(key=lambda p: (p.vid not in espressif, p.vid not in bridges, p.device))
    return [(p.device, p.description or p.device) for p in ports]


def detect_chip(port: str) -> str:
    """esptool's name for the chip, e.g. "ESP32-C6"."""
    _esptool()
    from esptool.cmds import detect_chip as _detect
    try:
        esp = _detect(port, 115200)
    except Exception as e:
        raise FlashError(f"No ESP32 answered on {port}: {e}. Hold BOOT while plugging it in and try again.") from e
    try:
        return esp.CHIP_NAME
    finally:
        with contextlib.suppress(Exception):
            esp._port.close()


def download_firmware(env: str, dest: Path | None = None, progress: Progress | None = None) -> Path:
    """The prebuilt firmware for a board type (``esp32-c6`` …), cached in a temp folder."""
    from pypixelgui.live.http import FetchError, get_bytes
    url = boards.firmware_url(env)
    if progress:
        progress(-1, f"Downloading firmware for {env}…")
    try:
        data = get_bytes(url, timeout=60, retries=2)
    except FetchError as e:
        raise FlashError(f"Couldn't download the firmware ({url}): {e}") from e
    if len(data) < 100_000:
        raise FlashError(f"The downloaded firmware looks wrong ({len(data)} bytes)")
    dest = dest or Path(tempfile.gettempdir()) / f"pypixel-board-{env}.bin"
    dest.write_bytes(data)
    return dest


class _Lines(io.TextIOBase):
    """Collects esptool's output and reports progress percentages."""

    def __init__(self, progress: Progress | None):
        self.progress = progress
        self.text = ""

    def write(self, s: str) -> int:
        self.text += s
        if self.progress:
            for m in re.finditer(r"(\d{1,3}(?:\.\d+)?)\s*%", s):
                self.progress(min(100, int(float(m.group(1)))), "Writing firmware…")
        return len(s)


def flash(port: str, image: Path | str, progress: Progress | None = None) -> None:
    """Write a merged firmware image at address 0 (needs the board in download mode,
    which esptool arranges on most boards; otherwise hold BOOT while plugging it in)."""
    esptool = _esptool()
    v5 = int(str(getattr(esptool, "__version__", "4")).split(".")[0]) >= 5
    args = ["--port", port, "--baud", "460800",
            "write-flash" if v5 else "write_flash", "--flash-size" if v5 else "--flash_size", "detect",
            "0x0", str(image)]
    out = _Lines(progress)
    if progress:
        progress(0, "Connecting to the board…")
    try:
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(out):
            esptool.main(args)
    except SystemExit as e:
        if e.code not in (0, None):
            raise FlashError(_last_error(out.text)) from e
    except Exception as e:
        raise FlashError(f"{e}\n{_last_error(out.text)}".strip()) from e
    if progress:
        progress(100, "Firmware written")


def _last_error(text: str) -> str:
    lines = [ln.strip() for ln in text.splitlines() if ln.strip()]
    errors = [ln for ln in lines if "error" in ln.lower() or "failed" in ln.lower()]
    return (errors or lines or ["esptool failed"])[-1]


def _open(port: str):
    """Open the board's serial port without resetting it.

    On boards with a USB-serial chip, DTR and RTS drive the ESP32's reset and boot pins
    through two transistors: the board resets when RTS is on and DTR off. The system
    turns both on when the port opens (harmless); changing them one after the other –
    as pyserial does when told to switch them off – briefly makes exactly that
    combination. So they're left as they are.
    """
    import serial
    s = serial.Serial()
    s.port = port
    s.baudrate = 115200
    s.timeout = 0.2
    s.open()
    return s


def _lines(s, buf: bytearray) -> list[str]:
    """Complete lines received so far (the rest stays in ``buf``)."""
    buf += s.read(512)
    out = []
    while b"\n" in buf:
        raw, _, rest = bytes(buf).partition(b"\n")
        buf[:] = rest
        out.append(raw.decode("utf-8", "replace").strip())
    return out


def _command(port: str, line: str, timeout: float, progress: Progress | None = None) -> dict:
    """Send one line and wait for the board's ``PYPIXEL {...}`` reply (retries while it boots)."""
    deadline = time.monotonic() + timeout
    with _open(port) as s:
        next_send = 0.0
        buf = bytearray()
        while time.monotonic() < deadline:
            if time.monotonic() >= next_send:
                s.write((line + "\n").encode())
                s.flush()
                next_send = time.monotonic() + 2.0
            for text in _lines(s, buf):
                if text.startswith("PYPIXEL "):
                    return json.loads(text[8:])
                if text and progress:
                    progress(-1, text[:120])
    raise FlashError("The board didn't answer over USB. Is the pypixelgui firmware on it? "
                     "Unplug and replug it, then try again.")


def board_info(port: str, timeout: float = 15) -> dict:
    """{"fw", "id", "mac", "chip", "wifi", "ssid", "mqtt", "host"} from a board running our firmware."""
    return _command(port, "INFO", timeout)


def provision(port: str, settings: dict, timeout: float = 20, progress: Progress | None = None) -> dict:
    """Send Wi-Fi/MQTT settings: ``wifi_ssid, wifi_pass, host, port, user, pass, base, id``."""
    if progress:
        progress(-1, "Sending Wi-Fi and MQTT settings…")
    reply = _command(port, "CONFIG " + json.dumps(settings, separators=(",", ":")), timeout, progress)
    if not reply.get("ok"):
        raise FlashError(f"The board refused the settings: {reply.get('error', 'unknown error')}")
    return reply


#: PubSubClient's connection states, as the board logs them ("MQTT connect … failed (-2)").
MQTT_STATES = {
    -4: "the broker didn't answer in time",
    -3: "the connection dropped",
    -2: "couldn't open a connection – wrong address or port, the name can't be looked up from the "
        "board's network, or a firewall is in the way",
    1: "the broker doesn't speak this MQTT version",
    2: "the broker refused the client ID",
    3: "the broker is unavailable",
    4: "wrong MQTT username or password",
    5: "this MQTT user isn't allowed to connect",
}


def wait_online(port: str, timeout: float = 60, progress: Progress | None = None) -> dict:
    """After provisioning: wait until the board reports Wi-Fi and MQTT connected.

    Uses one serial session for the whole wait and passes on what the board logs, so
    a failure comes with the board's own reason."""
    deadline = time.monotonic() + timeout
    info: dict = {}
    failure = ""
    time.sleep(2)  # it restarts after taking the settings
    try:
        s = _open(port)
    except OSError as e:
        raise FlashError(f"Couldn't open {port} again: {e}") from e
    with s:
        buf = bytearray()
        next_send = 0.0
        while time.monotonic() < deadline:
            if time.monotonic() >= next_send:
                s.write(b"INFO\n")
                s.flush()
                next_send = time.monotonic() + 3.0
            for text in _lines(s, buf):
                if text.startswith("PYPIXEL "):
                    with contextlib.suppress(ValueError):
                        info = json.loads(text[8:])
                    if info.get("mqtt"):
                        return info
                    if progress:
                        progress(-1, "Waiting for Wi-Fi…" if not info.get("wifi")
                                 else "On Wi-Fi, connecting to the MQTT broker…")
                elif text:
                    if "MQTT connect" in text:
                        failure = text
                    if progress:
                        progress(-1, text[:120])
    if not info:
        raise FlashError("The board didn't come back after restarting.")
    if not info.get("wifi"):
        raise FlashError("The board couldn't join the Wi-Fi network – check the name and password "
                         "(ESP32s only use 2.4 GHz Wi-Fi).")
    reason = ""
    if failure:
        import re
        m = re.search(r"\((-?\d+)\)", failure)
        if m:
            reason = ": " + MQTT_STATES.get(int(m.group(1)), f"error {m.group(1)}")
    raise FlashError(f"The board is on Wi-Fi but can't reach the MQTT broker {info.get('host')!r}{reason}.")
