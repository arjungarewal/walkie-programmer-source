"""Handshake probe: which known programming protocol does this radio answer?

Each Family is a short, non-destructive conversation: send a magic, see if the
radio acknowledges, optionally ask for its identification string, then tell it
to leave programming mode. Magics were harvested from CHIRP's drivers and from
the research used for the BF-888SD. Nothing here writes to a radio.
"""
from __future__ import annotations

import time
from dataclasses import dataclass, field, replace
from functools import lru_cache
from typing import Callable, Optional

from ..core.link import BaseLink, SerialLink, hexs

Step = tuple[bytes, float, int]  # (frame to send, delay after sending, bytes to expect)

SETTLE = 0.2  # seconds a non-early family waits after the port opens (then drops the input) unless it sets its own `settle`


@dataclass
class Family:
    name: str
    bauds: list[int]
    steps: list[Step]
    chirp_modules: list[str] = field(default_factory=list)
    exit: bytes = b"E"
    follow_up: Optional[Callable[[BaseLink, list], str]] = None  # extra, family-specific inspection
    note: str = ""
    retries: int = 0   # a silent handshake is repeated this many times after `exit` + a settle pause
    preferred: str = ""  # CHIRP label (no "CHIRP: " prefix) of the best guess when several models answer like this
    label: str = ""      # plain words for the user ("Baofeng UV-5R family"); `name` is the technical name
    accept: Optional[Callable[[list[bytes]], bool]] = None  # no follow-up: is this reply a radio? (default: exact byte counts)
    early: bool = False  # the app's search tries this family before CHIRP's detectors (the most common radios)
    byte_gap: float = 0.0  # > 0: each frame goes one byte per write, this long before each byte (CHIRP's RT22 driver)
    echo: bool = False     # the radio echoes every frame: read and drop len(frame) bytes before its reply (RT21 _echo)
    settle: Optional[float] = None  # wait after opening, then drop the input, before the first frame (None: SETTLE, 0 if early)
    lines_low: bool = False  # set DTR and RTS low right after opening (some radios stay out of programming mode while they are asserted)
    parity: str = ""       # "E": the line's parity for this family (Kenwood TK-x80, HG-UV98); "" leaves the link's 8N1
    paced: bool = False    # read one byte (the radio's idle stream) before sending each byte of a frame (CHIRP's TK-760)
    exit_needs_accept: bool = False  # send `exit` only when the reply passed the family's rule / follow-up (not on junk)
    # with exit_needs_accept, a plain leave-programming exit (_PLAIN_EXITS) also goes out when the entry reply alone
    # starts with (entry_anywhere: contains) entry_ack, so a radio whose ident check failed is not left in programming mode
    entry_ack: bytes = b"\x06"
    entry_anywhere: bool = False
    quick: bool = False  # an early family that gives up in about a second: tried before the slow native handshakes
    # the 8-byte ident decides the model: a known or the preferred model whose CHIRP IDENT fits it is the driver,
    # no question asked (CHIRP's own detect_from_serial files such an ident the same way)
    ident_names: bool = False
    ble: bool = False  # a family that makes sense over Bluetooth LE (the UV-17 Pro handshakes, today)
    # Asked before every other handshake on a cable: a radio of this family keys its transmitter when it is sent a
    # handshake that is not its own, and the burst right next to the cable knocks the cable's USB chip over.
    first: bool = False


@dataclass
class ProbeResult:
    family: str
    baud: int
    exchanges: list[tuple[bytes, bytes]]
    answered: bool
    interpretation: str = ""
    chirp_modules: list[str] = field(default_factory=list)
    follow_up_ok: bool = True   # False when the follow-up failed, raised, or the run hit an error

    def summary(self) -> str:
        first = self.exchanges[0] if self.exchanges else (b"", b"")
        state = "ANSWERED" if self.answered else "silent"
        return f"{state:<8} {self.baud:>6} baud  {self.family:<34} {hexs(first[0])[:40]:<40} -> {hexs(first[1])[:40]}"


# ---------------------------------------------------------------- families

class FollowUpFailed(str):
    """A follow-up's text that also says the reply was not the protocol it looked like (shown unchanged in the Lab)."""


def _gmsk_follow_up(link: BaseLink, exchanges: list) -> str:
    """The GMSK family wants a dealer password next; report which one is accepted."""
    from ..drivers.baofeng_888sd import DEALER_CODES, password_for, variant_for
    reply = exchanges[0][1]
    variant = variant_for(reply[1])
    text = f"region {reply[0]}, serial id 0x{reply[1]:02x}, firmware 0x{reply[2]:02x}{reply[3]:02x} = " + (
        f"{variant.MODEL} (native driver). " if variant.KNOWN else
        f"an unnamed model of the BF-888SD family, readable as {variant.MODEL}. ")
    for code in DEALER_CODES + [""]:
        if link.xfer(b"\x02ucbfpwd", 1) != b"\x06":
            return FollowUpFailed(text + "password entry not acknowledged")
        if link.xfer(b"\x10\xc5\xea\x35", 1) != b"\x06":
            return FollowUpFailed(text + "password handshake not acknowledged")
        r = link.xfer(password_for(code), 1)
        exchanges.append((password_for(code), r))
        if r == b"\x06":
            return text + f"dealer password '{code or 'empty'}' ACCEPTED"
        link.write(b"E")
        time.sleep(0.8)
        link.reset_input()
        link.xfer(b"\x02prOGRAM", 4)
    return text + "no known dealer password accepted"


def _xfer(link: BaseLink, tx: bytes, n: int, echo: bool = False) -> bytes:
    """Send a frame and read n bytes, first reading and dropping the radio's echo of the frame when it echoes."""
    link.write(tx)
    if echo:
        link.read(len(tx))
    return link.read(n)


def _ident_follow_up(link: BaseLink, exchanges: list, echo: bool = False) -> str:
    """Classic clone families: after ACK, 0x02 returns an 8-byte identification."""
    if exchanges[-1][1][:1] != b"\x06":
        return FollowUpFailed("replied but not with ACK (0x06)")
    return _ident_rest(link, exchanges, echo)


def _rt21_follow_up_for(echo: bool) -> Callable[[BaseLink, list], str]:
    """retevis_rt21 / retevis_rb28 ``_enter_programming_mode``: the ACK may come after up to three other bytes
    (``for i in range(1, 5): ack = serial.read(1)``), then 0x02 -> 8-byte ident and 0x06 -> 0x06, echoes chewed."""
    def follow_up(link: BaseLink, exchanges: list) -> str:
        tx, reply = exchanges[-1]
        while b"\x06" not in reply and len(reply) < 4:
            more = link.read(1)
            if not more:
                break
            reply += more
        exchanges[-1] = (tx, reply)
        if b"\x06" not in reply:
            return FollowUpFailed("replied but not with ACK (0x06)")
        return _ident_rest(link, exchanges, echo)
    return follow_up


def _ident_rest(link: BaseLink, exchanges: list, echo: bool) -> str:
    """The 0x02 -> ident, 0x06 -> 0x06 half of _ident_follow_up, for a family that already checked its ACK."""
    ident = _xfer(link, b"\x02", 8, echo)
    exchanges.append((b"\x02", ident))
    if len(ident) != 8:
        return FollowUpFailed(f"identification {hexs(ident)} is not 8 bytes")
    ack = _xfer(link, b"\x06", 1, echo)
    exchanges.append((b"\x06", ack))
    return f"identification {hexs(ident)} ({ident.decode('latin1')!r})"


def _rt22_follow_up(link: BaseLink, exchanges: list) -> str:
    """retevis_rt22.py ``_rt22_enter_programming_mode``: the ident exchange, then ``serial.write(b"\\x07")`` must
    answer ``b"\\x4E"``. A different answer is noted, not failed (the radio did identify itself)."""
    text = _ident_follow_up(link, exchanges)
    if isinstance(text, FollowUpFailed):
        return text
    r = link.xfer(b"\x07", 1)
    exchanges.append((b"\x07", r))
    return text if r == b"\x4e" else text + f"; 07 answered {hexs(r)}, not 4e"


def _baud(link: BaseLink) -> int:
    """The link's baud rate: its pyserial port's on a SerialLink, the link's own otherwise (AndroidLink, fakes)."""
    return int(getattr(getattr(link, "ser", None) or link, "baudrate", 0) or 0)


def _programab_follow_up(link: BaseLink, exchanges: list) -> str:
    """retevis_rt1.py / retevis_rt26.py / th_uv8000.py after PROGRAMa, PROGRAMb: 0x02 -> ident ("PXT8K...",
    "PDK80...", "P" + "TC88..."), then a second magic that answers 0xB2 (0x80 on the TH-UV8000), then 0x06 -> 0x06."""
    if len(exchanges) == 2 and exchanges[0][1] == b"\x06" and not exchanges[1][1] and _baud(link) == 2400:
        # th_uv3r.py tyt_uv3r_prep: radio.pipe.write(b"PROGRAMa"), ACK, then straight to block reads (th_uv3r25 reuses
        # it, BAUD_RATE 2400 both): an ACK to PROGRAMa and silence to PROGRAMb at 2400 is that radio (at 4800 it is an
        # RT26 slow on PROGRAMb). Loose: CHIRP checks nothing more either.
        return "ACK to PROGRAMa, nothing to PROGRAMb: a TYT TH-UV3R (CHIRP sends only PROGRAMa)"
    if exchanges[-1][1][:1] != b"\x06":
        return FollowUpFailed("replied but not with ACK (0x06)")
    ident = link.xfer(b"\x02", 8)   # th_uv8000.py: _rawrecv(radio, 1) # s/b: 0x50, then _rawrecv(radio, 7) # s/b TC88...
    if ident[1:5] != b"TC88":
        ident += link.read(8)   # retevis_rt1.py: ident = serial.read(16)
    exchanges.append((b"\x02", ident))
    if ident[:1] != b"P":
        return FollowUpFailed(f"identification {hexs(ident)} does not start with P")
    if ident[1:5] == b"TC88":
        magic, want = b"MTC88CUMHS3E7BN-", b"\x80"   # th_uv8000.py: magic = b"MTC88CUMHS3E7BN-" / ack s/b 0x80
    else:
        magic, want = b"MXT8KCUMHS1X7BN/", b"\xb2"   # retevis_rt1.py: serial.write(b"MXT8KCUMHS1X7BN/") / ack != b"\xB2"
    r = link.xfer(magic, 1)
    exchanges.append((magic, r))
    if r != want:
        return FollowUpFailed(f"identification {ident.decode('latin1')!r}, but {hexs(magic[:4])}.. answered {hexs(r)}")
    ack = link.xfer(b"\x06", 1)
    exchanges.append((b"\x06", ack))
    return f"identification {hexs(ident)} ({ident.decode('latin1')!r})"


@lru_cache(maxsize=None)
def _model_string_lengths(modules: tuple[str, ...]) -> frozenset[int]:
    """The reply lengths CHIRP's drivers of these modules read after the "M" command (empty: they send no "M")."""
    try:
        from .. import chirp_bridge
        classes = chirp_bridge.chirp_classes()
    except Exception:
        return frozenset()
    return frozenset(n for c in classes if c.__module__.split(".")[-1] in modules
                     for step in (getattr(c, "_magics", None) or []) if isinstance(step, tuple) and len(step) == 2
                     and step[0] in (b"M", b"\x4d") for n in [step[1]])


# PSEARCH radios that are not UV-17s: the 7 bytes after the ACK name them, and their drivers go on with PASSSTA /
# SYSINFO, not F / M. radtel_rt620.py: _fingerprint = b"\x06" + b"PROGR6F"; radioddity_gm30.py: resp[1:] ==
# b'P13GMRS'; baofeng_dm32uv.py: PSEARCH -> b'\x06' + b'DP570UV'.
_PSEARCH_MODELS = {b"PROGR6F": "Radtel RT-620", b"P13GMRS": "Radioddity GM-30", b"DP570UV": "Baofeng DM-32UV"}


def _uv17_follow_up(link: BaseLink, exchanges: list, modules: tuple[str, ...] = ()) -> str:
    if exchanges[-1][1][:1] != b"\x06":
        return FollowUpFailed("replied but not with ACK (0x06)")
    if exchanges[-1][0] == b"PSEARCH":
        # baofeng_uv17Pro.py _do_ident: ack = _sendmagic(radio, ident, len(radio._fingerprint)) -- PSEARCH answers
        # 06 + a 7-byte model (b"\x06" + b"UV15999", b"\x06DMR1702", ...): read it before F / M
        tx, reply = exchanges[-1]
        reply += link.read(7)
        exchanges[-1] = (tx, reply)
        if reply[1:8] in _PSEARCH_MODELS:
            return f"model string {reply[1:8].decode('latin1')!r} = {_PSEARCH_MODELS[reply[1:8]]}"
    f = link.xfer(b"F", 16)
    m = link.xfer(b"M", 15)
    exchanges += [(b"F", f), (b"M", m)]
    lengths = _model_string_lengths(modules)
    if lengths and (len(f) != 16 or len(m) not in lengths):
        return FollowUpFailed(f"model string {m.decode('latin1')!r} is not the length its drivers read")
    return f"model string {m.decode('latin1')!r}, info {hexs(f)}"


def _uv17_follow_up_for(modules: list[str]) -> Callable[[BaseLink, list], str]:
    return lambda link, exchanges: _uv17_follow_up(link, exchanges, tuple(modules))


_CLASSIC_LABELS = {"h777": "Baofeng BF-888S / Retevis H777 family", "radtel_t18": "Radtel T18 family",
                   "ft4": "Yaesu FT-4 or KYD / Kydera family", "radioddity_db40g": "Radioddity DB40-G family"}


def _classic_label(modules: list[str]) -> str:
    """The family named by its radios: the first module's radios, any Retevis module is the classic Retevis family."""
    return _CLASSIC_LABELS.get(modules[0], "classic Retevis family")


def _classic(magic: bytes, modules: list[str], one_shot: bool = True, name: str = "", retries: int = 0,
             preferred: str = "") -> Family:
    steps = [(b"\x02" + magic, 0, 1)] if one_shot else [(b"\x02", 0.1, 0), (magic, 0, 1)]
    return Family(name or f"classic 02+{magic.decode('latin1')!r}", [9600], steps, modules,
                  follow_up=_ident_follow_up, retries=retries, label=_classic_label(modules), preferred=preferred)


# Sent as 02 + magic (or 02, pause, magic): h777.py _h777_enter_programming_mode does serial.write(b"\x02"),
# time.sleep(0.1), serial.write(radio_cls.PROGRAM_CMD) (retevis_h777v4 reuses it); radtel_t18.py (retevis_rt18 too)
# builds _magic = b"\x02" + radio._magic; retevis_rb17p.py writes b"\x02", sleeps 0.01, then radio._magic;
# bf_t8.py: _magic = b"\x02" + b"PROGRAM". The RT21 / RB28 magics are not here: those drivers send them bare.
_CLASSIC_MAGICS = [
    (b"PROGRAM", ["h777", "radtel_t18", "retevis_ra86", "retevis_ra87", "radioddity_db40g", "bf_t8"]),
    (b"PROGRGS", ["retevis_rt22"]), (b"PROGRAL", ["radtel_t18"]), (b"LROGRAM", ["h777"]),
    (b"PWPG970", ["h777"]), (b"1ROGRAM", ["radtel_t18"]), (b"8AOGRAM", ["radtel_t18"]),
    (b"9COGRAM", ["radtel_t18"]), (b"83OGRAM", ["radtel_t18"]), (b"A5OGRAM", ["radtel_t18"]),
    (b"H19GRAM", ["radtel_t18"]), (b"KVOGRAM", ["radtel_t18"]), (b"70OGRAM", ["radtel_t18"]),
    (b"47OGRAM", ["radtel_t18"]), (b"S19GRAM", ["radtel_t18"]), (b"KAOGRAM", ["radtel_t18"]),
    (b"C8OGRAN", ["radtel_t18"]), (b"C701RAD", ["radtel_t18"]), (b"C777HAM", ["retevis_h777v4"]),
    (b"T210GAM", ["retevis_h777v4"]), (b"JSOGRAP", ["retevis_rt18"]), (b"PGA588", ["retevis_rb17p"]),
]

# Sent bare: retevis_rt21.py and retevis_rb28.py _enter_programming_mode do serial.write(_magic) with no 0x02 first.
# (magic, modules, echo); echo is the class's _echo (only RT40BRadio sets _echo = True). Every `_magic = ` of both files.
_RT21_MAGICS = [
    (b"PRMZUNE", ["retevis_rt21"], False),            # RT21Radio:     _magic = b"PRMZUNE" (RT21V inherits it)
    (b"PROA8US", ["retevis_rt21"], False),            # RB17ARadio:    _magic = b"PROA8US"
    (b"PROHRAM", ["retevis_rt21"], False),            # RT29UHFRadio:  _magic = b"PROHRAM" (RT29_VHF too)
    (b"PHOGR\x01\x30", ["retevis_rt21"], False),      # RB26Radio:     _magic = b"PHOGR" + b"\x01" + b"0" (RB626, RB23, RB89)
    (b"PHOGR\x14\xd4", ["retevis_rt21"], False),      # RT76Radio:     _magic = b"PHOGR\x14\xD4"
    (b"PHOGRQ^", ["retevis_rt21"], False),            # RT19Radio:     _magic = b"PHOGRQ^"
    (b"PHOGRS]", ["retevis_rt21"], False),            # RT619Radio:    _magic = b"PHOGRS]"
    (b"PHOGR\xf5\x9a", ["retevis_rt21"], False),      # AR63Radio:     _magic = b"PHOGR\xF5\x9A"
    (b"PHOGRH\x5c", ["retevis_rt21"], True),          # RT40BRadio:    _magic = b"PHOGRH" + b"\x5C" / _echo = True
    (b"PHOGR\x08\xb2", ["retevis_rt21"], False),      # RB28BRadio:    _magic = b"PHOGR\x08\xB2"
    (b"PHOGR\x09\xb2", ["retevis_rt21"], False),      # RB628BRadio:   _magic = b"PHOGR\x09\xB2"
    (b"PHOGR\xcd\x91", ["retevis_rt21"], False),      # RT86Radio:     _magic = b"PHOGR" + b"\xCD\x91"
    (b"PHOGR\xa7\xb8", ["retevis_rt21"], False),      # RT86SRadio:    _magic = b"PHOGR" + b"\xA7\xB8"
    (b"PHOGR6\x83", ["retevis_rt21"], False),         # RT86ARadio:    _magic = b"PHOGR6" + b"\x83"
    (b"PHOGR\x0b\x28", ["retevis_rb28"], False),      # RB28Radio:     _magic = b"PHOGR\x0B\x28"
    (b"PHOGR\x28\x0b", ["retevis_rb28"], False),      # RB628Radio:    _magic = b"PHOGR\x28\x0B"
    (b"PHOGR[\x17", ["retevis_rb28"], False),         # RB48Radio:     _magic = b"PHOGR[" + b"\x17"
    (b"PHOGRQp", ["retevis_rb28"], False),            # RB648Radio:    _magic = b"PHOGRQp"
]

_UV5R_MAGICS = [
    (b"\x50\xBB\xFF\x20\x12\x07\x25", "UV-5R (fw 291+)", ["uv5r", "baofeng_wp970i"]),
    (b"\x50\xBB\xFF\x01\x25\x98\x4D", "UV-5R (original)", ["uv5r"]),
    (b"\x50\xBB\xFF\x20\x13\x01\x05", "UV-82", ["uv5r"]),
    (b"\x50\xBB\xFF\x20\x12\x08\x23", "UV-6", ["uv5r"]),
    (b"\x50\xBB\xFF\x12\x03\x98\x4D", "UV-6 (original)", ["uv5r"]),
    (b"\x50\xBB\xFF\x20\x14\x04\x13", "BF-A58 / WP970I", ["uv5r", "baofeng_wp970i"]),
    (b"\x50\xBB\xFF\x20\x12\x06\x25", "UV-5G", ["uv5r"]),
    (b"\x50\xBB\xFF\x20\x12\x05\x25", "UV-9G", ["baofeng_wp970i"]),
    (b"\x50\xBB\xFF\x13\xA1\x11\xDD", "F-11", ["uv5r"]),
    (b"\x50\x5F\x20\x15\x12\x15\x4D", "GMRS-V1 / MURS-V1", ["gmrsuv1", "mursv1"]),
    (b"\x50\x5F\x20\x21\x12\x15\x4D", "GMRS-V2", ["gmrsv2"]),
]

_UV17_MAGICS = [
    (b"PROGRAMBFNORMALU", ["baofeng_uv17Pro"]), (b"PROGRAMCOLORPROU", ["baofeng_uv17Pro"]),
    (b"PROGRAMBFGMRS05U", ["baofeng_uv17Pro"]), (b"PROGRAMBF5RTECHU", ["baofeng_uv17Pro"]),
    (b"PROGRAMBF-K6PROU", ["baofeng_uv17Pro"]), (b"PROGRAMGMRS5RMIU", ["baofeng_uv17Pro"]),
    (b"PROGRAMJC81U", ["mml_jc8810"]), (b"PROGRAMJC37U", ["mml_jc8810"]),
    (b"PROGRAMBT80U", ["radtel_rt900"]), (b"PROGRAMBT11U", ["radtel_rt900"]),
    (b"PROGROMJJCCU", ["radtel_rt490"]), (b"PROGROMWLTU", ["ga510"]), (b"PROGROMSHXU", ["ga510"]),
    (b"PSEARCH", ["baofeng_uv17", "ga510"]),
]

_UV17_LABELS = {"baofeng_uv17Pro": "Baofeng UV-17 Pro family", "mml_jc8810": "Radtel RT-470 family",
                "radtel_rt900": "Radtel RT-900 family", "radtel_rt490": "Radtel RT-490 family",
                "ga510": "Radioddity GA-510 family", "baofeng_uv17": "Baofeng UV-17 family"}


_KENWOOD_ID = b"ID\r"


def _id_reply(replies: list[bytes]) -> bool:
    """A Kenwood/AnyTone answer starts with ID and is more than the frame sent coming straight back (an echo)."""
    return bool(replies) and replies[0].startswith(b"ID") and replies[0] != _KENWOOD_ID


def _ack_reply(replies: list[bytes]) -> bool:
    return bool(replies) and replies[0][:1] == b"\x06"


_BTECH_MAGICS = [
    (b"\x55\x20\x15\x09\x20\x45\x4d\x02", "BTECH UV-5001/UV-50X2 style"),
    (b"\x55\x20\x15\x09\x16\x45\x4D\x02", "KT8900"), (b"\x55\x20\x15\x09\x25\x01\x4D\x02", "KT8900R"),
    (b"\x55\x20\x16\x08\x01\xFF\xDC\x02", "KT8900D"), (b"\x55\x20\x16\x12\x28\xFF\xDC\x02", "UV-25X2"),
    (b"\x55\x20\x16\x11\x18\xFF\xDC\x02", "UV-25X4"), (b"\x55\x20\x18\x10\x18\xFF\xDC\x02", "GMRS-50X1"),
    (b"\x55\xA5\xB5\x45\x55\x45\x4d\x02", "Mini8900"), (b"\x55\x20\x15\x12\x12\x01\x4d\x02", "220"),
]


def _set_line(link: BaseLink, name: str, value) -> None:
    """Set a serial line parameter (baudrate, parity): on the pyserial port of a SerialLink, else on the link itself
    (AndroidLink applies it to the USB device; a fake link just records it)."""
    setattr(getattr(link, "ser", None) or link, name, value)


def _reply_accept(rule: tuple) -> Callable[[list[bytes]], bool]:
    """A handshakes.py reply rule as an ``accept`` predicate on the first reply."""
    kind, args = rule[0], rule[1:]

    def first(replies: list[bytes]) -> bytes:
        return replies[0] if replies else b""
    if kind == "ack":
        return _ack_reply
    if kind == "equals":
        return lambda replies: first(replies) == args[0]
    if kind == "startswith":
        return lambda replies: first(replies).startswith(args[0])
    if kind == "contains":
        return lambda replies: args[0] in first(replies)
    if kind == "at":
        return lambda replies: first(replies)[args[0]:args[0] + len(args[1])] == args[1]
    if kind == "length":
        return lambda replies: len(first(replies)) == args[0]
    if kind == "varied":   # n bytes that are not all one value (an idle stream of 0xFF or 0x00 is not a memory block)
        return lambda replies: len(first(replies)) == args[0] and len(set(first(replies))) > 1
    if kind == "rdtp":     # retevis_ha1g.py validate_connection_handshake: an RDTP packet whose [14:16] is 00 01
        return lambda replies: first(replies).startswith(b"RDTP") and first(replies)[14:16] == b"\x00\x01"
    if kind == "c2":
        return lambda replies: _c2_ident_frame(first(replies))
    raise ValueError(f"unknown reply rule {rule!r}")


_C2_UNESCAPE = {0x13: 0x00, 0x01: 0x02, 0x11: 0x03, 0x12: 0x10, 0x14: 0xFF}   # retevis_c2.py ESCAPE_MAP, inverted


def _c2_ident_frame(reply: bytes) -> bool:
    """retevis_c2.py _parse_frame + _read_block: STX, DLE-unescaped payload + sum8 checksum, ETX, and the payload's
    [1:4] echoing the ident request's 01 00 00 (CMD_IDENT, table 0, index 0)."""
    end = reply.find(b"\x03")
    if reply[:1] != b"\x02" or end < 0:
        return False
    inner, i, body = bytearray(), 0, reply[1:end]
    while i < len(body):
        if body[i] == 0x10 and i + 1 < len(body):
            inner.append(_C2_UNESCAPE.get(body[i + 1], body[i + 1]))
            i += 2
        else:
            inner.append(body[i])
            i += 1
    payload = bytes(inner[:-1])
    return len(inner) >= 5 and inner[-1] == sum(payload) & 0xFF and payload[1:4] == b"\x01\x00\x00"


def _ident_follow(ack: bytes, cmd: bytes, n: int, prefix=b"", confirm: bytes = b"", anywhere: bool = False,
                  echo: bool = False, min_n: int = 0, contains: tuple = ()) -> Callable[[BaseLink, list], str]:
    """The common clone identify step: the entry's reply starts with (``anywhere``: contains) ``ack``; ``cmd`` returns
    an ``n``-byte (at least ``min_n``) identification starting with ``prefix`` (bytes, or a tuple of choices);
    ``confirm`` (when given) returns one byte. ``contains``: the ident (upper-cased) must contain one of these."""
    def follow_up(link: BaseLink, exchanges: list) -> str:
        reply = exchanges[-1][1]
        if not (ack in reply if anywhere else reply.startswith(ack)):
            return FollowUpFailed(f"replied {hexs(reply[:8])}, not {hexs(ack)}")
        ident = _xfer(link, cmd, n, echo)
        exchanges.append((cmd, ident))
        if not (min_n or n) <= len(ident) <= n or not ident.startswith(prefix):
            return FollowUpFailed(f"identification {hexs(ident)} is not {n} bytes" + (f" starting {prefix!r}" if prefix else ""))
        if contains and not any(c in ident.upper() for c in contains):
            return FollowUpFailed(f"identification {hexs(ident)} names none of its drivers' models")
        if confirm:
            exchanges.append((confirm, _xfer(link, confirm, 1, echo)))
        return f"identification {hexs(ident)} ({ident.decode('latin1')!r})"
    return follow_up


def _tk8180_follow_up(link: BaseLink, exchanges: list) -> str:
    """tk8180.py do_ident: PROGRAM -> ``b'\x16'``; ``radio.pipe.baudrate = 19200``; ACK; ``b'\x02'`` -> 8-byte ident;
    ACK -> ACK (nx800.py: a 48-byte ident ``b'MNX 0800'``, whose XOR-key step is left out: no ACK sent)."""
    if exchanges[-1][1] != b"\x16":
        return FollowUpFailed(f"replied {hexs(exchanges[-1][1])}, not SYN (16)")
    _set_line(link, "baudrate", 19200)
    ack = link.read(1)
    exchanges.append((b"", ack))
    if ack != b"\x06":
        return FollowUpFailed(f"no ACK after the switch to 19200 ({hexs(ack)})")
    ident = link.xfer(b"\x02", 8)
    if ident.startswith(b"MNX"):
        ident += link.read(40)   # nx800.py: the ident is 48 bytes
    exchanges.append((b"\x02", ident))
    if len(ident) not in (8, 48):
        return FollowUpFailed(f"identification {hexs(ident)} is not 8 (48 on an NX-800) bytes")
    if not ident.startswith(b"MNX"):
        exchanges.append((b"\x06", link.xfer(b"\x06", 1)))
    return f"identification {hexs(ident)} ({ident.decode('latin1')!r})"


def _thk20_follow_up(link: BaseLink, exchanges: list) -> str:
    """thk20.py: ``$AMAPRG`` -> ``b'&'``; ``pipe.baudrate = 19200`` -> SYN; ``b'\x12'`` -> 44-byte ident with
    ``b'TH-K20'``; ``bytes([_key_byte(ident), SYN])`` -> SYN (key = (sum(ident[28:40]) & 0xFF) ^ 0xBF); exit
    ``self._send(b'U')``: XORed with the session key 0x41 once the key was exchanged, plain 'U' before (sent here,
    the family has no `exit` of its own)."""
    if exchanges[-1][1] != b"&":
        return FollowUpFailed(f"replied {hexs(exchanges[-1][1])}, not '&'")
    _set_line(link, "baudrate", 19200)
    syn = link.read(1)
    exchanges.append((b"", syn))
    if syn != b"\x16":
        link.write(b"U")
        return FollowUpFailed(f"no SYN after the switch to 19200 ({hexs(syn)})")
    ident = link.xfer(b"\x12", 44)
    exchanges.append((b"\x12", ident))
    if b"TH-K20" not in ident:
        link.write(b"U")
        return FollowUpFailed(f"identification {hexs(ident[:16])} does not name a TH-K20")
    key = bytes([(sum(ident[28:40]) & 0xFF) ^ 0xBF, 0x16])
    keyed = link.xfer(key, 1)
    exchanges.append((key, keyed))
    link.write(bytes([ord("U") ^ 0x41]) if keyed == b"\x16" else b"U")
    return f"identification {ident.decode('latin1')!r}"


_FOLLOW_UPS = {"tk8180": _tk8180_follow_up, "thk20": _thk20_follow_up}
_FOLLOW_UP_ACKS = {"tk8180": b"\x16", "thk20": b"&"}   # the entry replies those follow-ups start from
_FRAMING = ("echo", "byte_gap", "paced", "parity", "settle")


def _handshake_families() -> list[Family]:
    """The rows of lab/handshakes.py (every other host-initiated CHIRP handshake) as late families."""
    from .handshakes import HANDSHAKES
    out = []
    for row in HANDSHAKES:
        framing = {k: row[k] for k in _FRAMING if k in row}
        if "ident" in row:
            follow, accept = _ident_follow(echo=row.get("echo", False), **row["ident"]), None
            framing["entry_ack"] = row["ident"]["ack"]
            framing["entry_anywhere"] = row["ident"].get("anywhere", False)
        elif "follow" in row:
            follow, accept = _FOLLOW_UPS[row["follow"]], None
            framing["entry_ack"] = _FOLLOW_UP_ACKS[row["follow"]]
        else:
            follow, accept = None, _reply_accept(row["reply"])
        framing.setdefault("settle", 0)   # each try opens a fresh link and drops its input: no settle pause needed
        out.append(Family(row["name"], list(row["bauds"]), list(row["steps"]), list(row["modules"]), exit=row["exit"],
                          follow_up=follow, accept=accept, label=row["label"], exit_needs_accept=True, **framing))
    return out


FIRST_FAMILY = "UV-17Pro family 'PROGRAMCOLORPROU'"   # the UV-5R Mini's: first on a cable and over Bluetooth


def families() -> list[Family]:
    """Every handshake, in the order the app's search tries them: the most common radios first.

    (1) the UV-5R magics, fw 291+ first; (2) the classic "02, pause, PROGRAM" BF-888S/H777 family; (3) the six
    Baofeng UV-17 Pro magics; (4) the remaining classic magics and PROGRAM strings; (5) the other UV-17 families,
    BTECH, Kenwood/AnyTone, UV-K5; (6) the Kydera-built families (_late_families: RT22 per byte, the bare RT21
    magics, IP-620, RB15, KSUN M6, BF-T1, PROGRAMa/b, PROM_LIN, UV-5118, and five DTR/RTS-low twins); (7) every
    other host-initiated CHIRP handshake (lab/handshakes.py: Icom, Kenwood, Alinco, AnyTone, Wouxun, TYT ...);
    (8) the GMSK family last (the native BF-888SD driver has already tried it).
    (1)-(3) are ``early``: the app's search tries them before CHIRP's detectors, so a common radio answers in seconds."""
    uv5r = [Family(f"UV-5R binary magic ({label})", [9600], [(m, 0, 1)], mods, follow_up=_ident_follow_up,
                   preferred="Baofeng UV-5R", label="BTECH GMRS family" if "GMRS" in label else "Baofeng UV-5R family")
            for m, label, mods in _UV5R_MAGICS]
    # Both Baofeng families below can swallow the first probe after the port opens (the native driver tries
    # three times with an E in between; a BF-888SD unit answered only the second probe), hence retries=2.
    bf888s = _classic(b"PROGRAM", ["h777", "radtel_t18"], one_shot=False, name="classic 02, pause, PROGRAM (BF-888S/H777)",
                      retries=2, preferred="Baofeng BF-888")
    uv17 = [Family(f"UV-17Pro family {m.decode('latin1')!r}", [115200, 57600], [(m, 0, 1)], mods,
                   follow_up=_uv17_follow_up_for(mods), preferred="Baofeng UV-17Pro", label=_UV17_LABELS[mods[0]])
            for m, mods in _UV17_MAGICS]
    uv17pro = [f for f in uv17 if f.chirp_modules == ["baofeng_uv17Pro"]]
    classic = [_classic(m, mods) for m, mods in _CLASSIC_MAGICS]
    # kyd.py _nc630a_enter_programming_mode: serial.write("PROGRAM"), ACK, then 0x02 -> ident starting b"P32073"
    classic += [Family(f"PROGRAM string {m.decode('latin1')!r}", [9600], [(m, 0, 1)], mods, follow_up=_ident_follow_up,
                       label=_classic_label(mods))
                for m, mods in ((b"PROGRAM", ["ft4", "radtel_t18", "retevis_ra86", "kyd"]), (b"PROGRAMx", ["h777"]))]
    btech = [Family(f"BTECH binary magic ({label})", [9600], [(m, 0, 1)], ["btech"], label="BTECH family", accept=_ack_reply)
             for m, label in _BTECH_MAGICS]
    kenwood = Family("Kenwood/AnyTone live 'ID'", [9600, 57600, 19200, 115200], [(_KENWOOD_ID, 0, 16)],
                     ["kenwood_live", "anytone"], exit=b"", label="Kenwood or AnyTone family", accept=_id_reply)
    # uvk5.py _sayhello: hellopacket = b"\x14\x05\x04\x00\x6a\x39\x57\x64" sent by _send_command: AB CD, length,
    # xorarr(payload + CRC16-XMODEM), DC BA (the probe used to send the payload unobfuscated, which a UV-K5 ignores)
    uvk5 = Family("Quansheng UV-K5 hello", [38400], [(b"\xab\xcd\x08\x00\x02\x69\x10\xe6\x44\xa8\x5a\x24\xb9\xa9\xdc\xba", 0, 8)],
                  ["uvk5"], exit=b"", note="obfuscated; CHIRP's own detector is authoritative", label="Quansheng UV-K5 family")
    gmsk = Family("Baofeng GMSK digital (prOGRAM, password-locked)", [9600], [(b"\x02prOGRAM", 0, 4)],
                  ["baofeng_digital"], follow_up=_gmsk_follow_up,
                  note="BF-888SD, W31D, BF-T20D, BF-V12D family", retries=2, label="Baofeng BF-888SD family")
    for f in uv5r + [bf888s] + uv17pro:
        f.early = True
    for f in uv17pro:
        f.ble = True
    bf888s.quick = bf888s.ident_names = True   # a BF-888S answers in a tenth of a second and its ident is CHIRP's
    for f in uv17pro:   # the UV-5R Mini's handshake (seen on a real one: any other handshake makes it transmit)
        f.first = f.name == FIRST_FAMILY
    late = _late_families(next(f for f in classic if f.name == "PROGRAM string 'PROGRAM'"))
    fams = (uv5r + [bf888s] + uv17pro + classic + [f for f in uv17 if f not in uv17pro] + btech
            + [kenwood, uvk5] + late + _handshake_families() + [gmsk])
    from .handshakes import EXTRA_MODULES
    for f in fams:
        f.chirp_modules = f.chirp_modules + [m for m in EXTRA_MODULES.get(f.name, []) if m not in f.chirp_modules]
        if f.exit not in _PLAIN_EXITS:
            f.exit_needs_accept = True   # RB15, KSUN M6, UV-5118, PROM_LIN, ...: a framed exit only to a radio that answered
    return fams


def bluetooth_families() -> list[Family]:
    """The families worth trying over Bluetooth LE: the PROGRAMCOLORPROU one (the UV-5R Mini's) first, then the rest."""
    ble = [f for f in families() if f.ble]
    return sorted(ble, key=lambda f: f.name != FIRST_FAMILY)


# Plain "leave programming mode" exits: the classic families send them after any reply; a gated family sends them
# once its entry was acknowledged (an ident that then failed must not leave the radio in programming mode). Every
# other exit (HA1G reboot, Leixen finish, Wouxun END 0x81, D9000 TX_FINISH, TH-UV88 E5, the iRadio / RB15 / KSUN /
# UV-5118 framed exits, PROM_LIN's EXIT) goes out only after the full reply check.
_PLAIN_EXITS = (b"", b"E", b"\x06", b"b", b"END", b"ENDR", b"AL~E\r\n")


def _entry_acknowledged(fam: Family, exchanges: list) -> bool:
    """The entry frame's own reply (the last step's) starts with (or contains) the family's entry ACK."""
    if len(exchanges) < len(fam.steps):
        return False
    tx, rx = exchanges[len(fam.steps) - 1]
    if not rx or tx.startswith(rx):
        return False
    return fam.entry_ack in rx if fam.entry_anywhere else rx.startswith(fam.entry_ack)


def _exit_allowed(fam: Family, exchanges: list, follow_up_ok: bool) -> bool:
    if not fam.exit_needs_accept or _accepted(fam, exchanges, follow_up_ok):
        return True
    return fam.exit in _PLAIN_EXITS and _entry_acknowledged(fam, exchanges)


def _accepted(fam: Family, exchanges: list, follow_up_ok: bool) -> bool:
    """Did the reply pass the family's rule (the probe-side half of core/detect._counts)? A follow-up family: its
    follow-up succeeded; else every step answered, not only with its own frame echoed, and ``accept`` (or the exact
    byte counts) holds."""
    if fam.follow_up:
        return follow_up_ok
    if len(exchanges) < len(fam.steps) or all(tx.startswith(rx) for tx, rx in exchanges[:len(fam.steps)]):
        return False
    replies = [rx for _, rx in exchanges[:len(fam.steps)]]
    if fam.accept:
        return fam.accept(replies)
    return all(len(rx) == n for (_, _, n), rx in zip(fam.steps, replies))


def _late_families(nc630a: Family) -> list[Family]:
    """The Kydera-built families and the framings their drivers need (per byte, echo, a settle pause, DTR/RTS low),
    tried after every other family but the GMSK one: each adds to the time a silent port takes to give up."""
    rt22 = Family("RT22 family 'PROGRGS' per byte", [9600], [(b"PROGRGS", 0, 1)], ["retevis_rt22"],
                  follow_up=_rt22_follow_up, byte_gap=0.005, label="Retevis RT22 family")
    # retevis_rt22.py: magic = b"PROGRGS" ... time.sleep(0.005); serial.write(magic[j:j + 1]); exit serial.write(b"E")
    rt21 = [Family(f"Retevis RT21 {ascii(m.decode('latin1'))}" + (" with echo" if echo else ""), [9600], [(m, 0, 1)], mods,
                   follow_up=_rt21_follow_up_for(echo), echo=echo, label="Retevis RT21 family")
            for m, mods, echo in _RT21_MAGICS]
    ip620 = Family("KYD IP-620 'iUHOUXUN'", [9600], [(b"iUHOUXUN", 0, 0), (b"\x02", 0.2, 1)], ["kyd_IP620"],
                   exit=b"\x06", follow_up=_ident_follow_up, settle=0.2, label="KYD IP-620 family")
    # kyd_IP620.py: self.pipe.write("iUHOUXUN"); self.pipe.write("\x02"); time.sleep(0.2); _ack = self.pipe.read(1);
    # ident startswith "\x06\x4B\x47\x36\x37\x01\x56\xF8"; _ip620_exit_programming_mode: self.pipe.write("\x06")
    rb15 = Family("Retevis RB15 / RB615 binary magic", [9600], [(b"21\x05\x10x", 0.75, 1)], ["retevis_rb15"],
                  exit=b"21\x05\xeeV", accept=_ack_reply, label="Retevis RB15 family")
    # retevis_rb15.py: magic = b"21" + b"\x05\x10" + b"x"; radio.pipe.timeout = 0.75; exit b"21" + b"\x05\xEE" + b"V"
    # RB15, KSUN M6 and UV-5118: CHIRP sends the magic up to 5 times (RB15, UV-5118) with a 0.75 s read timeout (KSUN:
    # once, default timeout); the probe sends it once and waits 0.75 s before reading.
    ksun = Family("KSUN M6 binary magic", [4800], [(b"\x32\x31\x05\x10\x7a", 0.75, 1)], ["ksun_m6"],
                  exit=b"\x32\x31\x05\xee\x58", accept=_ack_reply, label="KSUN M6 family")
    # ksun_m6.py: cmd = b"\x32\x31\x05\x10"; req = cmd + bytes([_checksum(cmd)]) with _checksum = (2 + sum) % 256
    # -> 0x7A; exit cmd = b"\x32\x31\x05\xee" -> checksum 0x58; BAUD_RATE = 4800
    bft1 = Family("BF-T1 '05 PROGRAM'", [9600], [(b"\x05PROGRAM", 0, 1)], ["bf_t1"], exit=b"b",
                  follow_up=_ident_follow_up, label="Baofeng BF-T1 / UV-3R / UV-B5 family")
    # bf_t1.py: BFT1_magic = b"\x05PROGRAM"; then _send(radio, b"\x02") -> BFT1_ident = b" BF9100S" (8 bytes),
    # ACK -> ACK; close comms _send(radio, b"\x62") (= b"b")
    programab = Family("PROGRAMa / PROGRAMb", [2400, 4800], [(b"PROGRAMa", 0, 1), (b"PROGRAMb", 0, 1)],
                       ["retevis_rt1", "retevis_rt26", "th_uv8000"], follow_up=_programab_follow_up,
                       label="Retevis RT1 / RT26 family")
    # retevis_rt1.py: magic = [b"PROGRAMa", b"PROGRAMb"], BAUD_RATE = 2400; retevis_rt26.py: the same, BAUD_RATE = 4800
    prom_lin = Family("PROM_LIN", [19200], [(b"PROM_LIN", 0, 1)], ["lt725uv"], exit=b"EXIT", accept=_ack_reply,
                      label="Luiton LT-725UV family")
    # lt725uv.py: radio.pipe.baudrate = 19200; magic = b"PROM_LIN"; ack != b"\x06"; endframe = b"EXIT"
    uv5118 = Family("iRadio UV-5118 binary magic", [9600], [(b"93\x05\x10\x81", 0.75, 1)], ["iradio_uv_5118"],
                    exit=b"93\x05\xee\x5f", accept=_ack_reply, label="iRadio UV-5118 family")
    # iradio_uv_5118.py: magic_enter = b"93" + b"\x05\x10\x81"; magic_exit = b"93" + b"\x05\xEE\x5F"; program_timeout = 0.75
    prmzune = next(f for f in rt21 if f.steps[0][0] == b"PRMZUNE")
    low = [replace(f, name=name + " (DTR/RTS low)", lines_low=True, early=False)
           for f, name in ((rt22, rt22.name), (nc630a, "KYD NC-630A 'PROGRAM'"), (ip620, ip620.name), (rb15, rb15.name),
                           (prmzune, "Retevis RT21 'PRMZUNE'"))]
    return [rt22] + rt21 + [ip620, rb15, ksun, bft1, programab, prom_lin, uv5118] + low


# ---------------------------------------------------------------- runner

def chirp_models_for(modules: list[str], limit: int = 12) -> list[str]:
    """Human-readable CHIRP models implemented by the given driver modules."""
    try:
        from .. import chirp_bridge
        classes = chirp_bridge.chirp_classes()
    except Exception:
        return []
    out = []
    for c in classes:
        if c.__module__.split(".")[-1] in modules:
            out.append(chirp_bridge.chirp_label(c))
    return out[:limit] + ([f"… {len(out) - limit} more"] if len(out) > limit else [])


def chirp_classes_for(modules: list[str]) -> list[type]:
    """Driver classes (chirp_bridge.make_driver) for every CHIRP model of the given modules, in chirp_classes() order."""
    try:
        from .. import chirp_bridge
        classes = chirp_bridge.chirp_classes()
    except Exception:
        return []
    return [chirp_bridge.make_driver(c) for c in classes if c.__module__.split(".")[-1] in modules]


def _lines_low(link: BaseLink) -> None:
    """DTR and RTS low, on a link that has them (AndroidLink, SerialLink); nothing on one without control lines."""
    for name in ("dtr", "rts"):
        if hasattr(link, name):
            setattr(link, name, False)


def _send(link: BaseLink, tx: bytes, byte_gap: float, paced: bool = False,
          before_write: Optional[Callable[[], None]] = None) -> None:
    """Send one frame (per byte with ``byte_gap``, or paced by the radio); ``before_write`` is called right before
    the first byte actually goes out (after a paced pre-read, after the first gap)."""
    def write(data: bytes) -> None:
        nonlocal before_write
        if before_write:
            before_write()
            before_write = None
        link.write(data)
    if paced:
        # tk760.py: "for b in magic: rawrecv(radio, 1); rawsend(radio, bytes([b]))"; once nothing comes in (a silent
        # port) the rest goes out at once instead of waiting a read timeout per byte
        for i in range(len(tx)):
            if not link.read(1):
                write(tx[i:])
                return
            write(tx[i:i + 1])
        return
    if byte_gap <= 0:
        write(tx)
        return
    for i in range(len(tx)):
        time.sleep(byte_gap)
        write(tx[i:i + 1])


def run_family(link: BaseLink, fam: Family, baud: int, on_first_send: Optional[Callable[[], None]] = None) -> ProbeResult:
    """One try of a family at one baud. ``on_first_send`` is called right before its first frame goes out."""
    exchanges: list[tuple[bytes, bytes]] = []
    answered = False
    ok = True
    try:
        if fam.lines_low:
            _lines_low(link)
        if fam.parity:
            _set_line(link, "parity", fam.parity)
        # the early families were validated on real radios without a settle pause and run on every search
        settle = (0.0 if fam.early else SETTLE) if fam.settle is None else fam.settle
        if settle:
            time.sleep(settle)
            link.reset_input()
        for attempt in range(1 + fam.retries):
            if attempt:
                link.write(fam.exit)   # leave whatever state the radio is in, settle, try again
                time.sleep(0.6)
            link.reset_input()
            exchanges = []
            for tx, delay, n in fam.steps:
                _send(link, tx, fam.byte_gap, fam.paced, on_first_send)
                on_first_send = None
                if delay:
                    time.sleep(delay)
                if fam.echo:
                    echoed = link.read(len(tx))
                    if callable(getattr(link, "log", None)):
                        link.log(f"echo: {hexs(echoed)}")
                    if not echoed:   # not even the echo came back: a silent port, no reply to wait for
                        exchanges.append((tx, b""))
                        break
                rx = link.read(n) if n else b""
                exchanges.append((tx, rx))
                if n and not rx:
                    break
            answered = any(rx for _, rx in exchanges)
            if answered:
                break
        text = ""
        if answered and fam.follow_up:
            try:
                text = fam.follow_up(link, exchanges)
                ok = not isinstance(text, FollowUpFailed)
            except Exception as e:  # noqa: BLE001 - keep probing
                text = f"follow-up failed: {e}"
                ok = False
        if answered and fam.exit and _exit_allowed(fam, exchanges, ok):
            link.write(fam.exit)
    except Exception as e:  # noqa: BLE001
        text = f"error: {e}"
        ok = False
    return ProbeResult(fam.name, baud, exchanges, answered, str(text), fam.chirp_modules, ok)


def probe(port: str, bauds: Optional[list[int]] = None, fams: Optional[list[Family]] = None,
          progress: Optional[Callable[[int, int, str], None]] = None,
          link_factory: Optional[Callable[[int], BaseLink]] = None,
          include_chirp_detectors: bool = True, log_dir=None, gap: float = 0.15,
          on_send: Optional[Callable[[str, int], None]] = None) -> list[ProbeResult]:
    """Try every family at each of its bauds; ``gap`` seconds between tries; ``on_send(family name, baud)`` is called
    right before each try's first frame goes out (the camera watcher anchors its timing to it)."""
    fams = fams or families()
    plan = [(f, b) for f in fams for b in f.bauds if not bauds or b in bauds]
    results: list[ProbeResult] = []
    logfile = None
    if log_dir and not link_factory:
        from datetime import datetime
        from pathlib import Path
        Path(log_dir).mkdir(parents=True, exist_ok=True)
        logfile = open(Path(log_dir) / f"serial-probe-{datetime.now():%Y%m%d-%H%M%S}.log", "a", encoding="utf-8")
    for i, (fam, baud) in enumerate(plan, 1):
        if progress:
            progress(i, len(plan), f"{fam.name} @ {baud}")
        link = link_factory(baud) if link_factory else SerialLink(port, baud, timeout=0.4)
        try:
            if logfile:
                link.attach_log(logfile)
            if logfile or getattr(link, "_logfile", None):  # a factory-made link may bring its own log (Android)
                link.log(f"family: {fam.name} @ {baud}")
            first = (lambda name=fam.name, b=baud: on_send(name, b)) if on_send else None
            results.append(run_family(link, fam, baud, on_first_send=first))
        finally:
            link.close()
        time.sleep(gap)
    if logfile:
        logfile.close()
    if include_chirp_detectors and not link_factory:
        try:
            from ..core.registry import _bridge
            b = _bridge()
            dets = b.detector_drivers() if b else []
        except Exception:
            dets = []
        for j, d in enumerate(dets, 1):
            if progress:
                progress(len(plan), len(plan), f"CHIRP detector {d.MODEL}")
            link = SerialLink(port, d.BAUD, timeout=0.6)
            try:
                desc = d(link).identify()
            except Exception:
                desc = None
            finally:
                link.close()
            if desc:
                results.append(ProbeResult(f"CHIRP detector ({d.MODEL})", d.BAUD, [], True, desc, []))
    results.sort(key=lambda r: not r.answered)
    return results


def report(results: list[ProbeResult]) -> str:
    lines = []
    hits = [r for r in results if r.answered]
    if not hits:
        lines.append("The radio answered none of the known handshakes.")
        lines.append("Check: radio on, volume up, plug fully seated, right cable. Then use Capture with the factory software.")
    for r in hits:
        lines.append(r.summary())
        if r.interpretation:
            lines.append(f"         {r.interpretation}")
        models = chirp_models_for(r.chirp_modules)
        if models:
            lines.append("         CHIRP models with this handshake: " + ", ".join(models))
        for tx, rx in r.exchanges[1:]:
            lines.append(f"         {hexs(tx)[:48]:<48} -> {hexs(rx)[:60]}")
    lines.append(f"{len(hits)} of {len(results)} handshakes answered.")
    return "\n".join(lines)
