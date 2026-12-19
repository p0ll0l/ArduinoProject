"""Receive Arduino Bluetooth SPP measurements into a local SQLite file."""

import argparse
from contextlib import closing
import csv
from datetime import datetime, timezone
import logging
from pathlib import Path
import re
import sqlite3
import time

if __package__:
    from .serial_io import read_chunk
else:
    from serial_io import read_chunk


BAUD = 9600
CONNECT_GRACE = 3.0
WRITE_TIMEOUT = 2.0
READY_INTERVAL = 1.0
FRAME_IDLE = 0.4
DATA_TIMEOUT = 20.0
RETRY_DELAY = 3.0
LISTEN_DURATION = 12.0
MAX_FRAME_BYTES = 128
DEFAULT_DB = Path(__file__).resolve().with_name("arduino_readings.sqlite3")

# Match the DATA records produced by the current firmware and the old SD queue.
FRAME = re.compile(
    rb"DATA:(?P<id>[0-9]{1,10}-[0-9]{1,10}|legacy-[0-9]{1,10});"
    rb"(?P<payload>T:(?P<t>-?[0-9]+\.[0-9]|NA);H:(?P<h>-?[0-9]+\.[0-9]|NA);"
    rb"L:(?P<light>[0-9]{1,4});CO:(?P<co>[0-9]{1,4});"
    rb"DT:(?P<dt>NO_RTC|[0-9]{4}-[0-9]{2}-[0-9]{2} [0-9]{2}:[0-9]{2}:[0-9]{2}))"
)
CREATE_TABLE = """
CREATE TABLE IF NOT EXISTS readings (
    record_id TEXT PRIMARY KEY NOT NULL,
    measured_at TEXT,
    temperature_c REAL,
    humidity_pct REAL,
    light_raw INTEGER NOT NULL,
    co_raw INTEGER NOT NULL,
    payload TEXT NOT NULL,
    received_at_utc TEXT NOT NULL
)
"""
INSERT = """
INSERT INTO readings (
    record_id, measured_at, temperature_c, humidity_pct, light_raw, co_raw,
    payload, received_at_utc
)
VALUES (?, ?, ?, ?, ?, ?, ?, ?)
ON CONFLICT(record_id) DO NOTHING
"""


def parse_frame(frame):
    match = FRAME.fullmatch(frame)
    if match is None:
        raise ValueError(f"invalid frame: {frame!r}")

    timestamp = None
    if match["dt"] != b"NO_RTC":
        timestamp = match["dt"].decode("ascii")
        datetime.fromisoformat(timestamp)

    light, co = int(match["light"]), int(match["co"])
    if light > 1023 or co > 1023:
        raise ValueError("analog reading outside 0..1023")

    return (
        match["id"].decode("ascii"),
        timestamp,
        None if match["t"] == b"NA" else float(match["t"]),
        None if match["h"] == b"NA" else float(match["h"]),
        light,
        co,
        match["payload"].decode("ascii"),
    )


def save_reading(db, reading):
    record_id, *_, payload = reading
    received_at = datetime.now(timezone.utc).isoformat(timespec="milliseconds")
    with db:
        inserted = db.execute(INSERT, (*reading, received_at)).rowcount == 1
        if not inserted:
            previous = db.execute(
                "SELECT payload FROM readings WHERE record_id = ?", (record_id,)
            ).fetchone()
            if previous != (payload,):
                raise ValueError(f"ID {record_id} already stored with different data")
    return inserted


def send(port, message):
    if port.write(message) != len(message):
        raise TimeoutError("incomplete write to Bluetooth COM port")


def receive_session(serial, port, db):
    line = bytearray()
    oversized = False
    last_byte = last_data = time.monotonic()
    next_ready = last_byte + CONNECT_GRACE
    beacons = ready_timeouts = new = duplicates = 0

    try:
        while True:
            now = time.monotonic()
            if now - last_data >= DATA_TIMEOUT:
                details = f"READY received: {beacons}, READY write timeouts: {ready_timeouts}"
                if not beacons and ready_timeouts:
                    details += "; check the outgoing COM port and disconnect the phone"
                raise TimeoutError(f"no valid DATA for {DATA_TIMEOUT:g}s ({details})")
            if now - last_byte >= FRAME_IDLE:
                line.clear()
                oversized = False
            if not line and not oversized and now >= next_ready:
                try:
                    send(port, b"READY\n")
                except (serial.SerialTimeoutException, TimeoutError):
                    ready_timeouts += 1
                    if ready_timeouts == 1:
                        logging.warning("READY write timed out. Keeping the port open and retrying.")
                    next_ready = time.monotonic() + RETRY_DELAY
                else:
                    next_ready = time.monotonic() + READY_INTERVAL

            chunk = read_chunk(port)
            if not chunk:
                continue
            last_byte = time.monotonic()
            for value in chunk:
                if value != 10:
                    if len(line) < MAX_FRAME_BYTES:
                        line.append(value)
                    else:
                        oversized = True
                    continue

                frame = None if oversized else bytes(line).rstrip(b"\r")
                line.clear()
                oversized = False
                if frame == b"READY":
                    beacons += 1
                    if beacons == 1:
                        logging.info("Arduino READY received")
                        next_ready = min(next_ready, last_byte + 0.05)
                    continue
                if frame in (b"SD BEGIN", b"SD END", b"SD ERROR"):
                    logging.info("%s", frame.decode("ascii"))
                    if frame == b"SD BEGIN":
                        next_ready = 0.0
                    continue
                if not frame:
                    continue

                try:
                    reading = parse_frame(frame)
                    inserted = save_reading(db, reading)
                except ValueError as error:
                    logging.warning("Frame not acknowledged: %s", error)
                    continue

                record_id = reading[0]
                new += int(inserted)
                duplicates += int(not inserted)
                # A retry after a lost ACK finds the same row and sends the ACK again.
                try:
                    send(port, f"ACK:{record_id}\n".encode("ascii"))
                except (serial.SerialTimeoutException, TimeoutError) as error:
                    raise TimeoutError(f"ACK:{record_id} write timed out; record saved") from error
                last_data = time.monotonic()
                next_ready = last_data + READY_INTERVAL
                logging.info("%s | %s | %s", record_id, "saved" if inserted else "duplicate",
                             reading[-1])
    finally:
        logging.info("Session: %d data frames, %d new, %d duplicates",
                     new + duplicates, new, duplicates)


def run_receiver(serial, port_name, db):
    session = 0
    while True:
        logging.info("Opening %s at %d baud", port_name, BAUD)
        try:
            with serial.Serial(port_name, BAUD, timeout=0.15, write_timeout=WRITE_TIMEOUT) as port:
                session += 1
                logging.info("COM port open, session %d. Waiting for Arduino DATA.", session)
                receive_session(serial, port, db)
        except (serial.SerialException, ConnectionError, TimeoutError) as error:
            logging.warning("%s. Reopening port in %g seconds.", error, RETRY_DELAY)
            time.sleep(RETRY_DELAY)


def listen(serial, port_name):
    logging.info("Listening to %s for %g seconds", port_name, LISTEN_DURATION)
    received = 0
    with serial.Serial(port_name, BAUD, timeout=0.15) as port:
        deadline = time.monotonic() + LISTEN_DURATION
        while time.monotonic() < deadline:
            chunk = port.read(min(port.in_waiting or 1, 256))
            received += len(chunk)
            if chunk:
                print(chunk.decode("ascii", errors="replace"), end="", flush=True)
    if not received:
        logging.error("No bytes received. Check the outgoing COM port and disconnect the phone.")
        return 1
    logging.info("Received %d bytes during passive test", received)
    return 0


def export_csv(db_path, destination):
    with closing(sqlite3.connect(db_path.as_uri() + "?mode=ro", uri=True)) as db:
        rows = db.execute("SELECT * FROM readings ORDER BY rowid")
        with destination.open("x", encoding="utf-8-sig", newline="") as output:
            writer = csv.writer(output)
            writer.writerow(column[0] for column in rows.description)
            writer.writerows(rows)
    logging.info("CSV saved to %s", destination.resolve())


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    mode = parser.add_mutually_exclusive_group(required=True)
    mode.add_argument("--port", help="Outgoing Bluetooth SPP port, e.g. COM5")
    mode.add_argument("--listen", metavar="PORT", help="Read only, without sending READY or ACK")
    mode.add_argument("--list-ports", action="store_true", help="Show available serial ports")
    mode.add_argument("--export-csv", type=Path, metavar="FILE", help="Export to a new CSV file")
    parser.add_argument("--db", type=Path, default=DEFAULT_DB, help="SQLite file for this Arduino")
    args = parser.parse_args()

    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
    db_path = args.db.resolve()
    try:
        if args.export_csv is not None:
            export_csv(db_path, args.export_csv)
            return 0

        try:
            import serial
            from serial.tools import list_ports
        except ImportError:
            parser.error("Install pyserial first: py -m pip install pyserial")

        if args.list_ports:
            for port in sorted(list_ports.comports()):
                print(f"{port.device}: {port.description}")
            return 0
        if args.listen is not None:
            return listen(serial, args.listen)

        with closing(sqlite3.connect(db_path, timeout=5)) as db:
            db.execute("PRAGMA synchronous = FULL")
            db.execute(CREATE_TABLE)
            logging.info("Database: %s", db_path)
            run_receiver(serial, args.port, db)
    except KeyboardInterrupt:
        logging.info("Stopped")
    except (OSError, sqlite3.Error) as error:
        logging.error("%s", error)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
