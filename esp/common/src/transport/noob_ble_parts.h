// How a reply crosses a GATT link: a value holds at most 512 bytes, so a longer reply goes out whole in
// consecutive parts (Principle 11) and ends with a newline. PART bytes or more without that newline are an
// unfinished reply (the link was lost on the way), never to be taken for a whole one. Short replies are unchanged.
#pragma once

#include <stddef.h>
#include <stdint.h>

namespace BleParts {
constexpr size_t PART = 500;

// write(bytes, length) -> false when the link refused it; nothing more is sent after that.
template <typename Write>
bool send(const char *text, size_t length, Write write) {
  for (size_t sent = 0; sent < length; sent += PART) {
    const size_t part = length - sent < PART ? length - sent : PART;
    if (!write(reinterpret_cast<const uint8_t *>(text) + sent, part)) return false;
  }
  if (length < PART) return true;
  const uint8_t end = '\n';
  return write(&end, 1);
}
}  // namespace BleParts
