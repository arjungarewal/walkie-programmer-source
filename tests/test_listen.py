"""lab.listen: say nothing, record what the radio sends at each baud while it powers on."""
import json
import os

import pytest

from tests.fakes import FakeCancel, FakeDevice
from walkie_programmer.core.link import BaseLink
from walkie_programmer.lab import listen


class Clock:
    def __init__(self):
        self.t = 100.0

    def __call__(self):
        return self.t


@pytest.fixture
def clock(monkeypatch):
    c = Clock()
    monkeypatch.setattr(listen, "_clock", c)
    monkeypatch.setattr(listen.time, "sleep", lambda s: None)
    return c


class FakeRadioLink(BaseLink):
    """Each read takes 0.3 s of the fake clock; `emits` maps baud -> (seconds after open, bytes)."""

    def __init__(self, clock, baud, emits=None, fail=False):
        super().__init__()
        self.clock, self.baud, self.fail = clock, baud, fail
        self.start = clock.t
        self.pending = dict(emits or {}).get(baud)
        self.closed = False
        self.notes = []
        self.reset = False

    def log(self, message):
        self.notes.append(message)

    def reset_input(self):
        self.reset = True

    def write(self, data):  # pragma: no cover - listen never writes
        raise AssertionError("listen must not write to the radio")

    def read(self, n):
        if self.fail:
            raise OSError("device unplugged")
        if self.pending and self.pending[0] <= 0.0 and self.clock.t == self.start:
            data, rest = self.pending[1][:n], self.pending[1][n:]   # already buffered when the port opened
            self.pending = (0.0, rest) if rest else None
            self.clock.t += 0.01
            return data
        self.clock.t += 0.3
        if self.pending and self.clock.t - self.start >= self.pending[0] - 1e-9:
            at, rest = self.pending
            data, rest = rest[:n], rest[n:]
            self.pending = (at, rest) if rest else None
            return data
        return b""

    def close(self):
        self.closed = True


def factory_for(clock, links, open_fails=None, **kw):
    """`open_fails` maps baud -> how many times opening that baud raises before it works."""
    fails = dict(open_fails or {})

    def make(baud):
        if fails.get(baud, 0) > 0:
            fails[baud] -= 1
            raise OSError("cannot open port")
        link = FakeRadioLink(clock, baud, **kw)
        links.append(link)
        return link
    return make


def test_boot_banner_at_9600_only(clock):
    links = []
    progress = []
    res = listen.listen(factory_for(clock, links, emits={9600: (1.5, b"BOOT\r\n")}), progress=lambda *a: progress.append(a))
    assert [h.baud for h in res] == listen.BAUDS and len(res) == 8
    assert [h.baud for h in res if h.total] == [9600]
    (hit,) = [h for h in res if h.total]
    assert hit.total == 6 and hit.first_at == pytest.approx(1.5, abs=0.01)
    assert all(link.closed and not link.reset for link in links)   # nothing purged: buffered bytes are the radio's
    assert [link.notes for link in links][3] == ["listen @ 9600"]
    assert progress[0] == (1, 8, "Listening at 1200 baud, 8 s left: switch the radio off and on now")
    assert not any("…" in m or "..." in m for _, _, m in progress)
    assert hit.summary().startswith("9600 baud: 6 bytes in 1 burst, first at 1.5 s:")
    assert hit.summary().endswith("42 4f 4f 54 0d 0a")
    text = listen.report(res)
    assert text.splitlines()[0] == "The radio sent 6 bytes at 9600 baud."
    assert "+1.5 s   42 4f 4f 54 0d 0a" in text and "BOOT.." in text
    assert "1200 baud: nothing" in text


def test_one_byte_is_singular(clock):
    res = listen.listen(factory_for(clock, [], emits={2400: (1.0, b"\x55")}), bauds=[2400])
    assert listen.headline(res) == "The radio sent 1 byte at 2400 baud."
    assert res[0].summary().startswith("2400 baud: 1 byte in 1 burst,")


def test_silence_everywhere(clock):
    res = listen.listen(factory_for(clock, []))
    text = listen.report(res)
    assert text.splitlines()[0] == "The radio sent nothing at any baud rate."
    assert sum(1 for line in text.splitlines() if line.endswith("baud: nothing")) == 8


def test_buffered_bytes_are_kept_at_zero_seconds(clock):
    res = listen.listen(factory_for(clock, [], emits={1200: (0.0, b"OK")}), bauds=[1200])
    assert res[0].chunks == [(0.0, b"OK")]


def test_burst_over_two_reads_is_joined_with_the_first_stamp(clock):
    data = bytes(range(100))   # 64 bytes on one read, 36 on the next
    res = listen.listen(factory_for(clock, [], emits={9600: (1.5, data)}), bauds=[9600])
    ((at, got),) = res[0].chunks
    assert got == data and at == pytest.approx(1.5, abs=0.01)


def test_cancel_during_third_baud_ends_run_quietly(clock):
    links = []

    def cancel():
        return len(links) == 3 and links[-1].clock.t - links[-1].start > 1.0

    res = listen.listen(factory_for(clock, links), cancel=cancel)
    assert [h.baud for h in res] == listen.BAUDS[:3]
    assert res[-1].note == "cancelled" and all(link.closed for link in links)
    assert listen.headline(res) == ("The radio sent nothing at the 2 baud rates that were listened to "
                                    "(cancelled during 4800 baud).")


def test_read_error_becomes_note_and_next_baud_runs(clock):
    links = []
    res = listen.listen(factory_for(clock, links, fail=True), bauds=[9600, 19200])
    assert [h.baud for h in res] == [9600, 19200]
    assert all(link.closed for link in links)
    assert res[0].summary() == "9600 baud: nothing (error: device unplugged)"


def test_cable_that_never_opens(clock):
    res = listen.listen(factory_for(clock, [], open_fails={b: 2 for b in listen.BAUDS}))
    assert len(res) == 8 and all(h.failed for h in res)
    text = listen.report(res)
    assert text.splitlines()[0] == "Could not listen: the cable did not open at any baud rate."
    assert "1200 baud: nothing (error: cannot open port)" in text


def test_one_baud_that_does_not_open_is_not_called_silent(clock):
    res = listen.listen(factory_for(clock, [], open_fails={4800: 2}))
    assert [h.baud for h in res if h.failed] == [4800]
    assert listen.headline(res) == ("The radio sent nothing at the 7 baud rates that were listened to "
                                    "(1 could not be opened or read).")
    res = listen.listen(factory_for(clock, [], open_fails={4800: 2}, emits={9600: (1.0, b"hi")}))
    assert listen.headline(res) == ("The radio sent 2 bytes at 9600 baud "
                                    "(listened fully at 7 baud rates; 1 could not be opened or read).")


def test_open_is_retried_once(clock, monkeypatch):
    pauses = []
    monkeypatch.setattr(listen.time, "sleep", pauses.append)
    links = []
    res = listen.listen(factory_for(clock, links, open_fails={9600: 1}), bauds=[9600])
    assert res[0].note == "" and len(links) == 1 and links[0].closed
    assert pauses == [listen.OPEN_RETRY_PAUSE]


def test_long_stream_timeline_is_capped(clock):
    big = bytes(range(256)) * 20
    res = listen.listen(factory_for(clock, [], emits={4800: (0.0, big)}), bauds=[4800], seconds=30)
    assert res[0].summary().endswith(" ..") and res[0].summary().startswith("4800 baud: 5120 bytes in 1 burst,")
    lines = res[0].timeline()
    assert lines[0].startswith("+0.0 s   00 01 02") and len(lines) == listen.TIMELINE_CAP // listen.ROW + 1
    assert "more bytes not shown" in lines[-1]


class _SilentDevice(FakeDevice):
    def __init__(self):
        super().__init__([])


@pytest.fixture
def android_api(tmp_path, monkeypatch):
    import importlib
    from walkie_programmer import android_api, paths
    monkeypatch.setattr(paths, "APP_DIR", tmp_path)
    for name in ("BACKUPS", "LOGS", "EXPORTS", "LAB_DRIVERS", "LIB"):
        monkeypatch.setattr(paths, name, tmp_path / name.lower())
    importlib.reload(android_api)
    android_api.init(str(tmp_path))
    monkeypatch.setattr(listen.time, "sleep", lambda s: None)
    return android_api


def _listen_log(tmp_path):
    (log,) = [f for f in os.listdir(tmp_path / "logs") if f.startswith("serial-listen-")]
    return tmp_path / "logs" / log


def test_android_lab_listen_json(android_api, tmp_path):
    out = json.loads(android_api.lab_listen(_SilentDevice(), None, FakeCancel(), seconds=0.05))
    assert out["heard"] == 0 and "sent nothing" in out["report"]
    assert out["errors"] == 0 and out["listened"] == 8
    assert [b["baud"] for b in out["bauds"]] == listen.BAUDS
    assert out["bauds"][0] == {"baud": 1200, "bytes": 0, "first_at": None}
    assert "# listen @ 9600" in _listen_log(tmp_path).read_text(encoding="utf-8")


def test_android_lab_listen_one_baud(android_api, tmp_path):
    out = json.loads(android_api.lab_listen(_SilentDevice(), None, FakeCancel(), seconds=0.05, bauds="9600"))
    assert [b["baud"] for b in out["bauds"]] == [9600] and out["listened"] == 1
    assert "9600 baud" in out["report"] and "1200" not in out["report"]
    two = json.loads(android_api.lab_listen(_SilentDevice(), None, FakeCancel(), seconds=0.05, bauds="9600, 115200"))
    assert [b["baud"] for b in two["bauds"]] == [9600, 115200]


def test_android_lab_listen_cancelled(android_api, tmp_path):
    out = json.loads(android_api.lab_listen(_SilentDevice(), None, FakeCancel(after=3), seconds=5))
    assert out["listened"] < 8 and out["errors"] == 0 and "cancelled during" in out["report"]
    log = _listen_log(tmp_path)
    assert "# listen @ 1200" in log.read_text(encoding="utf-8")
    os.remove(log)   # fails on Windows while the file is still open
