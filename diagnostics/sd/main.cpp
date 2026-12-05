#include <Arduino.h>
#include <SPI.h>
#include <SD.h>

void testCard(uint8_t speed) {
  Sd2Card card;
  SdVolume volume;
  SdFile root;
  Serial.print(F("SPI speed index: ")); Serial.println(speed);
  if (!card.init(speed, 10)) {
    Serial.print(F("CARD INIT FAIL code=0x")); Serial.print(card.errorCode(), HEX);
    Serial.print(F(" data=0x")); Serial.println(card.errorData(), HEX);
    return;
  }
  Serial.print(F("CARD OK type=")); Serial.println(card.type());
  Serial.print(F("Size MiB=")); Serial.println(card.cardSize() / 2048);
  if (!volume.init(&card)) { Serial.println(F("FAT INIT FAIL")); return; }
  Serial.print(F("FAT")); Serial.println(volume.fatType());
  if (!root.openRoot(&volume)) { Serial.println(F("ROOT OPEN FAIL")); return; }
  char name[] = "SDT000.TMP";
  SdFile file;
  bool created = false;
  for (unsigned int i = 0; i < 1000; ++i) {
    name[3] = '0' + i / 100; name[4] = '0' + i / 10 % 10; name[5] = '0' + i % 10;
    SdFile existing;
    if (existing.open(&root, name, O_READ)) { existing.close(); continue; }
    created = file.open(&root, name, O_CREAT | O_EXCL | O_WRITE);
    break;
  }
  if (!created) { Serial.println(F("TEST FILE CREATE FAIL")); root.close(); return; }
  const char payload[] = "Arduino SD write/read test 0123456789\n";
  bool ok = file.write(reinterpret_cast<const uint8_t*>(payload), sizeof(payload)-1) == sizeof(payload)-1;
  if (!file.close()) ok = false;
  if (file.open(&root, name, O_READ)) {
    for (unsigned int i = 0; i < sizeof(payload)-1; ++i) if (file.read() != payload[i]) ok = false;
    if (file.read() != -1) ok = false;
    if (!file.close()) ok = false;
  } else ok = false;
  Serial.println(ok ? F("WRITE/READ PASS") : F("WRITE/READ FAIL"));
  Serial.println(SdFile::remove(&root, name) ? F("TEST FILE REMOVED") : F("TEST FILE REMOVE FAIL"));
  root.close();
}

void setup() {
  Serial.begin(9600);
  delay(2000);
  Serial.println(F("SD DIAGNOSTIC CS=10 MOSI=11 MISO=12 SCK=13"));
  testCard(SPI_HALF_SPEED);
  delay(1000);
  testCard(SPI_QUARTER_SPEED);
  Serial.println(F("DIAGNOSTIC DONE"));
}
void loop() {}
