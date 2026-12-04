"""Layout helpers: a toolbar that wraps onto new rows when the window is narrow,
and a frame with its own vertical scrollbar for long forms."""
from __future__ import annotations

import tkinter as tk
from tkinter import ttk


class FlowFrame(ttk.Frame):
    """Children added with add(widget) are laid out left to right and wrap to
    the next row when they would overflow the frame's current width, so no
    button is ever clipped by a small window."""

    def __init__(self, master, padx: int = 3, pady: int = 3, **kw):
        super().__init__(master, **kw)
        self._items: list[tk.Widget] = []
        self._padx, self._pady = padx, pady
        self._last_width = 0
        self.bind("<Configure>", self._on_configure)

    def add(self, widget: tk.Widget) -> tk.Widget:
        self._items.append(widget)
        self.after_idle(self.reflow)
        return widget

    def adopt(self) -> "FlowFrame":
        """Take over children that were created with .pack(): forget the pack
        geometry and reflow them in creation order."""
        for w in self.winfo_children():
            if w not in self._items:
                try:
                    w.pack_forget()
                except tk.TclError:
                    pass
                self._items.append(w)
        self.after_idle(self.reflow)
        return self

    def _on_configure(self, event):
        if event.width != self._last_width:
            self._last_width = event.width
            self.reflow()

    def reflow(self) -> None:
        """Place children left to right with their natural widths, wrapping as needed.
        place() is used instead of grid() so columns do not line up across rows."""
        width = max(self.winfo_width(), 1)
        if width <= 1:  # not mapped yet
            self.after(50, self.reflow)
            return
        pad = self.cget("padding")
        try:
            left = int(str(pad[0])) if pad else 0
        except (ValueError, TypeError, IndexError):
            left = 0
        x, y = left, 0
        row_h = 0
        rows_h = 0
        for w in self._items:
            rw, rh = w.winfo_reqwidth(), w.winfo_reqheight()
            if x > left and x + rw + self._padx > width - left:
                x = left
                y += row_h + 2 * self._pady
                rows_h = y
                row_h = 0
            w.place(x=x + self._padx, y=y + self._pady, width=rw, height=rh)
            x += rw + 2 * self._padx
            row_h = max(row_h, rh)
        total = rows_h + row_h + 2 * self._pady if self._items else 0
        if int(self.winfo_reqheight()) != total:
            self.configure(height=total)
            self.pack_propagate(False)
            self.grid_propagate(False)


class ScrollFrame(ttk.Frame):
    """A frame inside a canvas with a vertical scrollbar; put widgets in .inner."""

    def __init__(self, master, **kw):
        super().__init__(master, **kw)
        from .theme import PALETTE
        self.canvas = tk.Canvas(self, highlightthickness=0, bg=PALETTE["panel"], bd=0)
        vs = ttk.Scrollbar(self, orient="vertical", command=self.canvas.yview)
        self.canvas.configure(yscrollcommand=vs.set)
        vs.pack(side="right", fill="y")
        self.canvas.pack(side="left", fill="both", expand=True)
        self.inner = ttk.Frame(self.canvas)
        self._win = self.canvas.create_window((0, 0), window=self.inner, anchor="nw")
        self.inner.bind("<Configure>", lambda e: self.canvas.configure(scrollregion=self.canvas.bbox("all")))
        self.canvas.bind("<Configure>", lambda e: self.canvas.itemconfigure(self._win, width=e.width))
        self.canvas.bind("<Enter>", lambda e: self.canvas.bind_all("<MouseWheel>", self._wheel))
        self.canvas.bind("<Leave>", lambda e: self.canvas.unbind_all("<MouseWheel>"))

    def _wheel(self, event):
        self.canvas.yview_scroll(int(-event.delta / 120), "units")
