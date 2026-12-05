"""Recovery checks for the PostgreSQL receiver's serial session."""

import unittest
from unittest.mock import Mock, patch

from receiver import collect


class CollectRecoveryTests(unittest.TestCase):
    def test_idle_link_leaves_session_for_reconnect(self):
        port = Mock(in_waiting=0)
        port.write.return_value = len(b"READY\n")
        port.read.return_value = b""
        with patch.object(collect.time, "monotonic", side_effect=[0, 0, 0, collect.DATA_TIMEOUT]):
            with self.assertRaisesRegex(TimeoutError, "no valid DATA"):
                collect.collect(Mock(), port, "test-nano")
        port.write.assert_called_once_with(b"READY\n")

    def test_partial_ack_leaves_session_after_saving(self):
        frame = b"DATA:5-1;T:23.4;H:48.2;L:620;CO:310;DT:NO_RTC"
        db = Mock()
        port = Mock()
        port.write.return_value = len(b"ACK:5-")
        with patch.object(collect, "store_reading") as save:
            with self.assertRaisesRegex(TimeoutError, "incomplete write"):
                collect.handle_line(db, port, "test-nano", frame)
        save.assert_called_once_with(db, "test-nano", collect.parse_frame(frame))
        port.write.assert_called_once_with(b"ACK:5-1\n")
