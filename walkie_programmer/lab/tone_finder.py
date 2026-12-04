"""Build a "tone finder" image: one channel per candidate tone on a fixed radio's frequency, so a channel scan with
tone squelch stops on the channel whose tone matches what the fixed radio sends.

    python -m walkie_programmer.lab.tone_finder --image backups/mini-finder.bin --model "CHIRP: Baofeng UV-5R Mini" \
        --out backups/mini-tones-1-2.bin --table walkie_programmer/data/vertel_team_talky.json --channels 1,2

For each listed channel of the fixed radio (its frequency and tone type come from the table: odd Team Talky channels
are CTCSS, even ones DCS), channels are added from --first onward: every CTCSS tone the listener supports (named like
"C01 67.0"), or every DCS code in normal polarity (named like "C02 D023N"), tone squelch on both ways, narrow, low
power, scan on. Channels 1-16 (the frequency finder set) are marked skip so the scan covers only the tone channels.
Nothing is written to a radio here.
"""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

from ..cli import fmt_channels, get_driver, load_image
from ..core.channel import Channel, Tone


def tone_channels(cls, chans: list, table: dict, numbers: list[int], first: int,
                  kinds: list[str] | None = None) -> tuple[list, int]:
    """kinds overrides the table's tone type: any of "ctcss", "dcs" (normal) and "dcsi" (inverted), in that order."""
    feats = cls.RCLASS(None).get_features()
    ctcss = list(feats.valid_tones)
    dcs = list(feats.valid_dtcs_codes)
    out = list(chans)
    for i in range(16):          # the frequency finder set stays but is left out of the scan
        if out[i] is not None:
            out[i].skip = True
    n = first
    for num in numbers:
        entry = table["channels"][str(num)]
        hz = int(entry["frequency_hz"])
        wanted = kinds or [entry.get("tone_type") or ("ctcss" if num % 2 else "dcs")]
        cands = []
        for kind in wanted:
            if kind == "ctcss":
                cands += [Tone("ctcss", float(t)) for t in ctcss]
            elif kind == "dcs":
                cands += [Tone("dcs", float(c), inverted=False) for c in dcs]
            elif kind == "dcsi":
                cands += [Tone("dcs", float(c), inverted=True) for c in dcs]
        for tone in cands:
            if tone.kind == "ctcss":
                label = f"{tone.value:.1f}"
            else:
                label = f"D{int(tone.value):03d}{'I' if tone.inverted else 'N'}"
            out[n - 1] = Channel(number=n, rx_hz=hz, tx_hz=hz, name=f"C{num:02d} {label}"[:12], rx_tone=tone,
                                 tx_tone=tone, power="low", narrow=True, skip=False)
            n += 1
    for k in range(n - 1, len(out)):   # everything after the tone channels is left out of the scan too
        if out[k] is not None:
            out[k].skip = True
    return out, n - 1


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--image", required=True)
    ap.add_argument("--model", required=True)
    ap.add_argument("--out", required=True)
    ap.add_argument("--table", required=True)
    ap.add_argument("--channels", required=True, help="fixed-radio channels, e.g. 1,2")
    ap.add_argument("--first", type=int, default=17)
    ap.add_argument("--kinds", help="override tone types, e.g. ctcss,dcs,dcsi (CTCSS, DCS normal, DCS inverted)")
    a = ap.parse_args(argv)
    cls = get_driver(a.model)
    drv = cls(None)
    img = load_image(a.image, cls.MODEL)
    table = json.loads(Path(a.table).read_text(encoding="utf-8"))
    numbers = [int(x) for x in a.channels.split(",") if x.strip()]
    kinds = [k.strip() for k in a.kinds.split(",")] if a.kinds else None
    chans, last = tone_channels(cls, drv.decode(img), table, numbers, a.first, kinds)
    out = drv.encode(chans, img)
    Path(a.out).write_bytes(out.data)
    print(f"wrote {a.out}: tone channels {a.first}-{last} ({last - a.first + 1} channels) for fixed channels {numbers}")
    shown = [c for c in chans if c and a.first <= c.number <= last]
    print(fmt_channels(drv, shown[:3] + shown[-2:]))
    return 0


if __name__ == "__main__":
    sys.exit(main())
