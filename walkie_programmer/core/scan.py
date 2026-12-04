"""Find radios saved on this device: .walkie packages and .bin backups that carry a sidecar."""
from __future__ import annotations

import json
import os
from dataclasses import dataclass
from pathlib import Path

from .. import paths
from .history import sha256
from .share import read_package


MAX_FILE = 8 * 1024 * 1024  # nothing a radio produces is this big; skip without opening
MAX_DEPTH = 4                # folders below each searched folder
SUFFIXES = (".walkie", ".bin")


@dataclass
class Found:
    path: Path
    kind: str   # "walkie" | "bin"
    name: str
    model: str
    sha: str
    already: bool


def default_folders() -> list[Path]:
    if paths.ANDROID:
        return []  # the UI passes the folder the user granted
    home = Path.home()
    return [home / d for d in ("Downloads", "Desktop", "Documents") if (home / d).is_dir()]


def _walkie(path: Path, known: set[str]) -> Found | None:
    try:
        info, image = read_package(path)
    except ValueError:
        return None
    return Found(path, "walkie", info["name"], image.model, info["sha"], info["sha"] in known)


def _bin(path: Path, known: set[str]) -> Found | None:
    try:
        side = json.loads(path.with_suffix(".json").read_text(encoding="utf-8"))
        model = side["model"]
        sha = sha256(path.read_bytes())
    except (OSError, ValueError, KeyError, TypeError):
        return None
    name = side.get("radio_name") or path.stem
    return Found(path, "bin", name, str(model), sha, sha in known)


def describe_saved(path: Path, known_shas: set[str]) -> Found | None:
    """One file as a saved radio, by the same rules as find_saved; None when it is not one (or cannot be read)."""
    path = Path(path)
    suffix = path.suffix.lower()
    if suffix not in SUFFIXES:
        return None
    try:
        if not path.is_file() or path.stat().st_size > MAX_FILE:
            return None
    except OSError:
        return None
    return _walkie(path, known_shas) if suffix == ".walkie" else _bin(path, known_shas)


def _candidates(folder: Path):
    """Files with a saved-radio suffix in ``folder`` and up to MAX_DEPTH folders below it, in name order."""
    root_depth = len(Path(folder).parts)
    for dirpath, dirnames, filenames in os.walk(folder):
        if len(Path(dirpath).parts) - root_depth >= MAX_DEPTH:
            dirnames[:] = []  # files here are still listed; nothing deeper is opened
        dirnames.sort()
        for name in sorted(filenames):
            if Path(name).suffix.lower() in SUFFIXES:
                yield Path(dirpath) / name


def find_saved(folders: list[Path], known_shas: set[str]) -> list[Found]:
    found, seen = [], set()
    for folder in folders:
        for path in _candidates(Path(folder)):
            if path in seen:
                continue
            seen.add(path)
            item = describe_saved(path, known_shas)
            if item:
                found.append(item)
    return found
