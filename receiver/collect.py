"""Receive Arduino telemetry and acknowledge committed PostgreSQL rows."""

import argparse
from datetime import datetime
from decimal import Decimal
import logging
import os
import re
import time

if __package__:
    from .serial_io import read_chunk
else:
    from serial_io import read_chunk


DATA_TIMEOUT = 20.0


CREATE_TABLE = """
CREATE TABLE IF NOT EXISTS arduino_readings (
    device_id text NOT NULL,
    record_id text NOT NULL,
    measured_at timestamp,
    received_at timestamptz NOT NULL DEFAULT now(),
    temperature_c numeric,
    humidity_pct numeric,
    light_raw smallint NOT NULL,
    co_raw smallint NOT NULL,
    payload text NOT NULL,
    PRIMARY KEY (device_id, record_id)
)
"""

INSERT_READING = """
INSERT INTO arduino_readings
    (device_id, record_id, measured_at, temperature_c, humidity_pct,
     light_raw, co_raw, payload)
VALUES (%s, %s, %s, %s, %s, %s, %s, %s)
ON CONFLICT (device_id, record_id) DO NOTHING
RETURNING 1
"""

FRAME = re.compile(
    rb"DATA:(?P<id>[0-9]{1,10}-[0-9]{1,10}|legacy-[0-9]{1,10});"
    rb"(?P<payload>T:(?P<t>-?[0-9]+\.[0-9]|NA);H:(?P<h>-?[0-9]+\.[0-9]|NA);"
    rb"L:(?P<light>[0-9]{1,4});CO:(?P<co>[0-9]{1,4});"
    rb"DT:(?P<dt>NO_RTC|[0-9]{4}-[0-9]{2}-[0-9]{2} [0-9]{2}:[0-9]{2}:[0-9]{2}))"
)


def parse_frame(line):
    match = FRAME.fullmatch(line)
    if match is None:
        raise ValueError("invalid DATA frame")
    record_id = match["id"].decode("ascii")
    temperature = None if match["t"] == b"NA" else Decimal(match["t"].decode("ascii"))
    humidity = None if match["h"] == b"NA" else Decimal(match["h"].decode("ascii"))
    light, co = int(match["light"]), int(match["co"])
    if light > 1023 or co > 1023:
        raise ValueError("analog reading outside 0..1023")
    timestamp = None if match["dt"] == b"NO_RTC" else datetime.fromisoformat(
        match["dt"].decode("ascii")
    )
    return record_id, timestamp, temperature, humidity, light, co, match["payload"].decode("ascii")


def store_reading(db, device, reading):
    record_id, *values = reading
    with db.transaction():
        inserted = db.execute(INSERT_READING, (device, record_id, *values)).fetchone()
        if inserted is None:
            previous = db.execute(
                "SELECT payload FROM arduino_readings WHERE device_id = %s AND record_id = %s",
                (device, record_id),
            ).fetchone()
            if previous is None or previous[0] != values[-1]:
                raise ValueError(f"different payload already saved for {device}/{record_id}")


def send(port, message):
    if port.write(message) != len(message):
        raise TimeoutError("incomplete write to Bluetooth serial port")


def handle_line(db, port, device, line):
    if line in (b"READY", b"SD BEGIN", b"SD END", b"SD ERROR"):
        return
    try:
        reading = parse_frame(line)
        store_reading(db, device, reading)
    except ValueError as error:
        logging.warning("%s", error)
        return
    # The database transaction has already committed when the ACK is sent.
    send(port, f"ACK:{reading[0]}\n".encode("ascii"))
    return True


def collect(db, port, device):
    line = bytearray()
    oversized = False
    last_data = last_byte = time.monotonic()
    next_ready = last_data
    while True:
        now = time.monotonic()
        if now - last_data >= DATA_TIMEOUT:
            raise TimeoutError(f"no valid DATA for {DATA_TIMEOUT:g}s")
        if not line and not oversized and now >= next_ready:
            send(port, b"READY\n")
            next_ready = time.monotonic() + 1.0
        chunk = read_chunk(port)
        if chunk:
            last_byte = time.monotonic()
        for value in chunk:
            if value == 10:
                if line and not oversized:
                    frame = bytes(line).rstrip(b"\r")
                    if handle_line(db, port, device, frame):
                        last_data = time.monotonic()
                    next_ready = 0.0 if frame == b"SD BEGIN" else time.monotonic() + 1.0
                line.clear()
                oversized = False
            elif len(line) < 128:
                line.append(value)
            else:
                oversized = True
        # Recover when the link was cut in the middle of a frame.
        if (line or oversized) and not chunk and time.monotonic() - last_byte >= 0.4:
            line.clear()
            oversized = False


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--port", required=True, help="Paired Bluetooth SPP serial port")
    parser.add_argument("--device", required=True, help="Stable name unique to this Arduino")
    args = parser.parse_args()
    dsn = os.environ.get("DATABASE_URL")
    if not dsn:
        parser.error("set DATABASE_URL to the PostgreSQL connection string")
    import psycopg
    import serial

    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
    while True:
        try:
            with psycopg.connect(dsn, autocommit=True, connect_timeout=5) as db:
                db.execute("SET statement_timeout TO 2500")
                db.execute("SET synchronous_commit TO on")
                db.execute(CREATE_TABLE)
                with serial.Serial(args.port, 9600, timeout=0.2, write_timeout=1) as port:
                    logging.info("Receiving %s on %s", args.device, args.port)
                    collect(db, port, args.device)
        except (psycopg.Error, serial.SerialException, ConnectionError, TimeoutError) as error:
            logging.warning("Connection unavailable (%s). Retrying in 3 seconds.", type(error).__name__)
            time.sleep(3)
        except KeyboardInterrupt:
            return


if __name__ == "__main__":
    main()
