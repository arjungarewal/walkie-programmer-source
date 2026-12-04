"""Driver interface every radio plugin implements, and the image container."""
from __future__ import annotations

import json
from dataclasses import dataclass, field
from datetime import datetime
from pathlib import Path
from typing import Callable, Optional

from .channel import Channel
from .link import BaseLink

Progress = Callable[[int, int, str], None]  # (current, total, message)


def no_progress(cur: int, total: int, msg: str) -> None:
    pass


class RadioError(Exception):
    """The radio answered unexpectedly. Message names the step and the bytes seen."""


def safe_name(text: str) -> str:
    """A file-name part every OS accepts: letters, digits, '-' and '.' kept, anything else '_' (no doubles, none at
    the ends). Model names hold "/", "(", spaces and "CHIRP: "; a ':' on Windows would put the data in a hidden
    alternate stream of an empty file."""
    safe = "".join(ch if ch.isalnum() or ch in "-." else "_" for ch in text).strip("_")
    while "__" in safe:
        safe = safe.replace("__", "_")
    return safe


@dataclass
class RadioImage:
    model: str
    data: bytes
    meta: dict = field(default_factory=dict)
    read_at: datetime = field(default_factory=datetime.now)

    def save(self, directory: Path, stem: Optional[str] = None) -> Path:
        """Write <stem>.bin plus a <stem>.json sidecar. Returns the .bin path. The stem is made plain (safe_name)."""
        directory.mkdir(parents=True, exist_ok=True)
        stem = safe_name(stem) if stem else f"{safe_name(self.model)}_{self.read_at:%Y%m%d-%H%M%S}"
        bin_path = directory / f"{stem}.bin"
        bin_path.write_bytes(self.data)
        side = {"model": self.model, "read_at": self.read_at.isoformat(),
                "size": len(self.data), "meta": self.meta}
        (directory / f"{stem}.json").write_text(json.dumps(side, indent=2), encoding="utf-8")
        return bin_path

    @classmethod
    def load(cls, bin_path: Path, model: Optional[str] = None) -> "RadioImage":
        bin_path = Path(bin_path)
        data = bin_path.read_bytes()
        side_path = bin_path.with_suffix(".json")
        meta, read_at, m = {}, datetime.fromtimestamp(bin_path.stat().st_mtime), model
        if side_path.exists():
            side = json.loads(side_path.read_text(encoding="utf-8"))
            meta = side.get("meta", {})
            m = m or side.get("model")
            try:
                read_at = datetime.fromisoformat(side["read_at"])
            except (KeyError, ValueError):
                pass
        return cls(model=m or "unknown", data=data, meta=meta, read_at=read_at)

    def with_data(self, data: bytes) -> "RadioImage":
        return RadioImage(self.model, bytes(data), dict(self.meta), self.read_at)


class RadioDriver:
    """Base class. Subclasses set the class attributes and implement the methods."""

    VENDOR = "Unknown"
    MODEL = "Unknown"
    BAUD = 9600
    CHANNELS = 16
    BANDS: list[tuple[int, int]] = [(400_000_000, 480_000_000)]
    POWER_LEVELS: list[str] = ["high", "low"]
    POWER_WATTS: dict[str, float] = {"high": 5.0, "low": 1.0}  # used for CHIRP CSV export
    NAME_LENGTH = 0  # 0 = radio has no channel names
    IMAGE_SIZE = 0
    SUPPORTS_DIGITAL = False
    SETTLE_SECONDS = 0.0  # pause between the backup read and the write (a fresh session), 0 = same session
    BLE_WRITE = False  # True: the radio can be uploaded over Bluetooth (CHIRP has BLE block sizes for it)
    DETECT_SLOW = False  # True: identify() takes many seconds on a port without such a radio; the search tries it late

    def __init__(self, link: BaseLink) -> None:
        self.link = link

    # -- identity ----------------------------------------------------------
    @classmethod
    def label(cls) -> str:
        return f"{cls.VENDOR} {cls.MODEL}"

    def identify(self) -> Optional[str]:
        """Return a short description if this radio answers, else None.

        Must be non-destructive and must leave the radio out of programming
        mode (call exit()).
        """
        raise NotImplementedError

    # -- cloning -----------------------------------------------------------
    def read(self, progress: Progress = no_progress) -> RadioImage:
        raise NotImplementedError

    def write(self, image: RadioImage, progress: Progress = no_progress) -> None:
        raise NotImplementedError

    def exit(self) -> None:
        """Best-effort: tell the radio to leave programming mode."""

    # -- codec -------------------------------------------------------------
    def decode(self, image: RadioImage) -> list[Optional[Channel]]:
        raise NotImplementedError

    def encode(self, channels: list[Optional[Channel]], image: RadioImage) -> RadioImage:
        """Return a copy of image with the channel area replaced."""
        raise NotImplementedError

    # -- helpers for subclasses -------------------------------------------
    def expect(self, tx: bytes, reply: bytes, step: str) -> None:
        got = self.link.xfer(tx, len(reply))
        if got != reply:
            from .link import hexs
            raise RadioError(f"{step}: sent {hexs(tx)}, expected {hexs(reply)}, got {hexs(got)}")

    def exact(self, tx: bytes, n: int, step: str) -> bytes:
        got = self.link.xfer(tx, n)
        if len(got) != n:
            from .link import hexs
            raise RadioError(f"{step}: sent {hexs(tx)}, expected {n} bytes, got {hexs(got)}")
        return got

    def check_image(self, image: RadioImage) -> None:
        if self.IMAGE_SIZE and len(image.data) != self.IMAGE_SIZE:
            raise RadioError(
                f"image is {len(image.data)} bytes but {self.MODEL} needs {self.IMAGE_SIZE}")
