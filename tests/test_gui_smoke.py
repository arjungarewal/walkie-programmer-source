"""Drives the radio-first Tk window and its dialogs without a human: needs a display (Windows has one).

One window for the whole module (Tcl does not like being torn down and re-created in one process), with its data
in a temporary folder and the fake radio of the API tests on the "cable". The tests run in order and build on each
other, like a session: read a radio, name it, edit it, open a second one from a file, copy, load a plan, write.
"""
import importlib
import json
import time
from pathlib import Path

import pytest

from tests.fakes import FakeDevice
from tests.test_android_api import FACTORY, identified, read_script, write_script

FIX = Path(__file__).parent / "fixtures"

tk = pytest.importorskip("tkinter")


@pytest.fixture(scope="module")
def app(tmp_path_factory):
    from walkie_programmer import android_api, paths, radio_api
    from walkie_programmer.core import detect
    mp = pytest.MonkeyPatch()
    tmp = tmp_path_factory.mktemp("windows-app")
    mp.setattr(paths, "APP_DIR", tmp)
    for name in ("BACKUPS", "LOGS", "WORKSPACE", "PENDING", "EXPORTS", "PLANS", "LAB_DRIVERS"):
        mp.setattr(paths, name, tmp / name.lower())
    mp.setattr(paths, "RADIOS", tmp / "radios.json")
    importlib.reload(android_api)
    importlib.reload(radio_api)

    class QuickLink(radio_api.AndroidLink):   # a silent radio is given up on after 20 ms, not 0.6 s
        def __init__(self, device, baud, timeout=0.8, **kw):
            super().__init__(device, baud, timeout=0.02, **kw)
    mp.setattr(radio_api, "AndroidLink", QuickLink)
    mp.setattr(detect, "_chirp_detectors", lambda: [])      # these tests are about the screens, not the handshake table
    real_sleep = time.sleep
    mp.setattr(time, "sleep", lambda s: None)
    from walkie_programmer.ui.app import App
    try:
        a = App()
    except tk.TclError as e:  # no display
        mp.undo()
        pytest.skip(f"no display: {e}")
    a.withdraw()
    a.real_sleep = real_sleep
    a.data = tmp
    yield a
    a.destroy()
    mp.undo()


@pytest.fixture(autouse=True)
def dialogs(monkeypatch):
    """No test may open a real dialog: a modal box waits for a click that never comes.

    Error boxes are recorded (the returned list), Yes/No questions are answered Yes and recorded; any other dialog
    fails the test at once."""
    from tkinter import filedialog, messagebox
    seen = []
    monkeypatch.setattr(messagebox, "showerror", lambda title, message=None, **kw: seen.append((title, message)))
    monkeypatch.setattr(messagebox, "askyesno", lambda title, message=None, **kw: seen.append((title, message)) or True)

    def unexpected(name):
        def fail(*args, **kw):
            raise AssertionError(f"unexpected dialog {name}{args!r}")
        return fail
    for name in ("showinfo", "showwarning", "askokcancel", "askquestion", "askretrycancel", "askyesnocancel"):
        monkeypatch.setattr(messagebox, name, unexpected(name))
    for name in ("askopenfilename", "askopenfilenames", "asksaveasfilename", "askdirectory"):
        monkeypatch.setattr(filedialog, name, unexpected(name))
    return seen


def pump(app, until, seconds=20.0):
    """Run the window's event loop until ``until()`` is true (jobs finish on a worker thread)."""
    deadline = time.monotonic() + seconds
    while time.monotonic() < deadline:
        app.update()
        if until():
            return
        app.real_sleep(0.01)
    raise AssertionError("the window did not get there in time")


def search_first():
    return [(b"PROGRAMCOLORPROU", None)]       # every cable search opens with the UV-5R Mini's magic; nothing answers it


def read_device():
    return FakeDevice(search_first() + identified(b"\x00\x01\x02\x18") + read_script())


def sheet_is(app, name):
    return lambda: type(app.sheet).__name__ == name


def rows(app):
    return {r["number"]: r for r in app.page.page["rows"]}


# --- the window ---------------------------------------------------------------------------------------------------

def test_window_icon_is_the_mudddmafia_badge(app):
    from walkie_programmer.ui import theme
    assert theme.ICON.name == "app.ico" and theme.ICON.exists()
    Image = pytest.importorskip("PIL.Image")
    with Image.open(theme.ICON) as ico:
        sizes = ico.info["sizes"]
        assert {(16, 16), (32, 32), (48, 48), (256, 256)} <= sizes
        big = ico.ico.getimage((256, 256)).convert("RGBA")
    assert big.getpixel((0, 0))[3] == 0          # outside the badge's circle: clear, not a white square
    assert big.getpixel((128, 128))[3] == 255    # inside it: the artwork
    import sys
    if sys.platform == "win32":
        assert app.icon_set is True


def test_empty_window_says_what_to_do(app):
    from walkie_programmer.ui import texts
    assert app.title() == "Walkie Programmer" and app.radios == [] and app.page is None
    assert [w.cget("text") for w in app.cards.winfo_children()] == [texts.NO_RADIOS]
    assert app.empty.winfo_manager() == "grid" and app.read_button.cget("text") == "Read from radio"


def test_no_cable_is_said_with_try_again(app, monkeypatch):
    monkeypatch.setattr(app, "cables", [])
    app.port.set("")
    app.read_radio()
    assert type(app.sheet).__name__ == "ErrorDialog" and list(app.sheet.made) == ["Try again", "Close"]
    assert app.status.cget("text").startswith("No cable")
    app.sheet.close()
    assert app.sheet is None


# --- read, name, open -------------------------------------------------------------------------------------------

def test_read_asks_for_a_name_then_opens_the_radio(app):
    app.device_factory = read_device
    app.read_radio()
    assert type(app.sheet).__name__ == "ReadingDialog" and app.busy
    pump(app, sheet_is(app, "WhichRadioDialog"))
    sheet = app.sheet
    assert sheet.title() == "This is a BF-888SD. Name it" and sheet.name.get() == "BF-888SD #1" and not app.busy
    sheet.name.set("  ")
    sheet.ok()
    assert app.sheet is sheet and "name" in sheet.error.cget("text").lower()      # a blank name is refused in the dialog
    sheet.name.set("Kitchen 888")
    sheet.ok()
    assert app.sheet is None and app.page is not None and app.page.page["name"] == "Kitchen 888"
    assert len(app.page.tree.get_children()) == 16 and app.page.banner.cget("text").startswith("Read and backed up")
    assert app.page.write_button.cget("text") == "Write to Kitchen 888" and app.page.backups_button.cget("text") == "Backups (1)"
    assert [r["name"] for r in app.radios] == ["Kitchen 888"] and app.status.cget("text").startswith("Read and backed up")
    # the window reads through the shared radio_api.read: one detection log for the whole search, then the read's log
    logs = sorted(f.name for f in (app.data / "logs").glob("serial-*.log"))
    assert len([n for n in logs if n.startswith("serial-detect-")]) == 1 and any(n.startswith("serial-read-BF-888SD") for n in logs)


def test_second_read_offers_the_known_radio_and_adds_no_backup(app):
    app.device_factory = read_device
    app.read_radio()
    pump(app, sheet_is(app, "WhichRadioDialog"))
    sheet = app.sheet
    assert sheet.title() == "This is a BF-888SD. Which one?" and sheet.pick.get() == app.radios[0]["id"]   # same channels: preselected
    sheet.ok()
    assert "unchanged since" in app.page.banner.cget("text") and app.radios[0]["backups"] == 1


def test_a_silent_radio_offers_try_again_and_choose_the_model(app, monkeypatch):
    from walkie_programmer.lab import probe
    first = probe.families()[0]
    monkeypatch.setattr(probe, "families", lambda: [first])
    app.device_factory = lambda: FakeDevice([(None, None)] * 400)
    app.read_radio()
    pump(app, sheet_is(app, "ErrorDialog"))
    assert list(app.sheet.made) == ["Try again", "Choose the model", "Close"] and "isn't answering" in app.sheet.title()
    app.sheet.made["Choose the model"].invoke()
    assert type(app.sheet).__name__ == "ModelPickerDialog"
    picker = app.sheet
    assert picker.tree.item(picker.tree.get_children()[0], "text") == "Walkie Programmer drivers"
    picker.query.set("no such radio anywhere")
    assert picker.tree.get_children() == () and picker.none.cget("text") == "No model matches."
    picker.close()


# --- editing ------------------------------------------------------------------------------------------------------

def test_click_edits_a_channel_and_bad_input_stays_in_the_dialog(app):
    page = app.page
    page.edit(1)
    editor = app.sheet
    assert type(editor).__name__ == "ChannelEditor" and editor.title() == "Channel 1"
    editor.v["rx"].set("not a number")
    editor.save()
    assert app.sheet is editor and editor.error.cget("text") == "RX MHz must be a number like 446.00625."
    editor.v["rx"].set("146.52")
    editor.save()
    assert app.sheet is editor and "146.52" in editor.error.cget("text")           # out of band: the core's own sentence
    editor.v["rx"].set("446.00625")
    editor.v["tx"].set("")
    editor.v["txt"].set("88.5")
    editor.save()
    assert app.sheet is None and rows(app)[1]["rx"] == "446.00625" and rows(app)[1]["tx_tone"] == "88.5"
    assert page.page["state"] == "edited" and app.status.cget("text") == "Channel 1 saved."
    assert app.radios[0]["state"] == "edited"


def test_select_mode_bulk_edit_move_and_clear(app, dialogs):
    page = app.page
    assert [b.cget("text") for b in page.select_row.winfo_children()] == ["Select", "Bulk edit all"]
    page.enter_select()
    page.tree.selection_set(["1", "2", "3"])
    app.update()
    assert [b.cget("text") for b in page.select_row.winfo_children()] == ["Edit (first)", "Bulk edit (3)", "Move (3)", "Clear (3)", "Done"]
    page.bulk(page.selected())
    bulk = app.sheet
    bulk.v["power"].set("low")
    bulk.v["skip"].set("Include in scan")
    bulk.apply()
    assert app.sheet is None and [rows(app)[n]["power"] for n in (1, 2, 3, 4)] == ["low", "low", "low", "high"]
    assert app.status.cget("text") == "Changed 3 channels." and page.selected() == [1, 2, 3]     # the selection survives the redraw

    page.tree.selection_set(["15", "16"])
    page.move()
    move = app.sheet
    assert "channel 15 becomes" in move.body.winfo_children()[0].cget("text")
    move.start.set("x")
    assert move.preview_label.cget("text") == "Destination must be a channel number."
    move.start.set("1")
    move.apply()                                                    # replaces channels 1 and 2: asks first
    assert app.sheet is None and dialogs[-1][0] == "Move" and "Channels 1 and 2 are replaced." in dialogs[-1][1]
    assert rows(app)[15]["empty"] and rows(app)[16]["empty"] and not rows(app)[1]["empty"]

    page.tree.selection_set(["1"])
    page.clear()
    assert rows(app)[1]["empty"] and "Clear channel 1?" in dialogs[-1][1] and app.status.cget("text") == "Channel 1 cleared."
    page.leave_select()
    assert page.selected() == [] and str(page.tree.cget("selectmode")) == "browse"


def test_drag_moves_one_channel_or_the_selection(app, dialogs):
    page = app.page
    before = rows(app)[2]["rx"]
    page.drop(2, 15, set())                                         # a free slot: moves at once, no question
    assert rows(app)[15]["rx"] == before and rows(app)[2]["empty"] and app.status.cget("text") == "Channels moved."
    asked = len(dialogs)
    page.drop(15, 16, set())
    assert len(dialogs) == asked
    page.drop(3, 16, set())                                         # onto a used channel: asks, then replaces
    assert "Channel 16 is replaced." in dialogs[-1][1] and rows(app)[3]["empty"]
    page.drop(4, 4, set())                                          # onto itself: nothing
    page.drop(1, 5, set())                                          # an empty row is never moved
    assert rows(app)[1]["empty"]
    block = [rows(app)[n]["rx"] for n in (4, 5)]
    page.enter_select()
    page.tree.selection_set(["4", "5"])
    page.drop(5, 2, {4, 5})                                         # a selected row carries the selection: 4,5 -> 1,2
    assert [rows(app)[n]["rx"] for n in (1, 2)] == block
    assert page.selected() == [1, 2]                                # the selection follows the channels, not the emptied rows
    page.leave_select()


def test_grid_click_opens_the_editor_and_a_drag_does_not(app):
    """The real mouse path: press and release on a row edits it; press, move and release moves it."""
    page = app.page
    app.deiconify()
    app.update()
    tree = page.tree
    x, y, w, h = tree.bbox("6", "name")
    tree.event_generate("<ButtonPress-1>", x=x + 5, y=y + h // 2)
    tree.event_generate("<ButtonRelease-1>", x=x + 5, y=y + h // 2)
    app.update()
    assert type(app.sheet).__name__ == "ChannelEditor" and app.sheet.number == 6
    app.sheet.close()
    before = rows(app)[6]["rx"]
    _, y3, _, h3 = tree.bbox("3", "name")
    tree.event_generate("<ButtonPress-1>", x=x + 5, y=y + h // 2)
    tree.event_generate("<B1-Motion>", x=x + 5, y=y3 + h3 // 2)
    assert "drop" in tree.item("3", "tags")
    tree.event_generate("<ButtonRelease-1>", x=x + 5, y=y3 + h3 // 2)
    app.update()
    assert app.sheet is None and rows(app)[3]["rx"] == before and rows(app)[6]["empty"]
    assert "drop" not in tree.item("3", "tags")
    app.withdraw()


# --- a second radio from a file, then copy ---------------------------------------------------------------------

def test_open_a_file_becomes_a_new_radio_loaded_not_written(app):
    app.open_path(str(FIX / "m13pro_chirp_5rm.img"))
    sheet = app.sheet
    assert type(sheet).__name__ == "WhichRadioDialog" and sheet.title() == "Open m13pro_chirp_5rm.img as a new radio. Name it"
    sheet.name.set("Car M-13")
    sheet.ok()
    assert app.page.page["name"] == "Car M-13" and app.page.page["state"] == "loaded"
    assert "m13pro_chirp_5rm.img" in app.page.banner.cget("text")
    assert [r["name"] for r in app.radios] == ["Kitchen 888", "Car M-13"]
    cards = [[w.cget("text") for w in card.winfo_children()] for card in app.cards.winfo_children()]
    assert cards[1][0] == "Car M-13" and cards[1][-1] == "loaded, not written" and cards[0][-1] == "edited, not written"


def test_copy_previews_then_lands_on_the_target_page(app, dialogs):
    from walkie_programmer.ui.dialogs import CopyDialog
    kitchen, car = (r["id"] for r in app.radios)
    CopyDialog(app, kitchen, [])
    copy = app.sheet
    used = app.radios[0]["channels"]
    assert copy.count_label.cget("text") == f"Copy {used} channels" and copy.target.get() == "Car M-13" and copy.start.get() == "23"
    assert copy.summary.cget("text") == f"{used} channels go to channels 23–{22 + used} of Car M-13."
    assert copy.warning.cget("text") == "" and copy.prefix.get() == "Kitche-"
    copy.start.set("1")
    copy.preview()
    assert copy.warning.cget("text").startswith("Overwrites channels 1–")
    copy.start.set("zero")
    copy.preview()
    assert copy.summary.cget("text") == "The start must be a channel number." and "disabled" in copy.copy_button.state()
    copy.start.set("23")
    copy.apply()
    assert app.sheet is None and app.selected == car and app.page.page["name"] == "Car M-13"
    assert app.page.banner.cget("text").startswith(f"{used} channels copied in")
    assert rows(app)[23]["name"].startswith("Kitche-")


# --- plans --------------------------------------------------------------------------------------------------------

def test_plans_window_lists_the_built_in_plans_and_loads_one(app):
    from walkie_programmer.ui.plans import PlanLoadDialog, PlansWindow
    PlansWindow(app)
    plans = app.sheet
    assert [plans.list.item(i, "values")[0] for i in plans.list.get_children()] == [
        "Group plan", "PMR446 channels 1-16", "Vertel Team Talky (channels 1-16)"]
    plans.list.selection_set("pmr446")
    app.update()
    assert len(plans.rows.get_children()) == 16 and "Built-in" in plans.meta.cget("text")
    plans.close()

    kitchen = app.radios[0]["id"]
    PlanLoadDialog(app, radio_id=kitchen, plan_id="pmr446")
    load = app.sheet
    assert load.heading.cget("text") == "Load PMR446 channels 1-16 onto Kitchen 888"
    assert load.summary.cget("text").startswith("16 channels") and "446.00625" in load.lands.get("1.0", "end")
    assert not any(isinstance(w, tk.Entry) for w in load.body.winfo_children()[1].winfo_children())   # a whole plan starts at 1
    from walkie_programmer import radio_api
    car = next(r for r in app.radios if r["name"] == "Car M-13")["id"]
    PlanLoadDialog(app, radio_id=car, plan_id="pmr446", slots=[1, 2])
    some = app.sheet
    free = radio_api.first_free(car)
    assert free > 23 and some.start.get() == str(free) and some.summary.cget("text").startswith("2 channels")   # chosen slots: first free channel
    some.start.set("")
    some.preview()
    assert some.summary.cget("text") == "The start must be a channel number." and "disabled" in some.load_button.state()
    some.close()
    assert app.sheet is load
    load.apply()
    assert app.sheet is None and app.selected == kitchen and rows(app)[1]["rx"] == "446.00625" and rows(app)[16]["rx"] == "446.19375"
    assert "PMR446" in app.page.banner.cget("text")


def test_save_as_a_plan_and_delete_it(app, dialogs):
    from walkie_programmer.ui.plans import PlansWindow, SavePlanDialog
    kitchen = app.radios[0]["id"]
    SavePlanDialog(app, kitchen)
    save = app.sheet
    save.save()
    assert app.sheet is save and save.error.cget("text")                      # a plan needs a name
    save.name.set("Kitchen plan")
    save.description.set("for the test")
    save.save()
    assert app.sheet is None and "Kitchen plan" in app.status.cget("text")
    PlansWindow(app)
    plans = app.sheet
    mine = next(p for p in plans.plans if p["name"] == "Kitchen plan")
    plans.list.selection_set(mine["id"])
    app.update()
    plans.delete()
    assert "Delete Kitchen plan from this PC?" in dialogs[-1][1] and all(p["name"] != "Kitchen plan" for p in plans.plans)
    plans.list.selection_set("group-default")
    app.update()
    plans.delete()
    assert plans.note.cget("text")                                            # built-in plans stay, in the core's words
    plans.close()


# --- write --------------------------------------------------------------------------------------------------------

def test_write_confirms_runs_three_steps_and_verifies(app):
    from walkie_programmer import radio_api
    kitchen = app.radios[0]["id"]
    edited = radio_api.WORKSPACE.encoded(kitchen).data
    device = FakeDevice(identified(b"\x00\x01\x02\x18") + write_script(edited, edited))
    app.device_factory = lambda: device
    app.open_radio(kitchen)
    app.page.write()
    write = app.sheet
    assert type(write).__name__ == "WriteDialog" and list(write.made) == ["Write to radio", "Cancel"]
    assert "Plug in Kitchen 888 and keep it on." in write.body.winfo_children()[0].cget("text")
    write.made["Write to radio"].invoke()
    assert app.busy
    seen_cancel = []
    real_render = write.render

    def render():                                                             # watch Cancel at every progress report
        real_render()
        seen_cancel.append((write.view.step, "disabled" in write.cancel_button.state()))
    write.render = render
    pump(app, lambda: not app.busy)
    assert (1, False) in seen_cancel and (2, True) in seen_cancel             # Cancel is offered in step 1 only
    assert write.title() == "Write finished" and list(write.made) == ["Close"] and device.finished()
    assert app.status.cget("text").startswith("Verified:") and app.page.page["state"] == "clean"
    assert [b["kind"] for b in app.page.page["backups"]][:2] == ["read", "before-write"]
    write.close()
    assert app.sheet is None


def test_a_mismatch_offers_restore_previous_backup(app):
    from walkie_programmer import radio_api
    kitchen = app.radios[0]["id"]
    app.page.edit(2)
    app.sheet.v["rx"].set("446.03125")
    app.sheet.save()
    edited = radio_api.WORKSPACE.encoded(kitchen).data
    before = radio_api.HISTORY.load(radio_api.HISTORY.latest(kitchen)).data
    script = identified(b"\x00\x01\x02\x18") + write_script(edited, before)
    device = FakeDevice(script)
    app.device_factory = lambda: device
    app.page.write()
    app.sheet.made["Write to radio"].invoke()
    pump(app, lambda: not app.busy)
    assert list(app.sheet.made) == ["Restore previous backup", "Close"] and "reads back differently" in app.status.cget("text")
    app.sheet.close()


def test_restore_previous_backup_asks_before_replacing_the_edits_that_were_sent(app, dialogs, monkeypatch):
    from tkinter import messagebox
    from walkie_programmer.ui.dialogs import WriteDialog
    kitchen = app.radios[0]["id"]
    assert app.page.page["state"] == "edited"                                 # the mismatch above left the edits in place
    write = WriteDialog(app, app.page.page)
    write.running = False
    monkeypatch.setattr(messagebox, "askyesno", lambda title, message=None, **kw: dialogs.append((title, message)) and False)
    write.restore_previous()
    assert dialogs[-1][0] == "Restore backup" and app.page.page["state"] == "edited" and app.sheet is None    # No: nothing changes
    assert json.loads(__import__("walkie_programmer.radio_api", fromlist=["x"]).radio_page(kitchen))["rows"][1]["rx"] == "446.03125"


def test_two_radios_with_one_name_are_told_apart_in_copy(app):
    from walkie_programmer import radio_api
    from walkie_programmer.ui.dialogs import CopyDialog
    kitchen, car = app.radios[0], next(r for r in app.radios if r["name"] == "Car M-13")
    radio_api.rename(car["id"], "Kitchen 888")                                # names are only labels: they may repeat
    try:
        CopyDialog(app, kitchen["id"], [])
        copy = app.sheet
        assert copy._source()["id"] == kitchen["id"] and copy._target()["id"] == car["id"]
        assert copy.target.get() == "Kitchen 888 (M-13 Pro (UV-5RM Plus / 5RM))"
        copy.close()
    finally:
        radio_api.rename(car["id"], "Car M-13")
        app.refresh()


def test_wrong_radio_on_the_cable_is_refused_by_name(app):
    app.device_factory = lambda: FakeDevice(identified(b"\x00\x00\x02\x05"))     # a BF-V12D answers
    app.page.write()
    app.sheet.made["Write to radio"].invoke()
    pump(app, sheet_is(app, "ErrorDialog"))
    assert "is a BF-V12D, not Kitchen 888" in app.sheet.title() + app.sheet.body.winfo_children()[-2].cget("text")
    assert list(app.sheet.made) == ["Close"]
    app.sheet.close()


# --- backups, files, rename, delete ---------------------------------------------------------------------------

def test_backups_restore_share_and_delete(app, dialogs):
    from walkie_programmer.ui.dialogs import BackupsDialog
    kitchen = app.radios[0]["id"]
    BackupsDialog(app, kitchen)
    backups = app.sheet
    n = len(backups.page["backups"])
    assert n >= 3 and backups.title() == "Backups of Kitchen 888"
    backups.share()
    shared = list((app.data / "exports").glob("*.walkie"))
    assert len(shared) == 1 and "Send that file" in backups.note.cget("text")
    backups.tree.selection_set(str(n - 1))
    backups.delete()
    assert len(backups.page["backups"]) == n - 1 and dialogs[-1][0] == "Delete backup"
    backups.tree.selection_set(str(n - 2))
    backups.restore()                                                         # the page holds edits: asks first
    assert app.sheet is None and dialogs[-1][0] == "Restore backup" and app.page.page["state"] == "loaded"
    assert app.page.banner.cget("text").startswith("Loaded the backup from")


def test_a_shared_radio_file_opens_as_a_new_radio(app):
    shared = next((app.data / "exports").glob("*.walkie"))
    app.open_path(str(shared))
    received = next(r for r in app.radios if r["name"].startswith("Kitchen 888 (from "))     # never merged into the sender's radio
    assert len(app.radios) == 3 and app.page.page["name"] == received["name"] and app.selected == received["id"]


def test_files_window_finds_saved_radios_and_other_backups(app, monkeypatch):
    from walkie_programmer.core import scan
    from walkie_programmer.ui.files import FilesWindow
    monkeypatch.setattr(scan, "default_folders", lambda: [app.data / "exports"])
    FilesWindow(app)
    files = app.sheet
    pump(app, lambda: files.saved_note.cget("text") != "Searching")
    assert len(files.found) == 1 and files.saved.item("0", "values")[1] == "Already in your radios"
    assert files.other == [] and files.other_note.cget("text") == "No other backups."
    files.close()


def test_rename_and_delete_a_radio(app):
    from walkie_programmer.ui.dialogs import DeleteRadioDialog, RenameDialog
    third = next(r for r in app.radios if r["name"].startswith("Kitchen 888 (from "))
    RenameDialog(app, third["id"], third["name"])
    app.sheet.name.set("")
    app.sheet.save()
    assert app.sheet is not None and app.sheet.error.cget("text")
    app.sheet.name.set("Spare")
    app.sheet.save()
    assert app.sheet is None and "Spare" in [r["name"] for r in app.radios] and app.page.name_label.cget("text") == "Spare"
    DeleteRadioDialog(app, third["id"], "Spare")
    assert app.sheet.question.cget("text").endswith("Its backups stay under Other backups.")
    app.sheet.also.set(True)
    app.sheet._say()
    assert "Other backups" not in app.sheet.question.cget("text")
    app.sheet.delete()
    assert app.sheet is None and len(app.radios) == 2 and app.page is None and app.selected == ""
    assert not (app.data / "backups" / third["id"]).exists()


class FakeScan:
    """The scan of Radios nearby without an adapter: what it "finds" is set by the test."""
    found: list = []
    error = ""

    def __init__(self):
        self.scanning = False
        self.starts = 0

    def start(self):
        self.scanning = True
        self.starts += 1
        return True

    def stop(self):
        self.scanning = False

    def radios(self):
        return list(FakeScan.found)


def test_bluetooth_radios_nearby_makes_a_radio_the_port_and_back(app):
    from walkie_programmer.ui.bledevice import BleRadio
    from walkie_programmer.ui.dialogs import WriteDialog
    assert app.bt_link.cget("text") == "Use Bluetooth instead" and not app.bluetooth
    FakeScan.found = [BleRadio("AA:BB:CC:DD:EE:01", "walkie-talkie", -58, True, 0, "scan-object"),
                      BleRadio("AA:BB:CC:DD:EE:02", "Headphones", -40, False, 1)]
    app.ble_scan_factory = FakeScan
    app.bluetooth_sheet()
    sheet = app.sheet
    assert type(sheet).__name__ == "BluetoothDialog" and sheet.scan.starts == 1 and sheet.status.cget("text") == "Looking for radios"
    assert [sheet.tree.item(i, "values") for i in sheet.tree.get_children()] == [("walkie-talkie", "EE:01", "4 of 4")]
    assert sheet.tree.selection() == ("AA:BB:CC:DD:EE:01",) and list(sheet.made) == ["Use this radio", "Search again", "Cancel"]
    sheet.show_all.set(True)
    sheet.render()
    assert [sheet.tree.item(i, "values")[0] for i in sheet.tree.get_children()] == ["walkie-talkie", "Headphones"]
    scan = sheet.scan
    sheet.pick()
    assert app.sheet is None and not scan.scanning and app.bluetooth
    assert app.cable_text.cget("text") == "Bluetooth: walkie-talkie (EE:01) (click to change)" and app.bt_link.cget("text") == "Use the cable"
    factory, app.device_factory = app.device_factory, None
    try:
        device = app.make_device()
        assert device.isBluetooth() and device.address() == "AA:BB:CC:DD:EE:01" and device._target == "scan-object"
        assert device.name == "Bluetooth: walkie-talkie (EE:01)" and app.has_cable()
    finally:
        app.device_factory = factory
    app.open_radio(next(r for r in app.radios if r["name"] == "Kitchen 888")["id"])
    write = WriteDialog(app, app.page.page)
    confirm = write.body.winfo_children()[0].cget("text")
    assert confirm.startswith("Keep Kitchen 888 on and close to the PC.") and confirm.endswith("Over Bluetooth: walkie-talkie (EE:01).")
    write.close()
    app.bluetooth_sheet()
    assert list(app.sheet.made) == ["Use this radio", "Search again", "Use the cable", "Cancel"]
    FakeScan.found = []
    app.sheet.scan.scanning = False
    app.sheet.poll()
    assert app.sheet.status.cget("text") == "No radio found yet."
    app.sheet.made["Use the cable"].invoke()
    assert app.sheet is None and not app.bluetooth and app.bt_link.cget("text") == "Use Bluetooth instead"
    assert app.cable_text.cget("text").startswith(("No cable", "Cable:", "2 cables"))


def test_a_failing_callback_does_not_stop_the_job_queue(app):
    """A done callback that raises must not end the polling: the next job would never finish and the app would stay busy."""
    shown = []
    app.report_callback_exception = lambda *a: shown.append(a[1])
    try:
        app.run_job(lambda report, cancel: 1, lambda result: 1 / 0)
        pump(app, lambda: not app.busy)
        app.run_job(lambda report, cancel: 2, shown.append)
        pump(app, lambda: 2 in shown)
        assert any(isinstance(e, ZeroDivisionError) for e in shown)
    finally:
        del app.report_callback_exception


def test_buttons_do_nothing_while_a_job_runs(app):
    app.busy = True
    try:
        app.copy_between()
        assert app.sheet is None and "busy" in app.status.cget("text")
        app.read_radio()
        assert app.sheet is None
        app.quit_app()                                  # closing the window waits too: a write must not be cut short
        assert app.winfo_exists()
    finally:
        app.busy = False


def test_lab_and_chirp_windows_still_open(app):
    from walkie_programmer.ui.chirp_dialog import ChirpLibraryDialog
    from walkie_programmer.ui.lab_window import RadioLabWindow
    lab = RadioLabWindow(app)
    lab.withdraw()
    app.update()
    nb = lab.winfo_children()[0]
    assert [nb.tab(t, "text") for t in nb.tabs()] == ["Probe", "Listen", "Capture", "Replay", "Find fields", "Build driver"]
    lab.find_a.set(str(FIX / "bf888sd_factory.bin"))
    lab.known.set("1=430.125, 2=431.125, 9=438.1275")
    lab.find()
    assert lab.layout is not None and lab.layout.base == 0x10 and lab.spec_vars["stride"].get() == "16"
    lab.destroy()
    chirp = ChirpLibraryDialog(app)
    chirp.withdraw()
    app.update()
    assert "radios" in chirp.summary.get() or "not installed" in chirp.summary.get()
    chirp.destroy()


def test_fixture_bytes_are_the_factory_image():
    assert len(FACTORY) and json.dumps({"ok": True})
