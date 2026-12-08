"""Dark terminal look for the whole app: palette, fonts and ttk styles.

Call apply(root) once on the Tk root. Toplevel windows call paint(window)
so their own background matches; ttk widgets pick the styles up automatically.
"""
from __future__ import annotations

import sys
import tkinter as tk
import tkinter.font as tkfont
from pathlib import Path
from tkinter import ttk

ICON = Path(__file__).with_name("app.ico")   # the MudddMafia badge; made by packaging/make_icon.py
APP_ID = "MudddMafia.WalkieProgrammer"

PALETTE = {
    "bg": "#0b0f14",        # window background
    "panel": "#111822",     # frames, toolbars
    "field": "#0e141b",     # entries, grid
    "field2": "#131c26",    # alternate grid rows
    "border": "#1f2b3a",
    "text": "#c7d2de",
    "dim": "#6b7a8c",
    "accent": "#3dff8f",    # neon green: primary actions, selection
    "accent2": "#2ad4ff",   # cyan: headings, links
    "warn": "#ffb454",
    "danger": "#ff5c7a",
    "sel_fg": "#06110b",
}

MONO_CANDIDATES = ["Cascadia Mono", "Cascadia Code", "JetBrains Mono", "Fira Code", "Consolas", "Lucida Console", "Courier New"]


def apply_icon(root: tk.Tk) -> bool:
    """Put the badge on the title bar and the taskbar of this window and every window opened from it.

    The app runs inside pythonw.exe, so without its own application id Windows groups it under Python's
    taskbar button and shows Python's icon there. Returns False where the icon cannot be set (not Windows)."""
    if sys.platform != "win32" or not ICON.exists():
        return False
    try:
        import ctypes
        ctypes.windll.shell32.SetCurrentProcessExplicitAppUserModelID(APP_ID)
    except (AttributeError, OSError):
        pass  # the title bar icon below still works
    try:
        root.iconbitmap(default=str(ICON))
    except tk.TclError:
        return False
    return True


def mono_family() -> str:
    try:
        fams = set(tkfont.families())
    except tk.TclError:
        return "Courier New"
    for f in MONO_CANDIDATES:
        if f in fams:
            return f
    return "TkFixedFont"


def apply(root: tk.Tk) -> dict:
    """Configure fonts and ttk styles. Returns the palette."""
    p = PALETTE
    mono = mono_family()
    for name, size, weight in (("TkDefaultFont", 10, "normal"), ("TkTextFont", 10, "normal"),
                               ("TkFixedFont", 10, "normal"), ("TkMenuFont", 10, "normal"),
                               ("TkHeadingFont", 10, "bold")):
        try:
            tkfont.nametofont(name).configure(family=mono, size=size, weight=weight)
        except tk.TclError:
            pass
    root.configure(bg=p["bg"])
    root.option_add("*Font", (mono, 10))
    root.option_add("*Text.background", p["field"])
    root.option_add("*Text.foreground", p["text"])
    root.option_add("*Text.insertBackground", p["accent"])
    root.option_add("*Text.selectBackground", p["accent"])
    root.option_add("*Text.selectForeground", p["sel_fg"])
    root.option_add("*Text.borderWidth", 1)
    root.option_add("*Text.relief", "flat")
    root.option_add("*Listbox.background", p["field"])
    root.option_add("*Listbox.foreground", p["text"])
    root.option_add("*TCombobox*Listbox.background", p["field"])
    root.option_add("*TCombobox*Listbox.foreground", p["text"])
    root.option_add("*TCombobox*Listbox.selectBackground", p["accent"])
    root.option_add("*TCombobox*Listbox.selectForeground", p["sel_fg"])
    root.option_add("*TCombobox*Listbox.font", (mono, 10))

    s = ttk.Style(root)
    try:
        s.theme_use("clam")
    except tk.TclError:
        pass
    s.configure(".", background=p["panel"], foreground=p["text"], fieldbackground=p["field"],
                bordercolor=p["border"], darkcolor=p["panel"], lightcolor=p["panel"],
                troughcolor=p["bg"], selectbackground=p["accent"], selectforeground=p["sel_fg"],
                insertcolor=p["accent"], font=(mono, 10))
    s.configure("TFrame", background=p["panel"])
    s.configure("Bg.TFrame", background=p["bg"])
    s.configure("TLabel", background=p["panel"], foreground=p["text"])
    s.configure("Dim.TLabel", foreground=p["dim"])
    s.configure("Accent.TLabel", foreground=p["accent"])
    s.configure("Title.TLabel", foreground=p["accent2"], font=(mono, 13, "bold"), background=p["bg"])
    s.configure("Status.TLabel", background=p["bg"], foreground=p["accent"], font=(mono, 10))
    s.configure("StatusError.TLabel", background=p["bg"], foreground=p["danger"], font=(mono, 10))
    s.configure("Warn.TLabel", foreground=p["warn"])
    s.configure("Danger.TLabel", foreground=p["danger"])
    s.configure("Heading.TLabel", foreground=p["accent2"], font=(mono, 10, "bold"))
    s.configure("Big.TLabel", foreground=p["text"], font=(mono, 13, "bold"))
    s.configure("Link.TLabel", foreground=p["accent2"], font=(mono, 10, "underline"))
    s.configure("Card.TFrame", background=p["field"])
    s.configure("Card.TLabel", background=p["field"], foreground=p["text"])
    s.configure("CardName.TLabel", background=p["field"], foreground=p["accent"], font=(mono, 10, "bold"))
    s.configure("CardDim.TLabel", background=p["field"], foreground=p["dim"])
    s.configure("CardWarn.TLabel", background=p["field"], foreground=p["warn"])
    s.configure("CardSel.TFrame", background=p["border"])
    s.configure("CardSel.TLabel", background=p["border"], foreground=p["text"])
    s.configure("CardSelName.TLabel", background=p["border"], foreground=p["accent"], font=(mono, 10, "bold"))
    s.configure("CardSelDim.TLabel", background=p["border"], foreground=p["text"])
    s.configure("CardSelWarn.TLabel", background=p["border"], foreground=p["warn"])
    s.configure("TRadiobutton", background=p["panel"], foreground=p["text"], indicatorcolor=p["field"])
    s.map("TRadiobutton", indicatorcolor=[("selected", p["accent"])], background=[("active", p["panel"])])
    s.configure("TLabelframe", background=p["panel"], bordercolor=p["border"])
    s.configure("TLabelframe.Label", background=p["panel"], foreground=p["accent2"])
    s.configure("TSeparator", background=p["border"])

    s.configure("TButton", background=p["panel"], foreground=p["accent"], bordercolor=p["accent"],
                lightcolor=p["accent"], darkcolor=p["accent"], borderwidth=1, relief="solid", padding=(10, 3),
                focuscolor=p["accent2"])
    s.map("TButton", background=[("active", p["accent"]), ("pressed", p["accent2"]), ("disabled", p["panel"])],
          foreground=[("active", p["sel_fg"]), ("pressed", p["sel_fg"]), ("disabled", p["dim"])],
          bordercolor=[("disabled", p["border"])])
    s.configure("Danger.TButton", foreground=p["danger"], bordercolor=p["danger"])
    s.map("Danger.TButton", background=[("active", p["danger"])], foreground=[("active", "#1a0509")])
    s.configure("Primary.TButton", background=p["accent"], foreground=p["sel_fg"], font=(mono, 11, "bold"), padding=(12, 7))
    s.map("Primary.TButton", background=[("active", p["accent2"]), ("disabled", p["panel"])],
          foreground=[("active", p["sel_fg"]), ("disabled", p["dim"])])
    s.configure("Quiet.TButton", foreground=p["text"], bordercolor=p["border"], lightcolor=p["border"], darkcolor=p["border"])
    s.map("Quiet.TButton", background=[("active", p["border"])], foreground=[("active", p["accent"])],
          bordercolor=[("active", p["accent"])])

    s.configure("TEntry", fieldbackground=p["field"], foreground=p["text"], bordercolor=p["border"],
                lightcolor=p["border"], darkcolor=p["border"], insertcolor=p["accent"], padding=3)
    s.map("TEntry", bordercolor=[("focus", p["accent"])], lightcolor=[("focus", p["accent"])],
          foreground=[("disabled", p["dim"])], fieldbackground=[("disabled", p["panel"])])
    s.configure("TCombobox", fieldbackground=p["field"], background=p["panel"], foreground=p["text"],
                bordercolor=p["border"], arrowcolor=p["accent"], padding=3, arrowsize=14)
    s.map("TCombobox", fieldbackground=[("readonly", p["field"])], foreground=[("readonly", p["text"])],
          bordercolor=[("focus", p["accent"])], selectbackground=[("readonly", p["field"])],
          selectforeground=[("readonly", p["text"])])
    s.configure("TCheckbutton", background=p["panel"], foreground=p["text"], indicatorcolor=p["field"],
                indicatorbackground=p["field"])
    s.map("TCheckbutton", indicatorcolor=[("selected", p["accent"])], background=[("active", p["panel"])])

    s.configure("TNotebook", background=p["bg"], bordercolor=p["border"], tabmargins=(2, 4, 2, 0))
    s.configure("TNotebook.Tab", background=p["bg"], foreground=p["dim"], padding=(12, 5), bordercolor=p["border"])
    s.map("TNotebook.Tab", background=[("selected", p["panel"])], foreground=[("selected", p["accent"])],
          lightcolor=[("selected", p["panel"])])

    s.configure("Treeview", background=p["field"], fieldbackground=p["field"], foreground=p["text"],
                bordercolor=p["border"], rowheight=22, font=(mono, 10))
    s.map("Treeview", background=[("selected", p["accent"])], foreground=[("selected", p["sel_fg"])])
    s.configure("Treeview.Heading", background=p["bg"], foreground=p["accent2"], bordercolor=p["border"],
                relief="flat", font=(mono, 10, "bold"), padding=(4, 4))
    s.map("Treeview.Heading", background=[("active", p["border"])])

    s.configure("TScrollbar", background=p["panel"], troughcolor=p["bg"], bordercolor=p["bg"],
                arrowcolor=p["accent"], lightcolor=p["panel"], darkcolor=p["panel"])
    s.map("TScrollbar", background=[("active", p["border"])])
    s.configure("Horizontal.TProgressbar", background=p["accent"], troughcolor=p["bg"], bordercolor=p["bg"],
                lightcolor=p["accent"], darkcolor=p["accent"])
    return p


def paint(window: tk.Misc) -> None:
    """Match a Toplevel's own background to the theme."""
    try:
        window.configure(bg=PALETTE["bg"])
    except tk.TclError:
        pass


def stripe(tree: ttk.Treeview) -> None:
    """Alternate row colours on a Treeview whose rows carry tags 'odd'/'even'."""
    tree.tag_configure("even", background=PALETTE["field"])
    tree.tag_configure("odd", background=PALETTE["field2"])
    tree.tag_configure("empty", foreground=PALETTE["dim"])
    tree.tag_configure("drop", background=PALETTE["accent2"], foreground=PALETTE["sel_fg"])
