"""Known drivers and port auto-detection.

Native drivers (written and verified in this project) come first. When CHIRP's
library is installed, every CHIRP clone-mode radio is available too through
walkie_programmer.chirp_bridge; they are labelled "CHIRP: <vendor> <model>".
"""
from __future__ import annotations

from pathlib import Path
from typing import Optional, Type

from .driver import RadioDriver
from .link import SerialLink
from ..drivers import baofeng_888sd
from ..drivers.baofeng_888sd import Baofeng888SD, BaofengBFT20D, BaofengBFV12D, BaofengW31D
from ..drivers.baofeng_uv17pro import BaofengM13Pro

# native, verified on hardware (the W31D/BF-T20D ids come from CHIRP; the BF-V12D was read in session 6)
DRIVERS: list[Type[RadioDriver]] = [Baofeng888SD, BaofengBFV12D, BaofengBFT20D, BaofengW31D, BaofengM13Pro]


def is_native(cls: Type[RadioDriver]) -> bool:
    """A driver of this project (listed, or a generic GMSK variant made from a detection)."""
    return cls in DRIVERS or baofeng_888sd.is_variant(cls)


def detecting_drivers() -> list[Type[RadioDriver]]:
    """Native drivers that probe a port. Variants of one family are named from the family's reply instead."""
    return [d for d in DRIVERS if getattr(d, "DETECTS", True)]


def _bridge():
    try:
        from .. import chirp_bridge
    except ImportError:
        return None
    return chirp_bridge if chirp_bridge.chirp_available() else None


def chirp_installed() -> bool:
    return _bridge() is not None


def lab_drivers() -> list[Type[RadioDriver]]:
    """Drivers defined by JSON specs in lab_drivers/ (made with Radio Lab)."""
    try:
        from ..lab.declarative import installed_drivers
        return installed_drivers()
    except Exception:
        return []


def all_drivers() -> list[Type[RadioDriver]]:
    b = _bridge()
    return list(DRIVERS) + lab_drivers() + (b.all_chirp_drivers() if b else [])


def vendors() -> list[str]:
    b = _bridge()
    return sorted({d.VENDOR for d in (b.all_chirp_drivers() if b else [])})


def drivers_for_vendor(vendor: str) -> list[Type[RadioDriver]]:
    b = _bridge()
    return [d for d in (b.all_chirp_drivers() if b else []) if d.VENDOR == vendor]


def get_driver(model: str) -> Type[RadioDriver]:
    key = model.strip().lower()
    for d in DRIVERS:
        if key in (d.MODEL.lower(), d.label().lower()):
            return d
    for d in DRIVERS:
        if key and key in d.MODEL.lower():
            return d
    for d in lab_drivers():
        if key in (d.MODEL.lower(), d.MODEL.lower().replace("lab: ", "")):
            return d
    generic = baofeng_888sd.variant_from_name(model)   # "Baofeng GMSK (id 0xNN)" from an earlier detection
    if generic:
        return generic
    b = _bridge()
    if b:
        found = b.find_by_label(model)
        if found:
            return found
    raise KeyError(f"unknown model {model!r}; native: {', '.join(d.MODEL for d in DRIVERS)}; "
                   "CHIRP radios are named 'CHIRP: <vendor> <model>' (see the models command)")


def list_ports() -> list[tuple[str, str]]:
    from serial.tools import list_ports as lp
    return [(p.device, p.description) for p in lp.comports()]


USB_SERIAL_VIDS = {0x1A86: "CH340", 0x10C4: "CP210x", 0x0403: "FTDI", 0x067B: "PL2303"}


def list_cables(ports=None) -> list[tuple[str, str]]:
    """USB-serial cables only, as (device, label) e.g. ("COM6", "COM6 (CH340)"). Bluetooth and other ports are left out."""
    if ports is None:
        from serial.tools import list_ports as lp
        ports = lp.comports()
    return [(p.device, f"{p.device} ({USB_SERIAL_VIDS[p.vid]})") for p in ports if p.vid in USB_SERIAL_VIDS]


def detect(port: str, log_dir: Optional[Path] = None,
           include_chirp: bool = True) -> Optional[tuple[Type[RadioDriver], str]]:
    """Search the port with core.detect.find_radio (native drivers, CHIRP detectors, then the probe families).

    Returns (driver class, description) or None. ``include_chirp=False`` searches natives only (no CHIRP
    detectors, no probe). When several CHIRP models answer alike and none can be named, the CLI has no picker, so
    the first candidate (the best guess) is returned with the description. Raises LinkError if the port is unusable.
    """
    from . import detect as core_detect

    def open_link(baud: int) -> SerialLink:
        link = SerialLink(port, baud, timeout=0.6)
        if log_dir:
            link.start_log(log_dir, "detect")
        return link

    found = core_detect.find_radio(open_link, include_probe=include_chirp, include_chirp=include_chirp)
    if found is None:
        return None
    if found.driver is not None:
        return found.driver, found.description
    if found.candidates:
        return found.candidates[0], found.description
    return None
