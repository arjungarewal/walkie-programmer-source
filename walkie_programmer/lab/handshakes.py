"""Every other clone-mode handshake CHIRP knows, as data (lab/probe.py turns each row into a Family).

Table built by reading each CHIRP clone-mode driver module (lib/chirp-android/chirp/drivers) that the probe's own
families did not cover: its "enter programming mode" / identify routine, baud, framing, first reply and exit.

* ``HANDSHAKES``: the host-initiated ones (the PC sends first). One row per distinct byte sequence; rows list every
  module that sends it. Only the entry, the identify step and the driver's own exit are sent: nothing that reads
  memory blocks, writes, or sets anything (left-out parts are said in the row's comment).
* ``EXTRA_MODULES``: modules whose handshake is byte for byte one the probe already sends (added to that family).
* ``NOT_PROBEABLE``: radio-initiated clone modes (the user starts the transfer on the radio) and radios that must be
  put in a special mode by hand first; a probe cannot reach them, the Lab can tell the user what to do instead.

Row keys: name, label, modules, bauds, steps [(frame, delay after sending, bytes to read)], exit (b"" sends none),
and one reply rule:
  reply=("ack",)                    first reply starts with 0x06
  reply=("equals", b)               first reply is exactly b
  reply=("startswith", b)           first reply starts with b
  reply=("contains", b)             b is somewhere in the first reply (echoes and junk before it are fine)
  reply=("at", i, b)                first reply has b at offset i
  ident=dict(ack, cmd, n, prefix, confirm, anywhere)
                                    a follow-up: the first reply starts with (anywhere: contains) ``ack``; send
                                    ``cmd``, read ``n`` bytes that start with ``prefix``; then send ``confirm`` and
                                    read 1 byte (no confirm: stop there)
  follow="tk8180" / "thk20"         a follow-up written for that driver in probe.py
optional framing: echo, byte_gap, paced, parity, settle (as Family's fields).
"""
from __future__ import annotations

ACK = b"\x06"


def _icom_frame(cmd: int, payload: bytes) -> bytes:
    """icf.py IcfFrame.pack: b'\\xfe\\xfe' + struct.pack('BBB', src, dst, cmd) + payload + b'\\xfd' (ADDR_PC 0xEE ->
    ADDR_RADIO 0xEF)."""
    return b"\xfe\xfe\xee\xef" + bytes([cmd]) + payload + b"\xfd"


def _tyt_uv88(model: bytes) -> bytes:
    return b"\xfe\xfe\xee\xef\xe0" + model + b"\xfd"


_ICOM_MODULES = ["ic208", "ic2100", "ic2200", "ic2300", "ic2720", "ic2730", "ic2820", "icf520", "icp7",
                 "icq7", "ict10", "ict70", "ict7h", "ict8", "icv80", "icv86", "icw32", "icx8x", "icx90", "id31", "id51",
                 "id5100", "id51plus", "id800", "id880"]

# The model each TK-x80 driver looks for in the 8-byte ident (they check "in", not a prefix):
# tk280.py: if radio.TYPE not in rid (TYPE = b"P0280", b"P0380", b"M0780", b"M0880"); tk481.py: TYPE = b'PG481',
# b'M0981'; tk760g.py: if not (radio.TYPE in rid.upper()) (TYPE = b"M8680" ... b"P2600", below); tk8102.py:
# modelstr = ident[1:5].decode(); if modelstr != radio.MODEL.split("-")[1] (TK-7102, TK-8102, TK-7108, TK-8108).
_TKX80_TYPES = (b"P0280", b"P0380", b"M0780", b"M0880", b"PG481", b"M0981",
                b"M8680", b"M8620", b"M8600", b"M7680", b"M7620", b"M7600", b"P3880", b"P3780", b"P3720", b"P3700",
                b"P3600", b"P2780", b"P2720", b"P2700", b"P2600", b"7102", b"8102", b"7108", b"8108")

_HA1G_EXIT = b"RDTP\x01" + bytes(7) + b"\x07\x00o\x00\x00\x00\x01\x00\x00\x08\xb7\xff"


def _ha1g(model: bytes) -> bytes:
    """retevis_ha1g.py get_handshake_bytes(self.current_model + " "): get_send_packet_bytes(0, 0, 0, 1,
    model.ljust(41, b'\\x00')) -- RDTP header, <H length, type, code, <H index, <H count, data, CRC16 LE, 0xFF.
    The three packets below are the driver's own output (computed by calling it)."""
    crc = {b"HA1G": b"\xf0\xba", b"HA1UV": b"\x8c\xed", b"Ailunce HA2": b"+\x00"}[model]
    return b"RDTP\x01" + bytes(7) + b"/\x00\x00\x00\x00\x00\x01\x00" + (model + b" ").ljust(41, b"\x00") + crc + b"\xff"


HANDSHAKES: list[dict] = [
    # ------------------------------------------------------------------ Icom (icf.py clone protocol)
    # icf.py get_model_data: send_clone_frame(radio, CMD_CLONE_ID, mdata, raw=True) with _id_query_payload ->
    # b"\x00\x00\x00\x00"; the radio answers one E1 frame with its model. The E2 clone-out that follows in CHIRP
    # starts a memory dump: left out. No exit on download. All at 9600 (icm710, the 4800-baud marine set, is in
    # NOT_PROBEABLE).
    dict(name="Icom clone model query (E0)", label="Icom clone family", modules=_ICOM_MODULES, bauds=[9600],
         steps=[(_icom_frame(0xE0, b"\x00\x00\x00\x00"), 0, 64)], exit=b"", reply=("contains", b"\xfe\xfe\xef\xee\xe1")),
    # ic2730.py IC2730ERadio: BAUD_RATE = 19200; _id_query_with_model = True -> payload model[:3] + b"\x00"
    dict(name="Icom IC-2730E model query (E0 35 98)", label="Icom IC-2730E family", modules=["ic2730"], bauds=[19200],
         steps=[(_icom_frame(0xE0, b"\x35\x98\x00\x00"), 0, 64)], exit=b"", reply=("contains", b"\xfe\xfe\xef\xee\xe1")),

    # ------------------------------------------------------------------ Kenwood
    # tk280.py _open_radio: radio.pipe.parity = "E"; radio.pipe.write(b"PROGRAM") -> ACK; radio.pipe.write(b"\x02")
    # -> 8-byte ident with radio.TYPE (b"P0280"...); exchange_ack; _close_radio: radio.pipe.write(b"E").
    # tk481 (TKx80_Trunked(tk280.KenwoodTKx80)), tk760g (_raw_send(radio, b"PROGRAM"), parity E) and tk8102
    # (send(radio, b"PROGRAM"), parity E) send the same. CHIRP's "P" (firmware) and "O" steps are left out.
    dict(name="Kenwood TK-x80 'PROGRAM' (even parity)", label="Kenwood TK-280 / TK-760G / TK-8102 family",
         modules=["tk280", "tk481", "tk760g", "tk8102"], bauds=[9600], parity="E",
         steps=[(b"PROGRAM", 0, 1)], exit=b"E",
         ident=dict(ack=ACK, cmd=b"\x02", n=8, confirm=ACK, contains=_TKX80_TYPES)),
    # tk690.py: radio.pipe.write(b"PROGRAM"), ack == b"\x06"; radio.pipe.write(b"\x02\x0F"), ident.startswith(TYPE)
    # (b"M0690"...), _handshake; _close_radio b"E"
    dict(name="Kenwood TK-690 'PROGRAM', 02 0F", label="Kenwood TK-690 family", modules=["tk690"], bauds=[9600],
         steps=[(b"PROGRAM", 0, 1)], exit=b"E", ident=dict(ack=ACK, cmd=b"\x02\x0f", n=10, prefix=b"M0", confirm=ACK)),
    # tk760.py open_radio: "Pace the radio's output by sending one byte of the magic string for every 0xFF we get":
    # for b in magic: rawrecv(radio, 1); rawsend(radio, bytes([b])); then "successful if we see ACK anywhere in the
    # response"; rawsend(radio, b"\x02") -> 8-byte ident (b"M0760"...), handshake; b'E' on errors.
    dict(name="Kenwood TK-760 'PROGRAM' paced by the radio", label="Kenwood TK-760 family", modules=["tk760"],
         bauds=[9600], paced=True, steps=[(b"PROGRAM", 0, 16)], exit=b"E",
         ident=dict(ack=ACK, cmd=b"\x02", n=8, prefix=b"M0", confirm=ACK, anywhere=True)),
    # tk8180.py do_ident: send(radio, b'PROGRAM'); if ack != b'\x16'; radio.pipe.baudrate = 19200; ack == b'\x06';
    # radio.pipe.write(b'\x02') -> 8-byte ident; ACK/ACK; exit b'E'. tk8160 calls tk8180.do_ident (then b'hRDA',
    # left out); nx800 the same entry, 48-byte ident b'MNX 0800' (its XOR-key step b'\xb2\x06' is left out).
    dict(name="Kenwood TK-8180 'PROGRAM', SYN, 19200", label="Kenwood TK-8180 / NX-800 family",
         modules=["tk8180", "tk8160", "nx800"], bauds=[9600], steps=[(b"PROGRAM", 0, 1)], exit=b"E", follow="tk8180"),
    # thk20.py: pipe.write(b'$AMAPRG') -> b'&'; pipe.baudrate = 19200 -> SYN 0x16; pipe.write(b'\x12') -> 44-byte
    # ident with b'TH-K20'; pipe.write(bytes([_key_byte(ident), SYN])) -> SYN; exit self._send(b'U') = 0x55 ^ 0x41 (plain U before a key).
    dict(name="Kenwood TH-K20 '$AMAPRG'", label="Kenwood TH-K20 family", modules=["thk20"], bauds=[9600],
         steps=[(b"$AMAPRG", 0, 1)], exit=b"", follow="thk20"),   # the follow-up sends the exit (keyed or plain U)
    # ------------------------------------------------------------------ Alinco
    # alinco.py _identify: self._send(b"%s\r\n" % self._model) (write, then read back len(data): the echo);
    # resp = self._read(6); if resp.strip() == b"OK"; exit self._send(b"AL~E\r\n"). _model per class: DR03/DR135
    # b"DR135", DR06/DR435 b"DR435", DR235 b"DR235", DJ596 b"DJ596", JT220M b"DR136", DJ175 b"DJ175". The DJ-G7
    # (b"AL~DJ-G7EG\r\n" at 57600) needs "Press and release PTT 3 times while holding MONI key" first: not probed.
] + [
    dict(name=f"Alinco '{m.decode()}'", label="Alinco DR-135 family", modules=["alinco"], bauds=[9600], echo=True,
         steps=[(m + b"\r\n", 0, 6)], exit=b"AL~E\r\n", reply=("contains", b"OK"))
    for m in (b"DR135", b"DR435", b"DR235", b"DJ596", b"DR136", b"DJ175")
] + [
    # alinco_dr735t.py: command = b"AL~WHO\r\n" (echo read back) -> b"DR735TN" / b"DR735TE"; no exit on download
    dict(name="Alinco DR-735 'AL~WHO'", label="Alinco DR-735 family", modules=["alinco_dr735t"], bauds=[38400],
         echo=True, steps=[(b"AL~WHO\r\n", 0, 9)], exit=b"", reply=("contains", b"DR735")),

    # ------------------------------------------------------------------ AnyTone-style PROGRAM -> QX 06
    # anytone_ht.py _ident: _echo_write(radio, b"PROGRAM") -> b"QX\x06"; exit b"END". anytone_iii.py and
    # retevis_rt98.py read the echo first (_echo_write reads len(data)); anytone778uv.py send_serial_command strips
    # the echo; th9000.py _enter_program tries b"PROGRA:" then b"PROGRAM" for b"QX\x06". Reading 10 bytes and
    # looking for QX 06 anywhere covers echo and no echo in one try.
    dict(name="AnyTone 'PROGRAM' -> QX", label="AnyTone / Retevis RT98 family",
         modules=["anytone778uv", "anytone_ht", "anytone_iii", "retevis_rt98", "th9000"], bauds=[9600],
         steps=[(b"PROGRAM", 0, 10)], exit=b"END", reply=("contains", b"QX\x06")),
    dict(name="Luiton TH-9000D Plus 'PROGRA:'", label="TYT / Luiton TH-9000 family", modules=["th9000"],
         bauds=[9600], steps=[(b"PROGRA:", 0, 10)], exit=b"END", reply=("contains", b"QX\x06")),
    # retevis_ra25.py: BAUD_RATE = 115200; b'PROGRAM' -> b'\x06'; b'\x02' -> 16 bytes '>x7ss4s3x'; exit b'END'
    dict(name="Retevis RA25 'PROGRAM' at 115200", label="Retevis RA25 / AnyTone 779UV family",
         modules=["retevis_ra25"], bauds=[115200], steps=[(b"PROGRAM", 0, 1)], exit=b"END",
         ident=dict(ack=ACK, cmd=b"\x02", n=16, prefix=b"", confirm=b"")),

    # ------------------------------------------------------------------ 02 + PROGRA-like magics, then an ident
    # puxing.py _puxing_prep: radio.pipe.write(b"\x02PROGRA") -> ACK; b"M\x02" -> 8-byte ident; b"\x06" -> ACK.
    # fd268.py do_magic sends magic = "\x02PROGRA" one byte per write without pauses, then "M", "\x02": same bytes.
    dict(name="Puxing PX-777 '02 PROGRA', 'M 02'", label="Puxing PX-777 / Feidaxin FD-268 family",
         modules=["puxing", "fd268"], bauds=[9600], steps=[(b"\x02PROGRA", 0, 1)], exit=b"",
         ident=dict(ack=ACK, cmd=b"M\x02", n=8, prefix=b"", confirm=ACK)),
    # puxing.py puxing_2r_prep: radio.pipe.write(b"PROGRAM\x02") -> ACK; radio.pipe.write(ack); ident = read(16)
    dict(name="Puxing PX-2R 'PROGRAM 02'", label="Puxing PX-2R family", modules=["puxing"], bauds=[9600],
         steps=[(b"PROGRAM\x02", 0, 1)], exit=b"", ident=dict(ack=ACK, cmd=ACK, n=16, prefix=b"", confirm=b"")),
    # th9800.py: radio.pipe.write(b"\x02PROGRA") -> b"A"; b"M\x02" -> 16; b"A" -> b"A"; exit radio.pipe.write(b"ENDR")
    dict(name="TYT TH-9800 '02 PROGRA' -> A", label="TYT TH-9800 family", modules=["th9800"], bauds=[38400],
         steps=[(b"\x02PROGRA", 0, 1)], exit=b"ENDR",   # loose: th9800.py checks no model string (15 or 16 bytes)
         ident=dict(ack=b"A", cmd=b"M\x02", n=16, min_n=15, prefix=b"", confirm=b"A")),
    # th7800.py: radio.pipe.write(b"\x02SPECPR") -> b"A"; b"G\x02" -> 16; b"A" -> b"A"; exit radio.pipe.write(b"ENDR")
    dict(name="TYT TH-7800 '02 SPECPR' -> A", label="TYT TH-7800 family", modules=["th7800"], bauds=[38400],
         steps=[(b"\x02SPECPR", 0, 1)], exit=b"ENDR", ident=dict(ack=b"A", cmd=b"G\x02", n=16, prefix=b"", confirm=b"A")),
    # th_uvf8d.py: radio.pipe.write(b"\x02PROGRAM") -> b"PG"; b"\x02" -> 32; b"A" -> b"A"; exit b"ENDR"
    dict(name="TYT TH-UVF8D '02 PROGRAM' -> PG", label="TYT TH-UVF8D family", modules=["th_uvf8d"], bauds=[9600],
         steps=[(b"\x02PROGRAM", 0, 2)], exit=b"ENDR", ident=dict(ack=b"PG", cmd=b"\x02", n=32, prefix=b"", confirm=b"A")),
    # th350.py do_ident: radio.pipe.write(b"\x05TROGRAM") -> ACK; b"\x02" -> ident starting b'HKT511'; ACK -> ACK
    dict(name="Baofeng TH-350 '05 TROGRAM'", label="TYT TH-350 family", modules=["th350"], bauds=[9600],
         steps=[(b"\x05TROGRAM", 0, 1)], exit=b"", ident=dict(ack=ACK, cmd=b"\x02", n=8, prefix=b"HKT511", confirm=ACK)),
    # br3.py: CLONE_MAGIC = b"\x02PYNCRAM" -> ACK; b"\x02" -> ident starting b"P3107"; ACK -> ACK.
    # tdxone_tdq8a.py: MSTRING_TDQ8A = "\x02PYNCRAM", the same exchange.
    dict(name="BR-3 / TD-Q8A '02 PYNCRAM'", label="Baofeng BR-3 / TDXone TD-Q8A family", modules=["br3", "tdxone_tdq8a"],
         bauds=[9600], steps=[(b"\x02PYNCRAM", 0, 1)], exit=b"",
         ident=dict(ack=ACK, cmd=b"\x02", n=8, prefix=b"P3107", confirm=ACK)),
    # tg_uv2p.py: radio.pipe.write(b"\x02PnOGdAM") -> ACK; b"\x4D\x02" -> ident starting b'P5555'; ACK -> ACK
    # (the driver sets 2 stop bits; one stop bit sent is read the same by a UART expecting two)
    dict(name="Quansheng TG-UV2+ '02 PnOGdAM', 'M 02'", label="Quansheng TG-UV2 Plus family", modules=["tg_uv2p"],
         bauds=[9600], steps=[(b"\x02PnOGdAM", 0, 1)], exit=b"",
         ident=dict(ack=ACK, cmd=b"M\x02", n=8, prefix=b"P5555", confirm=ACK)),
    # hg_uv98.py: parity "E"; send(radio, b"NiNHSG0N") -> ACK; b"\x02" -> b"P3107\0\0\0"; ACK -> ACK; exit b"\x45"
    dict(name="HG-UV98 'NiNHSG0N' (even parity)", label="HG-UV98 family", modules=["hg_uv98"], bauds=[9600],
         parity="E", steps=[(b"NiNHSG0N", 0, 1)], exit=b"E",
         ident=dict(ack=ACK, cmd=b"\x02", n=8, prefix=b"P3107", confirm=ACK)),
    # boblov_x3plus.py: CMD_PROGRAM_ENTER = '.VKOGRAM' (the radio echoes every write), sleep 0.5 -> ACK; '\x02' ->
    # ident starting 'SMP558'; ACK -> ACK; exit '\x62'
    dict(name="Boblov X3 Plus '.VKOGRAM' with echo", label="Boblov X3 Plus family", modules=["boblov_x3plus"],
         bauds=[9600], echo=True, steps=[(b".VKOGRAM", 0.5, 1)], exit=b"b",
         ident=dict(ack=ACK, cmd=b"\x02", n=8, prefix=b"SMP558", confirm=ACK)),
    # bjuv55.py: _idents = [b"\x50\xBB\xDD\x55\x63\x98\x4D"]; uv5r.py _do_ident writes the magic one byte at a time
    # with time.sleep(0.01), ACK; 0x02 -> ident; ACK -> ACK
    dict(name="Baofeng BJ-UV55 binary magic per byte", label="Baofeng BJ-UV55 family", modules=["bjuv55"], bauds=[9600],
         byte_gap=0.01, steps=[(b"\x50\xbb\xdd\x55\x63\x98\x4d", 0, 1)], exit=b"",
         ident=dict(ack=ACK, cmd=b"\x02", n=8, prefix=b"", confirm=ACK)),
    # baofeng_common.py _do_ident: serial.write(magic) -> ACK; b"\x02" -> _fw_ver_start bytes starting b"\xaa";
    # ACK -> ACK. uv5x3.py UV5X3: _magic = [MSTRING_UV5X3] b"\x50\x0D\x0C\x20\x16\x03\x28", 14-byte ident;
    # MTCUV5R3Radio b"\x50\x0D\x0C\x20\x17\x09\x19"; uv6r.py: b"\x50\xBB\xFF\x20\x14\x11\x22", 8-byte ident
    dict(name="Baofeng UV-5X3 binary magic", label="Baofeng UV-5X3 family", modules=["uv5x3"], bauds=[9600],
         steps=[(b"\x50\x0d\x0c\x20\x16\x03\x28", 0, 1)], exit=b"",
         ident=dict(ack=ACK, cmd=b"\x02", n=14, prefix=b"\xaa", confirm=ACK)),
    dict(name="MTC UV-5R-3 binary magic", label="Baofeng UV-5X3 family", modules=["uv5x3"], bauds=[9600],
         steps=[(b"\x50\x0d\x0c\x20\x17\x09\x19", 0, 1)], exit=b"",
         ident=dict(ack=ACK, cmd=b"\x02", n=14, prefix=b"\xaa", confirm=ACK)),
    dict(name="Baofeng UV-6R binary magic", label="Baofeng UV-6R family", modules=["uv6r"], bauds=[9600],
         steps=[(b"\x50\xbb\xff\x20\x14\x11\x22", 0, 1)], exit=b"",
         ident=dict(ack=ACK, cmd=b"\x02", n=8, prefix=b"\xaa", confirm=ACK)),

    # ------------------------------------------------------------------ iRadio binary magics (iradio_common.py)
    # Loose (an ACK only), as in the drivers: iradio_common enter_programming_mode checks nothing more.
    # iradio_uv_5118plus.py: magic_enter = b"58" + b"\x05\x10\x82"; magic_exit = b"58" + b"\x05\xEE\x60" (115200,
    # read timeout 0.25)
    dict(name="iRadio UV-5118plus binary magic", label="iRadio UV-5118plus family", modules=["iradio_uv_5118plus"],
         bauds=[115200], steps=[(b"58\x05\x10\x82", 0.25, 1)], exit=b"58\x05\xee\x60", reply=("ack",)),
    # radtel_rt880g.py: magic_enter = b"4R" + b"\x05\x10\x9b"; magic_exit = b"4R" + b"\x05\xEE\x79"
    dict(name="Radtel RT-880G binary magic", label="Radtel RT-880G family", modules=["radtel_rt880g"],
         bauds=[115200], steps=[(b"4R\x05\x10\x9b", 0.25, 1)], exit=b"4R\x05\xee\x79", reply=("ack",)),

    # ------------------------------------------------------------------ framed binary protocols
    # d9000.py: TX_CONNECT = bytes([0x02, 0x23, 0xE0, 0xFB, 0x03]) -> b'\x02ACK\x03'; TX_FINISH = bytes([0x02, 0x23,
    # 0xE7, 0xF4, 0x03]) (19200, DTR and RTS high: the link's default)
    dict(name="D9000 STX connect frame", label="Jetstream / Radioddity D9000 family", modules=["d9000"], bauds=[19200],
         steps=[(b"\x02\x23\xe0\xfb\x03", 0, 5)], exit=b"\x02\x23\xe7\xf4\x03", reply=("equals", b"\x02ACK\x03")),
    # bj9900.py: msg = struct.pack(">4sHH", b"READ", addr, blocksize) -- the first frame is a read of 0x30 bytes at
    # 0x0400 (no handshake at all); the radio needs the cable on its head connector ("Remove front head"). A read,
    # not a write: the one block-read frame the probe sends (exempt in the no-reads test). 48 bytes that are not
    # all one value: an idle 0xFF stream is not an answer.
    dict(name="BJ-9900 'READ' head frame", label="Baojie BJ-9900 family", modules=["bj9900"], bauds=[115200],
         steps=[(b"READ\x04\x00\x00\x30", 0, 48)], exit=b"", reply=("varied", 48)),
] + [
    # Wouxun record protocol: _write_record(CMD_ID) -> [start, 0x80, 0xFF, 0x00, checksum (encrypted)]; the radio
    # answers a record with the same start byte; CMD_END (0x81) is each driver's exit. The frames are the drivers'
    # own output (computed by calling _write_record on each class). kguv920pa sleeps 0.6 s before reading.
    dict(name=f"Wouxun record ID {name}", label="Wouxun KG-UV8D / KG-935G family", modules=mods, bauds=[19200],
         steps=[(ident, delay, 4)], exit=end, reply=("startswith", ident[:1]))
    for name, mods, ident, end, delay in (
        ("7D (KG-UV8D)", ["kguv8d"], b"\x7d\x80\xff\x00\x7f", b"\x7d\x81\xff\x00\x80", 0),     # kguv8d.py
        ("7B (KG-UV8E)", ["kguv8e"], b"\x7b\x80\xff\x00\x28", b"\x7b\x81\xff\x00\xd7", 0),     # kguv8e.py
        ("78 (KG-WV50)", ["kgwv50"], b"\x78\x80\xff\x00\x28", b"\x78\x81\xff\x00\xd7", 0),     # kgwv50.py
        ("7A (KG-UV8D Plus)", ["kguv8dplus"], b"\x7a\x80\xff\x00\x28", b"\x7a\x81\xff\x00\xd7", 0),  # kguv8dplus.py
        ("7C (KG-935G)", ["kg935g"], b"\x7c\x80\xff\x00\x28", b"\x7c\x81\xff\x00\xd7", 0),     # kg935g.py KG935GRadio
        ("79 (KG-XS20G)", ["kg935g"], b"\x79\x80\xff\x00\x28", b"\x79\x81\xff\x00\xd7", 0),    # kg935g.py KGXS20HRadio
        ("DA (KG-UV980P)", ["kguv980p"], b"\xda\x80\xff\x00\x58", b"\xda\x81\xff\x00\x57", 0),  # kguv980p.py
        ("7E (KG-UV920P-A)", ["kguv920pa"], b"\x7e\x80\xff\x00\x0f", b"\x7e\x81\xff\x00\x00", 0.6),  # kguv920pa.py
        ("7D 5D (KG-UV9D Plus)", ["kguv9dplus"], b"\x7d\x80\xff\x00\x5d", b"\x7d\x81\xff\x00\x52", 0),  # kguv9dplus.py
    )
] + [
    # wouxun.py _identify: for each of _querymodels: self.pipe.write(query) -> 9 bytes, resp[2:8] == b"KG669V";
    # then b"\x02\x06" -> ACK (left out: the first reply already names it). KGUVD1P: (b"HiWOUXUN\x02",
    # b"PROGUV6X\x02"); KGUV6D: (b"HiWXUVD1\x02", b"HiKGUVD1\x02"); KG816 / KG818 / KG805G: (b"HiWOUXUN\x02",)
    dict(name=f"Wouxun '{q[:-1].decode()}'", label="Wouxun KG-UVD1P family", modules=["wouxun"], bauds=[9600],
         steps=[(q, 0, 9)], exit=b"", reply=("at", 2, b"KG669V"))
    for q in (b"HiWOUXUN\x02", b"PROGUV6X\x02", b"HiWXUVD1\x02", b"HiKGUVD1\x02")
] + [
    # leixen.py: send(radio, b"\x02\x06LEIXEN\x17") -> b"\x06\x06leixen\x13"; finish b"\x64\x01\x6F\x0A"
    dict(name="Leixen 'LEIXEN' frame", label="Leixen VV-898 family", modules=["leixen"], bauds=[9600],
         steps=[(b"\x02\x06LEIXEN\x17", 0, 9)], exit=b"\x64\x01\x6f\x0a", reply=("equals", b"\x06\x06leixen\x13")),
    # puxing_px888k.py: HANDSHAKE_OUT = b'XONLINE' -> b'PX888D\x00\xff'; exit b'E'
    dict(name="Puxing PX-888K 'XONLINE'", label="Puxing PX-888K family", modules=["puxing_px888k"], bauds=[9600],
         steps=[(b"XONLINE", 0, 8)], exit=b"E", reply=("equals", b"PX888D\x00\xff")),
    # radioddity_r2.py: serial.write(CMD_STX); magic = b"TYOGRAM" one byte per write -> ACK; 0x02 -> 8-byte ident;
    # ACK -> ACK; exit CMD_ACK. (The 0x05 password query is left out.)
    dict(name="Radioddity R2 '02', 'TYOGRAM'", label="Radioddity R2 / Retevis RT24 family", modules=["radioddity_r2"],
         bauds=[9600], steps=[(b"\x02", 0, 0), (b"TYOGRAM", 0, 1)], exit=ACK,   # ident starts 06 or 53 (driver check)
         ident=dict(ack=ACK, cmd=b"\x02", n=8, prefix=(b"\x06", b"\x53"), confirm=ACK)),
    # thuv1f.py: radio.pipe.write(b"PROG333") -> ACK; b"\x02" -> 16; ACK -> ACK; exit b"\x45"
    dict(name="TYT TH-UV1F 'PROG333'", label="TYT TH-UV1F family", modules=["thuv1f"], bauds=[9600],
         steps=[(b"PROG333", 0, 1)], exit=b"E", ident=dict(ack=ACK, cmd=b"\x02", n=16, prefix=b"", confirm=ACK)),
    # retevis_rt23.py: magic = b"PROIUAM", time.sleep(0.005) before each byte -> ACK; 0x02 -> b"P31183..."; exit b"E"
    dict(name="Retevis RT23 'PROIUAM' per byte", label="Retevis RT23 family", modules=["retevis_rt23"], bauds=[9600],
         byte_gap=0.005, steps=[(b"PROIUAM", 0, 1)], exit=b"E",
         ident=dict(ack=ACK, cmd=b"\x02", n=8, prefix=b"P31183", confirm=ACK)),
] + [
    # tdh8.py: TD_H8 = b'PVOJH\x1c\x14', TD_H3 = b'PVOJH\x5c\x14', RT_730 = b'PGOJH\xc3D', TD_H8_G3 = b'PVOJH<\x14'
    # (38400): magic -> ACK; 0x02 -> 8 (or 12) bytes; ACK -> ACK; no exit on download
    dict(name=f"TIDRADIO {label} magic", label="TIDRADIO TD-H8 family", modules=["tdh8"], bauds=[38400],
         steps=[(m, 0, 1)], exit=b"", ident=dict(ack=ACK, cmd=b"\x02", n=8, prefix=b"P3118", confirm=ACK))
    # tdh8.py _do_ident reads at most 8 bytes (for i in range(1, 9), stopping at 0xDD), so its 12-byte branch never
    # runs; every class's ident_mode starts P3118: b'P31183\xff\xff' (TD-H8, TD-H3, RT-730, 3rd gen), b'P31185\xff\xff'
    # (the three HAM classes), b'P31184\xff\xff' (the three GMRS classes)
    for label, m in (("TD-H8", b"PVOJH\x1c\x14"), ("TD-H3", b"PVOJH\x5c\x14"), ("RT-730", b"PGOJH\xc3D"),
                     ("TD-H8 3rd gen", b"PVOJH<\x14"))
] + [
    # tdm11.py: _magic = b'STD-M11-' / b'STD-M12\xff' / b'STD-M11\xff' -> CMD_ACK = b'A'; exit b'E'. (The null
    # password b'\xff' * 6 that follows is left out.)
    dict(name=f"TIDRADIO TD-M11 {m!r}", label="TIDRADIO TD-M11 family", modules=["tdm11"], bauds=[9600],
         steps=[(m, 0, 1)], exit=b"E", reply=("equals", b"A"))
    for m in (b"STD-M11-", b"STD-M12\xff", b"STD-M11\xff")
] + [
    # rh5r_v2.py: radio.pipe.write(b"PGM2015") -> b"\x06\x30"; exit b"E"
    dict(name="Rugged RH5R V2 'PGM2015'", label="Rugged RH5R V2 family", modules=["rh5r_v2"], bauds=[9600],
         steps=[(b"PGM2015", 0, 2)], exit=b"E", reply=("equals", b"\x06\x30")),
    # retevis_rt87.py: _MAGIC = b"PGM2017", the echo b"PGM2017" then b"\x06\x30"; exit b"E"
    dict(name="Retevis RT87 'PGM2017' with echo", label="Retevis RT87 family", modules=["retevis_rt87"], bauds=[9600],
         echo=True, steps=[(b"PGM2017", 0, 2)], exit=b"E", reply=("equals", b"\x06\x30")),
    # retevis_rt76p.py: _magic = b"PROGROMCD2U" -> ACK; b"F" -> b"\x01\x36\x01\x74\x04\x00\x05\x20"; exit b"E"
    dict(name="Retevis RT76P 'PROGROMCD2U'", label="Retevis RT76P family", modules=["retevis_rt76p"], bauds=[9600],
         steps=[(b"PROGROMCD2U", 0, 1)], exit=b"E",
         ident=dict(ack=ACK, cmd=b"F", n=8, prefix=b"\x01\x36\x01\x74", confirm=b"")),
    # retevis_c2.py: _read_block(radio, CMD_IDENT, 0x00, 0x00) -> _make_frame(bytes([0x01, 0x01, 0, 0])): STX,
    # DLE-escaped payload + sum8, ETX (the driver's own output); the reply must be a frame with a good checksum whose
    # payload[1:4] is 01 00 00 (_read_block: resp[1:4] != payload[1:4]); no exit on download
    dict(name="Retevis C2 STX ident frame", label="Retevis C2 family", modules=["retevis_c2"], bauds=[115200],
         steps=[(b"\x02\x01\x01\x10\x13\x10\x13\x10\x01\x03", 0.5, 64)], exit=b"", reply=("c2",)),
    # vgc.py: magic = b"V66LINK" -> IDENT = b"VGC6600MD"; exit b"\x45"
    dict(name="VGC 'V66LINK'", label="VGC / BTECH UV-50X3 family", modules=["vgc"], bauds=[115200],
         steps=[(b"V66LINK", 0, 9)], exit=b"E", reply=("equals", b"VGC6600MD")),
] + [
    # th_uv88.py _do_ident: _rawsend(radio, radio._magic0) = b"\xFE\xFE\xEE\xEF\xE0" + model + b"\xFD" -> 36 bytes
    # starting _fingerprint = b"\xFE\xFE\xEF\xEE\xE1" + model; _exit_program_mode sends _magic5 (E5). (BAUDRATE
    # 57600.) The E2 "read mode" step is left out.
    dict(name=f"TYT TH-UV88 E0 '{m.decode()}'", label="TYT TH-UV88 / Retevis RT85 family", modules=["th_uv88"],
         bauds=[57600], steps=[(_tyt_uv88(m), 0, 36)], exit=b"\xfe\xfe\xee\xef\xe5" + m + b"\xfd",
         reply=("startswith", b"\xfe\xfe\xef\xee\xe1" + m))
    for m in (b"UV88", b"UV99", b"UV78", b"UV29", b"UV98")
] + [
    # tyt_uvl15w.py _identify: _command(radio, CMD_INFO, MODEL_ID, expect=CMD_INFO_RESP) -> frame b'\xfe\xfe\xee\xef
    # \xe0' + escaped(b"UVL-15W" + LRC) + b'\xfd' (the driver's own _make_frame output); the reply's escaped payload
    # starts with UVL-15W. READ START is left out (its range "can make the radio erase the flash sector" when wrong),
    # and so is FINISH (it reboots the radio and closes a read that never started). Not a duplicate of the Icom or
    # TH-UV88 E0 frames: same FE FE EE EF E0 header, but the escaped b"UVL-15W" payload at 115200.
    dict(name="TYT UVL-15W INFO frame", label="TYT UVL-15W family", modules=["tyt_uvl15w"], bauds=[115200],
         steps=[(b"\xfe\xfe\xee\xef\xe0\xd5\xd6\xcc\xad\xb1\xb5\xd7\x9f\xfd", 0, 64)], exit=b"",
         reply=("contains", b"\xd5\xd6\xcc\xad\xb1\xb5\xd7")),
] + [
    # retevis_ha1g.py handshake: serial.write(get_handshake_bytes(self.current_model + " ")), up to 1047 bytes back,
    # a packet starting RDTP; exit_programming_mode "exiting read/write mode and reboot radio" (reboot_sign = 111,
    # data b'\x00'): the driver's only way out of programming mode, sent after it answered. current_model: HA1G,
    # HA1UV (HA1UV class), "Ailunce HA2" (retevis_ha2.py)
    dict(name=f"Retevis {m.decode()} RDTP handshake", label="Retevis HA1G / Ailunce HA2 family",
         modules=["retevis_ha1g", "retevis_ha2"], bauds=[115200], steps=[(_ha1g(m), 0, 64)], exit=_HA1G_EXIT,
         reply=("rdtp",))   # the reboot goes out only after validate_connection_handshake's checks passed
    for m in (b"HA1G", b"HA1UV", b"Ailunce HA2")
] + [
    # tk11.py do_download: encapsulate_message(CONNECTION_REQUEST) (the driver's own output) -> 64 bytes framed
    # AB CD ... DC BA; no exit on download
    dict(name="TK11 connect request", label="Quansheng TK11 family", modules=["tk11"], bauds=[38400],
         steps=[(b"\xab\xcd\x08\x00\xe2m\x10\xe6+\x91\r@Du\xdc\xba", 0, 64)], exit=b"", reply=("startswith", b"\xab\xcd")),
]


# Modules whose handshake is exactly one the probe's own families already send: added to that family.
EXTRA_MODULES: dict[str, list[str]] = {
    # tk270.py: magic = b"PROGRAM" -> ACK; rawsend(radio, b"\x02") -> 8; handshake ACK/ACK (no exit; the family's E
    # is the other PROGRAM drivers' exit). tk3140.py: b'PROGRAM' -> ACK, b'\x02' -> 8 == _model, ACK/ACK, exit b'E'
    # (8N2: one stop bit is read the same). retevis_rt97s.py: pipe.write(b"PROGRAM") -> ACK, b"\x02" -> b"P3118...",
    # ACK/ACK (then b"\x07" -> b"\x4e"), exit b"E".
    "PROGRAM string 'PROGRAM'": ["tk270", "tk3140", "retevis_rt97s"],
    # baofeng_uv3r.py: radio.pipe.write(b"\x05PROGRAM") -> ACK, 0x02 -> 8, ACK/ACK; uvb5.py: the same (ident
    # b'HKT511...'). Neither sends an exit; bf_t1's b"b" is the family's.
    "BF-T1 '05 PROGRAM'": ["baofeng_uv3r", "uvb5"],
    # thd72.py / thd74.py _detect_baud: self.command("ID") = b"ID\r", reply "ID ..." (9600..57600); tmd710.py via
    # kenwood_live get_id (4800..9600); tmd750.py: b"ID\r" -> "ID TM-D750" at 115200 (the family gets 115200).
    # Their "0M PROGRAM" clone entry is left out: the ID answer already names the radio.
    "Kenwood/AnyTone live 'ID'": ["thd72", "thd74", "tmd710", "tmd750"],
    # uvk5_cn.py / uvk5_egzumer.py subclass uvk5.UVK5RadioBase: the same _sayhello at 38400
    "Quansheng UV-K5 hello": ["uvk5_cn", "uvk5_egzumer"],
    # radtel_rt620.py (_fingerprint b"\x06PROGR6F"), radioddity_gm30.py (b'P13GMRS'), baofeng_dm32uv.py (b'DP570UV'):
    # PSEARCH -> 06 + model, the bytes the UV-17 PSEARCH family already sends; its follow-up names these three
    "UV-17Pro family 'PSEARCH'": ["radtel_rt620", "radioddity_gm30", "baofeng_dm32uv"],
    # th_uv3r.py tyt_uv3r_prep: radio.pipe.write(b"PROGRAMa") -> ACK at 2400 (th_uv3r25 reuses it): the PROGRAMa /
    # PROGRAMb family's follow-up accepts an ACK to PROGRAMa with silence to PROGRAMb
    "PROGRAMa / PROGRAMb": ["th_uv3r", "th_uv3r25"],
}


_YAESU = "radio-initiated Yaesu clone: CHIRP only reads; the user presses the radio's send key after clicking OK"

# Modules the probe cannot reach: the radio sends first, or must be put in a special mode by hand.
NOT_PROBEABLE: dict[str, str] = {
    **{m: _YAESU for m in (
        "ft1500m", "ft1802", "ft1d", "ft2d", "ft70", "ftm3200d", "ftm7250d", "vx2", "vx3", "vx5", "vx6", "vx7",
        "vx8", "ft50", "vx1", "ft8100")},   # yaesu_clone.py __clone_in: read first, ACK after each block
    "ft2800": _YAESU + " (ft2800.py _download waits for an 8-byte ID block)",
    "ft2900": _YAESU + " (ft2900.py waits for the 10-byte ID)",
    "ft60": _YAESU + " (ft60.py: 'hold the [PTT] switch for one second to send image')",
    "ft7100": _YAESU + " (ft7100.py waits for 'Vartex Standard AH003M M-Map V04')",
    "ft7800": _YAESU + " (ft7800.py FTx800 _download reads the radio's header first)",
    "vx170": _YAESU + " (vx170.py reuses ft7800's _download)",
    "vx150": _YAESU + " (vx150.py copies ft7800's _download)",
    "ft8000r": _YAESU + " (ft8000r.py: 'Yaesu requires the operator to start the transfer')",
    "ft817": _YAESU + " (ft817.py _clone_in reads the first block first)",
    "ft818": _YAESU + " (ft818.py reuses ft817)",
    "ft857": _YAESU + " (ft857.py reuses ft817)",
    "ft450d": _YAESU + " (ft450d.py _clone_in reads the first block first)",
    "ft90": _YAESU + " (ft90.py _clone_in reads the first block first)",
    "ftm300d": _YAESU + " (ftm300d.py: 'on the radio select OK and press the DIAL knob')",
    "ftm150": _YAESU + " (ftm150.py reuses ftm300d._clone_in)",
    "ftm350": _YAESU + " (ftm350.py _clone_in reads 131-byte frames first)",
    "hf90": "Q-MAC HF-90: the user holds CHAN UP and CHAN DOWN until 'RS-232' shows before CHIRP sends anything",
    "ap510": "AP510 APRS tracker: answers SETUP only while it powers on ('Power on AP510 now, waiting')",
    "icm710": "Icom IC-M710: a 4800 baud marine HF set (icm710.py BAUD_RATE = 4800), not a K1-plug radio",
    "ts480": "Kenwood TS-480: an HF CAT transceiver (live 'ID;' commands), never on a K1 cable",
    "ts590": "Kenwood TS-590: an HF CAT transceiver (live 'ID;' commands), never on a K1 cable",
}
