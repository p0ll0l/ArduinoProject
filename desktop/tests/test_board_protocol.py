"""Тесты протокола реле. Запуск из корня репозитория:

    python -m unittest discover -s desktop/tests -v

Примеры команд и ответов взяты из receiver/RELAYS.md.
"""

import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import board_protocol as bp  # noqa: E402


class BuildCommandTests(unittest.TestCase):
    def test_commands_match_the_protocol_table(self):
        cases = [
            (bp.read_state(41, 1), b"RC:41:1:G\n"),
            (bp.set_humidity_above(42, 1, 50, 50), b"RC:42:1:S:H:50:50\n"),
            (bp.set_light_above(43, 2, 100, 100), b"RC:43:2:S:B:100:100\n"),
            (bp.set_light_below(44, 2, 250, 350), b"RC:44:2:S:L:250:350\n"),
            (bp.set_schedule(45, 2, 1900, 2300), b"RC:45:2:S:S:1900:2300\n"),
            (bp.clear_rule(46, 1), b"RC:46:1:S:X:0:0\n"),
            (bp.manual_on(47, 1, 30), b"RC:47:1:M:30\n"),
            (bp.force_off(48, 1), b"RC:48:1:O\n"),
            (bp.auto(49, 1), b"RC:49:1:A\n"),
        ]
        for actual, expected in cases:
            with self.subTest(expected=expected):
                self.assertEqual(actual, expected)

    def test_schedule_across_midnight_is_allowed(self):
        self.assertEqual(bp.set_schedule(1, 1, 2200, 600), b"RC:1:1:S:S:2200:600\n")

    def test_bad_id_or_channel(self):
        for command_id, channel in [(0, 1), (65536, 1), (True, 1), (1, 0), (1, 3), (1, True), (1, 1.0)]:
            with self.subTest(command_id=command_id, channel=channel):
                with self.assertRaises(bp.ProtocolError):
                    bp.read_state(command_id, channel)

    def test_values_the_firmware_would_reject(self):
        bad = [
            lambda: bp.set_humidity_above(1, 1, 101, 50),   # влажность больше 100
            lambda: bp.set_humidity_above(1, 1, 50, 60),    # off больше on
            lambda: bp.set_light_above(1, 1, 1024, 0),      # за пределами АЦП
            lambda: bp.set_light_above(1, 1, 100, 200),     # off больше on
            lambda: bp.set_light_below(1, 1, 300, 300),     # нужно on < off
            lambda: bp.set_light_below(1, 1, 400, 300),
            lambda: bp.set_schedule(1, 1, 2400, 100),       # нет 24:00
            lambda: bp.set_schedule(1, 1, 1260, 1300),      # 12:60 не бывает
            lambda: bp.set_schedule(1, 1, 900, 900),        # начало равно концу
            lambda: bp.manual_on(1, 1, 0),
            lambda: bp.manual_on(1, 1, 3601),
            lambda: bp.manual_on(1, 1, 1.5),
        ]
        for build in bad:
            with self.subTest():
                with self.assertRaises(bp.ProtocolError):
                    build()

    def test_command_ids_wrap_around(self):
        ids = bp.CommandIds(start=65535)
        self.assertEqual([ids.next(), ids.next(), ids.next()], [65535, 1, 2])


class ParseReplyTests(unittest.TestCase):
    def test_state_reply(self):
        reply = bp.parse_reply(b"RELAY:42:1:0:A:H:50:50:0\r\n")
        self.assertEqual(reply, bp.RelayState(42, 1, False, "A", "H", 50, 50, "0"))

    def test_state_reply_with_output_on_and_unset_level(self):
        reply = bp.parse_reply("RELAY:7:2:1:M:X:0:0:?")
        self.assertTrue(reply.output_on)
        self.assertEqual((reply.mode, reply.level), ("M", "?"))

    def test_error_reply(self):
        self.assertEqual(bp.parse_reply(b"RELAYERR:42:ARG"), bp.RelayError(42, "ARG"))

    def test_other_lines_are_not_relay_replies(self):
        lines = [b"READY", b"SD BEGIN", b"DATA:5-1;T:23.4;H:48.2;L:620;CO:310;DT:NO_RTC", b""]
        for line in lines:
            with self.subTest(line=line):
                self.assertIsNone(bp.parse_reply(line))

    def test_damaged_relay_lines_raise(self):
        damaged = [
            b"RELAY:42:1:0:A:H:50:50",        # обрезана
            b"RELAY:42:1:0:A:H:50:50:0:9",    # лишнее поле
            b"RELAY:x:1:0:A:H:50:50:0",       # id не число
            b"RELAY:42:3:0:A:H:50:50:0",      # канала 3 нет
            b"RELAY:42:1:2:A:H:50:50:0",      # выход не 0 и не 1
            b"RELAY:42:1:0:Z:H:50:50:0",      # неизвестный режим
            b"RELAY:42:1:0:A:Q:50:50:0",      # неизвестный тип правила
            b"RELAYERR:42",                    # нет кода ошибки
            b"RELAY:42:1:0:A:H:50:50:\xff",   # не ASCII
        ]
        damaged.extend(["RELAYERR:²:ARG", "RELAY:²:1:0:A:H:50:50:0"])
        for line in damaged:
            with self.subTest(line=line):
                with self.assertRaises(bp.ProtocolError):
                    bp.parse_reply(line)

    def test_is_reply_to_checks_id_and_channel(self):
        reply = bp.parse_reply("RELAY:42:1:0:A:H:50:50:0")
        self.assertTrue(bp.is_reply_to(reply, 42, 1))
        self.assertFalse(bp.is_reply_to(reply, 42, 2))   # чужой канал
        self.assertFalse(bp.is_reply_to(reply, 43, 1))   # чужой id
        error = bp.parse_reply("RELAYERR:42:ARG")
        self.assertTrue(bp.is_reply_to(error, 42, 1))    # у ошибки канала нет
        self.assertFalse(bp.is_reply_to(error, 41, 1))


if __name__ == "__main__":
    unittest.main()
