"""Проверка сервисного слоя показаний на настоящей PostgreSQL.

Запуск (PowerShell), из папки проекта:

    $env:DATABASE_URL = "postgresql://USER:PASSWORD@localhost:5432/DBNAME"
    python desktop\\check_readings.py

Нужен пакет psycopg (pip install "psycopg[binary]", он же в receiver/requirements.txt).
Скрипт только читает из базы и ничего в ней не меняет. Если в таблице нет записей,
это тоже нормальный результат: выведется «нет записей».
"""

import os
import sys
from datetime import datetime, timedelta


def main() -> int:
    dsn = os.environ.get("DATABASE_URL")
    if not dsn:
        print("Задайте переменную окружения DATABASE_URL (см. начало этого файла).")
        return 2

    import psycopg
    from readings_service import ReadingsService, downsample

    with psycopg.connect(dsn, autocommit=True, connect_timeout=5) as db:
        service = ReadingsService(db)
        devices = service.devices()
        print("Устройства:", devices or "нет записей")
        for device in devices:
            print(f"\n== {device} ==")
            latest = service.latest(device)
            print("Последнее показание:", latest)
            print("Принято компьютером:", service.last_received_at(device))
            end = datetime.now()
            rows = service.history(device, end - timedelta(hours=24), end)
            points = downsample(rows, 200)
            print(f"За 24 часа: {len(rows)} записей, на график {len(points)} точек")
            if rows:
                print("Первая:", rows[0].time, " последняя:", rows[-1].time)
    print("\nГотово: запросы выполнились без ошибок.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
