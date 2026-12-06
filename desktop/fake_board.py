"""Поддельная плата: отвечает на команды реле как прошивка Nano.

Нужна, чтобы проверять приложение без железа и без Bluetooth. Эмулятор
receiver/emulate_serial.py воспроизводит только телеметрию, а на команды реле
не отвечает.

Объект ведёт себя как транспорт RelayClient: write(bytes) принимает то, что
приложение «отправило в порт», readline() отдаёт то, что «пришло от платы».
Правила проверяются так же, как в src/Relays.cpp (validRule). Датчиков здесь
нет, поэтому правила по датчикам не срабатывают: выход включён только в
ручном режиме M.

Сбои включаются полями, которые уменьшаются после каждого срабатывания:
    drop_commands  плата не получит ближайшие N команд;
    lose_replies   команда выполнится, но ответ потеряется;
    reject_next    ближайшая команда получит RELAYERR с этим кодом.
"""

from __future__ import annotations

import time
from collections import deque

DATA_LINE = b"DATA:5-%d;T:23.4;H:48.2;L:620;CO:310;DT:NO_RTC\n"


def _valid_hhmm(value: int) -> bool:
    return 0 <= value < 2400 and value % 100 < 60


def _valid_rule(kind: str, on: int, off: int) -> bool:
    """Те же проверки, что validRule() в src/Relays.cpp."""
    if kind == "X":
        return on == 0 and off == 0
    if kind == "H":
        return 0 <= on <= 100 and 0 <= off <= on
    if kind == "B":
        return 0 <= on <= 1023 and 0 <= off <= on
    if kind == "L":
        return 0 <= off <= 1023 and 0 <= on < off
    if kind == "S":
        return _valid_hhmm(on) and _valid_hhmm(off) and on != off
    return False


class FakeBoard:
    def __init__(self, sleep=time.sleep, poll: float = 0.1):
        self.rules = {1: ("X", 0, 0), 2: ("X", 0, 0)}
        self.modes = {1: "A", 2: "A"}
        self.received: list[str] = []   # принятые команды RC, по порядку

        self.drop_commands = 0
        self.lose_replies = 0
        self.reject_next: str | None = None
        self.data_before_reply = 0      # сколько кадров DATA вставить перед ответом
        self.split_replies = False      # отдавать ответ двумя частями
        self.corrupt_store = False      # сохранить порог неверно (проверка подтверждения)

        self._sleep = sleep
        self._poll = poll
        self._pending = bytearray()
        self._out: deque[bytes] = deque()
        self._data_counter = 0

    # --- транспорт ---------------------------------------------------------

    def write(self, data: bytes) -> int:
        self._pending += data
        while b"\n" in self._pending:
            index = self._pending.index(b"\n")
            line = bytes(self._pending[:index]).rstrip(b"\r")
            del self._pending[:index + 1]
            self._handle(line)
        return len(data)

    def readline(self) -> bytes:
        """Следующая порция от платы. Пустые байты, если ничего нет (как тайм-аут чтения)."""
        if self._out:
            return self._out.popleft()
        self._sleep(self._poll)
        return b""

    def inject(self, line: bytes) -> None:
        """Подложить в выход платы произвольную строку (например, устаревший ответ)."""
        self._out.append(line if line.endswith(b"\n") else line + b"\n")

    # --- поведение прошивки ------------------------------------------------

    def _handle(self, line: bytes) -> None:
        text = line.decode("ascii", "replace").strip()
        if not text.startswith("RC:"):
            return  # READY, ACK и прочее плата здесь не интересует
        self.received.append(text)
        if self.drop_commands:
            self.drop_commands -= 1
            return
        parts = text.split(":")
        try:
            command_id, channel = int(parts[1]), int(parts[2])
            action, args = parts[3], parts[4:]
        except (IndexError, ValueError):
            return
        if channel not in self.rules:
            self._reply(f"RELAYERR:{command_id}:ARG")
            return
        if self.reject_next:
            code, self.reject_next = self.reject_next, None
            self._reply(f"RELAYERR:{command_id}:{code}")
            return

        if action == "G" and not args:
            pass
        elif action == "S" and len(args) == 3 and args[1].isdigit() and args[2].isdigit():
            kind, on, off = args[0], int(args[1]), int(args[2])
            if not _valid_rule(kind, on, off):
                self._reply(f"RELAYERR:{command_id}:ARG")
                return
            self.rules[channel] = (kind, on + 1 if self.corrupt_store else on, off)
            self.modes[channel] = "A"      # запись правила отменяет принудительное выключение
        elif action == "M" and len(args) == 1 and args[0].isdigit() and 1 <= int(args[0]) <= 3600:
            self.modes[channel] = "M"
        elif action == "O" and not args:
            self.modes[channel] = "O"
        elif action == "A" and not args:
            self.modes[channel] = "A"
        else:
            self._reply(f"RELAYERR:{command_id}:ARG")
            return
        self._reply(self._state_line(command_id, channel))

    def _state_line(self, command_id: int, channel: int) -> str:
        kind, on, off = self.rules[channel]
        mode = self.modes[channel]
        output = "1" if mode == "M" else "0"
        return f"RELAY:{command_id}:{channel}:{output}:{mode}:{kind}:{on}:{off}:0"

    def _reply(self, text: str) -> None:
        if self.lose_replies:
            self.lose_replies -= 1
            return
        for _ in range(self.data_before_reply):
            self._data_counter += 1
            self._out.append(DATA_LINE % self._data_counter)
        payload = text.encode("ascii") + b"\n"
        if self.split_replies:
            half = len(payload) // 2
            self._out.append(payload[:half])
            self._out.append(payload[half:])
        else:
            self._out.append(payload)
