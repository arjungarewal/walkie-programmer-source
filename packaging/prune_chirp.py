"""Produce lib/chirp-android: the CHIRP driver library without its GUI, locale, CLI and data folders.

The Android app bundles this tree through Chaquopy. The same pruned layout is what the in-app updater
installs at runtime, so anything that works here works there.

    python packaging/prune_chirp.py                 # from the CHIRP installed in this Python
    python packaging/prune_chirp.py --src path/to/chirp --commit <sha>

The INSTALLED_COMMIT marker is taken from --commit, else from chirp_state.json (verified_commit), else
from the installed package's direct_url.json.
"""
from __future__ import annotations

import argparse
import json
import shutil
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
DEFAULT_OUT = ROOT / "lib" / "chirp-android"
EXCLUDE_DIRS = {"wxui", "locale", "share", "cli", "stock_configs", "sources", "__pycache__"}
EXCLUDE_FILES = {"serialtrace.py"}  # imports pyserial's Serial class and chirp.wxui.config


def installed_chirp_dir() -> Path:
    import chirp  # noqa: WPS433 - the installed package is the source
    return Path(chirp.__file__).resolve().parent


def installed_commit() -> str | None:
    state = ROOT / "chirp_state.json"
    if state.exists():
        sha = json.loads(state.read_text(encoding="utf-8")).get("verified_commit")
        if sha:
            return sha
    try:
        import importlib.metadata as md
        direct = md.distribution("chirp").read_text("direct_url.json")
        if direct:
            return (json.loads(direct).get("vcs_info") or {}).get("commit_id")
    except Exception:  # noqa: BLE001
        return None
    return None


def prune(src: Path, out: Path, commit: str | None) -> dict:
    if not (src / "directory.py").exists():
        raise SystemExit(f"{src} does not look like the chirp package (no directory.py)")
    for attempt in range(20):  # OneDrive holds folders for a moment after files change
        if not out.exists():
            break
        try:
            shutil.rmtree(out)
        except PermissionError:
            if attempt == 19:
                raise
            time.sleep(0.5)
    pkg = out / "chirp"  # `out` goes on sys.path (or is a Chaquopy source root); the package inside is `chirp`
    pkg.mkdir(parents=True)
    copied = 0
    for path in sorted(src.rglob("*")):
        rel = path.relative_to(src)
        if any(part in EXCLUDE_DIRS for part in rel.parts):
            continue
        if path.is_dir():
            (pkg / rel).mkdir(parents=True, exist_ok=True)
            continue
        if rel.name in EXCLUDE_FILES or rel.suffix == ".pyc":
            continue
        (pkg / rel).parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(path, pkg / rel)
        copied += 1
    if commit:
        (pkg / "INSTALLED_COMMIT").write_text(commit, encoding="utf-8")  # read by chirp_bridge.version_info()
    return {"files": copied, "commit": commit, "out": str(out)}


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--src", type=Path, default=None, help="chirp package directory (default: the installed one)")
    ap.add_argument("--out", type=Path, default=DEFAULT_OUT)
    ap.add_argument("--commit", default=None)
    a = ap.parse_args(argv)
    src = a.src or installed_chirp_dir()
    info = prune(src, a.out, a.commit or installed_commit())
    print(json.dumps(info, indent=2))
    return 0


if __name__ == "__main__":
    sys.exit(main())
