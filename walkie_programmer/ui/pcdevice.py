"""A COM port with the interface radio_api expects from a device.

radio_api and android_link.AndroidLink drive the port through the Android app's ``SerialDevice`` interface
(``open(baud)``, ``setParameters``, ``write(data, timeoutMs)``, ``read(maxLen, timeoutMs)``, ``purge``, ``setRts``,
``setDtr``, ``close``, ``name``). ``PcSerialDevice`` gives pyserial that interface, so the Windows app reads and
writes through exactly the code the phone uses: the search, the settle-and-retry read, write with verify.
"""
from __future__ import annotations

import threading
import time

PARITIES = {0: "N", 1: "O", 2: "E", 3: "M", 4: "S"}       # AndroidLink's PARITY_CODES, the other way round
STOPBITS = {1: 1, 3: 1.5, 2: 2}
SLICE = 0.01   # seconds one blocking read waits; the port's read timeout is set once and never changed


class CancelToken:
    """What a job checks to see whether the user pressed Cancel (the Kotlin job's ``isCancelled()``)."""

    def __init__(self) -> None:
        self._event = threading.Event()

    def cancel(self) -> None:
        self._event.set()

    def isCancelled(self) -> bool:  # noqa: N802 - the name radio_api calls
        return self._event.is_set()


class PcSerialDevice:
    def __init__(self, port: str, label: str = "", serial_factory=None) -> None:
        """``serial_factory(port, baud)`` returns an open pyserial-like object; the default opens the real port."""
        self.port = port
        self.name = label or port
        self._factory = serial_factory or self._open_serial
        self._ser = None

    # ------------------------------------------------------------------ the interface
    def isBluetooth(self) -> bool:  # noqa: N802
        return False

    def open(self, baud: int) -> None:
        """Open the port. A second open on an open port only changes the speed: one search opens many links."""
        if self._ser is not None:
            self._set("baudrate", int(baud))
            return
        self._ser = self._factory(self.port, int(baud))

    def setParameters(self, baud: int, dataBits: int, stopBits: int, parity: int) -> None:  # noqa: N802,N803
        self._set("baudrate", int(baud))
        self._set("bytesize", int(dataBits))
        self._set("stopbits", STOPBITS.get(int(stopBits), 1))
        self._set("parity", PARITIES.get(int(parity), "N"))

    def write(self, data, timeoutMs: int) -> None:  # noqa: N803
        ser = self._port()
        try:
            ser.write(bytes(data))
            ser.flush()
        except OSError:
            raise OSError(self._lost()) from None

    def read(self, maxLen: int, timeoutMs: int) -> bytes:  # noqa: N803
        """The bytes that arrived within the timeout: all that are waiting once the first one is in, else b""."""
        try:
            return self._read(maxLen, timeoutMs)
        except OSError as e:
            if "is not open" in str(e):
                raise
            raise OSError(self._lost()) from None

    def _read(self, maxLen: int, timeoutMs: int) -> bytes:  # noqa: N803
        ser = self._port()
        max_len = max(1, int(maxLen))
        waiting = ser.in_waiting
        if waiting:
            return ser.read(min(waiting, max_len))
        if timeoutMs <= 5:      # a peek (AndroidLink.in_waiting): never block
            return b""
        deadline = time.monotonic() + timeoutMs / 1000.0
        while time.monotonic() < deadline:
            first = ser.read(1)          # waits one SLICE at most
            if first:
                waiting = ser.in_waiting
                more = ser.read(min(waiting, max_len - 1)) if waiting and max_len > 1 else b""
                return first + more
        return b""

    def purge(self, rx: bool, tx: bool) -> None:
        ser = self._port()
        try:
            if rx:
                ser.reset_input_buffer()
            if tx:
                ser.reset_output_buffer()
        except OSError:
            raise OSError(self._lost()) from None

    def setRts(self, on: bool) -> None:  # noqa: N802
        self._set("rts", bool(on))

    def setDtr(self, on: bool) -> None:  # noqa: N802
        self._set("dtr", bool(on))

    def close(self) -> None:
        ser, self._ser = self._ser, None
        if ser is not None:
            try:
                ser.close()
            except Exception:  # noqa: BLE001 - a cable already pulled out is closed enough
                pass

    # ------------------------------------------------------------------ helpers
    def _port(self):
        if self._ser is None:
            raise OSError(f"{self.port} is not open")
        return self._ser

    def _lost(self) -> str:
        """An open port that fails (pyserial's SerialException is an OSError): in words, not pyserial's own text."""
        return f"{self.port} stopped working; the cable may have come out"

    def _set(self, attribute: str, value) -> None:
        """Set a port setting only when it differs: on Windows every change reconfigures the whole port."""
        ser = self._port()
        try:
            if getattr(ser, attribute) != value:
                setattr(ser, attribute, value)
        except OSError:
            raise OSError(self._lost()) from None

    @staticmethod
    def _open_serial(port: str, baud: int):
        import serial
        try:
            return serial.Serial(port, baud, timeout=SLICE, write_timeout=2)
        except serial.SerialException as e:
            raise OSError(open_failure(port, e)) from None


def open_failure(port: str, error: Exception) -> str:
    """Why a port would not open, in words: pyserial's own text carries Python and Windows internals."""
    text = str(error)
    if "PermissionError" in text or "Access is denied" in text:
        return f"{port} is in use by another program. Close it there and try again"
    if "FileNotFoundError" in text or "cannot find the file" in text:
        return f"{port} is not there any more"
    return f"{port} could not be opened"
