"""The dialogs of the radio-first Windows screens: reading, which radio, which model, errors, write, copy,
backups and the channel editors. Each mirrors a sheet or dialog of the Android app and uses the same words.

No dialog blocks: each takes callbacks and returns at once, so the window stays responsive and the tests can drive
it. Yes/No questions use the standard message boxes.
"""
from __future__ import annotations

from tkinter import BooleanVar, StringVar, TclError, Toplevel, messagebox, ttk

from . import api, logic, texts, theme
from .api import ApiError
from .widgets import FlowFrame

WRAP = 460


class Sheet(Toplevel):
    """A dialog over the main window: themed, closes on Escape, and registers itself as ``app.sheet``."""

    def __init__(self, app, title: str) -> None:
        super().__init__(app)
        theme.paint(self)
        self.app = app
        self.title(title)
        self.body = ttk.Frame(self, padding=14)
        self.body.pack(fill="both", expand=True)
        self.bind("<Escape>", lambda e: self.cancel())
        self.protocol("WM_DELETE_WINDOW", self.cancel)
        self._previous = getattr(app, "sheet", None)
        app.sheet = self
        try:
            self.transient(app)
            self.grab_set()
        except TclError:   # the main window is not on screen (tests): the dialog works without being modal
            pass
        self.after_idle(self._place)

    def _place(self) -> None:
        try:
            self.update_idletasks()
            x = self.app.winfo_rootx() + max(0, (self.app.winfo_width() - self.winfo_reqwidth()) // 2)
            y = self.app.winfo_rooty() + max(0, (self.app.winfo_height() - self.winfo_reqheight()) // 3)
            self.geometry(f"+{x}+{y}")
        except TclError:
            pass

    def cancel(self) -> None:
        self.close()

    def close(self) -> None:
        previous = self._previous if self._previous is not None and self._previous.winfo_exists() else None
        if getattr(self.app, "sheet", None) is self:
            self.app.sheet = previous
        try:
            self.destroy()
        except TclError:
            pass
        if previous is not None:      # the dialog underneath is modal again, not the main window behind it
            try:
                previous.grab_set()
            except TclError:
                pass

    # ------------------------------------------------------------------ building blocks
    def text(self, text: str, style: str = "TLabel", pady=(0, 8), parent=None) -> ttk.Label:
        label = ttk.Label(parent or self.body, text=text, style=style, wraplength=WRAP, justify="left")
        label.pack(anchor="w", fill="x", pady=pady)
        return label

    def buttons(self, *specs, parent=None) -> dict:
        """A wrapping row of buttons; each spec is (label, command) or (label, command, style)."""
        row = FlowFrame(parent or self.body)
        row.pack(fill="x", pady=(10, 0))
        made = {}
        for spec in specs:
            label, command = spec[0], spec[1]
            made[label] = row.add(ttk.Button(row, text=label, command=command, style=spec[2] if len(spec) > 2 else "TButton"))
        return made

    def field(self, grid, row: int, label: str, var, hint: str = "", width: int = 26, state: str = "normal") -> ttk.Entry:
        ttk.Label(grid, text=label).grid(row=row, column=0, sticky="w", pady=3, padx=(0, 10))
        entry = ttk.Entry(grid, textvariable=var, width=width, state=state)
        entry.grid(row=row, column=1, sticky="ew", pady=3)
        if hint:
            ttk.Label(grid, text=hint, style="Dim.TLabel").grid(row=row, column=2, sticky="w", padx=(10, 0))
        return entry

    def choice(self, grid, row: int, label: str, var, values, width: int = 24) -> ttk.Combobox:
        ttk.Label(grid, text=label).grid(row=row, column=0, sticky="w", pady=3, padx=(0, 10))
        box = ttk.Combobox(grid, textvariable=var, values=list(values), state="readonly", width=width)
        box.grid(row=row, column=1, sticky="w", pady=3)
        return box


# ---------------------------------------------------------------------------- reading

class ReadingDialog(Sheet):
    """Three steps with ticks, a bar and Cancel, driven by the read's progress reports."""

    def __init__(self, app, on_cancel) -> None:
        super().__init__(app, texts.READING_TITLE)
        self.on_cancel = on_cancel
        self.view = logic.ReadingView()
        self.found = self.text("", "Big.TLabel")
        self.steps = [self.text("", pady=(0, 3)) for _ in range(3)]
        self.bar = ttk.Progressbar(self.body, mode="determinate", maximum=1000, length=WRAP)
        self.bar.pack(fill="x", pady=(8, 8))
        self.text(texts.keep_on(app.bluetooth), "Dim.TLabel")
        self.buttons((texts.CANCEL, self.cancel, "Quiet.TButton"))
        self._moving = False
        self.render()

    def report(self, cur: int, total: int, msg: str) -> None:
        self.view = logic.next_reading_view(self.view, cur, total, msg)
        self.render()

    def render(self) -> None:
        v = self.view
        self.found.configure(text=(texts.FOUND_PREFIX + v.found) if v.found else texts.READING_TITLE)
        lines = (v.identify_line, v.read_line, texts.STEP_SAVE)
        for i, (label, line) in enumerate(zip(self.steps, lines)):
            mark = "✓" if i < v.step else ("›" if i == v.step else " ")
            label.configure(text=f"{mark} {line}", style="TLabel" if i == v.step else ("Accent.TLabel" if i < v.step else "Dim.TLabel"))
        if v.searching and not self._moving:
            self.bar.configure(mode="indeterminate")
            self.bar.start(60)
            self._moving = True
        elif not v.searching:
            if self._moving:
                self.bar.stop()
                self.bar.configure(mode="determinate")
                self._moving = False
            self.bar["value"] = int(v.fraction * 1000)

    def cancel(self) -> None:
        self.on_cancel()   # the job ends with "cancelled" and closes the dialog


class WhichModelDialog(Sheet):
    """Several models answer the same handshake: the user says which one this is."""

    def __init__(self, app, question: str, models: list, preferred: str, on_pick) -> None:
        super().__init__(app, texts.WHICH_MODEL_TITLE)
        self.on_pick = on_pick
        self.models = list(models)
        self.text(question)
        self.choice_var = StringVar(value=logic.initial_model(self.models, preferred))
        for model in self.models:
            ttk.Radiobutton(self.body, text=texts.model_name(model), value=model, variable=self.choice_var).pack(anchor="w", pady=1)
        self.buttons((texts.READ_WITH_MODEL, self.pick), (texts.CANCEL, self.cancel, "Quiet.TButton"))

    def pick(self) -> None:
        model = self.choice_var.get()
        self.close()
        if model:
            self.on_pick(model)


class ModelPickerDialog(Sheet):
    """The fallback behind "Can't find your radio?": our drivers first, then CHIRP's by vendor, with a search box."""

    def __init__(self, app, on_pick, ports=None, port: str = "", action: str = texts.READ_WITH_MODEL) -> None:
        super().__init__(app, texts.PICKER_TITLE)
        self.on_pick = on_pick
        self.models = api.models()
        self.text(texts.PICKER_SUBTITLE, "Dim.TLabel")
        top = ttk.Frame(self.body)
        top.pack(fill="x")
        top.columnconfigure(1, weight=1)
        self.query = StringVar()
        self.field(top, 0, texts.SEARCH_FIELD, self.query, width=30)
        self.ports = list(ports or [])            # (device, label): any COM port, for an unusual cable
        self.port_var = StringVar(value=next((label for dev, label in self.ports if dev == port), ""))
        if self.ports:
            self.choice(top, 1, texts.PICKER_CABLE, self.port_var, [label for _, label in self.ports], width=34)
        holder = ttk.Frame(self.body)
        holder.pack(fill="both", expand=True, pady=(8, 0))
        self.tree = ttk.Treeview(holder, show="tree", selectmode="browse", height=14)
        scroll = ttk.Scrollbar(holder, orient="vertical", command=self.tree.yview)
        self.tree.configure(yscrollcommand=scroll.set)
        scroll.pack(side="right", fill="y")
        self.tree.pack(side="left", fill="both", expand=True)
        self.tree.column("#0", width=WRAP)
        self.none = self.text("", "Dim.TLabel", pady=(4, 0))
        self.buttons((action, self.pick), (texts.CANCEL, self.cancel, "Quiet.TButton"))
        self.tree.bind("<Double-1>", lambda e: self.pick())
        self.query.trace_add("write", lambda *a: self.fill())
        self.fill()

    def fill(self) -> None:
        self.tree.delete(*self.tree.get_children())
        query = self.query.get()
        groups = logic.model_groups(self.models, query)
        for i, (title, names) in enumerate(groups):
            parent = self.tree.insert("", "end", text=title, open=bool(query.strip()) or i == 0, tags=("group",))
            for name in names:
                self.tree.insert(parent, "end", iid=f"m:{name}", text=texts.model_name(name))
        self.none.configure(text="" if groups else texts.NO_MODEL_MATCHES)

    def selected(self) -> str:
        chosen = self.tree.selection()
        return chosen[0][2:] if chosen and chosen[0].startswith("m:") else ""

    def pick(self) -> None:
        model = self.selected()
        if not model:
            return
        port = next((dev for dev, label in self.ports if label == self.port_var.get()), "")
        self.close()
        self.on_pick(model, port)


class WhichRadioDialog(Sheet):
    """After a read (or an opened file): "This is a <model>. Which one?" with the user's radios of that model."""

    def __init__(self, app, pending: dict, on_done) -> None:
        super().__init__(app, logic.which_radio_title(pending))
        self.pending, self.on_done = pending, on_done
        candidates = pending.get("candidates", [])
        self.text(logic.which_radio_title(pending), "Big.TLabel")
        self.pick = StringVar(value="")
        if candidates:
            self.text(texts.only_your(pending["model"]), "Dim.TLabel")
            for c in candidates:
                bits = [texts.last_read(c["last_read_text"]) if c.get("last_read_text") else "", c.get("hint", "")]
                detail = " · ".join(b for b in bits if b)
                ttk.Radiobutton(self.body, text=c["name"] + (f"   ({detail})" if detail else ""), value=c["id"],
                                variable=self.pick, command=self._changed).pack(anchor="w", pady=2)
            ttk.Radiobutton(self.body, text=texts.NEW_RADIO, value="", variable=self.pick, command=self._changed).pack(anchor="w", pady=2)
            self.pick.set(logic.initial_choice(candidates))
        grid = ttk.Frame(self.body)
        grid.pack(fill="x", pady=(6, 0))
        grid.columnconfigure(1, weight=1)
        self.name = StringVar(value=pending.get("suggested_name", ""))
        self.name_entry = self.field(grid, 0, texts.NAME_FIELD, self.name, width=34)
        self.text(texts.NAME_IS_LABEL, "Dim.TLabel", pady=(6, 0))
        self.error = self.text("", "Danger.TLabel", pady=(4, 0))
        self.buttons((texts.OPEN, self.ok), (texts.CANCEL, self.cancel, "Quiet.TButton"))
        self.bind("<Return>", lambda e: self.ok())
        self._changed()

    def _changed(self) -> None:
        self.name_entry.state(["!disabled"] if not self.pick.get() else ["disabled"])

    def ok(self) -> None:
        radio_id, name = self.pick.get(), self.name.get().strip()
        replace = False
        if radio_id and logic.open_replaces_edits(self.pending, radio_id):
            radio = next(c for c in self.pending["candidates"] if c["id"] == radio_id)
            file = logic.source_file_name(self.pending.get("source", "")) or ""
            if not messagebox.askyesno(texts.REPLACE_EDITS_TITLE, texts.replace_edits_confirm(radio["name"], file), parent=self):
                return
            replace = True
        try:
            result = api.call("assign", self.pending["staged"], radio_id, "" if radio_id else name, replace)
        except ApiError as e:
            if e.code == "name_required":
                self.error.configure(text=e.message)
                return
            self.close()
            self.app.show_error(e)
            return
        self.close()
        self.on_done(result)


class ErrorDialog(Sheet):
    """A failure in plain words: the first sentence as the title, the rest under it, and what to do next."""

    def __init__(self, app, code: str, message: str, retry=None, on_model=None) -> None:
        title, body = logic.split_sentence(message)
        super().__init__(app, title)
        self.code = code
        self.text(title, "Big.TLabel")
        if body:
            self.text(body)
        actions = {texts.TRY_AGAIN: retry, texts.CHOOSE_MODEL: on_model, texts.CLOSE: None}
        specs = []
        for label in logic.error_buttons(code, retry is not None, on_model is not None):
            specs.append((label, lambda fn=actions[label]: self._act(fn), "TButton" if label != texts.CLOSE else "Quiet.TButton"))
        self.made = self.buttons(*specs)

    def _act(self, fn) -> None:
        self.close()
        if fn is not None:
            fn()


# ---------------------------------------------------------------------------- Bluetooth

class BluetoothDialog(Sheet):
    """Radios nearby: a scan that lists radios in Wireless CPS mode first; choosing one makes it the port."""

    POLL_MS = 300

    def __init__(self, app) -> None:
        super().__init__(app, texts.BT_TITLE)
        self.rows: list = []
        self.text(texts.BT_TITLE, "Big.TLabel")
        self.text(texts.BT_HINT)
        self.status = self.text("", "Dim.TLabel", pady=(0, 6))
        holder = ttk.Frame(self.body)
        holder.pack(fill="both", expand=True)
        self.tree = ttk.Treeview(holder, columns=[c[0] for c in texts.BT_COLUMNS], show="headings", selectmode="browse", height=7)
        for key, title, width in texts.BT_COLUMNS:
            self.tree.heading(key, text=title, anchor="w")
            self.tree.column(key, width=width, anchor="w")
        scroll = ttk.Scrollbar(holder, orient="vertical", command=self.tree.yview)
        self.tree.configure(yscrollcommand=scroll.set)
        scroll.pack(side="right", fill="y")
        self.tree.pack(side="left", fill="both", expand=True)
        self.tree.tag_configure("radio", foreground=theme.PALETTE["accent"])
        self.tree.tag_configure("other", foreground=theme.PALETTE["dim"])
        self.tree.bind("<Double-1>", lambda e: self.pick())
        self.show_all = BooleanVar(value=False)
        ttk.Checkbutton(self.body, text=texts.BT_SHOW_ALL, variable=self.show_all, command=self.render).pack(anchor="w", pady=(6, 0))
        specs = [(texts.BT_USE, self.pick), (texts.SEARCH_AGAIN, self.search)]
        if app.bluetooth:
            specs.append((texts.USE_CABLE, self.use_cable))
        specs.append((texts.CANCEL, self.cancel, "Quiet.TButton"))
        self.made = self.buttons(*specs)
        self.scan = app.ble_scan_factory()
        self._after = None
        self.search()

    def search(self) -> None:
        self.scan.start()
        self.poll()

    def poll(self) -> None:
        self._after = None
        self.rows = self.scan.radios()
        self.render()
        if self.scan.scanning:
            self._after = self.after(self.POLL_MS, self.poll)

    def shown(self) -> list:
        radios = [r for r in self.rows if r.looks_like_radio]
        return radios + [r for r in self.rows if not r.looks_like_radio] if self.show_all.get() else radios

    def render(self) -> None:
        from .bledevice import address_tail, signal_bars
        shown = self.shown()
        chosen = self.tree.selection()
        self.tree.delete(*self.tree.get_children())
        for r in shown:
            self.tree.insert("", "end", iid=r.address, tags=("radio" if r.looks_like_radio else "other",),
                             values=(r.name or texts.BT_NO_NAME, address_tail(r.address), texts.signal(signal_bars(r.rssi))))
        if chosen and self.tree.exists(chosen[0]):
            self.tree.selection_set(chosen[0])
        elif len(shown) == 1 and shown[0].looks_like_radio:
            self.tree.selection_set(shown[0].address)
        if self.scan.error:
            self.status.configure(text=self.scan.error, style="Warn.TLabel")
        else:
            self.status.configure(text=texts.BT_SCANNING if self.scan.scanning else ("" if shown else texts.BT_NONE), style="Dim.TLabel")

    def pick(self) -> None:
        chosen = self.tree.selection()
        radio = next((r for r in self.rows if chosen and r.address == chosen[0]), None)
        if radio is None:
            return
        self.close()
        self.app.use_bluetooth(radio)

    def use_cable(self) -> None:
        self.close()
        self.app.use_cable()

    def close(self) -> None:
        if self._after is not None:
            self.after_cancel(self._after)
            self._after = None
        self.scan.stop()
        super().close()


# ---------------------------------------------------------------------------- write

class WriteDialog(Sheet):
    """Write to <name>: the confirm, the three steps (Cancel in step 1 only), then the result."""

    def __init__(self, app, page: dict) -> None:
        super().__init__(app, texts.write_to(page["name"]))
        self.page = page
        self.view = logic.WriteView()
        self.cancel_token = None
        self.running = False
        used = len(logic.used_numbers(page["rows"]))
        self.text(texts.write_confirm_bluetooth(page["name"], used, app.cable_label()) if app.bluetooth
                  else texts.write_confirm(page["name"], used))
        warning = app.experimental_note(page["model"])
        if warning:
            self.text(texts.EXPERIMENTAL_TITLE, "Heading.TLabel", pady=(4, 2))
            self.text(warning, "Warn.TLabel")
        self.made = self.buttons((texts.WRITE_TO_RADIO, self.start), (texts.CANCEL, self.cancel, "Quiet.TButton"))

    def _clear(self) -> None:
        for child in self.body.winfo_children():
            child.destroy()

    def start(self) -> None:
        self._clear()
        self.title(texts.writing_title(self.page["name"]))
        self.text(texts.writing_title(self.page["name"]), "Big.TLabel")
        self.steps = [self.text("", pady=(0, 3)) for _ in range(3)]
        self.bar = ttk.Progressbar(self.body, mode="determinate", maximum=1000, length=WRAP)
        self.bar.pack(fill="x", pady=(8, 8))
        self.text(texts.keep_on(self.app.bluetooth), "Dim.TLabel")
        self.cancel_button = self.buttons((texts.CANCEL, self.cancel, "Quiet.TButton"))[texts.CANCEL]
        self.running = True
        self.render()
        radio_id, device = self.page["id"], self.app.make_device()   # the job itself holds nothing of this dialog
        self.cancel_token = self.app.run_job(
            lambda report, cancel: api.call("write", device, radio_id, report, cancel), self.finished, self.report)

    def report(self, cur: int, total: int, msg: str) -> None:
        if not self.running:
            return
        self.view = logic.next_write_view(self.view, cur, total, msg)
        self.render()

    def render(self) -> None:
        v = self.view
        for k, label in enumerate(self.steps, 1):
            mark = "✓" if k < v.step else ("›" if k == v.step else " ")
            label.configure(text=f"{mark} {logic.write_step_line(v, k)}",
                            style="TLabel" if k == v.step else ("Accent.TLabel" if k < v.step else "Dim.TLabel"))
        self.bar["value"] = int(v.fraction * 1000)
        if not logic.write_cancel_visible(v):
            self.cancel_button.state(["disabled"])   # writing has started: it runs to the end and is verified

    def cancel(self) -> None:
        if not self.running:
            self.close()
        elif logic.write_cancel_visible(self.view) and self.cancel_token is not None:
            self.cancel_token.cancel()

    def finished(self, result) -> None:
        self.running = False
        self.app.refresh()
        if isinstance(result, ApiError):
            self.close()
            page = self.page
            self.app.show_error(result, retry=lambda: self.app.write_radio(page["id"]))
            return
        self._clear()
        self.title(texts.WRITE_RESULT_TITLE)
        self.text(texts.WRITE_RESULT_TITLE, "Big.TLabel")
        self.text(result["banner"], "TLabel" if result["ok"] else "Warn.TLabel")
        self.app.say(logic.split_sentence(result["banner"])[0], error=not result["ok"])
        specs = []
        if result.get("mismatch"):
            specs.append((texts.RESTORE_PREVIOUS, self.restore_previous))
        specs.append((texts.CLOSE, self.close, "Quiet.TButton"))
        self.made = self.buttons(*specs)

    def restore_previous(self) -> None:
        """After a failed verify: the backup taken before the write becomes the channels, then Write is offered."""
        radio_id = self.page["id"]
        self.close()
        try:
            page = api.call("radio_page", radio_id)
            backup = logic.previous_backup(page["backups"])
            if backup is None:
                return
            # the working copy still holds the edits that were sent: restoring replaces them, so ask
            if logic.restore_needs_confirm(page["state"]) and not messagebox.askyesno(
                    texts.RESTORE_TITLE, texts.restore_confirm(backup["time_text"], page["name"]), parent=self.app):
                return
            self.app.say(api.call("restore_backup", radio_id, backup["path"]))
        except ApiError as e:
            self.app.show_error(e)
            return
        self.app.refresh()
        self.app.write_radio(radio_id)


# ---------------------------------------------------------------------------- copy

class CopyDialog(Sheet):
    """Copy N channels from <source> to [target] starting at channel [k], with a preview that is always current."""

    def __init__(self, app, src_id: str = "", numbers=()) -> None:
        super().__init__(app, texts.COPY_TITLE)
        try:
            self.radios = [r for r in api.call("radios") if logic.has_image(r)]
        except ApiError:
            self.radios = []
        self.numbers = list(numbers)
        self.by_name = dict(zip(logic.unique_labels(self.radios), self.radios))     # label -> radio
        label_of = {r["id"]: label for label, r in self.by_name.items()}
        self._after = None
        self.result = None
        if len(self.radios) < 2:
            self.text(texts.COPY_NEED_TWO if not src_id else texts.COPY_NO_TARGET)
            self.buttons((texts.CLOSE, self.close, "Quiet.TButton"))
            return
        grid = ttk.Frame(self.body)
        grid.pack(fill="x")
        source = next((r for r in self.radios if r["id"] == src_id), None)
        self.fixed_source = source is not None
        self.source = StringVar(value=label_of[(source or self.radios[0])["id"]])
        self.target = StringVar()
        self.start = StringVar()
        self.prefix = StringVar()
        self.count_label = ttk.Label(grid, text="")
        self.count_label.grid(row=0, column=0, columnspan=3, sticky="w", pady=(0, 6))
        if self.fixed_source:
            ttk.Label(grid, text="From").grid(row=1, column=0, sticky="w", padx=(0, 10))
            ttk.Label(grid, text=source["name"], style="Accent.TLabel").grid(row=1, column=1, sticky="w", pady=3)
        else:
            self.source_box = self.choice(grid, 1, "From", self.source, list(self.by_name))
            self.source_box.bind("<<ComboboxSelected>>", lambda e: self._source_changed())
        self.target_box = self.choice(grid, 2, "To", self.target, [])
        self.target_box.bind("<<ComboboxSelected>>", lambda e: self._target_changed())
        self.field(grid, 3, texts.COPY_STARTING.capitalize(), self.start, width=8)
        self.prefix_entry = self.field(grid, 4, texts.FIELD_PREFIX, self.prefix, width=14)
        self.summary = self.text("", pady=(10, 2))
        self.warning = self.text("", "Warn.TLabel", pady=(0, 2))
        self.notes = self.text("", "Dim.TLabel", pady=(0, 2))
        self.text(texts.MOVE_NOT_ON_RADIO_YET, "Dim.TLabel", pady=(4, 0))
        self.copy_button = self.buttons((texts.COPY, self.apply), (texts.CANCEL, self.cancel, "Quiet.TButton"))[texts.COPY]
        self.start.trace_add("write", lambda *a: self.schedule())
        self.prefix.trace_add("write", lambda *a: self.schedule())
        self._source_changed()

    def _source(self) -> dict:
        return self.by_name[self.source.get()]

    def _target(self):
        return self.by_name.get(self.target.get())

    def _source_changed(self) -> None:
        src = self._source()
        others = [label for label, r in self.by_name.items() if r["id"] != src["id"]]
        self.target_box.configure(values=others)
        if self.target.get() not in others:
            self.target.set(others[0])
        n = logic.copy_count(self.numbers if self.fixed_source else [], src["channels"])
        self.count_label.configure(text=f"{texts.COPY} {texts.channels(n)}")
        self._target_changed()

    def _target_changed(self) -> None:
        dst = self._target()
        try:
            page = api.call("radio_page", dst["id"])
            self.start.set(str(logic.default_start(api.call("first_free", dst["id"]), page["channel_count"])))
            names = page["name_length"] > 0
            self.prefix_entry.state(["!disabled"] if names else ["disabled"])
            self.prefix.set(api.call("default_prefix", self._source()["id"]) if names else "")
        except ApiError as e:
            self.summary.configure(text=e.message)
        self.preview()

    def schedule(self) -> None:
        if self._after is not None:
            self.after_cancel(self._after)
        self._after = self.after(250, self.preview)

    def _args(self):
        start = self.start.get().strip()
        if not start.isdigit() or int(start) < 1:
            raise ValueError(texts.COPY_BAD_START)
        numbers = self.numbers if self.fixed_source else []
        return self._source()["id"], self._target()["id"], api.dumps(numbers), int(start), self.prefix.get()

    def preview(self) -> None:
        self._after = None
        self.result = None
        try:
            res = api.call("copy_preview", *self._args())
        except (ValueError, ApiError) as e:
            self.summary.configure(text=getattr(e, "message", str(e)))
            self.warning.configure(text="")
            self.notes.configure(text="")
            self.copy_button.state(["disabled"])
            return
        self.result = res
        self.summary.configure(text=logic.copy_lands(res["count"], res["first"], res["last"], self._target()["name"]))
        self.warning.configure(text=logic.copy_overwrites(res["overwrites"]) if res["overwrites"] else "")
        self.notes.configure(text="\n".join(res["notes"]))
        self.copy_button.state(["!disabled"] if res["count"] else ["disabled"])

    def apply(self) -> None:
        self.preview()   # the preview on screen is recomputed, so the confirm names what will really happen
        res, dst = self.result, self._target()
        if res is None or not res["count"]:
            return
        if res["overwrites"] and not messagebox.askyesno(texts.COPY_CONFIRM_TITLE, logic.copy_confirm(res["overwrites"], dst["name"]), parent=self):
            return
        try:
            done = api.call("copy_apply", *self._args())
        except (ValueError, ApiError) as e:
            self.summary.configure(text=getattr(e, "message", str(e)))
            return
        self.close()
        self.app.open_radio(dst["id"], banner=done["banner"])


# ---------------------------------------------------------------------------- backups

class BackupsDialog(Sheet):
    """One radio's backups in plain dates, each with Restore, Share and Delete."""

    def __init__(self, app, radio_id: str) -> None:
        self.radio_id = radio_id
        self.page = api.call("radio_page", radio_id)
        super().__init__(app, texts.backups_title(self.page["name"]))
        self.text(texts.backups_title(self.page["name"]), "Big.TLabel")
        self.text(texts.BACKUPS_HINT, "Dim.TLabel")
        holder = ttk.Frame(self.body)
        holder.pack(fill="both", expand=True)
        self.tree = ttk.Treeview(holder, columns=("when", "what"), show="headings", selectmode="browse", height=9)
        self.tree.heading("when", text="Backup", anchor="w")
        self.tree.heading("what", text="Contents", anchor="w")
        self.tree.column("when", width=220)
        self.tree.column("what", width=260)
        scroll = ttk.Scrollbar(holder, orient="vertical", command=self.tree.yview)
        self.tree.configure(yscrollcommand=scroll.set)
        scroll.pack(side="right", fill="y")
        self.tree.pack(side="left", fill="both", expand=True)
        theme.stripe(self.tree)
        self.note = self.text("", "Dim.TLabel", pady=(6, 0))
        self.buttons((texts.RESTORE, self.restore), (texts.SHARE, self.share), (texts.DELETE, self.delete, "Danger.TButton"),
                     (texts.CLOSE, self.close, "Quiet.TButton"))
        self.fill()

    def fill(self) -> None:
        self.page = api.call("radio_page", self.radio_id)
        self.tree.delete(*self.tree.get_children())
        for i, b in enumerate(self.page["backups"]):
            self.tree.insert("", "end", iid=str(i), tags=("odd" if i % 2 else "even",),
                             values=(texts.backup_line(b["time_text"], b["kind"]), texts.backup_meta(b["channels"], b["same_as_text"])))
        if self.page["backups"]:
            self.tree.selection_set("0")
        self.note.configure(text="" if self.page["backups"] else texts.NO_BACKUPS)

    def chosen(self):
        sel = self.tree.selection()
        return self.page["backups"][int(sel[0])] if sel else None

    def restore(self) -> None:
        b = self.chosen()
        if b is None:
            return
        if logic.restore_needs_confirm(self.page["state"]) and not messagebox.askyesno(
                texts.RESTORE_TITLE, texts.restore_confirm(b["time_text"], self.page["name"]), parent=self):
            return
        try:
            banner = api.call("restore_backup", self.radio_id, b["path"])
        except ApiError as e:
            self.note.configure(text=e.message)
            return
        self.close()
        self.app.open_radio(self.radio_id, banner=banner)

    def share(self) -> None:
        b = self.chosen()
        if b is None:
            return
        try:
            path = api.call("share_backup", self.radio_id, b["path"])
        except ApiError as e:
            self.note.configure(text=e.message)
            return
        self.note.configure(text=texts.shared_to(path))
        self.app.say(texts.saved(path))

    def delete(self) -> None:
        b = self.chosen()
        if b is None:
            return
        how = logic.backup_delete(self.page, b["path"])
        if how == "only":
            self.note.configure(text=texts.only_copy(self.page["name"]) + ".")
            return
        question = texts.delete_newest_text(self.page["name"]) if how == "newest_of_clean" else texts.delete_backup_text(b["time_text"], b["kind"])
        if not messagebox.askyesno(texts.DELETE_BACKUP_TITLE, question, parent=self):
            return
        try:
            api.call("delete_backup", self.radio_id, b["path"])
        except ApiError as e:
            self.note.configure(text=e.message)
            return
        self.fill()
        self.app.refresh()


# ---------------------------------------------------------------------------- editing

class ChannelEditor(Sheet):
    def __init__(self, app, page: dict, number: int) -> None:
        super().__init__(app, texts.channel_title(number))
        self.page, self.number = page, number
        row = next((r for r in page["rows"] if r["number"] == number), None)
        ch = (row or {}).get("channel") or {}
        self.digital = bool((ch.get("extras") or {}).get("digital"))
        names = page["name_length"] > 0
        powers = page["power_levels"]
        self.v = {
            "name": StringVar(value=(row or {}).get("name", "")),
            "rx": StringVar(value=(row or {}).get("rx", "")),
            "tx": StringVar(value=(row or {}).get("tx", "")),
            "rxt": StringVar(value=(row or {}).get("rx_tone", "")),
            "txt": StringVar(value=(row or {}).get("tx_tone", "")),
            "power": StringVar(value=ch.get("power") or powers[0]),
            "bw": StringVar(value="NFM" if ch.get("narrow") else "FM"),
        }
        self.skip = BooleanVar(value=bool(ch.get("skip")))
        self.tx_inhibit = BooleanVar(value=bool(ch.get("tx_inhibit")))
        self.text(texts.channel_title(number), "Big.TLabel")
        grid = ttk.Frame(self.body)
        grid.pack(fill="x")
        self.field(grid, 0, texts.FIELD_NAME, self.v["name"], texts.name_hint(page["name_length"]), state="normal" if names else "disabled")
        self.field(grid, 1, texts.FIELD_RX, self.v["rx"])
        self.field(grid, 2, texts.FIELD_TX, self.v["tx"], texts.TX_HINT)
        tone_state = "disabled" if self.digital else "normal"
        self.field(grid, 3, texts.FIELD_RX_TONE, self.v["rxt"], texts.TONE_HINT, state=tone_state)
        self.field(grid, 4, texts.FIELD_TX_TONE, self.v["txt"], state=tone_state)
        self.choice(grid, 5, texts.POWER, self.v["power"], powers, width=12)
        self.choice(grid, 6, texts.BANDWIDTH, self.v["bw"], ["FM", "NFM"], width=12)
        ttk.Checkbutton(grid, text=texts.SKIP_IN_SCAN, variable=self.skip).grid(row=7, column=1, sticky="w", pady=2)
        ttk.Checkbutton(grid, text=texts.TX_INHIBIT, variable=self.tx_inhibit).grid(row=8, column=1, sticky="w", pady=2)
        self.text(texts.bands(page["bands"]), "Dim.TLabel", pady=(8, 0))
        if self.digital:
            self.text(texts.digital((ch.get("extras") or {}).get("key")), "Warn.TLabel", pady=(4, 0))
        self.error = self.text("", "Danger.TLabel", pady=(6, 0))
        specs = []
        if row is not None and not row["empty"]:
            specs.append((texts.CLEAR_CHANNEL, self.clear, "Danger.TButton"))
        specs += [(texts.SAVE, self.save), (texts.CANCEL, self.cancel, "Quiet.TButton")]
        self.buttons(*specs)
        self.bind("<Return>", lambda e: self.save())

    def clear(self) -> None:
        if not messagebox.askyesno(texts.clear_title(1), logic.clear_text([self.number]), parent=self):
            return
        try:
            api.call("clear_channels", self.page["id"], api.dumps([self.number]))
        except ApiError as e:
            self.error.configure(text=e.message)
            return
        self.close()
        self.app.refresh(texts.cleared([self.number]))

    def save(self) -> None:
        rx = logic.mhz_to_hz(self.v["rx"].get())
        if rx is None:
            self.error.configure(text=texts.freq_invalid(texts.FIELD_RX))
            return
        tx_text = self.v["tx"].get().strip()
        tx = logic.mhz_to_hz(tx_text) if tx_text else None
        if tx_text and tx is None:
            self.error.configure(text=texts.freq_invalid(texts.FIELD_TX))
            return
        fields = {"rx_hz": rx, "tx_hz": tx, "name": self.v["name"].get(), "rx_tone": self.v["rxt"].get().strip() or None,
                  "tx_tone": self.v["txt"].get().strip() or None, "power": self.v["power"].get(),
                  "narrow": self.v["bw"].get() == "NFM", "skip": self.skip.get(), "tx_inhibit": self.tx_inhibit.get()}
        try:
            api.call("edit_channel", self.page["id"], self.number, api.dumps(fields))
        except ApiError as e:
            if e.code == "invalid_channel":
                self.error.configure(text=e.message)
                return
            self.close()
            self.app.show_error(e)
            return
        self.close()
        self.app.refresh(texts.channel_saved(self.number))


class BulkEditDialog(Sheet):
    """Change scan, power, bandwidth, transmit, tones or names on several channels; (keep) leaves a field alone."""

    def __init__(self, app, page: dict, numbers: list) -> None:
        super().__init__(app, texts.BULK_TITLE)
        self.page, self.numbers = page, list(numbers)
        shown = self.numbers or logic.used_numbers(page["rows"])
        self.text(logic.bulk_applies(len(shown), shown))
        grid = ttk.Frame(self.body)
        grid.pack(fill="x")
        keep = texts.KEEP
        self.v = {k: StringVar(value=keep) for k in ("skip", "power", "bw", "tx")}
        self.v.update({k: StringVar(value="") for k in ("rxt", "txt", "prefix")})
        self.choice(grid, 0, texts.SCAN, self.v["skip"], [keep, texts.INCLUDE_IN_SCAN, texts.SKIP_IN_SCAN])
        self.choice(grid, 1, texts.POWER, self.v["power"], [keep, *page["power_levels"]])
        self.choice(grid, 2, texts.BANDWIDTH, self.v["bw"], [keep, "FM", "NFM"])
        self.choice(grid, 3, texts.TX_INHIBIT_SHORT, self.v["tx"], [keep, texts.TX_ALLOWED, texts.RX_ONLY])
        self.field(grid, 4, texts.FIELD_RX_TONE, self.v["rxt"])
        self.field(grid, 5, texts.FIELD_TX_TONE, self.v["txt"])
        ttk.Label(grid, text=texts.BULK_TONE_HINT, style="Dim.TLabel", wraplength=WRAP, justify="left").grid(
            row=6, column=0, columnspan=3, sticky="w")
        self.field(grid, 7, texts.FIELD_PREFIX, self.v["prefix"], state="normal" if page["name_length"] else "disabled")
        ttk.Label(grid, text=texts.PREFIX_HINT if page["name_length"] else texts.name_hint(0), style="Dim.TLabel").grid(
            row=8, column=0, columnspan=3, sticky="w")
        self.error = self.text("", "Danger.TLabel", pady=(6, 0))
        self.buttons((texts.APPLY, self.apply), (texts.CANCEL, self.cancel, "Quiet.TButton"))

    def fields(self) -> dict:
        v, keep = self.v, texts.KEEP
        out: dict = {}
        if v["skip"].get() != keep:
            out["skip"] = v["skip"].get() == texts.SKIP_IN_SCAN
        if v["power"].get() != keep:
            out["power"] = v["power"].get()
        if v["bw"].get() != keep:
            out["narrow"] = v["bw"].get() == "NFM"
        if v["tx"].get() != keep:
            out["tx_inhibit"] = v["tx"].get() == texts.RX_ONLY
        for key, name in (("rxt", "rx_tone"), ("txt", "tx_tone")):
            if v[key].get().strip():
                out[name] = v[key].get().strip()
        if v["prefix"].get().strip():
            out["name_prefix"] = v["prefix"].get().strip()
        return out

    def apply(self) -> None:
        try:
            n = api.call("bulk_edit", self.page["id"], api.dumps(self.numbers), api.dumps(self.fields()))
        except ApiError as e:
            if e.code == "invalid_channel":
                self.error.configure(text=e.message)
                return
            self.close()
            self.app.show_error(e)
            return
        self.close()
        self.app.refresh(texts.changed(n))


class MoveDialog(Sheet):
    """Move the selected channels so the first lands on a chosen channel; the preview says what is replaced."""

    def __init__(self, app, page: dict, numbers: list) -> None:
        super().__init__(app, texts.MOVE_TITLE)
        self.page = page
        self.numbers = sorted(n for n in numbers if n in set(logic.used_numbers(page["rows"])))
        self.text(logic.move_intro(self.numbers) if self.numbers else "")
        grid = ttk.Frame(self.body)
        grid.pack(fill="x")
        self.start = StringVar(value=str(self.numbers[0]) if self.numbers else "")
        self.field(grid, 0, texts.FIELD_DESTINATION, self.start, width=8)
        self.text(texts.MOVE_INFO, "Dim.TLabel", pady=(6, 2))
        self.preview_label = self.text("", "Warn.TLabel", pady=(2, 0))
        self.move_button = self.buttons((texts.MOVE, self.apply), (texts.CANCEL, self.cancel, "Quiet.TButton"))[texts.MOVE]
        self.start.trace_add("write", lambda *a: self.preview())
        self.bind("<Return>", lambda e: self.apply())
        self.preview()

    def plan(self):
        text = self.start.get().strip()
        if not text.isdigit() or int(text) < 1:
            return None
        return logic.move_plan(self.numbers, int(text), self.page["rows"], self.page["channel_count"])

    def preview(self) -> None:
        plan = self.plan()
        if plan is None:
            self.preview_label.configure(text=texts.MOVE_BAD_DESTINATION, style="Danger.TLabel")
            self.move_button.state(["disabled"])
            return
        try:
            notes = api.call("move_channels", self.page["id"], api.dumps(list(plan.numbers)), plan.start, True)["notes"]
        except ApiError as e:
            self.preview_label.configure(text=e.message, style="Danger.TLabel")
            return
        self.move_button.state(["!disabled"])
        self.preview_label.configure(text="\n".join(notes) if notes else texts.MOVE_NO_CONFLICTS,
                                     style="Warn.TLabel" if notes else "Dim.TLabel")

    def apply(self) -> None:
        try:
            self.page = api.call("radio_page", self.page["id"])    # the rows as they are now: the confirm must be true
        except ApiError as e:
            self.preview_label.configure(text=e.message, style="Danger.TLabel")
            return
        plan = self.plan()
        if plan is None:
            return
        if self.app.apply_move(self.page["id"], plan, parent=self):
            self.close()


class RenameDialog(Sheet):
    def __init__(self, app, radio_id: str, name: str) -> None:
        super().__init__(app, texts.RENAME_TITLE)
        self.radio_id = radio_id
        grid = ttk.Frame(self.body)
        grid.pack(fill="x")
        self.name = StringVar(value=name)
        entry = self.field(grid, 0, texts.NAME_FIELD, self.name, width=34)
        self.text(texts.NAME_IS_LABEL, "Dim.TLabel", pady=(6, 0))
        self.error = self.text("", "Danger.TLabel", pady=(4, 0))
        self.buttons((texts.SAVE, self.save), (texts.CANCEL, self.cancel, "Quiet.TButton"))
        self.bind("<Return>", lambda e: self.save())
        entry.focus_set()
        entry.selection_range(0, "end")

    def save(self) -> None:
        try:
            api.call("rename", self.radio_id, self.name.get())
        except ApiError as e:
            self.error.configure(text=e.message)
            return
        self.close()
        self.app.refresh()


class DeleteRadioDialog(Sheet):
    def __init__(self, app, radio_id: str, name: str) -> None:
        super().__init__(app, texts.DELETE_TITLE)
        self.radio_id, self.name = radio_id, name
        self.also = BooleanVar(value=False)
        self.question = self.text("")
        ttk.Checkbutton(self.body, text=texts.ALSO_DELETE_BACKUPS, variable=self.also, command=self._say).pack(anchor="w")
        self.buttons((texts.DELETE_RADIO, self.delete, "Danger.TButton"), (texts.CANCEL, self.cancel, "Quiet.TButton"))
        self._say()

    def _say(self) -> None:
        self.question.configure(text=texts.delete_text(self.name, keeps_backups=not self.also.get()))

    def delete(self) -> None:
        try:
            api.call("delete_radio", self.radio_id, self.also.get())
        except ApiError as e:
            self.close()
            self.app.show_error(e)
            return
        self.close()
        self.app.radio_deleted(self.radio_id)
