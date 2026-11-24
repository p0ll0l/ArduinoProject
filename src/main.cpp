#include <Arduino.h>
#include <DHT.h>
#include <EEPROM.h>
#include <RTClib.h>
#include <SoftwareSerial.h>
#include <Wire.h>
#include "Outbox.h"

namespace {
constexpr uint8_t dhtPin = 5;
constexpr uint8_t lightPin = A1;
constexpr uint8_t mq7Pin = A0;
constexpr uint8_t sdChipSelect = 10;
constexpr uint32_t sampleInterval = 10000;
constexpr uint32_t ackTimeout = 1600;
constexpr uint32_t readyTimeout = 3500;
constexpr uint32_t readyIdleDelay = 100;
constexpr uint32_t controlIdleTimeout = 5000;
constexpr uint32_t replayStartDelay = 4000;  // Let an automatic receiver send READY first.
constexpr uint32_t replayGap = 120;
const char readyCommand[] PROGMEM = "READY";

SoftwareSerial bluetooth(2, 3);
DHT dht(dhtPin, DHT11);
RTC_DS3231 rtc;
Outbox outbox(sdChipSelect);
bool rtcOk = false;

enum class Flight : uint8_t { none, live, queued };
Flight flight = Flight::none;
enum class ReplayStage : uint8_t { idle, waiting, sending };
ReplayStage replayStage = ReplayStage::idle;
uint32_t nextReplayAt = 0;
bool ready = false;
bool haveLive = false;
uint32_t readyAt = 0;
uint32_t sentAt = 0;
uint32_t lastSample = 0;
uint32_t lastControlByteAt = 0;
uint32_t bootNumber = 0;
uint32_t sampleNumber = 0;

char live[Outbox::lineSize];
char expectedId[23];  // Two 32-bit decimal numbers separated by a dash.
char control[40];     // Room for ACKs and JDY-31 connection status lines.
uint8_t controlLength = 0;
bool discardControl = false;

struct BootSlot {
  uint32_t number;
  uint32_t inverse;
  uint8_t committed;
};

bool validBoot(const BootSlot& slot) {
  return slot.committed == 0xA5 && slot.number == ~slot.inverse;
}

uint32_t nextBootNumber() {
  BootSlot first, second;
  EEPROM.get(0, first);
  EEPROM.get(sizeof(BootSlot), second);
  const bool useSecond = validBoot(second) &&
                         (!validBoot(first) || second.number > first.number);
  const BootSlot& current = useSecond ? second : first;
  const int target = useSecond ? 0 : sizeof(BootSlot);
  const uint32_t number = validBoot(current) ? current.number + 1 : 1;
  const uint32_t inverse = ~number;
  constexpr int marker = offsetof(BootSlot, committed);
  EEPROM.update(target + marker, 0);
  EEPROM.put(target, number);
  EEPROM.put(target + sizeof(number), inverse);
  EEPROM.update(target + marker, 0xA5);
  return number;
}

void formatReading(char* buffer, float value) {
  if (isnan(value)) {
    strcpy_P(buffer, PSTR("NA"));
  } else {
    dtostrf(value, 0, 1, buffer);
  }
}

void writeBluetoothRecord(const char* record) {
  bluetooth.print(F("DATA:"));
  bluetooth.println(record);
}

bool takeSample(char (&record)[Outbox::lineSize]) {
  char temperature[12];
  char humidity[12];
  formatReading(temperature, dht.readTemperature());
  formatReading(humidity, dht.readHumidity());
  char timestamp[20] = "NO_RTC";
  if (rtcOk) {
    DateTime now = rtc.now();
    if (now.isValid()) {
      strcpy_P(timestamp, PSTR("YYYY-MM-DD hh:mm:ss"));
      now.toString(timestamp);
    }
  }
  const int length = snprintf_P(record, sizeof(record),
      PSTR("%lu-%lu;T:%s;H:%s;L:%d;CO:%d;DT:%s"),
      static_cast<unsigned long>(bootNumber), static_cast<unsigned long>(++sampleNumber),
      temperature, humidity,
      analogRead(lightPin), analogRead(mq7Pin), timestamp);
  if (length <= 0 || length >= static_cast<int>(sizeof(record))) return false;
  Serial.println(record);
  if (!ready) writeBluetoothRecord(record);
  return true;
}

void handleControl() {
  if (strcmp_P(control, readyCommand) == 0) {
    if (!ready) Serial.println(F("BT READY"));
    ready = true;
    replayStage = ReplayStage::idle;
    readyAt = millis();
  } else if (flight != Flight::none &&
             strncmp_P(control, PSTR("ACK:"), 4) == 0 &&
             strcmp(control + 4, expectedId) == 0) {
    if (flight == Flight::live) {
      haveLive = false;
    } else {
      outbox.acknowledge();
    }
    flight = Flight::none;
    readyAt = millis();
  }
}

bool handleLinkStatus() {
  if (strcmp_P(control, PSTR("CONNECTED")) == 0 ||
      strcmp_P(control, PSTR("+CONNECTED")) == 0 ||
      strncmp_P(control, PSTR("+CONNECTING<<"), sizeof("+CONNECTING<<") - 1) == 0) {
    flight = Flight::none;
    ready = false;
    replayStage = ReplayStage::waiting;
    nextReplayAt = millis() + replayStartDelay;
    Serial.println(F("BT CONNECTED"));
    return true;
  }
  if (strcmp_P(control, PSTR("+DISC:SUCCESS")) == 0 ||
      strcmp_P(control, PSTR("+DISC=SUCCESS")) == 0 ||
      strcmp_P(control, PSTR("+DISCONNECTED")) == 0 ||
      strcmp_P(control, PSTR("DISCONNECTED")) == 0) {
    flight = Flight::none;
    ready = false;
    replayStage = ReplayStage::idle;
    Serial.println(F("BT DISCONNECTED"));
    return true;
  }
  return false;
}

void readControl() {
  while (bluetooth.available()) {
    const char c = bluetooth.read();
    lastControlByteAt = millis();
    if (c == '\r') continue;
    if (c == '\n') {
      control[controlLength] = '\0';
      if (!discardControl && !handleLinkStatus()) handleControl();
      controlLength = 0;
      discardControl = false;
    } else if (controlLength < sizeof(control) - 1) {
      control[controlLength++] = c;
    } else {
      discardControl = true;
    }
  }
  if (controlLength == 0) return;
  const uint32_t quietFor = millis() - lastControlByteAt;
  if (!discardControl && quietFor >= readyIdleDelay) {
    control[controlLength] = '\0';
    if (handleLinkStatus()) {
      controlLength = 0;
      return;
    }
    if (strcmp_P(control, readyCommand) == 0) {
      handleControl();
      controlLength = 0;
      return;
    }
  }
  if (quietFor >= controlIdleTimeout) {
    controlLength = 0;
    discardControl = false;
  }
}

void replayArchive(uint32_t now) {
  if (replayStage == ReplayStage::idle || static_cast<int32_t>(now - nextReplayAt) < 0) return;
  if (replayStage == ReplayStage::waiting) {
    if (!outbox.beginReplay(now)) {
      bluetooth.println(F("SD ERROR"));
      replayStage = ReplayStage::idle;
      return;
    }
    replayStage = ReplayStage::sending;
    bluetooth.println(F("SD BEGIN"));
    nextReplayAt = millis() + replayGap;
    return;
  }
  char record[Outbox::lineSize];
  switch (outbox.nextReplay(record)) {
    case Outbox::Replay::record:
      writeBluetoothRecord(record);
      break;
    case Outbox::Replay::pending:
      break;
    case Outbox::Replay::done:
      bluetooth.println(F("SD END"));
      replayStage = ReplayStage::idle;
      break;
    case Outbox::Replay::error:
      bluetooth.println(F("SD ERROR"));
      replayStage = ReplayStage::idle;
      break;
  }
  nextReplayAt = millis() + replayGap;
}

void sendRecord(const char* record, Flight kind, uint32_t now) {
  const char* separator = strchr(record, ';');
  if (!separator || separator == record || separator - record >= static_cast<ptrdiff_t>(sizeof(expectedId))) {
    Serial.println(F("INVALID SD RECORD"));
    ready = false;
    return;
  }
  const size_t idLength = separator - record;
  memcpy(expectedId, record, idLength);
  expectedId[idLength] = '\0';
  flight = kind;
  sentAt = now;
  writeBluetoothRecord(record);
}
}  // namespace

void setup() {
  Serial.begin(9600);
  bluetooth.begin(9600);
  bootNumber = nextBootNumber();
  dht.begin();
  pinMode(dhtPin, INPUT);
  rtcOk = rtc.begin();
  if (!rtcOk) {
    Serial.println(F("RTC FAIL"));
  } else if (rtc.lostPower()) {
    rtcOk = false;
    Serial.println(F("RTC UNSET"));
  }
  outbox.mount(millis());
  lastSample = millis();
}

void loop() {
  readControl();
  const uint32_t now = millis();
  if (flight != Flight::none && now - sentAt >= ackTimeout) {
    flight = Flight::none;
    ready = false;
    Serial.println(F("BT ACK TIMEOUT"));
  }
  if (ready && now - readyAt >= readyTimeout) {
    ready = false;
    Serial.println(F("BT OFFLINE"));
  }
  if (flight != Flight::none) return;
  if (!ready && haveLive && outbox.append(live, now)) haveLive = false;
  if (now - lastSample >= sampleInterval) {
    lastSample = now;
    if (!haveLive) {
      haveLive = takeSample(live);
    } else if (!ready) {
      char broadcastOnly[Outbox::lineSize];
      if (takeSample(broadcastOnly)) Serial.println(F("SAMPLE NOT SAVED: PREVIOUS STILL IN RAM"));
    } else {
      Serial.println(F("SAMPLE SKIPPED: PREVIOUS STILL IN RAM"));
    }
  }
  if (!ready) {
    if (haveLive && outbox.append(live, now)) haveLive = false;
    replayArchive(millis());
    return;
  }
  if (haveLive) {
    sendRecord(live, Flight::live, millis());
  } else {
    char queued[Outbox::lineSize];
    if (outbox.next(queued, now)) sendRecord(queued, Flight::queued, millis());
  }
}
