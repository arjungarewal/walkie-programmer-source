"""Walkie Programmer desktop window (Tkinter, no extra dependencies).

Run:  python -m walkie_programmer.ui.app
"""
from __future__ import annotations

import queue
import sys
import threading
import traceback
from pathlib import Path
from tkinter import BooleanVar, StringVar, Tk, Toplevel, filedialog, messagebox, ttk
from typing import Callable, Optional, Type

from ..core.channel import Channel, Tone, mhz
from ..core import messages
from ..core.detect import Found, find_radio
from ..core.driver import RadioDriver, RadioError, RadioImage
from ..core.errors import UserError
from ..core.link import LinkError, OneLog, SerialLink
from ..core.registry import (DRIVERS, chirp_installed, detecting_drivers, drivers_for_vendor, get_driver, is_native,
                             list_ports, vendors)
from ..core.readflow import read_after_search
from ..core.writeflow import write_with_verify
from ..core.transfer import bulk_edit, convert_channels, first_free_channel, merge, move_channels
from ..formats import chirp_csv, chirp_img, project

from ..paths import BACKUPS, LOGS  # noqa: E402
from . import theme
from .widgets import FlowFrame

AUTO = "Auto-detect"
NATIVE = "Walkie drivers"

COLUMNS = [("ch", "Ch", 40), ("name", "Name", 110), ("rx", "RX MHz", 90), ("tx", "TX MHz", 90),
           ("rxt", "RX tone", 70), ("txt", "TX tone", 70), ("pwr", "Power", 60), ("bw", "BW", 40),
           ("skip", "Skip", 40), ("notes", "Notes", 220)]


def row_values(ch: Optional[Channel], number: int) -> tuple:
    if ch is None:
        return (number, "", "", "", "", "", "", "", "", "")
    notes = []
    if ch.extras.get("digital"):
        notes.append(f"GMSK digital, key {ch.extras.get('key')}")
    if ch.tx_inhibit:
        notes.append("TX inhibited")
    if ch.extras.get("comment"):
        notes.append(ch.extras["comment"])
    return (ch.number, ch.name, mhz(ch.rx_hz), mhz(ch.tx_hz),
            ch.rx_tone.label() if ch.rx_tone else "", ch.tx_tone.label() if ch.tx_tone else "",
            ch.power, "NFM" if ch.narrow else "FM", "S" if ch.skip else "", "; ".join(notes))


class RadioTab(ttk.Frame):
    """One open radio: driver class, its image (if any) and the channel list."""

    def __init__(self, master, driver_cls: Type[RadioDriver], image: Optional[RadioImage],
                 channels: Optional[list[Optional[Channel]]] = None, source: str = ""):
        super().__init__(master)
        self.driver_cls = driver_cls
        self.image = image
        self.source = source
        if channels is None:
            channels = driver_cls(None).decode(image) if image else [None] * driver_cls.CHANNELS
        self.channels: list[Optional[Channel]] = list(channels) + [None] * (driver_cls.CHANNELS - len(channels))
        self.dirty = False

        self.tree = ttk.Treeview(self, columns=[c[0] for c in COLUMNS], show="headings", selectmode="extended")
        for key, title, width in COLUMNS:
            self.tree.heading(key, text=title)
            self.tree.column(key, width=width, minwidth=width, anchor="w", stretch=(key in ("name", "notes")))
        vs = ttk.Scrollbar(self, orient="vertical", command=self.tree.yview)
        hs = ttk.Scrollbar(self, orient="horizontal", command=self.tree.xview)
        self.tree.configure(yscrollcommand=vs.set, xscrollcommand=hs.set)
        self.tree.grid(row=0, column=0, sticky="nsew")
        vs.grid(row=0, column=1, sticky="ns")
        hs.grid(row=1, column=0, sticky="ew")
        self.rowconfigure(0, weight=1)
        self.columnconfigure(0, weight=1)
        theme.stripe(self.tree)
        self.tree.bind("<Double-1>", lambda e: self.edit_selected())
        self.tree.bind("<Delete>", lambda e: self.clear_selected())
        self.refresh()

    def title(self) -> str:
        return f"{self.driver_cls.MODEL.split(' (')[0]}{' *' if self.dirty else ''}"

    def refresh(self) -> None:
        self.tree.delete(*self.tree.get_children())
        for i, ch in enumerate(self.channels):
            # for 1000-channel radios only list used channels plus a tail of 32 empties
            if ch is None and len(self.channels) > 64 and i >= self.last_used() + 32:
                break
            tags = ("odd" if i % 2 else "even",) + (("empty",) if ch is None else ())
            self.tree.insert("", "end", iid=str(i + 1), values=row_values(ch, i + 1), tags=tags)

    def last_used(self) -> int:
        used = [i for i, c in enumerate(self.channels) if c is not None]
        return used[-1] if used else 0

    def selected_numbers(self) -> list[int]:
        return [int(i) for i in self.tree.selection()]

    def set_channel(self, number: int, ch: Optional[Channel]) -> None:
        self.channels[number - 1] = ch
        self.dirty = True
        if self.tree.exists(str(number)):
            tags = ("odd" if (number - 1) % 2 else "even",) + (("empty",) if ch is None else ())
            self.tree.item(str(number), values=row_values(ch, number), tags=tags)
        else:
            self.refresh()
        self.event_generate("<<Changed>>")

    def clear_selected(self) -> None:
        for n in self.selected_numbers():
            self.set_channel(n, None)

    def edit_selected(self) -> None:
        nums = self.selected_numbers()
        if not nums:
            return
        n = nums[0]
        ChannelEditor(self, self.driver_cls, n, self.channels[n - 1],
                      on_save=lambda ch: self.set_channel(n, ch))


class ChannelEditor(Toplevel):
    def __init__(self, master, driver_cls: Type[RadioDriver], number: int, ch: Optional[Channel],
                 on_save: Callable[[Optional[Channel]], None]):
        super().__init__(master)
        theme.paint(self)
        self.title(f"Channel {number} — {driver_cls.MODEL}")
        self.resizable(False, False)
        self.driver_cls, self.number, self.orig, self.on_save = driver_cls, number, ch, on_save
        f = ttk.Frame(self, padding=12)
        f.grid(sticky="nsew")
        self.v = {
            "name": StringVar(value=ch.name if ch else ""),
            "rx": StringVar(value=mhz(ch.rx_hz) if ch else ""),
            "tx": StringVar(value=mhz(ch.tx_hz) if ch else ""),
            "rxt": StringVar(value=ch.rx_tone.label() if ch and ch.rx_tone else ""),
            "txt": StringVar(value=ch.tx_tone.label() if ch and ch.tx_tone else ""),
            "pwr": StringVar(value=ch.power if ch else "high"),
            "bw": StringVar(value="NFM" if ch and ch.narrow else "FM"),
        }
        self.skip = BooleanVar(value=bool(ch and ch.skip))
        self.txinh = BooleanVar(value=bool(ch and ch.tx_inhibit))
        rows = [("Name", "name"), ("RX MHz", "rx"), ("TX MHz (blank = same as RX)", "tx"),
                ("RX tone (67.0 or D023N, blank = none)", "rxt"), ("TX tone", "txt")]
        r = 0
        for label, key in rows:
            ttk.Label(f, text=label).grid(row=r, column=0, sticky="w", pady=2)
            e = ttk.Entry(f, textvariable=self.v[key], width=28)
            e.grid(row=r, column=1, sticky="ew", pady=2)
            if key == "name" and not driver_cls.NAME_LENGTH:
                e.state(["disabled"])
            r += 1
        ttk.Label(f, text="Power").grid(row=r, column=0, sticky="w")
        ttk.Combobox(f, textvariable=self.v["pwr"], values=driver_cls.POWER_LEVELS, state="readonly",
                     width=10).grid(row=r, column=1, sticky="w")
        r += 1
        ttk.Label(f, text="Bandwidth").grid(row=r, column=0, sticky="w")
        ttk.Combobox(f, textvariable=self.v["bw"], values=["FM", "NFM"], state="readonly",
                     width=10).grid(row=r, column=1, sticky="w")
        r += 1
        ttk.Checkbutton(f, text="Skip in scan", variable=self.skip).grid(row=r, column=1, sticky="w")
        r += 1
        ttk.Checkbutton(f, text="TX inhibit (receive only)", variable=self.txinh).grid(row=r, column=1, sticky="w")
        r += 1
        if ch and ch.extras.get("digital"):
            ttk.Label(f, text=f"This is a GMSK digital channel (key {ch.extras.get('key')}). Tones do not apply.",
                      foreground=theme.PALETTE["warn"], wraplength=320).grid(row=r, column=0, columnspan=2, sticky="w", pady=4)
            r += 1
        bar = ttk.Frame(f)
        bar.grid(row=r, column=0, columnspan=2, sticky="e", pady=(10, 0))
        ttk.Button(bar, text="Clear channel", command=self.clear).pack(side="left", padx=4)
        ttk.Button(bar, text="Cancel", command=self.destroy).pack(side="left", padx=4)
        ttk.Button(bar, text="Save", command=self.save).pack(side="left", padx=4)
        self.grab_set()

    def clear(self):
        self.on_save(None)
        self.destroy()

    def save(self):
        try:
            rx = int(round(float(self.v["rx"].get()) * 1e6))
            tx_txt = self.v["tx"].get().strip()
            tx = int(round(float(tx_txt) * 1e6)) if tx_txt else rx
            ch = Channel(
                number=self.number, rx_hz=rx, tx_hz=tx,
                name=self.v["name"].get()[: self.driver_cls.NAME_LENGTH] if self.driver_cls.NAME_LENGTH else "",
                rx_tone=Tone.parse(self.v["rxt"].get()), tx_tone=Tone.parse(self.v["txt"].get()),
                power=self.v["pwr"].get(), narrow=self.v["bw"].get() == "NFM",
                skip=self.skip.get(), tx_inhibit=self.txinh.get(),
                extras=dict(self.orig.extras) if self.orig else {},
            )
            if ch.extras.get("digital"):
                ch.rx_tone = ch.tx_tone = None
            ch.validate(self.driver_cls.BANDS)
        except (ValueError, TypeError) as e:
            messagebox.showerror("Invalid channel", str(e), parent=self)
            return
        self.on_save(ch)
        self.destroy()


class App(Tk):
    def __init__(self):
        super().__init__()
        theme.apply(self)
        self.title("Walkie Programmer")
        self.geometry("1040x660")
        self.minsize(520, 360)
        self.q: queue.Queue = queue.Queue()
        self.busy = False
        self._build()
        self.refresh_ports()
        self.after(100, self._poll)

    # ------------------------------------------------------------------ UI
    def _build(self):
        header = ttk.Frame(self, style="Bg.TFrame", padding=(10, 8, 10, 2))
        header.pack(fill="x")
        ttk.Label(header, text="WALKIE PROGRAMMER", style="Title.TLabel").pack(side="left")
        ttk.Label(header, text="  //  serial radio cloning, editing and lab", style="Dim.TLabel",
                  background=theme.PALETTE["bg"]).pack(side="left")
        ttk.Separator(self, orient="horizontal").pack(fill="x", padx=10)

        top = FlowFrame(self, padding=(6, 4))
        top.pack(fill="x", padx=6, pady=(4, 0))
        port_grp = ttk.Frame(top)
        ttk.Label(port_grp, text="PORT", style="Accent.TLabel").pack(side="left")
        self.port = StringVar()
        self.port_box = ttk.Combobox(port_grp, textvariable=self.port, width=9, state="readonly")
        self.port_box.pack(side="left", padx=(6, 2))
        ttk.Button(port_grp, text="\u21bb", width=3, style="Quiet.TButton", command=self.refresh_ports).pack(side="left")
        top.add(port_grp)
        radio_grp = ttk.Frame(top)
        ttk.Label(radio_grp, text="RADIO", style="Accent.TLabel").pack(side="left")
        self.vendor = StringVar(value=AUTO)
        self.vendor_box = ttk.Combobox(radio_grp, textvariable=self.vendor, width=15, state="readonly")
        self.vendor_box.pack(side="left", padx=(6, 2))
        self.refresh_models()
        self.vendor_box.bind("<<ComboboxSelected>>", lambda e: self._vendor_changed())
        self.model = StringVar(value=AUTO)
        self.model_box = ttk.Combobox(radio_grp, textvariable=self.model, width=30, state="readonly", values=[AUTO])
        self.model_box.pack(side="left")
        top.add(radio_grp)
        self.acknowledged: set = set()
        self.buttons = {}
        for text, cmd in (("Detect", self.do_detect), ("Read radio", self.do_read), ("Write radio", self.do_write)):
            self.buttons[text] = top.add(ttk.Button(top, text=text, command=cmd))
        for text, cmd in (("Open\u2026", self.do_open), ("Save as\u2026", self.do_save), ("Import CSV", self.do_import_csv),
                          ("Export CSV", self.do_export_csv), ("Radio Lab\u2026", self.do_lab),
                          ("CHIRP library\u2026", self.do_chirp_library)):
            top.add(ttk.Button(top, text=text, style="Quiet.TButton", command=cmd))

        edit = FlowFrame(self, padding=(6, 0, 6, 2))
        edit.pack(fill="x", padx=6)
        edit.add(ttk.Label(edit, text="SELECTED", style="Accent.TLabel"))
        for text, cmd in (("Edit\u2026", self.do_edit), ("Bulk edit\u2026", self.do_bulk), ("Move\u2026", self.do_move),
                          ("Clear", self.do_clear), ("Copy to other radio\u2026", self.do_copy)):
            edit.add(ttk.Button(edit, text=text, style="Quiet.TButton", command=cmd))
        edit.add(ttk.Label(edit, text="click / shift-click / ctrl-click rows; none selected = all", style="Dim.TLabel"))

        self.nb = ttk.Notebook(self)
        self.nb.pack(fill="both", expand=True, padx=8, pady=(2, 4))
        self.nb.bind("<<Changed>>", lambda e: self._retitle())

        bottom = ttk.Frame(self, style="Bg.TFrame", padding=(10, 4))
        bottom.pack(fill="x")
        self.status = StringVar(value="ready. pick the port, press Read radio (Auto-detect finds the model); every read is backed up to backups/")
        self.progress = ttk.Progressbar(bottom, length=180, mode="determinate")
        self.progress.pack(side="right", padx=(8, 0))
        ttk.Label(bottom, text=">", style="Status.TLabel").pack(side="left")
        ttk.Label(bottom, textvariable=self.status, style="Status.TLabel", anchor="w").pack(side="left", fill="x", expand=True, padx=(6, 0))

    def _vendor_changed(self):
        v = self.vendor.get()
        if v == AUTO:
            values = [AUTO]
        elif v == NATIVE:
            values = [d.MODEL for d in DRIVERS]
        elif v == "Lab drivers":
            from ..core.registry import lab_drivers
            values = [d.MODEL for d in lab_drivers()]
        else:
            values = [d.MODEL for d in drivers_for_vendor(v)]
        self.model_box["values"] = values
        self.model.set(values[0] if values else AUTO)

    def select_model(self, cls: Type[RadioDriver]):
        """Point the pickers at a driver class (after Detect)."""
        self.vendor.set(NATIVE if is_native(cls) else cls.VENDOR)
        self._vendor_changed()
        self.model.set(cls.MODEL)

    def confirm_experimental(self, cls: Type[RadioDriver], action: str) -> bool:
        """CHIRP marks many drivers experimental; show its warning once per session."""
        warn = getattr(cls, "experimental_warning", None)
        text = warn() if warn else None
        if not text or cls in self.acknowledged:
            return True
        instr = (getattr(cls, "instructions", lambda: {})() or {}).get(action) or ""
        ok = messagebox.askokcancel("CHIRP driver notice", f"{messages.display_model(cls.MODEL)}\n\n{text.strip()}\n\n{instr.strip()}".strip())
        if ok:
            self.acknowledged.add(cls)
        return ok

    def do_chirp_library(self):
        ChirpLibraryDialog(self)

    def do_lab(self):
        from .lab_window import RadioLabWindow
        RadioLabWindow(self)

    def refresh_models(self):
        """Re-read vendors (CHIRP + Lab drivers) after something was installed or saved."""
        from ..core.registry import lab_drivers
        extra = ["Lab drivers"] if lab_drivers() else []
        self.vendor_box["values"] = [AUTO, NATIVE] + extra + (vendors() if chirp_installed() else [])

    def _retitle(self):
        for i, tab in enumerate(self.tabs()):
            self.nb.tab(i, text=tab.title())

    def tabs(self) -> list[RadioTab]:
        return [self.nb.nametowidget(t) for t in self.nb.tabs()]

    def current_tab(self) -> Optional[RadioTab]:
        if not self.nb.tabs():
            return None
        return self.nb.nametowidget(self.nb.select())

    def add_tab(self, tab: RadioTab) -> RadioTab:
        tab.bind("<<Changed>>", lambda e: self._retitle(), add=True)
        self.nb.add(tab, text=tab.title())
        self.nb.select(tab)
        return tab

    def refresh_ports(self):
        ports = list_ports()
        self.port_box["values"] = [p for p, _ in ports]
        if ports and self.port.get() not in [p for p, _ in ports]:
            self.port.set(ports[0][0])
        if not ports:
            self.port.set("")
            self.status.set("No serial ports found. Plug in the programming cable.")

    def set_busy(self, busy: bool):
        self.busy = busy
        for b in self.buttons.values():
            b.state(["disabled"] if busy else ["!disabled"])

    # ------------------------------------------------------------ threads
    def run_bg(self, fn, done):
        """Run fn(progress) in a thread; call done(result|exception) on the UI thread."""
        if self.busy:
            return
        if not self.port.get():
            messagebox.showerror("No port", "Select a serial port first.")
            return
        self.set_busy(True)
        self.progress["value"] = 0

        def progress(cur, total, msg):
            self.q.put(("progress", cur, total, msg))

        def worker():
            try:
                self.q.put(("done", done, fn(progress)))
            except Exception as e:  # noqa: BLE001 - shown to the user
                traceback.print_exc()
                self.q.put(("done", done, e))

        threading.Thread(target=worker, daemon=True).start()

    def _poll(self):
        try:
            while True:
                item = self.q.get_nowait()
                if item[0] == "progress":
                    _, cur, total, msg = item
                    self.progress["maximum"] = total or 1
                    self.progress["value"] = cur
                    self.status.set(f"{msg}  {cur}/{total}" if total else msg)
                else:
                    _, done, result = item
                    self.set_busy(False)
                    done(result)
        except queue.Empty:
            pass
        self.after(100, self._poll)

    def show_error(self, e: Exception):
        if isinstance(e, UserError):
            msg = e.message
        else:
            msg = str(e) if isinstance(e, (RadioError, LinkError, ValueError)) else f"{type(e).__name__}: {e}"
        self.status.set("Failed: " + msg)
        messagebox.showerror("Radio error", msg + "\n\nTips: radio on, volume up, plug pushed in fully, "
                             "no other program (CHIRP) using the port.")

    # ------------------------------------------------------------ actions
    @staticmethod
    def search(port: str, progress) -> Optional[Found]:
        """The shared search (core.detect.find_radio) on this port; its progress texts go to the status line.
        One detection log per search; without CHIRP only the native drivers are tried (nothing else could be read)."""
        links = OneLog(lambda baud: SerialLink(port, baud, timeout=0.6), LOGS, "detect")
        try:
            return find_radio(links, lambda text: progress(0, 0, text), include_probe=chirp_installed())
        finally:
            links.close()

    def show_found(self, found: Found):
        """Point the pickers at what Detect found; several candidates: the best guess, and ask which one."""
        if found.driver is not None:
            self.select_model(found.driver)
            self.status.set(f"Detected: {found.description}")
        else:
            self.select_model(found.candidates[0])
            self.status.set(messages.which_model(found.family_label))

    def do_detect(self):
        port = self.port.get()

        def job(progress):
            found = self.search(port, progress)
            return found if found and (found.driver or found.candidates) else None

        def done(result):
            if isinstance(result, Exception):
                return self.show_error(result)
            if not result:
                self.status.set(messages.not_answering(port))
                messagebox.showinfo("Detect", messages.not_answering(port))
                return
            self.show_found(result)

        self.run_bg(job, done)

    def do_read(self):
        port = self.port.get()
        chosen = self.model.get()
        if chosen != AUTO and not self.confirm_experimental(get_driver(chosen), "download"):
            return

        def job(progress):
            if chosen == AUTO:
                found = self.search(port, progress)
                if not found or not (found.driver or found.candidates):
                    raise UserError("not_answering", messages.not_answering(port))
                if found.driver is None:   # several models answer alike: the user picks, then presses Read again
                    return found
                cls = found.driver
            else:
                cls = get_driver(chosen)

            def open_link():
                link = SerialLink(port, cls.BAUD)
                link.start_log(LOGS, f"read-{messages.display_model(cls.MODEL).split()[0]}")
                return link
            if chosen == AUTO:   # straight after the search: let the radio settle, retry once (the port is closed)
                img = read_after_search(cls, open_link, progress)
            else:
                link = open_link()
                try:
                    img = cls(link).read(progress)
                finally:
                    link.close()
            path = img.save(BACKUPS)
            return cls, img, path

        def done(result):
            if isinstance(result, Exception):
                return self.show_error(result)
            if isinstance(result, Found):
                return self.show_found(result)
            cls, img, path = result
            tab = self.add_tab(RadioTab(self.nb, cls, img, source=str(path)))
            used = sum(1 for c in tab.channels if c)
            self.status.set(f"Read {messages.display_model(cls.MODEL)}: {used} channels. Backup saved to {path.name}")

        self.run_bg(job, done)

    def do_write(self):
        tab = self.current_tab()
        if tab is None:
            return messagebox.showinfo("Write", "Open or read a radio first.")
        if tab.image is None:
            return messagebox.showerror("Write", "This tab has no radio image. Read the radio first so its "
                                                 "settings are known, then copy channels into it.")
        cls, port = tab.driver_cls, self.port.get()
        if not self.confirm_experimental(cls, "upload"):
            return
        model = messages.display_model(cls.MODEL)
        if self.model.get() not in (AUTO, cls.MODEL):
            if not messagebox.askyesno("Model mismatch", f"The tab is {model} but the selected radio is "
                                       f"{messages.display_model(self.model.get())}. Write to the {model} anyway?"):
                return
        used = sum(1 for c in tab.channels if c)
        if not messagebox.askyesno("Write to radio",
                                   f"Write {used} channels to the {model} on {port}?\n\n"
                                   f"Source image: {tab.source or 'edited in app'}\n"
                                   "A backup of the current radio contents will be read first and saved to backups/."):
            return

        def job(progress):
            try:
                image = cls(None).encode(tab.channels, tab.image)
            except (RadioError, ValueError) as e:   # a channel this radio cannot hold: nothing is opened
                raise UserError("invalid_channel", str(e)) from None
            saved = {}

            def open_link() -> SerialLink:
                link = SerialLink(port, cls.BAUD)
                link.start_log(LOGS, f"write-{messages.display_model(cls.MODEL).split()[0]}")
                return link

            def on_backup(before: RadioImage) -> None:
                stem = f"{messages.display_model(cls.MODEL).split()[0]}_before-write_{before.read_at:%Y%m%d-%H%M%S}"
                saved["path"] = before.save(BACKUPS, stem)

            outcome = write_with_verify(cls, open_link, image, progress, lambda: False, on_backup,
                                        name=messages.display_model(cls.MODEL), intended=list(tab.channels))
            return saved["path"], outcome.after, outcome.mismatch

        def done(result):
            if isinstance(result, Exception):
                return self.show_error(result)
            backup, after, mismatch = result
            tab.image, tab.dirty, tab.source = after, False, "radio"
            self._retitle()
            if mismatch:
                self.status.set(f"Write finished but channels {mismatch[:10]} read back differently.")
                messagebox.showwarning("Verify", f"Channels {mismatch[:10]} read back differently from what was sent.")
            else:
                self.status.set(f"Write verified by re-reading the radio. Pre-write backup: {backup.name}")
                messagebox.showinfo("Write complete", f"Write verified by reading the radio back.\n\nBackup of the "
                                    f"previous contents: {backup}")

        self.run_bg(job, done)

    def do_open(self):
        path = filedialog.askopenfilename(filetypes=[("Radio images / projects", "*.bin *.img *.json"), ("All", "*.*")])
        if not path:
            return
        p = Path(path)
        try:
            if p.suffix.lower() == ".json":
                for r in project.load(p):
                    cls = get_driver(r["model"])
                    self.add_tab(RadioTab(self.nb, cls, r["image"], r["channels"], source=str(p)))
                self.status.set(f"Opened project {p.name}")
                return
            cls = self._driver_for_file(p)
            data = chirp_img.read(p)[0] if p.suffix.lower() == ".img" else RadioImage.load(p, cls.MODEL).data
            img = RadioImage(cls.MODEL, data)
            cls(None).check_image(img)
            self.add_tab(RadioTab(self.nb, cls, img, source=str(p)))
            self.status.set(f"Opened {p.name} as {messages.display_model(cls.MODEL)}")
        except Exception as e:  # noqa: BLE001
            self.show_error(e)

    def _driver_for_file(self, p: Path) -> Type[RadioDriver]:
        """Pick the driver for an image file: the chosen model, else by size / sidecar / CHIRP metadata."""
        if self.model.get() != AUTO:
            return get_driver(self.model.get())
        if p.suffix.lower() == ".img":
            meta = chirp_img.read(p)[1]
            for d in DRIVERS:
                if meta.get("rclass") and meta["rclass"] == getattr(d, "CHIRP_RCLASS", None):
                    return d
        else:
            side = RadioImage.load(p)
            for d in DRIVERS:
                if side.model == d.MODEL:
                    return d
            try:
                return get_driver(side.model)   # e.g. a generic GMSK variant named at detection
            except KeyError:
                pass
        size = p.stat().st_size
        # one driver per family (the BF-888SD variants share the size); 153 = CHIRP trailer
        matches = [d for d in detecting_drivers() if d.IMAGE_SIZE in (size, size - 153)]
        if len(matches) == 1:
            return matches[0]
        raise ValueError("cannot tell which radio this file belongs to; choose the model in the Radio box")

    def do_save(self):
        tab = self.current_tab()
        if tab is None:
            return
        cls = tab.driver_cls
        types = [("Project (all tabs)", "*.json"), ("Raw image", "*.bin")]
        if getattr(cls, "CHIRP_RCLASS", None):
            types.append(("CHIRP image", "*.img"))
        path = filedialog.asksaveasfilename(filetypes=types, defaultextension=".json")
        if not path:
            return
        p = Path(path)
        try:
            if p.suffix.lower() == ".json":
                project.save(p, [{"model": t.driver_cls.MODEL, "channels": t.channels, "image": t.image} for t in self.tabs()])
            else:
                if tab.image is None:
                    raise ValueError("no image in this tab; read the radio first")
                img = cls(None).encode(tab.channels, tab.image)
                if p.suffix.lower() == ".img":
                    chirp_img.write(p, img.data, cls.CHIRP_RCLASS, cls.VENDOR, cls.CHIRP_MODEL)
                else:
                    p.write_bytes(img.data)
            self.status.set(f"Saved {p}")
        except Exception as e:  # noqa: BLE001
            self.show_error(e)

    def do_export_csv(self):
        tab = self.current_tab()
        if tab is None:
            return
        path = filedialog.asksaveasfilename(filetypes=[("CHIRP CSV", "*.csv")], defaultextension=".csv")
        if path:
            chirp_csv.save(Path(path), tab.channels, tab.driver_cls.POWER_WATTS)
            self.status.set(f"Exported {sum(1 for c in tab.channels if c)} channels to {Path(path).name}")

    def do_import_csv(self):
        tab = self.current_tab()
        if tab is None:
            return messagebox.showinfo("Import CSV", "Read or open the target radio first, then import.")
        path = filedialog.askopenfilename(filetypes=[("CHIRP CSV", "*.csv")])
        if not path:
            return
        try:
            chans = chirp_csv.load(Path(path))
        except Exception as e:  # noqa: BLE001
            return self.show_error(e)
        conv, notes = convert_channels(chans, tab.driver_cls, start_number=first_free_channel(tab.channels))
        if not messagebox.askyesno("Import CSV", f"Place {len(conv)} channels starting at channel {conv[0].number if conv else '-'}?\n\n"
                                   + "\n".join(notes[:12])):
            return
        tab.channels = merge(tab.channels, conv, tab.driver_cls.CHANNELS)
        tab.dirty = True
        tab.refresh()
        self._retitle()

    def _target_numbers(self, tab: RadioTab) -> list[int]:
        """Selected channel numbers, or every used channel when nothing is selected."""
        sel = tab.selected_numbers()
        return sel or [i + 1 for i, c in enumerate(tab.channels) if c is not None]

    def do_edit(self):
        tab = self.current_tab()
        if tab:
            tab.edit_selected()

    def do_clear(self):
        tab = self.current_tab()
        if tab is None:
            return
        nums = tab.selected_numbers()
        if not nums:
            return messagebox.showinfo("Clear", "Select the channels to clear first.")
        if messagebox.askyesno("Clear channels", f"Clear channels {nums[:20]}{'…' if len(nums) > 20 else ''}?"):
            tab.clear_selected()

    def do_bulk(self):
        tab = self.current_tab()
        if tab is None:
            return messagebox.showinfo("Bulk edit", "Read or open a radio first.")
        nums = self._target_numbers(tab)
        BulkEditDialog(self, tab, nums, on_done=lambda: (self._retitle(), self.status.set(
            f"Changed {len(nums)} channels. Press Write radio to send them to the radio.")))

    def do_move(self):
        tab = self.current_tab()
        if tab is None:
            return
        nums = tab.selected_numbers()
        if not nums:
            return messagebox.showinfo("Move", "Select the channels to move first.")
        MoveDialog(self, tab, nums, on_done=lambda: (self._retitle(), self.status.set("Channels moved.")))

    def do_copy(self):
        src = self.current_tab()
        others = [t for t in self.tabs() if t is not src]
        if src is None or not others:
            return messagebox.showinfo("Copy channels", "Open two radios (e.g. read the BF-888SD, then read the "
                                                        "M-13 Pro). Select the source tab, then use Copy.")
        CopyDialog(self, src, others, on_done=lambda: (self._retitle(), self.status.set("Channels copied. "
                                                       "Select the target tab and press Write radio.")))


class BulkEditDialog(Toplevel):
    """Change scan, power, bandwidth, tones, TX inhibit or names on many channels at once."""

    KEEP = "(keep)"

    def __init__(self, master: App, tab: RadioTab, numbers: list[int], on_done):
        super().__init__(master)
        theme.paint(self)
        self.title("Bulk edit")
        self.resizable(False, False)
        self.tab, self.numbers, self.on_done = tab, numbers, on_done
        cls = tab.driver_cls
        f = ttk.Frame(self, padding=12)
        f.grid(sticky="nsew")
        rng = f"{numbers[0]}..{numbers[-1]}" if numbers else "-"
        ttk.Label(f, text=f"Applies to {len(numbers)} channels ({rng}) on {cls.MODEL}.\n"
                          "Fields left at (keep) are not changed.", justify="left").grid(row=0, column=0, columnspan=2, sticky="w", pady=(0, 8))
        self.v = {}
        rows = [
            ("Scan", "skip", [self.KEEP, "Include in scan", "Skip in scan"]),
            ("Power", "power", [self.KEEP] + cls.POWER_LEVELS),
            ("Bandwidth", "narrow", [self.KEEP, "FM", "NFM"]),
            ("TX inhibit", "tx_inhibit", [self.KEEP, "Transmit allowed", "Receive only"]),
        ]
        r = 1
        for label, key, values in rows:
            ttk.Label(f, text=label).grid(row=r, column=0, sticky="w", pady=2)
            self.v[key] = StringVar(value=self.KEEP)
            ttk.Combobox(f, textvariable=self.v[key], values=values, state="readonly", width=20).grid(row=r, column=1, sticky="w", pady=2)
            r += 1
        for label, key in (("RX tone (67.0, D023N, 'none', or keep)", "rx_tone"), ("TX tone", "tx_tone")):
            ttk.Label(f, text=label).grid(row=r, column=0, sticky="w", pady=2)
            self.v[key] = StringVar(value=self.KEEP)
            ttk.Entry(f, textvariable=self.v[key], width=22).grid(row=r, column=1, sticky="w", pady=2)
            r += 1
        if cls.NAME_LENGTH:
            ttk.Label(f, text="Rename with prefix + number (blank = keep)").grid(row=r, column=0, sticky="w", pady=2)
            self.v["name_prefix"] = StringVar(value="")
            ttk.Entry(f, textvariable=self.v["name_prefix"], width=22).grid(row=r, column=1, sticky="w", pady=2)
            r += 1
        bar = ttk.Frame(f)
        bar.grid(row=r, column=0, columnspan=2, sticky="e", pady=(10, 0))
        ttk.Button(bar, text="Cancel", command=self.destroy).pack(side="left", padx=4)
        ttk.Button(bar, text="Apply", command=self.apply).pack(side="left", padx=4)
        self.grab_set()

    def apply(self):
        kw = {}

        def g(k):
            return self.v[k].get()

        if g("skip") != self.KEEP:
            kw["skip"] = g("skip") == "Skip in scan"
        if g("power") != self.KEEP:
            kw["power"] = g("power")
        if g("narrow") != self.KEEP:
            kw["narrow"] = g("narrow") == "NFM"
        if g("tx_inhibit") != self.KEEP:
            kw["tx_inhibit"] = g("tx_inhibit") == "Receive only"
        try:
            for key in ("rx_tone", "tx_tone"):
                txt = g(key).strip()
                if txt and txt != self.KEEP:
                    kw[key] = Tone.parse(txt)  # 'none' -> None
            if "name_prefix" in self.v and g("name_prefix").strip():
                kw["name_prefix"] = g("name_prefix").strip()[: self.tab.driver_cls.NAME_LENGTH - 2]
        except ValueError as e:
            return messagebox.showerror("Bulk edit", f"Bad tone: {e}", parent=self)
        if not kw:
            return self.destroy()
        self.tab.channels = bulk_edit(self.tab.channels, self.numbers, **kw)
        self.tab.dirty = True
        self.tab.refresh()
        self.on_done()
        self.destroy()


class MoveDialog(Toplevel):
    def __init__(self, master: App, tab: RadioTab, numbers: list[int], on_done):
        super().__init__(master)
        theme.paint(self)
        self.title("Move channels")
        self.resizable(False, False)
        self.tab, self.numbers, self.on_done = tab, sorted(numbers), on_done
        f = ttk.Frame(self, padding=12)
        f.grid(sticky="nsew")
        ttk.Label(f, text=f"Move {len(self.numbers)} selected channels ({self.numbers[0]}..{self.numbers[-1]}) so that "
                          f"channel {self.numbers[0]} becomes:").grid(row=0, column=0, sticky="w")
        self.start = StringVar(value=str(self.numbers[0]))
        ttk.Entry(f, textvariable=self.start, width=8).grid(row=0, column=1, sticky="w", padx=6)
        self.info = StringVar(value="The old slots are emptied. Channels already at the destination are overwritten.")
        ttk.Label(f, textvariable=self.info, wraplength=420, justify="left").grid(row=1, column=0, columnspan=2, sticky="w", pady=8)
        bar = ttk.Frame(f)
        bar.grid(row=2, column=0, columnspan=2, sticky="e")
        ttk.Button(bar, text="Preview", command=self.preview).pack(side="left", padx=4)
        ttk.Button(bar, text="Cancel", command=self.destroy).pack(side="left", padx=4)
        ttk.Button(bar, text="Move", command=self.apply).pack(side="left", padx=4)
        self.grab_set()

    def _run(self):
        return move_channels(self.tab.channels, self.numbers, int(self.start.get()), self.tab.driver_cls.CHANNELS)

    def preview(self):
        try:
            _, notes = self._run()
        except ValueError as e:
            return self.info.set(str(e))
        self.info.set("\n".join(notes) if notes else "No conflicts: nothing will be overwritten.")

    def apply(self):
        try:
            chans, notes = self._run()
        except ValueError as e:
            return messagebox.showerror("Move", str(e), parent=self)
        if notes and notes != [messages.nothing_to_move()]:   # something is replaced or left out
            if not messagebox.askyesno("Move", "\n".join(notes) + "\n\nContinue?", parent=self):
                return
        self.tab.channels = chans
        self.tab.dirty = True
        self.tab.refresh()
        self.on_done()
        self.destroy()


class ChirpLibraryDialog(Toplevel):
    """Show the embedded CHIRP library, check upstream, install with self-check, roll back."""

    def __init__(self, master: App):
        super().__init__(master)
        theme.paint(self)
        self.title("CHIRP driver library")
        self.app = master
        f = ttk.Frame(self, padding=12)
        f.grid(sticky="nsew")
        self.columnconfigure(0, weight=1)
        self.rowconfigure(0, weight=1)
        self.summary = StringVar(value="")
        ttk.Label(f, textvariable=self.summary, justify="left", wraplength=560).grid(row=0, column=0, columnspan=4, sticky="w")
        from tkinter import Text
        self.log = Text(f, height=14, width=80, state="disabled")
        self.log.grid(row=1, column=0, columnspan=4, sticky="nsew", pady=8)
        f.rowconfigure(1, weight=1)
        self.b_check = ttk.Button(f, text="Check for updates", command=self.check)
        self.b_update = ttk.Button(f, text="Install update", command=self.install, state="disabled")
        self.b_back = ttk.Button(f, text="Roll back", command=self.rollback, state="disabled")
        for i, b in enumerate((self.b_check, self.b_update, self.b_back)):
            b.grid(row=2, column=i, sticky="w", padx=4)
        ttk.Button(f, text="Close", command=self.destroy).grid(row=2, column=3, sticky="e")
        self.info = None
        self.refresh_summary()

    def say(self, line: str):
        self.log.configure(state="normal")
        self.log.insert("end", line + "\n")
        self.log.see("end")
        self.log.configure(state="disabled")
        self.update_idletasks()

    def refresh_summary(self):
        if not chirp_installed():
            self.summary.set("CHIRP's library is not installed in this Python. Run:\n"
                             "python -m pip install \"chirp @ git+https://github.com/kk7ds/chirp.git\"")
            return
        from .. import chirp_bridge, chirp_update
        v = chirp_bridge.version_info()
        st = chirp_update.load_state()
        self.summary.set(f"Installed: {v.get('radios', '?')} radios, commit {str(v.get('commit', '?'))[:10]}"
                         + (f", verified {st['verified_at'][:10]}" if st.get("verified_at") else "")
                         + ". Native drivers always take priority over CHIRP's for the same radio.")
        self.b_back.state(["!disabled"] if st.get("previous_commit") else ["disabled"])

    def _bg(self, fn, done):
        def worker():
            try:
                r = fn()
            except Exception as e:  # noqa: BLE001
                r = e
            self.after(0, lambda: done(r))
        threading.Thread(target=worker, daemon=True).start()

    def check(self):
        from .. import chirp_update
        self.say("Asking chirpmyradio.com and GitHub…")
        self.b_check.state(["disabled"])

        def done(r):
            self.b_check.state(["!disabled"])
            if isinstance(r, Exception):
                return self.say(f"check failed: {r}")
            self.info = r
            t = r.get("target") or {}
            self.say(f"CHIRP's published build: {r.get('official_latest') or 'unknown'}")
            self.say(f"Matching commit: {str(t.get('sha', '?'))[:10]} ({t.get('date', '?')})")
            self.say(f"Installed commit: {str(r.get('installed_commit', '?'))[:10]}")
            if r.get("update_available"):
                self.say("An update is available. Install runs a self-check and rolls back on failure.")
                self.b_update.state(["!disabled"])
            else:
                self.say("You are up to date.")

        self._bg(chirp_update.check, done)

    def install(self):
        from .. import chirp_update
        if not self.info or not self.info.get("target"):
            return
        sha = self.info["target"]["sha"]
        self.b_update.state(["disabled"])
        self.say(f"Installing {sha[:10]} (this downloads CHIRP's source, about a minute)…")

        def done(r):
            if isinstance(r, Exception):
                return self.say(f"update failed: {r}")
            if r.get("ok"):
                self.say(f"Installed and verified {r['commit'][:10]}. Restart the app to use the new drivers.")
            else:
                self.say("Self-check failed: " + "; ".join(r.get("problems", [])[:5]))
                self.say(f"Rolled back to {str(r.get('rolled_back_to'))[:10]}.")
            self.refresh_summary()

        self._bg(lambda: chirp_update.update(sha, log=lambda s: self.after(0, self.say, s)), done)

    def rollback(self):
        from .. import chirp_update
        self.say("Rolling back to the previous commit…")

        def done(r):
            self.say(f"rollback failed: {r}" if isinstance(r, Exception) else f"Rolled back to {str(r)[:10]}. Restart the app.")
            self.refresh_summary()

        self._bg(lambda: chirp_update.rollback(log=lambda s: self.after(0, self.say, s)), done)


class CopyDialog(Toplevel):
    def __init__(self, master: App, src: RadioTab, targets: list[RadioTab], on_done):
        super().__init__(master)
        theme.paint(self)
        self.title("Copy channels")
        self.src, self.targets, self.on_done = src, targets, on_done
        f = ttk.Frame(self, padding=12)
        f.grid(sticky="nsew")
        self.columnconfigure(0, weight=1)
        self.rowconfigure(0, weight=1)
        sel = src.selected_numbers()
        self.source_channels = [src.channels[n - 1] for n in sel] if len(sel) > 1 else src.channels
        ttk.Label(f, text=f"From {src.driver_cls.MODEL}: {sum(1 for c in self.source_channels if c)} channels"
                          + (" (selection)" if len(sel) > 1 else " (all)")).grid(row=0, column=0, columnspan=2, sticky="w")
        ttk.Label(f, text="To").grid(row=1, column=0, sticky="w", pady=4)
        self.target = StringVar(value=targets[0].driver_cls.MODEL)
        ttk.Combobox(f, textvariable=self.target, values=[t.driver_cls.MODEL for t in targets], state="readonly",
                     width=34).grid(row=1, column=1, sticky="w")
        ttk.Label(f, text="Start at channel").grid(row=2, column=0, sticky="w", pady=4)
        self.start = StringVar(value=str(first_free_channel(targets[0].channels)))
        ttk.Entry(f, textvariable=self.start, width=8).grid(row=2, column=1, sticky="w")
        ttk.Label(f, text="Name prefix (for radios with names)").grid(row=3, column=0, sticky="w", pady=4)
        self.prefix = StringVar(value=src.driver_cls.MODEL.split()[0].replace("BF-", "") + "-")
        ttk.Entry(f, textvariable=self.prefix, width=14).grid(row=3, column=1, sticky="w")
        self.preview = ttk.Treeview(f, columns=("n",), show="headings", height=8)
        self.preview.heading("n", text="What will happen")
        self.preview.column("n", width=560)
        self.preview.grid(row=4, column=0, columnspan=2, sticky="nsew", pady=8)
        f.rowconfigure(4, weight=1)
        bar = ttk.Frame(f)
        bar.grid(row=5, column=0, columnspan=2, sticky="e")
        ttk.Button(bar, text="Preview", command=self.update_preview).pack(side="left", padx=4)
        ttk.Button(bar, text="Cancel", command=self.destroy).pack(side="left", padx=4)
        ttk.Button(bar, text="Copy", command=self.apply).pack(side="left", padx=4)
        self.update_preview()
        self.grab_set()

    def _target(self) -> RadioTab:
        return next(t for t in self.targets if t.driver_cls.MODEL == self.target.get())

    def _convert(self):
        t = self._target()
        start = int(self.start.get() or 1)
        return t, convert_channels(self.source_channels, t.driver_cls, start, self.prefix.get())

    def update_preview(self):
        self.preview.delete(*self.preview.get_children())
        try:
            t, (conv, notes) = self._convert()
        except ValueError as e:
            self.preview.insert("", "end", values=(f"error: {e}",))
            return
        if conv:
            self.preview.insert("", "end", values=(f"{len(conv)} channels -> {t.driver_cls.MODEL} channels "
                                                   f"{conv[0].number}..{conv[-1].number}",))
        overwritten = [c.number for c in conv if t.channels[c.number - 1] is not None]
        if overwritten:
            self.preview.insert("", "end", values=(f"WARNING: overwrites existing channels {overwritten}",))
        for n in notes:
            self.preview.insert("", "end", values=(n,))

    def apply(self):
        try:
            t, (conv, _) = self._convert()
        except ValueError as e:
            return messagebox.showerror("Copy", str(e), parent=self)
        t.channels = merge(t.channels, conv, t.driver_cls.CHANNELS)
        t.dirty = True
        t.refresh()
        self.on_done()
        self.destroy()


def main(argv=None):
    argv = sys.argv[1:] if argv is None else argv
    app = App()
    if "--selftest" in argv:  # open fixtures and close: used by the automated check
        from ..paths import FIXTURES as fx
        from ..drivers.baofeng_888sd import Baofeng888SD
        from ..drivers.baofeng_uv17pro import BaofengM13Pro
        app.add_tab(RadioTab(app.nb, Baofeng888SD, RadioImage("BF-888SD", (fx / "bf888sd_factory.bin").read_bytes())))
        app.add_tab(RadioTab(app.nb, BaofengM13Pro, RadioImage("M-13", chirp_img.read(fx / "m13pro_chirp_5rm.img")[0])))
        app.update()
        tabs = app.tabs()
        print("selftest tabs:", [t.title() for t in tabs], "rows:", [len(t.tree.get_children()) for t in tabs])
        app.after(300, app.destroy)
    app.mainloop()


if __name__ == "__main__":
    main()
