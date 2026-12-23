#include <Arduino.h>
#include <DHT.h>

DHT sensor(4, DHT22);
uint16_t attempts = 0;
uint16_t failures = 0;

void setup() {
  Serial.begin(9600);
  sensor.begin();
  delay(2500);
  Serial.println(F("DHT22 TEST PIN=D4 INTERVAL=2500ms"));
}

void loop() {
  const float humidity = sensor.readHumidity();
  const float temperature = sensor.readTemperature();
  ++attempts;
  Serial.print(F("READ=")); Serial.print(attempts);
  if (isnan(humidity) || isnan(temperature)) {
    ++failures;
    Serial.print(F(" FAIL"));
  } else {
    Serial.print(F(" OK T=")); Serial.print(temperature, 1);
    Serial.print(F("C H=")); Serial.print(humidity, 1);
    Serial.print(F("%"));
  }
  Serial.print(F(" FAILURES=")); Serial.println(failures);
  delay(2500);
}
