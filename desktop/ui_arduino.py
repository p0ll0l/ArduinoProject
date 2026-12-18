"""Вкладки «Показания» и «История и журнал» для Tkinter.

Тут только отрисовка. Что и как подписывать, считается в presenters.py, откуда брать
данные, решает readings_source.py. Эти модули проверяются тестами, а вкладки проверены
на заглушке Tkinter (tests/test_ui_smoke.py) и вручную.
"""

import time
import tkinter as tk
from datetime import datetime
from tkinter import ttk

import presenters as pr
from notifications import HIGH, LINK_LOST, LOW, LinkMonitor, Threshold, ThresholdMonitor
from readings_service import downsample
from readings_source import DemoSource


DEFAULT_THRESHOLDS = {
    "temperature": Threshold(low=16, high=28, margin=1),
    "humidity": Threshold(high=70, margin=3),
}
LINK_TIMEOUT = 30          # секунд без пакетов, после которых связь считается потерянной
MAX_CHART_POINTS = 600

COLORS = {"ok": "#15803D", "demo": "#B45309", "lost": "#B91C1C", "none": "#4B5563"}
TEXT = "#111827"
BLUE, ORANGE, GRID = "#2563EB", "#C2410C", "#E5E7EB"
FONT_BOLD = ("Segoe UI", 11, "bold")
FONT_VALUE = ("Segoe UI", 26, "bold")


def _color_for(alert_kind: str) -> str:
    return COLORS["lost"] if alert_kind in (HIGH, LOW, LINK_LOST) else COLORS["ok"]


class ReadingsTab:
    """Последние показания, источник данных, индикатор связи и уведомления."""

    REFRESH_MS = 2000
    MAX_ALERTS = 100

    def __init__(self, root, parent, info, thresholds=None, link_timeout=LINK_TIMEOUT, device="", notify=None):
        self.root = root
        self.info = info
        self.source = info.source
        self.notify = notify
        self.on_change = None
        self.preferred = device
        self.limits = thresholds or DEFAULT_THRESHOLDS
        self.timeout = link_timeout
        self.thresholds = ThresholdMonitor(self.limits)
        self.link = LinkMonitor(link_timeout, time.time())
        self.card_vars = {}
        self._after_id = None
        self._build(parent)
        self.refresh()

    # ------------------------------------------------------------ построение

    def _build(self, parent):
        parent.columnconfigure(0, weight=1)
        parent.rowconfigure(4, weight=1)

        header = ttk.Frame(parent, padding=(16, 12, 16, 0))
        header.grid(row=0, column=0, sticky="ew")
        header.columnconfigure(1, weight=1)
        badge, level = pr.source_badge(self.info.kind)
        ttk.Label(header, text="● " + badge, foreground=COLORS[level], font=FONT_BOLD).grid(
            row=0, column=0, sticky="w")
        ttk.Label(header, text=self.info.description, foreground=COLORS["none"]).grid(
            row=0, column=1, sticky="w", padx=12)
        self.link_var = tk.StringVar()
        self.link_label = ttk.Label(header, textvariable=self.link_var, font=FONT_BOLD)
        self.link_label.grid(row=0, column=2, sticky="e")
        if self.info.problems:
            ttk.Label(header, text="; ".join(self.info.problems), foreground=COLORS["demo"],
                      wraplength=1100, justify="left").grid(row=1, column=0, columnspan=3,
                                                            sticky="w", pady=(4, 0))

        device_row = ttk.Frame(parent, padding=(16, 8, 16, 0))
        device_row.grid(row=1, column=0, sticky="ew")
        ttk.Label(device_row, text="Устройство:").pack(side="left")
        self.device_var = tk.StringVar()
        self.device_box = ttk.Combobox(device_row, textvariable=self.device_var,
                                       state="readonly", width=24)
        self.device_row = device_row
        self.device_box.pack(side="left", padx=8)
        self.device_box.bind("<<ComboboxSelected>>", self._device_changed)

        cards = ttk.Frame(parent, padding=(10, 10, 10, 0))
        cards.grid(row=2, column=0, sticky="ew")
        for column, card in enumerate(pr.metric_cards(None)):
            cards.columnconfigure(column, weight=1, uniform="cards")
            box = ttk.LabelFrame(cards, text=card.title, padding=14)
            box.grid(row=0, column=column, sticky="nsew", padx=6)
            value_var, note_var = tk.StringVar(), tk.StringVar()
            value_label = ttk.Label(box, textvariable=value_var, font=FONT_VALUE)
            value_label.pack(anchor="w")
            ttk.Label(box, textvariable=note_var, foreground=COLORS["none"]).pack(anchor="w")
            self.card_vars[card.title] = (value_var, note_var, value_label)

        self.time_var = tk.StringVar()
        ttk.Label(parent, textvariable=self.time_var, padding=(22, 8, 16, 0),
                  foreground=COLORS["none"]).grid(row=3, column=0, sticky="w")

        box = ttk.LabelFrame(parent, text="Уведомления", padding=8)
        box.grid(row=4, column=0, sticky="nsew", padx=16, pady=12)
        self.alerts = tk.Listbox(box, height=8, activestyle="none")
        scroll = ttk.Scrollbar(box, orient="vertical", command=self.alerts.yview)
        self.alerts.configure(yscrollcommand=scroll.set)
        self.alerts.pack(side="left", fill="both", expand=True)
        scroll.pack(side="right", fill="y")
        self.alerts.insert("end", "Уведомления появятся, если показания выйдут за пороги "
                                  "или пропадёт связь с устройством.")

    # ------------------------------------------------------------ обновление

    def _device_changed(self, _event=None):
        self.preferred = self.device_var.get()
        self._select(self.preferred)
        self.refresh()

    def _select(self, name):
        self.device_var.set(name)
        self.source.select(name)
        self.link = LinkMonitor(self.timeout, time.time())
        self.thresholds = ThresholdMonitor(self.limits)
        self.alerts.delete(0, "end")
        if self.on_change:
            self.on_change()

    def configure(self, settings, notify):
        self.notify = notify
        self.timeout = settings.timeout
        self.link.set_timeout(self.timeout)
        if self.limits != settings.thresholds():
            self.limits = settings.thresholds()
            self.thresholds = ThresholdMonitor(self.limits)
        self.preferred = settings.device
        if settings.device and settings.device != self.device_var.get():
            self._select(settings.device)
        self.refresh()

    def _tick(self):
        try:
            self.refresh()
        except tk.TclError:
            pass   # окно закрыто

    def refresh(self):
        if self._after_id is not None:
            self.root.after_cancel(self._after_id)
        try:
            names = self.source.devices()
            self.device_box.configure(values=names)
            if self.preferred and self.preferred != self.device_var.get():
                self._select(self.preferred)
            elif not self.device_var.get() and names:
                self._select(names[0])
            reading = self.source.latest()
            last_received = self.source.last_received_at()
        except Exception as error:   # база занята, пропала, нет таблицы
            self.read_error = True
            self._add_alerts(self.link.check(time.time()))
            self.link_var.set(f"Ошибка чтения данных: {error}")
            self.link_label.configure(foreground=COLORS["lost"])
        else:
            self.read_error = False
            self._show(reading, last_received)
        self._after_id = self.root.after(self.REFRESH_MS, self._tick)

    def _show(self, reading, last_received):
        for card in pr.metric_cards(reading):
            value_var, note_var, label = self.card_vars[card.title]
            value_var.set(card.value + (f" {card.unit}" if card.unit else ""))
            note_var.set(card.note)
            label.configure(foreground=COLORS["none"] if card.missing else TEXT)
        self.time_var.set(pr.time_note(reading))

        now = time.time()
        alerts = []
        if reading is not None:
            alerts += self.thresholds.update(reading.as_sensors(), at=now)
        if last_received is not None:
            stamp = last_received.timestamp()
            if now - stamp <= self.timeout:
                alerts += self.link.packet_received(stamp)
            else:
                self.link.last_packet = stamp
        alerts += self.link.check(now)
        text, level = pr.link_label(last_received, self.link.lost)
        self.link_var.set("● " + text)
        self.link_label.configure(foreground=COLORS[level])
        self._add_alerts(alerts)

    def _add_alerts(self, alerts):
        if alerts and self.notify:
            self.notify(self.device_var.get(), alerts)
        for alert in alerts:
            stamp = datetime.fromtimestamp(alert.at).strftime("%H:%M:%S") if alert.at else ""
            self.alerts.insert(0, f"{stamp}  {alert.message}")
            self.alerts.itemconfig(0, foreground=_color_for(alert.kind))
        while self.alerts.size() > self.MAX_ALERTS:
            self.alerts.delete("end")


class HistoryTab:
    """График температуры и влажности за период и таблица измерений."""

    REFRESH_MS = 10000
    TABLE_ROWS = 300
    COLUMNS = (("time", "Время", 130), ("temp", "Температура, °C", 120), ("hum", "Влажность, %", 110),
               ("light", "Свет, АЦП", 90), ("co", "CO MQ-7, АЦП", 110), ("src", "Источник времени", 140))

    def __init__(self, root, parent, source):
        self.root = root
        self.source = source
        self.period = tk.StringVar(value="day")
        self.points = []
        self.range = pr.period_range("day", datetime.now())[:2]
        self._after_id = None
        self._build(parent)
        self.reload()

    def _build(self, parent):
        parent.columnconfigure(0, weight=1)
        parent.rowconfigure(3, weight=1)

        controls = ttk.Frame(parent, padding=(16, 12, 16, 4))
        controls.grid(row=0, column=0, sticky="ew")
        for kind, label in pr.PERIODS.items():
            ttk.Radiobutton(controls, text=label, value=kind, variable=self.period,
                            style="Toolbutton", command=self.reload).pack(
                side="left", padx=(0, 6), ipadx=10, ipady=4)
        ttk.Button(controls, text="Обновить", command=self.reload).pack(side="left", padx=12)
        self.label_var = tk.StringVar()
        ttk.Label(controls, textvariable=self.label_var, foreground=COLORS["none"]).pack(
            side="left", padx=12)

        self.canvas = tk.Canvas(parent, height=280, background="white", highlightthickness=1,
                                highlightbackground="#D9DEE5")
        self.canvas.grid(row=1, column=0, sticky="ew", padx=16)
        self.canvas.bind("<Configure>", lambda _event: self.draw())

        info = ttk.Frame(parent, padding=(16, 6, 16, 4))
        info.grid(row=2, column=0, sticky="ew")
        self.stats_var = tk.StringVar()
        ttk.Label(info, textvariable=self.stats_var, font=FONT_BOLD).pack(anchor="w")
        legend = ttk.Frame(info)
        legend.pack(anchor="w", pady=(2, 0))
        ttk.Label(legend, text="Синяя линия: температура, °C", foreground=BLUE).pack(side="left")
        ttk.Label(legend, text="Оранжевая пунктирная: влажность, %", foreground=ORANGE).pack(
            side="left", padx=16)
        ttk.Label(legend, text="Разрыв линии: пропуск измерений", foreground=COLORS["none"]).pack(
            side="left")

        table = ttk.LabelFrame(parent, text="Журнал измерений", padding=8)
        table.grid(row=3, column=0, sticky="nsew", padx=16, pady=(4, 12))
        self.table = ttk.Treeview(table, columns=[c[0] for c in self.COLUMNS], show="headings",
                                  height=8)
        for key, title, width in self.COLUMNS:
            self.table.heading(key, text=title)
            self.table.column(key, width=width, anchor="w")
        scroll = ttk.Scrollbar(table, orient="vertical", command=self.table.yview)
        self.table.configure(yscrollcommand=scroll.set)
        self.table.pack(side="left", fill="both", expand=True)
        scroll.pack(side="right", fill="y")

    def _tick(self):
        try:
            self.reload()
        except tk.TclError:
            pass   # окно закрыто

    def reload(self):
        if self._after_id is not None:
            self.root.after_cancel(self._after_id)
        start, end, label = pr.period_range(self.period.get(), datetime.now())
        self.label_var.set(label)
        self.range = (start, end)
        try:
            rows = self.source.history(start, end)
            error = None
        except Exception as problem:
            rows, error = [], str(problem)
        self.points = downsample(rows, MAX_CHART_POINTS) if rows else []
        self.stats_var.set(f"Ошибка чтения данных: {error}" if error
                           else pr.summary_text(pr.summarize(rows)))
        self._fill_table(rows)
        self.draw()
        self._after_id = self.root.after(self.REFRESH_MS, self._tick)

    def _fill_table(self, rows):
        self.table.delete(*self.table.get_children())
        for index, r in enumerate(reversed(rows[-self.TABLE_ROWS:])):
            self.table.insert("", "end", tags=("odd",) if index % 2 else (), values=(
                f"{r.time:%d.%m %H:%M:%S}",
                pr.MISSING if r.temperature is None else pr.format_number(r.temperature),
                pr.MISSING if r.humidity is None else pr.format_number(r.humidity),
                r.light, r.co,
                "часы платы" if r.time_from_rtc else "время приёма"))

    def draw(self):
        canvas = self.canvas
        canvas.delete("all")
        width = canvas.winfo_width()
        height = canvas.winfo_height()
        width = width if width >= 100 else 900    # пока окно не показано
        height = height if height >= 100 else 280
        start, end = self.range
        model = pr.build_chart(self.points, start, end, width, height,
                               demo=isinstance(self.source, DemoSource))
        left, top, right, bottom = model.plot
        canvas.create_rectangle(left, top, right, bottom, outline="#D9DEE5")
        for y, text in model.left_ticks:
            canvas.create_line(left, y, right, y, fill=GRID)
            canvas.create_text(left - 6, y, text=text, anchor="e", fill=BLUE)
        for y, text in model.right_ticks:
            canvas.create_text(right + 6, y, text=text, anchor="w", fill=ORANGE)
        for x, text in model.x_ticks:
            canvas.create_text(x, bottom + 6, text=text, anchor="n", fill=COLORS["none"])
        if model.empty:
            canvas.create_text((left + right) / 2, (top + bottom) / 2,
                               text="За выбранный период замеров нет", fill=COLORS["none"])
            return
        self._lines(model.temp_segments, BLUE, None)
        self._lines(model.hum_segments, ORANGE, (6, 4))

    def _lines(self, segments, color, dash):
        for segment in segments:
            if len(segment) == 1:
                x, y = segment[0]
                self.canvas.create_oval(x - 2, y - 2, x + 2, y + 2, fill=color, outline=color)
            else:
                flat = [c for point in segment for c in point]
                self.canvas.create_line(*flat, fill=color, width=2, dash=dash)
