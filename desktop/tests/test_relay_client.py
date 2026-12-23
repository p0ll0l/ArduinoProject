"""Тесты клиента реле на поддельной плате. Запуск из корня репозитория:

    python -m unittest discover -s desktop/tests -v
"""

import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import board_protocol as bp  # noqa: E402
from fake_board import FakeBoard  # noqa: E402
from relay_client import (  # noqa: E402
    RelayClient, RelayLinkError, RelayMismatch, RelayRejected, RelayTimeout,
)
from rule_planner import BoardRule  # noqa: E402


class FakeClock:
    """Время, которое идёт только когда плата «молчит». Тесты не ждут по-настоящему."""

    def __init__(self):
        self.now = 0.0

    def __call__(self):
        return self.now

    def sleep(self, seconds):
        self.now += seconds


def make(timeout=3.0, **client_args):
    clock = FakeClock()
    board = FakeBoard(sleep=clock.sleep, poll=0.1)
    client = RelayClient(board, timeout=timeout, clock=clock, **client_args)
    return client, board, clock


HUMIDITY = BoardRule(1, "H", 50, 50)


class ReadTests(unittest.TestCase):
    def test_read_state(self):
        client, board, _ = make()
        state = client.read_state(1)
        self.assertEqual((state.channel, state.mode, state.rule), (1, "A", "X"))
        self.assertEqual(len(board.received), 1)
        self.assertTrue(board.received[0].endswith(":1:G"))

    def test_read_all_returns_both_channels(self):
        client, _, _ = make()
        self.assertEqual(sorted(client.read_all()), [1, 2])

    def test_every_command_gets_a_new_id(self):
        client, board, _ = make()
        client.read_state(1)
        client.read_state(1)
        ids = [int(text.split(":")[1]) for text in board.received]
        self.assertEqual(len(set(ids)), 2)


class WriteRuleTests(unittest.TestCase):
    def test_rule_is_stored_and_confirmed(self):
        client, board, _ = make()
        state = client.write_rule(HUMIDITY)
        self.assertEqual((state.rule, state.on, state.off), ("H", 50, 50))
        self.assertEqual(board.rules[1], ("H", 50, 50))
        self.assertTrue(board.received[0].endswith(":1:S:H:50:50"))

    def test_clear_rule(self):
        client, board, _ = make()
        client.write_rule(HUMIDITY)
        client.clear_rule(1)
        self.assertEqual(board.rules[1], ("X", 0, 0))

    def test_telemetry_between_command_and_reply_is_passed_on_not_lost(self):
        seen = []
        client, board, _ = make(on_other_line=seen.append)
        board.data_before_reply = 2
        state = client.write_rule(HUMIDITY)
        self.assertEqual(state.rule, "H")
        self.assertEqual(len(seen), 2)
        self.assertTrue(all(line.startswith(b"DATA:") for line in seen))

    def test_stale_reply_with_another_id_is_ignored(self):
        client, board, _ = make()
        board.inject(b"RELAY:9999:1:0:A:X:0:0:0")   # ответ на давнюю команду
        board.inject(b"RELAY:9998:2:1:M:H:70:60:0")
        state = client.write_rule(HUMIDITY)
        self.assertEqual(state.rule, "H")

    def test_reply_arriving_in_two_parts_is_assembled(self):
        client, board, _ = make()
        board.split_replies = True
        self.assertEqual(client.write_rule(HUMIDITY).rule, "H")

    def test_damaged_relay_line_goes_to_log_and_does_not_break_the_exchange(self):
        seen = []
        client, board, _ = make(on_other_line=seen.append)
        board.inject(b"RELAY:oops")
        self.assertEqual(client.write_rule(HUMIDITY).rule, "H")
        self.assertIn(b"RELAY:oops", seen)

    def test_board_rejection_raises_with_code(self):
        client, board, _ = make()
        board.reject_next = "EEPROM"
        with self.assertRaises(RelayRejected) as caught:
            client.write_rule(HUMIDITY)
        self.assertEqual(caught.exception.code, "EEPROM")

    def test_bad_values_never_reach_the_port(self):
        client, board, _ = make()
        with self.assertRaises(bp.ProtocolError):
            client.write_rule(BoardRule(1, "H", 150, 50))
        self.assertEqual(board.received, [])

    def test_board_confirms_a_different_rule(self):
        client, board, _ = make()
        board.corrupt_store = True
        with self.assertRaises(RelayMismatch):
            client.write_rule(HUMIDITY)


class TimeoutTests(unittest.TestCase):
    def test_silent_board_times_out_after_the_timeout(self):
        client, board, clock = make(timeout=3.0)
        board.drop_commands = 1
        with self.assertRaises(RelayTimeout):
            client.read_state(1)
        self.assertGreaterEqual(clock.now, 3.0)
        self.assertLess(clock.now, 3.5)

    def test_lost_reply_but_command_applied_reads_state_and_does_not_rewrite(self):
        client, board, _ = make()
        board.lose_replies = 1
        state = client.write_rule(HUMIDITY)
        self.assertEqual(state.rule, "H")
        actions = [text.split(":")[3] for text in board.received]
        self.assertEqual(actions, ["S", "G"])  # одна запись и одно чтение

    def test_lost_command_is_written_again_after_reading_old_state(self):
        client, board, _ = make()
        board.drop_commands = 1
        state = client.write_rule(HUMIDITY)
        self.assertEqual(state.rule, "H")
        actions = [text.split(":")[3] for text in board.received]
        self.assertEqual(actions, ["S", "G", "S"])

    def test_gives_up_when_the_board_never_answers(self):
        client, board, _ = make()
        board.drop_commands = 10
        with self.assertRaises(RelayTimeout):
            client.write_rule(HUMIDITY)
        # две записи и два чтения, дальше без бесконечных повторов
        self.assertLessEqual(len(board.received), 4)

    def test_no_connection_at_all_stops_at_the_first_read(self):
        client, board, _ = make()
        board.drop_commands = 10
        with self.assertRaises(RelayTimeout):
            client.read_all()
        self.assertEqual(len(board.received), 1)


class ManualControlTests(unittest.TestCase):
    def test_manual_force_off_and_auto(self):
        client, board, _ = make()
        state = client.manual_on(2, 30)
        self.assertEqual((state.mode, state.output_on), ("M", True))
        self.assertEqual(client.force_off(2).mode, "O")
        self.assertEqual(client.auto(2).mode, "A")
        self.assertEqual(board.modes[2], "A")

    def test_new_rule_cancels_force_off(self):
        client, board, _ = make()
        client.force_off(1)
        client.write_rule(HUMIDITY)
        self.assertEqual(board.modes[1], "A")

    def test_manual_seconds_out_of_range(self):
        client, board, _ = make()
        with self.assertRaises(bp.ProtocolError):
            client.manual_on(1, 3601)
        self.assertEqual(board.received, [])


class TransportFailureTests(unittest.TestCase):
    def test_incomplete_write(self):
        class Short:
            def write(self, data):
                return len(data) - 1

            def readline(self):
                return b""

        with self.assertRaises(RelayLinkError):
            RelayClient(Short()).read_state(1)

    def test_os_error_from_the_port(self):
        class Broken:
            def write(self, data):
                raise OSError("порт закрыт")

        with self.assertRaises(RelayLinkError):
            RelayClient(Broken()).read_state(1)

    def test_bad_timeout(self):
        with self.assertRaises(ValueError):
            RelayClient(FakeBoard(), timeout=0)


if __name__ == "__main__":
    unittest.main()
