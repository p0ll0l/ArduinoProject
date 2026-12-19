"""Где выполнять правило: на плате (без ПК) или только на ПК.

Плата (receiver/RELAYS.md, src/Relays.cpp) умеет немного:
  * 2 канала реле, на каждом ровно одно правило;
  * одно условие на правило: влажность выше порога (H), освещённость выше (B)
    или ниже (L) порога, расписание по часам (S);
  * реле включено, пока условие выполняется; «выключить по условию» нет;
  * пороги целые, у влажности в процентах, у света в отсчётах АЦП 0..1023.

Всё остальное (температура, газ, несколько условий, таймеры, «выключить»)
может выполнять только приложение на ПК, пока оно запущено и есть связь.

Модуль ничего не отправляет: он только раскладывает правила и собирает байты
команды через board_protocol. Поэтому его можно проверять тестами без платы.

Формат правила тот же, что в приложении: {"device", "action", условия...}.
Дополнительно понимается необязательное поле "hysteresis" (целое >= 0):
насколько надо вернуться за порог, чтобы реле выключилось.
"""

from __future__ import annotations

import math
from dataclasses import dataclass

import board_protocol as bp
from rules_engine import CONDITION_KEYS, parse_condition

ACTION_ON = "включить"

# Границы окон совпадают с get_time_of_day() в main.py: [6,12) [12,18) [18,23) и остальное.
# Формат ЧЧММ, конец не входит. Окно ночи переходит через полночь, плата это умеет.
TIME_WINDOWS = {
    "утро": (600, 1200),
    "день": (1200, 1800),
    "вечер": (1800, 2300),
    "ночь": (2300, 600),
}


@dataclass(frozen=True)
class BoardRule:
    """Правило можно записать в плату. Дальше оно работает без ПК."""

    channel: int
    kind: str  # H, B, L или S, как в протоколе
    on: int
    off: int


@dataclass(frozen=True)
class PcRule:
    """Правило плата выполнить не может. Выполняет приложение, пока оно запущено."""

    reason: str
    channel: int | None = None  # None: устройство не привязано к реле


def _active_conditions(rule: dict) -> list[str]:
    """Условия, которые правило реально задаёт (так же, как их читает rules_engine)."""
    active = []
    for key in CONDITION_KEYS:
        if key == "motion":
            if "motion" in rule:
                active.append(key)
        elif rule.get(key):
            active.append(key)
    return active


_BUILDERS = {
    "H": bp.set_humidity_above,
    "B": bp.set_light_above,
    "L": bp.set_light_below,
    "S": bp.set_schedule,
}


def command_for(plan: BoardRule, command_id: int) -> bytes:
    """Команда записи правила в плату. ProtocolError, если плата такие значения отклонит."""
    return _BUILDERS[plan.kind](command_id, plan.channel, plan.on, plan.off)


def plan_rule(rule: dict, channels: dict[str, int]) -> BoardRule | PcRule:
    """Разобрать одно правило.

    channels: какое устройство подключено к какому реле, например {"вентилятор": 1}.

    Влажность: плата включает строго выше порога. Если задан гистерезис, она
    включается и при точном равенстве порогу (так устроена прошивка).
    """
    channel = channels.get(rule.get("device"))

    def pc(reason: str) -> PcRule:
        return PcRule(reason, channel)

    if channel is None:
        return pc("устройство не привязано к реле")
    if rule.get("action") != ACTION_ON:
        return pc("плата умеет только «включить, пока условие выполняется»")
    if "timer" in rule:
        return pc("плата не поддерживает таймер")

    active = _active_conditions(rule)
    if not active:
        return pc("у правила нет условий")
    if len(active) > 1:
        return pc("плата проверяет одно условие на правило")
    key = active[0]
    if key in ("temperature", "motion"):
        return pc("плата не умеет правила по этому датчику")

    hysteresis = rule.get("hysteresis", 0)
    if not isinstance(hysteresis, int) or isinstance(hysteresis, bool) or hysteresis < 0:
        return pc("гистерезис должен быть целым числом не меньше 0")

    if key == "time_of_day":
        if hysteresis:
            return pc("гистерезис не применим к расписанию")
        window = TIME_WINDOWS.get(rule["time_of_day"])
        if window is None:
            return pc("неизвестное время суток")
        return _checked(BoardRule(channel, "S", *window), pc)

    try:
        interval = parse_condition(rule[key])
    except ValueError:
        return pc("некорректное условие")
    above = interval.high == math.inf and interval.low > -math.inf
    below = interval.low == -math.inf and interval.high < math.inf
    if not (above or below):
        return pc("равенство плата не поддерживает")
    value = interval.low if above else interval.high
    if not float(value).is_integer():
        return pc("плата принимает только целые пороги")
    value = int(value)
    strict = not (interval.low_closed if above else interval.high_closed)

    if key == "humidity":
        if not above:
            return pc("плата не умеет «влажность ниже порога»")
        if strict and hysteresis:
            return pc("с гистерезисом плата включает реле при равенстве порогу, поэтому «>» остаётся на ПК")
        if not strict and hysteresis == 0:
            return pc("для «>=» по влажности задайте гистерезис или используйте «>»")
        plan = BoardRule(channel, "H", value, value - hysteresis)
    elif above:  # light, выше порога
        on = value if strict else value - 1
        plan = BoardRule(channel, "B", on, on - hysteresis)
    else:  # light, ниже порога
        on = value - 1 if strict else value
        plan = BoardRule(channel, "L", on, on + 1 + hysteresis)
    return _checked(plan, pc)


def _checked(plan: BoardRule, pc) -> BoardRule | PcRule:
    """Оставить правило на плате, только если плата примет такие значения."""
    try:
        command_for(plan, 1)
    except bp.ProtocolError as error:
        return pc(f"плата не примет такие значения: {error}")
    return plan


def plan_rules(rules: list[dict], channels: dict[str, int]) -> list[BoardRule | PcRule]:
    """Разобрать все правила. На канал помещается одно правило, первое подходящее.

    Остальные правила того же канала остаются на ПК с пояснением.
    """
    plans: list[BoardRule | PcRule] = []
    taken: dict[int, int] = {}
    for index, rule in enumerate(rules):
        plan = plan_rule(rule, channels)
        if isinstance(plan, BoardRule):
            if plan.channel in taken:
                plan = PcRule(f"канал {plan.channel} уже занят правилом №{taken[plan.channel] + 1}",
                              plan.channel)
            else:
                taken[plan.channel] = index
        plans.append(plan)
    return plans
