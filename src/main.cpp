#include <Arduino.h>
#include <SoftwareSerial.h>
#include "DHT.h"

// Настройки Bluetooth-модуля (RX, TX)
// Напоминание: RX Arduino идет к TX блютуза, TX Arduino — к RX блютуза
SoftwareSerial bluetooth(2, 3); 

// Настройки датчика температуры и влажности DHT22
#define DHTPIN 4         // Вывод DATA датчика подключен к пину D4
#define DHTTYPE DHT22    // Тип датчика — DHT22 (AM2302)
DHT dht(DHTPIN, DHTTYPE);

// Настройки датчика света
#define LIGHT_PIN A1     // Сигнальный провод датчика света подключен к пину A1

// Настройки датчика угарного газа MQ-7
#define MQ7_PIN A0       // Вывод AOUT модуля MQ-7 подключен к пину A0

void setup() {
  // Запуск аппаратного Serial для отладки по USB-кабелю
  Serial.begin(9600);
  
  // Запуск программного Serial для передачи данных по Bluetooth
  bluetooth.begin(9600); 
  
  // Инициализация датчика DHT22
  dht.begin();
  
  // Включаем встроенный внутренний резистор Arduino на пине D4.
  // Это заменяет внешний резистор, так как мы выяснили, что он отходил.
  pinMode(DHTPIN, INPUT_PULLUP);
  
  Serial.println("Система успешно запущена. Ожидание данных...");
}

void loop() {
  // Обязательная пауза в 2 секунды (DHT22 не умеет отдавать данные чаще)
  delay(2000);

  // Считывание температуры и влажности
  float h = dht.readHumidity();
  float t = dht.readTemperature();

  // Считывание данных датчика света (значение от 0 до 1023)
  int lightValue = analogRead(LIGHT_PIN);

  // Считывание данных MQ-7 (значение от 0 до 1023, чем больше — тем больше CO)
  int coValue = analogRead(MQ7_PIN);

  // Проверка: если датчик вернул пустые значения (Not a Number)
  if (isnan(h) || isnan(t)) {
    Serial.println("Ошибка: Не удалось считать данные с датчика DHT22!");
    // Остальные датчики всё равно выводим, чтобы их можно было проверить
    Serial.print("Light: "); Serial.print(lightValue);
    Serial.print(" | CO: "); Serial.println(coValue);
    bluetooth.println("ERROR"); // Отправляем маркер ошибки в Python
    return;
  }

  // Дублируем читаемые данные в Монитор порта компьютера (для тестов по кабелю)
  Serial.print("T: "); Serial.print(t, 1);
  Serial.print("C | H: "); Serial.print(h, 1);
  Serial.print("% | Light: "); Serial.print(lightValue);
  Serial.print(" | CO: "); Serial.println(coValue);

  // Отправка строго отформатированной строки по Bluetooth
  // Пример отправляемой строки: T:24.5;H:45.2;L:620;CO:310
  bluetooth.print("T:");
  bluetooth.print(t, 1); // Выводим с одним знаком после запятой
  bluetooth.print(";H:");
  bluetooth.print(h, 1);
  bluetooth.print(";L:");
  bluetooth.print(lightValue);
  bluetooth.print(";CO:");
  bluetooth.println(coValue); // В конце строки отправляется символ переноса \n
}
