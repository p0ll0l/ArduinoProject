# PostgreSQL на ПК

PostgreSQL хранит историю приёмника `receiver/collect.py`. Android и альтернативный приёмник `receiver/arduino_bluetooth.py` используют SQLite. Этот набор миграций не переносит данные между ними. Если очередь microSD должна попасть в PostgreSQL, подключите приёмник на ПК до Android.

## Запуск

Выполняйте из корня репозитория в терминале с Docker Compose.

```bash
read -s POSTGRES_PASSWORD
export POSTGRES_PASSWORD
docker compose up -d --wait db
for migration in db/migrations/*.sql; do
  docker compose exec -T db sh -c 'psql -X -v ON_ERROR_STOP=1 -U "$POSTGRES_USER" -d "$POSTGRES_DB"' < "$migration" || break
done
```

Контейнер слушает на `127.0.0.1`. При занятом порте укажите `POSTGRES_PORT=5433` и используйте этот порт в `DATABASE_URL`. Подставьте имя БД, пользователя и пароль по инструкции [приёмника](../receiver/README.md). При пересоздании контейнера сохранённые данные остаются в томе `postgres_data`. На существующей БД сначала проверьте, что `arduino_readings` соответствует схеме приёмника, и сделайте резервную копию.

## Модель данных

| Объект | Назначение | Ключ |
|---|---|---|
| `arduino_readings` | Полученные измерения и исходные данные для проверки повторов | `(device_id, record_id)` |
| `desktop_settings` | Порт, устройство, пороги и настройки уведомлений на ПК | `profile_name` |
| `relay_command_log` | История отправленных команд реле и ответов на ПК | `event_id` |
| `arduino_readings_hourly`, `arduino_readings_daily` | Сводка для графиков | Устройство и начало интервала |

Связь в модели идёт по логическому идентификатору устройства `device_id`. Обособленной таблицы устройств пока нет: приёмник уже принимает стабильное имя через `--device`. Имя должно оставаться одинаковым после перезапуска, а для разных плат нужны разные имена.

На концептуальной схеме устройство связано со своими измерениями, профилями ПК и записями команд. В PostgreSQL эта связь выражена одинаковым значением `device_id` без внешнего ключа на отдельный справочник. Почасовые и суточные агрегаты вычисляются из измерений и собственных таблиц не имеют.

```mermaid
erDiagram
    DEVICE ||--o{ ARDUINO_READINGS : "передаёт"
    DEVICE ||--o{ DESKTOP_SETTINGS : "использует профили"
    DEVICE ||--o{ RELAY_COMMAND_LOG : "получает команды"
    DEVICE {
        text device_id PK
    }
    ARDUINO_READINGS {
        text device_id PK
        text record_id PK
        timestamp measured_at
        timestamptz received_at
        numeric temperature_c
        numeric humidity_pct
        smallint light_raw
        smallint co_raw
        text payload
    }
    DESKTOP_SETTINGS {
        text profile_name PK
        text device_id
        text serial_port
        numeric temperature_high_c
        numeric humidity_high_pct
        integer connection_timeout_seconds
        boolean notifications_enabled
        timestamptz updated_at
    }
    RELAY_COMMAND_LOG {
        bigint event_id PK
        text device_id
        smallint channel
        integer wire_command_id
        text request_frame
        text response_frame
        text result
        timestamptz requested_at
        timestamptz finished_at
    }
```

`record_id` передаётся в кадре `DATA`. Приёмник подтверждает только сохранённый пакет или повтор с тем же содержимым. `measured_at` хранит местное время DS3231. При `NO_RTC` строка остаётся в журнале, но исключается из графиков по времени измерения. Представления не подставляют время приёма вместо измерения: очередь microSD может прийти гораздо позже. Средние значения пропускают `NA`, а отдельные счётчики показывают количество валидных замеров. Свет и CO остаются в единицах АЦП.

```sql
SELECT bucket_start, sample_count, temperature_avg_c, humidity_avg_pct
FROM arduino_readings_hourly
WHERE device_id = 'nano-1'
ORDER BY bucket_start DESC
LIMIT 48;
```

Журнал команд реле записывает отправку как `pending`. После ответа приложение сохраняет `confirmed` или `rejected`, а при истечении времени ожидания — `timeout`. Параметры активного правила приложение запрашивает у Arduino. Журнал на ПК используется для истории действий. Запись настроек и журнала из интерфейса остаётся задачей интеграции.

## Что проверить перед принятием

- Применить миграции на чистой базе и повторно на копии базы приёмника.
- Записать валидный кадр, повтор с тем же ID, пакет с `NA` и пакет с `NO_RTC`. Проверить ключ, пропуски и графики.
- Пересоздать контейнер без удаления тома и повторить запрос к сохранённой истории.
- Проверить журнал реле на реальном обмене и согласовать сроки хранения с командой.
