"""The CHIRP tree and the pyserial stub that ship inside the Android APK still load every driver.

Runs in a fresh interpreter so the pruned tree, not the installed CHIRP package, is what gets imported.
"""
import json
import subprocess
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
BUNDLE = ROOT / "lib" / "chirp-android"
STUB_ROOT = ROOT / "android" / "app" / "src" / "main" / "python"

PROBE = r"""
import builtins, glob, importlib, json, os, sys, tempfile
stub, bundle = sys.argv[1], sys.argv[2]
sys.path[:0] = [stub, bundle]
os.environ["HOME"] = tempfile.mkdtemp(prefix="chirp-home-")  # UnixPlatform would create ~/.chirp here
builtins._ = lambda s: s
import serial
assert serial.__version__.endswith("android-stub"), serial.__file__
assert serial.STOPBITS_TWO == 2 and serial.PARITY_NONE == "N"
import chirp
assert os.path.dirname(chirp.__file__) == os.path.join(bundle, "chirp"), chirp.__file__
from chirp import directory, chirp_common
failed = []
for p in sorted(glob.glob(os.path.join(os.path.dirname(chirp.__file__), "drivers", "*.py"))):
    name = os.path.splitext(os.path.basename(p))[0]
    if name == "__init__":
        continue
    try:
        importlib.import_module("chirp.drivers." + name)
    except Exception as e:
        failed.append(f"{name}: {e!r}")
classes = {c for c in directory.DRV_TO_RADIO.values() if issubclass(c, chirp_common.CloneModeRadio)}
print(json.dumps({"classes": len(classes), "failed": failed}))
"""


@pytest.mark.skipif(not BUNDLE.exists(), reason="lib/chirp-android not generated (python packaging/prune_chirp.py)")
def test_pruned_chirp_with_serial_stub_loads_every_driver():
    out = subprocess.run([sys.executable, "-I", "-B", "-c", PROBE, str(STUB_ROOT), str(BUNDLE)],  # -B: no .pyc in the bundle
                         capture_output=True, text=True, timeout=180)
    assert out.returncode == 0, out.stderr[-2000:]
    info = json.loads(out.stdout.strip().splitlines()[-1])
    assert info["failed"] == []
    assert info["classes"] >= 500
    assert (BUNDLE / "chirp" / "INSTALLED_COMMIT").read_text().strip()


def test_bundle_has_no_gui_or_cli():
    if not BUNDLE.exists():
        pytest.skip("bundle not generated")
    for name in ("wxui", "locale", "cli", "share", "stock_configs", "sources"):
        assert not (BUNDLE / "chirp" / name).exists(), name
    assert not (BUNDLE / "chirp" / "serialtrace.py").exists()
    assert not list(BUNDLE.rglob("*.pyc"))
