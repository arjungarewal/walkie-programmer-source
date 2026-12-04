"""android_api: the JSON workspace the Kotlin app drives. Same rules as ui/app.py, checked with fakes."""
import json
import os
from pathlib import Path

import pytest

from tests.fakes import FakeCancel, FakeDevice
from walkie_programmer.core.link import LinkError
from walkie_programmer.drivers import baofeng_888sd as d888
from walkie_programmer.drivers import baofeng_uv17pro as duv
from walkie_programmer.formats import chirp_img

FIX = Path(__file__).parent / "fixtures"
FACTORY = (FIX / "bf888sd_factory.bin").read_bytes()
M13_IMG = FIX / "m13pro_chirp_5rm.img"


def identified(reply: bytes) -> list:
    """The BF-888SD identify exchange: the probe reply, then the password entry and handshake acknowledged."""
    return [(d888.PROBE, reply), (d888.PASSWORD_ENTRY, d888.ACK), (d888.AUTH_HANDSHAKE, d888.ACK), (d888.EXIT, None)]


@pytest.fixture
def api(tmp_path, monkeypatch):
    """A fresh workspace whose data folders live in tmp_path (like the app's private dir)."""
    import importlib
    from walkie_programmer import android_api, paths
    from walkie_programmer.lab import declarative
    monkeypatch.setattr(paths, "APP_DIR", tmp_path)
    for name in ("BACKUPS", "LOGS", "EXPORTS", "LAB_DRIVERS", "LIB"):
        monkeypatch.setattr(paths, name, tmp_path / name.lower())
    monkeypatch.setattr(paths, "FIXTURES", FIX)
    monkeypatch.setattr(declarative, "SPEC_DIR", tmp_path / "lab_drivers")  # bound at import from paths.LAB_DRIVERS
    importlib.reload(android_api)
    android_api.init(str(tmp_path))
    return android_api


class Progress:
    def __init__(self):
        self.calls = []

    def report(self, cur, total, msg):  # the Kotlin Progress interface
        self.calls.append((cur, total, msg))


def read_script():
    script = [
        (d888.PROBE, b"\x00\x01\x02\x18"),
        (d888.PASSWORD_ENTRY, d888.ACK), (d888.AUTH_HANDSHAKE, d888.ACK), (d888.password_for("CN59500"), d888.ACK),
        (d888.PROBE, b"\x00\x01\x02\x18"),
        (d888.CLONE_ENTRY, d888.ACK), (b"\x02", d888.CLONE_IDENT), (d888.ACK, d888.ACK),
        (d888.CLONE_PROBE, d888.CLONE_PROBE_REPLY), (d888.ACK, d888.ACK),
    ]
    for addr in d888.READ_ADDRESSES:
        script.append((b"R" + addr.to_bytes(2, "big") + b"\x08", b"\x08" + addr.to_bytes(2, "big")[::-1] + b"R" + FACTORY[addr:addr + 8]))
        script.append((d888.ACK, d888.ACK))
    script.append((d888.EXIT, None))
    return script


def session_script():
    return [
        (d888.PROBE, b"\x00\x01\x02\x18"),
        (d888.PASSWORD_ENTRY, d888.ACK), (d888.AUTH_HANDSHAKE, d888.ACK), (d888.password_for("CN59500"), d888.ACK),
        (d888.PROBE, b"\x00\x01\x02\x18"),
        (d888.CLONE_ENTRY, d888.ACK), (b"\x02", d888.CLONE_IDENT), (d888.ACK, d888.ACK),
        (d888.CLONE_PROBE, d888.CLONE_PROBE_REPLY), (d888.ACK, d888.ACK),
    ]


def read_script_for(image: bytes):
    script = session_script()
    for addr in d888.READ_ADDRESSES:
        script.append((b"R" + addr.to_bytes(2, "big") + b"\x08", b"\x08" + addr.to_bytes(2, "big")[::-1] + b"R" + image[addr:addr + 8]))
        script.append((d888.ACK, d888.ACK))
    script.append((d888.EXIT, None))
    return script


def write_script(image: bytes, readback: bytes):
    """The full verified-write conversation: pre-read (factory), write `image`, re-read (`readback`)."""
    script = read_script_for(FACTORY)                       # backup read, ends with E
    script += session_script()                              # write(): handshake again
    script += [(d888.EXIT, b"F"), (d888.CLONE_ENTRY, d888.ACK), (b"\x02", d888.CLONE_IDENT), (d888.ACK, d888.ACK)]
    for addr in d888.WRITE_ADDRESSES:
        script.append((b"W" + addr.to_bytes(2, "big") + b"\x08" + image[addr:addr + 8], d888.ACK))
    script.append((d888.EXIT, None))
    script += read_script_for(readback)                     # verify read
    return script


# --- init / models -----------------------------------------------------------

def test_init_reports_python_and_models(api, tmp_path):
    info = json.loads(api.init(str(tmp_path)))
    assert info["radios"] >= 2 and info["native"][0] == "BF-888SD"
    assert (tmp_path / "backups").is_dir() and (tmp_path / "logs").is_dir() and (tmp_path / "traces").is_dir()
    models = json.loads(api.list_models())
    assert models["auto"] == "Auto-detect" and "BF-888SD" in models["native"]


# --- detect / read / snapshot ----------------------------------------------------

def test_detect_finds_the_888sd(api):
    dev = FakeDevice(identified(b"\x00\x01\x02\x18"))
    hit = json.loads(api.detect(dev, Progress()))
    assert hit["model"] == "BF-888SD" and "firmware 0x0218" in hit["description"]


def test_detect_names_the_variant_and_lists_it(api):
    dev = FakeDevice(identified(b"\x00\x00\x02\x05"))
    hit = json.loads(api.detect(dev, Progress()))
    assert hit["model"] == "BF-V12D" and "firmware 0x0205" in hit["description"]
    models = json.loads(api.list_models())
    assert "BF-V12D" in json.dumps(models) and "W31D" in json.dumps(models)
    # forcing the wrong family member is refused with the right name in the message
    with pytest.raises(Exception, match="identifies as BF-V12D"):
        api.read_radio(FakeDevice([(d888.PROBE, b"\x00\x00\x02\x05"), (d888.EXIT, None)]), "BF-888SD", None, None)


def test_read_radio_backs_up_first_and_opens_a_tab(api, tmp_path):
    prog = Progress()
    res = json.loads(api.read_radio(FakeDevice(read_script()), "BF-888SD", prog, None))
    assert res["used"] == 16 and Path(res["backup"]).exists() and Path(res["backup"]).read_bytes() == FACTORY
    assert Path(res["backup"]).with_suffix(".json").exists()
    assert prog.calls and prog.calls[-1][0] == prog.calls[-1][1] == 50
    logs = list((tmp_path / "logs").glob("serial-read-BF-888SD-*.log"))
    assert len(logs) == 1 and "02 70 72 4f 47 52 41 4d" in logs[0].read_text()
    snap = json.loads(api.snapshot())
    tab = snap["tabs"][0]
    assert tab["id"] == res["tab_id"] and tab["title"] == "BF-888SD" and not tab["dirty"]
    assert tab["channel_count"] == 16 and tab["name_length"] == 0 and tab["power_levels"] == ["high", "low"]
    row1, row11 = tab["rows"][0], tab["rows"][10]
    assert row1["rx"] == "430.12500" and row1["rx_tone"] == "67.0" and row1["skip"] == "S" and row1["bw"] == "FM"
    assert "GMSK digital, key 1" in row11["notes"] and row11["rx_tone"] == ""


def test_read_radio_auto_detects(api):
    script = identified(b"\x00\x01\x02\x18") + read_script()
    res = json.loads(api.read_radio(FakeDevice(script), "Auto-detect", None, None))
    assert res["model"] == "BF-888SD"


def test_snapshot_trims_1000_channel_radios(api):
    data, meta = chirp_img.read(M13_IMG)
    ids = json.loads(api.open_file(str(M13_IMG), "Auto-detect"))
    tab = next(t for t in json.loads(api.snapshot())["tabs"] if t["id"] == ids[0])
    # Windows lists used rows plus empties up to index last_used + 32 (exclusive): 22 + 31 rows for this image
    assert tab["channel_count"] == 1000 and tab["used"] == 22 and len(tab["rows"]) == 22 + 31
    assert tab["supports_img"] and tab["model"].startswith("M-13 Pro")


# --- editing ------------------------------------------------------------------------

def test_edit_channel_validates_and_keeps_digital_without_tones(api):
    tab_id = json.loads(api.read_radio(FakeDevice(read_script()), "BF-888SD", None, None))["tab_id"]
    row = json.loads(api.edit_channel(tab_id, 1, json.dumps({
        "rx_hz": 446_006_250, "tx_hz": None, "name": "", "rx_tone": "88.5", "tx_tone": "D023N",
        "power": "low", "narrow": True, "skip": False, "tx_inhibit": False})))
    assert row["rx"] == "446.00625" and row["tx"] == "446.00625" and row["rx_tone"] == "88.5" and row["tx_tone"] == "D023N"
    snap = json.loads(api.snapshot())["tabs"][0]
    assert snap["dirty"] and snap["title"] == "BF-888SD *"
    with pytest.raises(ValueError, match="outside"):
        api.edit_channel(tab_id, 2, json.dumps({"rx_hz": 145_000_000, "power": "high"}))
    row11 = json.loads(api.edit_channel(tab_id, 11, json.dumps({"rx_hz": 432_725_000, "rx_tone": "67.0", "power": "high"})))
    assert row11["rx_tone"] == "" and "GMSK" in row11["notes"]  # digital channels keep no tone


def test_bulk_move_clear(api):
    tab_id = json.loads(api.read_radio(FakeDevice(read_script()), "BF-888SD", None, None))["tab_id"]
    n = json.loads(api.bulk_edit(tab_id, json.dumps([1, 2, 3]), json.dumps({"skip": False, "rx_tone": "none", "power": "low"})))
    assert n == 3
    rows = json.loads(api.snapshot())["tabs"][0]["rows"]
    assert rows[0]["skip"] == "" and rows[0]["rx_tone"] == "" and rows[0]["power"] == "low" and rows[3]["skip"] == "S"
    preview = json.loads(api.move_channels(tab_id, json.dumps([1, 2]), 15, True))
    assert any("is replaced" in x for x in preview["notes"]) and not preview["applied"]
    done = json.loads(api.move_channels(tab_id, json.dumps([1, 2]), 15, False))
    assert done["applied"]
    rows = json.loads(api.snapshot())["tabs"][0]["rows"]
    assert rows[0]["empty"] and rows[14]["rx"] == "430.12500" and rows[15]["rx"] == "431.12500"
    api.clear_channels(tab_id, json.dumps([15, 16]))
    rows = json.loads(api.snapshot())["tabs"][0]["rows"]
    assert rows[14]["empty"] and rows[15]["empty"]
    assert api.first_free(tab_id) == 1


def test_copy_to_other_radio_previews_notes(api):
    src = json.loads(api.read_radio(FakeDevice(read_script()), "BF-888SD", None, None))["tab_id"]
    dst = json.loads(api.open_file(str(M13_IMG), "Auto-detect"))[0]
    assert api.default_prefix(src) == "888SD-" and api.first_free(dst) == 23
    prev = json.loads(api.copy_channels(src, dst, json.dumps([]), 23, "888SD-", True))
    assert prev["count"] == 16 and prev["first"] == 23 and prev["last"] == 38 and len(prev["notes"]) == 6 and not prev["applied"]
    done = json.loads(api.copy_channels(src, dst, json.dumps([]), 23, "888SD-", False))
    assert done["applied"]
    tab = next(t for t in json.loads(api.snapshot())["tabs"] if t["id"] == dst)
    assert tab["dirty"] and tab["used"] == 38 and tab["rows"][22]["name"] == "888SD-01" and tab["rows"][22]["rx_tone"] == "67.0"
    sel = json.loads(api.copy_channels(src, dst, json.dumps([1, 2]), 1, "X-", True))
    assert sel["count"] == 2 and sel["overwrites"] == [1, 2]


# --- write with verification -------------------------------------------------------

def test_write_radio_backs_up_writes_and_verifies(api, tmp_path):
    tab_id = json.loads(api.read_radio(FakeDevice(read_script()), "BF-888SD", None, None))["tab_id"]
    api.bulk_edit(tab_id, json.dumps([1]), json.dumps({"power": "low"}))
    edited = bytearray(FACTORY)
    edited[0x1C] &= ~0x08  # channel 1 high-power bit cleared
    dev = FakeDevice(write_script(bytes(edited), bytes(edited)))
    rep = json.loads(api.write_radio(dev, tab_id, Progress(), FakeCancel()))
    assert rep["ok"] and rep["mismatch"] == [] and dev.finished()
    assert "before-write" in rep["backup"] and Path(rep["backup"]).read_bytes() == FACTORY
    tab = json.loads(api.snapshot())["tabs"][0]
    assert not tab["dirty"] and tab["source"] == "radio"


def test_write_radio_reports_mismatch_and_cancel(api):
    tab_id = json.loads(api.read_radio(FakeDevice(read_script()), "BF-888SD", None, None))["tab_id"]
    wrong = bytearray(FACTORY)
    wrong[0x10:0x14] = bytes.fromhex("00251143")  # the radio "kept" a different channel 1
    rep = json.loads(api.write_radio(FakeDevice(write_script(FACTORY, bytes(wrong))), tab_id, None, None))
    assert not rep["ok"] and rep["mismatch"] == [1]
    cancel = FakeCancel(cancelled=True)
    dev = FakeDevice(write_script(FACTORY, FACTORY))
    with pytest.raises(LinkError, match="cancelled"):
        api.write_radio(dev, tab_id, None, cancel)


# --- files --------------------------------------------------------------------------

def test_open_save_import_export_round_trips(api, tmp_path):
    tab_id = json.loads(api.read_radio(FakeDevice(read_script()), "BF-888SD", None, None))["tab_id"]
    csv_path = tmp_path / "out.csv"
    assert api.export_csv(tab_id, str(csv_path)) == 16
    assert csv_path.read_text().splitlines()[0].startswith("Location,Name,Frequency")
    m13 = json.loads(api.open_file(str(M13_IMG), "Auto-detect"))[0]
    prev = json.loads(api.import_csv(m13, str(csv_path), True))
    assert prev["count"] == 16 and prev["first"] == 23 and not prev["applied"]
    json.loads(api.import_csv(m13, str(csv_path), False))
    proj = tmp_path / "p.json"
    api.save_project(str(proj))
    api.save_bin(tab_id, str(tmp_path / "x.bin"))
    assert (tmp_path / "x.bin").read_bytes() == FACTORY
    api.save_img(m13, str(tmp_path / "m.img"))
    data, meta = chirp_img.read(tmp_path / "m.img")
    assert meta["rclass"] == "BF5RM" and len(data) == duv.MMAP_SIZE
    with pytest.raises(ValueError):
        api.save_img(tab_id, str(tmp_path / "no.img"))  # the 888SD has no CHIRP driver
    api.close_tab(tab_id)
    api.close_tab(m13)
    assert json.loads(api.snapshot())["tabs"] == []
    ids = json.loads(api.open_file(str(proj), "Auto-detect"))
    assert len(ids) == 2
    tabs = json.loads(api.snapshot())["tabs"]
    assert tabs[1]["used"] == 38 and tabs[1]["rows"][22]["name"] == "CH01"  # CSV import names unnamed channels CHnn


def test_workspace_save_restore_keeps_dirty_edits(api, tmp_path):
    tab_id = json.loads(api.read_radio(FakeDevice(read_script()), "BF-888SD", None, None))["tab_id"]
    api.bulk_edit(tab_id, json.dumps([1]), json.dumps({"power": "low"}))
    ws = tmp_path / "ws.json"
    api.workspace_save(str(ws))
    api.close_tab(tab_id)
    assert api.workspace_restore(str(ws)) == 1
    tab = json.loads(api.snapshot())["tabs"][0]
    assert tab["dirty"] and tab["rows"][0]["power"] == "low" and tab["source"].endswith(".bin")


# --- CHIRP + lab ---------------------------------------------------------------------

def test_experimental_warning_and_chirp_info(api):
    pytest.importorskip("chirp")
    assert api.experimental_warning("BF-888SD") is None
    warn = api.experimental_warning("CHIRP: Baofeng UV-5R")
    assert warn is None or isinstance(warn, str)
    info = json.loads(api.chirp_info())
    assert info["installed"] and info["radios"] > 400


def test_lab_find_and_assemble_and_spec(api, tmp_path):
    bin_path = tmp_path / "factory.bin"
    bin_path.write_bytes(FACTORY)
    found = json.loads(api.lab_find(str(bin_path), json.dumps([[1, 430.125], [2, 431.125], [9, 438.1275]]), "67.0"))
    best = found["layouts"][0]
    assert (best["base"], best["stride"], best["enc"], best["unit"], best["nbytes"]) == (16, 16, "bcd_le", 10, 4)
    assert found["spec"]["rx_tone_offset"] == 8 and found["spec"]["tx_tone_offset"] == 10 and found["spec"]["tone_enc"] == "tone888"
    asm = json.loads(api.lab_assemble(str(FIX / "bf888sd_read_session.log")))
    assert Path(asm["bin_path"]).read_bytes() == FACTORY and asm["blocks"] >= 50
    imp = json.loads(api.lab_import_trace(str(FIX / "bf888sd_write_session.log")))
    assert imp["exchanges"] > 50 and imp["has_write"] and Path(imp["path"]).parent.name == "traces"
    spec = {"name": "demo 888", "vendor": "Baofeng", "model": "BF-888SD", "baud": 9600,
            "read_trace": str(FIX / "bf888sd_read_session.log"),
            "channels": {"count": 16, "base": 16, "stride": 16, "rx": {"offset": 0, "nbytes": 4, "enc": "bcd_le", "unit": 10},
                         "tx": {"offset": 4, "nbytes": 4, "enc": "bcd_le", "unit": 10},
                         "rx_tone": {"offset": 8, "enc": "tone888"}, "tx_tone": {"offset": 10, "enc": "tone888"},
                         "flags": {"offset": 12, "high_power": 3, "narrow": 2, "skip": 4}},
            "bands": [[400000000, 480000000]]}
    prev = json.loads(api.lab_preview_spec(json.dumps(spec), str(bin_path)))
    assert prev["count"] == 16 and prev["rows"][0]["rx"] == "430.12500"
    saved = json.loads(api.lab_save_spec(json.dumps(spec)))
    assert Path(saved["path"]).exists() and saved["model"] == "Lab: demo 888"
    assert "Lab: demo 888" in json.loads(api.list_models())["lab"]
    diff = json.loads(api.lab_diff(str(bin_path), str(bin_path)))
    assert diff["ranges"] == []


def test_lab_replay_read_and_probe(api, tmp_path):
    from walkie_programmer.lab import trace
    session = trace.exchanges(trace.load(FIX / "bf888sd_read_session.log"))
    dev = FakeDevice([(ex.tx, ex.rx or None) for ex in session])
    res = json.loads(api.lab_replay_read(dev, str(FIX / "bf888sd_read_session.log"), 9600, Progress()))
    assert Path(res["bin_path"]).read_bytes() == FACTORY and res["mismatches"] == 0
    silent_any = _AnyDevice()
    rep = json.loads(api.lab_probe(silent_any, Progress()))
    assert "answered none" in rep["report"] and rep["answered"] == 0
    assert os.listdir(tmp_path / "logs")


class _AnyDevice(FakeDevice):
    """A radio that never answers, whatever is sent and however often."""

    def __init__(self):
        super().__init__([])

    def write(self, data, timeoutMs):  # noqa: N803
        self._chunks = []
