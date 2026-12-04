from pathlib import Path

import pytest

from tests.fakes import CancelWhen, FakeDevice, MiniRadio
from walkie_programmer.android_link import AndroidLink
from walkie_programmer.core import messages
from walkie_programmer.core.driver import RadioError, RadioImage
from walkie_programmer.core.link import LinkError

chirp_bridge = pytest.importorskip("walkie_programmer.chirp_bridge")
pytest.importorskip("chirp")

ADDR = "AA:BB:CC:DD:13:D7"
PLAN = Path(__file__).parent / "fixtures" / "uv5r_mini_plan.bin"


def mini():
    from chirp import directory
    chirp_bridge.ensure_chirp()
    return chirp_bridge.make_driver(directory.get_radio("Baofeng_UV-5R_Mini"))


def bf888():
    from chirp import directory
    chirp_bridge.ensure_chirp()
    return chirp_bridge.make_driver(directory.get_radio("Baofeng_BF-888"))


class NoMethodDevice(FakeDevice):
    isBluetooth = None   # a fake without the method, like older test doubles


def test_a_bluetooth_device_makes_a_bluetooth_link():
    link = AndroidLink(FakeDevice([], bluetooth=True, address=ADDR), 115200, name="walkie-talkie")
    assert link.is_ble is True and link.ble_address == ADDR
    assert link.port == "/tmp/ttyBLE walkie-talkie"


def test_usb_and_fake_devices_are_not_bluetooth():
    for dev in (FakeDevice([]), NoMethodDevice([])):
        link = AndroidLink(dev, 9600)
        assert link.is_ble is False and link.ble_address == "" and not link.port.startswith("/tmp/ttyBLE")


def test_error_prefix_follows_the_link_type():
    usb = AndroidLink(FakeDevice([], fail_write=True), 9600)
    ble = AndroidLink(FakeDevice([], fail_write=True, bluetooth=True, address=ADDR), 9600)
    with pytest.raises(LinkError) as e_usb:
        usb.write(b"x")
    with pytest.raises(LinkError) as e_ble:
        ble.write(b"x")
    assert str(e_usb.value).startswith("USB serial: ") and str(e_ble.value).startswith("Bluetooth: ")
    from walkie_programmer import radio_api
    assert radio_api._cable_cause(e_ble.value) == radio_api._cable_cause(e_usb.value)


def test_ble_write_flag_only_on_models_chirp_can_upload_over_bluetooth():
    assert mini().BLE_WRITE is True and bf888().BLE_WRITE is False


def test_chirp_is_told_the_link_is_bluetooth():
    from chirp import platform
    cls = mini()
    ble = AndroidLink(FakeDevice([], bluetooth=True, address=ADDR), 115200, timeout=0.01)
    usb = AndroidLink(FakeDevice([]), 115200, timeout=0.01)
    for link in (ble, usb):
        with pytest.raises(RadioError):
            cls(link).read()        # the fake is silent: the read fails, after the platform was asked
    plat = platform.get_platform()
    assert plat.is_ble_serial(ble) is True and plat.is_ble_serial(usb) is False


def test_bluetooth_write_refused_for_a_model_without_ble_write():
    dev = FakeDevice([], bluetooth=True, address=ADDR)     # an empty script: any frame would raise AssertionError
    cls = bf888()
    image = RadioImage(cls.MODEL, bytes(992))
    with pytest.raises(RadioError) as e:
        cls(AndroidLink(dev, 9600, timeout=0.01)).write(image)
    assert messages.bluetooth_write_unsupported(cls.MODEL) in str(e.value) and dev.pos == 0


def test_upload_over_bluetooth_keeps_the_radios_bluetooth_setting_on(monkeypatch):
    cls = mini()
    data = bytearray(PLAN.read_bytes())
    sent = {}

    def fake_sync_out(self):
        sent["bluetooth"] = int(self._memobj.settings.bluetooth)
    monkeypatch.setattr(cls.RCLASS, "sync_out", fake_sync_out)
    image = RadioImage(cls.MODEL, bytes(data))
    off = cls(None)._radio_from_image(image)
    off._memobj.settings.bluetooth = 0
    image = RadioImage(cls.MODEL, bytes(off.get_mmap().get_packed()))
    cls(AndroidLink(FakeDevice([], bluetooth=True, address=ADDR), 115200, timeout=0.01)).write(image)
    assert sent["bluetooth"] == 1
    cls(AndroidLink(FakeDevice([]), 115200, timeout=0.01)).write(image)
    assert sent["bluetooth"] == 0        # over the cable the image goes out as it is
    assert int(cls(None)._radio_from_image(image)._memobj.settings.bluetooth) == 0   # the caller's image is untouched


# --- the upload's block size (a Mini crashes on cable-size blocks over Bluetooth: CHIRP issue 12251) -------------

def link_to(dev) -> AndroidLink:
    return AndroidLink(dev, 115200, timeout=0.01)


@pytest.mark.parametrize("bluetooth, size", [(True, 0x80), (False, 0x40)])
def test_mini_upload_sends_0x80_blocks_over_bluetooth_and_0x40_over_the_cable(bluetooth, size):
    cls, plan = mini(), PLAN.read_bytes()
    dev = MiniRadio(bytes(len(plan)), bluetooth=bluetooth, address=ADDR)
    cls(link_to(dev)).write(RadioImage(cls.MODEL, plan))
    assert set(dev.blocks) == {(size, size)}   # every data frame: its length byte and the data it carries
    assert len(dev.blocks) == sum(-(-length // size) for _, length in MiniRadio.REGIONS)
    differing = [i for i, (a, b) in enumerate(zip(dev.memory, plan)) if a != b]
    assert differing == ([0x8062] if bluetooth else [])   # all of it arrived; over Bluetooth only settings.bluetooth is forced on


def test_bluetooth_upload_is_refused_when_chirp_would_not_use_its_bluetooth_block_size(monkeypatch):
    """The app can update CHIRP: if its platform no longer calls our link Bluetooth, nothing must be sent."""
    from chirp import platform
    cls, plan = mini(), PLAN.read_bytes()
    chirp_bridge._tell_chirp_about_bluetooth()

    def not_bluetooth(pipe) -> bool:
        return False
    not_bluetooth._walkie_wrapped = True   # as if the bridge's own answer were already in place
    monkeypatch.setattr(platform.get_platform(), "is_ble_serial", not_bluetooth)
    monkeypatch.setattr(cls.RCLASS, "sync_out", lambda self: pytest.fail("must not upload"))
    dev = MiniRadio(plan, bluetooth=True, address=ADDR)
    with pytest.raises(RadioError) as e:
        cls(link_to(dev)).write(RadioImage(cls.MODEL, plan))
    assert str(e.value) == "CHIRP upload: " + messages.bluetooth_write_unsupported(cls.MODEL)
    assert dev.pos == 0 and dev.memory == plan
    cable = MiniRadio(plan)
    monkeypatch.setattr(cls.RCLASS, "sync_out", lambda self: None)
    cls(link_to(cable)).write(RadioImage(cls.MODEL, plan))   # the cable is not asked: no refusal


# --- a link that fails inside CHIRP keeps its own words (CHIRP's catch-all says "check your cable") --------------

def test_the_link_failure_is_found_behind_an_error_raised_over_it():
    from walkie_programmer.core.link import link_error_behind, untagged
    lost = LinkError("USB serial: USB get_status request failed")
    try:
        try:
            raise lost
        except:  # noqa: E722 - the way CHIRP's drivers catch it
            raise ValueError("check your cable")
    except ValueError as e:
        over_it = e
    assert link_error_behind(over_it) is lost and link_error_behind(lost) is lost
    assert untagged(lost) == "USB get_status request failed" and untagged(LinkError("Bluetooth: gone")) == "gone"
    try:
        try:
            raise lost
        except LinkError:
            raise ValueError("something else") from None
    except ValueError as e:
        cut_off = e
    assert link_error_behind(cut_off) is None and link_error_behind(ValueError("x")) is None and link_error_behind(None) is None


@pytest.mark.parametrize("bluetooth", [True, False])
def test_a_link_lost_mid_download_surfaces_the_links_own_cause(bluetooth):
    cls = mini()
    dev = MiniRadio(PLAN.read_bytes(), lose=("R", 5), bluetooth=bluetooth, address=ADDR)
    with pytest.raises(RadioError) as e:
        cls(link_to(dev)).read()
    assert str(e.value) == "CHIRP download: Bluetooth connection lost" and dev.seen["R"] == 5
    assert "cable" not in str(e.value) and "java" not in str(e.value)


@pytest.mark.parametrize("bluetooth", [True, False])
def test_a_link_lost_mid_upload_surfaces_the_links_own_cause(bluetooth):
    cls, plan = mini(), PLAN.read_bytes()
    dev = MiniRadio(bytes(len(plan)), lose=("W", 5), bluetooth=bluetooth, address=ADDR)
    with pytest.raises(RadioError) as e:
        cls(link_to(dev)).write(RadioImage(cls.MODEL, plan))
    assert str(e.value) == "CHIRP upload: Bluetooth connection lost" and len(dev.blocks) == 4
    assert "Error sending data" not in str(e.value)


def test_a_silent_bluetooth_radio_is_not_told_to_check_the_cabling(monkeypatch):
    """CHIRP's own sentence for a radio that stops answering names the connector and the cabling."""
    from chirp.drivers import baofeng_common
    monkeypatch.setattr(baofeng_common, "STIMEOUT", 0.05)   # CHIRP waits 1.5 s for each reply: only the wait is cut
    cls, plan = mini(), PLAN.read_bytes()

    class GoesSilent(MiniRadio):
        def write(self, data, timeoutMs):  # noqa: N803
            super().write(data, timeoutMs)
            if self.seen["R"] >= 3:
                self._chunks = []
    for bluetooth, text in ((True, "CHIRP download: No response from radio"),
                            (False, "CHIRP download: No response from radio. Check connector and cabling!")):
        with pytest.raises(RadioError) as e:
            cls(link_to(GoesSilent(plan, bluetooth=bluetooth, address=ADDR))).read()
        assert str(e.value) == text


# --- Cancel inside CHIRP is a cancel (CHIRP's catch-alls turn the link's "cancelled" into a radio error) ---------

def test_cancel_mid_download_is_a_cancel():
    cls = mini()
    dev = MiniRadio(PLAN.read_bytes(), bluetooth=True, address=ADDR)
    link = link_to(dev)
    link.cancel = CancelWhen(lambda: dev.seen["R"] >= 6)
    with pytest.raises(LinkError) as e:
        cls(link).read()
    assert str(e.value) == "cancelled" and dev.seen["R"] == 6


def test_cancel_during_the_handshake_is_a_cancel():
    """CHIRP's handshake loop swallows the failure and reports "No response": the link's cancel token still decides."""
    cls = mini()
    dev = MiniRadio(PLAN.read_bytes())
    link = link_to(dev)
    link.cancel = CancelWhen(lambda: dev.pos >= 1)
    with pytest.raises(LinkError) as e:
        cls(link).read()
    assert str(e.value) == "cancelled" and dev.pos == 1 and dev.seen["R"] == 0


def test_cancel_mid_upload_is_reported_as_the_links_cancel_for_the_write_flow_to_judge():
    """write_with_verify clears the link's cancel before it writes; a driver used without it still says what happened."""
    cls, plan = mini(), PLAN.read_bytes()
    dev = MiniRadio(bytes(len(plan)))
    link = link_to(dev)
    link.cancel = CancelWhen(lambda: dev.seen["W"] >= 3)
    with pytest.raises(LinkError) as e:
        cls(link).write(RadioImage(cls.MODEL, plan))
    assert str(e.value) == "cancelled" and len(dev.blocks) == 3
