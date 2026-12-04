"""Radio Lab window: probe, capture, replay, find fields, build a driver spec."""
from __future__ import annotations

import threading
from pathlib import Path
from tkinter import BooleanVar, StringVar, Text, Toplevel, filedialog, messagebox, ttk
from typing import Callable, Optional

from ..core.channel import Tone
from ..core.driver import RadioImage
from ..core.link import SerialLink
from ..lab import declarative, finder, listen, probe, replay, trace
from ..lab.proxy import SerialProxy

from ..paths import APP_DIR as ROOT, EXPORTS, LOGS  # noqa: E402
from . import theme
from .widgets import FlowFrame, ScrollFrame

SPECS = declarative.SPEC_DIR

LISTEN_HELP = ("Press Listen, then switch the radio off and on again while the status line counts down. Press PTT or "
               "turn the knob only if you are told to. The app sends nothing to the radio; it only records what the radio "
               "sends, about 8 seconds per baud rate.")

COM0COM_HELP = (
    "Capture records the factory software's traffic through a virtual COM port pair (com0com).\n"
    "On this PC the pair is COM10 <-> COM11 (both show as 'com0com' in Device Manager).\n"
    "1. In the factory software choose COM10 as its port.\n"
    "2. Here: software port = COM11 (the proxy end), radio port = the real cable (COM6),\n"
    "   baud = the rate the Probe found. Press Start, run Read (and Write) in the factory\n"
    "   software, then Stop. Every byte is saved to the trace file.\n"
    "3. Use the trace in Replay to back up the radio, and in Build driver to make a driver.\n"
    "If the pair is missing: install com0com from https://sourceforge.net/projects/com0com/ and run\n"
    "  setupc.exe preinstall, then setupc.exe install PortName=COM10,EmuBR=yes PortName=COM11,EmuBR=yes"
)


class LogBox(Text):
    def __init__(self, master, height=10, **kw):
        super().__init__(master, height=height, wrap="none", state="disabled", **kw)

    def say(self, line: str):
        self.configure(state="normal")
        self.insert("end", line + "\n")
        self.see("end")
        self.configure(state="disabled")
        self.update_idletasks()

    def clear(self):
        self.configure(state="normal")
        self.delete("1.0", "end")
        self.configure(state="disabled")


class RadioLabWindow(Toplevel):
    def __init__(self, app):
        super().__init__(app)
        theme.paint(self)
        self.app = app
        self.title("Radio Lab")
        self.geometry("980x720")
        self.minsize(520, 380)
        nb = ttk.Notebook(self)
        nb.pack(fill="both", expand=True, padx=8, pady=8)
        self.proxy: Optional[SerialProxy] = None
        self.image_a: Optional[bytes] = None
        self.image_b: Optional[bytes] = None
        self.layout: Optional[finder.Layout] = None
        self._build_probe(nb)
        self._build_listen(nb)
        self._build_capture(nb)
        self._build_replay(nb)
        self._build_find(nb)
        self._build_spec(nb)
        self.protocol("WM_DELETE_WINDOW", self._close)

    @staticmethod
    def _wrap_to(frame):
        """Make the description label(s) at the top of a tab wrap to the tab's width."""
        labels = [w for w in frame.winfo_children() if isinstance(w, ttk.Label)]
        if labels:
            lbl = labels[-1]
            frame.bind("<Configure>", lambda e, lab=lbl: lab.configure(wraplength=max(200, e.width - 24)), add=True)

    @staticmethod
    def _adopt_flows(frame):
        for w in frame.winfo_children():
            if isinstance(w, FlowFrame):
                w.adopt()

    def _close(self):
        if self.proxy and self.proxy.running():
            self.proxy.stop()
        self.destroy()

    def _bg(self, fn: Callable, done: Callable):
        def worker():
            try:
                r = fn()
            except Exception as e:  # noqa: BLE001
                r = e
            self.after(0, lambda: done(r))
        threading.Thread(target=worker, daemon=True).start()

    def port(self) -> str:
        return self.app.port.get()

    # ------------------------------------------------------------ probe
    def _build_probe(self, nb):
        f = ttk.Frame(nb, padding=8)
        nb.add(f, text="Probe")
        ttk.Label(f, text="Sends every known handshake (CHIRP families, Baofeng GMSK, UV-5R, UV-17 Pro, Retevis, "
                          "Quansheng…) at each common baud rate and shows what the radio answers. Read-only.",
                  wraplength=900, justify="left").pack(anchor="w")
        self._wrap_to(f)
        bar = FlowFrame(f)
        bar.pack(fill="x", pady=6)
        self.probe_btn = ttk.Button(bar, text="Run probe on " + (self.port() or "(no port)"), command=self.run_probe)
        self.probe_btn.pack(side="left")
        self.probe_status = StringVar(value="")
        ttk.Label(bar, textvariable=self.probe_status).pack(side="left", padx=10)
        self.probe_log = LogBox(f, height=30)
        self.probe_log.pack(fill="both", expand=True)
        self._adopt_flows(f)

    def run_probe(self):
        port = self.port()
        if not port:
            return messagebox.showerror("Probe", "Pick the port in the main window first.", parent=self)
        self.probe_btn.state(["disabled"])
        self.probe_log.clear()
        self.probe_log.say(f"Probing {port}… (about a minute)")

        def prog(cur, total, msg):
            self.after(0, lambda: self.probe_status.set(f"{cur}/{total} {msg[:60]}"))

        def done(r):
            self.probe_btn.state(["!disabled"])
            self.probe_status.set("")
            if isinstance(r, Exception):
                return self.probe_log.say(f"probe failed: {r}")
            for line in probe.report(r).splitlines():
                self.probe_log.say(line)
            self.probe_log.say("")
            self.probe_log.say("Silent handshakes:")
            for res in r:
                if not res.answered:
                    self.probe_log.say("  " + res.summary())

        self._bg(lambda: probe.probe(port, progress=prog, log_dir=LOGS), done)

    # ------------------------------------------------------------ listen
    def _build_listen(self, nb):
        f = ttk.Frame(nb, padding=8)
        nb.add(f, text="Listen")
        ttk.Label(f, text=LISTEN_HELP, wraplength=900, justify="left").pack(anchor="w")
        self._wrap_to(f)
        bar = FlowFrame(f)
        bar.pack(fill="x", pady=6)
        self.listen_btn = ttk.Button(bar, text="Listen on " + (self.port() or "(no port)"), command=self.run_listen)
        self.listen_btn.pack(side="left")
        self.listen_status = StringVar(value="")
        ttk.Label(bar, textvariable=self.listen_status).pack(side="left", padx=10)
        self.listen_log = LogBox(f, height=30)
        self.listen_log.pack(fill="both", expand=True)
        self._adopt_flows(f)

    def run_listen(self):
        port = self.port()
        if not port:
            return messagebox.showerror("Listen", "Pick the port in the main window first.", parent=self)
        self.listen_btn.state(["disabled"])
        self.listen_log.clear()
        self.listen_log.say(f"Listening on {port}, about 8 seconds per baud rate. Watch the line next to the button.")

        def prog(cur, total, msg):
            self.after(0, lambda: self.listen_status.set(f"{cur}/{total} {msg}"))

        def done(r):
            self.listen_btn.state(["!disabled"])
            self.listen_status.set("")
            if isinstance(r, Exception):
                return self.listen_log.say(f"listen failed: {r}")
            for line in listen.report(r).splitlines():
                self.listen_log.say(line)

        self._bg(lambda: listen.listen_port(port, progress=prog, log_dir=LOGS), done)

    # ------------------------------------------------------------ capture
    def _build_capture(self, nb):
        f = ttk.Frame(nb, padding=8)
        nb.add(f, text="Capture")
        ttk.Label(f, text=COM0COM_HELP, justify="left", wraplength=900).pack(anchor="w")
        self._wrap_to(f)
        row = FlowFrame(f)
        row.pack(fill="x", pady=8)
        self.cap_app = StringVar(value=self._com0com_proxy_port() or "COM11")
        self.cap_radio = StringVar(value=self.port() or "COM6")
        self.cap_baud = StringVar(value="9600")
        self.cap_out = StringVar(value=str(LOGS / "capture.log"))
        for label, var, w in (("Software port (proxy side of the pair)", self.cap_app, 8),
                              ("Radio port (real cable)", self.cap_radio, 8), ("Baud", self.cap_baud, 8)):
            ttk.Label(row, text=label).pack(side="left", padx=(0, 4))
            ttk.Entry(row, textvariable=var, width=w).pack(side="left", padx=(0, 12))
        row2 = FlowFrame(f)
        row2.pack(fill="x")
        ttk.Label(row2, text="Trace file").pack(side="left")
        ttk.Entry(row2, textvariable=self.cap_out, width=70).pack(side="left", padx=4)
        self.cap_btn = ttk.Button(row2, text="Start capture", command=self.toggle_capture)
        self.cap_btn.pack(side="left", padx=6)
        self.cap_log = LogBox(f, height=22)
        self.cap_log.pack(fill="both", expand=True, pady=6)
        self._adopt_flows(f)

    @staticmethod
    def _com0com_proxy_port() -> Optional[str]:
        """Second port of the installed com0com pair (CNCB*), where the proxy listens."""
        try:
            from serial.tools import list_ports
            pair = sorted(p.device for p in list_ports.comports() if "com0com" in (p.description or "").lower())
            return pair[-1] if len(pair) >= 2 else None
        except Exception:
            return None

    def toggle_capture(self):
        if self.proxy and self.proxy.running():
            self.proxy.stop()
            self.cap_log.say(f"stopped; {len(self.proxy.frames)} frames saved to {self.cap_out.get()}")
            self.cap_btn.configure(text="Start capture")
            self.replay_trace.set(self.cap_out.get())
            return
        try:
            baud = int(self.cap_baud.get())
        except ValueError:
            return messagebox.showerror("Capture", "Baud must be a number", parent=self)
        self.proxy = SerialProxy(self.cap_app.get(), self.cap_radio.get(), baud, Path(self.cap_out.get()),
                                 on_frame=lambda fr: self.after(0, self.cap_log.say, f"{fr.d} {fr.data.hex(' ')[:90]}"))
        self.proxy.start()
        self.after(400, self._capture_started)

    def _capture_started(self):
        if self.proxy.error:
            self.cap_log.say("could not start: " + self.proxy.error)
            self.cap_log.say("Is com0com installed and is the pair's other port given above?")
        else:
            self.cap_log.say("capturing… now use the factory software. Press Stop when finished.")
            self.cap_btn.configure(text="Stop capture")

    # ------------------------------------------------------------ replay
    def _build_replay(self, nb):
        f = ttk.Frame(nb, padding=8)
        nb.add(f, text="Replay")
        ttk.Label(f, text="Replays a recorded read session on the radio and saves the replies as an image "
                          "(a backup of any radio whose factory software works). Also assembles an image "
                          "straight from a trace without touching the radio.", wraplength=900, justify="left").pack(anchor="w")
        self._wrap_to(f)
        row = FlowFrame(f)
        row.pack(fill="x", pady=6)
        self.replay_trace = StringVar(value="")
        ttk.Label(row, text="Trace").pack(side="left")
        ttk.Entry(row, textvariable=self.replay_trace, width=60).pack(side="left", padx=4)
        ttk.Button(row, text="Browse…", command=lambda: self._browse(self.replay_trace, [("Traces", "*.log *.txt")])).pack(side="left")
        self.replay_baud = StringVar(value="9600")
        ttk.Label(row, text="Baud").pack(side="left", padx=(12, 4))
        ttk.Entry(row, textvariable=self.replay_baud, width=8).pack(side="left")
        row2 = FlowFrame(f)
        row2.pack(fill="x")
        ttk.Button(row2, text="Assemble image from trace (no radio)", command=self.assemble).pack(side="left")
        ttk.Button(row2, text="Replay read on radio → backup", command=self.replay_read).pack(side="left", padx=6)
        ttk.Button(row2, text="Restore: replay write with an image…", command=self.replay_write).pack(side="left")
        self.replay_log = LogBox(f, height=24)
        self.replay_log.pack(fill="both", expand=True, pady=6)
        self._adopt_flows(f)

    def _browse(self, var: StringVar, types):
        p = filedialog.askopenfilename(filetypes=types, parent=self)
        if p:
            var.set(p)

    def _session(self):
        p = self.replay_trace.get().strip()
        if not p or not Path(p).exists():
            messagebox.showerror("Replay", "Choose a trace file first.", parent=self)
            return None
        return trace.exchanges(trace.load(Path(p)))

    def assemble(self):
        session = self._session()
        if session is None:
            return
        img, blocks, how = replay.assemble_image(session)
        out = EXPORTS / (Path(self.replay_trace.get()).stem + "-assembled.bin")
        EXPORTS.mkdir(exist_ok=True)
        out.write_bytes(img)
        self.replay_log.say(f"{how}; saved {out}")
        self.image_a = img
        self.find_a.set(str(out))

    def replay_read(self):
        session = self._session()
        if session is None:
            return
        session = replay.split_sessions(session)["read"] or session
        port, baud = self.port(), int(self.replay_baud.get() or 9600)
        self.replay_log.say(f"replaying {len(session)} exchanges on {port} @ {baud}…")

        def job():
            link = SerialLink(port, baud)
            link.start_log(LOGS, "lab-replay")
            try:
                res = replay.replay(link, session, lambda c, t, m: None)
            finally:
                link.close()
            return res

        def done(res):
            if isinstance(res, Exception):
                return self.replay_log.say(f"failed: {res}")
            if not res.ok:
                return self.replay_log.say(f"stopped: {res.error}")
            img, blocks, how = replay.assemble_image(res.exchanges)
            out = ROOT / "backups" / f"lab-replay-{Path(self.replay_trace.get()).stem}.bin"
            out.write_bytes(img)
            self.replay_log.say(f"ok ({len(res.mismatches)} replies differed from the recording, normal for data); {how}")
            self.replay_log.say(f"backup saved: {out}")
            self.image_a = img
            self.find_a.set(str(out))

        self._bg(job, done)

    def replay_write(self):
        session = self._session()
        if session is None:
            return
        wsession = replay.split_sessions(session)["write"]
        if not wsession:
            return self.replay_log.say("this trace has no write session (no 'W addr len data' frames)")
        p = filedialog.askopenfilename(title="Image to write", filetypes=[("Image", "*.bin")], parent=self)
        if not p:
            return
        image = Path(p).read_bytes()
        n = len(replay.write_blocks(wsession))
        if not messagebox.askyesno("Restore", f"Replay {len(wsession)} frames including {n} write blocks with data from "
                                              f"{Path(p).name} to the radio on {self.port()}?", parent=self):
            return
        port, baud = self.port(), int(self.replay_baud.get() or 9600)

        def job():
            link = SerialLink(port, baud)
            link.start_log(LOGS, "lab-restore")
            try:
                return replay.replay(link, wsession, lambda c, t, m: None, strict=True,
                                     substitute=replay.substitute_from_image(image))
            finally:
                link.close()

        self._bg(job, lambda r: self.replay_log.say(
            f"failed: {r}" if isinstance(r, Exception) else ("write replay complete" if r.ok else f"stopped: {r.error}")))

    # ------------------------------------------------------------ find
    def _build_find(self, nb):
        f = ttk.Frame(nb, padding=8)
        nb.add(f, text="Find fields")
        ttk.Label(f, text="Image A is the radio as read. Tell the lab two or more channel frequencies you know are "
                          "on the radio and it finds the channel table. Read the radio again after changing one "
                          "setting and load it as image B to see which bytes changed.", wraplength=900, justify="left").pack(anchor="w")
        self._wrap_to(f)
        row = FlowFrame(f)
        row.pack(fill="x", pady=6)
        self.find_a, self.find_b = StringVar(), StringVar()
        ttk.Label(row, text="Image A").pack(side="left")
        ttk.Entry(row, textvariable=self.find_a, width=46).pack(side="left", padx=4)
        ttk.Button(row, text="…", width=3, command=lambda: self._browse(self.find_a, [("Image", "*.bin *.img")])).pack(side="left")
        ttk.Label(row, text="Image B").pack(side="left", padx=(12, 0))
        ttk.Entry(row, textvariable=self.find_b, width=46).pack(side="left", padx=4)
        ttk.Button(row, text="…", width=3, command=lambda: self._browse(self.find_b, [("Image", "*.bin *.img")])).pack(side="left")
        row2 = FlowFrame(f)
        row2.pack(fill="x")
        ttk.Label(row2, text="Known channels (N=MHz, comma separated)").pack(side="left")
        self.known = StringVar(value="1=430.125, 2=431.125")
        ttk.Entry(row2, textvariable=self.known, width=40).pack(side="left", padx=4)
        ttk.Label(row2, text="Tone").pack(side="left", padx=(12, 0))
        self.known_tone = StringVar(value="67.0")
        ttk.Entry(row2, textvariable=self.known_tone, width=8).pack(side="left", padx=4)
        ttk.Button(row2, text="Find", command=self.find).pack(side="left", padx=6)
        ttk.Button(row2, text="Diff A vs B", command=self.do_diff).pack(side="left")
        self.find_log = LogBox(f, height=24)
        self.find_log.pack(fill="both", expand=True, pady=6)
        self._adopt_flows(f)

    def _load_image(self, var: StringVar) -> Optional[bytes]:
        p = var.get().strip()
        if not p or not Path(p).exists():
            return None
        data = Path(p).read_bytes()
        if p.lower().endswith(".img"):
            from ..formats import chirp_img
            data = chirp_img.read(Path(p))[0]
        return data

    def find(self):
        img = self._load_image(self.find_a)
        if img is None:
            return messagebox.showerror("Find", "Load image A first (Replay tab makes one).", parent=self)
        self.image_a = img
        known = []
        try:
            for item in self.known.get().split(","):
                if "=" in item:
                    n, mhz = item.split("=")
                    known.append((int(n), int(round(float(mhz) * 1e6))))
        except ValueError:
            return messagebox.showerror("Find", "Known channels must look like 1=430.125, 2=431.125", parent=self)
        self.find_log.say(f"image {len(img)} bytes")
        for n, hz in known:
            hits = finder.find_freq(img, hz)
            self.find_log.say(f"ch {n} = {hz / 1e6:.5f} MHz found at: " + (", ".join(h.label() for h in hits[:8]) or "nowhere"))
        if len(known) >= 2:
            layouts = finder.infer_layout(img, known)
            if layouts:
                self.layout = layouts[0]
                self.find_log.say("Best channel layout: " + layouts[0].label())
                for lay in layouts[1:4]:
                    self.find_log.say("  also possible: " + lay.label())
                self._fill_spec_from_layout(layouts[0])
            else:
                self.find_log.say("no consistent layout; try different channels or units")
        t = Tone.parse(self.known_tone.get()) if self.known_tone.get().strip() else None
        if t and self.layout:
            lo = self.layout.base
            hi = lo + self.layout.stride
            hits = finder.find_tone(img, t, within=(lo, hi))
            self.find_log.say(f"tone {t.label()} inside channel 1's record at: " +
                              (", ".join(f"record offset {h.offset - lo} ({h.enc})" for h in hits) or "not found"))
            if hits:
                self.spec_vars["rx_tone_offset"].set(str(hits[0].offset - lo))
                self.spec_vars["tone_enc"].set(hits[0].enc)
                if len(hits) > 1:
                    self.spec_vars["tx_tone_offset"].set(str(hits[1].offset - lo))

    def do_diff(self):
        a, b = self._load_image(self.find_a), self._load_image(self.find_b)
        if a is None or b is None:
            return messagebox.showerror("Diff", "Load both images.", parent=self)
        ranges = finder.diff(a, b)
        self.find_log.say(f"{len(ranges)} changed ranges:")
        for r in ranges[:80]:
            extra = ""
            if self.layout:
                rel = finder.channel_field_offset(self.layout, r.start)
                ch = (r.start - self.layout.base) // self.layout.stride + 1
                if rel is not None and 1 <= ch <= 2000:
                    extra = f"   (channel {ch}, record offset {rel})"
            self.find_log.say("  " + r.label() + extra)
        for off, mask, x, y in finder.changed_bits(a, b)[:20]:
            bits = [i for i in range(8) if mask & (1 << i)]
            self.find_log.say(f"  byte 0x{off:04x}: bits {bits} changed ({x:02x} -> {y:02x})")

    # ------------------------------------------------------------ spec
    def _build_spec(self, nb):
        f = ttk.Frame(nb, padding=8)
        nb.add(f, text="Build driver")
        ttk.Label(f, text="Fill in what the lab found (offsets are inside one channel record) and save. "
                          "The radio then appears in the main window as 'Lab: <name>' with read via replay, "
                          "editing, and write via the recorded write session.", wraplength=900, justify="left").pack(anchor="w")
        self._wrap_to(f)
        sf = ScrollFrame(f)
        sf.pack(fill="both", expand=True, pady=6)
        g = sf.inner
        self.spec_vars = {k: StringVar(value=v) for k, v in {
            "name": "", "vendor": "", "model": "", "baud": "9600", "read_trace": "", "write_trace": "",
            "count": "16", "base": "16", "stride": "16", "rx_offset": "0", "rx_nbytes": "4", "rx_enc": "bcd_le",
            "rx_unit": "10", "tx_offset": "4", "rx_tone_offset": "", "tx_tone_offset": "", "tone_enc": "tone888",
            "flags_offset": "", "high_power_bit": "", "narrow_bit": "", "skip_bit": "", "name_offset": "",
            "name_length": "", "band_lo": "400", "band_hi": "480",
        }.items()}
        self.skip_means_scan = BooleanVar(value=False)
        fields = [("Name", "name"), ("Vendor", "vendor"), ("Model", "model"), ("Baud", "baud"),
                  ("Read trace", "read_trace"), ("Write trace (optional)", "write_trace"),
                  ("Channel count", "count"), ("Table base (bytes)", "base"), ("Record stride", "stride"),
                  ("RX offset", "rx_offset"), ("RX bytes", "rx_nbytes"), ("RX encoding", "rx_enc"), ("RX unit Hz", "rx_unit"),
                  ("TX offset (blank = same as RX)", "tx_offset"), ("RX tone offset", "rx_tone_offset"),
                  ("TX tone offset", "tx_tone_offset"), ("Tone encoding", "tone_enc"), ("Flags byte offset", "flags_offset"),
                  ("High-power bit", "high_power_bit"), ("Narrow bit", "narrow_bit"), ("Skip bit", "skip_bit"),
                  ("Name offset", "name_offset"), ("Name length", "name_length"), ("Band low MHz", "band_lo"), ("Band high MHz", "band_hi")]
        for i, (label, key) in enumerate(fields):
            r, c = divmod(i, 3)
            ttk.Label(g, text=label).grid(row=r, column=c * 2, sticky="w", padx=(0, 4), pady=2)
            ttk.Entry(g, textvariable=self.spec_vars[key], width=26).grid(row=r, column=c * 2 + 1, sticky="w", padx=(0, 14), pady=2)
        ttk.Checkbutton(g, text="skip bit set means 'included in scan'", variable=self.skip_means_scan).grid(
            row=len(fields) // 3 + 1, column=0, columnspan=3, sticky="w")
        bar = FlowFrame(f)
        bar.pack(fill="x", pady=6)
        ttk.Button(bar, text="Preview decode of image A", command=self.preview_spec).pack(side="left")
        ttk.Button(bar, text="Save driver", command=self.save_spec).pack(side="left", padx=6)
        self.spec_log = LogBox(f, height=14)
        self.spec_log.pack(fill="both", expand=True)
        self._adopt_flows(f)

    def _fill_spec_from_layout(self, lay: finder.Layout):
        v = self.spec_vars
        v["base"].set(str(lay.base))
        v["stride"].set(str(lay.stride))
        v["rx_enc"].set(lay.enc)
        v["rx_unit"].set(str(lay.unit))
        v["rx_nbytes"].set(str(lay.nbytes))
        v["rx_offset"].set("0")
        if not v["tx_offset"].get():
            v["tx_offset"].set(str(lay.nbytes))
        if not v["read_trace"].get():
            v["read_trace"].set(self.replay_trace.get())
        if not v["baud"].get():
            v["baud"].set(self.replay_baud.get())

    def _spec(self) -> dict:
        v = {k: s.get().strip() for k, s in self.spec_vars.items()}
        if not v["name"]:
            raise ValueError("give the driver a name")
        ch = {"count": int(v["count"]), "base": int(v["base"]), "stride": int(v["stride"]),
              "rx": {"offset": int(v["rx_offset"]), "nbytes": int(v["rx_nbytes"]), "enc": v["rx_enc"], "unit": int(v["rx_unit"])}}
        if v["tx_offset"]:
            ch["tx"] = {"offset": int(v["tx_offset"]), "nbytes": int(v["rx_nbytes"]), "enc": v["rx_enc"], "unit": int(v["rx_unit"])}
        if v["rx_tone_offset"]:
            ch["rx_tone"] = {"offset": int(v["rx_tone_offset"]), "enc": v["tone_enc"]}
        if v["tx_tone_offset"]:
            ch["tx_tone"] = {"offset": int(v["tx_tone_offset"]), "enc": v["tone_enc"]}
        if v["flags_offset"]:
            fl = {"offset": int(v["flags_offset"]), "skip_means_scan": self.skip_means_scan.get()}
            for key, bit in (("high_power", "high_power_bit"), ("narrow", "narrow_bit"), ("skip", "skip_bit")):
                if v[bit]:
                    fl[key] = int(v[bit])
            ch["flags"] = fl
        if v["name_offset"] and v["name_length"]:
            ch["name"] = {"offset": int(v["name_offset"]), "length": int(v["name_length"]), "pad": 255}
        spec = {"name": v["name"], "vendor": v["vendor"] or "Lab", "model": v["model"] or v["name"],
                "baud": int(v["baud"] or 9600), "read_trace": v["read_trace"], "channels": ch,
                "bands": [[int(float(v["band_lo"]) * 1e6), int(float(v["band_hi"]) * 1e6)]]}
        if v["write_trace"]:
            spec["write_trace"] = v["write_trace"]
        if self.image_a:
            spec["image_size"] = len(self.image_a)
        return spec

    def preview_spec(self):
        img = self._load_image(self.find_a)
        if img is None:
            return messagebox.showerror("Preview", "Load image A on the Find tab first.", parent=self)
        try:
            D = declarative.make_driver(self._spec())
            chans = D(None).decode(RadioImage("lab", img))
        except Exception as e:  # noqa: BLE001
            return self.spec_log.say(f"cannot decode: {e}")
        self.spec_log.clear()
        for ch in chans:
            if ch:
                self.spec_log.say(f"{ch.number:>3} {ch.rx_hz / 1e6:>10.5f} {ch.tx_hz / 1e6:>10.5f} "
                                  f"{(ch.rx_tone.label() if ch.rx_tone else '-'):>7} {(ch.tx_tone.label() if ch.tx_tone else '-'):>7} "
                                  f"{ch.power:<5} {'NFM' if ch.narrow else 'FM'} {'skip' if ch.skip else ''} {ch.name}")
        self.spec_log.say(f"{sum(1 for c in chans if c)} channels decoded")

    def save_spec(self):
        try:
            spec = self._spec()
        except ValueError as e:
            return messagebox.showerror("Save", str(e), parent=self)
        if not spec.get("read_trace"):
            return messagebox.showerror("Save", "A read trace is required (Replay tab).", parent=self)
        SPECS.mkdir(exist_ok=True)
        path = SPECS / ("".join(c for c in spec["name"] if c.isalnum() or c in "-_") + ".json")
        for key in ("read_trace", "write_trace"):
            if spec.get(key):
                src = Path(spec[key])
                if src.exists() and src.parent != SPECS:
                    dst = SPECS / src.name
                    dst.write_bytes(src.read_bytes())
                    spec[key] = dst.name
        declarative.save_spec(path, spec)
        self.spec_log.say(f"saved {path}. Restart the main window (or press Detect) to see 'Lab: {spec['name']}'.")
        self.app.refresh_models()
