from walkie_programmer.core.channel import Channel, Tone
from walkie_programmer.core.transfer import bulk_edit, move_channels


def chans():
    return [Channel(1, 430_000_000, skip=True), Channel(2, 431_000_000, skip=True, extras={"digital": True}),
            None, Channel(4, 433_000_000, power="low")]


def test_bulk_edit_only_touches_named_fields_and_channels():
    out = bulk_edit(chans(), [1, 2, 3, 4], skip=False, rx_tone=Tone.ctcss(67.0))
    assert [c.skip for c in out if c] == [False, False, False]
    assert out[0].rx_tone == Tone.ctcss(67.0) and out[1].rx_tone is None  # digital keeps no tone
    assert out[3].power == "low" and out[2] is None
    src = chans()
    bulk_edit(src, [1], power="medium")
    assert src[0].power == "high"  # input not mutated


def test_bulk_edit_rename():
    out = bulk_edit(chans(), [1, 4], name_prefix="X-")
    assert out[0].name == "X-01" and out[3].name == "X-04" and out[1].name == ""


def test_move_channels_shifts_and_clears_source():
    out, notes = move_channels(chans(), [1, 2], 10, 16)
    assert out[0] is None and out[1] is None
    assert out[9].number == 10 and out[9].rx_hz == 430_000_000 and out[10].number == 11
    assert out[3].number == 4 and notes == []


def test_move_channels_overwrite_and_overflow_notes():
    out, notes = move_channels(chans(), [1], 4, 16)
    assert out[3].rx_hz == 430_000_000 and notes == ["Channel 4 is replaced."]
    out, notes = move_channels(chans(), [4], 16, 16)
    assert out[15].rx_hz == 433_000_000 and out[3] is None
    out, notes = move_channels(chans(), [1, 4], 15, 16)
    assert out[14].rx_hz == 430_000_000
    assert notes == ["Channel 4 has nowhere to go (this radio has 16 channels) and is left out."]
    assert not any(bad in n for n in notes for bad in ("ch ", "->", ".."))
