"""Watch: film the walkie's screen during a probe and report which handshake each screen change coincided with.

The user saw the display change during probes but cannot watch every run. With the cable on the PC and the walkie in
front of the camera, `run` films the screen while `probe.probe` runs in a thread, flags every frame whose change
scores jump well above the camera's own noise, attributes it to the family the probe was trying at that moment and
saves the frames around each change as PNGs next to a text report.

Attribution is the point, so the report is careful about blaming the wrong handshake:
- the camera's latency (exposure, USB, driver) is measured once with `calibrate` and subtracted from every stamp;
- a change whose corrected window starts within AMBIGUOUS seconds of a family's start (or straddles it) is listed as
  "ambiguous: X or previous Y" and left out of the per-family counts;
- a change that recurs at a near-constant offset in many families is flagged as the probe's cadence (the port
  opening or the control lines), and `port_only=True` runs the probe's open/close cadence without a single byte so
  that effect can be measured on its own;
- a control run (`no_probe=True`) gives the rate of spontaneous changes such as a backlight timeout.

Nothing here writes to the radio beyond what the probe itself sends (port-only mode writes an empty frame).
OpenCV (`pip install opencv-python`) is imported inside the functions that need it, so the rest of the app never does.
"""
from __future__ import annotations

import inspect
import statistics
import sys
import threading
import time
from collections import deque
from dataclasses import dataclass, field
from datetime import datetime
from pathlib import Path
from typing import Callable, Optional

from . import probe

N_MAD = 6.0          # thresholds: median + N_MAD robust sigmas of the warm-up's settled scores,
REL = 2.0            # and at least REL x the median (a frame average has a tiny MAD; the noise itself still wanders)
FLOORS = {"score": 3.0, "pixels": 0.005, "block": 12.0}  # mean grey levels; fraction of pixels; changed pixels in the busiest cell
WARMUP = 8.0         # seconds of warm-up by default ...
STATS_SPAN = 6.0     # ... of which the last this many give the noise statistics (the first ones are exposure settling)
STRONG = 2.0         # one detector alone makes an event only at this many times its threshold; otherwise two must agree
CONTROL_PCT = 99.5   # --thresholds-from: this percentile of each column of a control run's scores.csv ...
CONTROL_MIN_ROWS = 300  # ... which needs at least this many quiet scored frames (an untouched run of 90 s)
CONTROL_GUARD = 1.0  # seconds around a control run's own events dropped before taking the percentile
FIRST_BYTE_GUARD = 0.1   # seconds: a window starting this soon after a family's first byte may still be the port opening
DETECTOR = "CHIRP detector"   # progress text of the probe's CHIRP-detector steps (no pause, no on_send between them)
GAP = 1.5            # seconds the watcher asks the probe to pause between families (when probe.probe takes `gap`)
PIXEL_DIFF = 25      # grey levels a pixel must change by (after a 3x3 blur) to count as changed
CELL = 20            # pixels: the region is split into cells about this size; a small icon shows as one busy cell
LAG = 0.3            # seconds: frames are also compared with the frame this much earlier, so slow fades show
DEBOUNCE = 0.3       # seconds: frames over a threshold this close to the previous one join the same event
AMBIGUOUS = 0.4      # seconds after a family starts in which a change may still be the previous family's
SETTLED = 0.5        # seconds after an event ends for its "settled" frame
TAIL = 1.0           # seconds still filmed after the probe returns (plus the latency)
PERIODIC_MIN = 5     # families with an event before the cadence check applies
PERIODIC_FRACTION = 0.5
PERIODIC_IQR = 0.15  # seconds: offsets this tightly bunched across families look like the probe's cadence
PORT_ONLY_COUNT = 20
AFTER = "(after the probe finished)"

Region = tuple[int, int, int, int]   # x, y, w, h in pixels of the camera frame

INSTRUCTIONS = [
    "Before a run: set the radio's backlight to always on, or press a key just before starting, so a backlight",
    "timeout is not taken for a reaction. Keep the walkie and the camera still. Run --calibrate once for the latency.",
    "Then two control runs: an UNTOUCHED one (--no-probe --seconds 90, nobody touches anything) whose scores.csv goes",
    "to --thresholds-from of the real run; and, separately, a POWER-CYCLE one (--no-probe, switch the radio off and on",
    "once) to see what a real display change scores. --port-only shows what the cable alone does.",
    "A reaction's offset includes the LCD's own response time (50 to 200 ms) on top of the radio's.",
]
NO_REGION = "WARNING: no region: small display changes will be missed; run with --pick-region"


def _clock() -> float:
    return time.monotonic()


def _sleep(seconds: float) -> None:
    time.sleep(seconds)


class CameraError(Exception):
    """The camera did not open, gave no frame or does not fit the region; the message is a plain sentence."""


def _cv2():
    try:
        import cv2
    except ImportError as e:
        raise CameraError("OpenCV is not installed; run: python -m pip install opencv-python") from e
    return cv2


class Camera:
    """A cv2.VideoCapture: grab() every frame at the camera's own rate, retrieve() only the frames that are scored.

    The driver buffer is set to one frame so no queue of stale frames builds up behind the stamps.
    """

    def __init__(self, index: int, fixed_exposure: Optional[float] = None, lock_exposure: bool = False):
        cv2 = _cv2()
        backend = cv2.CAP_DSHOW if sys.platform == "win32" else cv2.CAP_ANY  # MSMF takes seconds to open on Windows
        self.cap = cv2.VideoCapture(index, backend)
        if not self.cap.isOpened():
            self.cap.release()
            raise CameraError(f"No camera at index {index} (is it in use by another app, or blocked in the privacy settings?).")
        try:
            self.backend = self.cap.getBackendName()
        except Exception:  # noqa: BLE001 - only a label
            self.backend = "DSHOW" if backend == cv2.CAP_DSHOW else "default"
        native = self.cap.get(cv2.CAP_PROP_FPS) or 30.0
        self._period, self._next = 1.0 / (native if 1 <= native <= 240 else 30.0), 0.0
        buf = self.cap.set(cv2.CAP_PROP_BUFFERSIZE, 1)
        self.buffer = "1 frame" if buf else "driver default (CAP_PROP_BUFFERSIZE not supported)"
        self.exposure = "auto"
        if fixed_exposure is not None or lock_exposure:
            value = fixed_exposure if fixed_exposure is not None else self.cap.get(cv2.CAP_PROP_EXPOSURE)
            auto_off = self.cap.set(cv2.CAP_PROP_AUTO_EXPOSURE, 0.25)   # 0.25 = manual on DirectShow
            set_ok = self.cap.set(cv2.CAP_PROP_EXPOSURE, value)
            self.exposure = (f"fixed at {value:g} (auto exposure off: {'ok' if auto_off else 'refused'}, "
                             f"exposure set: {'ok' if set_ok else 'refused'}, reads back {self.cap.get(cv2.CAP_PROP_EXPOSURE):g})")
        frame = self.read()
        if frame is None:
            self.cap.release()
            raise CameraError(f"Camera {index} opened but gave no picture.")
        self.name = f"camera {index} ({frame.shape[1]}x{frame.shape[0]})"

    def grab(self) -> bool:
        """One frame at the camera's own rate: DirectShow's grab() returns at once with the same frame, so pace it."""
        now = time.monotonic()
        if now < self._next:
            time.sleep(self._next - now)
        self._next = max(self._next + self._period, time.monotonic())
        return bool(self.cap.grab())

    def retrieve(self):
        ok, frame = self.cap.retrieve()
        return frame if ok else None

    def read(self):
        return self.retrieve() if self.grab() else None

    def release(self) -> None:
        self.cap.release()


def open_camera(index: int, fixed_exposure: Optional[float] = None, lock_exposure: bool = False) -> Camera:
    return Camera(index, fixed_exposure, lock_exposure)


def parse_region(text: str) -> Region:
    """"x,y,w,h" -> (x, y, w, h); ValueError unless four integers with x, y >= 0 and w, h > 0."""
    parts = [p.strip() for p in text.split(",")]
    if len(parts) != 4:
        raise ValueError(f"region {text!r} is not x,y,w,h")
    x, y, w, h = (int(p) for p in parts)
    if x < 0 or y < 0 or w <= 0 or h <= 0:
        raise ValueError(f"region {text!r} needs x, y >= 0 and w, h > 0")
    return x, y, w, h


def _first_frame(cam, warmup: float):
    end = _clock() + warmup
    frame = cam.read()
    while _clock() < end:   # let exposure settle so the frame shown is the one the watch will see
        got = cam.read()
        frame = got if got is not None else frame
    return frame


def pick_region(camera: int = 0, warmup: float = 1.0) -> Optional[Region]:
    """Show one frame and let the user draw a box around the walkie's screen; None when the box is empty (Esc)."""
    cv2 = _cv2()
    cam = open_camera(camera)
    try:
        frame = _first_frame(cam, warmup)
        if frame is None:
            raise CameraError(f"Camera {camera} gave no picture.")
        title = "Draw a box around the walkie's screen, then press Enter (Esc cancels)"
        x, y, w, h = (int(v) for v in cv2.selectROI(title, frame, showCrosshair=True, fromCenter=False))
        cv2.destroyAllWindows()
    finally:
        cam.release()
    return (x, y, w, h) if w > 0 and h > 0 else None


# ---------------------------------------------------------------- scoring

def _grey(frame, region: Optional[Region]):
    """uint8 grey of the region (the whole frame without one); CameraError when the region does not fit the frame."""
    import numpy as np
    cv2 = _cv2()
    if frame.ndim == 3:
        frame = cv2.cvtColor(frame, cv2.COLOR_BGR2GRAY)
    if region:
        x, y, w, h = region
        fh, fw = frame.shape[:2]
        if x + w > fw or y + h > fh:
            raise CameraError(f"The region x={x} y={y} w={w} h={h} does not fit inside the {fw}x{fh} camera frame.")
        frame = frame[y:y + h, x:x + w]
    return np.ascontiguousarray(frame, dtype=np.uint8)


def _blur(grey):
    return _cv2().blur(grey, (3, 3))


def _metrics(a, b, a_blur, b_blur) -> dict:
    """score: mean |grey difference|; pixels: fraction of blurred pixels changed by > PIXEL_DIFF; block: how many
    of them are in the busiest cell of a grid of cells about CELL pixels square (a small icon shows here first)."""
    import numpy as np
    score = float(np.mean(np.abs(a.astype(np.int16) - b.astype(np.int16))))
    mask = (np.abs(a_blur.astype(np.int16) - b_blur.astype(np.int16)) > PIXEL_DIFF).astype(np.int32)
    h, w = mask.shape
    rows = np.linspace(0, h, max(1, round(h / CELL)) + 1).astype(int)[:-1]
    cols = np.linspace(0, w, max(1, round(w / CELL)) + 1).astype(int)[:-1]
    cells = np.add.reduceat(np.add.reduceat(mask, rows, axis=0), cols, axis=1)
    return {"score": score, "pixels": float(mask.mean()), "block": float(cells.max())}


def _threshold(samples: list[float], floor: float) -> float:
    if not samples:
        return floor
    med = statistics.median(samples)
    mad = statistics.median(abs(s - med) for s in samples) * 1.4826
    return max(floor, med + N_MAD * mad, REL * med)


def _ratios(m: dict, thr: dict) -> dict:
    return {k: m[k] / thr[k] if thr[k] > 0 else 0.0 for k in ("score", "pixels", "block")}


def _decide(ratios: dict) -> bool:
    """An event: at least two detectors over their thresholds, or one at STRONG times its threshold."""
    over = [r for r in ratios.values() if r > 1.0]
    return len(over) >= 2 or any(r >= STRONG for r in over)


def read_control_csv(path) -> tuple[dict, int, int, int]:
    """(thresholds, rows kept, rows dropped, events) from an untouched control run's scores.csv.

    Rows flagged as events (over=1) and CONTROL_GUARD s around them are dropped, so a control run in which something
    did happen does not raise the thresholds to that change; the CONTROL_PCT percentile of each remaining column
    (at least the floors) is the threshold. ValueError, in a plain sentence, for a file that is not a watch
    scores.csv, has garbled rows or has fewer than CONTROL_MIN_ROWS quiet rows.
    """
    names = {"score": "score", "pixel_fraction": "pixels", "block_px": "block"}
    lines = Path(path).read_text(encoding="utf-8").splitlines()
    head = lines[0].split(",") if lines else []
    if not all(n in head for n in [*names, "t", "over"]):
        raise ValueError(f"{path} is not a watch scores.csv (expected the columns t, {', '.join(names)}, over)")
    idx = {key: head.index(n) for n, key in names.items()}
    ti, oi = head.index("t"), head.index("over")
    rows = []
    for n, line in enumerate(lines[1:], 2):
        parts = line.split(",")
        try:
            rows.append((float(parts[ti]), parts[oi].strip() == "1", {k: float(parts[i]) for k, i in idx.items()}))
        except (IndexError, ValueError) as e:
            raise ValueError(f"{path} line {n} is not a scores row: {line!r}") from e
    events = [t for t, over, _ in rows if over]
    kept = [r for t, _, r in rows if not any(abs(t - e) <= CONTROL_GUARD for e in events)]
    if len(kept) < CONTROL_MIN_ROWS:
        raise ValueError(f"{path} has {len(kept)} quiet scored frames; --thresholds-from needs at least {CONTROL_MIN_ROWS} "
                         "(an untouched --no-probe run of 90 s)")
    out = {}
    for k in ("score", "pixels", "block"):
        v = sorted(r[k] for r in kept)
        out[k] = max(FLOORS[k], v[min(len(v) - 1, int(round(CONTROL_PCT / 100 * (len(v) - 1))))])
    return out, len(kept), len(rows) - len(kept), len(events)


def thresholds_from_csv(path) -> dict:
    """The thresholds of read_control_csv alone."""
    return read_control_csv(path)[0]


# ---------------------------------------------------------------- records

@dataclass
class Mark:
    """One progress call from the probe: the family it started trying at `at` (raw monotonic)."""
    at: float
    cur: int
    total: int
    text: str
    first_byte: Optional[float] = None   # when the probe's on_send said the family's first frame was going out

    @property
    def is_plan(self) -> bool:
        """A family of the probe's plan (paused after when the probe takes a gap), not a CHIRP detector or the end."""
        return self.text != AFTER and not self.text.startswith(DETECTOR)


@dataclass
class Event:
    n: int
    prev_t: float         # raw stamp of the last frame before the change
    first_t: float        # raw stamp of the first frame over a threshold
    end_t: float          # raw stamp of the last frame over a threshold within the debounce
    score: float          # highest mean grey change in the event
    pixels: float         # highest fraction of changed pixels
    block: float          # most changed pixels in one cell
    fired: list[str]      # which scores crossed their threshold ("score", "pixels", "block", "fade")
    before_brightness: float
    after_brightness: float
    window: tuple[float, float] = (0.0, 0.0)   # latency-corrected [prev_t, first_t]: when the screen changed
    family: Optional[str] = None   # family active at the window's end; AFTER after the probe; None before it / no probe
    offset: float = 0.0            # window end minus that family's start
    ambiguous: str = ""            # "X or previous Y" when the window is too close to a family's start
    in_gap: float = -1.0           # >= 0: the change came this long after the family ended, in the pause before the next
    pre_send: bool = False         # the change came after the family started but before its first byte went out
    settled_saved: bool = False
    persists: Optional[bool] = None   # the settled frame still differs from the before frame (flicker reverts)

    @property
    def png(self) -> str:
        return f"ev{self.n:02d}"

    @property
    def files(self) -> str:
        return f"{self.png}_before.png / {self.png}_after.png / {self.png}_settled.png / {self.png}_diff.png"

    @property
    def brightness(self) -> str:
        d = self.after_brightness - self.before_brightness
        return f"brightness {'up' if d >= 0 else 'down'} {abs(d):.0f} ({self.before_brightness:.0f} -> {self.after_brightness:.0f})"


@dataclass
class Watch:
    camera: str
    fps: float
    region: Optional[Region]
    mode: str                     # "probe", "no-probe" or "port-only"
    port: Optional[str] = None
    latency: float = 0.0
    backend: str = ""
    buffer: str = ""
    exposure: str = "auto"
    started: str = ""             # wall clock
    t_start: float = 0.0          # start of the warm-up
    t0: float = 0.0               # end of the warm-up: the probe (or the control run) starts here
    t_end: float = 0.0
    grabs: int = 0
    frames: int = 0               # frames retrieved and scored
    dropped: int = 0
    warmup_frames: int = 0
    warmup_done: bool = False
    baseline: dict = field(default_factory=dict)    # median warm-up value of each score
    thresholds: dict = field(default_factory=dict)
    thresholds_source: str = ""
    stats_span: float = 0.0
    gap: float = 0.0              # pause between families the probe was asked for (0: the probe has no `gap`)
    on_send: bool = False         # the probe reported each family's first byte
    camera_error: str = ""
    marks: list[Mark] = field(default_factory=list)
    events: list[Event] = field(default_factory=list)
    probe_finished: Optional[float] = None
    probe_text: str = ""
    probe_error: str = ""
    probe_still_running: str = ""
    serial_log: str = ""
    stopped: bool = False
    folder: Optional[Path] = None
    report_path: Optional[Path] = None

    # -- attribution

    def boundaries(self) -> list[Mark]:
        out = list(self.marks)
        if self.probe_finished is not None and self.mode != "no-probe":
            out.append(Mark(self.probe_finished, 0, 0, AFTER))
        return out

    def attribute(self, ev: Event) -> None:
        """Family, offset and flags of an event from its latency-corrected window [a, b].

        - before the first mark: "before the probe started";
        - with a pause between plan families (probe gap): a change in the pause after a family is that family's, only a
          window straddling a family's start is ambiguous; CHIRP-detector steps (no pause between them) and the probe's
          end after them keep the AMBIGUOUS rule;
        - without a pause: a window starting within AMBIGUOUS s of a family's start (or straddling it) is ambiguous;
        - a change that ends before the family's first byte (known from on_send) is the port opening or the control
          lines, not the handshake: flagged pre_send; one whose window starts before the first byte + FIRST_BYTE_GUARD
          (straddling it, or just after it) is ambiguous between the two. Offsets are from the first byte when known.
        """
        a, b = ev.prev_t - self.latency, ev.first_t - self.latency
        ev.window = (a, b)
        ev.family, ev.offset, ev.ambiguous, ev.in_gap, ev.pre_send = None, 0.0, "", -1.0, False
        if self.mode == "no-probe":
            return
        bounds = self.boundaries()
        idx = None
        for i, m in enumerate(bounds):
            if m.at <= b + 1e-9:
                idx = i
        if idx is None:
            return   # before the probe started
        m = bounds[idx]
        prev = bounds[idx - 1] if idx > 0 else None
        anchor = m.first_byte if m.first_byte is not None else m.at
        ev.family, ev.offset = m.text, b - anchor
        # a pause precedes this boundary when the one before it is a plan family (the probe sleeps `gap` after each)
        paused = self.gap > 0 and not m.text.startswith(DETECTOR) and (prev is None or prev.is_plan)
        if paused and m.is_plan and idx + 1 < len(bounds) and b >= bounds[idx + 1].at - self.gap - 1e-9:
            ev.in_gap = b - (bounds[idx + 1].at - self.gap)
        prev_text = prev.text if prev else "before the probe started"
        if a < m.at - 1e-9:
            ev.ambiguous = f"\"{m.text}\" or previous \"{prev_text}\" (window straddles the start)"
        elif not paused and a - m.at < AMBIGUOUS - 1e-9:
            ev.ambiguous = f"\"{m.text}\" or previous \"{prev_text}\" (window within {AMBIGUOUS:g} s of the start)"
        elif m.first_byte is not None and b < m.first_byte - 1e-9:
            ev.pre_send = True
        elif m.first_byte is not None and a < m.first_byte + FIRST_BYTE_GUARD - 1e-9:
            ev.ambiguous = (f"\"{m.text}\": port open or first byte (window straddles or is within {FIRST_BYTE_GUARD:g} s of "
                            "its first byte)")

    def rel(self, t: float) -> str:
        return f"+{t - self.t0:.1f} s"

    def durations(self) -> list[float]:
        """How long each family ran: to the next family's start (or the probe's end), minus the pause after a plan family."""
        ends = [m.at for m in self.marks[1:]] + [self.probe_finished if self.probe_finished is not None else self.t_end]
        return [max(0.0, e - m.at - (self.gap if m.is_plan else 0.0)) for m, e in zip(self.marks, ends)]

    def event_line(self, ev: Event) -> str:
        when = self.rel(ev.window[1])
        if ev.ambiguous:
            where = f"ambiguous: {ev.ambiguous}"
        elif self.mode == "no-probe":
            where = ""
        elif ev.family is None:
            where = "before the probe started"
        elif ev.family == AFTER:
            where = f"after the probe finished (+{ev.offset:.1f} s)"
        elif ev.pre_send:
            where = f"in \"{ev.family}\" before its first byte (port open or control lines; {-ev.offset:.1f} s before it)"
        elif ev.in_gap >= 0:
            where = f"in the pause after \"{ev.family}\" (+{ev.in_gap:.1f} s after it ended)"
        else:
            where = f"during \"{ev.family}\" (+{ev.offset:.1f} s into it)"
        where = f"  {where}" if where else ""
        persists = {True: "persists", False: "reverted", None: "persists ?"}[ev.persists]
        return (f"{when:<9}{where}  score {ev.score:.1f}  pixels {ev.pixels:.1%} (block {ev.block:.0f} px)  {ev.brightness}"
                f"  {persists}  [{', '.join(ev.fired)}]  frames {ev.files}")

    def in_family(self, ev: Event) -> bool:
        return ev.family is not None and ev.family != AFTER

    def summary(self) -> list[str]:
        """(count, mean score, family) for every family with an unambiguous event, most events first."""
        by: dict[str, list[float]] = {}
        for ev in self.events:
            if self.in_family(ev) and not ev.ambiguous and not ev.pre_send:
                by.setdefault(ev.family, []).append(ev.score)
        rows = sorted(by.items(), key=lambda kv: (-len(kv[1]), kv[0]))
        return [f"  {len(s):>3}  mean score {statistics.mean(s):6.1f}  {fam}" for fam, s in rows]

    def cadence(self) -> tuple[list[str], bool]:
        """Lines on how many families had a change and how bunched the offsets are; True when it looks periodic."""
        if self.mode == "no-probe" or not self.marks:
            return [], False
        first: dict[int, float] = {}
        for ev in self.events:
            if not self.in_family(ev):
                continue
            idx = max(i for i, m in enumerate(self.marks) if m.at <= ev.window[1] + 1e-9)
            first.setdefault(idx, ev.offset)
        n, total = len(first), len(self.marks)
        lines = [f"Families with any change (ambiguous ones included): {n} of {total} ({n / total:.0%})"]
        periodic = False
        if n:
            offs = sorted(first.values())
            q1, q3 = (statistics.quantiles(offs, n=4)[0], statistics.quantiles(offs, n=4)[2]) if n >= 2 else (offs[0], offs[0])
            lines.append(f"Offsets into the family: median {statistics.median(offs):.2f} s, interquartile range {q3 - q1:.2f} s, "
                         f"from {offs[0]:.2f} to {offs[-1]:.2f} s")
            periodic = n >= PERIODIC_MIN and n / total >= PERIODIC_FRACTION and q3 - q1 <= PERIODIC_IQR
            if periodic:
                lines.append("WARNING: periodic with the probe's cadence: likely the port opening or the control lines, "
                             "not a specific handshake (compare with a --port-only run).")
        return lines, periodic

    def rate(self) -> float:
        span = max(self.t_end - self.t0, 1e-9)
        return len(self.events) / span * 60

    def report(self) -> str:
        span = self.t_end - self.t0
        achieved = (self.frames - self.warmup_frames) / span if span > 0 else 0.0
        delivered = self.grabs / (self.t_end - self.t_start) if self.t_end > self.t_start else 0.0
        mode = {"probe": f"probe on {self.port}", "no-probe": "control run, no probe",
                "port-only": f"port-only control on {self.port}: the port opens and closes at the probe's cadence, no bytes sent"}
        lines = [f"Camera watch started {self.started}; mode: {mode[self.mode]}"]
        lines += INSTRUCTIONS
        lines += [
            f"Camera: {self.camera}, backend {self.backend or '?'}, buffer {self.buffer or '?'}, exposure {self.exposure}",
            "Region: " + ("x={} y={} w={} h={}".format(*self.region) if self.region else "whole frame. " + NO_REGION),
            f"Frames: {self.frames} scored of {self.grabs} grabbed ({self.warmup_frames} scored in the warm-up); "
            f"{achieved:.1f} fps scored (asked {self.fps:g}), camera delivered {delivered:.1f} fps"
            + (f"; {self.dropped} grabs failed" if self.dropped else ""),
        ]
        if self.latency:
            lines.append(f"Latency: {self.latency:.3f} s subtracted from every frame stamp (from watch --calibrate)")
        else:
            lines.append("WARNING: no latency applied (0 s); frames are stamped 0.1 to 0.3 s late. Run watch --calibrate and "
                         "pass --latency.")
        if self.thresholds:
            how = (f"from {self.thresholds_source} (p{CONTROL_PCT:g} of a control run, at least the floors)" if self.thresholds_source
                   else f"from the warm-up's last {self.stats_span:g} s: max of median + {N_MAD:g} MAD, {REL:g} x median, floors")
            lines.append("Thresholds (warm-up median -> threshold): " + "; ".join(
                f"{k} {self.baseline.get(k, 0):.3g} -> {self.thresholds[k]:.3g}" for k in ("score", "pixels", "block")) + f" ({how})")
            lines.append(f"Event rule: two detectors over their thresholds, or one at {STRONG:g} x; a fade (against the frame "
                         f"{LAG:g} s earlier) only at {STRONG:g} x. 'persists' = the settled frame still differs from the before frame.")
        if self.camera_error:
            lines.append(f"Camera error: {self.camera_error}")
        if self.mode != "no-probe":
            if self.gap:
                lines.append(f"Pause between families: {self.gap:g} s; a change in a pause is credited to the family before it, "
                             "only a window straddling a family's start is ambiguous (CHIRP-detector steps have no pause: "
                             f"{AMBIGUOUS:g} s rule)")
            else:
                lines.append(f"probe.probe takes no pause between families (0.15 s); a change within {AMBIGUOUS:g} s of a family's "
                             "start is ambiguous")
            lines.append("Offsets are measured from each family's first byte (the probe's on_send); a change within "
                         f"{FIRST_BYTE_GUARD:g} s of it is ambiguous (port open or first byte). Early families (no settle) send "
                         "right after the port opens, so only a --port-only run can separate the two there" if self.on_send else
                         "Offsets are measured from each family's start (before its port opens): the probe has no on_send")
        lines.append(f"Serial log: {self.serial_log or 'none'}")
        if self.mode == "no-probe":
            pass
        elif self.probe_error:
            lines.append(f"Probe failed: {self.probe_error}")
        else:
            lines.append(f"Probe: {len(self.marks)} steps tried")
        if self.stopped:
            lines.append("Stopped by the user before the end" + ("" if self.warmup_done else ", during the warm-up") + ".")
        if self.probe_still_running:
            lines.append(self.probe_still_running)
        kind = "control-run rate of spontaneous changes" if self.mode == "no-probe" else \
            "compare with a --no-probe control run's rate"
        lines.append(f"Event rate: {len(self.events)} in {span:.1f} s = {self.rate():.1f} per minute ({kind})")

        clear = [ev for ev in self.events if not ev.ambiguous and not ev.pre_send]
        amb = [ev for ev in self.events if ev.ambiguous]
        pre = [ev for ev in self.events if ev.pre_send]
        lines.append("")
        if clear:
            lines.append(f"Screen changes ({len(clear)}), latency-corrected seconds after the warm-up:")
            lines += [self.event_line(ev) for ev in clear]
        elif not amb and not pre:
            lines.append("No screen changes above the thresholds.")
        if pre:
            lines += ([""] if clear else []) + [f"Before a family's first byte ({len(pre)}): the port opening or the control "
                                                "lines, not counted for any family:"]
            lines += [self.event_line(ev) for ev in pre]
        if amb:
            lines += ([""] if clear or pre else []) + [f"Ambiguous screen changes ({len(amb)}), not counted for any family:"]
            lines += [self.event_line(ev) for ev in amb]
        rows = self.summary()
        if rows:
            lines += ["", "Families with screen changes (unambiguous only; count, mean score):"] + rows
        cad, _ = self.cadence()
        if cad:
            lines += [""] + cad
        if self.marks:
            lines += ["", "Timeline (start, step, family, duration, changes):"]
            for m, d in zip(self.marks, self.durations()):
                n = sum(1 for ev in self.events if ev.family == m.text and m.at <= ev.window[1] + 1e-9 < m.at + d + 1e-9)
                lines.append(f"  {self.rel(m.at):<9} {m.cur:>3}/{m.total:<3} {m.text:<44} {d:5.2f} s" + (f"  {n} change(s)" if n else ""))
            if self.probe_finished is not None:
                lines.append(f"  {self.rel(self.probe_finished):<9} probe finished")
        if self.probe_text:
            lines += ["", "Probe result:", self.probe_text]
        return "\n".join(lines)


# ---------------------------------------------------------------- detection

class _Detector:
    """Streaming event detection: one scored frame at a time; the frames of an open event kept until it closes.

    Three detectors compare a frame with the previous one (score, pixels, block); when none of them is over its
    threshold a fourth (fade) compares it with the frame LAG s earlier, provided no step in between explains the
    difference. A frame starts or extends an event when two detectors are over their thresholds or one is at STRONG
    times its threshold (so a fade alone needs STRONG times).
    """

    def __init__(self, w: Watch, folder: Path, out: Callable[[str], None], csv=None):
        self.w, self.folder, self.out, self.csv = w, folder, out, csv
        self.prev = None                  # (t, raw, grey, blur)
        self.recent: deque = deque()      # (t, raw, grey, blur, over) for the last LAG + a little
        self.open: Optional[dict] = None
        self.waiting: list[tuple] = []    # (event, due, before grey, before blur): events still owed a settled frame
        self.last = None                  # (raw, grey, blur) of the last frame

    def feed(self, t: float, raw, grey) -> None:
        blur = _blur(grey)
        if self.open and t - self.open["last"] > DEBOUNCE + 1e-9:
            self.close()
        thr = self.w.thresholds
        fired: list[str] = []
        m = {"score": 0.0, "pixels": 0.0, "block": 0.0}
        before = self.prev
        if self.prev is not None:
            m = _metrics(grey, self.prev[2], blur, self.prev[3])
            ratios = _ratios(m, thr)
            if all(r <= 1.0 for r in ratios.values()):
                old = [r for r in self.recent if r[0] <= t - LAG + 1e-6]
                if old:
                    ref = old[-1]
                    if not any(r[4] for r in self.recent if r[0] > ref[0]):
                        lag = _metrics(grey, ref[2], blur, ref[3])
                        fade = max(_ratios(lag, thr).values())
                        if fade >= STRONG:
                            ratios["fade"] = fade
                            m = {k: max(m[k], lag[k]) for k in m}
                            before = ref[:4]   # a fade's window starts at the frame it is compared with
            if _decide(ratios):
                fired = [k for k, r in ratios.items() if r > 1.0]
        bright = float(grey.mean())
        if self.csv:
            self.csv.write(f"{t - self.w.latency - self.w.t0:.3f},{m['score']:.3f},{m['pixels']:.5f},{m['block']:.0f},"
                           f"{bright:.2f},{1 if fired else 0}\n")
        if fired:
            if self.open is None:
                self.open = {"prev_t": before[0], "first": t, "last": t, "fired": list(fired), "before": before[1],
                             "before_grey": before[2], "before_blur": before[3], "before_b": float(before[2].mean()),
                             "after": raw, "after_b": bright, **m}
            else:
                o = self.open
                o["last"] = t
                o["fired"] += [f for f in fired if f not in o["fired"]]
                if m["score"] > o["score"]:
                    o.update(after=raw, after_b=bright)
                for k in ("score", "pixels", "block"):
                    o[k] = max(o[k], m[k])
        for item in list(self.waiting):
            if t >= item[1] - 1e-9:
                self._settle(item, raw, grey, blur)
        self.prev = (t, raw, grey, blur)
        self.last = (raw, grey, blur)
        self.recent.append((t, raw, grey, blur, bool(fired)))
        while self.recent and self.recent[0][0] < t - LAG - 0.25:
            self.recent.popleft()

    def _settle(self, item, raw, grey, blur) -> None:
        ev, _, bgrey, bblur = item
        _save(self.folder / f"{ev.png}_settled.png", raw)
        ev.settled_saved = True
        ev.persists = _decide(_ratios(_metrics(grey, bgrey, blur, bblur), self.w.thresholds))
        self.waiting.remove(item)

    def close(self) -> None:
        o, self.open = self.open, None
        if o is None:
            return
        n = len(self.w.events) + 1
        ev = Event(n, o["prev_t"], o["first"], o["last"], o["score"], o["pixels"], o["block"], o["fired"],
                   o["before_b"], o["after_b"])
        _save(self.folder / f"{ev.png}_before.png", o["before"])
        _save(self.folder / f"{ev.png}_after.png", o["after"])
        _save(self.folder / f"{ev.png}_diff.png", _diff_image(o["before"], o["after"], self.w.region))
        self.w.attribute(ev)
        self.w.events.append(ev)
        self.waiting.append((ev, ev.end_t + SETTLED, o["before_grey"], o["before_blur"]))
        self.out(f"screen change {self.w.event_line(ev)}")

    def finish(self) -> None:
        self.close()
        for item in list(self.waiting):   # the run ended first: the last frame is the settled one
            if self.last is not None:
                self._settle(item, *self.last)
        self.waiting = []


def _save(path: Path, frame) -> None:
    _cv2().imwrite(str(path), frame)


def _diff_image(before, after, region: Optional[Region]):
    """|after - before| on the full frame, amplified 4x, with the region's box drawn in green."""
    cv2 = _cv2()
    diff = cv2.convertScaleAbs(cv2.absdiff(before, after), alpha=4.0)
    if diff.ndim == 2:
        diff = cv2.cvtColor(diff, cv2.COLOR_GRAY2BGR)
    if region:
        x, y, w, h = region
        cv2.rectangle(diff, (x, y), (x + w - 1, y + h - 1), (0, 255, 0), 1)
    return diff


def port_only_families(count: int = PORT_ONLY_COUNT) -> list:
    """Silent families: open the port, wait the usual settle, send an empty frame, wait 0.4 s, close.

    run_family writes the empty frame (nothing goes on the wire), reads nothing (0 bytes expected) and, as nothing
    answered, sends no exit; so the radio sees only the port opening (DTR and RTS up) and closing at the probe's cadence.
    """
    return [probe.Family(f"port only {i}", [9600], [(b"", 0.4, 0)], exit=b"") for i in range(1, count + 1)]


def _newest_serial_log(log_dir: Path, since: float) -> str:
    logs = [p for p in log_dir.glob("serial-probe-*.log") if p.stat().st_mtime >= since - 2]
    return str(max(logs, key=lambda p: p.stat().st_mtime)) if logs else ""


# ---------------------------------------------------------------- run

def _probe_takes(name: str) -> bool:
    """Does probe.probe take this keyword (`gap`: pause between families; `on_send`: first-byte callback)?"""
    try:
        return name in inspect.signature(probe.probe).parameters
    except (TypeError, ValueError):
        return False


def run(port: Optional[str], camera: int = 0, log_dir=None, fps: float = 10, region: Optional[Region] = None,
        warmup: float = WARMUP, seconds: float = 20.0, no_probe: bool = False, port_only: bool = False, latency: float = 0.0,
        fixed_exposure: Optional[float] = None, lock_exposure: bool = False, thresholds: Optional[dict] = None,
        thresholds_source: str = "", gap: float = GAP, source=None, out: Callable[[str], None] = print) -> Watch:
    """Film for `warmup` seconds, then probe `port` (or run a control) and write the report.

    The camera is grabbed at its own rate; a frame is retrieved and scored every 1/`fps` s (see _Detector for the
    scores and the event rule). Thresholds come from the warm-up's last STATS_SPAN s, or from `thresholds` (e.g.
    thresholds_from_csv of a control run). Frames over the rule within DEBOUNCE s are one event, stamped by its
    latency-corrected window. `no_probe`: film `seconds` without the probe. `port_only`: the probe with
    port_only_families(). When probe.probe takes `gap`, it is asked to pause `gap` s between families and a change in a
    pause is credited to the family before it. `source` replaces the camera (tests): grab() -> bool, retrieve() ->
    frame or None, release(). Saves `log_dir/watch-<timestamp>/` (reference.png, scores.csv and per event
    evNN_before/after/settled/diff.png) and `log_dir/watch-<timestamp>.txt`. Raises CameraError when the camera does
    not open, gives no picture or does not fit the region (after writing the report if the run had started);
    ValueError for fps <= 0. A probe exception and Ctrl+C are recorded in the report. The camera is always released.
    """
    if fps <= 0:
        raise ValueError(f"fps must be above 0, not {fps:g}")
    log_dir = Path(log_dir or ".")
    wall = datetime.now()
    stamp = f"{wall:%Y%m%d-%H%M%S}"
    folder = log_dir / f"watch-{stamp}"
    mode = "no-probe" if no_probe else "port-only" if port_only else "probe"
    cam = source if source is not None else open_camera(camera, fixed_exposure, lock_exposure)
    w = Watch(getattr(cam, "name", f"camera {camera}"), fps, region, mode, port=port, latency=latency,
              backend=getattr(cam, "backend", "fake"), buffer=getattr(cam, "buffer", ""), exposure=getattr(cam, "exposure", "auto"),
              started=f"{wall:%Y-%m-%d %H:%M:%S}", folder=folder, report_path=log_dir / f"watch-{stamp}.txt")
    thread = None
    result: dict = {}
    csv = None
    error: Optional[CameraError] = None
    wall_start = time.time()
    try:
        folder.mkdir(parents=True, exist_ok=True)
        csv = open(folder / "scores.csv", "w", encoding="utf-8")
        csv.write("t,score,pixel_fraction,block_px,brightness,over\n")
        period = 1.0 / fps
        nxt = None

        def grab():
            """Grab frames at the camera's rate; retrieve and return (t, raw, grey) once per period, else None."""
            nonlocal nxt
            if not cam.grab():
                w.dropped += 1
                _sleep(0.01)
                return None
            w.grabs += 1
            t = _clock()
            if nxt is not None and t < nxt - 1e-6:
                return None
            nxt = t + period if nxt is None or t - nxt > period else nxt + period
            frame = cam.retrieve()
            if frame is None:
                w.dropped += 1
                return None
            grey = _grey(frame, region)
            w.frames += 1
            return t, frame, grey

        det = _Detector(w, folder, out, csv)
        try:
            # warm-up: let exposure settle, measure the camera's own noise over its last part
            start = w.t_start = _clock()
            if region is None:
                out(NO_REGION)
            stats_from = warmup - STATS_SPAN if warmup > STATS_SPAN else warmup / 2
            w.stats_span = warmup - stats_from
            out(f"Warming up {w.camera} for {warmup:g} s; keep the walkie still in front of it.")
            samples: dict[str, list[float]] = {"score": [], "pixels": [], "block": []}
            prev = None
            last = None
            while _clock() - start < warmup - 1e-9:
                got = grab()
                if got is None:
                    continue
                blur = _blur(got[2])
                if prev is not None and got[0] - start >= stats_from - 1e-9:
                    for k, v in _metrics(got[2], prev[0], blur, prev[1]).items():
                        samples[k].append(v)
                prev, last = (got[2], blur), got
            if last is None:
                raise CameraError(f"{w.camera} gave no picture during the warm-up.")
            w.warmup_frames = w.frames
            w.baseline = {k: statistics.median(v) if v else 0.0 for k, v in samples.items()}
            if thresholds:
                w.thresholds = {k: float(thresholds[k]) for k in ("score", "pixels", "block")}
                w.thresholds_source = thresholds_source or "given"
            else:
                w.thresholds = {k: _threshold(samples[k], FLOORS[k]) for k in samples}
            w.warmup_done = True
            _save(folder / "reference.png", last[1])
            out("Thresholds: " + ", ".join(f"{k} {v:.3g}" for k, v in w.thresholds.items()))
            det.prev = (last[0], last[1], last[2], _blur(last[2]))
            w.t0 = _clock()
            if mode != "no-probe":
                kw: dict = {"progress": None, "log_dir": log_dir}
                if port_only:
                    kw.update(fams=port_only_families(), include_chirp_detectors=False)
                if gap > 0 and _probe_takes("gap"):
                    kw["gap"] = w.gap = gap
                elif gap > 0:
                    out(f"probe.probe takes no gap: families follow each other 0.15 s apart, the {AMBIGUOUS:g} s ambiguity rule applies")
                if _probe_takes("on_send"):
                    w.on_send = True

                    def on_send(name: str, baud: int) -> None:
                        t = _clock()
                        for m in reversed(w.marks):
                            if m.first_byte is None and m.text == f"{name} @ {baud}":
                                m.first_byte = t
                                break

                    kw["on_send"] = on_send
                else:
                    out("probe.probe has no on_send: offsets are measured from each family's start, before its port opens")

                def on_progress(cur: int, total: int, text: str) -> None:
                    w.marks.append(Mark(_clock(), cur, total, text))
                    out(f"[{_clock() - w.t0:6.1f} s] {cur}/{total} {text}")

                kw["progress"] = on_progress

                def target():
                    try:
                        result["res"] = probe.probe(port, **kw)
                    except BaseException as e:  # noqa: BLE001 - recorded in the report; the filming goes on
                        result["error"] = f"{e}" or type(e).__name__
                    finally:
                        w.probe_finished = _clock()

                thread = threading.Thread(target=target, name="watch-probe", daemon=True)
                thread.start()
            while True:
                if mode == "no-probe":
                    if _clock() - w.t0 >= seconds - 1e-9:
                        break
                elif (w.probe_finished is not None and not thread.is_alive()
                      and _clock() - w.probe_finished >= TAIL + latency - 1e-9):
                    break
                got = grab()
                if got is not None:
                    det.feed(*got)
        except KeyboardInterrupt:
            w.stopped = True
        det.finish()
    except CameraError as e:
        error = e
        w.camera_error = str(e)
    finally:
        if csv is not None:
            csv.close()
        try:
            cam.release()
        except Exception:  # noqa: BLE001 - releasing must never hide the run's own outcome
            pass
    w.t_end = _clock()
    if not w.t0:
        w.t0 = w.t_end
    if thread is not None:
        if thread.is_alive():
            thread.join(timeout=2)
        if thread.is_alive():
            last_fam = w.marks[-1].text if w.marks else "not started"
            w.probe_still_running = f"The probe is still running on {port} (last: {last_fam}); it stops when this program exits."
            out(w.probe_still_running)
    if "error" in result:
        w.probe_error = result["error"]
    elif "res" in result:
        w.probe_text = probe.report(result["res"])
    if mode != "no-probe":
        w.serial_log = _newest_serial_log(log_dir, wall_start)
    for ev in w.events:   # again, now that every family's start (and so every pause's end) is known
        w.attribute(ev)
    w.report_path.parent.mkdir(parents=True, exist_ok=True)
    w.report_path.write_text(w.report() + "\n", encoding="utf-8")
    out(f"report: {w.report_path}")
    out(f"frames: {folder}")
    if error is not None:
        raise error
    return w


# ---------------------------------------------------------------- calibration

@dataclass
class Calibration:
    latency: float
    deltas: list[float]
    flashes: int
    black: float
    white: float
    camera: str = ""
    exposure: str = "auto"

    def report(self) -> str:
        spread = f"{min(self.deltas):.3f} to {max(self.deltas):.3f} s" if self.deltas else "-"
        return "\n".join([
            f"Camera latency: {self.latency:.3f} s (median of {len(self.deltas)} of {self.flashes} flashes; {spread})",
            f"Camera: {self.camera}, exposure {self.exposure}; screen seen at brightness {self.black:.0f} (black) and "
            f"{self.white:.0f} (white)",
            "It includes the compositor's and the monitor's own delay (about 20 to 50 ms), so it slightly over-corrects.",
            f"Next runs: add --latency {self.latency:.3f}",
        ])


def latency_from(flashes: list[tuple[float, int]], samples: list[tuple[float, float]]) -> tuple[float, list[float], float, float]:
    """`flashes` (time shown, 0 or 255), `samples` (frame stamp, brightness) -> (median delay, delays, black, white).

    The levels are the medians of the second half of each phase; a flash is seen at the first frame after it whose
    brightness has crossed the midpoint in the flash's direction. ValueError when the camera did not see the flashes.
    """
    if not flashes or not samples:
        raise ValueError("no flashes or no frames")
    levels: dict[int, list[float]] = {0: [], 255: []}
    edges = flashes + [(samples[-1][0] + 1e-9, -1)]
    pre = [b for t, b in samples if t < flashes[0][0]]
    levels[255 - flashes[0][1]] += pre[len(pre) // 2:]
    for (t0, lv), (t1, _) in zip(edges, edges[1:]):
        phase = [b for t, b in samples if t0 < t < t1]
        levels[lv] += phase[len(phase) // 2:]
    if not levels[0] or not levels[255]:
        raise ValueError("the frames do not cover both a black and a white phase")
    black, white = statistics.median(levels[0]), statistics.median(levels[255])
    if white - black < 10:
        raise ValueError(f"the camera did not see the screen flash (black {black:.0f}, white {white:.0f}); point it at the monitor")
    mid = (black + white) / 2
    deltas = []
    for (tf, lv), (tn, _) in zip(edges, edges[1:]):
        for t, b in samples:
            if t > tf and t < tn and ((lv == 255 and b > mid) or (lv == 0 and b < mid)):
                deltas.append(t - tf)
                break
    if not deltas:
        raise ValueError("no flash was seen")
    return statistics.median(deltas), deltas, black, white


class _Screen:
    """A full-screen OpenCV window that shows black or white."""

    def __init__(self):
        import numpy as np
        self.cv2, self.np = _cv2(), np
        self.name = "walkie watch calibration: point the camera at this screen"
        self.cv2.namedWindow(self.name, self.cv2.WINDOW_NORMAL)
        self.cv2.setWindowProperty(self.name, self.cv2.WND_PROP_FULLSCREEN, self.cv2.WINDOW_FULLSCREEN)

    def show(self, level: int) -> None:
        self.cv2.imshow(self.name, self.np.full((720, 1280, 3), level, dtype=self.np.uint8))
        self.cv2.waitKey(1)

    def pump(self) -> None:
        self.cv2.waitKey(1)

    def close(self) -> None:
        self.cv2.destroyWindow(self.name)


def calibrate(camera: int = 0, flashes: int = 10, period: float = 1.0, warmup: float = 2.0, log_dir=None,
              fixed_exposure: Optional[float] = None, lock_exposure: bool = False,
              source=None, screen=None, out: Callable[[str], None] = print) -> Calibration:
    """Flash a full-screen window black/white `flashes` times, `period` s apart, with the camera pointed at it.

    Latency = median(first frame showing the flash - the moment it was shown). Writes watch-calibrate-<ts>.txt in
    `log_dir` when given. `source` and `screen` (show(level), pump(), close()) replace the camera and the window.
    """
    cam = source if source is not None else open_camera(camera, fixed_exposure, lock_exposure)
    scr = screen if screen is not None else _Screen()
    shown: list[tuple[float, int]] = []
    samples: list[tuple[float, float]] = []
    try:
        scr.show(0)
        start = _clock()
        due = [(start + warmup + i * period, 255 if i % 2 == 0 else 0) for i in range(flashes)]
        end = start + warmup + flashes * period
        out(f"Calibrating: {flashes} flashes, {period:g} s apart, after {warmup:g} s; keep the camera on the screen.")
        while _clock() < end:
            if due and _clock() >= due[0][0] - 1e-9:
                _, lv = due.pop(0)
                scr.show(lv)
                shown.append((_clock(), lv))
            else:
                scr.pump()
            if not cam.grab():
                _sleep(0.01)
                continue
            t = _clock()
            frame = cam.retrieve()
            if frame is None:
                continue
            samples.append((t, float(_grey(frame, None).mean())))
    finally:
        try:
            scr.close()
        finally:
            cam.release()
    lat, deltas, black, white = latency_from(shown, samples)
    cal = Calibration(lat, deltas, len(shown), black, white, getattr(cam, "name", f"camera {camera}"),
                      getattr(cam, "exposure", "auto"))
    if log_dir:
        p = Path(log_dir)
        p.mkdir(parents=True, exist_ok=True)
        path = p / f"watch-calibrate-{datetime.now():%Y%m%d-%H%M%S}.txt"
        path.write_text(cal.report() + "\n", encoding="utf-8")
        out(f"report: {path}")
    return cal
