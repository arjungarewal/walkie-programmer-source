import json, pytest
from walkie_programmer.core import plans, messages

def mk(pid, updated, name="P", featured=False, builtin=False):
    doc = {"format": "walkie-plan", "version": 1, "id": pid, "name": name, "updated": updated, "featured": featured,
           "channels": [{"slot": 1, "name": "A", "rx_hz": 446000000, "tx_hz": None, "rx_tone": None, "tx_tone": None,
                         "power": "low", "narrow": True, "skip": False, "note": ""}]}
    p = plans.loads(json.dumps(doc)); p.builtin = builtin
    return p

def write(tmp_path, p):
    f = tmp_path / f"in-{p.id}.walkieplan"; f.write_text(plans.dumps(p), encoding="utf-8"); return f

@pytest.fixture
def store(tmp_path):
    return plans.PlanStore(tmp_path / "plans", builtins=[mk("group", "2026-11-27", "Group", featured=True, builtin=True),
                                                         mk("pmr446", "2026-11-27", "PMR446", builtin=True)])

def test_list_builtins_first_then_user_by_name(store, tmp_path):
    store.save(mk("zz", "2026-11-01", "Zed")); store.save(mk("aa", "2026-11-01", "Alpha"))
    assert [p.id for p in store.list()] == ["group", "pmr446", "aa", "zz"]
    assert store.featured().id == "group" and store.get("aa").builtin is False

def test_import_newer_replaces_and_same_date_refused(store, tmp_path):
    store.save(mk("aa", "2026-11-01", "Alpha"))
    store.import_file(write(tmp_path, mk("aa", "2026-11-02", "Alpha v2")))
    assert store.get("aa").name == "Alpha v2"
    with pytest.raises(ValueError) as e:
        store.import_file(write(tmp_path, mk("aa", "2026-11-02", "Alpha v2")))
    assert str(e.value) == messages.plan_same_version_kept("Alpha v2", 1, "2026-11-02")

def test_import_older_refused(store, tmp_path):
    store.save(mk("aa", "2026-11-05", "Alpha"))
    with pytest.raises(ValueError):
        store.import_file(write(tmp_path, mk("aa", "2026-11-01", "Old")))

def test_imported_plan_is_never_featured(tmp_path):
    store = plans.PlanStore(tmp_path / "plans", builtins=[mk("pmr446", "2026-11-27", "PMR446", builtin=True)])
    p = store.import_file(write(tmp_path, mk("mine", "2026-11-27", "Mine", featured=True)))
    assert p.featured is False and store.get("mine").featured is False
    assert store.featured() is None and [x.featured for x in store.list()] == [False, False]

def test_import_shadows_builtin_keeps_featured(store, tmp_path):
    p = store.import_file(write(tmp_path, mk("group", "2026-12-01", "Group v2")))
    assert p.featured is True and store.featured().name == "Group v2"
    assert [x.id for x in store.list()].count("group") == 1

def test_delete_shadow_restores_builtin(store, tmp_path):
    store.import_file(write(tmp_path, mk("group", "2026-12-01", "Group v2")))
    store.delete("group")
    assert store.get("group").name == "Group" and store.get("group").builtin is True
    with pytest.raises(ValueError) as e:
        store.delete("group")
    assert str(e.value) == messages.plan_builtin_kept()

def test_bad_user_file_is_skipped(store, tmp_path):
    (tmp_path / "plans").mkdir(exist_ok=True); (tmp_path / "plans" / "junk.walkieplan").write_text("nope")
    assert [p.id for p in store.list()] == ["group", "pmr446"]

def test_real_builtins_load():
    names = {p.id for p in plans.builtin_plans()}
    assert names == {"group-default", "vertel-team-talky", "pmr446"}


def test_same_day_higher_revision_replaces(store, tmp_path):
    store.save(mk("aa", "2026-11-02", "Alpha"))
    new = mk("aa", "2026-11-02", "Alpha")
    new.revision = 2
    store.import_file(write(tmp_path, new))
    assert store.get("aa").revision == 2


def test_same_revision_and_date_refused(store, tmp_path):
    store.save(mk("aa", "2026-11-02", "Alpha"))
    with pytest.raises(ValueError) as e:
        store.import_file(write(tmp_path, mk("aa", "2026-11-02", "Alpha")))
    assert str(e.value) == messages.plan_same_version_kept("Alpha", 1, "2026-11-02")
    assert str(e.value) == ("The app already has a version 1 of Alpha (2 Nov). "
                            "To take this file instead, delete that one in Channel plans first.")


def test_check_import_saves_nothing(store, tmp_path):
    incoming, existing = store.check_import(write(tmp_path, mk("aa", "2026-11-01", "Alpha")))
    assert incoming.id == "aa" and existing is None
    store.save(mk("aa", "2026-11-01", "Alpha"))
    before = sorted(p.name for p in store.user_dir.iterdir())
    incoming, existing = store.check_import(write(tmp_path, mk("aa", "2026-11-02", "Alpha v2")))
    assert incoming.name == "Alpha v2" and existing.name == "Alpha"
    assert sorted(p.name for p in store.user_dir.iterdir()) == before
    assert store.get("aa").name == "Alpha"


def test_user_file_shadows_builtin_by_revision(store):
    r2 = mk("group", "2026-11-27", "Group r2")
    r2.revision = 2
    store.save(r2)
    shown = store.get("group")
    assert shown.name == "Group r2" and shown.featured is True and shown.builtin is False


def test_equal_version_of_a_builtin_or_a_lower_one_is_not_newer(store, tmp_path):
    with pytest.raises(ValueError) as e:
        store.import_file(write(tmp_path, mk("group", "2026-11-27", "Group")))
    assert str(e.value) == messages.plan_not_newer("Group", 1, "2026-11-27")
    r3 = mk("aa", "2026-11-02", "Alpha")
    r3.revision = 3
    store.save(r3)
    with pytest.raises(ValueError) as e:
        store.import_file(write(tmp_path, mk("aa", "2026-12-25", "Alpha")))
    assert str(e.value) == "The app already has version 3 of Alpha (2 Nov), which is the same or newer."
