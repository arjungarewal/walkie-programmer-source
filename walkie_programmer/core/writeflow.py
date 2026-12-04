"""The verified write both apps run: backup read, (for CHIRP drivers) a settle, write, verify read.

For CHIRP drivers the verify read waits for the radio to restart after the upload and is tried up to VERIFY_TRIES
times on a fresh link each time, SETTLE_SECONDS apart.

The caller encodes the channels first (a bad channel is its ``invalid_channel``, before any link opens), checks a
native radio's identity, and records the backup through ``on_backup``. Everything that goes wrong here is a
``UserError`` whose sentence keeps the real reason: ``not_responding``, ``cancelled``, ``upload_refused`` (a CHIRP
upload that failed before its first progress tick: nothing was sent), ``write_interrupted`` (any other write failure,
including a CHIRP upload that failed after a block went out), ``written_not_verified``.
"""
from __future__ import annotations

import re
import time
from dataclasses import dataclass
from typing import Callable, Optional, Union

from . import messages
from .channel import Channel
from .driver import Progress, RadioError, RadioImage
from .errors import UserError
from .link import BaseLink, LinkError, link_error_behind, untagged

UPLOAD_PREFIX = "CHIRP upload:"
CAUSE_MAX = 120
VERIFY_TRIES = 5  # verify reads tried after a CHIRP upload, SETTLE_SECONDS apart (the radio restarts)


@dataclass
class WriteOutcome:
    ok: bool
    mismatch: list[int]          # 1-based channel positions that read back differently
    backup: RadioImage           # the before-write read
    after: Optional[RadioImage] = None   # the verify read
    backup_time_text: str = ""   # messages.fmt_time of the backup, for the caller's banners


def _differs(a: Optional[Channel], b: Optional[Channel]) -> bool:
    if (a is None) != (b is None):
        return True
    return bool(a and b and (a.rx_hz, a.tx_hz, a.rx_tone, a.tx_tone) != (b.rx_hz, b.tx_hz, b.rx_tone, b.tx_tone))


_BYTES = re.compile(r"""b(['"])(?:\\.|(?!\1).)*\1""")
_EXT = r"(?:py|pyc|pyd|pyx|so|dll|exe|kt|java|jar|log|img|bin|json|csv|txt)"
# A path starts at a drive letter or at a separator that does not follow a word ("CTCSS/DCS" is not a path) and runs
# to a known file extension (spaces allowed, as in "C:\Users\A B\x.py"), else to the next blank.
_PATH = re.compile(r"""(?:\b[A-Za-z]:|(?<![\w.]))[\\/](?:[^\n'"]*?\.""" + _EXT + r"""\b|[^\s'",;()]+)""")
_HEX = re.compile(r"(?:\b0x[0-9A-Fa-f]+\b|\\x[0-9A-Fa-f]{2})")
_DANGLING = re.compile(r"\s+(?:at|in|from|got|to|of)$")
_CLASS = re.compile(r"^(?:[A-Za-z_]\w*\.)+[A-Za-z_]\w*(?:Exception|Error):\s*")


def cause_text(e: Union[str, BaseException]) -> str:
    """The first line of an exception (or text) for a user's sentence: no traceback, file paths, byte reprs, hex or
    Java/Python class name, at most CAUSE_MAX characters (cut between words, never with an ellipsis)."""
    lines = [ln.strip() for ln in str(e).splitlines() if ln.strip()]
    first = lines[0] if lines else ""
    text = _CLASS.sub("", _HEX.sub("", _PATH.sub("", _BYTES.sub("", first))).strip())
    cut = _HEX.sub("", _PATH.sub("", _BYTES.sub("", first))) != first   # a token was taken out
    text = re.sub(r"\s+([,;:.])", r"\1", re.sub(r"\s+", " ", text)).strip(" :;,.")  # no gap where a token was
    while cut and _DANGLING.search(text):  # "gone at <bytes>", "got <hex>", "in <path>" leave a dangling word
        text = _DANGLING.sub("", text).strip(" :;,.")
    if not text:
        return "no details" if isinstance(e, str) else type(e).__name__
    if len(text) <= CAUSE_MAX:
        return text
    cut = text[:CAUSE_MAX + 1].rsplit(" ", 1)[0] if " " in text[:CAUSE_MAX + 1] else text[:CAUSE_MAX]
    return cut.rstrip(" :;,.")   # cut between two words, no ellipsis


def link_cause(e: BaseException) -> str:
    """The words of the link failure ``e`` is or came from, sanitised and without the link's tag; "" when no link failed."""
    found = link_error_behind(e)
    return cause_text(untagged(found)) if found is not None else ""


def _cancelled() -> UserError:
    return UserError("cancelled", messages.cancelled())


def write_with_verify(driver_cls: type, open_link: Callable[[], BaseLink], image: RadioImage,
                      progress: Progress, cancel: Callable[[], bool], on_backup: Callable[[RadioImage], None],
                      *, name: str, model: Optional[str] = None, intended: Optional[list] = None,
                      bluetooth: bool = False) -> WriteOutcome:
    """Back the radio up, write ``image`` and read it back; ``mismatch`` lists channels that differ from ``intended``.

    ``open_link()`` returns an open link at the driver's baud; every link opened here is closed here. ``cancel`` is
    honoured before the backup read and until the write starts, never after. ``name``/``model`` name the radio in
    the sentences (model defaults to the driver's). ``intended`` defaults to ``image`` decoded. ``bluetooth``: the
    link is a Bluetooth one, so the sentences say what to check on the radio instead of naming a plug or a cable."""
    model = model or driver_cls.MODEL
    wanted = intended if intended is not None else driver_cls(None).decode(image)
    not_responding = messages.not_responding_as(name, model)
    interrupted = messages.write_interrupted_bluetooth if bluetooth else messages.write_interrupted_because

    def fail_unanswered(e: Exception) -> UserError:
        if cancel() or str(e) == "cancelled":
            return _cancelled()
        if bluetooth:
            return UserError("not_responding", messages.not_responding_bluetooth(name, model, link_cause(e)))
        return UserError("not_responding", not_responding)

    if cancel():
        raise _cancelled()
    try:
        link = open_link()
    except Exception as e:  # noqa: BLE001 - the port would not open: nothing was sent
        raise fail_unanswered(e) from None
    try:
        drv = driver_cls(link)
        progress(0, 0, messages.step(1, 3, messages.STEP_BACKING_UP))
        try:
            before = drv.read(progress)
        except Exception as e:  # noqa: BLE001 - nothing was written yet: whatever failed, this radio did not answer
            raise fail_unanswered(e) from None
        on_backup(before)
        backup_time_text = messages.fmt_time(before.read_at.isoformat())
        image.meta = dict(before.meta)
        if cancel():
            raise _cancelled()
        if driver_cls.SETTLE_SECONDS > 0:  # a fresh session: the radio answers junk right after the backup read
            first, link = link, None  # cleared first: a close that raises must not be closed again by the finally
            first.close()
            progress(0, 0, messages.step(2, 3, messages.step_settling()))
            time.sleep(driver_cls.SETTLE_SECONDS)
            if cancel():
                raise _cancelled()
            try:
                link = open_link()
            except Exception as e:  # noqa: BLE001 - nothing was written yet
                raise fail_unanswered(e) from None
            drv = driver_cls(link)
        link.cancel = None  # from here on the radio is being written: finish and verify, never stop half way
        link.log("write phase begins; cancel ignored until the verify read completes")
        progress(0, 0, messages.step(2, 3, messages.STEP_WRITING))
        ticks = []

        def counted(cur: int, total: int, msg: str) -> None:
            if cur > 0:   # a tick at 0 is CHIRP announcing the upload: nothing has gone out yet
                ticks.append(cur)
            progress(cur, total, msg)
        try:
            drv.write(image, counted)
        except RadioError as e:
            text = str(e)
            refusal = text.startswith(UPLOAD_PREFIX)
            cause = cause_text(text[len(UPLOAD_PREFIX):] if refusal else e)
            if refusal and not ticks:  # refused before a block went out: nothing was written
                raise UserError("upload_refused", messages.upload_refused(cause, backup_time_text)) from None
            raise UserError("write_interrupted", interrupted(name, backup_time_text, cause)) from None
        except Exception as e:  # noqa: BLE001 - bytes may have reached the radio: whatever failed, say so and why
            cause = (link_cause(e) if bluetooth else "") or cause_text(e)   # over Bluetooth without the link's tag
            raise UserError("write_interrupted", interrupted(name, backup_time_text, cause)) from None
        not_verified = UserError("written_not_verified", (messages.written_not_verified_bluetooth if bluetooth
                                                          else messages.written_not_verified)(name, backup_time_text))
        settle = driver_cls.SETTLE_SECONDS
        tries = VERIFY_TRIES if settle > 0 else 1
        for attempt in range(1, tries + 1):
            if settle > 0:  # the radio restarts after an upload and stays deaf for a few seconds
                if attempt > 1:  # it stayed silent: a fresh link for the next try
                    old_link, link = link, None  # cleared first: a close that raises must not be closed again
                    if old_link is not None:
                        old_link.close()
                progress(0, 0, messages.step(3, 3, messages.step_waiting_for_restart()))
                time.sleep(settle)
                if link is None:
                    try:
                        link = open_link()
                    except Exception as e:  # noqa: BLE001 - the port would not open this time: try again
                        if attempt == tries:
                            raise not_verified from e
                        continue
                    link.cancel = None
                    drv = driver_cls(link)
            progress(0, 0, messages.step(3, 3, messages.STEP_VERIFYING))
            try:
                after = drv.read(progress)
            except (RadioError, LinkError) as e:  # the radio stayed silent (or answered junk)
                if attempt == tries:
                    raise not_verified from e
                continue
            except Exception as e:  # noqa: BLE001 - the radio was written; only the check failed
                raise not_verified from e
            try:
                verified = drv.decode(after)
            except Exception as e:  # noqa: BLE001 - the radio was written; only the check failed
                raise not_verified from e
            break
    finally:
        if link is not None:
            link.close()
    mismatch = [i + 1 for i, (a, b) in enumerate(zip(verified, wanted)) if _differs(a, b)]
    return WriteOutcome(not mismatch, mismatch, before, after, backup_time_text)
