"""Serial traces: our frame-log format and CHIRP's serialtrace format."""
from __future__ import annotations

import re
import time
from dataclasses import dataclass
from pathlib import Path
from typing import Iterable, Optional


@dataclass
class Frame:
    t: float          # seconds (absolute or relative; only differences matter)
    d: str            # 'W' = PC -> radio, 'R' = radio -> PC
    data: bytes
    note: str = ""


@dataclass
class Exchange:
    """One PC frame and everything the radio sent back before the next PC frame."""
    tx: bytes
    rx: bytes
    gap: float = 0.0  # seconds between this tx and the previous one (for replay pacing)


_OURS = re.compile(r"^(\d+(?:\.\d+)?)\s+([WR])\s+((?:[0-9a-fA-F]{2}(?:\s|$))*)\s*$")
_CHIRP = re.compile(r"^\s*(\d+\.\d+)\s+([WR])\s+(\d{3}):\s+((?:[0-9a-fA-F]{2}\s)+)")
_CHIRP_TIMEOUT = re.compile(r"^\s*(\d+\.\d+)\s+R\s+#")


def parse_ours(text: str) -> list[Frame]:
    frames: list[Frame] = []
    for line in text.splitlines():
        if not line.strip() or line.startswith("#"):
            continue
        m = _OURS.match(line.strip())
        if not m:
            continue
        data = bytes.fromhex(m.group(3).replace(" ", "")) if m.group(3).strip() else b""
        frames.append(Frame(float(m.group(1)), m.group(2), data))
    return frames


def parse_chirp(text: str) -> list[Frame]:
    """CHIRP serialtrace: '  0.012 W 000: 50 52 ...   ascii', continuation lines have offset 016, 032…"""
    frames: list[Frame] = []
    for line in text.splitlines():
        if _CHIRP_TIMEOUT.match(line):
            continue
        m = _CHIRP.match(line)
        if not m:
            continue
        t, d, off, hexs = float(m.group(1)), m.group(2), int(m.group(3)), m.group(4)
        data = bytes.fromhex(hexs.replace(" ", ""))
        if off and frames and frames[-1].d == d and len(frames[-1].data) == off:
            frames[-1].data += data  # continuation of a multi-line frame
        else:
            frames.append(Frame(t, d, data))
    return frames


def parse(text: str) -> list[Frame]:
    head = text.lstrip()[:200]
    if head.startswith("# Serial trace") or _CHIRP.search(text[:2000]):
        return parse_chirp(text)
    return parse_ours(text)


def load(path: Path) -> list[Frame]:
    return parse(Path(path).read_text(encoding="utf-8", errors="replace"))


def dumps(frames: Iterable[Frame]) -> str:
    out = []
    for f in frames:
        if f.note:
            out.append(f"# {f.note}")
        out.append(f"{f.t:.3f} {f.d} {f.data.hex(' ')}")
    return "\n".join(out) + "\n"


def save(path: Path, frames: Iterable[Frame]) -> None:
    Path(path).write_text(dumps(frames), encoding="utf-8")


WRITE_MERGE_GAP = 0.05  # seconds; a proxy sees one frame arrive in pieces closer than this


def merge_reads(frames: list[Frame], write_gap: float = WRITE_MERGE_GAP) -> list[Frame]:
    """Join consecutive R frames (a reply logged in pieces) into one, and consecutive
    W frames that arrived within `write_gap` of each other (a request the proxy saw
    byte by byte). Deliberate pauses, like the 100 ms between 0x02 and PROGRAM in the
    H777 handshake, are longer than the gap and stay separate."""
    out: list[Frame] = []
    for f in frames:
        if out and f.d == "R" and out[-1].d == "R":
            out[-1] = Frame(out[-1].t, "R", out[-1].data + f.data)
        elif out and f.d == "W" and out[-1].d == "W" and 0 <= f.t - out[-1].t < write_gap:
            out[-1] = Frame(out[-1].t, "W", out[-1].data + f.data)
        else:
            out.append(Frame(f.t, f.d, bytes(f.data)))
    return out


def exchanges(frames: list[Frame]) -> list[Exchange]:
    """Group frames into (tx, rx) pairs. Empty reads are dropped; a W with no reply gets rx=b''."""
    out: list[Exchange] = []
    last_t: Optional[float] = None
    for f in merge_reads([f for f in frames if f.d == "W" or f.data]):
        if f.d == "W":
            gap = (f.t - last_t) if last_t is not None else 0.0
            out.append(Exchange(bytes(f.data), b"", max(0.0, min(gap, 5.0))))
            last_t = f.t
        elif out:
            out[-1].rx += f.data
    return out


def now() -> float:
    return time.time()
