"""Подписи и геометрия графика для экранов. Не зависит от Tkinter, поэтому проверяется тестами.

Правила (дизайн-ревью #51, задача #57): недоступное значение (NA) показывается как «н/д»,
свет и MQ-7 всегда в отсчётах АЦП (не люксы и не ppm), для записей без часов платы
время замера неизвестно, показывается время приёма.
"""

from __future__ import annotations

import statistics
from dataclasses import dataclass
from datetime import datetime, timedelta

import board_protocol as bp
import relay_client as rc

MISSING = "н/д"


def format_number(value: float, decimals: int = 1) -> str:
    """23.4 -> '23,4'"""
    return f"{value:.{decimals}f}".replace(".", ",")


def _local(moment: datetime) -> datetime:
    return moment.astimezone().replace(tzinfo=None) if moment.tzinfo else moment


# ---------------------------------------------------------------- карточки

@dataclass(frozen=True)
class Card:
    title: str
    value: str
    unit: str
    note: str
    missing: bool


def metric_cards(reading) -> list[Card]:
    """Четыре карточки главного экрана по последнему показанию (или без него)."""
    if reading is None:
        return [Card(title, MISSING, "", "нет данных", True) for title in
                ("Температура", "Влажность", "Освещённость", "Угарный газ, MQ-7")]

    def climate(title, value, unit):
        if value is None:
            return Card(title, MISSING, "", "датчик не ответил (NA)", True)
        return Card(title, format_number(value), unit, "", False)

    return [
        climate("Температура", reading.temperature, "°C"),
        climate("Влажность", reading.humidity, "%"),
        Card("Освещённость", str(reading.light), "", "отсчёты АЦП (0–1023)", False),
        Card("Угарный газ, MQ-7", str(reading.co), "", "отсчёты АЦП, не ppm", False),
    ]


def time_note(reading) -> str:
    if reading is None:
        return ""
    if reading.time_from_rtc:
        return f"Время замера (часы платы): {reading.time:%d.%m.%Y %H:%M:%S}"
    return f"Время замера неизвестно · принято в {_local(reading.received_at):%H:%M:%S}"


def source_badge(kind: str) -> tuple[str, str]:
    """(подпись, уровень 'ok' или 'demo')"""
    if kind == "demo":
        return "Демонстрационные данные", "demo"
    return "Реальные данные", "ok"


def link_label(last_received, lost: bool, now: datetime | None = None) -> tuple[str, str]:
    """(текст, уровень 'ok' | 'lost' | 'none') для индикатора связи."""
    if last_received is None:
        return "Нет данных от устройства", "none"
    now = now or datetime.now()
    when = _local(last_received)
    stamp = f"{when:%H:%M:%S}" if now - when < timedelta(days=1) else f"{when:%d.%m %H:%M:%S}"
    if lost:
        return f"Нет связи · последний пакет {stamp}", "lost"
    return f"Связь есть · последний пакет {stamp}", "ok"


# ---------------------------------------------------------------- периоды и сводка

PERIODS = {"hour": "Час", "day": "Сутки", "week": "Неделя"}


def period_range(kind: str, now: datetime) -> tuple[datetime, datetime, str]:
    """(начало, конец, подпись). Конец не входит. Сутки и неделя календарные."""
    midnight = now.replace(hour=0, minute=0, second=0, microsecond=0)
    if kind == "hour":
        start = now - timedelta(hours=1)
        return start, now + timedelta(minutes=1), f"Последний час: {start:%H:%M}–{now:%H:%M}"
    if kind == "day":
        return (midnight, midnight + timedelta(days=1),
                f"Календарные сутки: {now:%d.%m.%Y}, 00:00–24:00")
    if kind == "week":
        start = midnight - timedelta(days=6)
        return (start, midnight + timedelta(days=1),
                f"Последние 7 суток: {start:%d.%m.%Y} – {now:%d.%m.%Y}")
    raise ValueError(f"неизвестный период: {kind!r}")


@dataclass(frozen=True)
class Summary:
    count: int
    t_min: float | None
    t_avg: float | None
    t_max: float | None


def summarize(readings) -> Summary:
    temps = [r.temperature for r in readings if r.temperature is not None]
    if not temps:
        return Summary(len(readings), None, None, None)
    return Summary(len(readings), min(temps), sum(temps) / len(temps), max(temps))


def summary_text(summary: Summary) -> str:
    if summary.count == 0:
        return "Замеров: 0. За выбранный период данных нет."
    if summary.t_min is None:
        return f"Температура: нет данных · Замеров: {summary.count}"
    return (f"Мин. {format_number(summary.t_min)} °C · Среднее {format_number(summary.t_avg)} °C · "
            f"Макс. {format_number(summary.t_max)} °C · Замеров: {summary.count}")


# ---------------------------------------------------------------- график

def gap_threshold(times: list[datetime]) -> float:
    """Пауза в секундах, после которой линия рвётся: втрое больше обычного шага."""
    deltas = [(b - a).total_seconds() for a, b in zip(times, times[1:]) if b > a]
    return max(3 * statistics.median(deltas), 60.0) if deltas else 60.0


def split_segments(points, getter, threshold: float):
    """Непрерывные отрезки ряда: разрыв на пропуске значения (NA) и на долгой паузе."""
    segments, current, previous = [], [], None
    for point in points:
        value = getter(point)
        if value is None:
            if current:
                segments.append(current)
                current = []
            previous = point.time
            continue
        if previous is not None and current and (point.time - previous).total_seconds() > threshold:
            segments.append(current)
            current = []
        current.append((point.time, value))
        previous = point.time
    if current:
        segments.append(current)
    return segments


@dataclass(frozen=True)
class ChartModel:
    plot: tuple          # (левый, верхний, правый, нижний) в пикселях
    temp_segments: list  # [[(x, y), ...], ...]
    hum_segments: list
    left_ticks: list     # [(y, подпись)] температура
    right_ticks: list    # [(y, подпись)] влажность
    x_ticks: list        # [(x, подпись)]
    empty: bool


MARGIN = (56, 16, 56, 28)  # слева, сверху, справа, снизу


def _scale(values, min_span=0):
    low, high = min(values), max(values)
    if high - low < min_span:
        middle = (low + high) / 2
        low, high = middle - min_span / 2, middle + min_span / 2
    elif high - low < 1:
        low, high = low - 0.5, high + 0.5
    pad = (high - low) * 0.1
    return low - pad, high + pad


def build_chart(points, start: datetime, end: datetime, width: int, height: int, *,
                demo=False) -> ChartModel:
    left, top, right_margin, bottom_margin = MARGIN
    right, bottom = width - right_margin, height - bottom_margin
    plot_w, plot_h = right - left, bottom - top
    if plot_w < 20 or plot_h < 20 or end <= start:
        return ChartModel((left, top, right, bottom), [], [], [], [], [], True)

    span = (end - start).total_seconds()
    threshold = gap_threshold([p.time for p in points])
    if demo:
        # В начале сеанса архив идёт раз в 10 минут, новые замеры — раз в 10 секунд.
        # При прореживании графика одна точка может включать несколько архивных строк.
        threshold = max(threshold, 600 * max((getattr(p, "count", 1) for p in points), default=1))

    def x_of(moment):
        fraction = min(max((moment - start).total_seconds() / span, 0.0), 1.0)
        return round(left + fraction * plot_w, 1)

    def build(getter, min_span):
        segments = split_segments(points, getter, threshold)
        values = [v for seg in segments for _, v in seg]
        if not values:
            return [], []
        low, high = _scale(values, min_span if demo else 0)

        def y_of(value):
            return round(bottom - (value - low) / (high - low) * plot_h, 1)

        shaped = [[(x_of(t), y_of(v)) for t, v in seg] for seg in segments]
        ticks = [(y_of(v), format_number(v)) for v in (high, (low + high) / 2, low)]
        return shaped, ticks

    temp_segments, left_ticks = build(lambda p: p.temperature, 3)
    hum_segments, right_ticks = build(lambda p: p.humidity, 10)

    one_day = (end - start) <= timedelta(days=1, minutes=1)
    x_ticks = []
    for i in range(5):
        moment = start + (end - start) * i / 4
        if one_day:
            label = "24:00" if i == 4 and (end - start) == timedelta(days=1) else f"{moment:%H:%M}"
        else:
            label = f"{moment:%d.%m}"
        x_ticks.append((round(left + plot_w * i / 4, 1), label))

    empty = not temp_segments and not hum_segments
    return ChartModel((left, top, right, bottom), temp_segments, hum_segments,
                      left_ticks, right_ticks, x_ticks, empty)


# ---------------------------------------------------------------- реле

MODE_TEXT = {"A": "автоматически", "M": "ручное включение на время", "O": "принудительно выключено"}


def _clock(hhmm: int) -> str:
    return f"{hhmm // 100:02d}:{hhmm % 100:02d}"


def rule_text(rule: str, on: int, off: int) -> str:
    """Правило канала словами (тип и пороги так, как их хранит плата)."""
    if rule == "X":
        return "правила нет"
    if rule == "H":
        return f"влажность выше {on} %" if on == off else \
            f"влажность: включить выше {on} %, выключить при {off} % и ниже"
    if rule == "B":
        return f"освещённость выше {on} (АЦП)" if on == off else \
            f"освещённость: включить выше {on}, выключить при {off} и ниже (АЦП)"
    if rule == "L":
        return f"освещённость: включить при {on} и ниже, выключить при {off} и выше (АЦП)"
    if rule == "S":
        return f"ежедневно с {_clock(on)} до {_clock(off)}"
    return f"{rule} {on}/{off}"


def relay_status(state) -> tuple[str, str]:
    """(ВКЛ или ВЫКЛ, уровень 'on' или 'off'). Это сигнал на выход, не проверка контактов."""
    return ("ВКЛ", "on") if state.output_on else ("ВЫКЛ", "off")


def relay_detail(state) -> str:
    return (f"режим: {MODE_TEXT.get(state.mode, state.mode)} · "
            f"правило: {rule_text(state.rule, state.on, state.off)}")


def relay_error_text(error: Exception) -> str:
    """Понятное сообщение для журнала команд и состояния канала."""
    if isinstance(error, rc.RelayTimeout):
        return "Плата не ответила. Правило могло примениться: нажмите «Перечитать состояние»."
    if isinstance(error, rc.RelayRejected):
        return f"Плата отклонила команду (код {error.code}). Проверьте значения и повторите."
    if isinstance(error, rc.RelayMismatch):
        return "Плата подтвердила не то значение, которое отправлено. Перечитайте состояние."
    if isinstance(error, rc.RelayLinkError):
        return f"Сбой порта: {error}. Проверьте, что порт не занят другой программой."
    if isinstance(error, (ConnectionError,)):
        return str(error)
    if isinstance(error, bp.ProtocolError):
        return f"Недопустимое значение: {error}"
    return f"Ошибка: {error}"
