import json
from pathlib import Path
from walkie_programmer import cli
from walkie_programmer.core import plans
from walkie_programmer.core.driver import RadioImage
from walkie_programmer.core.link import FakeLink
from walkie_programmer.drivers.baofeng_888sd import Baofeng888SD

FIX = Path(__file__).parent / "fixtures"

def test_plan_list_and_show(capsys):
    assert cli.main(["plan", "list"]) in (0, None)
    out = capsys.readouterr().out
    assert "group-default" in out and "featured" in out and "built-in" in out
    cli.main(["plan", "show", "group-default"])
    out = capsys.readouterr().out
    assert "Vertel-1" in out and "446.00000" in out and "82.5" in out

def test_plan_load_onto_888sd_image(tmp_path, capsys):
    out = tmp_path / "out.bin"
    cli.main(["plan", "load", "--plan", "group-default", "--model", "BF-888SD",
              "--image", str(FIX / "bf888sd_factory.bin"), "--out", str(out)])
    text = capsys.readouterr().out
    assert text.startswith("plan: Group plan (group-default, version 2, 2026-11-27, built-in)\n")
    assert "names are not shown on BF-888SD" in text
    assert f"not carried: slot 17: {messages.plan_beyond_capacity(16)}" in text   # Vertel-1 needs a 17th channel
    chans = Baofeng888SD(FakeLink([])).decode(RadioImage("BF-888SD", out.read_bytes()))
    assert chans[1].rx_hz == 446_018_750 and chans[1].tx_tone.label() == "D047N" and chans[1].rx_tone is None
    assert chans[15].rx_hz == 446_193_750 and chans[15].tx_tone.label() == "D172N"

def test_plan_from_image_then_load_round_trip(tmp_path):
    plan_file = tmp_path / "f.walkieplan"
    cli.main(["plan", "from-image", "--model", "BF-888SD", "--image", str(FIX / "bf888sd_factory.bin"),
              "--name", "Factory", "--out", str(plan_file)])
    p = plans.load(plan_file)
    assert len(p.channels) == 16 and p.channels[10].digital
    out = tmp_path / "back.bin"
    cli.main(["plan", "load", "--plan", str(plan_file), "--model", "BF-888SD",
              "--image", str(FIX / "bf888sd_factory.bin"), "--out", str(out)])
    drv = Baofeng888SD(FakeLink([]))
    key = lambda c: (c.rx_hz, c.tx_hz, c.rx_tone, c.tx_tone, c.power, c.narrow, c.skip, c.tx_inhibit,
                     bool(c.extras.get("digital")), c.extras.get("key", 0))
    back = drv.decode(RadioImage("BF-888SD", out.read_bytes()))
    orig = drv.decode(RadioImage("BF-888SD", (FIX / "bf888sd_factory.bin").read_bytes()))
    assert [key(c) for c in back] == [key(c) for c in orig]


from walkie_programmer.core import messages
from walkie_programmer.core.registry import get_driver

M13 = "M-13 Pro (UV-5RM Plus / 5RM)"
M13_IMG = FIX / "m13pro_chirp_5rm.img"
F888 = FIX / "bf888sd_factory.bin"


def _factory_plan(tmp_path):
    f = tmp_path / "factory.walkieplan"
    cli.main(["plan", "from-image", "--model", "BF-888SD", "--image", str(F888), "--name", "Factory",
              "--out", str(f)])
    return f


def _decode(model, path):
    cls = get_driver(model)
    return cls(None).decode(cli.load_image(str(path), cls.MODEL))


def test_digital_slot_not_carried_on_m13(tmp_path, capsys):
    f = _factory_plan(tmp_path)
    capsys.readouterr()
    out = tmp_path / "m13.bin"
    rc = cli.main(["plan", "load", "--plan", str(f), "--model", M13, "--image", str(M13_IMG), "--out", str(out)])
    text = capsys.readouterr().out
    assert rc in (0, None)
    assert "not carried: slot 11: " + messages.plan_digital_unsupported() in text
    chans = _decode(M13, out)
    assert chans[0].rx_hz == plans.load(f).channels[0].rx_hz


def test_nothing_landed_returns_1_and_writes_nothing(tmp_path, capsys):
    out = tmp_path / "out.bin"
    rc = cli.main(["plan", "load", "--plan", "group-default", "--model", "BF-888SD", "--image", str(F888),
                   "--start", "999", "--out", str(out)])
    cap = capsys.readouterr()
    assert rc == 1 and "not carried" in cap.out and "nothing landed" in cap.err
    assert not out.exists()


def test_start_places_slot_one_on_channel_three(tmp_path):
    out = tmp_path / "out.bin"
    cli.main(["plan", "load", "--plan", "group-default", "--model", "BF-888SD", "--image", str(F888),
              "--start", "3", "--out", str(out)])
    assert _decode("BF-888SD", out)[2].rx_hz == plans.PlanStore(tmp_path).get("group-default").channels[0].rx_hz


def test_clear_rest(tmp_path, capsys):
    before = _decode(M13, M13_IMG)
    stale = sum(1 for c in before[17:] if c is not None)   # the group plan lands 17 slots on this radio
    assert stale > 0
    out = tmp_path / "out.bin"
    cli.main(["plan", "load", "--plan", "group-default", "--model", M13, "--image", str(M13_IMG),
              "--clear-rest", "--out", str(out)])
    text = capsys.readouterr().out
    assert f"cleared {stale} channels after the plan" in text
    after = _decode(M13, out)
    assert all(c is None for c in after[17:])
    plan = plans.PlanStore(tmp_path).get("group-default")
    assert [c.rx_hz for c in after[:17]] == [c.rx_hz for c in sorted(plan.channels, key=lambda c: c.slot)]


def test_from_image_refuses_what_loads_would_refuse(tmp_path, capsys):
    out = tmp_path / "f.walkieplan"
    rc = cli.main(["plan", "from-image", "--model", "BF-888SD", "--image", str(F888), "--name", "x" * 61,
                   "--out", str(out)])
    assert rc == 1 and messages.plan_invalid("name is too long") in capsys.readouterr().err
    assert not out.exists()


def test_unknown_plan_and_bad_inputs_fail_cleanly(tmp_path, capsys):
    assert cli.main(["plan", "show", "no-such-plan"]) == 1
    assert messages.plan_unknown() in capsys.readouterr().err
    assert cli.main(["plan", "load", "--plan", "group-default", "--model", "BF-888SD",
                     "--image", str(tmp_path / "missing.bin"), "--out", str(tmp_path / "o.bin")]) == 1
    assert cli.main(["plan", "load", "--plan", "group-default", "--model", "BF-888SD", "--image", str(F888),
                     "--out", str(tmp_path / "nodir" / "o.bin")]) == 1
    assert "Traceback" not in capsys.readouterr().err


def test_plan_from_image_version_of(tmp_path):
    f = tmp_path / "f.walkieplan"
    cli.main(["plan", "from-image", "--model", "BF-888SD", "--image", str(F888), "--version-of", "group-default", "--out", str(f)])
    p = plans.load(f)
    assert (p.id, p.revision, p.name) == ("group-default", 3, "Group plan")
    cli.main(["plan", "from-image", "--model", "BF-888SD", "--image", str(F888), "--version-of", str(f), "--out", str(f)])
    assert plans.load(f).revision == 4


def test_transmit_outside_the_bands_is_not_carried(tmp_path, capsys):
    plan = plans.Plan(id="split", name="Split", updated="2026-11-28", channels=[
        plans.PlanChannel(slot=1, rx_hz=446_006_250, tx_hz=146_000_000), plans.PlanChannel(slot=2, rx_hz=446_018_750)])
    f = tmp_path / "split.walkieplan"
    f.write_text(plans.dumps(plan), encoding="utf-8")
    out = tmp_path / "out.bin"
    rc = cli.main(["plan", "load", "--plan", str(f), "--model", "BF-888SD", "--image", str(F888), "--out", str(out)])
    text = capsys.readouterr().out
    assert rc in (0, None) and "not carried: slot 1: " + messages.plan_out_of_band("146.00000") in text
    chans = _decode("BF-888SD", out)
    before = _decode("BF-888SD", F888)
    assert chans[0] == before[0] and chans[1].rx_hz == 446_018_750
