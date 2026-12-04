"""core/detect.find_radio: one ordered search (native drivers, CHIRP detectors, then every probe family)."""
import dataclasses
import time

import pytest

from walkie_programmer import chirp_bridge
from walkie_programmer.core import detect, messages
from walkie_programmer.core.errors import UserError
from walkie_programmer.core.link import BaseLink, LinkError
from walkie_programmer.drivers.baofeng_888sd import ACK, AUTH_HANDSHAKE, PASSWORD_ENTRY, PROBE, Baofeng888SD
from walkie_programmer.lab import probe

UV5R_MAGIC = b"\x50\xBB\xFF\x20\x12\x07\x25"
BF888S = "classic 02, pause, PROGRAM (BF-888S/H777)"
BF888S_IDENT = b"P3107\xf7\x00\x00"   # read from a real BF-888S
RT18_MAGIC = b"\x02JSOGRAP"
MINI_FAMILY = "UV-17Pro family 'PROGRAMCOLORPROU'"
MINI_MAGIC = b"PROGRAMCOLORPROU"
MINI_ANSWERS = {MINI_MAGIC: b"\x06", b"F": bytes.fromhex("01360174040005200220026001035003"), b"M": b"5RMINI  +L00000"}


class Radio(BaseLink):
    """A fake radio behind one opened port: answers the frames it knows, stays silent on everything else."""

    def __init__(self, answers: dict, baud: int) -> None:
        super().__init__()
        self.answers, self.baud, self._pending = answers, baud, b""

    def write(self, data: bytes) -> None:
        self._pending = self.answers.get(bytes(data), b"")

    def read(self, n: int) -> bytes:
        out, self._pending = self._pending[:n], self._pending[n:]
        return out


class Port:
    """link_factory for find_radio: records every opening and checks every link is closed again."""

    def __init__(self, answers: dict) -> None:
        self.answers, self.opened, self.closed = answers, [], 0

    def __call__(self, baud: int) -> BaseLink:
        link = Radio(self.answers, baud)
        port = self

        def close():
            port.closed += 1
        link.close = close
        self.opened.append(baud)
        return link


@pytest.fixture(autouse=True)
def no_waiting(monkeypatch):
    monkeypatch.setattr(time, "sleep", lambda s: None)
    monkeypatch.setattr(detect, "_chirp_detectors", lambda: [])


def label(driver) -> str:
    return chirp_bridge.chirp_label(driver.RCLASS)


def test_native_radio_found_first():
    port = Port({PROBE: b"\x00\x01\x02\x18", PASSWORD_ENTRY: ACK, AUTH_HANDSHAKE: ACK})
    found = detect.find_radio(port)
    assert found.driver is Baofeng888SD and found.candidates == []
    assert found.family == "Baofeng GMSK" and "BF-888SD" in found.description
    # the Mini's family is asked first (one opening at 115200), then the native driver: nothing else ran
    assert port.opened == [115200, Baofeng888SD.BAUD] and port.closed == 2


def test_probe_family_answers_with_one_model():
    port = Port({RT18_MAGIC: b"\x06", b"\x02": b"P3107\xf7\x00\x00", b"\x06": b"\x06"})
    seen = []
    found = detect.find_radio(port, progress=seen.append)
    assert found.driver is not None and label(found.driver) == "Retevis RT18" and found.candidates == []
    assert found.family == "classic 02+'JSOGRAP'" and found.description == "Retevis RT18 (classic Retevis family)"
    assert messages.looking_for("classic Retevis family") in seen and messages.looking_for("Baofeng UV-5R family") in seen
    assert messages.looking_for("Baofeng BF-888SD family") not in seen   # the GMSK probe family comes last
    assert len(port.opened) == port.closed


def test_probe_family_answers_with_several_models():
    port = Port({UV5R_MAGIC: b"\x06", b"\x02": b"\xaa\x36\x74\x04\x00\x05\x20\xdd", b"\x06": b"\x06"})
    found = detect.find_radio(port)
    assert found.driver is None and len(found.candidates) > 1
    assert label(found.candidates[0]) == "Baofeng UV-5R"
    assert found.family.startswith("UV-5R binary magic") and found.description == "Baofeng UV-5R (Baofeng UV-5R family)"
    assert len(port.opened) == port.closed


def test_junk_reply_is_not_found():
    # one 0xff byte answers the UV-5R magic: the family "replied", but the follow-up finds no ACK
    port = Port({UV5R_MAGIC: b"\xff"})
    assert detect.find_radio(port) is None
    assert len(port.opened) == port.closed


def test_cancel_between_families_raises_cancelled():
    port = Port({})
    seen = []
    with pytest.raises(UserError) as e:
        detect.find_radio(port, progress=seen.append, cancel=lambda: len(seen) >= 3)
    assert e.value.code == "cancelled" and e.value.message == messages.cancelled()
    assert len(seen) == 3 and len(port.opened) == port.closed


def test_nothing_answers_returns_none():
    port = Port({})
    seen = []
    assert detect.find_radio(port, progress=seen.append) is None
    plan = sum(len(f.bauds) for f in probe.families())
    natives = detect.registry.detecting_drivers()
    fams = probe.families()
    assert len(port.opened) == port.closed == len(natives) + plan
    # the first family at its first baud, quick natives (each at its BAUD), the quick families, the slow natives,
    # then every other family in table order (the first family there with the bauds it has left)
    slow = [d for d in natives if d.DETECT_SLOW]
    first = [f for f in fams if f.first]
    rest = [dataclasses.replace(f, bauds=f.bauds[1:]) if f.first else f for f in fams]
    order = ([d for d in natives if d not in slow], [f for f in rest if f.early and f.quick], slow,
             [f for f in rest if f.early and not f.quick], [f for f in rest if not f.early])
    assert [d.MODEL for d in slow] == ["M-13 Pro (UV-5RM Plus / 5RM)"] and [f.name for f in order[1]] == [BF888S]
    assert [f.name for f in first] == [MINI_FAMILY]
    assert port.opened == [f.bauds[0] for f in first] + [d.BAUD for d in order[0]] + \
        [b for f in order[1] for b in f.bauds] + [d.BAUD for d in order[2]] + [b for f in order[3] + order[4] for b in f.bauds]
    assert seen == [messages.looking_for(f.label) for f in first] + \
        [messages.looking_for(getattr(d, "FAMILY", "") or d.MODEL) for d in order[0]] + \
        [messages.looking_for(f.label) for f in order[1]] + \
        [messages.looking_for(getattr(d, "FAMILY", "") or d.MODEL) for d in order[2]] + \
        [messages.looking_for(f.label) for f in order[3] + order[4]]   # once per family, not per baud


def test_common_baofeng_families_run_before_the_chirp_detectors(monkeypatch):
    events = []
    real_run = probe.run_family

    def run(link, fam, baud):
        events.append(fam.name)
        return real_run(link, fam, baud)

    class Detector(AnsweringDetector):
        def identify(self):
            events.append("CHIRP detector")
            return None
    monkeypatch.setattr(probe, "run_family", run)
    monkeypatch.setattr(detect, "_chirp_detectors", lambda: [Detector, Detector])
    assert detect.find_radio(Port({})) is None
    first_detector = events.index("CHIRP detector")
    early = [f.name for f in probe.families() if f.early]
    # the first family once, the quick ones, then the other early ones (the first family for the bauds it has left)
    assert events[:first_detector] == [f.name for f in probe.families() if f.first] + \
        [f.name for f in probe.families() if f.early and f.quick for _ in f.bauds] + \
        [f.name for f in probe.families() if f.early and not f.quick for _ in f.bauds[1 if f.first else 0:]]
    assert events[first_detector:first_detector + 2] == ["CHIRP detector"] * 2
    assert {n for n in early if n.startswith("UV-5R binary magic")} == {f.name for f in probe.families()
                                                                        if f.name.startswith("UV-5R binary magic")}
    assert BF888S in early
    assert len([f for f in probe.families() if f.early and f.chirp_modules == ["baofeng_uv17Pro"]]) == 6
    assert events[:3] == [MINI_FAMILY, BF888S, "UV-5R binary magic (UV-5R (fw 291+))"]
    assert events[-1] == "Baofeng GMSK digital (prOGRAM, password-locked)"
    rest = events[first_detector + 2:]
    assert rest == [f.name for f in probe.families() if not f.early for _ in f.bauds]   # the rest in table order


def test_a_uv5r_answers_before_any_chirp_detector_runs(monkeypatch):
    ran = []

    class Detector(AnsweringDetector):
        def identify(self):
            ran.append(1)
            return "CHIRP: Fake FX-1"
    monkeypatch.setattr(detect, "_chirp_detectors", lambda: [Detector])
    port = Port({UV5R_MAGIC: b"\x06", b"\x02": b"\xaa\x36\x74\x04\x00\x05\x20\xdd", b"\x06": b"\x06"})
    found = detect.find_radio(port)
    assert found.family.startswith("UV-5R binary magic") and ran == []


def test_include_probe_false_skips_the_families():
    port = Port({})
    assert detect.find_radio(port, include_probe=False) is None
    assert len(port.opened) == len(detect.registry.detecting_drivers())


def test_preferred_first():
    classes = probe.chirp_classes_for(["uv5r"])
    labels = [label(c) for c in classes]
    assert label(detect.preferred_first(classes, "Baofeng UV-5R", [])[0]) == "Baofeng UV-5R"
    assert label(detect.preferred_first(classes, "", ["CHIRP: Baofeng UV-82"])[0]) == "Baofeng UV-82"
    # a model the user already has wins over the family's preferred guess
    assert label(detect.preferred_first(classes, "Baofeng UV-5R", ["CHIRP: Baofeng BF-F8HP"])[0]) == "Baofeng BF-F8HP"
    assert [label(c) for c in detect.preferred_first(classes, "", [])] == labels


def test_chirp_classes_for_keeps_chirp_order_and_preferred_is_set():
    classes = probe.chirp_classes_for(["uv5r", "baofeng_wp970i"])
    assert len(classes) > 12 and all(c.RCLASS.__module__.split(".")[-1] in ("uv5r", "baofeng_wp970i") for c in classes)
    assert [label(c) for c in classes][:12] == probe.chirp_models_for(["uv5r", "baofeng_wp970i"])[:12]
    fams = probe.families()
    assert {f.preferred for f in fams if f.name.startswith("UV-5R binary magic")} == {"Baofeng UV-5R"}
    assert {f.preferred for f in fams if f.name.startswith("UV-17Pro family")} == {"Baofeng UV-17Pro"}
    assert fams[-1].preferred == ""
    bf888 = [f for f in fams if f.name == "classic 02, pause, PROGRAM (BF-888S/H777)"][0]
    assert bf888.preferred == "Baofeng BF-888" and bf888.preferred in probe.chirp_models_for(bf888.chirp_modules, 100)


def test_known_model_wins_in_the_real_uv5r_family():
    port = Port({UV5R_MAGIC: b"\x06", b"\x02": b"\xaa\x36\x74\x04\x00\x05\x20\xdd", b"\x06": b"\x06"})
    found = detect.find_radio(port, known_models=["CHIRP: Baofeng BF-F8HP"])
    assert found.driver is None and label(found.candidates[0]) == "Baofeng BF-F8HP"
    assert found.description == "Baofeng BF-F8HP (Baofeng UV-5R family)"


def test_search_order():
    fams = probe.families()
    names = [f.name for f in fams]
    uv5r = [i for i, n in enumerate(names) if n.startswith("UV-5R binary magic")]
    classic = [i for i, n in enumerate(names) if n.startswith(("classic", "PROGRAM string"))]
    uv17pro = [i for i, f in enumerate(fams) if f.chirp_modules == ["baofeng_uv17Pro"]]
    others = [i for i, n in enumerate(names) if n.startswith(("UV-17Pro family", "BTECH", "Kenwood", "Quansheng"))
              and i not in uv17pro]
    assert names[0] == "UV-5R binary magic (UV-5R (fw 291+))"
    assert max(uv5r) < min(classic)                       # every UV-5R entry before every classic magic
    assert names[max(uv5r) + 1] == "classic 02, pause, PROGRAM (BF-888S/H777)"
    assert uv17pro == list(range(max(uv5r) + 2, max(uv5r) + 8))   # the six Baofeng UV-17 Pro magics come next
    assert max(i for i in classic if i > max(uv17pro)) < min(others)
    assert names[-1] == "Baofeng GMSK digital (prOGRAM, password-locked)" and len(names) == len(set(names))


def test_pause_only_after_a_reply(monkeypatch):
    pauses = []
    monkeypatch.setattr(time, "sleep", pauses.append)
    assert detect.find_radio(Port({})) is None
    assert 0.15 not in pauses     # a silent port is not waited on between tries
    pauses.clear()
    assert detect.find_radio(Port({UV5R_MAGIC: b"\xff"})) is None
    assert pauses.count(0.15) == 1   # one reply (junk): one pause before the next try


def test_family_labels_are_plain_words():
    fams = probe.families()
    assert all(f.label.endswith("family") for f in fams)
    assert not any("family family" in messages.which_model(f.label) for f in fams)
    assert not any("family family" in messages.found_family("X", f.label) for f in fams)
    assert not any(c in f.label for f in fams for c in "'\"\\+") and not any("0x" in f.label for f in fams)
    by_name = {f.name: f.label for f in fams}
    assert by_name["Baofeng GMSK digital (prOGRAM, password-locked)"] == "Baofeng BF-888SD family"
    assert by_name["Kenwood/AnyTone live 'ID'"] == "Kenwood or AnyTone family"
    assert by_name["Quansheng UV-K5 hello"] == "Quansheng UV-K5 family"
    assert {f.label for f in fams if f.name.startswith("BTECH")} == {"BTECH family"}
    assert by_name["classic 02, pause, PROGRAM (BF-888S/H777)"] == "Baofeng BF-888S / Retevis H777 family"
    assert by_name["classic 02+'JSOGRAP'"] == "classic Retevis family"
    assert by_name["UV-17Pro family 'PROGRAMBFNORMALU'"] == "Baofeng UV-17 Pro family"
    assert messages.detecting("X") == messages.looking_for("X") == "Looking for the radio: X"


class AnsweringDetector:
    BAUD = 9600
    MODEL = "CHIRP: Fake FX-1"

    def __init__(self, link):
        self.link = link

    def identify(self):
        return "CHIRP: Fake FX-1"


class BrokenDetector(AnsweringDetector):
    def identify(self):
        raise RuntimeError("detector tripped over a silent port")


def test_chirp_detector_answers_after_a_broken_one(monkeypatch):
    monkeypatch.setattr(detect, "_chirp_detectors", lambda: [BrokenDetector, AnsweringDetector])
    port = Port({})
    seen = []
    found = detect.find_radio(port, progress=seen.append)
    assert found.family == "chirp-detector" and found.driver is AnsweringDetector and found.candidates == []
    assert found.description == "Fake FX-1" and messages.looking_for("Fake FX-1") in seen
    early = sum(len(f.bauds) for f in probe.families() if f.early)   # the common Baofeng families run first
    assert len(port.opened) == port.closed == len(detect.registry.detecting_drivers()) + early + 2


def test_links_are_closed_when_a_family_raises(monkeypatch):
    def boom(link, fam, baud):
        raise RuntimeError("boom")
    monkeypatch.setattr(probe, "run_family", boom)
    port = Port({})
    with pytest.raises(RuntimeError):
        detect.find_radio(port)
    assert port.opened and len(port.opened) == port.closed


def test_native_link_error_propagates_and_closes(monkeypatch):
    def gone(self):
        raise LinkError("port vanished")
    monkeypatch.setattr(Baofeng888SD, "identify", gone)
    port = Port({})
    with pytest.raises(LinkError):
        detect.find_radio(port)
    assert port.opened == [115200, Baofeng888SD.BAUD] and port.closed == 2   # the first family, then the native


def test_native_other_exception_continues(monkeypatch):
    def strange(self):
        raise ValueError("strange reply")
    monkeypatch.setattr(Baofeng888SD, "identify", strange)
    port = Port({})
    assert detect.find_radio(port, include_probe=False) is None
    assert len(port.opened) == port.closed == len(detect.registry.detecting_drivers())


def test_kenwood_id_reply_shorter_than_16_bytes_is_found():
    port = Port({b"ID\r": b"ID TH-D74\r"})
    found = detect.find_radio(port)
    assert found.family == "Kenwood/AnyTone live 'ID'" and found.description.endswith("(Kenwood or AnyTone family)")
    assert len(port.opened) == port.closed


def test_kenwood_junk_reply_is_not_found():
    assert detect.find_radio(Port({b"ID\r": b"\xff\xff"})) is None


def test_btech_needs_an_ack():
    btech = [f for f in probe.families() if f.name.startswith("BTECH")][0]
    found = detect.find_radio(Port({btech.steps[0][0]: b"\x06"}))
    assert found.family == btech.name and found.description.endswith("(BTECH family)")
    assert detect.find_radio(Port({f.steps[0][0]: b"\xff" for f in probe.families() if f.name.startswith("BTECH")})) is None


class Echo(Radio):
    """A port that hands every frame straight back (a loop-back cable, or a radio that only echoes)."""

    def write(self, data: bytes) -> None:
        self._pending = bytes(data)


def test_an_echoing_port_is_not_a_radio():
    assert detect.find_radio(lambda baud: Echo({}, baud)) is None
    assert not probe._id_reply([b"ID\r"])


def test_ident_must_be_its_full_length():
    port = Port({UV5R_MAGIC: b"\x06", b"\x02": b"\xaa\x36\x74\x04", b"\x06": b"\x06"})
    assert detect.find_radio(port) is None


def test_uv17_model_string_must_have_the_drivers_length():
    fam = [f for f in probe.families() if f.chirp_modules == ["baofeng_uv17Pro"]][0]
    magic = fam.steps[0][0]
    short = probe.run_family(Radio({magic: b"\x06", b"F": bytes(16), b"M": b"UV1"}, 115200), fam, 115200)
    assert short.answered and not short.follow_up_ok
    full = probe.run_family(Radio({magic: b"\x06", b"F": bytes(16), b"M": b"UV13S   +L00000"}, 115200), fam, 115200)
    assert full.follow_up_ok


def test_gmsk_follow_up_needs_the_password_steps_acknowledged():
    fam = [f for f in probe.families() if f.name.startswith("Baofeng GMSK")][0]
    r = probe.run_family(Radio({PROBE: b"\x00\x01\x02\x18"}, 9600), fam, 9600)
    assert r.answered and not r.follow_up_ok
    r = probe.run_family(Radio({PROBE: b"\x00\x01\x02\x18", b"\x02ucbfpwd": b"\x06"}, 9600), fam, 9600)
    assert r.answered and not r.follow_up_ok


def test_exact_byte_count_rule_without_accept():
    fam = probe.Family("four bytes", [9600], [(b"Q", 0, 4)], [], label="test")
    short = probe.ProbeResult(fam.name, 9600, [(b"Q", b"\x01\x02")], True)
    full = probe.ProbeResult(fam.name, 9600, [(b"Q", b"\x01\x02\x03\x04")], True)
    assert not detect._counts(fam, short) and detect._counts(fam, full)


def test_run_family_flags_a_failed_follow_up():
    fam = [f for f in probe.families() if f.name.startswith("UV-5R binary magic")][0]
    r = probe.run_family(Radio({UV5R_MAGIC: b"\xff"}, 9600), fam, 9600)
    assert r.answered and not r.follow_up_ok and r.interpretation == "replied but not with ACK (0x06)"
    ok = probe.run_family(Radio({UV5R_MAGIC: b"\x06", b"\x02": b"\xaa\x36\x74\x04\x00\x05\x20\xdd", b"\x06": b"\x06"}, 9600),
                          fam, 9600)
    assert ok.answered and ok.follow_up_ok


def test_a_silent_search_uses_one_usb_session(tmp_path):
    """Android refuses to reopen a USB device closed milliseconds earlier: the whole search opens it once, closes it once."""
    from tests.fakes import FakeDevice
    from walkie_programmer.android_link import AndroidLink
    from walkie_programmer.core.link import OneLog

    class Session(FakeDevice):
        name = "Ch34x"

        def __init__(self):
            super().__init__([(None, None)] * 400)
            self.sessions = self.closes = 0
            self.live = False

        def open(self, baud):
            if not self.live:   # UsbSerialDevice.open only opens when no session is open; otherwise it sets the baud
                self.sessions += 1
                self.live = True
            super().open(baud)

        def close(self):
            self.closes += 1
            self.live = False

    dev, bauds = Session(), []

    def make(baud):
        bauds.append(baud)
        return AndroidLink(dev, baud, timeout=0.001, owns_device=False)
    links = OneLog(make, tmp_path, "detect", on_close=dev.close)
    try:
        assert detect.find_radio(links) is None
    finally:
        links.close()
    links.close()   # a second close does not close the device again
    assert len(bauds) > 1 and dev.sessions == 1 and dev.closes == 1 and not dev.live
    assert dev.opened_baud == bauds[-1]   # every try still set its own baud on the open session


COLORPRO_MINIS = {"Baofeng GM-21", "Baofeng UV-17ProGPS", "Baofeng UV-21ProGPS", "Baofeng UV-28Plus", "Baofeng UV-32",
                  "Baofeng UV-5G Mini", "Baofeng UV-5R Mini", "Radioddity GM-30 Plus", "Radioddity GM-30 Pro"}


def uv17pro_port(magic: bytes, model: bytes) -> Port:
    return Port({magic: b"\x06", b"F": bytes(16), b"M": model})


def test_the_radio_names_itself_in_the_uv17pro_family():
    found = detect.find_radio(uv17pro_port(b"PROGRAMCOLORPROU", b"5RMINI  +L00000"))
    assert found.driver is not None and label(found.driver) == "Baofeng UV-5R Mini" and found.candidates == []
    assert found.description == "Baofeng UV-5R Mini (Baofeng UV-17 Pro family)"
    assert found.family_label == "Baofeng UV-17 Pro family" and found.model_label == "Baofeng UV-5R Mini"
    assert found.family == "UV-17Pro family 'PROGRAMCOLORPROU'"


def test_the_radios_own_name_beats_a_known_model():
    found = detect.find_radio(uv17pro_port(b"PROGRAMCOLORPROU", b"5RMINI  +L00000"), known_models=["CHIRP: Baofeng UV-17ProGPS"])
    assert label(found.driver) == "Baofeng UV-5R Mini" and found.candidates == []


def test_an_unknown_name_leaves_the_models_of_that_magic():
    found = detect.find_radio(uv17pro_port(b"PROGRAMCOLORPROU", b"XYZXYZ  +L00000"))
    labels = [label(c) for c in found.candidates]
    assert found.driver is None and len(labels) == 9 and set(labels) == COLORPRO_MINIS
    assert not {"Baofeng UV-17Pro", "Baofeng K6", "Baofeng 5RM"} & set(labels)   # other magics


def test_several_models_match_the_name():
    found = detect.find_radio(uv17pro_port(b"PROGRAMBFNORMALU", b"5RM     +L00000"))
    labels = [label(c) for c in found.candidates]
    assert found.driver is None and set(labels[:2]) == {"Baofeng 5RM", "MaxTalker MT-5RM"}
    assert "Baofeng UV-5RM Plus" in labels[2:]
    found = detect.find_radio(uv17pro_port(b"PROGRAMBFNORMALU", b"5RM     +L00000"), known_models=["CHIRP: MaxTalker MT-5RM"])
    assert label(found.candidates[0]) == "MaxTalker MT-5RM" and found.description == "MaxTalker MT-5RM (Baofeng UV-17 Pro family)"


def test_a_name_under_three_characters_is_no_name():
    found = detect.find_radio(uv17pro_port(b"PROGRAMCOLORPROU", b"5R" + b"\xff" * 13))
    assert found.driver is None and {label(c) for c in found.candidates} == COLORPRO_MINIS and len(found.candidates) == 9


def test_model_token_and_name():
    assert detect._model_token(b"5RMINI  +L00000") == "5RMINI"
    assert detect._model_token(b"mt-5rm\x00") == "MT5RM"
    assert detect._model_token(b"5R\xff\xff") == "" and detect._model_token(b"") == ""
    assert detect._model_name("UV-5R Mini") == "UV5RMINI" and detect._model_name("K5-Plus") == "K5PLUS"


A58_MAGIC = b"\x50\xBB\xFF\x20\x14\x04\x13"


def uv5r_port(magic: bytes) -> Port:
    return Port({magic: b"\x06", b"\x02": b"\xaa\x36\x74\x04\x00\x05\x20\xdd", b"\x06": b"\x06"})


def test_the_a58_magic_still_asks_with_a_known_model_first():
    found = detect.find_radio(uv5r_port(A58_MAGIC), known_models=["CHIRP: Baofeng BF-A58"])
    assert found.driver is None and label(found.candidates[0]) == "Baofeng BF-A58"
    assert {"Baofeng BF-F8HP", "Baofeng BF-A58", "Baofeng BF-A58S", "Baofeng GT-3WP", "Baofeng UV-82WP", "Baofeng UV-9R",
            "Retevis RT6"} <= {label(c) for c in found.candidates}


def test_the_fw291_magic_keeps_the_wp970i_models():
    found = detect.find_radio(uv5r_port(UV5R_MAGIC))
    labels = {label(c) for c in found.candidates}
    assert found.driver is None and {"Baofeng BF-F8HP", "Baofeng 5RX", "Baofeng UV-S9X3", "Baofeng UV-5R"} <= labels
    assert "Baofeng UV-82" not in labels   # its only magic is another one


def test_narrowing_never_drops_a_class_that_declares_the_magic():
    for fam in probe.families():
        magics, classes = detect._family_magics(fam), probe.chirp_classes_for(fam.chirp_modules)
        kept = detect._by_magic(classes, magics)
        assert all(c in kept for c in classes if set(detect._declared_magics(c)) & magics), fam.name
        assert all(c in kept for c in classes if not detect._declared_magics(c)), fam.name


def test_the_classic_families_keep_the_models_that_declare_program():
    def kept(name):
        fam = [f for f in probe.families() if f.name == name][0]
        return {label(c) for c in detect._by_magic(probe.chirp_classes_for(fam.chirp_modules), detect._family_magics(fam))}
    assert {"Baofeng BF-T20FRS", "Baofeng BF-V8A", "BTECH FRS-B1"} <= kept("classic 02, pause, PROGRAM (BF-888S/H777)")
    assert {"Retevis RA86", "Retevis RA87"} <= kept("classic 02+'PROGRAM'")


def test_declared_magics_reads_both_attributes():
    class R:
        _magic = b"AB"

    class D:
        RCLASS = R
    assert detect._declared_magics(D) == [b"AB"]
    R._idents = [b"CD"]
    assert detect._declared_magics(D) == [b"CD", b"AB"]
    assert detect._declared_magics(type("X", (), {})) == []


def test_one_model_left_after_narrowing_is_the_driver():
    found = detect.find_radio(uv17pro_port(b"PROGRAMBF-K6PROU", b"\xff" * 15))   # the follow-up wants a 15-byte M reply
    assert found.driver is not None and label(found.driver) == "Baofeng K6" and found.candidates == []
    assert found.description == "Baofeng K6 (Baofeng UV-17 Pro family)"


# --- the BF-888S: found before the slow native handshake, and named by its ident -------------------------------------

def bf888s_port(ident: bytes = BF888S_IDENT) -> Port:
    return Port({b"\x02": ident, b"PROGRAM": b"\x06", b"\x06": b"\x06"})


def test_a_bf888s_is_found_before_the_slow_native_handshake(monkeypatch):
    asked = []
    real = detect._identify

    def identify(link_factory, d, timed=""):
        asked.append(d.MODEL)
        return real(link_factory, d, timed)
    monkeypatch.setattr(detect, "_identify", identify)
    port = bf888s_port()
    found = detect.find_radio(port)
    assert found.family == BF888S
    # the first family, one quick native, then the BF-888S family: no M-13 Pro wait
    assert asked == ["BF-888SD"] and port.opened == [115200, 9600, 9600]
    assert port.closed == 3


def test_a_bf888s_ident_names_the_model_without_a_question():
    found = detect.find_radio(bf888s_port())
    assert found.driver is not None and label(found.driver) == "Baofeng BF-888" and found.candidates == []
    assert found.description == "Baofeng BF-888 (Baofeng BF-888S / Retevis H777 family)"
    assert found.model_label == "Baofeng BF-888"


def test_a_known_model_that_fits_the_ident_is_the_driver():
    found = detect.find_radio(bf888s_port(), known_models=["CHIRP: Retevis H777"])
    assert label(found.driver) == "Retevis H777" and found.candidates == []


def test_a_known_model_that_does_not_fit_the_ident_is_passed_over():
    found = detect.find_radio(bf888s_port(), known_models=["CHIRP: Baofeng BF-1909"])
    assert label(found.driver) == "Baofeng BF-888"


def test_an_ident_the_preferred_model_does_not_declare_still_asks():
    found = detect.find_radio(bf888s_port(b"P320h\xf7\x00\x00"))
    assert found.driver is None and len(found.candidates) > 1 and label(found.candidates[0]) == "Baofeng BF-888"


def test_only_the_bf888s_family_is_quick_and_named_by_its_ident():
    fams = probe.families()
    assert [f.name for f in fams if f.quick] == [BF888S] == [f.name for f in fams if f.ident_names]
    assert all(f.early for f in fams if f.quick)



def test_bluetooth_search_tries_only_the_bluetooth_families_once_each():
    port = Port({})
    seen = []
    assert detect.find_radio(port, progress=seen.append, bluetooth=True) is None
    fams = probe.bluetooth_families()
    assert [f.name for f in fams][0] == "UV-17Pro family 'PROGRAMCOLORPROU'" and len(fams) == 6
    assert all(f.chirp_modules == ["baofeng_uv17Pro"] for f in fams)
    assert port.opened == [f.bauds[0] for f in fams] and port.closed == len(fams)


def test_a_mini_is_named_at_once_over_bluetooth():
    port = uv17pro_port(b"PROGRAMCOLORPROU", b"5RMINI  +L00000")
    found = detect.find_radio(port, bluetooth=True)
    assert label(found.driver) == "Baofeng UV-5R Mini" and len(port.opened) == 1


def test_cable_search_is_unchanged_by_default():
    a, b = Port({}), Port({})
    detect.find_radio(a)
    detect.find_radio(b, bluetooth=False)
    assert a.opened == b.opened and len(a.opened) > 100



class RecordingPort(Port):
    """A Port that also keeps every frame written, in order, with the baud it went out at."""

    def __init__(self, answers: dict) -> None:
        super().__init__(answers)
        self.frames = []

    def __call__(self, baud: int) -> BaseLink:
        link = super().__call__(baud)
        write = link.write

        def recording(data: bytes) -> None:
            self.frames.append((baud, bytes(data)))
            write(data)
        link.write = recording
        return link


def test_only_the_mini_family_is_asked_first():
    fams = probe.families()
    assert [f.name for f in fams if f.first] == [MINI_FAMILY]
    assert all(f.early and f.ble for f in fams if f.first)


def test_a_mini_is_asked_before_any_other_handshake():
    # a UV-5R Mini keys its transmitter when it is sent any handshake but its own, and the burst next to the cable
    # knocks the cable's chip over: so the very first frame of a cable search is the Mini's own magic
    port = RecordingPort(MINI_ANSWERS)
    found = detect.find_radio(port)
    assert found is not None and found.family == MINI_FAMILY and "UV-5R Mini" in found.description
    assert port.opened == [115200] and port.closed == 1
    assert port.frames[0] == (115200, MINI_MAGIC)
    sent = [frame for _, frame in port.frames]
    assert PROBE not in sent and b"\x02" not in sent and b"PROGRAM" not in sent and b"PROGRAMBFNORMALU" not in sent


def test_the_first_family_is_asked_once_per_baud_when_it_stays_silent():
    port = RecordingPort({})
    assert detect.find_radio(port) is None
    assert [f for f in port.frames if f[1] == MINI_MAGIC] == [(115200, MINI_MAGIC), (57600, MINI_MAGIC)]   # once per baud
    assert port.frames[0] == (115200, MINI_MAGIC)


def test_the_slow_native_waits_out_the_first_familys_magic(monkeypatch):
    # an M-13 Pro that was sent the Mini's magic ignores its own, or half-answers it, for some ten seconds (measured
    # on a real one): the slow native handshake starts no sooner than that after the first frame of the search
    clock = [100.0]
    monkeypatch.setattr(time, "monotonic", lambda: clock[0])
    monkeypatch.setattr(time, "sleep", lambda s: clock.__setitem__(0, clock[0] + s))
    asked = {}
    real = detect._identify

    def identify(link_factory, d, timed=""):
        asked.setdefault(d.MODEL, clock[0])
        return real(link_factory, d, timed)
    monkeypatch.setattr(detect, "_identify", identify)
    assert detect.find_radio(Port({}), include_probe=True) is None
    assert asked["BF-888SD"] - 100.0 < 2            # the quick native is not held back
    assert asked["M-13 Pro (UV-5RM Plus / 5RM)"] - 100.0 >= detect.FOREIGN_MAGIC_SETTLE == 10.0


def test_the_wait_before_the_slow_native_can_be_cancelled(monkeypatch):
    clock = [0.0]
    monkeypatch.setattr(time, "monotonic", lambda: clock[0])
    monkeypatch.setattr(time, "sleep", lambda s: clock.__setitem__(0, clock[0] + s))
    with pytest.raises(UserError) as e:
        detect.find_radio(Port({}), cancel=lambda: clock[0] > 5.0)
    assert e.value.code == "cancelled" and clock[0] < 7.0
