#include <Arduino.h>
#include <stdio.h>
#include <string.h>
#include <M5Cardputer.h>
#include <Preferences.h>

#define APP_NAME "7941W Badge Cloner"
#define APP_VERSION "0.1.0"

// 7941W wiring on the Cardputer ADV Grove port (HY2.0-4P):
//   7941W TX -> GPIO2 (yellow, through a level shifter / divider)
//   7941W RX -> GPIO1 (white)
#define R7941_RX 2
#define R7941_TX 1
#define R7941_BAUD 115200

#define HDR0 0xAB
#define HDR1 0xBA
#define RHDR0 0xCD
#define RHDR1 0xDC
#define CMD_READ_ID 0x15
#define CMD_WRITE_T5577 0x16
#define RET_OK 0x81
#define RET_FAIL 0x80

#define MAX_SAVED 16

Preferences prefs;
uint8_t currentId[5] = {0};
bool haveId = false;
uint8_t lib[MAX_SAVED * 5] = {0};
uint8_t libCount = 0;
uint8_t libCursor = 0;
const char* statusMsg = "ready";

void send7941(uint8_t cmd, const uint8_t* data, uint8_t len) {
  uint8_t frame[6 + len];
  frame[0] = HDR0;
  frame[1] = HDR1;
  frame[2] = 0x00;  // address
  frame[3] = cmd;
  frame[4] = len;
  for (uint8_t i = 0; i < len; i++) frame[5 + i] = data[i];
  uint8_t x = 0;
  for (uint8_t i = 2; i < 5 + len; i++) x ^= frame[i];
  frame[5 + len] = x;
  Serial1.write(frame, 6 + len);
}

bool readFrame(uint8_t* cmd, uint8_t* len, uint8_t* data, uint32_t timeoutMs) {
  uint32_t start = millis();
  uint8_t buf[64];
  uint8_t idx = 0;
  while (millis() - start < timeoutMs) {
    while (Serial1.available()) {
      uint8_t c = Serial1.read();
      if (idx == 0 && c != RHDR0) continue;
      buf[idx++] = c;
      if (idx == 2 && (buf[0] != RHDR0 || buf[1] != RHDR1)) { idx = 0; continue; }
      if (idx >= 5) {
        uint8_t l = buf[4];
        if (idx >= 6 + l) {
          uint8_t x = 0;
          for (uint8_t i = 2; i < 5 + l; i++) x ^= buf[i];
          if (x != buf[5 + l]) { idx = 0; continue; }
          *cmd = buf[3];
          *len = l;
          for (uint8_t i = 0; i < l; i++) data[i] = buf[5 + i];
          return true;
        }
      }
      if (idx >= sizeof(buf)) idx = 0;
    }
  }
  return false;
}

bool readId() {
  send7941(CMD_READ_ID, nullptr, 0);
  uint8_t cmd = 0, len = 0, data[32] = {0};
  if (!readFrame(&cmd, &len, data, 1500)) { statusMsg = "no answer"; return false; }
  if (cmd != RET_OK || len != 5) { statusMsg = "no card / fail"; return false; }
  memcpy(currentId, data, 5);
  haveId = true;
  prefs.putBytes("cur", currentId, 5);
  statusMsg = "read OK";
  return true;
}

bool writeT5577() {
  if (!haveId) { statusMsg = "no ID"; return false; }
  send7941(CMD_WRITE_T5577, currentId, 5);
  uint8_t cmd = 0, len = 0, data[32] = {0};
  if (!readFrame(&cmd, &len, data, 2500)) { statusMsg = "no answer"; return false; }
  if (cmd != RET_OK) { statusMsg = "write fail"; return false; }
  statusMsg = "write OK";
  return true;
}

void loadAll() {
  size_t n = prefs.getBytesLength("cur");
  if (n == 5) { prefs.getBytes("cur", currentId, 5); haveId = true; }
  n = prefs.getBytesLength("lib");
  if (n > 0 && n <= sizeof(lib)) {
    libCount = n / 5;
    prefs.getBytes("lib", lib, n);
  }
}

void saveCurrent() {
  if (!haveId) { statusMsg = "no ID"; return; }
  for (uint8_t i = 0; i < libCount; i++)
    if (memcmp(&lib[i * 5], currentId, 5) == 0) { statusMsg = "already saved"; return; }
  if (libCount >= MAX_SAVED) { statusMsg = "lib full"; return; }
  memcpy(&lib[libCount * 5], currentId, 5);
  libCount++;
  prefs.putBytes("lib", lib, libCount * 5);
  statusMsg = "saved";
}

void loadNext() {
  if (libCount == 0) { statusMsg = "lib empty"; return; }
  memcpy(currentId, &lib[libCursor * 5], 5);
  haveId = true;
  prefs.putBytes("cur", currentId, 5);
  libCursor = (libCursor + 1) % libCount;
  statusMsg = "loaded";
}

void clearCurrent() {
  haveId = false;
  memset(currentId, 0, 5);
  prefs.remove("cur");
  statusMsg = "cleared";
}

void drawScreen() {
  M5Cardputer.Display.fillScreen(TFT_BLACK);
  M5Cardputer.Display.setRotation(0);
  M5Cardputer.Display.setTextColor(TFT_WHITE, TFT_BLACK);

  M5Cardputer.Display.setTextSize(1);
  M5Cardputer.Display.setCursor(2, 2);
  M5Cardputer.Display.print(APP_NAME " v" APP_VERSION);

  M5Cardputer.Display.setTextSize(2);
  M5Cardputer.Display.setCursor(2, 28);
  M5Cardputer.Display.print("ID: ");
  if (haveId) {
    char b[24];
    snprintf(b, sizeof(b), "%02X %02X %02X %02X %02X",
             currentId[0], currentId[1], currentId[2], currentId[3], currentId[4]);
    M5Cardputer.Display.print(b);
  } else {
    M5Cardputer.Display.print("-- none --");
  }

  M5Cardputer.Display.setTextSize(1);
  M5Cardputer.Display.setTextColor(TFT_WHITE, TFT_BLACK);
  M5Cardputer.Display.setCursor(2, 64);
  char sb[24];
  snprintf(sb, sizeof(sb), "Saved: %d/%d", libCount, MAX_SAVED);
  M5Cardputer.Display.print(sb);

  M5Cardputer.Display.setTextColor(TFT_GREEN, TFT_BLACK);
  M5Cardputer.Display.setCursor(2, 84);
  M5Cardputer.Display.print(statusMsg);

  M5Cardputer.Display.setTextColor(TFT_YELLOW, TFT_BLACK);
  M5Cardputer.Display.setCursor(2, 112);
  M5Cardputer.Display.print("R read  W write  S save  L next  C clear");
}

void setup() {
  auto cfg = M5.config();
  M5Cardputer.begin(cfg, true);
  Serial.begin(115200);
  M5Cardputer.Display.setRotation(0);
  M5Cardputer.Display.setBrightness(180);

  Serial1.begin(R7941_BAUD, SERIAL_8N1, R7941_RX, R7941_TX);

  prefs.begin("cloner", false);
  loadAll();
  drawScreen();
}

void loop() {
  M5Cardputer.update();
  if (M5Cardputer.Keyboard.isChange() && M5Cardputer.Keyboard.isPressed()) {
    auto& k = M5Cardputer.Keyboard.keysState();
    char c = 0;
    if (!k.word.empty()) {
      c = k.word[0];
      if (c >= 'A' && c <= 'Z') c += 32;
    }
    if (c == 'r') { readId(); drawScreen(); }
    else if (c == 'w') { writeT5577(); drawScreen(); }
    else if (c == 's') { saveCurrent(); drawScreen(); }
    else if (c == 'l') { loadNext(); drawScreen(); }
    else if (c == 'c' || k.del) { clearCurrent(); drawScreen(); }
  }
}