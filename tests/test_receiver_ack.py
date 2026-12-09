"""Проверка, что приёмник подтверждает только сохранённый пакет.

Запуск из корня репозитория:

    python -m unittest discover -s tests -v
"""

import unittest
from unittest.mock import MagicMock, patch

from receiver.collect import handle_line

VALID_FRAME = b"DATA:12-7;T:24.5;H:45.2;L:620;CO:310;DT:2026-11-17 20:30:05"


class ReceiverAckTests(unittest.TestCase):
    def test_ack_is_sent_after_valid_frame_is_stored(self):
        port = MagicMock()
        with patch("receiver.collect.store_reading") as store:
            handle_line(object(), port, "nano-1", VALID_FRAME)
            store.assert_called_once()
        port.write.assert_called_once_with(b"ACK:12-7\n")

    def test_invalid_frame_is_not_acknowledged(self):
        port = MagicMock()
        with patch("receiver.collect.store_reading") as store:
            handle_line(object(), port, "nano-1", b"DATA:broken")
            store.assert_not_called()
        port.write.assert_not_called()

    def test_storage_error_leaves_frame_unacknowledged(self):
        port = MagicMock()
        with patch("receiver.collect.store_reading", side_effect=ValueError("conflict")):
            handle_line(object(), port, "nano-1", VALID_FRAME)
        port.write.assert_not_called()
