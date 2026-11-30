// What the board can show by itself: MQTT values, weather (Open-Meteo), Dutch
// departures (OVapi), a clock and text. Each preset is drawn as frames on one canvas
// the size of the whole target (a display, or a group of displays side by side).

#pragma once
#include <Arduino.h>
#include <ArduinoJson.h>
#include <HTTPClient.h>
#include <WiFi.h>
#include <time.h>

#include <functional>
#include <map>
#include <vector>

#include "canvas.h"

using Emit = std::function<void(Canvas &, uint32_t delayMs)>;

std::map<String, String> latestValues;  // MQTT topic → last payload
String lang = "nl";

// --- MQTT values ------------------------------------------------------------------------

String formatValue(JsonObjectConst v) {
  String topic = v["topic"] | "";
  auto it = latestValues.find(topic);
  if (it == latestValues.end()) return "-";
  String key = v["key"] | "", unit = v["unit"] | "";
  int decimals = v["decimals"].isNull() ? -1 : (int)(v["decimals"] | -1);
  JsonDocument doc;
  bool json = !deserializeJson(doc, it->second);
  JsonVariant val = doc.as<JsonVariant>();
  if (json && key.length()) {
    int start = 0;
    while (true) {
      int dot = key.indexOf('.', start);
      String part = key.substring(start, dot < 0 ? key.length() : dot);
      if (val.is<JsonObject>() && !val[part].isNull()) val = val[part];
      else if (val.is<JsonArray>() && part.length() && isdigit(part[0]) && part.toInt() < (int)val.size())
        val = val[part.toInt()];
      else return "-";
      if (dot < 0) break;
      start = dot + 1;
    }
  }
  char buf[48];
  String s;
  auto number = [&](double x) {
    if (decimals >= 0) snprintf(buf, sizeof(buf), "%.*f", decimals, x);
    else snprintf(buf, sizeof(buf), "%g", x);
    return String(buf);
  };
  if (!json) {
    if (key.length()) return "-";
    s = it->second;
    s.trim();
    if (decimals >= 0 && s.length() && (isdigit(s[0]) || s[0] == '-')) s = number(s.toFloat());
  } else if (val.is<bool>()) {
    s = val.as<bool>() ? "ON" : "OFF";
  } else if (val.is<long long>() && decimals < 0) {
    s = String((long)val.as<long long>());
  } else if (val.is<double>()) {
    s = number(val.as<double>());
  } else if (val.is<const char *>()) {
    s = val.as<String>();
    if (decimals >= 0 && s.length() && (isdigit(s[0]) || s[0] == '-')) s = number(s.toFloat());
  } else if (!val.isNull()) {
    serializeJson(val, s);
  }
  if (!s.length()) return "-";
  return s + unit;
}

// --- drawing helpers -----------------------------------------------------------------------

// Centre text in a row; returns the x it started at.
int centered(Canvas &c, int y, const String &text, uint8_t col) {
  String t = Canvas::fit(text, c.w);
  int x = (c.w - Canvas::width(t)) / 2;
  c.text(x, y, t, col);
  return x;
}

// "label value" on one row: label grey, value in colour; centred if it fits.
void labelValue(Canvas &c, int y, const String &label, const String &value, const String &color) {
  String both = label.length() ? label + " " + value : value;
  int tw = Canvas::width(both);
  int x = tw <= c.w ? (c.w - tw) / 2 : 0;
  if (label.length()) x += c.text(x, y, label + " ", c.color("999999"));
  c.text(x, y, value, c.color(color.length() ? color : "ffffff"));
}

// A row with something fixed on the right (minutes, temperature); returns the room left.
int rightText(Canvas &c, int y, const String &text, uint8_t col) {
  int tw = Canvas::width(text);
  c.text(c.w - tw, y, text, col);
  return c.w - tw;
}

// --- values ------------------------------------------------------------------------------

void drawValues(JsonObjectConst p, Canvas &c, const Emit &emit) {
  uint32_t pageMs = (uint32_t)((p["page_seconds"] | 4.0f) * 1000);
  int rows = max(1, c.h / FONT_H);
  JsonArrayConst values = p["values"].as<JsonArrayConst>();
  if (values.size() == 0) {
    c.clear();
    centered(c, (c.h - FONT_H) / 2, "-", c.color("999999"));
    return emit(c, pageMs);
  }
  // tall panels: label row + value row per value, as many values per frame as fit
  if (rows >= 2) {
    int per = rows / 2;
    for (size_t i = 0; i < values.size(); i += per) {
      c.clear();
      for (int k = 0; k < per && i + k < values.size(); k++) {
        JsonObjectConst v = values[i + k];
        int y = k * 2 * FONT_H;
        String label = v["label"] | "";
        if (label.length()) centered(c, y, label, c.color("999999"));
        centered(c, label.length() ? y + FONT_H : y + FONT_H / 2, formatValue(v), c.color(v["color"] | "ffffff"));
      }
      emit(c, pageMs);
    }
    return;
  }
  for (JsonObjectConst v : values) {
    String label = v["label"] | "", value = formatValue(v), color = v["color"] | "ffffff";
    int y = (c.h - FONT_H) / 2;
    if (!label.length() || Canvas::width(label + " " + value) <= c.w) {
      c.clear();
      labelValue(c, y, label, value, color);
      emit(c, pageMs);
    } else {  // no room for both: the label first, briefly
      c.clear();
      centered(c, y, label, c.color("999999"));
      emit(c, 1500);
      c.clear();
      centered(c, y, value, c.color(color));
      emit(c, pageMs);
    }
  }
}

// --- weather (Open-Meteo, free, no key) -------------------------------------------------------

struct Weather {
  bool ok = false;
  float temp = 0;
  int code = 0;
  bool isDay = true;
  struct Day {
    int wday, code;
    float hi, lo;
  };
  std::vector<Day> days;
};

bool fetchWeather(JsonObjectConst p, Weather &w) {
  WiFiClient client;
  HTTPClient http;
  String url = String("http://api.open-meteo.com/v1/forecast?latitude=") + String((double)(p["latitude"] | 52.09), 4) +
               "&longitude=" + String((double)(p["longitude"] | 5.12), 4) +
               "&current=temperature_2m,weather_code,is_day"
               "&daily=weather_code,temperature_2m_max,temperature_2m_min&timezone=auto&forecast_days=4";
  if (!http.begin(client, url)) return false;
  http.useHTTP10(true);
  http.setTimeout(8000);
  int status = http.GET();
  if (status != 200) {
    http.end();
    return false;
  }
  JsonDocument doc;
  DeserializationError err = deserializeJson(doc, http.getStream());
  http.end();
  if (err) return false;
  w.temp = doc["current"]["temperature_2m"] | 0.0f;
  w.code = doc["current"]["weather_code"] | 0;
  w.isDay = (doc["current"]["is_day"] | 1) == 1;
  w.days.clear();
  JsonArray times = doc["daily"]["time"];
  for (size_t i = 0; i < times.size(); i++) {
    struct tm t = {};
    String day = times[i] | "";
    t.tm_year = day.substring(0, 4).toInt() - 1900;
    t.tm_mon = day.substring(5, 7).toInt() - 1;
    t.tm_mday = day.substring(8, 10).toInt();
    t.tm_hour = 12;
    mktime(&t);
    w.days.push_back({t.tm_wday, doc["daily"]["weather_code"][i] | 0, doc["daily"]["temperature_2m_max"][i] | 0.0f,
                      doc["daily"]["temperature_2m_min"][i] | 0.0f});
  }
  w.ok = true;
  return true;
}

String tempColour(float t) {
  if (t < 0) return "66ccff";
  if (t < 10) return "ffffff";
  if (t < 20) return "ffdd55";
  if (t < 27) return "ffaa33";
  return "ff5533";
}

String dayName(int wday) {  // tm_wday: 0 = Sunday
  static const char *nl[] = {"zo", "ma", "di", "wo", "do", "vr", "za"};
  static const char *en[] = {"Sun", "Mon", "Tue", "Wed", "Thu", "Fri", "Sat"};
  return lang == "nl" ? nl[wday % 7] : en[wday % 7];
}

// A 16x16 weather pictogram, like the app's (WMO weather codes).
void weatherIcon(Canvas &c, int x, int y, int code, bool day) {
  uint8_t sun = c.color("ffcc00"), cloud = c.color("c8c8c8"), dark = c.color("8a8a8a"), rain = c.color("4fa3ff"),
          snow = c.color("ffffff");
  auto drawCloud = [&](int oy, uint8_t col) {
    c.fillCircle(x + 5, y + oy + 2, 3, col);
    c.fillCircle(x + 9, y + oy, 4, col);
    c.fillCircle(x + 12, y + oy + 3, 2, col);
    c.fillRect(x + 3, y + oy + 2, 11, 4, col);
  };
  if (code == 0) {
    if (day) c.fillCircle(x + 8, y + 8, 5, sun);
    else {
      c.fillCircle(x + 8, y + 8, 5, c.color("dddddd"));
      c.fillCircle(x + 11, y + 6, 4, 0);
    }
  } else if (code == 1 || code == 2) {
    c.fillCircle(x + 5, y + 5, 4, day ? sun : c.color("dddddd"));
    drawCloud(8, cloud);
  } else if (code == 45 || code == 48) {
    for (int i = 0; i < 3; i++) c.fillRect(x + 2, y + 4 + i * 4, 12, 2, cloud);
  } else {
    bool wet = (code >= 51 && code <= 67) || (code >= 80 && code <= 82);
    bool snowy = (code >= 71 && code <= 77) || code == 85 || code == 86;
    bool storm = code >= 95;
    drawCloud(5, (wet || storm) ? dark : cloud);
    if (wet)
      for (int i = 0; i < 3; i++) c.fillRect(x + 4 + i * 4, y + 12 + (i % 2), 1, 3, rain);
    if (snowy)
      for (int i = 0; i < 3; i++) c.set(x + 4 + i * 4, y + 13 + (i % 2), snow);
    if (storm) {
      c.fillRect(x + 8, y + 10, 2, 2, sun);
      c.fillRect(x + 7, y + 12, 2, 2, sun);
      c.fillRect(x + 6, y + 14, 2, 2, sun);
    }
  }
}

void drawWeather(JsonObjectConst p, const Weather &w, Canvas &c, const Emit &emit) {
  String label = p["label"] | "";
  int days = min((int)(p["forecast_days"] | 2), (int)w.days.size() - 1);
  int rows = max(1, c.h / FONT_H);
  if (!w.ok) {
    c.clear();
    centered(c, (c.h - FONT_H) / 2, lang == "nl" ? "geen weer" : "no weather", c.color("999999"));
    return emit(c, 4000);
  }
  String now = String(w.temp, 0) + "°";
  // Each line: [icon] text ... value. One line per frame, or `rows` lines per frame.
  struct Line {
    int code;
    bool day;
    String left, right, rightColor;
  };
  std::vector<Line> lines;
  lines.push_back({w.code, w.isDay, label, now, tempColour(w.temp)});
  for (int i = 1; i <= days; i++) {
    const auto &d = w.days[i];
    lines.push_back({d.code, true, dayName(d.wday), String(d.hi, 0) + "/" + String(d.lo, 0), tempColour(d.hi)});
  }
  for (size_t i = 0; i < lines.size(); i += rows) {
    c.clear();
    for (int r = 0; r < rows && i + r < lines.size(); r++) {
      const Line &l = lines[i + r];
      int y = r * FONT_H + (rows == 1 ? (c.h - FONT_H) / 2 : 0);
      int room = rightText(c, y, l.right, c.color(l.rightColor));
      weatherIcon(c, 0, y, l.code, l.day);
      if (l.left.length()) c.text(16, y, Canvas::fit(l.left, room - 16), c.color("999999"));
    }
    emit(c, 4000);
  }
}

// --- departures (OVapi, free, no key; Dutch buses, trams, metro, ferries, trains) -----------

struct Departure {
  String line, dest, type;
  time_t expected, planned;
  bool cancelled;
};

time_t parseLocal(const char *iso) {  // "2026-11-30T19:05:00", Dutch local time
  struct tm t = {};
  if (sscanf(iso, "%d-%d-%dT%d:%d:%d", &t.tm_year, &t.tm_mon, &t.tm_mday, &t.tm_hour, &t.tm_min, &t.tm_sec) < 5)
    return 0;
  t.tm_year -= 1900;
  t.tm_mon -= 1;
  t.tm_isdst = -1;
  return mktime(&t);
}

bool fetchDepartures(JsonObjectConst p, std::vector<Departure> &out) {
  WiFiClient client;
  HTTPClient http;
  String url = String("http://v0.ovapi.nl/stopareacode/") + (p["stop"] | "");
  if (!http.begin(client, url)) return false;
  http.useHTTP10(true);
  http.setTimeout(10000);
  if (http.GET() != 200) {
    http.end();
    return false;
  }
  // Big stations send a lot; keep only what is shown.
  JsonDocument filter;
  JsonObject pass = filter["*"]["*"]["Passes"]["*"].to<JsonObject>();
  for (const char *k : {"LinePublicNumber", "DestinationName50", "ExpectedDepartureTime", "TargetDepartureTime",
                        "TransportType", "TripStopStatus"})
    pass[k] = true;
  JsonDocument doc;
  DeserializationError err = deserializeJson(doc, http.getStream(), DeserializationOption::Filter(filter));
  http.end();
  if (err) return false;
  std::vector<String> lines;
  for (JsonVariantConst l : p["lines"].as<JsonArrayConst>()) lines.push_back(l.as<String>());
  time_t now = time(nullptr);
  out.clear();
  for (JsonPair area : doc.as<JsonObject>())
    for (JsonPair tp : area.value().as<JsonObject>())
      for (JsonPair pp : tp.value()["Passes"].as<JsonObject>()) {
        JsonObject x = pp.value();
        String status = x["TripStopStatus"] | "";
        if (status == "PASSED" || status == "ARRIVED" || !x["ExpectedDepartureTime"].is<const char *>()) continue;
        Departure d;
        d.line = x["LinePublicNumber"] | "?";
        if (!lines.empty() && std::find(lines.begin(), lines.end(), d.line) == lines.end()) continue;
        d.dest = x["DestinationName50"] | "";
        d.type = x["TransportType"] | "BUS";
        d.expected = parseLocal(x["ExpectedDepartureTime"]);
        d.planned = parseLocal(x["TargetDepartureTime"] | (const char *)x["ExpectedDepartureTime"]);
        d.cancelled = status == "CANCEL";
        if (d.expected < now - 59) continue;
        bool dup = false;  // one trip seen at two platforms
        for (auto &o : out) dup |= o.line == d.line && o.dest == d.dest && o.planned == d.planned;
        if (!dup) out.push_back(d);
      }
  std::sort(out.begin(), out.end(), [](const Departure &a, const Departure &b) { return a.expected < b.expected; });
  return true;
}

void typeColours(const String &type, String &fg, String &bg) {
  if (type == "TRAM") fg = "ffffff", bg = "c8102e";
  else if (type == "METRO") fg = "000000", bg = "ff9a00";
  else if (type == "BOAT") fg = "ffffff", bg = "0096a0";
  else if (type == "TRAIN") fg = "000000", bg = "ffc917";
  else fg = "ffffff", bg = "1f5fbf";
}

int badge(Canvas &c, int x, int y, const Departure &d) {
  String fg, bg;
  typeColours(d.type, fg, bg);
  int tw = Canvas::width(d.line) + 2;
  c.fillRect(x, y, tw, FONT_H, c.color(bg));
  c.text(x + 1, y, d.line, c.color(fg));
  return tw;
}

String minutesText(const Departure &d, String &colour) {
  if (d.cancelled) {
    colour = "ff3333";
    return "X";
  }
  long mins = max(0L, (long)((d.expected - time(nullptr)) / 60));
  colour = mins <= 1 ? "55ff55" : "ffdd55";
  if (mins == 0) return lang == "nl" ? "nu" : "now";
  return String(mins) + "'";
}

void drawDepartures(JsonObjectConst p, const std::vector<Departure> &deps, bool ok, Canvas &c, const Emit &emit) {
  String label = p["label"] | "";
  size_t count = min((size_t)(p["count"] | 3), deps.size());
  int rows = max(1, c.h / FONT_H);
  int y0 = rows == 1 ? (c.h - FONT_H) / 2 : 0;
  if (label.length()) {
    c.clear();
    centered(c, y0, label, c.color("999999"));
    emit(c, 1500);
  }
  if (!ok || count == 0) {
    c.clear();
    centered(c, y0, !ok ? (lang == "nl" ? "geen data" : "no data") : (lang == "nl" ? "geen vertrek" : "nothing"),
             c.color("999999"));
    return emit(c, 4000);
  }
  bool wide = c.w >= 128;  // room for line, destination and minutes on one row
  int perDep = wide ? 1 : 2;
  if (rows >= perDep) {
    int per = rows / perDep;
    for (size_t i = 0; i < count; i += per) {
      c.clear();
      for (int k = 0; k < per && i + k < count; k++) {
        const Departure &d = deps[i + k];
        int y = y0 + k * perDep * FONT_H;
        String col, mins = minutesText(d, col);
        int room = rightText(c, y, mins, c.color(col));
        int bx = badge(c, 0, y, d) + 3;
        if (wide) c.text(bx, y, Canvas::fit(d.dest, room - bx - 3), c.color("dddddd"));
        else c.text(0, y + FONT_H, Canvas::fit(d.dest, c.w), c.color("dddddd"));
      }
      emit(c, 5000);
    }
    return;
  }
  // one row, narrow: [line] minutes, then the destination
  for (size_t i = 0; i < count; i++) {
    const Departure &d = deps[i];
    String col, mins = minutesText(d, col);
    c.clear();
    int bw = Canvas::width(d.line) + 2, mw = Canvas::width(mins);
    int x = max(0, (c.w - bw - 4 - mw) / 2);
    badge(c, x, y0, d);
    c.text(x + bw + 4, y0, mins, c.color(col));
    emit(c, 3000);
    c.clear();
    centered(c, y0, d.dest, c.color("dddddd"));
    emit(c, 2500);
  }
}

// --- clock and text ------------------------------------------------------------------------

void drawClock(JsonObjectConst p, Canvas &c, const Emit &emit) {
  struct tm t = {};
  getLocalTime(&t, 0);
  bool h24 = p["format_24"] | true;
  char hm[8], date[12];
  int hour = h24 ? t.tm_hour : (t.tm_hour % 12 ? t.tm_hour % 12 : 12);
  snprintf(hm, sizeof(hm), "%02d:%02d", hour, t.tm_min);
  snprintf(date, sizeof(date), "%s %d", dayName(t.tm_wday).c_str(), t.tm_mday);
  c.clear();
  String col = p["color"] | "ffffff";
  if (c.h >= 2 * FONT_H && (p["show_date"] | true)) {
    centered(c, 0, hm, c.color(col));
    centered(c, FONT_H, date, c.color("999999"));
  } else if (c.w >= Canvas::width(String(hm) + " " + date) && (p["show_date"] | true)) {
    labelValue(c, (c.h - FONT_H) / 2, date, hm, col);
  } else {
    centered(c, (c.h - FONT_H) / 2, hm, c.color(col));
  }
  emit(c, 60000);
}

void drawText(JsonObjectConst p, Canvas &c, const Emit &emit) {
  String text = p["text"] | "";
  uint8_t col = c.color(p["color"] | "ffffff");
  int tw = Canvas::width(text), y = (c.h - FONT_H) / 2;
  if (tw <= c.w) {
    c.clear();
    c.text((c.w - tw) / 2, y, text, col);
    return emit(c, 1000);
  }
  // Scroll right to left at ~24 pixels per second; the frame count is capped to keep
  // uploads small, so long texts move in bigger steps.
  int distance = tw + c.w;
  int maxFrames = max(8, (int)(65536 / ((uint32_t)c.w * c.h)));
  int step = max(2, (distance + maxFrames - 1) / maxFrames);
  for (int x = c.w; x > -tw; x -= step) {
    c.clear();
    c.text(x, y, text, col);
    emit(c, step * 1000 / 24);
  }
}
