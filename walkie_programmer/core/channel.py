"""Radio-neutral channel model.

Every driver translates its radio's memory bytes into these objects and back.
Anything that only one radio understands lives in ``Channel.extras`` so it
survives a read/write round trip on the same radio and is dropped when the
channel is copied to a different radio.
"""
from __future__ import annotations

from dataclasses import dataclass, field, asdict
from typing import Literal, Optional

from . import messages


ToneKind = Literal["ctcss", "dcs"]
Power = Literal["high", "medium", "low"]


@dataclass(frozen=True)
class Tone:
    """A CTCSS sub-audible tone (Hz) or a DCS code (3-digit octal-looking int)."""

    kind: ToneKind
    value: float
    inverted: bool = False  # DCS polarity only

    @classmethod
    def ctcss(cls, hz: float) -> "Tone":
        return cls("ctcss", float(hz), False)

    @classmethod
    def dcs(cls, code: int, inverted: bool = False) -> "Tone":
        return cls("dcs", int(code), inverted)

    def label(self) -> str:
        if self.kind == "ctcss":
            return f"{self.value:.1f}"
        return f"D{int(self.value):03d}{'I' if self.inverted else 'N'}"

    @classmethod
    def parse(cls, text: str) -> Optional["Tone"]:
        """Inverse of label(). '' or '-' -> None."""
        text = (text or "").strip()
        if text in ("", "-", "None", "none"):
            return None
        try:
            if text[0] in "Dd":
                body = text[1:]
                inverted = body[-1:] in ("I", "i", "R", "r")
                if body[-1:].isalpha():
                    body = body[:-1]
                return cls.dcs(int(body), inverted)
            return cls.ctcss(float(text))
        except ValueError:
            raise ValueError(messages.tone_invalid()) from None

    def to_dict(self) -> dict:
        return asdict(self)

    @classmethod
    def from_dict(cls, d: Optional[dict]) -> Optional["Tone"]:
        if not d:
            return None
        return cls(d["kind"], d["value"], bool(d.get("inverted", False)))


@dataclass
class Channel:
    number: int
    rx_hz: int
    tx_hz: Optional[int] = None  # None -> same as rx (simplex)
    name: str = ""
    rx_tone: Optional[Tone] = None
    tx_tone: Optional[Tone] = None
    power: Power = "high"
    narrow: bool = False
    skip: bool = False  # excluded from scan
    tx_inhibit: bool = False
    extras: dict = field(default_factory=dict)

    def __post_init__(self) -> None:
        self.rx_hz = int(self.rx_hz)
        if self.tx_hz is None:
            self.tx_hz = self.rx_hz
        self.tx_hz = int(self.tx_hz)

    @property
    def offset_hz(self) -> int:
        """Signed TX - RX offset."""
        return self.tx_hz - self.rx_hz

    @property
    def simplex(self) -> bool:
        return self.tx_hz == self.rx_hz

    def validate(self, bands: list[tuple[int, int]]) -> None:
        """Raise ValueError if RX or TX falls outside every (lo, hi) band."""
        for hz, what in ((self.rx_hz, "RX"), (self.tx_hz, "TX")):
            if self.tx_inhibit and what == "TX":
                continue
            if not any(lo <= hz <= hi for lo, hi in bands):
                lo = min(b[0] for b in bands) // 1_000_000
                hi = max(b[1] for b in bands) // 1_000_000
                raise ValueError(f"channel {self.number}: {what} "
                                 + messages.freq_out_of_band(f"{hz / 1e6:.5f}", lo, hi))

    def to_dict(self) -> dict:
        d = asdict(self)
        d["rx_tone"] = self.rx_tone.to_dict() if self.rx_tone else None
        d["tx_tone"] = self.tx_tone.to_dict() if self.tx_tone else None
        return d

    @classmethod
    def from_dict(cls, d: dict) -> "Channel":
        d = dict(d)
        d["rx_tone"] = Tone.from_dict(d.get("rx_tone"))
        d["tx_tone"] = Tone.from_dict(d.get("tx_tone"))
        d.setdefault("extras", {})
        return cls(**d)


def mhz(hz: int) -> str:
    """Pretty MHz string with 5 decimals, e.g. 430.12500."""
    return f"{hz / 1e6:.5f}"
