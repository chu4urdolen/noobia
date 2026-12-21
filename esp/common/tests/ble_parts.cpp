// Host test: g++ -std=c++17 -Wall -Wextra -Iesp/common/src esp/common/tests/ble_parts.cpp && ./a.out
#include <cassert>
#include <cstdio>
#include <string>

#include "transport/noob_ble_parts.h"

int main() {
  for (size_t length : {0u, 1u, 499u, 500u, 501u, 1000u, 4321u}) {
    const std::string reply(length, 'x');
    std::string got;
    size_t writes = 0;
    assert(BleParts::send(reply.data(), length, [&](const uint8_t *bytes, size_t n) {
      assert(n > 0 && n <= 512);
      ++writes;
      got.append(reinterpret_cast<const char *>(bytes), n);
      return true;
    }));
    assert(got == (length < 500 ? reply : reply + "\n"));

    for (size_t fail = 1; fail <= writes; ++fail) {      // the link is lost at any write
      std::string part;
      size_t n_write = 0;
      assert(!BleParts::send(reply.data(), length, [&](const uint8_t *bytes, size_t n) {
        if (++n_write >= fail) return false;
        part.append(reinterpret_cast<const char *>(bytes), n);
        return true;
      }));
      assert(n_write == fail);                           // nothing after the refused one
      assert(part.empty() || (part.size() >= 500 && part.back() != '\n'));
    }
  }
  puts("ble_parts: OK");
}
