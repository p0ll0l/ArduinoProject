"""Тесты службы связи с реле. Запуск из корня репозитория:

    python -m unittest discover -s desktop/tests -v
"""

import sys
import time
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from fake_board import FakeBoard  # noqa: E402
from relay_service import RelayService  # noqa: E402


def fast_service(**kw):
    kw.setdefault("timeout", 0.3)
    kw.setdefault("demo_sleep", lambda s: time.sleep(0.001))
    service = RelayService(**kw)
    return service


class RelayServiceTests(unittest.TestCase):
    def tearDown(self):
        pass

    def test_not_connected_at_first_and_commands_fail_clearly(self):
        service = fast_service()
        self.assertFalse(service.connected)
        with self.assertRaises(ConnectionError):
            service.submit(lambda c: c.read_all()).result(5)

    def test_demo_connect_and_read_both_channels(self):
        service = fast_service()
        self.assertEqual(service.connect("demo").result(5), "demo")
        self.assertTrue(service.connected)
        self.assertIsNotNone(service.board)
        states = service.submit(lambda c: c.read_all()).result(5)
        self.assertEqual(sorted(states), [1, 2])

    def test_serial_mode_uses_the_opener_and_closes_the_port(self):
        board, calls = FakeBoard(sleep=lambda s: time.sleep(0.001)), []

        def opener(port):
            calls.append(("open", port))
            return board, lambda: calls.append(("close",))

        service = fast_service(serial_opener=opener)
        service.connect("serial", "COM5").result(5)
        self.assertEqual(calls, [("open", "COM5")])
        self.assertEqual(service.mode, "serial")
        self.assertIsNone(service.board)        # поддельная плата только в демо
        service.submit(lambda c: c.read_state(1)).result(5)
        service.disconnect().result(5)
        self.assertEqual(calls, [("open", "COM5"), ("close",)])
        self.assertFalse(service.connected)

    def test_serial_without_port_and_unknown_mode(self):
        service = fast_service()
        with self.assertRaises(ValueError):
            service.connect("serial", None).result(5)
        with self.assertRaises(ValueError):
            service.connect("bluetooth", "x").result(5)
        self.assertFalse(service.connected)

    def test_port_error_is_reported_and_leaves_service_disconnected(self):
        def busy(port):
            raise OSError("could not open port: access denied")
        service = fast_service(serial_opener=busy)
        with self.assertRaises(OSError):
            service.connect("serial", "COM5").result(5)
        self.assertFalse(service.connected)

    def test_reconnect_closes_the_previous_port(self):
        closed = []
        service = fast_service(serial_opener=lambda p: (FakeBoard(sleep=lambda s: None), lambda: closed.append(p)))
        service.connect("serial", "COM3").result(5)
        service.connect("serial", "COM5").result(5)
        self.assertEqual(closed, ["COM3"])

    def test_commands_run_one_after_another(self):
        service = fast_service()
        service.connect("demo").result(5)
        futures = [service.submit(lambda c, ch=ch: c.manual_on(ch, 30)) for ch in (1, 2, 1)]
        for future in futures:
            future.result(5)
        received = [line.split(":")[2] for line in service.board.received]
        self.assertEqual(received, ["1", "2", "1"])

    def test_timeout_surfaces_as_an_exception_not_a_hang(self):
        from relay_client import RelayTimeout
        service = fast_service()
        service.connect("demo").result(5)
        service.board.drop_commands = 1
        started = time.monotonic()
        with self.assertRaises(RelayTimeout):
            service.submit(lambda c: c.force_off(1)).result(5)
        self.assertLess(time.monotonic() - started, 2)


if __name__ == "__main__":
    unittest.main()
