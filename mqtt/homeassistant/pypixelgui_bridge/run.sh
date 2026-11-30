#!/usr/bin/with-contenv bashio
# Starts the pypixelgui MQTT bridge with Home Assistant's MQTT service and the add-on options.
set -e

export XDG_CONFIG_HOME=/config
CONFIG_FILE=/config/pypixelgui/config.json
mkdir -p /config/pypixelgui

# MQTT from Home Assistant's MQTT service – no passwords to type in.
if bashio::services.available "mqtt"; then
    export PYPIXELGUI_MQTT_HOST="$(bashio::services mqtt 'host')"
    export PYPIXELGUI_MQTT_PORT="$(bashio::services mqtt 'port')"
    export PYPIXELGUI_MQTT_USERNAME="$(bashio::services mqtt 'username')"
    export PYPIXELGUI_MQTT_PASSWORD="$(bashio::services mqtt 'password')"
    if bashio::var.true "$(bashio::services mqtt 'ssl')"; then export PYPIXELGUI_MQTT_TLS=1; fi
else
    bashio::exit.nok "No MQTT broker found. Install and start the Mosquitto broker add-on first."
fi
export PYPIXELGUI_MQTT_BASE_TOPIC="$(bashio::config 'base_topic')"
export PYPIXELGUI_MQTT_HA_DISCOVERY=1
export PYPIXELGUI_MQTT_CLIENT_ID="pypixelgui-addon"

ARGS=()
if bashio::config.true 'auto_add_displays'; then ARGS+=(--auto-add); fi
[ "$(bashio::config 'log_level')" = "debug" ] && VERBOSE=(-v) || VERBOSE=()

# Displays listed in the options are added to (never removed from) the settings file.
pypixelgui-bridge apply-options /data/options.json

bashio::log.info "Starting pypixelgui bridge (MQTT ${PYPIXELGUI_MQTT_HOST}:${PYPIXELGUI_MQTT_PORT})"
exec pypixelgui-bridge "${VERBOSE[@]}" run "${ARGS[@]}"
