"""Команды реле и разбор ответов платы Arduino Nano.

Формат описан в receiver/RELAYS.md. Модуль ничего не отправляет сам:
он только собирает байты команды и разбирает строки ответа. Поэтому его
можно проверять тестами без платы и без Bluetooth.

Запрос:  RC:<id>:<канал>:<действие>[:<аргументы>]\\n
Ответ:   RELAY:<id>:<канал>:<выход>:<режим>:<правило>:<вкл>:<выкл>:<уровень>
Ошибка:  RELAYERR:<id>:<код>

Проверки значений повторяют проверки прошивки (src/Relays.cpp), чтобы
приложение не отправляло то, что плата всё равно отклонит.
"""

from __future__ import annotations

import threading
from dataclasses import dataclass

CHANNELS = (1, 2)
MAX_ID = 65535
MANUAL_MAX_SECONDS = 3600

MODES = {"A": "автоматически", "M": "ручной таймер", "O": "принудительно выключено"}
RULE_TYPES = {
    "X": "нет правила",
    "H": "влажность выше порога",
    "L": "свет ниже порога",
    "B": "свет выше порога",
    "S": "расписание",
}


class ProtocolError(ValueError):
    """Некорректная команда или строка ответа."""


# --------------------------------------------------------------- команды

def _is_int(value) -> bool:
    return isinstance(value, int) and not isinstance(value, bool)


def _valid_hhmm(value: int) -> bool:
    return 0 <= value < 2400 and value % 100 < 60


def _command(command_id: int, channel: int, action: str, *args: int | str) -> bytes:
    if not _is_int(command_id) or not 1 <= command_id <= MAX_ID:
        raise ProtocolError(f"id команды должен быть от 1 до {MAX_ID}")
    if not _is_int(channel) or channel not in CHANNELS:
        raise ProtocolError("канал реле должен быть 1 или 2")
    fields = ["RC", str(command_id), str(channel), action, *map(str, args)]
    return (":".join(fields) + "\n").encode("ascii")


def read_state(command_id: int, channel: int) -> bytes:
    """Прочитать состояние и сохранённое правило канала."""
    return _command(command_id, channel, "G")


def set_humidity_above(command_id: int, channel: int, on: int, off: int) -> bytes:
    """Включить при `on` % и выше, выключить при `off` % и ниже.

    При on == off включение строго выше порога, без гистерезиса.
    Пороги целые, в процентах.
    """
    if not (_is_int(on) and _is_int(off) and 0 <= on <= 100 and 0 <= off <= on):
        raise ProtocolError("влажность: 0 <= off <= on <= 100")
    return _command(command_id, channel, "S", "H", on, off)


def set_light_above(command_id: int, channel: int, on: int, off: int) -> bytes:
    """Включить выше `on`, выключить при `off` и ниже (off <= on). Единицы АЦП, 0..1023."""
    if not (_is_int(on) and _is_int(off) and 0 <= on <= 1023 and 0 <= off <= on):
        raise ProtocolError("свет выше порога: 0 <= off <= on <= 1023")
    return _command(command_id, channel, "S", "B", on, off)


def set_light_below(command_id: int, channel: int, on: int, off: int) -> bytes:
    """Включить при `on` и ниже, выключить при `off` и выше (on < off). Единицы АЦП, 0..1023."""
    if not (_is_int(on) and _is_int(off) and 0 <= on < off <= 1023):
        raise ProtocolError("свет ниже порога: 0 <= on < off <= 1023")
    return _command(command_id, channel, "S", "L", on, off)


def set_schedule(command_id: int, channel: int, start_hhmm: int, end_hhmm: int) -> bytes:
    """Ежедневно включать с start до end по часам DS3231, время в виде ЧЧММ (1900 = 19:00)."""
    if not (_is_int(start_hhmm) and _is_int(end_hhmm)
            and _valid_hhmm(start_hhmm) and _valid_hhmm(end_hhmm)
            and start_hhmm != end_hhmm):
        raise ProtocolError("расписание: время ЧЧММ, начало не равно концу")
    return _command(command_id, channel, "S", "S", start_hhmm, end_hhmm)


def clear_rule(command_id: int, channel: int) -> bytes:
    """Стереть правило и выключить канал."""
    return _command(command_id, channel, "S", "X", 0, 0)


def manual_on(command_id: int, channel: int, seconds: int) -> bytes:
    """Включить вручную на `seconds` секунд (1..3600), затем вернуться к автоматике."""
    if not _is_int(seconds) or not 1 <= seconds <= MANUAL_MAX_SECONDS:
        raise ProtocolError(f"ручное включение: от 1 до {MANUAL_MAX_SECONDS} секунд")
    return _command(command_id, channel, "M", seconds)


def force_off(command_id: int, channel: int) -> bytes:
    """Выключить до команды auto, записи нового правила или перезапуска платы."""
    return _command(command_id, channel, "O")


def auto(command_id: int, channel: int) -> bytes:
    """Вернуть автоматический режим."""
    return _command(command_id, channel, "A")


class CommandIds:
    """Выдаёт id команд 1..65535 по кругу. Безопасно для нескольких потоков."""

    def __init__(self, start: int = 1):
        if not _is_int(start) or not 1 <= start <= MAX_ID:
            raise ValueError("start вне диапазона id")
        self._next = start
        self._lock = threading.Lock()

    def next(self) -> int:
        with self._lock:
            current = self._next
            self._next = current % MAX_ID + 1
            return current


# ---------------------------------------------------------------- ответы

@dataclass(frozen=True)
class RelayState:
    """Ответ RELAY: состояние канала после команды."""

    command_id: int
    channel: int
    output_on: bool  # плата подала сигнал включения (физически контакты не проверяются)
    mode: str  # A, M или O
    rule: str  # X, H, L, B или S
    on: int
    off: int
    level: str  # "0" active LOW, "1" active HIGH, "?" не настроен


@dataclass(frozen=True)
class RelayError:
    """Ответ RELAYERR: плата отклонила команду (ARG, LEVEL или EEPROM)."""

    command_id: int
    code: str


def parse_reply(line: bytes | str) -> RelayState | RelayError | None:
    """Разобрать строку от платы.

    Возвращает None, если это не ответ реле (DATA, READY, SD BEGIN ...).
    Если строка начинается как ответ реле, но повреждена, бросает
    ProtocolError. Вызывающий код должен записать её в журнал и продолжить.
    """
    if isinstance(line, bytes):
        try:
            line = line.decode("ascii")
        except UnicodeDecodeError as error:
            raise ProtocolError("в ответе реле не-ASCII символы") from error
    line = line.strip()

    if line.startswith("RELAYERR:"):
        parts = line.split(":")
        if len(parts) != 3 or not parts[1].isascii() or not parts[1].isdecimal() or not parts[2]:
            raise ProtocolError(f"повреждённая строка RELAYERR: {line!r}")
        return RelayError(int(parts[1]), parts[2])

    if not line.startswith("RELAY:"):
        return None

    parts = line.split(":")
    if len(parts) != 9:
        raise ProtocolError(f"повреждённая строка RELAY: {line!r}")
    _, command_id, channel, output, mode, rule, on, off, level = parts
    numbers = (command_id, channel, on, off)
    if not all(item.isascii() and item.isdecimal() for item in numbers):
        raise ProtocolError(f"повреждённая строка RELAY: {line!r}")
    if (int(channel) not in CHANNELS or output not in ("0", "1") or mode not in MODES
            or rule not in RULE_TYPES or level not in ("0", "1", "?")):
        raise ProtocolError(f"недопустимое значение в строке RELAY: {line!r}")
    return RelayState(int(command_id), int(channel), output == "1", mode, rule,
                      int(on), int(off), level)


def is_reply_to(reply: RelayState | RelayError, command_id: int, channel: int | None = None) -> bool:
    """Относится ли ответ к отправленной команде.

    Сохранённое значение можно показывать пользователю только после ответа
    с совпавшими id и каналом (RELAYS.md). У RELAYERR канала нет, поэтому
    для ошибки сверяется только id.
    """
    if reply.command_id != command_id:
        return False
    if isinstance(reply, RelayState) and channel is not None:
        return reply.channel == channel
    return True
