#!/usr/bin/env bash
set -e

PROJECT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
cd "$PROJECT_DIR"

if ! command -v python3 >/dev/null 2>&1; then
    echo "Python 3 is not installed. Please install Python 3.10 or newer."
    exit 1
fi

PYTHON_VERSION=$(python3 -c 'import sys; print(f"{sys.version_info.major}.{sys.version_info.minor}")')
PYTHON_MAJOR=$(echo "$PYTHON_VERSION" | cut -d. -f1)
PYTHON_MINOR=$(echo "$PYTHON_VERSION" | cut -d. -f2)

if [ "$PYTHON_MAJOR" -lt 3 ] || { [ "$PYTHON_MAJOR" -eq 3 ] && [ "$PYTHON_MINOR" -lt 10 ]; }; then
    echo "Python 3.10 or newer is required (found $PYTHON_VERSION)."
    exit 1
fi

echo "Creating a virtual environment..."
python3 -m venv .venv

PYTHON_VENV="$PROJECT_DIR/.venv/bin/python"
PIP_VENV="$PROJECT_DIR/.venv/bin/pip"

"$PYTHON_VENV" -m pip install --upgrade pip setuptools wheel
"$PYTHON_VENV" -m pip install -r requirements.txt
"$PYTHON_VENV" -m pip install -e .

if [ "$1" = "--with-mqtt" ]; then
    echo "Installing the MQTT add-on..."
    "$PYTHON_VENV" -m pip install -e ./mqtt
fi

cat > pypixelgui-run.sh <<'EOF'
#!/usr/bin/env bash
SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
exec "$SCRIPT_DIR/.venv/bin/pypixelgui" "$@"
EOF
chmod +x pypixelgui-run.sh

echo "Installation complete!"
echo "Run the application with: ./pypixelgui-run.sh"
