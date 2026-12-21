#if defined(ESP32)
#include "services/Esp32WifiService.h"

#include <WiFi.h>
#include <Preferences.h>
#include <services/MonotonicTimeService.h>
#include "services/wifi_order.h"

namespace {
int scanCount = -1;
uint32_t scanTimeMs = 0;
bool gathering = false;
bool scanRunning = false;
uint32_t nextScanAt = 0;
uint32_t scanSequence = 0;
int emitIndex = 0;
Preferences wifiPreferences;

// Saved networks in the order to try them. Slot 0 keeps the old key names
// ("ssid", "password"), so older firmware still finds the first network.
constexpr int MAX_NETWORKS = 8;
struct SavedNetwork { String ssid; String password; };
SavedNetwork saved[MAX_NETWORKS];
int savedCount = 0;
WifiOrder order;

String slotKey(const char *name, int slot) {
  return slot ? String(name) + String(slot) : String(name);
}

void loadNetworks() {
  savedCount = 0;
  for (int slot = 0; slot < MAX_NETWORKS; ++slot) {
    const String ssid = wifiPreferences.getString(slotKey("ssid", slot).c_str(), "");
    if (ssid.isEmpty()) break;
    saved[savedCount++] = {ssid, wifiPreferences.getString(slotKey("password", slot).c_str(), "")};
  }
}

void storeNetworks() {
  for (int slot = 0; slot < MAX_NETWORKS; ++slot) {
    const String ssidKey = slotKey("ssid", slot), passwordKey = slotKey("password", slot);
    if (slot < savedCount) {
      wifiPreferences.putString(ssidKey.c_str(), saved[slot].ssid);
      wifiPreferences.putString(passwordKey.c_str(), saved[slot].password);
    } else if (wifiPreferences.isKey(ssidKey.c_str())) {
      wifiPreferences.remove(ssidKey.c_str());
      wifiPreferences.remove(passwordKey.c_str());
    }
  }
}

int hexNibble(char value) {
  if (value >= 48 && value <= 57) return value - 48;
  if (value >= 65 && value <= 70) return value - 55;
  if (value >= 97 && value <= 102) return value - 87;
  return -1;
}

bool decodeHexText(const String &hex, String &output) {
  if (!hex.length() || (hex.length() & 1)) return false;
  output = "";
  output.reserve(hex.length() / 2);
  for (size_t index = 0; index < hex.length(); index += 2) {
    const int high = hexNibble(hex[index]);
    const int low = hexNibble(hex[index + 1]);
    if (high < 0 || low < 0) return false;
    output += char((high << 4) | low);
  }
  return true;
}

String hexText(const String &text) {
  static const char digits[] = "0123456789ABCDEF";
  String result;
  result.reserve(text.length() * 2);
  for (size_t i = 0; i < text.length(); ++i) {
    const uint8_t value = static_cast<uint8_t>(text[i]);
    result += digits[value >> 4];
    result += digits[value & 0x0f];
  }
  return result;
}

class RssiGatherer : public NoobBackgroundService {
 public:
  bool tick(String &event) override {
    if (!gathering) return false;
    if (scanRunning) {
      const int result = WiFi.scanComplete();
      if (result == WIFI_SCAN_RUNNING) return false;
      scanRunning = false;
      scanCount = result < 0 ? 0 : result;
      emitIndex = 0;
      ++scanSequence;
      if (!scanCount) {
        event = "NRP/1 0 EVENT RSSI scan=" + String(scanSequence) +
                " networks=0";
        nextScanAt = millis() + 1000;
        return true;
      }
    }
    if (emitIndex < scanCount) {
      const int index = emitIndex++;
      event = "NRP/1 0 EVENT RSSI scan=" + String(scanSequence) +
              " index=" + String(index) +
              " rssi=" + String(WiFi.RSSI(index)) +
              " ssid_hex=" + hexText(WiFi.SSID(index)) +
              " channel=" + String(WiFi.channel(index));
      if (emitIndex == scanCount) nextScanAt = millis() + 1000;
      return true;
    }
    if (static_cast<int32_t>(millis() - nextScanAt) >= 0) {
      WiFi.scanDelete();
      WiFi.scanNetworks(true, true);
      scanRunning = true;
    }
    return false;
  }
};

RssiGatherer gatherer;

// Joins the next saved network when it is time. Never during a scan.
void joinStep() {
  if (gathering || scanRunning) return;
  const int index = order.step(millis(), WiFi.status() == WL_CONNECTED, savedCount);
  if (index >= 0 && index < savedCount)
    WiFi.begin(saved[index].ssid.c_str(), saved[index].password.c_str());
}

class NetworkKeeper : public NoobBackgroundService {
 public:
  bool tick(String &) override { joinStep(); return false; }
};

NetworkKeeper keeper;
}

namespace Esp32WifiService {
bool begin(const char *defaultSsid, const char *defaultPassword) {
  WiFi.mode(WIFI_STA);
  WiFi.disconnect(false, false);
  wifiPreferences.begin("noob-wifi", false);
  loadNetworks();
  if (!savedCount && defaultSsid && defaultSsid[0]) {
    saved[savedCount++] = {defaultSsid, defaultPassword ? defaultPassword : ""};
    storeNetworks();
  }
  return true;
}

bool startAutoConnect() {
  if (!savedCount) return false;
  order.start(millis());
  joinStep();
  return true;
}

NativeResult connect(const int32_t *arguments, uint8_t count) {
  if (!savedCount) return {false, 0, "Wi-Fi credentials not set"};
  const uint32_t timeout = count ? constrain(arguments[0], 1000, 30000) : 15000;
  gathering = false;
  if (scanRunning) WiFi.scanDelete();
  scanRunning = false;
  WiFi.disconnect(false, false);
  delay(100);
  order.start(millis());
  const uint32_t started = millis();
  do {
    joinStep();
    delay(50);
  } while (WiFi.status() != WL_CONNECTED && millis() - started < timeout);
  if (WiFi.status() != WL_CONNECTED)
    return {false, int32_t(WiFi.status()), "not connected yet; still trying networks=" + String(savedCount)};
  return {true, WiFi.RSSI(), "ssid_hex=" + hexText(WiFi.SSID()) +
                            " ip=" + WiFi.localIP().toString()};
}

NativeResult disconnect(const int32_t *, uint8_t) {
  order.stop();
  WiFi.disconnect(false, false);
  return {true, 0, "disconnected credentials_preserved=1"};
}

NativeResult status(const int32_t *, uint8_t) {
  const bool linked = WiFi.status() == WL_CONNECTED;
  String detail = "connected=" + String(linked ? 1 : 0) +
                  " configured=" + String(savedCount ? 1 : 0) +
                  (linked ? " ip=" + WiFi.localIP().toString() + " ssid_hex=" + hexText(WiFi.SSID()) : "") +
                  " networks=" + String(savedCount) + " order=";
  for (int index = 0; index < savedCount; ++index)
    detail += (index ? "," : "") + hexText(saved[index].ssid);     // names only, never a password
  return {true, linked ? WiFi.RSSI() : 0, detail};
}

// SSID_HEX PASSWORD_HEX [POSITION]: save a network at POSITION in the order (0 = tried first, the default).
// SSID_HEX - : forget it. A network already saved is moved, not doubled.
NativeResult setCredentials(const String &arguments) {
  static const char usage[] = "usage: SSID_HEX PASSWORD_HEX [POSITION], or SSID_HEX - to forget it";
  String text = arguments;
  text.trim();
  const int first = text.indexOf(32);
  if (first < 1) return {false, 0, usage};
  const int second = text.indexOf(32, first + 1);
  const String secret = text.substring(first + 1, second < 0 ? text.length() : second);
  const String place = second < 0 ? String("0") : text.substring(second + 1);
  const bool forget = secret == "-";
  if (place.length() != 1 || place[0] < 48 || place[0] >= 48 + MAX_NETWORKS || (forget && second >= 0))
    return {false, 0, usage};
  String ssid, password;
  if (!decodeHexText(text.substring(0, first), ssid) || (!forget && !decodeHexText(secret, password)) ||
      ssid.length() > 32 || password.length() > 63)
    return {false, 0, "invalid hex or credential length"};
  int at = 0;
  while (at < savedCount && saved[at].ssid != ssid) ++at;
  const bool known = at < savedCount;
  if (forget && !known) return {false, savedCount, "that network is not saved"};
  if (!known && savedCount >= MAX_NETWORKS) return {false, savedCount, "8 networks are saved: forget one first"};
  if (known) {
    for (int index = at; index + 1 < savedCount; ++index) saved[index] = saved[index + 1];
    saved[--savedCount] = SavedNetwork();
  }
  if (!forget) {
    const int position = min(int(place[0]) - 48, savedCount);
    for (int index = savedCount; index > position; --index) saved[index] = saved[index - 1];
    saved[position] = {ssid, password};
    ++savedCount;
  }
  storeNetworks();
  return {true, savedCount, String(forget ? "forgotten" : "updated") + " ssid_hex=" + hexText(ssid) +
                            " networks=" + String(savedCount)};
}

NativeResult scan(const int32_t *, uint8_t) {
  if (gathering) return {false, 0, "RSSI gathering is active"};
  WiFi.scanDelete();
  scanCount = WiFi.scanNetworks(false, true);
  if (scanCount < 0) return {false, scanCount, "scan failed"};
  scanTimeMs = MonotonicTimeService::milliseconds();
  return {true, scanCount, "networks=" + String(scanCount)};
}

NativeResult rssi(const int32_t *arguments, uint8_t count) {
  if (count > 1) return {false, 0, "usage: [network_index]"};
  if (scanCount < 0) return {false, 0, "run WIFI_SCAN first"};
  const int32_t index = count ? arguments[0] : 0;
  if (index < 0 || index >= scanCount)
    return {false, 0, "network index out of range"};
  NoobRecord record;
  record.add("value", WiFi.RSSI(index));
  // Cached readings retain the acquisition time, not the call time.
  record.add("time_ms", int32_t(scanTimeMs));
  record.add("index", index);
  record.add("channel", WiFi.channel(index));
  return {true, WiFi.RSSI(index),
          "index=" + String(index) + " ssid_hex=" + hexText(WiFi.SSID(index)) +
              " channel=" + String(WiFi.channel(index)) +
              " encryption=" +
              String(static_cast<int>(WiFi.encryptionType(index))), record};
}

NativeResult scanToCsv(fs::FS &storage, const String &path) {
  if (gathering) return {false, 0, "RSSI gathering is active"};
  WiFi.scanDelete();
  scanCount = WiFi.scanNetworks(false, true);
  if (scanCount < 0) return {false, scanCount, "scan failed"};
  scanTimeMs = MonotonicTimeService::milliseconds();
  File output = storage.open(path, FILE_WRITE);
  if (!output) return {false, 0, "cannot create RSSI sample"};
  output.println("index,rssi,channel,encryption,ssid_hex,bssid");
  for (int index = 0; index < scanCount; ++index) {
    output.printf("%d,%d,%d,%d,%s,%s\n", index, WiFi.RSSI(index),
                  WiFi.channel(index), int(WiFi.encryptionType(index)),
                  hexText(WiFi.SSID(index)).c_str(),
                  WiFi.BSSIDstr(index).c_str());
  }
  output.close();
  return {true, scanCount,
          "networks=" + String(scanCount) + " path=" + path};
}

NativeResult rssiOn(const int32_t *, uint8_t) {
  if (gathering) return {true, 1, "already_on interval_ms=1000"};
  WiFi.scanDelete();
  scanCount = -1;
  emitIndex = 0;
  nextScanAt = millis();
  scanRunning = false;
  gathering = true;
  return {true, 1, "on interval_ms=1000"};
}

NativeResult rssiOff(const int32_t *, uint8_t) {
  gathering = false;
  if (scanRunning) WiFi.scanDelete();
  scanRunning = false;
  scanCount = -1;
  emitIndex = 0;
  return {true, 0, "off"};
}

NoobBackgroundService &rssiService() { return gatherer; }
NoobBackgroundService &networkKeeper() { return keeper; }
}

#endif  // ESP32
