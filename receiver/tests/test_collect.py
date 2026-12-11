
"""Tests for telemetry storage and ACK handling."""

import unittest
from unittest.mock import MagicMock

from receiver.collect import handle_line, parse_frame, store_reading


DEVICE = "test-nano"

FRAME = (
    b"DATA:7-1;T:23.4;H:48.2;L:620;CO:310;"
    b"DT:2026-11-17 20:30:05"
)


def make_db(inserted, previous=None):
    """Create a mock database with predefined INSERT/SELECT results."""
    db = MagicMock()

    insert_result = MagicMock()
    insert_result.fetchone.return_value = inserted

    select_result = MagicMock()
    select_result.fetchone.return_value = previous

    if inserted is None:
        db.execute.side_effect = [insert_result, select_result]
    else:
        db.execute.return_value = insert_result

    return db


class StoreReadingTests(unittest.TestCase):

    def test_new_reading_is_inserted(self):
        db = make_db(inserted=(1,))
        reading = parse_frame(FRAME)

        store_reading(db, DEVICE, reading)

        db.transaction.assert_called_once()
        db.execute.assert_called_once()

    def test_duplicate_with_same_payload_is_accepted(self):
        reading = parse_frame(FRAME)
        payload = reading[-1]

        db = make_db(inserted=None, previous=(payload,))

        store_reading(db, DEVICE, reading)

        self.assertEqual(db.execute.call_count, 2)

    def test_duplicate_with_different_payload_is_rejected(self):
        reading = parse_frame(FRAME)

        db = make_db(inserted=None, previous=("different payload",))

        with self.assertRaises(ValueError):
            store_reading(db, DEVICE, reading)

    def test_duplicate_without_previous_record_is_rejected(self):
        reading = parse_frame(FRAME)

        db = make_db(inserted=None, previous=None)

        with self.assertRaises(ValueError):
            store_reading(db, DEVICE, reading)


class FakePort:
    """Simulated serial port."""

    def __init__(self):
        self.writes = []

    def write(self, message):
        self.writes.append(message)
        return len(message)


class HandleLineTests(unittest.TestCase):

    def test_ack_is_sent_after_successful_storage(self):
        db = make_db(inserted=(1,))
        port = FakePort()

        handle_line(db, port, DEVICE, FRAME)

        db.transaction.return_value.__exit__.assert_called_once()
        self.assertEqual(port.writes, [b"ACK:7-1\n"])

    def test_invalid_frame_does_not_receive_ack(self):
        db = make_db(inserted=(1,))
        port = FakePort()

        handle_line(db, port, DEVICE, b"INVALID DATA")

        self.assertEqual(port.writes, [])
        db.execute.assert_not_called()

    def test_conflicting_duplicate_does_not_receive_ack(self):
        reading = parse_frame(FRAME)
        db = make_db(
            inserted=None,
            previous=("different payload",)
        )
        port = FakePort()

        handle_line(db, port, DEVICE, FRAME)

        self.assertEqual(port.writes, [])


if __name__ == "__main__":
    unittest.main()
