"""Проверка формата пакетов DATA от Arduino.

Запуск из корня репозитория:

    python -m unittest discover -s tests -v
"""

import unittest
from datetime import datetime
from decimal import Decimal

from receiver.collect import parse_frame


class TelemetryProtocolTests(unittest.TestCase):
    def test_full_reading_is_parsed(self):
        record_id, timestamp, temp, humidity, light, co, payload = parse_frame(
            b"DATA:5-1;T:23.4;H:48.2;L:620;CO:310;DT:2026-11-17 20:30:00"
        )
        self.assertEqual(record_id, "5-1")
        self.assertEqual(timestamp, datetime(2026, 11, 17, 20, 30, 0))
        self.assertEqual(temp, Decimal("23.4"))
        self.assertEqual(humidity, Decimal("48.2"))
        self.assertEqual(light, 620)
        self.assertEqual(co, 310)
        self.assertEqual(payload, "T:23.4;H:48.2;L:620;CO:310;DT:2026-11-17 20:30:00")

    def test_missing_sensor_values_become_none(self):
        record_id, timestamp, temp, humidity, light, co, _ = parse_frame(
            b"DATA:5-3;T:-2.0;H:NA;L:0;CO:1023;DT:NO_RTC"
        )
        self.assertEqual(record_id, "5-3")
        self.assertIsNone(timestamp)
        self.assertEqual(temp, Decimal("-2.0"))
        self.assertIsNone(humidity)
        self.assertEqual(light, 0)
        self.assertEqual(co, 1023)

    def test_analog_values_outside_adc_range_are_rejected(self):
        frame = b"DATA:6-1;T:20.0;H:45.0;L:1024;CO:0;DT:NO_RTC"
        with self.assertRaises(ValueError):
            parse_frame(frame)

    def test_truncated_frame_is_rejected(self):
        with self.assertRaises(ValueError):
            parse_frame(b"DATA:6-2;T:20.0;H:45.0;L:620;CO:310")
