"""Replay a recorded session against a radio, and assemble images from replies.

A read session replayed verbatim is a backup of any radio whose factory
software works. A write session replayed verbatim is an exact restore; with
`substitute` the W-frame payloads are taken from an edited image instead.
"""
from __future__ import annotations

import struct
import time
from dataclasses import dataclass, field
from typing import Callable, Optional

from ..core.link import BaseLink, hexs
from .trace import Exchange

Progress = Callable[[int, int, str], None]


@dataclass
class Block:
    cmd: int
    addr: int
    length: int
    header_len: int = 4  # bytes of header in the request


def parse_block_request(tx: bytes) -> Optional[Block]:
    """Recognise 'R addr16 len8' style requests (and W/S/X variants)."""
    if len(tx) >= 4 and tx[0] in b"RWSX":
        addr, length = struct.unpack(">HB", tx[1:4])
        if length and (len(tx) == 4 or (tx[0] == ord("W") and len(tx) == 4 + length)):
            return Block(tx[0], addr, length)
    return None


def block_payload(req: Block, reply: bytes) -> Optional[bytes]:
    """Data bytes of a read reply, whether or not the radio echoes a 4-byte header."""
    if len(reply) == req.header_len + req.length:
        return reply[req.header_len:]
    if len(reply) == req.length:
        return reply
    if len(reply) > req.header_len + req.length and reply[:1] in (b"W", b"R", b"X"):
        return reply[req.header_len:req.header_len + req.length]
    return None


@dataclass
class ReplayResult:
    exchanges: list[Exchange] = field(default_factory=list)  # what actually happened
    mismatches: list[int] = field(default_factory=list)      # indices whose reply differed
    stopped_at: Optional[int] = None
    error: str = ""

    @property
    def ok(self) -> bool:
        return self.stopped_at is None and not self.error


def replay(link: BaseLink, session: list[Exchange], progress: Optional[Progress] = None,
           strict: bool = False, substitute: Optional[Callable[[Exchange], bytes]] = None,
           pace: bool = True, max_gap: float = 1.0) -> ReplayResult:
    """Send each tx and read as many bytes as were recorded.

    strict: stop at the first reply that differs from the recording (payload
    differences in read replies are expected, so strict is for write sessions).
    """
    res = ReplayResult()
    total = len(session)
    for i, ex in enumerate(session):
        if pace and ex.gap > 0.05:
            time.sleep(min(ex.gap, max_gap))
        tx = substitute(ex) if substitute else ex.tx
        link.write(tx)
        rx = link.read(len(ex.rx)) if ex.rx else b""
        res.exchanges.append(Exchange(tx, rx, ex.gap))
        if progress:
            progress(i + 1, total, f"replay {i + 1}/{total}")
        if ex.rx and rx != ex.rx:
            res.mismatches.append(i)
            short = len(rx) < len(ex.rx)
            req = parse_block_request(tx)
            acceptable = (req is not None and req.cmd != ord("W") and not short)  # data may differ
            if short or strict or not acceptable:
                res.stopped_at = i
                res.error = (f"step {i + 1}: sent {hexs(tx)[:40]}, expected {hexs(ex.rx)[:40]}, "
                             f"got {hexs(rx)[:40] or 'nothing'}")
                break
    return res


def assemble_image(session: list[Exchange]) -> tuple[bytes, list[Block], str]:
    """Build a memory image from read-block replies. Returns (image, blocks, how)."""
    blocks: list[tuple[Block, bytes]] = []
    for ex in session:
        req = parse_block_request(ex.tx)
        if req and req.cmd in (ord("R"), ord("S"), ord("X")):
            payload = block_payload(req, ex.rx)
            if payload is not None:
                blocks.append((req, payload))
    if blocks:
        size = max(b.addr + b.length for b, _ in blocks)
        img = bytearray(b"\xff" * size)
        for b, payload in blocks:
            img[b.addr:b.addr + b.length] = payload
        return bytes(img), [b for b, _ in blocks], f"{len(blocks)} addressed read blocks, image 0x{size:x} bytes"
    raw = b"".join(ex.rx for ex in session)
    return raw, [], f"no addressed blocks recognised; concatenated {len(raw)} reply bytes"


def write_blocks(session: list[Exchange]) -> list[Block]:
    return [b for b in (parse_block_request(ex.tx) for ex in session) if b and b.cmd == ord("W")]


def substitute_from_image(image: bytes) -> Callable[[Exchange], bytes]:
    """Replace the payload of every 'W addr len data' frame with bytes from image."""
    def fn(ex: Exchange) -> bytes:
        req = parse_block_request(ex.tx)
        if req and req.cmd == ord("W") and req.addr + req.length <= len(image):
            return ex.tx[:4] + image[req.addr:req.addr + req.length]
        return ex.tx
    return fn


def split_sessions(session: list[Exchange]) -> dict[str, list[Exchange]]:
    """Guess where a read session ends and a write session begins in one trace."""
    first_write = next((i for i, ex in enumerate(session)
                        if (b := parse_block_request(ex.tx)) and b.cmd == ord("W")), None)
    if first_write is None:
        return {"read": session, "write": []}
    # the write handshake starts after the last read block before the first W
    last_read = max((i for i, ex in enumerate(session[:first_write])
                     if (b := parse_block_request(ex.tx)) and b.cmd != ord("W")), default=-1)
    return {"read": session[: last_read + 1], "write": session[last_read + 1:]}
