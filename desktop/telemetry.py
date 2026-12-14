"""Read measurements stored by the SQLite receiver."""

import sqlite3
from contextlib import closing


def latest_summary(database):
    with closing(sqlite3.connect(database.resolve().as_uri() + "?mode=ro", uri=True, timeout=0.25)) as db:
        reading = db.execute(
            """SELECT temperature_c, humidity_pct, light_raw, co_raw, measured_at, received_at_utc
               FROM readings ORDER BY rowid DESC LIMIT 1"""
        ).fetchone()
    if reading is None:
        return "Измерения ещё не поступили."

    temperature, humidity, light, co, measured_at, received_at = reading
    fields = (
        ("Температура", temperature, "°C"),
        ("Влажность", humidity, "%"),
        ("Свет", light, "отсчётов АЦП"),
        ("MQ-7", co, "отсчётов АЦП"),
    )
    lines = [
        f"{label}: {value:g} {unit}" if value is not None else f"{label}: нет данных"
        for label, value, unit in fields
    ]
    if measured_at is None:
        lines.extend(("Время замера неизвестно", f"Принято (UTC): {received_at}"))
    else:
        lines.append(f"Время замера (DS3231): {measured_at}")
    return "\n".join(lines)
