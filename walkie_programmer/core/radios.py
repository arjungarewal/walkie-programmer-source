"""Registry of the user's physical radios (named, per model), saved as JSON."""
from __future__ import annotations

import json
import logging
import os
import secrets
import unicodedata
from dataclasses import dataclass, asdict, fields
from datetime import datetime
from pathlib import Path
from typing import Optional

from .messages import display_model

from . import messages

log = logging.getLogger(__name__)

MAX_NAME = 60  # characters in a radio's name (and a package's sender)


def clean_name(text: str) -> str:
    """A name fit to show and save: control and format characters (newlines, RTL overrides, zero-width marks) and runs
    of whitespace become one space, the ends are stripped and it is capped at MAX_NAME characters. May be empty."""
    spaced = "".join(" " if unicodedata.category(c).startswith("C") else c for c in str(text))
    return " ".join(spaced.split())[:MAX_NAME].rstrip()


@dataclass
class Radio:
    id: str
    name: str
    model: str
    created: str
    last_read: Optional[str]
    last_image_sha: Optional[str]
    notes: str = ""
    declined_plan: str = ""  # "<plan id>@<revision>" the user said "Not now" to for this radio
    ble_address: str = ""    # the Bluetooth address this radio was last read from or written to (upper-case)


_FIELDS = {f.name for f in fields(Radio)}
_REQUIRED = ("id", "name", "model")
_DEFAULTS = {"created": "", "last_read": None, "last_image_sha": None, "notes": "", "declined_plan": "", "ble_address": ""}


def _radio_from(item) -> Radio:
    """One saved entry; unknown keys are ignored, missing optional ones default. ValueError for a bad entry."""
    if not isinstance(item, dict) or not all(isinstance(item.get(k), str) and item[k] for k in _REQUIRED):
        raise ValueError("bad radio entry")
    return Radio(**{**_DEFAULTS, **{k: v for k, v in item.items() if k in _FIELDS}})


class Registry:
    """The user's radios. Mutations save immediately unless ``autosave`` is off."""

    def __init__(self, path: Path, autosave: bool = True) -> None:
        self.path = Path(path)
        self.autosave = autosave
        self._radios: dict[str, Radio] = {}

    def load(self) -> None:
        """Read the saved list. A file that is not a valid list is set aside as radios.json.bad-<time>; start empty."""
        self._radios = {}
        if not self.path.exists():
            return
        try:
            data = json.loads(self.path.read_text(encoding="utf-8"))
            if not isinstance(data, dict) or not isinstance(data.get("radios", []), list):
                raise ValueError("not a radio list")
            radios = [_radio_from(item) for item in data.get("radios", [])]
        except (ValueError, TypeError) as e:  # JSON or shape errors (UnicodeDecodeError is a ValueError)
            aside = self.path.with_name(f"{self.path.name}.bad-{datetime.now():%Y%m%d-%H%M%S}")
            try:
                self.path.replace(aside)
            except OSError:
                pass
            log.warning("%s could not be read (%s); set aside as %s, starting with no radios", self.path, e, aside.name)
            return
        self._radios = {r.id: r for r in radios}

    def save(self) -> None:
        """Write to a temporary file and swap it in, so a crash never leaves half a list."""
        self.path.parent.mkdir(parents=True, exist_ok=True)
        payload = {"radios": [asdict(r) for r in self._radios.values()]}
        tmp = self.path.with_name(self.path.name + ".tmp")
        tmp.write_text(json.dumps(payload, indent=2, ensure_ascii=False), encoding="utf-8")
        os.replace(tmp, self.path)

    def _changed(self) -> None:
        if self.autosave:
            self.save()

    def add(self, name: str, model: str) -> Radio:
        name = self._clean_name(name)
        radio_id = secrets.token_hex(4)
        while radio_id in self._radios:
            radio_id = secrets.token_hex(4)
        now = datetime.now().isoformat(timespec="seconds")
        radio = Radio(radio_id, name, model, now, None, None)
        self._radios[radio_id] = radio
        self._changed()
        return radio

    def get(self, radio_id: str) -> Radio:
        try:
            return self._radios[radio_id]
        except KeyError:
            raise KeyError(messages.radio_unknown()) from None

    def list(self, model: Optional[str] = None) -> "list[Radio]":
        radios = [r for r in self._radios.values() if model is None or r.model == model]
        unread = sorted((r for r in radios if r.last_read is None), key=lambda r: r.created, reverse=True)
        read = sorted((r for r in radios if r.last_read is not None), key=lambda r: r.last_read, reverse=True)
        return read + unread

    def rename(self, radio_id: str, name: str) -> Radio:
        radio = self.get(radio_id)
        radio.name = self._clean_name(name)
        self._changed()
        return radio

    def delete(self, radio_id: str) -> Radio:
        radio = self.get(radio_id)
        del self._radios[radio_id]
        self._changed()
        return radio

    def suggest_name(self, model: str) -> str:
        n = len([r for r in self._radios.values() if r.model == model]) + 1
        taken = {r.name for r in self._radios.values()}
        name = display_model(model)   # "CHIRP: Baofeng UV-5R" suggests "Baofeng UV-5R #1"
        while f"{name} #{n}" in taken:
            n += 1
        return f"{name} #{n}"

    def touch(self, radio_id: str, read_at: str, image_sha: str) -> None:
        radio = self.get(radio_id)
        radio.last_read = read_at
        radio.last_image_sha = image_sha
        self._changed()

    def set_declined_plan(self, radio_id: str, value: str) -> Radio:
        radio = self.get(radio_id)
        radio.declined_plan = value
        self._changed()
        return radio

    def set_ble_address(self, radio_id: str, address: str) -> Radio:
        radio = self.get(radio_id)
        radio.ble_address = address.strip().upper()
        self._changed()
        return radio

    def by_name(self, name: str) -> Optional[Radio]:
        for radio in self._radios.values():
            if radio.name == name:
                return radio
        return None

    @staticmethod
    def _clean_name(name: str) -> str:
        name = clean_name(name)
        if not name:
            raise ValueError(messages.name_required())
        return name
