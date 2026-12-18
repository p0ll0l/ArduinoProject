"""Тесты логики правил. Запуск из корня репозитория:

    python -m unittest discover -s desktop/tests -v

или (если установлен pytest):  pytest desktop/tests
"""

import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from rules_engine import (  # noqa: E402
    condition_matches,
    conditions_can_overlap,
    find_conflicts,
    parse_condition,
    rule_matches,
    rules_conflict,
)

SENSORS = {"temperature": 26.0, "humidity": 55.0, "light": 40, "motion": True}


def rule(device="вентилятор", action="включить", **conditions):
    return {"device": device, "action": action, **conditions}


class ConditionTests(unittest.TestCase):
    def test_operators(self):
        cases = [
            (">25", 25.1, True), (">25", 25, False),
            (">=25", 25, True), ("<25", 24.9, True), ("<25", 25, False),
            ("<=25", 25, True), ("=25", 25, True), ("=25", 25.1, False),
            ("> -5", -4.5, True),
        ]
        for text, value, expected in cases:
            with self.subTest(condition=text, value=value):
                self.assertEqual(condition_matches(text, value), expected)

    def test_nonfinite_readings_never_match(self):
        for value in (float("nan"), "NaN", float("inf"), float("-inf")):
            for operator in (">", ">=", "<", "<=", "="):
                with self.subTest(value=value, operator=operator):
                    self.assertFalse(condition_matches(operator + "65", value))

    def test_humidity_requires_valid_reading_above_threshold(self):
        sample = rule(humidity=">65")
        for value, expected in ((float("nan"), False), (65.0, False), (65.1, True)):
            with self.subTest(value=value):
                self.assertEqual(rule_matches(sample, {"humidity": value}, "день"), expected)

    def test_broken_condition_is_not_met(self):
        # Битое условие не должно включать прибор.
        for text in ["", "abc", ">", "25", ">>5", None]:
            with self.subTest(condition=text):
                self.assertFalse(condition_matches(text, 10))

    def test_parse_condition_rejects_garbage(self):
        with self.assertRaises(ValueError):
            parse_condition("больше 25")


class MissingReadingTests(unittest.TestCase):
    """Плата передаёт NA, если датчик отказал. Правила не должны падать."""

    def test_none_reading_does_not_match_and_does_not_raise(self):
        self.assertFalse(condition_matches(">25", None))

    def test_missing_or_none_sensor_makes_rule_not_match(self):
        r = rule(temperature=">25")
        self.assertFalse(rule_matches(r, {"humidity": 50.0, "light": 1, "motion": False}, "день"))
        self.assertFalse(rule_matches(r, {**SENSORS, "temperature": None}, "день"))

    def test_motion_rule_without_a_motion_sensor_does_not_match_and_does_not_raise(self):
        # Реальная плата не передаёт движение: ключа "motion" в показаниях нет.
        readings = {"temperature": 20.0, "humidity": 50.0, "light": 10}
        self.assertFalse(rule_matches(rule(motion=True), readings, "день"))
        self.assertFalse(rule_matches(rule(motion=False), readings, "день"))
        self.assertFalse(rule_matches(rule(motion=True), {**readings, "motion": None}, "день"))

    def test_rule_on_working_sensor_still_matches_when_another_sensor_failed(self):
        r = rule(humidity=">40")
        self.assertTrue(rule_matches(r, {**SENSORS, "temperature": None}, "день"))


class RuleMatchesTests(unittest.TestCase):
    def test_all_conditions_must_hold(self):
        r = rule(temperature=">25", humidity="<60", time_of_day="день")
        self.assertTrue(rule_matches(r, SENSORS, "день"))
        self.assertFalse(rule_matches(r, SENSORS, "ночь"))
        self.assertFalse(rule_matches(r, {**SENSORS, "humidity": 70.0}, "день"))

    def test_motion_true_and_false(self):
        self.assertTrue(rule_matches(rule(motion=True), SENSORS, "день"))
        self.assertFalse(rule_matches(rule(motion=False), SENSORS, "день"))
        self.assertTrue(rule_matches(rule(motion=False), {**SENSORS, "motion": False}, "день"))

    def test_rule_without_conditions_always_matches(self):
        self.assertTrue(rule_matches(rule(), SENSORS, "ночь"))


class ConflictTests(unittest.TestCase):
    def test_opposite_actions_with_overlapping_ranges_conflict(self):
        a = rule(action="включить", temperature=">25")
        b = rule(action="выключить", temperature="<30")
        self.assertTrue(rules_conflict(a, b))

    def test_disjoint_ranges_do_not_conflict(self):
        a = rule(action="включить", temperature=">25")
        b = rule(action="выключить", temperature="<20")
        self.assertFalse(rules_conflict(a, b))

    def test_boundary_value_counts_only_if_both_sides_include_it(self):
        self.assertFalse(conditions_can_overlap(rule(temperature=">25"), rule(temperature="<=25")))
        self.assertTrue(conditions_can_overlap(rule(temperature=">=25"), rule(temperature="<=25")))

    def test_different_time_of_day_does_not_conflict(self):
        a = rule(action="включить", time_of_day="день")
        b = rule(action="выключить", time_of_day="ночь")
        self.assertFalse(rules_conflict(a, b))

    def test_same_action_or_other_device_is_not_a_conflict(self):
        base = rule(action="включить", temperature=">25")
        self.assertFalse(rules_conflict(base, rule(action="включить", temperature=">20")))
        self.assertFalse(rules_conflict(base, rule(device="обогреватель", action="выключить")))

    def test_find_conflicts_reports_indices_and_conditions(self):
        rules = [
            rule(action="включить", temperature=">25"),
            rule(device="освещение", action="включить"),
            rule(action="выключить", temperature="<30", humidity=">40"),
        ]
        self.assertEqual(find_conflicts(rules), [(0, 2, ["температура", "влажность"])])


if __name__ == "__main__":
    unittest.main()
