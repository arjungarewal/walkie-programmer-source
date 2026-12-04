"""Serial link for Android: the project's BaseLink over a Kotlin ``SerialDevice``.

The Kotlin side (android/app/src/main/java/com/walkieprogrammer/serial/SerialDevice.kt) owns the USB
port through usb-serial-for-android and exposes:

    open(baud) / setParameters(baud, dataBits, stopBits, parity) / write(bytes, timeoutMs)
    read(maxLen, timeoutMs) -> bytes arrived within the timeout (possibly empty or partial)
    purge(rx, tx) / setRts(on) / setDtr(on) / close()

This class gives the native drivers the ``write``/``read``/``xfer``/``reset_input`` they use, and gives
CHIRP drivers the pyserial attributes they poke on their ``pipe`` (``timeout``, ``baudrate``, ``parity``,
``stopbits``, ``bytesize``, ``rts``, ``dtr``, ``in_waiting``, ``readline``, ``read_until``, ...), so both
run unchanged. ``chirp_bridge._pipe()`` hands CHIRP this object directly when the link is not a SerialLink.

Pure Python: it only calls methods on the device object it is given, so the desktop test suite drives it
with tests/fakes.FakeDevice.
"""
from __future__ import annotations

import time
from typing import Optional

from .core.link import BaseLink, LinkError

# usb-serial-for-android UsbSerialPort constants
PARITY_CODES = {"N": 0, "O": 1, "E": 2, "M": 3, "S": 4}
STOPBITS_CODES = {1: 1, 1.5: 3, 2: 2}
READ_SLICE_MS = 250  # one device.read() never blocks longer than this, so cancel and deadlines are honoured


def _message(e: BaseException) -> str:
    """A Java exception's str() carries its stack trace; keep the message line only."""
    get = getattr(e, "getMessage", None)
    if callable(get):
        try:
            msg = get()
            if msg:
                return str(msg).splitlines()[0]
        except Exception:  # noqa: BLE001
            pass
    text = str(e).strip() or type(e).__name__
    return text.splitlines()[0]


def _to_java_bytes(data: bytes):
    """Python bytes -> Java byte[] on Android; unchanged elsewhere (tests)."""
    try:
        from java import jarray, jbyte  # type: ignore  # provided by Chaquopy only
    except ImportError:
        return bytes(data)
    return jarray(jbyte)(bytes(data))


class AndroidLink(BaseLink):
    def __init__(self, device, baud: int, timeout: float = 0.8, name: Optional[str] = None,
                 owns_device: bool = True) -> None:
        """``owns_device=False``: close() leaves the USB port open for the next link of the same search (Android
        refuses to reopen a device closed a few milliseconds earlier); whoever made the link closes the device."""
        super().__init__()
        self.device = device
        self.owns_device = bool(owns_device)
        self.is_ble = bool(callable(getattr(device, "isBluetooth", None)) and device.isBluetooth())
        self.ble_address = str(device.address()) if self.is_ble and callable(getattr(device, "address", None)) else ""
        if self.is_ble:  # CHIRP's UnixPlatform.is_ble_serial reads pipe.port: this prefix makes it use its BLE block sizes
            self.port = "/tmp/ttyBLE " + (name or "bluetooth")
        else:
            self.port = name or str(getattr(device, "name", "usb"))
        self.timeout = float(timeout)
        self.write_timeout = 2
        self.cancel = None  # object with isCancelled(), set by the Kotlin job
        self._baud = int(baud)
        self._parity = "N"
        self._stopbits: float = 1
        self._bytesize = 8
        self._rts = True
        self._dtr = True
        self.rtscts = False
        self.dsrdtr = False
        self.xonxoff = False
        self._buf = b""  # bytes already taken from the device but not yet handed to a reader
        self.is_open = False
        self._call(device.open, self._baud)
        self.is_open = True
        self._apply_params()
        self._call(device.setDtr, True)
        self._call(device.setRts, True)
        time.sleep(0.05)
        # Whatever the cable buffered before this link existed is not an answer to anything this link sends. A BF-888S
        # replies "F" to the exit command 0.3 s after a session; nothing reads it, and on Android (unlike pyserial on
        # Windows, which purges on open) it would be taken as the reply to the next session's handshake.
        self._call(device.purge, True, False)

    # ------------------------------------------------------------------ plumbing
    def _call(self, fn, *args):
        """Call into the device; any failure (Java exception included) becomes a LinkError."""
        try:
            return fn(*args)
        except LinkError:
            raise
        except Exception as e:  # noqa: BLE001 - Java exceptions surface as Python exceptions of many types
            raise LinkError(f"{'Bluetooth' if self.is_ble else 'USB serial'}: {_message(e)}") from e

    def _check_cancel(self) -> None:
        c = self.cancel
        if c is not None and c.isCancelled():
            raise LinkError("cancelled")

    def _apply_params(self) -> None:
        self._call(self.device.setParameters, self._baud, self._bytesize,
                   STOPBITS_CODES[self._stopbits], PARITY_CODES[self._parity])

    # ------------------------------------------------------------------ pyserial-style attributes
    @property
    def baudrate(self) -> int:
        return self._baud

    @baudrate.setter
    def baudrate(self, value: int) -> None:
        value = int(value)
        if value != self._baud:
            self._baud = value
            self.log(f"baudrate -> {value}")
            self._apply_params()

    @property
    def parity(self) -> str:
        return self._parity

    @parity.setter
    def parity(self, value: str) -> None:
        if value not in PARITY_CODES:
            raise ValueError(f"unknown parity {value!r}")
        if value != self._parity:
            self._parity = value
            self._apply_params()

    @property
    def stopbits(self) -> float:
        return self._stopbits

    @stopbits.setter
    def stopbits(self, value: float) -> None:
        if value not in STOPBITS_CODES:
            raise ValueError(f"unsupported stop bits {value!r}")
        if value != self._stopbits:
            self._stopbits = value
            self._apply_params()

    @property
    def bytesize(self) -> int:
        return self._bytesize

    @bytesize.setter
    def bytesize(self, value: int) -> None:
        value = int(value)
        if value not in (5, 6, 7, 8):
            raise ValueError(f"unsupported byte size {value}")
        if value != self._bytesize:
            self._bytesize = value
            self._apply_params()

    databits = bytesize  # a few CHIRP drivers use pyserial's old name

    @property
    def rts(self) -> bool:
        return self._rts

    @rts.setter
    def rts(self, value: bool) -> None:
        self._rts = bool(value)
        self._call(self.device.setRts, self._rts)

    @property
    def dtr(self) -> bool:
        return self._dtr

    @dtr.setter
    def dtr(self, value: bool) -> None:
        self._dtr = bool(value)
        self._call(self.device.setDtr, self._dtr)

    def setRTS(self, level: bool = True) -> None:  # noqa: N802 - pyserial name
        self.rts = level

    def setDTR(self, level: bool = True) -> None:  # noqa: N802 - pyserial name
        self.dtr = level

    @property
    def in_waiting(self) -> int:
        """Bytes available without blocking: peek at the device once, keep what arrived."""
        self._buf += self._call(self._pull, 4096, 1)
        return len(self._buf)

    def inWaiting(self) -> int:  # noqa: N802 - pyserial name
        return self.in_waiting

    def flush(self) -> None:
        """Writes are synchronous USB transfers; nothing to wait for."""

    def reset_input_buffer(self) -> None:
        self.reset_input()

    def reset_output_buffer(self) -> None:
        self._call(self.device.purge, False, True)

    def readline(self, size: int = -1) -> bytes:
        """Read up to and including the first newline (or carriage return) within the timeout."""
        return self._read_until_any((b"\n", b"\r"), None if size is None or size < 0 else size)

    def read_until(self, expected: bytes = b"\n", size: Optional[int] = None) -> bytes:
        return self._read_until_any((bytes(expected),), size)

    # ------------------------------------------------------------------ project link surface
    def write(self, data: bytes) -> None:
        self._check_cancel()
        data = bytes(data)
        self._call(self.device.write, _to_java_bytes(data), int(self.write_timeout * 1000))
        self._log("W", data)

    def read(self, n: int) -> bytes:
        """Read exactly n bytes or whatever arrived before the deadline (same contract as SerialLink.read)."""
        out = self._read_raw(n)
        self._log("R", out)
        return out

    def reset_input(self) -> None:
        self._buf = b""
        self._call(self.device.purge, True, False)

    def close(self) -> None:
        super().close()
        if self.is_open:
            self.is_open = False
            self._buf = b""
            if not self.owns_device:
                return   # the port, its settings and its DTR/RTS lines stay as they are for the next link
            try:
                self.device.close()
            except Exception:  # noqa: BLE001 - closing must never raise
                pass

    # ------------------------------------------------------------------ helpers
    def _pull(self, max_len: int, timeout_ms: int) -> bytes:
        got = self.device.read(int(max_len), int(timeout_ms))
        return bytes(got) if got else b""

    def _read_raw(self, n: int) -> bytes:
        n = int(n)
        self._check_cancel()
        out, self._buf = self._buf[:n], self._buf[n:]
        deadline = time.time() + self.timeout + 0.002 * n
        while len(out) < n:
            remaining = deadline - time.time()
            if remaining <= 0:
                break
            chunk = self._call(self._pull, n - len(out), max(1, min(READ_SLICE_MS, int(remaining * 1000))))
            if chunk:
                out += chunk
            self._check_cancel()
        return out

    def _read_until_any(self, terminators: tuple[bytes, ...], size: Optional[int]) -> bytes:
        out = b""
        deadline = time.time() + self.timeout
        while True:
            if any(out.endswith(t) for t in terminators) or (size is not None and len(out) >= size):
                break
            remaining = deadline - time.time()
            if remaining <= 0:
                break
            if self._buf:
                out += self._buf[:1]
                self._buf = self._buf[1:]
                continue
            self._buf += self._call(self._pull, 4096, max(1, min(READ_SLICE_MS, int(remaining * 1000))))
            if not self._buf:
                continue
        self._log("R", out)
        return out
