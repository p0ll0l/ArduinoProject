"""Тесты уведомлений. Запуск из корня репозитория:

    python -m unittest discover -s desktop/tests -v
"""

import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from notifications import (  # noqa: E402
    HIGH, LINK_LOST, LINK_RESTORED, LOW, NORMAL,
    LinkMonitor, ThresholdMonitor, Threshold,
)


def feed(monitor, metric, values):
    """Подать ряд показаний, вернуть виды уведомлений по каждому шагу."""
    return [[a.kind for a in monitor.update({metric: value})] for value in values]


class ThresholdTests(unittest.TestCase):
    def test_alert_is_sent_once_when_the_limit_is_crossed(self):
        monitor = ThresholdMonitor({"temperature": Threshold(high=25)})
        steps = feed(monitor, "temperature", [24, 25, 26, 27, 30])
        # 25 ровно на границе, не превышение; дальше одно уведомление, без повторов
        self.assertEqual(steps, [[], [], [HIGH], [], []])

    def test_returning_to_normal_needs_the_margin(self):
        monitor = ThresholdMonitor({"temperature": Threshold(high=25, margin=2)})
        steps = feed(monitor, "temperature", [26, 24, 23.5, 23, 26])
        # 24 и 23.5 ещё внутри запаса; нормой считается 23 и ниже; потом снова превышение
        self.assertEqual(steps, [[HIGH], [], [], [NORMAL], [HIGH]])

    def test_without_margin_normal_comes_as_soon_as_value_is_back(self):
        monitor = ThresholdMonitor({"humidity": Threshold(high=70)})
        self.assertEqual(feed(monitor, "humidity", [71, 70, 71]), [[HIGH], [NORMAL], [HIGH]])

    def test_low_limit(self):
        monitor = ThresholdMonitor({"temperature": Threshold(low=10, margin=1)})
        steps = feed(monitor, "temperature", [12, 9, 10.5, 11, 8])
        self.assertEqual(steps, [[], [LOW], [], [NORMAL], [LOW]])

    def test_both_limits_and_a_jump_across_the_range(self):
        monitor = ThresholdMonitor({"temperature": Threshold(low=10, high=25)})
        steps = feed(monitor, "temperature", [30, 5, 15])
        # из «выше» сразу в «ниже»: одно уведомление о текущем состоянии
        self.assertEqual(steps, [[HIGH], [LOW], [NORMAL]])

    def test_missing_reading_changes_nothing(self):
        monitor = ThresholdMonitor({"temperature": Threshold(high=25)})
        monitor.update({"temperature": 30})
        self.assertEqual(monitor.update({"temperature": None}), [])
        self.assertEqual(monitor.update({}), [])
        # состояние «выше» сохранилось: повторного уведомления нет
        self.assertEqual(monitor.update({"temperature": 31}), [])
        self.assertEqual([a.kind for a in monitor.update({"temperature": 20})], [NORMAL])

    def test_metrics_without_threshold_are_ignored(self):
        monitor = ThresholdMonitor({"temperature": Threshold(high=25)})
        self.assertEqual(monitor.update({"motion": True, "light": 900, "temperature": 20}), [])

    def test_independent_metrics_in_one_update(self):
        monitor = ThresholdMonitor({"temperature": Threshold(high=25), "co": Threshold(high=500)})
        alerts = monitor.update({"temperature": 30, "co": 600}, at=12.5)
        self.assertEqual([(a.metric, a.kind, a.at) for a in alerts],
                         [("temperature", HIGH, 12.5), ("co", HIGH, 12.5)])

    def test_message_names_the_value_and_the_limit(self):
        monitor = ThresholdMonitor({"temperature": Threshold(high=25)})
        (alert,) = monitor.update({"temperature": 26.5})
        for part in ("Температура", "26.5", "25", "выше порога", "°C"):
            self.assertIn(part, alert.message)
        self.assertEqual((alert.metric, alert.value), ("temperature", 26.5))

    def test_co_is_labelled_as_adc_counts(self):
        monitor = ThresholdMonitor({"co": Threshold(high=500)})
        (alert,) = monitor.update({"co": 700})
        self.assertIn("отсчёты АЦП", alert.message)

    def test_invalid_thresholds_are_rejected(self):
        for bad in (dict(), dict(low=30, high=20), dict(low=20, high=20), dict(high=10, margin=-1)):
            with self.subTest(bad=bad):
                with self.assertRaises(ValueError):
                    Threshold(**bad)


class LinkMonitorTests(unittest.TestCase):
    def test_no_alert_until_the_timeout_passes(self):
        link = LinkMonitor(timeout=30, started_at=0)
        self.assertEqual(link.check(30), [])        # ровно 30 с ещё не потеря
        self.assertEqual([a.kind for a in link.check(31)], [LINK_LOST])

    def test_loss_is_reported_once(self):
        link = LinkMonitor(timeout=30, started_at=0)
        link.check(31)
        self.assertEqual(link.check(60), [])
        self.assertTrue(link.lost)

    def test_packets_keep_the_link_alive(self):
        link = LinkMonitor(timeout=30, started_at=0)
        for now in (10, 20, 30, 40, 50):
            self.assertEqual(link.packet_received(now), [])
            self.assertEqual(link.check(now + 1), [])
        self.assertEqual(link.last_packet, 50)

    def test_restore_and_lose_again(self):
        link = LinkMonitor(timeout=30, started_at=0)
        link.check(31)
        self.assertEqual([a.kind for a in link.packet_received(40)], [LINK_RESTORED])
        self.assertFalse(link.lost)
        self.assertEqual(link.check(60), [])
        self.assertEqual([a.kind for a in link.check(71)], [LINK_LOST])

    def test_longer_timeout_for_rare_packets_in_battery_mode(self):
        link = LinkMonitor(timeout=30, started_at=0)
        link.packet_received(10)
        link.set_timeout(300)
        self.assertEqual(link.check(200), [])
        self.assertEqual([a.kind for a in link.check(311)], [LINK_LOST])

    def test_bad_timeout(self):
        with self.assertRaises(ValueError):
            LinkMonitor(timeout=0, started_at=0)
        with self.assertRaises(ValueError):
            LinkMonitor(timeout=30, started_at=0).set_timeout(-5)


if __name__ == "__main__":
    unittest.main()
