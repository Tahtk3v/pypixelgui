#!/usr/bin/env bash
# pypixelgui installer for macOS and Linux.
#
#   curl -fsSL https://raw.githubusercontent.com/Tahtk3v/pypixelgui/main/install.sh | bash
#   curl -fsSL https://raw.githubusercontent.com/Tahtk3v/pypixelgui/main/install.sh | bash -s -- --with-mqtt
#
# Or from a clone of the repository:  ./install.sh [options]
#
# Options:
#   --with-mqtt    also install MQTT / Home Assistant support
#   --bridge       headless MQTT bridge only (Raspberry Pi etc.): no GUI, runs as a
#                  service that starts at boot (uses sudo)
#   --auto-add     with --bridge: add every display the bridge finds automatically
#   --no-launcher  don't add an app/menu entry
#   -h, --help     show this help
#
# Run it again (or run "pypixelgui-update") to update. Settings are kept.
set -euo pipefail

REPO="https://github.com/Tahtk3v/pypixelgui"
SOURCE="${PYPIXELGUI_SOURCE:-$REPO/archive/refs/heads/main.zip}"   # override for testing / forks
WITH_MQTT=0 BRIDGE=0 AUTO_ADD=0 LAUNCHER=1

for arg in "$@"; do
    case "$arg" in
        --with-mqtt) WITH_MQTT=1 ;;
        --bridge) BRIDGE=1; WITH_MQTT=1 ;;
        --auto-add) AUTO_ADD=1 ;;
        --no-launcher) LAUNCHER=0 ;;
        -h|--help) sed -n '2,19p' "$0" 2>/dev/null | sed 's/^# \{0,1\}//'; exit 0 ;;
        *) echo "Unknown option: $arg (try --help)"; exit 1 ;;
    esac
done

say() { printf '\033[1m==> %s\033[0m\n' "$*"; }
die() { printf '\033[31mError: %s\033[0m\n' "$*" >&2; exit 1; }

# --- Python 3.10+ ------------------------------------------------------------------
PYTHON=""
for candidate in python3.13 python3.12 python3.11 python3.10 python3; do
    if command -v "$candidate" >/dev/null 2>&1 && \
       "$candidate" -c 'import sys; sys.exit(sys.version_info < (3, 10))' 2>/dev/null; then
        PYTHON="$candidate"; break
    fi
done
if [ -z "$PYTHON" ]; then
    case "$(uname -s)" in
        Darwin) die "Python 3.10 or newer is needed. Install it from https://www.python.org/downloads/ and run this again." ;;
        *) die "Python 3.10 or newer is needed, e.g.: sudo apt install python3 python3-venv" ;;
    esac
fi
"$PYTHON" -c 'import venv, ensurepip' 2>/dev/null || \
    die "Python's venv module is missing. On Debian/Ubuntu/Raspberry Pi OS: sudo apt install python3-venv"

# --- where the source comes from: this clone, or a download ------------------------
SCRIPT_DIR=""
if [ -n "${BASH_SOURCE[0]:-}" ] && [ -f "${BASH_SOURCE[0]}" ]; then
    SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
fi
if [ -n "$SCRIPT_DIR" ] && [ -f "$SCRIPT_DIR/pyproject.toml" ] && [ -z "${PYPIXELGUI_SOURCE:-}" ]; then
    CORE="$SCRIPT_DIR"; MQTT_PKG="$SCRIPT_DIR/mqtt"; EDITABLE="-e"      # a clone: editable install
else
    CORE="pypixelgui @ $SOURCE"; MQTT_PKG="pypixelgui-mqtt @ $SOURCE#subdirectory=mqtt"; EDITABLE=""
    if [ -d "${PYPIXELGUI_SOURCE:-}" ]; then CORE="${PYPIXELGUI_SOURCE}"; MQTT_PKG="${PYPIXELGUI_SOURCE}/mqtt"; fi
fi
pkg_args() {  # pip arguments for our packages (keeps "name @ url" specs as one argument)
    PKG_ARGS=()
    for p in "$@"; do
        if [ -n "$EDITABLE" ]; then PKG_ARGS+=(-e "$p"); else PKG_ARGS+=("$p"); fi
    done
}

# --- headless bridge (Raspberry Pi) ----------------------------------------------------
if [ "$BRIDGE" = 1 ]; then
    [ "$(uname -s)" = Linux ] || die "--bridge is for Linux (Raspberry Pi and similar)."
    SUDO=""; [ "$(id -u)" = 0 ] || SUDO="sudo"
    VENV=/opt/pypixelgui
    say "Installing the MQTT bridge (no GUI) in $VENV"
    command -v bluetoothctl >/dev/null 2>&1 || say "Note: BlueZ not found – install it with: sudo apt install bluez"
    id pypixel >/dev/null 2>&1 || $SUDO useradd --system --create-home --home-dir /var/lib/pypixelgui \
        --groups bluetooth pypixel 2>/dev/null || $SUDO useradd --system --create-home --home-dir /var/lib/pypixelgui pypixel
    $SUDO "$PYTHON" -m venv "$VENV"
    $SUDO "$VENV/bin/pip" install --quiet --upgrade pip
    $SUDO "$VENV/bin/pip" install --quiet "pypixelcolor>=0.5.0" Pillow certifi "truststore>=0.9" "paho-mqtt>=2.0"
    pkg_args "$CORE" "$MQTT_PKG"
    $SUDO "$VENV/bin/pip" install --quiet --upgrade --force-reinstall --no-deps "${PKG_ARGS[@]}"
    UNIT=/etc/systemd/system/pypixelgui-bridge.service
    $SUDO tee "$UNIT" >/dev/null <<EOF
[Unit]
Description=pypixelgui MQTT bridge (LED displays over Bluetooth)
After=network-online.target bluetooth.target
Wants=network-online.target bluetooth.target

[Service]
User=pypixel
SupplementaryGroups=bluetooth
Environment=XDG_CONFIG_HOME=/var/lib/pypixelgui
Environment=PYPIXELGUI_AUTO_ADD=$AUTO_ADD
ExecStart=$VENV/bin/pypixelgui-bridge run
Restart=always
RestartSec=10

[Install]
WantedBy=multi-user.target
EOF
    $SUDO tee /usr/local/bin/pypixelgui-bridge >/dev/null <<EOF
#!/bin/sh
# Runs the bridge's setup commands as the service user, with the service's settings.
exec sudo -u pypixel env XDG_CONFIG_HOME=/var/lib/pypixelgui $VENV/bin/pypixelgui-bridge "\$@"
EOF
    $SUDO chmod +x /usr/local/bin/pypixelgui-bridge
    if [ -d /run/systemd/system ]; then
        $SUDO systemctl daemon-reload
        $SUDO systemctl enable pypixelgui-bridge >/dev/null
        $SUDO systemctl restart pypixelgui-bridge || true
    else
        say "systemd isn't running here – start the bridge yourself with: pypixelgui-bridge run"
    fi
    say "Done. Next:"
    echo "  pypixelgui-bridge mqtt --host <your broker> --username <user> --password <pass>"
    [ "$AUTO_ADD" = 1 ] || echo "  pypixelgui-bridge scan      then   pypixelgui-bridge add <address> --name \"Desk sign\""
    echo "  sudo systemctl restart pypixelgui-bridge     (logs: journalctl -u pypixelgui-bridge -f)"
    exit 0
fi

# --- desktop app -------------------------------------------------------------------------
if [ -n "$EDITABLE" ]; then
    VENV="$SCRIPT_DIR/.venv"
elif [ -x "$HOME/pypixelgui/bin/python" ]; then
    VENV="$HOME/pypixelgui"       # earlier manual install: update it in place
else
    VENV="$HOME/.pypixelgui"
fi
say "Installing pypixelgui in $VENV"
"$PYTHON" -m venv "$VENV"
"$VENV/bin/python" -m pip install --quiet --upgrade pip
if [ "$WITH_MQTT" = 1 ]; then pkg_args "$CORE" "$MQTT_PKG"; else pkg_args "$CORE"; fi
# Dependencies are upgraded normally; our own packages are force-reinstalled so updates
# always land even when the version number didn't change.
"$VENV/bin/python" -m pip install --quiet --upgrade "${PKG_ARGS[@]}"
"$VENV/bin/python" -m pip install --quiet --upgrade --force-reinstall --no-deps "${PKG_ARGS[@]}"

# remember the choices for pypixelgui-update
UPDATE="$VENV/bin/pypixelgui-update"
cat > "$UPDATE" <<EOF
#!/usr/bin/env bash
# Updates pypixelgui with the same choices as the first install.
FLAGS=()
[ "$WITH_MQTT" = 1 ] && FLAGS+=(--with-mqtt)
[ "$LAUNCHER" = 1 ] || FLAGS+=(--no-launcher)
if [ -n "$EDITABLE" ] && [ -d "$SCRIPT_DIR/.git" ]; then git -C "$SCRIPT_DIR" pull --ff-only && exec "$SCRIPT_DIR/install.sh" "\${FLAGS[@]}"; fi
curl -fsSL https://raw.githubusercontent.com/Tahtk3v/pypixelgui/main/install.sh | bash -s -- "\${FLAGS[@]}"
EOF
chmod +x "$UPDATE"

# --- launcher ---------------------------------------------------------------------------------
ICON="$("$VENV/bin/python" -c 'import pathlib, pypixelgui.gui as g; print(pathlib.Path(g.__file__).with_name("icon.png"))')"
if [ "$LAUNCHER" = 1 ]; then
    case "$(uname -s)" in
        Darwin)
            APP="$HOME/Applications/PyPixel GUI.app"
            mkdir -p "$APP/Contents/MacOS" "$APP/Contents/Resources"
            cat > "$APP/Contents/MacOS/pypixelgui" <<EOF
#!/bin/sh
exec "$VENV/bin/pypixelgui" "\$@"
EOF
            chmod +x "$APP/Contents/MacOS/pypixelgui"
            if command -v sips >/dev/null && command -v iconutil >/dev/null; then
                SET="$(mktemp -d)/icon.iconset"; mkdir -p "$SET"
                for s in 16 32 128 256; do
                    sips -z $s $s "$ICON" --out "$SET/icon_${s}x${s}.png" >/dev/null
                    sips -z $((s*2)) $((s*2)) "$ICON" --out "$SET/icon_${s}x${s}@2x.png" >/dev/null
                done
                iconutil -c icns "$SET" -o "$APP/Contents/Resources/icon.icns" 2>/dev/null || true
            fi
            cat > "$APP/Contents/Info.plist" <<'EOF'
<?xml version="1.0" encoding="UTF-8"?>
<!DOCTYPE plist PUBLIC "-//Apple//DTD PLIST 1.0//EN" "http://www.apple.com/DTDs/PropertyList-1.0.dtd">
<plist version="1.0"><dict>
  <key>CFBundleName</key><string>PyPixel GUI</string>
  <key>CFBundleDisplayName</key><string>PyPixel GUI</string>
  <key>CFBundleIdentifier</key><string>io.github.tahtk3v.pypixelgui</string>
  <key>CFBundleExecutable</key><string>pypixelgui</string>
  <key>CFBundleIconFile</key><string>icon</string>
  <key>CFBundlePackageType</key><string>APPL</string>
  <key>NSBluetoothAlwaysUsageDescription</key><string>PyPixel GUI talks to your LED displays over Bluetooth.</string>
  <key>NSHighResolutionCapable</key><true/>
</dict></plist>
EOF
            touch "$APP"
            say "Added “PyPixel GUI” to your Applications folder (also in Launchpad and Spotlight)."
            ;;
        Linux)
            mkdir -p "$HOME/.local/share/applications" "$HOME/.local/share/icons"
            cp "$ICON" "$HOME/.local/share/icons/pypixelgui.png"
            cat > "$HOME/.local/share/applications/pypixelgui.desktop" <<EOF
[Desktop Entry]
Type=Application
Name=PyPixel GUI
Comment=Control Bluetooth LED displays
Exec=$VENV/bin/pypixelgui
Icon=$HOME/.local/share/icons/pypixelgui.png
Categories=Utility;
Terminal=false
EOF
            say "Added “PyPixel GUI” to your applications menu."
            ;;
    esac
fi

# keep the old run script from install-linux.sh working for clones
if [ -n "$EDITABLE" ]; then
    cat > "$SCRIPT_DIR/pypixelgui-run.sh" <<EOF
#!/usr/bin/env bash
exec "$VENV/bin/pypixelgui" "\$@"
EOF
    chmod +x "$SCRIPT_DIR/pypixelgui-run.sh"
fi

say "Installed. Start it from your applications, or run: $VENV/bin/pypixelgui"
[ "$WITH_MQTT" = 1 ] && echo "MQTT / Home Assistant support is installed: see the MQTT tab."
echo "Update later with: $UPDATE"
