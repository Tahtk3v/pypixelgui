// A small paletted drawing surface with Unifont 8x16 text, for the standalone mode.

#pragma once
#include <Arduino.h>
#include <vector>

#include "font.h"

class Canvas {
 public:
  uint16_t w, h;
  std::vector<uint8_t> px;          // palette indexes
  std::vector<uint32_t> palette{0};  // index 0 = black

  Canvas(uint16_t w_, uint16_t h_) : w(w_), h(h_), px((size_t)w_ * h_, 0) {}

  void clear() { std::fill(px.begin(), px.end(), 0); }

  // Palette index for a colour ("ffaa33" or "#ffaa33"); at most 16 colours, after
  // that the closest one is reused.
  uint8_t color(const String &hex) {
    String s = hex.startsWith("#") ? hex.substring(1) : hex;
    uint32_t rgb = s.length() == 6 ? strtoul(s.c_str(), nullptr, 16) : 0xFFFFFF;
    for (size_t i = 0; i < palette.size(); i++)
      if (palette[i] == rgb) return i;
    if (palette.size() < 16) {
      palette.push_back(rgb);
      return palette.size() - 1;
    }
    uint8_t best = 1;
    long bestD = LONG_MAX;
    for (size_t i = 1; i < palette.size(); i++) {
      long dr = (long)((palette[i] >> 16) & 255) - ((rgb >> 16) & 255);
      long dg = (long)((palette[i] >> 8) & 255) - ((rgb >> 8) & 255);
      long db = (long)(palette[i] & 255) - (rgb & 255);
      long d = dr * dr + dg * dg + db * db;
      if (d < bestD) bestD = d, best = i;
    }
    return best;
  }

  void fillRect(int x, int y, int rw, int rh, uint8_t col) {
    for (int yy = max(0, y); yy < min((int)h, y + rh); yy++)
      for (int xx = max(0, x); xx < min((int)w, x + rw); xx++) px[(size_t)yy * w + xx] = col;
  }

  void fillCircle(int cx, int cy, int r, uint8_t col) {
    for (int yy = -r; yy <= r; yy++)
      for (int xx = -r; xx <= r; xx++)
        if (xx * xx + yy * yy <= r * r + r / 2) set(cx + xx, cy + yy, col);
  }

  void set(int x, int y, uint8_t col) {
    if (x >= 0 && y >= 0 && x < w && y < h) px[(size_t)y * w + x] = col;
  }

  // Text cut to at most maxWidth pixels (whole characters).
  static String fit(const String &text, int maxWidth) {
    std::vector<uint32_t> cps = codepoints(text);
    if ((int)cps.size() * FONT_W <= maxWidth) return text;
    String out;
    int n = max(0, maxWidth / FONT_W);
    const char *s = text.c_str();
    int count = 0;
    while (*s && count < n) {  // copy n UTF-8 characters
      uint8_t c = *s;
      int len = c >= 0xF0 ? 4 : c >= 0xE0 ? 3 : c >= 0xC0 ? 2 : 1;
      for (int i = 0; i < len && *s; i++) out += *s++;
      count++;
    }
    return out;
  }

  static std::vector<uint32_t> codepoints(const String &text) {
    std::vector<uint32_t> out;
    const uint8_t *s = (const uint8_t *)text.c_str();
    while (*s) {
      uint32_t c = *s++;
      int extra = c >= 0xF0 ? 3 : c >= 0xE0 ? 2 : c >= 0xC0 ? 1 : 0;
      if (extra) c &= (0x3F >> extra);
      while (extra-- > 0 && (*s & 0xC0) == 0x80) c = (c << 6) | (*s++ & 0x3F);
      out.push_back(c);
    }
    return out;
  }

  static int width(const String &text) { return codepoints(text).size() * FONT_W; }

  // Draws text with its top-left corner at x,y (may be partly off-canvas). Returns the width.
  int text(int x, int y, const String &text, uint8_t col) {
    int x0 = x;
    for (uint32_t cp : codepoints(text)) {
      const uint8_t *g = FONT[fontIndex(cp)];
      for (int row = 0; row < FONT_H; row++) {
        int py = y + row;
        if (py < 0 || py >= h) continue;
        for (int bit = 0; bit < 8; bit++) {
          int pxx = x + bit;
          if (pxx >= 0 && pxx < w && (g[row] & (0x80 >> bit))) px[(size_t)py * w + pxx] = col;
        }
      }
      x += FONT_W;
    }
    return x - x0;
  }
};
