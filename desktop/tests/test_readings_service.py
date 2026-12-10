"""Тесты сервисного слоя показаний на подменной базе. Запуск из корня репозитория:

    python -m unittest discover -s desktop/tests -v

Настоящий SQL здесь не выполняется. Его проверяет desktop/check_readings.py
на живой PostgreSQL.
"""

import sys
import unittest
from datetime import datetime, timezone
from decimal import Decimal
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from readings_service import Point, Reading, ReadingsService, downsample  # noqa: E402

RECEIVED = datetime(2026, 12, 5, 10, 0, 5, tzinfo=timezone.utc)


class FakeCursor:
    def __init__(self, rows):
        self._rows = rows

    def fetchone(self):
        return self._rows[0] if self._rows else None

    def fetchall(self):
        return list(self._rows)


class FakeDb:
    """Запоминает запросы и отдаёт заранее заданные строки."""

    def __init__(self, *answers):
        self.calls = []
        self._answers = list(answers)

    def execute(self, sql, params=()):
        self.calls.append((sql, params))
        rows = self._answers.pop(0) if self._answers else []
        return FakeCursor(rows)


def row(record_id="12-7", minute=0, temperature=Decimal("23.4"), humidity=Decimal("48.2"),
        light=620, co=310, has_rtc=True):
    event = datetime(2026, 12, 5, 10, minute, 0)
    return ("home1", record_id, event, has_rtc, RECEIVED, temperature, humidity, light, co)


class LatestTests(unittest.TestCase):
    def test_maps_a_row_to_a_reading(self):
        db = FakeDb([row()])
        reading = ReadingsService(db).latest("home1")
        self.assertEqual(reading, Reading(
            "home1", "12-7", datetime(2026, 12, 5, 10, 0, 0), True, RECEIVED,
            23.4, 48.2, 620, 310))
        self.assertIsInstance(reading.temperature, float)   # не Decimal
        sql, params = db.calls[0]
        self.assertIn("FROM arduino_readings", sql)
        self.assertIn("ORDER BY COALESCE(measured_at, received_at::timestamp) DESC", sql)
        self.assertEqual(params, ("home1",))

    def test_failed_sensor_comes_as_none(self):
        reading = ReadingsService(FakeDb([row(temperature=None, humidity=None)])).latest("home1")
        self.assertIsNone(reading.temperature)
        self.assertIsNone(reading.humidity)

    def test_record_without_rtc_is_marked(self):
        reading = ReadingsService(FakeDb([row(has_rtc=False)])).latest("home1")
        self.assertFalse(reading.time_from_rtc)

    def test_no_records(self):
        self.assertIsNone(ReadingsService(FakeDb([])).latest("home1"))

    def test_as_sensors_feeds_rules_and_has_no_motion(self):
        sensors = ReadingsService(FakeDb([row()])).latest("home1").as_sensors()
        self.assertEqual(sensors, {"temperature": 23.4, "humidity": 48.2, "light": 620, "co": 310})
        self.assertNotIn("motion", sensors)

    def test_empty_device_name_is_rejected(self):
        for bad in ("", None, 5):
            with self.subTest(device=bad):
                with self.assertRaises(ValueError):
                    ReadingsService(FakeDb()).latest(bad)


class OtherQueriesTests(unittest.TestCase):
    def test_devices(self):
        db = FakeDb([("home1",), ("kitchen",)])
        self.assertEqual(ReadingsService(db).devices(), ["home1", "kitchen"])

    def test_last_received_at_for_the_link_indicator(self):
        db = FakeDb([(RECEIVED,)])
        self.assertEqual(ReadingsService(db).last_received_at("home1"), RECEIVED)
        self.assertIn("max(received_at)", db.calls[0][0])

    def test_last_received_at_when_no_records(self):
        self.assertIsNone(ReadingsService(FakeDb([(None,)])).last_received_at("home1"))
        self.assertIsNone(ReadingsService(FakeDb([])).last_received_at("home1"))

    def test_timezone_is_set_with_a_parameter_not_text(self):
        db = FakeDb()
        ReadingsService(db, timezone="Europe/Moscow")
        sql, params = db.calls[0]
        self.assertIn("set_config('TimeZone', %s", sql)
        self.assertEqual(params, ("Europe/Moscow",))

    def test_no_timezone_means_no_extra_query(self):
        db = FakeDb()
        ReadingsService(db)
        self.assertEqual(db.calls, [])


class HistoryTests(unittest.TestCase):
    START = datetime(2026, 12, 5, 10, 0)
    END = datetime(2026, 12, 5, 11, 0)

    def test_returns_ascending_even_though_query_takes_newest_first(self):
        # запрос возвращает от новых к старым, сервис разворачивает
        db = FakeDb([row("12-9", minute=2), row("12-8", minute=1), row("12-7", minute=0)])
        readings = ReadingsService(db).history("home1", self.START, self.END)
        self.assertEqual([r.record_id for r in readings], ["12-7", "12-8", "12-9"])

    def test_period_is_half_open_and_limit_is_passed(self):
        db = FakeDb([])
        ReadingsService(db).history("home1", self.START, self.END, limit=100)
        sql, params = db.calls[0]
        self.assertIn(">= %s", sql)
        self.assertIn("< %s", sql)
        self.assertNotIn("<= %s", sql)
        self.assertEqual(params, ("home1", self.START, self.END, 100))

    def test_empty_period(self):
        self.assertEqual(ReadingsService(FakeDb([])).history("home1", self.START, self.END), [])

    def test_bad_arguments(self):
        service = ReadingsService(FakeDb())
        aware = datetime(2026, 12, 5, 10, 0, tzinfo=timezone.utc)
        cases = [
            (self.END, self.START, 10),     # начало позже конца
            (self.START, self.START, 10),   # пустой период
            (aware, self.END, 10),          # с часовым поясом
            (self.START, aware, 10),
            (self.START, self.END, 0),      # limit
            (self.START, self.END, 2_000_000),
        ]
        for start, end, limit in cases:
            with self.subTest(start=start, end=end, limit=limit):
                with self.assertRaises(ValueError):
                    service.history("home1", start, end, limit=limit)
        self.assertEqual(service._db.calls, [])    # в базу плохие запросы не уходят


def reading(minute, temperature=20.0, humidity=50.0, light=100, co=300):
    return Reading("home1", f"1-{minute}", datetime(2026, 12, 5, 10, minute), True, RECEIVED,
                   temperature, humidity, light, co)


class DownsampleTests(unittest.TestCase):
    def test_short_series_is_kept_as_is(self):
        points = downsample([reading(0, 20.0), reading(1, 21.0)], max_points=10)
        self.assertEqual([(p.temperature, p.count) for p in points], [(20.0, 1), (21.0, 1)])

    def test_long_series_is_averaged_in_groups(self):
        readings = [reading(m, temperature=float(m), light=m * 10) for m in range(10)]
        points = downsample(readings, max_points=5)
        self.assertEqual(len(points), 5)
        self.assertEqual(points[0], Point(datetime(2026, 12, 5, 10, 0), 0.5, 50.0, 5.0, 300.0, 2))
        self.assertEqual(points[4].temperature, 8.5)

    def test_never_more_points_than_asked(self):
        for n in (1, 7, 99, 1000):
            for limit in (1, 3, 50):
                with self.subTest(n=n, limit=limit):
                    points = downsample([reading(m % 60) for m in range(n)], limit)
                    self.assertLessEqual(len(points), limit)
                    self.assertEqual(sum(p.count for p in points), n)

    def test_failed_sensor_values_are_skipped_in_the_mean(self):
        readings = [reading(0, temperature=None), reading(1, temperature=22.0)]
        self.assertEqual(downsample(readings, 1)[0].temperature, 22.0)
        both_failed = [reading(0, temperature=None), reading(1, temperature=None)]
        self.assertIsNone(downsample(both_failed, 1)[0].temperature)

    def test_empty_and_bad_limit(self):
        self.assertEqual(downsample([], 10), [])
        with self.assertRaises(ValueError):
            downsample([reading(0)], 0)


if __name__ == "__main__":
    unittest.main()
