"""Уведомления о превышении порогов и о потере связи с платой.

Модуль ничего не показывает и не читает из порта: он принимает показания и
время, а возвращает список уведомлений (Alert). Показать их во всплывающем
окне должен интерфейс. Поэтому его можно проверять тестами без платы и окон.

Главное правило: уведомление выдаётся один раз при переходе, а не на каждое
показание. Иначе при датчике, который держится у порога, их было бы по
несколько в минуту. Чтобы значение не «дребезжало» у границы, возврат в норму
засчитывается только после запаса (margin), как гистерезис у реле.

Модуль рассчитан на вызовы из одного потока. Если показания приходят из
потока связи, а интерфейс работает в другом, передавайте уведомления в
интерфейс очередью или сигналом, а не вызывайте модуль из двух потоков.
"""

from __future__ import annotations

from dataclasses import dataclass

# Подписи и единицы для текста уведомлений. Ключи как в данных приложения.
# Свет и MQ-7 в отсчётах АЦП, пересчёта в единицы нет (receiver/PROTOCOL.md).
METRICS = {
    "temperature": ("Температура", " °C"),
    "humidity": ("Влажность", " %"),
    "light": ("Освещённость", ""),
    "co": ("MQ-7 (отсчёты АЦП)", ""),
}

# Виды уведомлений
HIGH = "high"                    # выше верхнего порога
LOW = "low"                      # ниже нижнего порога
NORMAL = "normal"                # вернулось в норму
LINK_LOST = "link_lost"          # нет пакетов дольше допустимого
LINK_RESTORED = "link_restored"  # пакеты снова идут


@dataclass(frozen=True)
class Alert:
    kind: str
    message: str
    metric: str | None = None   # None для уведомлений о связи
    value: float | None = None
    at: float | None = None     # время события, как его передал вызывающий код


@dataclass(frozen=True)
class Threshold:
    """Допустимый диапазон показателя. Любую границу можно не задавать (None).

    margin: на сколько нужно вернуться за границу, чтобы считать значение
    нормальным. 0 значит «сразу, как только вернулось в допустимый диапазон».
    """

    low: float | None = None
    high: float | None = None
    margin: float = 0

    def __post_init__(self):
        if self.low is None and self.high is None:
            raise ValueError("нужна хотя бы одна граница")
        if self.low is not None and self.high is not None and self.low >= self.high:
            raise ValueError("нижняя граница должна быть меньше верхней")
        if self.margin < 0:
            raise ValueError("запас не может быть отрицательным")


def _label(metric: str) -> tuple[str, str]:
    return METRICS.get(metric, (metric, ""))


def _number(value: float) -> str:
    return f"{value:g}"


class ThresholdMonitor:
    """Следит за показаниями и сообщает о выходе за пороги и о возврате в норму."""

    def __init__(self, thresholds: dict[str, Threshold]):
        self._thresholds = dict(thresholds)
        self._state: dict[str, str | None] = {metric: None for metric in self._thresholds}

    def update(self, readings: dict[str, float | None], at: float | None = None) -> list[Alert]:
        """Передать очередные показания. Возвращает новые уведомления (часто пустой список).

        Показатели без порога игнорируются. Отсутствующее показание (None, плата
        передаёт NA при отказе датчика) ничего не меняет: сравнивать нечего.
        """
        alerts: list[Alert] = []
        for metric, threshold in self._thresholds.items():
            value = readings.get(metric)
            if value is None:
                continue
            alert = self._step(metric, threshold, float(value), at)
            if alert is not None:
                alerts.append(alert)
        return alerts

    def state(self, metric: str) -> str | None:
        """Текущая тревога с учётом запаса для возврата в норму."""
        return self._state.get(metric)

    def _step(self, metric: str, threshold: Threshold, value: float, at) -> Alert | None:
        label, unit = _label(metric)
        state = self._state[metric]
        low, high, margin = threshold.low, threshold.high, threshold.margin

        if high is not None and value > high:
            new_state = HIGH
        elif low is not None and value < low:
            new_state = LOW
        elif state == HIGH and high is not None and value > high - margin:
            new_state = HIGH   # ещё не вернулось за запас
        elif state == LOW and low is not None and value < low + margin:
            new_state = LOW
        else:
            new_state = None

        if new_state == state:
            return None
        self._state[metric] = new_state

        if new_state == HIGH:
            text = f"{label}: {_number(value)}{unit}, выше порога {_number(high)}{unit}"
        elif new_state == LOW:
            text = f"{label}: {_number(value)}{unit}, ниже порога {_number(low)}{unit}"
        else:
            text = f"{label}: {_number(value)}{unit}, снова в норме"
        kind = new_state or NORMAL
        return Alert(kind, text, metric, value, at)


class LinkMonitor:
    """Сообщает, что пакеты от платы перестали приходить, и когда они вернулись.

    timeout: сколько секунд без пакетов считается потерей связи. Должен быть
    заметно больше периода измерений платы. В экономном режиме на батарее
    пакеты идут реже (устав 4.7.6), поэтому тайм-аут надо увеличить через
    set_timeout(), иначе редкие пакеты будут приняты за потерю связи.
    """

    def __init__(self, timeout: float, started_at: float):
        if timeout <= 0:
            raise ValueError("тайм-аут должен быть положительным")
        self._timeout = timeout
        self.last_packet = started_at  # для индикатора «время последнего пакета»
        self.lost = False

    def set_timeout(self, timeout: float) -> None:
        if timeout <= 0:
            raise ValueError("тайм-аут должен быть положительным")
        self._timeout = timeout

    def packet_received(self, now: float) -> list[Alert]:
        """Вызывать при каждом корректном пакете."""
        self.last_packet = now
        if self.lost:
            self.lost = False
            return [Alert(LINK_RESTORED, "Связь с устройством восстановлена", at=now)]
        return []

    def check(self, now: float) -> list[Alert]:
        """Вызывать периодически (например, раз в секунду). Потерю связи сообщает один раз."""
        if not self.lost and now - self.last_packet > self._timeout:
            self.lost = True
            return [Alert(LINK_LOST,
                          f"Нет данных от устройства более {_number(self._timeout)} с",
                          at=now)]
        return []
