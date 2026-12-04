"""core/readflow.read_after_search: the read right after the search found the radio (settle, one retry)."""
import pytest

from walkie_programmer.core import messages, readflow
from walkie_programmer.core.driver import RadioError, RadioImage
from walkie_programmer.core.errors import UserError
from walkie_programmer.core.link import LinkError


class Link:
    def __init__(self):
        self.closed, self.notes = False, []

    def log(self, message):
        self.notes.append(message)

    def close(self):
        self.closed = True


def driver(fails=(), settle=3.0, error=RadioError, tick_first=False):
    """A driver class whose n-th instance (1-based) in ``fails`` fails its read; ``tick_first``: after one block."""
    class Driver:
        SETTLE_SECONDS = settle
        MODEL = "CHIRP: Fake FX-1"
        made = 0

        def __init__(self, link):
            type(self).made += 1
            self.n, self.link = type(self).made, link

        def read(self, progress):
            if self.n in fails:
                if tick_first:
                    progress(1, 10, "Reading")
                raise error("no answer")
            progress(10, 10, "Reading")
            return RadioImage(self.MODEL, b"\x01" * 16, {})
    return Driver


@pytest.fixture
def run(monkeypatch):
    sleeps, texts, links, closes = [], [], [], []
    monkeypatch.setattr(readflow.time, "sleep", sleeps.append)

    def go(cls, **kw):
        def open_link():
            links.append(Link())
            return links[-1]
        kw.setdefault("close_session", lambda: closes.append(1))
        return readflow.read_after_search(cls, open_link, lambda cur, total, text: texts.append(text), **kw)
    go.sleeps, go.texts, go.links, go.closes = sleeps, texts, links, closes
    return go


def test_a_failed_identification_is_retried_on_a_fresh_session(run):
    img = run(driver(fails={1}))
    assert img.data == b"\x01" * 16 and len(run.links) == 2 and all(link.closed for link in run.links)
    assert run.closes == [1] and run.sleeps == [3.0, 3.0] and run.texts.count(messages.step_settling()) == 2
    assert any("attempt 1 of 2" in n for n in run.links[0].notes)
    assert any("attempt 2 of 2 on a fresh session" in n for n in run.links[1].notes)


def test_success_first_time(run):
    run(driver())
    assert len(run.links) == 1 and run.closes == [] and run.sleeps == [3.0] and run.links[0].closed


def test_a_failure_after_data_flowed_is_not_retried(run):
    with pytest.raises(RadioError):
        run(driver(fails={1}, tick_first=True))
    assert len(run.links) == 1 and run.closes == [] and run.links[0].closed


def test_a_second_failure_propagates(run):
    with pytest.raises(RadioError):
        run(driver(fails={1, 2}))
    assert len(run.links) == 2 and run.closes == [1]


def test_no_settle_for_a_native_driver_but_the_retry_still_waits(run):
    run(driver(fails={1}, settle=0.0))
    assert run.sleeps == [1.0] and run.texts.count(messages.step_settling()) == 1 and len(run.links) == 2


def test_a_link_error_is_retried_too(run):
    run(driver(fails={1}, error=LinkError))
    assert len(run.links) == 2 and run.closes == [1]


def test_no_close_session_still_retries(run):
    run(driver(fails={1}), close_session=None)
    assert len(run.links) == 2 and run.closes == []


def test_cancel_during_the_settle_lands_after_one_slice(run):
    with pytest.raises(UserError) as e:
        run(driver(), cancel=lambda: bool(run.sleeps))
    assert e.value.code == "cancelled" and run.links == [] and run.sleeps == [readflow.SLICE]


def test_with_a_cancel_the_settle_sleeps_in_slices_of_the_same_total(run):
    run(driver(fails={1}), cancel=lambda: False)
    assert set(run.sleeps) == {readflow.SLICE} and sum(run.sleeps) == 6.0 and len(run.links) == 2


def test_a_cancel_during_the_retry_settle_opens_no_second_link(run):
    with pytest.raises(UserError) as e:
        run(driver(fails={1}), cancel=lambda: len(run.links) == 1 and run.closes == [1])
    assert e.value.code == "cancelled" and len(run.links) == 1 and run.closes == [1]


def test_a_cancelled_read_is_not_retried(run):
    with pytest.raises(LinkError):
        run(driver(fails={1}, error=lambda _: LinkError("cancelled")))
    assert len(run.links) == 1 and run.closes == []
