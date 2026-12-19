
# Тестовая среда Arduino

## Назначение

Изолированная PostgreSQL используется для проверки приёма,
сохранения и повторной доставки телеметрии Arduino.

## Конфигурация

| Параметр | Значение |
|---|---|
| СУБД | PostgreSQL 16 |
| Имя БД | arduino_test_db |
| Пользователь | test_user |
| Порт компьютера | 55432 |
| Контейнер | arduino-postgres-test |
| Docker volume | arduino_test_data |

## Эталонные данные

При первом создании базы добавляются четыре записи:

- 1-1 — обычные показания;
- 1-2 — повторный обычный замер;
- 1-3 — отсутствуют показания DHT и RTC;
- 1-4 — отрицательная температура и крайние значения аналоговых датчиков.

## Строка подключения

postgresql://test_user:test_password@localhost:55432/arduino_test_db

## Запуск

docker compose -f receiver/tests/docker-compose.test.yml up -d

## Остановка

docker compose -f receiver/tests/docker-compose.test.yml down

## Проверка состояния

docker compose -f receiver/tests/docker-compose.test.yml ps

## Ограничения

База предназначена только для тестирования.
Рабочая база проекта не используется.

SQL-файл инициализации выполняется PostgreSQL
только при первом создании пустого Docker volume.
