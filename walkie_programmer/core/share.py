"""The .walkie share package: a zip holding one radio's image, its name and a readable channel list."""
from __future__ import annotations

import json
import shutil
import zipfile
from datetime import datetime
from pathlib import Path

from .. import APP_VERSION
from ..formats import chirp_csv
from . import messages
from . import registry as drivers
from .driver import RadioImage
from .history import History, sha256
from .link import FakeLink
from .radios import MAX_NAME, Radio, Registry, clean_name

PACKAGE_VERSION = 1
MAX_INFO = 64 * 1024          # radio.json
MAX_IMAGE = 4 * 1024 * 1024   # image.bin; every supported image is far smaller
MAX_STEM_BYTES = 80           # the exported file name, before " (n).walkie"


def _safe_name(name: str) -> str:
    """A file stem from the radio's name: odd characters become "_", at most MAX_STEM_BYTES of UTF-8."""
    safe = "".join(c if c.isalnum() or c in " -'_" else "_" for c in clean_name(name))
    return safe.encode("utf-8")[:MAX_STEM_BYTES].decode("utf-8", errors="ignore").strip() or "radio"


def _free_path(directory: Path, stem: str) -> Path:
    path, n = directory / f"{stem}.walkie", 1
    while path.exists():
        n += 1
        path = directory / f"{stem} ({n}).walkie"
    return path


def export_package(radio: Radio, image: RadioImage, dest_dir: Path, sender: str) -> Path:
    dest_dir = Path(dest_dir)
    dest_dir.mkdir(parents=True, exist_ok=True)
    info = {"version": PACKAGE_VERSION, "name": radio.name, "model": image.model, "notes": radio.notes,
            "created": radio.created, "last_read": radio.last_read, "sender": sender,
            "sha": sha256(image.data), "app_version": APP_VERSION}
    csv_text = None
    try:
        cls = drivers.get_driver(image.model)
        csv_text = chirp_csv.dumps(cls(FakeLink([])).decode(image), cls.POWER_WATTS)
    except Exception:  # noqa: BLE001 - the readable list is a courtesy; the image is what matters
        pass
    path = _free_path(dest_dir, _safe_name(radio.name))
    with zipfile.ZipFile(path, "w", zipfile.ZIP_DEFLATED) as z:
        z.writestr("radio.json", json.dumps(info, indent=2))
        z.writestr("image.bin", image.data)
        if csv_text is not None:
            z.writestr("channels.csv", csv_text)
    return path


def _read_member(z: zipfile.ZipFile, name: str, cap: int) -> bytes:
    """A member's bytes, refusing anything over ``cap`` whatever its header claims."""
    if z.getinfo(name).file_size > cap:
        raise ValueError("too big")
    with z.open(name) as f:
        data = f.read(cap + 1)
    if len(data) > cap:
        raise ValueError("too big")
    return data


def read_package(path: Path) -> tuple[dict, RadioImage]:
    """The package's info and image; ValueError(package_unreadable) for anything wrong with it."""
    try:
        with zipfile.ZipFile(path) as z:
            info = json.loads(_read_member(z, "radio.json", MAX_INFO))
            data = _read_member(z, "image.bin", MAX_IMAGE)
        if not isinstance(info, dict) or int(info["version"]) > PACKAGE_VERSION or info["sha"] != sha256(data):
            raise ValueError("bad package")
        cls = drivers.get_driver(info["model"])
        info["name"], info["model"] = clean_name(info["name"]), str(info["model"])
        info["sender"] = clean_name(info.get("sender") or "")
        if not info["name"]:
            raise ValueError("no name")
        try:
            read_at = datetime.fromisoformat(info.get("last_read") or "")
        except ValueError:
            read_at = datetime.now()
        image = RadioImage(info["model"], data, {}, read_at)
        try:  # the image must be one this model can open, or the radio would be unusable once imported
            cls(FakeLink([])).check_image(image)
            cls(FakeLink([])).decode(image)
        except Exception:  # noqa: BLE001 - any failure to decode means the package is unusable
            raise ValueError("image does not decode") from None
        return info, image
    except (OSError, ValueError, KeyError, TypeError, zipfile.BadZipFile):
        raise ValueError(messages.package_unreadable()) from None


def import_package(path: Path, registry: Registry, history: History) -> Radio:
    """Always a new radio: a package is somebody's copy, never an update to one of yours.

    The package is validated before the radio is created; a failure to keep its backup removes the radio again."""
    info, image = read_package(path)
    name = info["name"]
    if registry.by_name(name):  # "<name> (from <sender>)", the sender cut to half the cap so both parts stay readable
        sender = (info.get("sender") or "someone")[: MAX_NAME // 2 - len(" (from )")].rstrip()
        suffix = f" (from {sender})"
        name = name[: MAX_NAME - len(suffix)].rstrip() + suffix
    radio = registry.add(name, image.model)
    try:
        history.add(radio.id, image, "received", radio.name)
        registry.touch(radio.id, image.read_at.isoformat(timespec="seconds"), sha256(image.data))
    except Exception:  # noqa: BLE001 - leave no radio behind without its backup
        registry.delete(radio.id)
        shutil.rmtree(history.dir_for(radio.id), ignore_errors=True)
        raise ValueError(messages.package_unreadable()) from None
    return radio
