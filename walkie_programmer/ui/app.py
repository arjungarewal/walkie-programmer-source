"""The Walkie Programmer window: the user's radios by name on the left, the chosen radio's page on the right.

One button reads whatever radio is on the cable; the app then asks which of the user's radios it is. Everything a
radio can do (write, copy, backups, plans, files) starts from its page. The screens only draw what the shared
radio API returns and call it for every change, exactly as the Android app does, so both behave the same.
"""
from __future__ import annotations

import gc
import os
import queue
import sys
import threading
import traceback
import webbrowser
from pathlib import Path
from tkinter import Menu, StringVar, TclError, Tk, filedialog, messagebox, ttk

from .. import APP_VERSION, paths
from ..android_api import AUTO
from ..core import registry
from . import api, logic, texts, theme
from .api import ApiError
from .dialogs import (CopyDialog, ErrorDialog, ModelPickerDialog, ReadingDialog, RenameDialog, DeleteRadioDialog,
                      WhichModelDialog, WhichRadioDialog, WriteDialog)
from .pcdevice import CancelToken, PcSerialDevice
from .radio_page import RadioPage
from .widgets import FlowFrame, ScrollFrame

OPEN_TYPES = [("Radio files", "*.bin *.img *.walkie *.walkieplan *.csv"), ("Backup", "*.bin"), ("CHIRP image", "*.img"),
              ("Shared radio", "*.walkie"), ("Channel plan", "*.walkieplan"), ("CSV channels", "*.csv"), ("All files", "*.*")]
SAVE_KINDS = {"bin": ("save_bin", ".bin", [("Backup", "*.bin")]), "img": ("save_img", ".img", [("CHIRP image", "*.img")]),
              "csv": ("export_csv", ".csv", [("CSV channels", "*.csv")]),
              "project": ("save_project", ".json", [("Project", "*.json")])}
CABLE_TICK_MS = 2000
LEFT_WIDTH = 330


class App(Tk):
    def __init__(self, device_factory=None) -> None:
        """``device_factory()`` returns the device to read and write with instead of the cable (tests, demos)."""
        super().__init__()
        self.icon_set = theme.apply_icon(self)
        theme.apply(self)
        self.title(texts.WINDOW_TITLE)
        self.geometry("1180x700")
        self.minsize(760, 600)   # at this size the wrapped action rows still leave the grid several rows
        self.device_factory = device_factory
        self.q: queue.Queue = queue.Queue()
        self.busy = False
        self.sheet = None                 # the dialog on top, if any
        self._job = (None, None)          # the running job's (report, done) callbacks
        self._calls: dict = {}            # callbacks of background() work, by id
        self._call_id = 0
        self.page: RadioPage | None = None
        self.selected: str = ""
        self.cables: list[tuple[str, str]] | None = None   # None until the ports were listed once
        self.port = StringVar()           # the cable in use ("COM6"); the Lab window reads it
        self.ble = None                   # the Bluetooth radio in use as the port (a bledevice.BleRadio), or None
        self.ble_scan_factory = None      # makes the scan of Radios nearby; set below when Bluetooth is available
        self._noted: set[str] = set()     # models whose experimental note was shown this session
        api.init()
        from . import bledevice
        if bledevice.available():
            self.ble_scan_factory = bledevice.BleScan
        self.protocol("WM_DELETE_WINDOW", self.quit_app)
        self._build()
        self.refresh_cables()
        self.refresh()
        self.after(50, self._poll)
        self.after(CABLE_TICK_MS, self._cable_tick)

    # ------------------------------------------------------------------ layout
    def _build(self) -> None:
        self.columnconfigure(1, weight=1)
        self.rowconfigure(1, weight=1)
        head = ttk.Frame(self, style="Bg.TFrame", padding=(14, 8))
        head.grid(row=0, column=0, columnspan=2, sticky="ew")
        ttk.Label(head, text=texts.APP_TITLE, style="Title.TLabel").pack(side="left")
        ttk.Label(head, text=texts.version(APP_VERSION), style="Dim.TLabel", background=theme.PALETTE["bg"]).pack(side="right")
        self._menu()

        left = ScrollFrame(self, width=LEFT_WIDTH)
        left.grid(row=1, column=0, sticky="ns", padx=(8, 4), pady=(0, 4))
        left.pack_propagate(False)
        col = ttk.Frame(left.inner, padding=10)
        col.pack(fill="both", expand=True)
        wrap = LEFT_WIDTH - 60

        self.cable_text = ttk.Label(col, text="", wraplength=wrap, justify="left")
        self.cable_text.pack(anchor="w", fill="x")
        self.cable_box = ttk.Combobox(col, textvariable=StringVar(), state="readonly", width=24)
        self.cable_box.bind("<<ComboboxSelected>>", lambda e: self._cable_chosen())
        self.cable_text.bind("<Button-1>", lambda e: self.bluetooth_sheet() if self.bluetooth else None)
        self.bt_link = ttk.Label(col, text=texts.USE_BLUETOOTH, style="Link.TLabel", cursor="hand2")
        self.bt_link.bind("<Button-1>", lambda e: self.use_cable() if self.bluetooth else self.bluetooth_sheet())
        if self.ble_scan_factory is not None:     # offered only where the Bluetooth library loads
            self.bt_link.pack(anchor="w", pady=(2, 0))
        self.read_button = ttk.Button(col, text=texts.READ_FROM_RADIO, style="Primary.TButton", command=self.read_radio)
        self.read_button.pack(fill="x", pady=(8, 4))
        link = ttk.Label(col, text=texts.CANT_FIND_RADIO, style="Link.TLabel", cursor="hand2", wraplength=wrap, justify="left")
        link.pack(anchor="w", pady=(0, 10))
        link.bind("<Button-1>", lambda e: self.choose_model())

        ttk.Label(col, text=texts.MY_RADIOS, style="Heading.TLabel").pack(anchor="w", pady=(4, 4))
        self.cards = ttk.Frame(col)
        self.cards.pack(fill="x")

        ttk.Label(col, text=texts.QUICK_ACTIONS, style="Heading.TLabel").pack(anchor="w", pady=(14, 4))
        for label, command in ((texts.COPY_BETWEEN, self.copy_between), (texts.OPEN_FILE, self.open_file),
                               (texts.PLANS, self.plans), (texts.FILES, self.files)):
            ttk.Button(col, text=label, command=command).pack(fill="x", pady=2)

        ttk.Label(col, text=texts.ADVANCED_TITLE, style="Heading.TLabel").pack(anchor="w", pady=(14, 4))
        for label, about, command in ((texts.LAB, texts.ADVANCED_LAB, self.lab),
                                      (texts.CHIRP_LIBRARY, texts.ADVANCED_CHIRP, self.chirp_library)):
            ttk.Button(col, text=label, style="Quiet.TButton", command=command).pack(fill="x", pady=(2, 0))
            ttk.Label(col, text=about, style="Dim.TLabel", wraplength=wrap, justify="left").pack(anchor="w", pady=(0, 4))

        credits = FlowFrame(col)
        credits.pack(fill="x", pady=(14, 0))
        credits.add(ttk.Label(credits, text=texts.MADE_BY_SHORT, style="Dim.TLabel"))
        for name, url in texts.CREDITS:
            who = ttk.Label(credits, text=name, style="Link.TLabel", cursor="hand2")
            who.bind("<Button-1>", lambda e, u=url: webbrowser.open(u))
            credits.add(who)

        self.right = ttk.Frame(self)
        self.right.grid(row=1, column=1, sticky="nsew", padx=(4, 8), pady=(0, 4))
        self.right.columnconfigure(0, weight=1)
        self.right.rowconfigure(0, weight=1)
        self.empty = ttk.Label(self.right, text=texts.NO_RADIO_OPEN, style="Dim.TLabel", padding=24, wraplength=420, justify="left")
        self.empty.grid(row=0, column=0, sticky="nw")

        self.status = ttk.Label(self, text="", style="Status.TLabel", padding=(14, 4), anchor="w")
        self.status.grid(row=2, column=0, columnspan=2, sticky="ew")
        self.bind("<Configure>", lambda e: self.status.configure(wraplength=max(300, self.winfo_width() - 40)) if e.widget is self else None)

    def _menu(self) -> None:
        colours = {"bg": theme.PALETTE["panel"], "fg": theme.PALETTE["text"], "activebackground": theme.PALETTE["accent"],
                   "activeforeground": theme.PALETTE["sel_fg"]}
        bar = Menu(self)
        file_menu = Menu(bar, tearoff=False, **colours)
        file_menu.add_command(label=texts.OPEN_FILE, command=self.open_file)
        file_menu.add_command(label=texts.PLANS, command=self.plans)
        file_menu.add_command(label=texts.FILES, command=self.files)
        file_menu.add_separator()
        for label, kind in ((texts.SAVE_BIN, "bin"), (texts.SAVE_IMG, "img"), (texts.EXPORT_CSV, "csv"), (texts.SAVE_PROJECT, "project")):
            file_menu.add_command(label=label, command=lambda k=kind: self.save_from(self.selected, k))
        file_menu.add_command(label=texts.IMPORT_CSV, command=lambda: self.import_csv(self.selected))
        file_menu.add_separator()
        file_menu.add_command(label="Exit", command=self.quit_app)
        bar.add_cascade(label="File", menu=file_menu)
        self.configure(menu=bar)

    # ------------------------------------------------------------------ status, errors, busy
    def say(self, text: str, error: bool = False) -> None:
        self.status.configure(text=text, style="StatusError.TLabel" if error else "Status.TLabel")

    def show_error(self, error: ApiError, retry=None, on_model=None) -> None:
        if error.cancelled:
            self.say(error.message)
            return
        self.say(logic.split_sentence(error.message)[0], error=True)
        ErrorDialog(self, error.code, error.message, retry, on_model)

    def guard(self) -> bool:
        """True (and a status line saying so) while a read or write is running: nothing else may start."""
        if self.busy:
            self.say(texts.BUSY_TEXT, error=True)
        return self.busy

    def report_callback_exception(self, exc, val, tb) -> None:
        """A failure in a button's or a timer's own code: the core's sentence if it has one, else one plain sentence;
        the details go to the logs folder, never to the screen."""
        if isinstance(val, ApiError):
            self.show_error(val)
            return
        try:
            paths.LOGS.mkdir(parents=True, exist_ok=True)
            with open(paths.LOGS / "app-errors.log", "a", encoding="utf-8") as f:
                f.write("\n--- window\n" + "".join(traceback.format_exception(exc, val, tb)))
        except OSError:
            pass
        self.say(texts.INTERNAL_TEXT, error=True)

    def quit_app(self) -> None:
        """Close the app, but never in the middle of a read or a write: a write cut short leaves the radio half written."""
        if not self.guard():
            self.destroy()

    def reveal(self, path: str) -> None:
        """Show a saved file's folder in Explorer."""
        try:
            target = Path(path)
            os.startfile(str(target if target.is_dir() else target.parent))  # noqa: S606 - opening a folder the app just wrote
        except (OSError, AttributeError):
            pass

    # ------------------------------------------------------------------ jobs
    def run_job(self, work, done, report=None) -> CancelToken:
        """Run ``work(report, cancel)`` off the window's thread; ``done(result or ApiError)`` is called back on it."""
        token = CancelToken()
        gc.collect()   # closed dialogs are freed here, on the window's thread, not later on the worker's
        self.busy = True
        self.read_button.state(["disabled"])
        # The worker must hold nothing of the window: an object of Tk that is freed on the worker's thread calls Tk
        # from the wrong thread. So the callbacks stay here, and the worker only knows the queue.
        self._job = (report, done)
        q = self.q

        def progress(cur, total, msg) -> None:
            q.put(("progress", (int(cur), int(total), str(msg))))

        def worker() -> None:
            try:
                result = work(progress, token)
            except ApiError as e:
                result = e
            except Exception:  # noqa: BLE001 - a bug in the job: say one plain sentence, keep the details in the log
                try:
                    paths.LOGS.mkdir(parents=True, exist_ok=True)
                    with open(paths.LOGS / "app-errors.log", "a", encoding="utf-8") as f:
                        f.write("\n--- job\n" + traceback.format_exc())
                except OSError:
                    pass
                result = ApiError(api.INTERNAL, texts.INTERNAL_TEXT)
            q.put(("done", result))
        threading.Thread(target=worker, daemon=True).start()
        return token

    def background(self, work, done) -> None:
        """Run ``work()`` off the window's thread without making the app busy (a folder search);
        ``done(result or ApiError)`` is called back on the window's thread."""
        self._call_id += 1
        key = self._call_id
        self._calls[key] = done
        q = self.q

        def worker() -> None:
            try:
                result = work()
            except ApiError as e:
                result = e
            except Exception:  # noqa: BLE001
                result = ApiError(api.INTERNAL, texts.INTERNAL_TEXT)
            q.put(("call", (key, result)))
        threading.Thread(target=worker, daemon=True).start()

    def _poll(self) -> None:
        try:
            while True:
                kind, payload = self.q.get_nowait()
                report, done = self._job
                try:
                    if kind == "call":
                        callback = self._calls.pop(payload[0], None)
                        if callback is not None:
                            callback(payload[1])
                    elif kind == "progress":
                        if report is not None:
                            report(*payload)
                    else:
                        self.busy = False
                        self._job = (None, None)
                        self.read_button.state(["!disabled"])
                        done(payload)
                except TclError:
                    pass   # the dialog that wanted this was closed
        except queue.Empty:
            pass
        finally:
            self.after(50, self._poll)   # whatever a callback did: a poll that stops leaves the app busy for good

    # ------------------------------------------------------------------ the cable
    @property
    def bluetooth(self) -> bool:
        """True while a Bluetooth radio, not the cable, is the port."""
        return self.ble is not None

    def bluetooth_sheet(self) -> None:
        from .dialogs import BluetoothDialog
        if self.ble_scan_factory is not None and not self.guard():
            BluetoothDialog(self)

    def use_bluetooth(self, radio) -> None:
        """Make a radio found by the scan the port: Read and Write go over Bluetooth until Use the cable."""
        self.ble = radio
        self._show_port()
        self.refresh_list_only()

    def use_cable(self) -> None:
        if self.guard():
            return
        self.ble = None
        self._show_port()
        self.refresh_list_only()

    def refresh_cables(self) -> None:
        try:
            cables = registry.list_cables()
        except Exception:  # noqa: BLE001 - a port list that fails is the same as no cable
            cables = []
        if cables == self.cables:
            return
        self.cables = cables
        devices = [dev for dev, _ in cables]
        if self.port.get() not in devices:
            self.port.set(devices[0] if devices else "")
        self._show_port()

    def _show_port(self) -> None:
        """The line above Read: the Bluetooth radio in use, or the cable (a chooser when there are several)."""
        cables = self.cables or []
        self.bt_link.configure(text=texts.USE_CABLE if self.bluetooth else texts.USE_BLUETOOTH)
        if self.bluetooth:
            self.cable_text.configure(text=texts.bluetooth_port(self.cable_label()), style="Accent.TLabel", cursor="hand2")
            self.cable_box.pack_forget()
            return
        self.cable_text.configure(cursor="")
        if not cables:
            self.cable_text.configure(text=texts.NO_CABLE, style="Warn.TLabel")
            self.cable_box.pack_forget()
        elif len(cables) == 1:
            self.cable_text.configure(text=texts.cable_found(cables[0][1]), style="Accent.TLabel")
            self.cable_box.pack_forget()
        else:
            self.cable_text.configure(text=texts.cables_found(len(cables)), style="Accent.TLabel")
            self.cable_box.configure(values=[label for _, label in cables])
            self.cable_box.set(self.cable_label())
            self.cable_box.pack(anchor="w", pady=(4, 0), after=self.cable_text)

    def _cable_chosen(self) -> None:
        self.port.set(next((dev for dev, label in self.cables or [] if label == self.cable_box.get()), self.port.get()))

    def _cable_tick(self) -> None:
        if not self.busy:
            self.refresh_cables()
        self.after(CABLE_TICK_MS, self._cable_tick)

    def cable_label(self, port: str = "") -> str:
        if not port and self.ble is not None:
            from .bledevice import bluetooth_label
            return bluetooth_label(self.ble.name, self.ble.address)
        port = port or self.port.get()
        return next((label for dev, label in self.cables or [] if dev == port), port)

    def has_cable(self, port: str = "") -> bool:
        return self.device_factory is not None or self.bluetooth or bool(port or self.port.get())

    def make_device(self, port: str = ""):
        if self.device_factory is not None:
            return self.device_factory()
        if not port and self.ble is not None:
            from .bledevice import BleSerialDevice
            return BleSerialDevice(self.ble.address, self.cable_label(), scanned=self.ble.device)
        port = port or self.port.get()
        return PcSerialDevice(port, self.cable_label(port))

    def _no_cable(self, retry) -> None:
        self.show_error(ApiError("cable_error", texts.NO_CABLE + ". Then try again."), retry=retry)

    # ------------------------------------------------------------------ my radios
    def refresh(self, status: str | None = None) -> None:
        """Redraw the radio list and the open page from the API; ``status`` goes to the status line."""
        try:
            radios = api.call("radios")
        except ApiError as e:
            radios = []
            self.say(e.message, error=True)
        self.radios = radios
        for child in self.cards.winfo_children():
            child.destroy()
        if not radios:
            ttk.Label(self.cards, text=texts.no_radios(self.bluetooth), style="Dim.TLabel", wraplength=LEFT_WIDTH - 60,
                      justify="left").pack(anchor="w")
        for r in radios:
            self._card(r)
        if self.selected and not any(r["id"] == self.selected for r in radios):
            self._close_page()
        elif self.page is not None:
            self.page.refresh()
        if status:
            self.say(status)

    def _card(self, r: dict) -> None:
        chosen = r["id"] == self.selected
        prefix = "CardSel" if chosen else "Card"
        card = ttk.Frame(self.cards, style=f"{prefix}.TFrame", padding=(8, 6), cursor="hand2")
        card.pack(fill="x", pady=2)
        wrap = LEFT_WIDTH - 80
        lines = [(r["name"], f"{prefix}Name.TLabel"), (texts.model_line(r["model"], r["channels"]), f"{prefix}Dim.TLabel")]
        about = " · ".join(p for p in (texts.last_read(r["last_read_text"]) if r["last_read_text"] else "", texts.backups(r["backups"])) if p)
        lines.append((about, f"{prefix}Dim.TLabel"))
        state = texts.state_word(r["state"])
        if state:
            lines.append((state, f"{prefix}Warn.TLabel"))
        widgets = [card]
        for text, style in lines:
            label = ttk.Label(card, text=text, style=style, wraplength=wrap, justify="left", cursor="hand2")
            label.pack(anchor="w")
            widgets.append(label)
        for w in widgets:
            w.bind("<Button-1>", lambda e, rid=r["id"]: self.open_radio(rid))
            w.bind("<Button-3>", lambda e, radio=r: self._card_menu(e, radio))

    def _card_menu(self, event, radio: dict) -> None:
        menu = Menu(self, tearoff=False, bg=theme.PALETTE["panel"], fg=theme.PALETTE["text"],
                    activebackground=theme.PALETTE["accent"], activeforeground=theme.PALETTE["sel_fg"])
        menu.add_command(label=texts.OPEN, command=lambda: self.open_radio(radio["id"]))
        menu.add_command(label=texts.RENAME, command=lambda: RenameDialog(self, radio["id"], radio["name"]))
        menu.add_command(label=texts.DELETE_RADIO, command=lambda: None if self.guard() else DeleteRadioDialog(self, radio["id"], radio["name"]))
        menu.tk_popup(event.x_root, event.y_root)

    def open_radio(self, radio_id: str, banner: str | None = None) -> None:
        """Show a radio's page; ``banner`` is the sentence about what just happened to it."""
        if self.page is not None and self.selected == radio_id:
            self.page.refresh(banner)
        else:
            self._close_page(redraw=False)
            self.selected = radio_id
            self.empty.grid_forget()
            self.page = RadioPage(self.right, self, radio_id)
            self.page.grid(row=0, column=0, sticky="nsew")
            if banner:
                self.page.refresh(banner)
        self.refresh_list_only()
        if banner:
            self.say(logic.split_sentence(banner)[0])

    def refresh_list_only(self) -> None:
        page, self.page = self.page, None    # redraw the cards without redrawing the page
        try:
            self.refresh()
        finally:
            self.page = page

    def _close_page(self, redraw: bool = True) -> None:
        if self.page is not None:
            self.page.destroy()
            self.page = None
        self.selected = ""
        self.empty.grid(row=0, column=0, sticky="nw")
        if redraw:
            self.refresh_list_only()

    def radio_deleted(self, radio_id: str) -> None:
        if self.selected == radio_id:
            self._close_page(redraw=False)
        self.refresh()

    # ------------------------------------------------------------------ reading
    def read_radio(self, model: str = AUTO, port: str = "") -> None:
        if self.guard():
            return
        if not self.has_cable(port):
            self._no_cable(lambda: self.read_radio(model, port))
            return
        device = self.make_device(port)
        token_box: list = []
        dialog = ReadingDialog(self, on_cancel=lambda: token_box and token_box[0].cancel())

        def done(result) -> None:
            dialog.close()
            if isinstance(result, ApiError):
                self.show_error(result, retry=lambda: self.read_radio(model, port), on_model=lambda: self.choose_model(port))
                return
            if result.get("needs_model"):
                WhichModelDialog(self, result["question"], result["models"], result["preferred"], lambda m: self.read_radio(m, port))
                return
            self.say(texts.FOUND_PREFIX + texts.model_name(result["model"]) + ".")
            self.which_radio(result)

        cable = self.cable_label(port)
        token_box.append(self.run_job(lambda report, cancel: api.call("read", device, report, cancel, model, cable), done, dialog.report))

    def choose_model(self, port: str = "") -> None:
        if self.guard():
            return
        try:
            ports = [(dev, f"{dev}  {about}") for dev, about in registry.list_ports()]
        except Exception:  # noqa: BLE001
            ports = []
        ModelPickerDialog(self, lambda model, chosen: self.read_radio(model, chosen or port), ports, port or self.port.get())

    def which_radio(self, pending: dict) -> None:
        WhichRadioDialog(self, pending, lambda res: self.open_radio(res["radio_id"], banner=res["banner"]))

    # ------------------------------------------------------------------ writing and moving
    def experimental_note(self, model: str) -> str:
        """A CHIRP driver's caution, the first time this model is written in this session; else ""."""
        if model in self._noted:
            return ""
        self._noted.add(model)
        return api.experimental_warning(model)

    def write_radio(self, radio_id: str) -> None:
        if self.guard():
            return
        if not self.has_cable():
            self._no_cable(lambda: self.write_radio(radio_id))
            return
        try:
            page = api.call("radio_page", radio_id)
        except ApiError as e:
            self.show_error(e)
            return
        WriteDialog(self, page)

    def apply_move(self, radio_id: str, plan: logic.MoveRequest, parent=None) -> bool:
        """Move channels as planned, asking first when something is replaced or left out. True when moved."""
        try:
            numbers = api.dumps(list(plan.numbers))
            notes = api.call("move_channels", radio_id, numbers, plan.start, True)["notes"]
            if plan.needs_confirm and not messagebox.askyesno(texts.MOVE_CONFIRM_TITLE, logic.move_confirm_text(plan, notes),
                                                              parent=parent or self):
                return False
            api.call("move_channels", radio_id, numbers, plan.start, False)
        except ApiError as e:
            self.show_error(e)
            return False
        self.refresh(texts.MOVED)
        if self.page is not None and self.page.radio_id == radio_id:
            self.page.select_numbers(plan.destinations)
        return True

    # ------------------------------------------------------------------ files
    def open_file(self) -> None:
        if self.guard():
            return
        path = filedialog.askopenfilename(title=texts.OPEN_FILE, filetypes=OPEN_TYPES, parent=self)
        if path:
            self.open_path(path)

    def open_path(self, path: str, model_hint: str = AUTO) -> None:
        """Open a backup, a CHIRP image, a shared radio, a channel plan or CSV channels."""
        suffix = Path(path).suffix.lower()
        if suffix == ".walkieplan":
            from .plans import import_plan
            import_plan(self, path)
            return
        if suffix == ".csv":
            self.import_csv(self.selected, path)
            return
        try:
            res = api.call("open_file", path, model_hint)
        except ApiError as e:
            if e.code == "file_model_unknown":
                self.show_error(e, on_model=lambda: ModelPickerDialog(self, lambda model, port: self.open_path(path, model), action=texts.OPEN))
            else:
                self.show_error(e)
            return
        if "radio_id" in res:          # a shared radio: a new radio every time
            self.open_radio(res["radio_id"], banner=res["banner"])
        else:
            self.which_radio(res)

    def import_csv(self, radio_id: str = "", path: str = "") -> None:
        if self.guard():
            return
        if not radio_id:
            from .files import PickRadioDialog
            radios = [r for r in api.call("radios") if logic.has_image(r)]
            if not radios:
                self.say("Read a radio first: CSV channels go into one of your radios.", error=True)
                return
            PickRadioDialog(self, texts.IMPORT_CSV, radios, lambda rid: self.import_csv(rid, path))
            return
        path = path or filedialog.askopenfilename(title=texts.IMPORT_CSV, filetypes=[("CSV channels", "*.csv"), ("All files", "*.*")], parent=self)
        if not path:
            return
        try:
            name = api.call("radio_page", radio_id)["name"]
            preview = api.call("import_csv", radio_id, path, True)
            if not preview["count"]:
                self.say(texts.CSV_NOTHING, error=True)
                return
            question = "\n".join([texts.csv_preview(preview["count"], preview["first"], name), *preview["notes"]])
            if not messagebox.askyesno(texts.CSV_TITLE, question, parent=self):
                return
            done = api.call("import_csv", radio_id, path, False)
        except ApiError as e:
            self.show_error(e)
            return
        self.open_radio(radio_id)
        self.refresh(texts.csv_imported(done["count"], name))

    def save_from(self, radio_id: str, kind: str) -> None:
        if not radio_id:
            self.say(texts.NO_RADIO_OPEN, error=True)
            return
        call, ext, types = SAVE_KINDS[kind]
        try:
            name = api.call("radio_page", radio_id)["name"]
        except ApiError as e:
            self.show_error(e)
            return
        safe = "".join(c if c.isalnum() or c in "-_ " else "_" for c in name).strip() or "radio"
        path = filedialog.asksaveasfilename(parent=self, defaultextension=ext, filetypes=types, initialfile=safe + ext,
                                            initialdir=str(paths.EXPORTS))
        if not path:
            return
        try:
            count = api.call(call, radio_id, path)
        except ApiError as e:
            self.show_error(e)
            return
        self.say(texts.exported(count, Path(path).name) if kind == "csv" else texts.saved(Path(path).name))

    # ------------------------------------------------------------------ the other windows
    def copy_between(self) -> None:
        if not self.guard():
            CopyDialog(self)

    def plans(self) -> None:
        from .plans import PlansWindow
        if not self.guard():
            PlansWindow(self)

    def files(self) -> None:
        from .files import FilesWindow
        if not self.guard():
            FilesWindow(self)

    def lab(self) -> None:
        from .lab_window import RadioLabWindow
        RadioLabWindow(self)

    def chirp_library(self) -> None:
        from .chirp_dialog import ChirpLibraryDialog
        ChirpLibraryDialog(self)

    def refresh_models(self) -> None:
        """The Lab calls this after saving a driver. The model picker reads the list each time it opens."""


def main(argv=None) -> None:
    argv = sys.argv[1:] if argv is None else argv
    app = App()
    if "--selftest" in argv:   # build the window, read the lists and close: used by the automated check
        app.update()
        print("selftest window:", app.title(), APP_VERSION, "| radios:", len(app.radios), "| plans:", len(api.call("plans")),
              "| icon:", app.icon_set)
        app.after(300, app.destroy)
    else:
        files = [a for a in argv if not a.startswith("--") and Path(a).is_file()]
        if files:   # a .walkie, .walkieplan, .bin or .img handed to the app
            app.after(200, lambda: app.open_path(files[0]))
    app.mainloop()


if __name__ == "__main__":
    main()
