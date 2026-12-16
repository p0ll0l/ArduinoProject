"""Источники показаний для интерфейса: PostgreSQL, SQLite-приёмник или демо-данные.

Все источники отдают одно и то же (Reading из readings_service) и имеют одни методы:
    devices()  select(name)  latest()  last_received_at()  history(start, end, limit)
open_source() сам выбирает доступный: PostgreSQL (если задан адрес), затем SQLite-база
приёмника, затем демонстрационные данные. Что не удалось, возвращается в problems.
"""

from __future__ import annotations

import sqlite3
from contextlib import closing
from dataclasses import dataclass, field
from datetime import datetime, timezone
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

    def __init__(self, now_func=datetime.now):
        self._now = now_func

    def _readings(self) -> list[Reading]:
        from seed_test_data import generate_rows
        result = []
        for _, record_id, measured, received, temperature, humidity, light, co, _ in generate_rows(self._now()):
            when = measured if measured is not None else received.astimezone().replace(tzinfo=None)
            result.append(Reading(self.DEVICE, record_id, when, measured is not None, received,
                                  temperature, humidity, light, co))
        return sorted(result, key=lambda r: r.time)

    def devices(self) -> list[str]:
        return [self.DEVICE]

    def select(self, name: str) -> None:
        pass

    def latest(self) -> Reading | None:
        readings = self._readings()
        return readings[-1] if readings else None

    def last_received_at(self) -> datetime | None:
        return datetime.now(timezone.utc)   # «пакеты идут»: демо-плата всегда на связи

    def history(self, start: datetime, end: datetime, limit: int = DEFAULT_HISTORY_LIMIT) -> list[Reading]:
        return [r for r in self._readings() if start <= r.time < end][-limit:]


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
