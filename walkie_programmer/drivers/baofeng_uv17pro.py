"""Baofeng M-13 Pro driver (UV-17Pro family; CHIRP calls this radio "5RM" /
"UV-5RM Plus").

Protocol taken from CHIRP's baofeng_uv17Pro driver and confirmed against the
serial trace of a successful CHIRP download from this exact radio. 115200 baud,
64-byte blocks, payload XOR-obfuscated with the 4-byte symbol "CO 7".
"""
from __future__ import annotations

import time
from typing import Optional

from ..core.channel import Channel
from ..core import messages
from ..core.codec import bcd_le_decode, bcd_le_encode, toneuv17_decode, toneuv17_encode
from ..core.driver import Progress, RadioDriver, RadioError, RadioImage, no_progress

ACK = b"\x06"
IDENT_MAGIC = b"PROGRAMBFNORMALU"
# (frame, expected reply length) sent after the magic is acknowledged
POST_IDENT = [
    (b"\x46", 16),
    (b"\x4d", 15),
    (b"\x53\x45\x4e\x44\x21\x05\x0d\x01\x01\x01\x04\x11\x08\x05\x0d\x0d\x01\x11\x0f\x09\x12\x09\x10\x04\x00", 1),
]
BLOCK = 0x40
# (radio start address, size) — the image is the concatenation of these ranges
RANGES = [(0x0000, 0x8040), (0x9000, 0x0040), (0xA000, 0x02C0), (0xD000, 0x0040)]
MMAP_SIZE = sum(size for _, size in RANGES)  # 0x8380
CRYPT_SYMBOL = b"CO 7"  # CHIRP tblEncrySymbol[1]
CHANNEL_SIZE = 32
NAME_OFFSET = 20
NAME_LENGTH = 12


def crypt(data: bytes) -> bytes:
    """CHIRP's _crypt for symbol index 1. It is its own inverse."""
    out = bytearray()
    for i, b in enumerate(data):
        s = CRYPT_SYMBOL[i % 4]
        if s != 0x20 and b not in (0x00, 0xFF, s, s ^ 0xFF):
            out.append(b ^ s)
        else:
            out.append(b)
    return bytes(out)


def block_plan() -> list[tuple[int, int]]:
    """[(radio_addr, mmap_offset), ...] in the order CHIRP transfers them."""
    plan, off = [], 0
    for start, size in RANGES:
        for a in range(start, start + size, BLOCK):
            plan.append((a, off))
            off += BLOCK
    return plan


BLOCK_PLAN = block_plan()


class BaofengM13Pro(RadioDriver):
    VENDOR = "Baofeng"
    MODEL = "M-13 Pro (UV-5RM Plus / 5RM)"
    BAUD = 115200
    CHANNELS = 1000
    BANDS = [(108_000_000, 135_999_999), (136_000_000, 174_000_000), (200_000_000, 260_000_000),
             (350_000_000, 390_000_000), (400_000_000, 520_000_000)]
    POWER_LEVELS = ["high", "low", "medium"]  # radio order: 0 High(8W) 1 Low(1W) 2 Medium(5W)
    POWER_WATTS = {"high": 8.0, "medium": 5.0, "low": 1.0}
    NAME_LENGTH = NAME_LENGTH
    IMAGE_SIZE = MMAP_SIZE
    SUPPORTS_DIGITAL = False
    CHIRP_RCLASS = "BF5RM"
    CHIRP_MODEL = "5RM"
    DETECT_SLOW = True  # _ident retries six times, 2.5 s apart (16 s on a port with another radio)

    # ------------------------------------------------------------ protocol
    def _ident(self) -> str:
        # A radio that is still in programming mode from a previous session
        # (e.g. right after Detect) answers the magic with junk; it drops back
        # to normal mode after a couple of seconds, so retry with a pause.
        # Seen on hardware: for ~10 s after a session the radio echoes the first
        # byte of the magic ('P') instead of ACKing, then recovers by itself.
        ack = b""
        for attempt in range(6):
            self.link.reset_input()
            ack = self.link.xfer(IDENT_MAGIC, 1)
            if ack == ACK:
                break
            time.sleep(2.5)
        if ack != ACK:
            raise RadioError(f"ident: radio did not acknowledge {IDENT_MAGIC!r} (got {ack.hex() or 'nothing'})")
        info = b""
        for frame, n in POST_IDENT:
            info += self.exact(frame, n, f"ident step {frame[:1]!r}")
        model = info[16:31].decode("latin1").strip("\x00 ")
        return model

    def identify(self) -> Optional[str]:
        try:
            model = self._ident()
        except RadioError:
            return None
        return f"{self.MODEL} reports '{model}'"

    def read(self, progress: Progress = no_progress) -> RadioImage:
        model = self._ident()
        data = bytearray(MMAP_SIZE)
        total = len(BLOCK_PLAN)
        for i, (addr, off) in enumerate(BLOCK_PLAN, 1):
            frame = b"R" + addr.to_bytes(2, "big") + bytes([BLOCK])
            reply = self.exact(frame, 4 + BLOCK, f"read block 0x{addr:04x}")
            data[off:off + BLOCK] = crypt(reply[4:])
            progress(i, total, messages.reading_block(i, total))
        return RadioImage(self.MODEL, bytes(data), {"radio_model_string": model,
                                                    "chirp_rclass": self.CHIRP_RCLASS})

    def write(self, image: RadioImage, progress: Progress = no_progress) -> None:
        self.check_image(image)
        self._ident()
        total = len(BLOCK_PLAN)
        for i, (addr, off) in enumerate(BLOCK_PLAN, 1):
            payload = crypt(image.data[off:off + BLOCK])
            frame = b"W" + addr.to_bytes(2, "big") + bytes([BLOCK]) + payload
            self.expect(frame, ACK, f"write block 0x{addr:04x}")
            progress(i, total, messages.writing_block(i, total))

    # -------------------------------------------------------------- codec
    def decode(self, image: RadioImage) -> list[Optional[Channel]]:
        self.check_image(image)
        return [self._decode_one(n + 1, image.data[n * CHANNEL_SIZE:(n + 1) * CHANNEL_SIZE])
                for n in range(self.CHANNELS)]

    @staticmethod
    def _decode_one(number: int, raw: bytes) -> Optional[Channel]:
        if raw[0] == 0xFF:
            return None
        rx = bcd_le_decode(raw[0:4])
        if rx is None:
            return None
        tx = bcd_le_decode(raw[4:8])
        tx_inhibit = raw[4:8] == b"\xff" * 4
        b14, b15 = raw[14], raw[15]
        power_idx = b14 & 0x03
        power = ("high", "low", "medium")[power_idx] if power_idx < 3 else "high"
        name = raw[NAME_OFFSET:NAME_OFFSET + NAME_LENGTH].replace(b"\xff", b" ").replace(b"\x00", b" ")
        return Channel(
            number=number, rx_hz=rx * 10, tx_hz=(tx * 10) if tx is not None else rx * 10,
            name=name.decode("latin1").rstrip(),
            rx_tone=toneuv17_decode(int.from_bytes(raw[8:10], "little")),
            tx_tone=toneuv17_decode(int.from_bytes(raw[10:12], "little")),
            power=power, narrow=bool(b15 & 0x40), skip=not (b15 & 0x04), tx_inhibit=tx_inhibit,
            extras={"scode": raw[12], "pttid": raw[13], "scramble": (b14 >> 4) & 0x03,
                    "bcl": bool(b15 & 0x08), "sqmode": (b15 >> 4) & 0x03, "fhss": bool(b15 & 0x01),
                    "b14_hi": b14 & 0xCC, "b15_hi": b15 & 0x82, "raw16_19": raw[16:20].hex(),
                    "name_raw": raw[NAME_OFFSET:NAME_OFFSET + NAME_LENGTH].hex()},
        )

    @staticmethod
    def _name_bytes(ch: Channel) -> bytes:
        """Reuse the radio's own name bytes when the name is unchanged (the factory
        pads with 00, CHIRP pads with FF; both are blanks). Otherwise pad with FF."""
        raw_hex = (ch.extras or {}).get("name_raw", "")
        if len(raw_hex) == NAME_LENGTH * 2:
            raw = bytes.fromhex(raw_hex)
            shown = raw.replace(b"\xff", b" ").replace(b"\x00", b" ").decode("latin1").rstrip()
            if shown == ch.name:
                return raw
        return ch.name.encode("latin1", "replace")[:NAME_LENGTH].ljust(NAME_LENGTH, b"\xff")

    @staticmethod
    def _encode_one(ch: Optional[Channel]) -> bytes:
        if ch is None:
            return b"\xff" * CHANNEL_SIZE
        x = ch.extras or {}
        rx = bcd_le_encode(ch.rx_hz // 10, 4)
        tx = b"\xff" * 4 if ch.tx_inhibit else bcd_le_encode(ch.tx_hz // 10, 4)
        rxt = toneuv17_encode(ch.rx_tone).to_bytes(2, "little")
        txt = toneuv17_encode(ch.tx_tone).to_bytes(2, "little")
        power_idx = {"high": 0, "low": 1, "medium": 2}.get(ch.power, 0)
        b14 = (int(x.get("b14_hi", 0)) & 0xCC) | ((int(x.get("scramble", 0)) & 3) << 4) | power_idx
        # radio's own factory data uses 0x02 in bit 1 of byte 15; keep it for new channels too
        b15 = (int(x.get("b15_hi", 0x02)) & 0x82)
        b15 |= 0x40 if ch.narrow else 0
        b15 |= (int(x.get("sqmode", 0)) & 3) << 4
        b15 |= 0x08 if x.get("bcl", False) else 0
        b15 |= 0 if ch.skip else 0x04
        b15 |= 0x01 if x.get("fhss", False) else 0
        raw16 = x.get("raw16_19", "00000000")
        tail = bytes.fromhex(raw16) if len(raw16) == 8 else b"\x00" * 4
        name = BaofengM13Pro._name_bytes(ch)
        return rx + tx + rxt + txt + bytes([int(x.get("scode", 0)) & 0xFF, int(x.get("pttid", 0)) & 0xFF, b14, b15]) + tail + name

    def encode(self, channels: list[Optional[Channel]], image: RadioImage) -> RadioImage:
        self.check_image(image)
        data = bytearray(image.data)
        for n in range(self.CHANNELS):
            ch = channels[n] if n < len(channels) else None
            if ch is not None:
                ch.validate(self.BANDS)
            data[n * CHANNEL_SIZE:(n + 1) * CHANNEL_SIZE] = self._encode_one(ch)
        return image.with_data(bytes(data))
