"""Byte-level codecs shared by Baofeng-style drivers.

Two tone encodings exist in the radios we support:

* ``tone888``: the GMSK BF-888SD family stores a little-endian 16-bit word.
  CTCSS is BCD tenths of a hertz (67.0 Hz -> 0x0670 -> bytes ``70 06``).
  DCS sets bit 15, bit 14 for inverted polarity, and the 3-digit code as BCD
  in the low 12 bits (D023N -> 0x8023 -> bytes ``23 80``).
* ``toneuv17``: the UV-17Pro family stores an unsigned little-endian word.
  CTCSS is tenths of a hertz as a plain integer (67.0 Hz -> 670). DCS is an
  index into DTCS_CODES: 1-based for normal polarity, +0x69 for inverted.
"""
from __future__ import annotations

from typing import Optional

from .channel import Tone

# CHIRP's standard 104 DCS codes plus 645, which the UV-17Pro driver adds.
DTCS_CODES = tuple(sorted((
    23, 25, 26, 31, 32, 36, 43, 47, 51, 53, 54, 65, 71, 72, 73, 74,
    114, 115, 116, 122, 125, 131, 132, 134, 143, 145, 152, 155, 156, 162,
    165, 172, 174, 205, 212, 223, 225, 226, 243, 244, 245, 246, 251, 252,
    255, 261, 263, 265, 266, 271, 274, 306, 311, 315, 325, 331, 332, 343,
    346, 351, 356, 364, 365, 371, 411, 412, 413, 423, 431, 432, 445, 446,
    452, 454, 455, 462, 464, 465, 466, 503, 506, 516, 523, 526, 532, 546,
    565, 606, 612, 624, 627, 631, 632, 654, 662, 664, 703, 712, 723, 731,
    732, 734, 743, 754, 645,
)))


# --- packed BCD, little-endian byte order -----------------------------------

def bcd_le_encode(value: int, nbytes: int) -> bytes:
    """43012500 -> 00 25 01 43 (two decimal digits per byte, LSB first)."""
    digits = f"{int(value):0{nbytes * 2}d}"
    if len(digits) > nbytes * 2:
        raise ValueError(f"{value} does not fit in {nbytes} BCD bytes")
    be = bytes.fromhex(digits)
    return be[::-1]


def bcd_le_decode(data: bytes) -> Optional[int]:
    """Inverse of bcd_le_encode. All-FF or all-00 -> None (unset)."""
    if data == b"\xff" * len(data) or data == b"\x00" * len(data):
        return None
    hexstr = data[::-1].hex()
    if not hexstr.isdigit():
        return None  # not valid BCD
    return int(hexstr)


# --- BF-888SD (GMSK family) tone words --------------------------------------

def tone888_encode(tone: Optional[Tone]) -> bytes:
    if tone is None:
        return b"\xff\xff"
    if tone.kind == "ctcss":
        word = int(f"{int(round(tone.value * 10)):04d}", 16)  # BCD
    else:
        word = 0x8000 | (0x4000 if tone.inverted else 0) | int(f"{int(tone.value):03d}", 16)
    return word.to_bytes(2, "little")


def tone888_decode(data: bytes) -> Optional[Tone]:
    if data in (b"\xff\xff", b"\x00\x00"):
        return None
    word = int.from_bytes(data, "little")
    if word & 0x8000:
        code_hex = f"{word & 0x0FFF:03x}"
        if not code_hex.isdigit():
            return None
        return Tone.dcs(int(code_hex), bool(word & 0x4000))
    bcd = f"{word:04x}"
    if not bcd.isdigit():
        return None
    return Tone.ctcss(int(bcd) / 10.0)


# --- UV-17Pro family tone words ---------------------------------------------

def toneuv17_encode(tone: Optional[Tone]) -> int:
    if tone is None:
        return 0
    if tone.kind == "ctcss":
        return int(round(tone.value * 10))
    idx = DTCS_CODES.index(int(tone.value)) + 1
    return idx + 0x69 if tone.inverted else idx


def toneuv17_decode(word: int) -> Optional[Tone]:
    if word in (0, 0xFFFF):
        return None
    if word >= 0x0258:
        return Tone.ctcss(word / 10.0)
    if word > 0x69:
        idx, inverted = word - 0x6A, True
    else:
        idx, inverted = word - 1, False
    if not 0 <= idx < len(DTCS_CODES):
        return None
    return Tone.dcs(DTCS_CODES[idx], inverted)
