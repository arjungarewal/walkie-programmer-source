"""Listen: say nothing and record whatever the radio sends while the user switches it off and on.

Some radios print a boot banner, answer a key combination held at power-on (an "Engineering Mode") or chatter
when PTT is pressed. Any byte at any baud proves the jack carries data and tells the baud rate. Nothing is ever
written to the radio; every byte read also lands in the serial log through the link.
"""
from __future__ import annotations

import time
from dataclasses import dataclass, field
from typing import Callable, Optional

from ..core.link import BaseLink, SerialLink

BAUDS = [1200, 2400, 4800, 9600, 19200, 38400, 57600, 115200]
SLICE = 64             # bytes asked for per read; the link's own timeout (0.2 to 0.4 s) bounds each read
TIMELINE_CAP = 2048    # bytes of timeline shown per baud in the report (the log keeps everything)
ROW = 16               # bytes per timeline row
OPEN_RETRY_PAUSE = 0.5  # the CH340 sometimes refuses an open right after a close; one retry after this pause


def _clock() -> float:
    return time.monotonic()


def _n(count: int, word: str) -> str:
    return f"{count} {word}" if count == 1 else f"{count} {word}s"


def hexrow(data: bytes) -> str:
    """Bytes as two-digit lowercase hex separated by spaces: b"PR" -> "50 52"."""
    return " ".join(f"{b:02x}" for b in data)


def asciirow(data: bytes) -> str:
    """CHIRP hexprint style: printable ASCII as is, anything else as a dot."""
    return "".join(chr(b) if 32 <= b < 127 else "." for b in data)


@dataclass
class Heard:
    baud: int
    chunks: list[tuple[float, bytes]] = field(default_factory=list)  # (seconds since the baud's start, bytes)
    note: str = ""   # "error: ..." when the port did not open or a read failed, "cancelled" when the user stopped

    @property
    def total(self) -> int:
        return sum(len(c) for _, c in self.chunks)

    @property
    def first_at(self) -> Optional[float]:
        return self.chunks[0][0] if self.chunks else None

    @property
    def failed(self) -> bool:
        return self.note.startswith("error")

    def data(self) -> bytes:
        return b"".join(c for _, c in self.chunks)

    def summary(self) -> str:
        if self.chunks:
            head = self.data()[:32]
            more = " .." if self.total > 32 else ""
            line = (f"{self.baud} baud: {_n(self.total, 'byte')} in {_n(len(self.chunks), 'burst')}, "
                    f"first at {self.first_at:.1f} s: {hexrow(head)}{more}")
        else:
            line = f"{self.baud} baud: nothing"
        return f"{line} ({self.note})" if self.note else line

    def timeline(self, cap: int = TIMELINE_CAP) -> list[str]:
        """`+2.1 s    50 52 4f 47 52 41 4d  PROGRAM`, 16 bytes a row, at most `cap` bytes."""
        lines: list[str] = []
        shown = 0
        for at, chunk in self.chunks:
            for i in range(0, len(chunk), ROW):
                if shown >= cap:
                    lines.append(f"({self.total - shown} more bytes not shown; all of them are in the serial log)")
                    return lines
                part = chunk[i:i + ROW]
                stamp = f"+{at:.1f} s" if i == 0 else ""
                lines.append(f"{stamp:<8} {hexrow(part):<{ROW * 3 - 1}}  {asciirow(part)}")
                shown += len(part)
        return lines


def _open(link_factory: Callable[[int], BaseLink], baud: int) -> BaseLink:
    try:
        return link_factory(baud)
    except Exception:  # noqa: BLE001 - a transient open glitch; the second failure is the one reported
        time.sleep(OPEN_RETRY_PAUSE)
        return link_factory(baud)


def listen(link_factory: Callable[[int], BaseLink], bauds: Optional[list[int]] = None, seconds: float = 8.0,
           progress: Optional[Callable[[int, int, str], None]] = None,
           cancel: Optional[Callable[[], bool]] = None) -> list[Heard]:
    """Open a link at each baud and only read for `seconds`; return one Heard per baud tried.

    Nothing is purged at the start of a baud: whatever is already buffered was sent by the radio (reopening the
    port cleared the previous baud's bytes) and is recorded at 0.0 s. After that a burst is stamped when the read
    that brought its first bytes returns, so stamps are accurate to within one read timeout. Reads that follow each
    other without a silent read in between are joined into one burst with the first read's stamp.

    A link that does not open is retried once after a short pause; if it still fails, or a read raises, the baud's
    Heard carries the error as its note and the next baud still runs. When `cancel()` turns true the current baud
    stops reading at once, its link is closed and the run ends there: the results so far (that baud included,
    noted "cancelled") are returned and no exception is raised.
    """
    bauds = list(BAUDS if bauds is None else bauds)
    results: list[Heard] = []
    for i, baud in enumerate(bauds, 1):
        heard = Heard(baud)
        results.append(heard)
        link = None
        try:
            link = _open(link_factory, baud)
            link.log(f"listen @ {baud}")
            start = _clock()
            joined = False   # the previous read was non-empty: extend its burst
            first = True     # the first read collects what was already buffered: stamped 0.0 s
            shown = None
            while True:
                if cancel and cancel():
                    heard.note = "cancelled"
                    break
                left = seconds - (_clock() - start)
                if left <= 0:
                    break
                if progress and int(left + 0.999) != shown:
                    shown = int(left + 0.999)
                    progress(i, len(bauds), f"Listening at {baud} baud, {shown} s left: switch the radio off and on now")
                data = link.read(SLICE)
                at = 0.0 if first else _clock() - start
                first = False
                if data:
                    if joined:
                        t, prev = heard.chunks[-1]
                        heard.chunks[-1] = (t, prev + bytes(data))
                    else:
                        heard.chunks.append((at, bytes(data)))
                joined = bool(data)
        except Exception as e:  # noqa: BLE001 - any failure is recorded for this baud; the next one still runs
            heard.note = "cancelled" if cancel and cancel() else f"error: {e}"
        finally:
            if link is not None:
                try:
                    link.close()
                except Exception:  # noqa: BLE001 - closing must never stop the run
                    pass
        if heard.note == "cancelled":
            break
        if i < len(bauds):
            time.sleep(0.15)   # Android refuses to reopen a port closed a few milliseconds earlier
    return results


def listen_port(port: str, bauds: Optional[list[int]] = None, seconds: float = 8.0,
                progress: Optional[Callable[[int, int, str], None]] = None, log_dir=None,
                cancel: Optional[Callable[[], bool]] = None) -> list[Heard]:
    """Windows: listen on a COM port; one serial-listen-<timestamp>.log in `log_dir` covers all the bauds."""
    logfile = None
    if log_dir:
        from datetime import datetime
        from pathlib import Path
        Path(log_dir).mkdir(parents=True, exist_ok=True)
        logfile = open(Path(log_dir) / f"serial-listen-{datetime.now():%Y%m%d-%H%M%S}.log", "a", encoding="utf-8")

    def factory(baud: int) -> BaseLink:
        link = SerialLink(port, baud, timeout=0.3)
        if logfile:
            link.attach_log(logfile)
        return link

    try:
        return listen(factory, bauds=bauds, seconds=seconds, progress=progress, cancel=cancel)
    finally:
        if logfile:
            logfile.close()


def headline(results: list[Heard]) -> str:
    """One sentence that never claims silence for bauds that failed to open or were not reached."""
    failed = [h for h in results if h.failed]
    cancelled = next((h for h in results if h.note == "cancelled"), None)
    listened = [h for h in results if not h.note]
    hits = [h for h in results if h.chunks]
    if results and len(failed) == len(results):
        return "Could not listen: the cable did not open at any baud rate."
    caveats = []
    if failed:
        caveats.append(f"{len(failed)} could not be opened or read")
    if cancelled:
        caveats.append(f"cancelled during {cancelled.baud} baud")
    if hits:
        total = sum(h.total for h in hits)
        text = f"The radio sent {_n(total, 'byte')} at {', '.join(str(h.baud) for h in hits)} baud"
        if caveats:
            text += f" (listened fully at {_n(len(listened), 'baud rate')}; {'; '.join(caveats)})"
        return text + "."
    if not caveats:
        return "The radio sent nothing at any baud rate."
    return (f"The radio sent nothing at the {_n(len(listened), 'baud rate')} that "
            f"{'was' if len(listened) == 1 else 'were'} listened to ({'; '.join(caveats)}).")


def report(results: list[Heard]) -> str:
    """The headline, one summary line per baud, then the hex + ASCII timeline of every baud that heard something."""
    lines = [headline(results)]
    lines += [h.summary() for h in results]
    for h in results:
        if h.chunks:
            lines.append("")
            lines.append(f"{h.baud} baud timeline:")
            lines += h.timeline()
    return "\n".join(lines)
