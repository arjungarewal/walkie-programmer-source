from pathlib import Path

from walkie_programmer.core.channel import Channel, Tone
from walkie_programmer.core.driver import RadioImage
from walkie_programmer.core.link import FakeLink
from walkie_programmer.core.transfer import convert_channels, first_free_channel, merge
from walkie_programmer.drivers.baofeng_888sd import Baofeng888SD
from walkie_programmer.drivers.baofeng_uv17pro import BaofengM13Pro
from walkie_programmer.formats import chirp_csv, chirp_img, project

FIX = Path(__file__).parent / "fixtures"
IMG888 = RadioImage("BF-888SD", (FIX / "bf888sd_factory.bin").read_bytes())


def factory_channels():
    return Baofeng888SD(FakeLink([])).decode(IMG888)


def test_csv_header_and_round_trip():
    chans = [
        Channel(1, 430_125_000, rx_tone=Tone.ctcss(67.0), tx_tone=Tone.ctcss(67.0), skip=True, name="A"),
        Channel(2, 145_000_000, tx_hz=144_400_000, tx_tone=Tone.ctcss(88.5), power="low", narrow=True),
        Channel(3, 446_000_000, rx_tone=Tone.dcs(23, True), tx_tone=Tone.dcs(23, True)),
        Channel(4, 446_100_000, tx_tone=Tone.dcs(754), rx_tone=Tone.ctcss(100.0)),
        Channel(5, 446_200_000, tx_inhibit=True),
        None,
    ]
    text = chirp_csv.dumps(chans)
    assert text.splitlines()[0] == ",".join(chirp_csv.HEADER)
    back = chirp_csv.loads(text)
    assert len(back) == 5
    for a, b in zip([c for c in chans if c], back):
        assert (a.number, a.rx_hz, a.tx_hz, a.rx_tone, a.tx_tone, a.narrow, a.skip, a.tx_inhibit, a.power) == \
               (b.number, b.rx_hz, b.tx_hz, b.rx_tone, b.tx_tone, b.narrow, b.skip, b.tx_inhibit, b.power)
    row = text.splitlines()[1].split(",")
    assert row[2] == "430.125000" and row[5] == "TSQL" and row[7] == "67.0" and row[14] == "S"


def test_chirp_img_round_trip(tmp_path):
    p = tmp_path / "x.img"
    chirp_img.write(p, b"\x01\x02", "BF5RM", "Baofeng", "5RM")
    data, meta = chirp_img.read(p)
    assert data == b"\x01\x02" and meta["rclass"] == "BF5RM" and meta["model"] == "5RM"
    real = FIX / "m13pro_chirp_5rm.img"
    if real.exists():
        data, meta = chirp_img.read(real)
        assert len(data) == 0x8380 and meta["rclass"] == "BF5RM"


def test_project_round_trip(tmp_path):
    chans = factory_channels()
    p = tmp_path / "p.json"
    project.save(p, [{"model": "BF-888SD", "channels": chans, "image": IMG888}])
    back = project.load(p)
    assert back[0]["model"] == "BF-888SD" and back[0]["image"].data == IMG888.data
    assert back[0]["channels"] == chans


def test_convert_888_to_m13pro():
    chans = factory_channels()
    out, notes = convert_channels(chans, BaofengM13Pro, start_number=23, name_prefix="888SD-")
    assert len(out) == 16 and out[0].number == 23 and out[-1].number == 38
    assert out[0].name == "888SD-01" and out[0].rx_tone == Tone.ctcss(67.0) and out[0].extras == {}
    assert out[10].rx_tone is None and out[10].rx_hz == 432_725_000
    assert len(notes) == 6 and all("GMSK" in n for n in notes)


def test_convert_drops_out_of_band_and_overflow():
    chans = [Channel(1, 900_000_000), Channel(2, 446_000_000)]
    out, notes = convert_channels(chans, Baofeng888SD, start_number=16)
    assert [c.number for c in out] == [16] and len(notes) == 1 and "outside" in notes[0]
    out, notes = convert_channels([Channel(1, 446_000_000), Channel(2, 446_100_000)], Baofeng888SD, 16)
    assert len(out) == 1 and "only has 16" in notes[0]


def test_merge_and_first_free():
    existing = [Channel(1, 446_000_000), None, Channel(3, 446_100_000)]
    assert first_free_channel(existing) == 2
    merged = merge(existing, [Channel(2, 1_000_000), Channel(4, 2_000_000)], 4)
    assert [c.number if c else None for c in merged] == [1, 2, 3, 4]
