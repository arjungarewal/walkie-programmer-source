from pathlib import Path

import pytest

from walkie_programmer.core.channel import Channel, Tone
from walkie_programmer.core import messages
from walkie_programmer.core.driver import RadioError, RadioImage
from walkie_programmer.core.link import FakeLink
from walkie_programmer.drivers import baofeng_888sd as d888
from walkie_programmer.drivers import baofeng_uv17pro as duv

FIX = Path(__file__).parent / "fixtures"
IMG888 = RadioImage("BF-888SD", (FIX / "bf888sd_factory.bin").read_bytes())
CHIRP_IMG = FIX / "m13pro_chirp_5rm.img"


def identified(reply: bytes) -> list:
    """The BF-888SD identify exchange: the probe reply, then the password entry and handshake acknowledged."""
    return [(d888.PROBE, reply), (d888.PASSWORD_ENTRY, d888.ACK), (d888.AUTH_HANDSHAKE, d888.ACK), (d888.EXIT, None)]


# --- BF-888SD codec ---------------------------------------------------------

def test_888_decode_factory_image():
    drv = d888.Baofeng888SD(FakeLink([]))
    chans = drv.decode(IMG888)
    assert len(chans) == 16 and all(c is not None for c in chans)
    c1, c9, c11 = chans[0], chans[8], chans[10]
    assert c1.rx_hz == 430_125_000 and c1.simplex
    assert c1.rx_tone == Tone.ctcss(67.0) and c1.tx_tone == Tone.ctcss(67.0)
    assert c1.power == "high" and not c1.narrow and c1.skip
    assert c1.extras["digital"] is False and c1.extras["bcl"] is False
    assert c9.rx_hz == 438_127_500
    assert c11.rx_hz == 432_725_000 and c11.extras["digital"] and c11.extras["key"] == 1
    assert c11.rx_tone is None and c11.tx_tone is None


def test_888_encode_round_trip_preserves_everything():
    drv = d888.Baofeng888SD(FakeLink([]))
    assert drv.encode(drv.decode(IMG888), IMG888).data == IMG888.data


def test_888_encode_foreign_channel_defaults():
    drv = d888.Baofeng888SD(FakeLink([]))
    ch = Channel(number=1, rx_hz=446_006_250, tx_tone=Tone.ctcss(88.5), power="low", narrow=True)
    raw = drv._encode_one(ch)
    assert raw[0:4] == bytes.fromhex("25066044")  # 44600625 x 10 Hz, BCD little-endian
    assert raw[8:10] == b"\xff\xff" and raw[10:12] == bytes.fromhex("8508")  # 88.5 Hz -> BCD 0885 LE
    assert raw[12] == d888.FLAG_NARROW | d888.FLAG_BCL_OFF  # low power, scan on, analog
    assert drv._decode_one(1, raw).tx_tone == Tone.ctcss(88.5)


def test_888_addresses():
    assert len(d888.READ_ADDRESSES) == 50 and len(d888.WRITE_ADDRESSES) == 48
    assert d888.READ_ADDRESSES[:2] == [0x0000, 0x0008]
    assert 0x0108 in d888.READ_ADDRESSES and 0x0110 not in d888.READ_ADDRESSES
    assert d888.READ_ADDRESSES[-1] == 0x03D8
    assert d888.password_for("CN59500") == b"Q041OTUwMA==" + b"\x00" * 4
    assert d888.password_for("") == b"\x00" * 16


# --- BF-888SD protocol against recorded frames -----------------------------

def _session_script(dealer=b"Q041OTUwMA==\x00\x00\x00\x00"):
    return [
        (d888.PROBE, b"\x00\x01\x02\x18"),
        (d888.PASSWORD_ENTRY, d888.ACK), (d888.AUTH_HANDSHAKE, d888.ACK), (dealer, d888.ACK),
        (d888.PROBE, b"\x00\x01\x02\x18"),
        (d888.CLONE_ENTRY, d888.ACK), (b"\x02", d888.CLONE_IDENT), (d888.ACK, d888.ACK),
        (d888.CLONE_PROBE, d888.CLONE_PROBE_REPLY), (d888.ACK, d888.ACK),
    ]


def test_888_identify():
    link = FakeLink(identified(b"\x00\x01\x02\x18"))
    drv = d888.Baofeng888SD(link)
    assert drv.identify() == "BF-888SD (Baofeng GMSK family, region 0, firmware 0x0218, serial id 0x01)"
    assert drv.detected is d888.Baofeng888SD
    # the user's BF-V12D (serial id 0, firmware 0x0205) answers the same probe: named by its serial id
    link = FakeLink(identified(b"\x00\x00\x02\x05"))
    drv = d888.Baofeng888SD(link)
    assert drv.identify() == "BF-V12D (Baofeng GMSK family, region 0, firmware 0x0205, serial id 0x00)"
    assert drv.detected is d888.BaofengBFV12D and drv.detected.MODEL == "BF-V12D"
    # an id nobody has named yet: a generic family name that is not another model's
    link = FakeLink(identified(b"\x01\x07\x03\x01"))
    drv = d888.Baofeng888SD(link)
    assert drv.identify() == ("Baofeng GMSK-0x07: unknown model of the BF-888SD family, "
                              "region 1, firmware 0x0301, serial id 0x07")
    assert drv.detected.MODEL == "Baofeng GMSK-0x07" and drv.detected is d888.variant_for(7)
    # no answer at all (three probes with an E between them) -> not this family
    link = FakeLink([(d888.PROBE, None), (d888.EXIT, None), (d888.PROBE, None), (d888.EXIT, None),
                     (d888.PROBE, None), (d888.EXIT, None), (d888.EXIT, None)])
    assert d888.Baofeng888SD(link).identify() is None


def test_888_identify_refuses_four_stray_bytes():
    # seen on a phone: a UV-5R Mini that does not speak this protocol sent db 8a 85 ea to the second probe
    link = FakeLink([(d888.PROBE, None), (d888.EXIT, None), (d888.PROBE, b"\xdb\x8a\x85\xea"), (d888.EXIT, None)])
    drv = d888.Baofeng888SD(link)
    assert drv.identify() is None and getattr(drv, "detected", None) is None and link.finished()


def test_888_identify_confirms_the_handshake(monkeypatch):
    monkeypatch.setattr(d888.time, "sleep", lambda s: None)
    link = FakeLink([(d888.PROBE, b"\x00\x01\x02\x18"), (d888.PASSWORD_ENTRY, d888.ACK),
                     (d888.AUTH_HANDSHAKE, d888.ACK), (d888.EXIT, None)])
    drv = d888.Baofeng888SD(link)
    assert drv.identify() == "BF-888SD (Baofeng GMSK family, region 0, firmware 0x0218, serial id 0x01)"
    assert drv.detected is d888.Baofeng888SD and link.finished()


@pytest.mark.parametrize("script", [
    [(d888.PASSWORD_ENTRY, None)],                                   # password entry never acknowledged
    [(d888.PASSWORD_ENTRY, b"\x15")],                                # something other than an ACK
    [(d888.PASSWORD_ENTRY, d888.ACK), (d888.AUTH_HANDSHAKE, None)],  # the handshake times out
])
def test_888_identify_a_plausible_reply_without_the_handshake_is_not_found(monkeypatch, script):
    monkeypatch.setattr(d888.time, "sleep", lambda s: None)
    link = FakeLink([(d888.PROBE, b"\x00\x01\x02\x18")] + script + [(d888.EXIT, None)])
    drv = d888.Baofeng888SD(link)
    assert drv.identify() is None and getattr(drv, "detected", None) is None and link.finished()


def test_888_identify_clears_stale_input_before_each_probe(monkeypatch):
    monkeypatch.setattr(d888.time, "sleep", lambda s: None)

    class Counting(FakeLink):
        def __init__(self, script):
            super().__init__(script)
            self.resets, self.probes = 0, 0

        def reset_input(self):
            self.resets += 1

        def write(self, data):
            if data == d888.PROBE:
                self.probes += 1
                assert self.resets == self.probes   # cleared just before this probe
            super().write(data)

    link = Counting([(d888.PROBE, None), (d888.EXIT, None), (d888.PROBE, None), (d888.EXIT, None)]
                    + identified(b"\x00\x01\x02\x18"))
    assert d888.Baofeng888SD(link).identify().startswith("BF-888SD") and link.probes == 3 and link.resets == 3


def test_888_read_places_blocks():
    script = _session_script()
    for addr in d888.READ_ADDRESSES:
        payload = IMG888.data[addr:addr + 8]
        script.append((b"R" + addr.to_bytes(2, "big") + b"\x08", b"\x08" + addr.to_bytes(2, "big")[::-1] + b"R" + payload))
        script.append((d888.ACK, d888.ACK))
    script.append((d888.EXIT, None))
    link = FakeLink(script)
    calls = []
    img = d888.Baofeng888SD(link).read(lambda i, total, msg: calls.append((i, total, msg)))
    assert img.data == IMG888.data
    assert img.meta == {"fw_region": 0, "serial_id": 1, "fw_version": "0x0218", "dealer": "CN59500"}
    assert link.finished()
    total = calls[-1][1]
    assert all("0x" not in msg for _, _, msg in calls)
    assert calls[-1][2] == messages.reading_block(total, total)


def test_888_password_fallback_on_reject():
    script = [
        (d888.PROBE, b"\x00\x01\x02\x18"),
        (d888.PASSWORD_ENTRY, d888.ACK), (d888.AUTH_HANDSHAKE, d888.ACK),
        (d888.password_for("CN59500"), d888.REJECT), (d888.EXIT, None), (d888.PROBE, b"\x00\x01\x02\x18"),
        (d888.PASSWORD_ENTRY, d888.ACK), (d888.AUTH_HANDSHAKE, d888.ACK),
        (d888.password_for("POFUNG"), d888.ACK),
    ]
    drv = d888.Baofeng888SD(FakeLink(script))
    drv._probe()
    assert drv._unlock(None) == "POFUNG"


def test_888_write_sequence():
    script = _session_script()
    script += [(d888.EXIT, b"F"), (d888.CLONE_ENTRY, d888.ACK), (b"\x02", d888.CLONE_IDENT), (d888.ACK, d888.ACK)]
    for addr in d888.WRITE_ADDRESSES:
        script.append((b"W" + addr.to_bytes(2, "big") + b"\x08" + IMG888.data[addr:addr + 8], d888.ACK))
    script.append((d888.EXIT, None))
    link = FakeLink(script)
    img = RadioImage("BF-888SD", IMG888.data, {"dealer": "CN59500"})
    d888.Baofeng888SD(link).write(img)
    assert link.finished()
    writes = [f for d, f in link.frames if d == "W" and f[:1] == b"W"]
    assert len(writes) == 48 and not any(f[1:3] in (b"\x03\x30", b"\x03\x38") for f in writes)


# --- M-13 Pro ---------------------------------------------------------------

def test_uv17_crypt_matches_trace():
    # first bytes of block 0x0000 from CHIRP's trace vs CHIRP's decoded image
    assert duv.crypt(bytes.fromhex("006a4923006a5523")) == bytes.fromhex("0025491400255514")
    data = bytes(range(256))
    assert duv.crypt(duv.crypt(data)) == data


def test_uv17_block_plan():
    plan = duv.BLOCK_PLAN
    assert len(plan) == 526 and plan[0] == (0x0000, 0) and plan[1] == (0x0040, 0x40)
    assert plan[-1][0] == 0xD000 and plan[-1][1] + 0x40 == duv.MMAP_SIZE == 0x8380
    assert (0x9000, 0x8040) in plan and (0xA000, 0x8080) in plan


@pytest.mark.skipif(not CHIRP_IMG.exists(), reason="CHIRP image fixture missing")
def test_uv17_decode_chirp_image_and_round_trip():
    raw = CHIRP_IMG.read_bytes()[:duv.MMAP_SIZE]
    img = RadioImage("M-13 Pro", raw)
    drv = duv.BaofengM13Pro(FakeLink([]))
    chans = drv.decode(img)
    used = [c for c in chans if c is not None]
    assert len(chans) == 1000 and len(used) == 22
    c1 = chans[0]
    assert c1.rx_hz == 144_925_000 and c1.tx_hz == 145_525_000 and c1.name == ""
    assert c1.power == "high" and not c1.narrow and not c1.skip
    assert drv.encode(chans, img).data == raw


def test_uv17_encode_new_channel():
    drv = duv.BaofengM13Pro(FakeLink([]))
    ch = Channel(number=23, rx_hz=430_125_000, name="888SD-01", rx_tone=Tone.ctcss(67.0),
                 tx_tone=Tone.ctcss(67.0), power="high", skip=True)
    raw = drv._encode_one(ch)
    assert raw[0:8] == bytes.fromhex("0025014300250143")
    assert int.from_bytes(raw[8:10], "little") == 670 and int.from_bytes(raw[10:12], "little") == 670
    assert raw[14] == 0 and raw[15] == 0x02  # high power; skip -> scan bit clear
    assert raw[20:32] == b"888SD-01\xff\xff\xff\xff"
    back = drv._decode_one(23, raw)
    assert back.name == "888SD-01" and back.skip and back.rx_tone == Tone.ctcss(67.0)


def test_uv17_read_protocol():
    script = [(duv.IDENT_MAGIC, duv.ACK), (b"\x46", bytes(16)), (b"\x4d", b"UV13S   +L00000"),
              (duv.POST_IDENT[2][0], duv.ACK)]
    plain = bytes(range(64))
    for addr, off in duv.BLOCK_PLAN:
        frame = b"R" + addr.to_bytes(2, "big") + b"\x40"
        script.append((frame, frame + duv.crypt(plain)))
    link = FakeLink(script)
    img = duv.BaofengM13Pro(link).read()
    assert link.finished() and len(img.data) == duv.MMAP_SIZE and img.data[:64] == plain
    assert img.meta["radio_model_string"] == "UV13S   +L00000"


def test_888_variants_resolve_by_name_and_refuse_the_wrong_radio():
    from walkie_programmer.core import registry
    assert [c.MODEL for c in registry.detecting_drivers()] == ["BF-888SD", "M-13 Pro (UV-5RM Plus / 5RM)"]
    assert registry.get_driver("BF-V12D") is d888.BaofengBFV12D
    assert registry.get_driver("w31d") is d888.BaofengW31D
    assert registry.get_driver("Baofeng GMSK-0x07") is d888.variant_for(0x07)
    assert d888.variant_for(0x0a) is d888.BaofengBFV12D       # CHIRP's id for the same model
    # reading a BF-V12D under the BF-888SD name is refused before the password step, like CHIRP does
    link = FakeLink([(d888.PROBE, b"\x00\x00\x02\x05"), (d888.EXIT, None)])
    with pytest.raises(RadioError, match="identifies as BF-V12D .*not BF-888SD"):
        d888.Baofeng888SD(link).read()
    assert link.finished()
    # and the variant class reads it (same protocol, same layout)
    script = [(d888.PROBE, b"\x00\x00\x02\x05"), (d888.PASSWORD_ENTRY, d888.ACK), (d888.AUTH_HANDSHAKE, d888.ACK),
              (d888.password_for("CN59500"), d888.ACK), (d888.PROBE, b"\x00\x00\x02\x05"),
              (d888.CLONE_ENTRY, d888.ACK), (b"\x02", d888.CLONE_IDENT), (d888.ACK, d888.ACK),
              (d888.CLONE_PROBE, d888.CLONE_PROBE_REPLY), (d888.ACK, d888.ACK)]
    for addr in d888.READ_ADDRESSES:
        payload = IMG888.data[addr:addr + 8]
        script.append((b"R" + addr.to_bytes(2, "big") + b"\x08", b"\x08" + addr.to_bytes(2, "big")[::-1] + b"R" + payload))
        script.append((d888.ACK, d888.ACK))
    script.append((d888.EXIT, None))
    img = d888.BaofengBFV12D(FakeLink(script)).read()
    assert img.model == "BF-V12D" and img.data == IMG888.data and img.meta["serial_id"] == 0
