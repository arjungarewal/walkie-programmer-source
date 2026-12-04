"""The radio-first JSON API: the user's named radios, their backups and working copies.

Flat functions, strings in and JSON strings out, like android_api (and sharing its serial plumbing), but
organised around the user's radios instead of open tabs: read a radio, say which one it is, then open it.
Python owns the registry (radios.json), the backup history and the per-radio working copy; Kotlin and the
Windows app render what comes back and call here for every change.

Errors: everything this module refuses or reports on purpose is a ``core.errors.UserError`` whose text is
``"[code] message"`` -- a stable code for the front end to branch on (cancelled, not_answering, cable_error, stopped_answering,
wrong_radio, not_responding, no_backup, name_required, radio_unknown, radio_unreadable, backup_missing, not_a_backup,
file_model_unknown, package_unreadable, project_not_supported, upload_refused, write_interrupted, written_not_verified,
wrong_radio_for_file, invalid_channel, no_chirp_format, last_backup, edits_would_be_replaced, plan_unknown, plan_invalid,
plan_not_newer, plan_builtin, plan_empty, plan_nothing_lands) and a plain sentence from
core/messages.py to show as is.
Anything else escaping is a bug, not a message for the user.
"""
from __future__ import annotations

import json
import logging
import platform
import re
import secrets
import shutil
from dataclasses import replace as _replace
from datetime import datetime
from pathlib import Path

from . import paths
from .android_api import AUTO, _cancelled, _driver_for_file, _dumps, _link, _loads, _progress, _row, _short, _tone
from .android_link import AndroidLink
from .core import messages
from .core import plans as planlib  # radio_api.plans() is the API's plan list
from .core.detect import find_radio
from .core.channel import Channel, Tone
from .core import registry as drivers
from .core.driver import RadioError, RadioImage
from .core.errors import UserError
from .core.history import UNASSIGNED, Entry, History, _read_side, sha256
from .core.link import FakeLink, LinkError, OneLog, untagged
from .core.radios import Radio, Registry
from .core import scan, share
from .core.transfer import bulk_edit as _bulk_edit, convert_channels, first_free_channel, merge, move_channels as _move
from .core.workspace import Workspace
from .core.readflow import read_after_search
from .core.writeflow import cause_text, write_with_verify
from .formats import chirp_csv, chirp_img, project

log = logging.getLogger(__name__)

REGISTRY: Registry = None  # type: ignore[assignment]  # all three are created by init()
HISTORY: History = None  # type: ignore[assignment]
WORKSPACE: Workspace = None  # type: ignore[assignment]


# ---------------------------------------------------------------------------- start-up

def init(app_dir: str) -> str:
    """Create the data folders and load the radio registry. Returns {"radios": n}."""
    global REGISTRY, HISTORY, WORKSPACE
    paths.ensure_dirs()
    shutil.rmtree(paths.PENDING, ignore_errors=True)  # opened files nobody gave to a radio: they were never backups
    for folder in (paths.BACKUPS, paths.WORKSPACE, paths.PENDING):
        folder.mkdir(parents=True, exist_ok=True)
    REGISTRY = Registry(paths.RADIOS)
    REGISTRY.load()
    HISTORY = History(paths.BACKUPS)
    WORKSPACE = Workspace(paths.WORKSPACE, REGISTRY, HISTORY)
    return _dumps({"radios": len(REGISTRY.list())})


# ---------------------------------------------------------------------------- helpers

def _radio(radio_id: str) -> Radio:
    """Registry lookup; UserError radio_unknown when the radio is gone."""
    try:
        return REGISTRY.get(radio_id)
    except KeyError:
        raise UserError("radio_unknown", messages.radio_unknown()) from None


def _entry(radio_id: str, path: str) -> Entry:
    for entry in HISTORY.entries(radio_id):
        if str(entry.path) == str(path):
            return entry
    raise UserError("backup_missing", messages.backup_missing())


def _cancel_or(e: Exception, code: str, message: str) -> UserError:
    """The UserError for a failed serial step: "cancelled" when the user stopped it, else ``code``."""
    if str(e) == "cancelled":
        return UserError("cancelled", messages.cancelled())
    return UserError(code, message)


def _named(fn, *args):
    """Call a registry method that takes a name; a blank name is UserError name_required."""
    try:
        return fn(*args)
    except ValueError as e:
        raise UserError("name_required", str(e)) from None


def _invalid_channel(e: ValueError) -> UserError:
    return UserError("invalid_channel", str(e))


def _last_read_text(radio: Radio) -> str:
    return messages.fmt_time(radio.last_read) if radio.last_read else ""


def _used(channels) -> int:
    return sum(1 for c in channels if c is not None)


def _backup_channels(model: str, entry: Entry) -> int:
    try:
        return _used(drivers.get_driver(model)(FakeLink([])).decode(HISTORY.load(entry)))
    except Exception:  # noqa: BLE001 - a backup that does not decode just shows no channels
        return 0


def _hint(image: RadioImage, radio_id: str) -> str:
    try:
        n = HISTORY.compare(image, radio_id)
    except Exception:  # noqa: BLE001 - an undecodable backup is as good as none
        return messages.hint_no_backup()
    if n is None:
        return messages.hint_no_backup()
    return messages.hint_same() if n == 0 else messages.hint_differ(n)


def _state(radio_id: str) -> str:
    """The working copy's state, "no-backup" when the radio has nothing to open yet, "unreadable" when its files fail."""
    try:
        return WORKSPACE.state(radio_id)
    except LookupError:
        return "no-backup"
    except Exception:  # noqa: BLE001 - one radio's bad files must not break the others
        return "unreadable"


def _channels(radio_id: str) -> list:
    """The working copy's channels; a UserError when there is none or it cannot be read."""
    try:
        return WORKSPACE.channels(radio_id)
    except LookupError:
        raise UserError("no_backup", messages.no_backup_yet()) from None
    except Exception:  # noqa: BLE001 - an undecodable working copy or backup
        raise UserError("radio_unreadable", messages.radio_unreadable()) from None


def _encoded(radio_id: str) -> RadioImage:
    """The working image with its channels encoded; same errors as _channels."""
    _channels(radio_id)
    return WORKSPACE.encoded(radio_id)


def _has_edits(radio_id: str) -> bool:
    """True when the working copy holds changes not yet written (a read must not replace them)."""
    return _state(radio_id) in ("edited", "loaded")


def _banner(radio_id: str) -> str:
    """The sentence for the radio's current state."""
    state = WORKSPACE.state(radio_id)
    if state == "edited":
        return messages.edited_not_written()
    if state == "loaded":
        return messages.loaded_not_written()
    latest = HISTORY.latest(radio_id)
    return messages.read_banner(messages.fmt_time(latest.time)) if latest else ""


# ---------------------------------------------------------------------------- reading

def _is_bluetooth(device) -> bool:
    try:
        return callable(getattr(device, "isBluetooth", None)) and bool(device.isBluetooth())
    except Exception:  # noqa: BLE001 - a device that cannot say is a cable
        return False


def _ble_address(device) -> str:
    """The Bluetooth radio's address as the device reports it ("" on a cable or when it has none)."""
    try:
        if _is_bluetooth(device) and callable(getattr(device, "address", None)):
            return str(device.address() or "").strip()
    except Exception:  # noqa: BLE001
        pass
    return ""


def read(device, progress=None, cancel=None, model: str = AUTO, cable: str = "") -> str:
    """Search for the radio (or use ``model``), read, stage the image. Nothing is staged unless the read completes.

    ``cable`` is the cable's label as the app shows it (named in the not_answering sentence; left out when empty).
    The whole search uses one USB session: when it finds a radio, the read link takes that session over.
    When several CHIRP models answer the same handshake and none was chosen, nothing is read: the result is
    ``{"needs_model": true, ...}`` and the caller reads again with the model the user picked."""
    report = _progress(progress)
    bluetooth = _is_bluetooth(device)
    not_answering = (messages.not_answering_bluetooth() if bluetooth
                     else messages.not_answering(cable or str(getattr(device, "name", "") or "")))
    hand_over = False   # True once the read link below is to take over the search's open USB session
    if not model or model == AUTO:
        links = _search_link(device, cancel)
        try:
            try:
                found = find_radio(links, lambda text: report(0, 0, text), lambda: _cancelled(cancel),
                                   known_models=known_models(), bluetooth=bluetooth)
            except LinkError as e:  # the port would not open, or the cable failed while probing: not a silent radio
                cause = _cable_cause(e)   # over Bluetooth the first link is the connection itself: radio off, out of range
                raise _cancel_or(e, "cable_error", messages.bluetooth_unreachable(cause) if bluetooth
                                 else messages.cable_error(cause)) from None
            except RadioError as e:
                raise _cancel_or(e, "not_answering", not_answering) from None
            if not found:
                raise UserError("not_answering", not_answering)
            description = found.description
            if found.driver is None or (hasattr(found.driver, "RCLASS") and found.family != "chirp-detector"):  # found by its handshake
                if found.driver is None and found.candidates:
                    return _dumps({"needs_model": True, "family": found.family_label, "models": [c.MODEL for c in found.candidates],
                                   "preferred": found.candidates[0].MODEL, "question": messages.which_model(found.family_label),
                                   "description": "", "staged": ""})
                if found.model_label:
                    description = messages.found_family(found.model_label, found.family_label)
            cls = found.driver
            if cls is None:  # a handshake with no model to read it with
                raise UserError("not_answering", not_answering)
            hand_over = True
        finally:
            links.close(call_on_close=not hand_over)
    else:
        cls = drivers.get_driver(model)
        description = messages.display_model(cls.MODEL)

    def open_link() -> AndroidLink:
        try:
            return _link(device, cls.BAUD, f"read-{_short(cls.MODEL)}", cancel=cancel)
        except (LinkError, RadioError) as e:
            _close_device(device)   # a session handed over by the search must not stay open
            raise _cancel_or(e, "not_answering", not_answering) from None
    try:
        if hand_over:   # straight after the search: let the radio settle, retry once on a fresh session
            try:
                report(0, 0, messages.found(cls.MODEL))   # in here: a progress callback that raises still closes the session
                image = read_after_search(cls, open_link, report, close_session=lambda: _close_device(device),
                                          cancel=lambda: _cancelled(cancel))
            except Exception:
                _close_device(device)   # however it ends (a cancel during a settle opens no link): the session ends closed
                raise
        else:           # the user just picked the model: nothing has just left programming mode
            report(0, 0, messages.found(cls.MODEL))
            link = open_link()
            try:
                image = cls(link).read(report)
            finally:
                link.close()
    except (LinkError, RadioError) as e:
        raise _cancel_or(e, "stopped_answering", messages.stopped_answering_bluetooth(cls.MODEL) if bluetooth
                         else messages.stopped_answering(cls.MODEL)) from None
    if bluetooth and _ble_address(device):
        image.meta["ble_address"] = _ble_address(device)   # assign() files it on the radio, not in the backup
    return _dumps(_stage(image, description))


def known_models() -> list[str]:
    """The model of every radio the user already has: the best guess when several models fit one handshake."""
    return [r.model for r in REGISTRY.list()]


def _search_link(device, cancel) -> OneLog:
    """The link factory for find_radio: sets the cable to the asked baud, quick to give up on a silent radio.
    Every try of one search writes the same detection log and shares one USB session: the links leave the port
    open, and closing the factory after the search closes the device once (``close(call_on_close=False)`` hands
    the open session to the caller instead)."""
    def make(baud: int) -> AndroidLink:
        link = AndroidLink(device, baud, timeout=0.6, owns_device=False)
        link.cancel = cancel
        return link
    return OneLog(make, paths.LOGS, "detect", on_close=lambda: _close_device(device))


def _cable_cause(e: LinkError) -> str:
    """The sanitised first line of a cable failure, without AndroidLink's "USB serial:" or "Bluetooth:" tag."""
    return cause_text(untagged(e))


def _close_device(device) -> None:
    """Close the cable's USB session; closing never raises."""
    try:
        device.close()
    except Exception:  # noqa: BLE001 - a cable already gone is closed enough
        pass


def _stage(image: RadioImage, description: str, folder: Path | None = None) -> dict:
    """Keep an image that belongs to no radio yet, with the radios it could be."""
    staged = HISTORY.stage(image, folder)
    candidates = [{"id": r.id, "name": r.name, "last_read_text": _last_read_text(r), "hint": _hint(image, r.id),
                   "state": _state(r.id)} for r in REGISTRY.list(model=image.model)]
    return {"staged": str(staged), "model": image.model, "description": description,
            "candidates": candidates, "suggested_name": REGISTRY.suggest_name(image.model)}


def _staged(path: str) -> Path:
    """A staged image: a .bin directly inside backups/unassigned or pending/; anything else is backup_missing."""
    p = Path(path).resolve()
    roots = ((HISTORY.root / UNASSIGNED).resolve(), paths.PENDING.resolve())
    if p.suffix.lower() != ".bin" or p.parent not in roots or not p.is_file():
        raise UserError("backup_missing", messages.backup_missing())
    return p


def _remove_staged(staged: Path) -> None:
    staged.unlink(missing_ok=True)
    staged.with_suffix(".json").unlink(missing_ok=True)


def assign(staged: str, radio_id: str = "", new_name: str = "", replace_edits: bool = False) -> str:
    """Say which radio a staged read belongs to (a new one when radio_id is empty) and open it.

    An opened file replaces the radio's working copy: when that holds unwritten edits the call is refused
    (edits_would_be_replaced) unless ``replace_edits`` says the user agreed. A read never replaces edits."""
    path = _staged(staged)
    image = RadioImage.load(path)
    if radio_id:
        radio = _radio(radio_id)
        if image.model != radio.model:
            raise UserError("wrong_radio_for_file", messages.wrong_radio_for_file(image.model, radio.name, radio.model))
    else:
        radio = _named(REGISTRY.add, new_name, image.model)
    source_file = image.meta.get("source_file")
    if source_file:  # opened from a file: it becomes the working copy, not a backup, and nothing was read from a radio
        if radio_id and not replace_edits and _has_edits(radio.id):
            raise UserError("edits_would_be_replaced", messages.edits_would_be_replaced(radio.name))
        image.meta = {k: v for k, v in image.meta.items() if k != "source_file"}
        _remove_staged(path)
        WORKSPACE.set_image(radio.id, image, f"file:{source_file}")
        return _dumps({"radio_id": radio.id, "banner": messages.loaded_from(source_file)})
    address = image.meta.get("ble_address")
    if address:
        REGISTRY.set_ble_address(radio.id, address)
        image.meta = {k: v for k, v in image.meta.items() if k != "ble_address"}
    kept = _has_edits(radio.id)
    entry = HISTORY.add(radio.id, image, "read", radio.name)
    _remove_staged(path)
    REGISTRY.touch(radio.id, image.read_at.isoformat(timespec="seconds"), sha256(image.data))
    if not kept:  # unwritten edits stay the working copy; the read is only backed up
        WORKSPACE.set_image(radio.id, image, "backup")
    when = messages.fmt_time(image.read_at.isoformat())
    since = None if entry is not None else messages.fmt_time(HISTORY.latest(radio.id).time)
    if kept:
        banner = messages.read_kept_edits_unchanged(when, since) if since else messages.read_kept_edits(when)
    else:
        banner = messages.read_banner(when, unchanged_since=since)
    return _dumps({"radio_id": radio.id, "banner": banner, "edits_kept": kept})


def unassigned() -> str:
    """Reads that were staged but never given to a radio (a staged file whose sidecar is unreadable is skipped)."""
    return _dumps([{"path": str(e.path), "time_text": messages.fmt_time(e.time), "model": model}
                   for e, model in _unassigned_with_model()])


def _unassigned_with_model() -> list:
    found = []
    for e in HISTORY.unassigned():
        model = _read_side(e.path).get("model")
        if model:
            found.append((e, model))
    return found


def adopt(path: str, radio_id: str) -> str:
    """Give an earlier staged read to a radio; returns the banner."""
    radio = _radio(radio_id)
    staged = _staged(path)
    image = RadioImage.load(staged)
    if image.meta.get("source_file"):
        raise UserError("not_a_backup", messages.not_a_backup())
    if image.model != radio.model:
        raise UserError("wrong_radio_for_file", messages.wrong_radio_for_file(image.model, radio.name, radio.model))
    kept = _has_edits(radio.id)
    entry = HISTORY.adopt(staged, radio.id, radio_name=radio.name)
    image = HISTORY.load(entry)
    REGISTRY.touch(radio.id, image.read_at.isoformat(timespec="seconds"), entry.sha)
    if kept:
        return messages.read_kept_edits(messages.fmt_time(entry.time))
    WORKSPACE.set_image(radio.id, image, "backup")
    return messages.read_banner(messages.fmt_time(entry.time))


# ---------------------------------------------------------------------------- writing

def _check_identity(device, cls, radio: Radio, cancel) -> None:
    """Native drivers can say what they are talking to: refuse before touching the radio if it is not this one."""
    try:
        link = _link(device, cls.BAUD, f"write-identify-{_short(cls.MODEL)}", timeout=0.6, cancel=cancel)
        try:
            drv = cls(link)
            description = drv.identify()
        finally:
            link.close()
    except (LinkError, RadioError) as e:
        raise _cancel_or(e, "not_responding", messages.not_responding_as(radio.name, radio.model)) from None
    if not description:
        raise UserError("not_responding", messages.not_responding_as(radio.name, radio.model))
    detected = getattr(drv, "detected", cls)
    if detected.MODEL != cls.MODEL:
        raise UserError("wrong_radio", messages.wrong_radio(detected.MODEL, radio.name, radio.model))


def write(device, radio_id: str, progress=None, cancel=None) -> str:
    """Encode the working copy, check it is the right radio, back it up, write it, read back and compare.

    Cancel is honoured through the identity check, the backup read and a CHIRP driver's settle, never after the
    write starts. The serial work is core.writeflow.write_with_verify, shared with the Windows app."""
    radio = _radio(radio_id)
    cls = drivers.get_driver(radio.model)
    bluetooth, address = _is_bluetooth(device), _ble_address(device)
    if bluetooth:
        if not getattr(cls, "BLE_WRITE", False):
            raise UserError("bluetooth_write_unsupported", messages.bluetooth_write_unsupported(radio.model))
        if radio.ble_address and radio.ble_address.lower() != address.lower():
            raise UserError("wrong_radio", messages.wrong_bluetooth_radio(radio.name))
    intended = _channels(radio.id)
    try:
        image = _encoded(radio.id)
    except (RadioError, ValueError) as e:  # a channel this radio cannot hold: nothing has touched the radio
        raise _invalid_channel(e) from None
    if drivers.is_native(cls):
        _check_identity(device, cls, radio, cancel)

    def on_backup(before: RadioImage) -> None:
        HISTORY.add(radio.id, before, "before-write", radio.name)

    outcome = write_with_verify(
        cls, lambda: _link(device, cls.BAUD, f"write-{_short(cls.MODEL)}", cancel=cancel), image,
        _progress(progress), lambda: _cancelled(cancel), on_backup, name=radio.name, model=radio.model, intended=intended,
        bluetooth=bluetooth)
    after, backup_time_text = outcome.after, outcome.backup_time_text
    HISTORY.add(radio.id, after, "read", radio.name)
    REGISTRY.touch(radio.id, after.read_at.isoformat(timespec="seconds"), sha256(after.data))
    if bluetooth and address and not outcome.mismatch:   # only a write that read back as sent says "this is that radio"
        REGISTRY.set_ble_address(radio.id, address)
    if outcome.mismatch:
        banner = messages.write_mismatch(outcome.mismatch, backup_time_text)  # the working copy stays as the user's intent
    else:
        WORKSPACE.set_image(radio.id, after, "backup")
        banner = messages.write_ok(radio.name)
    return _dumps({"ok": outcome.ok, "mismatch": outcome.mismatch, "banner": banner, "backup_time_text": backup_time_text})


# ---------------------------------------------------------------------------- the radios list and one radio's page

def radios() -> str:
    """Every radio; one whose files cannot be read is still listed, as state "unreadable"."""
    out = []
    for r in REGISTRY.list():
        banner = ""
        try:
            channels, state = _used(WORKSPACE.channels(r.id)), WORKSPACE.state(r.id)
        except LookupError:
            channels, state = 0, "no-backup"
        except Exception:  # noqa: BLE001 - one radio's bad files must not break the list
            channels, state, banner = 0, "unreadable", messages.radio_unreadable()
        try:
            backups = len(HISTORY.entries(r.id))
        except Exception:  # noqa: BLE001
            backups = 0
        out.append({"id": r.id, "name": r.name, "model": r.model, "last_read": r.last_read,
                    "last_read_text": _last_read_text(r), "backups": backups,
                    "channels": channels, "state": state, "banner": banner, "ble_address": r.ble_address})
    return _dumps(out)


def radio_page(radio_id: str) -> str:
    radio = _radio(radio_id)
    channels = _channels(radio.id)
    used = [i for i, c in enumerate(channels) if c is not None]
    last = used[-1] if used else 0
    rows = []
    for i, ch in enumerate(channels):
        if ch is None and len(channels) > 64 and i >= last + 32:
            break  # 1000-channel radios: used rows plus a tail of 32 empties, like android_api._tab_json
        rows.append(_row(ch, i + 1))
    backups = [{"path": str(e.path), "time_text": messages.fmt_time(e.time), "kind": e.kind,
                "same_as_text": messages.fmt_time(e.same_as) if e.same_as else "",
                "channels": _backup_channels(radio.model, e)} for e in HISTORY.entries(radio.id)]
    cls = drivers.get_driver(radio.model)
    return _dumps({"id": radio.id, "name": radio.name, "model": radio.model, "channel_count": len(channels), "rows": rows,
                   "state": WORKSPACE.state(radio.id), "banner": _banner(radio.id), "backups": backups,
                   "name_length": cls.NAME_LENGTH, "power_levels": list(cls.POWER_LEVELS), "bands": [list(b) for b in cls.BANDS],
                   "offer": _offer(radio, channels), "ble_address": radio.ble_address})


# ---------------------------------------------------------------------------- managing a radio

def restore_backup(radio_id: str, path: str) -> str:
    """Make a backup the working copy (state "loaded"); nothing is written to the radio."""
    radio = _radio(radio_id)
    entry = _entry(radio.id, path)
    WORKSPACE.set_image(radio.id, HISTORY.load(entry), "restore")
    return messages.restored(messages.fmt_time(entry.time), radio.name)


def delete_backup(radio_id: str, path: str) -> None:
    """Delete one backup; never the last one (a clean radio's channels are loaded from its newest backup)."""
    radio = _radio(radio_id)
    entry = _entry(radio.id, path)
    if len(HISTORY.entries(radio.id)) <= 1:
        raise UserError("last_backup", messages.last_backup_kept(radio.name))
    HISTORY.delete(entry)


def rename(radio_id: str, name: str) -> str:
    _radio(radio_id)
    return _named(REGISTRY.rename, radio_id, name).name


def delete_radio(radio_id: str, delete_backups: bool) -> None:
    radio = _radio(radio_id)
    WORKSPACE.forget(radio.id)
    REGISTRY.delete(radio.id)
    if delete_backups:
        shutil.rmtree(HISTORY.dir_for(radio.id), ignore_errors=True)


def discard_edits(radio_id: str) -> str:
    try:
        WORKSPACE.discard(_radio(radio_id).id)
    except LookupError:
        raise UserError("no_backup", messages.no_backup_yet()) from None
    return messages.edits_discarded()


# ---------------------------------------------------------------------------- editing

def edit_channel(radio_id: str, number: int, channel_json: str) -> str:
    """Replace one channel from editor fields; UserError invalid_channel on bad input (message for the user)."""
    radio = _radio(radio_id)
    cls = drivers.get_driver(radio.model)
    channels = _channels(radio.id)
    n = int(number)
    d = _loads(channel_json)
    orig = channels[n - 1]
    try:
        rx = int(d["rx_hz"])
        tx = d.get("tx_hz")
        ch = Channel(
            number=n, rx_hz=rx, tx_hz=int(tx) if tx not in (None, "", 0) else rx,
            name=(d.get("name") or "")[: cls.NAME_LENGTH] if cls.NAME_LENGTH else "",
            rx_tone=_tone(d.get("rx_tone")), tx_tone=_tone(d.get("tx_tone")),
            power=d.get("power") or cls.POWER_LEVELS[0], narrow=bool(d.get("narrow", False)),
            skip=bool(d.get("skip", False)), tx_inhibit=bool(d.get("tx_inhibit", False)),
            extras=dict(orig.extras) if orig else {},
        )
        if ch.extras.get("digital"):
            ch.rx_tone = ch.tx_tone = None
        ch.validate(cls.BANDS)
    except ValueError as e:
        raise _invalid_channel(e) from None
    channels[n - 1] = ch
    WORKSPACE.update(radio.id, channels)
    return _dumps(_row(ch, n))


def clear_channels(radio_id: str, numbers_json) -> int:
    radio = _radio(radio_id)
    channels = _channels(radio.id)
    nums = [int(n) for n in _loads(numbers_json)]
    for n in nums:
        if 1 <= n <= len(channels):
            channels[n - 1] = None
    WORKSPACE.update(radio.id, channels)
    return len(nums)


def bulk_edit(radio_id: str, numbers_json, fields_json) -> str:
    """fields: skip/power/narrow/tx_inhibit/rx_tone/tx_tone/name_prefix; a missing key keeps the channel's own.
    No numbers means every used channel."""
    radio = _radio(radio_id)
    cls = drivers.get_driver(radio.model)
    channels = _channels(radio.id)
    nums = [int(n) for n in _loads(numbers_json)] or [i + 1 for i, c in enumerate(channels) if c is not None]
    f = _loads(fields_json) or {}
    kw = {}
    for key in ("skip", "narrow", "tx_inhibit"):
        if key in f and f[key] is not None:
            kw[key] = bool(f[key])
    if f.get("power"):
        kw["power"] = str(f["power"])
    for key in ("rx_tone", "tx_tone"):
        if key in f and f[key] is not None:
            txt = str(f[key]).strip()
            if txt:
                try:
                    kw[key] = Tone.parse(txt)  # 'none' -> None
                except ValueError as e:
                    raise _invalid_channel(e) from None
    if f.get("name_prefix") and cls.NAME_LENGTH:
        kw["name_prefix"] = str(f["name_prefix"]).strip()[: cls.NAME_LENGTH - 2]
    if not kw:
        return _dumps(0)
    channels = _bulk_edit(channels, nums, **kw)
    WORKSPACE.update(radio.id, channels)
    return _dumps(len([n for n in nums if 1 <= n <= len(channels) and channels[n - 1] is not None]))


def move_channels(radio_id: str, numbers_json, start: int, preview: bool) -> str:
    radio = _radio(radio_id)
    nums = [int(n) for n in _loads(numbers_json)]
    moved, notes = _move(_channels(radio.id), nums, int(start), drivers.get_driver(radio.model).CHANNELS)
    if not preview:
        WORKSPACE.update(radio.id, moved)
    return _dumps({"notes": notes, "applied": not preview})


def first_free(radio_id: str) -> int:
    return first_free_channel(_channels(_radio(radio_id).id))


def default_prefix(radio_id: str) -> str:
    """A short name prefix from the radio's name: "Abrar's BF-V12D" -> "Abrar-"."""
    words = _radio(radio_id).name.split()
    word = words[0] if words else ""
    if word.endswith(("'s", "’s")):
        word = word[:-2]
    return (word[:6] + "-") if word else "CH-"


# ---------------------------------------------------------------------------- copying between radios

def _copy(src_id: str, dst_id: str, numbers_json, start, prefix, apply: bool) -> dict:
    src, dst = _radio(src_id), _radio(dst_id)
    dst_cls = drivers.get_driver(dst.model)
    channels = _channels(src.id)
    nums = [int(n) for n in _loads(numbers_json or "[]")]
    if nums:  # exactly the selected channels
        source = [channels[n - 1] for n in nums if 1 <= n <= len(channels) and channels[n - 1] is not None]
    else:  # none selected: every used channel
        source = [c for c in channels if c is not None]
    existing = _channels(dst.id)
    converted, notes = convert_channels(source, dst_cls, int(start or 1), prefix or "")
    overwrites = [c.number for c in converted if existing[c.number - 1] is not None]
    banner = ""
    if apply:
        WORKSPACE.update(dst.id, merge(existing, converted, dst_cls.CHANNELS))
        banner = messages.copied_in(len(converted), dst.name)
    return {"count": len(converted), "first": converted[0].number if converted else None,
            "last": converted[-1].number if converted else None, "overwrites": overwrites, "notes": notes, "banner": banner}


def copy_preview(src_id: str, dst_id: str, numbers_json, start, prefix) -> str:
    return _dumps(_copy(src_id, dst_id, numbers_json, start, prefix, False))


def copy_apply(src_id: str, dst_id: str, numbers_json, start, prefix) -> str:
    return _dumps(_copy(src_id, dst_id, numbers_json, start, prefix, True))


def copy_targets(src_id: str) -> str:
    """Every other radio, and whether it has an image to copy into (an unreadable one is listed without)."""
    out = []
    for r in REGISTRY.list():
        if r.id == src_id:
            continue
        state = _state(r.id)
        out.append({"id": r.id, "name": r.name, "model": r.model, "has_image": state not in ("no-backup", "unreadable"),
                    "state": state, "banner": messages.radio_unreadable() if state == "unreadable" else ""})
    return _dumps(out)


# ---------------------------------------------------------------------------- channel plans

def _store() -> planlib.PlanStore:
    return planlib.PlanStore(paths.PLANS)


def _plan(store: planlib.PlanStore, plan_id: str) -> planlib.Plan:
    try:
        return store.get(plan_id)
    except KeyError:
        raise UserError("plan_unknown", messages.plan_unknown()) from None


def _plan_head(plan: planlib.Plan) -> dict:
    return {"id": plan.id, "name": plan.name, "description": plan.description, "channels": len(plan.channels),
            "updated": plan.updated, "updated_text": messages.fmt_date(plan.updated) if plan.updated else "",
            "revision": plan.revision, "builtin": plan.builtin, "featured": plan.featured,
            "kind_text": messages.plan_kind(plan.builtin)}


def plans() -> str:
    """Every plan, built-in ones first, in PlanStore.list() order."""
    return _dumps([_plan_head(p) for p in _store().list()])


def plan_page(plan_id: str) -> str:
    plan = _plan(_store(), plan_id)
    rows = [_row(c.to_channel(c.slot), c.slot) for c in sorted(plan.channels, key=lambda c: c.slot)]
    return _dumps({**_plan_head(plan), "author": plan.author, "channel_count": len(plan.channels), "rows": rows})


def _bad_load(problem: str) -> UserError:
    return UserError("plan_invalid", messages.plan_invalid(problem))


def _load_start(start) -> int:
    """The start channel from the front end: a whole number, 1 or more (blank means 1)."""
    if start in (None, ""):
        return 1
    try:
        n = None if isinstance(start, (bool, float)) else int(start)
    except (TypeError, ValueError):
        n = None
    if n is None or n < 1:
        raise _bad_load("start must be 1 or more")
    return n


def _load_slots(slots_json, plan: planlib.Plan) -> list[int]:
    """The chosen plan slots: a JSON list of whole numbers the plan has (empty means the whole plan)."""
    try:
        slots = _loads(slots_json or "[]")
    except ValueError:
        slots = None
    if not isinstance(slots, list) or not all(isinstance(n, int) and not isinstance(n, bool) for n in slots):
        raise _bad_load("the chosen slots must be whole numbers")
    have = plan.slots()
    missing = next((n for n in slots if n not in have), None)
    if missing is not None:
        raise _bad_load(f"slot {missing} is not in this plan")
    return slots


def _plan_load(radio_id: str, plan_id: str, start, clear_rest, slots_json, apply: bool) -> dict:
    """Place a plan (or only the chosen slots, packed from ``start``) on the radio's working copy.

    Chosen slots become a narrowed plan re-slotted 1..k so planlib.apply does the placing; its slot numbers are
    translated back to the plan's own for ``lands`` and ``dropped``."""
    radio = _radio(radio_id)
    cls = drivers.get_driver(radio.model)
    plan = _plan(_store(), plan_id)
    existing = _channels(radio.id)
    chosen = set(_load_slots(slots_json, plan))
    start = _load_start(start)
    placed, own = plan, {c.slot: c.slot for c in plan.channels}  # own: placed slot -> the plan's own slot
    if chosen:
        picked = sorted((c for c in plan.channels if c.slot in chosen), key=lambda c: c.slot)
        placed = _replace(plan, channels=[_replace(c, slot=i) for i, c in enumerate(picked, 1)])
        own = {i: c.slot for i, c in enumerate(picked, 1)}
        clear_rest = False
    merged, result, cleared = planlib.apply(existing, placed, cls, start, bool(clear_rest))
    names = {c.slot: c.name for c in plan.channels}
    lands = []
    for c in result.channels:
        old = existing[c.number - 1] if c.number <= len(existing) else None
        lands.append({"number": c.number, "slot": own[c.number - start + 1], "row": _row(c, c.number),
                      "was": _row(old, c.number) if old is not None else None,
                      "changes": not planlib.same_channel(old, c, cls)})
    replaces = [land["number"] for land in lands if land["was"] is not None and land["changes"]]
    count = len(lands)
    first, last = (lands[0]["number"], lands[-1]["number"]) if lands else (None, None)
    banner, applied = "", False
    if apply:
        if count == 0:
            raise UserError("plan_nothing_lands", messages.plan_nothing_lands(radio.name))
        if cleared or any(land["changes"] for land in lands):
            try:
                WORKSPACE.update(radio.id, merged)
            except (ValueError, RadioError) as e:  # the driver refuses a channel: a plain sentence, nothing changed
                log.warning("loading plan %s onto %s (%s): the driver refused it: %r", plan.id, radio.id, radio.model, e)
                raise UserError("invalid_channel", messages.plan_channel_refused(messages.display_model(radio.model))) from None
            banner, applied = messages.plan_loaded(plan.name), True
        elif WORKSPACE.state(radio.id) == "clean":  # already on the radio: the working copy stays as it is
            banner = messages.plan_already_there(plan.name)
        else:  # already in the working copy, not yet written
            banner = messages.plan_already_loaded(plan.name)
    return {"plan_id": plan.id, "plan_name": plan.name, "radio_id": radio.id, "count": count, "first": first,
            "last": last, "lands": lands, "replaces": replaces, "unchanged": sum(1 for x in lands if not x["changes"]),
            "dropped": [{"slot": own[s], "name": names[own[s]], "reason": why} for s, why in result.dropped],
            "notes": list(result.notes), "cleared": cleared, "summary": messages.plan_lands(count, first, last),
            "replaces_text": messages.plan_replaces(len(replaces)) if replaces else "",
            "cleared_text": messages.plan_clears(cleared, last) if cleared else "", "banner": banner, "applied": applied}


def plan_load_preview(radio_id: str, plan_id: str, start=1, clear_rest=False, slots_json="[]") -> str:
    """What loading the plan would do; changes nothing."""
    return _dumps(_plan_load(radio_id, plan_id, start, clear_rest, slots_json, False))


def plan_load_apply(radio_id: str, plan_id: str, start=1, clear_rest=False, slots_json="[]") -> str:
    """Load the plan into the radio's working copy (never onto the radio itself: Write does that)."""
    return _dumps(_plan_load(radio_id, plan_id, start, clear_rest, slots_json, True))


def plan_from_radio(radio_id: str, name: str, description: str = "", version_of: str = "") -> str:
    """Save the radio's used channels as a new plan, or as the next version of the plan ``version_of``."""
    radio = _radio(radio_id)
    channels = _channels(radio.id)
    if not _used(channels):
        raise UserError("plan_empty", messages.plan_empty(radio.name))
    store = _store()
    name, description = (name or "").strip(), (description or "").strip()
    notes: list[str] = []
    if version_of:
        existing = _plan(store, version_of)
        nameless = drivers.get_driver(radio.model).NAME_LENGTH == 0
        plan = planlib.next_version(existing, channels, name, description, keep_names=nameless)
        if len(plan.channels) < len(existing.channels):
            notes.append(messages.plan_version_fewer(existing.revision, len(existing.channels), len(plan.channels)))
        had = {c.slot for c in existing.channels if c.name}
        lost = sum(1 for c in plan.channels if not c.name and c.slot in had)
        if lost:
            notes.append(messages.plan_version_names_lost(lost))
    elif not name:
        raise UserError("name_required", messages.plan_name_required())
    else:
        taken = {p.id for p in store.list()}
        plan = planlib.from_channels(channels, name, description)
        while plan.id in taken:
            plan.id = secrets.token_hex(4)
    try:
        plan = planlib.loads(planlib.dumps(plan))  # refuse now what a later load would refuse
    except ValueError as e:
        raise UserError("plan_invalid", str(e)) from None
    store.save(plan)
    return _dumps({"plan_id": plan.id, "name": plan.name, "revision": plan.revision, "notes": notes,
                   "banner": " ".join([messages.plan_saved(plan.name, plan.revision), *notes])})


def _slug(name: str) -> str:
    return re.sub(r"[^a-z0-9]+", "-", name.lower()).strip("-") or "plan"


def plan_share(plan_id: str, dest_dir: str = "", sender: str = "") -> str:
    """Write the plan as ``<slug>-v<revision>.walkieplan``; a plan with no author carries the sender. Returns the path."""
    plan = _replace(_plan(_store(), plan_id), featured=False)  # featured is this app's own choice, never a file's
    if not plan.author:
        plan = _replace(plan, author=_sender(sender))
    folder = Path(dest_dir) if dest_dir else paths.EXPORTS
    folder.mkdir(parents=True, exist_ok=True)
    path = folder / f"{_slug(plan.name)}-v{plan.revision}{planlib.EXTENSION}"
    path.write_text(planlib.dumps(plan), encoding="utf-8")
    return str(path)


def _is_project_file(path: Path) -> bool:
    try:
        if path.stat().st_size > planlib.MAX_PLAN_BYTES:
            return False
        doc = json.loads(path.read_text(encoding="utf-8-sig"))
    except (OSError, ValueError, RecursionError):
        return False
    return isinstance(doc, dict) and doc.get("format") == "walkie-programmer-project"


def plan_import(path: str, replace: bool = False) -> str:
    """Add a plan file. A newer version of a plan the app has is staged and asked about first (status "confirm");
    calling again with the staged path and ``replace`` true replaces it."""
    p = Path(path)
    try:
        planlib.load(p)
    except (OSError, ValueError) as e:
        if _is_project_file(p):
            raise UserError("project_not_supported", messages.project_not_supported()) from None
        text = str(e) if isinstance(e, ValueError) else messages.plan_invalid("the file can't be read")
        raise UserError("plan_invalid", text) from None
    store = _store()
    try:
        incoming, existing = store.check_import(p)
    except ValueError as e:  # the file loaded above, so this is the store's "not newer"
        raise UserError("plan_not_newer", str(e)) from None
    out = {"status": "imported", "plan_id": incoming.id, "name": incoming.name, "revision": incoming.revision,
           "banner": "", "question": "", "staged": ""}
    if existing is not None and not replace:
        paths.PENDING.mkdir(parents=True, exist_ok=True)
        staged = paths.PENDING / f"{secrets.token_hex(8)}{planlib.EXTENSION}"
        shutil.copyfile(p, staged)
        return _dumps({**out, "status": "confirm", "staged": str(staged),
                       "question": messages.plan_replace_question(existing.name, existing.revision, incoming.revision,
                                                                  existing.updated, incoming.updated)})
    store.save(incoming)
    if existing is None:
        return _dumps({**out, "banner": messages.plan_imported(incoming.name, incoming.revision)})
    if p.resolve().parent == paths.PENDING.resolve():
        p.unlink(missing_ok=True)
    return _dumps({**out, "status": "replaced", "banner": messages.plan_replaced(incoming.name, incoming.revision)})


def plan_delete(plan_id: str) -> str:
    """Delete a plan the user added; a built-in one it shadowed is listed again. Built-in plans stay."""
    store = _store()
    plan = _plan(store, plan_id)
    try:
        store.delete(plan.id)
    except ValueError:
        raise UserError("plan_builtin", messages.plan_builtin_kept()) from None
    if any(p.id == plan.id and p.builtin for p in store.list()):
        return messages.plan_deleted_builtin_back(plan.name)
    return messages.plan_deleted(plan.name)


def _offer(radio: Radio, channels: list) -> dict | None:
    """The featured plan to offer on the radio's page, or None. Never raises: the page must still open."""
    try:
        plan = _store().featured()
        if plan is None or radio.declined_plan == f"{plan.id}@{plan.revision}":
            return None
        cls = drivers.get_driver(radio.model)
        if not planlib.fit(plan, cls).channels or planlib.matches(channels, plan, cls):
            return None
        declined_id, _, declined_rev = (radio.declined_plan or "").rpartition("@")
        newer_than_declined = declined_id == plan.id and declined_rev.isdigit() and int(declined_rev) < plan.revision
        text = messages.plan_offer_new_version(plan.name, plan.revision) if newer_than_declined else messages.plan_offer(plan.name)
        return {"plan_id": plan.id, "plan_name": plan.name, "revision": plan.revision, "text": text}
    except Exception:  # noqa: BLE001 - a broken plan file or folder only hides the offer
        return None


def plan_offer_decline(radio_id: str, plan_id: str) -> None:
    """"Not now": this radio is not offered this version of the plan again (a newer version is)."""
    radio = _radio(radio_id)
    plan = _plan(_store(), plan_id)
    REGISTRY.set_declined_plan(radio.id, f"{plan.id}@{plan.revision}")


# ---------------------------------------------------------------------------- files and sharing

def open_file(path: str, model_hint: str = AUTO) -> str:
    """Open a .bin (+ sidecar), CHIRP .img or .walkie file.

    A .walkie is imported as a new radio and returns import_package's shape ({"radio_id","name","banner"}).
    A .bin/.img is staged like a read: same shape as read() plus "source": "file:<name>", then given to a
    radio with assign(), which makes it the working copy (state "loaded") without adding a backup.
    Project .json files and CSVs are not accepted here."""
    p = Path(path)
    suffix = p.suffix.lower()
    if suffix == ".walkie":
        return import_package(path)
    if suffix == ".json":
        raise UserError("project_not_supported", messages.project_not_supported())
    try:  # which radio, and does the file fit it; any doubt is a question for the user, not an error text
        cls = _driver_for_file(p, model_hint)
        if suffix == ".img":
            data, meta = chirp_img.read(p)
            image = RadioImage(cls.MODEL, data, {"chirp_metadata": meta} if meta else {})
        else:
            image = RadioImage(cls.MODEL, RadioImage.load(p, cls.MODEL).data)
        cls(None).check_image(image)
    except (OSError, ValueError, KeyError, RadioError):
        raise UserError("file_model_unknown", messages.file_model_unknown()) from None
    image.meta["source_file"] = p.name
    return _dumps({**_stage(image, messages.display_model(cls.MODEL), paths.PENDING), "source": f"file:{p.name}"})


def import_csv(radio_id: str, path: str, preview: bool) -> str:
    radio = _radio(radio_id)
    cls = drivers.get_driver(radio.model)
    channels = _channels(radio.id)
    converted, notes = convert_channels(chirp_csv.load(Path(path)), cls, start_number=first_free_channel(channels))
    if not preview:
        WORKSPACE.update(radio.id, merge(channels, converted, cls.CHANNELS))
        WORKSPACE.set_source(radio.id, f"file:{Path(path).name}")
    return _dumps({"count": len(converted), "first": converted[0].number if converted else None,
                   "notes": notes, "applied": not preview})


def export_csv(radio_id: str, path: str) -> int:
    radio = _radio(radio_id)
    channels = _channels(radio.id)
    chirp_csv.save(Path(path), channels, drivers.get_driver(radio.model).POWER_WATTS)
    return _used(channels)


def save_bin(radio_id: str, path: str) -> int:
    image = _encoded(_radio(radio_id).id)
    Path(path).write_bytes(image.data)
    return len(image.data)


def save_img(radio_id: str, path: str) -> int:
    cls = drivers.get_driver(_radio(radio_id).model)
    if not getattr(cls, "CHIRP_RCLASS", None):
        raise UserError("no_chirp_format", messages.no_chirp_format(cls.MODEL))
    image = _encoded(radio_id)
    chirp_img.write(Path(path), image.data, cls.CHIRP_RCLASS, cls.VENDOR, getattr(cls, "CHIRP_MODEL", cls.MODEL))
    return len(image.data)


def save_project(radio_id: str, path: str) -> int:
    radio = _radio(radio_id)
    project.save(Path(path), [{"model": radio.model, "channels": _channels(radio.id),
                               "image": _encoded(radio.id)}])
    return 1


def _sender(sender: str = "") -> str:
    """The sender name the front end passes (the phone's or PC's name), else this machine's name."""
    return (sender or "").strip() or platform.node() or "this device"


def share_radio(radio_id: str, dest_dir: str = "", sender: str = "") -> str:
    """Write the radio's working copy (or latest backup) as a .walkie file; returns its path."""
    radio = _radio(radio_id)
    return str(share.export_package(radio, _encoded(radio.id), Path(dest_dir) if dest_dir else paths.EXPORTS, _sender(sender)))


def share_backup(radio_id: str, path: str, dest_dir: str = "", sender: str = "") -> str:
    """Write one backup of the radio as a .walkie file; returns its path."""
    radio = _radio(radio_id)
    image = HISTORY.load(_entry(radio.id, path))
    return str(share.export_package(radio, image, Path(dest_dir) if dest_dir else paths.EXPORTS, _sender(sender)))


def import_package(path: str) -> str:
    try:
        radio = share.import_package(Path(path), REGISTRY, HISTORY)
    except ValueError as e:
        raise UserError("package_unreadable", str(e)) from None
    WORKSPACE.set_image(radio.id, HISTORY.load(HISTORY.latest(radio.id)), "backup")
    return _dumps({"radio_id": radio.id, "name": radio.name, "banner": messages.received(radio.name)})


def _known_shas() -> set[str]:
    """Images already in the app: every radio's last read, every backup and every working copy (a file opened into
    a radio is its working copy, not a backup)."""
    known = {r.last_image_sha for r in REGISTRY.list() if r.last_image_sha}
    for r in REGISTRY.list():
        known.update(e.sha for e in HISTORY.entries(r.id))
        try:
            known.add(sha256(WORKSPACE.encoded(r.id).data))
        except Exception:  # noqa: BLE001 - a radio with no or unreadable channels has no working image to match
            pass
    return known


def _found(f: scan.Found) -> dict:
    return {"path": str(f.path), "kind": f.kind, "name": f.name, "model": f.model, "sha": f.sha, "already": f.already}


def find_saved(folders_json) -> str:
    """Saved radios (.walkie and .bin backups) under the given folders; an empty list means the default folders."""
    folders = [Path(f) for f in _loads(folders_json or "[]")] or scan.default_folders()
    return _dumps([_found(f) for f in scan.find_saved(folders, _known_shas())])


def _orphan_dirs() -> list[Path]:
    """Folders under backups/ of radios that were deleted with their backups kept (not unassigned, not a live radio)."""
    if not paths.BACKUPS.is_dir():
        return []
    live = {r.id for r in REGISTRY.list()} | {UNASSIGNED}
    return sorted(d for d in paths.BACKUPS.iterdir() if d.is_dir() and d.name not in live)


def _other(path: str) -> Path:
    """A backup outside any radio's folder: a .bin directly inside backups/, backups/unassigned or a deleted radio's folder."""
    p = Path(path).resolve()
    roots = (paths.BACKUPS.resolve(), (HISTORY.root / UNASSIGNED).resolve(), *(d.resolve() for d in _orphan_dirs()))
    if p.suffix.lower() != ".bin" or p.parent not in roots or not p.is_file():
        raise UserError("backup_missing", messages.backup_missing())
    return p


def _drop_empty_orphan_dir(folder: Path) -> None:
    """A deleted radio's folder goes once its last backup has been adopted or deleted."""
    if folder.resolve() in {d.resolve() for d in _orphan_dirs()} and not any(folder.glob("*.bin")):
        shutil.rmtree(folder, ignore_errors=True)


def other_backups() -> str:
    """Backups that belong to no radio: the old flat ones (with a sidecar), the unassigned reads and the backups
    of radios deleted without them (kind "orphan", named after the radio they came from)."""
    found = [{"path": str(e.path), "name": e.path.stem, "model": model, "time_text": messages.fmt_time(e.time),
              "kind": "unassigned"} for e, model in _unassigned_with_model()]
    for bin_path in sorted(paths.BACKUPS.glob("*.bin")):
        side = _read_side(bin_path)
        if not side.get("model"):
            continue
        when = side.get("read_at") or datetime.fromtimestamp(bin_path.stat().st_mtime).isoformat(timespec="seconds")
        found.append({"path": str(bin_path), "name": side.get("radio_name") or bin_path.stem, "model": side["model"],
                      "time_text": messages.fmt_time(when), "kind": "flat"})
    for folder in _orphan_dirs():
        for e in HISTORY.entries(folder.name):
            side = _read_side(e.path)
            if not side.get("model"):
                continue
            found.append({"path": str(e.path), "name": side.get("radio_name") or messages.deleted_radio(), "model": side["model"],
                          "time_text": messages.fmt_time(e.time), "kind": "orphan"})
    return _dumps(found)


def adopt_other(path: str, radio_id: str) -> str:
    """Give a flat or unassigned backup to a radio, always keeping it; returns {radio_id, banner}."""
    radio = _radio(radio_id)
    other = _other(path)
    model = _read_side(other).get("model")
    if not model:
        raise UserError("backup_missing", messages.backup_missing())
    if model != radio.model:
        raise UserError("wrong_radio_for_file", messages.wrong_radio_for_file(model, radio.name, radio.model))
    entry = HISTORY.adopt(other, radio.id, kind="read", radio_name=radio.name)
    _drop_empty_orphan_dir(other.parent)
    last = REGISTRY.get(radio.id).last_read
    if not last or entry.time > last:  # an older image never moves "last read" backwards; the working copy stays as it is
        REGISTRY.touch(radio.id, entry.time, entry.sha)
    return _dumps({"radio_id": radio.id, "banner": messages.read_banner(messages.fmt_time(entry.time))})


def delete_other(path: str) -> None:
    """Remove a flat, unassigned or deleted radio's backup and its sidecar."""
    other = _other(path)
    other.unlink(missing_ok=True)
    other.with_suffix(".json").unlink(missing_ok=True)
    _drop_empty_orphan_dir(other.parent)


def describe_saved(path: str) -> str:
    """One file as a saved radio (same shape as a find_saved entry), or "null" when it is not one."""
    found = scan.describe_saved(Path(path), _known_shas())
    return _dumps(_found(found)) if found else "null"
