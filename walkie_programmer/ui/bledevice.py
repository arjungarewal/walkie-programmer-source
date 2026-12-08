"""Bluetooth LE on the PC: a radio in Wireless CPS mode as the port, and the scan that finds it.

The Android app does this in Kotlin (serial/BleSerialDevice.kt, BleRadios.kt, BleUart.kt); this is the same thing
over the ``bleak`` library. ``BleSerialDevice`` has the device interface radio_api drives (``open``, ``write``,
``read``, ``purge``, ``close``, ``isBluetooth``, ``address``), so the search, read, write with verify, backups and
plans run unchanged above it. On a UV-5R Mini the serial bytes travel on characteristic ``ffe1`` of service ``ffe0``.

bleak is asyncio; the app's jobs are plain threads. One event loop runs on its own thread for all Bluetooth work,
and every device method hands a coroutine to it and waits. bleak is imported only when Bluetooth is first used:
where it cannot load, ``available()`` is False and the app simply does not offer Bluetooth.
"""
from __future__ import annotations

import asyncio
import queue
import threading
import time
from dataclasses import dataclass, replace
from typing import Optional

SERVICE = "0000ffe0-0000-1000-8000-00805f9b34fb"
CHARACTERISTIC = "0000ffe1-0000-1000-8000-00805f9b34fb"
GENERIC_SERVICES = ("00001800-0000-1000-8000-00805f9b34fb", "00001801-0000-1000-8000-00805f9b34fb")
MINI_NAME = "walkie-talkie"   # the name every UV-5R Mini advertises in Wireless CPS mode
MAX_CHUNK = 244               # the largest write payload used (the hardware test's ceiling)
MIN_CHUNK = 20                # the payload of the default 23-byte MTU: the floor, whatever MTU is reported
SCAN_SECONDS = 20.0
OPEN_ATTEMPTS = 5
OPEN_BUDGET = 20.0            # seconds for all attempts: a radio restarting after an upload is picked up
RETRY_PAUSE = 1.0
CONNECT_WAIT = 6.0
WRITE_WAIT = 4.0

LOST_TEXT = "Bluetooth connection lost"
NOT_FOUND_TEXT = "Bluetooth radio not found"
FAILED_TEXT = "Bluetooth connection failed"
NO_SERIAL_TEXT = "This device has no serial channel"
WRITE_FAILED_TEXT = "Bluetooth write failed"
UNAVAILABLE_TEXT = "Bluetooth is not available on this PC"


# ---------------------------------------------------------------------------- the pure rules (BleUart.kt, BleRadios.kt)

@dataclass(frozen=True)
class Char:
    """One discovered characteristic with the properties that matter here."""
    service: str
    uuid: str
    notify: bool
    write: bool
    write_no_response: bool
    handle: object = None

    @property
    def writable(self) -> bool:
        return self.write or self.write_no_response


def choose(chars: list) -> Optional[tuple]:
    """The serial pair (rx notifies, tx is written; often one characteristic): ``ffe1`` when it notifies and writes;
    else the first outside the generic services that does both; else the first that notifies with the first that
    writes; None when there is none."""
    for c in chars:
        if c.uuid == CHARACTERISTIC and c.notify and c.writable:
            return c, c
    vendor = [c for c in chars if c.service not in GENERIC_SERVICES]
    for c in vendor:
        if c.notify and c.writable:
            return c, c
    rx = next((c for c in vendor if c.notify), None)
    tx = next((c for c in vendor if c.writable), None)
    return (rx, tx) if rx is not None and tx is not None else None


def chunks(data: bytes, mtu: int) -> list[bytes]:
    """``data`` in pieces of ``mtu - 3`` bytes, at most MAX_CHUNK and at least MIN_CHUNK; empty input gives none."""
    size = max(MIN_CHUNK, min(MAX_CHUNK, int(mtu) - 3))
    return [data[i:i + size] for i in range(0, len(data), size)]


def looks_like_radio(name: Optional[str], service_uuids) -> bool:
    """The device advertises the serial service ``ffe0``, or is called ``walkie-talkie`` (any case)."""
    return SERVICE in [str(u).lower() for u in service_uuids or []] or (name or "").strip().lower() == MINI_NAME


def signal_bars(rssi: int) -> int:
    """Signal bars, 1 to 4, from an rssi in dBm."""
    if rssi >= -60:
        return 4
    if rssi >= -70:
        return 3
    return 2 if rssi >= -80 else 1


def address_tail(address: str) -> str:
    return address[-5:]


def bluetooth_label(name: str, address: str) -> str:
    """How a Bluetooth radio is named in the app: "<name> (<last five characters of the address>)"."""
    return f"{name or 'radio'} ({address_tail(address)})"


@dataclass(frozen=True)
class BleRadio:
    """One device seen by the scan. ``looks_like_radio``: it advertises the serial service or the Mini's name.
    ``device`` is the scan's own device object: the connection is made with it."""
    address: str
    name: str
    rssi: int
    looks_like_radio: bool
    first_seen: int = 0
    device: object = None


def merge(rows: list, seen: BleRadio) -> list:
    """``rows`` with ``seen`` merged in: one row per address with the newest rssi (a name, the radio mark or the
    device object seen earlier is kept when this sighting lacks it), strongest first by signal bars, ties in the
    order first seen. So a row moves only when its signal changes by a whole bar: every Mini has the same name,
    and rows that swapped on every advertisement would let a click land on another radio."""
    old = next((r for r in rows if r.address == seen.address), None)
    if old is None:
        row = replace(seen, first_seen=max((r.first_seen for r in rows), default=-1) + 1)
    else:
        row = replace(seen, name=seen.name or old.name, looks_like_radio=seen.looks_like_radio or old.looks_like_radio,
                      first_seen=old.first_seen, device=seen.device if seen.device is not None else old.device)
    rest = [r for r in rows if r.address != seen.address]
    return sorted(rest + [row], key=lambda r: (-signal_bars(r.rssi), r.first_seen))


# ---------------------------------------------------------------------------- the Bluetooth thread

class _Loop:
    """One asyncio event loop on its own thread, for every Bluetooth call of the app."""

    def __init__(self) -> None:
        self._loop: Optional[asyncio.AbstractEventLoop] = None
        self._lock = threading.Lock()

    def loop(self) -> asyncio.AbstractEventLoop:
        with self._lock:
            if self._loop is None:
                ready = threading.Event()

                def run() -> None:
                    self._loop = asyncio.new_event_loop()
                    asyncio.set_event_loop(self._loop)
                    ready.set()
                    self._loop.run_forever()
                threading.Thread(target=run, name="walkie-bluetooth", daemon=True).start()
                ready.wait()
            return self._loop

    def run(self, coro, timeout: float):
        """Run a coroutine on the Bluetooth thread and wait for it; a timeout cancels it and raises TimeoutError."""
        future = asyncio.run_coroutine_threadsafe(coro, self.loop())
        try:
            return future.result(timeout)
        except BaseException:
            future.cancel()
            raise


LOOP = _Loop()
_AVAILABLE: Optional[bool] = None


def available() -> bool:
    """True when the Bluetooth library loads on this PC (it brings native files that may be absent or blocked)."""
    global _AVAILABLE
    if _AVAILABLE is None:
        try:
            import bleak  # noqa: F401
            _AVAILABLE = True
        except Exception:  # noqa: BLE001 - ImportError, or a native file Windows refused to load
            _AVAILABLE = False
    return _AVAILABLE


def _real_client(target, on_lost):
    from bleak import BleakClient
    return BleakClient(target, disconnected_callback=lambda client: on_lost(), timeout=CONNECT_WAIT)


# ---------------------------------------------------------------------------- the device

_LOST = object()   # wakes a waiting read on a disconnect; never returned


class BleSerialDevice:
    def __init__(self, address: str, label: str, scanned=None, client_factory=None, runner=None) -> None:
        """``scanned`` is the scan's device object (it knows the address type; without it bleak searches for the
        address first). ``client_factory(target, on_lost)`` and ``runner(coro, timeout)`` are for the tests."""
        self._address = address
        self.name = f"Bluetooth: {label}"
        self._target = scanned if scanned is not None else address
        self._factory = client_factory or _real_client
        self._run = runner or LOOP.run
        self._client = None
        self._rx: Optional[Char] = None
        self._tx: Optional[Char] = None
        self._mtu = 23
        self._queue: queue.Queue = queue.Queue()
        self._carry = b""
        self._connected = False
        self._closing = 0      # bumped by close(): an open in progress on another thread stops retrying

    # ------------------------------------------------------------------ the interface
    def isBluetooth(self) -> bool:  # noqa: N802
        return True

    def address(self) -> str:
        return self._address

    def open(self, baud: int) -> None:
        """Connect when not connected (``baud`` means nothing here). A second open on a live connection does
        nothing: one search opens many links on one device, as with the cable."""
        if self._connected:
            return
        if self._factory is _real_client and not available():
            raise OSError(UNAVAILABLE_TEXT)
        closing = self._closing
        deadline = time.monotonic() + OPEN_BUDGET
        last = FAILED_TEXT
        for attempt in range(1, OPEN_ATTEMPTS + 1):
            if self._closing != closing:
                break
            try:
                self._attempt(max(1.0, deadline - time.monotonic()))
                return
            except OSError as e:
                last = str(e)
            except Exception:  # noqa: BLE001 - bleak's own errors and timeouts: the cause is in the attempt's text
                last = FAILED_TEXT
            self._teardown()
            if last == NO_SERIAL_TEXT or attempt == OPEN_ATTEMPTS or time.monotonic() + RETRY_PAUSE >= deadline:
                break
            time.sleep(RETRY_PAUSE)
        raise OSError(last)

    def setParameters(self, baud: int, dataBits: int, stopBits: int, parity: int) -> None:  # noqa: N802,N803
        """Nothing to set: the bytes travel as they are."""

    def write(self, data, timeoutMs: int) -> None:  # noqa: N803
        client, tx = self._live()
        respond = not tx.write_no_response
        try:
            for piece in chunks(bytes(data), self._mtu):
                self._run(client.write_gatt_char(tx.handle, piece, response=respond), max(WRITE_WAIT, timeoutMs / 1000.0))
        except Exception:  # noqa: BLE001
            raise OSError(WRITE_FAILED_TEXT if self._connected else LOST_TEXT) from None

    def read(self, maxLen: int, timeoutMs: int) -> bytes:  # noqa: N803
        """What the radio sent within the timeout, at most ``maxLen`` bytes; b"" when nothing arrived."""
        max_len = max(1, int(maxLen))
        self._take_queued()
        if not self._carry:
            if not self._connected:
                raise OSError(LOST_TEXT)
            try:
                item = self._queue.get(timeout=max(0.001, timeoutMs / 1000.0))
            except queue.Empty:
                return b""
            if item is _LOST:
                raise OSError(LOST_TEXT)
            self._carry += item
            self._take_queued()
        out, self._carry = self._carry[:max_len], self._carry[max_len:]
        return out

    def purge(self, rx: bool, tx: bool) -> None:
        if rx:
            self._carry = b""
            while True:
                try:
                    item = self._queue.get_nowait()
                except queue.Empty:
                    break
                if item is _LOST:        # a disconnect must still reach the next read
                    self._queue.put(_LOST)
                    break

    def setRts(self, on: bool) -> None:  # noqa: N802
        """No such line over Bluetooth."""

    def setDtr(self, on: bool) -> None:  # noqa: N802
        """No such line over Bluetooth."""

    def close(self) -> None:
        self._closing += 1
        self._teardown()

    # ------------------------------------------------------------------ helpers
    def _live(self) -> tuple:
        if not self._connected or self._client is None or self._tx is None:
            raise OSError(LOST_TEXT)
        return self._client, self._tx

    def _take_queued(self) -> None:
        while True:
            try:
                item = self._queue.get_nowait()
            except queue.Empty:
                return
            if item is _LOST:
                self._queue.put(_LOST)
                return
            self._carry += item

    def _attempt(self, budget: float) -> None:
        """One connection attempt: connect, find the serial pair, switch notifications on. Raises on any failure."""
        client = self._factory(self._target, self._on_lost)
        self._client = client
        self._queue = queue.Queue()
        self._carry = b""
        received = self._queue.put

        async def connect() -> tuple:
            await client.connect()
            found = []
            for service in client.services:
                for c in service.characteristics:
                    props = set(c.properties)
                    found.append(Char(str(service.uuid).lower(), str(c.uuid).lower(), "notify" in props or "indicate" in props,
                                      "write" in props, "write-without-response" in props, c))
            pair = choose(found)
            if pair is None:
                return None, 0
            await client.start_notify(pair[0].handle, lambda sender, data: received(bytes(data)))
            return pair, int(getattr(client, "mtu_size", 23) or 23)
        try:
            pair, mtu = self._run(connect(), min(budget, CONNECT_WAIT * 2))
        except Exception as e:  # noqa: BLE001 - bleak's errors, Windows errors and timeouts alike: said in our own words
            text = str(e).lower()
            raise OSError(NOT_FOUND_TEXT if "not found" in text else FAILED_TEXT) from None
        if pair is None:
            raise OSError(NO_SERIAL_TEXT)
        self._rx, self._tx = pair
        self._mtu = mtu
        self._connected = True

    def _on_lost(self) -> None:
        """The link dropped (called on the Bluetooth thread): fail the waiting read at once."""
        if self._connected:
            self._connected = False
            self._queue.put(_LOST)

    def _teardown(self) -> None:
        client, self._client = self._client, None
        self._connected = False
        self._rx = self._tx = None
        self._carry = b""
        if client is not None:
            try:
                self._run(client.disconnect(), CONNECT_WAIT)
            except Exception:  # noqa: BLE001 - a link already gone is closed enough
                pass


# ---------------------------------------------------------------------------- the scan

class BleScan:
    """The scan behind "Radios nearby": ``start()`` runs for SCAN_SECONDS, ``radios()`` is what it has found so
    far, strongest first. Every Bluetooth call is guarded: an adapter that is off or missing means ``error`` is
    set and nothing is found, never a crash."""

    def __init__(self) -> None:
        self._rows: list = []
        self._lock = threading.Lock()
        self._task = None
        self.scanning = False
        self.error = ""

    def radios(self) -> list:
        with self._lock:
            return list(self._rows)

    def seen(self, radio: BleRadio) -> None:
        with self._lock:
            self._rows = merge(self._rows, radio)

    def start(self) -> bool:
        """Start a fresh scan (the list is cleared). False when Bluetooth cannot be used on this PC."""
        self.stop()
        with self._lock:
            self._rows = []
        self.error = ""
        if not available():
            self.error = UNAVAILABLE_TEXT
            return False
        self.scanning = True
        self._task = asyncio.run_coroutine_threadsafe(self._scan(), LOOP.loop())
        return True

    def stop(self) -> None:
        task, self._task = self._task, None
        self.scanning = False
        if task is not None:
            task.cancel()

    async def _scan(self) -> None:
        from bleak import BleakScanner

        def detected(device, adv) -> None:
            try:
                name = (adv.local_name or device.name or "").strip()
                self.seen(BleRadio(device.address, name, int(adv.rssi if adv.rssi is not None else -100),
                                   looks_like_radio(name, adv.service_uuids), device=device))
            except Exception:  # noqa: BLE001 - one unreadable advertisement is not the scan's end
                pass
        try:
            async with BleakScanner(detection_callback=detected):
                await asyncio.sleep(SCAN_SECONDS)
        except asyncio.CancelledError:
            raise
        except Exception:  # noqa: BLE001 - the adapter is off, missing, or Windows refused the scan
            self.error = "Bluetooth is off or missing on this PC. Turn it on in Windows Settings, then search again."
        finally:
            self.scanning = False
