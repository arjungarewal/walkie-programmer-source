"""Python stand-in for the Kotlin SerialDevice that walkie_programmer.android_link talks to.

Same method names and semantics as android/app/src/main/java/com/walkieprogrammer/serial/SerialDevice.kt:
open(baud), setParameters(baud, dataBits, stopBits, parity), write(data, timeoutMs), read(maxLen, timeoutMs),
purge(rx, tx), setRts(on), setDtr(on), close(). Replies come from a script of (expected_tx, reply) pairs like
FakeLink; a reply may be a list of chunks to exercise accumulation, or None for silence.
"""
from __future__ import annotations

from typing import Optional, Sequence, Union

Reply = Union[bytes, Sequence[bytes], None]


class FakeDevice:
    name = "FakeDevice (1a86:7523)"

    def __init__(self, script: list[tuple[Optional[bytes], Reply]], fail_write: bool = False,
                 bluetooth: bool = False, address: str = ""):
        self.script = list(script)
        self.pos = 0
        self.opened_baud: Optional[int] = None
        self.params: list[tuple[int, int, int, int]] = []
        self.rts: Optional[bool] = None
        self.dtr: Optional[bool] = None
        self.purges: list[tuple[bool, bool]] = []
        self.closed = False
        self.fail_write = fail_write
        self._bluetooth = bool(bluetooth)
        self._address = address
        self._chunks: list[bytes] = []
        self.reads: list[tuple[int, int]] = []  # (maxLen, timeoutMs) requested

    # -- SerialDevice -------------------------------------------------------
    def open(self, baud: int) -> None:
        self.opened_baud = int(baud)

    def setParameters(self, baud: int, dataBits: int, stopBits: int, parity: int) -> None:  # noqa: N802,N803 - Kotlin names
        self.params.append((int(baud), int(dataBits), int(stopBits), int(parity)))

    def isBluetooth(self) -> bool:  # noqa: N802 - Kotlin name
        return self._bluetooth

    def address(self) -> str:
        return self._address

    def write(self, data, timeoutMs: int) -> None:  # noqa: N803
        if self.fail_write:
            raise RuntimeError("java.io.IOException: USB write failed")
        data = bytes(data)
        if self.pos >= len(self.script):
            raise AssertionError(f"FakeDevice: unexpected frame after script end: {data.hex(' ')}")
        expected, reply = self.script[self.pos]
        self.pos += 1
        if expected is not None and bytes(expected) != data:
            raise AssertionError(f"FakeDevice step {self.pos}: expected {bytes(expected).hex(' ')} got {data.hex(' ')}")
        if reply is None:
            self._chunks = []
        elif isinstance(reply, (bytes, bytearray)):
            self._chunks = [bytes(reply)]
        else:
            self._chunks = [bytes(c) for c in reply]

    def read(self, maxLen: int, timeoutMs: int) -> bytes:  # noqa: N803
        self.reads.append((int(maxLen), int(timeoutMs)))
        if not self._chunks:
            return b""
        chunk = self._chunks[0]
        out, rest = chunk[:maxLen], chunk[maxLen:]
        if rest:
            self._chunks[0] = rest
        else:
            self._chunks.pop(0)
        return out

    def purge(self, rx: bool, tx: bool) -> None:
        self.purges.append((bool(rx), bool(tx)))
        if rx:
            self._chunks = []

    def setRts(self, on: bool) -> None:  # noqa: N802
        self.rts = bool(on)

    def setDtr(self, on: bool) -> None:  # noqa: N802
        self.dtr = bool(on)

    def close(self) -> None:
        self.closed = True

    # -- test helpers -------------------------------------------------------
    def finished(self) -> bool:
        return self.pos == len(self.script)


class ConnectionLost(Exception):
    """A Java IOException as Chaquopy hands it to Python: getMessage(), and a str() that carries the stack."""

    def getMessage(self) -> str:  # noqa: N802 - Java name
        return "Bluetooth connection lost"

    def __str__(self) -> str:
        return "java.io.IOException: Bluetooth connection lost\n at com.walkieprogrammer.serial.BleSerialDevice.read(BleSerialDevice.kt:1)"


class MiniRadio(FakeDevice):
    """A Baofeng UV-5R Mini behind the device: answers the handshake and the block frames as the radio does
    (the exchange seen on hardware, 2026-11-29), keeps what is written to it, and is silent on anything else.

    ``lose=("W", n)``: the n-th write-block frame fails to go out; ``lose=("R", n)``: the reply to the n-th
    read-block frame fails to come in (both raise ConnectionLost, as a dropped link does). ``deaf=True``: write
    blocks are acknowledged but not kept. ``blocks`` lists every write-block frame as (its length byte, its data
    length); ``pos`` counts the frames received."""
    IDENT = b"PROGRAMCOLORPROU"
    SEND = b"SEND!\x05\x0d\x01\x01\x01\x04\x11\x08\x05\x0d\x0d\x01\x11\x0f\x09\x12\x09\x10\x04\x00"
    REGIONS = ((0x0000, 0x8040), (0x9000, 0x0040), (0xA000, 0x01C0))   # (address, size): an image holds them end to end

    def __init__(self, memory: bytes, lose: Optional[tuple[str, int]] = None, deaf: bool = False, **kw):
        super().__init__([], **kw)
        self.lose, self.deaf = lose, deaf
        self.space = bytearray(b"\xff" * 0x10000)   # the radio's memory by address
        at = 0
        for start, size in self.REGIONS:
            self.space[start:start + size] = memory[at:at + size]
            at += size
        self.blocks: list[tuple[int, int]] = []
        self.seen = {"R": 0, "W": 0}
        self.dropped = False

    @property
    def memory(self) -> bytes:
        """What the radio holds now, laid out as an image."""
        return b"".join(bytes(self.space[start:start + size]) for start, size in self.REGIONS)

    def write(self, data, timeoutMs: int) -> None:  # noqa: N803
        from walkie_programmer.drivers.baofeng_uv17pro import crypt
        data = bytes(data)
        self.pos += 1
        kind = data[:1].decode("latin-1")
        block = kind in self.seen and len(data) >= 4
        if block:
            self.seen[kind] += 1
            self.dropped = self.dropped or self.lose == (kind, self.seen[kind])
        if self.dropped and kind == "W":
            raise ConnectionLost()
        reply = {self.IDENT: b"\x06", b"\x46": bytes(16), b"\x4d": b"5RMINI  +L00000", self.SEND: b"\x06"}.get(data, b"")
        if block:
            addr = int.from_bytes(data[1:3], "big")
            if kind == "R":
                reply = data + crypt(bytes(self.space[addr:addr + data[3]]))
            else:
                self.blocks.append((data[3], len(data) - 4))
                if not self.deaf:
                    self.space[addr:addr + len(data) - 4] = crypt(data[4:])
                reply = b"\x06"
        self._chunks = [reply] if reply else []

    def read(self, maxLen: int, timeoutMs: int) -> bytes:  # noqa: N803
        if self.dropped:
            raise ConnectionLost()
        self.reads = []   # a silent wait polls thousands of times: nothing here needs the list
        return super().read(maxLen, timeoutMs)


class CancelWhen:
    """Cancel token that turns true once ``condition()`` does (e.g. once a device has received so many frames)."""

    def __init__(self, condition):
        self.condition = condition

    def isCancelled(self) -> bool:  # noqa: N802 - Kotlin name
        return bool(self.condition())


class FakeCancel:
    """Cancel token; ``after=n`` makes isCancelled() turn True once it has been polled n times."""

    def __init__(self, cancelled: bool = False, after: Optional[int] = None):
        self.cancelled = cancelled
        self.after = after
        self.polls = 0

    def isCancelled(self) -> bool:  # noqa: N802 - Kotlin name
        self.polls += 1
        return self.cancelled or (self.after is not None and self.polls > self.after)
