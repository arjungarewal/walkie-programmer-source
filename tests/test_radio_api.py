"""radio_api read flow: read -> which radio -> assign, radio list/page, restore. Same fakes as test_android_api."""
import json
from pathlib import Path

import pytest

from tests.fakes import FakeCancel, FakeDevice
from tests.test_android_api import FACTORY, Progress, identified, read_script, read_script_for, session_script, write_script
from walkie_programmer.core import registry
from walkie_programmer.core.errors import UserError
from walkie_programmer.drivers import baofeng_888sd as d888


@pytest.fixture(autouse=True)
def fast_search(monkeypatch):
    """No pauses between handshake tries and no CHIRP detector walk: these tests are about the API, not the table."""
    import time
    from walkie_programmer.core import detect
    monkeypatch.setattr(time, "sleep", lambda s: None)
    monkeypatch.setattr(detect, "_chirp_detectors", lambda: [])


@pytest.fixture
def silent_family(monkeypatch):
    """The search walks one handshake family (that nothing answers) instead of the whole table."""
    from walkie_programmer.lab import probe
    first = probe.families()[0]
    monkeypatch.setattr(probe, "families", lambda: [first])


@pytest.fixture
def api(tmp_path, monkeypatch):
    """A fresh radio_api whose data folders live in tmp_path."""
    import importlib
    from walkie_programmer import android_api, paths, radio_api
    monkeypatch.setattr(paths, "APP_DIR", tmp_path)
    for name in ("BACKUPS", "LOGS", "WORKSPACE", "PENDING"):
        monkeypatch.setattr(paths, name, tmp_path / name.lower())
    monkeypatch.setattr(paths, "RADIOS", tmp_path / "radios.json")
    importlib.reload(android_api)
    importlib.reload(radio_api)
    radio_api.init(str(tmp_path))
    radio_api.APP_DIR = tmp_path

    class QuickLink(radio_api.AndroidLink):   # a silent radio is given up on after 20 ms, not 0.6 s
        def __init__(self, device, baud, timeout=0.8, **kw):
            super().__init__(device, baud, timeout=0.02, **kw)
    monkeypatch.setattr(radio_api, "AndroidLink", QuickLink)
    return radio_api


def test_init_survives_a_corrupt_radio_list(api):
    (api.APP_DIR / "radios.json").write_text("{half a file", encoding="utf-8")
    assert json.loads(api.init(str(api.APP_DIR))) == {"radios": 0}
    assert len(list(api.APP_DIR.glob("radios.json.bad-*"))) == 1 and json.loads(api.radios()) == []


SEARCH_FIRST = [(b"PROGRAMCOLORPROU", None)]   # every cable search opens with the UV-5R Mini's magic; nothing answers it here


def search_first() -> list:
    """SEARCH_FIRST, unless a fixture has cut the handshake table down to families that are not asked first."""
    from walkie_programmer.lab import probe
    return SEARCH_FIRST if any(f.first for f in probe.families()) else []


def read_script_with_detect():
    return search_first() +identified(b"\x00\x01\x02\x18") + read_script()


def read_and_assign(api, name="A"):
    res = json.loads(api.read(FakeDevice(read_script_with_detect()), None, None))
    return json.loads(api.assign(res["staged"], "", name))["radio_id"]


def test_read_then_assign_new_radio_backs_up_and_opens(api):
    progress = Progress()
    res = json.loads(api.read(FakeDevice(read_script_with_detect()), progress, None))
    assert res["model"] == "BF-888SD" and res["candidates"] == [] and res["suggested_name"] == "BF-888SD #1"
    assert progress.calls[[m for _, _, m in progress.calls].index("Found a BF-888SD.")][:2] == (0, 0)
    assert Path(res["staged"]).exists()
    out = json.loads(api.assign(res["staged"], "", "Arjun's BF-888SD"))
    page = json.loads(api.radio_page(out["radio_id"]))
    assert page["name"] == "Arjun's BF-888SD" and page["state"] == "clean" and out["banner"].startswith("Read and backed up")
    assert not Path(res["staged"]).exists() and not Path(res["staged"]).with_suffix(".json").exists()
    (row,) = json.loads(api.radios())
    assert row["backups"] == 1 and row["state"] == "clean" and row["channels"] > 0 and row["last_read_text"]


def test_second_read_lists_candidate_with_hint_and_dedupes(api):
    rid = read_and_assign(api)
    again = json.loads(api.read(FakeDevice(read_script_with_detect()), None, None))
    (cand,) = again["candidates"]
    assert cand["id"] == rid and cand["name"] == "A" and cand["hint"] == "same channels as this read" and cand["last_read_text"]
    out = json.loads(api.assign(again["staged"], rid, ""))
    assert "unchanged since" in out["banner"] and json.loads(api.radios())[0]["backups"] == 1 and out["edits_kept"] is False
    assert not Path(again["staged"]).exists()


def test_assign_without_name_is_refused(api):
    res = json.loads(api.read(FakeDevice(read_script_with_detect()), None, None))
    with pytest.raises(Exception, match="Give the radio a name"):
        api.assign(res["staged"], "", "  ")


def test_cancel_stages_nothing(api):
    with pytest.raises(Exception, match="cancelled"):
        api.read(FakeDevice(read_script_with_detect()), None, FakeCancel(after=3))
    assert json.loads(api.unassigned()) == []
    assert list((api.APP_DIR / "backups").rglob("*.bin")) == []


def test_nothing_answers_message(api, silent_family):
    with pytest.raises(Exception, match="isn't answering"):
        api.read(FakeDevice([(None, None)] * 40), None, None)


class Unpluggable(FakeDevice):
    """A cable whose port cannot be opened (the Kotlin side throws)."""

    def open(self, baud):
        raise RuntimeError("java.io.IOException: open failed")


def test_port_that_will_not_open_is_a_cable_error_in_the_search(api):
    with pytest.raises(UserError) as e:
        api.read(Unpluggable([]), None, None, "Auto-detect")
    assert e.value.code == "cable_error" and "java" not in str(e.value)
    assert e.value.message == ("The cable stopped working during the search: open failed. "
                               "Unplug it, plug it back in and press Read again.")
    with pytest.raises(UserError) as e:
        api.read(Unpluggable([]), None, None, "BF-888SD", "Ch34x")
    assert e.value.code == "not_answering" and "java" not in str(e.value) and "(Ch34x)" in e.value.message


class FailsOnSecondOpen(FakeDevice):
    """A cable whose second open() of one search fails, as Android does when a device is reopened too quickly."""

    def __init__(self, *a, **kw):
        super().__init__(*a, **kw)
        self.opens = 0

    def open(self, baud):
        self.opens += 1
        if self.opens == 2:
            raise RuntimeError("java.io.IOException: The phone would not open the cable at 0x1a86")
        super().open(baud)


def test_a_cable_failing_during_the_search_is_a_cable_error_not_silence(api, silent_family):
    with pytest.raises(UserError) as e:
        api.read(FailsOnSecondOpen([(None, None)] * 40), None, None)
    assert e.value.code == "cable_error"
    assert e.value.message == ("The cable stopped working during the search: The phone would not open the cable. "
                               "Unplug it, plug it back in and press Read again.")
    assert "0x" not in e.value.message and "java" not in e.value.message


def test_not_answering_names_the_cable_label_or_none(api, silent_family):
    with pytest.raises(UserError) as e:
        api.read(FakeDevice([(None, None)] * 40), None, None, "Auto-detect", "Ch34x")
    assert e.value.code == "not_answering" and "The cable is fine (Ch34x), but" in e.value.message

    class Nameless(FakeDevice):
        name = ""
    with pytest.raises(UserError) as e:
        api.read(Nameless([(None, None)] * 40), None, None)
    assert "The cable is fine, but nothing on it replied." in e.value.message and "(" not in e.value.message


class Session(FakeDevice):
    """Counts USB sessions the way UsbSerialDevice does: open() only opens when no session is open."""

    def __init__(self, *a, **kw):
        super().__init__(*a, **kw)
        self.sessions = self.closes = 0
        self.live = False

    def open(self, baud):
        if not self.live:
            self.sessions += 1
            self.live = True
        super().open(baud)

    def close(self):
        self.closes += 1
        self.live = False
        super().close()


def test_a_found_radio_is_read_on_the_searchs_session(api):
    dev = Session(read_script_with_detect())
    json.loads(api.read(dev, None, None))
    assert dev.sessions == 1 and dev.closes == 1 and not dev.live


def test_a_progress_callback_failing_on_found_still_closes_the_session(api):
    """The search hands its open session over before "found" is reported: a callback that raises must not leave it open."""
    from walkie_programmer.core import messages

    def progress(cur, total, msg):
        if msg == messages.found(d888.Baofeng888SD.MODEL):
            raise RuntimeError("the screen went away")
    dev = Session(read_script_with_detect())
    with pytest.raises(RuntimeError):
        api.read(dev, progress, None)
    assert dev.sessions == 1 and not dev.live and dev.closes >= 1


def test_radio_that_stops_answering_mid_read_says_so(api):
    script = read_script_with_detect()[:len(SEARCH_FIRST) + 2 + 14] + [(None, None)] * 40
    with pytest.raises(UserError) as e:
        api.read(FakeDevice(script), None, None)
    assert e.value.code == "stopped_answering"
    assert e.value.message == "The BF-888SD stopped answering while it was being read. Check the plug, then press Read again."
    assert json.loads(api.unassigned()) == []


class CancelDuringRead:
    """Turns cancelled once the device is past the detection frames and a few read frames."""

    def __init__(self, device, after):
        self.device, self.after = device, after

    def isCancelled(self):  # noqa: N802 - Kotlin name
        return self.device.pos > self.after


def test_cancel_during_the_read_itself_stages_nothing(api):
    dev = FakeDevice(read_script_with_detect())
    with pytest.raises(UserError) as e:
        api.read(dev, None, CancelDuringRead(dev, 2 + 14))
    assert e.value.code == "cancelled" and 2 + 14 < dev.pos < len(dev.script)
    assert json.loads(api.unassigned()) == [] and list((api.APP_DIR / "backups").rglob("*.bin")) == []


def test_detection_progress_is_plain(api):
    prog = Progress()
    api.read(FakeDevice(read_script_with_detect()), prog, None)
    texts = [m for _, _, m in prog.calls]
    assert "Looking for the radio: Baofeng GMSK" in texts and not any(t.startswith("Detecting") for t in texts)


def test_unknown_radio_message_is_plain(api):
    with pytest.raises(UserError) as e:
        api.radio_page("nope")
    assert e.value.code == "radio_unknown" and e.value.message == "That radio is no longer in your list."
    assert str(e.value) == "[radio_unknown] That radio is no longer in your list."


def test_radio_with_an_undecodable_backup_is_listed_as_unreadable(api):
    good = read_and_assign(api, "Good")
    bad = read_and_assign(api, "Bad")
    api.WORKSPACE.forget(bad)  # no working copy: the radio opens from its latest backup
    api.HISTORY.latest(bad).path.write_bytes(b"garbage" * 10)
    rows = {r["id"]: r for r in json.loads(api.radios())}
    assert set(rows) == {good, bad} and rows[good]["state"] == "clean" and rows[good]["banner"] == ""
    assert rows[bad]["state"] == "unreadable" and rows[bad]["channels"] == 0
    assert rows[bad]["banner"] == "This radio's files can't be read. Delete it, or restore one of its backups."
    targets = {t["id"]: t for t in json.loads(api.copy_targets(good))}
    assert targets[bad]["state"] == "unreadable" and targets[bad]["has_image"] is False
    with pytest.raises(Exception, match="files can't be read") as e:
        api.radio_page(bad)
    assert e.value.code == "radio_unreadable"


def test_user_error_shape():
    e = UserError("no_backup", "This radio has no backup yet.")
    assert str(e) == "[no_backup] This radio has no backup yet." and e.args == ("no_backup", "This radio has no backup yet.")
    assert e.code == "no_backup" and e.message == "This radio has no backup yet."


def test_api_errors_carry_codes(api, tmp_path, silent_family):
    def code(fn, *args):
        with pytest.raises(UserError) as e:
            fn(*args)
        assert not e.value.message.startswith("[") and e.value.message
        return e.value.code

    rid = read_and_assign(api)
    bare = api.REGISTRY.add("Bare", "BF-888SD").id
    assert code(api.read, FakeDevice(read_script_with_detect()), None, FakeCancel(cancelled=True)) == "cancelled"
    assert code(api.read, FakeDevice([(None, None)] * 40), None, None) == "not_answering"
    assert code(api.rename, rid, " ") == "name_required"
    assert code(api.restore_backup, rid, "nowhere.bin") == "backup_missing"
    assert code(api.discard_edits, bare) == "no_backup"
    assert code(api.first_free, bare) == "no_backup"
    assert code(api.radio_page, bare) == "no_backup"
    assert code(api.edit_channel, rid, 1, json.dumps({"rx_hz": 5})) == "invalid_channel"
    assert code(api.bulk_edit, rid, "[]", json.dumps({"rx_tone": "banana"})) == "invalid_channel"
    project_file = tmp_path / "p.json"
    project_file.write_text("[]")
    assert code(api.open_file, str(project_file)) == "project_not_supported"
    junk = tmp_path / "junk.walkie"
    junk.write_bytes(b"nope")
    assert code(api.import_package, str(junk)) == "package_unreadable"
    assert code(api.write, FakeDevice(identified(b"\x00\x00\x02\x05")), rid, None, None) == "wrong_radio"


def test_radio_page_trims_rows_and_lists_backups(api):
    rid = read_and_assign(api)
    page = json.loads(api.radio_page(rid))
    assert page["model"] == "BF-888SD" and page["channel_count"] >= len(page["rows"]) > 0
    assert page["banner"].startswith("Read and backed up")
    (backup,) = page["backups"]
    assert backup["kind"] == "read" and backup["same_as_text"] == "" and backup["channels"] > 0 and Path(backup["path"]).exists()


def test_radio_page_carries_editor_limits(api):
    page = json.loads(api.radio_page(read_and_assign(api)))
    assert page["name_length"] == d888.Baofeng888SD.NAME_LENGTH
    assert page["power_levels"] == list(d888.Baofeng888SD.POWER_LEVELS)
    assert page["bands"] == [list(b) for b in d888.Baofeng888SD.BANDS] and page["bands"]


def test_restore_backup_loads_without_writing(api):
    rid = read_and_assign(api)
    path = json.loads(api.radio_page(rid))["backups"][0]["path"]
    banner = api.restore_backup(rid, path)
    assert banner.startswith("Loaded the backup from") and "Press Write to A to put it on the radio." in banner
    page = json.loads(api.radio_page(rid))
    assert page["state"] == "loaded" and page["banner"] == "Loaded, not written."
    with pytest.raises(UserError, match="no longer there"):
        api.restore_backup(rid, path + ".gone")


def test_last_backup_cannot_be_deleted(api):
    rid = read_and_assign(api)
    only = json.loads(api.radio_page(rid))["backups"][0]["path"]
    with pytest.raises(UserError, match="A has only this backup. Read the radio again") as e:
        api.delete_backup(rid, only)
    assert e.value.code == "last_backup" and len(api.HISTORY.entries(rid)) == 1
    edited = edit_channel_1(api, rid)
    json.loads(api.write(FakeDevice(write_script_full(edited, edited)), rid, None, None))
    backups = json.loads(api.radio_page(rid))["backups"]
    assert len(backups) == 3  # the first read, before-write, the verify read
    for old in backups[1:]:
        api.delete_backup(rid, old["path"])
    left = json.loads(api.radio_page(rid))["backups"]
    assert [b["path"] for b in left] == [backups[0]["path"]]
    with pytest.raises(UserError) as e:
        api.delete_backup(rid, left[0]["path"])
    assert e.value.code == "last_backup"


def test_rename_returns_new_name(api):
    rid = read_and_assign(api)
    assert api.rename(rid, "  Kitchen  ") == "Kitchen"
    assert json.loads(api.radio_page(rid))["name"] == "Kitchen"
    with pytest.raises(UserError, match="Give the radio a name"):
        api.rename(rid, " ")


def test_assign_refuses_a_radio_of_another_model(api):
    rid = read_and_assign(api)
    api.REGISTRY.get(rid).model = "UV-17 Pro"
    res = json.loads(api.read(FakeDevice(read_script_with_detect()), None, None))
    with pytest.raises(UserError, match="This read is a BF-888SD, but A is a UV-17 Pro"):
        api.assign(res["staged"], rid, "")
    assert Path(res["staged"]).exists()


def test_read_keeps_unwritten_edits_when_unchanged(api):
    rid = seeded_radio(api)
    edit_channel_1(api, rid)
    again = json.loads(api.read(FakeDevice(read_script_with_detect()), None, None))
    (cand,) = again["candidates"]
    assert cand["state"] == "edited"
    out = json.loads(api.assign(again["staged"], rid, ""))
    assert out["edits_kept"] is True and "unchanged since" in out["banner"] and "Your unwritten edits are still here." in out["banner"]
    page = json.loads(api.radio_page(rid))
    assert page["state"] == "edited" and page["rows"][0]["channel"]["rx_hz"] == 446_006_250 and len(page["backups"]) == 1


def test_read_keeps_unwritten_edits_when_radio_differs(api):
    rid = seeded_radio(api)
    edited = edit_channel_1(api, rid)
    api.edit_channel(rid, 2, json.dumps({"rx_hz": 446_018_750}))
    other = SEARCH_FIRST + identified(b"\x00\x01\x02\x18") + read_script_for(edited)
    again = json.loads(api.read(FakeDevice(other), None, None))
    out = json.loads(api.assign(again["staged"], rid, ""))
    assert out["edits_kept"] is True and out["banner"].startswith("Read and backed up") and "Discard edits" in out["banner"]
    page = json.loads(api.radio_page(rid))
    assert page["state"] == "edited" and page["rows"][1]["channel"]["rx_hz"] == 446_018_750 and len(page["backups"]) == 2


# --- write ----------------------------------------------------------------------

def seeded_radio(api, name="Arjun's BF-888SD"):
    return read_and_assign(api, name)


def edit_channel_1(api, rid):
    """Put channel 1 on 446.00625 MHz in the working copy; returns the bytes that will be written."""
    channels = api.WORKSPACE.channels(rid)
    channels[0].rx_hz = channels[0].tx_hz = 446_006_250
    api.WORKSPACE.update(rid, channels)
    return api.WORKSPACE.encoded(rid).data


def write_script_full(edited: bytes, readback: bytes):
    return identified(b"\x00\x01\x02\x18") + write_script(edited, readback)


def test_write_runs_backup_write_verify_and_clears_edits(api):
    rid = seeded_radio(api)
    edited = edit_channel_1(api, rid)
    assert edited != FACTORY and json.loads(api.radio_page(rid))["state"] == "edited"
    prog = Progress()
    dev = FakeDevice(write_script_full(edited, edited))
    rep = json.loads(api.write(dev, rid, prog, None))
    assert rep["ok"] and rep["mismatch"] == [] and rep["banner"].startswith("Verified:") and rep["backup_time_text"] and dev.finished()
    assert [m for _, _, m in prog.calls if m.startswith("Step")][:3] == ["Step 1 of 3: backing up", "Step 2 of 3: writing", "Step 3 of 3: verifying"]
    page = json.loads(api.radio_page(rid))
    assert [e["kind"] for e in page["backups"]][:2] == ["read", "before-write"] and page["state"] == "clean"
    assert page["rows"][0]["channel"]["rx_hz"] == 446_006_250
    before = [e for e in api.HISTORY.entries(rid) if e.kind == "before-write"]
    assert len(before) == 1 and api.HISTORY.load(before[0]).data == FACTORY


def test_write_refuses_wrong_native_model(api):
    rid = seeded_radio(api)
    with pytest.raises(Exception, match="is a BF-V12D, not Arjun's BF-888SD"):
        api.write(FakeDevice(identified(b"\x00\x00\x02\x05")), rid, None, None)


def test_write_mismatch_keeps_edits_and_reports_channels(api):
    rid = seeded_radio(api)
    edited = edit_channel_1(api, rid)
    rep = json.loads(api.write(FakeDevice(write_script_full(edited, FACTORY)), rid, None, None))
    assert not rep["ok"] and rep["mismatch"] == [1] and rep["banner"].startswith("1 channel reads back differently: 1.")
    page = json.loads(api.radio_page(rid))
    assert page["state"] == "edited" and page["rows"][0]["channel"]["rx_hz"] == 446_006_250


def test_wrong_model_adds_no_backup_and_sends_nothing_more(api):
    rid = seeded_radio(api)
    dev = FakeDevice(identified(b"\x00\x00\x02\x05"))
    with pytest.raises(Exception, match="not Arjun's BF-888SD"):
        api.write(dev, rid, None, None)
    assert dev.pos == 4 and [e.kind for e in api.HISTORY.entries(rid)] == ["read"]


def test_mismatch_keeps_backup_and_dedupes_identical_read_back(api):
    rid = seeded_radio(api)
    edited = edit_channel_1(api, rid)
    rep = json.loads(api.write(FakeDevice(write_script_full(edited, FACTORY)), rid, None, None))
    assert rep["backup_time_text"]
    kinds = [e["kind"] for e in json.loads(api.radio_page(rid))["backups"]]
    assert kinds == ["before-write", "read"]  # the read-back equals the first read, so dedupe adds no entry


class CancelAfterBackup:
    """Turns cancelled once the backup read's last frame has gone out."""

    def __init__(self, device, frames):
        self.device, self.frames = device, frames

    def isCancelled(self):  # noqa: N802 - Kotlin name
        return self.device.pos >= self.frames


def test_cancel_before_writing_leaves_radio_untouched(api):
    rid = seeded_radio(api)
    edit_channel_1(api, rid)
    script = identified(b"\x00\x01\x02\x18") + read_script_for(FACTORY)
    dev = FakeDevice(script)
    with pytest.raises(Exception, match="cancelled"):
        api.write(dev, rid, None, CancelAfterBackup(dev, len(script)))
    assert dev.pos == len(script)  # nothing past the backup read was sent, so no write frame
    assert [e.kind for e in api.HISTORY.entries(rid)] == ["before-write", "read"] and json.loads(api.radio_page(rid))["state"] == "edited"


def test_non_native_driver_failed_backup_read_says_not_responding(api, monkeypatch):
    rid = seeded_radio(api)
    monkeypatch.setattr(registry, "is_native", lambda cls: False)
    with pytest.raises(Exception, match="doesn't respond as Arjun's BF-888SD"):
        api.write(FakeDevice([(None, None)] * 40), rid, None, None)
    assert [e.kind for e in api.HISTORY.entries(rid)] == ["read"]


def test_failed_verify_read_says_not_verified_and_keeps_edits(api):
    rid = seeded_radio(api)
    edited = edit_channel_1(api, rid)
    script = write_script_full(edited, FACTORY)[:-len(read_script_for(FACTORY))] + [(None, None)] * 40
    with pytest.raises(Exception, match="not verified"):
        api.write(FakeDevice(script), rid, None, None)
    assert json.loads(api.radio_page(rid))["state"] == "edited" and any(e.kind == "before-write" for e in api.HISTORY.entries(rid))


def test_encode_error_is_invalid_channel_before_any_link_opens(api, monkeypatch):
    from walkie_programmer.core.driver import RadioError
    rid = seeded_radio(api)
    edit_channel_1(api, rid)

    def refuse(radio_id):
        raise RadioError("channel 3: this radio does not support tone mode DTCS")
    monkeypatch.setattr(api.WORKSPACE, "encoded", refuse)
    dev = FakeDevice([])
    with pytest.raises(UserError) as e:
        api.write(dev, rid, None, None)
    assert e.value.code == "invalid_channel" and e.value.message == "channel 3: this radio does not support tone mode DTCS"
    assert dev.opened_baud is None and [x.kind for x in api.HISTORY.entries(rid)] == ["read"]


def test_write_to_a_port_that_will_not_open_says_not_responding(api):
    rid = seeded_radio(api)
    edit_channel_1(api, rid)
    with pytest.raises(UserError) as e:
        api.write(Unpluggable([]), rid, None, None)
    assert e.value.code == "not_responding" and "java" not in str(e.value)


def test_native_backup_read_failure_says_not_responding(api):
    rid = seeded_radio(api)
    edit_channel_1(api, rid)
    script = identified(b"\x00\x01\x02\x18") + [(None, None)] * 40
    with pytest.raises(UserError) as e:
        api.write(FakeDevice(script), rid, None, None)
    assert e.value.code == "not_responding" and "doesn't respond as Arjun's BF-888SD" in e.value.message
    assert [x.kind for x in api.HISTORY.entries(rid)] == ["read"]


def test_radio_that_stops_answering_mid_write_says_interrupted(api):
    rid = seeded_radio(api)
    edited = edit_channel_1(api, rid)
    head = 2 + len(read_script_for(FACTORY)) + len(session_script()) + 4 + 3  # detect, backup read, write handshake, 3 blocks
    script = write_script_full(edited, edited)[:head] + [(None, None)] * 40
    with pytest.raises(UserError, match="interrupted") as e:
        api.write(FakeDevice(script), rid, None, None)
    assert e.value.code == "write_interrupted"
    assert [x.kind for x in api.HISTORY.entries(rid)] == ["before-write", "read"] and json.loads(api.radio_page(rid))["state"] == "edited"


def test_any_failure_after_the_backup_says_what_happened(api, monkeypatch):
    rid = seeded_radio(api)
    edited = edit_channel_1(api, rid)

    def boom(*args, **kwargs):
        raise RuntimeError("java.io.IOException: USB gone")
    monkeypatch.setattr(d888.Baofeng888SD, "write", boom)
    with pytest.raises(UserError) as e:
        api.write(FakeDevice(write_script_full(edited, edited)), rid, None, None)
    assert e.value.code == "write_interrupted" and "USB gone" in e.value.message and "java.io" not in e.value.message
    monkeypatch.undo()

    real_read, calls = d888.Baofeng888SD.read, []

    def read_once(self, *args, **kwargs):
        calls.append(1)
        if len(calls) > 1:
            raise RuntimeError("java.io.IOException: USB gone")
        return real_read(self, *args, **kwargs)
    monkeypatch.setattr(d888.Baofeng888SD, "read", read_once)
    with pytest.raises(UserError) as e:
        api.write(FakeDevice(write_script_full(edited, edited)), rid, None, None)
    assert e.value.code == "written_not_verified" and json.loads(api.radio_page(rid))["state"] == "edited"


# --- editing and copy -----------------------------------------------------------

M13_MODEL = "M-13 Pro (UV-5RM Plus / 5RM)"


def seeded_m13(api, name="Arjun's M-13 Pro"):
    from walkie_programmer.core.driver import RadioImage
    from walkie_programmer.formats import chirp_img
    rid = api.REGISTRY.add(name, M13_MODEL).id
    data, meta = chirp_img.read(Path("tests/fixtures/m13pro_chirp_5rm.img"))
    api.WORKSPACE.set_image(rid, RadioImage(M13_MODEL, data, meta), "backup")
    return rid


def test_edit_channel_changes_rx_and_marks_edited(api):
    rid = seeded_radio(api)
    row = json.loads(api.edit_channel(rid, 1, json.dumps({"rx_hz": 446_006_250})))
    assert row["number"] == 1 and row["rx"] == "446.00625" and api.WORKSPACE.channels(rid)[0].rx_hz == 446_006_250
    assert json.loads(api.radio_page(rid))["state"] == "edited"


def test_edit_channel_invalid_rx_is_a_plain_error(api):
    rid = seeded_radio(api)
    with pytest.raises(UserError) as e:
        api.edit_channel(rid, 1, json.dumps({"rx_hz": 5}))
    assert "Traceback" not in str(e.value) and "Error:" not in str(e.value) and str(e.value)


def test_clear_channels(api):
    rid = seeded_radio(api)
    assert api.clear_channels(rid, "[1, 2]") == 2
    channels = api.WORKSPACE.channels(rid)
    assert channels[0] is None and channels[1] is None and channels[2] is not None
    assert json.loads(api.radio_page(rid))["state"] == "edited"


def test_bulk_edit_power_low_on_all(api):
    rid = seeded_radio(api)
    used = sum(c is not None for c in api.WORKSPACE.channels(rid))
    assert json.loads(api.bulk_edit(rid, "[]", json.dumps({"power": "Low"}))) == used
    assert {c.power for c in api.WORKSPACE.channels(rid) if c} == {"Low"}


def test_move_channels_preview_then_apply(api):
    rid = seeded_radio(api)
    api.clear_channels(rid, "[16]")  # make room: the 888SD factory image uses all 16
    assert api.first_free(rid) == 16
    free = 16
    out = json.loads(api.move_channels(rid, "[1]", free, True))
    assert out["applied"] is False and api.WORKSPACE.channels(rid)[0] is not None and api.WORKSPACE.channels(rid)[15] is None
    first_rx = api.WORKSPACE.channels(rid)[0].rx_hz
    out = json.loads(api.move_channels(rid, "[1]", free, False))
    after = api.WORKSPACE.channels(rid)
    assert out["applied"] is True and after[0] is None and after[free - 1].rx_hz == first_rx
    assert json.loads(api.radio_page(rid))["state"] == "edited"


def test_copy_one_selected_copies_one_and_all_when_none(api):
    src = seeded_radio(api, "Arjun's BF-888SD")
    dst = seeded_m13(api, "Arjun's M-13 Pro")
    one = json.loads(api.copy_preview(src, dst, "[2]", 23, "888SD-"))
    assert one["count"] == 1 and one["first"] == 23 == one["last"]
    allc = json.loads(api.copy_preview(src, dst, "[]", 23, "888SD-"))
    assert allc["count"] == 16 and allc["last"] == 38 and sum("GMSK" in n for n in allc["notes"]) == 6
    assert allc["banner"] == "" and json.loads(api.radio_page(dst))["state"] == "clean"
    done = json.loads(api.copy_apply(src, dst, "[]", 23, "888SD-"))
    assert done["banner"] == "16 channels copied in. Press Write to Arjun's M-13 Pro when the target radio is plugged in."
    assert json.loads(api.radio_page(dst))["state"] == "edited"


def test_default_prefix_comes_from_the_name(api):
    rid = seeded_radio(api, "Abrar's BF-V12D")
    assert api.default_prefix(rid) == "Abrar-"
    assert api.default_prefix(seeded_radio(api, "Yellow radio")) == "Yellow-"


def test_copy_targets_lists_the_other_radios(api):
    src = seeded_radio(api, "Arjun's BF-888SD")
    dst = seeded_m13(api, "Arjun's M-13 Pro")
    bare = api.REGISTRY.add("Bare", M13_MODEL).id
    targets = {t["id"]: t for t in json.loads(api.copy_targets(src))}
    assert set(targets) == {dst, bare}
    assert targets[dst]["has_image"] is True and targets[bare]["has_image"] is False
    assert targets[dst]["name"] == "Arjun's M-13 Pro" and targets[dst]["model"] == M13_MODEL


# ---------------------------------------------------------------------------- files and sharing

def test_open_file_goes_through_assign_without_a_backup(api):
    from tests.test_android_api import M13_IMG
    res = json.loads(api.open_file(str(M13_IMG)))
    assert res["source"] == "file:m13pro_chirp_5rm.img" and res["suggested_name"]
    out = json.loads(api.assign(res["staged"], "", "Arjun's M-13 Pro"))
    page = json.loads(api.radio_page(out["radio_id"]))
    assert page["state"] == "loaded" and page["backups"] == [] and out["banner"].startswith("Loaded from")
    assert not Path(res["staged"]).exists()


def test_opened_file_is_never_a_backup(api):
    from tests.test_android_api import M13_IMG
    res = json.loads(api.open_file(str(M13_IMG)))
    pending = api.APP_DIR / "pending"
    assert Path(res["staged"]).parent == pending and Path(res["staged"]).exists()
    assert json.loads(api.unassigned()) == []
    rid = seeded_m13(api)
    with pytest.raises(UserError, match="opened from disk") as e:
        api.adopt(res["staged"], rid)
    assert e.value.code == "not_a_backup" and Path(res["staged"]).exists() and len(api.HISTORY.entries(rid)) == 0
    api.init(str(api.APP_DIR))
    assert list(pending.iterdir()) == []


def test_adopt_gives_an_unassigned_read_to_a_radio(api):
    staged = json.loads(api.read(FakeDevice(read_script_with_detect()), None, None))["staged"]
    (row,) = json.loads(api.unassigned())
    assert row["path"] == staged and row["model"] == "BF-888SD"
    rid = api.REGISTRY.add("Kitchen", "BF-888SD").id
    assert api.adopt(staged, rid).startswith("Read and backed up")
    (entry,) = api.HISTORY.entries(rid)
    side = json.loads(entry.path.with_suffix(".json").read_text(encoding="utf-8"))
    assert side["radio_name"] == "Kitchen" and side["kind"] == "read" and entry.kind == "read"
    assert json.loads(api.unassigned()) == [] and not Path(staged).exists()
    assert json.loads(api.radio_page(rid))["state"] == "clean"


def test_adopt_refuses_a_read_of_another_model(api):
    from walkie_programmer.core.driver import RadioImage
    from walkie_programmer.formats import chirp_img
    data, meta = chirp_img.read(Path("tests/fixtures/m13pro_chirp_5rm.img"))
    staged = api.HISTORY.stage(RadioImage(M13_MODEL, data, meta))
    rid = seeded_radio(api)
    with pytest.raises(UserError, match="This read is a M-13") as e:
        api.adopt(str(staged), rid)
    assert e.value.code == "wrong_radio_for_file" and staged.exists() and staged.with_suffix(".json").exists()
    assert len(api.HISTORY.entries(rid)) == 1


def test_adopt_and_assign_accept_only_staged_files(api, tmp_path):
    rid = seeded_radio(api)
    backup = str(api.HISTORY.latest(rid).path)
    outside = tmp_path / "elsewhere.bin"
    outside.write_bytes(FACTORY)
    for path in (backup, str(outside), str(api.APP_DIR / "backups" / "unassigned" / "gone.bin")):
        for call in (lambda: api.adopt(path, rid), lambda: api.assign(path, rid, "")):
            with pytest.raises(UserError) as e:
                call()
            assert e.value.code == "backup_missing"
    assert Path(backup).exists() and outside.exists() and len(api.HISTORY.entries(rid)) == 1


def test_open_file_of_unknown_model_asks_for_the_model(api, tmp_path):
    odd = tmp_path / "mystery.bin"
    odd.write_bytes(bytes(123))
    with pytest.raises(UserError) as e:
        api.open_file(str(odd))
    assert e.value.code == "file_model_unknown"
    assert e.value.message == "The app can't tell which radio this file is for. Choose the model and try again."


def test_save_img_without_chirp_format_is_plain(api, tmp_path):
    rid = seeded_radio(api)
    with pytest.raises(UserError) as e:
        api.save_img(rid, str(tmp_path / "x.img"))
    assert e.value.code == "no_chirp_format" and e.value.message == "BF-888SD has no CHIRP .img format; save a .bin instead."


def test_open_file_refuses_project_files(api, tmp_path):
    p = tmp_path / "x.json"
    p.write_text("[]")
    with pytest.raises(UserError, match="Project files are opened radio by radio"):
        api.open_file(str(p))


def test_import_csv_marks_working_copy_loaded(api, tmp_path):
    rid = read_and_assign(api)
    csv = tmp_path / "in.csv"
    api.export_csv(rid, str(csv))
    assert json.loads(api.import_csv(rid, str(csv), True))["applied"] is False
    assert json.loads(api.radio_page(rid))["state"] == "clean"
    assert json.loads(api.import_csv(rid, str(csv), False))["applied"] is True
    assert json.loads(api.radio_page(rid))["state"] == "loaded"


def test_share_radio_writes_a_walkie_that_imports_again(api, tmp_path):
    rid = read_and_assign(api, "Kitchen")
    path = Path(api.share_radio(rid, str(tmp_path / "out"), "Arjun's phone"))
    assert path.exists() and path.suffix == ".walkie"
    got = json.loads(api.import_package(str(path)))
    assert got["name"] == "Kitchen (from Arjun's phone)"
    assert got["banner"] == "Received " + got["name"] + ". It's in your radios now."
    page = json.loads(api.radio_page(got["radio_id"]))
    assert page["state"] == "clean" and page["backups"][0]["kind"] == "received"
    found = json.loads(api.find_saved(json.dumps([str(tmp_path / "out")])))
    assert len(found) == 1 and found[0]["kind"] == "walkie" and found[0]["already"] is True


def test_share_backup_takes_the_sender_and_defaults_to_the_device(api, tmp_path):
    import platform
    rid = read_and_assign(api, "Kitchen")
    backup = json.loads(api.radio_page(rid))["backups"][0]["path"]
    named = json.loads(api.import_package(api.share_backup(rid, backup, str(tmp_path / "a"), "Abrar")))
    assert named["name"] == "Kitchen (from Abrar)"
    plain = json.loads(api.import_package(api.share_backup(rid, backup, str(tmp_path / "b"))))
    assert plain["name"] == "Kitchen (from " + (platform.node() or "this device") + ")"


def test_describe_saved_returns_one_file_or_null(api, tmp_path):
    rid = read_and_assign(api, "Kitchen")
    path = api.share_radio(rid, str(tmp_path / "out"), "me")
    got = json.loads(api.describe_saved(path))
    assert got["kind"] == "walkie" and got["name"] == "Kitchen" and got["already"] is True and got["path"] == path
    assert api.describe_saved(str(tmp_path / "nothing.walkie")) == "null"


def test_other_backups_lists_flat_and_unassigned_and_adopt_other_moves_them(api):
    from walkie_programmer.core.driver import RadioImage
    flat = RadioImage("BF-888SD", FACTORY).save(api.HISTORY.root, "BF-888SD_20261124-181059")  # old flat layout
    res = json.loads(api.read(FakeDevice(read_script_with_detect()), None, None))             # leaves an unassigned staged read
    others = json.loads(api.other_backups())
    assert {o["kind"] for o in others} == {"flat", "unassigned"} and any(o["path"] == str(flat) for o in others)
    rid = seeded_radio(api, "Arjun's BF-888SD")
    out = json.loads(api.adopt_other(str(flat), rid))
    # adopt_other always keeps the file, even when identical
    assert out["radio_id"] == rid and not flat.exists() and len(json.loads(api.radio_page(rid))["backups"]) == 2
    with pytest.raises(Exception, match="wrong_radio_for_file|is a BF-888SD"):
        api.adopt_other(res["staged"], seeded_m13(api, "M"))


def test_unassigned_skips_a_corrupt_sidecar(api):
    res = json.loads(api.read(FakeDevice(read_script_with_detect()), None, None))
    Path(res["staged"]).with_suffix(".json").write_text("{not json")
    assert json.loads(api.unassigned()) == []           # skipped, not raised


def test_delete_other_removes_the_pair_and_refuses_other_paths(api, tmp_path):
    from walkie_programmer.core.driver import RadioImage
    flat = RadioImage("BF-888SD", FACTORY).save(api.HISTORY.root, "BF-888SD_20261124-181059")
    assert api.delete_other(str(flat)) is None
    assert not flat.exists() and not flat.with_suffix(".json").exists()
    outside = tmp_path / "elsewhere.bin"
    outside.write_bytes(b"x")
    with pytest.raises(Exception, match="backup_missing"):
        api.delete_other(str(outside))
    assert outside.exists()


def test_opening_a_file_into_a_radio_with_unwritten_edits_asks_first(api, tmp_path):
    from walkie_programmer.core.driver import RadioImage
    rid = seeded_radio(api, "Kitchen")
    edit_channel_1(api, rid)
    saved = RadioImage("BF-888SD", FACTORY).save(tmp_path, "kitchen-copy")
    res = json.loads(api.open_file(str(saved)))
    with pytest.raises(UserError) as e:
        api.assign(res["staged"], rid, "")
    assert e.value.code == "edits_would_be_replaced"
    assert e.value.message == "Kitchen has unwritten edits. Open the file anyway to replace them, or write the radio first."
    page = json.loads(api.radio_page(rid))
    assert Path(res["staged"]).exists() and page["state"] == "edited" and page["rows"][0]["channel"]["rx_hz"] == 446_006_250
    out = json.loads(api.assign(res["staged"], rid, "", True))
    page = json.loads(api.radio_page(rid))
    assert out["banner"] == "Loaded from kitchen-copy.bin, not written." and page["state"] == "loaded"
    assert page["rows"][0]["channel"]["rx_hz"] != 446_006_250 and not Path(res["staged"]).exists()


def test_a_read_into_a_radio_with_unwritten_edits_is_not_refused(api):
    rid = seeded_radio(api)
    edit_channel_1(api, rid)
    again = json.loads(api.read(FakeDevice(read_script_with_detect()), None, None))
    assert json.loads(api.assign(again["staged"], rid, ""))["edits_kept"] is True
    clean = seeded_radio(api, "Clean")
    from walkie_programmer.core.driver import RadioImage
    staged = api.HISTORY.stage(RadioImage("BF-888SD", FACTORY, {"source_file": "x.bin"}), api.APP_DIR / "pending")
    assert json.loads(api.assign(str(staged), clean, ""))["banner"] == "Loaded from x.bin, not written."


def test_backups_kept_after_delete_radio_are_listed_as_orphans_and_can_be_adopted(api):
    gone = seeded_radio(api, "Garage")
    (kept,) = api.HISTORY.entries(gone)
    api.delete_radio(gone, False)
    (orphan,) = json.loads(api.other_backups())
    assert orphan == {"path": str(kept.path), "name": "Garage", "model": "BF-888SD", "time_text": orphan["time_text"], "kind": "orphan"}
    assert orphan["time_text"]
    rid = api.REGISTRY.add("Garage again", "BF-888SD").id
    out = json.loads(api.adopt_other(orphan["path"], rid))
    assert out["radio_id"] == rid and out["banner"].startswith("Read and backed up")
    assert len(api.HISTORY.entries(rid)) == 1 and json.loads(api.radio_page(rid))["state"] == "clean"
    assert json.loads(api.other_backups()) == [] and not (api.APP_DIR / "backups" / gone).exists()


def test_orphan_without_a_name_and_its_delete(api):
    gone = seeded_radio(api, "Shed")
    (kept,) = api.HISTORY.entries(gone)
    side = json.loads(kept.path.with_suffix(".json").read_text(encoding="utf-8"))
    side.pop("radio_name")
    kept.path.with_suffix(".json").write_text(json.dumps(side), encoding="utf-8")
    api.delete_radio(gone, False)
    (orphan,) = json.loads(api.other_backups())
    assert orphan["name"] == "Deleted radio" and orphan["kind"] == "orphan"
    assert api.delete_other(orphan["path"]) is None
    assert json.loads(api.other_backups()) == [] and not kept.path.exists() and not (api.APP_DIR / "backups" / gone).exists()


def test_delete_radio_with_its_backups_leaves_no_orphan_and_live_backups_are_not_other(api):
    gone = seeded_radio(api, "Garage")
    api.delete_radio(gone, True)
    live = seeded_radio(api, "Kitchen")
    assert json.loads(api.other_backups()) == []
    path = str(api.HISTORY.latest(live).path)
    for call in (lambda: api.delete_other(path), lambda: api.adopt_other(path, live)):
        with pytest.raises(UserError) as e:
            call()
        assert e.value.code == "backup_missing"
    assert Path(path).exists()


def test_a_bin_opened_from_find_saved_is_already_in_your_radios(api, tmp_path):
    from walkie_programmer.core.driver import RadioImage
    saved = tmp_path / "saved"
    RadioImage("BF-888SD", FACTORY).save(saved, "kitchen")
    assert not any(f["already"] for f in json.loads(api.find_saved(json.dumps([str(saved)]))))
    res = json.loads(api.open_file(str(saved / "kitchen.bin")))
    api.assign(res["staged"], "", "Kitchen")
    found = {Path(f["path"]).name: f["already"] for f in json.loads(api.find_saved(json.dumps([str(saved)])))}
    assert found["kitchen.bin"] is True


# --- the whole-search read: one family, several models ----------------------------------------------------

UV5R_MAGIC = b"\x50\xBB\xFF\x20\x12\x07\x25"
UV5R_IDENT = b"\xaa\x36\x74\x04\x00\x05\x20\xdd"
UV5R_MEMORY = bytearray((i * 7 + 3) & 0xFF for i in range(0x2000))
UV5R_MEMORY[0x1FCF] = 0     # no "dropped byte" on this radio: the legacy 0x40-block aux download


class UV5RRadio(FakeDevice):
    """A UV-5R behind the cable: speaks the clone exchange of chirp's uv5r driver, silent on anything else."""

    def __init__(self):
        super().__init__([])
        self.typed = b""
        self.after_ident = self.first_block = False

    def write(self, data, timeoutMs):  # noqa: N803
        data = bytes(data)
        self._chunks = []
        if len(data) == 4 and data[0] == ord("S"):                      # read a block
            addr, size = int.from_bytes(data[1:3], "big"), data[3]
            reply = b"" if self.first_block else b"\x06"
            self.first_block = False
            self._chunks = [reply + b"X" + data[1:4] + bytes(UV5R_MEMORY[addr:addr + size])]
        elif data == b"\x02":
            self._chunks = [UV5R_IDENT]
            self.after_ident = True
        elif data == b"\x06" and self.after_ident:                      # the second ack of the identification
            self._chunks = [b"\x06"]
            self.after_ident, self.first_block = False, True
        else:
            self.typed = (self.typed + data)[-len(UV5R_MAGIC):]
            if self.typed == UV5R_MAGIC:
                self._chunks = [b"\x06"]
                self.typed = b""


def test_read_auto_finds_uv5r_family_and_asks_for_the_model(api):
    prog = Progress()
    res = json.loads(api.read(UV5RRadio(), prog, None))
    assert set(res) == {"needs_model", "family", "models", "preferred", "question", "description", "staged"}
    assert res["needs_model"] is True and res["preferred"] == "CHIRP: Baofeng UV-5R"
    assert res["family"] == "Baofeng UV-5R family" and res["preferred"] in res["models"] and len(res["models"]) > 1
    assert all(m.startswith("CHIRP: ") for m in res["models"])
    assert res["question"] == "Several radios answer like this one (the Baofeng UV-5R family). Which one is it?"
    assert res["description"] == "" and res["staged"] == ""
    assert "Looking for the radio: Baofeng UV-5R family" in [m for _, _, m in prog.calls]
    assert json.loads(api.unassigned()) == []


def test_read_with_the_chosen_model_then_stages(api):
    from walkie_programmer.core.driver import RadioImage
    asked = json.loads(api.read(UV5RRadio(), None, None))
    res = json.loads(api.read(UV5RRadio(), None, None, model=asked["preferred"]))
    assert "needs_model" not in res and res["model"] == "CHIRP: Baofeng UV-5R"
    image = RadioImage.load(Path(res["staged"]))
    assert image.data == UV5R_IDENT + bytes(UV5R_MEMORY[:0x1800]) + bytes(UV5R_MEMORY[0x1EC0:])   # exactly the bytes the radio sent


def test_read_auto_with_one_model_stages_with_the_family_named(api, monkeypatch):
    from walkie_programmer.core import detect, readflow
    from walkie_programmer.core.driver import RadioImage
    cls = registry.get_driver("CHIRP: Baofeng UV-5R")
    monkeypatch.setattr(api, "find_radio", lambda *a, **k: detect.Found(
        cls, "x", "Baofeng UV-5R (Baofeng UV-5R family)", [], "Baofeng UV-5R", "Baofeng UV-5R family"))
    monkeypatch.setattr(cls, "read", lambda self, progress=None: RadioImage(cls.MODEL, b"\x01" * 16, {}))
    monkeypatch.setattr(readflow.time, "sleep", lambda s: None)
    res = json.loads(api.read(FakeDevice([]), None, None))
    assert res["description"] == "Baofeng UV-5R, a radio of the Baofeng UV-5R family" and res["staged"]


def test_read_auto_stages_the_model_the_radio_names(api, monkeypatch):
    from walkie_programmer.core import detect, readflow
    from walkie_programmer.core.driver import RadioImage
    cls = registry.get_driver("CHIRP: Baofeng UV-5R Mini")
    monkeypatch.setattr(api, "find_radio", lambda *a, **k: detect.Found(
        cls, "UV-17Pro family 'PROGRAMCOLORPROU'", "Baofeng UV-5R Mini (Baofeng UV-17 Pro family)", [],
        "Baofeng UV-5R Mini", "Baofeng UV-17 Pro family"))
    monkeypatch.setattr(cls, "read", lambda self, progress=None: RadioImage(cls.MODEL, b"\x01" * 16, {}))
    monkeypatch.setattr(readflow.time, "sleep", lambda s: None)
    res = json.loads(api.read(FakeDevice([]), None, None))
    assert "needs_model" not in res and res["model"] == "CHIRP: Baofeng UV-5R Mini"
    assert res["description"] == "Baofeng UV-5R Mini, a radio of the Baofeng UV-17 Pro family" and res["staged"]


def test_read_after_the_search_settles_and_retries_on_a_fresh_session(api, monkeypatch):
    from walkie_programmer.core import detect, readflow
    from walkie_programmer.core.driver import RadioError, RadioImage
    cls = registry.get_driver("CHIRP: Baofeng UV-5R Mini")
    events, sleeps = [], []
    monkeypatch.setattr(api, "find_radio", lambda *a, **k: detect.Found(
        cls, "UV-17Pro family 'PROGRAMCOLORPROU'", "Baofeng UV-5R Mini (Baofeng UV-17 Pro family)", [],
        "Baofeng UV-5R Mini", "Baofeng UV-17 Pro family"))
    monkeypatch.setattr(readflow.time, "sleep", sleeps.append)
    real_close = api._close_device
    monkeypatch.setattr(api, "_close_device", lambda device: (events.append("close session"), real_close(device)))

    def read(self, progress=None):
        events.append("read")
        if events.count("read") == 1:
            raise RadioError("Radio did not respond")   # the handshake right after the search: nothing came back
        progress(16, 16, "Reading")
        return RadioImage(cls.MODEL, bytes(16), {})
    monkeypatch.setattr(cls, "read", read)
    prog = Progress()
    res = json.loads(api.read(FakeDevice([]), prog, None))
    assert res["staged"] and res["description"] == "Baofeng UV-5R Mini, a radio of the Baofeng UV-17 Pro family"
    # "close session" is read_after_search's close_session; the first attempt's own (owning) link closed the device too
    assert events == ["read", "close session", "read"]
    assert sum(t for t in sleeps if t == readflow.SLICE) == 6.0   # two 3 s settles in slices (AndroidLink also pauses 0.05 s)
    assert "Giving the radio a moment" in [m for _, _, m in prog.calls]


def test_read_after_the_search_that_fails_twice_stopped_answering(api, monkeypatch):
    from walkie_programmer.core import detect, readflow
    from walkie_programmer.core.driver import RadioError
    cls = registry.get_driver("CHIRP: Baofeng UV-5R Mini")
    monkeypatch.setattr(api, "find_radio", lambda *a, **k: detect.Found(cls, "x", "d", [], "Baofeng UV-5R Mini", "f"))
    monkeypatch.setattr(readflow.time, "sleep", lambda s: None)

    def read(self, progress=None):
        raise RadioError("Radio did not respond")
    monkeypatch.setattr(cls, "read", read)
    with pytest.raises(UserError) as e:
        api.read(FakeDevice([]), None, None)
    assert e.value.code == "stopped_answering"


class CancelOnceSettling:
    """Cancel turns true once the settle has slept once."""

    def __init__(self, sleeps):
        self.sleeps = sleeps

    def isCancelled(self):  # noqa: N802 - Kotlin name
        return bool(self.sleeps)


def test_a_cancel_during_the_settle_closes_the_handed_over_session(api, monkeypatch):
    from walkie_programmer.core import detect, readflow
    cls = registry.get_driver("CHIRP: Baofeng UV-5R Mini")
    sleeps, closed = [], []
    monkeypatch.setattr(api, "find_radio", lambda *a, **k: detect.Found(cls, "x", "d", [], "Baofeng UV-5R Mini", "f"))
    monkeypatch.setattr(readflow.time, "sleep", sleeps.append)
    monkeypatch.setattr(api, "_close_device", lambda device: closed.append(device))
    dev = FakeDevice([])
    with pytest.raises(UserError) as e:
        api.read(dev, None, CancelOnceSettling(sleeps))
    assert e.value.code == "cancelled" and closed == [dev] and sleeps == [readflow.SLICE]


def test_the_second_attempt_failing_to_open_is_not_answering_and_closes(api, monkeypatch):
    from walkie_programmer.core import detect, readflow
    from walkie_programmer.core.driver import RadioError
    cls = registry.get_driver("CHIRP: Baofeng UV-5R Mini")
    monkeypatch.setattr(api, "find_radio", lambda *a, **k: detect.Found(cls, "x", "d", [], "Baofeng UV-5R Mini", "f"))
    monkeypatch.setattr(readflow.time, "sleep", lambda s: None)

    def read(self, progress=None):
        raise RadioError("Radio did not respond")
    monkeypatch.setattr(cls, "read", read)
    dev = FailsOnSecondOpen([])
    with pytest.raises(UserError) as e:
        api.read(dev, None, None, cable="Ch34x")
    assert e.value.code == "not_answering" and dev.opens == 2 and dev.closed


def test_sentences_name_the_model_without_the_chirp_prefix(api):
    prog = Progress()
    res = json.loads(api.read(UV5RRadio(), prog, None, model="CHIRP: Baofeng UV-5R"))
    assert res["description"] == "Baofeng UV-5R" and res["suggested_name"] == "Baofeng UV-5R #1"
    assert "Found a Baofeng UV-5R." in [m for _, _, m in prog.calls]
    with pytest.raises(UserError) as e:
        api.read(FakeDevice([(None, None)] * 400), None, None, model="CHIRP: Baofeng UV-5R")
    assert e.value.code == "stopped_answering" and "CHIRP: " not in e.value.message
    assert e.value.message == "The Baofeng UV-5R stopped answering while it was being read. Check the plug, then press Read again."


def test_one_detection_log_per_search(api, monkeypatch):
    started = []
    real = api.AndroidLink.start_log

    def start_log(self, directory, tag):
        started.append(tag)
        return real(self, directory, tag)
    monkeypatch.setattr(api.AndroidLink, "start_log", start_log)
    json.loads(api.read(UV5RRadio(), None, None))
    assert started.count("detect") == 1
    logs = list((api.APP_DIR / "logs").glob("serial-detect-*.log"))
    assert len(logs) == 1 and "50 bb ff 20 12 07 25" in logs[0].read_text(encoding="utf-8").lower()


def test_read_auto_prefers_a_known_radios_model(api):
    api.REGISTRY.add("Shack", "CHIRP: Baofeng BF-F8HP")   # wins over the UV-5R family's own preferred model
    res = json.loads(api.read(UV5RRadio(), None, None))
    assert res["needs_model"] is True and res["preferred"] == "CHIRP: Baofeng BF-F8HP"


def test_cancel_during_the_search_is_cancelled(api):
    with pytest.raises(UserError) as e:
        api.read(UV5RRadio(), None, FakeCancel(after=4))
    assert e.value.code == "cancelled" and e.value.message == "Cancelled."
    assert json.loads(api.unassigned()) == [] and list((api.APP_DIR / "backups").rglob("*.bin")) == []
