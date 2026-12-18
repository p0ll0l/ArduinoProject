"""Тесты раскладки правил: плата или ПК. Запуск из корня репозитория:

    python -m unittest discover -s desktop/tests -v
"""

import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from rule_planner import BoardRule, PcRule, command_for, plan_rule, plan_rules  # noqa: E402

CHANNELS = {"вентилятор": 1, "освещение": 2}


def rule(device="вентилятор", action="включить", **extra):
    return {"device": device, "action": action, **extra}


class BoardRulesTests(unittest.TestCase):
    def test_humidity_above_matches_the_stand_example(self):
        plan = plan_rule(rule(humidity=">50"), CHANNELS)
        self.assertEqual(plan, BoardRule(1, "H", 50, 50))
        self.assertEqual(command_for(plan, 42), b"RC:42:1:S:H:50:50\n")

    def test_humidity_with_hysteresis(self):
        # RELAYS.md: «humidity 65 60: включить при >=65%, выключить при <=60%»
        plan = plan_rule(rule(humidity=">=65", hysteresis=5), CHANNELS)
        self.assertEqual(plan, BoardRule(1, "H", 65, 60))

    def test_light_above(self):
        plan = plan_rule(rule(device="освещение", light=">100"), CHANNELS)
        self.assertEqual(plan, BoardRule(2, "B", 100, 100))
        self.assertEqual(command_for(plan, 43), b"RC:43:2:S:B:100:100\n")

    def test_light_above_or_equal_is_exact_for_integer_readings(self):
        # показание >= 100 то же самое, что показание > 99
        self.assertEqual(plan_rule(rule(light=">=100"), CHANNELS), BoardRule(1, "B", 99, 99))

    def test_light_below(self):
        # показание < 250: включить при <=249, выключить, когда стало >=250
        self.assertEqual(plan_rule(rule(light="<250"), CHANNELS), BoardRule(1, "L", 249, 250))
        self.assertEqual(plan_rule(rule(light="<=250"), CHANNELS), BoardRule(1, "L", 250, 251))

    def test_light_hysteresis_widens_the_gap(self):
        self.assertEqual(plan_rule(rule(light="<250", hysteresis=100), CHANNELS),
                         BoardRule(1, "L", 249, 350))
        self.assertEqual(plan_rule(rule(light=">100", hysteresis=20), CHANNELS),
                         BoardRule(1, "B", 100, 80))

    def test_time_of_day_becomes_schedule(self):
        cases = {"утро": (600, 1200), "день": (1200, 1800),
                 "вечер": (1800, 2300), "ночь": (2300, 600)}
        for name, (start, end) in cases.items():
            with self.subTest(time=name):
                self.assertEqual(plan_rule(rule(time_of_day=name), CHANNELS),
                                 BoardRule(1, "S", start, end))
        night = plan_rule(rule(time_of_day="ночь"), CHANNELS)
        self.assertEqual(command_for(night, 5), b"RC:5:1:S:S:2300:600\n")

    def test_every_board_plan_is_accepted_by_the_protocol(self):
        samples = [rule(humidity=">50"), rule(light="<250"), rule(light=">=1"),
                   rule(time_of_day="вечер")]
        for sample in samples:
            plan = plan_rule(sample, CHANNELS)
            self.assertIsInstance(plan, BoardRule)
            command_for(plan, 1)  # не бросает ProtocolError


class PcOnlyRulesTests(unittest.TestCase):
    def assert_pc(self, sample, expected_channel=1, channels=CHANNELS):
        plan = plan_rule(sample, channels)
        self.assertIsInstance(plan, PcRule, plan)
        self.assertEqual(plan.channel, expected_channel)
        self.assertTrue(plan.reason)
        return plan

    def test_sensors_the_board_has_no_rules_for(self):
        self.assert_pc(rule(temperature=">25"))
        self.assert_pc(rule(motion=True))
        self.assert_pc(rule(motion=False))

    def test_turn_off_action_and_timer(self):
        self.assert_pc(rule(action="выключить", humidity="<40"))
        self.assert_pc(rule(humidity=">50", timer=30))

    def test_more_than_one_condition_or_none(self):
        self.assert_pc(rule(humidity=">50", time_of_day="вечер"))
        self.assert_pc(rule())

    def test_operators_the_board_cannot_express(self):
        self.assert_pc(rule(humidity="<40"))
        self.assert_pc(rule(humidity="=50"))
        self.assert_pc(rule(light="=100"))
        self.assert_pc(rule(humidity=">65.5"))       # пороги целые
        self.assert_pc(rule(humidity=">=65"))        # без гистерезиса «>=» не точное

    def test_strict_humidity_with_hysteresis_stays_on_pc(self):
        strict = rule(humidity=">65", hysteresis=5)
        self.assert_pc(strict)
        # Непереносимое правило не занимает канал для следующего правила.
        plans = plan_rules([strict, rule(humidity=">=65", hysteresis=5)], CHANNELS)
        self.assertIsInstance(plans[0], PcRule)
        self.assertEqual(command_for(plans[1], 1), b"RC:1:1:S:H:65:60\n")
        self.assertEqual(plan_rule(rule(humidity=">65"), CHANNELS), BoardRule(1, "H", 65, 65))

    def test_bad_hysteresis(self):
        for bad in (-1, 2.5, "5", True):
            with self.subTest(hysteresis=bad):
                self.assert_pc(rule(humidity=">50", hysteresis=bad))
        self.assert_pc(rule(time_of_day="вечер", hysteresis=5))

    def test_values_the_firmware_would_reject(self):
        self.assert_pc(rule(light=">=0"))      # порог получился бы -1
        self.assert_pc(rule(humidity=">101"))  # влажность не больше 100
        self.assert_pc(rule(light="<0"))       # ниже нуля не бывает
        self.assert_pc(rule(light=">2000"))    # вне диапазона АЦП

    def test_unknown_time_of_day_and_garbage_condition(self):
        self.assert_pc(rule(time_of_day="полдень"))
        self.assert_pc(rule(humidity="много"))

    def test_device_without_relay_channel(self):
        plan = self.assert_pc(rule(device="кондиционер", humidity=">50"), expected_channel=None)
        self.assertIn("не привязано", plan.reason)


class PlanRulesTests(unittest.TestCase):
    def test_one_board_rule_per_channel_first_wins(self):
        rules = [rule(humidity=">50"), rule(light="<250"), rule(device="освещение", light=">100")]
        plans = plan_rules(rules, CHANNELS)
        self.assertEqual(plans[0], BoardRule(1, "H", 50, 50))
        self.assertIsInstance(plans[1], PcRule)
        self.assertIn("№1", plans[1].reason)
        self.assertEqual(plans[1].channel, 1)
        self.assertEqual(plans[2], BoardRule(2, "B", 100, 100))

    def test_pc_rule_does_not_take_the_channel(self):
        rules = [rule(temperature=">25"), rule(humidity=">50")]
        plans = plan_rules(rules, CHANNELS)
        self.assertIsInstance(plans[0], PcRule)
        self.assertEqual(plans[1], BoardRule(1, "H", 50, 50))

    def test_empty_list(self):
        self.assertEqual(plan_rules([], CHANNELS), [])


if __name__ == "__main__":
    unittest.main()
