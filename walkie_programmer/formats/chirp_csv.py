"""CHIRP CSV import/export — the universal bridge to any radio CHIRP supports."""
from __future__ import annotations

import csv
import io
from pathlib import Path
from typing import Optional

from ..core.channel import Channel, Tone

HEADER = ["Location", "Name", "Frequency", "Duplex", "Offset", "Tone", "rToneFreq", "cToneFreq",
          "DtcsCode", "DtcsPolarity", "RxDtcsCode", "CrossMode", "Mode", "TStep", "Skip", "Power",
          "Comment", "URCALL", "RPT1CALL", "RPT2CALL", "DVCODE"]

# Fallback watt values when the exporting driver does not say; CHIRP picks the
# closest level the importing radio has, so "high" must be a big number.
POWER_TEXT = {"high": "50.0W", "medium": "4.0W", "low": "0.5W"}


def _tone_fields(ch: Channel) -> dict:
    """Map our (rx_tone, tx_tone) to CHIRP's Tone/rToneFreq/cToneFreq/Dtcs columns."""
    f = {"Tone": "", "rToneFreq": "88.5", "cToneFreq": "88.5", "DtcsCode": "023",
         "DtcsPolarity": "NN", "RxDtcsCode": "023", "CrossMode": "Tone->Tone"}
    tx, rx = ch.tx_tone, ch.rx_tone
    if tx is None and rx is None:
        return f
    if tx and tx.kind == "ctcss":
        f["rToneFreq"] = f"{tx.value:.1f}"
    if rx and rx.kind == "ctcss":
        f["cToneFreq"] = f"{rx.value:.1f}"
    if tx and tx.kind == "dcs":
        f["DtcsCode"] = f"{int(tx.value):03d}"
    if rx and rx.kind == "dcs":
        f["RxDtcsCode"] = f"{int(rx.value):03d}"
    pol_tx = "R" if (tx and tx.kind == "dcs" and tx.inverted) else "N"
    pol_rx = "R" if (rx and rx.kind == "dcs" and rx.inverted) else "N"
    f["DtcsPolarity"] = pol_tx + pol_rx

    if tx and rx is None and tx.kind == "ctcss":
        f["Tone"] = "Tone"
    elif tx and rx and tx == rx and tx.kind == "ctcss":
        f["Tone"] = "TSQL"
    elif tx and rx and tx.kind == "dcs" and rx.kind == "dcs" and tx.value == rx.value:
        f["Tone"] = "DTCS"
        f["RxDtcsCode"] = f["DtcsCode"]
    else:
        f["Tone"] = "Cross"

        def kind(t):
            return "" if t is None else ("Tone" if t.kind == "ctcss" else "DTCS")

        f["CrossMode"] = f"{kind(tx)}->{kind(rx)}"
    return f


def channel_to_row(ch: Channel, power_watts: Optional[dict] = None) -> dict:
    if power_watts and ch.power in power_watts:
        power_text = f"{power_watts[ch.power]:.1f}W"
    else:
        power_text = POWER_TEXT.get(ch.power, POWER_TEXT["high"])
    if ch.tx_inhibit:
        duplex, offset = "off", 0
    elif ch.offset_hz == 0:
        duplex, offset = "", 0
    elif abs(ch.offset_hz) >= 70_000_000:  # CHIRP's heuristic for a true split
        duplex, offset = "split", ch.tx_hz
    else:
        duplex, offset = ("+" if ch.offset_hz > 0 else "-"), abs(ch.offset_hz)
    row = {
        "Location": ch.number, "Name": ch.name, "Frequency": f"{ch.rx_hz / 1e6:.6f}",
        "Duplex": duplex, "Offset": f"{offset / 1e6:.6f}", "Mode": "NFM" if ch.narrow else "FM",
        "TStep": "5.00", "Skip": "S" if ch.skip else "", "Power": power_text,
        "Comment": ch.extras.get("comment", ""), "URCALL": "", "RPT1CALL": "", "RPT2CALL": "", "DVCODE": "",
    }
    row.update(_tone_fields(ch))
    return row


def row_to_channel(row: dict) -> Optional[Channel]:
    freq = row.get("Frequency", "").strip()
    if not freq:
        return None
    rx = int(round(float(freq) * 1e6))
    duplex, offset = row.get("Duplex", "").strip(), int(round(float(row.get("Offset") or 0) * 1e6))
    tx_inhibit = duplex == "off"
    if duplex == "split":
        tx = offset
    elif duplex == "+":
        tx = rx + offset
    elif duplex == "-":
        tx = rx - offset
    else:
        tx = rx

    mode = row.get("Tone", "").strip()
    r = float(row.get("rToneFreq") or 88.5)
    c = float(row.get("cToneFreq") or 88.5)
    dcs = int(row.get("DtcsCode") or 23)
    rxdcs = int(row.get("RxDtcsCode") or dcs)
    pol = (row.get("DtcsPolarity") or "NN").ljust(2, "N")
    tx_tone = rx_tone = None
    if mode == "Tone":
        tx_tone = Tone.ctcss(r)
    elif mode == "TSQL":
        tx_tone = rx_tone = Tone.ctcss(c)
    elif mode == "DTCS":
        tx_tone, rx_tone = Tone.dcs(dcs, pol[0] == "R"), Tone.dcs(dcs, pol[1] == "R")
    elif mode == "Cross":
        txk, rxk = (row.get("CrossMode") or "Tone->Tone").split("->")
        tx_tone = Tone.ctcss(r) if txk == "Tone" else Tone.dcs(dcs, pol[0] == "R") if txk == "DTCS" else None
        rx_tone = Tone.ctcss(c) if rxk == "Tone" else Tone.dcs(rxdcs, pol[1] == "R") if rxk == "DTCS" else None

    power_txt = (row.get("Power") or "").upper().replace("W", "")
    try:
        watts = float(power_txt)
        power = "low" if watts <= 1.5 else "medium" if watts < 5 else "high"
    except ValueError:
        power = "high"
    extras = {}
    if row.get("Comment"):
        extras["comment"] = row["Comment"]
    return Channel(number=int(row["Location"]), rx_hz=rx, tx_hz=tx, name=row.get("Name", "").strip(),
                   rx_tone=rx_tone, tx_tone=tx_tone, power=power, narrow=(row.get("Mode", "FM").strip() == "NFM"),
                   skip=(row.get("Skip", "").strip() == "S"), tx_inhibit=tx_inhibit, extras=extras)


def dumps(channels: list[Optional[Channel]], power_watts: Optional[dict] = None) -> str:
    buf = io.StringIO()
    w = csv.DictWriter(buf, fieldnames=HEADER, lineterminator="\n")
    w.writeheader()
    for ch in channels:
        if ch is not None:
            w.writerow(channel_to_row(ch, power_watts))
    return buf.getvalue()


def loads(text: str) -> list[Channel]:
    reader = csv.DictReader(io.StringIO(text))
    out = []
    for row in reader:
        ch = row_to_channel(row)
        if ch is not None:
            out.append(ch)
    return out


def save(path: Path, channels: list[Optional[Channel]], power_watts: Optional[dict] = None) -> None:
    Path(path).write_text(dumps(channels, power_watts), encoding="utf-8", newline="")


def load(path: Path) -> list[Channel]:
    return loads(Path(path).read_text(encoding="utf-8-sig"))
