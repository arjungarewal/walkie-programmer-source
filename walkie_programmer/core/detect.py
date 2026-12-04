"""One ordered search for the radio on a cable, shared by the Android and Windows apps.

Order: the native drivers that detect quickly (their own handshake, at their BAUD), then the quick common families
of the Lab probe table (``Family.quick``: BF-888S/H777, about a second), then the slow native drivers
(``DETECT_SLOW``: the M-13 Pro retries for 16 s), then the other common Baofeng families (``Family.early``: UV-5R,
UV-17 Pro), then CHIRP's detector families, then every other family of the table (lab/probe.families()) in table
order, each at each of its bauds. The first answer wins. Unlike the Lab's Probe (which runs everything and reports
every reply), this stops at the first radio it can name.
"""
from __future__ import annotations

import dataclasses
import re
import time
from dataclasses import dataclass, field
from typing import Callable, Iterable, Optional

from . import messages, registry
from .errors import UserError
from .link import BaseLink, LinkError
from ..lab import probe


def no_progress(text: str) -> None:
    pass


@dataclass
class Found:
    driver: Optional[type]          # a driver class when exactly one model fits, else None
    family: str                     # probe family name, or the native driver's FAMILY, or "chirp-detector"
    description: str                # plain words, e.g. "Baofeng UV-5R (Baofeng UV-5R family)"
    candidates: list[type] = field(default_factory=list)  # CHIRP driver classes when several fit (best guess first)
    model_label: str = ""           # the radio's name on its own: "Baofeng UV-5R" ("" when a handshake names no model)
    family_label: str = ""          # plain words for the family: "Baofeng UV-5R family", "CHIRP detector"


def _chirp_detectors() -> list[type]:
    try:
        from .. import chirp_bridge
        return chirp_bridge.detector_drivers() if chirp_bridge.chirp_available() else []
    except Exception:  # noqa: BLE001 - no CHIRP (or a broken one): search without its detectors
        return []


def _label(driver: type) -> str:
    from .. import chirp_bridge
    rclass = getattr(driver, "RCLASS", None)
    return chirp_bridge.chirp_label(rclass) if rclass is not None else driver.MODEL


def _strip(label: str) -> str:
    from ..chirp_bridge import PREFIX
    return label[len(PREFIX):] if label.startswith(PREFIX) else label


def preferred_first(candidates: list[type], preferred: str, known_models: Iterable[str] = ()) -> list[type]:
    """A model of a radio the user already has first, else the family's preferred model, else the order as given."""
    out = list(candidates)
    labels = [_label(c) for c in out]
    known = [_strip(k) for k in known_models]
    for want in known + ([preferred] if preferred else []):
        if want in labels:
            i = labels.index(want)
            return [out[i]] + out[:i] + out[i + 1:]
    return out


def _counts(fam: probe.Family, r: probe.ProbeResult) -> bool:
    """A real answer, not junk: the follow-up succeeded, or (no follow-up) every step got exactly its byte count
    (or the family's ``accept`` rule) and the replies are not just the frames sent coming back (an echo)."""
    if not r.answered or not r.follow_up_ok:
        return False
    if fam.follow_up:
        return True
    if len(r.exchanges) < len(fam.steps):
        return False
    if all(tx.startswith(rx) for tx, rx in r.exchanges[:len(fam.steps)]):
        return False
    replies = [rx for _, rx in r.exchanges[:len(fam.steps)]]
    if fam.accept:
        return fam.accept(replies)
    return all(len(rx) == n for (_, _, n), rx in zip(fam.steps, replies))


def _check(cancel: Callable[[], bool]) -> None:
    if cancel():
        raise UserError("cancelled", messages.cancelled())


def _identify(link_factory: Callable[[int], BaseLink], d: type, timed: str = ""):
    """Open a link at the driver's baud and ask it to identify; ``timed`` names it in the log with the time it took."""
    link = link_factory(d.BAUD)
    t0 = time.monotonic()
    try:
        drv = d(link)
        return drv, drv.identify()
    finally:
        if timed:
            link.log(f"{timed}: {time.monotonic() - t0:.1f} s")
        link.close()


def _probe_families(link_factory: Callable[[int], BaseLink], fams: Iterable[probe.Family], progress: Callable[[str], None],
                    cancel: Callable[[], bool], known_models: list[str]) -> Optional[Found]:
    for fam in fams:
        _check(cancel)
        progress(messages.looking_for(fam.label or fam.name))
        for baud in fam.bauds:
            _check(cancel)
            link = link_factory(baud)
            try:
                r = probe.run_family(link, fam, baud)
            finally:
                link.close()
            if not r.answered:
                continue   # nothing came back: no radio to let settle before the next try
            time.sleep(0.15)
            if _counts(fam, r):
                return _from_family(fam, known_models, r)
    return None


def _model_token(reply: bytes) -> str:
    """The radio's own name in its model-string reply: the leading run of letters, digits and '-', without the '-',
    upper-cased (b"5RMINI  +L00000" -> "5RMINI"); "" when that is under 3 characters (no name)."""
    m = re.match(rb"[A-Za-z0-9-]*", reply)
    token = m.group(0).decode("latin-1").replace("-", "").upper()
    return token if len(token) >= 3 else ""


def _model_name(model: str) -> str:
    """A CHIRP model name with only its letters and digits, upper-cased: "UV-5R Mini" -> "UV5RMINI"."""
    return re.sub(r"[^A-Z0-9]", "", model.upper())


def _declared_magics(cls: type) -> list[bytes]:
    """The ident magics a CHIRP class declares: ``_idents`` (UV-17 Pro, UV-5R) and ``_magic`` (WP970I), each a list of
    bytes or one bytes value; [] when it declares none."""
    rclass = getattr(cls, "RCLASS", None)
    out: list[bytes] = []
    for name in ("_idents", "_magic"):
        value = getattr(rclass, name, None)
        items = [value] if isinstance(value, (bytes, bytearray)) else (value if isinstance(value, (list, tuple)) else [])
        out += [bytes(m) for m in items if isinstance(m, (bytes, bytearray))]
    return out


def _family_magics(fam: probe.Family) -> set[bytes]:
    """Every magic the family sends: each step's frame, and each frame without a leading 02 (the classic families
    send 02 then PROGRAM, or 02 PROGRAM in one frame, where their drivers declare just PROGRAM)."""
    sent = {tx for tx, _, _ in fam.steps}
    return sent | {tx[1:] for tx in sent if tx[:1] == b"\x02" and len(tx) > 1}


def _by_magic(classes: list[type], magics: set[bytes]) -> list[type]:
    """Drop the classes that declare magics none of which the family sent; a class that declares none is kept. If
    that would drop every class, keep them all (better a long list than no list)."""
    fits = []
    for c in classes:
        declared = _declared_magics(c)
        if not declared or any(m in magics for m in declared):
            fits.append(c)
    return fits or classes


def _rclass_model(cls: type) -> str:
    """The CHIRP class's MODEL ("UV-5R Mini"), "" when the class has no RCLASS or no MODEL."""
    return getattr(getattr(cls, "RCLASS", None), "MODEL", "") or ""


def _named_model(result: Optional[probe.ProbeResult]) -> str:
    """The token of the last ``M`` reply in the handshake (the UV-17 Pro follow-up), "" when there is none."""
    replies = [rx for tx, rx in (result.exchanges if result else []) if tx == b"M"]
    return _model_token(replies[-1]) if replies else ""


def _named_by_ident(fam: probe.Family, classes: list[type], known_models: Iterable[str],
                    result: Optional[probe.ProbeResult]) -> Optional[type]:
    """For a family whose ident names the model (``Family.ident_names``): the first of the user's known models, then
    the family's preferred one, whose CHIRP ``IDENT`` fits the 8-byte ident the radio sent. None: ask as before."""
    if not fam.ident_names or result is None:
        return None
    ident = next((rx for tx, rx in reversed(result.exchanges) if tx == b"\x02" and len(rx) == 8), b"")
    if not ident:
        return None

    def fits(c: type) -> bool:
        idents = getattr(getattr(c, "RCLASS", None), "IDENT", None) or []
        return any(isinstance(i, bytes) and i and i in ident for i in idents)
    for c in preferred_first(classes, fam.preferred, known_models):
        if _label(c) in [_strip(k) for k in known_models] + [fam.preferred] and fits(c):
            return c
    return None


def _from_family(fam: probe.Family, known_models: Iterable[str], result: Optional[probe.ProbeResult] = None) -> Found:
    """The models of the family that answered: narrowed to those that declare its magic, then to the one the radio
    names in its handshake (that one is the driver, no question asked; several: they come first in the list)."""
    classes = probe.chirp_classes_for(fam.chirp_modules)
    if classes and fam.steps:
        classes = _by_magic(classes, _family_magics(fam))
    token = _named_model(result)
    matches = [c for c in classes if _model_name(_rclass_model(c)).endswith(token)] if token else []   # equal, or ends with it
    words = fam.label or fam.name
    if not classes:
        return Found(None, fam.name, f"a radio of the {words}", [], "", words)
    named = _named_by_ident(fam, classes, known_models, result)
    if named is not None:
        model = _label(named)
        return Found(named, fam.name, f"{model} ({words})", [], model, words)
    if len(matches) == 1:
        model = _label(matches[0])
        return Found(matches[0], fam.name, f"{model} ({words})", [], model, words)
    if matches:
        classes = preferred_first(matches, fam.preferred, known_models) + [c for c in classes if c not in matches]
    else:
        classes = preferred_first(classes, fam.preferred, known_models)
    model = _label(classes[0])
    description = f"{model} ({words})"
    if len(classes) == 1:
        return Found(classes[0], fam.name, description, [], model, words)
    return Found(None, fam.name, description, classes, model, words)


# An M-13 Pro that is sent another radio's 16-byte magic at its own baud ignores its own magic, or acknowledges it and
# then answers nothing, for the next 6 to 9 seconds; from 10 seconds on it answers cleanly (measured on a real one).
FOREIGN_MAGIC_SETTLE = 10.0
SETTLE_SLICE = 0.25   # the wait is slept in slices this long, so Cancel lands quickly


def _quiet_until(deadline: float, cancel: Callable[[], bool]) -> None:
    """Send nothing until ``deadline`` (time.monotonic()); raises UserError("cancelled") when asked to stop."""
    remaining = deadline - time.monotonic()
    while remaining > 0:
        _check(cancel)
        time.sleep(min(SETTLE_SLICE, remaining))
        remaining -= SETTLE_SLICE


def _natives(link_factory: Callable[[int], BaseLink], drivers: Iterable[type], progress: Callable[[str], None],
             cancel: Callable[[], bool]) -> Optional[Found]:
    """Ask each native driver to identify the radio; the first that names one wins."""
    for d in drivers:
        name = getattr(d, "FAMILY", "") or d.MODEL
        _check(cancel)
        progress(messages.looking_for(name))
        try:
            drv, desc = _identify(link_factory, d)
        except LinkError:
            raise   # the port itself failed: no point trying anything else on it
        except Exception:  # noqa: BLE001 - a driver tripping over a strange reply is not an answer
            continue
        if desc:
            return Found(getattr(drv, "detected", None) or d, name, desc, [], desc, name)
    return None


def find_radio(link_factory: Callable[[int], BaseLink], progress: Callable[[str], None] = no_progress,
               cancel: Callable[[], bool] = lambda: False, *, include_probe: bool = True,
               include_chirp: bool = True, known_models: Iterable[str] = (),
               bluetooth: bool = False) -> Optional[Found]:
    """Search the cable for a radio; ``link_factory(baud)`` returns an open link (closed here after each try).

    ``include_chirp=False`` skips CHIRP's detector families (natives and the probe only).
    ``known_models`` are the models of radios the user already has; one of them is the best guess when a probe
    family fits several models (before the family's own preferred one). Raises UserError("cancelled") when
    ``cancel()`` turns true between two tries.

    ``bluetooth=True`` tries only the Bluetooth families (lab/probe.bluetooth_families()), each at its first baud, once:
    no native drivers, no CHIRP detectors, no other families (a cable search over Bluetooth took 42 s).
    """
    known_models = list(known_models)
    if bluetooth:
        once = [dataclasses.replace(f, bauds=f.bauds[:1]) for f in probe.bluetooth_families()]
        return _probe_families(link_factory, once, progress, cancel, known_models)
    natives = registry.detecting_drivers()
    slow = [d for d in natives if getattr(d, "DETECT_SLOW", False)]
    fams = probe.families() if include_probe else []
    # a radio that transmits when it is sent a foreign handshake is asked for its own before anything else goes out
    # (at its first baud; its other bauds keep their usual place further down)
    first = [dataclasses.replace(f, bauds=f.bauds[:1]) for f in fams if f.first]
    fams = [dataclasses.replace(f, bauds=f.bauds[1:]) if f.first else f for f in fams]
    fams = [f for f in fams if f.bauds]
    early = [f for f in fams if f.early]
    asked_first_at = time.monotonic()
    found = (_probe_families(link_factory, first, progress, cancel, known_models)
             or _natives(link_factory, [d for d in natives if d not in slow], progress, cancel)
             or _probe_families(link_factory, [f for f in early if f.quick], progress, cancel, known_models))
    if not found and first and slow:
        # the slow natives speak at the first family's baud: a radio of theirs took that magic for a failed handshake
        _quiet_until(asked_first_at + FOREIGN_MAGIC_SETTLE, cancel)
    found = (found or _natives(link_factory, slow, progress, cancel)
             or _probe_families(link_factory, [f for f in early if not f.quick], progress, cancel, known_models))
    if found:
        return found
    for d in (_chirp_detectors() if include_chirp else []):
        _check(cancel)
        progress(messages.looking_for(_strip(d.MODEL)))
        try:
            drv, desc = _identify(link_factory, d, timed=f"CHIRP detector {_strip(d.MODEL)}")
        except Exception:  # noqa: BLE001 - a CHIRP detector that trips over a silent port is not an answer
            continue
        if desc:
            return Found(getattr(drv, "detected", None) or d, "chirp-detector", _strip(desc), [], _strip(desc), "CHIRP detector")
    return _probe_families(link_factory, [f for f in fams if not f.early], progress, cancel, known_models)
