"""Find saved radios, Other backups and the serial logs: the Windows side of the Android Files screen."""
from __future__ import annotations

from tkinter import StringVar, filedialog, messagebox, ttk

from .. import paths
from . import api, texts, theme
from .api import ApiError
from .dialogs import Sheet


class FilesWindow(Sheet):
    def __init__(self, app) -> None:
        super().__init__(app, texts.FILES)
        self.found: list = []
        self.other: list = []
        self.folders: list[str] = []      # extra folders the user added; the default ones are always searched
        book = ttk.Notebook(self.body)
        book.pack(fill="both", expand=True)

        # --- find saved radios
        tab = ttk.Frame(book, padding=10)
        book.add(tab, text=texts.FIND_SAVED)
        ttk.Label(tab, text=texts.FIND_HINT, style="Dim.TLabel", wraplength=600, justify="left").pack(anchor="w", pady=(0, 6))
        self.saved = self._tree(tab, (("what", "Radio", 330), ("state", "", 230)))
        self.saved_note = ttk.Label(tab, text="", style="Dim.TLabel", wraplength=600, justify="left")
        self.saved_note.pack(anchor="w", pady=(6, 0))
        row = ttk.Frame(tab)
        row.pack(fill="x", pady=(8, 0))
        for label, command in ((texts.IMPORT, self.import_saved), (texts.SEARCH_AGAIN, self.search), (texts.ADD_FOLDER, self.add_folder)):
            ttk.Button(row, text=label, command=command).pack(side="left", padx=(0, 6))

        # --- other backups
        tab = ttk.Frame(book, padding=10)
        book.add(tab, text=texts.OTHER_BACKUPS)
        ttk.Label(tab, text=texts.OTHER_HINT, style="Dim.TLabel", wraplength=600, justify="left").pack(anchor="w", pady=(0, 6))
        self.others = self._tree(tab, (("what", "Backup", 330), ("when", "Read", 230)))
        self.other_note = ttk.Label(tab, text="", style="Dim.TLabel", wraplength=600, justify="left")
        self.other_note.pack(anchor="w", pady=(6, 0))
        row = ttk.Frame(tab)
        row.pack(fill="x", pady=(8, 0))
        ttk.Button(row, text=texts.ADD_TO_RADIO, command=self.add_to_radio).pack(side="left", padx=(0, 6))
        ttk.Button(row, text=texts.DELETE, style="Danger.TButton", command=self.delete_other).pack(side="left")

        # --- logs
        tab = ttk.Frame(book, padding=10)
        book.add(tab, text=texts.SERIAL_LOGS)
        ttk.Label(tab, text=texts.LOGS_HINT, style="Dim.TLabel", wraplength=600, justify="left").pack(anchor="w", pady=(0, 8))
        ttk.Button(tab, text=texts.OPEN_FOLDER, command=lambda: self.app.reveal(str(paths.LOGS))).pack(anchor="w")

        self.buttons((texts.CLOSE, self.close, "Quiet.TButton"))
        self.fill_other()
        self.search()

    def _tree(self, parent, columns) -> ttk.Treeview:
        holder = ttk.Frame(parent)
        holder.pack(fill="both", expand=True)
        tree = ttk.Treeview(holder, columns=[c[0] for c in columns], show="headings", selectmode="browse", height=9)
        for key, title, width in columns:
            tree.heading(key, text=title, anchor="w")
            tree.column(key, width=width, anchor="w")
        scroll = ttk.Scrollbar(holder, orient="vertical", command=tree.yview)
        tree.configure(yscrollcommand=scroll.set)
        scroll.pack(side="right", fill="y")
        tree.pack(side="left", fill="both", expand=True)
        theme.stripe(tree)
        return tree

    # ------------------------------------------------------------------ saved radios
    def search(self) -> None:
        self.saved_note.configure(text=texts.SEARCHING)
        folders = api.dumps(self._all_folders())
        self.app.background(lambda: api.call("find_saved", folders), self._searched)

    def _all_folders(self) -> list[str]:
        if not self.folders:
            return []             # the core's own default folders
        from ..core import scan
        return [str(f) for f in scan.default_folders()] + self.folders

    def _searched(self, result) -> None:
        self.saved.delete(*self.saved.get_children())
        if isinstance(result, ApiError):
            self.saved_note.configure(text=result.message)
            return
        self.found = result
        for i, f in enumerate(result):
            self.saved.insert("", "end", iid=str(i), tags=("odd" if i % 2 else "even",), values=(
                texts.saved_line(f["name"], f["model"]), texts.ALREADY_IN_RADIOS if f["already"] else f["path"]))
        self.saved_note.configure(text="" if result else texts.NO_SAVED)

    def add_folder(self) -> None:
        folder = filedialog.askdirectory(title=texts.ADD_FOLDER, parent=self)
        if folder:
            self.folders.append(folder)
            self.search()

    def import_saved(self) -> None:
        sel = self.saved.selection()
        if not sel:
            return
        path = self.found[int(sel[0])]["path"]
        self.close()
        self.app.open_path(path)

    # ------------------------------------------------------------------ other backups
    def fill_other(self) -> None:
        self.others.delete(*self.others.get_children())
        try:
            self.other = api.call("other_backups")
        except ApiError as e:
            self.other = []
            self.other_note.configure(text=e.message)
            return
        for i, b in enumerate(self.other):
            self.others.insert("", "end", iid=str(i), tags=("odd" if i % 2 else "even",), values=(
                f"{texts.other_title(b['kind'], b['name'])} · {texts.model_name(b['model'])}", b["time_text"]))
        self.other_note.configure(text="" if self.other else texts.NO_OTHER)

    def _other(self):
        sel = self.others.selection()
        return self.other[int(sel[0])] if sel else None

    def add_to_radio(self) -> None:
        backup = self._other()
        if backup is None:
            return
        radios = [r for r in api.call("radios") if r["model"] == backup["model"]]
        if not radios:
            self.other_note.configure(text=texts.no_radio_of_model(backup["model"]))
            return
        PickRadioDialog(self.app, texts.ADD_TO_TITLE, radios, lambda radio_id: self._adopt(backup, radio_id))

    def _adopt(self, backup: dict, radio_id: str) -> None:
        try:
            res = api.call("adopt_other", backup["path"], radio_id)
        except ApiError as e:
            self.other_note.configure(text=e.message)
            return
        self.fill_other()
        self.app.refresh(res["banner"])

    def delete_other(self) -> None:
        backup = self._other()
        if backup is None:
            return
        if not messagebox.askyesno(texts.DELETE_BACKUP_TITLE, texts.delete_other_text(backup["time_text"]), parent=self):
            return
        try:
            api.call("delete_other", backup["path"])
        except ApiError as e:
            self.other_note.configure(text=e.message)
            return
        self.fill_other()


class PickRadioDialog(Sheet):
    """Choose one of the user's radios (for a backup to be added to, or a CSV to go into)."""

    def __init__(self, app, title: str, radios: list, on_pick) -> None:
        super().__init__(app, title)
        self.on_pick = on_pick
        self.text(title, "Big.TLabel")
        self.pick = StringVar(value=radios[0]["id"])
        for r in radios:
            ttk.Radiobutton(self.body, text=f"{r['name']}   ({texts.model_name(r['model'])})", value=r["id"],
                            variable=self.pick).pack(anchor="w", pady=2)
        self.buttons((texts.OK, self.ok), (texts.CANCEL, self.cancel, "Quiet.TButton"))

    def ok(self) -> None:
        radio_id = self.pick.get()
        self.close()
        self.on_pick(radio_id)
