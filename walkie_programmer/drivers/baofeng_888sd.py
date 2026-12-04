"""Baofeng BF-888SD (GMSK "digital" 16-channel UHF) driver.

Protocol verified on real hardware in this project (see
docs/superpowers/specs/2026-11-23-walkie-programmer-design.md). The radio is
password-locked: before the classic clone-mode handshake it requires a dealer
password, which is the dealer code Base64-encoded and zero-padded to 16 bytes.
Documented by https://github.com/byf3332/Baofeng-GMSK-Walkie-Research.
"""
from __future__ import annotations

import base64
import re
import time
from typing import Optional, Type

from ..core.channel import Channel
from ..core import messages
from ..core.codec import bcd_le_decode, bcd_le_encode, tone888_decode, tone888_encode
from ..core.driver import Progress, RadioDriver, RadioError, RadioImage, no_progress
from ..core.link import hexs

ACK = b"\x06"
REJECT = b"\x04"
EXIT = b"E"

PROBE = b"\x02prOGRAM"
PASSWORD_ENTRY = b"\x02ucbfpwd"
AUTH_HANDSHAKE = b"\x10\xc5\xea\x35"
CLONE_ENTRY = b"\x02\x80\x82OGRAM"
CLONE_IDENT = b"P3107\xf7\x00\x00"
CLONE_PROBE = b"R\x01\x30\x08"
CLONE_PROBE_REPLY = b"W\x01\x30\x08" + b"\xff" * 8
WRITE_TRANSITION_REPLY = b"F"

BLOCK = 8
IMAGE_SIZE = 0x3E0
CHANNEL_BASE = 0x0010
CHANNEL_SIZE = 16

# Dealer codes known from the factory CPS tables. Baofeng's own default first.
DEALER_CODES = ["CN59500", "POFUNG", "CN59501", "CN59502", "CN59503", "CN59504",
                "CN02801", "CN02501", "CN53601", "CN93101", "CN53201", "CN53901"]


def password_for(dealer_code: str) -> bytes:
    """'' -> 16 x 00; otherwise base64(code)[:16] right-padded with 00."""
    if not dealer_code:
        return b"\x00" * 16
    return base64.b64encode(dealer_code.encode("ascii"))[:16].ljust(16, b"\x00")


def read_addresses() -> list[int]:
    out, a = [], 0x0000
    while a < IMAGE_SIZE:
        out.append(a)
        if a == 0x0108:
            a = 0x02B0
        elif a == 0x02B8:
            a = 0x0330
        elif a == 0x0338:
            a = 0x0380
        else:
            a += BLOCK
    return out


READ_ADDRESSES = read_addresses()
WRITE_ADDRESSES = [a for a in READ_ADDRESSES if a not in (0x0330, 0x0338)]

FLAG_HOP = 0x80
FLAG_SKIP = 0x10
FLAG_HIGH = 0x08
FLAG_NARROW = 0x04
FLAG_DIGITAL = 0x02
FLAG_BCL_OFF = 0x01


class Baofeng888SD(RadioDriver):
    VENDOR = "Baofeng"
    MODEL = "BF-888SD"
    BAUD = 9600
    CHANNELS = 16
    BANDS = [(400_000_000, 480_000_000)]
    POWER_LEVELS = ["high", "low"]
    POWER_WATTS = {"high": 2.0, "low": 0.5}
    NAME_LENGTH = 0
    IMAGE_SIZE = IMAGE_SIZE
    SUPPORTS_DIGITAL = True
    # The probe reply is (region, serial id, fw_hi, fw_lo). The serial id is the only byte that varies between
    # models of this family (the protocol carries no model name), so each variant class lists the ids seen on it.
    # One model can have more than one id (hardware revisions), hence a set. See variant_for().
    FAMILY = "Baofeng GMSK"
    SERIAL_IDS = frozenset({0x01})   # the reference BF-888SD (firmware 0x0218)
    KNOWN = True                     # False on the generic class made for an id nobody has named yet
    DETECTS = True                   # only the base class probes; variants are named from its reply

    # ------------------------------------------------------------ protocol
    def _probe(self, step: str = "probe") -> bytes:
        for attempt in range(3):
            # Bytes left over from an earlier session or line noise must not be read as the reply.
            self.link.reset_input()
            reply = self.link.xfer(PROBE, 4)
            if len(reply) == 4:
                return reply
            self.link.write(EXIT)
            time.sleep(0.6)
        raise RadioError(f"{step}: radio did not answer the identification probe "
                         "(is it on, volume up, plug fully seated?)")

    def identify(self) -> Optional[str]:
        handshake = False
        try:
            reply = self._probe()
            if reply == PROBE[:len(reply)]:
                return None   # the probe itself coming straight back (a loop-back): no radio answered
            # Cheap first filter: the known units answer 00 01 02 18 and 00 00 02 05, so a region or firmware-high
            # byte above 0x0f is line noise. The handshake confirmation below is the real check.
            if reply[0] > 0x0F or reply[2] > 0x0F:
                return None
            # Four bytes alone prove nothing (a radio of another family once sent four stray bytes back). Go on with
            # the first steps of the real session: a unit of this family acknowledges the password entry and the
            # password handshake. No dealer password is sent, so nothing is unlocked or changed.
            handshake = True
            self.expect(PASSWORD_ENTRY, ACK, "password entry")
            self.expect(AUTH_HANDSHAKE, ACK, "password handshake")
        except RadioError:
            return None
        finally:
            self.exit()
            if handshake:
                time.sleep(0.8)   # let the radio leave the password step before the next session probes it
        cls = variant_for(reply[1])   # the serial id names the variant
        self.detected = cls   # registry.detect() / android_api._detect() open the tab under the variant's name
        return cls.describe(reply)

    @classmethod
    def describe(cls, reply: bytes) -> str:
        unit = f"region {reply[0]}, firmware 0x{reply[2]:02x}{reply[3]:02x}, serial id 0x{reply[1]:02x}"
        if cls.KNOWN:
            return f"{cls.MODEL} ({cls.FAMILY} family, {unit})"
        return f"{cls.MODEL}: unknown model of the BF-888SD family, {unit}"

    def _check_variant(self, ident: bytes) -> None:
        """A read or write under one variant's name must be talking to that variant (CHIRP refuses too)."""
        if ident[1] in self.SERIAL_IDS:
            return
        other = variant_for(ident[1])
        raise RadioError(f"this radio identifies as {other.MODEL} (serial id 0x{ident[1]:02x}), not {self.MODEL}. "
                         f"Pick {other.MODEL} under RADIO, or use Auto-detect.")

    def exit(self) -> None:
        try:
            self.link.write(EXIT)
        except Exception:
            pass

    def _unlock(self, preferred: Optional[str] = None) -> str:
        """Try dealer passwords until the radio ACKs. Returns the dealer code used."""
        codes = list(DEALER_CODES) + [""]
        if preferred is not None:
            codes = [preferred] + [c for c in codes if c != preferred]
        last = b""
        for code in codes:
            self.expect(PASSWORD_ENTRY, ACK, "password entry")
            self.expect(AUTH_HANDSHAKE, ACK, "password handshake")
            last = self.link.xfer(password_for(code), 1)
            if last == ACK:
                return code
            # rejected: leave, settle, re-probe and try the next one
            self.link.write(EXIT)
            time.sleep(0.8)
            self._probe("re-probe after rejected password")
        raise RadioError(f"radio rejected every known dealer password (last reply {hexs(last)}). "
                         "Use the Baofeng CPS dealer code for this unit.")

    def _session(self, preferred: Optional[str]) -> dict:
        """Probe + unlock + re-probe + clone-read handshake. Returns meta."""
        ident = self._probe()
        self._check_variant(ident)
        dealer = self._unlock(preferred)
        ident = self._probe("post-password probe")
        self.expect(CLONE_ENTRY, ACK, "clone entry")
        self.expect(b"\x02", CLONE_IDENT, "clone identification")
        self.expect(ACK, ACK, "clone identification ack")
        self.expect(CLONE_PROBE, CLONE_PROBE_REPLY, "clone probe")
        self.expect(ACK, ACK, "clone probe ack")
        return {"fw_region": ident[0], "serial_id": ident[1],
                "fw_version": f"0x{ident[2]:02x}{ident[3]:02x}", "dealer": dealer}

    # -------------------------------------------------------------- clone
    def read(self, progress: Progress = no_progress) -> RadioImage:
        try:
            meta = self._session(None)
            data = bytearray(b"\xff" * IMAGE_SIZE)
            total = len(READ_ADDRESSES)
            for i, addr in enumerate(READ_ADDRESSES, 1):
                reply = self.exact(b"R" + addr.to_bytes(2, "big") + bytes([BLOCK]), 4 + BLOCK,
                                   f"read block 0x{addr:04x}")
                data[addr:addr + BLOCK] = reply[4:]  # header is not validated, like the CPS
                self.expect(ACK, ACK, f"ack block 0x{addr:04x}")
                progress(i, total, messages.reading_block(i, total))
        finally:
            self.exit()
        return RadioImage(self.MODEL, bytes(data), meta)

    def write(self, image: RadioImage, progress: Progress = no_progress) -> None:
        self.check_image(image)
        try:
            self._session(image.meta.get("dealer"))
            self.expect(EXIT, WRITE_TRANSITION_REPLY, "write transition")
            self.expect(CLONE_ENTRY, ACK, "clone write entry")
            self.expect(b"\x02", CLONE_IDENT, "write identification")
            self.expect(ACK, ACK, "write identification ack")
            total = len(WRITE_ADDRESSES)
            for i, addr in enumerate(WRITE_ADDRESSES, 1):
                frame = b"W" + addr.to_bytes(2, "big") + bytes([BLOCK]) + image.data[addr:addr + BLOCK]
                self.expect(frame, ACK, f"write block 0x{addr:04x}")
                progress(i, total, messages.writing_block(i, total))
        finally:
            self.exit()  # final 'E', radio does not reply

    # -------------------------------------------------------------- codec
    def decode(self, image: RadioImage) -> list[Optional[Channel]]:
        self.check_image(image)
        out: list[Optional[Channel]] = []
        for n in range(self.CHANNELS):
            raw = image.data[CHANNEL_BASE + n * CHANNEL_SIZE: CHANNEL_BASE + (n + 1) * CHANNEL_SIZE]
            out.append(self._decode_one(n + 1, raw))
        return out

    @staticmethod
    def _decode_one(number: int, raw: bytes) -> Optional[Channel]:
        rx = bcd_le_decode(raw[0:4])
        if raw == b"\xff" * CHANNEL_SIZE or rx is None:
            return None
        tx = bcd_le_decode(raw[4:8])
        flags, key = raw[12], raw[13] & 0x1F
        digital = bool(flags & FLAG_DIGITAL)
        return Channel(
            number=number, rx_hz=rx * 10, tx_hz=(tx * 10) if tx is not None else rx * 10,
            rx_tone=None if digital else tone888_decode(raw[8:10]),
            tx_tone=None if digital else tone888_decode(raw[10:12]),
            power="high" if flags & FLAG_HIGH else "low",
            narrow=bool(flags & FLAG_NARROW), skip=bool(flags & FLAG_SKIP),
            tx_inhibit=raw[4:8] == b"\xff" * 4,
            extras={"digital": digital, "key": key if digital else 0,
                    "hop": bool(flags & FLAG_HOP), "bcl": not (flags & FLAG_BCL_OFF),
                    "reserved": raw[14:16].hex()},
        )

    @staticmethod
    def _encode_one(ch: Optional[Channel]) -> bytes:
        if ch is None:
            return b"\xff" * CHANNEL_SIZE
        x = ch.extras or {}
        digital = bool(x.get("digital", False))
        flags = 0
        flags |= FLAG_HOP if (x.get("hop") and not digital) else 0
        flags |= FLAG_SKIP if ch.skip else 0
        flags |= FLAG_HIGH if ch.power != "low" else 0
        flags |= FLAG_NARROW if ch.narrow else 0
        flags |= FLAG_DIGITAL if digital else 0
        flags |= 0 if x.get("bcl", False) else FLAG_BCL_OFF
        key = int(x.get("key", 0)) & 0x1F if digital else 0
        rx = bcd_le_encode(ch.rx_hz // 10, 4)
        tx = b"\xff" * 4 if ch.tx_inhibit else bcd_le_encode(ch.tx_hz // 10, 4)
        if digital:
            tones = b"\xff\xff\xff\xff"
        else:
            tones = tone888_encode(ch.rx_tone) + tone888_encode(ch.tx_tone)
        reserved = bytes.fromhex(x.get("reserved", "0000")) if len(x.get("reserved", "")) == 4 else b"\x00\x00"
        return rx + tx + tones + bytes([flags, key]) + reserved

    def encode(self, channels: list[Optional[Channel]], image: RadioImage) -> RadioImage:
        self.check_image(image)
        data = bytearray(image.data)
        for n in range(self.CHANNELS):
            ch = channels[n] if n < len(channels) else None
            if ch is not None:
                ch.validate(self.BANDS)
            data[CHANNEL_BASE + n * CHANNEL_SIZE: CHANNEL_BASE + (n + 1) * CHANNEL_SIZE] = self._encode_one(ch)
        return image.with_data(bytes(data))


# ------------------------------------------------------------------ variants
# Serial ids: 0x04/0x05/0x0a from CHIRP's baofeng_digital.py; 0x00 seen on a BF-V12D with firmware 0x0205
# (hardware session 6, 2026-11-24). Variants share the protocol and the 0x3E0 layout; only the name differs.

class BaofengW31D(Baofeng888SD):
    MODEL = "W31D"
    SERIAL_IDS = frozenset({0x04})
    DETECTS = False


class BaofengBFT20D(Baofeng888SD):
    MODEL = "BF-T20D"
    SERIAL_IDS = frozenset({0x05})
    DETECTS = False


class BaofengBFV12D(Baofeng888SD):
    MODEL = "BF-V12D"
    SERIAL_IDS = frozenset({0x00, 0x0a})
    DETECTS = False


KNOWN_VARIANTS: list[Type[Baofeng888SD]] = [Baofeng888SD, BaofengW31D, BaofengBFT20D, BaofengBFV12D]
GENERIC_NAME = "Baofeng GMSK-0x{:02x}"   # no " (": tab titles and file stems are cut there
_GENERIC: dict[int, Type[Baofeng888SD]] = {}


def variant_for(serial_id: int) -> Type[Baofeng888SD]:
    """The driver class for a probe reply's serial id. Unknown ids get a generic, cached class named after the
    family and the id, so a never-seen radio is still read under a name that is not another model's."""
    for cls in KNOWN_VARIANTS:
        if serial_id in cls.SERIAL_IDS:
            return cls
    if serial_id not in _GENERIC:
        _GENERIC[serial_id] = type(f"BaofengGmsk{serial_id:02X}", (Baofeng888SD,), {
            "MODEL": GENERIC_NAME.format(serial_id), "SERIAL_IDS": frozenset({serial_id}),
            "KNOWN": False, "DETECTS": False, "label": classmethod(lambda c: c.MODEL),
        })
    return _GENERIC[serial_id]


def variant_from_name(model: str) -> Optional[Type[Baofeng888SD]]:
    """Resolve a generic variant name ("Baofeng GMSK-0x07") back to its class; None for anything else."""
    m = re.fullmatch(r"(?:baofeng )?baofeng gmsk-0x([0-9a-f]{1,2})", model.strip().lower())
    return variant_for(int(m.group(1), 16)) if m else None


def is_variant(cls) -> bool:
    """True for every class of this family, the generic ones included (they are not in registry.DRIVERS)."""
    return isinstance(cls, type) and issubclass(cls, Baofeng888SD)
