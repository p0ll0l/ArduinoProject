"""Тесты формы правила для платы. Запуск из корня репозитория:

    python -m unittest discover -s desktop/tests -v
"""

import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from rule_form import KIND_BY_TITLE, KINDS, parse_rule_form  # noqa: E402
from rule_planner import BoardRule  # noqa: E402


class ParseRuleFormTests(unittest.TestCase):
    def test_all_defaults_are_accepted_by_the_protocol(self):
        for kind, (_title, _on, _off, (on, off)) in KINDS.items():
            with self.subTest(kind=kind):
                self.assertEqual(parse_rule_form(1, kind, on, off).kind, kind)

    def test_humidity_and_light(self):
        self.assertEqual(parse_rule_form(1, "H", "65", "60"), BoardRule(1, "H", 65, 60))
        self.assertEqual(parse_rule_form(2, "B", " 100 ", "100"), BoardRule(2, "B", 100, 100))
        self.assertEqual(parse_rule_form(2, "L", "250", "350"), BoardRule(2, "L", 250, 350))

    def test_schedule_accepts_colon_or_plain_digits(self):
        self.assertEqual(parse_rule_form(1, "S", "18:00", "23:30"), BoardRule(1, "S", 1800, 2330))
        self.assertEqual(parse_rule_form(1, "S", "900", "1700"), BoardRule(1, "S", 900, 1700))
        self.assertEqual(parse_rule_form(1, "S", "22:00", "6:00"), BoardRule(1, "S", 2200, 600))

    def test_messages_are_in_russian_and_name_the_field(self):
        cases = [("H", "", "60", "Включить при"), ("H", "65", "abc", "Выключить при"),
                 ("H", "6.5", "60", "целое число"), ("S", "25:00", "23:00", "Плата не примет"),
                 ("S", "6pm", "23:00", "ЧЧ:ММ"), ("H", "50", "60", "Плата не примет"),
                 ("L", "300", "300", "Плата не примет"), ("H", "101", "50", "Плата не примет")]
        for kind, on, off, fragment in cases:
            with self.subTest(kind=kind, on=on, off=off):
                with self.assertRaises(ValueError) as caught:
                    parse_rule_form(1, kind, on, off)
                self.assertIn(fragment, str(caught.exception))

    def test_unknown_kind(self):
        with self.assertRaises(ValueError):
            parse_rule_form(1, "Z", "1", "1")

    def test_titles_map_back_to_kinds(self):
        self.assertEqual({KIND_BY_TITLE[v[0]] for v in KINDS.values()}, set(KINDS))


if __name__ == "__main__":
    unittest.main()
