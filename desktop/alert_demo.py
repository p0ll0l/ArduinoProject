"""Примеры уведомлений от виртуального датчика. История измерений не меняется."""
from dataclasses import replace
from time import time

from notifications import LinkMonitor, Threshold, ThresholdMonitor


def examples():
    # Свой набор порогов, чтобы показ не зависел от настроек пользователя.
    monitor = ThresholdMonitor({
        "temperature": Threshold(low=16, high=28, margin=1),
        "humidity": Threshold(high=70, margin=3),
    })
    for metric, value in (("temperature", 29), ("temperature", 26),
                          ("humidity", 75), ("humidity", 60)):
        yield from monitor.update({metric: value}, at=time())
    link = LinkMonitor(timeout=30, started_at=time() - 31)
    yield from link.check(time())
    yield from link.packet_received(time())


def demo_alerts():
    for event in examples():
        yield replace(event, message="Демо · " + event.message)
