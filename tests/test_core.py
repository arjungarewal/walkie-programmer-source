import pytest

from walkie_programmer.core.channel import Channel, Tone
from walkie_programmer.core.codec import (
    bcd_le_decode, bcd_le_encode, tone888_decode, tone888_encode,
    toneuv17_decode, toneuv17_encode, DTCS_CODES,
)
from walkie_programmer.core.link import FakeLink, LinkError


# --- channel ---------------------------------------------------------------

def test_channel_defaults_tx_to_rx():
    ch = Channel(number=1, rx_hz=430_125_000)
    assert ch.tx_hz == 430_125_000 and ch.simplex and ch.offset_hz == 0


def test_channel_offset_sign():
    ch = Channel(number=1, rx_hz=145_000_000, tx_hz=144_400_000)
    assert ch.offset_hz == -600_000


def test_channel_validate_bands():
    ch = Channel(number=3, rx_hz=430_000_000)
    ch.validate([(400_000_000, 480_000_000)])
    with pytest.raises(ValueError):
        ch.validate([(136_000_000, 174_000_000)])


def test_channel_dict_round_trip():
    ch = Channel(number=2, rx_hz=1, tx_hz=2, name="x", rx_tone=Tone.ctcss(67.0),
                 tx_tone=Tone.dcs(23, True), power="low", narrow=True, skip=True,
                 extras={"digital": True})
    assert Channel.from_dict(ch.to_dict()) == ch


def test_tone_label_parse():
    assert Tone.ctcss(67.0).label() == "67.0"
    assert Tone.dcs(23, True).label() == "D023I"
    assert Tone.parse("D023N") == Tone.dcs(23)
    assert Tone.parse("88.5") == Tone.ctcss(88.5)
    assert Tone.parse("") is None


# --- codec -----------------------------------------------------------------

def test_bcd_le():
    assert bcd_le_encode(43012500, 4) == bytes.fromhex("00250143")
    assert bcd_le_decode(bytes.fromhex("00250143")) == 43012500
    assert bcd_le_decode(b"\xff" * 4) is None
    assert bcd_le_decode(bytes.fromhex("50278143")) == 43812750


def test_tone888():
    assert tone888_encode(Tone.ctcss(67.0)) == bytes.fromhex("7006")
    assert tone888_encode(Tone.dcs(23)) == bytes.fromhex("2380")
    assert tone888_encode(Tone.dcs(23, True)) == bytes.fromhex("23c0")
    assert tone888_encode(None) == b"\xff\xff"
    for t in (Tone.ctcss(67.0), Tone.ctcss(250.3), Tone.dcs(23), Tone.dcs(754, True), None):
        assert tone888_decode(tone888_encode(t)) == t
    assert tone888_decode(b"\x00\x00") is None


def test_toneuv17():
    assert toneuv17_encode(Tone.ctcss(67.0)) == 670
    assert toneuv17_encode(Tone.dcs(23)) == 1
    assert toneuv17_encode(Tone.dcs(23, True)) == 0x6A
    assert toneuv17_encode(None) == 0
    for t in (Tone.ctcss(67.0), Tone.dcs(23), Tone.dcs(DTCS_CODES[-1], True), None):
        assert toneuv17_decode(toneuv17_encode(t)) == t
    assert toneuv17_decode(0xFFFF) is None


def test_radio_image_save_sanitises_model_name(tmp_path):
    from walkie_programmer.core.driver import RadioImage
    img = RadioImage("M-13 Pro (UV-5RM Plus / 5RM)", b"\x01\x02")
    path = img.save(tmp_path)
    assert path.parent == tmp_path and path.name.startswith("M-13_Pro_UV-5RM_Plus_5RM_") and path.read_bytes() == b"\x01\x02"
    assert RadioImage.load(path).model == "M-13 Pro (UV-5RM Plus / 5RM)"


def test_radio_image_save_sanitises_a_given_stem(tmp_path):
    # a ':' in a Windows file name would put the data in an alternate data stream of an empty file "CHIRP"
    from walkie_programmer.core.driver import RadioImage
    img = RadioImage("CHIRP: Baofeng UV-5R", b"\x01\x02\x03")
    path = img.save(tmp_path, "CHIRP:_before-write_x")
    assert ":" not in path.name and path.name == "CHIRP_before-write_x.bin"
    assert path.is_file() and path.stat().st_size == 3 and path.with_suffix(".json").is_file()
    assert sorted(p.name for p in tmp_path.iterdir()) == ["CHIRP_before-write_x.bin", "CHIRP_before-write_x.json"]
    assert RadioImage.load(path).model == "CHIRP: Baofeng UV-5R"
    kept = img.save(tmp_path, "20261126-090000-before-write-2")   # the history's stems are already plain
    assert kept.name == "20261126-090000-before-write-2.bin"


def test_log_tag_with_a_colon_makes_a_plain_file_name(tmp_path):
    link = FakeLink([])
    path = link.start_log(tmp_path, "write-CHIRP:")
    link.log("x")
    link.close()
    assert ":" not in path.name and path.name.startswith("serial-write-CHIRP-") and path.is_file()
    assert path.stat().st_size > 0 and [p.name for p in tmp_path.iterdir()] == [path.name]


# --- link ------------------------------------------------------------------

def test_fakelink_replays_and_logs():
    link = FakeLink([(b"\x02", b"\x06"), (None, b"ab")])
    assert link.xfer(b"\x02", 1) == b"\x06"
    assert link.xfer(b"zzz", 2) == b"ab"
    assert link.frames == [("W", b"\x02"), ("R", b"\x06"), ("W", b"zzz"), ("R", b"ab")]
    assert link.finished()


def test_fakelink_rejects_unexpected_frame():
    link = FakeLink([(b"\x02", b"\x06")])
    with pytest.raises(LinkError):
        link.write(b"\x03")


def test_tone_parse_error_is_plain():
    with pytest.raises(ValueError, match="Tone must be like 67.0 or D023N"):
        Tone.parse("abc")
    with pytest.raises(ValueError, match="Tone must be like 67.0 or D023N"):
        Tone.parse("Dxyz")


def test_validate_band_error_is_plain():
    ch = Channel(number=3, rx_hz=500_000_000, tx_hz=500_000_000)
    with pytest.raises(ValueError, match=r"500\.00000 MHz is outside this radio's range 400–480 MHz"):
        ch.validate([(400_000_000, 480_000_000)])


def test_list_cables_filters_to_usb_serial():
    from collections import namedtuple
    from walkie_programmer.core import registry
    P = namedtuple("P", "device vid description")
    ports = [P("COM3", None, "Bluetooth link"), P("COM6", 0x1A86, "USB-SERIAL CH340"), P("COM9", 0x0403, "FTDI")]
    assert registry.list_cables(ports) == [("COM6", "COM6 (CH340)"), ("COM9", "COM9 (FTDI)")]


def test_registry_detect_uses_find_radio(monkeypatch):
    from walkie_programmer.core import detect as detect_mod, registry
    from walkie_programmer.drivers.baofeng_888sd import Baofeng888SD
    seen = {}

    def fake_find(factory, *args, **kw):
        seen["factory"], seen["kw"] = factory, kw
        return detect_mod.Found(Baofeng888SD, "x", "desc", [], "m", "f")
    monkeypatch.setattr(detect_mod, "find_radio", fake_find)
    assert registry.detect("COM99") == (Baofeng888SD, "desc")
    assert callable(seen["factory"]) and seen["kw"]["include_probe"] is True
    registry.detect("COM99", include_chirp=False)
    assert seen["kw"]["include_probe"] is False


class _QuietLink:
    """Stands in for SerialLink in the Windows search: no port is opened."""

    def __new__(cls, port, baud, timeout=0.6):
        from walkie_programmer.core.link import FakeLink
        return FakeLink([(None, None)])


@pytest.mark.parametrize("installed", [True, False])
def test_windows_search_probes_only_with_chirp_and_keeps_one_log(monkeypatch, tmp_path, installed):
    pytest.importorskip("tkinter")
    from walkie_programmer.ui import app as app_mod
    seen = {}

    def fake_find(factory, progress, *args, **kw):
        seen["kw"] = kw
        seen["links"] = [factory(9600), factory(115200), factory(9600)]
        seen["files"] = {id(link._logfile) for link in seen["links"]}
        for link in seen["links"]:
            link.write(b"x")
            link.close()
        return None
    monkeypatch.setattr(app_mod, "find_radio", fake_find)
    monkeypatch.setattr(app_mod, "SerialLink", _QuietLink)
    monkeypatch.setattr(app_mod, "LOGS", tmp_path)
    monkeypatch.setattr(app_mod, "chirp_installed", lambda: installed)
    assert app_mod.App.search("COM99", lambda *a: None) is None
    assert seen["kw"]["include_probe"] is installed
    logs = list(tmp_path.glob("serial-detect-*.log"))
    assert len(logs) == 1 and len(seen["files"]) == 1                 # one log for the whole search
    assert logs[0].read_text(encoding="utf-8").count(" W ") == 3     # every try's frames are in it


def test_registry_detect_without_a_single_driver_takes_the_first_candidate(monkeypatch):
    from walkie_programmer.core import detect as detect_mod, registry
    from walkie_programmer.drivers.baofeng_888sd import Baofeng888SD, BaofengW31D
    found = detect_mod.Found(None, "x", "desc", [BaofengW31D, Baofeng888SD], "m", "f")
    monkeypatch.setattr(detect_mod, "find_radio", lambda *a, **k: found)
    assert registry.detect("COM99") == (BaofengW31D, "desc")
    monkeypatch.setattr(detect_mod, "find_radio", lambda *a, **k: None)
    assert registry.detect("COM99") is None
