"""Where the app keeps its data.

Running from source: next to the package (the project folder).
Running as a frozen Windows build: next to WalkieProgrammer.exe, so backups,
logs, exports, lab drivers and the updatable CHIRP library are plain folders
the user can see and copy.
"""
from __future__ import annotations

import os
import sys
from pathlib import Path

FROZEN = bool(getattr(sys, "frozen", False))
_PKG_PARENT = Path(__file__).resolve().parent.parent
# Portable layout: <root>/python/python.exe, <root>/app/walkie_programmer, <root>/lib/chirp
PORTABLE = (not FROZEN) and _PKG_PARENT.name == "app" and (_PKG_PARENT.parent / "python" / "python.exe").exists()
# Android: the Kotlin host sets WALKIE_APP_DIR to the app's private files directory before importing us.
ANDROID = bool(os.environ.get("WALKIE_APP_DIR"))

if ANDROID:
    APP_DIR = Path(os.environ["WALKIE_APP_DIR"])
elif FROZEN:
    APP_DIR = Path(sys.executable).resolve().parent
elif PORTABLE:
    APP_DIR = _PKG_PARENT.parent
else:
    APP_DIR = _PKG_PARENT

UPDATABLE_LIB = FROZEN or PORTABLE or ANDROID  # CHIRP lives in lib/chirp and is replaced by zip download, not pip

BACKUPS = APP_DIR / "backups"
LOGS = APP_DIR / "logs"
RADIOS = APP_DIR / "radios.json"
WORKSPACE = APP_DIR / "workspace"
PENDING = APP_DIR / "pending"    # files opened from disk, waiting to be given to a radio; emptied at start-up
EXPORTS = APP_DIR / "exports"
PLANS = APP_DIR / "plans"        # channel plans the user imported or saved
LAB_DRIVERS = APP_DIR / "lab_drivers"
LIB = APP_DIR / "lib"            # frozen builds: CHIRP's package lives in lib/chirp
CHIRP_STATE = APP_DIR / "chirp_state.json"
if ANDROID:
    FIXTURES = APP_DIR / "fixtures"  # copied out of the APK's assets on first start
elif PORTABLE:
    FIXTURES = APP_DIR / "app" / "tests" / "fixtures"
else:
    FIXTURES = APP_DIR / "tests" / "fixtures"


def ensure_dirs() -> None:
    for d in (BACKUPS, LOGS, EXPORTS, LAB_DRIVERS):
        d.mkdir(parents=True, exist_ok=True)


def add_lib_to_path() -> None:
    """Frozen and portable builds import CHIRP from lib/ so it can be replaced in place."""
    if UPDATABLE_LIB and LIB.exists() and str(LIB) not in sys.path:
        sys.path.insert(0, str(LIB))


add_lib_to_path()
