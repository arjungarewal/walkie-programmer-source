import json
from pathlib import Path

from walkie_programmer.core.channel import Channel, Tone
from walkie_programmer.core.driver import RadioImage
from walkie_programmer.core.link import BaseLink, FakeLink
from walkie_programmer.drivers.baofeng_888sd import Baofeng888SD, PROBE, password_for
from walkie_programmer.lab import declarative, finder, probe, replay, trace

FIX = Path(__file__).parent / "fixtures"
FACTORY = (FIX / "bf888sd_factory.bin").read_bytes()
READ_LOG = FIX / "bf888sd_read_session.log"
WRITE_LOG = FIX / "bf888sd_write_session.log"


# --- trace -----------------------------------------------------------------

def test_parse_our_log_and_group_exchanges():
    frames = trace.load(READ_LOG)
    assert frames[0].d == "W" and frames[0].data == PROBE and frames[1].data == b"\x00\x01\x02\x18"
    ex = trace.exchanges(frames)
    assert ex[0].tx == PROBE and ex[0].rx == b"\x00\x01\x02\x18"
    assert len(ex) == 111 and ex[-1].tx == b"E" and ex[-1].rx == b""


def test_parse_chirp_trace_merges_continuations():
    frames = trace.load(FIX / "chirp_trace_sample.txt")
    assert frames[0].data == b"PROGRAMBFNORMALU" and frames[1].data == b"\x06"
    big = [f for f in frames if f.d == "R" and len(f.data) == 68]
    assert big and big[0].data[:4] == b"R\x00\x00\x40"


def test_proxy_style_split_writes_are_merged_but_pauses_kept():
    frames = [trace.Frame(0.000, "W", b"\x52"), trace.Frame(0.004, "W", b"\x00\x10"), trace.Frame(0.009, "W", b"\x08"),
              trace.Frame(0.040, "R", b"\x08\x10"), trace.Frame(0.045, "R", b"\x00\x52" + b"\x11" * 8),
              trace.Frame(0.100, "W", b"\x02"), trace.Frame(0.210, "W", b"PROGRAM"), trace.Frame(0.230, "R", b"\x06")]
    ex = trace.exchanges(frames)
    assert [e.tx for e in ex] == [b"R\x00\x10\x08", b"\x02", b"PROGRAM"]
    assert ex[0].rx == b"\x08\x10\x00R" + b"\x11" * 8 and ex[1].rx == b"" and ex[2].rx == b"\x06"


def test_real_proxy_capture_assembles_to_factory_image():
    # recorded through com0com (COM10 <-> COM11) with the proxy bridging to the radio
    session = trace.exchanges(trace.load(FIX / "bf888sd_proxy_capture.log"))
    img, blocks, how = replay.assemble_image(session)
    assert img == FACTORY and len(blocks) >= 50 and len(session) == 111


def test_trace_round_trip(tmp_path):
    frames = trace.load(READ_LOG)
    p = tmp_path / "t.log"
    trace.save(p, frames)
    assert [(f.d, f.data) for f in trace.load(p)] == [(f.d, f.data) for f in frames]


# --- replay ----------------------------------------------------------------

def test_assemble_image_from_real_read_session():
    img, blocks, how = replay.assemble_image(trace.exchanges(trace.load(READ_LOG)))
    assert img == FACTORY and "0x3e0" in how and len(blocks) >= 50


def test_replay_read_against_fakelink_radio():
    session = trace.exchanges(trace.load(READ_LOG))
    link = FakeLink([(ex.tx, ex.rx or None) for ex in session])
    res = replay.replay(link, session, pace=False)
    assert res.ok and not res.mismatches and link.finished()
    assert replay.assemble_image(res.exchanges)[0] == FACTORY


def test_replay_tolerates_changed_read_payloads_but_stops_on_bad_ack():
    session = trace.exchanges(trace.load(READ_LOG))
    script = []
    for ex in session:
        rx = ex.rx
        if ex.tx == b"R\x00\x10\x08":
            rx = rx[:4] + b"\x11" * 8  # the radio now has different data in channel 1
        script.append((ex.tx, rx or None))
    res = replay.replay(FakeLink(script), session, pace=False)
    assert res.ok and len(res.mismatches) == 1
    bad = [(ex.tx, (b"\x04" if ex.tx == b"\x02ucbfpwd" else ex.rx) or None) for ex in session]
    res = replay.replay(FakeLink(bad), session, pace=False)
    assert not res.ok and res.stopped_at == 1 and "expected 06" in res.error


def test_write_replay_substitutes_payloads():
    session = trace.exchanges(trace.load(WRITE_LOG))
    assert len(replay.write_blocks(session)) == 48
    new = bytearray(FACTORY)
    new[0x10:0x18] = b"\x00\x25\x11\x43\x00\x25\x11\x43"
    sub = replay.substitute_from_image(bytes(new))
    expected = [(sub(ex), ex.rx or None) for ex in session]
    link = FakeLink(expected)
    res = replay.replay(link, session, strict=True, substitute=sub, pace=False)
    assert res.ok and link.finished()
    sent = [f for d, f in link.frames if d == "W" and f[:4] == b"W\x00\x10\x08"]
    assert sent == [b"W\x00\x10\x08" + b"\x00\x25\x11\x43\x00\x25\x11\x43"]


# --- finder ----------------------------------------------------------------

def test_find_freq_and_infer_layout():
    hits = finder.find_freq(FACTORY, 430_125_000)
    assert finder.FreqHit(0x10, "bcd_le", 10, 4) in hits
    layouts = finder.infer_layout(FACTORY, [(1, 430_125_000), (2, 431_125_000), (9, 438_127_500)])
    best = layouts[0]
    assert (best.base, best.stride, best.enc, best.unit, best.nbytes, best.matched) == (0x10, 16, "bcd_le", 10, 4, 3)


def test_find_tone_and_diff():
    hits = finder.find_tone(FACTORY, Tone.ctcss(67.0), within=(0x10, 0x20))
    assert finder.ToneHit(0x18, "tone888") in hits and finder.ToneHit(0x1A, "tone888") in hits
    b = bytearray(FACTORY)
    b[0x1C] ^= 0x08  # power bit of channel 1
    d = finder.diff(FACTORY, bytes(b))
    assert len(d) == 1 and d[0].start == 0x1C and finder.changed_bits(FACTORY, bytes(b)) == [(0x1C, 0x08, 0x19, 0x11)]
    assert finder.channel_field_offset(finder.infer_layout(FACTORY, [(1, 430_125_000), (2, 431_125_000)])[0], 0x1C) == 12


# --- declarative driver ----------------------------------------------------

SPEC = {
    "name": "BF-888SD replay demo", "vendor": "Baofeng", "model": "BF-888SD", "baud": 9600,
    "read_trace": str(READ_LOG), "write_trace": str(WRITE_LOG), "image_size": 0x3E0,
    "channels": {"count": 16, "base": 16, "stride": 16,
                 "rx": {"offset": 0, "nbytes": 4, "enc": "bcd_le", "unit": 10},
                 "tx": {"offset": 4, "nbytes": 4, "enc": "bcd_le", "unit": 10},
                 "rx_tone": {"offset": 8, "enc": "tone888"}, "tx_tone": {"offset": 10, "enc": "tone888"},
                 "flags": {"offset": 12, "high_power": 3, "narrow": 2, "skip": 4}},
    "bands": [[400000000, 480000000]],
}


def test_declarative_decode_matches_native_and_round_trips():
    D = declarative.make_driver(SPEC)
    assert D.MODEL == "Lab: BF-888SD replay demo" and D.CHANNELS == 16 and D.BAUD == 9600
    img = RadioImage("x", FACTORY)
    lab = D(None).decode(img)
    native = Baofeng888SD(None).decode(img)
    for a, b in zip(lab, native):
        assert (a.rx_hz, a.tx_hz, a.power, a.narrow, a.skip) == (b.rx_hz, b.tx_hz, b.power, b.narrow, b.skip)
        if not b.extras["digital"]:
            assert (a.rx_tone, a.tx_tone) == (b.rx_tone, b.tx_tone)
    assert D(None).encode(lab, img).data == FACTORY
    lab[0] = Channel(1, 446_006_250, tx_tone=Tone.ctcss(88.5), power="low", narrow=True, skip=True)
    out = D(None).encode(lab, img)
    back = D(None).decode(out)[0]
    assert (back.rx_hz, back.tx_tone, back.power, back.narrow, back.skip) == (446_006_250, Tone.ctcss(88.5), "low", True, True)


def test_declarative_read_and_write_via_replay():
    D = declarative.make_driver(SPEC)
    session = trace.exchanges(trace.load(READ_LOG))
    link = FakeLink([(ex.tx, ex.rx or None) for ex in session])
    img = D(link).read()
    assert img.data == FACTORY and img.meta["blocks"] >= 50
    wsession = trace.exchanges(trace.load(WRITE_LOG))
    sub = replay.substitute_from_image(FACTORY)
    link = FakeLink([(sub(ex), ex.rx or None) for ex in wsession])
    D(link).write(RadioImage("x", FACTORY))
    assert link.finished()


def test_spec_save_load(tmp_path):
    p = tmp_path / "demo.json"
    declarative.save_spec(p, SPEC)
    D = declarative.load_spec(p)
    assert D.SPEC_PATH == p and json.loads(p.read_text())["channels"]["count"] == 16


# --- probe -----------------------------------------------------------------

def test_probe_gmsk_family_with_fakelink():
    fam = [f for f in probe.families() if f.name.startswith("Baofeng GMSK")][0]
    script = [(PROBE, b"\x00\x01\x02\x18"), (b"\x02ucbfpwd", b"\x06"), (b"\x10\xc5\xea\x35", b"\x06"),
              (password_for("CN59500"), b"\x06"), (b"E", None)]
    link = FakeLink(script)
    r = probe.run_family(link, fam, 9600)
    assert r.answered and "firmware 0x0218" in r.interpretation and "CN59500" in r.interpretation
    assert r.summary().startswith("ANSWERED")


def test_probe_silent_and_classic_families():
    classic = [f for f in probe.families() if f.name.startswith("classic 02, pause")][0]
    link = FakeLink([(b"\x02", None), (b"PROGRAM", b"\x06"), (b"\x02", b"P3107\xf7\x00\x00"), (b"\x06", b"\x06"), (b"E", None)])
    r = probe.run_family(link, classic, 9600)
    assert r.answered and "P3107" in r.interpretation
    silent = probe.run_family(FakeLink([(None, None)] * 3), classic, 9600)
    assert not silent.answered
    results = probe.probe("FAKE", fams=[classic], link_factory=lambda baud: FakeLink([(None, None)] * 3),
                          include_chirp_detectors=False)
    assert len(results) == 1 and "answered none" in probe.report(results)


def test_probe_gmsk_family_retries_after_a_silent_first_probe():
    # a BF-888SD unit answered only the second probe after the port opened; the family retries like the driver
    fam = [f for f in probe.families() if f.name.startswith("Baofeng GMSK")][0]
    assert fam.retries == 2
    script = [(PROBE, None), (b"E", None), (PROBE, bytes.fromhex("00000205")),
              (bytes.fromhex("02") + b"ucbfpwd", bytes.fromhex("06")), (bytes.fromhex("10c5ea35"), bytes.fromhex("06")),
              (password_for("CN59500"), bytes.fromhex("06")), (b"E", None)]
    link = FakeLink(script)
    r = probe.run_family(link, fam, 9600)
    assert r.answered and link.finished()
    assert "serial id 0" in r.interpretation and "firmware 0x0205" in r.interpretation and "CN59500" in r.interpretation


# --- probe framings (Kydera family, RT21/RT22) --------------------------------

CHIRP_DRIVERS = Path(__file__).parent.parent / "lib" / "chirp-android" / "chirp" / "drivers"


class Recorder(BaseLink):
    """A fake port that records every write (with the fake clock's time), reads, input resets and log notes."""

    def __init__(self, answers=None, clock=None):
        super().__init__()
        self.answers, self.clock, self._pending = answers or {}, clock, b""
        self.writes, self.events, self.notes = [], [], []

    def write(self, data):
        self.writes.append((self.clock[0] if self.clock else 0.0, bytes(data)))
        self.events.append(("W", bytes(data)))
        self._pending += self.answers.get(bytes(data), b"")

    def read(self, n):
        out, self._pending = self._pending[:n], self._pending[n:]
        self.events.append(("R", out))
        return out

    def reset_input(self):
        self.events.append(("reset", b""))

    def log(self, message):
        self.notes.append(message)


class Lines(Recorder):
    """A Recorder with DTR/RTS setters that record what they were set to."""

    def __init__(self, *a, **k):
        super().__init__(*a, **k)
        self.set = []

    @property
    def dtr(self):
        return True

    @dtr.setter
    def dtr(self, value):
        self.set.append(("dtr", value))

    @property
    def rts(self):
        return True

    @rts.setter
    def rts(self, value):
        self.set.append(("rts", value))


def fake_clock(monkeypatch):
    """time.sleep advances a fake clock and records each pause; returns (clock, pauses)."""
    clock, pauses = [0.0], []

    def sleep(s):
        pauses.append(s)
        clock[0] += s
    monkeypatch.setattr(probe.time, "sleep", sleep)
    return clock, pauses


def fam_named(name):
    return [f for f in probe.families() if f.name == name][0]


def test_byte_gap_sends_one_byte_per_write_with_pauses(monkeypatch):
    clock, pauses = fake_clock(monkeypatch)
    fam = fam_named("RT22 family 'PROGRGS' per byte")
    assert fam.byte_gap == 0.005 and fam.chirp_modules == ["retevis_rt22"] and not fam.early
    link = Recorder(clock=clock)
    r = probe.run_family(link, fam, 9600)
    assert [d for _, d in link.writes] == [bytes([c]) for c in b"PROGRGS"] and not r.answered
    times = [t for t, _ in link.writes]
    assert all(b - a >= 0.005 for a, b in zip(times, times[1:]))
    assert r.exchanges == [(b"PROGRGS", b"")]


def test_echo_is_read_and_dropped_before_the_reply(monkeypatch):
    fake_clock(monkeypatch)
    fam = probe.Family("echo test", [9600], [(b"PHOGRH\x5c", 0, 1)], [], echo=True, accept=probe._ack_reply, label="x family")
    link = Recorder({b"PHOGRH\x5c": b"PHOGRH\x5c\x06"})
    r = probe.run_family(link, fam, 9600)
    assert r.answered and r.exchanges == [(b"PHOGRH\x5c", b"\x06")]
    assert ("R", b"PHOGRH\x5c") in link.events and any("echo" in n for n in link.notes)


def test_settle_waits_and_drops_input_before_the_first_frame(monkeypatch):
    clock, pauses = fake_clock(monkeypatch)
    fam = probe.Family("settle test", [9600], [(b"Q", 0, 1)], [], settle=0.5, label="x family")
    link = Recorder(clock=clock)
    probe.run_family(link, fam, 9600)
    assert pauses[0] == 0.5 and link.events[0] == ("reset", b"") and link.writes[0][0] >= 0.5
    pauses.clear()
    default = probe.Family("default settle", [9600], [(b"Q", 0, 1)], [], label="x family")
    link = Recorder()
    probe.run_family(link, default, 9600)
    assert default.settle is None and pauses[0] == probe.SETTLE == 0.2 and link.events[0] == ("reset", b"")
    pauses.clear()
    early = probe.Family("early, default settle", [9600], [(b"Q", 0, 1)], [], label="x family", early=True)
    probe.run_family(Recorder(), early, 9600)
    assert pauses == []   # the early families get no settle pause
    pauses.clear()
    for fam in probe.families():
        if fam.early:
            probe.run_family(Recorder(), fam, fam.bauds[0])
    assert probe.SETTLE not in pauses   # only the BF-888S retries' 0.6 s pauses
    pauses.clear()
    late = fam_named("Retevis RB15 / RB615 binary magic")
    probe.run_family(Recorder(), late, 9600)
    assert late.settle is None and pauses[0] == probe.SETTLE
    pauses.clear()
    probe.run_family(Recorder(), probe.Family("no settle", [9600], [(b"Q", 0, 1)], [], settle=0, label="x family"), 9600)
    assert pauses == []


def test_lines_low_sets_dtr_and_rts_false(monkeypatch):
    fake_clock(monkeypatch)
    fam = probe.Family("lines", [9600], [(b"Q", 0, 1)], [], lines_low=True, label="x family")
    link = Lines()
    probe.run_family(link, fam, 9600)
    assert link.set == [("dtr", False), ("rts", False)]
    r = probe.run_family(Recorder(), fam, 9600)   # no control lines on this link: nothing to set, no error
    assert "error" not in r.interpretation and r.follow_up_ok
    from types import SimpleNamespace
    from walkie_programmer.core.link import SerialLink
    serial_link = SerialLink.__new__(SerialLink)   # the pyserial link passes the lines to its port
    serial_link.ser = SimpleNamespace(dtr=True, rts=True)
    probe._lines_low(serial_link)
    assert serial_link.ser.dtr is False and serial_link.ser.rts is False


class Trickle(Recorder):
    """A reply that arrives in pieces: each read returns at most the first piece still waiting (a slow echo)."""

    def __init__(self, pieces):
        super().__init__()
        self.pieces = list(pieces)

    def write(self, data):
        super().write(data)

    def read(self, n):
        if not self.pieces:
            return b""
        out, rest = self.pieces[0][:n], self.pieces[0][n:]
        self.pieces[0:1] = [rest] if rest else []
        return out


def test_a_partial_echo_is_not_an_ack(monkeypatch):
    from walkie_programmer.core import detect
    fake_clock(monkeypatch)
    fam = probe.Family("echo test", [9600], [(b"PHOGRH\x5c", 0, 1)], [], echo=True, accept=probe._ack_reply, label="x family")
    short = probe.run_family(Recorder({b"PHOGRH\x5c": b"PHOGRH"}), fam, 9600)   # only 6 of the 7 bytes come back
    assert not short.answered and short.exchanges == [(b"PHOGRH\x5c", b"")]
    slow = probe.run_family(Trickle([b"PHOG", b"RH\x5c\x06"]), fam, 9600)   # the echo read times out after 4 bytes
    assert slow.exchanges == [(b"PHOGRH\x5c", b"R")] and not detect._counts(fam, slow)
    rt40b = [f for f in probe.families() if f.steps[0][0] == b"PHOGRH\x5c"][0]
    r = probe.run_family(Trickle([b"PHOG", b"RH\x5c\x06"]), rt40b, 9600)
    assert not r.follow_up_ok and not detect._counts(rt40b, r)


class BrokenLines(Recorder):
    @property
    def dtr(self):
        return True

    @dtr.setter
    def dtr(self, value):
        raise OSError("control line failed")


def test_a_failing_dtr_setter_ends_that_family_only(monkeypatch):
    fake_clock(monkeypatch)
    low = probe.Family("lines", [9600], [(b"Q", 0, 1)], [], lines_low=True, label="x family")
    other = probe.Family("other", [9600], [(b"Q", 0, 1)], [], accept=probe._ack_reply, label="x family")
    links = iter([BrokenLines(), Recorder({b"Q": b"\x06"})])
    results = probe.probe("FAKE", fams=[low, other], link_factory=lambda baud: next(links), include_chirp_detectors=False)
    by = {r.family: r for r in results}
    assert by["lines"].interpretation.startswith("error:") and not by["lines"].follow_up_ok and not by["lines"].answered
    assert by["other"].answered


def _driver_magics(module: str) -> set:
    """Every ``_magic = b"..." + b"..."`` value a CHIRP driver file declares."""
    import ast
    import re
    text = (CHIRP_DRIVERS / f"{module}.py").read_text(encoding="utf-8")
    out = set()
    for value in re.findall(r"^\s+_magic = (b.+)$", text, re.M):
        out.add(b"".join(ast.literal_eval(p.strip()) for p in value.split("#")[0].split(" + ")))
    return out


def test_rt21_magics_are_sent_bare_and_cover_the_drivers():
    rt21, rb28 = _driver_magics("retevis_rt21"), _driver_magics("retevis_rb28")
    assert b"PRMZUNE" in rt21 and b"PHOGRH\x5c" in rt21 and b"PHOGRQp" in rb28 and len(rt21) >= 14
    table = {m: mods for m, mods, _ in probe._RT21_MAGICS}
    assert rt21 <= {m for m, mods in table.items() if mods == ["retevis_rt21"]}
    assert rb28 <= {m for m, mods in table.items() if mods == ["retevis_rb28"]}
    classic = {m for m, _ in probe._CLASSIC_MAGICS}
    assert not (rt21 | rb28) & classic
    assert {m for m, _, echo in probe._RT21_MAGICS if echo} == {b"PHOGRH\x5c"}   # RT40B: _echo = True
    fams = [f for f in probe.families() if f.label == "Retevis RT21 family"]
    assert {f.steps[0][0] for f in fams} >= rt21 | rb28
    assert all(f.steps[0][0][:1] != b"\x02" and len(f.steps) == 1 and not f.early for f in fams)
    for keep in (b"PROGRAM", b"JSOGRAP", b"PGA588", b"C777HAM", b"T210GAM"):
        assert keep in classic   # h777 / radtel_t18 / rt18 / rb17p / h777v4 send 02 first


def test_rt21_family_answers_without_the_02_prefix(monkeypatch):
    fake_clock(monkeypatch)
    fam = [f for f in probe.families() if f.steps[0][0] == b"PRMZUNE" and not f.lines_low][0]
    link = Recorder({b"PRMZUNE": b"\x06", b"\x02": b"P3207s\xf8\xff", b"\x06": b"\x06"})
    r = probe.run_family(link, fam, 9600)
    assert r.answered and r.follow_up_ok and "P3207s" in r.interpretation
    assert [d for _, d in link.writes][:3] == [b"PRMZUNE", b"\x02", b"\x06"]
    echo = [f for f in probe.families() if f.steps[0][0] == b"PHOGRH\x5c"][0]
    assert echo.echo and "echo" in echo.name
    link = Recorder({b"PHOGRH\x5c": b"PHOGRH\x5c\x06", b"\x02": b"\x02P32073\x02\xff", b"\x06": b"\x06\x06"})
    r = probe.run_family(link, echo, 9600)
    assert r.answered and r.follow_up_ok and "P32073" in r.interpretation
    late = Recorder({b"PRMZUNE": b"\xff\x06", b"\x02": b"P3207s\xf8\xff", b"\x06": b"\x06"})   # CHIRP reads up to 4 bytes for the ACK
    assert probe.run_family(late, fam, 9600).follow_up_ok


def test_ip620_rb15_and_ksun_timing(monkeypatch):
    clock, pauses = fake_clock(monkeypatch)
    ip620 = fam_named("KYD IP-620 'iUHOUXUN'")
    assert ip620.steps == [(b"iUHOUXUN", 0, 0), (b"\x02", 0.2, 1)] and ip620.settle == 0.2 and ip620.exit == b"\x06"
    link = Recorder(clock=clock)
    probe.run_family(link, ip620, 9600)
    assert [d for _, d in link.writes] == [b"iUHOUXUN", b"\x02"]
    assert link.writes[0][0] == link.writes[1][0] and pauses[-1] == 0.2   # two writes back to back, then the wait
    rb15 = fam_named("Retevis RB15 / RB615 binary magic")
    pauses.clear()
    probe.run_family(Recorder(), rb15, 9600)
    assert 0.75 in pauses and rb15.steps == [(b"21\x05\x10x", 0.75, 1)] and rb15.exit == b"21\x05\xeeV"
    ksun = fam_named("KSUN M6 binary magic")
    assert ksun.bauds == [4800] and ksun.steps[0][0] == b"\x32\x31\x05\x10\x7a" and ksun.exit == b"\x32\x31\x05\xee\x58"
    assert probe.run_family(Recorder({b"\x32\x31\x05\x10\x7a": b"\x06"}), ksun, 4800).answered


def test_new_families_and_the_plan_length():
    fams = probe.families()
    early = [f.name for f in fams if f.early]
    assert early == [f"UV-5R binary magic ({label})" for _, label, _ in probe._UV5R_MAGICS] + \
        ["classic 02, pause, PROGRAM (BF-888S/H777)"] + \
        [f"UV-17Pro family {m.decode('latin1')!r}" for m, mods in probe._UV17_MAGICS if mods == ["baofeng_uv17Pro"]]
    assert sum(len(f.bauds) for f in fams) <= 190   # 186: 110 + lab/handshakes.py's 75 tries + the Kenwood ID at 115200
    names = [f.name for f in fams]
    assert names[-1] == "Baofeng GMSK digital (prOGRAM, password-locked)"
    first_new = names.index("RT22 family 'PROGRGS' per byte")
    assert names.index("Quansheng UV-K5 hello") < first_new and not any(f.early for f in fams[first_new:])
    assert "classic 02+'PROGRGS'" in names   # the one-write RT22 entry stays
    by = {f.name: f for f in fams}
    assert "kyd" in by["PROGRAM string 'PROGRAM'"].chirp_modules and "KYD / Kydera family" in by["PROGRAM string 'PROGRAM'"].label
    assert "bf_t8" in by["classic 02+'PROGRAM'"].chirp_modules
    bft1 = by["BF-T1 '05 PROGRAM'"]
    assert bft1.steps == [(b"\x05PROGRAM", 0, 1)] and bft1.exit == b"b" and bft1.chirp_modules == ["bf_t1", "baofeng_uv3r", "uvb5"]
    ab = by["PROGRAMa / PROGRAMb"]
    assert ab.bauds == [2400, 4800] and [s[0] for s in ab.steps] == [b"PROGRAMa", b"PROGRAMb"]
    lin = by["PROM_LIN"]
    assert lin.bauds == [19200] and lin.exit == b"EXIT" and lin.chirp_modules == ["lt725uv"]
    low = [f for f in fams if f.lines_low]
    assert {f.name for f in low} == {"RT22 family 'PROGRGS' per byte (DTR/RTS low)", "KYD NC-630A 'PROGRAM' (DTR/RTS low)",
                                     "KYD IP-620 'iUHOUXUN' (DTR/RTS low)", "Retevis RB15 / RB615 binary magic (DTR/RTS low)",
                                     "Retevis RT21 'PRMZUNE' (DTR/RTS low)"}


def test_programab_follow_up_sends_the_second_magic(monkeypatch):
    fake_clock(monkeypatch)
    fam = fam_named("PROGRAMa / PROGRAMb")
    link = Recorder({b"PROGRAMa": b"\x06", b"PROGRAMb": b"\x06", b"\x02": b"PXT8K" + bytes(11),
                     b"MXT8KCUMHS1X7BN/": b"\xb2", b"\x06": b"\x06"})
    r = probe.run_family(link, fam, 2400)
    assert r.answered and r.follow_up_ok and "PXT8K" in r.interpretation
    assert [d for _, d in link.writes] == [b"PROGRAMa", b"PROGRAMb", b"\x02", b"MXT8KCUMHS1X7BN/", b"\x06", b"E"]
    uv8000 = Recorder({b"PROGRAMa": b"\x06", b"PROGRAMb": b"\x06", b"\x02": b"PTC88\x01\x02\x03",
                       b"MTC88CUMHS3E7BN-": b"\x80", b"\x06": b"\x06"})
    r = probe.run_family(uv8000, fam, 4800)
    assert r.answered and r.follow_up_ok and "PTC88" in r.interpretation
    assert [d for _, d in uv8000.writes] == [b"PROGRAMa", b"PROGRAMb", b"\x02", b"MTC88CUMHS3E7BN-", b"\x06", b"E"]
    after_02 = uv8000.events[uv8000.events.index(("W", b"\x02")) + 1:uv8000.events.index(("W", b"MTC88CUMHS3E7BN-"))]
    assert after_02 == [("R", b"PTC88\x01\x02\x03")]   # 8 bytes, no second read waiting for a 16-byte ident


def test_no_family_name_carries_its_baud():
    assert not [f.name for f in probe.families() if " @ " in f.name]   # the runner adds " @ <baud>" itself


class RT22Radio(Recorder):
    """Answers PROGRGS only when it arrives one byte per write (as CHIRP's RT22 driver sends it)."""

    def __init__(self):
        super().__init__()
        self.singles, self.acked = b"", False

    def write(self, data):
        super().write(data)
        data = bytes(data)
        self.singles = (self.singles + data)[-7:] if len(data) == 1 else b""
        if self.singles == b"PROGRGS":
            self._pending, self.acked = b"\x06", True
        elif self.acked and data == b"\x02":
            self._pending = b"P32073\xf8\xff"
        elif self.acked and data == b"\x06":
            self._pending = b"\x06"
        elif self.acked and data == b"\x07":
            self._pending = b"\x4e"


def test_find_radio_finds_an_rt22_that_wants_one_byte_per_write(monkeypatch):
    from walkie_programmer.core import detect
    monkeypatch.setattr(detect, "_chirp_detectors", lambda: [])
    fake_clock(monkeypatch)
    found = detect.find_radio(lambda baud: RT22Radio())
    assert found is not None and found.family == "RT22 family 'PROGRGS' per byte"
    classes = [found.driver] if found.driver else found.candidates
    assert classes and all(c.RCLASS.__module__.endswith("retevis_rt22") for c in classes)
    r = probe.run_family(RT22Radio(), fam_named("RT22 family 'PROGRGS' per byte"), 9600)
    assert r.follow_up_ok and (b"\x07", b"\x4e") in r.exchanges


def test_report_names_the_framing():
    hits = [probe.ProbeResult(n, 9600, [(b"Q", b"\x06")], True) for n in
            ("RT22 family 'PROGRGS' per byte", "Retevis RT21 'PHOGRH' with echo", "KYD IP-620 'iUHOUXUN' (DTR/RTS low)")]
    text = probe.report(hits)
    assert "per byte" in text and "echo" in text and "DTR/RTS low" in text


def test_silent_search_pauses(monkeypatch):
    """The summed pauses of a search on a silent port (the time it takes to say the radio isn't answering, before
    the per-read timeouts) stay bounded."""
    from walkie_programmer.core import detect
    monkeypatch.setattr(detect, "_chirp_detectors", lambda: [])
    clock, pauses = fake_clock(monkeypatch)
    monkeypatch.setattr(detect.time, "sleep", pauses.append)
    assert detect.find_radio(lambda baud: Recorder()) is None
    assert sum(pauses) < 55   # 52.6 s: up to 10 s of quiet before the slow native (detect.FOREIGN_MAGIC_SETTLE, counted
    # in full here because this clock stands still; on a cable the tries before it use up 5 to 7 s of it), then 42.6 s:
    # the 0.2 s settle on every late try but the handshakes.py rows (settle 0), their
    # step delays (40 s before lab/handshakes.py, 19.5 s before the Kydera families)


# --- every other CHIRP handshake (lab/handshakes.py) ---------------------------

def _clone_mode_modules() -> set:
    """Every CHIRP driver module in the driver directory that registers a clone-mode radio: a module with
    ``@directory.register`` defining a class whose base chain reaches ``CloneModeRadio`` (read from the source, not
    imported). It agrees with chirp_bridge.chirp_classes()'s modules, plus kenwood_live (whose clone-mode TH-D7x
    classes are registered by thd72 / kenwood_d7)."""
    import re
    texts = {p.stem: p.read_text(encoding="utf-8", errors="replace") for p in CHIRP_DRIVERS.glob("*.py")
             if p.stem != "__init__"}
    bases = {}
    for text in texts.values():
        for name, parents in re.findall(r"^class (\w+)\(([^)]*)\)", text, re.M):
            bases.setdefault(name, set()).update(b.strip().split(".")[-1] for b in parents.split(","))
    clone, grew = {"CloneModeRadio"}, True
    while grew:
        grew = False
        for name, parents in bases.items():
            if name not in clone and parents & clone:
                clone.add(name)
                grew = True
    return {m for m, text in texts.items() if re.search(r"^@directory\.register", text, re.M)
            and any(name in clone for name in re.findall(r"^class (\w+)\(", text, re.M))}


def test_every_clone_driver_is_covered_or_listed():
    from walkie_programmer.lab.handshakes import NOT_PROBEABLE
    modules = _clone_mode_modules()
    assert len(modules) >= 170 and {"uv5r", "h777", "ic2730", "vx8", "wouxun"} <= modules
    covered = {m for f in probe.families() for m in f.chirp_modules}
    missing = modules - covered - set(NOT_PROBEABLE)
    assert not missing, f"clone-mode modules with no probe family and no NOT_PROBEABLE reason: {sorted(missing)}"
    assert not covered & set(NOT_PROBEABLE)   # a module is either probed or explained, not both
    assert set(NOT_PROBEABLE) <= modules and all(NOT_PROBEABLE.values())
    assert all((CHIRP_DRIVERS / f"{m}.py").exists() for m in covered)


def test_handshake_families_are_late_and_before_gmsk():
    from walkie_programmer.lab.handshakes import EXTRA_MODULES, HANDSHAKES
    fams = probe.families()
    names = [f.name for f in fams]
    assert len(names) == len(set(names))
    rows = [names.index(r["name"]) for r in HANDSHAKES]
    assert rows == sorted(rows) and min(rows) > names.index("Retevis RT21 'PRMZUNE' (DTR/RTS low)")
    assert max(rows) == len(names) - 2 and names[-1].startswith("Baofeng GMSK")
    assert not any(fams[i].early for i in rows)
    assert all(fams[i].steps and fams[i].label.endswith("family") for i in rows)
    assert set(EXTRA_MODULES) <= set(names)
    by = {f.name: f for f in fams}
    assert {"baofeng_uv3r", "uvb5"} <= set(by["BF-T1 '05 PROGRAM'"].chirp_modules)
    assert 115200 in by["Kenwood/AnyTone live 'ID'"].bauds and "tmd750" in by["Kenwood/AnyTone live 'ID'"].chirp_modules


def test_nothing_the_new_families_send_reads_blocks_or_writes():
    from walkie_programmer.lab.handshakes import HANDSHAKES
    # the frames the two hand-written follow-ups send (tk8180: 02, 06, exit E; thk20: 12, the key + SYN, U / U ^ 41)
    follow_ups = [b"\x02", b"\x06", b"\x12", b"U", b"\x14"]
    for row in HANDSHAKES:
        ident = row.get("ident", {})
        sent = [tx for tx, _, _ in row["steps"]] + [ident.get("cmd", b""), ident.get("confirm", b""), row["exit"]]
        for tx in sent + follow_ups:
            # no CHIRP block read/write frame ('R' / 'W' + address + length); BJ-9900's b"READ..." is a read of its
            # first block, the one exemption (that driver has no handshake at all)
            assert not (tx[:1] in (b"W", b"R", b"S") and len(tx) <= 5) or tx.startswith(b"READ"), row["name"]
            assert not tx.startswith((b"AL~F", b"AL~EEP", b"hRDA")), row["name"]
        icom = [tx for tx in sent if tx.startswith(b"\xfe\xfe\xee\xef")]
        # Icom / TYT: the ident (E0) and TH-UV88's own exit (E5) only -- no E2 dump, no E3 / E4 write
        assert all(tx[4] in (0xE0, 0xE5) for tx in icom), row["name"]
    uvl = [r for r in HANDSHAKES if r["modules"] == ["tyt_uvl15w"]][0]
    assert len(uvl["steps"]) == 1 and uvl["exit"] == b""   # no READ START (flash-erase risk), no rebooting FINISH


def test_reply_rules():
    acc = probe._reply_accept
    assert acc(("ack",))([b"\x06x"]) and not acc(("ack",))([b""])
    assert acc(("equals", b"A"))([b"A"]) and not acc(("equals", b"A"))([b"AA"])
    assert acc(("startswith", b"RDTP"))([b"RDTP\x01"]) and acc(("contains", b"QX\x06"))([b"PROGRAMQX\x06"])
    assert acc(("at", 2, b"KG669V"))([b"\x00\x00KG669V\x00"]) and not acc(("at", 2, b"KG669V"))([b"KG669V"])
    assert acc(("length", 48))([bytes(48)]) and not acc(("length", 48))([bytes(47)])


def test_icom_model_query_answers_with_an_e1_frame(monkeypatch):
    from walkie_programmer.core import detect
    fake_clock(monkeypatch)
    fam = fam_named("Icom clone model query (E0)")
    query = b"\xfe\xfe\xee\xef\xe0\x00\x00\x00\x00\xfd"   # icf.py get_model_data with _id_query_payload 00 00 00 00
    assert fam.steps[0][0] == query and fam.bauds == [9600] and fam.exit == b"" and "icm710" not in fam.chirp_modules
    reply = b"\xfe\xfe\xef\xee\xe1\x26\x98\x00\x01" + bytes(20) + b"\xfd"
    r = probe.run_family(Recorder({query: query + reply}), fam, 9600)   # the cable's echo first, then the radio
    assert r.answered and detect._counts(fam, r)
    echo_only = probe.run_family(Recorder({query: query}), fam, 9600)
    assert echo_only.answered and not detect._counts(fam, echo_only)
    assert fam_named("Icom IC-2730E model query (E0 35 98)").steps[0][0] == b"\xfe\xfe\xee\xef\xe0\x35\x98\x00\x00\xfd"


def test_ident_follow_up_with_prefix_and_confirm(monkeypatch):
    fake_clock(monkeypatch)
    fam = fam_named("Baofeng TH-350 '05 TROGRAM'")
    link = Recorder({b"\x05TROGRAM": b"\x06", b"\x02": b"HKT511\x01\x02", b"\x06": b"\x06"})
    r = probe.run_family(link, fam, 9600)
    assert r.answered and r.follow_up_ok and "HKT511" in r.interpretation
    assert [d for _, d in link.writes] == [b"\x05TROGRAM", b"\x02", b"\x06"]   # exit b"": th350.py sends none
    wrong = probe.run_family(Recorder({b"\x05TROGRAM": b"\x06", b"\x02": b"P3107\x00\x00\x00"}), fam, 9600)
    assert not wrong.follow_up_ok
    a = fam_named("TYT TH-9800 '02 PROGRA' -> A")   # 'A' is this family's ACK
    link = Recorder({b"\x02PROGRA": b"A", b"M\x02": b"TH9800" + bytes(10), b"A": b"A"})
    r = probe.run_family(link, a, 38400)
    assert r.follow_up_ok and [d for _, d in link.writes] == [b"\x02PROGRA", b"M\x02", b"A", b"ENDR"]


def test_anytone_qx_reply_with_or_without_echo(monkeypatch):
    from walkie_programmer.core import detect
    fake_clock(monkeypatch)
    fam = fam_named("AnyTone 'PROGRAM' -> QX")
    for reply in (b"QX\x06", b"PROGRAMQX\x06"):
        r = probe.run_family(Recorder({b"PROGRAM": reply}), fam, 9600)
        assert detect._counts(fam, r)
    assert not detect._counts(fam, probe.run_family(Recorder({b"PROGRAM": b"\x06"}), fam, 9600))


def test_echo_and_delay_family(monkeypatch):
    clock, pauses = fake_clock(monkeypatch)
    fam = fam_named("Boblov X3 Plus '.VKOGRAM' with echo")
    link = Recorder({b".VKOGRAM": b".VKOGRAM\x06", b"\x02": b"\x02SMP558\x00\x00", b"\x06": b"\x06\x06"})
    r = probe.run_family(link, fam, 9600)
    assert r.follow_up_ok and "SMP558" in r.interpretation and 0.5 in pauses


def test_parity_family_sets_even_parity(monkeypatch):
    fake_clock(monkeypatch)
    fam = fam_named("Kenwood TK-x80 'PROGRAM' (even parity)")
    link = Recorder({b"PROGRAM": b"\x06", b"\x02": b"P0280\x00\x00\x00", b"\x06": b"\x06"})
    r = probe.run_family(link, fam, 9600)
    assert link.parity == "E" and r.follow_up_ok and [d for _, d in link.writes][-1] == b"E"
    from types import SimpleNamespace
    from walkie_programmer.core.link import SerialLink
    serial_link = SerialLink.__new__(SerialLink)   # on the pyserial link the port gets it
    serial_link.ser = SimpleNamespace(parity="N")
    probe._set_line(serial_link, "parity", "E")
    assert serial_link.ser.parity == "E"
    plain = Recorder()
    probe.run_family(plain, fam_named("Retevis RB15 / RB615 binary magic"), 9600)
    assert not hasattr(plain, "parity")   # a family without a parity leaves the line alone


class IdleStream(Recorder):
    """A TK-760: streams 0xFF while idle, answers ACK once PROGRAM has come in one byte per 0xFF."""

    def __init__(self):
        super().__init__({b"\x02": b"M0760\x00\x00\x00", b"\x06": b"\x06"})
        self.got = b""

    def write(self, data):
        super().write(data)
        self.got += bytes(data)
        if self.got == b"PROGRAM":
            self._pending += b"\xff\x06"

    def read(self, n):
        if not self._pending and self.got != b"PROGRAM" and n == 1:
            self.events.append(("R", b"\xff"))
            return b"\xff"
        return super().read(n)


def test_paced_family_sends_one_byte_per_idle_byte(monkeypatch):
    fake_clock(monkeypatch)
    fam = fam_named("Kenwood TK-760 'PROGRAM' paced by the radio")
    link = IdleStream()
    r = probe.run_family(link, fam, 9600)
    assert [d for _, d in link.writes][:7] == [bytes([c]) for c in b"PROGRAM"]
    assert r.follow_up_ok and "M0760" in r.interpretation   # the ACK came after an idle 0xFF
    silent = Recorder()
    probe.run_family(silent, fam, 9600)
    assert [d for _, d in silent.writes] == [b"PROGRAM"]   # nothing to pace on: one write, no per-byte timeouts


def test_tk8180_switches_to_19200_after_syn(monkeypatch):
    fake_clock(monkeypatch)
    fam = fam_named("Kenwood TK-8180 'PROGRAM', SYN, 19200")
    link = Recorder({b"PROGRAM": b"\x16\x06", b"\x02": b"M8180\x06\x00\x00", b"\x06": b"\x06"})
    r = probe.run_family(link, fam, 9600)
    assert r.follow_up_ok and link.baudrate == 19200 and "M8180" in r.interpretation
    assert [d for _, d in link.writes] == [b"PROGRAM", b"\x02", b"\x06", b"E"]
    nx = Recorder({b"PROGRAM": b"\x16\x06", b"\x02": b"MNX 0800" + bytes(40)})
    r = probe.run_family(nx, fam, 9600)
    assert r.follow_up_ok and [d for _, d in nx.writes] == [b"PROGRAM", b"\x02", b"E"]   # no key step for the NX-800


def test_thk20_key_exchange(monkeypatch):
    fake_clock(monkeypatch)
    fam = fam_named("Kenwood TH-K20 '$AMAPRG'")
    ident = (b"TH-K20" + bytes(22) + bytes(range(1, 13)) + bytes(4))
    key = bytes([(sum(ident[28:40]) & 0xFF) ^ 0xBF, 0x16])
    link = Recorder({b"$AMAPRG": b"&\x16", b"\x12": ident, key: b"\x16"})
    r = probe.run_family(link, fam, 9600)
    assert r.follow_up_ok and link.baudrate == 19200
    assert [d for _, d in link.writes] == [b"$AMAPRG", b"\x12", key, b"\x14"]   # exit 'U' ^ 0x41


def test_framed_reply_families(monkeypatch):
    from walkie_programmer.core import detect
    fake_clock(monkeypatch)
    cases = [("Wouxun record ID 7D (KG-UV8D)", b"\x7d\x80\xff\x00\x7f", b"\x7d\x80\x00\x40", 19200),
             ("Wouxun 'HiWOUXUN'", b"HiWOUXUN\x02", b"\x00\x00KG669V\x00", 9600),
             ("TYT TH-UV88 E0 'UV88'", b"\xfe\xfe\xee\xef\xe0UV88\xfd", b"\xfe\xfe\xef\xee\xe1UV88" + bytes(26) + b"\xfd", 57600),
             ("D9000 STX connect frame", b"\x02\x23\xe0\xfb\x03", b"\x02ACK\x03", 19200),
             ("Leixen 'LEIXEN' frame", b"\x02\x06LEIXEN\x17", b"\x06\x06leixen\x13", 9600),
             ("TIDRADIO TD-M11 b'STD-M11-'", b"STD-M11-", b"A", 9600)]
    for name, tx, reply, baud in cases:
        fam = fam_named(name)
        assert fam.steps[0][0] == tx and baud in fam.bauds, name
        assert detect._counts(fam, probe.run_family(Recorder({tx: reply}), fam, baud)), name
        assert not detect._counts(fam, probe.run_family(Recorder({tx: tx}), fam, baud)), name   # an echo is not a radio
    # kguv8d.py has no encryption: the checksum is the sum of bytes 1..3 mod 256
    assert (0x80 + 0xFF + 0x00) % 256 == 0x7F


def test_uvk5_hello_is_obfuscated_like_the_driver():
    """uvk5.py _send_command: AB CD, len, xorarr(payload + crc16_xmodem), DC BA."""
    payload = b"\x14\x05\x04\x00\x6a\x39\x57\x64"
    crc = 0
    for byte in payload:   # CRC-16/XMODEM
        crc ^= byte << 8
        for _ in range(8):
            crc = ((crc << 1) ^ 0x1021) & 0xFFFF if crc & 0x8000 else (crc << 1) & 0xFFFF
    table = b"\x16\x6c\x14\xe6\x2e\x91\x0d\x40\x21\x35\xd5\x40\x13\x03\xe9\x80"   # uvk5.py xorarr tbl
    body = bytes(b ^ table[i % 16] for i, b in enumerate(payload + bytes([crc & 0xFF, crc >> 8])))
    assert fam_named("Quansheng UV-K5 hello").steps[0][0] == b"\xab\xcd\x08\x00" + body + b"\xdc\xba"


def test_thk20_sends_plain_u_without_a_key(monkeypatch):
    fake_clock(monkeypatch)
    fam = fam_named("Kenwood TH-K20 '$AMAPRG'")
    assert fam.exit == b""   # the follow-up chooses the exit
    link = Recorder({b"$AMAPRG": b"&"})   # '&' but no SYN after the switch to 19200
    r = probe.run_family(link, fam, 9600)
    assert not r.follow_up_ok and [d for _, d in link.writes] == [b"$AMAPRG", b"U"]
    junk = Recorder({b"$AMAPRG": b"?"})
    probe.run_family(junk, fam, 9600)
    assert [d for _, d in junk.writes] == [b"$AMAPRG"]   # not a TH-K20: no exit at all


def test_framed_exits_go_only_to_a_radio_that_identified(monkeypatch):
    fake_clock(monkeypatch)
    ha1g = fam_named("Retevis HA1G RDTP handshake")
    packet = ha1g.steps[0][0]
    good = b"RDTP\x01" + bytes(7) + b"\x10\x00\x00\x01" + bytes(4) + b"HA1G " + bytes(8)   # [14:16] == 00 01
    cases = [(ha1g, packet, b"RDTP\x01" + bytes(20), good, 115200),
             (fam_named("Leixen 'LEIXEN' frame"), b"\x02\x06LEIXEN\x17", b"\x06\x06LEIXEN\x13", b"\x06\x06leixen\x13", 9600),
             (fam_named("Wouxun record ID 7E (KG-UV920P-A)"), b"\x7e\x80\xff\x00\x0f", b"\x55\x00\x01\x02",
              b"\x7e\x80\x00\x40", 19200)]
    for fam, tx, junk, reply, baud in cases:
        assert fam.exit_needs_accept and fam.exit
        link = Recorder({tx: junk})
        r = probe.run_family(link, fam, baud)
        assert r.answered and fam.exit not in [d for _, d in link.writes], fam.name   # junk: no reboot / reset / END
        echo = Recorder({tx: tx})
        probe.run_family(echo, fam, baud)
        assert fam.exit not in [d for _, d in echo.writes], fam.name   # its own frame echoed: no exit either
        link = Recorder({tx: reply})
        probe.run_family(link, fam, baud)
        assert [d for _, d in link.writes][-1] == fam.exit, fam.name
    plain = fam_named("classic 02+'PROGRAM'")
    assert not plain.exit_needs_accept   # the classic families keep their plain E after any reply
    gated = {f.name for f in probe.families() if f.exit_needs_accept}
    assert {"Retevis RB15 / RB615 binary magic", "KSUN M6 binary magic", "PROM_LIN", "iRadio UV-5118 binary magic"} <= gated


def test_psearch_family_names_the_non_uv17_radios(monkeypatch):
    fake_clock(monkeypatch)
    fams = [f for f in probe.families() if f.steps[0][0] == b"PSEARCH"]
    assert len(fams) == 1   # one PSEARCH family: no second try of the same bytes
    fam = fams[0]
    assert {"radtel_rt620", "radioddity_gm30", "baofeng_dm32uv", "baofeng_uv17"} <= set(fam.chirp_modules)
    for model, name in ((b"PROGR6F", "RT-620"), (b"P13GMRS", "GM-30"), (b"DP570UV", "DM-32UV")):
        link = Recorder({b"PSEARCH": b"\x06" + model})
        r = probe.run_family(link, fam, 57600)
        assert r.follow_up_ok and name in r.interpretation
        assert [d for _, d in link.writes] == [b"PSEARCH", b"E"]   # no F / M to a radio that is not a UV-17
    uv17 = Recorder({b"PSEARCH": b"\x06UV15999", b"F": bytes(16), b"M": b"UV17   +L00000"})
    r = probe.run_family(uv17, fam, 57600)
    assert b"F" in [d for _, d in uv17.writes] and "RT-620" not in r.interpretation


def test_th_uv3r_answers_programa_only(monkeypatch):
    fake_clock(monkeypatch)
    fam = fam_named("PROGRAMa / PROGRAMb")
    assert {"th_uv3r", "th_uv3r25"} <= set(fam.chirp_modules)
    link = Recorder({b"PROGRAMa": b"\x06"})
    link.baudrate = 2400   # the factory opens each link at the try's baud
    r = probe.run_family(link, fam, 2400)
    assert r.follow_up_ok and "TH-UV3R" in r.interpretation
    slow_rt26 = Recorder({b"PROGRAMa": b"\x06"})
    slow_rt26.baudrate = 4800   # the TH-UV3R is 2400 only: at 4800 this is an RT26 that missed PROGRAMb
    assert not probe.run_family(slow_rt26, fam, 4800).follow_up_ok
    assert not [f for f in probe.families() if f.steps[0][0] == b"PROGRAMa" and f.name != fam.name]


def test_tighter_reply_rules(monkeypatch):
    acc = probe._reply_accept
    assert acc(("varied", 4))([b"\x01\x02\x03\x04"]) and not acc(("varied", 4))([b"\xff" * 4])
    assert acc(("rdtp",))([b"RDTP" + bytes(10) + b"\x00\x01"]) and not acc(("rdtp",))([b"RDTP" + bytes(12)])
    payload = b"\x81\x01\x00\x00" + b"C2" + bytes(26)
    raw = payload + bytes([sum(payload) & 0xFF])
    esc = {0x00: b"\x10\x13", 0x02: b"\x10\x01", 0x03: b"\x10\x11", 0x10: b"\x10\x12", 0xFF: b"\x10\x14"}
    frame = b"\x02" + b"".join(esc.get(b, bytes([b])) for b in raw) + b"\x03"
    assert acc(("c2",))([frame]) and not acc(("c2",))([b"\x02junk\x03"])
    assert not acc(("c2",))([frame[:-2] + b"\x00\x03"])   # a bad checksum
    fake_clock(monkeypatch)
    tk = fam_named("Kenwood TK-x80 'PROGRAM' (even parity)")
    assert not probe.run_family(Recorder({b"PROGRAM": b"\x06", b"\x02": b"X0280\x00\x00\x00"}), tk, 9600).follow_up_ok
    tdh8 = fam_named("TIDRADIO TD-H8 magic")
    assert probe.run_family(Recorder({tdh8.steps[0][0]: b"\x06", b"\x02": b"P31183\xff\xff", b"\x06": b"\x06"}), tdh8,
                            38400).follow_up_ok
    th9800 = fam_named("TYT TH-9800 '02 PROGRA' -> A")
    short = Recorder({b"\x02PROGRA": b"A", b"M\x02": b"TH9800" + bytes(9), b"A": b"A"})   # 15 bytes: newer firmware
    assert probe.run_family(short, th9800, 38400).follow_up_ok


def test_echo_family_stops_when_no_echo_comes_back(monkeypatch):
    fake_clock(monkeypatch)
    fam = fam_named("Retevis RT87 'PGM2017' with echo")
    link = Recorder()
    r = probe.run_family(link, fam, 9600)
    assert r.exchanges == [(b"PGM2017", b"")] and [e for e in link.events if e[0] == "R"] == [("R", b"")]


def test_probe_gap_and_on_send(monkeypatch):
    clock, pauses = fake_clock(monkeypatch)
    fams = [probe.Family("one", [9600, 19200], [(b"Q", 0, 1)], [], settle=0, label="x family"),
            probe.Family("two", [4800], [(b"Z", 0, 1)], [], settle=0, label="x family")]
    sent, links = [], []

    def factory(baud):
        link = Recorder(clock=clock)
        links.append(link)
        return link
    probe.probe("FAKE", fams=fams, link_factory=factory, include_chirp_detectors=False, gap=0.5,
                on_send=lambda name, baud: sent.append((name, baud, len(links[-1].writes))))
    assert pauses == [0.5, 0.5, 0.5]
    assert sent == [("one", 9600, 0), ("one", 19200, 0), ("two", 4800, 0)]   # once per try, before its first write
    pauses.clear()
    probe.probe("FAKE", fams=fams[:1], link_factory=factory, include_chirp_detectors=False)
    assert pauses == [0.15, 0.15]   # the default gap


def test_plain_exits_follow_an_acknowledged_entry(monkeypatch):
    """A radio that took the entry but failed the ident check still gets its plain leave-programming exit (or it
    stays in programming mode, deaf to every later family); a framed exit (HA1G reboot) still needs the full check."""
    fake_clock(monkeypatch)
    cases = [("Kenwood TK-x80 'PROGRAM' (even parity)", b"PROGRAM", b"\x06", {b"\x02": b"X9999\x00\x00\x00"}, b"E"),
             ("Retevis RA25 'PROGRAM' at 115200", b"PROGRAM", b"\x06", {b"\x02": b"short"}, b"END"),
             ("TYT TH-9800 '02 PROGRA' -> A", b"\x02PROGRA", b"A", {b"M\x02": b"TH98"}, b"ENDR"),
             ("AnyTone 'PROGRAM' -> QX", b"PROGRAM", b"\x06", {}, b"END"),
             ("Kenwood TK-8180 'PROGRAM', SYN, 19200", b"PROGRAM", b"\x16", {}, b"E")]
    for name, tx, ack, rest, exit_ in cases:
        fam = fam_named(name)
        assert fam.exit == exit_ and fam.exit_needs_accept
        link = Recorder({tx: ack, **rest})
        r = probe.run_family(link, fam, fam.bauds[0])
        assert not r.follow_up_ok or fam.accept, name
        assert [d for _, d in link.writes][-1] == exit_, name   # entry acknowledged: the plain exit goes out
        junk = Recorder({tx: b"\x55"})
        probe.run_family(junk, fam, fam.bauds[0])
        assert exit_ not in [d for _, d in junk.writes], name   # junk: nothing
    ha1g = fam_named("Retevis HA1G RDTP handshake")
    link = Recorder({ha1g.steps[0][0]: b"\x06RDTP" + bytes(20)})
    probe.run_family(link, ha1g, 115200)
    assert ha1g.exit not in [d for _, d in link.writes]   # an ACK is not RDTP 00 01: no reboot
    assert set(probe._PLAIN_EXITS) == {b"", b"E", b"\x06", b"b", b"END", b"ENDR", b"AL~E\r\n"}


def test_tkx80_ident_contains_a_driver_type():
    from walkie_programmer.lab.handshakes import _TKX80_TYPES
    assert {b"P0280", b"PG481", b"M7600", b"P2600", b"8102"} <= set(_TKX80_TYPES)
    follow = fam_named("Kenwood TK-x80 'PROGRAM' (even parity)").follow_up
    for ident, good in ((b"P0280\x00\x00\x00", True), (b"\x00M8102\x00\x00", True), (b"\xffm7600\xff\xff", True),
                        (b"P9999\x00\x00\x00", False)):
        link = Recorder({b"\x02": ident, b"\x06": b"\x06"})
        assert (not isinstance(follow(link, [(b"PROGRAM", b"\x06")]), probe.FollowUpFailed)) is good, ident


class PacedSilence(Recorder):
    """A TK-760 that sends one idle byte, then goes quiet: records when the on-send callback fires."""

    def __init__(self):
        super().__init__()
        self.idle = [b"\xff"]

    def read(self, n):
        out = self.idle.pop(0) if self.idle and n == 1 else b""
        self.events.append(("R", out))
        return out


def test_on_send_fires_after_the_paced_pre_read_and_before_the_first_write(monkeypatch):
    fake_clock(monkeypatch)
    fam = fam_named("Kenwood TK-760 'PROGRAM' paced by the radio")
    link = PacedSilence()
    probe.run_family(link, fam, 9600, on_first_send=lambda: link.events.append(("send", b"")))
    i = link.events.index(("send", b""))
    assert link.events[i - 1] == ("R", b"\xff") and link.events[i + 1] == ("W", b"P")
    assert link.events.count(("send", b"")) == 1
    gap = probe.Family("gap", [9600], [(b"AB", 0, 1)], [], byte_gap=0.01, settle=0, label="x family")
    link = Recorder()
    probe.run_family(link, gap, 9600, on_first_send=lambda: link.events.append(("send", b"")))
    assert link.events[link.events.index(("send", b"")) + 1] == ("W", b"A")
