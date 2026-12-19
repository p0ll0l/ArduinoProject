#include <Arduino.h>
#include <DHT.h>
#include <EEPROM.h>
#include <RTClib.h>
#include <SoftwareSerial.h>
#include <Wire.h>
#include "Outbox.h"
#include "Relays.h"

namespace {
constexpr uint8_t dhtPin = 5;
constexpr uint8_t lightPin = A1;
constexpr uint8_t mq7Pin = A0;
constexpr uint8_t sdChipSelect = 10;
constexpr uint8_t rtcAddress = 0x68;
constexpr uint8_t rtcStatusOffset = 0x0F;
constexpr uint8_t rtcOscillatorStop = 0x80;
constexpr uint32_t sampleInterval = 10000;
constexpr uint32_t ackTimeout = 1600;
constexpr uint32_t readyTimeout = 3500;
constexpr uint32_t readyIdleDelay = 100;
constexpr uint32_t controlIdleTimeout = 500;
constexpr uint32_t replayStartDelay = 4000;  // Let an automatic receiver send READY first.
constexpr uint32_t replayGap = 120;
const char readyCommand[] PROGMEM = "READY";

SoftwareSerial bluetooth(2, 3);
DHT dht(dhtPin, DHT11);
Outbox outbox(sdChipSelect);
Relays relays;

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

struct Sample {
  float temperature;
  float humidity;
  int light;
  int co;
  DateTime time;
  bool timeValid;
};

uint8_t fromBcd(uint8_t value) {
  const uint8_t tens = value >> 4;
  const uint8_t units = value & 0x0F;
  return tens < 10 && units < 10 ? tens * 10 + units : 0xFF;
}

bool readRtcTime(DateTime& time) {
  Wire.clearWireTimeoutFlag();
  Wire.beginTransmission(rtcAddress);
  Wire.write(static_cast<uint8_t>(0));
  if (Wire.endTransmission(false) != 0) return false;
  constexpr uint8_t registerCount = rtcStatusOffset + 1;
  if (Wire.requestFrom(rtcAddress, registerCount) != registerCount ||
      Wire.getWireTimeoutFlag()) return false;

  uint8_t registers[registerCount];
  for (uint8_t& value : registers) value = static_cast<uint8_t>(Wire.read());
  if (registers[rtcStatusOffset] & rtcOscillatorStop) return false;

  const uint8_t rawHour = registers[2];
  uint8_t hour = fromBcd(rawHour & 0x3F);
  if (rawHour & 0x40) {
    hour = fromBcd(rawHour & 0x1F);
    if (hour < 1 || hour > 12) return false;
    hour = hour % 12 + ((rawHour & 0x20) ? 12 : 0);
  }
  const uint8_t year = fromBcd(registers[6]);
  if (year > 99 || (registers[5] & 0x80)) return false;
  time = DateTime(2000U + year, fromBcd(registers[5] & 0x1F),
                  fromBcd(registers[4] & 0x3F), hour,
                  fromBcd(registers[1] & 0x7F), fromBcd(registers[0] & 0x7F));
  return time.isValid();
}

Sample readSample() {
  Sample sample{dht.readTemperature(), dht.readHumidity(),
                analogRead(lightPin), analogRead(mq7Pin), DateTime(), false};
  sample.timeValid = readRtcTime(sample.time);
  const int humidity = sample.humidity >= 0 && sample.humidity <= 100
      ? static_cast<int>(sample.humidity * 10 + 0.5f) : -1;
  const int minute = sample.timeValid ? sample.time.hour() * 60 + sample.time.minute() : -1;
  relays.observe(humidity, sample.light, minute, millis());
  return sample;
}

bool takeSample(char (&record)[Outbox::lineSize], const Sample& sample) {
  char temperature[12];
  char humidity[12];
  formatReading(temperature, sample.temperature);
  formatReading(humidity, sample.humidity);
  char timestamp[20] = "NO_RTC";
  if (sample.timeValid) {
    strcpy_P(timestamp, PSTR("YYYY-MM-DD hh:mm:ss"));
    sample.time.toString(timestamp);
  }
  const int length = snprintf_P(record, sizeof(record),
      PSTR("%lu-%lu;T:%s;H:%s;L:%d;CO:%d;DT:%s"),
      static_cast<unsigned long>(bootNumber), static_cast<unsigned long>(++sampleNumber),
      temperature, humidity,
      sample.light, sample.co, timestamp);
  if (length <= 0 || length >= static_cast<int>(sizeof(record))) return false;
  Serial.println(record);
  if (!ready) writeBluetoothRecord(record);
  return true;
}

void handleControl() {
  if (strncmp_P(control, PSTR("RC:"), 3) == 0) {
    relays.receive(control);
  } else if (strcmp_P(control, readyCommand) == 0) {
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
    relays.cancelRequest();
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
  relays.begin();
  Serial.begin(9600);
  bluetooth.begin(9600);
  bootNumber = nextBootNumber();
  dht.begin();
  pinMode(dhtPin, INPUT);
  Wire.begin();
  Wire.setWireTimeout(25000, true);
  DateTime startupTime;
  if (!readRtcTime(startupTime)) Serial.println(F("RTC UNAVAILABLE"));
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
  relays.update(now);
  if (flight != Flight::none || controlLength != 0) return;
  relays.reply(bluetooth);
  if (!ready && haveLive && outbox.append(live, now)) haveLive = false;
  if (now - lastSample >= sampleInterval) {
    lastSample = now;
    const Sample sample = readSample();
    if (!haveLive) {
      haveLive = takeSample(live, sample);
    } else if (!ready) {
      char broadcastOnly[Outbox::lineSize];
      if (takeSample(broadcastOnly, sample)) Serial.println(F("SAMPLE NOT SAVED: PREVIOUS STILL IN RAM"));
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
