"""Per-radio backup history: every image kept on disk, deduped, comparable."""
from __future__ import annotations

import hashlib
import json
from dataclasses import dataclass
from pathlib import Path
from typing import Optional

from . import registry as drivers
from .driver import RadioImage
from .link import FakeLink

UNASSIGNED = "unassigned"


def sha256(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


@dataclass
class Entry:
    path: Path               # the .bin file
    time: str                # ISO time the image was read
    kind: str                # "read" | "before-write" | "received" | "unassigned"
    sha: str
    size: int
    same_as: Optional[str] = None  # time of the earliest earlier entry with identical bytes


def _side_path(bin_path: Path) -> Path:
    return bin_path.with_suffix(".json")


def _read_side(bin_path: Path) -> dict:
    try:
        return json.loads(_side_path(bin_path).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}


def _write_side(bin_path: Path, side: dict) -> None:
    _side_path(bin_path).write_text(json.dumps(side, indent=2), encoding="utf-8")


def _free_stem(directory: Path, stem: str) -> str:
    """stem, or stem-2, stem-3 ... so two saves in one second never overwrite."""
    candidate, n = stem, 1
    while (directory / f"{candidate}.bin").exists():
        n += 1
        candidate = f"{stem}-{n}"
    return candidate


class History:
    def __init__(self, root: Path) -> None:
        self.root = Path(root)

    def dir_for(self, radio_id: str) -> Path:
        return self.root / radio_id

    # -- reading -----------------------------------------------------------
    def _scan(self, directory: Path) -> list[Entry]:
        """Entries of one folder, oldest first (ties by file name)."""
        if not directory.is_dir():
            return []
        found = []
        for side_file in directory.glob("*.json"):
            bin_path = side_file.with_suffix(".bin")
            if not bin_path.is_file():
                continue
            side = _read_side(bin_path)
            sha = side.get("sha") or sha256(bin_path.read_bytes())
            found.append(Entry(bin_path, side.get("read_at", ""), side.get("kind", "read"), sha, bin_path.stat().st_size))
        found.sort(key=lambda e: (e.time, e.path.name))
        first_seen: dict[str, str] = {}
        for e in found:
            e.same_as = first_seen.get(e.sha)
            first_seen.setdefault(e.sha, e.time)
        return found

    def entries(self, radio_id: str) -> list[Entry]:
        """Newest first."""
        return list(reversed(self._scan(self.dir_for(radio_id))))

    def latest(self, radio_id: str) -> Optional[Entry]:
        found = self.entries(radio_id)
        return found[0] if found else None

    def unassigned(self) -> list[Entry]:
        return list(reversed(self._scan(self.root / UNASSIGNED)))

    def load(self, entry: Entry) -> RadioImage:
        return RadioImage.load(entry.path)

    # -- writing -----------------------------------------------------------
    def _save(self, directory: Path, image: RadioImage, kind: str, radio_name: str) -> Path:
        stem = _free_stem(directory, f"{image.read_at:%Y%m%d-%H%M%S}-{kind}")
        bin_path = image.save(directory, stem)
        side = _read_side(bin_path)
        side.update(kind=kind, radio_name=radio_name, sha=sha256(image.data))
        _write_side(bin_path, side)
        return bin_path

    def _entry_for(self, bin_path: Path) -> Entry:
        for e in self._scan(bin_path.parent):
            if e.path == bin_path:
                return e
        raise FileNotFoundError(bin_path)

    def add(self, radio_id: str, image: RadioImage, kind: str, radio_name: str) -> Optional[Entry]:
        """Save an image. A "read" identical to the latest backup is skipped (None)."""
        if kind == "read":
            last = self.latest(radio_id)
            if last and last.sha == sha256(image.data):
                return None
        return self._entry_for(self._save(self.dir_for(radio_id), image, kind, radio_name))

    def delete(self, entry: Entry) -> None:
        for p in (entry.path, _side_path(entry.path)):
            p.unlink(missing_ok=True)

    # -- unassigned staging ------------------------------------------------
    def stage(self, image: RadioImage, directory: Optional[Path] = None) -> Path:
        """Keep an image that belongs to no radio yet (in ``directory``, default the unassigned backups)."""
        return self._save(Path(directory) if directory else self.root / UNASSIGNED, image, UNASSIGNED, "")

    def adopt(self, bin_path: Path, radio_id: str, kind: str = "read", radio_name: str = "") -> Entry:
        """Move a staged image into a radio's folder (the sidecar first, then the image)."""
        bin_path = Path(bin_path)
        side = _read_side(bin_path)
        directory = self.dir_for(radio_id)
        directory.mkdir(parents=True, exist_ok=True)
        stem_time = bin_path.name.split("-" + UNASSIGNED)[0]  # YYYYmmdd-HHMMSS
        target = directory / f"{_free_stem(directory, f'{stem_time}-{kind}')}.bin"
        side.update(kind=kind, radio_name=radio_name)
        side.setdefault("sha", sha256(bin_path.read_bytes()))
        _write_side(bin_path, side)
        _side_path(bin_path).replace(_side_path(target))
        bin_path.replace(target)
        return self._entry_for(target)

    # -- compare -----------------------------------------------------------
    def compare(self, image: RadioImage, radio_id: str) -> Optional[int]:
        """Channels that differ from the radio's latest backup; None when it has none."""
        last = self.latest(radio_id)
        if last is None:
            return None
        drv = drivers.get_driver(image.model)(FakeLink([]))
        mine, theirs = drv.decode(image), drv.decode(self.load(last))
        return sum(1 for a, b in zip(mine, theirs) if _dict(a) != _dict(b)) + abs(len(mine) - len(theirs))


def _dict(channel) -> Optional[dict]:
    return None if channel is None else channel.to_dict()
