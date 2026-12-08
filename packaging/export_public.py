"""Make the public copy of this project: the files that are published, and nothing else.

    python packaging/export_public.py [TARGET_DIR]        (default: ~/walkie-programmer-public)

The working repository holds things that are not for publication: working notes with people's names, research,
radio backups, logs, the release keystore. So the public repository is a separate folder with its own history, and
this script fills it from an allow-list of tracked files. It then checks the result: no keystore, no local
properties, no signing password, none of the private strings in PRIVATE. Anything it finds stops the export.

The target's own .git folder is left alone, so the public history is made there: run this, look at `git status`
in the target, commit, push.
"""
from __future__ import annotations

import re
import shutil
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
# tracked paths that are published: whole folders (trailing slash) or single files
PUBLISH = [
    "walkie_programmer/", "android/", "lib/chirp-android/", "tests/", "packaging/", "docs/guide/",
    "video/copy-a-radio/assets/screens/",      # the app screens the guide is made from
    "docs/windows.png",                        # the README's picture of the Windows app
    "docs/ANDROID.md", "README.md", "LICENSE", "THIRD-PARTY.md", ".gitignore", "pytest.ini", "requirements-dev.txt",
    "setup.cfg", "chirp_state.json",
]
# never published, whatever the list above says
FORBIDDEN = re.compile(r"(\.jks|\.keystore|local\.properties|\.pem)$", re.I)
# strings that must not appear in a published text file (CHIRP's own files are its authors' and are not scanned)
PRIVATE = re.compile(
    r"walkie\.(store|key)Password\s*=|"                        # a signing password written into a file
    r"getProperty\(\"walkie\.(store|key)Password\",\s*\"|"       # ... or as a default in the build file
    r"\b(?:\d{1,3}\.){3}\d{1,3}:\d{4,5}\b|"                     # an address and port (wireless debugging)
    r"adb-[0-9A-Z]{10,}|"                                       # a phone's serial
    r"[A-Za-z0-9._%+-]+@gmail\.com|"                            # a personal mail address
    r"Users[\\/]+Arjun",                                         # a path on the author's PC
)
TEXT = {".py", ".kt", ".kts", ".md", ".txt", ".xml", ".json", ".toml", ".cfg", ".ini", ".properties", ".pro", ".bat",
        ".spec", ".log", ".csv", ".walkieplan", ".gradle", ".html", ".tpl", ""}
# The author's own list of exact strings that must never be published (a radio's Bluetooth address, people's names,
# ...): one per line, compared without regard to case. It lives with the private notes, so it is never exported
# itself, and a copy of this project without it simply has no such list.
PRIVATE_LIST = ROOT / "docs" / "superpowers" / "private-strings.txt"


def private_strings() -> list[str]:
    if not PRIVATE_LIST.exists():
        return []
    lines = PRIVATE_LIST.read_text(encoding="utf-8").splitlines()
    return [s.strip().lower() for s in lines if s.strip() and not s.lstrip().startswith("#")]


def tracked() -> list[str]:
    out = subprocess.run(["git", "ls-files", "-z"], cwd=ROOT, check=True, capture_output=True).stdout
    return [p for p in out.decode("utf-8").split("\0") if p]


def wanted(path: str) -> bool:
    return any(path == rule or (rule.endswith("/") and path.startswith(rule)) for rule in PUBLISH)


def main() -> int:
    target = Path(sys.argv[1]) if len(sys.argv) > 1 else Path.home() / "walkie-programmer-public"
    files = [p for p in tracked() if wanted(p)]
    problems = [f"forbidden file in the list: {p}" for p in files if FORBIDDEN.search(p)]
    listed = private_strings()
    for p in files:
        src = ROOT / p
        if src.suffix.lower() not in TEXT:
            continue
        text = src.read_bytes().decode("utf-8", "replace")
        for n, line in enumerate(text.splitlines(), 1):
            low = line.lower()
            for s in listed:                       # the author's list is checked everywhere, CHIRP's files included
                if s in low:
                    problems.append(f"{p}:{n}: a string from the private list ({s[:4]}...)")
            if p.startswith("lib/chirp-android/"):
                continue
            hit = PRIVATE.search(line)
            if hit:
                problems.append(f"{p}:{n}: private text ({hit.group(0)[:24]})")
    if problems:
        print("NOT exported. Fix these first:")
        print("\n".join("  " + x for x in problems[:40]))
        return 1
    target.mkdir(parents=True, exist_ok=True)
    for child in target.iterdir():                 # empty the target, keeping its own history
        if child.name == ".git":
            continue
        shutil.rmtree(child) if child.is_dir() else child.unlink()
    for p in files:
        dest = target / p
        dest.parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(ROOT / p, dest)
    size = sum((target / p).stat().st_size for p in files)
    print(f"exported {len(files)} files, {size / 1e6:.1f} MB, to {target}")
    tops: dict[str, int] = {}
    for p in files:
        tops[p.split("/")[0]] = tops.get(p.split("/")[0], 0) + 1
    print("  " + ", ".join(f"{k}: {v}" for k, v in sorted(tops.items())))
    return 0


if __name__ == "__main__":
    sys.exit(main())
