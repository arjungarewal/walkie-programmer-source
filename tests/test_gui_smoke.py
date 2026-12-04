"""Drives the Tk window and its dialogs without a human: needs a display (Windows has one)."""
from pathlib import Path

import pytest

from walkie_programmer.core.channel import Tone
from walkie_programmer.core.driver import RadioImage
from walkie_programmer.drivers.baofeng_888sd import Baofeng888SD
from walkie_programmer.drivers.baofeng_uv17pro import BaofengM13Pro
from walkie_programmer.formats import chirp_csv, chirp_img

FIX = Path(__file__).parent / "fixtures"

tk = pytest.importorskip("tkinter")


@pytest.fixture(scope="module")
def app():
    # one Tk root for the whole module: Tcl does not like being torn down and
    # re-created several times in one process
    from walkie_programmer.ui.app import App
    try:
        a = App()
    except tk.TclError as e:  # no display
        pytest.skip(f"no display: {e}")
    a.withdraw()
    yield a
    a.destroy()


def load_tabs(app):
    from walkie_programmer.ui.app import RadioTab
    m13 = app.add_tab(RadioTab(app.nb, BaofengM13Pro, RadioImage("M-13", chirp_img.read(FIX / "m13pro_chirp_5rm.img")[0])))
    bf = app.add_tab(RadioTab(app.nb, Baofeng888SD, RadioImage("BF-888SD", (FIX / "bf888sd_factory.bin").read_bytes())))
    app.update()
    return m13, bf


def test_window_builds_with_theme_and_wrapping_toolbar(app):
    from walkie_programmer.ui.widgets import FlowFrame
    flows = [w for w in app.winfo_children() if isinstance(w, FlowFrame)]
    assert len(flows) == 2
    app.geometry("540x380")
    app.update()
    for f in flows:
        f.reflow()
    app.update()
    # every toolbar child must lie inside the window width
    for f in flows:
        for w in f._items:
            assert w.winfo_x() + w.winfo_width() <= f.winfo_width() + 2
    assert app.vendor.get() == "Auto-detect"


def test_tabs_bulk_edit_move_copy_and_editor(app):
    from walkie_programmer.ui.app import BulkEditDialog, MoveDialog, CopyDialog, ChannelEditor
    m13, bf = load_tabs(app)
    assert len(bf.tree.get_children()) == 16 and bf.channels[0].skip

    # bulk edit: include channels 1-3 in scan, set low power
    d = BulkEditDialog(app, bf, [1, 2, 3], on_done=lambda: None)
    d.v["skip"].set("Include in scan")
    d.v["power"].set("low")
    d.apply()
    assert [c.skip for c in bf.channels[:4]] == [False, False, False, True]
    assert bf.channels[0].power == "low" and bf.channels[3].power == "high" and bf.dirty

    # move channels 11-16 down to 1-6 (overwrites), preview must warn
    bf.tree.selection_set([str(n) for n in range(11, 17)])
    m = MoveDialog(app, bf, bf.selected_numbers(), on_done=lambda: None)
    m.start.set("1")
    chans, notes = m._run()
    assert any("is replaced" in n for n in notes) and chans[0].rx_hz == 432_725_000 and chans[10] is None
    m.destroy()

    # copy all 888SD channels to the M-13 Pro starting at the first free slot (23)
    bf.tree.selection_set([])
    app.nb.select(bf)
    c = CopyDialog(app, bf, [m13], on_done=lambda: None)
    assert c.start.get() == "23"
    c.apply()
    assert m13.channels[22].rx_hz == 430_125_000 and m13.channels[22].name == "888SD-01" and m13.dirty
    assert m13.channels[32].rx_tone is None  # digital -> analog, no tone

    # single channel editor
    e = ChannelEditor(app, Baofeng888SD, 1, bf.channels[0], on_save=lambda ch: bf.set_channel(1, ch))
    e.v["rx"].set("446.00625")
    e.v["txt"].set("88.5")
    e.save()
    assert bf.channels[0].rx_hz == 446_006_250 and bf.channels[0].tx_tone == Tone.ctcss(88.5)

    # out-of-band edit is refused (no exception, channel unchanged)
    e = ChannelEditor(app, Baofeng888SD, 2, bf.channels[1], on_save=lambda ch: bf.set_channel(2, ch))
    e.v["rx"].set("146.52")
    try:
        e.save()
    except Exception:  # messagebox needs a user; the dialog stays open
        pass
    assert bf.channels[1].rx_hz == 431_125_000
    e.destroy()


def test_export_round_trip_from_tab(app, tmp_path):
    m13, bf = load_tabs(app)
    p = tmp_path / "out.csv"
    chirp_csv.save(p, bf.channels, Baofeng888SD.POWER_WATTS)
    back = chirp_csv.load(p)
    assert len(back) == 16 and back[0].rx_hz == 430_125_000
    img = Baofeng888SD(None).encode(bf.channels, bf.image)
    assert img.data == bf.image.data


def test_lab_window_opens_and_tabs_wrap(app):
    from walkie_programmer.ui.lab_window import RadioLabWindow
    lab = RadioLabWindow(app)
    lab.withdraw()
    lab.geometry("560x420")
    app.update()
    nb = lab.winfo_children()[0]
    assert len(nb.tabs()) == 5
    assert lab.cap_app.get() and lab.cap_radio.get()
    # the field finder works on the fixture through the window's own code path
    lab.find_a.set(str(FIX / "bf888sd_factory.bin"))
    lab.known.set("1=430.125, 2=431.125, 9=438.1275")
    lab.find()
    assert lab.layout is not None and lab.layout.base == 0x10 and lab.spec_vars["stride"].get() == "16"
    lab.spec_vars["name"].set("smoke")
    lab.spec_vars["read_trace"].set(str(FIX / "bf888sd_read_session.log"))
    lab.spec_vars["rx_tone_offset"].set("8")
    lab.spec_vars["tx_tone_offset"].set("10")
    spec = lab._spec()
    assert spec["channels"]["rx"]["enc"] == "bcd_le" and spec["channels"]["rx_tone"]["offset"] == 8
    lab.preview_spec()
    assert "16 channels decoded" in lab.spec_log.get("1.0", "end")
    lab.destroy()
