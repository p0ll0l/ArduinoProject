#include <Arduino.h>
#include <RTClib.h>

RTC_DS3231 rtc;
bool available = false;
char input[16];
uint8_t length = 0;

void setup() {
  Serial.begin(9600);
  available = rtc.begin();
  Serial.println(available ? F("RTC SET READY") : F("RTC FAIL"));
}

void loop() {
  while (Serial.available()) {
    const char c = Serial.read();
    if (c == '\n') {
      input[length] = '\0';
      if (available && length == 11 && input[0] == 'T') {
        bool valid = true;
        for (uint8_t i = 1; i < length; ++i)
          if (input[i] < '0' || input[i] > '9') valid = false;
        if (valid) {
          rtc.adjust(DateTime(strtoul(input + 1, nullptr, 10)));
          char timestamp[] = "YYYY-MM-DD hh:mm:ss";
          DateTime now = rtc.now();
          Serial.print(F("RTC SET "));
          Serial.println(now.toString(timestamp));
        }
      }
      length = 0;
    } else if (c != '\r') {
      if (length < sizeof(input) - 1) input[length++] = c;
    }
  }
}
