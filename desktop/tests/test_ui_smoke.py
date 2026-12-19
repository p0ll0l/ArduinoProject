"""Проверка вкладок на заглушке tkinter (см. tk_stub.py). Запуск из корня репозитория:

    python -m unittest discover -s desktop/tests -v

Заглушка ловит ошибки Python, но не проверяет параметры настоящего Tk: внешний вид окон
смотрят глазами.
"""

import sys
import time
import unittest
from datetime import datetime, timedelta, timezone
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
sys.path.insert(0, str(Path(__file__).resolve().parent))

import tk_stub  # noqa: E402
from readings_service import Reading  # noqa: E402
from readings_source import DemoSource, SourceInfo, open_source  # noqa: E402


def reading(temperature=23.4, humidity=48.2, light=620, co=310, from_rtc=True, minutes_ago=0, now=None):
    when = (now or datetime.now()).replace(microsecond=0) - timedelta(minutes=minutes_ago)
    return Reading("d", "1-1", when, from_rtc, when.astimezone(timezone.utc),
                   temperature, humidity, light, co)


class FixedSource:
    def __init__(self, latest=None, last=None, history=(), error=None):
        self._latest, self._last, self._history, self._error = latest, last, list(history), error
        self.selected = None

    def devices(self): return ["d1", "d2"]
    def select(self, name): self.selected = name

    def latest(self):
        if self._error:
            raise RuntimeError(self._error)
        return self._latest

    def last_received_at(self):
        return self._last

    def history(self, start, end, limit=50000):
        if self._error:
            raise RuntimeError(self._error)
        return [r for r in self._history if start <= r.time < end]


def info_for(source, kind="sqlite", problems=()):
    return SourceInfo(source, kind, "тестовая база", list(problems))


class UiSmokeBase(unittest.TestCase):
    def setUp(self):
        self._restore = tk_stub.install()
        self.addCleanup(self._restore)
        import tkinter as tk
        from tkinter import ttk
        import ui_arduino
        self.tk, self.ttk, self.ui = tk, ttk, ui_arduino
        self.root = tk.Tk()
        self.parent = ttk.Frame(self.root)


class ReadingsTabTests(UiSmokeBase):
    def tab(self, source, **kw):
        return self.ui.ReadingsTab(self.root, self.parent, info_for(source, **kw))

    def test_demo_source_fills_cards_and_shows_connection(self):
        tab = self.ui.ReadingsTab(self.root, self.parent, open_source(demo=True))
        values = {title: v.get() for title, (v, _n, _l) in tab.card_vars.items()}
        self.assertTrue(values["Температура"].endswith("°C"))
        self.assertTrue(values["Влажность"].endswith("%"))
        self.assertTrue(tab.link_var.get().startswith("● Связь есть"))

    def test_unavailable_sensors_and_analog_zero(self):
        source = FixedSource(reading(temperature=None, humidity=None, light=0), datetime.now(timezone.utc))
        tab = self.tab(source)
        self.assertEqual(tab.card_vars["Температура"][0].get(), "н/д")
        self.assertIn("NA", tab.card_vars["Влажность"][1].get())
        self.assertEqual(tab.card_vars["Освещённость"][0].get(), "0")

    def test_record_without_rtc_shows_received_time(self):
        tab = self.tab(FixedSource(reading(from_rtc=False), datetime.now(timezone.utc)))
        self.assertIn("Время замера неизвестно", tab.time_var.get())

    def test_threshold_alert_once_and_return_to_normal(self):
        source = FixedSource(reading(temperature=35.0), datetime.now(timezone.utc))
        tab = self.tab(source)
        self.assertTrue(any("выше порога" in line for line in tab.alerts.lines))
        count = len(tab.alerts.lines)
        tab.refresh()
        self.assertEqual(len(tab.alerts.lines), count)      # без повторов
        source._latest = reading(temperature=22.0)
        tab.refresh()
        self.assertIn("снова в норме", tab.alerts.lines[0])

    def test_lost_and_restored_link(self):
        recent = datetime.now(timezone.utc)
        source = FixedSource(reading(), recent)
        tab = self.tab(source)
        tab.link.last_packet = tab.link.last_packet - 100
        source._last = recent - timedelta(seconds=100)
        tab.refresh()
        self.assertTrue(tab.link_var.get().startswith("● Нет связи"))
        self.assertTrue(any("Нет данных" in line for line in tab.alerts.lines))
        source._last = datetime.now(timezone.utc)
        tab.refresh()
        self.assertTrue(tab.link_var.get().startswith("● Связь есть"))
        self.assertIn("восстановлена", tab.alerts.lines[0])

    def test_old_packet_on_start_and_after_switch(self):
        old = datetime.now(timezone.utc) - timedelta(minutes=5)
        source = FixedSource(reading(), old)
        tab = self.tab(source)
        self.assertIn("Нет связи", tab.link_var.get())
        tab.refresh()
        self.assertEqual(len(tab.alerts.lines), 1)
        history = self.ui.HistoryTab(self.root, self.parent, source)
        tab.on_change = history.reload
        source._history = [reading()]
        source._last = datetime.now(timezone.utc)
        tab.device_var.set("d2")
        tab._device_changed()
        self.assertEqual(len(history.table.rows), 1)
        self.assertIn("Связь есть", tab.link_var.get())
        self.assertFalse(tab.alerts.lines)

    def test_new_limits_and_popup_toggle(self):
        from settings_service import Settings
        source = FixedSource(reading(), datetime.now(timezone.utc))
        tab = self.tab(source)
        events = []
        tab.configure(Settings(high=20), lambda name, alerts: events.append(name))
        tab.refresh()
        self.assertEqual(events, ["d1"])
        tab.configure(Settings(high=20, popups=False), None)
        source._latest = reading(temperature=18)
        tab.refresh()
        self.assertEqual(events, ["d1"])
        self.assertIn("снова в норме", tab.alerts.lines[0])

    def test_read_error_is_shown_not_raised(self):
        tab = self.tab(FixedSource(error="database is locked"))
        self.assertIn("Ошибка чтения данных: database is locked", tab.link_var.get())

    def test_no_data_in_the_source(self):
        tab = self.tab(FixedSource())
        self.assertEqual(tab.card_vars["Температура"][0].get(), "н/д")
        self.assertIn("Нет данных", tab.link_var.get())

    def test_device_choice_is_passed_to_the_source(self):
        source = FixedSource(reading(), datetime.now(timezone.utc))
        tab = self.tab(source)
        tab.device_var.set("d2")
        tab._device_changed()
        self.assertEqual(source.selected, "d2")

    def test_periodic_refresh_keeps_running(self):
        tab = self.ui.ReadingsTab(self.root, self.parent, open_source(demo=True))
        for _ in range(3):
            self.root.run_after()
        self.assertTrue(tab.link_var.get().startswith("● Связь есть"))

    def test_problems_of_source_selection_are_shown(self):
        # не падает с пояснением, почему выбрано демо
        self.tab(FixedSource(), kind="demo", problems=["PostgreSQL недоступен: нет пароля"])


class HistoryTabTests(UiSmokeBase):
    def setUp(self):
        super().setUp()
        self.now = datetime(2026, 12, 16, 12, 0)
        clock = patch.object(self.ui, "datetime", wraps=datetime)
        clock.start().now.return_value = self.now
        self.addCleanup(clock.stop)

    def tab(self, source):
        return self.ui.HistoryTab(self.root, self.parent, source)

    def test_demo_day_draws_chart_table_and_summary(self):
        tab = self.tab(DemoSource(now_func=lambda: self.now))
        kinds = [item[0] for item in tab.canvas.items]
        self.assertIn("line", kinds)
        self.assertGreater(len(tab.table.rows), 10)
        self.assertIn("Замеров:", tab.stats_var.get())
        self.assertIn("Календарные сутки", tab.label_var.get())

    def test_newest_row_first_and_na_shown(self):
        rows = [reading(minutes_ago=30, temperature=None, humidity=None, now=self.now),
                reading(minutes_ago=10, now=self.now)]
        tab = self.tab(FixedSource(history=rows))
        self.assertEqual(tab.table.rows[0][1], "23,4")
        self.assertEqual(tab.table.rows[1][1], "н/д")

    def test_switching_period_reloads(self):
        tab = self.tab(DemoSource(now_func=lambda: self.now))
        for kind in ("week", "hour", "day"):
            tab.period.set(kind)
            tab.reload()
        self.assertIn("Календарные сутки", tab.label_var.get())

    def test_empty_period_says_zero_and_draws_a_message(self):
        tab = self.tab(FixedSource())
        self.assertIn("Замеров: 0", tab.stats_var.get())
        texts = [i[2].get("text") for i in tab.canvas.items if i[0] == "text"]
        self.assertIn("За выбранный период замеров нет", texts)

    def test_error_is_shown(self):
        tab = self.tab(FixedSource(error="connection lost"))
        self.assertIn("Ошибка чтения данных: connection lost", tab.stats_var.get())

    def test_redraw_on_resize_and_periodic_reload(self):
        tab = self.tab(DemoSource(now_func=lambda: self.now))
        tab.canvas._bindings["<Configure>"](None)
        self.root.run_after()
        self.assertTrue(tab.canvas.items)


def wait(tab, seconds=5.0):
    """Дождаться, пока рабочий поток закончит все команды (опрос как в окне)."""
    deadline = time.monotonic() + seconds
    while time.monotonic() < deadline:
        tab.root.run_after()
        if not tab.pending:
            return
        time.sleep(0.005)
    raise AssertionError("команды не завершились")


def click(button):
    button.options["command"]()


class RelaysTabTests(UiSmokeBase):
    def make(self, rules=(), **service_kw):
        import relay_service
        service_kw.setdefault("timeout", 0.3)
        service_kw.setdefault("demo_sleep", lambda s: time.sleep(0.001))
        self.service = relay_service.RelayService(**service_kw)
        self.addCleanup(self.service.shutdown)
        import ui_relays
        ports = patch.object(ui_relays, "list_ports", return_value=[])
        ports.start()
        self.addCleanup(ports.stop)
        self.tab = ui_relays.RelaysTab(self.root, self.parent, lambda: list(rules), service=self.service,
                                       describe_rule=lambda r: r["device"])
        return self.tab

    def connect_demo(self, tab):
        click(tab.connect_btn)
        wait(tab)
        return tab

    def pill(self, tab, channel):
        return tab.channels[channel]["pill"].get()

    def test_nothing_can_be_sent_before_connecting(self):
        tab = self.make()
        self.assertEqual(tab.write_btn.options["state"], "disabled")
        self.assertTrue(all(b.options["state"] == "disabled" for b in tab.channels[1]["buttons"]))
        self.assertEqual(tab.connect_btn.options["state"], "normal")
        self.assertEqual(tab.status_var.get(), "Не подключено")

    def test_demo_connect_reads_state_and_enables_controls(self):
        tab = self.connect_demo(self.make())
        self.assertEqual(tab.status_var.get(), "Подключено: демо-плата")
        self.assertEqual(self.pill(tab, 1), "ВЫКЛ")
        self.assertIn("автоматически", tab.channels[1]["detail"].get())
        self.assertEqual(tab.write_btn.options["state"], "normal")
        self.assertEqual(tab.connect_btn.options["state"], "disabled")
        self.assertEqual(tab.disconnect_btn.options["state"], "normal")

    def test_manual_off_and_auto(self):
        tab = self.connect_demo(self.make())
        tab.channels[1]["minutes"].set("5")
        click(tab.channels[1]["buttons"][0])
        wait(tab)
        self.assertEqual(self.pill(tab, 1), "ВКЛ")
        self.assertIn("ручное включение", tab.channels[1]["detail"].get())
        self.assertEqual(self.service.board.modes[1], "M")
        click(tab.channels[1]["buttons"][1])          # Выключить
        wait(tab)
        self.assertEqual((self.pill(tab, 1), self.service.board.modes[1]), ("ВЫКЛ", "O"))
        click(tab.channels[1]["buttons"][2])          # Авто
        wait(tab)
        self.assertIn("автоматически", tab.channels[1]["detail"].get())

    def test_bad_minutes_are_rejected_without_sending(self):
        tab = self.connect_demo(self.make())
        sent = len(self.service.board.received)
        for text in ("0", "61", "abc", ""):
            tab.channels[1]["minutes"].set(text)
            click(tab.channels[1]["buttons"][0])
        self.assertEqual(len(self.service.board.received), sent)
        self.assertIn("от 1 до 60", tab.log.lines[0])

    def test_write_rule_from_the_form_is_confirmed_by_the_board(self):
        tab = self.connect_demo(self.make())
        tab.rule_channel.set("2")
        tab.rule_kind.set("Освещённость ниже порога")
        tab._kind_changed()
        self.assertEqual((tab.on_value.get(), tab.off_value.get()), ("250", "350"))
        click(tab.write_btn)
        wait(tab)
        self.assertEqual(self.service.board.rules[2], ("L", 250, 350))
        self.assertIn("250 и ниже", tab.channels[2]["detail"].get())
        self.assertTrue(any("подтверждено платой" in line for line in tab.log.lines))

    def test_invalid_rule_is_explained_and_never_sent(self):
        tab = self.connect_demo(self.make())
        sent = len(self.service.board.received)
        tab.on_value.set("50")
        tab.off_value.set("60")          # выключить выше, чем включить
        click(tab.write_btn)
        self.assertEqual(len(self.service.board.received), sent)
        self.assertIn("Плата не примет", tab.rule_hint.get())

    def test_clear_rule(self):
        tab = self.connect_demo(self.make())
        click(tab.write_btn)
        wait(tab)
        click(tab.clear_btn)
        wait(tab)
        self.assertEqual(self.service.board.rules[1], ("X", 0, 0))
        self.assertIn("правила нет", tab.channels[1]["detail"].get())

    def test_no_reply_shows_timeout_and_reread_recovers(self):
        tab = self.connect_demo(self.make())
        click(tab.fault_btn)
        click(tab.channels[1]["buttons"][1])          # Выключить, плата промолчит
        wait(tab)
        self.assertEqual(self.pill(tab, 1), "Нет ответа")
        self.assertIn("Перечитать состояние", tab.channels[1]["detail"].get())
        click(tab.channels[1]["buttons"][3])          # Перечитать состояние
        wait(tab)
        self.assertEqual(self.pill(tab, 1), "ВЫКЛ")

    def test_lost_reply_on_rule_write_is_recovered_automatically(self):
        tab = self.connect_demo(self.make())
        click(tab.fault_btn)
        click(tab.write_btn)
        wait(tab)
        self.assertEqual(self.service.board.rules[1], ("H", 65, 60))
        self.assertNotEqual(self.pill(tab, 1), "Нет ответа")

    def test_rules_from_the_rules_tab_are_split_between_board_and_pc(self):
        rules = [{"device": "вентилятор", "action": "включить", "humidity": ">65"},
                 {"device": "освещение", "action": "включить", "time_of_day": "вечер"},
                 {"device": "кондиционер", "action": "включить", "temperature": ">26"}]
        tab = self.make(rules)
        wheres = [row[1] for row in tab.plan_table.rows]
        self.assertEqual(wheres, ["плата, канал 1", "плата, канал 2", "только ПК"])
        self.connect_demo(tab)
        click(tab.upload_btn)
        wait(tab)
        self.assertEqual(self.service.board.rules[1], ("H", 65, 65))
        self.assertEqual(self.service.board.rules[2], ("S", 1800, 2300))

    def test_changing_the_device_of_a_channel_updates_the_plan(self):
        rules = [{"device": "обогреватель", "action": "включить", "humidity": ">65"}]
        tab = self.make(rules)
        self.assertEqual(tab.plan_table.rows[0][1], "только ПК")
        tab.channels[1]["device"].set("обогреватель")
        tab._refresh_plan()
        self.assertEqual(tab.plan_table.rows[0][1], "плата, канал 1")

    def test_nothing_to_upload(self):
        tab = self.connect_demo(self.make([]))
        click(tab.upload_btn)
        self.assertIn("Нет правил", tab.log.lines[0])

    def test_serial_mode_needs_a_port(self):
        tab = self.make()
        tab.mode_var.set("serial")
        click(tab.connect_btn)
        self.assertIn("выберите COM-порт", tab.log.lines[0])
        self.assertFalse(self.service.connected)

    def test_port_failure_is_explained(self):
        def busy(port):
            raise OSError("access denied")
        tab = self.make(serial_opener=busy)
        tab.mode_var.set("serial")
        tab.port_var.set("COM5 — Bluetooth")
        click(tab.connect_btn)
        wait(tab)
        self.assertEqual(tab.status_var.get(), "Не подключено")
        self.assertIn("порт занят", tab.log.lines[0])

    def test_disconnect_clears_the_channels(self):
        tab = self.connect_demo(self.make())
        click(tab.disconnect_btn)
        wait(tab)
        self.assertEqual(tab.status_var.get(), "Не подключено")
        self.assertEqual(self.pill(tab, 1), "—")
        self.assertEqual(tab.write_btn.options["state"], "disabled")


class MainIntegrationTests(UiSmokeBase):
    def timer_app(self, restart):
        import main
        app = main.SmartHomeController.__new__(main.SmartHomeController)
        app.active_timers, app.matched_timers, app.active_actions, app.log = [], [], {}, []
        app.sensors, app.time_of_day = {"temperature": 26}, "день"
        app.rules = [dict(device="кондиционер", action="включить", temperature=">25",
                          timer=30, restart=restart)]
        app.check_rules()
        return app

    def test_fixed_timer_requires_new_transition_after_expiry(self):
        app = self.timer_app(False)
        timer = app.active_timers[0]
        end = timer["end_time"]
        app.check_rules()
        self.assertEqual(timer["end_time"], end)
        app.sensors["temperature"] = 24
        app.check_rules()
        app.sensors["temperature"] = 26
        app.check_rules()
        self.assertEqual(timer["end_time"], end)
        timer["end_time"] = datetime.now() - timedelta(seconds=1)
        app.check_rules()
        self.assertFalse(app.active_timers)
        self.assertEqual(app.active_actions["кондиционер"], "выключить")
        app.sensors["temperature"] = 25
        app.check_rules()
        app.sensors["temperature"] = 26
        app.check_rules()
        self.assertEqual(len(app.active_timers), 1)

    def test_restart_counts_from_last_match_without_log_spam(self):
        app = self.timer_app(True)
        timer = app.active_timers[0]
        timer["end_time"] -= timedelta(minutes=5)
        previous, logs = timer["end_time"], list(app.log)
        app.check_rules()
        self.assertGreater(timer["end_time"], previous)
        self.assertEqual(app.log, logs)
        end = timer["end_time"]
        app.sensors["temperature"] = 20
        app.check_rules()
        self.assertEqual(timer["end_time"], end)
        timer["end_time"] = datetime.now() - timedelta(seconds=1)
        app.check_rules()
        self.assertFalse(app.active_timers)

    def test_new_tabs_are_inserted_first_and_selected(self):
        import main
        app = main.SmartHomeController.__new__(main.SmartHomeController)
        app.rules = []
        app.root = self.root
        app.notebook = self.ttk.Notebook(self.root)
        app.create_arduino_tabs(open_source(demo=True))
        self.assertEqual([title for _, title in app.notebook.tabs],
                         ["📟 Показания", "📈 История и журнал", "🔌 Реле"])
        self.assertIsNotNone(app.relays_tab)
        self.assertIsNotNone(app.readings_tab)
        self.assertIsNotNone(app.history_tab)

    def tearDown(self):
        sys.modules.pop("main", None)


if __name__ == "__main__":
    unittest.main()
