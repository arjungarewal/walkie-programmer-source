"""One radio's page: its name, the state of its channels, the named actions and the channel grid.

A click on a channel edits it. Select mode turns clicks into selection for Bulk edit, Move and Clear. Dragging a
used channel moves it (or the whole selection it belongs to) to the row it is dropped on.
"""
from __future__ import annotations

from tkinter import Menu, messagebox, ttk

from . import api, logic, texts, theme
from .api import ApiError
from .widgets import FlowFrame

DRAG_THRESHOLD = 6   # pixels the pointer must travel before a press becomes a drag


class RadioPage(ttk.Frame):
    def __init__(self, master, app, radio_id: str) -> None:
        super().__init__(master, padding=(12, 10))
        self.app, self.radio_id = app, radio_id
        self.page: dict | None = None
        self.select_mode = False
        self._press = None        # (row number, y, selection before the press)
        self._dragging = False
        self._drop_row = None
        self._drag_block: set = set()   # the selection a drag carries (empty: the dragged row alone)
        self._build()
        self.refresh()

    # ------------------------------------------------------------------ layout
    def _build(self) -> None:
        self.columnconfigure(0, weight=1)
        head = ttk.Frame(self)
        head.grid(row=0, column=0, sticky="ew")
        self.name_label = ttk.Label(head, text="", style="Big.TLabel")
        self.name_label.pack(side="left")
        ttk.Button(head, text="✎ " + texts.RENAME, style="Quiet.TButton", command=self.rename).pack(side="left", padx=10)
        self.subtitle = ttk.Label(self, text="", style="Dim.TLabel")
        self.subtitle.grid(row=1, column=0, sticky="w")
        self.banner = ttk.Label(self, text="", style="Accent.TLabel", wraplength=640, justify="left")
        self.banner.grid(row=2, column=0, sticky="ew", pady=(6, 2))
        self.offer_row = FlowFrame(self)
        self.offer_text = self.offer_row.add(ttk.Label(self.offer_row, text="", style="Warn.TLabel"))
        self.offer_row.add(ttk.Button(self.offer_row, text=texts.LOAD, command=self.accept_offer))
        self.offer_row.add(ttk.Button(self.offer_row, text=texts.NOT_NOW, style="Quiet.TButton", command=self.decline_offer))
        self.actions = FlowFrame(self)
        self.actions.grid(row=4, column=0, sticky="ew", pady=(6, 0))
        self.write_button = self.actions.add(ttk.Button(self.actions, text="", style="Primary.TButton", command=self.write))
        self.actions.add(ttk.Button(self.actions, text=texts.COPY_TO, command=self.copy))
        self.backups_button = self.actions.add(ttk.Button(self.actions, text="", command=self.backups))
        self.actions.add(ttk.Button(self.actions, text=texts.LOAD_PLAN, command=self.load_plan))
        more = ttk.Menubutton(self.actions, text=texts.MORE + " ▾", style="TButton")
        menu = Menu(more, tearoff=False, bg=theme.PALETTE["panel"], fg=theme.PALETTE["text"],
                    activebackground=theme.PALETTE["accent"], activeforeground=theme.PALETTE["sel_fg"])
        entries = ((texts.SAVE_AS_PLAN, self.save_as_plan), (texts.SHARE_RADIO, self.share), None,
                   (texts.SAVE_BIN, lambda: self.app.save_from(self.radio_id, "bin")),
                   (texts.SAVE_IMG, lambda: self.app.save_from(self.radio_id, "img")),
                   (texts.EXPORT_CSV, lambda: self.app.save_from(self.radio_id, "csv")),
                   (texts.IMPORT_CSV, lambda: self.app.import_csv(self.radio_id)),
                   (texts.SAVE_PROJECT, lambda: self.app.save_from(self.radio_id, "project")), None,
                   (texts.DISCARD_EDITS, self.discard), (texts.DELETE_RADIO, self.delete))
        for entry in entries:
            if entry is None:
                menu.add_separator()
            else:
                menu.add_command(label=entry[0], command=entry[1])
        more.configure(menu=menu)
        self.more_menu = menu
        self.actions.add(more)
        self.select_row = FlowFrame(self)
        self.select_row.grid(row=5, column=0, sticky="ew")
        self.hint = ttk.Label(self, text=texts.PAGE_HINT, style="Dim.TLabel", wraplength=640, justify="left")
        self.hint.grid(row=6, column=0, sticky="ew", pady=(4, 4))
        holder = ttk.Frame(self)
        holder.grid(row=7, column=0, sticky="nsew")
        self.rowconfigure(7, weight=1)
        holder.columnconfigure(0, weight=1)
        holder.rowconfigure(0, weight=1)
        self.tree = ttk.Treeview(holder, columns=[c[0] for c in texts.COLUMNS], show="headings", selectmode="browse")
        for key, title, width in texts.COLUMNS:
            self.tree.heading(key, text=title, anchor="w")
            self.tree.column(key, width=width, minwidth=36, stretch=key == "notes", anchor="w")
        vs = ttk.Scrollbar(holder, orient="vertical", command=self.tree.yview)
        hs = ttk.Scrollbar(holder, orient="horizontal", command=self.tree.xview)
        self.tree.configure(yscrollcommand=vs.set, xscrollcommand=hs.set)
        self.tree.grid(row=0, column=0, sticky="nsew")
        vs.grid(row=0, column=1, sticky="ns")
        hs.grid(row=1, column=0, sticky="ew")
        theme.stripe(self.tree)
        self.tree.bind("<ButtonPress-1>", self._on_press, add=True)
        self.tree.bind("<B1-Motion>", self._on_motion, add=True)
        self.tree.bind("<ButtonRelease-1>", self._on_release, add=True)
        self.tree.bind("<<TreeviewSelect>>", lambda e: self._render_select_row(), add=True)
        self.tree.bind("<Return>", lambda e: self.edit_first())
        self.bind("<Configure>", lambda e: self._wrap(e.width))

    def _wrap(self, width: int) -> None:
        for label in (self.banner, self.hint):
            label.configure(wraplength=max(240, width - 40))

    # ------------------------------------------------------------------ data
    def refresh(self, banner: str | None = None) -> None:
        try:
            self.page = api.call("radio_page", self.radio_id)
        except ApiError as e:
            self.page = None
            self.banner.configure(text=e.message, style="Danger.TLabel")
            self.tree.delete(*self.tree.get_children())
            return
        page = self.page
        used = len(logic.used_numbers(page["rows"]))
        self.name_label.configure(text=page["name"])
        self.subtitle.configure(text=texts.model_line(page["model"], used))
        self.banner.configure(text=banner or page["banner"], style="Warn.TLabel" if page["state"] != "clean" else "Accent.TLabel")
        self.write_button.configure(text=texts.write_to(page["name"]))
        self.backups_button.configure(text=texts.backups_n(len(page["backups"])))
        offer = page.get("offer")
        if offer:
            self.offer_text.configure(text=offer["text"])
            self.offer_row.grid(row=3, column=0, sticky="ew", pady=(2, 2))
            self.offer_row.reflow()
        else:
            self.offer_row.grid_forget()
        selected = set(self.selected())
        top = self.tree.yview()[0] if self.tree.get_children() else 0.0
        self.tree.delete(*self.tree.get_children())
        for i, row in enumerate(page["rows"]):
            tags = ["odd" if i % 2 else "even"] + (["empty"] if row["empty"] else [])
            self.tree.insert("", "end", iid=str(row["number"]), tags=tags, values=(
                row["number"], row["name"], row["rx"], row["tx"], row["rx_tone"], row["tx_tone"], row["power"], row["bw"],
                row["skip"], row["notes"]))
        keep = [str(n) for n in sorted(selected) if self.tree.exists(str(n))]
        if keep and self.select_mode:
            self.tree.selection_set(keep)
        self.tree.yview_moveto(top)
        self.actions.reflow()
        self._render_select_row()

    def selected(self) -> list[int]:
        return sorted(int(i) for i in self.tree.selection()) if self.select_mode else []

    def _render_select_row(self) -> None:
        if self.page is None:
            return
        for child in self.select_row.winfo_children():
            child.destroy()
        self.select_row._items.clear()
        used = len(logic.used_numbers(self.page["rows"]))
        selected = self.selected()
        handlers = {"select": self.enter_select, "bulk_all": lambda: self.bulk([]), "edit_first": self.edit_first,
                    "bulk": lambda: self.bulk(self.selected()), "move": self.move, "clear": self.clear, "done": self.leave_select}
        for action in logic.select_actions(self.select_mode, len(selected), used, self.app.busy):
            style = "Quiet.TButton" if action.id in ("select", "done") else ("Danger.TButton" if action.id == "clear" else "TButton")
            button = ttk.Button(self.select_row, text=action.label, command=handlers[action.id], style=style)
            if not action.enabled:
                button.state(["disabled"])
            self.select_row.add(button)
        self.hint.configure(text=(texts.SELECT_HINT + "  " + texts.selected_count(len(selected))) if self.select_mode else texts.PAGE_HINT)

    # ------------------------------------------------------------------ select mode
    def enter_select(self) -> None:
        self.select_mode = True
        self.tree.configure(selectmode="extended")
        self.tree.selection_set(())
        self._render_select_row()

    def leave_select(self) -> None:
        self.select_mode = False
        self.tree.selection_set(())
        self.tree.configure(selectmode="browse")
        self._render_select_row()

    # ------------------------------------------------------------------ the grid: click edits, drag moves
    def _row_at(self, y: int):
        iid = self.tree.identify_row(y)
        return int(iid) if iid else None

    def _on_press(self, event) -> None:
        if self.tree.identify_region(event.x, event.y) != "cell":
            self._press = None
            return
        if self._dragging or self._drop_row is not None:   # a release that never arrived: clear what it left
            self._mark_drop(None)
            self.tree.configure(cursor="")
        self._press = (self._row_at(event.y), event.y, set(self.selected()))
        self._dragging = False
        self._drag_block = set()

    def _on_motion(self, event) -> None:
        if self._press is None or self.page is None or self.app.busy:
            return
        number, y0, before = self._press
        if not self._dragging:
            if number is None or abs(event.y - y0) < DRAG_THRESHOLD or number not in logic.used_numbers(self.page["rows"]):
                return
            self._dragging = True
            now = set(self.selected())    # after the press itself (a Shift or Ctrl press has just extended it)
            if number in before and len(before) > 1:   # the press collapsed the selection: a block drag keeps it
                self.tree.selection_set([str(n) for n in sorted(before)])
                self._drag_block = before
            elif number in now and len(now) > 1:
                self._drag_block = now
            self.tree.configure(cursor="sb_v_double_arrow")
        self._mark_drop(self._row_at(event.y))

    def _mark_drop(self, row) -> None:
        if row == self._drop_row:
            return
        for r in (self._drop_row, row):
            if r is None or not self.tree.exists(str(r)):
                continue
            tags = [t for t in self.tree.item(str(r), "tags") if t != "drop"]
            self.tree.item(str(r), tags=tags + (["drop"] if r == row else []))
        self._drop_row = row

    def _on_release(self, event) -> None:
        press, self._press = self._press, None
        if press is None or self.page is None:
            return
        number, _, before = press
        if self._dragging:
            self._dragging = False
            target = self._drop_row
            self._mark_drop(None)
            self.tree.configure(cursor="")
            if target is not None:
                self.drop(number, target, self._drag_block)
            return
        if not self.select_mode and number is not None and self._row_at(event.y) == number:
            self.edit(number)

    def drop(self, dragged: int, target: int, selected) -> None:
        """Channel ``dragged`` was dropped on row ``target``: move it, or the selection it belongs to."""
        if self.page is None or self.app.guard():
            return
        plan = logic.drag_plan(selected, dragged, target, self.page["rows"], self.page["channel_count"])
        if plan is not None:
            self.app.apply_move(self.radio_id, plan)

    # ------------------------------------------------------------------ actions
    def edit(self, number: int) -> None:
        from .dialogs import ChannelEditor
        if self.page is not None and not self.app.guard():
            ChannelEditor(self.app, self.page, number)

    def edit_first(self) -> None:
        selected = self.selected()
        if selected:
            self.edit(selected[0])

    def bulk(self, numbers) -> None:
        from .dialogs import BulkEditDialog
        if self.page is not None and not self.app.guard():
            BulkEditDialog(self.app, self.page, list(numbers))

    def move(self) -> None:
        from .dialogs import MoveDialog
        if self.page is not None and self.selected() and not self.app.guard():
            MoveDialog(self.app, self.page, self.selected())

    def clear(self) -> None:
        numbers = self.selected()
        if not numbers or self.app.guard():
            return
        if not messagebox.askyesno(texts.clear_title(len(numbers)), logic.clear_text(numbers), parent=self):
            return
        try:
            api.call("clear_channels", self.radio_id, api.dumps(numbers))
        except ApiError as e:
            self.app.show_error(e)
            return
        self.tree.selection_set(())
        self.app.refresh(texts.cleared(numbers))

    def write(self) -> None:
        self.app.write_radio(self.radio_id)

    def copy(self) -> None:
        from .dialogs import CopyDialog
        if not self.app.guard():
            CopyDialog(self.app, self.radio_id, self.selected())

    def backups(self) -> None:
        from .dialogs import BackupsDialog
        if self.page is not None and not self.app.guard():
            BackupsDialog(self.app, self.radio_id)

    def select_numbers(self, numbers) -> None:
        """In Select mode, select exactly these channels (after a move: where the channels went, not where they were)."""
        if self.select_mode:
            self.tree.selection_set([str(n) for n in numbers if self.tree.exists(str(n))])
            self._render_select_row()

    def rename(self) -> None:
        from .dialogs import RenameDialog
        if self.page is not None:
            RenameDialog(self.app, self.radio_id, self.page["name"])

    def delete(self) -> None:
        from .dialogs import DeleteRadioDialog
        if self.page is not None and not self.app.guard():
            DeleteRadioDialog(self.app, self.radio_id, self.page["name"])

    def discard(self) -> None:
        if self.page is None or self.app.guard():
            return
        if not messagebox.askyesno(texts.DISCARD_TITLE, texts.discard_text(self.page["name"]), parent=self):
            return
        try:
            sentence = api.call("discard_edits", self.radio_id)
        except ApiError as e:
            self.app.show_error(e)
            return
        self.app.refresh(sentence)

    def share(self) -> None:
        try:
            path = api.call("share_radio", self.radio_id)
        except ApiError as e:
            self.app.show_error(e)
            return
        self.app.say(texts.shared_to(path))
        self.app.reveal(path)

    def load_plan(self) -> None:
        from .plans import PlanLoadDialog
        if not self.app.guard():
            PlanLoadDialog(self.app, radio_id=self.radio_id)

    def save_as_plan(self) -> None:
        from .plans import SavePlanDialog
        if not self.app.guard():
            SavePlanDialog(self.app, self.radio_id)

    def accept_offer(self) -> None:
        from .plans import PlanLoadDialog
        offer = (self.page or {}).get("offer")
        if offer and not self.app.guard():
            PlanLoadDialog(self.app, radio_id=self.radio_id, plan_id=offer["plan_id"])

    def decline_offer(self) -> None:
        offer = (self.page or {}).get("offer")
        if not offer:
            return
        try:
            api.call("plan_offer_decline", self.radio_id, offer["plan_id"])
        except ApiError as e:
            self.app.show_error(e)
            return
        self.refresh()
