import sys
import unittest
from pathlib import Path
from unittest.mock import Mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from main import SmartHomeController


class RuleRegressionTests(unittest.TestCase):
    def setUp(self):
        self.app = SmartHomeController.__new__(SmartHomeController)
        self.app.rules = [{
            "device": "lamp",
            "action": "turn_on",
            "temperature": ">18",
            "timer": 1,
        }]
        self.app.sensors = {"temperature": 25}
        self.app.time_of_day = "day"
        self.app.rule_states = {}
        self.app.active_actions = {}
        self.app.add_log_entry = Mock()
        self.app.start_timer = Mock()

    def test_constant_true_does_not_repeat_action_or_timer(self):
        first = self.app.check_rules()
        second = self.app.check_rules()
        third = self.app.check_rules()

        self.assertEqual(len(first), 1)
        self.assertEqual(second, [])
        self.assertEqual(third, [])
        self.app.start_timer.assert_called_once()

    def test_false_to_true_transition_triggers_again(self):
        self.app.check_rules()

        self.app.sensors["temperature"] = 10
        self.assertEqual(self.app.check_rules(), [])

        self.app.sensors["temperature"] = 25
        result = self.app.check_rules()

        self.assertEqual(len(result), 1)
        self.assertEqual(self.app.start_timer.call_count, 2)

    def test_timer_is_not_restarted_while_condition_stays_true(self):
        for _ in range(5):
            self.app.check_rules()

        self.assertEqual(self.app.start_timer.call_count, 1)


if __name__ == "__main__":
    unittest.main()
