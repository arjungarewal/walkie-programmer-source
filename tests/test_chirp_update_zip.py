"""chirp_update.install_from_zip / finish_update: the zip path Android and the portable build use."""
import json
import zipfile
from pathlib import Path

import pytest

from walkie_programmer import chirp_update

BUNDLE = Path(__file__).resolve().parent.parent / "lib" / "chirp-android" / "chirp"


@pytest.fixture
def lib(tmp_path, monkeypatch):
    monkeypatch.setattr(chirp_update, "LIB", tmp_path / "lib")
    monkeypatch.setattr(chirp_update, "STATE", tmp_path / "chirp_state.json")
    monkeypatch.setattr(chirp_update, "UPDATABLE_LIB", True)
    return tmp_path / "lib"


def make_zip(tmp_path: Path, sha: str, files: dict[str, str]) -> Path:
    """A GitHub source archive: <repo>-<sha>/chirp/<file>."""
    z = tmp_path / f"{sha}.zip"
    with zipfile.ZipFile(z, "w") as zf:
        for name, text in files.items():
            zf.writestr(f"chirp-{sha}/chirp/{name}", text)
        zf.writestr(f"chirp-{sha}/README.md", "not part of the package")
    return z


def test_install_from_zip_swaps_and_keeps_previous(tmp_path, lib):
    first = make_zip(tmp_path, "aaaa1111", {"directory.py": "VERSION = 1\n", "wxui/__init__.py": "gui", "drivers/x.py": "x = 1"})
    target = chirp_update.install_from_zip(first, "aaaa1111", log=lambda s: None, prune=True)
    assert target == lib / "chirp" and (target / "directory.py").read_text() == "VERSION = 1\n"
    assert (target / "INSTALLED_COMMIT").read_text() == "aaaa1111"
    assert not (target / "wxui").exists() and (target / "drivers" / "x.py").exists()
    second = make_zip(tmp_path, "bbbb2222", {"directory.py": "VERSION = 2\n"})
    chirp_update.install_from_zip(second, "bbbb2222", log=lambda s: None, prune=False)
    assert (lib / "chirp" / "directory.py").read_text() == "VERSION = 2\n"
    assert (lib / "chirp.prev" / "directory.py").read_text() == "VERSION = 1\n"


def test_install_rejects_archive_without_chirp(tmp_path, lib):
    z = tmp_path / "bad.zip"
    with zipfile.ZipFile(z, "w") as zf:
        zf.writestr("chirp-x/other/file.py", "")
    with pytest.raises(RuntimeError, match="directory.py"):
        chirp_update.install_from_zip(z, "x", log=lambda s: None)


def test_finish_update_records_or_rolls_back(tmp_path, lib, monkeypatch):
    monkeypatch.setattr(chirp_update, "installed", lambda: {"commit": None})  # no importable chirp in this test
    chirp_update.install_from_zip(make_zip(tmp_path, "aaaa1111", {"directory.py": "1"}), "aaaa1111", log=lambda s: None)
    chirp_update.save_state({"verified_commit": "aaaa1111"})
    chirp_update.install_from_zip(make_zip(tmp_path, "bbbb2222", {"directory.py": "2"}), "bbbb2222", log=lambda s: None)
    ok = chirp_update.finish_update("bbbb2222", [], log=lambda s: None)
    assert ok["ok"] and json.loads((tmp_path / "chirp_state.json").read_text())["verified_commit"] == "bbbb2222"
    assert chirp_update.load_state()["previous_commit"] == "aaaa1111"
    chirp_update.install_from_zip(make_zip(tmp_path, "cccc3333", {"directory.py": "3"}), "cccc3333", log=lambda s: None)
    bad = chirp_update.finish_update("cccc3333", ["only 5 radios registered"], log=lambda s: None)
    assert not bad["ok"] and bad["rolled_back_to"] == "bbbb2222"
    assert (lib / "chirp" / "directory.py").read_text() == "2" and not (lib / "chirp.prev").exists()
    assert chirp_update.load_state()["last_failed_commit"] == "cccc3333"


def test_android_first_install_rolls_back_to_the_bundled_copy(tmp_path, lib, monkeypatch):
    """On Android there is no lib/chirp before the first update: rollback must remove it, not reinstall."""
    from walkie_programmer import paths
    monkeypatch.setattr(paths, "ANDROID", True)
    monkeypatch.setattr(chirp_update, "installed", lambda: {"commit": "bundled123"})
    chirp_update.install_from_zip(make_zip(tmp_path, "new1", {"directory.py": "1"}), "new1", log=lambda s: None)
    assert (lib / "chirp").exists() and not (lib / "chirp.prev").exists()
    ok = chirp_update.finish_update("new1", [], log=lambda s: None)
    assert ok["ok"] and chirp_update.load_state()["previous_commit"] == "bundled123"
    assert chirp_update.rollback(log=lambda s: None) == "bundled123"
    assert not (lib / "chirp").exists()
    assert chirp_update.load_state()["verified_commit"] == "bundled123"
    # a failed self-check on the first install drops lib/chirp too
    chirp_update.install_from_zip(make_zip(tmp_path, "bad1", {"directory.py": "raise ImportError"}), "bad1", log=lambda s: None)
    bad = chirp_update.finish_update("bad1", ["broken"], log=lambda s: None)
    assert not bad["ok"] and bad["rolled_back_to"] == "bundled123" and not (lib / "chirp").exists()


@pytest.mark.skipif(not BUNDLE.exists(), reason="lib/chirp-android not generated")
def test_real_bundle_zip_installs_pruned(tmp_path, lib):
    z = tmp_path / "real.zip"
    with zipfile.ZipFile(z, "w", zipfile.ZIP_DEFLATED) as zf:
        for p in BUNDLE.rglob("*"):
            if p.is_file():
                zf.write(p, f"chirp-abc/chirp/{p.relative_to(BUNDLE).as_posix()}")
        zf.writestr("chirp-abc/chirp/wxui/main.py", "import wx")
    target = chirp_update.install_from_zip(z, "abc", log=lambda s: None, prune=True)
    assert (target / "drivers" / "baofeng_uv17Pro.py").exists() and not (target / "wxui").exists()
