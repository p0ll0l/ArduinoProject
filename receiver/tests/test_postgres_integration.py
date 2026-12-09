
import os
import sys
import uuid
import unittest
from pathlib import Path

import psycopg
from datetime import datetime, timedelta
# Добавляем папку receiver в путь импорта
RECEIVER_DIR = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(RECEIVER_DIR))

from collect import parse_frame, store_reading


DATABASE_URL = os.getenv("TEST_DATABASE_URL")

FRAME = (
    b"DATA:7-1;T:23.4;H:48.2;L:620;CO:310;"
    b"DT:2026-11-17 20:30:05"
)


@unittest.skipUnless(
    DATABASE_URL,
    "TEST_DATABASE_URL не задана"
)
class PostgreSQLIntegrationTests(unittest.TestCase):

    def setUp(self):
        self.conn = psycopg.connect(DATABASE_URL)
        self.device = f"integration-{uuid.uuid4().hex[:12]}"

    def tearDown(self):
        self.conn.execute(
            "DELETE FROM arduino_readings WHERE device_id = %s",
            (self.device,)
        )
        self.conn.commit()
        self.conn.close()

    def test_insert_and_duplicate(self):
        reading = parse_frame(FRAME)

        # Первая запись
        store_reading(self.conn, self.device, reading)

        # Повторная доставка той же записи
        store_reading(self.conn, self.device, reading)

        count = self.conn.execute(
            "SELECT COUNT(*) FROM arduino_readings "
            "WHERE device_id = %s",
            (self.device,)
        ).fetchone()[0]

        self.assertEqual(count, 1)

    def test_conflicting_duplicate(self):
        reading = parse_frame(FRAME)

        store_reading(self.conn, self.device, reading)

        # Меняем payload, сохраняя тот же ID записи
        conflicting_reading = (
            *reading[:-1],
            reading[-1] + ";different"
        )

        with self.assertRaises(ValueError):
            store_reading(
                self.conn,
                self.device,
                conflicting_reading
            )

        count = self.conn.execute(
            "SELECT COUNT(*) FROM arduino_readings "
            "WHERE device_id = %s",
            (self.device,)
        ).fetchone()[0]

        self.assertEqual(count, 1)


    def test_8640_readings(self):
        start = datetime(2026, 12, 1, 0, 0, 0)

        for i in range(8640):
            timestamp = start + timedelta(seconds=10 * i)

            frame = (
                f"DATA:7-{i + 1};"
                f"T:23.4;H:48.2;L:620;CO:310;"
                f"DT:{timestamp.strftime('%Y-%m-%d %H:%M:%S')}"
            ).encode()

            reading = parse_frame(frame)
            store_reading(self.conn, self.device, reading)

        count = self.conn.execute(
            "SELECT COUNT(*) FROM arduino_readings "
            "WHERE device_id = %s",
            (self.device,)
        ).fetchone()[0]

        self.assertEqual(count, 8640)

if __name__ == "__main__":
    unittest.main()
