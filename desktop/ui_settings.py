"""Мастер первого запуска и повторное редактирование профиля."""
import tkinter as tk
from tkinter import ttk

from relay_service import RelayService, list_ports
from settings_service import Settings


class Setup:
    steps = ("Сопряжение", "Порт и устройство", "Пороги уведомлений", "Проверка настроек")

    def __init__(self, root, settings, devices, apply, busy):
        self.apply, self.busy = apply, busy
        self.win = tk.Toplevel(root)
        self.win.title("Настройки умного дома")
        self.win.transient(root)
        self.win.grab_set()
        self.win.geometry("800x560")
        self.mode = tk.StringVar(value="serial" if settings.port else "demo")
        self.port = tk.StringVar(value=settings.port)
        self.device = tk.StringVar(value=settings.device)
        self.devices = devices
        self.values = [tk.StringVar(value=str(v)) for v in
                       (settings.low, settings.high, settings.humidity, settings.timeout)]
        self.popups = tk.BooleanVar(value=settings.popups)
        self.heading = ttk.Label(self.win, font=("Segoe UI", 16, "bold"))
        self.heading.pack(anchor="w", padx=28, pady=22)
        self.body = ttk.Frame(self.win)
        self.body.pack(fill="both", expand=True, padx=28)
        self.status = tk.StringVar()
        ttk.Label(self.win, textvariable=self.status, wraplength=730, foreground="#994415").pack(anchor="w", padx=28)
        footer = ttk.Frame(self.win, padding=24)
        footer.pack(fill="x")
        ttk.Button(footer, text="Отмена", command=self.win.destroy).pack(side="left")
        self.next = ttk.Button(footer, command=self.advance)
        self.next.pack(side="right")
        self.back = ttk.Button(footer, text="Назад", command=lambda: self.show(self.step-1))
        self.back.pack(side="right", padx=12)
        self.show(0)

    def note(self, text):
        ttk.Label(self.body, text=text, wraplength=720, justify="left").pack(anchor="w", pady=6)

    def show(self, step):
        self.step = step
        for widget in self.body.winfo_children():
            widget.destroy()
        self.status.set("")
        self.heading.configure(text=f"{step+1} из 4    {self.steps[step]}")
        self.back.configure(state="normal" if step else "disabled")
        self.next.configure(text="Сохранить" if step == 3 else "Далее")
        if step == 0:
            self.note("Управление реле")
            for title, mode in (("Демо-плата без оборудования", "demo"), ("Arduino через Bluetooth", "serial")):
                ttk.Radiobutton(self.body, text=title, variable=self.mode, value=mode).pack(anchor="w", pady=6)
            self.note("Для Arduino включите питание платы. В настройках Bluetooth компьютера добавьте JDY-31 и завершите сопряжение. В Windows выберите исходящий COM-порт на следующем шаге.")
            self.note("Показания и журнал читаются отдельно из источника на вкладке «Показания». Выбор порта здесь относится к реле.")
        elif step == 1:
            self.note("Устройство для показаний и журнала")
            ttk.Combobox(self.body, values=self.devices, textvariable=self.device,
                         state="readonly", width=42).pack(anchor="w")
            if self.mode.get() == "serial":
                self.note("Порт реле · для работы нужен pyserial")
                row = ttk.Frame(self.body)
                row.pack(fill="x")
                self.box = ttk.Combobox(row, textvariable=self.port, width=28)
                self.box.pack(side="left")
                ttk.Button(row, text="Обновить", command=self.scan).pack(side="left", padx=8)
                self.scan()
                self.note("Если порт занят, отключите телефон и остановите приёмник телеметрии перед проверкой. Можно ввести имя порта вручную.")
            ttk.Button(self.body, text="Проверить связь", command=self.probe).pack(anchor="w", pady=8)
        elif step == 2:
            for label, var in zip(("Температура ниже, °C", "Температура выше, °C",
                                   "Влажность выше, %", "Нет данных более, с"), self.values):
                row = ttk.Frame(self.body)
                row.pack(fill="x", pady=7)
                ttk.Label(row, text=label, width=32).pack(side="left")
                ttk.Entry(row, textvariable=var, width=12).pack(side="left")
            ttk.Checkbutton(self.body, text="Всплывающие уведомления в приложении",
                            variable=self.popups).pack(anchor="w", pady=12)
            self.note("События сохраняются в списке на вкладке «Показания» до закрытия приложения или смены устройства.")
        else:
            s = self.result
            self.note(f"Показания и журнал · {s.device or 'первое доступное устройство'}")
            self.note(f"Реле · {s.port or 'демо-плата'}")
            self.note(f"Температура вне {s.low:g}…{s.high:g} °C, влажность выше {s.humidity:g} %")
            self.note(f"Нет данных более {s.timeout} с. Уведомления {'включены' if s.popups else 'выключены'}.")
            self.note("После сохранения нажмите «Подключить» на вкладке «Реле», когда порт свободен.")

    def scan(self):
        ports = [name for name, _ in list_ports()]
        self.box.configure(values=ports)
        self.status.set("" if ports else "Порты не найдены. Проверьте сопряжение и установку pyserial.")

    def selected_port(self):
        return self.port.get().strip() if self.mode.get() == "serial" else ""

    def probe(self):
        port = self.selected_port()
        if self.mode.get() == "serial" and not port:
            self.status.set("Введите или выберите порт")
            return
        if self.busy():
            self.status.set("Сначала отключите плату на вкладке «Реле»")
            return
        service = RelayService()
        connect = service.connect(self.mode.get(), port)
        read = service.submit(lambda client: client.read_all())
        service.shutdown()  # закрытие в очереди после чтения, даже если окно уже закрыто
        self.status.set("Проверяем оба канала…")
        for button in (self.next, self.back):
            button.configure(state="disabled")
        for child in self.body.winfo_children():
            if isinstance(child, ttk.Button):
                child.configure(state="disabled")

        def poll():
            if not read.done():
                self.win.after(100, poll)
                return
            error = connect.exception() or read.exception()
            name = port or "Демо-плата"
            self.status.set(f"{name} · {error}" if error else f"{name} · оба канала ответили")
            for button in (self.next, self.back, *self.body.winfo_children()):
                if isinstance(button, ttk.Button):
                    button.configure(state="normal")
        poll()

    def advance(self):
        if self.step == 1 and self.mode.get() == "serial" and not self.selected_port():
            self.status.set("Введите или выберите порт")
            return
        if self.step == 2:
            try:
                low, high, humidity, timeout = [v.get().strip().replace(",", ".") for v in self.values]
                numbers = float(low), float(high), float(humidity), int(timeout)
            except ValueError:
                self.status.set("Введите числовые пороги и целое число секунд")
                return
            try:
                self.result = Settings(self.device.get(), self.selected_port(), *numbers, self.popups.get())
            except ValueError as error:
                self.status.set(str(error))
                return
        if self.step == 3:
            try:
                self.apply(self.result)
            except (OSError, ValueError) as error:
                self.status.set(str(error))
                return
            self.win.destroy()
        else:
            self.show(self.step + 1)


class Popup:
    """Одно немодальное окно на группу одновременных событий."""
    def __init__(self, root):
        self.root = root
        self.window = None

    def show(self, device, alerts):
        if self.window and self.window.winfo_exists():
            self.window.destroy()
        win = self.window = tk.Toplevel(self.root)
        win.title(device or "Умный дом")
        win.transient(self.root)
        ttk.Label(win, text="\n".join(a.message for a in alerts), padding=18,
                  wraplength=420).pack()
        win.geometry(f"+{max(0,self.root.winfo_rootx()+30)}+{max(0,self.root.winfo_rooty()+65)}")
        win.after(6000, win.destroy)
