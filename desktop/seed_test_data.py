"""Тестовые показания для локальной PostgreSQL: чтобы разрабатывать экраны без платы.

Запуск (PowerShell), из папки проекта:

    $env:DATABASE_URL = "postgresql://postgres:ПАРОЛЬ@localhost:5432/postgres"
    python desktop\\seed_test_data.py            # создать таблицу и добавить данные
    python desktop\\seed_test_data.py --clear    # удалить только тестовые данные

Скрипт работает только с устройством "test-home". Реальные записи (другие
device_id) он не читает и не удаляет. Повторный запуск без --clear ничего не
дублирует. Определение таблицы должно совпадать с receiver/collect.py.

Что в тестовых данных за последние 24 часа, раз в 10 минут:
  * температура 21..26 °C, влажность 40..60 %, свет днём выше, ночью ниже,
    угарный газ около 300 с коротким всплеском;
  * несколько записей с NA (датчик температуры и влажности не ответил);
  * несколько записей без часов (measured_at пустой, как при NO_RTC);
  * первые 3 часа выгружены с SD-карты позже: received_at у них новее measured_at.
"""

import math
import os
import sys
from datetime import datetime, timedelta, timezone

DEVICE_ID = "test-home"

# Должно совпадать с CREATE_TABLE в receiver/collect.py
CREATE_TABLE = """
CREATE TABLE IF NOT EXISTS arduino_readings (
    device_id text NOT NULL,
    record_id text NOT NULL,
    measured_at timestamp,
    received_at timestamptz NOT NULL DEFAULT now(),
    temperature_c numeric,
    humidity_pct numeric,
    light_raw smallint NOT NULL,
    co_raw smallint NOT NULL,
    payload text NOT NULL,
    PRIMARY KEY (device_id, record_id)
)
"""

INSERT = """
INSERT INTO arduino_readings
    (device_id, record_id, measured_at, received_at,
     temperature_c, humidity_pct, light_raw, co_raw, payload)
VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s)
ON CONFLICT (device_id, record_id) DO NOTHING
"""

STEP_MINUTES = 10
HOURS = 24
ARCHIVE_HOURS = 3


def daily_profile(measured: datetime):
    """Базовые условия в помещении в течение суток, с пиком около 15:00."""
    hour = measured.hour + measured.minute / 60
    daylight = math.sin((hour - 9) / 24 * 2 * math.pi)
    return (round(23.5 + 2.5 * daylight, 1),
            round(50 - 10 * daylight, 1),
            int(max(0, min(1023, 520 + 520 * daylight))))


def generate_rows(now: datetime, *, uploaded_at=None) -> list[tuple]:
    """Строки для INSERT. now: местное время без пояса (datetime.now())."""
    now = now.replace(microsecond=0)
    uploaded_at = uploaded_at or datetime.now(timezone.utc)
    count = HOURS * 60 // STEP_MINUTES
    rows = []
    for index in range(count):
        measured = now - timedelta(minutes=STEP_MINUTES * (count - 1 - index))
        temperature, humidity, light = daily_profile(measured)
        co = 300 + (230 if index in (90, 91, 92) else 0) + (index % 7) * 3

        has_rtc = index % 40 != 17                                 # изредка нет часов
        sensor_failed = index % 53 == 5                            # изредка NA
        if sensor_failed:
            temperature = humidity = None

        age_minutes = STEP_MINUTES * (count - 1 - index)
        if age_minutes > (HOURS - ARCHIVE_HOURS) * 60:
            received = uploaded_at - timedelta(minutes=1)          # накопленные на SD, выгружены только что
        else:
            received = uploaded_at - timedelta(minutes=age_minutes)

        record_id = f"test-{index:04d}"
        stamp = measured.strftime("%Y-%m-%d %H:%M:%S") if has_rtc else "NO_RTC"
        payload = (f"DATA:{record_id};T:{'NA' if temperature is None else temperature};"
                   f"H:{'NA' if humidity is None else humidity};L:{light};CO:{co};DT:{stamp}")
        rows.append((DEVICE_ID, record_id, measured if has_rtc else None, received,
                     temperature, humidity, light, co, payload))
    return rows


def main(argv: list[str]) -> int:
    dsn = os.environ.get("DATABASE_URL")
    if not dsn:
        print("Задайте переменную окружения DATABASE_URL (см. начало этого файла).")
        return 2

    import psycopg

    with psycopg.connect(dsn, autocommit=True, connect_timeout=5) as db:
        if "--clear" in argv:
            db.execute(CREATE_TABLE)
            deleted = db.execute("DELETE FROM arduino_readings WHERE device_id = %s",
                                 (DEVICE_ID,)).rowcount
            print(f"Удалено тестовых записей: {deleted}")
            return 0
        db.execute(CREATE_TABLE)
        rows = generate_rows(datetime.now())
        with db.cursor() as cursor:
            cursor.executemany(INSERT, rows)
        total = db.execute("SELECT count(*) FROM arduino_readings WHERE device_id = %s",
                           (DEVICE_ID,)).fetchone()[0]
        print(f"Готово: тестовых записей для '{DEVICE_ID}' в базе: {total}")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
