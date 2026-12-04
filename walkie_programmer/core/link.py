"""Serial link with a frame log, plus a scripted fake for tests.

Drivers only use ``write``, ``read``, ``xfer`` and ``reset_input`` so they run
unchanged against a real port or a FakeLink that replays recorded frames.
"""
from __future__ import annotations

import time
from datetime import datetime
from pathlib import Path
from typing import Callable, Optional


class LinkError(Exception):
    """Transport-level failure (timeout, port error, unexpected frame)."""


LINK_TAGS = ("USB serial:", "Bluetooth:")  # AndroidLink puts one in front of the device's own words


def link_error_behind(exc: Optional[BaseException]) -> Optional[LinkError]:
    """The LinkError that ``exc`` is, or was raised while handling (its ``__cause__``/``__context__`` chain), else None.

    CHIRP drivers catch everything around their port calls and raise their own generic error ("check your cable"),
    so the link's failure is only left in the chain."""
    seen: set[int] = set()
    while exc is not None and id(exc) not in seen:
        if isinstance(exc, LinkError):
            return exc
        seen.add(id(exc))
        exc = exc.__cause__ or (None if exc.__suppress_context__ else exc.__context__)
    return None


def untagged(e: BaseException) -> str:
    """A link failure's text without AndroidLink's "USB serial:" or "Bluetooth:" tag."""
    text = str(e)
    for tag in LINK_TAGS:
        text = text.removeprefix(tag)
    return text.strip()


def hexs(data: bytes) -> str:
    return data.hex(" ") if data else "<none>"


class BaseLink:
    # CHIRP drivers poke these on the pipe they are given; harmless on a fake.
    timeout: float = 0.25
    baudrate: int = 9600
    write_timeout: float = 2

    def __init__(self) -> None:
        self.frames: list[tuple[str, bytes]] = []  # ('W'|'R', bytes)
        self._logfile = None

    def start_log(self, directory: Path, tag: str) -> Path:
        from .driver import safe_name   # the tag often carries a model name ("CHIRP: ..."): keep the file name plain
        directory.mkdir(parents=True, exist_ok=True)
        path = directory / f"serial-{safe_name(tag)}-{datetime.now():%Y%m%d-%H%M%S}.log"
        self._logfile = open(path, "a", encoding="utf-8")
        return path

    def attach_log(self, fileobj) -> None:
        """Share an already-open log file (several short links, one trace)."""
        self._logfile = fileobj
        self._owns_log = False

    def _log(self, direction: str, data: bytes) -> None:
        self.frames.append((direction, bytes(data)))
        if self._logfile:
            self._logfile.write(f"{time.time():.3f} {direction} {hexs(data)}\n")
            self._logfile.flush()

    def log(self, message: str) -> None:
        """Free-text note in the frame log (CHIRP drivers call pipe.log(...))."""
        if self._logfile:
            self._logfile.write(f"# {message}\n")
            self._logfile.flush()

    def xfer(self, tx: bytes, nreply: int) -> bytes:
        self.write(tx)
        return self.read(nreply)

    def write(self, data: bytes) -> None:  # pragma: no cover - abstract
        raise NotImplementedError

    def read(self, n: int) -> bytes:  # pragma: no cover - abstract
        raise NotImplementedError

    def reset_input(self) -> None:
        pass

    def close(self) -> None:
        if self._logfile and getattr(self, "_owns_log", True):
            self._logfile.close()
        self._logfile = None


def _logged_serial_class():
    """A pyserial Serial that mirrors every frame into the owning link's log.
    CHIRP drivers talk to this object directly, so their traffic is logged too."""
    import serial

    class LoggedSerial(serial.Serial):
        link: Optional[BaseLink] = None

        def write(self, data):
            n = super().write(data)
            if self.link is not None:
                self.link._log("W", bytes(data))
            return n

        def read(self, size=1):
            data = super().read(size)
            if self.link is not None:
                self.link._log("R", bytes(data))
            return data

        def log(self, message):
            if self.link is not None:
                self.link.log(message)

    return LoggedSerial


class SerialLink(BaseLink):
    def __init__(self, port: str, baud: int, timeout: float = 0.8) -> None:
        super().__init__()
        import serial  # pyserial

        try:
            self.ser = _logged_serial_class()(port, baud, timeout=timeout, write_timeout=2)
            self.ser.link = self
        except serial.SerialException as e:
            raise LinkError(f"cannot open {port}: {e}") from e
        self.ser.dtr = True
        self.ser.rts = True
        self.timeout = timeout
        time.sleep(0.05)

    def set_timeout(self, seconds: float) -> None:
        self.timeout = seconds
        self.ser.timeout = seconds

    # control lines, like AndroidLink's (the probe's DTR/RTS-low families set them false)
    @property
    def dtr(self) -> bool:
        return bool(self.ser.dtr)

    @dtr.setter
    def dtr(self, value: bool) -> None:
        self.ser.dtr = bool(value)

    @property
    def rts(self) -> bool:
        return bool(self.ser.rts)

    @rts.setter
    def rts(self, value: bool) -> None:
        self.ser.rts = bool(value)

    def write(self, data: bytes) -> None:
        self.ser.write(data)  # LoggedSerial logs the frame
        self.ser.flush()

    def read(self, n: int) -> bytes:
        """Read exactly n bytes or whatever arrived before the deadline."""
        deadline = time.time() + self.timeout + 0.002 * n
        out = b""
        self.ser.link = None  # log the assembled reply once, below
        try:
            while len(out) < n and time.time() < deadline:
                chunk = self.ser.read(n - len(out))
                if chunk:
                    out += chunk
        finally:
            self.ser.link = self
        self._log("R", out)
        return out

    def reset_input(self) -> None:
        self.ser.reset_input_buffer()

    def close(self) -> None:
        super().close()
        try:
            self.ser.close()
        except Exception:
            pass


class OneLog:
    """A link factory whose links all write one log: the first link starts it, the later ones attach to it.

    A search opens a short link per try; ``close()`` (after the search) closes the shared file and then calls
    ``on_close`` once (the Android search closes its one USB session there)."""

    def __init__(self, make: Callable[[int], BaseLink], directory: Path, tag: str,
                 on_close: Optional[Callable[[], None]] = None) -> None:
        self.make, self.directory, self.tag = make, directory, tag
        self.file = None
        self.on_close = on_close

    def __call__(self, baud: int) -> BaseLink:
        link = self.make(baud)
        if self.file is None:
            link.start_log(self.directory, self.tag)
            self.file = link._logfile
        else:
            link.attach_log(self.file)
        link._owns_log = False   # the file outlives each link
        return link

    def close(self, call_on_close: bool = True) -> None:
        """Close the log; ``call_on_close=False`` hands what ``on_close`` would close to the caller instead."""
        if self.file is not None:
            self.file.close()
            self.file = None
        on_close, self.on_close = self.on_close, None   # at most once
        if on_close is not None and call_on_close:
            on_close()


class FakeLink(BaseLink):
    """Replays a script of (expected_tx, reply) pairs.

    ``expected_tx`` may be ``None`` to accept any frame. A reply of ``None``
    means "the radio stays silent" and read() returns b"".
    """

    def __init__(self, script: list[tuple[Optional[bytes], Optional[bytes]]]) -> None:
        super().__init__()
        self.script = list(script)
        self.pos = 0
        self._pending: Optional[bytes] = b""

    def write(self, data: bytes) -> None:
        self._log("W", data)
        if self.pos >= len(self.script):
            raise LinkError(f"FakeLink: unexpected frame after script end: {hexs(data)}")
        expected, reply = self.script[self.pos]
        self.pos += 1
        if expected is not None and bytes(expected) != bytes(data):
            raise LinkError(
                f"FakeLink step {self.pos}: expected {hexs(expected)} got {hexs(data)}")
        self._pending = reply

    def read(self, n: int) -> bytes:
        data = self._pending or b""
        out, self._pending = data[:n], data[n:] or b""
        self._log("R", out)
        return out

    def finished(self) -> bool:
        return self.pos == len(self.script)
