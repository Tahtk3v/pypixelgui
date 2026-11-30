// Tiny GIF encoder for the standalone display mode.
//
// iPixel displays decode GIFs themselves, so the board only has to produce one.
// Pixels are written as plain LZW literals with a clear code every few pixels:
// no compression dictionary to keep, constant memory, and the files stay small
// enough for a 64x16 panel (~0.7 byte per pixel with a 16-colour palette).

#pragma once
#include <stdint.h>
#include <vector>

class GifWriter {
 public:
  std::vector<uint8_t> out;

  // palette: up to 16 RGB colours; frames use indexes into it.
  void begin(uint16_t w, uint16_t h, const std::vector<uint32_t> &palette, bool loop) {
    w_ = w;
    h_ = h;
    out.clear();
    const char *sig = "GIF89a";
    out.insert(out.end(), sig, sig + 6);
    u16(w);
    u16(h);
    out.push_back(0x80 | (3 << 4) | 3);  // global colour table of 16 entries
    out.push_back(0);                     // background colour
    out.push_back(0);                     // aspect ratio
    for (int i = 0; i < 16; i++) {
      uint32_t c = i < (int)palette.size() ? palette[i] : 0;
      out.push_back((c >> 16) & 255);
      out.push_back((c >> 8) & 255);
      out.push_back(c & 255);
    }
    if (loop) {
      const uint8_t netscape[] = {0x21, 0xFF, 0x0B, 'N', 'E', 'T', 'S', 'C', 'A', 'P', 'E', '2', '.', '0', 0x03, 0x01, 0, 0, 0};
      out.insert(out.end(), netscape, netscape + sizeof(netscape));
    }
  }

  // idx: w*h palette indexes (0-15). delayMs: how long this frame shows.
  void frame(const uint8_t *idx, uint32_t delayMs) {
    uint16_t cs = (delayMs + 5) / 10;
    const uint8_t gce[] = {0x21, 0xF9, 0x04, 0x04, (uint8_t)(cs & 255), (uint8_t)(cs >> 8), 0, 0};
    out.insert(out.end(), gce, gce + sizeof(gce));
    out.push_back(0x2C);
    u16(0);
    u16(0);
    u16(w_);
    u16(h_);
    out.push_back(0);
    out.push_back(MIN_CODE);  // LZW minimum code size

    block_.clear();
    bits_ = 0;
    nbits_ = 0;
    // With 4-bit pixels codes are 5 bits wide. A decoder widens the codes once its
    // table reaches 32 entries; sending a clear code every 13 literals keeps it at 5.
    code(CLEAR);
    int run = 0;
    for (uint32_t i = 0; i < (uint32_t)w_ * h_; i++) {
      if (run == 13) {
        code(CLEAR);
        run = 0;
      }
      code(idx[i] & 15);
      run++;
    }
    code(END);
    if (nbits_ > 0) byte(bits_ & 255);
    flushBlock();
    out.push_back(0);  // end of image data
  }

  void end() { out.push_back(0x3B); }

 private:
  static constexpr uint8_t MIN_CODE = 4;
  static constexpr uint16_t CLEAR = 16, END = 17, WIDTH = 5;
  uint16_t w_ = 0, h_ = 0;
  uint32_t bits_ = 0;
  uint8_t nbits_ = 0;
  std::vector<uint8_t> block_;

  void u16(uint16_t v) {
    out.push_back(v & 255);
    out.push_back(v >> 8);
  }
  void code(uint16_t c) {
    bits_ |= (uint32_t)c << nbits_;
    nbits_ += WIDTH;
    while (nbits_ >= 8) {
      byte(bits_ & 255);
      bits_ >>= 8;
      nbits_ -= 8;
    }
  }
  void byte(uint8_t b) {
    block_.push_back(b);
    if (block_.size() == 255) flushBlock();
  }
  void flushBlock() {
    if (block_.empty()) return;
    out.push_back(block_.size());
    out.insert(out.end(), block_.begin(), block_.end());
    block_.clear();
  }
};
