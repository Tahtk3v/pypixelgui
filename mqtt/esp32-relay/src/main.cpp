// pypixelgui ESP32 Bluetooth relay.
//
// Forwards Bluetooth LE traffic between the pypixelgui MQTT bridge and LED
// displays near this board. It knows nothing about displays – see PROTOCOL.md.
//
// First start (or BOOT button held at power-up): the board opens a Wi-Fi network
// "pypixel-relay-XXXXXX"; connect to it and fill in your Wi-Fi and MQTT details.

#include <Arduino.h>
#include <ArduinoJson.h>
#include <NimBLEDevice.h>
#include <Preferences.h>
#include <PubSubClient.h>
#include <WiFi.h>
#include <WiFiManager.h>
#include <freertos/queue.h>
#include <map>
#include <mbedtls/base64.h>

#ifndef RELAY_FW_VERSION
#define RELAY_FW_VERSION "dev"
#endif
#ifndef BOOT_BUTTON
#define BOOT_BUTTON 9  // ESP32-C6/C3 boot button; GPIO0 on ESP32/S3 boards
#endif

static const uint32_t MQTT_BUFFER = 8192;

// --- settings (stored in flash, edited in the setup portal) ---------------------------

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

void setupWifi(bool forcePortal) {
  WiFiManager wm;
  char port[6];
  snprintf(port, sizeof(port), "%u", cfg.mqttPort);
  WiFiManagerParameter pHost("host", "MQTT broker (e.g. homeassistant.local)", cfg.mqttHost.c_str(), 64);
  WiFiManagerParameter pPort("port", "MQTT port", port, 6);
  WiFiManagerParameter pUser("user", "MQTT username", cfg.mqttUser.c_str(), 64);
  WiFiManagerParameter pPass("pass", "MQTT password", cfg.mqttPass.c_str(), 64, "type='password'");
  WiFiManagerParameter pBase("base", "Base topic (same as the bridge)", cfg.baseTopic.c_str(), 32);
  WiFiManagerParameter pId("id", "Relay name", cfg.relayId.c_str(), 32);
  for (auto *p : {&pHost, &pPort, &pUser, &pPass, &pBase, &pId}) wm.addParameter(p);
  bool changed = false;
  wm.setSaveParamsCallback([&]() { changed = true; });
  wm.setConfigPortalTimeout(300);
  String ap = "pypixel-" + cfg.relayId;
  bool ok = forcePortal ? wm.startConfigPortal(ap.c_str()) : wm.autoConnect(ap.c_str());
  if (changed || forcePortal) {
    cfg.mqttHost = pHost.getValue();
    cfg.mqttPort = (uint16_t)atoi(pPort.getValue());
    cfg.mqttUser = pUser.getValue();
    cfg.mqttPass = pPass.getValue();
    cfg.baseTopic = pBase.getValue();
    cfg.relayId = pId.getValue();
    saveSettings();
  }
  if (!ok) ESP.restart();
}

// --- MQTT -------------------------------------------------------------------------------

WiFiClient net;
PubSubClient mqtt(net);
String topicCmd, topicEvt, topicStatus;

void publishJson(JsonDocument &doc) {
  static char buf[MQTT_BUFFER];
  size_t n = serializeJson(doc, buf, sizeof(buf));
  mqtt.publish(topicEvt.c_str(), (const uint8_t *)buf, n, false);
}

void reply(const char *op, int id, bool ok, const char *error = nullptr) {
  JsonDocument doc;
  doc["op"] = op;
  doc["id"] = id;
  doc["ok"] = ok;
  if (error) doc["error"] = error;
  publishJson(doc);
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
// published from loop(), because the MQTT client isn't thread-safe.
struct BleEvent {
  bool disconnected;
  char addr[18];
  char uuid[40];
  uint16_t len;
  uint8_t data[512];
};
QueueHandle_t events;

std::map<std::string, NimBLEClient *> clients;      // "AA:BB:.." → connected client
std::map<std::string, uint8_t> addrTypes;           // from the last scan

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
  for (auto *svc : client->getServices(true)) {
    auto *ch = svc->getCharacteristic(wanted);
    if (ch) return ch;
  }
  return nullptr;
}

NimBLEClient *clientFor(const char *addr) {
  auto it = clients.find(upper(addr));
  return it == clients.end() ? nullptr : it->second;
}

void onNotify(NimBLERemoteCharacteristic *ch, uint8_t *data, size_t len, bool) {
  BleEvent e = {};
  strncpy(e.addr, upper(ch->getClient()->getPeerAddress().toString()).c_str(), sizeof(e.addr) - 1);
  strncpy(e.uuid, ch->getUUID().toString().c_str(), sizeof(e.uuid) - 1);
  e.len = min(len, sizeof(e.data));
  memcpy(e.data, data, e.len);
  xQueueSend(events, &e, 0);
}

void drainEvents() {
  BleEvent e;
  while (xQueueReceive(events, &e, 0) == pdTRUE) {
    JsonDocument doc;
    doc["addr"] = e.addr;
    if (e.disconnected) {
      doc["op"] = "disconnected";
      doc["reason"] = "link lost";
      clients.erase(e.addr);
    } else {
      doc["op"] = "notification";
      doc["uuid"] = e.uuid;
      doc["data"] = b64(e.data, e.len);
    }
    publishJson(doc);
  }
}

// --- commands -----------------------------------------------------------------------------------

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
  publishJson(doc);
}

void cmdConnect(int id, const char *addr) {
  std::string key = upper(addr);
  NimBLEClient *client = clientFor(addr);
  if (!client) {
    if (clients.size() >= CONFIG_BT_NIMBLE_MAX_CONNECTIONS) return reply("connect", id, false, "too many displays on this relay");
    uint8_t type = addrTypes.count(key) ? addrTypes[key] : BLE_ADDR_PUBLIC;
    client = NimBLEDevice::createClient(NimBLEAddress(key, type));
    client->setClientCallbacks(&clientCallbacks, false);
    client->setConnectTimeout(10 * 1000);
    if (!client->connect()) {
      NimBLEDevice::deleteClient(client);
      return reply("connect", id, false, "could not connect");
    }
    clients[key] = client;
  }
  JsonDocument doc;
  doc["op"] = "connect";
  doc["id"] = id;
  doc["ok"] = true;
  doc["mtu"] = client->getMTU();
  publishJson(doc);
}

void cmdDisconnect(int id, const char *addr) {
  NimBLEClient *client = clientFor(addr);
  if (client) {
    clients.erase(upper(addr));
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

void onMessage(char *topic, byte *payload, unsigned int len) {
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
}

void connectMqtt() {
  while (!mqtt.connected()) {
    String clientId = "pypixel-" + cfg.relayId;
    bool ok = cfg.mqttUser.isEmpty()
                  ? mqtt.connect(clientId.c_str(), topicStatus.c_str(), 1, true, "offline")
                  : mqtt.connect(clientId.c_str(), cfg.mqttUser.c_str(), cfg.mqttPass.c_str(), topicStatus.c_str(), 1,
                                 true, "offline");
    if (!ok) {
      Serial.printf("MQTT connect to %s failed (%d), retrying\n", cfg.mqttHost.c_str(), mqtt.state());
      delay(3000);
      continue;
    }
    mqtt.subscribe(topicCmd.c_str(), 1);
    mqtt.publish(topicStatus.c_str(), "online", true);
    JsonDocument hello;
    hello["op"] = "hello";
    hello["fw"] = RELAY_FW_VERSION;
    hello["mac"] = WiFi.macAddress();
    hello["max_conn"] = CONFIG_BT_NIMBLE_MAX_CONNECTIONS;
    publishJson(hello);
    Serial.printf("Relay %s online at %s\n", cfg.relayId.c_str(), cfg.mqttHost.c_str());
  }
}

void setup() {
  Serial.begin(115200);
  pinMode(BOOT_BUTTON, INPUT_PULLUP);
  loadSettings();
  bool portal = cfg.mqttHost.isEmpty() || digitalRead(BOOT_BUTTON) == LOW;
  setupWifi(portal);

  events = xQueueCreate(16, sizeof(BleEvent));
  NimBLEDevice::init("");
  NimBLEDevice::setMTU(517);

  String base = cfg.baseTopic + "/relay/" + cfg.relayId;
  topicCmd = base + "/cmd";
  topicEvt = base + "/evt";
  topicStatus = base + "/status";
  mqtt.setServer(cfg.mqttHost.c_str(), cfg.mqttPort);
  mqtt.setBufferSize(MQTT_BUFFER);
  mqtt.setKeepAlive(30);
  mqtt.setCallback(onMessage);
}

void loop() {
  if (WiFi.status() != WL_CONNECTED) {
    WiFi.reconnect();
    delay(1000);
    return;
  }
  if (!mqtt.connected()) connectMqtt();
  mqtt.loop();
  drainEvents();
}
