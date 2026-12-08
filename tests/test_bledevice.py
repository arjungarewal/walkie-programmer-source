"""Bluetooth on the PC (walkie_programmer/ui/bledevice.py): the pure rules, and the device over a fake bleak client.

The fake client speaks through the real Bluetooth thread (an asyncio loop), so the hand-off between the job's
thread and that loop is what runs in the app. No Bluetooth adapter is touched.
"""
import json
import time
from pathlib import Path
from types import SimpleNamespace

import pytest

from tests.fakes import MiniRadio
from tests.test_radio_api import api, fast_search  # noqa: F401 - fixtures
from walkie_programmer.ui import bledevice as ble
from walkie_programmer.ui.bledevice import BleRadio, BleSerialDevice, Char

ADDR = "11:22:33:44:55:66"
MINI = "CHIRP: Baofeng UV-5R Mini"
PLAN = Path(__file__).parent / "fixtures" / "uv5r_mini_plan.bin"
OTHER = "0000aaa0-0000-1000-8000-00805f9b34fb"


def char(uuid, notify=False, write=False, no_response=False, service=OTHER):
    return Char(service, uuid, notify, write, no_response)


# --- the pure rules ---------------------------------------------------------------------------------------------

def test_choose_prefers_ffe1_then_one_that_does_both_then_a_split_pair():
    serial = char(ble.CHARACTERISTIC, notify=True, no_response=True, service=ble.SERVICE)
    both = char("0000aaa1-0000-1000-8000-00805f9b34fb", notify=True, write=True)
    rx = char("0000aaa2-0000-1000-8000-00805f9b34fb", notify=True)
    tx = char("0000aaa3-0000-1000-8000-00805f9b34fb", write=True)
    generic = char("00002a05-0000-1000-8000-00805f9b34fb", notify=True, write=True, service=ble.GENERIC_SERVICES[1])
    assert ble.choose([generic, rx, tx, both, serial]) == (serial, serial)
    assert ble.choose([generic, rx, tx, both]) == (both, both)
    assert ble.choose([generic, rx, tx]) == (rx, tx)
    assert ble.choose([generic, rx]) is None and ble.choose([generic]) is None and ble.choose([]) is None
    read_only = char(ble.CHARACTERISTIC, notify=True, service=ble.SERVICE)     # ffe1 that cannot be written is not it
    assert ble.choose([read_only, both]) == (both, both)


def test_chunks_follow_the_mtu_within_the_floor_and_the_ceiling():
    data = bytes(range(256)) * 2
    assert [len(c) for c in ble.chunks(data, 517)] == [244, 244, 24]          # never more than the tested ceiling
    assert [len(c) for c in ble.chunks(data[:50], 23)] == [20, 20, 10]        # the default MTU
    assert [len(c) for c in ble.chunks(data[:50], 5)] == [20, 20, 10]         # a nonsense MTU still gets the floor
    assert ble.chunks(b"", 517) == [] and b"".join(ble.chunks(data, 100)) == data


def test_looks_like_radio_signal_bars_and_labels():
    assert ble.looks_like_radio("Walkie-Talkie ", []) and ble.looks_like_radio(None, [ble.SERVICE.upper()])
    assert not ble.looks_like_radio("Headphones", ["0000180f-0000-1000-8000-00805f9b34fb"]) and not ble.looks_like_radio(None, None)
    assert [ble.signal_bars(r) for r in (-40, -60, -61, -70, -71, -80, -81, -100)] == [4, 4, 3, 3, 2, 2, 1, 1]
    assert ble.bluetooth_label("walkie-talkie", ADDR) == "walkie-talkie (55:66)" and ble.bluetooth_label("", ADDR) == "radio (55:66)"


def test_merge_keeps_one_row_per_address_and_rows_only_move_by_a_whole_bar():
    a = BleRadio("AA", "walkie-talkie", -65, True, device="devA")
    b = BleRadio("BB", "walkie-talkie", -66, True)
    rows = ble.merge(ble.merge([], a), b)
    assert [r.address for r in rows] == ["AA", "BB"] and [r.first_seen for r in rows] == [0, 1]
    rows = ble.merge(rows, BleRadio("BB", "", -62, False))                     # same bar: no swap; name and mark are kept
    assert [r.address for r in rows] == ["AA", "BB"] and rows[1].name == "walkie-talkie" and rows[1].looks_like_radio
    rows = ble.merge(rows, BleRadio("BB", "", -50, False))                     # a whole bar stronger: it moves up
    assert [r.address for r in rows] == ["BB", "AA"] and rows[1].device == "devA"
    rows = ble.merge(rows, BleRadio("AA", "", -64, True))                      # the scan's device object is kept
    assert next(r for r in rows if r.address == "AA").device == "devA" and len(rows) == 2


# --- the device over a fake client ------------------------------------------------------------------------------

class FakeClient:
    """What the device uses of a bleak client. ``radio`` (a MiniRadio) answers writes through the notify callback."""

    def __init__(self, radio=None, mtu=517, chars=None, fail_connects=0, log=None):
        serial = SimpleNamespace(uuid=ble.CHARACTERISTIC, properties=["notify", "write-without-response", "write", "read"])
        self.services = [SimpleNamespace(uuid=ble.SERVICE, characteristics=chars if chars is not None else [serial])]
        self.radio, self.mtu_size, self.fail_connects = radio, mtu, fail_connects
        self.log = log if log is not None else []
        self.notify = None
        self.connected = False
        self.on_lost = None

    async def connect(self):
        self.log.append("connect")
        if self.fail_connects > 0:
            self.fail_connects -= 1
            raise TimeoutError("no answer")
        self.connected = True

    async def start_notify(self, handle, callback):
        self.notify = callback

    async def write_gatt_char(self, handle, data, response=False):
        if not self.connected:
            raise RuntimeError("not connected")
        self.log.append(("write", bytes(data), response))
        if self.radio is not None:
            self.radio.write(bytes(data), 0)
            reply = self.radio.read(4096, 0)
            for i in range(0, len(reply), 120):                       # as notifications arrive: in pieces
                self.notify(None, bytearray(reply[i:i + 120]))

    async def disconnect(self):
        self.log.append("disconnect")
        self.connected = False

    def drop(self):
        self.connected = False
        self.on_lost()


def device(client, **kw):
    def factory(target, on_lost):
        client.on_lost = on_lost
        client.target = target
        return client
    return BleSerialDevice(ADDR, "walkie-talkie (55:66)", client_factory=factory, **kw)


def test_open_write_read_and_close():
    client = FakeClient()
    dev = device(client, scanned="scan-object")
    assert dev.isBluetooth() and dev.address() == ADDR and dev.name == "Bluetooth: walkie-talkie (55:66)"
    dev.open(9600)
    dev.open(115200)                                                  # the search opens link after link: one connection
    assert client.log == ["connect"] and client.target == "scan-object"
    dev.setParameters(9600, 8, 1, 0)
    dev.setRts(True)
    dev.setDtr(True)
    dev.write(bytes(600), 2000)
    assert [len(d) for kind, d, r in client.log[1:]] == [244, 244, 112] and not client.log[1][2]   # no-response writes
    assert dev.read(16, 30) == b""                                    # silence: empty after the timeout
    client.notify(None, bytearray(b"hello "))
    client.notify(None, bytearray(b"world"))
    assert dev.read(5, 200) == b"hello" and dev.read(64, 200) == b" world"
    client.notify(None, bytearray(b"stale"))
    dev.purge(True, False)
    assert dev.read(16, 20) == b""
    dev.close()
    dev.close()                                                       # twice is fine
    assert client.log[-1] == "disconnect"
    with pytest.raises(OSError, match="Bluetooth connection lost"):
        dev.write(b"x", 100)


def test_open_retries_while_the_radio_restarts(monkeypatch):
    monkeypatch.setattr(time, "sleep", lambda s: None)
    client = FakeClient(fail_connects=2)
    dev = device(client)
    dev.open(9600)
    assert client.log.count("connect") == 3
    never = FakeClient(fail_connects=99)
    with pytest.raises(OSError, match="Bluetooth connection failed"):
        device(never).open(9600)
    assert never.log.count("connect") == ble.OPEN_ATTEMPTS


def test_a_device_without_a_serial_channel_is_refused_at_once():
    battery = SimpleNamespace(uuid="00002a19-0000-1000-8000-00805f9b34fb", properties=["read"])
    client = FakeClient(chars=[battery])
    with pytest.raises(OSError, match="This device has no serial channel"):
        device(client).open(9600)
    assert client.log.count("connect") == 1                           # trying again would find the same thing


def test_a_dropped_link_fails_the_waiting_read_at_once():
    client = FakeClient()
    dev = device(client)
    dev.open(9600)
    client.notify(None, bytearray(b"ab"))
    client.drop()
    assert dev.read(8, 50) == b"ab"                                   # what arrived before the drop is still delivered
    started = time.monotonic()
    with pytest.raises(OSError, match="Bluetooth connection lost"):
        dev.read(8, 5000)
    assert time.monotonic() - started < 1.0
    dev.open(9600)                                                    # the next open connects again from scratch
    assert client.log.count("connect") == 2


def test_the_shared_bluetooth_read_and_write_run_over_the_pc_device(api):  # noqa: F811
    """radio_api's Bluetooth search, read and verified write through BleSerialDevice, against a fake UV-5R Mini."""
    radio = MiniRadio(PLAN.read_bytes())
    dev = device(FakeClient(radio))
    res = json.loads(api.read(dev, None, None))
    assert res["model"] == MINI
    rid = json.loads(api.assign(res["staged"], "", "Mini"))["radio_id"]
    assert api.REGISTRY.get(rid).ble_address == ADDR                  # the address is filed with the radio
    page = json.loads(api.radio_page(rid))
    first = page["rows"][0]["channel"]
    api.edit_channel(rid, 1, json.dumps({**first, "rx_hz": 433_500_000, "tx_hz": 433_500_000}))
    radio2 = MiniRadio(radio.memory)
    rep = json.loads(api.write(device(FakeClient(radio2)), rid, None, None))
    assert rep["ok"] and rep["mismatch"] == [] and set(radio2.blocks) == {(0x80, 0x80)}     # Bluetooth-size blocks
    assert json.loads(api.radio_page(rid))["rows"][0]["channel"]["rx_hz"] == 433_500_000
