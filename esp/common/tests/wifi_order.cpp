// Host test for WifiOrder: g++ -std=c++17 -I../src wifi_order.cpp && ./a.out
#include "services/wifi_order.h"
#include <cassert>
#include <cstdio>
#include <vector>

int main() {
  // Runs one second at a time and collects every join request.
  auto run = [](WifiOrder &o, uint32_t &t, int seconds, bool linked, int count) {
    std::vector<int> out;
    for (int i = 0; i < seconds; ++i, t += 1000) { const int k = o.step(t, linked, count); if (k >= 0) out.push_back(k); }
    return out;
  };
  using V = std::vector<int>;
  uint32_t t = 0;
  WifiOrder o;
  assert(run(o, t, 60, false, 3).empty());              // not started
  o.start(t);
  assert(run(o, t, 1, false, 3) == V({0}));             // the first network at once
  assert(run(o, t, 30, false, 3) == V({1, 2}));         // then the others, 15 s each
  assert(run(o, t, 33, false, 3).empty());              // the last one's 15 s, then the rest
  assert(run(o, t, 10, false, 3) == V({0}));            // and round again
  assert(run(o, t, 600, true, 3).empty());              // a working link is left alone
  assert(run(o, t, 10, false, 3).empty());              // lost: the SDK reconnects by itself first
  assert(run(o, t, 5, false, 3) == V({0}));             // then from the top
  assert(run(o, t, 2, false, 0).empty());               // no networks saved
  o.stop();
  assert(run(o, t, 100, false, 3).empty());             // WIFI_DISCONNECT is respected
  t = 0xFFFFFFFFu - 5000;                               // millis() wraps after 49 days
  o.start(t);
  assert(run(o, t, 31, false, 3) == V({0, 1, 2}));
  o.start(t);
  run(o, t, 20, false, 3);
  assert(run(o, t, 60, false, 1) == V({0}));            // a shorter list never gives a bad index
  std::puts("wifi_order: OK");
}
