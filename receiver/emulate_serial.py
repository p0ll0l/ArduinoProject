"""Replay queued Arduino DATA through a virtual serial port."""

import argparse
from collections import deque
from contextlib import contextmanager
import os
from pathlib import Path
import time

from collect import parse_frame


BAUD = 9600
READ_TIMEOUT = 0.1
SAMPLES = Path(__file__).with_name("examples") / "telemetry.txt"


class PtyPort:
    def __init__(self, master):
        self.master = master

    def read(self):
        import select

        readable, _, _ = select.select([self.master], [], [], READ_TIMEOUT)
        return os.read(self.master, 256) if readable else b""

    def write(self, data):
        return os.write(self.master, data)


class SerialPort:
    def __init__(self, port):
        self.port = port

    def read(self):
        return self.port.read(min(self.port.in_waiting or 1, 256))

    def write(self, data):
        return self.port.write(data)


@contextmanager
def virtual_port(link):
    import pty
    import tty

    master, slave = pty.openpty()
    try:
        tty.setraw(slave)
        device = os.ttyname(slave)
        if link is not None:
            link.symlink_to(device)
        print(f"PORT {link or device}", flush=True)
        try:
            yield PtyPort(master)
        finally:
            if link is not None:
                link.unlink()
    finally:
        os.close(master)
        os.close(slave)


def replay(port, pending, retry, drop_first_ack=False):
    ready = False
    next_send = 0.0
    line = bytearray()
    oversized = False
    while pending:
        for byte in port.read():
            if byte != 10:
                if len(line) < 128:
                    line.append(byte)
                else:
                    oversized = True
                continue

            command = bytes(line).rstrip(b"\r") if not oversized else b""
            line.clear()
            oversized = False
            if command == b"READY":
                ready = True
            elif next_send and pending and command == b"ACK:" + pending[0][0]:
                if drop_first_ack:
                    print("DISCONNECT before accepting " + command.decode("ascii"), flush=True)
                    return
                print(command.decode("ascii"), flush=True)
                pending.popleft()
                next_send = 0.0

        now = time.monotonic()
        if ready and pending and now >= next_send:
            frame = pending[0][1] + b"\n"
            if port.write(frame) != len(frame):
                raise OSError("incomplete DATA write")
            next_send = now + retry


def load_frames(path):
    pending = deque()
    ids = set()
    for line in path.read_bytes().splitlines():
        record_id = parse_frame(line)[0].encode("ascii")
        if record_id in ids:
            raise ValueError(f"duplicate sample ID: {record_id.decode('ascii')}")
        ids.add(record_id)
        pending.append((record_id, line))
    if not pending:
        raise ValueError("the sample file is empty")
    return pending


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    endpoint = parser.add_mutually_exclusive_group()
    endpoint.add_argument("--link", type=Path, help="New symlink for the macOS/Linux PTY")
    endpoint.add_argument("--port", help="Emulator end of an existing serial pair, e.g. COM11")
    parser.add_argument("--frames", type=Path, default=SAMPLES)
    parser.add_argument("--retry", type=float, default=1.0, help="Seconds before retransmission")
    parser.add_argument("--drop-first-ack", action="store_true", help="Replace the PTY once after the first ACK")
    args = parser.parse_args()
    if not 0 < args.retry < float("inf"):
        parser.error("--retry must be positive and finite")
    if args.drop_first_ack and not args.link:
        parser.error("--drop-first-ack requires --link")
    if args.port is None and os.name != "posix":
        parser.error("provide the emulator end of a virtual serial pair with --port")

    try:
        pending = load_frames(args.frames)
        if args.port:
            import serial

            with serial.Serial(args.port, BAUD, timeout=READ_TIMEOUT, write_timeout=1) as serial_port:
                replay(SerialPort(serial_port), pending, args.retry)
        else:
            if args.drop_first_ack:
                with virtual_port(args.link) as port:
                    replay(port, pending, args.retry, drop_first_ack=True)
            with virtual_port(args.link) as port:
                replay(port, pending, args.retry)
    except (OSError, ValueError, ImportError) as error:
        parser.exit(1, f"{error}\n")
    except KeyboardInterrupt:
        return 130
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
