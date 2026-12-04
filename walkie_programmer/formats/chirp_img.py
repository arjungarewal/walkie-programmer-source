"""CHIRP .img files: raw memory map followed by a metadata trailer.

Trailer layout (from CHIRP's chirp_common.CloneModeRadio):
    b"\\x00\\xffchirp\\xeeimg\\x00\\x01" + base64(json metadata)
"""
from __future__ import annotations

import base64
import json
from pathlib import Path

MAGIC = b"\x00\xffchirp\xeeimg\x00\x01"


def write(path: Path, mmap: bytes, rclass: str, vendor: str, model: str, variant: str = "",
          chirp_version: str = "next-20261120") -> None:
    meta = {"rclass": rclass, "vendor": vendor, "model": model, "variant": variant,
            "chirp_version": chirp_version}
    Path(path).write_bytes(mmap + MAGIC + base64.b64encode(json.dumps(meta).encode()))


def read(path: Path) -> tuple[bytes, dict]:
    data = Path(path).read_bytes()
    i = data.rfind(MAGIC)
    if i < 0:
        return data, {}
    try:
        meta = json.loads(base64.b64decode(data[i + len(MAGIC):]))
    except Exception:
        meta = {}
    return data[:i], meta
