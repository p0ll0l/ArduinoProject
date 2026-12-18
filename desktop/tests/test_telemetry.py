from pathlib import Path
import sqlite3
import tempfile
import unittest

from desktop.telemetry import latest_summary
from receiver.arduino_bluetooth import CREATE_TABLE, parse_frame, save_reading


class TelemetrySummaryTests(unittest.TestCase):
    def test_latest_reading_keeps_analog_zero_and_reports_unknown_measurement_time(self):
        with tempfile.TemporaryDirectory() as directory:
            database = Path(directory) / "readings.sqlite3"
            db = sqlite3.connect(database)
            try:
                db.execute(CREATE_TABLE)
                self.assertEqual(latest_summary(database), "Измерения ещё не поступили.")
                save_reading(db, parse_frame(b"DATA:5-1;T:23.4;H:48.2;L:620;CO:310;DT:2026-11-17 20:30:00"))
                self.assertIn("Время замера (DS3231): 2026-11-17 20:30:00", latest_summary(database))
                save_reading(db, parse_frame(b"DATA:5-2;T:NA;H:NA;L:0;CO:1023;DT:NO_RTC"))
            finally:
                db.close()
            summary = latest_summary(database)
            self.assertIn("Температура: нет данных\nВлажность: нет данных", summary)
            self.assertIn("Свет: 0 отсчётов АЦП\nMQ-7: 1023 отсчётов АЦП", summary)
            self.assertIn("Время замера неизвестно\nПринято (UTC):", summary)
