"""Build a "sweep finder" image: many no-tone channels on a frequency grid, so a channel scan finds where an unknown
transmitter is, anywhere in the listener's band.

    python -m walkie_programmer.lab.sweep_finder --image backups/mini-finder.bin --model "CHIRP: Baofeng UV-5R Mini" \
        --out backups/mini-sweep.bin --ranges "433.050-434.800:12.5,409.700-410.100:12.5,440.000-452.000:25"

Each range is start-stop in MHz with a step in kHz; channels are filled from --first onward in the order given (put
the most likely ranges first), named with the frequency ("433.0750"), no tone, narrow, low power, scan on. Channels
before --first are marked skip so the scan covers only the sweep. Nothing is written to a radio here.
"""
from __future__ import annotations

import argparse
import sys
from pathlib import Path

from ..cli import fmt_channels, get_driver, load_image
from ..core.channel import Channel


def parse_ranges(text: str) -> list[int]:
    hz: list[int] = []
    for part in text.split(","):
        span, _, step = part.strip().partition(":")
        lo, _, hi = span.partition("-")
        lo_hz, hi_hz = round(float(lo) * 1e6), round(float(hi) * 1e6)
        step_hz = round(float(step or 12.5) * 1e3)
        f = lo_hz
        while f <= hi_hz:
            if f not in hz:
                hz.append(f)
            f += step_hz
    return hz


def sweep_channels(chans: list, freqs: list[int], first: int) -> tuple[list, int]:
    out = list(chans)
    for i in range(first - 1):
        if out[i] is not None:
            out[i].skip = True
    n = first
    for hz in freqs:
        if n > len(out):
            break
        out[n - 1] = Channel(number=n, rx_hz=hz, tx_hz=hz, name=f"{hz / 1e6:.4f}", rx_tone=None, tx_tone=None,
                             power="low", narrow=True, skip=False)
        n += 1
    for k in range(n - 1, len(out)):
        if out[k] is not None:
            out[k].skip = True
    return out, n - 1


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--image", required=True)
    ap.add_argument("--model", required=True)
    ap.add_argument("--out", required=True)
    ap.add_argument("--ranges", required=True, help='e.g. "433.050-434.800:12.5,440-452:25" (MHz, step kHz)')
    ap.add_argument("--first", type=int, default=17)
    a = ap.parse_args(argv)
    cls = get_driver(a.model)
    drv = cls(None)
    img = load_image(a.image, cls.MODEL)
    freqs = parse_ranges(a.ranges)
    chans, last = sweep_channels(drv.decode(img), freqs, a.first)
    if last - a.first + 1 < len(freqs):
        print(f"warning: {len(freqs)} frequencies asked, only {last - a.first + 1} fit", file=sys.stderr)
    out = drv.encode(chans, img)
    Path(a.out).write_bytes(out.data)
    print(f"wrote {a.out}: sweep channels {a.first}-{last} ({last - a.first + 1} frequencies)")
    shown = [c for c in chans if c and a.first <= c.number <= last]
    print(fmt_channels(drv, shown[:3] + shown[-2:]))
    return 0


if __name__ == "__main__":
    sys.exit(main())
