"""core.writeflow.write_with_verify: backup, settle for CHIRP drivers, write, verify, and the reason kept on failure."""
import pytest

from tests.test_android_api import FACTORY, write_script
from walkie_programmer.core import messages, writeflow
from walkie_programmer.core.driver import RadioError, RadioImage
from walkie_programmer.core.errors import UserError
from walkie_programmer.core.link import FakeLink, LinkError
from walkie_programmer.drivers import baofeng_888sd as d888

STEP_TEXTS = ["Step 1 of 3: backing up", "Step 2 of 3: Giving the radio a moment", "Step 2 of 3: writing", "Step 3 of 3: verifying"]
WAITING = "Step 3 of 3: Waiting for the radio to restart"
CHIRP_STEPS = STEP_TEXTS[:3] + [WAITING, STEP_TEXTS[3]]


class Links:
    """An open_link factory handing out one FakeLink per script, recording every opening and close."""

    def __init__(self, *scripts):
        self.scripts = list(scripts)
        self.opened: list[FakeLink] = []
        self.closed: list[FakeLink] = []

    def __call__(self):
        link = FakeLink(self.scripts[len(self.opened)])
        real_close = link.close

        def close():
            self.closed.append(link)
            real_close()
        link.close = close
        self.opened.append(link)
        return link


class Steps:
    def __init__(self):
        self.calls = []

    def __call__(self, cur, total, msg):
        self.calls.append(msg)

    def steps(self):
        return [m for m in self.calls if m.startswith("Step")]


@pytest.fixture
def sleeps(monkeypatch):
    asked = []
    monkeypatch.setattr(writeflow.time, "sleep", asked.append)
    return asked


# --- the M-13 Pro through CHIRP -----------------------------------------------------

def m13():
    pytest.importorskip("chirp")
    from tests.test_chirp_bridge import m13_driver
    return m13_driver()


def m13_read_script():
    from walkie_programmer.drivers import baofeng_uv17pro as duv
    script = [(duv.IDENT_MAGIC, duv.ACK), (b"\x46", bytes(16)), (b"\x4d", b"UV13S   +L00000"), (duv.POST_IDENT[2][0], duv.ACK)]
    plain = bytes(range(64))
    for addr, _ in duv.BLOCK_PLAN:
        frame = b"R" + addr.to_bytes(2, "big") + b"\x40"
        script.append((frame, frame + duv.crypt(plain)))
    return script


def m13_image(cls):
    return cls(FakeLink(m13_read_script())).read()


def test_chirp_write_settles_and_reopens_the_link(monkeypatch):
    cls = m13()
    image = m13_image(cls)
    uploads = []
    monkeypatch.setattr(cls.RCLASS, "sync_out", lambda self: uploads.append(self.pipe))
    links, steps, backups = Links(m13_read_script(), m13_read_script()), Steps(), []
    sleeps = []

    def sleep(seconds):  # the settle: link A closed, B not opened yet; the restart wait: B open and written
        sleeps.append((seconds, len(links.opened), [lk in links.closed for lk in links.opened]))
    monkeypatch.setattr(writeflow.time, "sleep", sleep)
    out = writeflow.write_with_verify(cls, links, image, steps, lambda: False, backups.append, name="Arjun's M-13")
    assert cls.SETTLE_SECONDS == 3.0 and sleeps == [(cls.SETTLE_SECONDS, 1, [True]), (cls.SETTLE_SECONDS, 2, [True, False])]
    assert len(links.opened) == 2 and links.closed == links.opened  # A closed before the settle, B after the verify
    a, b = links.opened
    assert a.finished() and b.finished() and uploads == [b]  # the write and the verify read both went over link B
    assert steps.steps() == CHIRP_STEPS
    assert out.ok and out.mismatch == [] and len(backups) == 1 and out.backup is backups[0]


def test_refused_upload_keeps_the_chirp_text(monkeypatch, sleeps):
    from chirp import errors
    cls = m13()
    image = m13_image(cls)

    def refuse(self):
        raise errors.RadioError("Image not supported by radio")
    monkeypatch.setattr(cls.RCLASS, "sync_out", refuse)
    links, backups = Links(m13_read_script(), []), []
    with pytest.raises(UserError) as e:
        writeflow.write_with_verify(cls, links, image, Steps(), lambda: False, backups.append, name="Arjun's M-13")
    assert e.value.code == "upload_refused"
    backup_time = messages.fmt_time(backups[0].read_at.isoformat())
    assert e.value.message == messages.upload_refused("Image not supported by radio", backup_time)
    assert e.value.message.endswith(f"Your backup from {backup_time} is kept.")
    assert "Image not supported by radio" in e.value.message and "CHIRP upload" not in e.value.message
    assert len(backups) == 1 and links.closed == links.opened


def test_cancel_during_the_settle_stops_before_writing(monkeypatch):
    cls = m13()
    image = m13_image(cls)
    asked = []
    monkeypatch.setattr(writeflow.time, "sleep", asked.append)
    monkeypatch.setattr(cls.RCLASS, "sync_out", lambda self: pytest.fail("must not write after a cancel"))
    links, backups = Links(m13_read_script(), m13_read_script()), []
    with pytest.raises(UserError) as e:
        writeflow.write_with_verify(cls, links, image, Steps(), lambda: bool(asked), backups.append, name="A")
    assert e.value.code == "cancelled" and len(backups) == 1 and links.closed == links.opened


# --- a native radio ------------------------------------------------------------------

def edited_888():
    drv = d888.Baofeng888SD(None)
    factory = RadioImage("BF-888SD", FACTORY)
    channels = drv.decode(factory)
    channels[0].rx_hz = channels[0].tx_hz = 446_006_250
    return drv.encode(channels, factory)


def test_native_driver_has_no_settle(sleeps):
    image = edited_888()
    links, steps, backups = Links(write_script(image.data, image.data)), Steps(), []
    out = writeflow.write_with_verify(d888.Baofeng888SD, links, image, steps, lambda: False, backups.append, name="A")
    assert out.ok and len(links.opened) == 1 and links.opened[0].finished() and links.closed == links.opened
    assert sleeps == [] and steps.steps() == [STEP_TEXTS[0], STEP_TEXTS[2], STEP_TEXTS[3]]
    assert "moment" not in " ".join(steps.calls) and backups[0].data == FACTORY
    assert "restart" not in " ".join(steps.calls)


def test_native_verify_failure_is_one_try_on_the_same_link(monkeypatch, sleeps):
    """A native driver keeps the single verify read: no waiting step, no extra link."""
    image = edited_888()
    real_read, reads = d888.Baofeng888SD.read, []

    def read(self, progress=None):
        reads.append(self.link)
        if len(reads) > 1:
            raise RadioError("no answer")
        return real_read(self, progress) if progress else real_read(self)
    monkeypatch.setattr(d888.Baofeng888SD, "read", read)
    links, steps, backups = Links(write_script(image.data, image.data)), Steps(), []
    with pytest.raises(UserError) as e:
        writeflow.write_with_verify(d888.Baofeng888SD, links, image, steps, lambda: False, backups.append, name="A")
    assert e.value.code == "written_not_verified" and len(reads) == 2 and reads[0] is reads[1]
    assert len(links.opened) == 1 and links.closed == links.opened and sleeps == []
    assert steps.steps() == [STEP_TEXTS[0], STEP_TEXTS[2], STEP_TEXTS[3]]


def test_other_failure_is_interrupted_with_a_cause(monkeypatch, sleeps):
    image = edited_888()

    def boom(self, image, progress=None):
        raise RuntimeError("java.io.IOException: USB gone at b'\\x06\\x00' in C:\\walkie\\drivers\\x.py\n"
                           "Traceback (most recent call last):\n  File \"/usr/lib/x.py\", line 3")
    monkeypatch.setattr(d888.Baofeng888SD, "write", boom)
    links, backups = Links(write_script(image.data, image.data)), []
    with pytest.raises(UserError) as e:
        writeflow.write_with_verify(d888.Baofeng888SD, links, image, Steps(), lambda: False, backups.append, name="A")
    assert e.value.code == "write_interrupted" and "USB gone" in e.value.message and len(backups) == 1
    for junk in ("Traceback", "x.py", "b'", "\\x06", "java.io", "\n"):
        assert junk not in e.value.message
    assert e.value.message.startswith("Writing to A was interrupted") and links.closed == links.opened


def test_cause_is_one_short_line():
    cause = writeflow.cause_text(RadioError("x" * 300 + "\nmore"))
    assert len(cause) <= 120 and "more" not in cause and "…" not in cause
    words = writeflow.cause_text("the radio did not answer the block request " * 6)
    assert len(words) <= 120 and "…" not in words and not words.endswith(" ")
    assert ("the radio did not answer the block request " * 6).startswith(words + " ")   # cut between two words
    assert writeflow.cause_text(RuntimeError("")) == "RuntimeError"


@pytest.mark.parametrize("raw, expected", [
    ("tone mode CTCSS/DCS/DTCS is not supported", "tone mode CTCSS/DCS/DTCS is not supported"),
    (r"cannot load C:\x.py", "cannot load"),
    (r"cannot load C:\Users\Some User\chirp\drivers\uv5r.py", "cannot load"),
    (r"Radio did not ack block 0x0040, got \x06\x15", "Radio did not ack block"),
    (r"failed reading from C:\x.log", "failed reading"),
    (r"expected 0x06 got", "expected"),
    (r"short reply to b'\x02'", "short reply"),
    (r"timeout at 0x1F00 in", "timeout"),
    (r"bad block of 0x40", "bad block"),
    ("the radio is not logged in", "the radio is not logged in"),   # nothing was cut: the last word stays
])
def test_cause_keeps_words_and_drops_paths_and_hex(raw, expected):
    assert writeflow.cause_text(raw) == expected


def test_failed_backup_read_says_not_responding(sleeps):
    links, backups = Links([(None, None)] * 40), []
    with pytest.raises(UserError) as e:
        writeflow.write_with_verify(d888.Baofeng888SD, links, edited_888(), Steps(), lambda: False, backups.append, name="A")
    assert e.value.code == "not_responding" and e.value.message == messages.not_responding_as("A", "BF-888SD")
    assert backups == [] and links.closed == links.opened


def test_write_sentences_have_no_chirp_prefix(sleeps):
    cls = m13()
    links = Links([(None, None)] * 400)
    with pytest.raises(UserError) as e:
        writeflow.write_with_verify(cls, links, m13_image(cls), Steps(), lambda: False, lambda img: None, name="A")
    assert e.value.code == "not_responding" and cls.MODEL.startswith("CHIRP: ")
    assert "CHIRP: " not in e.value.message and messages.display_model(cls.MODEL) in e.value.message


def test_cancel_before_the_backup_opens_nothing():
    links = Links()
    with pytest.raises(UserError) as e:
        writeflow.write_with_verify(d888.Baofeng888SD, links, edited_888(), Steps(), lambda: True, lambda img: None, name="A")
    assert e.value.code == "cancelled" and links.opened == []


def test_chirp_failure_before_any_upload_tick_is_a_refusal(monkeypatch, sleeps):
    from chirp import errors
    cls = m13()
    image = m13_image(cls)

    def refuse_first(self):
        raise errors.RadioError("Radio did not respond to upload ident")
    monkeypatch.setattr(cls.RCLASS, "sync_out", refuse_first)
    with pytest.raises(UserError) as e:
        writeflow.write_with_verify(cls, Links(m13_read_script(), []), image, Steps(), lambda: False, lambda img: None, name="A")
    assert e.value.code == "upload_refused" and "Radio did not respond to upload ident" in e.value.message


def test_a_zero_status_tick_is_not_an_upload_tick(monkeypatch, sleeps):
    from types import SimpleNamespace
    from chirp import errors
    cls = m13()
    image = m13_image(cls)

    def refuse_after_a_zero_tick(self):
        self.status_fn(SimpleNamespace(cur=0, max=100, msg="Cloning to radio"))   # nothing sent yet
        raise errors.RadioError("Radio did not respond to upload ident")
    monkeypatch.setattr(cls.RCLASS, "sync_out", refuse_after_a_zero_tick)
    with pytest.raises(UserError) as e:
        writeflow.write_with_verify(cls, Links(m13_read_script(), []), image, Steps(), lambda: False, lambda img: None, name="A")
    assert e.value.code == "upload_refused" and "Your backup from" in e.value.message


def test_chirp_failure_after_an_upload_tick_is_interrupted(monkeypatch, sleeps):
    from types import SimpleNamespace
    from chirp import errors
    cls = m13()
    image = m13_image(cls)

    def fail_mid_upload(self):
        self.status_fn(SimpleNamespace(cur=1, max=100, msg="Cloning to radio"))
        raise errors.RadioError("Radio did not ack block 0x0040")
    monkeypatch.setattr(cls.RCLASS, "sync_out", fail_mid_upload)
    backups = []
    with pytest.raises(UserError) as e:
        writeflow.write_with_verify(cls, Links(m13_read_script(), []), image, Steps(), lambda: False, backups.append, name="A")
    backup_time = messages.fmt_time(backups[0].read_at.isoformat())
    assert e.value.code == "write_interrupted" and "Radio did not ack block" in e.value.message and "0x" not in e.value.message
    assert f"Backups ({backup_time})" in e.value.message and "half-written" in e.value.message
    assert "CHIRP upload" not in e.value.message


def test_on_backup_failure_propagates_and_closes_the_link(sleeps):
    links = Links(write_script(FACTORY, FACTORY))

    def broken(img):
        raise OSError("disk full")
    with pytest.raises(OSError, match="disk full"):
        writeflow.write_with_verify(d888.Baofeng888SD, links, edited_888(), Steps(), lambda: False, broken, name="A")
    assert len(links.opened) == 1 and links.closed == links.opened


def test_cancel_between_backup_and_write_keeps_the_backup(monkeypatch, sleeps):
    monkeypatch.setattr(d888.Baofeng888SD, "write", lambda self, image, progress=None: pytest.fail("must not write"))
    links, backups = Links(write_script(FACTORY, FACTORY)), []
    with pytest.raises(UserError) as e:
        writeflow.write_with_verify(d888.Baofeng888SD, links, edited_888(), Steps(), lambda: bool(backups), backups.append, name="A")
    assert e.value.code == "cancelled" and len(backups) == 1 and links.closed == links.opened


def test_second_link_that_will_not_open_says_not_responding(monkeypatch, sleeps):
    cls = m13()
    image = m13_image(cls)
    monkeypatch.setattr(cls.RCLASS, "sync_out", lambda self: pytest.fail("must not write"))
    links, backups = Links(m13_read_script()), []

    def open_link():
        if links.opened:
            raise RuntimeError("java.io.IOException: open failed")
        return links()
    with pytest.raises(UserError) as e:
        writeflow.write_with_verify(cls, open_link, image, Steps(), lambda: False, backups.append, name="A")
    assert e.value.code == "not_responding" and len(backups) == 1 and links.closed == links.opened


def test_chirp_verify_read_failure_is_not_verified(monkeypatch, sleeps):
    """All VERIFY_TRIES verify reads meet a silent radio: written but not verified, the backup kept."""
    cls = m13()
    image = m13_image(cls)
    monkeypatch.setattr(cls.RCLASS, "sync_out", lambda self: None)
    silent = [[] for _ in range(writeflow.VERIFY_TRIES)]  # link B takes the write; B and every later link stay silent
    links, steps, backups = Links(m13_read_script(), *silent), Steps(), []
    with pytest.raises(UserError) as e:
        writeflow.write_with_verify(cls, links, image, steps, lambda: False, backups.append, name="A")
    assert e.value.code == "written_not_verified" and len(backups) == 1 and links.closed == links.opened
    backup_time = messages.fmt_time(backups[0].read_at.isoformat())
    assert e.value.message == messages.written_not_verified("A", backup_time)
    assert isinstance(e.value.__cause__, (RadioError, LinkError))  # the real reason is kept
    assert writeflow.VERIFY_TRIES == 5 and len(links.opened) == 1 + writeflow.VERIFY_TRIES  # A, B, then four more
    assert sleeps == [cls.SETTLE_SECONDS] * (1 + writeflow.VERIFY_TRIES)  # the settle, then one wait per try
    assert steps.steps() == STEP_TEXTS[:3] + [WAITING, STEP_TEXTS[3]] * writeflow.VERIFY_TRIES


def test_chirp_verify_read_waits_for_the_restart_and_retries(monkeypatch, sleeps):
    """The radio restarts after the upload: two silent verify reads, then the third link reads it back."""
    cls = m13()
    image = m13_image(cls)
    monkeypatch.setattr(cls.RCLASS, "sync_out", lambda self: None)
    links, steps, backups = Links(m13_read_script(), [], [], m13_read_script()), Steps(), []
    out = writeflow.write_with_verify(cls, links, image, steps, lambda: False, backups.append, name="A")
    assert out.ok and out.mismatch == [] and out.after is not None and len(backups) == 1
    assert len(links.opened) == 4 and links.closed == links.opened  # A (backup), B (upload), then three verify links
    assert links.opened[3].finished()
    assert sleeps == [cls.SETTLE_SECONDS] * 4  # the settle, then a wait before each of the three verify reads
    assert WAITING in steps.steps()
    assert steps.steps() == STEP_TEXTS[:3] + [WAITING, STEP_TEXTS[3]] * 3


def test_chirp_verify_retries_past_junk_that_breaks_the_chirp_driver(monkeypatch, sleeps):
    """A restarting radio answering junk makes the CHIRP driver raise struct.error: still a retry, not the end."""
    import struct
    cls = m13()
    image = m13_image(cls)
    monkeypatch.setattr(cls.RCLASS, "sync_out", lambda self: None)
    real_sync_in, calls = cls.RCLASS.sync_in, []

    def sync_in(self):
        calls.append(1)
        if len(calls) == 2:  # the first verify read (call 1 is the backup)
            struct.unpack(">I", b"\x00")
        return real_sync_in(self)
    monkeypatch.setattr(cls.RCLASS, "sync_in", sync_in)
    links, backups = Links(m13_read_script(), [], m13_read_script()), []
    out = writeflow.write_with_verify(cls, links, image, Steps(), lambda: False, backups.append, name="A")
    assert out.ok and out.after is not None and len(backups) == 1
    assert len(calls) == 3 and len(links.opened) == 3 and links.closed == links.opened
    assert sleeps == [cls.SETTLE_SECONDS] * 3  # the settle, then a wait before each of the two verify reads


# --- over Bluetooth: the same outcomes, in Bluetooth words ---------------------------

def no_cable_words(message):
    return not any(word in message.lower() for word in ("plug", "cable"))


def test_bluetooth_radio_that_does_not_answer_is_named_without_a_cable(sleeps):
    links, backups = Links([(None, None)] * 40), []
    with pytest.raises(UserError) as e:
        writeflow.write_with_verify(d888.Baofeng888SD, links, edited_888(), Steps(), lambda: False, backups.append,
                                    name="A", bluetooth=True)
    assert e.value.code == "not_responding" and e.value.message == messages.not_responding_bluetooth("A", "BF-888SD")
    assert no_cable_words(e.value.message) and backups == [] and links.closed == links.opened


def test_bluetooth_connection_that_will_not_open_keeps_its_cause(sleeps):
    def open_link():
        raise LinkError("Bluetooth: java.io.IOException: The radio did not connect")
    with pytest.raises(UserError) as e:
        writeflow.write_with_verify(d888.Baofeng888SD, open_link, edited_888(), Steps(), lambda: False, lambda img: None,
                                    name="A", bluetooth=True)
    assert e.value.code == "not_responding"
    assert e.value.message == messages.not_responding_bluetooth("A", "BF-888SD", "The radio did not connect")
    assert no_cable_words(e.value.message) and "java" not in e.value.message
    with pytest.raises(UserError) as e:
        writeflow.write_with_verify(d888.Baofeng888SD, open_link, edited_888(), Steps(), lambda: False, lambda img: None,
                                    name="A", bluetooth=False)
    assert e.value.message == messages.not_responding_as("A", "BF-888SD")   # the cable sentence is unchanged


def test_bluetooth_write_interrupted_keeps_the_cause_and_the_backup(monkeypatch, sleeps):
    image = edited_888()

    def boom(self, image, progress=None):
        raise LinkError("Bluetooth: Bluetooth connection lost")
    monkeypatch.setattr(d888.Baofeng888SD, "write", boom)
    links, backups = Links(write_script(image.data, image.data)), []
    with pytest.raises(UserError) as e:
        writeflow.write_with_verify(d888.Baofeng888SD, links, image, Steps(), lambda: False, backups.append,
                                    name="A", bluetooth=True)
    backup_time = messages.fmt_time(backups[0].read_at.isoformat())
    assert e.value.code == "write_interrupted"
    assert e.value.message == messages.write_interrupted_bluetooth("A", backup_time, "Bluetooth connection lost")
    assert "half-written" in e.value.message and f"Backups ({backup_time})" in e.value.message and no_cable_words(e.value.message)


def test_bluetooth_write_not_verified_is_told_without_a_cable(monkeypatch, sleeps):
    image = edited_888()
    real_read, reads = d888.Baofeng888SD.read, []

    def read(self, progress=None):
        reads.append(1)
        if len(reads) > 1:
            raise RadioError("no answer")
        return real_read(self, progress) if progress else real_read(self)
    monkeypatch.setattr(d888.Baofeng888SD, "read", read)
    links, backups = Links(write_script(image.data, image.data)), []
    with pytest.raises(UserError) as e:
        writeflow.write_with_verify(d888.Baofeng888SD, links, image, Steps(), lambda: False, backups.append,
                                    name="A", bluetooth=True)
    backup_time = messages.fmt_time(backups[0].read_at.isoformat())
    assert e.value.code == "written_not_verified"
    assert e.value.message == messages.written_not_verified_bluetooth("A", backup_time) and no_cable_words(e.value.message)


def test_a_cancel_that_surfaces_from_the_write_itself_is_interrupted_never_a_quiet_cancel(monkeypatch, sleeps):
    """Once blocks may have gone out the radio may be half-written: a "cancelled" link error from the write says so."""
    image = edited_888()
    writing = []

    def cancelled_mid_write(self, image, progress=None):
        writing.append(True)   # the user taps Cancel while the write is under way
        raise LinkError("cancelled")
    monkeypatch.setattr(d888.Baofeng888SD, "write", cancelled_mid_write)
    links, backups = Links(write_script(image.data, image.data)), []
    with pytest.raises(UserError) as e:
        writeflow.write_with_verify(d888.Baofeng888SD, links, image, Steps(), lambda: bool(writing), backups.append, name="A")
    assert e.value.code == "write_interrupted" and "half-written" in e.value.message and len(backups) == 1
