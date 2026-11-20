"""Run from the repository root: python -m unittest discover -s receiver/tests -v."""

import unittest
from datetime import datetime
from decimal import Decimal
from pathlib import Path

from receiver.collect import parse_frame


SAMPLES = Path(__file__).resolve().parents[1] / "examples" / "telemetry.txt"


class ParseFrameTests(unittest.TestCase):
    def test_example_readings(self):
        expected = {
            "5-1": (datetime(2026, 11, 17, 20, 30), Decimal("23.4"), Decimal("48.2"), 620, 310),
            "5-2": (datetime(2026, 11, 17, 20, 30, 2), None, Decimal("48.5"), 615, 309),
            "5-3": (None, Decimal("-2.0"), None, 0, 1023),
            "legacy-42": (datetime(2026, 11, 16, 19, 12, 34), None, None, 1023, 0),
        }
        ids = []
        for line in SAMPLES.read_bytes().splitlines():
            with self.subTest(line=line):
                record_id, timestamp, temp, humidity, light, co, payload = parse_frame(line)
                self.assertEqual((timestamp, temp, humidity, light, co), expected[record_id])
                self.assertEqual(line, f"DATA:{record_id};{payload}".encode("ascii"))
                ids.append(record_id)
        self.assertCountEqual(ids, expected)

    def test_invalid_analog_readings_are_rejected(self):
        for light, co in [(1024, 0), (0, 1024)]:
            with self.subTest(light=light, co=co):
                frame = f"DATA:6-1;T:20.0;H:45.0;L:{light};CO:{co};DT:NO_RTC"
                with self.assertRaises(ValueError):
                    parse_frame(frame.encode("ascii"))

    def test_incomplete_frame_is_rejected(self):
        with self.assertRaises(ValueError):
            parse_frame(b"DATA:6-2;T:20.0;H:45.0;L:620;CO:310")
