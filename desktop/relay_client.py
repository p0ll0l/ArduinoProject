"""Клиент команд реле: отправить команду, дождаться своего ответа, обработать сбои.

Клиент не открывает порт сам. Ему передают транспорт с двумя методами:

    write(data: bytes) -> int    отправить байты в порт
    readline() -> bytes          вернуть очередную порцию от платы или b"" по
                                 тайм-ауту чтения (так ведёт себя pyserial)

С pyserial это объект serial.Serial(порт, 9600, timeout=0.2, write_timeout=3).
Для проверки без платы есть fake_board.FakeBoard. Порт держит тот, кто его
открыл (модуль связи или режим настройки), клиент только говорит через него.

Правила обмена (receiver/RELAYS.md, receiver/PROTOCOL.md):
  * одновременно ждёт ответа только одна команда, поэтому вызовы идут под замком;
  * ответ принимается только с совпавшими id и каналом, остальное пропускается;
  * строки DATA и прочие чужие строки не теряются: они передаются в on_other_line;
  * ACK на ответы реле не нужен;
  * если ответ на запись не пришёл, команда могла примениться. Тогда сначала
    читается состояние (G) и только потом решается, нужна ли повторная запись.

Метод клиента ждёт до `timeout` секунд. По умолчанию 3 с: плата отвечает на
команду только когда не ждёт ACK на отправленную DATA, а это до 1,6 с
(ackTimeout в src/main.cpp), плюс задержка Bluetooth.
"""

from __future__ import annotations

import threading
import time
from typing import Callable

import board_protocol as bp
from rule_planner import BoardRule, command_for

MAX_PARTIAL_LINE = 512  # длиннее без перевода строки считаем мусором


class RelayClientError(Exception):
    """Общая база ошибок клиента."""


class RelayTimeout(RelayClientError):
    """Плата не ответила вовремя. Команда могла примениться."""


class RelayRejected(RelayClientError):
    """Плата ответила RELAYERR. Код в поле code (ARG, LEVEL, EEPROM)."""

    def __init__(self, code: str):
        super().__init__(f"плата отклонила команду: {code}")
        self.code = code


class RelayMismatch(RelayClientError):
    """Плата ответила, но состояние не то, которого мы добивались."""


class RelayLinkError(RelayClientError):
    """Сбой порта при отправке или чтении."""


class RelayClient:
    def __init__(
        self,
        transport,
        command_ids: bp.CommandIds | None = None,
        timeout: float = 3.0,
        clock: Callable[[], float] = time.monotonic,
        on_other_line: Callable[[bytes], None] | None = None,
    ):
        if timeout <= 0:
            raise ValueError("тайм-аут должен быть положительным")
        self._transport = transport
        self._ids = command_ids or bp.CommandIds()
        self._timeout = timeout
        self._clock = clock
        self._on_other_line = on_other_line or (lambda line: None)
        self._buffer = bytearray()
        self._lock = threading.Lock()

    # ---------------------------------------------------------- чтение

    def read_state(self, channel: int) -> bp.RelayState:
        """Прочитать состояние и правило канала (команда G)."""
        return self._exchange(channel, lambda i: bp.read_state(i, channel))

    def read_all(self) -> dict[int, bp.RelayState]:
        """Состояние обоих каналов. Нужно после подключения и после тайм-аута."""
        return {channel: self.read_state(channel) for channel in bp.CHANNELS}

    # ---------------------------------------------------------- запись правил

    def write_rule(self, plan: BoardRule) -> bp.RelayState:
        """Записать правило в плату и убедиться, что плата сохранила именно его."""
        return self._write_verified(
            plan.channel,
            lambda i: command_for(plan, i),
            (plan.kind, plan.on, plan.off),
        )

    def clear_rule(self, channel: int) -> bp.RelayState:
        """Стереть правило канала."""
        return self._write_verified(channel, lambda i: bp.clear_rule(i, channel), ("X", 0, 0))

    def _write_verified(self, channel, build, expected) -> bp.RelayState:
        for _ in range(2):
            try:
                state = self._exchange(channel, build)
            except RelayTimeout:
                # Ответа нет, но команда могла примениться: сначала читаем, что в плате.
                state = self.read_state(channel)
                if self._rule_of(state) == expected:
                    return state
                continue  # в плате старое правило, запись не прошла, пробуем ещё раз
            if self._rule_of(state) != expected:
                raise RelayMismatch(
                    f"плата подтвердила правило {self._rule_of(state)}, ожидалось {expected}")
            return state
        raise RelayTimeout("правило не подтверждено: плата не ответила на запись")

    @staticmethod
    def _rule_of(state: bp.RelayState) -> tuple[str, int, int]:
        return (state.rule, state.on, state.off)

    # ---------------------------------------------------------- ручное управление

    def manual_on(self, channel: int, seconds: int) -> bp.RelayState:
        """Включить вручную на `seconds` секунд (1..3600)."""
        return self._expect_mode(channel, lambda i: bp.manual_on(i, channel, seconds), "M")

    def force_off(self, channel: int) -> bp.RelayState:
        """Выключить до команды auto, записи правила или перезапуска платы."""
        return self._expect_mode(channel, lambda i: bp.force_off(i, channel), "O")

    def auto(self, channel: int) -> bp.RelayState:
        """Вернуть автоматический режим."""
        return self._expect_mode(channel, lambda i: bp.auto(i, channel), "A")

    def _expect_mode(self, channel, build, mode) -> bp.RelayState:
        state = self._exchange(channel, build)
        if state.mode != mode:
            raise RelayMismatch(f"плата в режиме {state.mode}, ожидался {mode}")
        return state

    # ---------------------------------------------------------- обмен с платой

    def _exchange(self, channel: int, build) -> bp.RelayState:
        with self._lock:
            command_id = self._ids.next()
            command = build(command_id)  # ProtocolError, если значения недопустимы
            try:
                written = self._transport.write(command)
            except OSError as error:
                raise RelayLinkError(f"не удалось записать в порт: {error}") from error
            if written is not None and written != len(command):
                raise RelayLinkError("команда записана в порт не полностью")
            return self._await_reply(command_id, channel)

    def _await_reply(self, command_id: int, channel: int) -> bp.RelayState:
        deadline = self._clock() + self._timeout
        while True:
            line = self._next_line(deadline)
            if line is None:
                raise RelayTimeout(f"нет ответа на команду {command_id} за {self._timeout:g} с")
            try:
                reply = bp.parse_reply(line)
            except bp.ProtocolError:
                self._on_other_line(line)  # повреждённая строка: в журнал, работа не прерывается
                continue
            if reply is None:
                self._on_other_line(line)  # DATA и другие строки телеметрии
                continue
            if not bp.is_reply_to(reply, command_id, channel):
                continue  # устаревший или чужой ответ
            if isinstance(reply, bp.RelayError):
                raise RelayRejected(reply.code)
            return reply

    def _next_line(self, deadline: float) -> bytes | None:
        """Следующая целая строка или None, если время вышло."""
        while True:
            index = self._buffer.find(b"\n")
            if index >= 0:
                line = bytes(self._buffer[:index]).rstrip(b"\r")
                del self._buffer[:index + 1]
                return line
            if len(self._buffer) > MAX_PARTIAL_LINE:
                self._buffer.clear()
            if self._clock() >= deadline:
                return None
            try:
                self._buffer += self._transport.readline()
            except OSError as error:
                raise RelayLinkError(f"не удалось прочитать из порта: {error}") from error
