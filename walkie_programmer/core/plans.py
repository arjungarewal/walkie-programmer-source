"""Channel plans: a named, ordered list of channels that is not tied to a radio model.

A plan file is JSON (``.walkieplan``). ``loads`` checks everything a later step relies on and refuses
a bad file with a ``ValueError`` carrying ``messages.plan_invalid``; ``dumps`` is its inverse.
"""
from __future__ import annotations

import json
import logging
import re
import secrets
from dataclasses import dataclass, replace
from datetime import date
from importlib import resources
from pathlib import Path
from typing import Optional, Type

from . import messages
from .channel import Channel, Tone, mhz
from .codec import DTCS_CODES
from .driver import RadioDriver
from .transfer import convert_channels, merge

PLAN_FORMAT = "walkie-plan"
PLAN_VERSION = 1
MAX_PLAN_BYTES = 1_000_000
MAX_SLOTS = 1000
MAX_REVISION = 9999
EXTENSION = ".walkieplan"

log = logging.getLogger(__name__)

_ID = re.compile(r"[a-z0-9-]{1,40}")
_TONE = re.compile(r"\d{2,3}(\.\d)?|D[0-7]{3}[NI]")
_POWERS = ("high", "medium", "low")


@dataclass(frozen=True)
class PlanChannel:
    slot: int
    rx_hz: int
    name: str = ""
    tx_hz: Optional[int] = None  # None -> simplex
    rx_tone: Optional[Tone] = None
    tx_tone: Optional[Tone] = None
    power: str = "low"
    narrow: bool = True
    skip: bool = False
    tx_inhibit: bool = False
    digital: bool = False
    key: int = 0
    note: str = ""

    def to_channel(self, number: int) -> Channel:
        extras = {"digital": True, "key": self.key} if self.digital else {}
        return Channel(number=number, rx_hz=self.rx_hz, tx_hz=self.tx_hz, name=self.name,
                       rx_tone=self.rx_tone, tx_tone=self.tx_tone, power=self.power,
                       narrow=self.narrow, skip=self.skip, tx_inhibit=self.tx_inhibit,
                       extras=extras)


@dataclass
class Plan:
    id: str
    name: str
    channels: list[PlanChannel]
    description: str = ""
    author: str = ""
    updated: str = ""
    revision: int = 1
    featured: bool = False
    builtin: bool = False  # set by the store; never read from or written to a file

    def slots(self) -> dict[int, PlanChannel]:
        return {c.slot: c for c in self.channels}


def _bad(problem: str) -> ValueError:
    return ValueError(messages.plan_invalid(problem))


def _int(v) -> bool:
    return isinstance(v, int) and not isinstance(v, bool)


def _text(doc: dict, key: str, limit: int, where: str = "") -> str:
    v = doc.get(key, "")
    if not isinstance(v, str):
        raise _bad(f"{where}{key} must be text")
    if len(v) > limit:
        raise _bad(f"{where}{key} is too long")
    return v


def _flag(doc: dict, key: str, default: bool, where: str = "") -> bool:
    v = doc.get(key, default)
    if not isinstance(v, bool):
        raise _bad(f"{where}{key} must be true or false")
    return v


def _tone(doc: dict, key: str, where: str) -> Optional[Tone]:
    v = doc.get(key)
    if v is None or (isinstance(v, str) and v.strip() in ("", "-")):
        return None
    if not isinstance(v, str) or not _TONE.fullmatch(v):
        raise _bad(f"{where}{key} {v!r} is not a tone")
    try:
        tone = Tone.parse(v)
    except ValueError:
        raise _bad(f"{where}{key} {v!r} is not a tone") from None
    if tone.kind == "dcs" and int(tone.value) not in DTCS_CODES:  # a DCS code no radio has
        raise _bad(f"{where}{key} {v!r} is not a tone")
    return tone


def _channel(raw, seen: set[int]) -> PlanChannel:
    if not isinstance(raw, dict):
        raise _bad("channels must be a list of objects")
    slot = raw.get("slot")
    if not _int(slot):
        raise _bad("slot must be a whole number")
    if not 1 <= slot <= MAX_SLOTS:
        raise _bad(f"slot {slot} is outside 1..{MAX_SLOTS}")
    if slot in seen:
        raise _bad(f"slot {slot} is used twice")
    seen.add(slot)
    where = f"slot {slot}: "
    rx_hz = raw.get("rx_hz")
    if not _int(rx_hz) or rx_hz <= 0:
        raise _bad(where + "rx_hz must be a whole number of Hz")
    tx_hz = raw.get("tx_hz")
    if tx_hz is not None and (not _int(tx_hz) or tx_hz <= 0):
        raise _bad(where + "tx_hz must be a whole number of Hz")
    rx_tone = _tone(raw, "rx_tone", where)
    tx_tone = _tone(raw, "tx_tone", where)
    power = raw.get("power", "low")
    if power not in _POWERS:
        raise _bad(where + "power must be high, medium or low")
    narrow = _flag(raw, "narrow", True, where)
    skip = _flag(raw, "skip", False, where)
    tx_inhibit = _flag(raw, "tx_inhibit", False, where)
    digital = _flag(raw, "digital", False, where)
    key = raw.get("key", 0)
    if not _int(key) or not 0 <= key <= 31:
        raise _bad(where + "key must be 0..31")
    name = _text(raw, "name", 32, where)
    note = _text(raw, "note", 200, where)
    if digital:
        rx_tone = tx_tone = None
    return PlanChannel(slot=slot, rx_hz=rx_hz, name=name, tx_hz=tx_hz, rx_tone=rx_tone, tx_tone=tx_tone,
                       power=power, narrow=narrow, skip=skip, tx_inhibit=tx_inhibit, digital=digital, key=key,
                       note=note)


def loads(text: str) -> Plan:
    try:
        doc = json.loads(text)
    except (ValueError, RecursionError):  # ValueError includes JSONDecodeError
        raise _bad("not a plan file") from None
    if not isinstance(doc, dict) or doc.get("format") != PLAN_FORMAT:
        raise _bad("not a plan file")
    version = doc.get("version")
    if not _int(version):
        raise _bad("not a plan file")
    if version > PLAN_VERSION:
        raise _bad(f"needs a newer app (version {version})")
    if version != PLAN_VERSION:
        raise _bad("not a plan file")
    plan_id = doc.get("id")
    if not isinstance(plan_id, str) or not _ID.fullmatch(plan_id):
        raise _bad("id must be letters, digits and dashes")
    name = doc.get("name")
    if not isinstance(name, str) or not name.strip():
        raise _bad("name is missing")
    if len(name) > 60:
        raise _bad("name is too long")
    description = _text(doc, "description", 10_000)
    author = _text(doc, "author", 10_000)
    updated = _text(doc, "updated", 10_000)
    if updated:
        try:
            date.fromisoformat(updated)
        except ValueError:
            raise _bad("updated must be a date like 2026-11-27") from None
    revision = doc.get("revision", 1)
    if not _int(revision) or not 1 <= revision <= MAX_REVISION:
        raise _bad(f"revision must be a whole number from 1 to {MAX_REVISION}")
    featured = _flag(doc, "featured", False)
    raw_channels = doc.get("channels")
    if not isinstance(raw_channels, list):
        raise _bad("channels must be a list")
    if len(raw_channels) > MAX_SLOTS:
        raise _bad(f"more than {MAX_SLOTS} channels")
    seen: set[int] = set()
    channels = [_channel(raw, seen) for raw in raw_channels]
    return Plan(id=plan_id, name=name, channels=channels, description=description, author=author,
                updated=updated, revision=revision, featured=featured)


def load(path: Path) -> Plan:
    path = Path(path)
    if path.stat().st_size > MAX_PLAN_BYTES:
        raise _bad("file is too big")
    try:
        text = path.read_text(encoding="utf-8-sig")
    except UnicodeDecodeError:
        raise _bad("not a plan file") from None
    return loads(text)


def dumps(plan: Plan) -> str:
    def tone(t: Optional[Tone]) -> Optional[str]:
        return t.label() if t else None

    channels = [{
        "slot": c.slot, "name": c.name, "rx_hz": c.rx_hz,
        "tx_hz": None if c.tx_hz is None or c.tx_hz == c.rx_hz else c.tx_hz,
        "rx_tone": tone(c.rx_tone), "tx_tone": tone(c.tx_tone),
        "power": c.power, "narrow": c.narrow, "skip": c.skip,
        "tx_inhibit": c.tx_inhibit, "digital": c.digital, "key": c.key, "note": c.note,
    } for c in plan.channels]
    doc = {"format": PLAN_FORMAT, "version": PLAN_VERSION, "id": plan.id, "name": plan.name,
           "description": plan.description, "author": plan.author, "updated": plan.updated,
           "revision": plan.revision, "featured": plan.featured, "channels": channels}
    return json.dumps(doc, indent=2, ensure_ascii=False)


def from_channels(channels: list[Optional[Channel]], name: str, description: str = "", author: str = "",
                  plan_id: str = "", updated: str = "", revision: int = 1) -> Plan:
    """A plan from a radio's channels: every non-empty channel keeps its number as its slot.

    Digital channels keep ``digital`` and ``key``; the other per-radio extras are not part of a plan.
    """
    out = []
    for c in channels:
        if c is None:
            continue
        digital = bool(c.extras.get("digital"))
        out.append(PlanChannel(
            slot=c.number, rx_hz=c.rx_hz, name=c.name,
            tx_hz=None if c.tx_hz == c.rx_hz else c.tx_hz,
            rx_tone=None if digital else c.rx_tone, tx_tone=None if digital else c.tx_tone,
            power=c.power, narrow=c.narrow, skip=c.skip, tx_inhibit=c.tx_inhibit,
            digital=digital, key=int(c.extras.get("key", 0)) if digital else 0))
    return Plan(id=plan_id or secrets.token_hex(4), name=name, channels=out, description=description,
                author=author, updated=updated or date.today().isoformat(), revision=revision)


def newer(a: Plan, b: Plan) -> bool:
    """True when ``a`` is a later version than ``b``: a higher revision wins, then a later date."""
    return (a.revision, a.updated) > (b.revision, b.updated)


def next_version(existing: Plan, channels: list[Optional[Channel]], name: str = "", description: str = "",
                 keep_names: bool = False) -> Plan:
    """The next version of ``existing`` holding ``channels``: same id and author, revision one higher, today's
    date. A blank name or description keeps the existing one; the result is never featured.

    With ``keep_names`` (a radio that stores no names), a channel without a name takes the existing plan's
    name for the same slot when that slot's receive frequency is unchanged."""
    plan = from_channels(channels, name or existing.name, description or existing.description,
                         author=existing.author, plan_id=existing.id, revision=existing.revision + 1)
    if keep_names:
        old = {c.slot: c for c in existing.channels}
        plan.channels = [replace(c, name=old[c.slot].name)
                         if not c.name and c.slot in old and old[c.slot].rx_hz == c.rx_hz else c
                         for c in plan.channels]
    return plan


def same_channel(old: Optional[Channel], new: Channel, target: Type[RadioDriver]) -> bool:
    """Whether ``old`` (read from the radio) already holds what ``new`` (from a plan, fitted to ``target``)
    says. The name counts only on radios that store names."""
    if old is None:
        return False
    if old.rx_hz != new.rx_hz or (old.tx_hz or old.rx_hz) != (new.tx_hz or new.rx_hz):
        return False
    if (old.rx_tone, old.tx_tone, old.power, old.narrow, old.skip, old.tx_inhibit) != \
            (new.rx_tone, new.tx_tone, new.power, new.narrow, new.skip, new.tx_inhibit):
        return False
    if bool(old.extras.get("digital")) != bool(new.extras.get("digital")):
        return False
    if old.extras.get("digital") and old.extras.get("key", 0) != new.extras.get("key", 0):
        return False
    return target.NAME_LENGTH == 0 or old.name == new.name


def matches(existing: list[Optional[Channel]], plan: Plan, target: Type[RadioDriver]) -> bool:
    """True when the plan lands at least one channel and the radio already holds every one of them."""
    placed = fit(plan, target).channels
    return bool(placed) and all(
        c.number <= len(existing) and same_channel(existing[c.number - 1], c, target) for c in placed)


@dataclass
class Fit:
    channels: list[Channel]
    dropped: list[tuple[int, str]]  # (slot, reason) for every plan channel not carried
    notes: list[str]


def fit(plan: Plan, target: Type[RadioDriver], start: int = 1) -> Fit:
    """Place plan slot n on channel ``start + n - 1``, dropping what the radio cannot hold."""
    if start < 1:
        raise ValueError(messages.plan_invalid("start must be 1 or more"))
    channels: list[Channel] = []
    dropped: list[tuple[int, str]] = []
    notes: list[str] = []
    if target.NAME_LENGTH == 0 and any(c.name for c in plan.channels):
        notes.append(f"names are not shown on {target.MODEL}")
    for pc in sorted(plan.channels, key=lambda c: c.slot):
        number = start + pc.slot - 1
        if number > target.CHANNELS:
            dropped.append((pc.slot, messages.plan_beyond_capacity(target.CHANNELS)))
            continue
        if pc.digital and not target.SUPPORTS_DIGITAL:
            dropped.append((pc.slot, messages.plan_digital_unsupported()))
            continue
        # one at a time: convert_channels would otherwise close the gaps between slots
        converted, convert_notes = convert_channels([pc.to_channel(number)], target, start_number=number)
        if not converted:
            dropped.append((pc.slot, messages.plan_out_of_band(mhz(pc.rx_hz))))
            continue
        tx = pc.tx_hz if pc.tx_hz is not None else pc.rx_hz
        if not pc.tx_inhibit and tx != pc.rx_hz and not any(lo <= tx <= hi for lo, hi in target.BANDS):
            dropped.append((pc.slot, messages.plan_out_of_band(mhz(tx))))
            continue
        ch = converted[0]
        if pc.digital:
            ch.extras = {"digital": True, "key": pc.key}  # convert_channels empties extras
        channels.append(ch)
        notes.extend(n for n in convert_notes if "truncated" in n)
    return Fit(channels, dropped, notes)


def apply(existing: list[Optional[Channel]], plan: Plan, target: Type[RadioDriver], start: int = 1,
          clear_rest: bool = False) -> tuple[list[Optional[Channel]], Fit, int]:
    """Return (channels with the plan placed, the fit, how many channels clear_rest emptied)."""
    result = fit(plan, target, start)
    out = merge(existing, result.channels, target.CHANNELS)
    cleared = 0
    if clear_rest and result.channels:
        last = max(c.number for c in result.channels)
        cleared = sum(1 for c in out[last:] if c is not None)
        out[last:] = [None] * (len(out) - last)
    return out, result, cleared


def builtin_plans(package: str = "walkie_programmer.data.plans") -> list[Plan]:
    """The plans shipped inside the app, sorted by name. Read through importlib.resources so it also
    works where the package is served from assets (Android). A broken shipped file is a packaging bug
    and raises."""
    found = []
    for entry in resources.files(package).iterdir():
        if entry.name.endswith(EXTENSION):
            plan = loads(entry.read_text(encoding="utf-8-sig"))
            plan.builtin = True
            found.append(plan)
    return sorted(found, key=lambda p: p.name)


class PlanStore:
    """Built-in plans plus the user's saved ones (one ``<id>.walkieplan`` file each in ``user_dir``).

    A user plan with the same id as a built-in and a newer version (``newer``) shadows it (and inherits its
    ``featured``); deleting that user plan brings the built-in back. The user folder is re-read on
    every call, so the store never goes stale.
    """

    def __init__(self, user_dir: Path, builtins: Optional[list[Plan]] = None):
        self.user_dir = Path(user_dir)
        self._builtins = builtin_plans() if builtins is None else list(builtins)

    def _user_files(self) -> dict[str, tuple[Plan, Path]]:
        found: dict[str, tuple[Plan, Path]] = {}
        if not self.user_dir.is_dir():
            return found
        for path in sorted(self.user_dir.glob("*" + EXTENSION)):
            try:
                plan = load(path)
            except (ValueError, OSError) as e:
                log.warning("Skipping plan file %s: %s", path, e)
                continue
            plan.featured = False  # only a built-in can be featured
            found[plan.id] = (plan, path)
        return found

    def _visible(self) -> list[tuple[Plan, Optional[Path]]]:
        """Listed plans in order, each with its user file (None for a built-in)."""
        users = self._user_files()
        out: list[tuple[Plan, Optional[Path]]] = []
        for b in self._builtins:
            user = users.pop(b.id, None)
            if user is None:
                out.append((b, None))
            elif newer(user[0], b):
                user[0].featured = b.featured
                out.append(user)
            else:
                log.warning("Ignoring %s: not newer than the built-in plan %s", user[1], b.id)
                out.append((b, None))
        out.extend(sorted(users.values(), key=lambda pair: pair[0].name))
        return out

    def list(self) -> list[Plan]:
        return [plan for plan, _ in self._visible()]

    def _find(self, plan_id: str) -> tuple[Plan, Optional[Path]]:
        for plan, path in self._visible():
            if plan.id == plan_id:
                return plan, path
        raise KeyError(messages.plan_unknown())

    def get(self, plan_id: str) -> Plan:
        return self._find(plan_id)[0]

    def featured(self) -> Optional[Plan]:
        return next((p for p in self.list() if p.featured), None)

    def save(self, plan: Plan) -> Path:
        self.user_dir.mkdir(parents=True, exist_ok=True)
        path = self.user_dir / (plan.id + EXTENSION)
        path.write_text(dumps(plan), encoding="utf-8")
        return path

    def check_import(self, path: Path) -> tuple[Plan, Optional[Plan]]:
        """The plan in ``path`` and the listed plan with the same id (None when the id is new). Refuses a bad
        file or one that is not newer than the listed plan; saves nothing."""
        incoming = load(Path(path))
        try:
            existing = self.get(incoming.id)
        except KeyError:
            existing = None
        if existing is not None and not newer(incoming, existing):
            if incoming.revision == existing.revision and not existing.builtin:
                raise ValueError(messages.plan_same_version_kept(existing.name, existing.revision, existing.updated))
            raise ValueError(messages.plan_not_newer(existing.name, existing.revision, existing.updated))
        return incoming, existing

    def import_file(self, path: Path) -> Plan:
        incoming, _ = self.check_import(path)
        self.save(incoming)
        return self.get(incoming.id)

    def delete(self, plan_id: str) -> None:
        _, path = self._find(plan_id)
        if path is None:
            raise ValueError(messages.plan_builtin_kept())
        path.unlink()
