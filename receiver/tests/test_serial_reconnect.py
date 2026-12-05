"""Integration check for ACK loss over a real local pseudo-terminal."""

from importlib.util import find_spec
import os
from pathlib import Path
import sqlite3
import subprocess
import sys
import tempfile
import unittest


RECEIVER = Path(__file__).resolve().parents[1]


@unittest.skipUnless(os.name == "posix" and find_spec("serial"), "requires POSIX PTYs and pyserial")
class SerialReconnectTests(unittest.TestCase):
    def test_queue_resumes_after_first_ack_is_lost(self):
        with tempfile.TemporaryDirectory() as directory:
            link = Path(directory) / "virtual-arduino"
            database = Path(directory) / "received.sqlite3"
            with subprocess.Popen(
                [sys.executable, str(RECEIVER / "emulate_serial.py"), "--link", str(link), "--drop-first-ack"],
                stdout=subprocess.PIPE,
                stderr=subprocess.STDOUT,
                text=True,
            ) as emulator, subprocess.Popen(
                [sys.executable, str(RECEIVER / "arduino_bluetooth.py"), "--port", str(link), "--db", str(database)],
                stdout=subprocess.PIPE,
                stderr=subprocess.STDOUT,
                text=True,
            ) as receiver:
                try:
                    output, _ = emulator.communicate(timeout=28)
                finally:
                    if emulator.poll() is None:
                        emulator.kill()
                    receiver.terminate()
                    log, _ = receiver.communicate(timeout=5)

            self.assertEqual(emulator.returncode, 0, output)
            self.assertIn("DISCONNECT before accepting ACK:5-1", output)
            self.assertEqual([line for line in output.splitlines() if line.startswith("ACK:")],
                             ["ACK:5-1", "ACK:5-2", "ACK:5-3", "ACK:legacy-42"])
            self.assertIn("COM port open, session 2", log)
            self.assertIn("5-1 | duplicate", log)
            with sqlite3.connect(database) as db:
                rows = db.execute("SELECT record_id, light_raw, co_raw FROM readings ORDER BY rowid").fetchall()
            self.assertEqual(rows, [("5-1", 620, 310), ("5-2", 615, 309),
                                    ("5-3", 0, 1023), ("legacy-42", 1023, 0)])
