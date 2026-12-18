"""Источники показаний для интерфейса: PostgreSQL, SQLite-приёмник или демо-данные.

Все источники отдают одно и то же (Reading из readings_service) и имеют одни методы:
    devices()  select(name)  latest()  last_received_at()  history(start, end, limit)
open_source() сам выбирает доступный: PostgreSQL (если задан адрес), затем SQLite-база
приёмника, затем демонстрационные данные. Что не удалось, возвращается в problems.
"""

from __future__ import annotations

import random
import sqlite3
from collections import deque
from contextlib import closing
from dataclasses import dataclass, field
from datetime import datetime, timedelta, timezone
from pathlib import Path

from readings_service import DEFAULT_HISTORY_LIMIT, Reading, ReadingsService

DEFAULT_SQLITE = Path(__file__).resolve().parent.parent / "receiver" / "arduino_readings.sqlite3"
RECENT_ROWS = 200


def _parse_utc(text: str) -> datetime:
    text = text.strip()
    if text.endswith("Z"):
        text = text[:-1] + "+00:00"
    moment = datetime.fromisoformat(text)
    return moment if moment.tzinfo else moment.replace(tzinfo=timezone.utc)


class SqliteSource:
    """База приёмника receiver/arduino_bluetooth.py (одна плата, таблица readings)."""

    _COLUMNS = ("record_id, measured_at, temperature_c, humidity_pct, light_raw, co_raw, "
                "received_at_utc")

    def __init__(self, path, device_name: str = "Arduino (SQLite)"):
        self.path = Path(path)
        self.device_name = device_name

    def _query(self, sql: str, params=()):
        uri = self.path.resolve().as_uri() + "?mode=ro"
        with closing(sqlite3.connect(uri, uri=True, timeout=0.5)) as db:
            return db.execute(sql, params).fetchall()

    def _reading(self, row) -> Reading:
        record_id, measured_at, temperature, humidity, light, co, received = row
        received_at = _parse_utc(received)
        if measured_at:
            when, from_rtc = datetime.fromisoformat(measured_at), True
        else:
            when, from_rtc = received_at.astimezone().replace(tzinfo=None), False
        return Reading(self.device_name, record_id, when, from_rtc, received_at,
                       None if temperature is None else float(temperature),
                       None if humidity is None else float(humidity), int(light), int(co))

    def devices(self) -> list[str]:
        return [self.device_name]

    def select(self, name: str) -> None:
        pass

    def latest(self) -> Reading | None:
        rows = self._query(f"SELECT {self._COLUMNS} FROM readings ORDER BY rowid DESC LIMIT ?",
                           (RECENT_ROWS,))
        readings = [self._reading(row) for row in rows]
        return max(readings, key=lambda r: r.time, default=None)

    def last_received_at(self) -> datetime | None:
        rows = self._query("SELECT received_at_utc FROM readings ORDER BY rowid DESC LIMIT ?",
                           (RECENT_ROWS,))
        return max((_parse_utc(row[0]) for row in rows), default=None)

    def history(self, start: datetime, end: datetime, limit: int = DEFAULT_HISTORY_LIMIT) -> list[Reading]:
        stamp = "%Y-%m-%d %H:%M:%S"
        rows = self._query(
            f"SELECT {self._COLUMNS} FROM readings WHERE (measured_at >= ? AND measured_at < ?) "
            "OR measured_at IS NULL ORDER BY rowid DESC LIMIT ?",
            (start.strftime(stamp), end.strftime(stamp), limit * 2),
        )
        readings = sorted((self._reading(row) for row in rows), key=lambda r: r.time)
        readings = [r for r in readings if start <= r.time < end]
        return readings[-limit:]


class PostgresSource:
    """Таблица arduino_readings (приёмник receiver/collect.py), несколько плат."""

    def __init__(self, service: ReadingsService, device_id: str | None = None):
        self._service = service
        self._device = device_id

    def devices(self) -> list[str]:
        return self._service.devices()

    def select(self, name: str) -> None:
        self._device = name

    def _current(self) -> str | None:
        if self._device is None:
            devices = self._service.devices()
            self._device = devices[0] if devices else None
        return self._device

    def latest(self) -> Reading | None:
        device = self._current()
        return None if device is None else self._service.latest(device)

    def last_received_at(self) -> datetime | None:
        device = self._current()
        return None if device is None else self._service.last_received_at(device)

    def history(self, start: datetime, end: datetime, limit: int = DEFAULT_HISTORY_LIMIT) -> list[Reading]:
        device = self._current()
        return [] if device is None else self._service.history(device, start, end, limit)


class DemoSource:
    """Демонстрационные данные за сутки (seed_test_data.generate_rows). Плата и база не нужны."""

    DEVICE = "demo"

    STEP = timedelta(seconds=10)

    def __init__(self, now_func=datetime.now, *, seed=None):
        from seed_test_data import generate_rows
        self._now = now_func
        self._start = self._now().replace(microsecond=0)
        self._tick = 0
        result = []
        rows = generate_rows(self._start, uploaded_at=self._start.astimezone(timezone.utc))
        for _, record_id, measured, received, temperature, humidity, light, co, _ in rows:
            when = measured if measured is not None else received.astimezone().replace(tzinfo=None)
            result.append(Reading(self.DEVICE, record_id, when, measured is not None, received,
                                  temperature, humidity, light, co))
        self._rows = deque(sorted(result, key=lambda r: r.time), maxlen=DEFAULT_HISTORY_LIMIT)
        self._rng = random.Random(seed)
        self._next_change = 0

    def _plan_interval(self, tick):
        """Выбираем цель на несколько минут вперёд и плавно движемся к ней."""
        from seed_test_data import daily_profile

        self._previous = self._rows[-1]
        self._interval_start = tick - 1
        self._next_change = self._interval_start + self._rng.randint(30, 90)
        end = self._start + self._next_change * self.STEP
        temperature, humidity, light = daily_profile(end)
        self._target = (temperature + self._rng.uniform(-0.2, 0.2),
                        humidity + self._rng.uniform(-0.7, 0.7),
                        max(0, min(1023, light + self._rng.randint(-12, 12))),
                        self._rng.randint(297, 312))

    def _sample(self, tick):
        if tick > self._next_change:
            self._plan_interval(tick)
        fraction = (tick - self._interval_start) / (self._next_change - self._interval_start)
        prev = self._previous
        start = (prev.temperature, prev.humidity, prev.light, prev.co)
        # Одинаковые соседние замеры естественны при точности датчика в одну десятую.
        t, h, light, co = (a + (b - a) * fraction for a, b in zip(start, self._target))
        return round(t, 1), round(h, 1), round(light), round(co)

    def _advance(self):
        target = (self._now() - self._start) // self.STEP
        # После сна ПК восстанавливаем только ту часть истории, которая поместится в память.
        for tick in range(max(self._tick, target - self._rows.maxlen) + 1, target + 1):
            when = self._start + tick * self.STEP
            self._rows.append(Reading(
                self.DEVICE, f"live-{tick}", when, True, when.astimezone(timezone.utc),
                *self._sample(tick)))
            self._tick = tick

    def devices(self) -> list[str]:
        return [self.DEVICE]

    def select(self, name: str) -> None:
        pass

    def latest(self) -> Reading | None:
        self._advance()
        return self._rows[-1]

    def last_received_at(self) -> datetime | None:
        return self.latest().received_at

    def history(self, start: datetime, end: datetime, limit: int = DEFAULT_HISTORY_LIMIT) -> list[Reading]:
        self._advance()
        return [r for r in self._rows if start <= r.time < end][-limit:]


@dataclass
class SourceInfo:
    source: object
    kind: str                 # 'postgresql' | 'sqlite' | 'demo'
    description: str
    problems: list = field(default_factory=list)


def _connect_postgres(url: str):
    import psycopg
    return psycopg.connect(url, autocommit=True, connect_timeout=5)


def open_source(sqlite_path=None, database_url=None, demo=False,
                connect_postgres=None, default_sqlite=DEFAULT_SQLITE) -> SourceInfo:
    """Выбрать доступный источник. Порядок: демо (если просили), PostgreSQL, SQLite, демо."""
    problems: list[str] = []
    if demo:
        return SourceInfo(DemoSource(), "demo", "демонстрационные данные (режим --demo)", problems)

    if database_url:
        try:
            service = ReadingsService((connect_postgres or _connect_postgres)(database_url))
            service.devices()   # проверка, что таблица существует
            return SourceInfo(PostgresSource(service), "postgresql", "база PostgreSQL", problems)
        except Exception as error:   # драйвер, сеть, пароль, нет таблицы
            problems.append(f"PostgreSQL недоступен: {error}")

    candidate = Path(sqlite_path) if sqlite_path else default_sqlite
    if candidate.exists():
        try:
            source = SqliteSource(candidate)
            source.latest()
            return SourceInfo(source, "sqlite", f"база приёмника {candidate.name}", problems)
        except Exception as error:
            problems.append(f"SQLite {candidate.name} не читается: {error}")
    elif sqlite_path:
        problems.append(f"Файл базы не найден: {candidate}")

    problems.append("реальные данные недоступны, показаны демонстрационные")
    return SourceInfo(DemoSource(), "demo", "демонстрационные данные", problems)
