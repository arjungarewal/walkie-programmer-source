from pathlib import Path

import pytest

from walkie_programmer.core.radios import Registry


def test_add_suggests_model_number_and_persists(tmp_path):
    r = Registry(tmp_path / "radios.json")
    r.load()
    assert r.suggest_name("BF-V12D") == "BF-V12D #1"
    a = r.add("Abrar's BF-V12D", "BF-V12D")
    assert len(a.id) == 8 and r.suggest_name("BF-V12D") == "BF-V12D #2"
    r2 = Registry(tmp_path / "radios.json")
    r2.load()
    assert r2.get(a.id).name == "Abrar's BF-V12D" and r2.list("BF-V12D") == [a] and r2.list("M-13 Pro") == []


def test_rename_rules():
    r = Registry(Path("unused.json"), autosave=False)   # no file written
    a = r.add("A", "BF-V12D")
    r.add("B", "BF-V12D")
    with pytest.raises(ValueError, match="Give the radio a name"):
        r.rename(a.id, "   ")
    assert r.rename(a.id, "B").name == "B"          # duplicates among own radios are allowed


def test_touch_orders_by_last_read_and_delete():
    r = Registry(Path("unused.json"), autosave=False)
    a, b = r.add("A", "BF-V12D"), r.add("B", "BF-V12D")
    r.touch(a.id, "2026-11-24T19:00:00", "ab" * 32)
    assert [x.id for x in r.list()] == [a.id, b.id]
    r.delete(b.id)
    with pytest.raises(KeyError):
        r.get(b.id)


def test_corrupt_file_is_set_aside_and_the_list_starts_empty(tmp_path, caplog):
    path = tmp_path / "radios.json"
    for bad in ("{not json", "[1, 2]", '{"radios": [{"name": "no id"}]}', '{"radios": "x"}'):
        for old in tmp_path.glob("radios.json.bad-*"):
            old.unlink()
        path.write_text(bad, encoding="utf-8")
        r = Registry(path)
        r.load()
        assert r.list() == [] and not path.exists()
        (aside,) = tmp_path.glob("radios.json.bad-*")
        assert aside.read_text(encoding="utf-8") == bad
    assert "radios.json" in caplog.text


def test_unknown_keys_are_ignored_and_optional_keys_default(tmp_path):
    path = tmp_path / "radios.json"
    path.write_text('{"radios": [{"id": "a1", "name": "A", "model": "BF-888SD", "colour": "red"}]}', encoding="utf-8")
    r = Registry(path)
    r.load()
    a = r.get("a1")
    assert a.name == "A" and a.last_read is None and a.last_image_sha is None and a.notes == "" and a.created == ""


def test_save_replaces_the_file_in_one_step(tmp_path):
    r = Registry(tmp_path / "radios.json")
    r.add("A", "BF-888SD")
    r.add("B", "BF-888SD")
    assert sorted(p.name for p in tmp_path.iterdir()) == ["radios.json"]


def test_names_are_cleaned_and_capped():
    from walkie_programmer.core.radios import MAX_NAME, clean_name
    r = Registry(Path("unused.json"), autosave=False)
    assert MAX_NAME == 60
    assert r.add("Kitchen\n\nradio\t 2", "BF-888SD").name == "Kitchen radio 2"
    assert r.add("abc\u202edef", "BF-888SD").name == "abc def"           # RTL override is a format character
    assert r.add("x" * 64 * 1024, "BF-888SD").name == "x" * 60
    assert r.add("\u7535" * 90, "BF-888SD").name == "\u7535" * 60
    assert r.add("a" * 59 + "  b", "BF-888SD").name == "a" * 59           # capped, then no trailing space
    one = r.add("One", "BF-888SD")
    assert r.rename(one.id, "  Two\r\nlines\x00 ").name == "Two lines"
    for blank in ("", "   ", "\n\t", "\u200b\u202e\x00"):
        with pytest.raises(ValueError, match="Give the radio a name"):
            r.add(blank, "BF-888SD")
        with pytest.raises(ValueError, match="Give the radio a name"):
            r.rename(one.id, blank)
    assert clean_name("\u200b\u202e") == "" and clean_name("  a  b  ") == "a b"


def test_declined_plan_is_saved_and_old_files_load(tmp_path):
    path = tmp_path / "radios.json"
    r = Registry(path)
    a = r.add("A", "BF-888SD")
    assert a.declined_plan == ""
    assert r.set_declined_plan(a.id, "group-default@2").declined_plan == "group-default@2"
    r2 = Registry(path)
    r2.load()
    assert r2.get(a.id).declined_plan == "group-default@2"
    with pytest.raises(KeyError):
        r2.set_declined_plan("nope", "x")
    path.write_text('{"radios": [{"id": "a1", "name": "A", "model": "BF-888SD"}]}', encoding="utf-8")
    r3 = Registry(path)
    r3.load()
    assert r3.get("a1").declined_plan == ""
