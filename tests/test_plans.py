import json, pytest
from datetime import date
from pathlib import Path
from walkie_programmer import cli
from walkie_programmer.core import plans, messages
from walkie_programmer.core.channel import Channel, Tone
from walkie_programmer.core.driver import RadioImage
from walkie_programmer.core.link import FakeLink
from walkie_programmer.drivers.baofeng_888sd import Baofeng888SD
from walkie_programmer.drivers.baofeng_uv17pro import BaofengM13Pro
from walkie_programmer.core.registry import get_driver

FIX = Path(__file__).parent / "fixtures"

GOOD = {"format": "walkie-plan", "version": 1, "id": "t", "name": "T", "updated": "2026-11-27",
        "channels": [{"slot": 1, "name": "Com-1", "rx_hz": 446006250, "tx_hz": None, "rx_tone": None,
                      "tx_tone": "D047N", "power": "low", "narrow": True, "skip": False, "note": ""}]}

def test_loads_good_plan():
    p = plans.loads(json.dumps(GOOD))
    assert p.id == "t" and p.name == "T" and p.featured is False and p.builtin is False
    c = p.channels[0]
    assert (c.slot, c.rx_hz, c.tx_hz, c.rx_tone, c.tx_tone, c.power, c.narrow, c.digital, c.key) == \
           (1, 446006250, None, None, Tone.dcs(47), "low", True, False, 0)
    ch = c.to_channel(5)
    assert ch.number == 5 and ch.tx_hz == 446006250 and ch.extras == {}

def test_dumps_round_trip():
    p = plans.loads(json.dumps(GOOD))
    assert plans.loads(plans.dumps(p)) == p

@pytest.mark.parametrize("patch, problem", [
    ({"format": "other"}, "not a plan file"),
    ({"version": 2}, "needs a newer app (version 2)"),
    ({"channels": [dict(GOOD["channels"][0]), dict(GOOD["channels"][0])]}, "slot 1 is used twice"),
    ({"channels": [dict(GOOD["channels"][0], slot=0)]}, "slot 0 is outside 1..1000"),
    ({"channels": [dict(GOOD["channels"][0], rx_hz="446.00625")]}, "slot 1: rx_hz must be a whole number of Hz"),
    ({"channels": [dict(GOOD["channels"][0], rx_hz=446.00625)]}, "slot 1: rx_hz must be a whole number of Hz"),
    ({"channels": [dict(GOOD["channels"][0], tx_tone="D999X")]}, "slot 1: tx_tone 'D999X' is not a tone"),
    ({"channels": [dict(GOOD["channels"][0], power="max")]}, "slot 1: power must be high, medium or low"),
    ({"id": "Bad Id!"}, "id must be letters, digits and dashes"),
    ({"name": ""}, "name is missing"),
    ({"updated": "yesterday"}, "updated must be a date like 2026-11-27"),
])
def test_loads_refuses(patch, problem):
    doc = {**GOOD, **patch}
    with pytest.raises(ValueError) as e:
        plans.loads(json.dumps(doc))
    assert str(e.value) == messages.plan_invalid(problem)

def test_loads_refuses_non_integer_frequency():
    doc = {**GOOD, "channels": [dict(GOOD["channels"][0], rx_hz=True)]}
    with pytest.raises(ValueError):
        plans.loads(json.dumps(doc))

def test_load_refuses_big_file(tmp_path):
    p = tmp_path / "big.walkieplan"
    p.write_bytes(b"{" + b" " * plans.MAX_PLAN_BYTES + b"}")
    with pytest.raises(ValueError) as e:
        plans.load(p)
    assert str(e.value) == messages.plan_invalid("file is too big")

def test_digital_channel_to_channel():
    doc = {**GOOD, "channels": [dict(GOOD["channels"][0], digital=True, key=3, tx_tone=None)]}
    ch = plans.loads(json.dumps(doc)).channels[0].to_channel(1)
    assert ch.extras == {"digital": True, "key": 3} and ch.rx_tone is None and ch.tx_tone is None

def test_loads_refuses_deeply_nested_json():
    with pytest.raises(ValueError) as e:
        plans.loads("[" * 900000)
    assert str(e.value) == messages.plan_invalid("not a plan file")

def test_load_accepts_utf8_bom(tmp_path):
    p = tmp_path / "bom.walkieplan"
    p.write_bytes("\ufeff".encode("utf-8") + json.dumps(GOOD).encode("utf-8"))
    assert plans.load(p).id == "t"

def plan_of(n, over=None):
    chans = [{"slot": i, "name": f"Com-{i}", "rx_hz": 446_006_250 + (i - 1) * 12_500, "tx_hz": None,
              "rx_tone": None, "tx_tone": None, "power": "low", "narrow": True, "skip": False, "note": ""}
             for i in range(1, n + 1)]
    for c in chans:
        c.update((over or {}).get(c["slot"], {}))
    return plans.loads(json.dumps({**GOOD, "channels": chans}))

def test_fit_lands_on_888sd_without_names():
    f = plans.fit(plan_of(16), Baofeng888SD)
    assert [c.number for c in f.channels] == list(range(1, 17)) and all(c.name == "" for c in f.channels)
    assert f.dropped == [] and f.notes == ["names are not shown on BF-888SD"]

def test_fit_drops_beyond_capacity():
    f = plans.fit(plan_of(20), Baofeng888SD)
    assert len(f.channels) == 16
    assert f.dropped == [(s, messages.plan_beyond_capacity(16)) for s in (17, 18, 19, 20)]

def test_fit_leaves_out_of_band_slot_untouched():
    f = plans.fit(plan_of(3, {2: {"rx_hz": 145_000_000}}), Baofeng888SD)
    assert [c.number for c in f.channels] == [1, 3]
    assert f.dropped == [(2, messages.plan_out_of_band("145.00000"))]

def test_fit_keeps_names_and_start_on_m13pro():
    f = plans.fit(plan_of(2), BaofengM13Pro, start=11)
    assert [(c.number, c.name) for c in f.channels] == [(11, "Com-1"), (12, "Com-2")] and f.notes == []

def test_fit_tx_tone_only():
    f = plans.fit(plan_of(1, {1: {"tx_tone": "D047N"}}), Baofeng888SD)
    assert f.channels[0].rx_tone is None and f.channels[0].tx_tone == Tone.dcs(47)

def test_apply_touches_only_plan_slots_and_clear_rest():
    img = RadioImage("BF-888SD", (FIX / "bf888sd_factory.bin").read_bytes())
    existing = Baofeng888SD(FakeLink([])).decode(img)
    out, f, cleared = plans.apply(existing, plan_of(3), Baofeng888SD)
    assert out[0].rx_hz == 446_006_250 and out[3:] == existing[3:] and cleared == 0
    out2, _, cleared2 = plans.apply(existing, plan_of(3), Baofeng888SD, clear_rest=True)
    assert out2[3:] == [None] * 13 and cleared2 == 13

def test_apply_on_1000_channel_radio_leaves_tail():
    from walkie_programmer.formats import chirp_img
    data, _ = chirp_img.read(FIX / "m13pro_chirp_5rm.img")
    existing = BaofengM13Pro(FakeLink([])).decode(RadioImage("M-13 Pro (UV-5RM Plus / 5RM)", data))
    out, f, _ = plans.apply(existing, plan_of(16), BaofengM13Pro)
    assert len(out) == BaofengM13Pro.CHANNELS and out[16:] == existing[16:] and out[15].name == "Com-16"

def test_fit_digital_channel_dropped_on_radio_without_digital():
    f = plans.fit(plan_of(1, {1: {"digital": True, "key": 3}}), BaofengM13Pro)
    assert f.channels == [] and f.dropped == [(1, messages.plan_digital_unsupported())]

def test_fit_digital_channel_lands_with_key_on_digital_radio():
    f = plans.fit(plan_of(1, {1: {"digital": True, "key": 3}}), Baofeng888SD)
    c = f.channels[0]
    assert c.extras == {"digital": True, "key": 3} and c.rx_tone is None and c.tx_tone is None

def test_fit_rejects_start_below_one():
    with pytest.raises(ValueError, match="start must be 1 or more"):
        plans.fit(plan_of(1), Baofeng888SD, start=0)


def test_from_channels_round_trip_888sd():
    img = RadioImage("BF-888SD", (FIX / "bf888sd_factory.bin").read_bytes())
    drv = Baofeng888SD(FakeLink([]))
    existing = drv.decode(img)
    p = plans.from_channels(existing, "Factory", plan_id="factory", updated="2026-11-27")
    assert p.id == "factory" and len(p.channels) == 16
    assert p.channels[10].digital is True and p.channels[10].key == existing[10].extras["key"]
    out, f, _ = plans.apply([None] * 16, p, Baofeng888SD)
    assert f.dropped == []
    key = lambda c: (c.rx_hz, c.tx_hz, c.rx_tone, c.tx_tone, c.power, c.narrow, c.skip, c.tx_inhibit,
                     bool(c.extras.get("digital")), c.extras.get("key", 0))
    assert [key(c) for c in out] == [key(c) for c in existing]   # the family's other extras (hop, bcl) are not in a plan


def test_tx_inhibit_survives_from_channels_dumps_loads_to_channel():
    p = plans.from_channels([Channel(1, 446_000_000, tx_inhibit=True)], "RX only")
    assert p.channels[0].tx_inhibit is True
    back = plans.loads(plans.dumps(p))
    assert back.channels[0].tx_inhibit is True and back.channels[0].to_channel(1).tx_inhibit is True
    assert plans.loads(plans.dumps(plans.from_channels([Channel(1, 446_000_000)], "X"))).channels[0].tx_inhibit is False


def test_from_channels_defaults_id_and_date():
    p = plans.from_channels([Channel(1, 446_000_000)], "X")
    assert len(p.id) == 8 and p.updated == __import__("datetime").date.today().isoformat()


def test_digital_not_carried_on_m13pro():
    img = RadioImage("BF-888SD", (FIX / "bf888sd_factory.bin").read_bytes())
    p = plans.from_channels(Baofeng888SD(FakeLink([])).decode(img), "Factory")
    f = plans.fit(p, BaofengM13Pro)
    assert [s for s, _ in f.dropped] == [11, 12, 13, 14, 15, 16]
    assert all(r == messages.plan_digital_unsupported() for _, r in f.dropped)


def test_revision_defaults_to_one_and_round_trips():
    p = plans.loads(json.dumps(GOOD))
    assert p.revision == 1 and json.loads(plans.dumps(p))["revision"] == 1
    assert list(json.loads(plans.dumps(p))).index("revision") == list(json.loads(plans.dumps(p))).index("updated") + 1
    doc = dict(GOOD, revision=7)
    assert plans.loads(json.dumps(doc)).revision == 7


@pytest.mark.parametrize("bad", [0, 10000, -1, 1.5, "2", True, None])
def test_revision_must_be_a_whole_number(bad):
    doc = dict(GOOD, revision=bad)
    with pytest.raises(ValueError, match="revision must be a whole number from 1 to 9999"):
        plans.loads(json.dumps(doc))


def test_newer_orders_by_revision_then_date():
    a = plans.loads(json.dumps(GOOD))
    b = plans.loads(json.dumps(GOOD))
    assert not plans.newer(a, b)
    b.revision = 2
    b.updated = "2020-01-01"
    assert plans.newer(b, a) and not plans.newer(a, b)       # a higher revision wins over a later date
    b.revision = a.revision
    b.updated = "2999-01-01"
    assert plans.newer(b, a)


def test_next_version_reuses_the_id_and_counts_up():
    old = plans.loads(json.dumps(GOOD))
    old.revision, old.author, old.featured = 4, "Maintainer", True
    old.description = "Old description"
    chans = [c.to_channel(c.slot) for c in old.channels]
    new = plans.next_version(old, chans)
    assert (new.id, new.revision, new.name, new.description, new.author) == (old.id, 5, old.name, old.description, "Maintainer")
    assert new.featured is False and new.updated == date.today().isoformat()
    assert plans.next_version(old, chans, name="Other").name == "Other"


def test_matches_after_apply_survives_encode_and_decode():
    """Both native drivers: load the group plan, encode, decode: the radio matches; before the load it does not."""
    group = next(p for p in plans.builtin_plans() if p.id == "group-default")
    for model, path in (("BF-888SD", FIX / "bf888sd_factory.bin"), ("M-13 Pro (UV-5RM Plus / 5RM)", FIX / "m13pro_chirp_5rm.img")):
        cls = get_driver(model)
        drv = cls(FakeLink([]))
        image = cli.load_image(str(path), cls.MODEL)
        before = drv.decode(image)
        assert not plans.matches(before, group, cls)
        after, _, _ = plans.apply(before, group, cls)
        assert plans.matches(drv.decode(drv.encode(after, image)), group, cls)
        after[1].tx_tone = None                      # channel 2 loses its transmit tone
        assert not plans.matches(after, group, cls)


def test_fit_drops_a_transmit_frequency_outside_the_bands():
    plan = plan_of(3, {2: {"tx_hz": 146_000_000}})
    f = plans.fit(plan, Baofeng888SD)
    assert [c.number for c in f.channels] == [1, 3]
    assert f.dropped == [(2, messages.plan_out_of_band("146.00000"))]
    img = RadioImage("BF-888SD", (FIX / "bf888sd_factory.bin").read_bytes())
    drv = Baofeng888SD(FakeLink([]))
    existing = drv.decode(img)
    out, _, _ = plans.apply(existing, plan, Baofeng888SD)
    assert out[1] == existing[1]
    drv.encode(out, img)                                   # the driver takes what fit placed
    inhibited = plans.fit(plan_of(1, {1: {"tx_hz": 146_000_000, "tx_inhibit": True}}), Baofeng888SD)
    assert [c.number for c in inhibited.channels] == [1] and inhibited.dropped == []


def test_next_version_keeps_names_for_unchanged_slots():
    old = plan_of(3)
    chans = [c.to_channel(c.slot) for c in old.channels]
    for c in chans:
        c.name = ""
    chans[1].rx_hz += 12_500                               # slot 2 changed its receive frequency
    chans[2].name = "Radio-3"                              # slot 3 has a name of its own
    kept = plans.next_version(old, chans, keep_names=True)
    assert [c.name for c in kept.channels] == ["Com-1", "", "Radio-3"]
    assert [c.name for c in plans.next_version(old, chans).channels] == ["", "", "Radio-3"]


def test_loads_refuses_a_dcs_code_no_radio_has():
    for key in ("rx_tone", "tx_tone"):
        doc = {**GOOD, "channels": [dict(GOOD["channels"][0], **{key: "D777N"})]}
        with pytest.raises(ValueError) as e:
            plans.loads(json.dumps(doc))
        assert str(e.value) == messages.plan_invalid(f"slot 1: {key} 'D777N' is not a tone")
    ok = {**GOOD, "channels": [dict(GOOD["channels"][0], rx_tone="D754I", tx_tone="D023N")]}
    assert plans.loads(json.dumps(ok)).channels[0].rx_tone == Tone.dcs(754, True)
