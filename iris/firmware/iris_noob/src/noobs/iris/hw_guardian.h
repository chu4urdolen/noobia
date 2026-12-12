#pragma once

// Guardian functions 280-288, from Rose's letter (iris/mcp/iris_tools.json):
// notify her agent (Neo over USB, Nexus over BLE), duty mode, Iris's own phrases, one-call observation, and light
// patterns she invents. Phrases and patterns live on SD under /iris/.

#include <syscalls/noob_native_registry.h>
#include <core/noob_background_service.h>

namespace IrisGuardian {
NativeResult notify(const int32_t *arguments, uint8_t count, const String &text);
NativeResult dutySet(const int32_t *arguments, uint8_t count);
NativeResult dutyGet(const int32_t *arguments, uint8_t count);
NativeResult phraseSet(const int32_t *arguments, uint8_t count, const String &text);
NativeResult phraseGet(const int32_t *arguments, uint8_t count);
NativeResult phraseSay(const int32_t *arguments, uint8_t count);
NativeResult observe(const int32_t *arguments, uint8_t count);
NativeResult patternSet(const int32_t *arguments, uint8_t count, const String &steps);
NativeResult patternPlay(const int32_t *arguments, uint8_t count);
// Sends queued notifications as EVENT lines on every transport and steps a playing light pattern.
NoobBackgroundService &service();
bool begin();
}
