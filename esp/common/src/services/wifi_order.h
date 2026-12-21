#pragma once
#include <stdint.h>

// Which saved network to try now. Pure logic (no Arduino), tested on the host.
// Networks are tried in their saved order, each for TRY_MS; after a whole round
// without success the radio rests for REST_MS, so BLE keeps its air time.
// A working link is never dropped to look for a better one. When a link is
// lost, the SDK's own reconnect gets LOST_MS first, then the round starts at
// the top again.
class WifiOrder {
 public:
  static constexpr uint32_t TRY_MS = 15000;
  static constexpr uint32_t REST_MS = 20000;
  static constexpr uint32_t LOST_MS = 10000;

  void start(uint32_t now) { active_ = true; begun_ = false; linked_ = false; next_ = 0; at_ = now; }
  void stop() { active_ = false; }
  bool active() const { return active_; }

  // Returns the index of the network to join now, or -1 when there is nothing to do.
  int step(uint32_t now, bool linked, int count) {
    if (!active_ || count <= 0) return -1;
    if (linked) { linked_ = true; return -1; }
    if (linked_) {                       // the link has just gone
      linked_ = false;
      begun_ = true;
      next_ = 0;
      at_ = now + LOST_MS;
      return -1;
    }
    if (static_cast<int32_t>(now - at_) < 0) return -1;
    if (next_ >= count) {                // the round is over (also when the list got shorter)
      next_ = 0;
      if (begun_) { begun_ = false; at_ = now + REST_MS; return -1; }
    }
    begun_ = true;
    at_ = now + TRY_MS;
    return next_++;
  }

 private:
  bool active_ = false, begun_ = false, linked_ = false;
  int next_ = 0;
  uint32_t at_ = 0;
};
