"""Тесты источников показаний и автовыбора. Запуск из корня репозитория:

    python -m unittest discover -s desktop/tests -v
"""

import sqlite3
import sys
import tempfile
import unittest
from datetime import datetime, timedelta, timezone
from decimal import Decimal
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from readings_service import ReadingsService  # noqa: E402
from readings_source import DemoSource, PostgresSource, SqliteSource, open_source  # noqa: E402

# Как в receiver/arduino_bluetooth.py
CREATE_TABLE = """CREATE TABLE IF NOT EXISTS readings (
    record_id TEXT PRIMARY KEY NOT NULL, measured_at TEXT, temperature_c REAL, humidity_pct REAL,
    light_raw INTEGER NOT NULL, co_raw INTEGER NOT NULL, payload TEXT NOT NULL,
    received_at_utc TEXT NOT NULL)"""
INSERT = ("INSERT INTO readings (record_id, measured_at, temperature_c, humidity_pct, light_raw, "
          "co_raw, payload, received_at_utc) VALUES (?, ?, ?, ?, ?, ?, 'x', ?)")


def make_db(directory, rows):
    path = Path(directory) / "readings.sqlite3"
    db = sqlite3.connect(path)
    db.execute(CREATE_TABLE)
    for row in rows:
        db.execute(INSERT, row)
    db.commit()
    db.close()
    return path


ROWS = [
    ("5-1", "2026-12-16 10:00:00", 23.4, 48.2, 620, 310, "2026-12-16T10:00:05+00:00"),
    ("5-2", "2026-12-16 10:10:00", None, None, 0, 1023, "2026-12-16T10:10:05+00:00"),
    ("5-3", None, 24.0, 47.0, 600, 300, "2026-12-16T10:20:05+00:00"),
]


class SqliteSourceTests(unittest.TestCase):
    def setUp(self):
        self._dir = tempfile.TemporaryDirectory()
        self.addCleanup(self._dir.cleanup)
        self.source = SqliteSource(make_db(self._dir.name, ROWS))

    def test_latest_picks_the_newest_by_time_and_keeps_na_and_zeros(self):
        latest = self.source.latest()
        self.assertEqual(latest.record_id, "5-3")
        self.assertFalse(latest.time_from_rtc)            # без часов
        self.assertEqual(latest.received_at.tzinfo, timezone.utc)

    def test_na_and_analog_zero(self):
        rows = {r.record_id: r for r in self.source.history(datetime(2026, 12, 16), datetime(2026, 12, 17))}
        na = rows["5-2"]
        self.assertIsNone(na.temperature)
        self.assertIsNone(na.humidity)
        self.assertEqual((na.light, na.co), (0, 1023))

    def test_history_is_ascending_and_period_is_half_open(self):
        rows = self.source.history(datetime(2026, 12, 16, 10, 0), datetime(2026, 12, 16, 10, 10))
        self.assertEqual([r.record_id for r in rows if r.time_from_rtc], ["5-1"])   # 10:10 не входит

    def test_history_limit_keeps_the_newest(self):
        rows = self.source.history(datetime(2026, 12, 15), datetime(2026, 12, 18), limit=1)
        self.assertEqual(len(rows), 1)

    def test_last_received_at(self):
        self.assertEqual(self.source.last_received_at(),
                         datetime(2026, 12, 16, 10, 20, 5, tzinfo=timezone.utc))

    def test_empty_database(self):
        path = make_db(self._dir.name + "/..", []) if False else None
        db_path = Path(self._dir.name) / "empty.sqlite3"
        db = sqlite3.connect(db_path)
        db.execute(CREATE_TABLE)
        db.commit()
        db.close()
        empty = SqliteSource(db_path)
        self.assertIsNone(empty.latest())
        self.assertIsNone(empty.last_received_at())
        self.assertEqual(empty.history(datetime(2026, 1, 1), datetime(2027, 1, 1)), [])

    def test_database_is_opened_read_only(self):
        # писать через источник нельзя, а чужая запись приёмника не блокируется
        with self.assertRaises(sqlite3.OperationalError):
            self.source._query("INSERT INTO readings VALUES ('x', NULL, 1, 1, 1, 1, 'x', 'x')")


class DemoSourceTests(unittest.TestCase):
    def test_latest_history_and_link(self):
        now = datetime(2026, 12, 16, 12, 0, 0)
        source = DemoSource(now_func=lambda: now)
        self.assertEqual(source.latest().time, now)
        day = source.history(datetime(2026, 12, 16), datetime(2026, 12, 17))
        self.assertGreater(len(day), 30)
        self.assertEqual(day, sorted(day, key=lambda r: r.time))
        self.assertTrue(any(r.temperature is None for r in source.history(datetime(2026, 12, 15), datetime(2026, 12, 17))))
        self.assertEqual(source.last_received_at(), now.astimezone(timezone.utc))

    def test_demo_has_quiet_periods_and_small_steps(self):
        start = now = datetime(2026, 12, 16)
        source = DemoSource(lambda: now, seed=12)
        now += timedelta(hours=3)
        rows = source.history(start, now + timedelta(seconds=1))
        self.assertEqual(len(rows), 1081)
        unchanged = 0
        for a, b in zip(rows, rows[1:]):
            self.assertEqual(b.time - a.time, timedelta(seconds=10))
            self.assertLessEqual(round(abs(a.temperature - b.temperature), 2), 0.1)
            self.assertLessEqual(round(abs(a.humidity - b.humidity), 2), 0.1)
            unchanged += a.as_sensors() == b.as_sensors()
        self.assertGreater(unchanged, len(rows) // 3)
        self.assertGreater(len({r.temperature for r in rows}), 1)
        self.assertGreater(len({r.humidity for r in rows}), 1)

    def test_demo_does_not_depend_on_refresh_frequency(self):
        start = now = datetime(2026, 12, 16, 23, 55)
        frequent = DemoSource(lambda: now, seed=7)
        delayed = DemoSource(lambda: now, seed=7)
        for _ in range(120):
            now += timedelta(seconds=10)
            frequent.latest()
        end = now + timedelta(seconds=1)
        self.assertEqual(frequent.history(start, end), delayed.history(start, end))

    def test_demo_appends_without_rewriting_history(self):
        now = datetime(2026, 12, 16, 23, 59, 55)
        source = DemoSource(lambda: now)
        start, end = now - timedelta(days=1), now + timedelta(days=1)
        original = source.history(start, end)
        now += timedelta(seconds=9)
        self.assertEqual(source.latest(), original[-1])
        now += timedelta(seconds=1)
        self.assertEqual(source.latest().time, now)
        now += timedelta(seconds=20)
        rows = source.history(start, end)
        self.assertEqual(rows[:-3], original)
        self.assertEqual(source.history(start, end, limit=3), rows[-3:])
        self.assertEqual(len({r.record_id for r in rows}), len(rows))


class FakeCursor:
    def __init__(self, rows): self._rows = rows
    def fetchone(self): return self._rows[0] if self._rows else None
    def fetchall(self): return list(self._rows)


class FakePg:
    def __init__(self, devices=("home1",), fail=None):
        self.devices, self.fail, self.calls = devices, fail, []

    def execute(self, sql, params=()):
        self.calls.append((sql, params))
        if self.fail:
            raise self.fail
        if "DISTINCT device_id" in sql:
            return FakeCursor([(d,) for d in self.devices])
        if "max(received_at)" in sql:
            return FakeCursor([(datetime(2026, 12, 16, 10, 0, tzinfo=timezone.utc),)])
        row = ("home1", "1-1", datetime(2026, 12, 16, 10, 0), True,
               datetime(2026, 12, 16, 10, 0, 5, tzinfo=timezone.utc),
               Decimal("23.4"), Decimal("48.2"), 620, 310)
        return FakeCursor([row])


class PostgresSourceTests(unittest.TestCase):
    def test_uses_first_device_and_allows_choosing(self):
        db = FakePg(devices=("a", "b"))
        source = PostgresSource(ReadingsService(db))
        self.assertEqual(source.devices(), ["a", "b"])
        source.latest()
        self.assertEqual(db.calls[-1][1], ("a",))
        source.select("b")
        source.latest()
        self.assertEqual(db.calls[-1][1], ("b",))

    def test_no_devices_means_no_data_not_an_error(self):
        source = PostgresSource(ReadingsService(FakePg(devices=())))
        self.assertIsNone(source.latest())
        self.assertIsNone(source.last_received_at())
        self.assertEqual(source.history(datetime(2026, 12, 16), datetime(2026, 12, 17)), [])


class OpenSourceTests(unittest.TestCase):
    def setUp(self):
        self._dir = tempfile.TemporaryDirectory()
        self.addCleanup(self._dir.cleanup)
        self.sqlite = make_db(self._dir.name, ROWS)
        self.missing = Path(self._dir.name) / "none.sqlite3"

    def test_demo_flag_wins(self):
        info = open_source(sqlite_path=self.sqlite, database_url="x", demo=True, connect_postgres=lambda u: 1 / 0)
        self.assertEqual(info.kind, "demo")

    def test_postgres_first_when_available(self):
        info = open_source(sqlite_path=self.sqlite, database_url="postgresql://x",
                           connect_postgres=lambda url: FakePg(), default_sqlite=self.missing)
        self.assertEqual((info.kind, info.problems), ("postgresql", []))

    def test_falls_back_to_sqlite_and_reports_why(self):
        def broken(url):
            raise ConnectionError("пароль не подошёл")
        info = open_source(sqlite_path=self.sqlite, database_url="postgresql://x",
                           connect_postgres=broken, default_sqlite=self.missing)
        self.assertEqual(info.kind, "sqlite")
        self.assertIn("пароль не подошёл", info.problems[0])

    def test_missing_table_in_postgres_falls_back(self):
        info = open_source(sqlite_path=self.sqlite, database_url="x",
                           connect_postgres=lambda u: FakePg(fail=RuntimeError("relation does not exist")),
                           default_sqlite=self.missing)
        self.assertEqual(info.kind, "sqlite")

    def test_sqlite_without_postgres_url(self):
        info = open_source(sqlite_path=self.sqlite, default_sqlite=self.missing)
        self.assertEqual((info.kind, info.problems), ("sqlite", []))

    def test_default_sqlite_is_used_when_no_path_given(self):
        self.assertEqual(open_source(default_sqlite=self.sqlite).kind, "sqlite")

    def test_nothing_available_gives_demo_with_explanation(self):
        info = open_source(sqlite_path=self.missing, default_sqlite=self.missing)
        self.assertEqual(info.kind, "demo")
        self.assertTrue(any("не найден" in p for p in info.problems))
        self.assertTrue(any("демонстрационные" in p for p in info.problems))

    def test_broken_sqlite_file_falls_back_to_demo(self):
        bad = Path(self._dir.name) / "bad.sqlite3"
        bad.write_bytes(b"not a database")
        info = open_source(sqlite_path=bad, default_sqlite=self.missing)
        self.assertEqual(info.kind, "demo")
        self.assertTrue(any("не читается" in p for p in info.problems))


if __name__ == "__main__":
    unittest.main()
