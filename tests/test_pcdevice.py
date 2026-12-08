"""PcSerialDevice: pyserial behind the device interface radio_api drives, checked with a scripted port."""
import json

import pytest

from tests.test_android_api import FACTORY, identified, read_script
from tests.test_radio_api import api, fast_search, search_first  # noqa: F401 - fixtures
from walkie_programmer.ui.pcdevice import CancelToken, PcSerialDevice, open_failure


class ScriptedSerial:
    """A pyserial-like port that answers each write as the fake radio's script says."""

    def __init__(self, script, baud=9600):
        self.script = list(script)
        self.rx = b""
        self.baudrate, self.bytesize, self.stopbits, self.parity = baud, 8, 1, "N"
        self._rts = self._dtr = True
        self.settings_changes = 0
        self.closed = False

    def __setattr__(self, key, value):
        if key in ("baudrate", "bytesize", "stopbits", "parity") and "settings_changes" in self.__dict__:
            self.__dict__["settings_changes"] += 1
        object.__setattr__(self, key, value)

    rts = property(lambda self: self._rts, lambda self, v: setattr(self, "_rts", v))
    dtr = property(lambda self: self._dtr, lambda self, v: setattr(self, "_dtr", v))

    @property
    def in_waiting(self):
        return len(self.rx)

    def write(self, data):
        if not self.script:
            return
        expect, reply = self.script[0]
        if expect is None or bytes(data) == expect:
            self.script.pop(0)
            if reply:
                self.rx += reply

    def flush(self):
        pass

    def read(self, n):
        out, self.rx = self.rx[:n], self.rx[n:]
        return out

    def reset_input_buffer(self):
        self.rx = b""

    def reset_output_buffer(self):
        pass

    def close(self):
        self.closed = True


def test_read_returns_what_is_waiting_and_a_peek_never_blocks():
    port = ScriptedSerial([(b"hi", b"hello world")])
    dev = PcSerialDevice("COM9", "COM9 (CH340)", serial_factory=lambda p, b: port)
    assert dev.name == "COM9 (CH340)" and dev.isBluetooth() is False
    dev.open(9600)
    assert dev.read(64, 1) == b""                      # nothing there: the peek returns at once
    dev.write(b"hi", 2000)
    assert dev.read(5, 250) == b"hello" and dev.read(64, 250) == b" world"
    assert dev.read(64, 30) == b""                     # silence: empty after the timeout


def test_settings_are_only_touched_when_they_change():
    port = ScriptedSerial([])
    dev = PcSerialDevice("COM9", serial_factory=lambda p, b: port)
    dev.open(9600)
    dev.open(9600)                                     # the search opens link after link on one device
    dev.setParameters(9600, 8, 1, 0)
    assert port.settings_changes == 0
    dev.setParameters(115200, 8, 1, 0)
    dev.open(115200)
    assert port.settings_changes == 1 and port.baudrate == 115200
    dev.setParameters(9600, 8, 2, 2)
    assert (port.stopbits, port.parity) == (2, "E")
    dev.close()
    dev.close()                                        # twice is fine
    assert port.closed
    with pytest.raises(OSError, match="COM9 is not open"):
        dev.read(1, 10)


def test_open_failure_is_said_in_words():
    assert "in use by another program" in open_failure("COM6", Exception("could not open port 'COM6': PermissionError(13, 'Access is denied.')"))
    assert "COM6 is not there any more" == open_failure("COM6", Exception("could not open port 'COM6': FileNotFoundError(2, ...)"))
    assert open_failure("COM6", Exception("something else")) == "COM6 could not be opened"


def test_cancel_token():
    token = CancelToken()
    assert not token.isCancelled()
    token.cancel()
    assert token.isCancelled()


def test_radio_api_reads_a_radio_through_the_pc_device(api):  # noqa: F811
    """The whole shared read (search, handshake, blocks, staging) over the PC adapter, as the Windows app runs it."""
    script = search_first() + identified(b"\x00\x01\x02\x18") + read_script()
    port = ScriptedSerial(script)
    dev = PcSerialDevice("COM9", "COM9 (CH340)", serial_factory=lambda p, b: port)
    res = json.loads(api.read(dev, None, None, cable="COM9 (CH340)"))
    assert res["model"] == "BF-888SD" and res["suggested_name"] == "BF-888SD #1" and port.closed
    out = json.loads(api.assign(res["staged"], "", "Mine"))
    assert api.HISTORY.load(api.HISTORY.latest(out["radio_id"])).data == FACTORY


def loop_radio(script):
    """pyserial's own loopback port (real blocking reads and timeouts) that answers writes like the fake radio."""
    import serial
    from serial.urlhandler import protocol_loop

    class Radio(protocol_loop.Serial):
        def write(self, data):
            data = bytes(data)
            if script:
                expect, reply = script[0]
                if expect is None or data == expect:
                    script.pop(0)
                    for byte in serial.iterbytes(reply or b""):
                        self.queue.put(byte)
            return len(data)
    return Radio


def test_the_shared_read_runs_over_pyserial_itself(api):  # noqa: F811
    """The same read through pyserial's blocking read and in_waiting, not a stand-in for them."""
    from walkie_programmer.ui import pcdevice
    script = search_first() + identified(b"\x00\x01\x02\x18") + read_script()
    radio = loop_radio(script)
    opened = []

    def factory(port, baud):
        ser = radio("loop://", baudrate=baud, timeout=pcdevice.SLICE, write_timeout=2)
        opened.append(ser)
        return ser
    dev = PcSerialDevice("COM9", "COM9 (CH340)", serial_factory=factory)
    res = json.loads(api.read(dev, None, None, cable="COM9 (CH340)"))
    assert res["model"] == "BF-888SD" and script == [] and len(opened) == 1 and not opened[0].is_open
    out = json.loads(api.assign(res["staged"], "", "Mine"))
    assert api.HISTORY.load(api.HISTORY.latest(out["radio_id"])).data == FACTORY


def test_pyserial_read_waits_for_the_first_byte_then_returns_what_is_there():
    import threading
    import time
    from serial.urlhandler import protocol_loop
    from walkie_programmer.ui import pcdevice
    ser = protocol_loop.Serial("loop://", baudrate=9600, timeout=pcdevice.SLICE, write_timeout=2)
    dev = PcSerialDevice("COM9", serial_factory=lambda p, b: ser)
    dev.open(9600)
    started = time.monotonic()
    assert dev.read(16, 120) == b"" and 0.1 <= time.monotonic() - started < 0.4      # silence: the whole timeout, no more
    threading.Timer(0.05, lambda: [ser.queue.put(bytes([b])) for b in b"late"]).start()
    started = time.monotonic()
    assert dev.read(16, 1000) in (b"l", b"la", b"lat", b"late") and time.monotonic() - started < 0.5   # back at the first byte
    dev.close()


def test_a_cable_pulled_out_is_said_in_words_not_in_pyserial_text():
    import serial

    class Pulled(ScriptedSerial):
        @property
        def in_waiting(self):
            raise serial.SerialException("ClearCommError failed (PermissionError(13, 'Access is denied.', None, 5))")

        def write(self, data):
            raise serial.SerialException("WriteFile failed (PermissionError(13, 'The device does not recognize the command.', None, 22))")
    dev = PcSerialDevice("COM9", serial_factory=lambda p, b: Pulled([]))
    dev.open(9600)
    for action in (lambda: dev.read(8, 100), lambda: dev.write(b"x", 2000)):
        with pytest.raises(OSError) as e:
            action()
        assert str(e.value) == "COM9 stopped working; the cable may have come out"
