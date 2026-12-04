"""radio_api channel plans: list, view, load onto a radio, make from a radio, share, import, delete, offer."""
import hashlib
import json
from datetime import date
from pathlib import Path

import pytest

from tests.fakes import FakeDevice
from tests.test_android_api import M13_IMG, identified, read_script
from tests.test_radio_api import SEARCH_FIRST
from walkie_programmer import cli
from walkie_programmer.core import messages, plans
from walkie_programmer.core.errors import UserError

FIX = Path(__file__).parent / "fixtures"
FACTORY_888 = FIX / "bf888sd_factory.bin"
# the image `walkie plan load --plan group-default --model BF-888SD` writes for the factory fixture (pinned on Android too)
KNOWN_GROUP_888SD_SHA = "7025b9626acd35b7f6bc74e96737cf00400c73ce0dd7fbce5c860dfb1e67204e"


@pytest.fixture(autouse=True)
def fast_search(monkeypatch):
    import time
    from walkie_programmer.core import detect
    monkeypatch.setattr(time, "sleep", lambda s: None)
    monkeypatch.setattr(detect, "_chirp_detectors", lambda: [])


@pytest.fixture
def api(tmp_path, monkeypatch):
    """A fresh radio_api whose data folders (plans and exports included) live in tmp_path."""
    import importlib
    from walkie_programmer import android_api, paths, radio_api
    monkeypatch.setattr(paths, "APP_DIR", tmp_path)
    for name in ("BACKUPS", "LOGS", "WORKSPACE", "PENDING", "PLANS", "EXPORTS", "LAB_DRIVERS"):
        monkeypatch.setattr(paths, name, tmp_path / name.lower())
    monkeypatch.setattr(paths, "RADIOS", tmp_path / "radios.json")
    monkeypatch.setattr(cli, "PLANS", tmp_path / "plans")
    importlib.reload(android_api)
    importlib.reload(radio_api)
    radio_api.init(str(tmp_path))
    radio_api.APP_DIR = tmp_path
    return radio_api


def read_and_assign(api, name="A"):
    res = json.loads(api.read(FakeDevice(SEARCH_FIRST + identified(b"\x00\x01\x02\x18") + read_script()), None, None))
    return json.loads(api.assign(res["staged"], "", name))["radio_id"]


def m13(api):
    res = json.loads(api.open_file(str(M13_IMG)))
    return json.loads(api.assign(res["staged"], "", "M13"))["radio_id"]


def code(fn, *args):
    with pytest.raises(UserError) as e:
        fn(*args)
    return e.value.code


def page(api, rid):
    return json.loads(api.radio_page(rid))


def used(api, rid):
    return {r["number"]: r for r in page(api, rid)["rows"] if not r["empty"]}


def small_plan(api, plan_id="vhf"):
    """A plan whose one channel (146.52 MHz) no UHF radio can hold."""
    plan = plans.Plan(id=plan_id, name="VHF", channels=[plans.PlanChannel(slot=1, rx_hz=146_520_000, name="Calling")],
                      updated="2026-11-27")
    plans.PlanStore(api.paths.PLANS).save(plan)
    return plan


def test_plans_lists_the_three_builtins_first(api):
    got = json.loads(api.plans())
    assert [p["id"] for p in got] == ["group-default", "pmr446", "vertel-team-talky"]
    assert [p["id"] for p in got] == [p.id for p in plans.PlanStore(api.paths.PLANS).list()]
    assert all(p["builtin"] and p["kind_text"] == "Built-in" for p in got)
    assert [p["featured"] for p in got] == [True, False, False]
    assert got[0]["revision"] == 2 and got[0]["channels"] == 17 and got[0]["updated_text"] == "27 Nov"
    assert set(got[0]) == {"id", "name", "description", "channels", "updated", "updated_text", "revision", "builtin",
                           "featured", "kind_text"}


def test_plan_page_rows(api):
    got = json.loads(api.plan_page("group-default"))
    assert got["channel_count"] == 17 and got["author"] == "Walkie Programmer" and got["name"] == "Group plan"
    rows = {r["number"]: r for r in got["rows"]}
    assert rows[2]["rx"] == "446.01875" and rows[2]["tx_tone"] == "D047N" and rows[2]["rx_tone"] == ""
    assert rows[17]["name"] == "Vertel-1" and len(got["rows"]) == 17
    assert code(api.plan_page, "nope") == "plan_unknown"


def test_plan_load_preview_changes_nothing_then_apply_matches_the_cli(api, tmp_path):
    rid = read_and_assign(api)
    pre = json.loads(api.plan_load_preview(rid, "group-default"))
    assert (pre["count"], pre["first"], pre["last"]) == (16, 1, 16)
    assert pre["dropped"] == [{"slot": 17, "name": "Vertel-1", "reason": messages.plan_beyond_capacity(16)}]
    assert "names are not shown on BF-888SD" in pre["notes"]
    assert pre["summary"] == "16 channels land on channels 1 to 16."
    assert len(pre["replaces"]) == 16 and pre["replaces_text"] == "It replaces 16 channels already on this radio."
    assert pre["applied"] is False and pre["banner"] == "" and pre["cleared"] == 0 and pre["cleared_text"] == ""
    assert pre["lands"][1]["slot"] == 2 and pre["lands"][1]["row"]["tx_tone"] == "D047N" and pre["lands"][1]["was"]["number"] == 2
    assert page(api, rid)["state"] == "clean"
    out = json.loads(api.plan_load_apply(rid, "group-default"))
    assert out["banner"] == "Loaded Group plan: write it to the radio when ready." and out["applied"] is True
    assert page(api, rid)["state"] == "edited"
    mine, theirs = tmp_path / "api.bin", tmp_path / "cli.bin"
    api.save_bin(rid, str(mine))
    assert cli.main(["plan", "load", "--plan", "group-default", "--model", "BF-888SD", "--image", str(FACTORY_888),
                     "--out", str(theirs)]) in (0, None)
    assert mine.read_bytes() == theirs.read_bytes()
    sha = hashlib.sha256(mine.read_bytes()).hexdigest()
    print("KNOWN_GROUP_888SD_SHA", sha)
    assert sha == KNOWN_GROUP_888SD_SHA


def test_plan_load_clear_rest_on_the_m13(api):
    rid = m13(api)
    before = used(api, rid)
    after_17 = [n for n in before if n > 17]
    assert after_17
    pre = json.loads(api.plan_load_preview(rid, "group-default", 1, True))
    assert pre["last"] == 17 and pre["cleared"] == len(after_17)
    assert pre["cleared_text"] == messages.plan_clears(pre["cleared"], 17)
    plain = json.loads(api.plan_load_preview(rid, "group-default", 1, False))
    assert plain["cleared"] == 0 and plain["cleared_text"] == ""
    json.loads(api.plan_load_apply(rid, "group-default", 1, False))
    now = used(api, rid)
    assert {n: now.get(n) for n in after_17} == {n: before[n] for n in after_17}
    out = json.loads(api.plan_load_apply(rid, "group-default", 1, True))
    assert out["applied"] is True and out["cleared"] == pre["cleared"]
    assert all(r["empty"] for r in page(api, rid)["rows"] if r["number"] > 17)


def test_plan_load_keeps_other_edits_and_reports_replaced(api):
    rid = m13(api)
    api.edit_channel(rid, 20, json.dumps({"rx_hz": 446_150_000, "name": "Edit", "power": "low", "narrow": True}))
    edited = used(api, rid)[20]
    before = used(api, rid)
    out = json.loads(api.plan_load_apply(rid, "group-default"))
    assert used(api, rid)[20] == edited
    assert out["replaces"] == [n for n in range(1, 18) if n in before]


def test_plan_load_second_time_changes_nothing(api):
    rid = read_and_assign(api)
    first = json.loads(api.plan_load_apply(rid, "group-default"))
    again = json.loads(api.plan_load_preview(rid, "group-default"))
    assert again["replaces"] == [] and again["unchanged"] == again["count"] == first["count"]
    assert again["replaces_text"] == "" and all(not land["changes"] for land in again["lands"])
    assert first["applied"] is True and first["banner"] == "Loaded Group plan: write it to the radio when ready."
    state = page(api, rid)["state"]
    second = json.loads(api.plan_load_apply(rid, "group-default"))
    assert second["applied"] is False and second["banner"] == "Group plan is already loaded here: write it to the radio when ready."
    assert page(api, rid)["state"] == state == "edited"
    api.WORKSPACE.set_image(rid, api.WORKSPACE.encoded(rid), "backup")   # as after a write that read back the same
    assert page(api, rid)["state"] == "clean"
    third = json.loads(api.plan_load_apply(rid, "group-default"))
    assert third["applied"] is False and third["banner"] == "Group plan is already on this radio: nothing was changed."
    assert page(api, rid)["state"] == "clean"


def test_plan_load_refuses_bad_start_and_slots(api):
    rid = read_and_assign(api)
    cases = (("x", "[]", "group-default"), (0, "[]", "group-default"), (1, "not json", "group-default"),
             (1, "5", "group-default"), (1, "[2.7]", "group-default"), (1, "[true]", "group-default"),
             (1, "[3, 99]", "vertel-team-talky"))
    for start, slots, plan_id in cases:
        for fn in (api.plan_load_preview, api.plan_load_apply):
            with pytest.raises(UserError) as e:
                fn(rid, plan_id, start, False, slots)
            assert e.value.code == "plan_invalid", (start, slots)
            if slots == "[3, 99]":
                assert e.value.message == messages.plan_invalid("slot 99 is not in this plan")
        assert page(api, rid)["state"] == "clean"


def test_plan_load_selected_slots_pack_from_start(api):
    rid = m13(api)
    pre = json.loads(api.plan_load_preview(rid, "vertel-team-talky", 30, False, "[3, 7]"))
    assert [land["number"] for land in pre["lands"]] == [30, 31]
    assert [land["slot"] for land in pre["lands"]] == [3, 7]
    assert pre["lands"][0]["row"]["name"] == "Vertel-3" and pre["summary"] == "2 channels land on channels 30 to 31."
    one = json.loads(api.plan_load_preview(rid, "group-default", 16, True, "[17]"))
    assert [(land["number"], land["slot"]) for land in one["lands"]] == [(16, 17)] and one["cleared"] == 0
    assert one["summary"] == "1 channel lands on channel 16."


def test_plan_load_dropped_slots_are_the_plans_own(api):
    rid = read_and_assign(api)
    pre = json.loads(api.plan_load_preview(rid, "group-default", 15, False, "[2, 3, 4]"))
    assert [(land["number"], land["slot"]) for land in pre["lands"]] == [(15, 2), (16, 3)]
    assert pre["dropped"] == [{"slot": 4, "name": "Com-4", "reason": messages.plan_beyond_capacity(16)}]


def test_plan_load_apply_nothing_lands(api):
    rid = read_and_assign(api)
    small_plan(api)
    pre = json.loads(api.plan_load_preview(rid, "vhf"))
    assert pre["count"] == 0 and len(pre["dropped"]) == 1 and pre["first"] is None
    assert pre["summary"] == "No channel of this plan fits this radio."
    with pytest.raises(UserError) as e:
        api.plan_load_apply(rid, "vhf")
    assert e.value.code == "plan_nothing_lands" and e.value.message == "No channel of this plan fits A, so nothing was changed."
    assert page(api, rid)["state"] == "clean"


def test_plan_load_unknown_plan(api):
    rid = read_and_assign(api)
    assert code(api.plan_load_preview, rid, "nope") == "plan_unknown"
    assert code(api.plan_load_apply, rid, "nope") == "plan_unknown"
    assert code(api.plan_load_preview, rid, "group-default", 0) == "plan_invalid"


def test_plan_from_radio_new_then_next_version(api):
    rid = read_and_assign(api)
    first = json.loads(api.plan_from_radio(rid, "Factory"))
    assert first["revision"] == 1 and first["name"] == "Factory" and first["notes"] == []
    assert first["banner"] == "Saved Factory (version 1) to your plans."
    assert (api.paths.PLANS / (first["plan_id"] + ".walkieplan")).is_file()
    second = json.loads(api.plan_from_radio(rid, "", "", first["plan_id"]))
    assert (second["plan_id"], second["revision"], second["name"]) == (first["plan_id"], 2, "Factory")
    group = json.loads(api.plan_from_radio(rid, "", "", "group-default"))
    assert (group["plan_id"], group["revision"]) == ("group-default", 3)
    listed = json.loads(api.plans())
    assert listed[0]["id"] == "group-default" and listed[0]["revision"] == 3
    assert listed[0]["builtin"] is False and listed[0]["featured"] is True and listed[0]["kind_text"] == "Added by you"
    assert code(api.plan_from_radio, rid, "", "", "nope") == "plan_unknown"


def test_plan_from_radio_needs_a_name_and_channels(api):
    rid = read_and_assign(api)
    with pytest.raises(UserError) as e:
        api.plan_from_radio(rid, "  ")
    assert e.value.code == "name_required" and e.value.message == "Give the plan a name."
    api.clear_channels(rid, json.dumps(list(range(1, 17))))
    with pytest.raises(UserError) as e:
        api.plan_from_radio(rid, "Empty")
    assert e.value.code == "plan_empty" and e.value.message == "A has no channels to make a plan from."
    assert not api.paths.PLANS.exists() or not list(api.paths.PLANS.iterdir())


def test_plan_share_writes_a_loadable_file(api):
    path = Path(api.plan_share("group-default"))
    assert path.name == "group-plan-v2.walkieplan" and path.parent == api.paths.EXPORTS
    shared = plans.load(path)
    assert shared.id == "group-default" and shared.author == "Walkie Programmer"
    assert plans.PlanStore(api.paths.PLANS).get("group-default").featured is True
    assert json.loads(path.read_text(encoding="utf-8"))["featured"] is False
    rid = read_and_assign(api)
    pid = json.loads(api.plan_from_radio(rid, "Factory"))["plan_id"]
    mine = Path(api.plan_share(pid, "", "Pixel"))
    assert mine.name == "factory-v1.walkieplan" and plans.load(mine).author == "Pixel"
    assert plans.PlanStore(api.paths.PLANS).get(pid).author == ""   # the saved plan itself is unchanged
    assert code(api.plan_share, "nope") == "plan_unknown"


def _shared_user_plan(api):
    rid = read_and_assign(api)
    pid = json.loads(api.plan_from_radio(rid, "Factory"))["plan_id"]
    return pid, Path(api.plan_share(pid, "", "Pixel"))


def test_plan_import_new_then_same_version_refused(api):
    pid, shared = _shared_user_plan(api)
    api.plan_delete(pid)
    got = json.loads(api.plan_import(str(shared)))
    assert got == {"status": "imported", "plan_id": pid, "name": "Factory", "revision": 1,
                   "banner": "Added Factory (version 1) to your plans.", "question": "", "staged": ""}
    stored = api.paths.PLANS / (pid + ".walkieplan")
    data = stored.read_bytes()
    assert code(api.plan_import, str(shared)) == "plan_not_newer" and stored.read_bytes() == data


def test_plan_import_same_version_refused(api):
    pid, shared = _shared_user_plan(api)
    stored = api.paths.PLANS / (pid + ".walkieplan")
    data = stored.read_bytes()
    with pytest.raises(UserError) as e:
        api.plan_import(str(shared), True)
    assert e.value.code == "plan_not_newer"
    assert e.value.message == (f"The app already has a version 1 of Factory ({messages.fmt_date(date.today().isoformat())}). "
                               "To take this file instead, delete that one in Channel plans first.")
    assert stored.read_bytes() == data


def test_plan_import_newer_asks_then_replaces(api, tmp_path):
    group = plans.PlanStore(api.paths.PLANS).get("group-default")
    group.revision = 3
    f = tmp_path / "incoming.walkieplan"
    f.write_text(plans.dumps(group), encoding="utf-8")
    got = json.loads(api.plan_import(str(f)))
    assert got["status"] == "confirm" and got["question"] == "Replace Group plan version 2 with version 3?"
    assert (got["plan_id"], got["revision"], got["banner"]) == ("group-default", 3, "")
    staged = Path(got["staged"])
    assert staged.is_file() and staged.parent == api.paths.PENDING and staged.suffix == ".walkieplan"
    assert json.loads(api.plans())[0]["revision"] == 2
    done = json.loads(api.plan_import(str(staged), True))
    assert done["status"] == "replaced" and done["banner"] == "Group plan is now version 3."
    assert json.loads(api.plans())[0]["revision"] == 3 and not staged.exists() and f.exists()


def test_plan_import_bad_file_and_project_file(api, tmp_path):
    bad = tmp_path / "bad.walkieplan"
    bad.write_text("not a plan at all", encoding="utf-8")
    with pytest.raises(UserError) as e:
        api.plan_import(str(bad))
    assert e.value.code == "plan_invalid" and e.value.message == messages.plan_invalid("not a plan file")
    proj = tmp_path / "old.json"
    proj.write_text(json.dumps({"format": "walkie-programmer-project"}), encoding="utf-8")
    assert code(api.plan_import, str(proj)) == "project_not_supported"
    assert code(api.plan_import, str(tmp_path / "missing.walkieplan")) == "plan_invalid"


def test_plan_delete(api):
    rid = read_and_assign(api)
    pid = json.loads(api.plan_from_radio(rid, "Factory"))["plan_id"]
    assert api.plan_delete(pid) == "Deleted Factory."
    assert pid not in [p["id"] for p in json.loads(api.plans())]
    api.plan_from_radio(rid, "", "", "group-default")
    assert api.plan_delete("group-default") == "Deleted your version of Group plan. The built-in one is back."
    assert json.loads(api.plans())[0]["builtin"] is True
    assert code(api.plan_delete, "group-default") == "plan_builtin"
    assert code(api.plan_delete, "nope") == "plan_unknown"


def test_offer_after_read_and_not_now(api):
    rid = read_and_assign(api)
    assert page(api, rid)["offer"] == {"plan_id": "group-default", "plan_name": "Group plan", "revision": 2,
                                       "text": "Load Group plan onto this radio?"}
    assert api.plan_offer_decline(rid, "group-default") is None
    assert page(api, rid)["offer"] is None
    api.init(str(api.APP_DIR))
    assert page(api, rid)["offer"] is None
    api.edit_channel(rid, 1, json.dumps({"rx_hz": 446_100_000, "power": "low", "narrow": True}))
    api.plan_from_radio(rid, "", "", "group-default")   # version 3, from channels this radio will not keep
    api.discard_edits(rid)
    offer = page(api, rid)["offer"]
    assert offer["plan_id"] == "group-default" and offer["revision"] == 3
    assert offer["text"] == "Group plan has a new version (3). Load it onto this radio?"
    other = read_and_assign(api, "B")                    # never declined: the plain question
    assert page(api, other)["offer"]["text"] == "Load Group plan onto this radio?"
    assert code(api.plan_offer_decline, rid, "nope") == "plan_unknown"


def test_no_offer_once_the_radio_matches(api):
    rid = read_and_assign(api)
    api.plan_load_apply(rid, "group-default")
    assert page(api, rid)["offer"] is None


def test_offer_ignores_featured_flag_of_imported_plan(api, monkeypatch, tmp_path):
    monkeypatch.setattr(plans, "builtin_plans", lambda *a: [])
    rid = read_and_assign(api)
    group = plans.loads((Path(plans.__file__).parent.parent / "data" / "plans" / "group-default.walkieplan")
                        .read_text(encoding="utf-8"))
    group.id, group.name, group.featured = "mine", "Mine", True
    f = tmp_path / "mine.walkieplan"
    f.write_text(plans.dumps(group), encoding="utf-8")
    assert json.loads(api.plan_import(str(f)))["status"] == "imported"
    assert '"featured": true' in (api.paths.PLANS / "mine.walkieplan").read_text(encoding="utf-8")
    assert page(api, rid)["offer"] is None


def test_no_offer_when_nothing_fits(api, monkeypatch):
    vhf = plans.Plan(id="group-default", name="VHF", channels=[plans.PlanChannel(slot=1, rx_hz=146_520_000)],
                     updated="2026-11-27", featured=True, builtin=True)
    monkeypatch.setattr(plans, "builtin_plans", lambda *a: [vhf])
    rid = read_and_assign(api)
    assert page(api, rid)["offer"] is None


def test_offer_is_null_when_the_plans_cannot_be_read(api, monkeypatch):
    def broken(*a):
        raise OSError("disk gone")
    monkeypatch.setattr(plans, "builtin_plans", broken)
    rid = read_and_assign(api)
    assert page(api, rid)["offer"] is None and page(api, rid)["name"] == "A"


def test_plan_apply_refuses_what_the_driver_cannot_encode(api, monkeypatch, caplog):
    """A channel the driver's encoder refuses (provoked: the M-13 Pro's encoder takes every tone a plan file can hold)."""
    from walkie_programmer.drivers.baofeng_uv17pro import BaofengM13Pro
    rid = m13(api)
    api.WORKSPACE.set_image(rid, api.WORKSPACE.encoded(rid), "backup")
    assert page(api, rid)["state"] == "clean"
    rows = page(api, rid)["rows"]

    def refuse(self, channels, image):
        raise ValueError("boom")
    with monkeypatch.context() as m:
        m.setattr(BaofengM13Pro, "encode", refuse)
        with pytest.raises(UserError) as e:
            api.plan_load_apply(rid, "group-default")
    assert e.value.code == "invalid_channel"
    assert e.value.message == "This plan has a channel a M-13 Pro (UV-5RM Plus / 5RM) can't store, so nothing was changed."
    assert "boom" not in e.value.message and "boom" in caplog.text
    assert page(api, rid)["state"] == "clean" and page(api, rid)["rows"] == rows
    api.edit_channel(rid, 2, json.dumps({"rx_hz": 446_150_000, "name": "Edit", "power": "low", "narrow": True}))
    assert used(api, rid)[2]["name"] == "Edit" and page(api, rid)["state"] == "edited"


def test_plan_import_equal_versions_ask_with_both_dates(api, tmp_path):
    pid, shared = _shared_user_plan(api)
    later = plans.load(shared)
    later.updated = "2999-01-01"
    f = tmp_path / "later.walkieplan"
    f.write_text(plans.dumps(later), encoding="utf-8")
    got = json.loads(api.plan_import(str(f)))
    today = messages.fmt_date(date.today().isoformat())
    assert got["status"] == "confirm" and got["question"] == f"Replace Factory version 1 ({today}) with version 1 (1 Jan)?"


def test_new_version_from_a_nameless_radio_says_what_changed(api):
    rid = read_and_assign(api)
    api.plan_load_apply(rid, "group-default")
    got = json.loads(api.plan_from_radio(rid, "", "", version_of="group-default"))
    saved = plans.PlanStore(api.paths.PLANS).get("group-default")
    assert got["revision"] == 3 and saved.revision == 3 and len(saved.channels) == 16
    assert next(c for c in saved.channels if c.slot == 2).name == "Com-2"
    assert all(c.name for c in saved.channels)
    assert got["notes"] == ["Version 2 had 17 channels, this one has 16."]
    assert got["banner"] == "Saved Group plan (version 3) to your plans. Version 2 had 17 channels, this one has 16."
    api.edit_channel(rid, 1, json.dumps({"rx_hz": 446_100_000, "power": "low", "narrow": True}))
    again = json.loads(api.plan_from_radio(rid, "", "", version_of="group-default"))
    assert again["revision"] == 4 and again["notes"] == ["1 channel has no name in this version."]
    assert again["banner"] == "Saved Group plan (version 4) to your plans. 1 channel has no name in this version."
