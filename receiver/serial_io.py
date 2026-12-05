"""Read a bounded batch and normalize driver errors during a disconnect."""


def read_chunk(port):
    try:
        return port.read(min(port.in_waiting or 1, 256))
    except OSError as error:
        raise ConnectionError(f"serial input unavailable: {error}") from error
