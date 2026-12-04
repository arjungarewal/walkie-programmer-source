"""Build a "PMR446 finder" image: channels 1-16 become the 16 PMR446 frequencies, no tone, narrow, low power, scan on.

    python -m walkie_programmer.lab.pmr_finder --image backups/mini-before.bin --model "CHIRP: Baofeng UV-5R Mini" \
        --out backups/mini-finder.bin

Used to find which PMR446 frequency a fixed-channel radio (Vertel Team Talky) transmits on: the listener radio scans
the 16 channels and stops on the one in use. Nothing is written to any radio here; the app's write does that.
"""
from __future__ import annotations

import argparse
import sys
from pathlib import Path

from ..cli import fmt_channels, get_driver, load_image
from ..core.channel import Channel

PMR446_HZ = [446_006_250 + n * 12_500 for n in range(16)]


def finder_channels(chans: list, first: int = 1) -> list:
    out = list(chans)
    for i, hz in enumerate(PMR446_HZ):
        n = first + i
        out[n - 1] = Channel(number=n, rx_hz=hz, tx_hz=hz, name=f"P{i + 1:02d}", rx_tone=None, tx_tone=None,
                             power="low", narrow=True, skip=False)
    return out


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--image", required=True)
    ap.add_argument("--model", required=True)
    ap.add_argument("--out", required=True)
    ap.add_argument("--first", type=int, default=1, help="first channel to use (16 channels from here)")
    a = ap.parse_args(argv)
    cls = get_driver(a.model)
    drv = cls(None)
    img = load_image(a.image, cls.MODEL)
    chans = finder_channels(drv.decode(img), a.first)
    out = drv.encode(chans, img)
    Path(a.out).write_bytes(out.data)
    print(f"wrote {a.out}")
    print(fmt_channels(drv, [c for c in chans if c and a.first <= c.number < a.first + 16]))
    return 0


if __name__ == "__main__":
    sys.exit(main())
