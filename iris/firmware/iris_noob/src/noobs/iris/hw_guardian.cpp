#include "hw_guardian.h"
#include "iris_config.h"
#include "hw_neo_bridge.h"
#include <services/Esp32RgbLedService.h>
#include <services/Esp32UltrasonicService.h>
#include <services/Esp32Dht11Service.h>
#include <services/Esp32AdcService.h>
#if IRIS_ENABLE_MIC
#include <services/Esp32I2sMicService.h>
#endif
#if IRIS_ENABLE_WIFI
#include <WiFi.h>
#endif
#if IRIS_ENABLE_SD
#include <services/Esp32SdMmcService.h>
#endif

namespace {
constexpr uint8_t NOTIFY_QUEUE = 4;
constexpr uint8_t PHRASE_SLOTS = 32;
constexpr uint8_t PATTERN_SLOTS = 16;
constexpr uint8_t PATTERN_STEPS = 32;
constexpr size_t PHRASE_MAX = 120;

String queue[NOTIFY_QUEUE];
uint8_t queueHead = 0, queueCount = 0;
uint32_t dropped = 0;

int32_t dutyMode = 0;  // 0 play/explore, 1 patrol, 2 alert
uint32_t dutySinceMs = 0;

struct Step { uint8_t r, g, b; uint16_t ms; };
Step steps[PATTERN_STEPS];
uint8_t stepCount = 0, stepIndex = 0;
int32_t repeatsLeft = 0;  // -1 = until stopped
bool playing = false;
uint32_t stepStartedMs = 0;

// One printable line: notifications travel as single NRP/1 EVENT lines.
String clean(const String &text, size_t maxLength) {
  String out;
  for (size_t i = 0; i < text.length() && out.length() < maxLength; ++i) {
    const char c = text[i];
    out += (c >= 0x20 && c <= 0x7e) ? c : ' ';
  }
  out.trim();
  return out;
}

bool enqueue(const String &line) {
  if (queueCount == NOTIFY_QUEUE) { ++dropped; return false; }
  queue[(queueHead + queueCount) % NOTIFY_QUEUE] = line;
  ++queueCount;
  return true;
}

#if IRIS_ENABLE_SD
String slotPath(const char *dir, int32_t slot) {
  char path[40];
  snprintf(path, sizeof(path), "/iris/%s/%02ld.txt", dir, long(slot));
  return String(path);
}

bool writeFile(const char *dir, int32_t slot, const String &text) {
  fs::FS &fs = Esp32SdMmcService::fs();
  if (!fs.exists("/iris")) fs.mkdir("/iris");
  const String folder = String("/iris/") + dir;
  if (!fs.exists(folder)) fs.mkdir(folder);
  File file = fs.open(slotPath(dir, slot), FILE_WRITE);
  if (!file) return false;
  const size_t written = file.print(text);
  file.close();
  return written == text.length();
}

String readFile(const char *dir, int32_t slot) {
  File file = Esp32SdMmcService::fs().open(slotPath(dir, slot), FILE_READ);
  if (!file) return String();
  String text = file.readString();
  file.close();
  return text;
}
#endif

// Parse "R,G,B,ms;R,G,B,ms;..." into steps; false on any malformed step.
bool parsePattern(const String &text, Step *out, uint8_t &count) {
  count = 0;
  int start = 0;
  while (start < int(text.length())) {
    int end = text.indexOf(';', start);
    if (end < 0) end = text.length();
    if (end > start) {
      if (count == PATTERN_STEPS) return false;
      long v[4];
      if (sscanf(text.substring(start, end).c_str(), "%ld,%ld,%ld,%ld", &v[0], &v[1], &v[2], &v[3]) != 4) return false;
      for (int i = 0; i < 3; ++i) if (v[i] < 0 || v[i] > 255) return false;
      if (v[3] < 20 || v[3] > 60000) return false;
      out[count++] = {uint8_t(v[0]), uint8_t(v[1]), uint8_t(v[2]), uint16_t(v[3])};
    }
    start = end + 1;
  }
  return count > 0;
}

void showStep() {
  const int32_t rgb[3] = {steps[stepIndex].r, steps[stepIndex].g, steps[stepIndex].b};
  Esp32RgbLedService::set(rgb, 3);
  stepStartedMs = millis();
}

class GuardianService : public NoobBackgroundService {
 public:
  bool tick(String &event) override {
    if (playing && millis() - stepStartedMs >= steps[stepIndex].ms) {
      if (++stepIndex >= stepCount) {
        stepIndex = 0;
        if (repeatsLeft > 0 && --repeatsLeft == 0) {
          playing = false;
          const int32_t off[3] = {0, 0, 0};
          Esp32RgbLedService::set(off, 3);
        }
      }
      if (playing) showStep();
    }
    if (!queueCount) return false;
    event = queue[queueHead];
    queue[queueHead] = String();
    queueHead = (queueHead + 1) % NOTIFY_QUEUE;
    --queueCount;
    return true;
  }
};
GuardianService guardianService;
}  // namespace

namespace IrisGuardian {

bool begin() {
#if IRIS_ENABLE_SD
  const String saved = readFile("duty", 0);
  if (saved.length()) {
    const long mode = saved.toInt();
    if (mode >= 0 && mode <= 2) dutyMode = mode;
  }
#endif
  dutySinceMs = millis();
  return true;
}

NoobBackgroundService &service() { return guardianService; }

NativeResult notify(const int32_t *args, uint8_t count, const String &text) {
  if (count != 1 || args[0] < 1 || args[0] > 7) return {false, 0, "usage: priority(1..7), text"};
  const String body = clean(text, 200);
  if (body.isEmpty()) return {false, 0, "text is empty"};
  if (!enqueue("NRP/1 0 EVENT NOTIFY priority=" + String(args[0]) + " duty=" + String(dutyMode) + " text=" + body))
    return {false, int32_t(dropped), "notify queue full; try again shortly"};
  return {true, int32_t(queueCount), "queued"};
}

NativeResult dutySet(const int32_t *args, uint8_t count) {
  if (count != 1 || args[0] < 0 || args[0] > 2) return {false, 0, "usage: mode(0=play 1=patrol 2=alert)"};
  dutyMode = args[0];
  dutySinceMs = millis();
#if IRIS_ENABLE_SD
  const bool saved = writeFile("duty", 0, String(dutyMode));
#else
  const bool saved = false;
#endif
  enqueue("NRP/1 0 EVENT DUTY_MODE mode=" + String(dutyMode));
  return {true, dutyMode, saved ? "set and saved" : "set (not saved: no SD)"};
}

NativeResult dutyGet(const int32_t *, uint8_t count) {
  if (count) return {false, 0, "usage: no arguments"};
  return {true, dutyMode, "since_s=" + String((millis() - dutySinceMs) / 1000)};
}

NativeResult phraseSet(const int32_t *args, uint8_t count, const String &text) {
  if (count != 1 || args[0] < 0 || args[0] >= PHRASE_SLOTS) return {false, 0, "usage: slot(0..31), sentence"};
  const String phrase = clean(text, PHRASE_MAX);
#if IRIS_ENABLE_SD
  if (phrase.isEmpty()) {
    Esp32SdMmcService::fs().remove(slotPath("phrases", args[0]));
    return {true, args[0], "cleared"};
  }
  if (!writeFile("phrases", args[0], phrase)) return {false, 0, "SD write failed"};
  return {true, args[0], "saved"};
#else
  return {false, 0, "phrases need SD"};
#endif
}

NativeResult phraseGet(const int32_t *args, uint8_t count) {
  if (count != 1 || args[0] < -1 || args[0] >= PHRASE_SLOTS) return {false, 0, "usage: slot(0..31) or -1 for the list"};
#if IRIS_ENABLE_SD
  if (args[0] == -1) {
    int32_t mask = 0;
    String used;
    for (int32_t slot = 0; slot < PHRASE_SLOTS; ++slot)
      if (Esp32SdMmcService::fs().exists(slotPath("phrases", slot))) {
        mask |= int32_t(1u << slot);
        used += (used.length() ? "," : "") + String(slot);
      }
    return {true, mask, "used=" + used};
  }
  const String phrase = readFile("phrases", args[0]);
  if (phrase.isEmpty()) return {false, 0, "slot empty"};
  return {true, args[0], phrase};
#else
  return {false, 0, "phrases need SD"};
#endif
}

NativeResult phraseSay(const int32_t *args, uint8_t count) {
  if (count < 1 || count > 2 || args[0] < 0 || args[0] >= PHRASE_SLOTS || (count == 2 && (args[1] < 1 || args[1] > 3)))
    return {false, 0, "usage: slot(0..31) [where 1=Nexus 2=OLED 3=both]"};
  const int32_t where = count == 2 ? args[1] : 3;
#if IRIS_ENABLE_SD
  const String phrase = readFile("phrases", args[0]);
#else
  const String phrase;
#endif
  if (phrase.isEmpty()) return {false, 0, "slot empty"};
  bool ok = true;
  String detail;
  if (where & 1) {
    const bool queued = enqueue("NRP/1 0 EVENT PHRASE slot=" + String(args[0]) + " text=" + phrase);
    ok &= queued;
    detail += queued ? "nexus=queued" : "nexus=queue_full";
  }
  if (where & 2) {
    const NativeResult shown = IrisNeoBridge::oledText(nullptr, 0, phrase);
    ok &= shown.ok;
    detail += String(detail.length() ? " " : "") + (shown.ok ? "oled=shown" : "oled=" + shown.detail);
  }
  return {ok, args[0], detail};
}

NativeResult observe(const int32_t *, uint8_t count) {
  if (count) return {false, 0, "usage: no arguments"};
  NoobRecord record;
  String detail = "uptime_s=" + String(millis() / 1000) + " duty=" + String(dutyMode);
  const NativeResult distance = Esp32UltrasonicService::measure(nullptr, 0);
  detail += distance.ok ? " distance_mm=" + String(distance.value) : " distance_mm=none";
  const int32_t lightArgs[] = {0, 8};
  const NativeResult light = Esp32AdcService::read(lightArgs, 2);
  detail += light.ok ? " light=" + String(light.value) : " light=none";
  int32_t temperature = 0, humidity = 0;
  const NativeResult climate = Esp32Dht11Service::sample(temperature, humidity);
  detail += climate.ok ? " temp_c10=" + String(temperature) + " humidity10=" + String(humidity) : " climate=none";
#if IRIS_ENABLE_MIC
  const NativeResult mic = Esp32I2sMicService::level(nullptr, 0);
  detail += mic.ok ? " mic=" + String(mic.value) : " mic=none";
#endif
#if IRIS_ENABLE_WIFI
  detail += WiFi.status() == WL_CONNECTED ? " wifi_rssi=" + String(WiFi.RSSI()) : " wifi=disconnected";
#endif
  return {true, distance.ok ? distance.value : -1, detail};
}

NativeResult patternSet(const int32_t *args, uint8_t count, const String &text) {
  if (count != 1 || args[0] < 0 || args[0] >= PATTERN_SLOTS) return {false, 0, "usage: slot(0..15), R,G,B,ms;..."};
  Step parsed[PATTERN_STEPS];
  uint8_t parsedCount = 0;
  if (!parsePattern(text, parsed, parsedCount)) return {false, 0, "steps: R,G,B,ms; up to 32; RGB 0..255, ms 20..60000"};
#if IRIS_ENABLE_SD
  if (!writeFile("patterns", args[0], text)) return {false, 0, "SD write failed"};
  return {true, parsedCount, "saved"};
#else
  return {false, 0, "patterns need SD"};
#endif
}

NativeResult patternPlay(const int32_t *args, uint8_t count) {
  if (count < 1 || count > 2 || args[0] < -1 || args[0] >= PATTERN_SLOTS || (count == 2 && (args[1] < 0 || args[1] > 100)))
    return {false, 0, "usage: slot(0..15, -1 stops) [repeats 0=until stopped]"};
  if (args[0] == -1) {
    playing = false;
    const int32_t off[3] = {0, 0, 0};
    Esp32RgbLedService::set(off, 3);
    return {true, 0, "stopped"};
  }
#if IRIS_ENABLE_SD
  const String text = readFile("patterns", args[0]);
#else
  const String text;
#endif
  if (text.isEmpty()) return {false, 0, "slot empty"};
  if (!parsePattern(text, steps, stepCount)) return {false, 0, "stored pattern is malformed"};
  const int32_t repeats = count == 2 ? args[1] : 1;
  repeatsLeft = repeats == 0 ? -1 : repeats;
  stepIndex = 0;
  playing = true;
  showStep();
  return {true, stepCount, "playing"};
}

}  // namespace IrisGuardian
