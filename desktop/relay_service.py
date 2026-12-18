"""Служба связи с реле: подключение (демо-плата или COM-порт) и команды в рабочем потоке.

Команды плате занимают от долей секунды до нескольких секунд (тайм-аут 3 с), поэтому окно
не должно ждать: submit() отдаёт Future, а интерфейс опрашивает его через after().
Одновременно выполняется одна команда (один рабочий поток), как требует протокол.

Порт Bluetooth принимает одно подключение: на время работы с реальной платой приёмник
телеметрии (collect.py, arduino_bluetooth.py) и другие программы должны быть закрыты.
"""

from __future__ import annotations

import threading
import time
from concurrent.futures import Future, ThreadPoolExecutor

from fake_board import FakeBoard
from relay_client import RelayClient

BAUD = 9600
SETTLE_SECONDS = 1.0     # как в receiver/relay.py: даём модулю открыть SPP-канал
COMMAND_TIMEOUT = 3.0


def open_serial_port(port: str):
    """Открыть COM-порт модуля JDY-31. Возвращает (транспорт, функция закрытия)."""
    import serial
    connection = serial.Serial(port, BAUD, timeout=0.2, write_timeout=3)
    time.sleep(SETTLE_SECONDS)
    connection.reset_input_buffer()
    return connection, connection.close


def list_ports() -> list[tuple[str, str]]:
    """[(порт, описание)] или пустой список, если pyserial не установлен."""
    try:
        from serial.tools import list_ports as tools
    except ImportError:
        return []
    return [(item.device, item.description) for item in tools.comports()]


class RelayService:
    def __init__(self, serial_opener=open_serial_port, timeout: float = COMMAND_TIMEOUT,
                 demo_sleep=time.sleep):
        self._serial_opener = serial_opener
        self._timeout = timeout
        self._demo_sleep = demo_sleep
        self._executor = ThreadPoolExecutor(max_workers=1, thread_name_prefix="relay")
        self._lock = threading.Lock()
        self._client: RelayClient | None = None
        self._closer = None
        self.mode: str | None = None      # 'demo' | 'serial' | None
        self.board: FakeBoard | None = None   # поддельная плата, только в демо

    @property
    def connected(self) -> bool:
        return self._client is not None

    def connect(self, mode: str, port: str | None = None) -> Future:
        """Подключиться. Результат Future: режим. Ошибка порта придёт как исключение."""
        return self._executor.submit(self._connect, mode, port)

    def _connect(self, mode: str, port: str | None) -> str:
        self._close()
        if mode == "demo":
            self.board = FakeBoard(sleep=self._demo_sleep, poll=0.02)
            transport, closer = self.board, None
        elif mode == "serial":
            if not port:
                raise ValueError("Выберите COM-порт")
            transport, closer = self._serial_opener(port)
        else:
            raise ValueError(f"неизвестный режим: {mode!r}")
        with self._lock:
            self._client = RelayClient(transport, timeout=self._timeout)
            self._closer, self.mode = closer, mode
        return mode

    def _close(self) -> None:
        with self._lock:
            closer, self._client, self._closer, self.mode, self.board = self._closer, None, None, None, None
        if closer is not None:
            try:
                closer()
            except OSError:
                pass

    def disconnect(self) -> Future:
        return self._executor.submit(self._close)

    def submit(self, operation) -> Future:
        """Выполнить operation(client) в рабочем потоке. Без подключения вернёт ошибку в Future."""
        return self._executor.submit(self._run, operation)

    def _run(self, operation):
        with self._lock:
            client = self._client
        if client is None:
            raise ConnectionError("Нет подключения к плате")
        return operation(client)

    def shutdown(self) -> None:
        self._executor.submit(self._close)
        self._executor.shutdown(wait=False)
