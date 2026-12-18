"""Read and configure Nano relay channels over the outgoing Bluetooth SPP port."""

import argparse
import secrets
import sys
import time

OPERATIONS = {
    "get": ("G", 0),
    "level": ("P", 1),
    "humidity": ("S:H", 2),
    "light": ("S:L", 2),
    "light-above": ("S:B", 2),
    "schedule": ("S:S", 2),
    "clear": ("S:X:0:0", 0),
    "manual": ("M", 1),
    "off": ("O", 0),
    "auto": ("A", 0),
}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--port", required=True, help="Outgoing COM port or /dev/cu.JDY-31-SPP")
    parser.add_argument("channel", type=int, choices=(1, 2))
    parser.add_argument("operation", choices=OPERATIONS)
    parser.add_argument("values", type=int, nargs="*")
    args = parser.parse_args()
    action, count = OPERATIONS[args.operation]
    if len(args.values) != count or any(not 0 <= value <= 65535 for value in args.values):
        parser.error(f"{args.operation} needs {count} nonnegative integer value(s)")

    try:
        import serial
    except ImportError:
        parser.error("Install pyserial first: python3 -m pip install pyserial")

    command_id = 1 + secrets.randbelow(65535)
    fields = ("RC", str(command_id), str(args.channel), action, *map(str, args.values))
    message = (":".join(fields) + "\n").encode("ascii")
    ok = f"RELAY:{command_id}:".encode("ascii")
    error = f"RELAYERR:{command_id}:".encode("ascii")
    try:
        with serial.Serial(args.port, 9600, timeout=0.2, write_timeout=3) as port:
            time.sleep(1)  # Give the OS and module time to open SPP.
            port.reset_input_buffer()
            port.write(message)
            deadline = time.monotonic() + 5
            pending = bytearray()
            while time.monotonic() < deadline:
                for byte in port.read(min(port.in_waiting or 1, 128)):
                    if byte != 10:
                        if len(pending) < 128:
                            pending.append(byte)
                        continue
                    line = bytes(pending).rstrip(b"\r")
                    pending.clear()
                    if line.startswith((ok, error)):
                        print(line.decode("ascii", errors="replace"))
                        return int(line.startswith(error))
    except serial.SerialException as exc:
        print(f"Bluetooth serial error: {exc}", file=sys.stderr)
        return 1
    print("No reply. The command may have been applied. Use get before retrying.", file=sys.stderr)
    return 1


if __name__ == "__main__":
    raise SystemExit(main())
