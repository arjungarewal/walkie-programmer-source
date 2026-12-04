"""Run the first N probe families through the real probe code path while the camera watches the display.

    python -m walkie_programmer.lab.wake_probe --port COM6 --region 295,215,75,95 --first 8 [--gap 2.4]

Prints, per family, whether the display lit during or right after it. Used to find what in the real probe woke the
radio's display when plain replays of the same bytes did not.
"""
from __future__ import annotations

import argparse
import sys
import threading
import time
from pathlib import Path

from . import probe
from .wake_test import Cam, LIT_PIXELS, _region


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--port", required=True)
    ap.add_argument("--region", required=True)
    ap.add_argument("--first", type=int, default=8)
    ap.add_argument("--skip", type=int, default=0, help="skip this many families first")
    ap.add_argument("--gap", type=float, default=2.4)
    ap.add_argument("--camera", type=int, default=0)
    ap.add_argument("--log-dir", default="logs")
    a = ap.parse_args(argv)
    fams = probe.families()[a.skip:a.skip + a.first]
    cam = Cam(a.camera, _region(a.region))
    marks: list[tuple[float, str]] = []
    lit: list[tuple[float, int]] = []
    done = threading.Event()

    def prog(cur, total, text):
        marks.append((time.monotonic(), text))
        print(f"  {time.monotonic() - t0:6.1f} s  {text}", flush=True)

    def run():
        try:
            probe.probe(a.port, fams=fams, progress=prog, include_chirp_detectors=False, log_dir=a.log_dir, gap=a.gap)
        finally:
            done.set()

    time.sleep(3)
    base = cam.lit_pixels()
    print(f"baseline lit pixels {base}; running {len(fams)} families: {[f.name for f in fams]}")
    t0 = time.monotonic()
    threading.Thread(target=run, daemon=True).start()
    first_wake = None
    while not done.is_set() or time.monotonic() - t0 < 3:
        n = cam.lit_pixels()
        t = time.monotonic()
        lit.append((t, n))
        if first_wake is None and n >= LIT_PIXELS:
            first_wake = t
            active = [m for m in marks if m[0] <= t]
            print(f"  >>> DISPLAY LIT at {t - t0:.1f} s during: {active[-1][1] if active else '(before the first family)'}", flush=True)
        time.sleep(0.1)
        if done.is_set() and time.monotonic() - t0 > 3 and first_wake is not None and t - first_wake > 2:
            break
    cam.close()
    if first_wake is None:
        print("no wake during these families")
    Path(a.log_dir).mkdir(exist_ok=True)
    return 0


if __name__ == "__main__":
    sys.exit(main())
