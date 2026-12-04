"""The .walkie share package and the scan for saved radios."""
import json
import zipfile
from pathlib import Path

import pytest

from walkie_programmer.core.driver import RadioImage
from walkie_programmer.core.history import History, sha256
from walkie_programmer.core.radios import Radio, Registry
from walkie_programmer.core.scan import describe_saved, find_saved
from walkie_programmer.core.share import export_package, import_package, read_package

FIX = Path(__file__).parent / "fixtures"
FACTORY = (FIX / "bf888sd_factory.bin").read_bytes()


def test_package_round_trip_creates_new_radio_with_suffix(tmp_path):
    reg = Registry(tmp_path / "radios.json")
    h = History(tmp_path / "backups")
    src = reg.add("Abrar's BF-V12D", "BF-888SD")
    p = export_package(src, RadioImage("BF-888SD", FACTORY), tmp_path, sender="Arjun's phone")
    assert p.suffix == ".walkie" and zipfile.ZipFile(p).namelist()[:2] == ["radio.json", "image.bin"]
    assert "channels.csv" in zipfile.ZipFile(p).namelist()
    r1 = import_package(p, reg, h)
    r2 = import_package(p, reg, h)
    assert r1.name == "Abrar's BF-V12D (from Arjun's phone)" and r2.name == r1.name and r1.id != r2.id
    assert h.latest(r1.id).kind == "received" and reg.get(r1.id).last_image_sha == sha256(FACTORY)


def test_export_file_name_is_safe_and_never_overwrites(tmp_path):
    radio = Radio("a1b2c3d4", "Kitchen/Hall: #1", "BF-888SD", "t", None, None)
    img = RadioImage("BF-888SD", FACTORY)
    first = export_package(radio, img, tmp_path, "me")
    second = export_package(radio, img, tmp_path, "me")
    assert first.name == "Kitchen_Hall_ _1.walkie" and second.name == "Kitchen_Hall_ _1 (2).walkie"


def test_corrupt_or_newer_package_is_refused(tmp_path):
    reg = Registry(tmp_path / "radios.json")
    h = History(tmp_path / "backups")
    bad = tmp_path / "x.walkie"
    bad.write_bytes(b"not a zip")
    with pytest.raises(ValueError, match="isn't a radio the app can read"):
        import_package(bad, reg, h)
    good = export_package(Radio("a1b2c3d4", "X", "BF-888SD", "t", None, None), RadioImage("BF-888SD", FACTORY), tmp_path, "me")
    with zipfile.ZipFile(good) as z:
        meta = json.loads(z.read("radio.json"))
        image = z.read("image.bin")
    for change in ({"version": 99}, {"sha": "0" * 64}, {"model": "No Such Radio"}):
        broken = tmp_path / "broken.walkie"
        with zipfile.ZipFile(broken, "w") as z:
            z.writestr("radio.json", json.dumps({**meta, **change}))
            z.writestr("image.bin", image)
        with pytest.raises(ValueError, match="isn't a radio the app can read"):
            read_package(broken)
    missing = tmp_path / "missing.walkie"
    with zipfile.ZipFile(missing, "w") as z:
        z.writestr("radio.json", json.dumps(meta))
    with pytest.raises(ValueError, match="isn't a radio the app can read"):
        read_package(missing)
    assert reg.list() == [] and not (tmp_path / "backups").exists()


def test_oversized_package_member_is_refused(tmp_path):
    reg = Registry(tmp_path / "radios.json")
    h = History(tmp_path / "backups")
    big = tmp_path / "big.walkie"
    with zipfile.ZipFile(big, "w", zipfile.ZIP_DEFLATED) as z:
        z.writestr("radio.json", json.dumps({"version": 1, "name": "X", "model": "BF-888SD", "sha": sha256(FACTORY)}))
        z.writestr("image.bin", bytes(4 * 1024 * 1024 + 1))
    with pytest.raises(ValueError, match="isn't a radio the app can read"):
        import_package(big, reg, h)
    assert reg.list() == [] and not (tmp_path / "backups").exists()


def _package(path: Path, info: dict, image: bytes) -> Path:
    with zipfile.ZipFile(path, "w") as z:
        z.writestr("radio.json", json.dumps(info))
        z.writestr("image.bin", image)
    return path


def test_package_whose_image_does_not_fit_the_model_is_refused(tmp_path):
    reg = Registry(tmp_path / "radios.json")
    h = History(tmp_path / "backups")
    short = bytes(100)
    bad = _package(tmp_path / "short.walkie", {"version": 1, "name": "X", "model": "BF-888SD", "sha": sha256(short)}, short)
    with pytest.raises(ValueError, match="isn't a radio the app can read"):
        import_package(bad, reg, h)
    assert reg.list() == [] and not list((tmp_path / "backups").rglob("*.bin"))


def test_package_with_blank_name_is_refused(tmp_path):
    reg = Registry(tmp_path / "radios.json")
    h = History(tmp_path / "backups")
    bad = _package(tmp_path / "blank.walkie", {"version": 1, "name": "   ", "model": "BF-888SD", "sha": sha256(FACTORY)}, FACTORY)
    with pytest.raises(ValueError, match="isn't a radio the app can read"):
        import_package(bad, reg, h)
    assert reg.list() == []


def test_import_that_cannot_save_its_backup_leaves_no_radio(tmp_path, monkeypatch):
    reg = Registry(tmp_path / "radios.json")
    h = History(tmp_path / "backups")
    good = export_package(Radio("a1b2c3d4", "X", "BF-888SD", "t", None, None), RadioImage("BF-888SD", FACTORY), tmp_path, "me")

    def full_disk(*args, **kwargs):
        raise OSError("disk full")
    monkeypatch.setattr(h, "add", full_disk)
    with pytest.raises(ValueError, match="isn't a radio the app can read"):
        import_package(good, reg, h)
    assert reg.list() == []


def test_find_saved_marks_already_imported(tmp_path):
    (tmp_path / "dl").mkdir()
    export_package(Radio("a1b2c3d4", "X", "BF-888SD", "t", None, None), RadioImage("BF-888SD", FACTORY), tmp_path / "dl", "me")
    RadioImage("BF-888SD", FACTORY).save(tmp_path / "dl", "old")
    (tmp_path / "dl" / "stray.bin").write_bytes(b"no sidecar")
    (tmp_path / "dl" / "junk.walkie").write_bytes(b"nope")
    found = find_saved([tmp_path], {sha256(FACTORY)})
    assert sorted(f.kind for f in found) == ["bin", "walkie"] and all(f.already for f in found)
    assert {f.name for f in found} == {"X", "old"} and all(f.model == "BF-888SD" for f in found)
    assert not any(f.already for f in find_saved([tmp_path], set()))


def test_describe_saved_one_file(tmp_path):
    walkie = export_package(Radio("a1b2c3d4", "X", "BF-888SD", "t", None, None), RadioImage("BF-888SD", FACTORY), tmp_path, "me")
    old = RadioImage("BF-888SD", FACTORY).save(tmp_path, "old")
    stray = tmp_path / "stray.bin"
    stray.write_bytes(b"no sidecar")
    found = describe_saved(walkie, {sha256(FACTORY)})
    assert found.kind == "walkie" and found.name == "X" and found.already
    assert describe_saved(old, set()).kind == "bin" and not describe_saved(old, set()).already
    assert describe_saved(stray, set()) is None and describe_saved(tmp_path / "gone.walkie", set()) is None
    assert describe_saved(tmp_path / "old.json", set()) is None


def test_find_saved_goes_four_folders_deep(tmp_path):
    deep4 = tmp_path / "a" / "b" / "c" / "d"
    deep5 = deep4 / "e"
    for folder, name in ((deep4, "four"), (deep5, "five")):
        RadioImage("BF-888SD", FACTORY).save(folder, name)
    assert {f.name for f in find_saved([tmp_path], set())} == {"four"}


def test_received_name_and_sender_are_cleaned_and_capped(tmp_path):
    reg = Registry(tmp_path / "radios.json")
    h = History(tmp_path / "backups")
    info = {"version": 1, "name": "Abrar's\n\u202eradio" + "z" * 32 * 1024, "model": "BF-888SD", "sha": sha256(FACTORY),
            "sender": "Arjun's\r\nphone\u200b" + "q" * 500}
    got, _ = read_package(_package(tmp_path / "long.walkie", info, FACTORY))
    assert got["name"].startswith("Abrar's radio") and len(got["name"]) == 60 and "\n" not in got["name"]
    assert got["sender"].startswith("Arjun's phone") and len(got["sender"]) == 60
    reg.add(got["name"], "BF-888SD")
    radio = import_package(tmp_path / "long.walkie", reg, h)    # same name: "(from <sender>)" is added, still capped
    assert len(radio.name) <= 60 and "\n" not in radio.name and radio.name != got["name"]
    blank = _package(tmp_path / "blank.walkie", {**info, "name": "\u202e\n\t"}, FACTORY)
    with pytest.raises(ValueError, match="isn't a radio the app can read"):
        read_package(blank)


def test_export_file_name_is_at_most_80_bytes(tmp_path):
    radio = Radio("a1b2c3d4", "\u7535" * 60, "BF-888SD", "t", None, None)
    path = export_package(radio, RadioImage("BF-888SD", FACTORY), tmp_path, "me")
    assert len(path.stem.encode("utf-8")) <= 80 and path.stem == "\u7535" * 26
    assert export_package(radio, RadioImage("BF-888SD", FACTORY), tmp_path, "me").stem == "\u7535" * 26 + " (2)"
