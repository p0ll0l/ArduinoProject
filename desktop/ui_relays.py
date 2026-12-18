"""Вкладка «Реле»: подключение к плате, два канала, правило для платы, журнал команд.

Тут только отрисовка и порядок действий. Команды плате идут через RelayService в рабочем
потоке, окно не зависает: результат забирается опросом через after().
Подписи состояний и ошибок берутся из presenters.py, проверка значений правила из rule_form.py.
"""

import tkinter as tk
from datetime import datetime
from tkinter import ttk

import presenters as pr
from relay_client import RelayTimeout
from relay_service import RelayService, list_ports
from rule_form import KIND_BY_TITLE, KINDS, parse_rule_form
from rule_planner import BoardRule, plan_rules

DEVICES = ["кондиционер", "обогреватель", "освещение", "вентилятор", "сигнализация"]
DEFAULT_CHANNEL_DEVICES = {1: "вентилятор", 2: "освещение"}

LEVEL_COLORS = {"on": "#15803D", "off": "#4B5563", "wait": "#B45309", "error": "#B91C1C",
                "ok": "#15803D", "info": "#111827", "none": "#4B5563"}
FONT_BOLD = ("Segoe UI", 11, "bold")
FONT_STATE = ("Segoe UI", 18, "bold")


def _plain_rule(rule) -> str:
    return f"{rule.get('device', '?')}: {rule.get('action', '?')}"


class RelaysTab:
    POLL_MS = 100
    MAX_LOG = 200

    def __init__(self, root, parent, rules_getter, service=None, describe_rule=_plain_rule):
        self.root = root
        self.compact = getattr(root, "figma", False)
        self.rules_getter = rules_getter
        self.describe_rule = describe_rule
        self.service = service or RelayService()
        self.pending = []          # [(подпись, Future, канал, обработчик успеха)]
        self._poll_id = None
        self.channels = {}         # канал -> {"pill", "detail", "device", "buttons", "minutes"}
        self.plans = []
        self._port_values = []
        self._build(parent)
        self._refresh_ports()
        self._refresh_plan()
        self._update_controls()

    # ------------------------------------------------------------ построение

    def _build(self, parent):
        parent.columnconfigure(0, weight=1)
        parent.rowconfigure(3, weight=1)
        self._build_connection(parent)
        self._build_channels(parent)
        self._build_rules(parent)
        self._build_log(parent)

    def _build_connection(self, parent):
        box = ttk.LabelFrame(parent, text="Подключение к плате", padding=10)
        box.grid(row=0, column=0, sticky="ew", padx=16, pady=(3, 2) if self.compact else (12, 4))
        row = ttk.Frame(box)
        row.pack(fill="x")
        self.mode_var = tk.StringVar(value="demo")
        ttk.Radiobutton(row, text="Демо-плата (без железа)", value="demo", variable=self.mode_var,
                        command=self._update_controls).pack(side="left")
        ttk.Radiobutton(row, text="Реальная плата (COM-порт)", value="serial", variable=self.mode_var,
                        command=self._update_controls).pack(side="left", padx=12)
        self.port_var = tk.StringVar()
        self.port_box = ttk.Combobox(row, textvariable=self.port_var, state="readonly", width=34)
        self.port_box.pack(side="left")
        ttk.Button(row, text="Обновить порты", command=self._refresh_ports).pack(side="left", padx=6)
        self.connect_btn = ttk.Button(row, text="Подключить", command=self._connect)
        self.connect_btn.pack(side="left", padx=(12, 4))
        self.disconnect_btn = ttk.Button(row, text="Отключить", command=self._disconnect)
        self.disconnect_btn.pack(side="left")
        self.status_var = tk.StringVar(value="Не подключено")
        if not self.compact:
            ttk.Label(box, textvariable=self.status_var, font=FONT_BOLD).pack(anchor="w", pady=(6, 0))
            ttk.Label(box, wraplength=1100, justify="left", foreground=LEVEL_COLORS["none"],
                      text="Реальная плата: перед подключением закройте приёмник телеметрии и другие "
                           "программы, использующие Bluetooth-порт (порт принимает одно подключение). "
                           "Пока приложение держит порт, запись показаний в базу не идёт.").pack(anchor="w")
            self.fault_btn = ttk.Button(box, text="Демо-сбой: плата не ответит на следующую команду",
                                        command=self._demo_fault)
            self.fault_btn.pack(anchor="w", pady=(6, 0))
            return
        details = ttk.Frame(box)
        details.pack(fill="x", pady=(3, 0))
        ttk.Label(details, textvariable=self.status_var, font=FONT_BOLD).pack(side="left")
        self.fault_btn = ttk.Button(details, text="Демо-сбой: пропустить ответ", command=self._demo_fault)
        self.fault_btn.pack(side="right")
        ttk.Label(details, wraplength=560, justify="left", foreground=LEVEL_COLORS["none"],
                  text="Перед подключением закройте приёмник и освободите порт. "
                       "Пока порт занят, запись показаний приостановлена.").pack(side="left", padx=12)

    def _build_channels(self, parent):
        frame = ttk.Frame(parent)
        frame.grid(row=1, column=0, sticky="ew", padx=10)
        for column, channel in enumerate((1, 2)):
            frame.columnconfigure(column, weight=1, uniform="channels")
            box = ttk.LabelFrame(frame, text=f"Канал {channel}", padding=10)
            box.grid(row=0, column=column, sticky="nsew", padx=6, pady=2)
            device = tk.StringVar(value=DEFAULT_CHANNEL_DEVICES[channel])
            top = ttk.Frame(box)
            top.pack(fill="x")
            ttk.Label(top, text="Устройство:").pack(side="left")
            device_box = ttk.Combobox(top, textvariable=device, values=DEVICES, state="readonly", width=16)
            device_box.pack(side="left", padx=6)
            device_box.bind("<<ComboboxSelected>>", lambda _e: self._refresh_plan())
            pill, detail = tk.StringVar(value="—"), tk.StringVar(value="Подключитесь к плате и нажмите «Перечитать состояние».")
            pill_label = ttk.Label(top if self.compact else box, textvariable=pill,
                                   font=FONT_BOLD if self.compact else FONT_STATE, foreground=LEVEL_COLORS["none"])
            if self.compact:
                pill_label.pack(side="right", padx=5)
            else:
                pill_label.pack(anchor="w", pady=(6, 0))
            ttk.Label(box, textvariable=detail, wraplength=480, justify="left").pack(anchor="w")
            controls = ttk.Frame(box)
            controls.pack(anchor="w", pady=(3, 0))
            minutes = tk.StringVar(value="30")
            buttons = [
                ttk.Button(controls, text="Включить на", command=lambda c=channel: self._manual(c)),
            ]
            buttons[0].pack(side="left")
            ttk.Spinbox(controls, from_=1, to=60, width=4, textvariable=minutes).pack(side="left", padx=4)
            ttk.Label(controls, text="мин").pack(side="left", padx=(0, 8))
            for text, handler in (("Выключить", self._force_off), ("Авто", self._auto),
                                  ("Перечитать состояние", self._read)):
                button = ttk.Button(controls, text=text, command=lambda c=channel, h=handler: h(c))
                button.pack(side="left", padx=3)
                buttons.append(button)
            self.channels[channel] = {"pill": pill, "detail": detail, "label": pill_label,
                                      "device": device, "buttons": buttons, "minutes": minutes}

    def _build_rules(self, parent):
        frame = ttk.Frame(parent)
        frame.grid(row=2, column=0, sticky="ew", padx=10)
        frame.columnconfigure(1, weight=1)

        editor = ttk.LabelFrame(frame, text="Правило для платы (работает без компьютера)", padding=10)
        editor.grid(row=0, column=0, sticky="nsew", padx=6, pady=2)
        self.rule_channel = tk.StringVar(value="1")
        self.rule_kind = tk.StringVar(value=KINDS["H"][0])
        self.on_label, self.off_label = tk.StringVar(), tk.StringVar()
        self.on_value, self.off_value = tk.StringVar(), tk.StringVar()
        row = ttk.Frame(editor)
        row.pack(anchor="w")
        ttk.Label(row, text="Канал:").pack(side="left")
        ttk.Combobox(row, textvariable=self.rule_channel, values=["1", "2"], state="readonly",
                     width=3).pack(side="left", padx=6)
        kind_box = ttk.Combobox(row, textvariable=self.rule_kind, values=[v[0] for v in KINDS.values()],
                                state="readonly", width=28)
        kind_box.pack(side="left", padx=6)
        kind_box.bind("<<ComboboxSelected>>", lambda _e: self._kind_changed())
        fields = ttk.Frame(editor)
        fields.pack(anchor="w", pady=3)
        ttk.Label(fields, textvariable=self.on_label).grid(row=0, column=0, sticky="w", padx=(0, 12))
        ttk.Entry(fields, textvariable=self.on_value, width=10).grid(row=1, column=0, padx=(0, 12))
        ttk.Label(fields, textvariable=self.off_label).grid(row=0, column=1, sticky="w")
        ttk.Entry(fields, textvariable=self.off_value, width=10).grid(row=1, column=1)
        self.rule_hint = tk.StringVar(value="Запись правила подтверждает плата.")
        self.rule_hint_label = ttk.Label(editor, textvariable=self.rule_hint, wraplength=420, justify="left")
        self.rule_hint_label.pack(anchor="w")
        buttons = ttk.Frame(editor)
        buttons.pack(anchor="w", pady=(3, 0))
        self.write_btn = ttk.Button(buttons, text="Записать в плату", command=self._write_rule)
        self.write_btn.pack(side="left")
        self.clear_btn = ttk.Button(buttons, text="Стереть правило", command=self._clear_rule)
        self.clear_btn.pack(side="left", padx=6)
        self._kind_changed()

        plan = ttk.LabelFrame(frame, text="Где выполняются правила", padding=10)
        plan.grid(row=0, column=1, sticky="nsew", padx=6, pady=2)
        table_frame = ttk.Frame(plan)
        table_frame.pack(fill="x")
        self.plan_table = ttk.Treeview(table_frame, columns=("rule", "where", "note"), show="headings", height=4)
        for key, title, width in (("rule", "Правило", 220), ("where", "Где работает", 110),
                                  ("note", "Пояснение", 300)):
            self.plan_table.heading(key, text=title)
            self.plan_table.column(key, width=width, anchor="w")
        scroll = ttk.Scrollbar(table_frame, orient="vertical", command=self.plan_table.yview)
        scroll.pack(side="right", fill="y")
        self.plan_table.configure(yscrollcommand=scroll.set)
        self.plan_table.pack(side="left", fill="x", expand=True)
        row = ttk.Frame(plan)
        row.pack(anchor="w", pady=(6, 0))
        ttk.Button(row, text="Обновить", command=self._refresh_plan).pack(side="left")
        self.upload_btn = ttk.Button(row, text="Записать подходящие в плату", command=self._write_plans)
        self.upload_btn.pack(side="left", padx=6)

    def _build_log(self, parent):
        box = ttk.LabelFrame(parent, text="Журнал команд", padding=8)
        box.grid(row=3, column=0, sticky="nsew", padx=16, pady=(2, 4))
        self.log = tk.Listbox(box, height=2 if self.compact else 6, activestyle="none")
        scroll = ttk.Scrollbar(box, orient="vertical", command=self.log.yview)
        self.log.configure(yscrollcommand=scroll.set)
        self.log.pack(side="left", fill="both", expand=True)
        scroll.pack(side="right", fill="y")

    # ------------------------------------------------------------ журнал и состояние

    def _log(self, text, level="info"):
        self.log.insert(0, f"{datetime.now():%H:%M:%S}  {text}")
        self.log.itemconfig(0, foreground=LEVEL_COLORS[level])
        while self.log.size() > self.MAX_LOG:
            self.log.delete("end")

    def _set_channel(self, channel, pill, level, detail):
        info = self.channels[channel]
        info["pill"].set(pill)
        info["detail"].set(detail)
        info["label"].configure(foreground=LEVEL_COLORS[level])

    def _apply(self, result):
        """Показать состояние из ответа платы (одно или оба канала)."""
        states = result.values() if isinstance(result, dict) else [result]
        for state in states:
            text, level = pr.relay_status(state)
            self._set_channel(state.channel, text, level, pr.relay_detail(state))

    def _update_controls(self):
        connected, busy = self.service.connected, bool(self.pending)
        usable = "normal" if connected and not busy else "disabled"
        for info in self.channels.values():
            for button in info["buttons"]:
                button.configure(state=usable)
        for button in (self.write_btn, self.clear_btn, self.upload_btn):
            button.configure(state=usable)
        self.connect_btn.configure(state="disabled" if connected or busy else "normal")
        self.disconnect_btn.configure(state="normal" if connected and not busy else "disabled")
        self.port_box.configure(state="readonly" if self.mode_var.get() == "serial" and not connected
                                else "disabled")
        self.fault_btn.configure(state="normal" if connected and self.service.mode == "demo" and not busy
                                 else "disabled")

    # ------------------------------------------------------------ задания в рабочем потоке

    def _run(self, label, operation, channel=None, on_success=None):
        if not self.service.connected:
            self._log(f"{label}: нет подключения к плате", "error")
            return
        channels = [channel] if channel else list(self.channels)
        for ch in channels:
            self._set_channel(ch, "Ожидание ответа…", "wait", "команда отправлена")
        self._log(f"{label}…")
        self._enqueue(label, self.service.submit(operation), channel, on_success or self._apply,
                      log_success=on_success is None)

    def _enqueue(self, label, future, channel, on_success, log_success=False):
        self.pending.append((label, future, channel, on_success, log_success))
        self._update_controls()
        if self._poll_id is None:
            self._poll_id = self.root.after(self.POLL_MS, self._poll)

    def _poll(self):
        self._poll_id = None
        try:
            for job in list(self.pending):
                label, future, channel, on_success, log_success = job
                if not future.done():
                    continue
                self.pending.remove(job)
                try:
                    result = future.result()
                except Exception as error:
                    self._failed(label, channel, error)
                else:
                    if log_success:
                        self._log(f"{label}: подтверждено платой", "ok")
                    on_success(result)
            self._update_controls()
        except tk.TclError:
            return   # окно закрыто
        if self.pending:
            self._poll_id = self.root.after(self.POLL_MS, self._poll)

    def _failed(self, label, channel, error):
        text = pr.relay_error_text(error)
        if label == "Подключение":
            text += " Возможно, порт занят приёмником или другой программой."
            self.status_var.set("Не подключено")
        self._log(f"{label}: {text}", "error")
        channels = [channel] if channel else (list(self.channels) if self.service.connected else [])
        for ch in channels:
            if isinstance(error, RelayTimeout):
                self._set_channel(ch, "Нет ответа", "error", text)
            else:
                self._set_channel(ch, "Ошибка", "error", text)

    # ------------------------------------------------------------ подключение

    def _refresh_ports(self):
        ports = list_ports()
        self._port_values = [f"{device} — {description}" for device, description in ports]
        self.port_box.configure(values=self._port_values)
        if self._port_values and not self.port_var.get():
            self.port_var.set(self._port_values[0])

    def _selected_port(self):
        value = self.port_var.get().strip()
        return value.split(" — ")[0] if value else None

    def _connect(self):
        mode, port = self.mode_var.get(), self._selected_port()
        if mode == "serial" and not port:
            self._log("Подключение: выберите COM-порт (или «Обновить порты»)", "error")
            return
        self.status_var.set("Подключение…")
        self._log("Подключение…")
        self._enqueue("Подключение", self.service.connect(mode, port), None,
                      lambda connected_mode: self._connected(connected_mode, port))

    def _connected(self, mode, port):
        self.status_var.set("Подключено: демо-плата" if mode == "demo" else f"Подключено: {port}")
        self._log("Подключено", "ok")
        self._read(None)

    def _disconnect(self):
        def done(_result):
            self.status_var.set("Не подключено")
            for channel in self.channels:
                self._set_channel(channel, "—", "none", "Нет подключения к плате.")
            self._log("Отключено")
        self._enqueue("Отключение", self.service.disconnect(), None, done)

    def _demo_fault(self):
        if self.service.board is not None:
            self.service.board.drop_commands = 1
            self._log("Демо: следующая команда останется без ответа", "error")

    # ------------------------------------------------------------ команды каналов

    def _read(self, channel):
        if channel is None:
            self._run("Чтение состояния реле", lambda c: c.read_all())
        else:
            self._run(f"Канал {channel}: чтение состояния", lambda c: c.read_state(channel), channel)

    def _manual(self, channel):
        text = self.channels[channel]["minutes"].get().strip()
        if not text.isdigit() or not 1 <= int(text) <= 60:
            self._log(f"Канал {channel}: время включения от 1 до 60 минут", "error")
            return
        minutes = int(text)
        self._run(f"Канал {channel}: включить на {minutes} мин",
                  lambda c: c.manual_on(channel, minutes * 60), channel)

    def _force_off(self, channel):
        self._run(f"Канал {channel}: выключить", lambda c: c.force_off(channel), channel)

    def _auto(self, channel):
        self._run(f"Канал {channel}: автоматический режим", lambda c: c.auto(channel), channel)

    # ------------------------------------------------------------ правило для платы

    def _kind(self):
        return KIND_BY_TITLE.get(self.rule_kind.get(), "H")

    def _kind_changed(self):
        _title, on_label, off_label, (on, off) = KINDS[self._kind()]
        self.on_label.set(on_label)
        self.off_label.set(off_label)
        self.on_value.set(on)
        self.off_value.set(off)

    def _write_rule(self):
        channel = int(self.rule_channel.get())
        try:
            plan = parse_rule_form(channel, self._kind(), self.on_value.get(), self.off_value.get())
        except ValueError as error:
            self.rule_hint.set(str(error))
            self.rule_hint_label.configure(foreground=LEVEL_COLORS["error"])
            self._log(f"Правило не записано: {error}", "error")
            return
        self.rule_hint.set("Запись правила подтверждает плата.")
        self.rule_hint_label.configure(foreground=LEVEL_COLORS["info"])
        self._run(f"Канал {channel}: записать правило ({pr.rule_text(plan.kind, plan.on, plan.off)})",
                  lambda c: c.write_rule(plan), channel)

    def _clear_rule(self):
        channel = int(self.rule_channel.get())
        self._run(f"Канал {channel}: стереть правило", lambda c: c.clear_rule(channel), channel)

    # ------------------------------------------------------------ правила со вкладки «Правила»

    def _device_channels(self):
        return {info["device"].get(): channel for channel, info in self.channels.items()}

    def _refresh_plan(self):
        rules = list(self.rules_getter())
        self.plans = plan_rules(rules, self._device_channels())
        self.plan_table.delete(*self.plan_table.get_children())
        for rule, plan in zip(rules, self.plans):
            if isinstance(plan, BoardRule):
                where = f"плата, канал {plan.channel}"
                note = pr.rule_text(plan.kind, plan.on, plan.off)
            else:
                where, note = "только ПК", plan.reason
            self.plan_table.insert("", "end", values=(self.describe_rule(rule), where, note))

    def _write_plans(self):
        self._refresh_plan()
        boards = [plan for plan in self.plans if isinstance(plan, BoardRule)]
        if not boards:
            self._log("Нет правил, которые можно записать в плату (см. таблицу справа)", "error")
            return

        def operation(client):
            results = []
            for plan in boards:
                try:
                    results.append((plan, client.write_rule(plan)))
                except Exception as error:
                    results.append((plan, error))
            return results

        def done(results):
            for plan, outcome in results:
                title = f"Канал {plan.channel}: правило ({pr.rule_text(plan.kind, plan.on, plan.off)})"
                if isinstance(outcome, Exception):
                    self._failed(title, plan.channel, outcome)
                else:
                    self._log(f"{title}: записано, подтверждено платой", "ok")
                    self._apply(outcome)
        self._run(f"Запись правил в плату ({len(boards)})", operation, None, done)
