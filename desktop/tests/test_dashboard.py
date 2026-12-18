"""Проверки панели уведомлений. Для графических тестов нужен дисплей Tk."""
import sys
import unittest
from datetime import datetime, timedelta, timezone
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from alert_demo import demo_alerts
from notifications import HIGH, LINK_LOST, LINK_RESTORED, NORMAL
from readings_source import open_source
from settings_service import Settings


class ExamplesTests(unittest.TestCase):
    def test_examples_are_labelled_and_end_in_recovery(self):
        events = list(demo_alerts())
        self.assertEqual([a.kind for a in events],
                         [HIGH, NORMAL, HIGH, NORMAL, LINK_LOST, LINK_RESTORED])
        self.assertTrue(all(a.message.startswith("Демо · ") for a in events))
        self.assertEqual([a.metric for a in events[:4]],
                         ["temperature", "temperature", "humidity", "humidity"])


class DashboardTests(unittest.TestCase):
    def setUp(self):
        try:
            import tkinter as tk
        except ImportError:
            self.skipTest("Tk не установлен")
        try:
            self.root = tk.Tk()
        except tk.TclError as error:
            self.skipTest(str(error))
        self.addCleanup(self.root.destroy)
        # Следующий набор тестов подменяет tkinter своей заглушкой.
        for name in ("dashboard", "ui_arduino"):
            self.addCleanup(sys.modules.pop, name, None)
        from dashboard import Dashboard, install
        install(self.root)
        self.tab = Dashboard(self.root, tk.Frame(self.root), open_source(demo=True))

    def test_clear_does_not_reset_active_alarm(self):
        tab = self.tab
        tab.configure(Settings(high=18), None)
        self.assertEqual(tab.alerts.size(), 1)
        tab.clear_button.invoke()
        tab.refresh()
        self.assertEqual(tab.alerts.size(), 0)
        self.assertIn("активные", tab.headline.cget("text"))
        self.assertEqual(tab.thresholds.state("temperature"), HIGH)

    def test_demo_cancellation_does_not_change_measurements(self):
        tab = self.tab
        before = tab.reading
        tab.demo_button.invoke()
        self.assertIsNotNone(tab.demo_job)
        self.assertIn("Демо", tab.alerts.get(0))
        tab.clear_button.invoke()
        self.assertIsNone(tab.demo_job)
        self.assertEqual(tab.reading, before)
        self.assertEqual(tab.headline.cget("text"), "Всё в порядке")

    def test_missing_and_stale_data_after_clear(self):
        tab = self.tab
        tab._show(None, None)
        self.assertIn("Ожидаем", tab.headline.cget("text"))
        tab._show(tab.source.latest(), datetime.now(timezone.utc) - timedelta(minutes=5))
        tab.clear_alerts()
        self.assertIn("Нет связи", tab.headline.cget("text"))
        tab.refresh()
        self.assertIn("восстановлена", tab.alerts.get(0))

    def test_read_error_and_real_source_do_not_offer_synthetic_events(self):
        tab = self.tab
        tab.info.kind = "sqlite"
        tab.toggle_demo()
        self.assertIsNone(tab.demo_job)
        tab.source.latest = lambda: 1 / 0
        tab.refresh()
        self.assertIn("Не удалось", tab.headline.cget("text"))
