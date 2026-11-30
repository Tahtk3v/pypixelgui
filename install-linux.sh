#!/usr/bin/env bash
# Kept for existing instructions – the installer is now install.sh (macOS and Linux).
exec "$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)/install.sh" "$@"
