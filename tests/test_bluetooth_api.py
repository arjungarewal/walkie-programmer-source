"""radio_api over Bluetooth: the remembered address, the write guards, the Bluetooth search and its sentence."""
import json
from pathlib import Path

import pytest

from tests.fakes import CancelWhen, FakeDevice, MiniRadio
from tests.test_radio_api import api, fast_search, read_script_with_detect  # noqa: F401 - fixtures
from walkie_programmer.core import messages
from walkie_programmer.core.driver import RadioImage
from walkie_programmer.core.errors import UserError
from walkie_programmer.core.radios import Registry
from walkie_programmer.lab import probe

ADDR = "11:22:33:44:55:66"
MINI = "CHIRP: Baofeng UV-5R Mini"


def raised(fn, *args) -> UserError:
    with pytest.raises(UserError) as e:
        fn(*args)
    return e.value


def test_registry_remembers_and_reloads_the_address(api):
    rid = api.REGISTRY.add("Mini", MINI).id
    assert api.REGISTRY.get(rid).ble_address == ""
    assert api.REGISTRY.set_ble_address(rid, " aa:bb:cc:dd:ee:ff ").ble_address == "AA:BB:CC:DD:EE:FF"
    reloaded = Registry(api.APP_DIR / "radios.json")
    reloaded.load()
    assert reloaded.get(rid).ble_address == "AA:BB:CC:DD:EE:FF"
    old = api.APP_DIR / "old.json"
    old.write_text(json.dumps({"radios": [{"id": "x", "name": "Old", "model": MINI}]}), encoding="utf-8")
    legacy = Registry(old)
    legacy.load()
    assert legacy.get("x").ble_address == ""


def test_radio_rows_carry_the_address(api):
    rid = api.REGISTRY.add("Mini", MINI).id
    api.REGISTRY.set_ble_address(rid, ADDR)
    assert json.loads(api.radios())[0]["ble_address"] == ADDR


def test_bluetooth_write_refused_for_a_model_without_ble_write(api):
    rid = api.REGISTRY.add("Cheap", "CHIRP: Baofeng BF-888").id
    dev = FakeDevice([], bluetooth=True, address=ADDR)
    err = raised(api.write, dev, rid, None, None)
    assert err.code == "bluetooth_write_unsupported"
    assert err.message == messages.bluetooth_write_unsupported("CHIRP: Baofeng BF-888")
    assert dev.pos == 0 and dev.opened_baud is None


def test_bluetooth_write_refused_for_another_radios_address(api):
    rid = api.REGISTRY.add("Mini A", MINI).id
    api.REGISTRY.set_ble_address(rid, "AA:BB:CC:DD:EE:FF")
    dev = FakeDevice([], bluetooth=True, address=ADDR)
    err = raised(api.write, dev, rid, None, None)
    assert err.code == "wrong_radio" and err.message == messages.wrong_bluetooth_radio("Mini A")
    assert dev.pos == 0 and dev.opened_baud is None


def test_same_address_in_another_case_is_the_same_radio(api):
    rid = api.REGISTRY.add("Mini A", MINI).id
    api.REGISTRY.set_ble_address(rid, ADDR)   # stored upper-case
    dev = FakeDevice([], bluetooth=True, address=ADDR.lower())
    err = raised(api.write, dev, rid, None, None)   # past the guard, this radio has no working copy to write
    assert err.code not in ("wrong_radio", "bluetooth_write_unsupported")


def test_a_cable_write_ignores_the_remembered_address(api):
    rid = api.REGISTRY.add("Mini A", MINI).id
    api.REGISTRY.set_ble_address(rid, "AA:BB:CC:DD:EE:FF")
    err = raised(api.write, FakeDevice([]), rid, None, None)
    assert err.code not in ("wrong_radio", "bluetooth_write_unsupported")


def test_not_answering_over_bluetooth_has_its_own_sentence(api):
    dev = FakeDevice([(None, None)] * 40, bluetooth=True, address=ADDR)
    err = raised(api.read, dev, None, None)
    assert err.code == "not_answering" and err.message == messages.not_answering_bluetooth()
    assert dev.pos <= len(probe.bluetooth_families())   # one handshake each, not the cable table


def test_assign_files_the_address_on_the_radio_not_in_the_backup(api):
    res = json.loads(api.read(FakeDevice(read_script_with_detect()), None, None))
    path = Path(res["staged"])
    image = RadioImage.load(path)
    image.meta["ble_address"] = ADDR.lower()
    image.save(path.parent, path.stem)
    rid = json.loads(api.assign(res["staged"], "", "A"))["radio_id"]
    assert api.REGISTRY.get(rid).ble_address == ADDR
    entry = api.HISTORY.entries(rid)[0]
    assert "ble_address" not in api.HISTORY.load(entry).meta
    assert "ble_address" not in Path(entry.path).with_suffix(".json").read_text(encoding="utf-8")


# --- a scripted UV-5R Mini: the whole read and write, over Bluetooth and over the cable -------------------------

PLAN = Path(__file__).parent / "fixtures" / "uv5r_mini_plan.bin"


def mini_in_the_list(api, name="Mini"):
    """A UV-5R Mini in the list whose working copy is the plan fixture with channel 1 edited; returns (id, the
    radio's own bytes before the edit)."""
    data = PLAN.read_bytes()
    rid = api.REGISTRY.add(name, MINI).id
    api.WORKSPACE.set_image(rid, RadioImage(MINI, data), "backup")
    channels = api.WORKSPACE.channels(rid)
    channels[0].rx_hz = channels[0].tx_hz = 433_500_000   # the plan has channel 1 on 446.00625 MHz
    api.WORKSPACE.update(rid, channels)
    return rid, data


def no_cable_words(message: str) -> bool:
    return not any(word in message.lower() for word in ("plug", "cable", "cabling"))


class NoConnection(FakeDevice):
    """A Bluetooth radio the phone cannot connect to (the Kotlin open() throws)."""

    def open(self, baud):
        raise RuntimeError("java.io.IOException: The radio did not connect")


def test_a_bluetooth_connection_that_fails_in_the_search_is_not_a_cable_sentence(api):
    err = raised(api.read, NoConnection([], bluetooth=True, address=ADDR), None, None)
    assert err.code == "cable_error"   # the code the app answers with Try again
    assert err.message == ("Couldn't reach the radio over Bluetooth (The radio did not connect). On the radio open Menu > "
                           "Wireless CPS and set it to ON, keep it within a metre or two, and press Read again.")
    assert no_cable_words(err.message) and "java" not in err.message
    cable = raised(api.read, NoConnection([]), None, None)
    assert cable.code == "cable_error" and cable.message == messages.cable_error("The radio did not connect")


def test_a_bluetooth_link_lost_mid_read_says_so_without_a_cable(api):
    dev = MiniRadio(PLAN.read_bytes(), lose=("R", 5), bluetooth=True, address=ADDR)
    err = raised(api.read, dev, None, None, MINI)
    assert err.code == "stopped_answering" and err.message == messages.stopped_answering_bluetooth(MINI)
    assert no_cable_words(err.message) and json.loads(api.unassigned()) == []
    cable = raised(api.read, MiniRadio(PLAN.read_bytes(), lose=("R", 5)), None, None, MINI)
    assert cable.code == "stopped_answering" and cable.message == messages.stopped_answering(MINI)


@pytest.mark.parametrize("bluetooth", [True, False])
def test_cancel_during_a_chirp_read_is_cancelled_not_stopped_answering(api, bluetooth):
    dev = MiniRadio(PLAN.read_bytes(), bluetooth=bluetooth, address=ADDR)
    err = raised(api.read, dev, None, CancelWhen(lambda: dev.seen["R"] >= 6), MINI)
    assert err.code == "cancelled" and err.message == messages.cancelled() and dev.seen["R"] == 6
    assert json.loads(api.unassigned()) == []


def test_a_bluetooth_connection_that_fails_before_a_write_keeps_its_cause(api):
    rid, _ = mini_in_the_list(api)
    err = raised(api.write, NoConnection([], bluetooth=True, address=ADDR), rid, None, None)
    assert err.code == "not_responding"
    assert err.message == messages.not_responding_bluetooth("Mini", MINI, "The radio did not connect")
    assert no_cable_words(err.message) and [e.kind for e in api.HISTORY.entries(rid)] == []
    cable = raised(api.write, NoConnection([]), rid, None, None)
    assert cable.code == "not_responding" and cable.message == messages.not_responding_as("Mini", MINI)


def test_a_verified_bluetooth_write_remembers_the_address(api):
    rid, data = mini_in_the_list(api)
    dev = MiniRadio(data, bluetooth=True, address=ADDR)
    rep = json.loads(api.write(dev, rid, None, None))
    assert rep["ok"] and rep["mismatch"] == [] and rep["banner"] == messages.write_ok("Mini")
    assert api.REGISTRY.get(rid).ble_address == ADDR
    assert set(dev.blocks) == {(0x80, 0x80)}   # Bluetooth-size blocks
    assert json.loads(api.radio_page(rid))["rows"][0]["channel"]["rx_hz"] == 433_500_000   # read back from the radio


def test_a_bluetooth_write_that_reads_back_differently_does_not_remember_the_address(api):
    rid, data = mini_in_the_list(api)
    dev = MiniRadio(data, deaf=True, bluetooth=True, address=ADDR)   # acknowledges every block, keeps none
    rep = json.loads(api.write(dev, rid, None, None))
    assert not rep["ok"] and rep["mismatch"] == [1] and dev.blocks
    assert api.REGISTRY.get(rid).ble_address == ""


def test_a_bluetooth_link_lost_mid_upload_is_an_interrupted_write_in_bluetooth_words(api):
    rid, data = mini_in_the_list(api)
    dev = MiniRadio(data, lose=("W", 5), bluetooth=True, address=ADDR)
    err = raised(api.write, dev, rid, None, None)
    (backup,) = [e for e in api.HISTORY.entries(rid) if e.kind == "before-write"]
    assert err.code == "write_interrupted"
    assert err.message == messages.write_interrupted_bluetooth("Mini", messages.fmt_time(backup.time), "Bluetooth connection lost")
    assert "half-written" in err.message and no_cable_words(err.message)
    assert api.REGISTRY.get(rid).ble_address == "" and json.loads(api.radio_page(rid))["state"] == "edited"


def test_cancel_after_the_upload_started_is_ignored_and_the_write_is_verified(api):
    """Once blocks go out the write runs to its check read: a Cancel tapped mid-upload must not leave a half-written radio."""
    rid, data = mini_in_the_list(api)
    dev = MiniRadio(data)
    rep = json.loads(api.write(dev, rid, None, CancelWhen(lambda: dev.seen["W"] >= 3)))
    assert rep["ok"] and rep["mismatch"] == [] and set(dev.blocks) == {(0x40, 0x40)}
    assert len(dev.blocks) == sum(-(-length // 0x40) for _, length in MiniRadio.REGIONS)   # every block went out
