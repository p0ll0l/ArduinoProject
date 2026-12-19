"""Личный профиль этого ПК. Не требует подключения к базе приёмника."""
import json
import math
from dataclasses import asdict, dataclass
from pathlib import Path

from notifications import Threshold


@dataclass(frozen=True)
class Settings:
    device: str = ""
    port: str = ""
    low: float = 16
    high: float = 28
    humidity: float = 70
    timeout: int = 30
    popups: bool = True

    def __post_init__(self):
        if not isinstance(self.device, str) or not isinstance(self.port, str) or type(self.popups) != bool:
            raise ValueError("Неверный формат профиля")
        if not all(type(v) in (float, int) and math.isfinite(v)
                   for v in (self.low, self.high, self.humidity)):
            raise ValueError("Введите числовые пороги")
        if self.low >= self.high:
            raise ValueError("Нижняя температура должна быть меньше верхней")
        if not 0 <= self.humidity <= 100:
            raise ValueError("Влажность должна быть от 0 до 100 %")
        if type(self.timeout) != int or self.timeout <= 0:
            raise ValueError("Тайм-аут должен быть целым положительным числом секунд")

    def thresholds(self):
        return {"temperature": Threshold(self.low, self.high, min(1, (self.high-self.low)/2)),
                "humidity": Threshold(high=self.humidity, margin=min(3, self.humidity))}


def profile_path(kind):
    return Path.home() / ".smart_home" / f"{kind}.json"


def load(path):
    try:
        return Settings(**json.loads(path.read_text(encoding="utf-8")))
    except FileNotFoundError:
        return None


def save(path, settings):
    path.parent.mkdir(parents=True, exist_ok=True)
    temp = path.with_suffix(".tmp")
    temp.write_text(json.dumps(asdict(settings), ensure_ascii=False, indent=2), encoding="utf-8")
    temp.replace(path)
