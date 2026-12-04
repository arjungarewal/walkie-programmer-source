"""Serial proxy: record the factory software's conversation with a radio.

Setup on Windows (one time): install com0com (free, signed virtual COM port
pair driver, https://sourceforge.net/projects/com0com/). It creates a pair such
as COM10 <-> COM11. Point the factory software at COM10 and start this proxy on
COM11 with the real cable port (COM6). Everything that flows is logged in our
trace format: W = software -> radio, R = radio -> software.

The proxy cannot see the baud rate the factory software chose on the virtual
port, so give it the radio's real baud rate (the Probe station tells you).
"""
from __future__ import annotations

import threading
import time
from pathlib import Path
from typing import Callable, Optional

from .trace import Frame, dumps


class SerialProxy:
    def __init__(self, app_port: str, radio_port: str, baud: int, out_path: Path,
                 on_frame: Optional[Callable[[Frame], None]] = None):
        self.app_port, self.radio_port, self.baud, self.out_path = app_port, radio_port, baud, Path(out_path)
        self.on_frame = on_frame
        self.frames: list[Frame] = []
        self._stop = threading.Event()
        self._thread: Optional[threading.Thread] = None
        self.error: str = ""

    def start(self) -> None:
        self._thread = threading.Thread(target=self._run, daemon=True)
        self._thread.start()

    def stop(self) -> None:
        self._stop.set()
        if self._thread:
            self._thread.join(timeout=3)

    def running(self) -> bool:
        return bool(self._thread and self._thread.is_alive())

    def _run(self) -> None:
        import serial
        try:
            app = serial.Serial(self.app_port, self.baud, timeout=0.02, write_timeout=2)
            radio = serial.Serial(self.radio_port, self.baud, timeout=0.02, write_timeout=2)
            radio.dtr = True
            radio.rts = True
        except serial.SerialException as e:
            self.error = str(e)
            return
        self.out_path.parent.mkdir(parents=True, exist_ok=True)
        with app, radio, open(self.out_path, "a", encoding="utf-8") as log:
            log.write(f"# proxy {self.app_port} <-> {self.radio_port} @ {self.baud} started {time.ctime()}\n")
            while not self._stop.is_set():
                moved = False
                a = app.read(app.in_waiting or 1)
                if a:
                    radio.write(a)
                    self._record(log, "W", a)
                    moved = True
                r = radio.read(radio.in_waiting or 1)
                if r:
                    app.write(r)
                    self._record(log, "R", r)
                    moved = True
                if not moved:
                    time.sleep(0.003)
            log.write(f"# proxy stopped {time.ctime()}\n")

    def _record(self, log, d: str, data: bytes) -> None:
        f = Frame(time.time(), d, bytes(data))
        self.frames.append(f)
        log.write(dumps([f]))
        log.flush()
        if self.on_frame:
            self.on_frame(f)
