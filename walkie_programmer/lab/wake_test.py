"""Per-baud wake test: does the radio's display wake for bytes at one baud rate, or at any?

Sends a few bytes at each baud, watches a camera region for the display lighting up, waits for it to go dark again,
then moves to the next baud. Nothing is read from the radio except what it volunteers; every received byte is logged.

    python -m walkie_programmer.lab.wake_test --port COM6 --region 295,215,75,95 [--camera 0] [--passes 2]

The radio in question (Vertel Team Talky / Kydera KD-320) treats incoming bytes like key presses (its channel moved
once during a probe), so the pattern is short: three 0x55 bytes (alternating bits). Run only with the owner's consent.
"""
from __future__ import annotations

import argparse
import sys
import time
from pathlib import Path

BAUDS = [1200, 2400, 4800, 9600, 19200, 38400, 57600, 115200]
PATTERN = b"\x55\x55\x55"
WATCH_S = 4.0       # how long to wait for the display to light after the bytes
DARK_S = 20.0       # how long to wait for it to go dark again before the next baud
LIT_PIXELS = 10     # a lit LED matrix: at least this many region pixels whose BLUE channel exceeds LIT_LEVEL
LIT_LEVEL = 80      # the Team Talky's digits are blue: grey never passes 90 while blue reaches 170 (ev01 frames)


def _region(text: str) -> tuple[int, int, int, int]:
    x, y, w, h = (int(v) for v in text.split(","))
    return x, y, w, h


class Cam:
    def __init__(self, index: int, region: tuple[int, int, int, int]):
        import cv2
        self.cv2 = cv2
        self.cap = cv2.VideoCapture(index, cv2.CAP_DSHOW)
        if not self.cap.isOpened():
            raise SystemExit("camera not found")
        self.region = region

    def lit_pixels(self) -> int:
        """Grab the newest frame and count bright pixels in the region."""
        for _ in range(3):      # drain a little so the frame is fresh
            self.cap.grab()
        ok, frame = self.cap.retrieve()
        if not ok:
            return -1
        x, y, w, h = self.region
        blue = frame[y:y + h, x:x + w, 0]   # OpenCV frames are BGR
        return int((blue > LIT_LEVEL).sum())

    def close(self):
        self.cap.release()


def wait_dark(cam: Cam, log, limit: float) -> float:
    t0 = time.monotonic()
    while time.monotonic() - t0 < limit:
        if cam.lit_pixels() < LIT_PIXELS:
            # require three dark readings in a row
            if all(cam.lit_pixels() < LIT_PIXELS for _ in range(2)):
                return time.monotonic() - t0
        time.sleep(0.2)
    log("  (display still lit after %.0f s)" % limit)
    return -1.0


def one_baud(port: str, baud: int, cam: Cam, log, serial_mod) -> dict:
    ser = serial_mod.Serial(port, baud, timeout=0.1)
    try:
        time.sleep(0.3)
        ser.reset_input_buffer()
        before = cam.lit_pixels()
        t_send = time.monotonic()
        ser.write(PATTERN)
        ser.flush()
        woke_at = None
        peak = before
        received = b""
        while time.monotonic() - t_send < WATCH_S:
            n = cam.lit_pixels()
            peak = max(peak, n)
            if woke_at is None and n >= LIT_PIXELS:
                woke_at = time.monotonic() - t_send
            received += ser.read(64)
            time.sleep(0.05)
        rx = received.hex(" ") if received else "-"
        log(f"  {baud:>6} baud: before {before:>4} px, peak {peak:>4} px, "
            f"{'woke after %.2f s' % woke_at if woke_at is not None else 'no wake in %.0f s' % WATCH_S}, rx {rx}")
        return {"baud": baud, "before": before, "peak": peak, "woke": woke_at, "rx": rx}
    finally:
        ser.close()


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--port", required=True)
    ap.add_argument("--region", required=True, help="x,y,w,h of the display in the camera frame")
    ap.add_argument("--camera", type=int, default=0)
    ap.add_argument("--passes", type=int, default=2)
    ap.add_argument("--log-dir", default="logs")
    a = ap.parse_args(argv)
    import serial
    Path(a.log_dir).mkdir(exist_ok=True)
    out = Path(a.log_dir) / f"wake-test-{time.strftime('%Y%m%d-%H%M%S')}.txt"
    lines: list[str] = []

    def log(s: str):
        print(s, flush=True)
        lines.append(s)
        out.write_text("\n".join(lines) + "\n", encoding="utf-8")

    cam = Cam(a.camera, _region(a.region))
    try:
        log(f"Wake test on {a.port}, camera {a.camera}, region {a.region}, pattern {PATTERN.hex(' ')} per baud")
        log("Settling the camera for 5 s; the display should be dark now.")
        time.sleep(5)
        base = cam.lit_pixels()
        log(f"  baseline lit pixels: {base}  (lit means >= {LIT_PIXELS} pixels brighter than {LIT_LEVEL})")
        if base >= LIT_PIXELS:
            log("  the display is already lit; waiting for it to go dark")
            wait_dark(cam, log, 40)
        results = []
        for p in range(a.passes):
            order = BAUDS if p % 2 == 0 else list(reversed(BAUDS))
            log(f"Pass {p + 1}: {'ascending' if p % 2 == 0 else 'descending'}")
            for baud in order:
                r = one_baud(a.port, baud, cam, log, serial)
                r["pass"] = p + 1
                results.append(r)
                if r["woke"] is not None:
                    d = wait_dark(cam, log, DARK_S)
                    log(f"           dark again after {d:.1f} s" if d >= 0 else "           (continuing with the display lit)")
                else:
                    time.sleep(1.0)
        log("Summary (woke / tries per baud):")
        for baud in BAUDS:
            rs = [r for r in results if r["baud"] == baud]
            woke = [r["woke"] for r in rs if r["woke"] is not None]
            latency = (", wake latency " + ", ".join("%.2f" % w for w in woke) + " s") if woke else ""
            log(f"  {baud:>6}: {len(woke)} / {len(rs)}{latency}")
        log(f"Report: {out}")
    finally:
        cam.close()
    return 0


if __name__ == "__main__":
    sys.exit(main())
