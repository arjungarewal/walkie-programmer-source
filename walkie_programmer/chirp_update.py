"""Keep the embedded CHIRP library aligned with upstream.

Policy (chosen by the user): manual check, then install on request, then a
self-check; if the self-check fails the previous commit is reinstalled.

Sources of truth:
* CHIRP's own "latest build" endpoint, the same one the CHIRP program asks:
  http://chirpmyradio.com/report/latest -> {"latest": "next-20261120"}
* CHIRP's git repository on GitHub, from which the library is installed at a
  specific commit so every install is reproducible and reversible.
"""
from __future__ import annotations

import json
import re
import shutil
import subprocess
import sys
import urllib.request
from datetime import datetime, timezone
from pathlib import Path
from typing import Optional

from .paths import APP_DIR as ROOT, CHIRP_STATE as STATE, FIXTURES, FROZEN, LIB, UPDATABLE_LIB  # noqa: E402

REPO = "kk7ds/chirp"
UA = "walkie-programmer"


def _get(url: str, timeout: float = 10) -> dict:
    req = urllib.request.Request(url, headers={"User-Agent": UA, "Accept": "application/json"})
    with urllib.request.urlopen(req, timeout=timeout) as r:
        return json.loads(r.read().decode("utf-8"))


def load_state() -> dict:
    if STATE.exists():
        try:
            return json.loads(STATE.read_text(encoding="utf-8"))
        except ValueError:
            pass
    return {}


def save_state(state: dict) -> None:
    STATE.write_text(json.dumps(state, indent=2), encoding="utf-8")


def installed() -> dict:
    from . import chirp_bridge
    return chirp_bridge.version_info()


def official_latest() -> Optional[str]:
    """CHIRP's published build name, e.g. 'next-20261120'."""
    try:
        return _get("http://chirpmyradio.com/report/latest").get("latest")
    except Exception:
        return None


def github_master() -> Optional[dict]:
    try:
        d = _get(f"https://api.github.com/repos/{REPO}/commits/master")
        return {"sha": d["sha"], "date": d["commit"]["committer"]["date"]}
    except Exception:
        return None


def commit_for_build(build: str) -> Optional[dict]:
    """The last master commit on or before the date in a 'next-YYYYMMDD' build name."""
    m = re.search(r"(\d{4})(\d{2})(\d{2})", build or "")
    if not m:
        return None
    until = f"{m.group(1)}-{m.group(2)}-{m.group(3)}T23:59:59Z"
    try:
        d = _get(f"https://api.github.com/repos/{REPO}/commits?sha=master&until={until}&per_page=1")
        if d:
            return {"sha": d[0]["sha"], "date": d[0]["commit"]["committer"]["date"]}
    except Exception:
        return None
    return None


def commit_date(sha: str) -> Optional[str]:
    try:
        return _get(f"https://api.github.com/repos/{REPO}/commits/{sha}")["commit"]["committer"]["date"]
    except Exception:
        return None


def check() -> dict:
    """Compare what is installed with CHIRP's published build. Network errors are reported, not raised.

    The target is the commit matching CHIRP's published 'next' build, so the
    library tracks the same code the CHIRP program ships. An update is offered
    only when that commit is newer than the installed one."""
    inst = installed()
    build = official_latest()
    master = github_master()
    state = load_state()
    info = {"installed_commit": inst.get("commit"), "installed_radios": inst.get("radios"),
            "installed_date": commit_date(inst["commit"]) if inst.get("commit") else None,
            "official_latest": build, "master": master, "verified_commit": state.get("verified_commit"),
            "previous_commit": state.get("previous_commit")}
    target = (commit_for_build(build) if build else None) or master
    info["target"] = target
    info["update_available"] = bool(
        target and target["sha"] != inst.get("commit")
        and (not info["installed_date"] or target["date"] > info["installed_date"]))
    return info


def _download_zip(sha: str, log=print) -> Path:
    """GitHub source archive of one commit, saved to a fresh temp folder."""
    import tempfile
    url = f"https://codeload.github.com/{REPO}/zip/{sha}"
    log(f"downloading {url}")
    req = urllib.request.Request(url, headers={"User-Agent": UA})
    tmp = Path(tempfile.mkdtemp(prefix="chirp-update-"))
    dst = tmp / "chirp.zip"
    with urllib.request.urlopen(req, timeout=120) as r, open(dst, "wb") as f:
        shutil.copyfileobj(r, f)
    return dst


def install_commit(sha: str, log=print) -> None:
    if UPDATABLE_LIB:
        _install_commit_frozen(sha, log)
        return
    # CHIRP's package version is always "0.0.0" from git, so pip must be told to
    # reinstall even though the version did not change. Dependencies are left alone.
    cmd = [sys.executable, "-m", "pip", "install", "--quiet", "--no-input", "--force-reinstall", "--no-deps",
           f"chirp @ git+https://github.com/{REPO}.git@{sha}"]
    log("running: " + " ".join(cmd[-3:]))
    proc = subprocess.run(cmd, capture_output=True, text=True)
    if proc.returncode != 0:
        raise RuntimeError(f"pip failed:\n{proc.stdout[-2000:]}\n{proc.stderr[-2000:]}")


def _install_commit_frozen(sha: str, log=print) -> None:
    """No pip in a frozen build: fetch the source zip and swap lib/chirp.
    The previous copy is kept as lib/chirp.prev for rollback."""
    zpath = _download_zip(sha, log)
    try:
        install_from_zip(zpath, sha, log)
    finally:
        shutil.rmtree(zpath.parent, ignore_errors=True)


# Android excludes CHIRP's GUI, locale, CLI and data folders from the installed tree (packaging/prune_chirp.py).
PRUNE_DIRS = ("wxui", "locale", "share", "cli", "stock_configs", "sources", "__pycache__")
PRUNE_FILES = ("serialtrace.py",)


def install_from_zip(zip_path: Path, sha: str, log=print, prune: Optional[bool] = None) -> Path:
    """Swap lib/chirp with the chirp/ package found inside a GitHub source zip; keep lib/chirp.prev.

    `prune` drops the GUI/locale/CLI folders (default: on Android, where they would only add weight).
    The Android app downloads the zip itself (Kotlin) and calls this through android_api."""
    import zipfile
    from .paths import ANDROID
    if prune is None:
        prune = ANDROID
    zip_path = Path(zip_path)
    extract = zip_path.parent / f"x-{zip_path.stem}"
    if extract.exists():
        shutil.rmtree(extract)
    with zipfile.ZipFile(zip_path) as z:
        members = [m for m in z.namelist() if "/chirp/" in m and not m.endswith("/")]
        z.extractall(extract, members)
    src = next(extract.glob("*/chirp"), None)
    if src is None or not (src / "directory.py").exists():
        raise RuntimeError("downloaded archive does not contain chirp/directory.py")
    LIB.mkdir(parents=True, exist_ok=True)
    target, prev = LIB / "chirp", LIB / "chirp.prev"
    if prev.exists():
        shutil.rmtree(prev)
    if target.exists():
        target.rename(prev)
    if prune:
        shutil.copytree(src, target, ignore=lambda d, names: [n for n in names if n in PRUNE_DIRS or n in PRUNE_FILES])
    else:
        shutil.copytree(src, target)
    (target / "INSTALLED_COMMIT").write_text(sha, encoding="utf-8")
    shutil.rmtree(extract, ignore_errors=True)
    log(f"installed lib/chirp from {sha[:10]}")
    return target


def self_check_inline() -> list[str]:
    """Load every CHIRP driver and decode the fixture image through the bridge (runs in-process)."""
    problems: list[str] = []
    try:
        from . import chirp_bridge
        from .core.driver import RadioImage
        from .formats import chirp_img
        classes = chirp_bridge.chirp_classes()
        if len(classes) < 300:
            problems.append(f"only {len(classes)} radios registered")
        for c in classes:
            try:
                chirp_bridge.make_driver(c)
            except Exception as e:  # noqa: BLE001
                problems.append(f"{c.__name__}: {e}")
        fx = FIXTURES / "m13pro_chirp_5rm.img"
        if fx.exists():
            from chirp import directory
            rc = directory.get_radio("Baofeng_5RM")
            drv = chirp_bridge.make_driver(rc)(None)
            data, meta = chirp_img.read(fx)
            img = RadioImage("x", data, {"chirp_metadata": meta})
            chans = drv.decode(img)
            used = [c for c in chans if c]
            if len(used) != 22 or used[0].rx_hz != 144925000:
                problems.append(f"fixture decode mismatch: {len(used)} channels")
            if drv.encode(chans, img).data != data:
                problems.append("fixture re-encode changed bytes")
    except Exception as e:  # noqa: BLE001
        problems.append(f"self-check crashed: {e}")
    return problems[:20]


def self_check(log=print) -> list[str]:
    """Run the self-check in a fresh process so the newly installed package is really tested."""
    if FROZEN:
        exe = ROOT / "walkie.exe"
        cmd = [str(exe), "--selfcheck"] if exe.exists() else [sys.executable, "--selfcheck"]
    else:
        cmd = [sys.executable, "-m", "walkie_programmer", "--selfcheck"]
    proc = subprocess.run(cmd, capture_output=True, text=True, timeout=600, cwd=str(ROOT))
    out = (proc.stdout or "").strip()
    if proc.returncode == 0 and out.endswith("OK"):
        return []
    lines = [ln for ln in out.splitlines() if ln.strip()] or [f"self-check failed: {(proc.stderr or '')[-800:]}"]
    return lines[:20]


def update(target_sha: str, log=print) -> dict:
    """Install target, self-check, roll back on failure. Returns a report dict."""
    before = installed().get("commit")
    log(f"installed commit: {before}")
    install_commit(target_sha, log)
    log("installed; running self-check")
    problems = self_check(log)
    return finish_update(target_sha, problems, log, before=before)


def _restore_previous(log=print) -> bool:
    """Put the previous library back without a download: lib/chirp.prev when it exists, else (Android) drop
    lib/chirp so the copy bundled in the app is used again. Returns False when neither applies."""
    from .paths import ANDROID
    cur, old = LIB / "chirp", LIB / "chirp.prev"
    if UPDATABLE_LIB and old.exists():
        if cur.exists():
            shutil.rmtree(cur)
        old.rename(cur)
        log("restored lib/chirp from lib/chirp.prev")
        return True
    if ANDROID and cur.exists():
        shutil.rmtree(cur)
        log("removed lib/chirp; the copy bundled in the app is used again")
        return True
    return False


def finish_update(target_sha: str, problems: list[str], log=print, before: Optional[str] = None) -> dict:
    """Record a verified install or roll it back. Android calls this after its own-process self-check."""
    state = load_state()
    if before is None:
        # the library this process imported (on Android: the bundled copy until the app restarts)
        before = installed().get("commit") or state.get("verified_commit")
    if problems:
        log("self-check FAILED: " + "; ".join(problems[:5]))
        rolled = None
        if _restore_previous(log):
            rolled = before
        elif before:
            log(f"rolling back to {before[:10]}")
            install_commit(before, log)
            rolled = before
        state["last_failed_commit"] = target_sha
        save_state(state)
        return {"ok": False, "problems": problems, "rolled_back_to": rolled}
    state.update({"previous_commit": before, "verified_commit": target_sha,
                  "verified_at": datetime.now(timezone.utc).isoformat()})
    save_state(state)
    log("self-check passed")
    return {"ok": True, "commit": target_sha}


def rollback(log=print) -> Optional[str]:
    """Go back to the previous library: the on-disk copy when it exists (no download), the bundled copy on
    Android, else a fresh install of the recorded previous commit. Returns the commit now in use, or None."""
    state = load_state()
    prev = state.get("previous_commit")
    if _restore_previous(log):
        prev = prev or "bundled"
    elif prev:
        install_commit(prev, log)
    else:
        return None
    state["verified_commit"], state["previous_commit"] = prev, None
    save_state(state)
    return prev


if __name__ == "__main__":  # python -m walkie_programmer.chirp_update [check|update|rollback]
    cmd = sys.argv[1] if len(sys.argv) > 1 else "check"
    if cmd == "check":
        print(json.dumps(check(), indent=2))
    elif cmd == "update":
        info = check()
        if not info["target"]:
            sys.exit("cannot reach GitHub to find the target commit")
        if not info["update_available"]:
            print("already at", info["target"]["sha"][:10])
        else:
            print(json.dumps(update(info["target"]["sha"]), indent=2))
    elif cmd == "rollback":
        print("rolled back to", rollback())
