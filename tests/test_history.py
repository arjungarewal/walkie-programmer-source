"""Per-radio backup history: dedupe, compare hint, unassigned staging."""
import json
from pathlib import Path

from walkie_programmer.core import messages
from walkie_programmer.core import registry as drivers
from walkie_programmer.core.driver import RadioImage
from walkie_programmer.core.history import History, sha256
from walkie_programmer.core.link import FakeLink

FACTORY = (Path(__file__).parent / "fixtures" / "bf888sd_factory.bin").read_bytes()


def img() -> RadioImage:
    return RadioImage("BF-888SD", FACTORY)


def test_read_dedupes_but_before_write_always_saves(tmp_path):
    h = History(tmp_path)
    e1 = h.add("abcd1234", img(), "read", "Arjun's BF-888SD")
    assert e1 and e1.path.parent == tmp_path / "abcd1234" and e1.kind == "read"
    assert h.add("abcd1234", img(), "read", "x") is None
    e3 = h.add("abcd1234", img(), "before-write", "x")
    assert e3 and e3.same_as == e1.time and [e.kind for e in h.entries("abcd1234")] == ["before-write", "read"]
    assert json.loads(e1.path.with_suffix(".json").read_text())["radio_name"] == "Arjun's BF-888SD"
    assert e1.sha == sha256(FACTORY) and e1.size == len(FACTORY)


def test_same_second_entries_do_not_overwrite(tmp_path):
    h = History(tmp_path)
    a = h.add("r1", img(), "before-write", "r1")
    b = h.add("r1", img(), "before-write", "r1")
    assert a.path != b.path and a.path.exists() and b.path.exists() and len(h.entries("r1")) == 2


def test_compare_counts_differing_channels(tmp_path):
    h = History(tmp_path)
    h.add("r1", img(), "read", "r1")
    assert h.compare(img(), "r1") == 0
    drv = drivers.get_driver("BF-888SD")
    chans = drv(FakeLink([])).decode(img())
    chans[0] = None
    chans[1] = None
    changed = drv(FakeLink([])).encode(chans, img())
    assert h.compare(changed, "r1") == 2 and h.compare(changed, "nobody") is None


def test_identical_radios_both_say_same(tmp_path):
    h = History(tmp_path)
    for rid in ("r1", "r2"):
        h.add(rid, img(), "read", rid)
    assert h.compare(img(), "r1") == 0 == h.compare(img(), "r2")


def test_vanished_file_is_skipped(tmp_path):
    h = History(tmp_path)
    e = h.add("r1", img(), "read", "r1")
    e.path.unlink()
    assert h.entries("r1") == [] and h.latest("r1") is None


def test_load_and_delete(tmp_path):
    h = History(tmp_path)
    e = h.add("r1", img(), "read", "r1")
    assert h.load(e).data == FACTORY
    h.delete(e)
    h.delete(e)  # already gone is not an error
    assert h.entries("r1") == [] and not e.path.with_suffix(".json").exists()


def test_stage_and_adopt(tmp_path):
    h = History(tmp_path)
    p = h.stage(img())
    assert p.parent == tmp_path / "unassigned" and len(h.unassigned()) == 1
    e = h.adopt(p, "r9")
    assert e.path.parent == tmp_path / "r9" and h.unassigned() == [] and not p.exists()
    assert e.kind == "read" and h.latest("r9").sha == e.sha
    side = json.loads(e.path.with_suffix(".json").read_text())
    assert side["kind"] == "read" and side["radio_name"] == ""
    e2 = h.adopt(h.stage(img()), "r9", radio_name="Kitchen")
    assert json.loads(e2.path.with_suffix(".json").read_text())["radio_name"] == "Kitchen"
    assert not list((tmp_path / "unassigned").iterdir())


def test_hint_messages():
    assert messages.hint_same() == "same channels as this read"
    assert messages.hint_differ(1) == "1 channel differ from this read"
    assert messages.hint_differ(3) == "3 channels differ from this read"
    assert messages.hint_no_backup() == "no backup yet"
