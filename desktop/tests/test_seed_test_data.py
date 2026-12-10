"""Тест генератора тестовых данных (без базы). Запуск из корня репозитория:

    python -m unittest discover -s desktop/tests -v
"""

import sys
import unittest
from datetime import datetime, timedelta, timezone
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from seed_test_data import DEVICE_ID, generate_rows  # noqa: E402

NOW = datetime(2026, 12, 6, 12, 0, 0)


class GenerateRowsTests(unittest.TestCase):
    def setUp(self):
        self.rows = generate_rows(NOW)
        # (device, record, measured_at, received_at, T, H, light, co, payload)

    def test_one_day_every_ten_minutes_with_unique_ids(self):
        self.assertEqual(len(self.rows), 144)
        self.assertEqual(len({row[1] for row in self.rows}), 144)
        self.assertTrue(all(row[0] == DEVICE_ID for row in self.rows))

    def test_values_are_in_the_ranges_the_table_and_board_allow(self):
        for _, _, _, _, temperature, humidity, light, co, _ in self.rows:
            self.assertTrue(0 <= light <= 1023 and 0 <= co <= 1023)   # smallint, АЦП
            if temperature is not None:
                self.assertTrue(15 <= temperature <= 30)
                self.assertTrue(0 <= humidity <= 100)

    def test_contains_the_awkward_cases_screens_must_handle(self):
        self.assertTrue(any(row[4] is None and row[5] is None for row in self.rows))   # NA
        self.assertTrue(any(row[2] is None for row in self.rows))                      # без часов

    def test_last_measurement_is_now_and_times_are_ordered(self):
        with_clock = [row[2] for row in self.rows if row[2] is not None]
        self.assertEqual(with_clock, sorted(with_clock))
        self.assertEqual(self.rows[-1][2], NOW)

    def test_archived_rows_were_uploaded_after_newer_rows_were_received(self):
        oldest, middle = self.rows[0], self.rows[100]
        self.assertLess(oldest[2], middle[2])      # измерено раньше
        self.assertGreater(oldest[3], middle[3])   # но принято позже (выгрузка с SD)
        self.assertIsNotNone(oldest[3].tzinfo)
        self.assertLess(datetime.now(timezone.utc) - oldest[3], timedelta(minutes=5))

    def test_payload_looks_like_a_data_frame(self):
        for row in self.rows:
            self.assertTrue(row[8].startswith(f"DATA:{row[1]};T:"))
            self.assertIn(";CO:", row[8])


if __name__ == "__main__":
    unittest.main()
