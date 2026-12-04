"""Per-radio working copy: the image being edited, kept on disk between runs."""
from __future__ import annotations

import base64
import json
import logging
import os
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path

from . import messages
from . import registry as drivers
from .channel import Channel
from .driver import RadioImage
from .history import History
from .link import FakeLink
from .radios import Registry

_LOADED_SOURCES = ("received", "copy", "restore")
log = logging.getLogger(__name__)


@dataclass
class Working:
    radio_id: str
    model: str
    image: RadioImage
    channels: list[Channel | None]
    dirty: bool
    source: str  # "backup" | "file:<name>" | "copy" | "received" | "restore"


class Workspace:
    def __init__(self, root: Path, registry: Registry, history: History) -> None:
        self.root = Path(root)
        self.registry = registry
        self.history = history
        self._open: dict[str, Working] = {}

    # -- helpers -----------------------------------------------------------
    def _path(self, radio_id: str) -> Path:
        return self.root / f"{radio_id}.json"

    @staticmethod
    def _driver(model: str):
        return drivers.get_driver(model)(FakeLink([]))

    def _make(self, radio_id: str, image: RadioImage, dirty: bool, source: str) -> Working:
        channels = self._driver(image.model).decode(image)
        return Working(radio_id, image.model, image, channels, dirty, source)

    def _from_backup(self, radio_id: str) -> Working:
        entry = self.history.latest(radio_id)
        if entry is None:
            raise LookupError(messages.no_backup_yet())
        return self._make(radio_id, self.history.load(entry), False, "backup")

    def _read_file(self, radio_id: str) -> Working | None:
        """The persisted working copy; None when there is none. A corrupt file is set aside as <id>.json.bad-<time>.

        Only the file's own shape is judged here: an image that fails to decode (a driver gone missing, say)
        raises, so the user's edits are never set aside for a problem elsewhere."""
        path = self._path(radio_id)
        try:
            text = path.read_text(encoding="utf-8")
        except OSError:
            return None
        try:
            raw = json.loads(text)
            image = RadioImage(str(raw["model"]), base64.b64decode(raw["image_b64"], validate=True), dict(raw.get("meta") or {}),
                               datetime.fromisoformat(raw["read_at"]))
            dirty, source = bool(raw["dirty"]), str(raw["source"])
        except (ValueError, KeyError, TypeError) as e:
            aside = path.with_name(f"{path.name}.bad-{datetime.now():%Y%m%d-%H%M%S}")
            try:
                path.replace(aside)
            except OSError:
                pass
            log.warning("%s could not be read (%s); set aside as %s, opening the latest backup", path, e, aside.name)
            return None
        return self._make(radio_id, image, dirty, source)

    # -- reading -----------------------------------------------------------
    def open(self, radio_id: str) -> Working:
        """Persisted edits if any, else the latest backup."""
        if radio_id not in self._open:
            self._open[radio_id] = self._read_file(radio_id) or self._from_backup(radio_id)
        return self._open[radio_id]

    def channels(self, radio_id: str) -> list[Channel | None]:
        return list(self.open(radio_id).channels)

    def encoded(self, radio_id: str) -> RadioImage:
        """The working image with the current channels encoded into it."""
        w = self.open(radio_id)
        return self._driver(w.model).encode(w.channels, w.image)

    def state(self, radio_id: str) -> str:
        w = self.open(radio_id)
        if not w.dirty:
            return "clean"
        return "loaded" if w.source.startswith("file:") or w.source in _LOADED_SOURCES else "edited"

    # -- changing ----------------------------------------------------------
    def set_image(self, radio_id: str, image: RadioImage, source: str) -> Working:
        self._open[radio_id] = self._make(radio_id, image, source != "backup", source)
        self.persist(radio_id)
        return self._open[radio_id]

    def set_source(self, radio_id: str, source: str) -> None:
        self.open(radio_id).source = source
        self.persist(radio_id)

    def update(self, radio_id: str, channels: list[Channel | None], dirty: bool = True) -> Working:
        """Encode first: a channel the driver refuses raises and leaves the working copy as it was."""
        w = self.open(radio_id)
        channels = list(channels)
        image = self._driver(w.model).encode(channels, w.image)
        w.channels, w.image = channels, image
        w.dirty = dirty
        self.persist(radio_id)
        return w

    def discard(self, radio_id: str) -> Working:
        """Drop edits and go back to the latest backup; refuses (keeping the copy) when there is none."""
        if self.history.latest(radio_id) is None:
            raise LookupError(messages.no_backup_yet())
        self._path(radio_id).unlink(missing_ok=True)
        self._open.pop(radio_id, None)
        return self.open(radio_id)

    def forget(self, radio_id: str) -> None:
        self._path(radio_id).unlink(missing_ok=True)
        self._open.pop(radio_id, None)

    def persist(self, radio_id: str) -> None:
        w = self.open(radio_id)
        self.root.mkdir(parents=True, exist_ok=True)
        data = {"model": w.model, "image_b64": base64.b64encode(w.image.data).decode("ascii"),
                "meta": w.image.meta, "read_at": w.image.read_at.isoformat(),
                "dirty": w.dirty, "source": w.source}
        path = self._path(radio_id)
        tmp = path.with_name(path.name + ".tmp")
        tmp.write_text(json.dumps(data), encoding="utf-8")
        os.replace(tmp, path)
