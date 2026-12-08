"""Build the portable Windows app on python.org's signed embeddable runtime.

    python packaging/build_portable.py [path\\to\\python-3.13.x-embed-amd64.zip]

Why not a single .exe: Windows Smart App Control blocks unsigned executables,
and we have no code-signing certificate. Every binary in this layout is signed
by the Python Software Foundation; our code and CHIRP are plain Python files.

Result: dist/WalkieProgrammer-portable/
    WalkieProgrammer.cmd      double-click to open the window
    walkie.cmd                command line: walkie read --port COM6
    python/                   embeddable Python + Tk (signed)
    app/walkie_programmer     this program
    app/site-packages         dependencies (pyserial, lark, yattag; bleak and winrt for Bluetooth)
    lib/chirp                 CHIRP's driver library (updatable in-app)
    backups/ logs/ exports/ lab_drivers/
and dist/WalkieProgrammer-portable-win64.zip
"""
from __future__ import annotations

import shutil
import sys
import urllib.request
import zipfile
from pathlib import Path

import os

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
# Install straight into the per-user Programs folder (where python.org's own
# installer lives), outside OneDrive: the sync client holds freshly written
# files open and breaks rebuilds, and apps should not keep logs in a synced
# folder anyway. The zip goes to the project's dist/ for copying elsewhere.
BUILD_HOME = Path(os.environ.get("LOCALAPPDATA", ROOT)) / "Programs"
FINAL = BUILD_HOME / "WalkieProgrammer"
DIST = BUILD_HOME / "WalkieProgrammer.new"   # staged here, then swapped into place
PY_VERSION = "%d.%d.%d" % sys.version_info[:3]
USER_DIRS = ("backups", "logs", "exports", "lab_drivers", "plans")   # kept across rebuilds (see the swap below)
# written by the radio-first API once the Windows screens use it; carried over when present, never created here
USER_EXTRAS = ("workspace", "radios.json")
EMBED_URL = f"https://www.python.org/ftp/python/{PY_VERSION}/python-{PY_VERSION}-embed-amd64.zip"
PURE_DEPS = ["serial", "lark", "yattag"]
# Bluetooth (walkie_programmer/ui/bledevice.py). bleak's Windows backend is the winrt packages, which hold the only
# binaries in the build that python.org did not sign. Where Windows refuses to load them the app runs without
# Bluetooth; where they are not installed on the build PC the build goes on without them.
BLE_DEPS = ["bleak", "winrt", "typing_extensions"]


def embed_zip(arg: str | None) -> Path:
    if arg:
        return Path(arg)
    cache = Path(ROOT / "build" / f"python-{PY_VERSION}-embed-amd64.zip")
    if not cache.exists():
        cache.parent.mkdir(parents=True, exist_ok=True)
        print("downloading", EMBED_URL)
        with urllib.request.urlopen(EMBED_URL, timeout=120) as r, open(cache, "wb") as f:
            shutil.copyfileobj(r, f)
    return cache


def main() -> int:
    if not _remove(DIST, attempts=20):   # a scanner can hold a folder of an earlier, failed build open for a while
        print(f"cannot clear {DIST} (a file in it is open); close what holds it and build again")
        return 1
    DIST.mkdir(parents=True)
    py = DIST / "python"
    with zipfile.ZipFile(embed_zip(sys.argv[1] if len(sys.argv) > 1 else None)) as z:
        z.extractall(py)

    # Tk: the embeddable package has no tkinter; take the signed pieces from this install.
    full = Path(sys.base_prefix)
    for name in ("_tkinter.pyd", "tcl86t.dll", "tk86t.dll", "zlib1.dll"):
        src = full / "DLLs" / name
        if src.exists():
            shutil.copy(src, py / name)
    shutil.copytree(full / "tcl", py / "tcl", ignore=shutil.ignore_patterns("*.lib", "nmake", "*.sh", "dde*", "reg*"))
    (py / "Lib").mkdir()
    shutil.copytree(full / "Lib" / "tkinter", py / "Lib" / "tkinter", ignore=shutil.ignore_patterns("__pycache__", "test"))

    # search path for the embedded interpreter
    pth = next(py.glob("python3*._pth"))
    pth.write_text("\n".join([pth.read_text().splitlines()[0], ".", "Lib", "..\\app", "..\\app\\site-packages", "..\\lib", ""]),
                   encoding="ascii")

    app = DIST / "app"
    shutil.copytree(ROOT / "walkie_programmer", app / "walkie_programmer",
                    ignore=shutil.ignore_patterns("__pycache__", "*.pyc"))
    (app / "tests").mkdir()
    shutil.copytree(ROOT / "tests" / "fixtures", app / "tests" / "fixtures")
    site = app / "site-packages"
    site.mkdir()
    import importlib
    for dep in PURE_DEPS:
        src = Path(importlib.import_module(dep).__file__).parent
        shutil.copytree(src, site / dep, ignore=shutil.ignore_patterns("__pycache__", "*.pyc", "tests", "test"))

    try:
        for dep in BLE_DEPS:
            module = importlib.import_module(dep)
            if getattr(module, "__path__", None):      # a package (winrt is one without an __init__.py of its own)
                shutil.copytree(Path(list(module.__path__)[0]), site / dep,
                                ignore=shutil.ignore_patterns("__pycache__", "*.pyc", "__pyinstaller"))
            else:
                shutil.copy(module.__file__, site)
    except ImportError as e:
        print(f"note: built without Bluetooth ({e}); install it with: python -m pip install bleak")
        for dep in BLE_DEPS:
            shutil.rmtree(site / dep, ignore_errors=True)

    import chirp
    shutil.copytree(Path(chirp.__file__).parent, DIST / "lib" / "chirp",
                    ignore=shutil.ignore_patterns("__pycache__", "wxui", "*.pyc", "locale"))
    from walkie_programmer import chirp_bridge
    commit = chirp_bridge.version_info().get("commit") or ""
    (DIST / "lib" / "chirp" / "INSTALLED_COMMIT").write_text(commit, encoding="utf-8")

    for d in USER_DIRS:
        (DIST / d).mkdir()
    (DIST / "WalkieProgrammer.cmd").write_text(
        '@echo off\r\nstart "" "%~dp0python\\pythonw.exe" -m walkie_programmer\r\n', encoding="ascii")
    (DIST / "walkie.cmd").write_text(
        '@echo off\r\n"%~dp0python\\python.exe" -m walkie_programmer %*\r\n', encoding="ascii")
    shutil.copy(ROOT / "packaging" / "Create desktop shortcut.bat", DIST)
    shutil.copy(ROOT / "walkie_programmer" / "ui" / "app.ico", DIST / "WalkieProgrammer.ico")   # the shortcut's icon
    shutil.copy(ROOT / "README.md", DIST)
    # fixtures live under app/ for the portable layout; tell paths.py where they are
    (DIST / "app" / "tests" / "fixtures" / ".keep").touch()

    # zip the clean staged tree *before* the user's data is carried over: the shareable zip must never
    # contain anyone's radio backups or serial logs
    (ROOT / "dist").mkdir(exist_ok=True)
    zip_path = ROOT / "dist" / "WalkieProgrammer-win64.zip"
    with zipfile.ZipFile(zip_path, "w", zipfile.ZIP_DEFLATED) as z:
        for f in sorted(DIST.rglob("*")):
            if f.is_file():
                z.write(f, str(Path("WalkieProgrammer") / f.relative_to(DIST)))

    # swap the finished folder into place: the old install (if any) is renamed
    # aside first, so a locked file can never leave a half-deleted app behind
    old = BUILD_HOME / "WalkieProgrammer.old"
    _remove(old)
    if FINAL.exists():
        FINAL.rename(old)
        # the user's data lives inside the install folder: carry it over, a rebuild must never lose a backup
        for d in USER_DIRS:
            if (old / d).is_dir():
                shutil.copytree(old / d, DIST / d, dirs_exist_ok=True)
        for name in USER_EXTRAS:
            src = old / name
            if src.is_dir():
                shutil.copytree(src, DIST / name, dirs_exist_ok=True)
            elif src.is_file():
                shutil.copy2(src, DIST / name)
    DIST.rename(FINAL)
    if not _remove(old):
        print(f"note: could not delete {old} (a file is still open); delete it later")

    size = sum(f.stat().st_size for f in FINAL.rglob("*") if f.is_file()) / 1e6
    print(f"built {FINAL} ({size:.0f} MB), zip {zip_path}, CHIRP commit {commit[:10] or 'unknown'}")
    return 0


def _remove(path: Path, attempts: int = 5) -> bool:
    """rmtree with retries; Windows indexers and scanners briefly hold new files open."""
    import time
    for _ in range(attempts):
        shutil.rmtree(path, ignore_errors=True)
        if not path.exists():
            return True
        time.sleep(1)
    return not path.exists()


if __name__ == "__main__":
    sys.exit(main())
