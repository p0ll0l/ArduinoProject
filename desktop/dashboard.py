"""Главный экран и тема на основе docs/design/pc-figma-plugin."""
import tkinter as tk
from pathlib import Path
from tkinter import font, ttk

import presenters as pr
from ui_arduino import ReadingsTab
from alert_demo import demo_alerts
from notifications import HIGH, LOW

BG, WHITE, LINE = "#F4F6F8", "#FFFFFF", "#D9DEE5"
INK, MUTED = "#1F2937", "#4B5563"
BLUE, TINT = "#1D4ED8", "#E4ECFD"


def install(root):
    family = next((name for name in ("Inter", "Segoe UI", "Noto Sans", "DejaVu Sans")
                   if name in font.families(root)), "Arial")
    root.ui_font = family
    icons = Path(__file__).with_name("icons")
    root.icons = {name: tk.PhotoImage(master=root, file=str(icons / f"{name}.png"))
                  for name in ("snow", "heat", "light", "fan", "alarm", "play", "pause")}
    base = (family, -14)
    root.configure(bg=BG)
    root.option_add("*Font", base)
    root.option_add("*Listbox.borderWidth", 0)
    root.option_add("*Listbox.highlightThickness", 0)
    root.option_add("*Text.borderWidth", 0)
    style = ttk.Style(root)
    style.theme_use("clam")
    style.configure(".", font=base, foreground=INK, background=BG, bordercolor=LINE,
                    lightcolor=WHITE, darkcolor=LINE, focuscolor=BLUE)
    style.configure("TNotebook", borderwidth=0, lightcolor=BG, darkcolor=BG, bordercolor=BG, tabmargins=(0, 0, 0, 0))
    style.configure("TNotebook.Tab", padding=(15, 11), background=WHITE, foreground=MUTED,
                    borderwidth=0, font=(family, -14, "bold"))
    style.map("TNotebook.Tab", padding=[("selected", (15, 11))], expand=[("selected", (0, 0, 0, 0))],
              background=[("selected", TINT), ("active", "#EFF5FF")],
              foreground=[("selected", BLUE)])
    for name in ("TButton", "Toolbutton"):
        style.configure(name, background=WHITE, padding=(9, 6), borderwidth=1,
                        relief="flat", anchor="center")
        style.map(name, background=[("selected", BLUE), ("active", TINT)],
                  foreground=[("disabled", "#8793A4"), ("selected", WHITE), ("active", BLUE)])
    style.configure("Primary.TButton", background=BLUE, foreground=WHITE,
                    bordercolor=BLUE, lightcolor=BLUE, darkcolor=BLUE, padding=(14, 8))
    style.map("Primary.TButton", background=[("disabled", BG), ("active", "#1742AC")],
              foreground=[("disabled", MUTED), ("active", WHITE)])
    style.configure("TLabelframe.Label", font=(family, -15, "bold"))
    style.configure("Treeview", background=WHITE, fieldbackground=WHITE, rowheight=30)
    style.configure("Treeview.Heading", font=(family, -13, "bold"), padding=6, background="#EDF2F9")
    style.map("Treeview", background=[("selected", TINT)], foreground=[("selected", BLUE)])
    style.configure("TCombobox", padding=5, arrowsize=14)
    style.map("TCombobox", fieldbackground=[("readonly", WHITE)])
    for kind in ("TButton", "Primary.TButton", "TCombobox", "TMenubutton", "TSpinbox"):
        style.configure("Compact." + kind, padding=(5, 2), font=(family, -13), width=0)
    style.configure("Compact.Treeview", rowheight=23, font=(family, -13))
    style.configure("Compact.Treeview.Heading", padding=3, font=(family, -13, "bold"))
    header = tk.Frame(root, bg=WHITE, padx=22, pady=12)
    header.pack(fill="x")
    mark = tk.Canvas(header, width=34, height=34, bg=WHITE, highlightthickness=0)
    mark.pack(side="left")
    mark.create_polygon(2, 14, 17, 1, 32, 14, 32, 32, 2, 32, fill=BLUE)
    mark.create_line(9, 23, 14, 23, 17, 14, 20, 23, 26, 23, fill=WHITE, width=2)
    label(header, "Умный дом", 20, INK, True).pack(side="left", padx=12)
    root.header = header


def label(parent, text="", size=14, color=MUTED, bold=False, **kw):
    return tk.Label(parent, text=text, font=(parent.winfo_toplevel().ui_font, -size,
                    "bold" if bold else "normal"), bg=WHITE, fg=color, bd=0, **kw)


def card(parent):
    return tk.Frame(parent, bg=WHITE, highlightbackground=LINE, highlightthickness=1,
                    padx=18, pady=15)


class Dashboard(ReadingsTab):
    def _build(self, parent):
        parent.columnconfigure(0, weight=1)
        header = self.root.header
        self.link_var = tk.StringVar()
        self.link_label = label(header, textvariable=self.link_var, bold=True)
        self.link_label.pack(side="right", padx=(18, 0))
        self.device_var = tk.StringVar()
        self.device_box = ttk.Combobox(header, textvariable=self.device_var, width=21, state="readonly")
        self.device_box.pack(side="right")
        self.device_box.bind("<<ComboboxSelected>>", self._device_changed)
        label(header, "Устройство").pack(side="right", padx=12)
        self.device_row = ttk.Frame(parent)
        self.device_row.grid(row=0, column=0, sticky="ew", padx=12, pady=(16, 12))
        ttk.Label(self.device_row, text="Показания", font=(self.root.ui_font, -23, "bold")).pack(side="left")
        source = card(parent)
        source.grid(row=1, column=0, sticky="ew", padx=12)
        source.columnconfigure(1, weight=1)
        badge, level = pr.source_badge(self.info.kind)
        demo = level == "demo"
        tag = label(source, badge, 13, "#92400E" if demo else "#166534", True, padx=10, pady=5)
        tag.configure(bg="#FEF3C7" if demo else "#DCFCE7")
        tag.grid(row=0, column=0)
        if not demo:
            label(source, self.info.description).grid(row=0, column=1, sticky="w", padx=14)
        self.time_var = tk.StringVar()
        label(source, textvariable=self.time_var).grid(row=0, column=2, sticky="e")
        if self.info.problems:
            label(source, " · ".join(self.info.problems), 13, "#92400E", wraplength=950,
                  justify="left").grid(row=1, column=0, columnspan=3, sticky="w", pady=(6, 0))
        metrics = ttk.Frame(parent)
        metrics.grid(row=2, column=0, sticky="ew", padx=5, pady=14)
        self.notes = {}
        for i, metric in enumerate(pr.metric_cards(None)):
            metrics.columnconfigure(i, weight=1, uniform="metric")
            box = card(metrics)
            box.grid(row=0, column=i, sticky="nsew", padx=7)
            label(box, metric.title, 15, MUTED, True).pack(anchor="w")
            value, note = tk.StringVar(), tk.StringVar()
            number = label(box, size=40, color=INK, bold=True, textvariable=value)
            number.pack(anchor="w", pady=(7, 8))
            hint = label(box, textvariable=note, size=13)
            hint.pack(anchor="w")
            self.notes[metric.title] = hint
            self.card_vars[metric.title] = value, note, number
        parent.rowconfigure(3, weight=1)
        lower = ttk.Frame(parent)
        lower.grid(row=3, column=0, sticky="nsew", padx=5, pady=(0, 12))
        lower.rowconfigure(0, weight=1)
        for i in range(2):
            lower.columnconfigure(i, weight=1, uniform="side")
        self.relay_panel = card(lower)
        self.relay_panel.grid(row=0, column=0, sticky="nsew", padx=7)
        box = card(lower)
        box.grid(row=0, column=1, sticky="nsew", padx=7)
        row = tk.Frame(box, bg=WHITE)
        row.pack(fill="x", pady=(0, 9))
        label(row, "Уведомления", 17, INK, True).pack(side="left")
        self.clear_button = ttk.Button(row, text="Очистить", command=self.clear_alerts)
        self.clear_button.pack(side="right")
        self.demo_job = None
        if self.info.kind == "demo":
            self.demo_button = ttk.Button(row, text="Показать пример", command=self.toggle_demo)
            self.demo_button.pack(side="right", padx=8)
        tk.Frame(box, height=1, bg=LINE).pack(fill="x")
        self.status = label(box, size=13, bold=True, wraplength=480, justify="left")
        self.status.pack(anchor="w", pady=5)
        self.events = tk.Frame(box, bg=WHITE)
        self.alerts = tk.Listbox(self.events, height=6, bg=WHITE, fg=MUTED, activestyle="none",
                                 font=(self.root.ui_font, -14))
        bar = ttk.Scrollbar(self.events, command=self.alerts.yview)
        bar.pack(side="right", fill="y")
        self.alerts.configure(yscrollcommand=bar.set)
        self.alerts.pack(fill="both", expand=True, side="left")
        self.empty = tk.Frame(box, bg=WHITE)
        self.icon = tk.Canvas(self.empty, width=42, height=42, bg=WHITE, highlightthickness=0)
        self.icon.pack()
        self.headline = label(self.empty, size=17, color=INK, bold=True)
        self.headline.pack(pady=(5, 2))
        self.hint = label(self.empty, size=13, wraplength=450)
        self.hint.pack()
        self.reading = self.received = None

    def _show(self, reading, last_received):
        self.reading, self.received = reading, last_received
        super()._show(reading, last_received)
        for key, title in (("temperature", "Температура"), ("humidity", "Влажность")):
            if reading is None or getattr(reading, key) is None or key not in self.limits:
                self.notes[title].configure(fg=MUTED)
                continue
            state = self.thresholds.state(key)
            text = {LOW: "Ниже порога", HIGH: "Выше порога"}.get(state, "В пределах порога")
            limit = self.limits[key]
            value = getattr(reading, key)
            if (state == LOW and value >= limit.low) or (state == HIGH and value <= limit.high):
                text = "Ожидаем устойчивой нормы"
            self.card_vars[title][1].set(text)
            self.notes[title].configure(fg="#B45309" if state else "#15803D")

    def _warning(self):
        if self.read_error:
            return "Не удалось получить показания"
        if self.link.lost:
            return "Нет связи с устройством"
        if self.reading is None or self.received is None:
            return "Ожидаем первый замер"
        if any(self.thresholds.state(key) for key in self.limits):
            return "Есть активные предупреждения"
        if any(getattr(self.reading, key) is None for key in self.limits):
            return "Получены не все показания"
        return ""

    def _render_alerts(self):
        warning = self._warning()
        populated = self.alerts.size() > 0
        self.clear_button.configure(state="normal" if populated else "disabled")
        self.status.configure(text=warning if populated else "", fg="#92400E")
        if populated:
            self.empty.pack_forget()
            self.events.pack(fill="both", expand=True)
            return
        self.events.pack_forget()
        self.empty.pack(expand=True)
        self.icon.delete("all")
        self.icon.create_oval(1, 1, 41, 41, outline="", fill="#FEF3C7" if warning else "#DCFCE7")
        if warning:
            self.icon.create_text(21, 21, text="!", fill="#92400E", font=(self.root.ui_font, -22, "bold"))
        else:
            self.icon.create_line(11, 21, 18, 28, 31, 14, width=3, fill="#15803D")
        self.headline.configure(text=warning or "Всё в порядке")
        self.hint.configure(text="В истории пока нет событий." if warning else
                            "Показания в пределах нормы. Новых предупреждений нет.")

    def _add_alerts(self, alerts):
        super()._add_alerts(alerts)
        self._render_alerts()

    def clear_alerts(self):
        self.stop_demo()
        self.alerts.delete(0, "end")
        self._render_alerts()

    def stop_demo(self):
        if self.demo_job is not None:
            self.root.after_cancel(self.demo_job)
            self.demo_job = None
            self.demo_button.configure(text="Показать пример")

    def toggle_demo(self):
        if self.info.kind != "demo":
            return
        if self.demo_job is not None:
            self.stop_demo()
            return
        sequence = demo_alerts()
        self.demo_button.configure(text="Остановить")

        def advance():
            event = next(sequence, None)
            if event is None:
                self.demo_job = None
                self.demo_button.configure(text="Показать пример")
                return
            self._add_alerts([event])
            self.demo_job = self.root.after(3500, advance)

        advance()

    def bind_relays(self, app):
        box = self.relay_panel
        row = tk.Frame(box, bg=WHITE)
        row.pack(fill="x", pady=(0, 6))
        label(row, "Реле", 17, INK, True).pack(side="left")
        label(row, textvariable=app.relays_tab.status_var, size=13).pack(side="left", padx=12)
        ttk.Button(row, text="Управление", command=lambda: app.notebook.select(app.relays_frame)).pack(side="right")
        for channel, data in app.relays_tab.channels.items():
            tk.Frame(box, bg=LINE, height=1).pack(fill="x", pady=8)
            row = tk.Frame(box, bg=WHITE)
            row.pack(fill="x")
            label(row, f"Канал {channel}  ·  ", 14, INK, True).pack(side="left")
            label(row, textvariable=data["device"], color=INK).pack(side="left")
            pill = label(row, textvariable=data["pill"], bold=True, padx=8, pady=3)
            pill.pack(side="right")

            def repaint(*_, info=data, badge=pill):
                active = info["pill"].get() == "ВКЛ"
                badge.configure(bg="#DCFCE7" if active else BG, fg="#166534" if active else MUTED)
            data["pill"].trace_add("write", repaint)
            repaint()
            label(box, textvariable=data["detail"], size=13, wraplength=480, justify="left").pack(anchor="w")


def scroll_area(parent):
    """Доступ к нижним строкам редактора на небольших экранах."""
    canvas = tk.Canvas(parent, highlightthickness=0, bg=BG)
    vertical = ttk.Scrollbar(parent, orient="vertical", command=canvas.yview)
    horizontal = ttk.Scrollbar(parent, orient="horizontal", command=canvas.xview)
    canvas.configure(yscrollcommand=vertical.set, xscrollcommand=horizontal.set)
    parent.columnconfigure(0, weight=1)
    parent.rowconfigure(0, weight=1)
    canvas.grid(row=0, column=0, sticky="nsew")
    body = ttk.Frame(canvas)
    window = canvas.create_window((0, 0), window=body, anchor="nw")

    def fit(_event):
        # Решаем по размеру всей вкладки, чтобы полосы не удерживали друг друга.
        width, height = parent.winfo_width(), parent.winfo_height()
        need_x = body.winfo_reqwidth() > width
        if need_x:
            height -= horizontal.winfo_reqheight()
        if body.winfo_reqheight() > height:
            vertical.grid(row=0, column=1, sticky="ns")
            width -= vertical.winfo_reqwidth()
        else:
            vertical.grid_remove()
        if body.winfo_reqwidth() > width:
            horizontal.grid(row=1, column=0, sticky="ew")
            if not need_x:
                height -= horizontal.winfo_reqheight()
        else:
            horizontal.grid_remove()
        canvas.itemconfigure(window, width=max(width, body.winfo_reqwidth()),
                             height=max(height, body.winfo_reqheight()))
        canvas.configure(scrollregion=canvas.bbox("all"))

    body.bind("<Configure>", fit)
    parent.bind("<Configure>", fit)
    canvas.bind("<Configure>", fit)
    return body


def compact_controls(parent):
    """Меньше отступы только внутри редакторов. Остальные вкладки сохраняют тему."""
    for child in parent.winfo_children():
        if isinstance(child, (ttk.Button, ttk.Combobox, ttk.Menubutton, ttk.Spinbox, ttk.Treeview)):
            child.configure(style="Compact." + (child.cget("style") or child.winfo_class()))
        elif isinstance(child, ttk.LabelFrame):
            child.configure(padding=(8, 3))
        compact_controls(child)


def finish(app):
    app.readings_tab.bind_relays(app)
    for tab in app.notebook.tabs():
        title = app.notebook.tab(tab, "text")
        app.notebook.tab(tab, text=title.split(" ", 1)[-1])
    app.history_tab.table.tag_configure("odd", background="#F5F8FC")
    app.history_tab.canvas.configure(height=228)
    app.relays_tab.connect_btn.configure(style="Primary.TButton")
    app.relays_tab.write_btn.configure(style="Primary.TButton")
    app.relays_tab.port_box.configure(width=21)
    app.relays_tab.plan_table.configure(height=3)
    app.relays_tab.plan_table.column("note", width=220)
    app.relays_tab.plan_table.column("rule", width=180)
    app.relays_tab.log.configure(font=(app.root.ui_font, -13))
    for data in app.relays_tab.channels.values():
        data["buttons"][-1].configure(text="Перечитать")
    for editor in (app.rules_frame, app.relays_frame, app.sensors_frame):
        compact_controls(editor)
    for child in app.readings_tab.device_row.winfo_children():
        if isinstance(child, ttk.Button):
            child.configure(style="Primary.TButton")
