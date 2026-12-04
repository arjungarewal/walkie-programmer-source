"""Build the Windows folder distribution.

    python packaging/build_windows.py

Produces dist/WalkieProgrammer/ (run WalkieProgrammer.exe) and dist/WalkieProgrammer-win64.zip.
CHIRP's package is copied to dist/WalkieProgrammer/lib/chirp so the app can update it.
"""
from __future__ import annotations

import shutil
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
DIST = ROOT / "dist" / "WalkieProgrammer"


def main() -> int:
    for d in (ROOT / "build", ROOT / "dist"):
        shutil.rmtree(d, ignore_errors=True)
    cmd = [sys.executable, "-m", "PyInstaller", "--noconfirm", "--clean", str(ROOT / "packaging" / "walkie.spec"),
           "--distpath", str(ROOT / "dist"), "--workpath", str(ROOT / "build")]
    print(" ".join(cmd))
    subprocess.run(cmd, check=True, cwd=str(ROOT))

    # CHIRP library, updatable: copy the installed package minus the GUI parts.
    import chirp
    src = Path(chirp.__file__).parent
    dst = DIST / "lib" / "chirp"
    shutil.copytree(src, dst, ignore=shutil.ignore_patterns("__pycache__", "wxui", "*.pyc", "locale"))
    try:
        from walkie_programmer import chirp_bridge
        commit = chirp_bridge.version_info().get("commit") or ""
    except Exception:
        commit = ""
    (dst / "INSTALLED_COMMIT").write_text(commit, encoding="utf-8")
    for d in ("backups", "logs", "exports", "lab_drivers"):
        (DIST / d).mkdir(exist_ok=True)
    shutil.copy(ROOT / "packaging" / "Create desktop shortcut.bat", DIST)
    shutil.copy(ROOT / "README.md", DIST)

    zip_base = ROOT / "dist" / "WalkieProgrammer-win64"
    shutil.make_archive(str(zip_base), "zip", ROOT / "dist", "WalkieProgrammer")
    size = sum(f.stat().st_size for f in DIST.rglob("*") if f.is_file()) / 1e6
    print(f"built {DIST} ({size:.0f} MB) and {zip_base}.zip; CHIRP commit {commit[:10] or 'unknown'}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
