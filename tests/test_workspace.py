"""Per-radio working copies: edits persist, fall back to the latest backup."""
from pathlib import Path

import pytest

from walkie_programmer.core.channel import Channel
from walkie_programmer.core.driver import RadioImage
from walkie_programmer.core.history import History
from walkie_programmer.core.radios import Registry
from walkie_programmer.core.workspace import Workspace

FACTORY = (Path(__file__).parent / "fixtures" / "bf888sd_factory.bin").read_bytes()


def test_open_falls_back_to_latest_backup_and_edits_persist(tmp_path):
    reg = Registry(tmp_path / "radios.json")
    r = reg.add("A", "BF-888SD")
    h = History(tmp_path / "backups")
    h.add(r.id, RadioImage("BF-888SD", FACTORY), "read", "A")
    ws = Workspace(tmp_path / "ws", reg, h)
    w = ws.open(r.id)
    assert not w.dirty and ws.state(r.id) == "clean"
    chans = ws.channels(r.id)
    chans[0] = None
    ws.update(r.id, chans)
    ws2 = Workspace(tmp_path / "ws", reg, h)
    assert ws2.open(r.id).dirty and ws2.channels(r.id)[0] is None and ws2.state(r.id) == "edited"
    ws2.discard(r.id)
    assert ws2.channels(r.id)[0] is not None and ws2.state(r.id) == "clean"


def test_open_without_backup_raises_plain_message(tmp_path):
    reg = Registry(tmp_path / "radios.json")
    r = reg.add("A", "BF-888SD")
    with pytest.raises(LookupError, match="no backup yet"):
        Workspace(tmp_path / "ws", reg, History(tmp_path / "backups")).open(r.id)


def test_set_image_from_file_is_loaded_state(tmp_path):
    reg = Registry(tmp_path / "radios.json")
    r = reg.add("A", "BF-888SD")
    ws = Workspace(tmp_path / "ws", reg, History(tmp_path / "backups"))
    ws.set_image(r.id, RadioImage("BF-888SD", FACTORY), "file:other.bin")
    assert ws.state(r.id) == "loaded" and ws.encoded(r.id).data == FACTORY


def test_forget_removes_persisted_copy(tmp_path):
    reg = Registry(tmp_path / "radios.json")
    r = reg.add("A", "BF-888SD")
    ws = Workspace(tmp_path / "ws", reg, History(tmp_path / "backups"))
    ws.set_image(r.id, RadioImage("BF-888SD", FACTORY), "received")
    assert (tmp_path / "ws" / f"{r.id}.json").is_file()
    ws.forget(r.id)
    assert not (tmp_path / "ws" / f"{r.id}.json").exists()
    with pytest.raises(LookupError):
        ws.open(r.id)


def test_discard_without_backup_keeps_working_copy(tmp_path):
    reg = Registry(tmp_path / "radios.json")
    r = reg.add("A", "BF-888SD")
    ws = Workspace(tmp_path / "ws", reg, History(tmp_path / "backups"))
    ws.set_image(r.id, RadioImage("BF-888SD", FACTORY), "file:x.bin")
    with pytest.raises(LookupError, match="no backup yet"):
        ws.discard(r.id)
    ws2 = Workspace(tmp_path / "ws", reg, History(tmp_path / "backups"))
    assert ws.open(r.id).dirty and ws.state(r.id) == "loaded"
    assert ws2.open(r.id).dirty and ws2.state(r.id) == "loaded"


def test_corrupt_working_copy_is_set_aside_and_open_falls_back(tmp_path):
    reg = Registry(tmp_path / "radios.json")
    r = reg.add("A", "BF-888SD")
    h = History(tmp_path / "backups")
    h.add(r.id, RadioImage("BF-888SD", FACTORY), "read", "A")
    ws = Workspace(tmp_path / "ws", reg, h)
    ws.update(r.id, [None] * 16)
    assert sorted(p.name for p in (tmp_path / "ws").iterdir()) == [f"{r.id}.json"]  # written via a temp file
    (tmp_path / "ws" / f"{r.id}.json").write_text("{broken", encoding="utf-8")
    ws2 = Workspace(tmp_path / "ws", reg, h)
    assert ws2.state(r.id) == "clean" and ws2.channels(r.id)[0] is not None
    (aside,) = (tmp_path / "ws").glob(f"{r.id}.json.bad-*")
    assert aside.read_text(encoding="utf-8") == "{broken"


def test_update_the_driver_refuses_changes_nothing(tmp_path):
    reg = Registry(tmp_path / "radios.json")
    r = reg.add("A", "BF-888SD")
    h = History(tmp_path / "backups")
    h.add(r.id, RadioImage("BF-888SD", FACTORY), "read", "A")
    ws = Workspace(tmp_path / "ws", reg, h)
    before = ws.channels(r.id)
    chans = list(before)
    chans[0] = Channel(1, 446_006_250, 146_000_000)  # transmit outside the BF-888SD's band
    with pytest.raises(ValueError):
        ws.update(r.id, chans)
    assert ws.channels(r.id) == before and ws.state(r.id) == "clean"
    assert ws.encoded(r.id).data == FACTORY
    assert not (tmp_path / "ws" / f"{r.id}.json").exists()
    assert Workspace(tmp_path / "ws", reg, h).channels(r.id) == before
