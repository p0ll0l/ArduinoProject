"""Тесты подписей и геометрии графика. Запуск из корня репозитория:

    python -m unittest discover -s desktop/tests -v
"""

import sys
import unittest
from datetime import datetime, timedelta, timezone
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import board_protocol as bp  # noqa: E402
import presenters as pr  # noqa: E402
import relay_client as rc  # noqa: E402
from readings_service import Reading  # noqa: E402

RECEIVED = datetime(2026, 12, 16, 10, 21, 5, tzinfo=timezone.utc)


def reading(temperature=23.4, humidity=48.2, light=620, co=310, from_rtc=True, minute=0):
    return Reading("home1", "1-1", datetime(2026, 12, 16, 10, minute), from_rtc, RECEIVED,
                   temperature, humidity, light, co)


class CardTests(unittest.TestCase):
    def test_normal_reading(self):
        cards = {c.title: c for c in pr.metric_cards(reading())}
        self.assertEqual((cards["Температура"].value, cards["Температура"].unit), ("23,4", "°C"))
        self.assertEqual((cards["Влажность"].value, cards["Влажность"].unit), ("48,2", "%"))
        self.assertEqual(cards["Освещённость"].value, "620")
        self.assertIn("АЦП", cards["Освещённость"].note)
        self.assertIn("не ppm", cards["Угарный газ, MQ-7"].note)

    def test_failed_sensors_show_as_unavailable(self):
        cards = {c.title: c for c in pr.metric_cards(reading(temperature=None, humidity=None))}
        for title in ("Температура", "Влажность"):
            self.assertEqual(cards[title].value, "н/д")
            self.assertTrue(cards[title].missing)
            self.assertIn("NA", cards[title].note)

    def test_zero_light_is_a_value_not_missing(self):
        card = pr.metric_cards(reading(light=0, co=1023))[2]
        self.assertEqual((card.value, card.missing), ("0", False))
        self.assertEqual(pr.metric_cards(reading(light=0, co=1023))[3].value, "1023")

    def test_no_reading_at_all(self):
        cards = pr.metric_cards(None)
        self.assertEqual(len(cards), 4)
        self.assertTrue(all(c.missing and c.value == "н/д" for c in cards))

    def test_light_and_co_never_labelled_as_lux_or_ppm(self):
        text = " ".join(c.note + c.unit for c in pr.metric_cards(reading()))
        self.assertNotIn("лк", text.lower())
        self.assertNotIn("ppm", text.replace("не ppm", ""))

    def test_number_format(self):
        self.assertEqual(pr.format_number(20), "20,0")
        self.assertEqual(pr.format_number(-3.25, 2), "-3,25")


class NoteAndLinkTests(unittest.TestCase):
    def test_time_with_rtc(self):
        self.assertEqual(pr.time_note(reading()), "Время замера (часы платы): 16.12.2026 10:00:00")

    def test_time_without_rtc_says_unknown_and_shows_received(self):
        note = pr.time_note(reading(from_rtc=False))
        self.assertTrue(note.startswith("Время замера неизвестно · принято в "))
        expected = RECEIVED.astimezone().strftime("%H:%M:%S")
        self.assertTrue(note.endswith(expected))

    def test_no_reading_no_note(self):
        self.assertEqual(pr.time_note(None), "")

    def test_source_badge(self):
        self.assertEqual(pr.source_badge("demo")[1], "demo")
        self.assertEqual(pr.source_badge("sqlite"), ("Реальные данные", "ok"))
        self.assertEqual(pr.source_badge("postgresql")[1], "ok")

    def test_link_label_states(self):
        now = RECEIVED.astimezone().replace(tzinfo=None) + timedelta(seconds=5)
        text, level = pr.link_label(RECEIVED, lost=False, now=now)
        self.assertEqual(level, "ok")
        self.assertTrue(text.startswith("Связь есть · последний пакет "))
        text, level = pr.link_label(RECEIVED, lost=True, now=now)
        self.assertEqual((level, text.startswith("Нет связи")), ("lost", True))
        self.assertEqual(pr.link_label(None, lost=False), ("Нет данных от устройства", "none"))

    def test_old_packet_shows_the_date(self):
        now = RECEIVED.astimezone().replace(tzinfo=None) + timedelta(days=3)
        text, _ = pr.link_label(RECEIVED, lost=True, now=now)
        self.assertRegex(text, r"\d\d\.\d\d \d\d:\d\d:\d\d")


class PeriodAndSummaryTests(unittest.TestCase):
    NOW = datetime(2026, 12, 16, 12, 30, 15)

    def test_day_is_the_calendar_day(self):
        start, end, label = pr.period_range("day", self.NOW)
        self.assertEqual((start, end), (datetime(2026, 12, 16), datetime(2026, 12, 17)))
        self.assertIn("16.12.2026", label)
        self.assertIn("00:00–24:00", label)

    def test_week_is_seven_calendar_days_including_today(self):
        start, end, _ = pr.period_range("week", self.NOW)
        self.assertEqual((start, end), (datetime(2026, 12, 10), datetime(2026, 12, 17)))

    def test_hour_includes_the_latest_minute(self):
        start, end, _ = pr.period_range("hour", self.NOW)
        self.assertEqual(start, datetime(2026, 12, 16, 11, 30, 15))
        self.assertGreater(end, self.NOW)

    def test_unknown_period(self):
        with self.assertRaises(ValueError):
            pr.period_range("year", self.NOW)

    def test_summary(self):
        rows = [reading(temperature=20.0), reading(temperature=None), reading(temperature=24.0)]
        summary = pr.summarize(rows)
        self.assertEqual((summary.count, summary.t_min, summary.t_avg, summary.t_max), (3, 20.0, 22.0, 24.0))
        self.assertEqual(pr.summary_text(summary),
                         "Мин. 20,0 °C · Среднее 22,0 °C · Макс. 24,0 °C · Замеров: 3")

    def test_empty_and_all_failed_summary(self):
        self.assertIn("Замеров: 0", pr.summary_text(pr.summarize([])))
        self.assertIn("нет данных", pr.summary_text(pr.summarize([reading(temperature=None)])))


class ChartTests(unittest.TestCase):
    START = datetime(2026, 12, 16)
    END = datetime(2026, 12, 17)

    def points(self, minutes, **kw):
        out = []
        for m in minutes:
            out.append(Reading("d", f"r{m}", self.START + timedelta(minutes=m), True, RECEIVED,
                               kw.get("t", 20.0 + m / 100), kw.get("h", 50.0 - m / 100), 100, 300))
        return out

    def test_demo_scale_and_archive_spacing(self):
        points = self.points([0, 10, 11, 12, 13, 14])
        demo = pr.build_chart(points, self.START, self.END, 900, 300, demo=True)
        real = pr.build_chart(points, self.START, self.END, 900, 300)
        self.assertEqual(len(demo.temp_segments), 1)
        self.assertEqual(len(real.temp_segments), 2)
        for line in (demo.temp_segments[0], demo.hum_segments[0]):
            heights = [y for _, y in line]
            self.assertLess(max(heights) - min(heights), 15)

    def test_series_split_at_a_gap(self):
        # шаг 10 минут, потом пауза в 3 часа
        points = self.points(list(range(0, 60, 10)) + list(range(240, 300, 10)))
        model = pr.build_chart(points, self.START, self.END, 900, 300)
        self.assertEqual(len(model.temp_segments), 2)
        self.assertEqual([len(s) for s in model.temp_segments], [6, 6])
        self.assertFalse(model.empty)

    def test_missing_values_break_the_line_but_other_series_continues(self):
        points = self.points(range(0, 100, 10))
        points[4] = Reading("d", "r40", points[4].time, True, RECEIVED, None, 49.0, 100, 300)
        model = pr.build_chart(points, self.START, self.END, 900, 300)
        self.assertEqual(len(model.temp_segments), 2)
        self.assertEqual(len(model.hum_segments), 1)

    def test_points_stay_inside_the_plot_and_ordered_in_x(self):
        model = pr.build_chart(self.points(range(0, 600, 10)), self.START, self.END, 900, 300)
        left, top, right, bottom = model.plot
        for segment in model.temp_segments + model.hum_segments:
            xs = [x for x, _ in segment]
            self.assertEqual(xs, sorted(xs))
            for x, y in segment:
                self.assertTrue(left <= x <= right and top <= y <= bottom)

    def test_axis_labels(self):
        model = pr.build_chart(self.points(range(0, 100, 10)), self.START, self.END, 900, 300)
        self.assertEqual([t for _, t in model.x_ticks], ["00:00", "06:00", "12:00", "18:00", "24:00"])
        self.assertEqual(len(model.left_ticks), 3)
        self.assertTrue(model.left_ticks[0][0] < model.left_ticks[2][0])   # верхняя метка выше

    def test_week_axis_uses_dates(self):
        model = pr.build_chart(self.points([0]), self.START - timedelta(days=6), self.END, 900, 300)
        self.assertEqual(model.x_ticks[0][1], "10.12")

    def test_no_data_and_tiny_canvas(self):
        self.assertTrue(pr.build_chart([], self.START, self.END, 900, 300).empty)
        self.assertTrue(pr.build_chart(self.points([0, 10]), self.START, self.END, 50, 40).empty)

    def test_single_point_is_kept(self):
        model = pr.build_chart(self.points([30]), self.START, self.END, 900, 300)
        self.assertEqual([len(s) for s in model.temp_segments], [1])


class RelayTextTests(unittest.TestCase):
    def state(self, **kw):
        base = dict(command_id=1, channel=1, output_on=False, mode="A", rule="H", on=65, off=60, level="0")
        base.update(kw)
        return bp.RelayState(**base)

    def test_rule_text(self):
        self.assertEqual(pr.rule_text("X", 0, 0), "правила нет")
        self.assertEqual(pr.rule_text("H", 50, 50), "влажность выше 50 %")
        self.assertIn("выключить при 60 %", pr.rule_text("H", 65, 60))
        self.assertIn("(АЦП)", pr.rule_text("B", 100, 100))
        self.assertIn("250 и ниже", pr.rule_text("L", 250, 350))
        self.assertEqual(pr.rule_text("S", 1800, 2300), "ежедневно с 18:00 до 23:00")
        self.assertEqual(pr.rule_text("S", 2200, 600), "ежедневно с 22:00 до 06:00")

    def test_status_and_detail(self):
        self.assertEqual(pr.relay_status(self.state(output_on=True)), ("ВКЛ", "on"))
        self.assertEqual(pr.relay_status(self.state()), ("ВЫКЛ", "off"))
        detail = pr.relay_detail(self.state(mode="O"))
        self.assertIn("принудительно выключено", detail)
        self.assertIn("влажность", detail)

    def test_error_texts_tell_the_user_what_to_do(self):
        self.assertIn("Перечитать состояние", pr.relay_error_text(rc.RelayTimeout("x")))
        self.assertIn("код ARG", pr.relay_error_text(rc.RelayRejected("ARG")))
        self.assertIn("не то значение", pr.relay_error_text(rc.RelayMismatch("x")))
        self.assertIn("порт не занят", pr.relay_error_text(rc.RelayLinkError("write failed")))
        self.assertIn("Недопустимое значение", pr.relay_error_text(bp.ProtocolError("канал 3")))
        self.assertEqual(pr.relay_error_text(ConnectionError("Нет подключения к плате")),
                         "Нет подключения к плате")
        self.assertTrue(pr.relay_error_text(RuntimeError("boom")).startswith("Ошибка"))


if __name__ == "__main__":
    unittest.main()
