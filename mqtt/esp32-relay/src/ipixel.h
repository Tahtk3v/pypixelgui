// iPixel Color packets, as built by pypixelcolor (commands/*.py and send_image.py).

#pragma once
#include <stdint.h>
#include <vector>

namespace ipixel {

static const char *WRITE_UUID = "0000fa02-0000-1000-8000-00805f9b34fb";
static const char *NOTIFY_UUID = "0000fa03-0000-1000-8000-00805f9b34fb";
static const size_t CHUNK = 244;          // bytes per Bluetooth write
static const size_t WINDOW = 12 * 1024;   // file bytes per acknowledged window

inline std::vector<uint8_t> brightness(uint8_t level) { return {5, 0, 4, 0x80, (uint8_t)(level > 100 ? 100 : level)}; }
inline std::vector<uint8_t> power(bool on) { return {5, 0, 7, 1, (uint8_t)(on ? 1 : 0)}; }
inline std::vector<uint8_t> showSlot(uint8_t n) { return {7, 0, 8, 0x80, 1, 0, n}; }
// The display's own clock. weekday: 1 = Monday.
inline std::vector<uint8_t> clockMode(uint8_t style, bool h24, bool showDate, uint8_t year2, uint8_t month,
                                      uint8_t day, uint8_t weekday) {
  return {11, 0, 6, 1, (uint8_t)(style > 8 ? 1 : style), (uint8_t)h24, (uint8_t)showDate, year2, month, day, weekday};
}
// Also sets the display's clock.
inline std::vector<uint8_t> deviceInfo(uint8_t h, uint8_t m, uint8_t s) { return {8, 0, 1, 0x80, h, m, s, 0}; }

inline uint32_t crc32(const uint8_t *data, size_t len) {
  uint32_t crc = 0xFFFFFFFF;
  for (size_t i = 0; i < len; i++) {
    crc ^= data[i];
    for (int k = 0; k < 8; k++) crc = (crc >> 1) ^ (0xEDB88320 & (0 - (crc & 1)));
  }
  return ~crc;
}

// The windows that upload a GIF (shown at once; slot 0 = don't save to a slot).
inline std::vector<std::vector<uint8_t>> gifWindows(const std::vector<uint8_t> &gif, uint8_t slot = 0) {
  std::vector<std::vector<uint8_t>> out;
  uint32_t size = gif.size(), crc = crc32(gif.data(), gif.size());
  for (size_t pos = 0, n = 0; pos < size; pos += WINDOW, n++) {
    size_t len = std::min(WINDOW, (size_t)size - pos);
    std::vector<uint8_t> frame = {0x03, 0x00, (uint8_t)(n == 0 ? 0x00 : 0x02)};
    for (int i = 0; i < 4; i++) frame.push_back((size >> (8 * i)) & 255);
    for (int i = 0; i < 4; i++) frame.push_back((crc >> (8 * i)) & 255);
    frame.push_back(0x02);
    frame.push_back(slot);
    frame.insert(frame.end(), gif.begin() + pos, gif.begin() + pos + len);
    uint16_t prefix = frame.size() + 2;
    std::vector<uint8_t> msg = {(uint8_t)(prefix & 255), (uint8_t)(prefix >> 8)};
    msg.insert(msg.end(), frame.begin(), frame.end());
    out.push_back(msg);
  }
  return out;
}

}  // namespace ipixel
