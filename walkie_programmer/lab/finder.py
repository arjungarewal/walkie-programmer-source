"""Find where frequencies, tones and flags live inside an unknown radio image."""
from __future__ import annotations

from dataclasses import dataclass
from typing import Optional

from ..core.channel import Tone
from ..core.codec import tone888_encode, toneuv17_encode

# frequency encodings: name -> (encode(hz, nbytes) -> bytes | None)
FREQ_UNITS = [1, 10, 100, 1000, 2500, 6250, 12500]


def _bcd(value: int, nbytes: int, little: bool) -> Optional[bytes]:
    digits = f"{value:0{nbytes * 2}d}"
    if len(digits) > nbytes * 2:
        return None
    be = bytes.fromhex(digits)
    return be[::-1] if little else be


def encode_freq(hz: int, enc: str, unit: int, nbytes: int) -> Optional[bytes]:
    if hz % unit:
        return None
    v = hz // unit
    if enc == "bcd_le":
        return _bcd(v, nbytes, True)
    if enc == "bcd_be":
        return _bcd(v, nbytes, False)
    if enc == "u_le":
        return v.to_bytes(nbytes, "little") if v < 256 ** nbytes else None
    if enc == "u_be":
        return v.to_bytes(nbytes, "big") if v < 256 ** nbytes else None
    return None


def decode_freq(data: bytes, enc: str, unit: int) -> Optional[int]:
    if enc.startswith("bcd"):
        h = (data[::-1] if enc == "bcd_le" else data).hex()
        if not h.isdigit():
            return None
        return int(h) * unit
    return int.from_bytes(data, "little" if enc == "u_le" else "big") * unit


@dataclass(frozen=True)
class FreqHit:
    offset: int
    enc: str
    unit: int
    nbytes: int

    def label(self) -> str:
        return f"0x{self.offset:04x} {self.enc} x{self.unit} Hz, {self.nbytes} bytes"


def find_freq(image: bytes, hz: int) -> list[FreqHit]:
    hits = []
    for enc in ("bcd_le", "bcd_be", "u_le", "u_be"):
        for nbytes in (3, 4):
            for unit in FREQ_UNITS:
                pat = encode_freq(hz, enc, unit, nbytes)
                if not pat or pat in (b"\x00" * nbytes, b"\xff" * nbytes):
                    continue
                start = 0
                while (i := image.find(pat, start)) >= 0:
                    hits.append(FreqHit(i, enc, unit, nbytes))
                    start = i + 1
    return hits


@dataclass
class Layout:
    base: int
    stride: int
    enc: str
    unit: int
    nbytes: int
    matched: int  # how many of the known channels fit
    plausible: int = 0  # how many consecutive slots from channel 1 hold a sane frequency or are empty

    def label(self) -> str:
        return (f"channels start at 0x{self.base:04x}, {self.stride} bytes each, RX as {self.enc} "
                f"x{self.unit} Hz ({self.nbytes} bytes); {self.matched} known channels fit, "
                f"{self.plausible} slots look like channels")


def _plausible_slots(image: bytes, base: int, stride: int, enc: str, unit: int, nbytes: int, limit: int = 64) -> int:
    """Count slots from channel 1 whose RX field decodes to 20 MHz..1.5 GHz or is empty (all 00/FF)."""
    count = 0
    for n in range(limit):
        off = base + n * stride
        chunk = image[off:off + nbytes]
        if len(chunk) < nbytes:
            break
        if chunk in (b"\xff" * nbytes, b"\x00" * nbytes):
            count += 1
            continue
        hz = decode_freq(chunk, enc, unit)
        if hz is None or not 20_000_000 <= hz <= 1_500_000_000:
            break
        count += 1
    return count


def infer_layout(image: bytes, known: list[tuple[int, int]]) -> list[Layout]:
    """known = [(channel number, rx Hz), ...] with at least two entries.
    Returns candidate layouts, best first."""
    if len(known) < 2:
        raise ValueError("need at least two channels with known frequencies")
    known = sorted(known)
    (n0, f0), (n1, f1) = known[0], known[1]
    out: dict[tuple, Layout] = {}
    for h0 in find_freq(image, f0):
        for h1 in find_freq(image, f1):
            if (h0.enc, h0.unit, h0.nbytes) != (h1.enc, h1.unit, h1.nbytes) or n1 == n0:
                continue
            if (h1.offset - h0.offset) % (n1 - n0):
                continue
            stride = (h1.offset - h0.offset) // (n1 - n0)
            if stride <= 0 or stride > 256:
                continue
            base = h0.offset - (n0 - 1) * stride
            if base < 0:
                continue
            matched = 0
            for n, f in known:
                off = base + (n - 1) * stride
                pat = encode_freq(f, h0.enc, h0.unit, h0.nbytes)
                if pat and image[off:off + h0.nbytes] == pat:
                    matched += 1
            key = (base, stride, h0.enc, h0.unit, h0.nbytes)
            if matched >= 2 and key not in out:
                plaus = _plausible_slots(image, base, stride, h0.enc, h0.unit, h0.nbytes)
                out[key] = Layout(base, stride, h0.enc, h0.unit, h0.nbytes, matched, plaus)
    return sorted(out.values(), key=lambda lay: (-lay.matched, -lay.plausible, lay.stride, lay.base))


TONE_ENCODINGS = {
    "tone888": lambda t: tone888_encode(t),
    "uv17": lambda t: toneuv17_encode(t).to_bytes(2, "little"),
    "u16be_tenths": lambda t: int(round(t.value * 10)).to_bytes(2, "big") if t.kind == "ctcss" else None,
    "bcd_be_tenths": lambda t: _bcd(int(round(t.value * 10)), 2, False) if t.kind == "ctcss" else None,
}


@dataclass(frozen=True)
class ToneHit:
    offset: int
    enc: str

    def label(self) -> str:
        return f"0x{self.offset:04x} as {self.enc}"


def find_tone(image: bytes, tone: Tone, within: Optional[tuple[int, int]] = None) -> list[ToneHit]:
    hits = []
    lo, hi = within or (0, len(image))
    region = image[lo:hi]
    for name, enc in TONE_ENCODINGS.items():
        try:
            pat = enc(tone)
        except Exception:
            pat = None
        if not pat:
            continue
        start = 0
        while (i := region.find(pat, start)) >= 0:
            hits.append(ToneHit(lo + i, name))
            start = i + 1
    return hits


@dataclass
class DiffRange:
    start: int
    end: int  # exclusive
    before: bytes
    after: bytes

    def label(self) -> str:
        return f"0x{self.start:04x}-0x{self.end - 1:04x}: {self.before.hex(' ')} -> {self.after.hex(' ')}"


def diff(a: bytes, b: bytes) -> list[DiffRange]:
    n = min(len(a), len(b))
    out: list[DiffRange] = []
    i = 0
    while i < n:
        if a[i] != b[i]:
            j = i
            while j < n and (a[j] != b[j] or (j + 1 < n and a[j + 1] != b[j + 1])):
                j += 1
            out.append(DiffRange(i, j, a[i:j], b[i:j]))
            i = j
        else:
            i += 1
    if len(a) != len(b):
        out.append(DiffRange(n, max(len(a), len(b)), a[n:], b[n:]))
    return out


def changed_bits(a: bytes, b: bytes) -> list[tuple[int, int, int, int]]:
    """[(offset, xor mask, before byte, after byte)] for single-byte differences; for toggles."""
    return [(i, x ^ y, x, y) for i, (x, y) in enumerate(zip(a, b)) if x != y]


def channel_field_offset(layout: Layout, absolute: int) -> Optional[int]:
    """Offset inside a channel record for an absolute image offset, if it lies in one."""
    rel = absolute - layout.base
    if rel < 0:
        return None
    return rel % layout.stride
