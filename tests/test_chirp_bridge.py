from pathlib import Path

import pytest

from walkie_programmer.core.channel import Channel, Tone
from walkie_programmer.core.driver import RadioImage
from walkie_programmer.core.link import FakeLink
from walkie_programmer.formats import chirp_img

chirp_bridge = pytest.importorskip("walkie_programmer.chirp_bridge")
pytest.importorskip("chirp")

FIX = Path(__file__).parent / "fixtures" / "m13pro_chirp_5rm.img"


def m13_driver():
    from chirp import directory
    chirp_bridge.ensure_chirp()
    return chirp_bridge.make_driver(directory.get_radio("Baofeng_5RM"))


def fixture_image():
    data, meta = chirp_img.read(FIX)
    return RadioImage("M-13", data, {"chirp_metadata": meta})


def test_registry_has_hundreds_of_radios():
    drivers = chirp_bridge.all_chirp_drivers()
    assert len(drivers) > 400
    labels = [d.MODEL for d in drivers]
    assert "CHIRP: Baofeng UV-5R" in labels and all(lab.startswith("CHIRP: ") for lab in labels)
    assert len(chirp_bridge.detector_drivers()) >= 5


def test_make_driver_features():
    D = m13_driver()
    assert D.BAUD == 115200 and D.CHANNELS == 1000 and D.NAME_LENGTH == 12
    assert D.POWER_LEVELS == ["high", "low", "medium"] and D.POWER_WATTS["high"] == pytest.approx(7.94, abs=0.1)
    assert (400_000_000, 520_000_000) in D.BANDS


def test_bridge_decode_matches_native_driver():
    from walkie_programmer.drivers.baofeng_uv17pro import BaofengM13Pro
    img = fixture_image()
    bridge = m13_driver()(None).decode(img)
    native = BaofengM13Pro(None).decode(RadioImage("M-13", img.data))
    assert len(bridge) == 1000
    for b, n in zip(bridge, native):
        assert (b is None) == (n is None)
        if b:
            assert (b.number, b.rx_hz, b.tx_hz, b.rx_tone, b.tx_tone, b.name, b.skip, b.narrow, b.power) == \
                   (n.number, n.rx_hz, n.tx_hz, n.rx_tone, n.tx_tone, n.name, n.skip, n.narrow, n.power)
    assert bridge[0].extras["chirp_extra"]["scode"] == "1"


def test_bridge_encode_untouched_is_byte_identical_and_edits_apply():
    drv = m13_driver()(None)
    img = fixture_image()
    chans = drv.decode(img)
    assert drv.encode(chans, img).data == img.data
    chans[22] = Channel(23, 430_125_000, name="888SD-01", rx_tone=Tone.ctcss(67.0), tx_tone=Tone.ctcss(67.0), skip=True)
    chans[0] = None
    out = drv.encode(chans, img)
    back = drv.decode(out)
    assert back[0] is None and back[22].rx_hz == 430_125_000 and back[22].rx_tone == Tone.ctcss(67.0)
    assert back[22].name == "888SD-01" and back[22].skip and back[22].power == "high"
    assert out.data[32:64] == img.data[32:64]  # channel 2 untouched


def test_bridge_read_protocol_through_fakelink():
    from walkie_programmer.drivers import baofeng_uv17pro as duv
    script = [(duv.IDENT_MAGIC, duv.ACK), (b"\x46", bytes(16)), (b"\x4d", b"UV13S   +L00000"),
              (duv.POST_IDENT[2][0], duv.ACK)]
    plain = bytes(range(64))
    for addr, off in duv.BLOCK_PLAN:
        frame = b"R" + addr.to_bytes(2, "big") + b"\x40"
        script.append((frame, frame + duv.crypt(plain)))
    link = FakeLink(script)
    img = m13_driver()(link).read()
    assert link.finished() and len(img.data) == duv.MMAP_SIZE and img.data[:64] == plain
    assert img.meta["chirp_rclass"] == "BF5RM"


def test_find_by_label_and_version_info():
    assert chirp_bridge.find_by_label("CHIRP: Baofeng UV-5R").CHIRP_MODEL == "UV-5R"
    assert chirp_bridge.find_by_label("nope") is None
    info = chirp_bridge.version_info()
    assert info["installed"] and info["radios"] > 400


class StructError(Exception):
    """Stands in for the struct.error / IndexError a CHIRP driver lets escape on junk."""


def test_upload_wraps_any_failure_and_chirp_drivers_settle(monkeypatch):
    from walkie_programmer.core.driver import RadioDriver, RadioError
    D = m13_driver()
    assert D.SETTLE_SECONDS == 3.0 and RadioDriver.SETTLE_SECONDS == 0.0

    def crash(self):
        raise StructError("unpack requires a buffer of 4 bytes\nsecond line")
    monkeypatch.setattr(D.RCLASS, "sync_out", crash)
    with pytest.raises(RadioError) as e:
        D(FakeLink([])).write(fixture_image())
    assert str(e.value) == "CHIRP upload: unpack requires a buffer of 4 bytes"


def test_an_image_chirp_cannot_load_is_refused_before_upload(monkeypatch):
    from walkie_programmer.core.driver import RadioError
    D = m13_driver()

    def junk(self):
        raise IndexError("list index out of range")
    monkeypatch.setattr(D.RCLASS, "process_mmap", junk)
    monkeypatch.setattr(D.RCLASS, "sync_out", lambda self: pytest.fail("must not upload"))
    with pytest.raises(RadioError, match="^CHIRP upload: list index out of range$"):
        D(FakeLink([])).write(fixture_image())


def test_download_wraps_a_struct_error_from_sync_in(monkeypatch):
    import struct
    from walkie_programmer.core.driver import RadioError
    D = m13_driver()

    def junk(self):
        struct.unpack(">I", b"\x00")  # a restarting radio answering junk: struct.error escapes the CHIRP driver
    monkeypatch.setattr(D.RCLASS, "sync_in", junk)
    with pytest.raises(RadioError, match="^CHIRP download: unpack requires a buffer of 4 bytes$") as e:
        D(FakeLink([])).read()
    assert isinstance(e.value.__cause__, struct.error)


def test_download_lets_link_and_radio_errors_through(monkeypatch):
    from walkie_programmer.core.driver import RadioError
    from walkie_programmer.core.link import LinkError
    D = m13_driver()
    for exc in (LinkError("cable gone"), RadioError("no answer")):
        def fail(self, exc=exc):
            raise exc
        monkeypatch.setattr(D.RCLASS, "sync_in", fail)
        with pytest.raises(type(exc)) as e:
            D(FakeLink([])).read()
        assert e.value is exc


def bf888_driver():
    from chirp import directory
    chirp_bridge.ensure_chirp()
    return chirp_bridge.make_driver(directory.get_radio("Baofeng_BF-888"))


def test_a_chirp_session_starts_with_an_empty_input_buffer():
    """The pipe handed to CHIRP is cleared first: a late byte from an earlier session is not this session's reply."""
    from tests.fakes import FakeDevice
    from walkie_programmer.android_link import AndroidLink
    dev = FakeDevice([])
    link = AndroidLink(dev, 9600, timeout=0.01)
    dev._chunks = [b"F"]                      # arrives after the link opened, before CHIRP starts
    before = len(dev.purges)
    pipe = bf888_driver()(link)._pipe()
    assert dev.purges[before:] == [(True, False)] and dev._chunks == []
    assert pipe.read(1) == b""


def test_bf888_handshake_is_not_answered_by_a_stale_exit_reply():
    """The failure seen on a phone: "F" left in the buffer was read as the reply to PROGRAM ("refused to enter
    programming mode"). With the buffer cleared the radio's real ACK is read and the session goes on to the ident."""
    from tests.fakes import FakeDevice
    from walkie_programmer.android_link import AndroidLink
    from walkie_programmer.core.driver import RadioError

    class Lingering(FakeDevice):
        """Like a real cable: bytes already received stay in the buffer when more are sent."""
        def write(self, data, timeoutMs):  # noqa: N803
            pending = self._chunks
            super().write(data, timeoutMs)
            self._chunks = pending + self._chunks

    dev = Lingering([(b"\x02", None), (b"PROGRAM", b"\x06"), (b"\x02", b"P3107\xf7\x00\x00"), (b"\x06", b"\x06"),
                      (b"R\x00\x00\x08", None)])   # first block request gets no answer: the read stops there
    link = AndroidLink(dev, 9600, timeout=0.01)
    dev._chunks = [b"F"]
    with pytest.raises(RadioError) as e:
        bf888_driver()(link).read()
    assert "refused" not in str(e.value) and dev.pos == 5   # the handshake and ident went through; block 1 was asked for

