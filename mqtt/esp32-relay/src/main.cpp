// pypixelgui ESP32 board: Bluetooth relay + standalone display controller.
//
// Relay: forwards Bluetooth LE traffic between the pypixelgui MQTT bridge and LED
// displays near this board (see PROTOCOL.md).
//
// Standalone: displays listed in the retained config message
// <base>/relay/<id>/config are kept connected by the board itself. It shows values
// from MQTT topics on them and handles text, brightness, on/off and slots from
// MQTT – also while no computer is running. When the bridge uses a display through
// this relay, the bridge is in charge; when it goes away, the board takes over again.
//
// Setup: from the pypixelgui app over USB (MQTT tab → "Set up an ESP32…"), or the
// Wi-Fi network "pypixel-relay-XXXXXX" it opens when it has no settings (or when the
// BOOT button is held at power-up).

#include <Arduino.h>
#include <ArduinoJson.h>
#include <NimBLEDevice.h>
#include <Preferences.h>
#include <PubSubClient.h>
#include <WiFi.h>
#include <WiFiManager.h>
#include <freertos/queue.h>
#include <time.h>

#include <map>
#include <set>

#include <mbedtls/base64.h>

#include "canvas.h"
#include "gif.h"
#include "ipixel.h"
#include "presets.h"

#ifndef RELAY_FW_VERSION
#define RELAY_FW_VERSION "dev"
#endif
#ifndef BOOT_BUTTON
#define BOOT_BUTTON 9  // ESP32-C6/C3 boot button; GPIO0 on ESP32/S3 boards
#endif

static const uint32_t MQTT_BUFFER = 8192;

// --- settings (stored in flash; set over USB or in the setup portal) ----------------------

struct Settings {
  String mqttHost, mqttUser, mqttPass, baseTopic, relayId;
  uint16_t mqttPort = 1883;
} cfg;

Preferences prefs;

void loadSettings() {
  prefs.begin("relay", true);
  cfg.mqttHost = prefs.getString("host", "");
  cfg.mqttPort = prefs.getUShort("port", 1883);
  cfg.mqttUser = prefs.getString("user", "");
  cfg.mqttPass = prefs.getString("pass", "");
  cfg.baseTopic = prefs.getString("base", "pypixel");
  cfg.relayId = prefs.getString("id", "");
  prefs.end();
  if (cfg.relayId.isEmpty()) {
    uint8_t mac[6];
    WiFi.macAddress(mac);
    char id[16];
    snprintf(id, sizeof(id), "relay-%02x%02x%02x", mac[3], mac[4], mac[5]);
    cfg.relayId = id;
  }
}

void saveSettings() {
  prefs.begin("relay", false);
  prefs.putString("host", cfg.mqttHost);
  prefs.putUShort("port", cfg.mqttPort);
  prefs.putString("user", cfg.mqttUser);
  prefs.putString("pass", cfg.mqttPass);
  prefs.putString("base", cfg.baseTopic);
  prefs.putString("id", cfg.relayId);
  prefs.end();
}

// The portal runs in the background so USB setup keeps working while it's open.
WiFiManager wm;
char portBuf[6];
WiFiManagerParameter *pHost, *pPort, *pUser, *pPass, *pBase, *pId;

void setupWifi(bool forcePortal) {
  snprintf(portBuf, sizeof(portBuf), "%u", cfg.mqttPort);
  pHost = new WiFiManagerParameter("host", "MQTT broker (e.g. homeassistant.local)", cfg.mqttHost.c_str(), 64);
  pPort = new WiFiManagerParameter("port", "MQTT port", portBuf, 6);
  pUser = new WiFiManagerParameter("user", "MQTT username", cfg.mqttUser.c_str(), 64);
  pPass = new WiFiManagerParameter("pass", "MQTT password", cfg.mqttPass.c_str(), 64, "type='password'");
  pBase = new WiFiManagerParameter("base", "Base topic (same as the bridge)", cfg.baseTopic.c_str(), 32);
  pId = new WiFiManagerParameter("id", "Board name", cfg.relayId.c_str(), 32);
  for (auto *p : {pHost, pPort, pUser, pPass, pBase, pId}) wm.addParameter(p);
  wm.setSaveParamsCallback([]() {
    cfg.mqttHost = pHost->getValue();
    cfg.mqttPort = (uint16_t)atoi(pPort->getValue());
    cfg.mqttUser = pUser->getValue();
    cfg.mqttPass = pPass->getValue();
    cfg.baseTopic = pBase->getValue();
    cfg.relayId = pId->getValue();
    saveSettings();
    delay(500);
    ESP.restart();
  });
  wm.setConfigPortalBlocking(false);
  wm.setConfigPortalTimeout(0);
  String ap = "pypixel-" + cfg.relayId;
  if (forcePortal) wm.startConfigPortal(ap.c_str());
  else wm.autoConnect(ap.c_str());
}

// --- USB setup: one JSON command per line --------------------------------------------------
//   INFO                       -> PYPIXEL {"fw":..,"id":..,"mac":..,"wifi":..,"mqtt":..}
//   CONFIG {"wifi_ssid":..,"wifi_pass":..,"host":..,"port":..,"user":..,"pass":..,
//           "base":..,"id":..}  -> PYPIXEL {"ok":true}, then restarts

PubSubClient *mqttPtr = nullptr;

void serialReply(JsonDocument &doc) {
  Serial.print("PYPIXEL ");
  serializeJson(doc, Serial);
  Serial.println();
}

void handleSerialLine(const String &line) {
  JsonDocument doc;
  if (line == "INFO") {
    doc["fw"] = RELAY_FW_VERSION;
    doc["id"] = cfg.relayId;
    doc["mac"] = WiFi.macAddress();
    doc["chip"] = ESP.getChipModel();
    doc["wifi"] = WiFi.status() == WL_CONNECTED;
    doc["ssid"] = WiFi.SSID();
    doc["mqtt"] = mqttPtr && mqttPtr->connected();
    doc["host"] = cfg.mqttHost;
    return serialReply(doc);
  }
  if (line.startsWith("CONFIG ")) {
    JsonDocument in;
    if (deserializeJson(in, line.substring(7))) {
      doc["ok"] = false;
      doc["error"] = "bad JSON";
      return serialReply(doc);
    }
    if (in["host"].is<const char *>()) cfg.mqttHost = in["host"].as<String>();
    if (!in["port"].isNull()) cfg.mqttPort = in["port"] | 1883;
    if (in["user"].is<const char *>()) cfg.mqttUser = in["user"].as<String>();
    if (in["pass"].is<const char *>()) cfg.mqttPass = in["pass"].as<String>();
    if (in["base"].is<const char *>()) cfg.baseTopic = in["base"].as<String>();
    if (in["id"].is<const char *>() && strlen(in["id"] | "")) cfg.relayId = in["id"].as<String>();
    saveSettings();
    if (in["wifi_ssid"].is<const char *>() && strlen(in["wifi_ssid"] | "")) {
      wm.stopConfigPortal();
      WiFi.persistent(true);
      WiFi.mode(WIFI_STA);
      WiFi.begin(in["wifi_ssid"] | "", in["wifi_pass"] | "");  // stored by the Wi-Fi driver
      delay(300);
    }
    doc["ok"] = true;
    doc["id"] = cfg.relayId;
    serialReply(doc);
    Serial.flush();
    delay(500);
    ESP.restart();
  }
}

void pollSerial() {
  static String line;
  while (Serial.available()) {
    char c = Serial.read();
    if (c == '\n' || c == '\r') {
      line.trim();
      if (line.length()) handleSerialLine(line);
      line = "";
    } else if (line.length() < 2048) {
      line += c;
    }
  }
}

// --- MQTT -------------------------------------------------------------------------------

WiFiClient net;
PubSubClient mqtt(net);
String topicCmd, topicEvt, topicStatus, topicConfig, topicBridge;
bool bridgeOnline = false;

void publishJson(const String &topic, JsonDocument &doc, bool retain = false) {
  static char buf[MQTT_BUFFER];
  size_t n = serializeJson(doc, buf, sizeof(buf));
  mqtt.publish(topic.c_str(), (const uint8_t *)buf, n, retain);
}

void publishEvt(JsonDocument &doc) { publishJson(topicEvt, doc); }

void reply(const char *op, int id, bool ok, const char *error = nullptr) {
  JsonDocument doc;
  doc["op"] = op;
  doc["id"] = id;
  doc["ok"] = ok;
  if (error) doc["error"] = error;
  publishEvt(doc);
}

String b64(const uint8_t *data, size_t len) {
  size_t out = 0;
  std::vector<unsigned char> buf(4 * ((len + 2) / 3) + 1);
  mbedtls_base64_encode(buf.data(), buf.size(), &out, data, len);
  return String((const char *)buf.data(), out);
}

std::vector<uint8_t> unb64(const char *text) {
  size_t len = strlen(text), out = 0;
  std::vector<uint8_t> buf(len * 3 / 4 + 3);
  if (mbedtls_base64_decode(buf.data(), buf.size(), &out, (const unsigned char *)text, len) != 0) out = 0;
  buf.resize(out);
  return buf;
}

// --- Bluetooth ------------------------------------------------------------------------------

// Notifications and disconnects arrive on the Bluetooth task; they are queued and
// handled in loop(), because the MQTT client isn't thread-safe.
struct BleEvent {
  bool disconnected;
  char addr[18];
  char uuid[40];
  uint16_t len;
  uint8_t data[512];
};
QueueHandle_t events;

std::map<std::string, NimBLEClient *> clients;  // "AA:BB:.." → connected client
std::map<std::string, uint8_t> addrTypes;       // from the last scan
std::set<std::string> relaySessions;            // displays the bridge is using through us

// Acknowledgements for the board's own uploads (one at a time).
volatile NimBLEClient *ackClient = nullptr;
volatile int ackCode = -1;

std::string upper(std::string s) {
  for (auto &c : s) c = toupper(c);
  return s;
}

class ClientCallbacks : public NimBLEClientCallbacks {
  void onDisconnect(NimBLEClient *client, int reason) override {
    BleEvent e = {};
    e.disconnected = true;
    strncpy(e.addr, upper(client->getPeerAddress().toString()).c_str(), sizeof(e.addr) - 1);
    xQueueSend(events, &e, 0);
  }
} clientCallbacks;

NimBLERemoteCharacteristic *findChar(NimBLEClient *client, const char *uuid) {
  NimBLEUUID wanted(uuid);
  // Discover the services once per connection. Asking again (getServices(true))
  // deletes NimBLE's characteristic objects – and with them the notification
  // subscriptions, so the display's answers would no longer be passed on.
  auto &services = client->getServices(false);
  if (services.empty()) client->getServices(true);
  for (auto *svc : client->getServices(false)) {
    auto *ch = svc->getCharacteristic(wanted);
    if (ch) return ch;
  }
  return nullptr;
}

NimBLEClient *clientFor(const std::string &addr) {
  auto it = clients.find(upper(addr));
  return it == clients.end() ? nullptr : it->second;
}

void onNotify(NimBLERemoteCharacteristic *ch, uint8_t *data, size_t len, bool) {
  NimBLEClient *client = ch->getClient();
  if (client == ackClient && len >= 5 && data[0] == 0x05) ackCode = data[4];
  BleEvent e = {};
  strncpy(e.addr, upper(client->getPeerAddress().toString()).c_str(), sizeof(e.addr) - 1);
  NimBLEUUID uuid = ch->getUUID();
  uuid.to128();  // "0000fa03-0000-1000-…" rather than the short "0xfa03"
  strncpy(e.uuid, uuid.toString().c_str(), sizeof(e.uuid) - 1);
  e.len = min(len, sizeof(e.data));
  memcpy(e.data, data, e.len);
  xQueueSend(events, &e, 0);
}

NimBLEClient *bleConnect(const std::string &key) {
  std::vector<uint8_t> types;
  if (addrTypes.count(key)) types.push_back(addrTypes[key]);
  for (uint8_t t : {BLE_ADDR_PUBLIC, BLE_ADDR_RANDOM})
    if (std::find(types.begin(), types.end(), t) == types.end()) types.push_back(t);
  for (uint8_t type : types) {
    NimBLEClient *client = NimBLEDevice::createClient(NimBLEAddress(key, type));
    client->setClientCallbacks(&clientCallbacks, false);
    client->setConnectTimeout(8 * 1000);
    if (client->connect()) {
      clients[key] = client;
      return client;
    }
    NimBLEDevice::deleteClient(client);
  }
  return nullptr;
}

// --- standalone: targets (a display, or a group of displays used as one) -----------------------

struct Member {
  std::string addr;
  String bleName;
  int x = 0, y = 0;
  uint16_t w = 64, h = 16;
  bool connected = false;
  uint32_t nextTry = 0, shownHash = 0;
};

struct Target {
  String alias, name;
  uint16_t w = 64, h = 16;
  std::vector<Member> members;
  JsonDocument presets;  // [{name, kind, ...}]
  String show;           // preset shown when the board takes over
  std::vector<std::pair<String, uint32_t>> rotation;  // (preset name, ms)
  // what it shows now
  String current;                 // preset name, "" = leave the display alone
  JsonDocument adhoc;             // text sent over MQTT
  bool rotating = false, slotMode = false;
  size_t rotIndex = 0;
  uint32_t rotUntil = 0;
  uint8_t slot = 1;
  bool power = true;
  int brightness = -1;  // 0-100, -1 = not set by us
  // work for loop()
  bool dirty = false, sendPower = false, sendBrightness = false, sendSlot = false, statePending = true;
  uint32_t changedAt = 0, redrawAt = 0;
  // live data
  std::map<String, Weather> weather;
  std::map<String, std::vector<Departure>> departures;
  std::map<String, bool> departuresOk;
  std::map<String, uint32_t> fetchedAt;
};

std::vector<Target> targets;
bool haDiscovery = false;
String haPrefix = "homeassistant";
std::set<String> subscribed;  // topics subscribed for the standalone mode
String tz = "CET-1CEST,M3.5.0,M10.5.0/3";

Member *memberFor(const std::string &addr, Target **owner = nullptr) {
  for (auto &t : targets)
    for (auto &m : t.members)
      if (m.addr == addr) {
        if (owner) *owner = &t;
        return &m;
      }
  return nullptr;
}

// The board is in charge of a target unless the bridge uses one of its displays through us.
bool inCharge(const Target &t) {
  for (auto &m : t.members)
    if (relaySessions.count(m.addr)) return false;
  return true;
}

Target *targetByAlias(const String &alias) {
  for (auto &t : targets)
    if (t.alias == alias) return &t;
  return nullptr;
}

JsonObjectConst presetNamed(Target &t, const String &name) {
  if (name == "_text") return t.adhoc.as<JsonObjectConst>();
  for (JsonObjectConst p : t.presets.as<JsonArrayConst>())
    if (name.equalsIgnoreCase(p["name"] | "")) return p;
  return JsonObjectConst();
}

void touch(Target &t) {
  t.dirty = true;
  t.changedAt = millis();
}

void showPreset(Target &t, const String &name, bool fromRotation = false) {
  if (!fromRotation) t.rotating = false;
  t.slotMode = false;
  t.current = name;
  t.redrawAt = 0;
  touch(t);
  t.statePending = true;
}

void startDefault(Target &t) {
  if (!t.rotation.empty()) {
    t.rotating = true;
    t.rotIndex = 0;
    t.rotUntil = millis() + t.rotation[0].second;
    showPreset(t, t.rotation[0].first, true);
  } else if (t.show.length()) {
    showPreset(t, t.show);
  }
}

// Fetch live data a preset needs when it's stale (runs in loop(); a fetch takes a second or two).
void refreshData(Target &t, JsonObjectConst p) {
  String kind = p["kind"] | "", name = p["name"] | "";
  uint32_t now = millis();
  uint32_t every = (uint32_t)((p["refresh"] | (kind == "weather" ? 600 : 60)) * 1000);
  if (t.fetchedAt.count(name) && now - t.fetchedAt[name] < every) return;
  t.fetchedAt[name] = now;
  if (kind == "weather") {
    Weather w;
    if (fetchWeather(p, w) || !t.weather[name].ok) t.weather[name] = w;
  } else if (kind == "transit") {
    std::vector<Departure> deps;
    bool ok = fetchDepartures(p, deps);
    if (ok || !t.departuresOk[name]) {
      t.departures[name] = deps;
      t.departuresOk[name] = ok;
    }
  }
  touch(t);
}

void drawPreset(Target &t, JsonObjectConst p, Canvas &c, const Emit &emit) {
  String kind = p["kind"] | "", name = p["name"] | "";
  if (kind == "values") drawValues(p, c, emit);
  else if (kind == "weather") drawWeather(p, t.weather[name], c, emit);
  else if (kind == "transit") drawDepartures(p, t.departures[name], t.departuresOk[name], c, emit);
  else if (kind == "clock") drawClock(p, c, emit);
  else drawText(p, c, emit);
}

// Draws the preset over the whole target and uploads each display's part of it.
// Returns false if an upload failed (it is retried).
bool sendGif(NimBLEClient *client, const std::vector<uint8_t> &gif);
bool sendPacket(NimBLEClient *client, const std::vector<uint8_t> &msg, bool waitFinal);

bool render(Target &t, JsonObjectConst p) {
  // The display's own clock looks best and keeps seconds: use it for single displays.
  if (String(p["kind"] | "") == "clock" && t.members.size() == 1 && (p["native"] | true)) {
    Member &m = t.members[0];
    struct tm now = {};
    getLocalTime(&now, 0);
    uint32_t hash = 0xC10C0000u + (p["style"] | 1) + now.tm_mday * 16;
    if (m.shownHash == hash) return true;
    NimBLEClient *client = clientFor(m.addr);
    if (!client) return false;
    sendPacket(client, ipixel::deviceInfo(now.tm_hour, now.tm_min, now.tm_sec), false);
    bool ok = sendPacket(client, ipixel::clockMode(p["style"] | 1, p["format_24"] | true, p["show_date"] | true,
                                                   now.tm_year % 100, now.tm_mon + 1, now.tm_mday,
                                                   now.tm_wday == 0 ? 7 : now.tm_wday), false);
    if (ok) m.shownHash = hash;
    return ok;
  }
  // Pass 1 finds the colours (the GIF palette comes first in the file), pass 2 writes.
  Canvas c(t.w, t.h);
  size_t frames = 0;
  drawPreset(t, p, c, [&](Canvas &, uint32_t) { frames++; });
  std::vector<uint32_t> palette = c.palette;
  std::vector<GifWriter> gifs(t.members.size());
  for (size_t i = 0; i < t.members.size(); i++) gifs[i].begin(t.members[i].w, t.members[i].h, palette, frames > 1);
  Canvas c2(t.w, t.h);
  c2.palette = palette;
  std::vector<uint8_t> crop;
  uint32_t total = 0;
  drawPreset(t, p, c2, [&](Canvas &cv, uint32_t ms) {
    total += ms;
    for (size_t i = 0; i < t.members.size(); i++) {
      Member &m = t.members[i];
      crop.assign((size_t)m.w * m.h, 0);
      for (int y = 0; y < m.h; y++)
        for (int x = 0; x < m.w; x++) {
          int sx = m.x + x, sy = m.y + y;
          if (sx < cv.w && sy < cv.h) crop[(size_t)y * m.w + x] = cv.px[(size_t)sy * cv.w + sx];
        }
      gifs[i].frame(crop.data(), ms);
    }
  });
  bool ok = true;
  for (size_t i = 0; i < t.members.size(); i++) {
    gifs[i].end();
    Member &m = t.members[i];
    uint32_t hash = ipixel::crc32(gifs[i].out.data(), gifs[i].out.size());
    if (hash == m.shownHash) continue;
    NimBLEClient *client = clientFor(m.addr);
    if (client && sendGif(client, gifs[i].out)) m.shownHash = hash;
    else ok = false;
  }
  // clocks and departure minutes change by themselves
  String kind = p["kind"] | "";
  if (kind == "clock") {
    struct tm now = {};
    getLocalTime(&now, 0);
    t.redrawAt = millis() + (60 - now.tm_sec) * 1000 + 200;
  } else if (kind == "transit") {
    t.redrawAt = millis() + 30000;
  } else {
    t.redrawAt = 0;
  }
  return ok;
}

// Sends one packet (possibly several Bluetooth writes) and waits for the display's ack.
bool sendPacket(NimBLEClient *client, const std::vector<uint8_t> &msg, bool waitFinal) {
  auto *ch = findChar(client, ipixel::WRITE_UUID);
  if (!ch) return false;
  ackClient = client;
  ackCode = -1;
  for (size_t pos = 0; pos < msg.size(); pos += ipixel::CHUNK) {
    size_t len = min(ipixel::CHUNK, msg.size() - pos);
    if (!ch->writeValue(msg.data() + pos, len, true)) {
      ackClient = nullptr;
      return false;
    }
  }
  uint32_t until = millis() + 8000;
  bool acked = false;
  while (millis() < until) {
    int code = ackCode;
    if (code == 3 || (!waitFinal && (code == 0 || code == 1))) {
      acked = true;
      break;
    }
    if (waitFinal && (code == 0 || code == 1)) ackCode = -1;  // window done; wait for the final one
    delay(5);
  }
  ackClient = nullptr;
  return acked;
}

bool sendGif(NimBLEClient *client, const std::vector<uint8_t> &gif) {
  auto windows = ipixel::gifWindows(gif);
  for (size_t i = 0; i < windows.size(); i++)
    if (!sendPacket(client, windows[i], i + 1 == windows.size())) return false;
  return true;
}

void publishState(Target &t) {
  if (!inCharge(t) || !mqtt.connected()) return;
  String base = cfg.baseTopic + "/" + t.alias;
  bool connected = true;
  for (auto &m : t.members) connected &= m.connected;
  JsonDocument doc;
  doc["state"] = t.power ? "ON" : "OFF";
  doc["brightness"] = t.brightness < 0 ? 255 : t.brightness * 255 / 100;
  doc["text"] = t.current == "_text" ? (const char *)(t.adhoc["text"] | "") : "";
  doc["preset"] = t.current == "_text" ? "" : t.current;
  doc["rotation"] = t.rotating ? "board" : "—";
  doc["connected"] = connected;
  doc["controller"] = cfg.relayId;
  publishJson(base, doc, true);
  mqtt.publish((base + "/status").c_str(), connected ? "online" : "offline", true);
}

void publishDiscovery() {
  if (!haDiscovery || bridgeOnline || !mqtt.connected()) return;
  for (auto &t : targets) {
    String state = cfg.baseTopic + "/" + t.alias, node = "pypixelgui_" + t.alias;
    auto common = [&](JsonDocument &doc, const char *uid) {
      JsonObject dev = doc["device"].to<JsonObject>();
      dev["identifiers"].to<JsonArray>().add(node);
      dev["name"] = t.name.length() ? t.name : t.alias;
      dev["model"] = t.members.size() > 1 ? "Group of iPixel displays" : "iPixel Color";
      dev["manufacturer"] = "pypixelgui";
      JsonArray av = doc["availability"].to<JsonArray>();
      av.add<JsonObject>()["topic"] = topicStatus;
      av.add<JsonObject>()["topic"] = topicBridge;
      doc["availability_mode"] = "any";
      doc["unique_id"] = node + "_" + uid;
    };
    JsonDocument light;
    common(light, "light");
    light["name"] = nullptr;
    light["schema"] = "json";
    light["command_topic"] = state + "/set";
    light["state_topic"] = state;
    light["brightness"] = true;
    light["brightness_scale"] = 255;
    light["supported_color_modes"].to<JsonArray>().add("brightness");
    JsonArray effects = light["effect_list"].to<JsonArray>();
    for (JsonObjectConst p : t.presets.as<JsonArrayConst>()) effects.add(p["name"] | "");
    light["effect"] = effects.size() > 0;
    publishJson(haPrefix + "/light/" + node + "/light/config", light, true);
    JsonDocument text;
    common(text, "message");
    text["name"] = "Message";
    text["icon"] = "mdi:message-text";
    text["command_topic"] = state + "/set/send_text";
    text["state_topic"] = state;
    text["value_template"] = "{{ value_json.text | default('') }}";
    text["max"] = 255;
    publishJson(haPrefix + "/text/" + node + "/message/config", text, true);
  }
}

std::set<String> valueTopics() {
  std::set<String> out;
  for (auto &t : targets)
    for (JsonObjectConst p : t.presets.as<JsonArrayConst>())
      for (JsonObjectConst v : p["values"].as<JsonArrayConst>()) {
        String topic = v["topic"] | "";
        if (topic.length() && topic.indexOf('#') < 0 && topic.indexOf('+') < 0) out.insert(topic);
      }
  return out;
}

void subscribeStandalone() {
  std::set<String> wanted = valueTopics();
  for (auto &t : targets) {
    wanted.insert(cfg.baseTopic + "/" + t.alias + "/set");
    wanted.insert(cfg.baseTopic + "/" + t.alias + "/set/+");
  }
  for (auto &topic : subscribed)
    if (!wanted.count(topic)) mqtt.unsubscribe(topic.c_str());
  for (auto &topic : wanted)
    if (!subscribed.count(topic)) mqtt.subscribe(topic.c_str(), 0);
  subscribed = wanted;
}

void applyConfig(const uint8_t *payload, unsigned len) {
  JsonDocument doc;
  if (len && deserializeJson(doc, payload, len)) {
    Serial.println("Ignoring config: bad JSON");
    return;
  }
  std::vector<Target> next;
  size_t links = 0;
  for (JsonObject o : doc["targets"].as<JsonArray>()) {
    Target t;
    t.alias = o["alias"] | "";
    if (!t.alias.length()) continue;
    t.name = o["name"] | "";
    t.w = o["width"] | 64;
    t.h = o["height"] | 16;
    for (JsonObject mo : o["members"].as<JsonArray>()) {
      Member m;
      m.addr = upper(mo["addr"] | "");
      m.bleName = mo["name"] | "";
      m.x = mo["x"] | 0;
      m.y = mo["y"] | 0;
      m.w = mo["width"] | t.w;
      m.h = mo["height"] | t.h;
      if (m.addr.empty() || links >= CONFIG_BT_NIMBLE_MAX_CONNECTIONS) continue;
      if (Member *old = memberFor(m.addr)) m.connected = old->connected;
      t.members.push_back(m);
      links++;
    }
    if (t.members.empty()) continue;
    t.presets.set(o["presets"]);
    t.show = o["show"] | "";
    for (JsonObject r : o["rotation"].as<JsonArray>())
      t.rotation.push_back({r["preset"] | "", (uint32_t)((r["seconds"] | 30.0f) * 1000)});
    if (Target *old = targetByAlias(t.alias)) {
      t.power = old->power;
      t.brightness = old->brightness;
    }
    next.push_back(std::move(t));
  }
  // displays no longer listed: let go of them unless the bridge uses them
  for (auto &old : targets)
    for (auto &m : old.members) {
      bool kept = false;
      for (auto &t : next)
        for (auto &n : t.members) kept |= n.addr == m.addr;
      NimBLEClient *client = clientFor(m.addr);
      if (!kept && client && !relaySessions.count(m.addr)) {
        clients.erase(m.addr);
        client->disconnect();
        NimBLEDevice::deleteClient(client);
      }
    }
  targets = std::move(next);
  for (auto &t : targets) startDefault(t);
  haDiscovery = doc["ha_discovery"] | false;
  haPrefix = doc["ha_prefix"] | "homeassistant";
  lang = doc["lang"] | "nl";
  if (doc["tz"].is<const char *>()) {
    tz = doc["tz"].as<String>();
    configTzTime(tz.c_str(), "pool.ntp.org", "time.google.com");
  }
  Serial.printf("Config: %u target(s), %u display link(s)\n", (unsigned)targets.size(), (unsigned)links);
  subscribeStandalone();
  publishDiscovery();
}

// <base>/<alias>/set (zigbee2mqtt-style JSON) and <base>/<alias>/set/<command>, like the bridge.
void handleCommand(Target &t, const String &command, const String &payload) {
  JsonDocument doc;
  bool isJson = !deserializeJson(doc, payload) && doc.is<JsonObject>();
  auto setText = [&](const String &text, const String &color) {
    t.adhoc.clear();
    t.adhoc["name"] = "_text";
    t.adhoc["kind"] = "text";
    t.adhoc["text"] = text;
    t.adhoc["color"] = color.length() ? color : "ffffff";
    showPreset(t, "_text");
  };
  auto setPreset = [&](const String &name) {
    if (!presetNamed(t, name).isNull()) showPreset(t, presetNamed(t, name)["name"] | "");
  };
  if (command == "") {
    if (!isJson) return;
    if (doc["state"].is<const char *>()) {
      String s = doc["state"].as<String>();
      t.power = s == "TOGGLE" ? !t.power : s == "ON";
      t.sendPower = true;
    }
    if (!doc["brightness"].isNull()) {
      t.brightness = constrain((int)((doc["brightness"] | 255) * 100 / 255), 0, 100);
      t.sendBrightness = true;
    }
    if (doc["text"].is<const char *>()) setText(doc["text"].as<String>(), doc["color"] | "");
    if (doc["effect"].is<const char *>()) setPreset(doc["effect"].as<String>());
    if (doc["preset"].is<const char *>()) setPreset(doc["preset"].as<String>());
    if (doc["rotation"].is<const char *>()) {
      if (doc["rotation"] == "stop" || doc["rotation"] == "—") t.rotating = false;
      else startDefault(t);
    }
  } else if (command == "send_text") {
    if (isJson) setText(doc["text"] | "", doc["color"] | "");
    else setText(payload, "");
  } else if (command == "set_brightness") {
    t.brightness = constrain(isJson ? (int)(doc["level"] | 100) : payload.toInt(), 0, 100);
    t.sendBrightness = true;
  } else if (command == "set_power") {
    String p = payload;
    p.toLowerCase();
    t.power = isJson ? (bool)(doc["on"] | true) : (p == "on" || p == "true" || p == "1");
    t.sendPower = true;
  } else if (command == "show_slot") {
    t.slot = isJson ? (int)(doc["number"] | 1) : payload.toInt();
    t.rotating = false;
    t.slotMode = true;
    t.current = "";
    t.sendSlot = true;
  } else if (command == "preset") {
    setPreset(payload);
  } else if (command == "rotation") {
    if (payload == "stop" || payload == "—") t.rotating = false;
    else startDefault(t);
  }
  t.statePending = true;
}

void serviceTargets() {
  uint32_t now = millis();
  for (auto &t : targets) {
    if (!inCharge(t)) continue;
    // keep every display of the target connected
    bool all = true;
    for (auto &m : t.members) {
      NimBLEClient *client = clientFor(m.addr);
      if (client && client->isConnected()) {
        m.connected = true;
        continue;
      }
      m.connected = false;
      all = false;
      if ((int32_t)(now - m.nextTry) < 0) continue;
      m.nextTry = now + 15000;
      Serial.printf("Connecting to %s (%s)\n", t.alias.c_str(), m.addr.c_str());
      client = bleConnect(m.addr);
      t.statePending = true;
      if (!client) continue;
      auto *notify = findChar(client, ipixel::NOTIFY_UUID);
      if (notify) notify->subscribe(true, onNotify);
      struct tm tmNow = {};
      getLocalTime(&tmNow, 0);
      sendPacket(client, ipixel::deviceInfo(tmNow.tm_hour, tmNow.tm_min, tmNow.tm_sec), false);
      m.connected = true;
      m.shownHash = 0;
      if (t.brightness >= 0) t.sendBrightness = true;
      if (t.current.length()) touch(t);
    }
    for (auto &m : t.members) {
      NimBLEClient *client = clientFor(m.addr);
      if (!client || !m.connected) continue;
      if (t.sendPower) sendPacket(client, ipixel::power(t.power), false);
      if (t.sendBrightness && t.brightness >= 0) sendPacket(client, ipixel::brightness(t.brightness), false);
      if (t.sendSlot) {
        m.shownHash = 0;
        sendPacket(client, ipixel::showSlot(t.slot), false);
      }
    }
    t.sendPower = t.sendBrightness = t.sendSlot = false;
    // rotation
    if (t.rotating && !t.rotation.empty() && (int32_t)(now - t.rotUntil) >= 0) {
      t.rotIndex = (t.rotIndex + 1) % t.rotation.size();
      t.rotUntil = now + t.rotation[t.rotIndex].second;
      showPreset(t, t.rotation[t.rotIndex].first, true);
      t.changedAt = 0;  // switch right away
    }
    JsonObjectConst p = t.current.length() ? presetNamed(t, t.current) : JsonObjectConst();
    if (!p.isNull()) {
      refreshData(t, p);
      if (t.redrawAt && (int32_t)(now - t.redrawAt) >= 0) {
        t.redrawAt = 0;
        t.dirty = true;
      }
      // Redraw once values settle; each display gets a new picture only if its part changed.
      if (all && t.dirty && now - t.changedAt > 1500) {
        t.dirty = false;
        if (!render(t, p)) touch(t);
      }
    }
    if (t.statePending) {
      t.statePending = false;
      publishState(t);
    }
  }
}

// --- relay commands (from the bridge) ----------------------------------------------------------

void cmdScan(int id, JsonDocument &cmd) {
  uint32_t ms = (uint32_t)(min(20.0f, cmd["seconds"] | 5.0f) * 1000);
  NimBLEScan *scan = NimBLEDevice::getScan();
  scan->setActiveScan(true);
  NimBLEScanResults results = scan->getResults(ms, false);
  JsonDocument doc;
  doc["op"] = "scan";
  doc["id"] = id;
  doc["ok"] = true;
  JsonArray list = doc["devices"].to<JsonArray>();
  for (int i = 0; i < results.getCount(); i++) {
    const NimBLEAdvertisedDevice *d = results.getDevice(i);
    std::string addr = upper(d->getAddress().toString());
    addrTypes[addr] = d->getAddress().getType();
    JsonObject o = list.add<JsonObject>();
    o["addr"] = addr;
    o["name"] = d->getName();
    o["rssi"] = d->getRSSI();
    JsonObject mfg = o["mfg"].to<JsonObject>();
    for (uint8_t m = 0; m < d->getManufacturerDataCount(); m++) {
      std::string raw = d->getManufacturerData(m);
      if (raw.size() < 2) continue;
      uint16_t cid = (uint8_t)raw[0] | ((uint8_t)raw[1] << 8);
      mfg[String(cid)] = b64((const uint8_t *)raw.data() + 2, raw.size() - 2);
    }
    if (measureJson(doc) > MQTT_BUFFER - 256) break;  // keep the reply inside one MQTT message
  }
  scan->clearResults();
  // Displays this board holds don't advertise while connected: list them too.
  for (auto &t : targets)
    for (auto &m : t.members) {
      NimBLEClient *client = clientFor(m.addr);
      if (!client || !client->isConnected()) continue;
      JsonObject o = list.add<JsonObject>();
      o["addr"] = m.addr;
      o["name"] = m.bleName.length() ? m.bleName : t.alias;
      o["rssi"] = client->getRssi();
      o["held"] = true;
    }
  publishEvt(doc);
}

void cmdConnect(int id, const char *addr) {
  std::string key = upper(addr);
  NimBLEClient *client = clientFor(key);
  if (!client || !client->isConnected()) {
    if (client) {
      clients.erase(key);
      NimBLEDevice::deleteClient(client);
    }
    if (clients.size() >= CONFIG_BT_NIMBLE_MAX_CONNECTIONS) return reply("connect", id, false, "too many displays on this relay");
    client = bleConnect(key);
    if (!client) return reply("connect", id, false, "could not connect");
  }
  relaySessions.insert(key);  // the bridge is in charge of this display now
  JsonDocument doc;
  doc["op"] = "connect";
  doc["id"] = id;
  doc["ok"] = true;
  doc["mtu"] = client->getMTU();
  publishEvt(doc);
}

void cmdDisconnect(int id, const char *addr) {
  std::string key = upper(addr);
  relaySessions.erase(key);
  NimBLEClient *client = clientFor(key);
  Target *owner = nullptr;
  if (Member *m = memberFor(key, &owner)) {
    // The board keeps its own displays connected and takes over again.
    m->shownHash = 0;
    if (inCharge(*owner)) startDefault(*owner);
  } else if (client) {
    clients.erase(key);
    client->disconnect();
    NimBLEDevice::deleteClient(client);
  }
  reply("disconnect", id, true);
}

void cmdSubscribe(int id, JsonDocument &cmd) {
  NimBLEClient *client = clientFor(cmd["addr"] | "");
  if (!client) return reply("subscribe", id, false, "not connected");
  auto *ch = findChar(client, cmd["uuid"] | "");
  if (!ch) return reply("subscribe", id, false, "characteristic not found");
  bool ok = (cmd["on"] | true) ? ch->subscribe(true, onNotify) : ch->unsubscribe();
  reply("subscribe", id, ok, ok ? nullptr : "subscribe failed");
}

void cmdWrite(int id, JsonDocument &cmd) {
  bool response = cmd["response"] | false;
  NimBLEClient *client = clientFor(cmd["addr"] | "");
  if (!client) return reply("write", id, false, "not connected");
  auto *ch = findChar(client, cmd["uuid"] | "");
  if (!ch) return reply("write", id, false, "characteristic not found");
  std::vector<uint8_t> data = unb64(cmd["data"] | "");
  bool ok = ch->writeValue(data.data(), data.size(), response);
  if (response || !ok) reply("write", id, ok, ok ? nullptr : "write failed");
}

void drainEvents() {
  BleEvent e;
  while (xQueueReceive(events, &e, 0) == pdTRUE) {
    std::string addr = e.addr;
    bool relayed = relaySessions.count(addr);
    if (e.disconnected) {
      NimBLEClient *client = clientFor(addr);
      clients.erase(addr);
      if (client) NimBLEDevice::deleteClient(client);
      relaySessions.erase(addr);
      Target *owner = nullptr;
      if (Member *m = memberFor(addr, &owner)) {
        m->connected = false;
        m->nextTry = millis() + 2000;
        owner->statePending = true;
      }
    }
    if (!relayed) continue;
    JsonDocument doc;
    doc["addr"] = e.addr;
    if (e.disconnected) {
      doc["op"] = "disconnected";
      doc["reason"] = "link lost";
    } else {
      doc["op"] = "notification";
      doc["uuid"] = e.uuid;
      doc["data"] = b64(e.data, e.len);
    }
    publishEvt(doc);
  }
}

// --- MQTT messages -----------------------------------------------------------------------

void onMessage(char *topicRaw, byte *payload, unsigned int len) {
  String topic = topicRaw;
  if (topic == topicCmd) {
    JsonDocument cmd;
    if (deserializeJson(cmd, payload, len)) return;
    const char *op = cmd["op"] | "";
    int id = cmd["id"] | 0;
    const char *addr = cmd["addr"] | "";
    if (!strcmp(op, "scan")) cmdScan(id, cmd);
    else if (!strcmp(op, "connect")) cmdConnect(id, addr);
    else if (!strcmp(op, "disconnect")) cmdDisconnect(id, addr);
    else if (!strcmp(op, "subscribe")) cmdSubscribe(id, cmd);
    else if (!strcmp(op, "write")) cmdWrite(id, cmd);
    else reply(op, id, false, "unknown command");
    return;
  }
  if (topic == topicConfig) return applyConfig(payload, len);
  String text((const char *)payload, len);
  if (topic == topicBridge) {
    bool online = text == "online";
    if (bridgeOnline && !online) {  // the computer went away: take over again
      relaySessions.clear();
      for (auto &t : targets) {
        for (auto &m : t.members) m.shownHash = 0;
        startDefault(t);
      }
    }
    bridgeOnline = online;
    if (!online) publishDiscovery();
    return;
  }
  // values shown on displays
  if (valueTopics().count(topic)) {
    latestValues[topic] = text.substring(0, 1024);
    for (auto &t : targets) {
      JsonObjectConst p = presetNamed(t, t.current);
      for (JsonObjectConst v : p["values"].as<JsonArrayConst>())
        if (topic == (v["topic"] | "")) touch(t);
    }
  }
  // commands for targets this board runs (the bridge handles the ones it uses)
  String prefix = cfg.baseTopic + "/";
  if (!topic.startsWith(prefix)) return;
  String rest = topic.substring(prefix.length());
  int slash = rest.indexOf('/');
  if (slash < 0) return;
  Target *t = targetByAlias(rest.substring(0, slash));
  if (!t || !inCharge(*t)) return;
  String tail = rest.substring(slash + 1);
  if (tail == "set") handleCommand(*t, "", text);
  else if (tail.startsWith("set/")) handleCommand(*t, tail.substring(4), text);
}

void connectMqtt() {
  static uint32_t nextTry = 0;
  if (mqtt.connected() || (int32_t)(millis() - nextTry) < 0) return;
  nextTry = millis() + 5000;
  String clientId = "pypixel-" + cfg.relayId;
  bool ok = cfg.mqttUser.isEmpty()
                ? mqtt.connect(clientId.c_str(), topicStatus.c_str(), 1, true, "offline")
                : mqtt.connect(clientId.c_str(), cfg.mqttUser.c_str(), cfg.mqttPass.c_str(), topicStatus.c_str(), 1,
                               true, "offline");
  if (!ok) {
    Serial.printf("MQTT connect to %s failed (%d), retrying\n", cfg.mqttHost.c_str(), mqtt.state());
    return;
  }
  subscribed.clear();
  mqtt.subscribe(topicCmd.c_str(), 1);
  mqtt.subscribe(topicConfig.c_str(), 1);  // retained: arrives right away
  mqtt.subscribe(topicBridge.c_str(), 1);
  subscribeStandalone();
  mqtt.publish(topicStatus.c_str(), "online", true);
  JsonDocument hello;
  hello["op"] = "hello";
  hello["fw"] = RELAY_FW_VERSION;
  hello["mac"] = WiFi.macAddress();
  hello["max_conn"] = CONFIG_BT_NIMBLE_MAX_CONNECTIONS;
  hello["standalone"] = true;
  publishEvt(hello);
  for (auto &t : targets) t.statePending = true;
  Serial.printf("Board %s online at %s\n", cfg.relayId.c_str(), cfg.mqttHost.c_str());
}

void setup() {
  Serial.begin(115200);
  pinMode(BOOT_BUTTON, INPUT_PULLUP);
  loadSettings();
  bool portal = cfg.mqttHost.isEmpty() || digitalRead(BOOT_BUTTON) == LOW;
  Serial.printf("pypixelgui board %s, firmware %s\n", cfg.relayId.c_str(), RELAY_FW_VERSION);
  setupWifi(portal);

  events = xQueueCreate(16, sizeof(BleEvent));
  NimBLEDevice::init("");
  NimBLEDevice::setMTU(517);

  String base = cfg.baseTopic + "/relay/" + cfg.relayId;
  topicCmd = base + "/cmd";
  topicEvt = base + "/evt";
  topicStatus = base + "/status";
  topicConfig = base + "/config";
  topicBridge = cfg.baseTopic + "/bridge/status";
  mqttPtr = &mqtt;
  mqtt.setServer(cfg.mqttHost.c_str(), cfg.mqttPort);
  mqtt.setBufferSize(MQTT_BUFFER);
  mqtt.setKeepAlive(30);
  mqtt.setCallback(onMessage);
  configTzTime(tz.c_str(), "pool.ntp.org", "time.google.com");
}

void loop() {
  pollSerial();
  wm.process();
  if (WiFi.status() != WL_CONNECTED || cfg.mqttHost.isEmpty()) {
    delay(20);
    return;
  }
  connectMqtt();
  if (!mqtt.connected()) {
    delay(20);
    return;
  }
  mqtt.loop();
  drainEvents();
  serviceTargets();
  mqtt.loop();
}
