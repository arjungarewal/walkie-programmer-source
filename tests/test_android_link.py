import re
import time
from pathlib import Path

import pytest

from tests.fakes import FakeCancel, FakeDevice
from walkie_programmer.android_link import AndroidLink, PARITY_CODES, STOPBITS_CODES
from walkie_programmer.core.driver import RadioImage
from walkie_programmer.core.link import LinkError
from walkie_programmer.drivers import baofeng_888sd as d888
from walkie_programmer.drivers import baofeng_uv17pro as duv

FIX = Path(__file__).parent / "fixtures"
FACTORY = (FIX / "bf888sd_factory.bin").read_bytes()


def make(script, **kw):
    dev = FakeDevice(script)
    return dev, AndroidLink(dev, 9600, **kw)


# --- opening and parameters ---------------------------------------------------

def test_open_applies_baud_8n1_and_asserts_lines():
    dev, link = make([])
    assert dev.opened_baud == 9600
    assert dev.params[-1] == (9600, 8, 1, PARITY_CODES["N"])
    assert dev.dtr is True and dev.rts is True
    assert link.port == dev.name and link.baudrate == 9600 and link.timeout == 0.8


def test_baudrate_parity_stopbits_bytesize_setters_reconfigure_device():
    dev, link = make([])
    link.baudrate = 115200
    assert dev.params[-1] == (115200, 8, 1, 0)
    link.parity = "E"
    link.stopbits = 2
    link.bytesize = 7
    assert dev.params[-1] == (115200, 7, STOPBITS_CODES[2], PARITY_CODES["E"])
    assert link.parity == "E" and link.stopbits == 2 and link.bytesize == 7 and link.databits == 7
    link.baudrate = 115200  # unchanged: no extra call
    n = len(dev.params)
    link.baudrate = 115200
    assert len(dev.params) == n


def test_rts_dtr_properties_and_pyserial_method_names():
    dev, link = make([])
    link.rts = False
    link.setDTR(False)
    assert dev.rts is False and dev.dtr is False and link.rts is False and link.dtr is False
    link.setRTS(True)
    assert dev.rts is True
    assert link.rtscts is False and link.dsrdtr is False and link.xonxoff is False
    assert link.write_timeout == 2 and link.is_open


# --- reading ------------------------------------------------------------------

def test_read_accumulates_chunks_until_exact_length():
    dev, link = make([(b"\x02prOGRAM", [b"\x00\x01", b"\x02", b"\x18"])])
    assert link.xfer(b"\x02prOGRAM", 4) == b"\x00\x01\x02\x18"
    assert link.frames == [("W", b"\x02prOGRAM"), ("R", b"\x00\x01\x02\x18")]


def test_read_returns_short_after_deadline():
    dev, link = make([(b"\x02", b"\x06")], timeout=0.15)
    t = time.time()
    assert link.xfer(b"\x02", 4) == b"\x06"
    elapsed = time.time() - t
    assert 0.1 < elapsed < 1.5
    assert all(ms <= 250 for _, ms in dev.reads)  # per-call timeouts stay short so a cancel is noticed


def test_in_waiting_buffers_and_read_consumes_buffer_first():
    dev, link = make([(None, b"abcdef")])
    link.write(b"x")
    assert link.in_waiting == 6 and link.inWaiting() == 6
    assert link.read(2) == b"ab"
    assert link.in_waiting == 4
    assert link.read(10) == b"cdef"


def test_readline_and_read_until():
    dev, link = make([(None, b"ID TH-D74\r"), (None, b"abc;def")], timeout=0.1)
    link.write(b"ID\r")
    assert link.readline() == b"ID TH-D74\r"  # pyserial readline stops at \n; we also stop at \r for Kenwood-style replies
    link.write(b"q")
    assert link.read_until(b";") == b"abc;"
    assert link.read(10) == b"def"


def test_open_drains_bytes_left_by_an_earlier_session():
    """A BF-888S answers the exit command with "F" after the session is over; the next link must not inherit it."""
    dev = FakeDevice([])
    dev._chunks = [b"F"]                      # already in the cable's buffer when the link opens
    link = AndroidLink(dev, 9600, timeout=0.01)
    assert dev.purges == [(True, False)] and dev._chunks == []
    assert link.read(1) == b""


def test_reset_input_clears_buffer_and_purges_device():
    dev, link = make([(None, b"junk")])
    link.write(b"x")
    assert link.in_waiting == 4
    link.reset_input()
    assert link.in_waiting == 0 and dev.purges[-1] == (True, False)
    link.reset_input_buffer()
    link.reset_output_buffer()
    assert dev.purges[-1] == (False, True)
    link.flush()  # no-op, must not raise


# --- logging, errors, cancel ----------------------------------------------------

def test_frame_log_file_matches_serial_link_format(tmp_path):
    dev, link = make([(b"\x02", b"\x06")])
    path = link.start_log(tmp_path, "test")
    link.xfer(b"\x02", 1)
    link.log("note")
    link.close()
    lines = path.read_text().splitlines()
    assert re.match(r"^\d+\.\d{3} W 02$", lines[0]) and re.match(r"^\d+\.\d{3} R 06$", lines[1]) and lines[2] == "# note"
    assert dev.closed


def test_device_errors_become_link_errors():
    dev = FakeDevice([], fail_write=True)
    link = AndroidLink(dev, 9600)
    with pytest.raises(LinkError, match="USB write failed"):
        link.write(b"\x02")


def test_java_style_exceptions_keep_only_their_message_line():
    class JavaIOException(Exception):  # Chaquopy's Java exceptions have getMessage() and a str() with the stack
        def getMessage(self):  # noqa: N802
            return "USB get_status request failed"

        def __str__(self):
            return "java.io.IOException: USB get_status request failed\n at com.x.Y(Y.java:1)"

    class Dev(FakeDevice):
        def write(self, data, timeoutMs):  # noqa: N803
            raise JavaIOException()

    link = AndroidLink(Dev([]), 9600)
    with pytest.raises(LinkError) as info:
        link.write(b"\x02")
    assert str(info.value) == "USB serial: USB get_status request failed"


def test_cancel_token_stops_reads_and_writes():
    dev, link = make([(None, b"\x06"), (None, b"\x06")])
    cancel = FakeCancel()
    link.cancel = cancel
    assert link.xfer(b"a", 1) == b"\x06"
    cancel.cancelled = True
    with pytest.raises(LinkError, match="cancelled"):
        link.xfer(b"b", 1)


# --- known-answer tests: the real drivers through the Android link ---------------

def _session_script(dealer=b"Q041OTUwMA==\x00\x00\x00\x00"):
    return [
        (d888.PROBE, b"\x00\x01\x02\x18"),
        (d888.PASSWORD_ENTRY, d888.ACK), (d888.AUTH_HANDSHAKE, d888.ACK), (dealer, d888.ACK),
        (d888.PROBE, b"\x00\x01\x02\x18"),
        (d888.CLONE_ENTRY, d888.ACK), (b"\x02", d888.CLONE_IDENT), (d888.ACK, d888.ACK),
        (d888.CLONE_PROBE, d888.CLONE_PROBE_REPLY), (d888.ACK, d888.ACK),
    ]


def test_888sd_read_through_android_link_matches_factory_image():
    script = _session_script()
    for addr in d888.READ_ADDRESSES:
        payload = FACTORY[addr:addr + 8]
        header = b"\x08" + addr.to_bytes(2, "big")[::-1] + b"R"
        # the radio answers in two USB packets: header then data
        script.append((b"R" + addr.to_bytes(2, "big") + b"\x08", [header, payload]))
        script.append((d888.ACK, d888.ACK))
    script.append((d888.EXIT, None))
    dev, link = make(script)
    img = d888.Baofeng888SD(link).read()
    assert img.data == FACTORY and dev.finished()
    assert img.meta["dealer"] == "CN59500"


def test_888sd_write_through_android_link():
    script = _session_script()
    script += [(d888.EXIT, b"F"), (d888.CLONE_ENTRY, d888.ACK), (b"\x02", d888.CLONE_IDENT), (d888.ACK, d888.ACK)]
    for addr in d888.WRITE_ADDRESSES:
        script.append((b"W" + addr.to_bytes(2, "big") + b"\x08" + FACTORY[addr:addr + 8], d888.ACK))
    script.append((d888.EXIT, None))
    dev, link = make(script)
    d888.Baofeng888SD(link).write(RadioImage("BF-888SD", FACTORY, {"dealer": "CN59500"}))
    assert dev.finished()


def test_m13pro_read_through_android_link_at_115200():
    script = [(duv.IDENT_MAGIC, duv.ACK), (b"\x46", bytes(16)), (b"\x4d", b"UV13S   +L00000"),
              (duv.POST_IDENT[2][0], duv.ACK)]
    plain = bytes(range(64))
    for addr, off in duv.BLOCK_PLAN:
        frame = b"R" + addr.to_bytes(2, "big") + b"\x40"
        script.append((frame, frame + duv.crypt(plain)))
    dev = FakeDevice(script)
    link = AndroidLink(dev, duv.BaofengM13Pro.BAUD)
    img = duv.BaofengM13Pro(link).read()
    assert dev.opened_baud == 115200 and dev.finished() and img.data[:64] == plain


@pytest.mark.skipif(pytest.importorskip("chirp") is None, reason="CHIRP not installed")
def test_chirp_driver_uses_android_link_as_its_pipe():
    from chirp import directory
    from walkie_programmer import chirp_bridge
    chirp_bridge.ensure_chirp()
    D = chirp_bridge.make_driver(directory.get_radio("Baofeng_5RM"))
    script = [(duv.IDENT_MAGIC, duv.ACK), (b"\x46", bytes(16)), (b"\x4d", b"UV13S   +L00000"),
              (duv.POST_IDENT[2][0], duv.ACK)]
    plain = bytes(range(64))
    for addr, off in duv.BLOCK_PLAN:
        frame = b"R" + addr.to_bytes(2, "big") + b"\x40"
        script.append((frame, frame + duv.crypt(plain)))
    dev = FakeDevice(script)
    link = AndroidLink(dev, 9600)  # CHIRP sets pipe.baudrate itself
    img = D(link).read()
    assert dev.finished() and img.data[:64] == plain
    assert dev.params[-1][0] == 115200  # the bridge pushed CHIRP's BAUD_RATE through the setter
    assert img.meta["chirp_rclass"] == "BF5RM"
