"""The read both apps run right after the search found the radio: a settle, then the read, retried once.

The search's last probe ends with the radio leaving programming mode; a CHIRP driver's handshake sent straight after
gets no answer (hardware session 8: 0.73 s after the probe's exit, on the USB session the search handed over). So a
driver with ``SETTLE_SECONDS`` waits that long first, and a read that fails before any data came (identification)
is tried once more on a fresh session. A failure after data started flowing, or a cancel, is never retried.
"""
from __future__ import annotations

import time
from typing import Callable, Optional

from . import messages
from .driver import Progress, RadioError, RadioImage
from .errors import UserError
from .link import BaseLink, LinkError

RETRY_SETTLE = 1.0  # the wait before the second attempt when the driver itself needs none
SLICE = 0.25        # a settle with a cancel callable sleeps in slices this long, so Cancel lands quickly


def _cancelled() -> UserError:
    return UserError("cancelled", messages.cancelled())


def _settle(seconds: float, progress: Progress, cancel: Optional[Callable[[], bool]]) -> None:
    progress(0, 0, messages.step_settling())
    if cancel is None:
        time.sleep(seconds)
        return
    left = seconds
    while left > 1e-9:
        step = min(SLICE, left)
        time.sleep(step)
        left -= step
        if cancel():
            raise _cancelled()


def _note(link: BaseLink, text: str) -> None:
    log = getattr(link, "log", None)
    if callable(log):
        log(text)


def read_after_search(driver_cls: type, open_link: Callable[[], BaseLink], progress: Progress, *,
                      close_session: Optional[Callable[[], None]] = None,
                      cancel: Optional[Callable[[], bool]] = None) -> RadioImage:
    """Read the radio the search just found. ``open_link()`` returns an open link at the driver's baud (closed here;
    an error it raises propagates untouched). ``close_session()`` closes the session the search handed over (never
    raises) before the second attempt. Raises UserError("cancelled") when ``cancel()`` turns true after a settle."""
    settle = float(getattr(driver_cls, "SETTLE_SECONDS", 0.0) or 0.0)
    if settle > 0:
        _settle(settle, progress, cancel)
    for attempt in (1, 2):
        data_came = []

        def report(cur: int, total: int, text: str) -> None:
            if total > 0:
                data_came.append(True)
            progress(cur, total, text)
        link = open_link()
        try:
            _note(link, "read attempt 1 of 2" if attempt == 1 else "read attempt 2 of 2 on a fresh session")
            return driver_cls(link).read(report)
        except (RadioError, LinkError) as e:
            if attempt == 2 or data_came or str(e) == "cancelled" or (cancel is not None and cancel()):
                raise
            _note(link, f"read attempt 1 failed before any data ({e}); retrying on a fresh session")
        finally:
            link.close()
        if close_session is not None:
            close_session()
        _settle(settle or RETRY_SETTLE, progress, cancel)
    raise AssertionError("unreachable")  # pragma: no cover - the second attempt returns or raises
