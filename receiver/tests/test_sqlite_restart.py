"""Check that committed telemetry survives reopening the local database."""

from pathlib import Path
import sqlite3
import tempfile
import unittest
from contextlib import closing

from receiver.arduino_bluetooth import CREATE_TABLE, parse_frame, save_reading


SAMPLES = Path(__file__).resolve().parents[1] / "examples" / "telemetry.txt"


class SQLiteRestartTests(unittest.TestCase):
    def test_committed_records_survive_restart_and_replay(self):
        readings = [parse_frame(line) for line in SAMPLES.read_bytes().splitlines()]
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "readings.sqlite3"
            with closing(sqlite3.connect(path)) as db:
                db.execute("PRAGMA synchronous = FULL")
                db.execute(CREATE_TABLE)
                for reading in readings[:2]:
                    self.assertTrue(save_reading(db, reading))
                before = db.execute("SELECT * FROM readings ORDER BY rowid").fetchall()

            # A new connection represents the receiver restarting with the same database.
            with closing(sqlite3.connect(path)) as db:
                db.execute("PRAGMA synchronous = FULL")
                for reading in readings[:2]:
                    self.assertFalse(save_reading(db, reading))
                for reading in readings[2:]:
                    self.assertTrue(save_reading(db, reading))
                after = db.execute("SELECT * FROM readings ORDER BY rowid").fetchall()
                self.assertEqual(after[:2], before)
                self.assertEqual([row[:-1] for row in after], readings)
                self.assertEqual(db.execute("PRAGMA integrity_check").fetchone(), ("ok",))

    def test_invalid_sqlite_frames_are_rejected(self):
        for frame in (
            b"DATA:5-1;T:23.4;H:48.2;L:620;CO:310",
            b"DATA:5-1;T:23.4;H:48.2;L:1024;CO:310;DT:NO_RTC",
            b"DATA:5-1;T:23.4;H:48.2;L:620;CO:310;DT:2026-02-30 20:30:05",
        ):
            with self.subTest(frame=frame), self.assertRaises(ValueError):
                parse_frame(frame)
