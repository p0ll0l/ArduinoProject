#include <Arduino.h>
#include <SoftwareSerial.h>
#include "DHT.h"
#include <Wire.h>
#include "RTClib.h"
#include <SPI.h>
#include <SD.h>

SoftwareSerial bluetooth(2, 3);
#define DHTPIN 4
#define DHTTYPE DHT22
DHT dht(DHTPIN, DHTTYPE);

#define LIGHT_PIN A1
#define MQ7_PIN A0
#define SD_CS_PIN 10

bool sdOk = false;
RTC_DS3231 rtc;
bool rtcOk = false;

void setup() {
  Serial.begin(9600);
  bluetooth.begin(9600);
  dht.begin();
  pinMode(DHTPIN, INPUT);
  delay(500);

  Serial.print(F("SD init... "));
  if (SD.begin(SD_CS_PIN)) {
    sdOk = true;
    Serial.println(F("OK"));
    File f = SD.open("log.txt", FILE_WRITE);
    if (f) { f.close(); Serial.println(F("File ready")); }
    else { Serial.println(F("File err")); }
  } else {
    Serial.println(F("SD FAIL"));
  }

  if (rtc.begin()) {
    rtcOk = true;
    if (rtc.lostPower()) {
      Serial.println(F("RTC reset"));
      rtc.adjust(DateTime(F(__DATE__), F(__TIME__)));
    }
  } else {
    Serial.println(F("RTC FAIL"));
  }
  Serial.println(F("Start"));
}

void loop() {
  delay(2000);

  float h = dht.readHumidity();
  float t = dht.readTemperature();

  const bool dhtOk = !isnan(h) && !isnan(t);
  if (!dhtOk) Serial.println(F("DHT ERR"));

  int lightValue = analogRead(LIGHT_PIN);
  int coValue = analogRead(MQ7_PIN);

  char timeStr[20] = "NO_RTC";
  if (rtcOk) {
    DateTime now = rtc.now();
    snprintf(timeStr, sizeof(timeStr), "%04d-%02d-%02d %02d:%02d:%02d",
             now.year(), now.month(), now.day(), now.hour(), now.minute(), now.second());
  }

  // Вывод в Serial
  Serial.print(timeStr);
  Serial.print(F(" T:")); Serial.print(t, 1);
  Serial.print(F(" H:")); Serial.print(h, 1);
  Serial.print(F(" L:")); Serial.print(lightValue);
  Serial.print(F(" CO:")); Serial.println(coValue);

  // Keep the existing Bluetooth error protocol.
  if (dhtOk) {
  // Bluetooth
  bluetooth.print(F("T:")); bluetooth.print(t, 1);
  bluetooth.print(F(";H:")); bluetooth.print(h, 1);
  bluetooth.print(F(";L:")); bluetooth.print(lightValue);
  bluetooth.print(F(";CO:")); bluetooth.print(coValue);
  bluetooth.print(F(";DT:")); bluetooth.println(timeStr);

  } else {
    bluetooth.println(F("ERROR"));
  }

  // SD Card (локальное создание объекта для экономии RAM)
  if (sdOk) {
    File dataFile = SD.open("log.txt", FILE_WRITE);
    if (dataFile) {
      dataFile.print(F("T:")); if (dhtOk) dataFile.print(t, 1); else dataFile.print(F("NA"));
      dataFile.print(F(";H:")); if (dhtOk) dataFile.print(h, 1); else dataFile.print(F("NA"));
      dataFile.print(F(";L:")); dataFile.print(lightValue);
      dataFile.print(F(";CO:")); dataFile.print(coValue);
      dataFile.print(F(";DT:")); dataFile.println(timeStr);
      dataFile.flush();
      if (dataFile.getWriteError()) Serial.println(F("SD WRITE ERR"));
      dataFile.close();
    } else {
      Serial.println(F("SD OPEN ERR"));
    }
  }
}
