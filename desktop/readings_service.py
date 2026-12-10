"""Сервисный слой показаний: текущие значения и история за период из PostgreSQL.

Источник данных это таблица arduino_readings, которую заполняет
receiver/collect.py. Модуль ничего не знает про окна: экраны (карточки
показаний, графики, индикатор связи) берут данные отсюда.

Время записи. У каждой записи есть два времени:
  * measured_at: время часов DS3231 на плате, местное, без часового пояса.
    Пусто, если часы не работали (в пакете DT:NO_RTC);
  * received_at: когда запись принял компьютер. Для накопленных на SD-карте
    записей это момент выгрузки, а не момент измерения.
Для «когда это было» берётся measured_at, а если его нет, received_at (в поле
time, признак источника в time_from_rtc). Для «когда пришёл последний пакет»,
то есть для индикатора связи, берётся received_at (last_received_at).

Время часов платы хранится как местное, поэтому границы периода тоже задаются
местным временем без часового пояса (datetime.now()). Если часовой пояс
сервера БД отличается от пояса часов платы, передайте timezone, например
"Europe/Moscow": запись без часов будет приведена именно к нему.

Ожидается соединение psycopg 3 (psycopg.connect(DATABASE_URL, autocommit=True)):
нужен только метод execute(sql, params) с результатом, у которого есть
fetchone() и fetchall().
"""

from __future__ import annotations

import math
from dataclasses import dataclass
from datetime import datetime

# Время события: часы платы, а если их нет, время приёма в часовом поясе сессии.
_EVENT_TIME = "COALESCE(measured_at, received_at::timestamp)"
_COLUMNS = (
    "device_id, record_id, " + _EVENT_TIME + " AS event_time, "
    "measured_at IS NOT NULL AS has_rtc, received_at, "
    "temperature_c, humidity_pct, light_raw, co_raw"
)

DEFAULT_HISTORY_LIMIT = 50_000


@dataclass(frozen=True)
class Reading:
    device_id: str
    record_id: str
    time: datetime              # когда измерено (местное время без пояса)
    time_from_rtc: bool         # False: часов не было, время взято из received_at
    received_at: datetime       # когда принял компьютер (с часовым поясом)
    temperature: float | None   # None, если датчик отказал (NA)
    humidity: float | None
    light: int                  # отсчёты АЦП 0..1023
    co: int                     # MQ-7, отсчёты АЦП 0..1023

    def as_sensors(self) -> dict:
        """Показания в виде, который понимают rules_engine и notifications.

        Ключа "motion" нет: у платы нет датчика движения.
        """
        return {
            "temperature": self.temperature,
            "humidity": self.humidity,
            "light": self.light,
            "co": self.co,
        }


@dataclass(frozen=True)
class Point:
    """Точка графика: одно показание или среднее по нескольким."""

    time: datetime
    temperature: float | None
    humidity: float | None
    light: float
    co: float
    count: int = 1


def _to_reading(row) -> Reading:
    (device_id, record_id, event_time, has_rtc, received_at,
     temperature, humidity, light, co) = row
    return Reading(
        device_id=device_id,
        record_id=record_id,
        time=event_time,
        time_from_rtc=bool(has_rtc),
        received_at=received_at,
        temperature=None if temperature is None else float(temperature),
        humidity=None if humidity is None else float(humidity),
        light=int(light),
        co=int(co),
    )


class ReadingsService:
    def __init__(self, db, timezone: str | None = None):
        self._db = db
        if timezone:
            # SET TIME ZONE не принимает параметры, set_config принимает.
            db.execute("SELECT set_config('TimeZone', %s, false)", (timezone,))

    def devices(self) -> list[str]:
        """Имена плат, от которых есть записи."""
        rows = self._db.execute(
            "SELECT DISTINCT device_id FROM arduino_readings ORDER BY device_id"
        ).fetchall()
        return [row[0] for row in rows]

    def latest(self, device_id: str) -> Reading | None:
        """Самое свежее по времени измерения показание или None, если записей нет."""
        row = self._db.execute(
            f"SELECT {_COLUMNS} FROM arduino_readings WHERE device_id = %s "
            f"ORDER BY {_EVENT_TIME} DESC, received_at DESC LIMIT 1",
            (_check_device(device_id),),
        ).fetchone()
        return None if row is None else _to_reading(row)

    def last_received_at(self, device_id: str) -> datetime | None:
        """Когда компьютер принял последнюю запись (для индикатора связи)."""
        row = self._db.execute(
            "SELECT max(received_at) FROM arduino_readings WHERE device_id = %s",
            (_check_device(device_id),),
        ).fetchone()
        return None if row is None else row[0]

    def history(self, device_id: str, start: datetime, end: datetime,
                limit: int = DEFAULT_HISTORY_LIMIT) -> list[Reading]:
        """Показания за период [start, end) по возрастанию времени.

        start и end местное время без часового пояса. Если записей больше
        limit, остаются самые свежие (период лучше сузить или прорядить
        результат через downsample).
        """
        if start.tzinfo is not None or end.tzinfo is not None:
            raise ValueError("границы периода задаются местным временем без часового пояса")
        if start >= end:
            raise ValueError("начало периода должно быть раньше конца")
        if not 1 <= limit <= 1_000_000:
            raise ValueError("limit должен быть от 1 до 1000000")
        rows = self._db.execute(
            f"SELECT {_COLUMNS} FROM arduino_readings WHERE device_id = %s "
            f"AND {_EVENT_TIME} >= %s AND {_EVENT_TIME} < %s "
            f"ORDER BY {_EVENT_TIME} DESC, received_at DESC LIMIT %s",
            (_check_device(device_id), start, end, limit),
        ).fetchall()
        return [_to_reading(row) for row in reversed(rows)]


def _check_device(device_id: str) -> str:
    if not isinstance(device_id, str) or not device_id:
        raise ValueError("нужно имя устройства")
    return device_id


def _mean(values: list[float | None]) -> float | None:
    present = [value for value in values if value is not None]
    return math.fsum(present) / len(present) if present else None


def downsample(readings: list[Reading], max_points: int) -> list[Point]:
    """Прорядить ряд для графика: не больше max_points точек.

    Соседние показания объединяются группами, внутри группы значения
    усредняются (пропущенные NA не учитываются). Время точки это время первого
    показания группы. Усреднение сглаживает короткие всплески, поэтому уведомления
    и правила нужно считать по исходным показаниям, а не по точкам графика.
    """
    if max_points < 1:
        raise ValueError("max_points должен быть не меньше 1")
    step = max(1, math.ceil(len(readings) / max_points))
    points = []
    for index in range(0, len(readings), step):
        group = readings[index:index + step]
        points.append(Point(
            time=group[0].time,
            temperature=_mean([r.temperature for r in group]),
            humidity=_mean([r.humidity for r in group]),
            light=_mean([r.light for r in group]),
            co=_mean([r.co for r in group]),
            count=len(group),
        ))
    return points
