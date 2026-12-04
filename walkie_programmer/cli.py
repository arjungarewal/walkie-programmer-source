"""Command-line interface.

    python -m walkie_programmer.cli detect --port COM6
    python -m walkie_programmer.cli read --port COM6 --model BF-888SD --out backups
    python -m walkie_programmer.cli show --image backups/x.bin --model BF-888SD
    python -m walkie_programmer.cli export-csv --image x.bin --model BF-888SD --out x.csv
    python -m walkie_programmer.cli copy --from-image a.bin --from-model BF-888SD \
        --to-image b.bin --to-model M-13 --start 23 --out merged.bin
    python -m walkie_programmer.cli write --port COM6 --model M-13 --image merged.bin
    python -m walkie_programmer.cli edit --image m13.bin --model M-13 --channels 1-16 --scan on --out m13b.bin
    python -m walkie_programmer.cli edit --image m13.bin --model M-13 --channels 23-38 --move-to 1 --out m13c.bin
    python -m walkie_programmer.cli watch --port COM7 --pick-region
"""
from __future__ import annotations

import argparse
import sys
from pathlib import Path

from .core.channel import Tone, mhz
from .core.driver import RadioImage
from .core import plans
from .core.link import SerialLink
from .core.registry import DRIVERS, chirp_installed, detect, get_driver, list_ports
from .core.transfer import convert_channels, merge
from .formats import chirp_csv, chirp_img

from .paths import BACKUPS, LOGS, PLANS  # noqa: E402


def progress(cur: int, total: int, msg: str) -> None:
    sys.stderr.write(f"\r{msg:<24} {cur}/{total}")
    if cur == total:
        sys.stderr.write("\n")
    sys.stderr.flush()


def fmt_channels(driver, channels) -> str:
    lines = [f"{'ch':>4} {'name':<12} {'RX MHz':>10} {'TX MHz':>10} {'RXtone':>7} {'TXtone':>7} pwr  bw skip  notes"]
    for ch in channels:
        if ch is None:
            continue
        notes = []
        if ch.extras.get("digital"):
            notes.append(f"GMSK key {ch.extras.get('key')}")
        if ch.tx_inhibit:
            notes.append("TX off")
        lines.append(f"{ch.number:>4} {ch.name:<12} {mhz(ch.rx_hz):>10} {mhz(ch.tx_hz):>10} "
                     f"{(ch.rx_tone.label() if ch.rx_tone else '-'):>7} {(ch.tx_tone.label() if ch.tx_tone else '-'):>7} "
                     f"{ch.power[:4]:<4} {'N' if ch.narrow else 'W'}  {'S' if ch.skip else ' '}    {', '.join(notes)}")
    return "\n".join(lines)


def open_driver(model: str, port: str, tag: str):
    cls = get_driver(model)
    link = SerialLink(port, cls.BAUD)
    path = link.start_log(LOGS, f"{tag}-{cls.MODEL.split()[0]}")
    print(f"serial log: {path}", file=sys.stderr)
    return cls, link, cls(link)


def cmd_ports(_):
    for dev, desc in list_ports():
        print(f"{dev}\t{desc}")
    print("native models: " + "; ".join(f"'{d.MODEL}'" for d in DRIVERS))
    print("CHIRP library: " + ("installed, use 'models' to list" if chirp_installed() else "not installed"))


def cmd_models(a):
    from .core.registry import all_drivers
    rows = all_drivers()
    if a.vendor:
        rows = [d for d in rows if d.VENDOR.lower() == a.vendor.lower()]
    if a.search:
        rows = [d for d in rows if a.search.lower() in d.MODEL.lower()]
    for d in rows:
        print(f"{d.MODEL:<45} {d.BAUD:>7} baud  {d.CHANNELS:>5} ch  names={d.NAME_LENGTH}")
    print(f"{len(rows)} models")


def cmd_chirp_update(a):
    from . import chirp_update
    import json
    if a.action == "check":
        print(json.dumps(chirp_update.check(), indent=2))
    elif a.action == "update":
        info = chirp_update.check()
        if not info["target"]:
            print("cannot reach GitHub to find the target commit")
            return 1
        if not info["update_available"]:
            print("already at", info["target"]["sha"][:10])
            return 0
        print(json.dumps(chirp_update.update(info["target"]["sha"]), indent=2))
    elif a.action == "rollback":
        print("rolled back to", chirp_update.rollback())


def cmd_detect(a):
    hit = detect(a.port, LOGS)
    if not hit:
        print("No known radio answered on", a.port)
        return 1
    cls, desc = hit
    print(f"Detected: {desc}  [driver {cls.MODEL}]")


def cmd_read(a):
    model = a.model
    if not model:
        hit = detect(a.port, LOGS)
        if not hit:
            print("No known radio answered on", a.port)
            return 1
        model = hit[0].MODEL
        print(f"Detected: {hit[1]}", file=sys.stderr)
    cls, link, drv = open_driver(model, a.port, "read")
    try:
        img = drv.read(progress)
    finally:
        link.close()
    out = Path(a.out) if a.out else BACKUPS
    if out.suffix:
        out.parent.mkdir(parents=True, exist_ok=True)
        out.write_bytes(img.data)
        path = out
    else:
        path = img.save(out)
    print(f"read {len(img.data)} bytes, meta {img.meta}\nsaved {path}")
    print(fmt_channels(drv, drv.decode(img)))


def load_image(path: str, model: str) -> RadioImage:
    p = Path(path)
    if p.suffix.lower() == ".img":
        data, _ = chirp_img.read(p)
        return RadioImage(model, data)
    return RadioImage.load(p, model)


def cmd_show(a):
    cls = get_driver(a.model)
    drv = cls(None)
    print(fmt_channels(drv, drv.decode(load_image(a.image, cls.MODEL))))


def cmd_export_csv(a):
    cls = get_driver(a.model)
    chans = cls(None).decode(load_image(a.image, cls.MODEL))
    chirp_csv.save(Path(a.out), chans, cls.POWER_WATTS)
    print(f"wrote {sum(1 for c in chans if c)} channels to {a.out}")


def cmd_export_img(a):
    cls = get_driver(a.model)
    img = load_image(a.image, cls.MODEL)
    chirp_img.write(Path(a.out), img.data, getattr(cls, "CHIRP_RCLASS", cls.MODEL), cls.VENDOR,
                    getattr(cls, "CHIRP_MODEL", cls.MODEL))
    print(f"wrote CHIRP image {a.out}")


def cmd_copy(a):
    src_cls, dst_cls = get_driver(a.from_model), get_driver(a.to_model)
    src = src_cls(None).decode(load_image(a.from_image, src_cls.MODEL))
    dst_img = load_image(a.to_image, dst_cls.MODEL)
    dst_drv = dst_cls(None)
    dst = dst_drv.decode(dst_img)
    conv, notes = convert_channels(src, dst_cls, a.start, a.prefix)
    for n in notes:
        print("note:", n)
    merged = merge(dst, conv, dst_cls.CHANNELS)
    out_img = dst_drv.encode(merged, dst_img)
    Path(a.out).write_bytes(out_img.data)
    print(f"placed {len(conv)} channels at {a.start}..{a.start + len(conv) - 1}; wrote {a.out}")
    print(fmt_channels(dst_drv, conv))


def fmt_plan(plan) -> str:
    lines = [f"{'slot':>4} {'name':<12} {'MHz':>10} {'RXtone':>7} {'TXtone':>7} pwr  bw"]
    for c in plan.channels:
        if c.digital:
            tones = f"{'digital key ' + str(c.key):>15}"
        else:
            tones = f"{(c.rx_tone.label() if c.rx_tone else '-'):>7} {(c.tx_tone.label() if c.tx_tone else '-'):>7}"
        lines.append(f"{c.slot:>4} {c.name:<12} {mhz(c.rx_hz):>10} {tones} {c.power[:4]:<4} {'N' if c.narrow else 'W'}")
    return "\n".join(lines)


def resolve_plan(value: str):
    """(plan, where it came from): "file", "built-in" or "imported"."""
    path = Path(value)
    if path.is_file():
        return plans.load(path), "file"
    plan = plans.PlanStore(PLANS).get(value)
    return plan, "built-in" if plan.builtin else "imported"


def cmd_plan(a):
    try:
        return run_plan(a)
    except (KeyError, ValueError, OSError) as e:
        print(e.args[0] if isinstance(e, KeyError) and e.args else e, file=sys.stderr)
        return 1


def run_plan(a):
    if a.plan_cmd == "list":
        for p in plans.PlanStore(PLANS).list():
            print(f"{p.id:<20} {p.name:<34} {len(p.channels):>4} channels  v{p.revision}  {p.updated}  "
                  f"{'built-in' if p.builtin else 'imported'}{'  featured' if p.featured else ''}")
        return
    if a.plan_cmd == "from-image":
        cls = get_driver(a.model)
        chans = cls(None).decode(load_image(a.image, cls.MODEL))
        if a.version_of:
            plan = plans.next_version(resolve_plan(a.version_of)[0], chans, a.name, a.description)
        elif a.name:
            plan = plans.from_channels(chans, a.name, a.description)
        else:
            raise ValueError("give --name, or --version-of to make the next version of a plan")
        plans.loads(plans.dumps(plan))  # refuse here what loads would refuse later; nothing is written
        with open(a.out, "w", encoding="utf-8", newline="\n") as f:
            f.write(plans.dumps(plan))
        print(f"wrote {a.out}: {len(plan.channels)} channels")
        return
    plan, source = resolve_plan(a.plan if a.plan_cmd == "load" else a.plan_ref)
    if a.plan_cmd == "show":
        print(f"name: {plan.name}\nid: {plan.id}\nversion: {plan.revision}\nupdated: {plan.updated}")
        if plan.description:
            print(f"description: {plan.description}")
        print(fmt_plan(plan))
        return
    print(f"plan: {plan.name} ({plan.id}, version {plan.revision}, {plan.updated}, {source})")
    cls = get_driver(a.model)
    drv = cls(None)
    img = load_image(a.image, cls.MODEL)
    merged, fit, cleared = plans.apply(drv.decode(img), plan, cls, a.start, a.clear_rest)
    if fit.channels:
        Path(a.out).write_bytes(drv.encode(merged, img).data)
        print(fmt_channels(drv, fit.channels))
    for n in fit.notes:
        print("note:", n)
    for slot, reason in fit.dropped:
        print(f"not carried: slot {slot}: {reason}")
    if not fit.channels:
        print("nothing landed", file=sys.stderr)
        return 1
    if a.clear_rest:
        print(f"cleared {cleared} channels after the plan")
    print(f"wrote {a.out}")


def parse_range(text: str) -> list[int]:
    """'1-16,20,23-38' -> [1, 2, ..., 16, 20, 23, ..., 38]"""
    out = []
    for part in text.split(","):
        part = part.strip()
        if "-" in part:
            lo, hi = part.split("-", 1)
            out.extend(range(int(lo), int(hi) + 1))
        elif part:
            out.append(int(part))
    return out


def cmd_edit(a):
    """Bulk-edit, move or clear channels in an image file (no radio access)."""
    from .core.transfer import bulk_edit, move_channels
    cls = get_driver(a.model)
    drv = cls(None)
    img = load_image(a.image, cls.MODEL)
    chans = drv.decode(img)
    nums = parse_range(a.channels)
    kw = {}
    if a.scan:
        kw["skip"] = a.scan == "off"
    if a.power:
        kw["power"] = a.power
    if a.bandwidth:
        kw["narrow"] = a.bandwidth == "NFM"
    if a.rx_tone is not None:
        kw["rx_tone"] = Tone.parse(a.rx_tone)
    if a.tx_tone is not None:
        kw["tx_tone"] = Tone.parse(a.tx_tone)
    if a.rename:
        kw["name_prefix"] = a.rename
    if kw:
        chans = bulk_edit(chans, nums, **kw)
    if a.clear:
        for n in nums:
            if 1 <= n <= len(chans):
                chans[n - 1] = None
    if a.move_to:
        chans, notes = move_channels(chans, nums, a.move_to, cls.CHANNELS)
        for n in notes:
            print("note:", n)
    out = drv.encode(chans, img)
    Path(a.out).write_bytes(out.data)
    print(f"wrote {a.out}")
    print(fmt_channels(drv, [c for c in chans if c and (c.number in nums or a.move_to)]))


def cmd_lab(a):
    from .lab import finder, probe, replay, trace
    if a.lab_cmd == "probe":
        res = probe.probe(a.port, bauds=a.bauds, progress=progress, log_dir=LOGS)
        print(probe.report(res))
    elif a.lab_cmd == "assemble":
        img, blocks, how = replay.assemble_image(trace.exchanges(trace.load(Path(a.trace))))
        Path(a.out).write_bytes(img)
        print(f"{how}; wrote {a.out}")
    elif a.lab_cmd == "replay":
        session = trace.exchanges(trace.load(Path(a.trace)))
        if a.write_image:
            session = replay.split_sessions(session)["write"] or session
        link = SerialLink(a.port, a.baud)
        link.start_log(LOGS, "lab-replay")
        try:
            if a.write_image:
                sub = replay.substitute_from_image(Path(a.write_image).read_bytes())
                res = replay.replay(link, session, progress, strict=True, substitute=sub)
            else:
                res = replay.replay(link, session, progress)
        finally:
            link.close()
        print("ok" if res.ok else f"stopped: {res.error}", f"({len(res.mismatches)} replies differed)")
        if res.ok and not a.write_image:
            img, blocks, how = replay.assemble_image(res.exchanges)
            Path(a.out).write_bytes(img)
            print(f"{how}; wrote {a.out}")
    elif a.lab_cmd == "find":
        image = Path(a.image).read_bytes()
        known = []
        for item in a.ch or []:
            n, mhz_txt = item.split("=")
            known.append((int(n), int(round(float(mhz_txt) * 1e6))))
        if len(known) >= 2:
            for lay in finder.infer_layout(image, known)[:5]:
                print(lay.label())
        for n, hz in known:
            print(f"ch {n} {hz / 1e6:.5f} MHz at: " + ", ".join(h.label() for h in finder.find_freq(image, hz)[:8]))
        if a.tone:
            print(f"tone {a.tone} at: " + ", ".join(h.label() for h in finder.find_tone(image, Tone.parse(a.tone))[:12]))
    elif a.lab_cmd == "diff":
        x, y = Path(a.a).read_bytes(), Path(a.b).read_bytes()
        for d in finder.diff(x, y)[:60]:
            print(d.label())
    elif a.lab_cmd == "proxy":
        from .lab.proxy import SerialProxy
        import time
        px = SerialProxy(a.app_port, a.radio_port, a.baud, Path(a.out),
                         on_frame=lambda f: print(f"{f.d} {f.data.hex(' ')[:70]}"))
        px.start()
        print(f"proxy running: software port {a.app_port} <-> radio {a.radio_port} @ {a.baud}; Ctrl+C to stop")
        try:
            while px.running():
                time.sleep(0.2)
            if px.error:
                print("proxy error:", px.error)
        except KeyboardInterrupt:
            px.stop()
        print(f"trace saved to {a.out} ({len(px.frames)} frames)")


def cmd_watch(a):
    """Film the walkie's screen during a probe or a control run and report the screen changes; or --calibrate."""
    from .lab import watch
    if a.fps <= 0:
        print(f"--fps must be above 0, not {a.fps:g}", file=sys.stderr)
        return 2
    if a.no_probe and a.port_only:
        print("--no-probe and --port-only are two different control runs; pick one", file=sys.stderr)
        return 2
    if not a.port and not (a.no_probe or a.calibrate):
        print("watch needs --port COM<n> (or --no-probe for a control run without the radio being probed)", file=sys.stderr)
        return 2
    fixed, lock = None, False
    if a.fixed_exposure is not None:
        try:
            fixed = None if a.fixed_exposure == "current" else float(a.fixed_exposure)
        except ValueError:
            print(f"--fixed-exposure takes a number (e.g. -6) or nothing, not {a.fixed_exposure!r}", file=sys.stderr)
            return 2
        lock = fixed is None
    try:
        if a.calibrate:
            cal = watch.calibrate(a.camera, log_dir=LOGS, fixed_exposure=fixed, lock_exposure=lock)
            print()
            print(cal.report())
            return 0
        region = watch.parse_region(a.region) if a.region else None
        thresholds, source = None, ""
        if a.thresholds_from:
            thresholds, kept, dropped, events = watch.read_control_csv(a.thresholds_from)
            source = f"{a.thresholds_from} ({kept} quiet frames" + (
                f"; {dropped} dropped around {events} change(s) in that run)" if events else ")")
            print(f"thresholds from {source}")
        if a.pick_region:
            region = watch.pick_region(a.camera)
            if region:
                print(f"region picked; next time pass: --region {','.join(str(v) for v in region)}")
            else:
                print("no region drawn; watching the whole frame")
        w = watch.run(a.port, camera=a.camera, log_dir=LOGS, fps=a.fps, region=region, warmup=a.warmup,
                      seconds=a.seconds, no_probe=a.no_probe, port_only=a.port_only, latency=a.latency,
                      fixed_exposure=fixed, lock_exposure=lock, thresholds=thresholds,
                      thresholds_source=source, gap=a.gap)
    except (ValueError, OSError) as e:
        print(e, file=sys.stderr)
        return 2
    except watch.CameraError as e:
        print(e, file=sys.stderr)
        return 2
    print()
    print(w.report())
    return 1 if w.probe_error else 0


def cmd_write(a):
    cls, link, drv = open_driver(a.model, a.port, "write")
    img = load_image(a.image, cls.MODEL)
    try:
        if not a.yes:
            ans = input(f"Write {len(img.data)} bytes to {cls.MODEL} on {a.port}? [y/N] ")
            if ans.strip().lower() != "y":
                print("aborted")
                return 1
        drv.write(img, progress)
    finally:
        link.close()
    print("write complete")


def main(argv=None):
    p = argparse.ArgumentParser(prog="walkie", description="Walkie Programmer CLI")
    sub = p.add_subparsers(dest="cmd", required=True)
    sub.add_parser("ports").set_defaults(fn=cmd_ports)
    s = sub.add_parser("models", help="list every supported radio (native + CHIRP)")
    s.add_argument("--vendor")
    s.add_argument("--search")
    s.set_defaults(fn=cmd_models)
    s = sub.add_parser("chirp-update", help="check / update / rollback the embedded CHIRP library")
    s.add_argument("action", choices=["check", "update", "rollback"])
    s.set_defaults(fn=cmd_chirp_update)
    s = sub.add_parser("detect")
    s.add_argument("--port", required=True)
    s.set_defaults(fn=cmd_detect)
    s = sub.add_parser("read")
    s.add_argument("--port", required=True)
    s.add_argument("--model", help="omit to auto-detect")
    s.add_argument("--out", help="directory (default backups/) or a .bin path")
    s.set_defaults(fn=cmd_read)
    s = sub.add_parser("show")
    s.add_argument("--image", required=True)
    s.add_argument("--model", required=True)
    s.set_defaults(fn=cmd_show)
    s = sub.add_parser("export-csv")
    s.add_argument("--image", required=True)
    s.add_argument("--model", required=True)
    s.add_argument("--out", required=True)
    s.set_defaults(fn=cmd_export_csv)
    s = sub.add_parser("export-img")
    s.add_argument("--image", required=True)
    s.add_argument("--model", required=True)
    s.add_argument("--out", required=True)
    s.set_defaults(fn=cmd_export_img)
    s = sub.add_parser("copy")
    for name in ("--from-image", "--from-model", "--to-image", "--to-model", "--out"):
        s.add_argument(name, required=True)
    s.add_argument("--start", type=int, default=1)
    s.add_argument("--prefix", default="")
    s.set_defaults(fn=cmd_copy)
    s = sub.add_parser("edit", help="bulk edit / move / clear channels inside an image file")
    s.add_argument("--image", required=True)
    s.add_argument("--model", required=True)
    s.add_argument("--out", required=True)
    s.add_argument("--channels", required=True, help="e.g. 1-16 or 1,3,5-8")
    s.add_argument("--scan", choices=["on", "off"])
    s.add_argument("--power", choices=["high", "medium", "low"])
    s.add_argument("--bandwidth", choices=["FM", "NFM"])
    s.add_argument("--rx-tone")
    s.add_argument("--tx-tone")
    s.add_argument("--rename", help="name prefix, e.g. 888SD-")
    s.add_argument("--clear", action="store_true")
    s.add_argument("--move-to", type=int, help="move the channels so the first one lands here")
    s.set_defaults(fn=cmd_edit)
    lab = sub.add_parser("lab", help="Radio Lab: probe, capture, replay, find fields").add_subparsers(dest="lab_cmd", required=True)
    s = lab.add_parser("probe")
    s.add_argument("--port", required=True)
    s.add_argument("--bauds", type=int, nargs="*")
    s = lab.add_parser("assemble")
    s.add_argument("--trace", required=True)
    s.add_argument("--out", required=True)
    s = lab.add_parser("replay")
    s.add_argument("--port", required=True)
    s.add_argument("--trace", required=True)
    s.add_argument("--baud", type=int, default=9600)
    s.add_argument("--out", default="exports/replay.bin")
    s.add_argument("--write-image", help="replay the write session with payloads from this image")
    s = lab.add_parser("find")
    s.add_argument("--image", required=True)
    s.add_argument("--ch", nargs="+", action="extend", default=[], help="N=MHz, e.g. --ch 1=430.125 2=431.125")
    s.add_argument("--tone")
    s = lab.add_parser("diff")
    s.add_argument("a")
    s.add_argument("b")
    s = lab.add_parser("proxy")
    s.add_argument("--app-port", required=True)
    s.add_argument("--radio-port", required=True)
    s.add_argument("--baud", type=int, required=True)
    s.add_argument("--out", default="logs/capture.log")
    for name in ("probe", "assemble", "replay", "find", "diff", "proxy"):
        lab.choices[name].set_defaults(fn=cmd_lab)
    pl = sub.add_parser("plan", help="channel plans: list, show, load onto an image, or save an image as a plan").add_subparsers(dest="plan_cmd", required=True)
    pl.add_parser("list")
    s = pl.add_parser("show")
    s.add_argument("plan_ref", metavar="plan", help="a plan id or a .walkieplan file")
    s = pl.add_parser("load")
    s.add_argument("--plan", required=True, help="a plan id or a .walkieplan file")
    s.add_argument("--model", required=True)
    s.add_argument("--image", required=True)
    s.add_argument("--out", required=True)
    s.add_argument("--start", type=int, default=1)
    s.add_argument("--clear-rest", action="store_true", help="empty the channels after the plan")
    s = pl.add_parser("from-image")
    s.add_argument("--model", required=True)
    s.add_argument("--image", required=True)
    s.add_argument("--name", default="", help="the plan's name (required unless --version-of is given)")
    s.add_argument("--version-of", metavar="PLAN", help="make the next version of this plan (an id or a .walkieplan file)")
    s.add_argument("--description", default="")
    s.add_argument("--out", required=True)
    for name in ("list", "show", "load", "from-image"):
        pl.choices[name].set_defaults(fn=cmd_plan)
    s = sub.add_parser("watch", help="film the walkie's screen during a probe and report which handshakes changed it")
    s.add_argument("--port", help="the cable's COM port (not needed with --no-probe)")
    s.add_argument("--camera", type=int, default=0, help="camera index (default 0)")
    s.add_argument("--fps", type=float, default=10)
    s.add_argument("--region", help="x,y,w,h of the walkie's screen in the camera frame (default the whole frame)")
    s.add_argument("--pick-region", action="store_true", help="draw the region on one camera frame first")
    s.add_argument("--warmup", type=float, default=8.0, help="seconds to let the camera settle and measure its noise (the last 6 count)")
    s.add_argument("--thresholds-from", metavar="SCORES_CSV",
                   help="thresholds (p99.5) from the scores.csv of an UNTOUCHED --no-probe run of 90 s (not the power-cycle run)")
    s.add_argument("--gap", type=float, default=1.5, help="seconds the probe pauses between families, when it supports a pause")
    s.add_argument("--seconds", type=float, default=20.0, help="how long a --no-probe control run films (90 for the untouched one)")
    s.add_argument("--no-probe", action="store_true",
                   help="only film: untouched (for --thresholds-from and the spontaneous rate) or, in a separate run, power-cycle the "
                        "radio once to see a real change's score")
    s.add_argument("--port-only", action="store_true", help="open and close the port at the probe's cadence without sending a byte")
    s.add_argument("--calibrate", action="store_true", help="measure the camera's latency from full-screen flashes on this monitor")
    s.add_argument("--latency", type=float, default=0.0, help="seconds to subtract from every frame stamp (from --calibrate)")
    s.add_argument("--fixed-exposure", nargs="?", const="current", metavar="VALUE",
                   help="turn auto exposure off; at VALUE (DirectShow units, e.g. -6) or at the current exposure")
    s.set_defaults(fn=cmd_watch)
    s = sub.add_parser("write")
    s.add_argument("--port", required=True)
    s.add_argument("--model", required=True)
    s.add_argument("--image", required=True)
    s.add_argument("--yes", action="store_true")
    s.set_defaults(fn=cmd_write)
    a = p.parse_args(argv)
    return a.fn(a) or 0


if __name__ == "__main__":
    sys.exit(main())
