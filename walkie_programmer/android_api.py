"""The flat JSON API the Android (Kotlin) app calls. The only module Kotlin talks to.

Arguments are strings, numbers, bools or Java objects (the Kotlin SerialDevice, Progress and CancelToken);
results are JSON strings (or plain ints/strings/None where noted). Everything here delegates to the
existing core, drivers, formats and lab modules, so the rules the Windows app follows (ui/app.py,
ui/lab_window.py) are the rules the Android app follows:

* every read saves a backup before anything else;
* a write is read-backup, encode, write, re-read, verify;
* every serial frame is logged to logs/serial-<op>-<model>-<timestamp>.log.

Python owns the workspace (open tabs, images, channels); Kotlin renders snapshot() and calls back here
for every change. See docs/superpowers/specs/2026-11-23-android-design.md §4.2.
"""
from __future__ import annotations

import itertools
import json
import platform
import shutil
from dataclasses import dataclass, field
from datetime import datetime
from pathlib import Path
from typing import Callable, Optional, Type

from . import paths
from .android_link import AndroidLink
from .core.channel import Channel, Tone, mhz
from .core.driver import RadioDriver, RadioError, RadioImage, no_progress
from .core.link import LinkError
from .core.transfer import bulk_edit as _bulk_edit, convert_channels, first_free_channel, merge, move_channels as _move
from .formats import chirp_csv, chirp_img, project

AUTO = "Auto-detect"


def _dumps(obj) -> str:
    return json.dumps(obj, ensure_ascii=False)


def _loads(text):
    return json.loads(text) if isinstance(text, str) else text


# ---------------------------------------------------------------------------- start-up

def init(app_dir: str) -> str:
    """Create the data folders and load the driver registry. Returns version info JSON."""
    paths.ensure_dirs()
    traces_dir().mkdir(parents=True, exist_ok=True)
    from .core import registry
    info = {
        "python": platform.python_version(),
        "app_dir": str(paths.APP_DIR),
        "requested_dir": app_dir,
        "native": [d.MODEL for d in registry.DRIVERS],
        "radios": len(registry.all_drivers()),
        "chirp": _chirp_summary(),
    }
    return _dumps(info)


def traces_dir() -> Path:
    return paths.APP_DIR / "traces"


def _chirp_summary() -> dict:
    try:
        from . import chirp_bridge
        v = chirp_bridge.version_info()
        return {"installed": v.get("installed", False), "commit": v.get("commit"), "radios": v.get("radios")}
    except Exception as e:  # noqa: BLE001 - the app must start even if CHIRP is broken
        return {"installed": False, "error": str(e)}


def list_models() -> str:
    """Pickers: {"auto": ..., "native": [...], "lab": [...], "vendors": {vendor: [model, ...]}}."""
    from .core import registry
    vendors = {v: [d.MODEL for d in registry.drivers_for_vendor(v)] for v in registry.vendors()}
    return _dumps({
        "auto": AUTO,
        "native": [d.MODEL for d in registry.DRIVERS],
        "lab": [d.MODEL for d in registry.lab_drivers()],
        "vendors": vendors,
    })


# ---------------------------------------------------------------------------- workspace

@dataclass
class Tab:
    id: int
    driver_cls: Type[RadioDriver]
    image: Optional[RadioImage]
    channels: list[Optional[Channel]]
    dirty: bool = False
    source: str = ""
    extras: dict = field(default_factory=dict)

    @property
    def model(self) -> str:
        return self.driver_cls.MODEL

    def title(self) -> str:
        return f"{self.model.split(' (')[0]}{' *' if self.dirty else ''}"

    def used(self) -> int:
        return sum(1 for c in self.channels if c is not None)

    def last_used(self) -> int:
        used = [i for i, c in enumerate(self.channels) if c is not None]
        return used[-1] if used else 0


_TABS: dict[int, Tab] = {}
_IDS = itertools.count(1)


def _tab(tab_id) -> Tab:
    try:
        return _TABS[int(tab_id)]
    except (KeyError, ValueError, TypeError):
        raise ValueError(f"no open radio with id {tab_id}")


def _driver(model: str) -> Type[RadioDriver]:
    from .core import registry
    if not model or model == AUTO:
        raise ValueError("choose a radio model first")
    return registry.get_driver(model)


def _new_tab(cls: Type[RadioDriver], image: Optional[RadioImage], channels=None, source: str = "", dirty: bool = False) -> Tab:
    if channels is None:
        channels = cls(None).decode(image) if image else [None] * cls.CHANNELS
    channels = list(channels) + [None] * (cls.CHANNELS - len(channels))
    tab = Tab(next(_IDS), cls, image, channels[:cls.CHANNELS], dirty, source)
    _TABS[tab.id] = tab
    return tab


def close_tab(tab_id) -> None:
    _TABS.pop(int(tab_id), None)


def _row(ch: Optional[Channel], number: int) -> dict:
    """One grid row, the same columns as ui/app.py row_values plus the raw channel dict."""
    if ch is None:
        return {"number": number, "empty": True, "name": "", "rx": "", "tx": "", "rx_tone": "", "tx_tone": "",
                "power": "", "bw": "", "skip": "", "notes": "", "channel": None}
    notes = []
    if ch.extras.get("digital"):
        notes.append(f"GMSK digital, key {ch.extras.get('key')}")
    if ch.tx_inhibit:
        notes.append("TX inhibited")
    if ch.extras.get("comment"):
        notes.append(ch.extras["comment"])
    return {"number": ch.number, "empty": False, "name": ch.name, "rx": mhz(ch.rx_hz), "tx": mhz(ch.tx_hz),
            "rx_tone": ch.rx_tone.label() if ch.rx_tone else "", "tx_tone": ch.tx_tone.label() if ch.tx_tone else "",
            "power": ch.power, "bw": "NFM" if ch.narrow else "FM", "skip": "S" if ch.skip else "",
            "notes": "; ".join(notes), "channel": ch.to_dict()}


def _tab_json(tab: Tab) -> dict:
    rows = []
    last = tab.last_used()
    for i, ch in enumerate(tab.channels):
        if ch is None and len(tab.channels) > 64 and i >= last + 32:
            break  # 1000-channel radios: used rows plus a tail of 32 empties, like Windows
        rows.append(_row(ch, i + 1))
    cls = tab.driver_cls
    return {
        "id": tab.id, "title": tab.title(), "model": tab.model, "vendor": cls.VENDOR, "dirty": tab.dirty,
        "source": tab.source, "has_image": tab.image is not None, "channel_count": cls.CHANNELS,
        "name_length": cls.NAME_LENGTH, "power_levels": list(cls.POWER_LEVELS), "bands": [list(b) for b in cls.BANDS],
        "supports_digital": cls.SUPPORTS_DIGITAL, "supports_img": bool(getattr(cls, "CHIRP_RCLASS", None)),
        "used": tab.used(), "rows": rows,
    }


def snapshot() -> str:
    return _dumps({"tabs": [_tab_json(t) for t in _TABS.values()]})


def tab_row(tab_id, number: int) -> str:
    tab = _tab(tab_id)
    return _dumps(_row(tab.channels[int(number) - 1], int(number)))


# ---------------------------------------------------------------------------- serial plumbing

def _progress(p) -> Callable[[int, int, str], None]:
    """Accept a Kotlin Progress (method report(cur, total, msg)), a Python callable, or None."""
    if p is None:
        return no_progress
    if hasattr(p, "report"):
        return lambda cur, total, msg: p.report(int(cur), int(total), str(msg))
    return lambda cur, total, msg: p(int(cur), int(total), str(msg))


def _cancelled(cancel) -> bool:
    return bool(cancel is not None and cancel.isCancelled())


def _link(device, baud: int, tag: Optional[str] = None, timeout: float = 0.8, cancel=None) -> AndroidLink:
    link = AndroidLink(device, baud, timeout=timeout)
    if tag:
        link.start_log(paths.LOGS, tag)
    link.cancel = cancel
    return link


def _short(model: str) -> str:
    return model.split()[0].replace(":", "")


def _detect(device, progress, cancel) -> Optional[tuple[Type[RadioDriver], str]]:
    from .core import registry
    candidates = registry.detecting_drivers()
    b = registry._bridge()
    if b:
        candidates += b.detector_drivers()
    report = _progress(progress)
    for i, d in enumerate(candidates, 1):
        if _cancelled(cancel):
            raise LinkError("cancelled")
        report(i, len(candidates), f"Detecting: {d.MODEL}")
        link = _link(device, d.BAUD, f"detect-{_short(d.MODEL)}", timeout=0.6, cancel=cancel)
        try:
            drv = d(link)
            desc = drv.identify()
        finally:
            link.close()
        if desc:
            return getattr(drv, "detected", None) or d, desc
    return None


def detect(device, progress=None, cancel=None) -> str:
    hit = _detect(device, progress, cancel)
    if not hit:
        return "null"
    cls, desc = hit
    return _dumps({"model": cls.MODEL, "description": desc})


def read_radio(device, model: str, progress=None, cancel=None) -> str:
    """Detect (if Auto), read, save a backup (always, before anything else), open a tab."""
    report = _progress(progress)
    if not model or model == AUTO:
        hit = _detect(device, progress, cancel)
        if not hit:
            raise RadioError("no known radio answered; is it on, volume up and the plug pushed in fully?")
        cls = hit[0]
    else:
        cls = _driver(model)
    link = _link(device, cls.BAUD, f"read-{_short(cls.MODEL)}", cancel=cancel)
    try:
        img = cls(link).read(report)
    finally:
        link.close()
    path = img.save(paths.BACKUPS)
    tab = _new_tab(cls, img, source=str(path))
    return _dumps({"tab_id": tab.id, "model": cls.MODEL, "backup": str(path), "used": tab.used()})


def _differs(a: Optional[Channel], b: Optional[Channel]) -> bool:
    if (a is None) != (b is None):
        return True
    return bool(a and b and (a.rx_hz, a.tx_hz, a.rx_tone, a.tx_tone) != (b.rx_hz, b.tx_hz, b.rx_tone, b.tx_tone))


def write_radio(device, tab_id, progress=None, cancel=None) -> str:
    """Read-backup, encode, write, re-read, verify. Cancel is honoured only before the write phase."""
    tab = _tab(tab_id)
    if tab.image is None:
        raise ValueError("this radio has no image; read the radio first so its settings are known, then copy channels into it")
    cls = tab.driver_cls
    report = _progress(progress)
    link = _link(device, cls.BAUD, f"write-{_short(cls.MODEL)}", cancel=cancel)
    try:
        drv = cls(link)
        before = drv.read(report)
        backup = before.save(paths.BACKUPS, f"{_short(cls.MODEL)}_before-write_{before.read_at:%Y%m%d-%H%M%S}")
        new_img = drv.encode(tab.channels, tab.image)
        new_img.meta = dict(before.meta)
        if _cancelled(cancel):
            raise LinkError("cancelled before writing; the radio is unchanged")
        link.cancel = None  # from here on the radio is being written: finish and verify, never stop half way
        link.log("write phase begins; cancel ignored until the verify read completes")
        drv.write(new_img, report)
        after = drv.read(report)
    finally:
        link.close()
    verified = drv.decode(after)
    mismatch = [i + 1 for i, (a, b) in enumerate(zip(verified, tab.channels)) if _differs(a, b)]
    tab.image, tab.dirty, tab.source = after, False, "radio"
    return _dumps({"backup": str(backup), "mismatch": mismatch, "ok": not mismatch})


# ---------------------------------------------------------------------------- editing

def _tone(value) -> Optional[Tone]:
    if value is None:
        return None
    if isinstance(value, dict):
        return Tone.from_dict(value)
    return Tone.parse(str(value))


def edit_channel(tab_id, number: int, channel_json: str) -> str:
    """Replace one channel from editor fields; raises ValueError on bad input (message for the user)."""
    tab = _tab(tab_id)
    n = int(number)
    d = _loads(channel_json)
    cls = tab.driver_cls
    orig = tab.channels[n - 1]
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
    tab.channels[n - 1] = ch
    tab.dirty = True
    return _dumps(_row(ch, n))


def clear_channels(tab_id, numbers_json) -> int:
    tab = _tab(tab_id)
    nums = [int(n) for n in _loads(numbers_json)]
    for n in nums:
        if 1 <= n <= len(tab.channels):
            tab.channels[n - 1] = None
    tab.dirty = True
    return len(nums)


def bulk_edit(tab_id, numbers_json, fields_json) -> str:
    """fields: skip/power/narrow/tx_inhibit/rx_tone/tx_tone/name_prefix; a missing key keeps the channel's own."""
    tab = _tab(tab_id)
    nums = [int(n) for n in _loads(numbers_json)] or [i + 1 for i, c in enumerate(tab.channels) if c is not None]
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
                kw[key] = Tone.parse(txt)  # 'none' -> None
    if f.get("name_prefix") and tab.driver_cls.NAME_LENGTH:
        kw["name_prefix"] = str(f["name_prefix"]).strip()[: tab.driver_cls.NAME_LENGTH - 2]
    if not kw:
        return _dumps(0)
    tab.channels = _bulk_edit(tab.channels, nums, **{k: v for k, v in kw.items()}) if kw else tab.channels
    tab.dirty = True
    return _dumps(len([n for n in nums if 1 <= n <= len(tab.channels) and tab.channels[n - 1] is not None]))


def move_channels(tab_id, numbers_json, start: int, preview: bool) -> str:
    tab = _tab(tab_id)
    nums = [int(n) for n in _loads(numbers_json)]
    chans, notes = _move(tab.channels, nums, int(start), tab.driver_cls.CHANNELS)
    if not preview:
        tab.channels, tab.dirty = chans, True
    return _dumps({"notes": notes, "applied": not preview})


def first_free(tab_id) -> int:
    return first_free_channel(_tab(tab_id).channels)


def default_prefix(tab_id) -> str:
    return _tab(tab_id).model.split()[0].replace("BF-", "") + "-"


def copy_channels(src_tab, dst_tab, numbers_json, start: int, prefix: str, preview: bool) -> str:
    src, dst = _tab(src_tab), _tab(dst_tab)
    nums = [int(n) for n in _loads(numbers_json or "[]")]
    source = [src.channels[n - 1] for n in nums] if nums else src.channels
    conv, notes = convert_channels(source, dst.driver_cls, int(start or 1), prefix or "")
    overwrites = [c.number for c in conv if dst.channels[c.number - 1] is not None]
    if not preview:
        dst.channels = merge(dst.channels, conv, dst.driver_cls.CHANNELS)
        dst.dirty = True
    return _dumps({"count": len(conv), "first": conv[0].number if conv else None, "last": conv[-1].number if conv else None,
                   "overwrites": overwrites, "notes": notes, "applied": not preview})


# ---------------------------------------------------------------------------- files

def _driver_for_file(p: Path, model_hint: str) -> Type[RadioDriver]:
    """Same rules as ui/app.py App._driver_for_file: chosen model, else sidecar / CHIRP metadata / size."""
    from .core import registry
    if model_hint and model_hint != AUTO:
        return registry.get_driver(model_hint)
    if p.suffix.lower() == ".img":
        meta = chirp_img.read(p)[1]
        for d in registry.DRIVERS:
            if meta.get("rclass") and meta["rclass"] == getattr(d, "CHIRP_RCLASS", None):
                return d
        if meta.get("rclass"):
            b = registry._bridge()
            found = b.find_by_label(meta.get("vendor", "") + " " + meta.get("model", "")) if b else None
            if found:
                return found
    else:
        side = RadioImage.load(p)
        for d in registry.all_drivers():
            if side.model == d.MODEL:
                return d
        try:
            return registry.get_driver(side.model)   # e.g. a generic GMSK variant named at detection
        except KeyError:
            pass
    size = p.stat().st_size
    # one driver per family: the BF-888SD variants share the image size, a bare .bin opens under the family name
    matches = [d for d in registry.detecting_drivers() if d.IMAGE_SIZE in (size, size - 153)]
    if len(matches) == 1:
        return matches[0]
    raise ValueError("cannot tell which radio this file belongs to; choose the model in the Radio box and open it again")


def open_file(path: str, model_hint: str = AUTO) -> str:
    """Open .bin (+sidecar), CHIRP .img or project .json. Returns JSON list of new tab ids."""
    p = Path(path)
    if p.suffix.lower() == ".json":
        ids = []
        for r in project.load(p):
            cls = _driver(r["model"])
            ids.append(_new_tab(cls, r["image"], r["channels"], source=str(p)).id)
        return _dumps(ids)
    cls = _driver_for_file(p, model_hint)
    if p.suffix.lower() == ".img":
        data, meta = chirp_img.read(p)
        img = RadioImage(cls.MODEL, data, {"chirp_metadata": meta} if meta else {})
    else:
        img = RadioImage(cls.MODEL, RadioImage.load(p, cls.MODEL).data)
    cls(None).check_image(img)
    return _dumps([_new_tab(cls, img, source=str(p)).id])


def save_project(path: str) -> int:
    project.save(Path(path), [{"model": t.model, "channels": t.channels, "image": t.image} for t in _TABS.values()])
    return len(_TABS)


def _encoded(tab: Tab) -> RadioImage:
    if tab.image is None:
        raise ValueError("no image in this radio; read the radio first")
    return tab.driver_cls(None).encode(tab.channels, tab.image)


def save_bin(tab_id, path: str) -> int:
    img = _encoded(_tab(tab_id))
    Path(path).write_bytes(img.data)
    return len(img.data)


def save_img(tab_id, path: str) -> int:
    tab = _tab(tab_id)
    cls = tab.driver_cls
    if not getattr(cls, "CHIRP_RCLASS", None):
        raise ValueError(f"{cls.MODEL} has no CHIRP driver, so there is no CHIRP .img format for it; save a .bin instead")
    img = _encoded(tab)
    chirp_img.write(Path(path), img.data, cls.CHIRP_RCLASS, cls.VENDOR, getattr(cls, "CHIRP_MODEL", cls.MODEL))
    return len(img.data)


def import_csv(tab_id, path: str, preview: bool) -> str:
    tab = _tab(tab_id)
    chans = chirp_csv.load(Path(path))
    conv, notes = convert_channels(chans, tab.driver_cls, start_number=first_free_channel(tab.channels))
    if not preview:
        tab.channels = merge(tab.channels, conv, tab.driver_cls.CHANNELS)
        tab.dirty = True
    return _dumps({"count": len(conv), "first": conv[0].number if conv else None, "notes": notes, "applied": not preview})


def export_csv(tab_id, path: str) -> int:
    tab = _tab(tab_id)
    chirp_csv.save(Path(path), tab.channels, tab.driver_cls.POWER_WATTS)
    return tab.used()


def workspace_save(path: str) -> int:
    """Autosave for process death: the project file plus per-tab dirty/source state beside it."""
    p = Path(path)
    project.save(p, [{"model": t.model, "channels": t.channels, "image": t.image} for t in _TABS.values()])
    p.with_suffix(".state.json").write_text(_dumps([{"dirty": t.dirty, "source": t.source} for t in _TABS.values()]), encoding="utf-8")
    return len(_TABS)


def workspace_restore(path: str) -> int:
    p = Path(path)
    if not p.exists():
        return 0
    states = []
    sp = p.with_suffix(".state.json")
    if sp.exists():
        states = json.loads(sp.read_text(encoding="utf-8"))
    n = 0
    for i, r in enumerate(project.load(p)):
        st = states[i] if i < len(states) else {}
        _new_tab(_driver(r["model"]), r["image"], r["channels"], source=st.get("source", str(p)), dirty=bool(st.get("dirty", False)))
        n += 1
    return n


# ---------------------------------------------------------------------------- driver notices

def experimental_warning(model: str) -> Optional[str]:
    cls = _driver(model)
    warn = getattr(cls, "experimental_warning", None)
    text = warn() if warn else None
    return text.strip() if text else None


def instructions(model: str, action: str) -> str:
    cls = _driver(model)
    fn = getattr(cls, "instructions", None)
    text = (fn() if fn else {}).get(action) or ""
    return text.strip()


# ---------------------------------------------------------------------------- CHIRP library

def chirp_info() -> str:
    from . import chirp_bridge, chirp_update
    info = chirp_bridge.version_info()
    info["state"] = chirp_update.load_state()
    return _dumps(info)


def chirp_check() -> str:
    from . import chirp_update
    return _dumps(chirp_update.check())


def chirp_install_zip(zip_path: str, sha: str) -> str:
    """Swap lib/chirp from a downloaded GitHub source zip (keeps lib/chirp.prev). The self-check runs separately."""
    from . import chirp_update
    log: list[str] = []
    chirp_update.install_from_zip(Path(zip_path), sha, log=log.append)
    return _dumps({"ok": True, "log": log})


def chirp_self_check() -> str:
    """Run in the :chirpcheck process (fresh interpreter): load every driver, decode the fixture image."""
    from . import chirp_update
    return _dumps({"problems": chirp_update.self_check_inline()})


def chirp_commit_update(sha: str, problems_json) -> str:
    """Record a verified update, or roll back when the self-check reported problems."""
    from . import chirp_update
    problems = _loads(problems_json) or []
    log: list[str] = []
    result = chirp_update.finish_update(sha, problems, log=log.append)
    result["log"] = log
    return _dumps(result)


def chirp_rollback() -> str:
    from . import chirp_update
    log: list[str] = []
    prev = chirp_update.rollback(log=log.append)
    return _dumps({"rolled_back_to": prev, "log": log})


# ---------------------------------------------------------------------------- Radio Lab

def _load_image(path: str) -> bytes:
    p = Path(path)
    data = p.read_bytes()
    if p.suffix.lower() == ".img":
        data = chirp_img.read(p)[0]
    return data


def lab_probe(device, progress=None, cancel=None) -> str:
    """Every known handshake at every baud, then CHIRP's own detectors; read-only."""
    from .lab import probe
    report = _progress(progress)
    logfile = open(paths.LOGS / f"serial-probe-{datetime.now():%Y%m%d-%H%M%S}.log", "a", encoding="utf-8")

    def factory(baud):
        link = AndroidLink(device, baud, timeout=0.4)
        link.attach_log(logfile)
        link.cancel = cancel
        return link

    try:
        results = probe.probe("usb", progress=report, link_factory=factory, include_chirp_detectors=False)
        from .core import registry
        b = registry._bridge()
        dets = b.detector_drivers() if b else []
        for j, d in enumerate(dets, 1):
            if _cancelled(cancel):
                break
            report(j, len(dets), f"CHIRP detector {d.MODEL}")
            link = factory(d.BAUD)
            try:
                desc = d(link).identify()
            except Exception:  # noqa: BLE001 - a detector that throws is just "no answer"
                desc = None
            finally:
                link.close()
            if desc:
                results.append(probe.ProbeResult(f"CHIRP detector ({d.MODEL})", d.BAUD, [], True, desc, []))
    finally:
        logfile.close()
    results.sort(key=lambda r: not r.answered)
    return _dumps({
        "report": probe.report(results),
        "answered": sum(1 for r in results if r.answered),
        "total": len(results),
        "silent": [r.summary() for r in results if not r.answered],
    })


def lab_listen(device, progress=None, cancel=None, seconds=8, bauds="") -> str:
    """Say nothing and record what the radio sends at each baud while the user powers it on; read-only.

    ``bauds`` is a comma-separated list ("9600" or "9600,115200") to listen at those rates only, for ``seconds``
    each; empty means every rate in ``listen.BAUDS``. A radio that takes several seconds to power off and on needs
    one rate and a long window, not eight short ones."""
    from .lab import listen
    rates = [int(b) for b in str(bauds).split(",") if b.strip()] or None
    logfile = open(paths.LOGS / f"serial-listen-{datetime.now():%Y%m%d-%H%M%S}.log", "a", encoding="utf-8")

    def factory(baud):
        link = AndroidLink(device, baud, timeout=0.3)
        link.attach_log(logfile)
        link.cancel = cancel
        return link

    try:
        results = listen.listen(factory, bauds=rates, seconds=float(seconds), progress=_progress(progress),
                                cancel=lambda: _cancelled(cancel))
    finally:
        logfile.close()
    return _dumps({
        "report": listen.report(results),
        "heard": sum(h.total for h in results),
        "errors": sum(1 for h in results if h.failed),
        "listened": sum(1 for h in results if not h.note),
        "bauds": [{"baud": h.baud, "bytes": h.total, "first_at": h.first_at} for h in results],
    })


def lab_import_trace(path: str) -> str:
    """Copy a trace (ours or CHIRP's format) into traces/ and summarise it."""
    from .lab import replay, trace
    src = Path(path)
    frames = trace.load(src)
    if not frames:
        raise ValueError("no serial frames recognised in this file (expected our log format or CHIRP's serialtrace)")
    dst = traces_dir() / src.name
    traces_dir().mkdir(parents=True, exist_ok=True)
    if src.resolve() != dst.resolve():
        shutil.copyfile(src, dst)
    session = trace.exchanges(frames)
    img, blocks, how = replay.assemble_image(session)
    parts = replay.split_sessions(session)
    return _dumps({"path": str(dst), "frames": len(frames), "exchanges": len(session), "blocks": len(blocks),
                   "how": how, "has_write": bool(parts["write"]), "read_exchanges": len(parts["read"]),
                   "write_blocks": len(replay.write_blocks(parts["write"]))})


def lab_assemble(trace_path: str) -> str:
    from .lab import replay, trace
    session = trace.exchanges(trace.load(Path(trace_path)))
    img, blocks, how = replay.assemble_image(session)
    out = paths.EXPORTS / (Path(trace_path).stem + "-assembled.bin")
    paths.EXPORTS.mkdir(parents=True, exist_ok=True)
    out.write_bytes(img)
    return _dumps({"bin_path": str(out), "how": how, "blocks": len(blocks), "size": len(img)})


def lab_replay_read(device, trace_path: str, baud: int, progress=None, cancel=None) -> str:
    from .lab import replay, trace
    session = trace.exchanges(trace.load(Path(trace_path)))
    session = replay.split_sessions(session)["read"] or session
    link = _link(device, int(baud or 9600), "lab-replay", cancel=cancel)
    try:
        res = replay.replay(link, session, _progress(progress))
    finally:
        link.close()
    if not res.ok:
        raise RadioError(f"replay stopped: {res.error}")
    img, blocks, how = replay.assemble_image(res.exchanges)
    out = paths.BACKUPS / f"lab-replay-{Path(trace_path).stem}.bin"
    out.write_bytes(img)
    return _dumps({"bin_path": str(out), "how": how, "mismatches": len(res.mismatches), "blocks": len(blocks)})


def lab_replay_write(device, trace_path: str, image_path: str, baud: int, progress=None, cancel=None) -> str:
    from .lab import replay, trace
    session = trace.exchanges(trace.load(Path(trace_path)))
    wsession = replay.split_sessions(session)["write"]
    if not wsession:
        raise ValueError("this trace has no write session (no 'W addr len data' frames)")
    image = _load_image(image_path)
    link = _link(device, int(baud or 9600), "lab-restore", cancel=cancel)
    try:
        res = replay.replay(link, wsession, _progress(progress), strict=True, substitute=replay.substitute_from_image(image))
    finally:
        link.close()
    return _dumps({"ok": res.ok, "error": res.error, "blocks": len(replay.write_blocks(wsession)), "mismatches": len(res.mismatches)})


def lab_write_blocks(trace_path: str) -> int:
    from .lab import replay, trace
    session = trace.exchanges(trace.load(Path(trace_path)))
    return len(replay.write_blocks(replay.split_sessions(session)["write"]))


def lab_find(image_path: str, known_json, tone: str = "") -> str:
    """Known channels [[n, MHz], ...] -> frequency hits, candidate layouts, tone hits, suggested spec fields."""
    from .lab import finder
    img = _load_image(image_path)
    known = [(int(n), int(round(float(m) * 1e6))) for n, m in _loads(known_json or "[]")]
    hits = {str(n): [h.label() for h in finder.find_freq(img, hz)[:8]] for n, hz in known}
    layouts = finder.infer_layout(img, known) if len(known) >= 2 else []
    spec = {}
    tone_hits = []
    if layouts:
        lay = layouts[0]
        spec = {"base": lay.base, "stride": lay.stride, "rx_enc": lay.enc, "rx_unit": lay.unit, "rx_nbytes": lay.nbytes,
                "rx_offset": 0, "tx_offset": lay.nbytes}
        t = Tone.parse(tone) if tone and tone.strip() else None
        if t:
            th = finder.find_tone(img, t, within=(lay.base, lay.base + lay.stride))
            tone_hits = [{"record_offset": h.offset - lay.base, "enc": h.enc} for h in th]
            if th:
                spec["rx_tone_offset"] = th[0].offset - lay.base
                spec["tone_enc"] = th[0].enc
                if len(th) > 1:
                    spec["tx_tone_offset"] = th[1].offset - lay.base
    return _dumps({
        "size": len(img), "hits": hits,
        "layouts": [{"label": lay.label(), "base": lay.base, "stride": lay.stride, "enc": lay.enc, "unit": lay.unit,
                     "nbytes": lay.nbytes, "matched": lay.matched, "plausible": lay.plausible} for lay in layouts[:4]],
        "tone_hits": tone_hits, "spec": spec,
    })


def lab_diff(a_path: str, b_path: str, layout_json=None) -> str:
    from .lab import finder
    a, b = _load_image(a_path), _load_image(b_path)
    lay = None
    d = _loads(layout_json) if layout_json else None
    if d:
        lay = finder.Layout(int(d["base"]), int(d["stride"]), d.get("enc", "bcd_le"), int(d.get("unit", 10)), int(d.get("nbytes", 4)), 0)
    ranges = []
    for r in finder.diff(a, b)[:80]:
        item = {"label": r.label(), "start": r.start, "end": r.end}
        if lay:
            rel = finder.channel_field_offset(lay, r.start)
            ch = (r.start - lay.base) // lay.stride + 1
            if rel is not None and 1 <= ch <= 2000:
                item.update({"channel": ch, "record_offset": rel})
        ranges.append(item)
    bits = [{"offset": off, "bits": [i for i in range(8) if mask & (1 << i)], "before": x, "after": y}
            for off, mask, x, y in finder.changed_bits(a, b)[:20]]
    return _dumps({"ranges": ranges, "bits": bits, "size_a": len(a), "size_b": len(b)})


def lab_preview_spec(spec_json, image_path: str) -> str:
    from .lab import declarative
    D = declarative.make_driver(_loads(spec_json))
    chans = D(None).decode(RadioImage("lab", _load_image(image_path)))
    rows = [_row(c, i + 1) for i, c in enumerate(chans) if c]
    return _dumps({"count": len(rows), "rows": rows, "model": D.MODEL})


def lab_save_spec(spec_json) -> str:
    """Save to lab_drivers/<name>.json with the traces copied beside it; the radio appears as 'Lab: <name>'."""
    from .lab import declarative
    spec = dict(_loads(spec_json))
    if not spec.get("name"):
        raise ValueError("give the driver a name")
    if not spec.get("read_trace"):
        raise ValueError("a read trace is required (Lab > Traces)")
    specs = paths.LAB_DRIVERS
    specs.mkdir(parents=True, exist_ok=True)
    path = specs / ("".join(c for c in spec["name"] if c.isalnum() or c in "-_") + ".json")
    for key in ("read_trace", "write_trace"):
        if spec.get(key):
            src = Path(spec[key])
            if src.exists() and src.parent.resolve() != specs.resolve():
                dst = specs / src.name
                dst.write_bytes(src.read_bytes())
                spec[key] = dst.name
    declarative.save_spec(path, spec)
    D = declarative.load_spec(path)
    return _dumps({"path": str(path), "model": D.MODEL})


def lab_delete_spec(model: str) -> bool:
    from .core import registry
    for d in registry.lab_drivers():
        if d.MODEL == model and getattr(d, "SPEC_PATH", None):
            Path(d.SPEC_PATH).unlink(missing_ok=True)
            return True
    return False


# ---------------------------------------------------------------------------- data folders (Files screen)

def list_files(kind: str) -> str:
    """kind: backups | logs | exports | lab_drivers | traces -> [{name, path, size, modified}]"""
    folder = {"backups": paths.BACKUPS, "logs": paths.LOGS, "exports": paths.EXPORTS,
              "lab_drivers": paths.LAB_DRIVERS, "traces": traces_dir()}[kind]
    out = []
    if folder.exists():
        for p in sorted(folder.iterdir(), key=lambda q: q.stat().st_mtime, reverse=True):
            if p.is_file():
                st = p.stat()
                out.append({"name": p.name, "path": str(p), "size": st.st_size,
                            "modified": datetime.fromtimestamp(st.st_mtime).isoformat(timespec="seconds")})
    return _dumps(out)


def delete_file(path: str) -> bool:
    p = Path(path)
    if not any(str(p.resolve()).startswith(str(d.resolve())) for d in (paths.BACKUPS, paths.LOGS, paths.EXPORTS, paths.LAB_DRIVERS, traces_dir())):
        raise ValueError("refusing to delete a file outside the app's data folders")
    p.unlink(missing_ok=True)
    side = p.with_suffix(".json") if p.suffix == ".bin" else None
    if side and side.exists():
        side.unlink()
    return True
