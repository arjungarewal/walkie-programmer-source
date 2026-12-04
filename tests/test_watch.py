"""lab.watch: film the walkie's screen during a probe and say which handshake each screen change coincided with."""
import threading

import pytest

np = pytest.importorskip("numpy")
pytest.importorskip("cv2")

from walkie_programmer import cli  # noqa: E402
from walkie_programmer.core.link import BaseLink  # noqa: E402
from walkie_programmer.lab import probe, watch  # noqa: E402

FPS = 10
START = 100.0
H, W = 48, 64


class Clock:
    """Fake monotonic clock: only the frame source moves it, one tick per grab."""

    def __init__(self, rate=FPS):
        self.n = 0
        self.rate = rate

    def __call__(self):
        return START + self.n / self.rate


class FakeProbe:
    """Stands in for probe.probe: calls progress when the fake clock reaches each scheduled time, then returns.

    The frame source drives it: on the grab that moves the clock past a step's time it lets the probe thread make
    that progress call and waits for it (and, for the end step, for the thread to finish), so every stamp is
    deterministic.
    """

    def __init__(self, schedule, end, fail=None):
        self.schedule = list(schedule)   # [(absolute clock time, "family @ baud")]
        self.fail = fail
        self.ready = threading.Event()
        self.go = threading.Event()
        self.done = threading.Event()
        self.pending = list(self.schedule) + [(end, None)]
        self.calls = []

    def __call__(self, port, progress=None, log_dir=None, **kw):
        self.calls.append((port, log_dir, kw))
        if self.fail:
            raise self.fail
        self.ready.set()
        total = len(self.schedule)
        for i, (_, text) in enumerate(self.schedule, 1):
            self.go.wait(5)
            self.go.clear()
            progress(i, total, text)
            self.done.set()
        self.go.wait(5)   # the end step
        self.go.clear()
        self.done.set()
        return []

    def tick(self, now):
        while self.pending and self.pending[0][0] <= now + 1e-9:
            _, text = self.pending.pop(0)
            assert self.ready.wait(5), "probe thread never started"
            self.done.clear()
            self.go.set()
            assert self.done.wait(5), "probe thread did not answer"
            if text is None:
                for th in threading.enumerate():
                    if th.name == "watch-probe":
                        th.join(5)


class Source:
    """Frames as a function of the fake clock; `frame_at(t)` returns a 2-D grey or HxWx3 BGR uint8 array."""

    name = "fake camera"

    def __init__(self, clock, frame_at, fake_probe=None, bgr=False):
        self.clock, self.frame_at, self.fake_probe, self.bgr = clock, frame_at, fake_probe, bgr
        self.released = False
        self.grabs = self.retrieves = 0

    def grab(self):
        self.grabs += 1
        assert self.grabs < 20000, "watch never stopped"
        self.clock.n += 1
        if self.fake_probe:
            self.fake_probe.tick(self.clock())
        return True

    def retrieve(self):
        self.retrieves += 1
        f = self.frame_at(self.clock())
        return np.dstack([f, f, f]) if self.bgr else f

    def read(self):
        self.grab()
        return self.retrieve()

    def release(self):
        self.released = True


@pytest.fixture
def clock(monkeypatch):
    c = Clock()
    monkeypatch.setattr(watch, "_clock", c)
    monkeypatch.setattr(watch, "_sleep", lambda s: None)
    return c


def blank(value=20):
    return np.full((H, W), value, dtype=np.uint8)


def with_rect(value=20):
    f = blank(value)
    f[10:30, 20:50] = 220
    return f


def rect_between(on, off):
    return lambda t: with_rect() if on - 1e-6 <= t < off - 1e-6 else blank()


def quiet(_):
    pass


def probe_run(monkeypatch, clock, tmp_path, schedule, end, frame_at, bgr=False, **kw):
    fake = FakeProbe(schedule, end)
    monkeypatch.setattr(probe, "probe", fake)
    src = Source(clock, frame_at, fake, bgr=bgr)
    res = watch.run("COM7", log_dir=tmp_path, fps=FPS, warmup=1.0, source=src, out=quiet, **kw)
    return res, fake, src


A, B = "Retevis RT21 'PRMZUNE' @ 9600", "Baofeng UV-5R @ 9600"


def test_flashes_are_attributed_to_the_family_active_at_that_moment(clock, monkeypatch, tmp_path):
    res, fake, src = probe_run(monkeypatch, clock, tmp_path, [(101.05, A), (106.05, B)], 109.0,
                               rect_between(103.0, 107.0), bgr=True)
    assert fake.calls[0][:2] == ("COM7", tmp_path)
    assert len(res.events) == 2
    first, second = res.events
    assert first.family == A and not first.ambiguous
    assert first.window[1] - res.t0 == pytest.approx(2.0, abs=0.01)
    assert first.window[0] == pytest.approx(first.window[1] - 0.1, abs=0.01)
    assert first.offset == pytest.approx(1.9, abs=0.01)
    assert second.family == B and second.offset == pytest.approx(0.9, abs=0.01)
    assert first.after_brightness > first.before_brightness
    assert "brightness up" in res.event_line(first) and "brightness down" in res.event_line(second)
    assert src.released

    text = res.report_path.read_text(encoding="utf-8")
    assert f"during \"{A}\"" in text
    assert "ev01_before.png / ev01_after.png / ev01_settled.png / ev01_diff.png" in text
    assert "Families with screen changes" in text
    assert "Timeline" in text and "5.00 s" in text            # family A lasts 106.1 - 101.1
    assert "WARNING: no latency applied" in text
    assert "Probe: 2 steps tried" in text
    assert "backlight to always on" in text
    assert "The radio answered none of the known handshakes." in text   # the probe's own report
    for n in (1, 2):
        for kind in ("before", "after", "settled", "diff"):
            assert (res.folder / f"ev{n:02d}_{kind}.png").is_file()
    assert (res.folder / "reference.png").is_file()
    rows = (res.folder / "scores.csv").read_text(encoding="utf-8").splitlines()
    assert rows[0] == "t,score,pixel_fraction,block_px,brightness,over"
    assert len(rows) > 50 and sum(r.endswith(",1") for r in rows[1:]) == 2
    assert res.report_path.parent == tmp_path and res.folder.parent == tmp_path


def test_a_change_just_after_a_family_starts_is_ambiguous_and_not_counted(clock, monkeypatch, tmp_path):
    # B starts at 106.1; the rectangle appears at 106.3: inside the first 0.4 s of B
    res, _, _ = probe_run(monkeypatch, clock, tmp_path, [(101.05, A), (106.05, B)], 109.0, rect_between(106.3, 99999))
    (ev,) = res.events
    assert ev.ambiguous.startswith(f"\"{B}\" or previous \"{A}\"")
    text = res.report_path.read_text(encoding="utf-8")
    assert "Ambiguous screen changes (1)" in text
    assert "Families with screen changes" not in text


def test_a_change_whose_window_straddles_a_family_start_is_ambiguous(clock, monkeypatch, tmp_path):
    # the frame at 106.1 (the grab that also starts B) is the first to show it: window [106.0, 106.1] straddles B
    res, _, _ = probe_run(monkeypatch, clock, tmp_path, [(101.05, A), (106.05, B)], 109.0, rect_between(106.1, 99999))
    (ev,) = res.events
    assert "straddles" in ev.ambiguous


def test_latency_moves_a_change_into_the_previous_family(clock, monkeypatch, tmp_path):
    frames = rect_between(106.7, 99999)
    plain, _, _ = probe_run(monkeypatch, clock, tmp_path / "a", [(101.05, A), (106.05, B)], 109.0, frames)
    assert plain.events[0].family == B and not plain.events[0].ambiguous
    clock.n = 0
    late, _, _ = probe_run(monkeypatch, clock, tmp_path / "b", [(101.05, A), (106.05, B)], 109.0, frames, latency=1.0)
    ev = late.events[0]
    assert ev.family == A and not ev.ambiguous
    assert ev.offset == pytest.approx(105.7 - 101.1, abs=0.01)
    assert "Latency: 1.000 s subtracted" in late.report_path.read_text(encoding="utf-8")


def test_before_the_probe_started_and_after_it_finished(clock, monkeypatch, tmp_path):
    def frames(t):
        return with_rect() if 101.5 - 1e-6 <= t < 109.6 - 1e-6 else blank()

    res, _, _ = probe_run(monkeypatch, clock, tmp_path, [(102.05, A)], 109.0, frames)
    first, last = res.events
    assert first.family is None and not first.ambiguous
    assert last.family == watch.AFTER and not last.ambiguous
    text = res.report_path.read_text(encoding="utf-8")
    assert "before the probe started" in text
    assert "after the probe finished" in text
    assert "Families with screen changes" not in text


def test_camera_noise_alone_makes_no_events(clock, tmp_path):
    rng = np.random.default_rng(7)

    def noisy(t):
        return (rng.integers(0, 7, size=(H, W)) + 100).astype(np.uint8)

    res = watch.run(None, log_dir=tmp_path, fps=FPS, warmup=1.0, seconds=5.0, no_probe=True, source=Source(clock, noisy), out=quiet)
    assert res.events == []
    assert res.baseline["score"] > 0
    assert res.frames >= 55
    text = res.report_path.read_text(encoding="utf-8")
    assert "No screen changes" in text
    assert "control-run rate of spontaneous changes" in text


def test_a_three_frame_flicker_is_one_event(clock, tmp_path):
    def flicker(t):
        k = round((t - START) * FPS)
        return with_rect() if k in (30, 32) else blank() if k != 31 else blank(30)

    res = watch.run(None, log_dir=tmp_path, fps=FPS, warmup=1.0, seconds=4.0, no_probe=True, source=Source(clock, flicker), out=quiet)
    assert len(res.events) == 1
    ev = res.events[0]
    assert ev.first_t == pytest.approx(103.0, abs=0.01)
    assert ev.end_t == pytest.approx(103.3, abs=0.01)


def test_two_changes_0_4_s_apart_stay_separate(clock, tmp_path):
    res = watch.run(None, log_dir=tmp_path, fps=FPS, warmup=1.0, seconds=4.0, no_probe=True,
                    source=Source(clock, rect_between(103.0, 103.4)), out=quiet)
    assert [round(ev.first_t, 1) for ev in res.events] == [103.0, 103.4]


def icon_frames(size):
    def icon(t):
        f = np.full((240, 240), 20, dtype=np.uint8)
        if t >= 103.0 - 1e-6:
            f[102:102 + size, 102:102 + size] = 200   # inside one 20x20 cell (100 to 119), blur included
        return f
    return icon


def test_a_small_icon_is_caught_by_the_block_score(clock, tmp_path):
    # 100 of 57600 pixels: a mean change of 0.3 grey levels, but its cell has well over twice the 12-pixel floor
    res = watch.run(None, log_dir=tmp_path, fps=FPS, warmup=1.0, seconds=4.0, no_probe=True, source=Source(clock, icon_frames(10)),
                    out=quiet)
    (ev,) = res.events
    assert ev.score < watch.FLOORS["score"]
    assert ev.fired == ["block"]
    assert ev.persists is True


def test_one_detector_just_over_its_threshold_is_not_an_event(clock, tmp_path):
    # a 3x3 icon: 21 changed pixels after the blur, over the 12-pixel floor but not at twice it, and nothing else agrees
    res = watch.run(None, log_dir=tmp_path, fps=FPS, warmup=1.0, seconds=4.0, no_probe=True, source=Source(clock, icon_frames(3)),
                    out=quiet)
    assert res.events == []


def test_a_slow_fade_shows_against_the_frame_0_3_s_earlier(clock, tmp_path):
    def fade(t):
        k = round((t - START) * FPS)
        return blank(20 + round(2.5 * max(0, min(k - 30, 20))))   # at most 3 grey levels a frame: under the floor

    res = watch.run(None, log_dir=tmp_path, fps=FPS, warmup=1.0, seconds=4.0, no_probe=True, source=Source(clock, fade), out=quiet)
    ev = res.events[0]
    assert ev.fired == ["fade"]
    assert ev.window[0] == pytest.approx(ev.window[1] - watch.LAG, abs=0.01)   # the window starts at the compared frame


def test_persists_tells_a_lasting_change_from_a_flash(clock, tmp_path):
    def frames(t):
        k = round((t - START) * FPS)
        return with_rect() if k == 30 or k >= 50 else blank()

    res = watch.run(None, log_dir=tmp_path, fps=FPS, warmup=1.0, seconds=5.0, no_probe=True, source=Source(clock, frames), out=quiet)
    flash, lasting = res.events
    assert flash.persists is False and lasting.persists is True
    text = res.report_path.read_text(encoding="utf-8")
    assert "reverted" in text and "  persists  " in text


def control_csv(path, n, events=()):
    rows = ["t,score,pixel_fraction,block_px,brightness,over"]
    for i in range(n):
        over = i in events
        rows.append(f"{i / 10:.1f},{(50.0 if over else 1 + (i % 100) / 100):.3f},{i % 200 / 1000:.5f},{90 if over else 5},90,{int(over)}")
    path.write_text("\n".join(rows) + "\n", encoding="utf-8")
    return path


def test_thresholds_from_a_control_runs_scores_csv(clock, tmp_path):
    csv = control_csv(tmp_path / "scores.csv", 400)
    thr, kept, dropped, events = watch.read_control_csv(csv)
    assert (kept, dropped, events) == (400, 0, 0)
    assert thr["score"] == pytest.approx(3.0)            # p99.5 is 1.99: the floor wins
    assert thr["pixels"] == pytest.approx(0.198)
    assert thr["block"] == pytest.approx(watch.FLOORS["block"])
    res = watch.run(None, log_dir=tmp_path, fps=FPS, warmup=1.0, seconds=1.0, no_probe=True, thresholds=thr,
                    thresholds_source=str(csv), source=Source(clock, lambda t: blank()), out=quiet)
    assert res.thresholds == thr
    assert f"from {csv} (p99.5" in res.report_path.read_text(encoding="utf-8")


def test_a_control_run_with_a_change_in_it_drops_the_change_and_a_second_around_it(tmp_path):
    csv = control_csv(tmp_path / "scores.csv", 420, events={200})
    thr, kept, dropped, events = watch.read_control_csv(csv)
    assert events == 1 and dropped == 21 and kept == 399   # 19.0 to 21.0 s
    assert thr["score"] < 50 and thr["block"] < 90


@pytest.mark.parametrize("text, match", [
    ("a,b\n1,2\n", "not a watch scores.csv"),
    ("t,score,pixel_fraction,block_px,brightness,over\n0.1,1.0\n", "line 2 is not a scores row"),
    ("t,score,pixel_fraction,block_px,brightness,over\n0.1,x,0,0,9,0\n", "line 2 is not a scores row"),
])
def test_a_garbled_control_csv_is_a_plain_value_error(tmp_path, text, match):
    bad = tmp_path / "bad.csv"
    bad.write_text(text, encoding="utf-8")
    with pytest.raises(ValueError, match=match):
        watch.read_control_csv(bad)


def test_a_short_control_run_is_refused(tmp_path):
    with pytest.raises(ValueError, match="needs at least 300"):
        watch.read_control_csv(control_csv(tmp_path / "scores.csv", 299))


def test_the_whole_frame_is_warned_about(clock, tmp_path):
    lines = []
    res = watch.run(None, log_dir=tmp_path, fps=FPS, warmup=1.0, seconds=1.0, no_probe=True, source=Source(clock, lambda t: blank()),
                    out=lines.append)
    assert watch.NO_REGION in lines
    assert "whole frame. WARNING: no region" in res.report_path.read_text(encoding="utf-8")


def test_periodic_changes_across_families_are_flagged_as_the_cadence(clock, monkeypatch, tmp_path):
    schedule = [(101.05 + i, f"family {i} @ 9600") for i in range(8)]

    def frames(t):
        k = int(t - 101.3 + 1e-6)   # flips 0.2 s after each family starts
        return with_rect() if t >= 101.3 - 1e-6 and k % 2 == 0 else blank()

    res, _, _ = probe_run(monkeypatch, clock, tmp_path, schedule, 109.05, frames)
    assert len(res.events) >= 8
    lines, periodic = res.cadence()
    assert periodic
    text = res.report_path.read_text(encoding="utf-8")
    assert "periodic with the probe's cadence" in text
    assert "8 of 8 (100%)" in text


def test_port_only_runs_the_probe_with_silent_families(clock, monkeypatch, tmp_path):
    res, fake, _ = probe_run(monkeypatch, clock, tmp_path, [(101.05, "port only 1 @ 9600")], 102.0, lambda t: blank(),
                             port_only=True)
    kw = fake.calls[0][2]
    assert kw["include_chirp_detectors"] is False
    assert len(kw["fams"]) == watch.PORT_ONLY_COUNT
    assert all(f.steps == [(b"", 0.4, 0)] for f in kw["fams"])
    assert "port-only control on COM7" in res.report_path.read_text(encoding="utf-8")


class Recorder(BaseLink):
    def __init__(self):
        super().__init__()
        self.writes, self.reads = [], []

    def write(self, data):
        self.writes.append(bytes(data))

    def read(self, n):
        self.reads.append(n)
        return b""


def test_run_family_sends_nothing_for_a_port_only_family(monkeypatch):
    monkeypatch.setattr(probe.time, "sleep", lambda s: None)
    link = Recorder()
    res = probe.run_family(link, watch.port_only_families(1)[0], 9600)
    assert not res.answered
    assert b"".join(link.writes) == b""
    assert link.reads == []


def test_frames_are_grabbed_at_the_camera_rate_and_scored_at_fps(monkeypatch, tmp_path):
    c = Clock(rate=30)
    monkeypatch.setattr(watch, "_clock", c)
    monkeypatch.setattr(watch, "_sleep", lambda s: None)
    src = Source(c, lambda t: blank())
    res = watch.run(None, log_dir=tmp_path, fps=FPS, warmup=1.0, seconds=2.0, no_probe=True, source=src, out=quiet)
    assert src.grabs == pytest.approx(90, abs=3)
    assert src.retrieves == res.frames == pytest.approx(30, abs=2)


def test_a_probe_that_raises_is_recorded_and_frames_are_still_saved(clock, monkeypatch, tmp_path):
    fake = FakeProbe([], end=0, fail=OSError("could not open port 'COM7'"))
    monkeypatch.setattr(probe, "probe", fake)
    src = Source(clock, rect_between(101.5, 99999.0))
    res = watch.run("COM7", log_dir=tmp_path, fps=FPS, warmup=1.0, source=src, out=quiet)
    assert "could not open port" in res.probe_error
    assert len(res.events) == 1
    text = res.report_path.read_text(encoding="utf-8")
    assert "Probe failed: could not open port 'COM7'" in text
    assert (res.folder / "ev01_after.png").is_file()
    assert src.released


def test_ctrl_c_during_the_warm_up_still_writes_the_report(clock, tmp_path):
    def frames(t):
        if t > 100.5:
            raise KeyboardInterrupt
        return blank()

    src = Source(clock, frames)
    res = watch.run(None, log_dir=tmp_path, fps=FPS, warmup=3.0, seconds=5.0, no_probe=True, source=src, out=quiet)
    assert res.stopped and src.released
    assert "during the warm-up" in res.report_path.read_text(encoding="utf-8")


def test_region_crops_before_scoring(clock, tmp_path):
    res = watch.run(None, log_dir=tmp_path, fps=FPS, warmup=1.0, seconds=3.0, no_probe=True, region=(0, 0, 10, 10),
                    source=Source(clock, rect_between(102.0, 99999.0)), out=quiet)
    assert res.events == []   # the rectangle is outside the region
    assert "Region: x=0 y=0 w=10 h=10" in res.report_path.read_text(encoding="utf-8")


@pytest.mark.parametrize("region", [(500, 500, 10, 10), (50, 40, 30, 30)])
def test_a_region_that_does_not_fit_the_frame_is_a_camera_error(clock, tmp_path, region):
    src = Source(clock, lambda t: blank())
    with pytest.raises(watch.CameraError, match="does not fit"):
        watch.run(None, log_dir=tmp_path, fps=FPS, warmup=1.0, seconds=1.0, no_probe=True, region=region, source=src, out=quiet)
    assert src.released
    (report,) = tmp_path.glob("watch-*.txt")
    assert "Camera error: The region" in report.read_text(encoding="utf-8")
    (folder,) = [p for p in tmp_path.glob("watch-*") if p.is_dir()]
    (folder / "scores.csv").unlink()   # closed: Windows refuses to delete an open file


# ---------------------------------------------------------------- the probe's pause between families

class GapProbe(FakeProbe):
    """A probe that takes `gap`, like the slow-cadence probe will."""

    def __call__(self, port, progress=None, log_dir=None, gap=0.15, **kw):
        self.gap = gap
        return super().__call__(port, progress=progress, log_dir=log_dir, **kw)


def gap_run(monkeypatch, clock, tmp_path, frames, **kw):
    fake = GapProbe([(101.05, A), (106.05, B)], 109.0)
    monkeypatch.setattr(probe, "probe", fake)
    res = watch.run("COM7", log_dir=tmp_path, fps=FPS, warmup=1.0, source=Source(clock, frames, fake), out=quiet, **kw)
    return res, fake


def test_the_watcher_asks_for_a_pause_when_the_probe_takes_one(clock, monkeypatch, tmp_path):
    res, fake = gap_run(monkeypatch, clock, tmp_path, lambda t: blank(), gap=1.5)
    assert fake.gap == 1.5 and res.gap == 1.5
    assert res.durations()[0] == pytest.approx(3.5, abs=0.01)   # 106.1 - 101.1 - 1.5
    assert "Pause between families: 1.5 s" in res.report_path.read_text(encoding="utf-8")


def test_a_probe_without_gap_gets_none(clock, monkeypatch, tmp_path):
    res, fake, _ = probe_run(monkeypatch, clock, tmp_path, [(101.05, A)], 102.0, lambda t: blank())
    assert "gap" not in fake.calls[0][2] and res.gap == 0
    assert "takes no pause between families" in res.report_path.read_text(encoding="utf-8")


def test_with_a_pause_a_change_in_it_belongs_to_the_family_that_ended(clock, monkeypatch, tmp_path):
    # A runs 101.1 to 104.6, pause to 106.1, then B: the rectangle appears at 105.0 and goes at 106.3
    res, _ = gap_run(monkeypatch, clock, tmp_path, rect_between(105.0, 106.3), gap=1.5)
    in_pause, early_b = res.events
    assert in_pause.family == A and not in_pause.ambiguous
    assert in_pause.in_gap == pytest.approx(0.4, abs=0.01)
    assert early_b.family == B and not early_b.ambiguous   # within 0.4 s of B's start, but A ended 1.7 s before
    text = res.report_path.read_text(encoding="utf-8")
    assert f"in the pause after \"{A}\" (+0.4 s after it ended)" in text
    assert "Ambiguous" not in text


def test_with_a_pause_a_straddling_window_is_still_ambiguous(clock, monkeypatch, tmp_path):
    res, _ = gap_run(monkeypatch, clock, tmp_path, rect_between(106.1, 99999), gap=1.5)
    (ev,) = res.events
    assert "straddles" in ev.ambiguous


class SendProbe(FakeProbe):
    """A probe with `gap` and `on_send`: on_send fires `send_after` s (of the fake clock) after each plan family starts,
    driven by the frame source like the progress calls. Detector steps (text "CHIRP detector ...") get no on_send."""

    def __init__(self, schedule, end, send_after=0.5):
        sends = [(t + send_after, ("send", text)) for t, text in schedule if not text.startswith("CHIRP detector")]
        merged = sorted([(t, ("mark", text)) for t, text in schedule] + sends, key=lambda x: x[0])
        super().__init__(merged, end)

    def __call__(self, port, progress=None, log_dir=None, gap=0.15, on_send=None, **kw):
        self.gap = gap
        self.ready.set()
        marks = [x for _, x in self.schedule if x[0] == "mark"]
        total, i = len(marks), 0
        for _, (kind, text) in self.schedule:
            self.go.wait(5)
            self.go.clear()
            if kind == "mark":
                i += 1
                progress(i, total, text)
            else:
                name, baud = text.rsplit(" @ ", 1)
                on_send(name, int(baud))
            self.done.set()
        self.go.wait(5)
        self.go.clear()
        self.done.set()
        return []


def test_a_change_before_a_familys_first_byte_is_the_port_not_the_handshake(clock, monkeypatch, tmp_path):
    # B starts at 106.1, its first byte goes out at 106.6; the rectangle appears at 106.3 and goes at 107.4
    fake = SendProbe([(101.05, A), (106.05, B)], 109.0)
    monkeypatch.setattr(probe, "probe", fake)
    res = watch.run("COM7", log_dir=tmp_path, fps=FPS, warmup=1.0, source=Source(clock, rect_between(106.3, 107.4), fake), out=quiet)
    assert res.on_send and res.marks[1].first_byte == pytest.approx(106.6, abs=0.01)
    port, reply = res.events
    assert port.family == B and port.pre_send and not port.ambiguous
    assert reply.family == B and not reply.pre_send
    assert reply.offset == pytest.approx(107.4 - 106.6, abs=0.01)   # from the first byte
    text = res.report_path.read_text(encoding="utf-8")
    assert "Before a family's first byte (1)" in text
    assert "before its first byte (port open or control lines" in text
    assert "measured from each family's first byte" in text
    assert res.summary() == [f"    1  mean score {reply.score:6.1f}  {B}"]


def test_a_window_on_the_first_byte_is_ambiguous_between_port_and_byte(clock, monkeypatch, tmp_path):
    # B's first byte goes out at 106.6; the frame at 106.6 is the first to show the change: window [106.5, 106.6]
    fake = SendProbe([(101.05, A), (106.05, B)], 109.0)
    monkeypatch.setattr(probe, "probe", fake)
    res = watch.run("COM7", log_dir=tmp_path, fps=FPS, warmup=1.0, source=Source(clock, rect_between(106.6, 99999), fake), out=quiet)
    (ev,) = res.events
    assert ev.family == B and not ev.pre_send
    assert "port open or first byte" in ev.ambiguous
    assert res.summary() == []
    assert "only a --port-only run can separate" in res.report_path.read_text(encoding="utf-8")


def test_chirp_detector_steps_keep_the_ambiguity_rule_in_pause_mode(clock, monkeypatch, tmp_path):
    # the last plan family B, then two CHIRP detectors with no pause between them; the probe ends at 110.0
    sched = [(101.05, A), (104.05, B), (106.05, "CHIRP detector X"), (108.05, "CHIRP detector Y")]

    def frames(t):
        k = round((t - START) * FPS)
        return with_rect() if 82 <= k < 103 else blank()   # changes at 108.2 (0.1 s into Y) and 110.3 (0.3 s after the end)

    fake = SendProbe(sched, 110.0)
    monkeypatch.setattr(probe, "probe", fake)
    res = watch.run("COM7", log_dir=tmp_path, fps=FPS, warmup=1.0, source=Source(clock, frames, fake), out=quiet)
    in_y, after = res.events
    assert in_y.family == "CHIRP detector Y" and "within 0.4 s" in in_y.ambiguous
    assert after.family == watch.AFTER and "within 0.4 s" in after.ambiguous
    assert res.durations()[2] == pytest.approx(2.0, abs=0.01)   # no pause subtracted from a detector step


def test_without_gap_the_cli_output_says_the_old_rule_applies(clock, monkeypatch, tmp_path):
    lines = []
    fake = FakeProbe([(101.05, A)], 102.0)
    monkeypatch.setattr(probe, "probe", fake)
    watch.run("COM7", log_dir=tmp_path, fps=FPS, warmup=1.0, source=Source(clock, lambda t: blank(), fake), out=lines.append)
    assert any(line.startswith("probe.probe takes no gap") for line in lines)
    assert any(line.startswith("probe.probe has no on_send") for line in lines)


def test_calibrate_passes_the_exposure_setting_to_the_camera(clock, monkeypatch):
    scr = FakeScreen(clock, 0.2)
    opened = []

    def fake_open(index, fixed=None, lock=False):
        opened.append((index, fixed, lock))
        return Source(clock, scr.frame_at)

    monkeypatch.setattr(watch, "open_camera", fake_open)
    cal = watch.calibrate(2, flashes=4, warmup=1.0, fixed_exposure=-6.0, screen=scr, out=quiet)
    assert opened == [(2, -6.0, False)]
    assert "compositor" in cal.report()


def test_parse_region():
    assert watch.parse_region("10,20,300,200") == (10, 20, 300, 200)
    assert watch.parse_region(" 1, 2 ,3,4 ") == (1, 2, 3, 4)
    for bad in ("1,2,3", "a,b,c,d", "1,2,0,4", "-1,2,3,4"):
        with pytest.raises(ValueError):
            watch.parse_region(bad)


# ---------------------------------------------------------------- calibration

class FakeScreen:
    """The camera sees what the screen showed `lag` seconds ago."""

    def __init__(self, clock, lag):
        self.clock, self.lag = clock, lag
        self.history = [(0.0, 0)]
        self.closed = False

    def show(self, level):
        self.history.append((self.clock(), level))

    def pump(self):
        pass

    def close(self):
        self.closed = True

    def frame_at(self, t):
        level = [lv for at, lv in self.history if at <= t - self.lag + 1e-9][-1]
        return np.full((H, W), 30 + level * 0.7, dtype=np.uint8)


def test_calibrate_measures_the_camera_latency(clock, tmp_path):
    scr = FakeScreen(clock, 0.2)
    src = Source(clock, scr.frame_at)
    cal = watch.calibrate(log_dir=tmp_path, flashes=6, period=1.0, warmup=1.0, source=src, screen=scr, out=quiet)
    assert cal.latency == pytest.approx(0.2, abs=0.01)
    assert len(cal.deltas) == 6
    assert scr.closed and src.released
    assert "--latency 0.200" in next(tmp_path.glob("watch-calibrate-*.txt")).read_text(encoding="utf-8")


def test_calibrate_says_so_when_the_camera_does_not_see_the_screen(clock):
    scr = FakeScreen(clock, 0.2)
    src = Source(clock, lambda t: blank())
    with pytest.raises(ValueError, match="did not see"):
        watch.calibrate(flashes=4, warmup=1.0, source=src, screen=scr, out=quiet)


# ---------------------------------------------------------------- cli

def test_cli_without_a_camera_says_so_and_exits_2(monkeypatch, capsys, tmp_path):
    def no_camera(index, *a):
        raise watch.CameraError(f"No camera at index {index}.")

    monkeypatch.setattr(watch, "open_camera", no_camera)
    monkeypatch.setattr(cli, "LOGS", tmp_path)
    assert cli.main(["watch", "--port", "COM7", "--camera", "3"]) == 2
    assert "No camera at index 3." in capsys.readouterr().err


def test_cli_rejects_a_region_partly_outside_the_frame(clock, monkeypatch, capsys, tmp_path):
    monkeypatch.setattr(watch, "open_camera", lambda index, *a: Source(clock, lambda t: blank()))
    monkeypatch.setattr(cli, "LOGS", tmp_path)
    assert cli.main(["watch", "--no-probe", "--seconds", "1", "--warmup", "1", "--region", "50,40,30,30"]) == 2
    assert "does not fit" in capsys.readouterr().err


def test_cli_returns_1_when_the_probe_failed(clock, monkeypatch, capsys, tmp_path):
    monkeypatch.setattr(watch, "open_camera", lambda index, *a: Source(clock, lambda t: blank()))
    monkeypatch.setattr(probe, "probe", FakeProbe([], 0, fail=OSError("port busy")))
    monkeypatch.setattr(cli, "LOGS", tmp_path)
    assert cli.main(["watch", "--port", "COM7", "--warmup", "1"]) == 1
    assert "Probe failed: port busy" in capsys.readouterr().out


@pytest.mark.parametrize("argv", [["watch"], ["watch", "--port", "COM7", "--fps", "0"], ["watch", "--no-probe", "--fps", "-1"],
                                  ["watch", "--no-probe", "--port-only", "--port", "COM7"]])
def test_cli_argument_errors_exit_2(argv, capsys):
    assert cli.main(argv) == 2
    assert capsys.readouterr().err


def test_cli_thresholds_from_a_missing_file_exits_2(capsys, monkeypatch, clock, tmp_path):
    monkeypatch.setattr(watch, "open_camera", lambda index, *a: Source(clock, lambda t: blank()))
    monkeypatch.setattr(cli, "LOGS", tmp_path)
    assert cli.main(["watch", "--no-probe", "--thresholds-from", str(tmp_path / "nope.csv")]) == 2
    assert "nope.csv" in capsys.readouterr().err


def test_cli_passes_gap_and_the_default_warm_up(monkeypatch, tmp_path):
    seen = {}

    def fake_run(port, **kw):
        seen.update(kw)
        raise watch.CameraError("stop here")

    monkeypatch.setattr(watch, "run", fake_run)
    monkeypatch.setattr(cli, "LOGS", tmp_path)
    assert cli.main(["watch", "--port", "COM7", "--gap", "2"]) == 2
    assert seen["gap"] == 2.0 and seen["warmup"] == watch.WARMUP
