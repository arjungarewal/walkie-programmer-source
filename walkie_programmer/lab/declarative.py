"""A radio driver defined by a JSON spec instead of code.

Spec (all offsets in bytes, inside a channel record unless stated):
{
  "name": "My Radio", "vendor": "Acme", "model": "X1", "baud": 9600,
  "read_trace": "lab_drivers/x1-read.log",      # recorded read session to replay
  "write_trace": "lab_drivers/x1-write.log",    # optional; write session with W blocks
  "image_size": 992,                           # optional; else from the assembled image
  "channels": {
    "count": 16, "base": 16, "stride": 16,
    "rx":  {"offset": 0, "nbytes": 4, "enc": "bcd_le", "unit": 10},
    "tx":  {"offset": 4, "nbytes": 4, "enc": "bcd_le", "unit": 10},   # optional
    "rx_tone": {"offset": 8, "enc": "tone888"},                      # optional
    "tx_tone": {"offset": 10, "enc": "tone888"},                     # optional
    "flags": {"offset": 12, "high_power": 3, "narrow": 2, "skip": 4, "skip_means_scan": false},  # bit numbers, optional
    "name": {"offset": 20, "length": 12, "pad": 255},                # optional
    "empty": 255                                                     # byte value meaning empty record
  },
  "bands": [[400000000, 480000000]]
}
"""
from __future__ import annotations

import json
from pathlib import Path
from typing import Optional, Type

from ..core.channel import Channel, Tone
from ..core.codec import tone888_decode, tone888_encode, toneuv17_decode, toneuv17_encode
from ..core.driver import Progress, RadioDriver, RadioError, RadioImage, no_progress
from . import trace as tr
from .finder import decode_freq, encode_freq
from .replay import assemble_image, replay, substitute_from_image

from ..paths import APP_DIR as ROOT, LAB_DRIVERS as SPEC_DIR  # noqa: E402


def _tone_dec(enc: str, data: bytes) -> Optional[Tone]:
    if enc == "tone888":
        return tone888_decode(data)
    if enc == "uv17":
        return toneuv17_decode(int.from_bytes(data, "little"))
    if enc == "u16be_tenths":
        v = int.from_bytes(data, "big")
        return None if v in (0, 0xFFFF) else Tone.ctcss(v / 10)
    if enc == "bcd_be_tenths":
        h = data.hex()
        return Tone.ctcss(int(h) / 10) if h.isdigit() and h != "0000" else None
    raise ValueError(f"unknown tone encoding {enc}")


def _tone_enc(enc: str, t: Optional[Tone]) -> bytes:
    if enc == "tone888":
        return tone888_encode(t)
    if enc == "uv17":
        return toneuv17_encode(t).to_bytes(2, "little")
    if t is None:
        return b"\x00\x00"
    if enc == "u16be_tenths":
        return int(round(t.value * 10)).to_bytes(2, "big")
    if enc == "bcd_be_tenths":
        return bytes.fromhex(f"{int(round(t.value * 10)):04d}")
    raise ValueError(f"unknown tone encoding {enc}")


class DeclarativeDriver(RadioDriver):
    SPEC: dict = {}
    SPEC_PATH: Optional[Path] = None

    # ------------------------------------------------------------ traces
    @classmethod
    def _session(cls, key: str):
        p = cls.SPEC.get(key)
        if not p:
            return None
        path = Path(p)
        if not path.is_absolute():
            path = (cls.SPEC_PATH.parent if cls.SPEC_PATH else ROOT) / path
        if not path.exists():
            raise RadioError(f"{key} file not found: {path}")
        return tr.exchanges(tr.load(path))

    def identify(self) -> Optional[str]:
        return None  # replay drivers are chosen by hand

    def read(self, progress: Progress = no_progress) -> RadioImage:
        session = self._session("read_trace")
        if not session:
            raise RadioError("this driver has no read_trace to replay")
        res = replay(self.link, session, progress)
        if not res.ok:
            raise RadioError(f"replay stopped: {res.error}")
        image, blocks, how = assemble_image(res.exchanges)
        size = self.SPEC.get("image_size")
        if size and len(image) < size:
            image = image + b"\xff" * (size - len(image))
        return RadioImage(self.MODEL, image, {"assembled": how, "blocks": len(blocks)})

    def write(self, image: RadioImage, progress: Progress = no_progress) -> None:
        session = self._session("write_trace")
        if not session:
            raise RadioError("this driver has no write_trace; record the factory software writing once")
        res = replay(self.link, session, progress, strict=True, substitute=substitute_from_image(image.data))
        if not res.ok:
            raise RadioError(f"write replay stopped: {res.error}")

    # ------------------------------------------------------------ codec
    @classmethod
    def _ch(cls) -> dict:
        return cls.SPEC["channels"]

    def _record(self, image: RadioImage, n: int) -> bytes:
        c = self._ch()
        off = c["base"] + (n - 1) * c["stride"]
        return image.data[off:off + c["stride"]]

    def decode(self, image: RadioImage) -> list[Optional[Channel]]:
        c = self._ch()
        out = []
        for n in range(1, c["count"] + 1):
            rec = self._record(image, n)
            if len(rec) < c["stride"]:
                out.append(None)
                continue
            empty = c.get("empty", 255)
            rxf = c["rx"]
            rxb = rec[rxf["offset"]:rxf["offset"] + rxf["nbytes"]]
            if rxb == bytes([empty]) * rxf["nbytes"] or rxb == b"\x00" * rxf["nbytes"]:
                out.append(None)
                continue
            rx = decode_freq(rxb, rxf["enc"], rxf["unit"])
            if rx is None:
                out.append(None)
                continue
            tx, tx_inhibit = rx, False
            if "tx" in c:
                f = c["tx"]
                txb = rec[f["offset"]:f["offset"] + f["nbytes"]]
                if txb == b"\xff" * f["nbytes"]:
                    tx_inhibit = True
                else:
                    tx = decode_freq(txb, f["enc"], f["unit"]) or rx
            rx_tone = tx_tone = None
            if "rx_tone" in c:
                f = c["rx_tone"]
                rx_tone = _tone_dec(f["enc"], rec[f["offset"]:f["offset"] + 2])
            if "tx_tone" in c:
                f = c["tx_tone"]
                tx_tone = _tone_dec(f["enc"], rec[f["offset"]:f["offset"] + 2])
            power, narrow, skip = "high", False, False
            fl = c.get("flags")
            if fl:
                b = rec[fl["offset"]]
                if "high_power" in fl:
                    power = "high" if b & (1 << fl["high_power"]) else "low"
                if "narrow" in fl:
                    narrow = bool(b & (1 << fl["narrow"]))
                if "skip" in fl:
                    bit = bool(b & (1 << fl["skip"]))
                    skip = (not bit) if fl.get("skip_means_scan") else bit
            name = ""
            nf = c.get("name")
            if nf:
                raw = rec[nf["offset"]:nf["offset"] + nf["length"]]
                name = raw.replace(bytes([nf.get("pad", 255)]), b" ").replace(b"\x00", b" ").decode("latin1").rstrip()
            out.append(Channel(number=n, rx_hz=rx, tx_hz=tx, name=name, rx_tone=rx_tone, tx_tone=tx_tone,
                               power=power, narrow=narrow, skip=skip, tx_inhibit=tx_inhibit,
                               extras={"raw": rec.hex()}))
        return out

    def encode(self, channels: list[Optional[Channel]], image: RadioImage) -> RadioImage:
        c = self._ch()
        data = bytearray(image.data)
        for n in range(1, c["count"] + 1):
            ch = channels[n - 1] if n - 1 < len(channels) else None
            off = c["base"] + (n - 1) * c["stride"]
            if off + c["stride"] > len(data):
                break
            if ch is None:
                data[off:off + c["stride"]] = bytes([c.get("empty", 255)]) * c["stride"]
                continue
            ch.validate(self.BANDS)
            raw = ch.extras.get("raw")
            rec = bytearray(bytes.fromhex(raw)) if raw and len(raw) == c["stride"] * 2 else bytearray(data[off:off + c["stride"]])
            if rec == bytes([c.get("empty", 255)]) * c["stride"]:
                rec = bytearray(c["stride"])  # start from zeros for a brand-new channel
            f = c["rx"]
            span = slice(f["offset"], f["offset"] + f["nbytes"])
            rec[span] = encode_freq(ch.rx_hz, f["enc"], f["unit"], f["nbytes"]) or rec[span]
            if "tx" in c:
                f = c["tx"]
                span = slice(f["offset"], f["offset"] + f["nbytes"])
                if ch.tx_inhibit:
                    rec[span] = b"\xff" * f["nbytes"]
                else:
                    rec[span] = encode_freq(ch.tx_hz, f["enc"], f["unit"], f["nbytes"]) or rec[span]
            for key, tone in (("rx_tone", ch.rx_tone), ("tx_tone", ch.tx_tone)):
                if key in c:
                    f = c[key]
                    rec[f["offset"]:f["offset"] + 2] = _tone_enc(f["enc"], tone)
            fl = c.get("flags")
            if fl:
                b = rec[fl["offset"]]

                def setbit(bit, on):
                    nonlocal b
                    b = (b | (1 << bit)) if on else (b & ~(1 << bit) & 0xFF)

                if "high_power" in fl:
                    setbit(fl["high_power"], ch.power != "low")
                if "narrow" in fl:
                    setbit(fl["narrow"], ch.narrow)
                if "skip" in fl:
                    setbit(fl["skip"], (not ch.skip) if fl.get("skip_means_scan") else ch.skip)
                rec[fl["offset"]] = b
            nf = c.get("name")
            if nf:
                raw_name = ch.name.encode("latin1", "replace")[:nf["length"]]
                rec[nf["offset"]:nf["offset"] + nf["length"]] = raw_name.ljust(nf["length"], bytes([nf.get("pad", 255)]))
            data[off:off + c["stride"]] = bytes(rec)
        return image.with_data(bytes(data))


def make_driver(spec: dict, path: Optional[Path] = None) -> Type[DeclarativeDriver]:
    c = spec["channels"]
    attrs = {
        "SPEC": spec, "SPEC_PATH": path,
        "VENDOR": spec.get("vendor", "Lab"), "MODEL": "Lab: " + spec.get("name", spec.get("model", "radio")),
        "BAUD": int(spec.get("baud", 9600)), "CHANNELS": int(c["count"]),
        "BANDS": [tuple(b) for b in spec.get("bands", [[1, 10 ** 10]])],
        "POWER_LEVELS": ["high", "low"] if c.get("flags", {}).get("high_power") is not None else ["high"],
        "NAME_LENGTH": int(c.get("name", {}).get("length", 0)),
        "IMAGE_SIZE": int(spec.get("image_size", 0)),
    }
    return type("Lab_" + "".join(ch for ch in spec.get("name", "radio") if ch.isalnum()), (DeclarativeDriver,), attrs)


def load_spec(path: Path) -> Type[DeclarativeDriver]:
    path = Path(path)
    return make_driver(json.loads(path.read_text(encoding="utf-8")), path)


def save_spec(path: Path, spec: dict) -> None:
    Path(path).parent.mkdir(parents=True, exist_ok=True)
    Path(path).write_text(json.dumps(spec, indent=2), encoding="utf-8")


def installed_drivers() -> list[Type[DeclarativeDriver]]:
    out = []
    if SPEC_DIR.exists():
        for p in sorted(SPEC_DIR.glob("*.json")):
            try:
                out.append(load_spec(p))
            except Exception:
                continue
    return out
