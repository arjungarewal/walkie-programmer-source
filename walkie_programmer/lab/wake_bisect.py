"""Find which bytes wake the radio's display: replay frames at one baud, watch the camera, bisect.

    python -m walkie_programmer.lab.wake_bisect --port COM6 --region 295,215,75,95 --baud 9600 \
        --frames "50bbff20120725,45,50bbff0125984d,45" [--passes 1]

Each frame (hex, comma-separated) is sent on its own after the display has gone dark; the camera says whether the
display lit within a few seconds. Frames that wake it are then split byte by byte (each byte alone) so the report
names the byte values that act. The radio under test treats some bytes as key presses, so this is run only with the
owner's consent, and the report lists every frame sent in order.
"""
from __future__ import annotations

import argparse
import sys
import time
from pathlib import Path

from .wake_test import Cam, DARK_S, LIT_PIXELS, _region, wait_dark

WATCH_S = 4.0


def send_and_watch(port: str, baud: int, frame: bytes, cam: Cam, log, serial_mod, label: str) -> bool:
    ser = serial_mod.Serial(port, baud, timeout=0.1)
    try:
        time.sleep(0.3)
        ser.reset_input_buffer()
        t0 = time.monotonic()
        ser.write(frame)
        ser.flush()
        woke = None
        peak = 0
        rx = b""
        while time.monotonic() - t0 < WATCH_S:
            n = cam.lit_pixels()
            peak = max(peak, n)
            if woke is None and n >= LIT_PIXELS:
                woke = time.monotonic() - t0
            rx += ser.read(64)
            time.sleep(0.05)
        log(f"  {label:<28} {frame.hex(' '):<40} -> {'WOKE after %.2f s' % woke if woke is not None else 'no wake'}"
            f" (peak {peak} px){'  rx ' + rx.hex(' ') if rx else ''}")
        return woke is not None
    finally:
        ser.close()


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--port", required=True)
    ap.add_argument("--region", required=True)
    ap.add_argument("--baud", type=int, default=9600)
    ap.add_argument("--frames", required=True, help="comma-separated hex frames, sent in this order")
    ap.add_argument("--camera", type=int, default=0)
    ap.add_argument("--no-bisect", action="store_true", help="only replay the frames, do not split the ones that wake")
    ap.add_argument("--sequence", type=float, default=None, metavar="GAP",
                    help="send ALL frames in one go, GAP seconds apart (each with its own open/close, as the probe does), "
                         "watching throughout; reports after which frame the display woke")
    ap.add_argument("--log-dir", default="logs")
    a = ap.parse_args(argv)
    import serial
    frames = [bytes.fromhex(f.strip()) for f in a.frames.split(",") if f.strip()]
    Path(a.log_dir).mkdir(exist_ok=True)
    out = Path(a.log_dir) / f"wake-bisect-{time.strftime('%Y%m%d-%H%M%S')}.txt"
    lines: list[str] = []

    def log(s: str):
        print(s, flush=True)
        lines.append(s)
        out.write_text("\n".join(lines) + "\n", encoding="utf-8")

    cam = Cam(a.camera, _region(a.region))
    try:
        log(f"Wake bisect on {a.port} at {a.baud} baud, camera {a.camera}, region {a.region}")
        time.sleep(4)
        if cam.lit_pixels() >= LIT_PIXELS:
            log("  display lit at start; waiting for dark")
            wait_dark(cam, log, 40)
        if a.sequence is not None:
            log(f"Sequence: {len(frames)} frames {a.sequence:.1f} s apart")
            t_start = time.monotonic()
            woke_after = None
            for i, f in enumerate(frames, 1):
                ser = serial.Serial(a.port, a.baud, timeout=0.1)
                try:
                    time.sleep(0.2)
                    ser.write(f)
                    ser.flush()
                    t_end = time.monotonic() + max(0.4, a.sequence)
                    while time.monotonic() < t_end:
                        if woke_after is None and cam.lit_pixels() >= LIT_PIXELS:
                            woke_after = (i, time.monotonic() - t_start)
                            log(f"  WOKE {woke_after[1]:.1f} s in, after frame {i} ({f.hex(' ')})")
                        time.sleep(0.05)
                finally:
                    ser.close()
                log(f"  sent frame {i}: {f.hex(' ')}")
            if woke_after is None:
                log("  no wake during the sequence")
            log(f"Report: {out}")
            return 0
        wakers: list[bytes] = []
        log("Step 1: each frame on its own")
        for i, f in enumerate(frames, 1):
            if send_and_watch(a.port, a.baud, f, cam, log, serial, f"frame {i}"):
                wakers.append(f)
                d = wait_dark(cam, log, DARK_S)
                log(f"           dark again after {d:.1f} s" if d >= 0 else "           (still lit; continuing)")
            else:
                time.sleep(0.8)
        if not wakers:
            log("No frame woke the display on its own.")
        elif not a.no_bisect:
            log("Step 2: single bytes of the frames that woke it")
            seen: set[int] = set()
            byte_wakers: list[int] = []
            for f in wakers:
                for b in f:
                    if b in seen:
                        continue
                    seen.add(b)
                    if send_and_watch(a.port, a.baud, bytes([b]), cam, log, serial, f"byte 0x{b:02x}"):
                        byte_wakers.append(b)
                        d = wait_dark(cam, log, DARK_S)
                        log(f"           dark again after {d:.1f} s" if d >= 0 else "           (still lit; continuing)")
                    else:
                        time.sleep(0.8)
            log("Bytes that wake the display on their own: " + (", ".join(f"0x{b:02x}" for b in byte_wakers) or "none")
                + ("" if byte_wakers else " (the wake needs a sequence, not a single byte)"))
        log(f"Report: {out}")
    finally:
        cam.close()
    return 0


if __name__ == "__main__":
    sys.exit(main())
