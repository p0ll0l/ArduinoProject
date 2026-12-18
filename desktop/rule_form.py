"""Форма правила для платы: из текста полей в BoardRule с понятными сообщениями об ошибках."""

from __future__ import annotations

import board_protocol as bp
from rule_planner import BoardRule, command_for

# вид -> (название, подпись «включить», подпись «выключить», значения по умолчанию)
KINDS = {
    "H": ("Влажность выше порога", "Включить при, %", "Выключить при, %", ("65", "60")),
    "B": ("Освещённость выше порога", "Включить при, АЦП", "Выключить при, АЦП", ("100", "100")),
    "L": ("Освещённость ниже порога", "Включить при, АЦП", "Выключить при, АЦП", ("250", "350")),
    "S": ("Расписание, каждый день", "Включить в (ЧЧ:ММ)", "Выключить в (ЧЧ:ММ)", ("18:00", "23:00")),
}
KIND_BY_TITLE = {title: kind for kind, (title, *_rest) in KINDS.items()}


def _hhmm(text: str, label: str) -> int:
    value = text.strip().replace(":", "")
    if not value.isdigit() or not 3 <= len(value) <= 4:
        raise ValueError(f"«{label}»: время в формате ЧЧ:ММ, например 18:00")
    return int(value)


def parse_rule_form(channel: int, kind: str, on_text: str, off_text: str) -> BoardRule:
    """Правило из полей формы. ValueError с русским пояснением, если плата такое не примет."""
    if kind not in KINDS:
        raise ValueError("Выберите условие правила")
    _title, on_label, off_label, _defaults = KINDS[kind]
    if kind == "S":
        on, off = _hhmm(on_text, on_label), _hhmm(off_text, off_label)
    else:
        parsed = []
        for text, label in ((on_text, on_label), (off_text, off_label)):
            text = text.strip()
            if not text.lstrip("-").isdigit():
                raise ValueError(f"«{label}»: нужно целое число")
            parsed.append(int(text))
        on, off = parsed
    plan = BoardRule(channel, kind, on, off)
    try:
        command_for(plan, 1)
    except bp.ProtocolError as error:
        raise ValueError(f"Плата не примет такие значения: {error}") from error
    return plan
