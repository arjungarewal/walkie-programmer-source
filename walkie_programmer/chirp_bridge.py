"""Bridge to CHIRP's driver library: every CHIRP clone-mode radio as a RadioDriver.

CHIRP (GPL, https://github.com/kk7ds/chirp) is installed as an ordinary Python
package. Nothing here is hard-coded per model: the list of radios comes from
CHIRP's own driver directory at runtime, so updating the package adds models.
"""
from __future__ import annotations

import builtins
from functools import lru_cache
from typing import Optional, Type

from .core.channel import Channel, Tone
from .core.driver import Progress, RadioDriver, RadioError, RadioImage, no_progress
from .core import messages
from .core.errors import UserError
from .core.link import LinkError, SerialLink, link_error_behind, untagged

PREFIX = "CHIRP: "


def chirp_available() -> bool:
    try:
        import chirp  # noqa: F401
        return True
    except ImportError:
        return False


@lru_cache(maxsize=None)
def ensure_chirp():
    """Import CHIRP, install the gettext '_' its drivers expect, load all drivers."""
    if not hasattr(builtins, "_"):
        builtins._ = lambda s: s  # CHIRP's GUI normally installs gettext
    from chirp import directory
    import sys
    from .paths import ANDROID
    if getattr(sys, "frozen", False) or ANDROID:
        # CHIRP's own frozen path expects a generated chirp.drivers.__all__;
        # our frozen build keeps CHIRP as plain files in lib/, so glob them.
        # On Android the same tolerant loop is used because CHIRP's
        # directory.import_drivers() has no try/except on the non-frozen path.
        import glob
        import importlib
        import os
        import chirp.drivers as drivers_pkg
        for path in sorted(glob.glob(os.path.join(os.path.dirname(drivers_pkg.__file__), "*.py"))):
            name = os.path.splitext(os.path.basename(path))[0]
            if name == "__init__":
                continue
            try:
                importlib.import_module("chirp.drivers." + name)
            except Exception:  # one broken driver must not hide the rest
                continue
    else:
        directory.import_drivers()
    return directory


def _power_name(level) -> str:
    label = str(level).strip().lower()
    if label in ("mid", "med", "medium"):
        return "medium"
    if label.startswith("high") or label in ("h", "hi"):
        return "high"
    if label.startswith("low") or label == "l":
        return "low"
    return label  # unusual radios: keep CHIRP's label as the power name


def _watts(level) -> float:
    dbm = int(level)
    return round(10 ** ((dbm - 30) / 10), 2)


@lru_cache(maxsize=None)
def chirp_classes() -> list:
    """All CHIRP clone-mode radio classes, sorted by vendor and model."""
    directory = ensure_chirp()
    from chirp import chirp_common
    seen, out = set(), []
    for cls in directory.DRV_TO_RADIO.values():
        if cls in seen or not issubclass(cls, chirp_common.CloneModeRadio):
            continue
        seen.add(cls)
        out.append(cls)
    return sorted(out, key=lambda c: (c.VENDOR.lower(), c.MODEL.lower(), getattr(c, "VARIANT", "")))


def chirp_label(rclass) -> str:
    variant = getattr(rclass, "VARIANT", "")
    return f"{rclass.VENDOR} {rclass.MODEL}" + (f" ({variant})" if variant else "")


def _tell_chirp_about_bluetooth() -> None:
    """Make CHIRP's platform call a Bluetooth link a BLE serial port (the UV-5R Mini picks its block size by it)."""
    from chirp import platform
    plat = platform.get_platform()
    if getattr(plat.is_ble_serial, "_walkie_wrapped", False):
        return
    original = plat.is_ble_serial

    def is_ble_serial(pipe) -> bool:
        if getattr(pipe, "is_ble", False):
            return True
        try:
            return bool(original(pipe))
        except Exception:  # noqa: BLE001 - Windows' original reads the registry
            return False

    is_ble_serial._walkie_wrapped = True
    plat.is_ble_serial = is_ble_serial


def _chirp_calls_it_bluetooth(pipe) -> bool:
    """True when CHIRP's platform, asked the way its drivers ask, calls ``pipe`` a BLE serial port. The app can update
    CHIRP: any doubt (the question fails, or has moved) is a no."""
    try:
        from chirp import platform
        return bool(platform.get_platform().is_ble_serial(pipe))
    except Exception:  # noqa: BLE001
        return False


class ChirpDriver(RadioDriver):
    """Generic adapter; make_driver() specialises it per CHIRP class."""

    RCLASS = None  # set by make_driver
    _features = None

    # ------------------------------------------------------------ setup
    @classmethod
    def features(cls):
        if cls._features is None:
            cls._features = cls.RCLASS(None).get_features()
        return cls._features

    @classmethod
    def experimental_warning(cls) -> Optional[str]:
        from chirp import chirp_common
        if issubclass(cls.RCLASS, chirp_common.ExperimentalRadio):
            try:
                return cls.RCLASS.get_prompts().experimental
            except Exception:
                return "CHIRP marks this driver as experimental."
        return None

    @classmethod
    def instructions(cls) -> dict:
        try:
            p = cls.RCLASS.get_prompts()
            return {"download": p.pre_download, "upload": p.pre_upload}
        except Exception:
            return {}

    def _pipe(self):
        """Hand CHIRP a pyserial-like object configured the way CHIRP's GUI does.

        A SerialLink exposes its pyserial port; AndroidLink (and FakeLink in tests)
        implement the pyserial attributes themselves, so they are configured directly."""
        link = self.link
        pipe = link.ser if isinstance(link, SerialLink) else link
        settings = (("timeout", 0.25), ("write_timeout", 2),
                    ("rtscts", getattr(self.RCLASS, "HARDWARE_FLOW", False)),
                    ("rts", getattr(self.RCLASS, "WANTS_RTS", True)),
                    ("dtr", getattr(self.RCLASS, "WANTS_DTR", True)),
                    ("baudrate", self.RCLASS.BAUD_RATE))
        for attr, value in settings:
            try:
                setattr(pipe, attr, value)
            except Exception:  # noqa: BLE001 - a bare FakeLink has no serial lines to drive
                pass
        try:  # a CHIRP session starts clean: a byte left by an earlier session is not this session's first reply
            pipe.reset_input_buffer()
        except Exception:  # noqa: BLE001 - a bare FakeLink has no input buffer to clear
            pass
        return pipe

    def _radio_from_image(self, image: RadioImage):
        from chirp import memmap
        r = self.RCLASS(None)
        if getattr(self.RCLASS, "NEEDS_COMPAT_SERIAL", False):
            r._mmap = memmap.MemoryMap(image.data)
        else:
            r._mmap = memmap.MemoryMapBytes(bytes(image.data))
        r._metadata = dict(image.meta.get("chirp_metadata", {}))
        r.process_mmap()
        return r

    @staticmethod
    def _status(progress: Progress):
        def fn(status):
            progress(int(status.cur), int(status.max) or 1, str(status.msg))
        return fn

    @staticmethod
    def _wrap(step: str, exc: Exception) -> RadioError:
        return RadioError(f"{step}: {exc}")

    def _cancel_asked(self) -> bool:
        token = getattr(self.link, "cancel", None)
        try:
            return token is not None and bool(token.isCancelled())
        except Exception:  # noqa: BLE001 - a link with no cancel token was not cancelled
            return False

    def _link_failure(self, step: str, exc: BaseException) -> Optional[Exception]:
        """The error to raise when the link itself is behind a failed CHIRP transfer, else None.

        CHIRP drivers catch everything around their port calls and raise their own text ("check your cable"), so the
        link's failure is looked for in the chain behind ``exc``. A Cancel comes back as the link's own
        ``LinkError("cancelled")``, which every caller already takes for a cancel; CHIRP's handshake loops drop the
        failure altogether, so the link's cancel token is asked too. Any other link failure gives
        ``RadioError("<step>: <the link's words>")``, without the link's "USB serial:" or "Bluetooth:" tag."""
        found = link_error_behind(exc)
        if (found is not None and str(found) == "cancelled") or self._cancel_asked():
            return LinkError("cancelled")
        if found is not None:
            return RadioError(f"{step}: {untagged(found)}")
        return None

    def _words(self, exc: BaseException, text: str) -> str:
        """CHIRP's ``text`` for a failure; over Bluetooth its advice to check the connector and cabling is left out."""
        from chirp import errors
        no_contact = getattr(errors, "RadioNoContactLikelyK1", ())
        if getattr(self.link, "is_ble", False) and isinstance(exc, no_contact):
            return "No response from radio"
        return text

    # ------------------------------------------------------------ identity
    def identify(self) -> Optional[str]:
        """Use CHIRP's own detection where the family implements it."""
        from chirp import errors
        try:
            detected = self.RCLASS.detect_from_serial(self._pipe())
        except NotImplementedError:
            return None
        except errors.RadioError:
            return None
        except Exception:
            return None
        if detected is None:
            return None
        self.detected = make_driver(detected)  # registry.detect() picks this up
        return f"{PREFIX}{chirp_label(detected)}"

    # ------------------------------------------------------------ clone
    def read(self, progress: Progress = no_progress) -> RadioImage:
        from chirp import errors
        _tell_chirp_about_bluetooth()
        r = self.RCLASS(self._pipe())
        r.status_fn = self._status(progress)
        try:
            r.sync_in()
        except errors.RadioError as e:
            raise self._link_failure("CHIRP download", e) or self._wrap("CHIRP download", self._words(e, str(e)))
        except (RadioError, LinkError, UserError):
            raise
        except Exception as e:  # noqa: BLE001 - CHIRP drivers also let struct/index errors escape on junk
            failure = self._link_failure("CHIRP download", e)
            if failure is not None:
                raise failure from e
            first = (str(e).strip().splitlines() or [type(e).__name__])[0]
            raise RadioError(f"CHIRP download: {first}") from e
        data = bytes(r.get_mmap().get_packed())
        meta = {"chirp_rclass": self.RCLASS.__name__, "chirp_metadata": dict(r.metadata),
                "chirp_vendor": self.RCLASS.VENDOR, "chirp_model": self.RCLASS.MODEL}
        return RadioImage(self.MODEL, data, meta)

    def write(self, image: RadioImage, progress: Progress = no_progress) -> None:
        ble = bool(getattr(self.link, "is_ble", False))
        unsupported = RadioError("CHIRP upload: " + messages.bluetooth_write_unsupported(self.MODEL))
        if ble and not self.BLE_WRITE:
            raise unsupported
        try:
            _tell_chirp_about_bluetooth()
            r = self._radio_from_image(image)  # inside: an image CHIRP cannot load is refused before anything is sent
            if ble and hasattr(r._memobj.settings, "bluetooth"):
                r._memobj.settings.bluetooth = 1  # the radio stays reachable over Bluetooth after the upload
            r.pipe = self._pipe()
            if ble and not _chirp_calls_it_bluetooth(r.pipe):
                raise unsupported  # CHIRP would send cable-size blocks, which crash the radio: nothing has been sent
            r.status_fn = self._status(progress)
            r.sync_out()
        except Exception as e:  # noqa: BLE001 - CHIRP drivers also let struct/index/link errors escape on junk
            if e is unsupported:
                raise
            failure = self._link_failure("CHIRP upload", e)
            if failure is not None:
                raise failure from e
            first = (str(e).strip().splitlines() or [type(e).__name__])[0]
            raise RadioError(f"CHIRP upload: {self._words(e, first)}") from e

    # ------------------------------------------------------------ codec
    def decode(self, image: RadioImage) -> list[Optional[Channel]]:
        r = self._radio_from_image(image)
        lo, hi = self.features().memory_bounds
        out: list[Optional[Channel]] = []
        for n in range(lo, hi + 1):
            try:
                mem = r.get_memory(n)
            except Exception as e:  # a corrupt slot should not hide the rest
                out.append(Channel(number=n, rx_hz=0, extras={"chirp_error": str(e)}))
                continue
            out.append(None if mem.empty else self._mem_to_channel(mem, n))
        return out

    def _mem_to_channel(self, mem, n: int) -> Channel:
        from chirp import chirp_common
        rx = int(mem.freq)
        tx_inhibit = mem.duplex == "off"
        if mem.duplex == "+":
            tx = rx + int(mem.offset)
        elif mem.duplex == "-":
            tx = rx - int(mem.offset)
        elif mem.duplex == "split":
            tx = int(mem.offset)
        else:
            tx = rx
        (txm, txv, txp), (rxm, rxv, rxp) = chirp_common.split_tone_encode(mem)

        def tone(mode, val, pol):
            if mode == "Tone":
                return Tone.ctcss(float(val))
            if mode == "DTCS":
                return Tone.dcs(int(val), pol == "R")
            return None

        extras = {"chirp_mode": mem.mode, "chirp_skip": mem.skip, "chirp_tstep": mem.tuning_step}
        if mem.comment:
            extras["comment"] = mem.comment
        if mem.extra:
            extras["chirp_extra"] = {s.get_name(): str(s.value) for s in mem.extra}
        return Channel(
            number=n, rx_hz=rx, tx_hz=tx, name=str(mem.name).rstrip(),
            rx_tone=tone(rxm, rxv, rxp), tx_tone=tone(txm, txv, txp),
            power=_power_name(mem.power) if mem.power is not None else self.POWER_LEVELS[0],
            narrow=(mem.mode == "NFM"), skip=(mem.skip == "S"), tx_inhibit=tx_inhibit, extras=extras,
        )

    def _channel_to_mem(self, r, ch: Channel):
        from chirp import chirp_common
        rf = self.features()
        try:
            mem = r.get_memory(ch.number)  # keeps the radio-specific 'extra' settings group
        except Exception:
            mem = chirp_common.Memory(number=ch.number)
        mem.empty = False
        mem.number = ch.number
        mem.freq = int(ch.rx_hz)
        x = ch.extras or {}
        if ch.tx_inhibit and "off" in rf.valid_duplexes:
            mem.duplex, mem.offset = "off", 0
        elif ch.tx_hz == ch.rx_hz:
            mem.duplex, mem.offset = "", 0
        else:
            diff = ch.tx_hz - ch.rx_hz
            is_split = getattr(chirp_common, "is_split", None)
            if (is_split and is_split(rf.valid_bands, ch.rx_hz, ch.tx_hz)) or "split" in rf.valid_duplexes and abs(diff) > 70_000_000:
                mem.duplex, mem.offset = "split", int(ch.tx_hz)
            else:
                mem.duplex, mem.offset = ("+" if diff > 0 else "-"), abs(diff)

        def spec(t: Optional[Tone]):
            if t is None:
                return ("", None, None)
            if t.kind == "ctcss":
                return ("Tone", float(t.value), None)
            return ("DTCS", int(t.value), "R" if t.inverted else "N")

        mem.tmode, mem.cross_mode = "", "Tone->Tone"
        mem.rtone = mem.ctone = 88.5
        mem.dtcs = mem.rx_dtcs = 23
        chirp_common.split_tone_decode(mem, spec(ch.tx_tone), spec(ch.rx_tone))
        if mem.tmode and mem.tmode not in rf.valid_tmodes:
            raise RadioError(f"channel {ch.number}: this radio does not support tone mode {mem.tmode}")

        levels = list(rf.valid_power_levels)
        if levels:
            wanted = {_power_name(p): p for p in levels}
            mem.power = wanted.get(ch.power) or wanted.get("high") or levels[0]
        keep_mode = x.get("chirp_mode")
        if keep_mode in rf.valid_modes and (keep_mode == "NFM") == ch.narrow:
            mem.mode = keep_mode
        elif ch.narrow and "NFM" in rf.valid_modes:
            mem.mode = "NFM"
        elif "FM" in rf.valid_modes:
            mem.mode = "FM"
        else:
            mem.mode = rf.valid_modes[0]
        if x.get("chirp_skip") in rf.valid_skips and (x["chirp_skip"] == "S") == ch.skip:
            mem.skip = x["chirp_skip"]
        else:
            mem.skip = "S" if (ch.skip and "S" in rf.valid_skips) else ""
        if rf.has_name:
            mem.name = ch.name[: rf.valid_name_length]
        if x.get("chirp_tstep") in rf.valid_tuning_steps:
            mem.tuning_step = x["chirp_tstep"]
        if rf.has_comment:
            mem.comment = x.get("comment", "")
        for s in (mem.extra or []):
            want = (x.get("chirp_extra") or {}).get(s.get_name())
            if want is None:
                continue
            try:
                v = s.value
                cur = str(v)
                if cur == want:
                    continue
                if want in ("True", "False"):
                    v.set_value(want == "True")
                else:
                    try:
                        v.set_value(int(want))
                    except (ValueError, TypeError):
                        v.set_value(want)
            except Exception:
                pass  # setting not representable on this radio; leave the radio's default
        return mem

    def encode(self, channels: list[Optional[Channel]], image: RadioImage) -> RadioImage:
        r = self._radio_from_image(image)
        original = self.decode(image)
        lo, hi = self.features().memory_bounds
        from chirp import chirp_common
        for i, n in enumerate(range(lo, hi + 1)):
            ch = channels[i] if i < len(channels) else None
            if ch == original[i]:
                continue  # untouched channels keep their exact bytes
            if ch is None:
                try:
                    r.set_memory(chirp_common.Memory(number=n, empty=True))
                except Exception as e:
                    raise RadioError(f"channel {n}: cannot clear: {e}")
                continue
            ch.validate(self.BANDS)
            mem = self._channel_to_mem(r, ch)
            problems = [p for p in (r.validate_memory(mem) or []) if isinstance(p, chirp_common.ValidationError)]
            if problems:
                raise RadioError(f"channel {n}: " + "; ".join(str(p) for p in problems))
            try:
                r.set_memory(mem)
            except Exception as e:
                raise RadioError(f"channel {n}: {e}")
        return image.with_data(bytes(r.get_mmap().get_packed()))


@lru_cache(maxsize=None)
def make_driver(rclass) -> Type[ChirpDriver]:
    rf = rclass(None).get_features()
    lo, hi = rf.memory_bounds
    levels = list(rf.valid_power_levels) or []
    names = [_power_name(p) for p in levels] or ["high"]
    attrs = {
        "RCLASS": rclass,
        "VENDOR": rclass.VENDOR,
        "MODEL": PREFIX + chirp_label(rclass),
        "BAUD": getattr(rclass, "BAUD_RATE", 9600),
        "CHANNELS": hi - lo + 1,
        "BANDS": [tuple(b) for b in rf.valid_bands] or [(1, 10 ** 10)],
        "POWER_LEVELS": names,
        "POWER_WATTS": {_power_name(p): _watts(p) for p in levels},
        "NAME_LENGTH": rf.valid_name_length if rf.has_name else 0,
        "IMAGE_SIZE": 0,
        "SUPPORTS_DIGITAL": False,
        "BLE_WRITE": hasattr(rclass, "BLE_UP_BLOCK_SIZE"),
        "SETTLE_SECONDS": 3.0,  # a radio that just ended a session answers junk for a while; CHIRP's upload re-identifies
        "CHIRP_RCLASS": rclass.__name__,
        "CHIRP_MODEL": rclass.MODEL,
        "_features": rf,
        "__doc__": f"CHIRP driver {rclass.__module__}.{rclass.__name__}",
    }
    return type(f"Chirp_{rclass.__name__}", (ChirpDriver,), attrs)


def all_chirp_drivers() -> list[Type[ChirpDriver]]:
    return [make_driver(c) for c in chirp_classes()]


def detector_drivers() -> list[Type[ChirpDriver]]:
    """One driver per CHIRP family that implements serial detection."""
    ensure_chirp()
    from chirp import chirp_common
    base = chirp_common.DetectableInterface.detect_from_serial.__func__
    seen_modules, out = set(), []
    for c in chirp_classes():
        if c.detect_from_serial.__func__ is base or c.__module__ in seen_modules:
            continue
        seen_modules.add(c.__module__)
        out.append(make_driver(c))
    return out


def find_by_label(label: str) -> Optional[Type[ChirpDriver]]:
    key = label.strip().lower()
    if key.startswith(PREFIX.lower()):
        key = key[len(PREFIX):]
    for c in chirp_classes():
        if chirp_label(c).lower() == key or c.__name__.lower() == key:
            return make_driver(c)
    return None


def version_info() -> dict:
    """What is installed: version string and, when installed from git, the commit."""
    import importlib.metadata as md
    import json
    info = {"installed": chirp_available()}
    if not info["installed"]:
        return info
    import chirp
    info["version"] = getattr(chirp, "CHIRP_VERSION", "?")
    import os
    marker = os.path.join(os.path.dirname(chirp.__file__), "INSTALLED_COMMIT")
    if os.path.exists(marker):  # frozen build: lib/chirp written by the updater
        with open(marker, encoding="utf-8") as f:
            info["commit"] = f.read().strip()
        info["url"] = "lib/chirp"
    try:
        dist = md.distribution("chirp")
        info["dist_version"] = dist.version
        direct = dist.read_text("direct_url.json")
        if direct:
            d = json.loads(direct)
            info.setdefault("url", d.get("url"))
            info.setdefault("commit", (d.get("vcs_info") or {}).get("commit_id"))
    except md.PackageNotFoundError:
        pass
    try:
        info["radios"] = len(chirp_classes())
    except Exception:
        pass
    return info
