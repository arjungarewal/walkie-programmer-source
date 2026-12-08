"""The CHIRP library dialog: show the embedded driver collection, check upstream, install with a self-check, roll back."""
from __future__ import annotations

import threading
from tkinter import StringVar, Toplevel, ttk

from ..core.registry import chirp_installed
from . import theme


class ChirpLibraryDialog(Toplevel):
    """Show the embedded CHIRP library, check upstream, install with self-check, roll back."""

    def __init__(self, master):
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
        self.say("Asking chirpmyradio.com and GitHub.")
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
        self.say(f"Installing {sha[:10]} (this downloads CHIRP's source, about a minute).")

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
        self.say("Rolling back to the previous commit.")

        def done(r):
            self.say(f"rollback failed: {r}" if isinstance(r, Exception) else f"Rolled back to {str(r)[:10]}. Restart the app.")
            self.refresh_summary()

        self._bg(lambda: chirp_update.rollback(log=lambda s: self.after(0, self.say, s)), done)
