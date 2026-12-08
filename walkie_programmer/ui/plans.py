"""Channel plans on Windows: the list, one plan's page, Load a plan with its preview, and Save as a plan.

A plan is a named set of channels that loads onto any radio. Loading changes the app's copy of the radio only;
Write puts it on the radio. Words mirror the Android screens.
"""
from __future__ import annotations

from tkinter import BooleanVar, StringVar, Text, filedialog, messagebox, ttk

from . import api, logic, texts, theme
from .api import ApiError
from .dialogs import WRAP, Sheet

PLAN_FILES = [("Channel plan", "*.walkieplan"), ("All files", "*.*")]


def import_plan(app, path: str, parent=None) -> bool:
    """Add a plan file; a newer version of a plan the app has is asked about first. True when it was added."""
    try:
        res = api.call("plan_import", path)
        if res["status"] == "confirm":
            if not messagebox.askyesno(texts.PLAN_REPLACE_TITLE, res["question"], parent=parent or app):
                return False
            res = api.call("plan_import", res["staged"], True)
    except ApiError as e:
        app.show_error(e)
        return False
    app.say(res["banner"])
    return True


class PlansWindow(Sheet):
    """Every plan, built-in ones first; the chosen plan's channels below, with what can be done with it."""

    def __init__(self, app) -> None:
        super().__init__(app, texts.PLANS)
        self.plans: list = []
        self.page: dict | None = None
        self.text(texts.PLANS, "Big.TLabel")
        self.text(texts.PLANS_INTRO + " " + texts.PLANS_MAKE_HINT, "Dim.TLabel")
        self.list = ttk.Treeview(self.body, columns=("name", "meta"), show="headings", selectmode="browse", height=4)
        self.list.heading("name", text="Plan", anchor="w")
        self.list.heading("meta", text="About", anchor="w")
        self.list.column("name", width=290)
        self.list.column("meta", width=370)
        self.list.pack(fill="x")
        theme.stripe(self.list)
        self.list.bind("<<TreeviewSelect>>", lambda e: self.show())
        self.meta = self.text("", "Dim.TLabel", pady=(8, 0))
        self.description = self.text("", pady=(2, 6))
        holder = ttk.Frame(self.body)
        holder.pack(fill="both", expand=True)
        cols = [c for c in texts.COLUMNS if c[0] != "notes"]
        self.rows = ttk.Treeview(holder, columns=[c[0] for c in cols], show="headings", selectmode="extended", height=7)
        for key, title, width in cols:
            self.rows.heading(key, text="Slot" if key == "ch" else title, anchor="w")
            self.rows.column(key, width=width, minwidth=36, anchor="w")
        scroll = ttk.Scrollbar(holder, orient="vertical", command=self.rows.yview)
        self.rows.configure(yscrollcommand=scroll.set)
        scroll.pack(side="right", fill="y")
        self.rows.pack(side="left", fill="both", expand=True)
        theme.stripe(self.rows)
        self.note = self.text("", "Dim.TLabel", pady=(6, 0))
        self.made = self.buttons((texts.LOAD_ONTO, self.load), (texts.COPY_SELECTED, self.load_selected), (texts.SHARE, self.share),
                                 (texts.IMPORT_PLAN, self.import_file), (texts.DELETE, self.delete, "Danger.TButton"),
                                 (texts.CLOSE, self.close, "Quiet.TButton"))
        self.fill()

    def fill(self, select: str = "") -> None:
        try:
            self.plans = api.call("plans")
        except ApiError as e:
            self.note.configure(text=e.message)
            return
        self.list.delete(*self.list.get_children())
        for i, p in enumerate(self.plans):
            self.list.insert("", "end", iid=p["id"], tags=("odd" if i % 2 else "even",), values=(
                p["name"], texts.plan_meta(p["kind_text"], p["channels"], p["revision"], p["updated_text"])))
        if self.plans:
            self.list.selection_set(select if select and self.list.exists(select) else self.plans[0]["id"])
        else:
            self.note.configure(text=texts.PLAN_NONE)
        self.show()

    def chosen(self) -> str:
        sel = self.list.selection()
        return sel[0] if sel else ""

    def show(self) -> None:
        self.rows.delete(*self.rows.get_children())
        plan_id = self.chosen()
        if not plan_id:
            self.page = None
            return
        try:
            self.page = page = api.call("plan_page", plan_id)
        except ApiError as e:
            self.page = None
            self.note.configure(text=e.message)
            return
        meta = texts.plan_meta(page["kind_text"], page["channels"], page["revision"], page["updated_text"])
        self.meta.configure(text=meta + (f" · {texts.plan_by(page['author'])}" if page.get("author") else ""))
        self.description.configure(text=page["description"])
        for i, row in enumerate(page["rows"]):
            self.rows.insert("", "end", iid=str(row["number"]), tags=("odd" if i % 2 else "even",), values=(
                row["number"], row["name"], row["rx"], row["tx"], row["rx_tone"], row["tx_tone"], row["power"], row["bw"], row["skip"]))

    def load(self) -> None:
        if self.chosen():
            PlanLoadDialog(self.app, plan_id=self.chosen())

    def load_selected(self) -> None:
        slots = sorted(int(i) for i in self.rows.selection())
        if self.chosen() and slots:
            PlanLoadDialog(self.app, plan_id=self.chosen(), slots=slots)

    def share(self) -> None:
        if not self.chosen():
            return
        try:
            path = api.call("plan_share", self.chosen())
        except ApiError as e:
            self.note.configure(text=e.message)
            return
        self.note.configure(text=texts.shared_to(path))
        self.app.reveal(path)

    def import_file(self) -> None:
        path = filedialog.askopenfilename(title=texts.IMPORT_PLAN, filetypes=PLAN_FILES, parent=self)
        if path and import_plan(self.app, path, parent=self):
            self.fill()

    def delete(self) -> None:
        if self.page is None:
            return
        if not messagebox.askyesno(texts.DELETE_PLAN_TITLE, texts.delete_plan_text(self.page["name"]), parent=self):
            return
        try:
            sentence = api.call("plan_delete", self.page["id"])
        except ApiError as e:
            self.note.configure(text=e.message)
            return
        self.fill()
        self.note.configure(text=sentence)


class PlanLoadDialog(Sheet):
    """Load a plan onto a radio: which plan, which radio, where it starts, and a preview of exactly what changes."""

    def __init__(self, app, radio_id: str = "", plan_id: str = "", slots=()) -> None:
        super().__init__(app, texts.PLAN_LOAD_TITLE)
        self.slots = list(slots)
        self.shown = None
        self._after = None
        try:
            self.plans = api.call("plans")
            self.radios = [r for r in api.call("radios") if logic.has_image(r)]
        except ApiError as e:
            self.plans, self.radios = [], []
            self.text(e.message)
        if not self.plans or not self.radios:
            self.text(texts.PLAN_NONE if not self.plans else texts.PLAN_NO_RADIO)
            self.buttons((texts.CLOSE, self.close, "Quiet.TButton"))
            return
        self.plan_by_name = dict(zip(logic.unique_labels(self.plans), self.plans))      # label -> plan; names can repeat
        self.radio_by_name = dict(zip(logic.unique_labels(self.radios), self.radios))
        plan_label = {p["id"]: label for label, p in self.plan_by_name.items()}
        radio_label = {r["id"]: label for label, r in self.radio_by_name.items()}
        plan = next((p for p in self.plans if p["id"] == plan_id), None)
        radio = next((r for r in self.radios if r["id"] == radio_id), None)
        self.plan = StringVar(value=plan_label[(plan or next((p for p in self.plans if p["featured"]), self.plans[0]))["id"]])
        self.radio = StringVar(value=radio_label[(radio or self.radios[0])["id"]])
        self.start = StringVar(value="1")     # a whole plan always starts at channel 1; chosen slots ask where
        self.clear_rest = BooleanVar(value=False)
        self.heading = self.text("", "Big.TLabel")
        grid = ttk.Frame(self.body)
        grid.pack(fill="x")
        if plan is None:
            self.choice(grid, 0, texts.PLAN_PICK, self.plan, list(self.plan_by_name), width=34).bind(
                "<<ComboboxSelected>>", lambda e: self.preview())
        if radio is None:
            self.choice(grid, 1, texts.PLAN_PICK_RADIO, self.radio, list(self.radio_by_name), width=34).bind(
                "<<ComboboxSelected>>", lambda e: self._radio_changed())
        if self.slots:
            self.field(grid, 2, texts.PLAN_START.capitalize(), self.start, width=8)
        else:
            ttk.Checkbutton(grid, text=texts.CLEAR_REST, variable=self.clear_rest, command=self.preview).grid(
                row=3, column=0, columnspan=3, sticky="w", pady=2)
        self.summary = self.text("", pady=(10, 2))
        self.warning = self.text("", "Warn.TLabel", pady=(0, 2))
        self.lands = Text(self.body, height=9, width=64, state="disabled", wrap="none")
        self.lands.pack(fill="both", expand=True, pady=(4, 4))
        self.text(texts.PLAN_NOT_WRITTEN_YET, "Dim.TLabel", pady=(2, 0))
        self.load_button = self.buttons((texts.LOAD, self.apply), (texts.CANCEL, self.cancel, "Quiet.TButton"))[texts.LOAD]
        self.start.trace_add("write", lambda *a: self.schedule())
        self._radio_changed()

    def _radio_changed(self) -> None:
        """Chosen slots start at the radio's first free channel (or 1 when it is full)."""
        if self.slots:
            radio_id = self.radio_by_name[self.radio.get()]["id"]
            try:
                count = api.call("radio_page", radio_id)["channel_count"]
                self.start.set(str(logic.default_start(api.call("first_free", radio_id), count)))
            except ApiError:
                self.start.set("1")
            if self._after is not None:
                self.after_cancel(self._after)
        self.preview()

    def schedule(self) -> None:
        if self._after is not None:
            self.after_cancel(self._after)
        self._after = self.after(250, self.preview)

    def _args(self) -> tuple:
        start = self.start.get().strip()
        if not start.isdigit() or int(start) < 1:
            raise ValueError(texts.COPY_BAD_START)
        return (self.radio_by_name[self.radio.get()]["id"], self.plan_by_name[self.plan.get()]["id"], int(start),
                self.clear_rest.get() and not self.slots, api.dumps(self.slots))

    @staticmethod
    def _outcome(res: dict) -> tuple:
        """What a preview promises, for comparing the one on screen with a fresh one before applying."""
        return (res["count"], res["first"], res["last"], tuple(res["replaces"]), res["cleared"],
                tuple(d["slot"] for d in res["dropped"]))

    def preview(self) -> None:
        self._after = None
        self.heading.configure(text=texts.plan_onto(self.plan.get(), self.radio.get()))
        try:
            res = api.call("plan_load_preview", *self._args())
        except (ValueError, ApiError) as e:
            self.shown = None
            self._show(getattr(e, "message", str(e)), "", [])
            self.load_button.state(["disabled"])
            return
        self.shown = res
        lines = [texts.plan_land_line(land) for land in res["lands"] if land["changes"]]
        if res["dropped"]:
            lines += ["", texts.PLAN_NOT_CARRIED] + [texts.plan_dropped_line(d["slot"], d["name"], d["reason"]) for d in res["dropped"]]
        lines += ([""] + res["notes"]) if res["notes"] else []
        self._show(res["summary"], " ".join(t for t in (res["replaces_text"], res["cleared_text"]) if t), lines)
        self.load_button.state(["!disabled"] if res["count"] else ["disabled"])

    def _show(self, summary: str, warning: str, lines: list) -> None:
        self.summary.configure(text=summary)
        self.warning.configure(text=warning)
        self.lands.configure(state="normal")
        self.lands.delete("1.0", "end")
        self.lands.insert("end", "\n".join(lines))
        self.lands.configure(state="disabled")

    def apply(self) -> None:
        if self._after is not None:       # a field was just changed: its preview is the one on screen
            self.after_cancel(self._after)
            self.preview()
        shown = self.shown
        self.preview()                    # a fresh check: the plan or the radio may have changed since the preview
        if self.shown is None:
            return
        if shown is None or self._outcome(shown) != self._outcome(self.shown):
            self.warning.configure(text=texts.PLAN_CHANGED)
            return
        try:
            radio_id = self._args()[0]
            res = api.call("plan_load_apply", *self._args())
        except (ValueError, ApiError) as e:
            self.warning.configure(text=getattr(e, "message", str(e)))
            return
        self.close()
        self.app.open_radio(radio_id, banner=res["banner"])


class SavePlanDialog(Sheet):
    """Save a radio's channels as a new plan, or as the next version of a plan the app already has."""

    def __init__(self, app, radio_id: str) -> None:
        super().__init__(app, texts.SAVE_AS_PLAN)
        self.radio_id = radio_id
        try:
            self.plans = api.call("plans")
        except ApiError:
            self.plans = []
        self.by_name = dict(zip(logic.unique_labels(self.plans), self.plans))     # label -> plan; names can repeat
        self.mode = StringVar(value="new")
        self.name = StringVar()
        self.description = StringVar()
        self.version_of = StringVar(value=next(iter(self.by_name), ""))
        self.text(texts.SAVE_AS_PLAN, "Big.TLabel")
        ttk.Radiobutton(self.body, text=texts.NEW_PLAN, value="new", variable=self.mode, command=self._changed).pack(anchor="w")
        grid = ttk.Frame(self.body)
        grid.pack(fill="x", padx=(18, 0))
        self.name_entry = self.field(grid, 0, texts.FIELD_PLAN_NAME, self.name, width=34)
        self.field(grid, 1, texts.FIELD_PLAN_DESCRIPTION, self.description, width=34)
        if self.plans:
            ttk.Radiobutton(self.body, text=texts.NEW_VERSION_OF, value="version", variable=self.mode, command=self._changed).pack(
                anchor="w", pady=(8, 0))
            row = ttk.Frame(self.body)
            row.pack(fill="x", padx=(18, 0))
            self.version_box = ttk.Combobox(row, textvariable=self.version_of, values=list(self.by_name),
                                            state="readonly", width=34)
            self.version_box.pack(anchor="w", pady=3)
            self.version_box.bind("<<ComboboxSelected>>", lambda e: self._changed())
        self.note = self.text("", "Dim.TLabel", pady=(6, 0))
        self.error = self.text("", "Danger.TLabel", pady=(2, 0))
        self.buttons((texts.SAVE, self.save), (texts.CANCEL, self.cancel, "Quiet.TButton"))
        self._changed()

    def _changed(self) -> None:
        version = self.mode.get() == "version"
        self.name_entry.state(["disabled"] if version else ["!disabled"])
        self.note.configure(text=texts.new_version_note(self.by_name[self.version_of.get()]["name"]) if version else "")

    def save(self) -> None:
        version_of = self.by_name[self.version_of.get()]["id"] if self.mode.get() == "version" else ""
        try:
            res = api.call("plan_from_radio", self.radio_id, "" if version_of else self.name.get(), self.description.get(), version_of)
        except ApiError as e:
            self.error.configure(text=e.message)
            return
        self.close()
        self.app.say(res["banner"])


__all__ = ["PlansWindow", "PlanLoadDialog", "SavePlanDialog", "import_plan", "WRAP"]
