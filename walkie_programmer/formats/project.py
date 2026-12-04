"""JSON project file: one entry per radio with its channels and raw image."""
from __future__ import annotations

import base64
import json
from datetime import datetime
from pathlib import Path
from typing import Optional

from ..core.channel import Channel
from ..core.driver import RadioImage


def save(path: Path, radios: list[dict]) -> None:
    """radios: [{'model': str, 'channels': list[Channel|None], 'image': RadioImage|None}]"""
    doc = {"format": "walkie-programmer-project", "version": 1, "saved_at": datetime.now().isoformat(),
           "radios": []}
    for r in radios:
        img: Optional[RadioImage] = r.get("image")
        doc["radios"].append({
            "model": r["model"],
            "channels": [c.to_dict() if c else None for c in r["channels"]],
            "image": None if img is None else {
                "model": img.model, "read_at": img.read_at.isoformat(), "meta": img.meta,
                "data_b64": base64.b64encode(img.data).decode()},
        })
    Path(path).write_text(json.dumps(doc, indent=1), encoding="utf-8")


def load(path: Path) -> list[dict]:
    doc = json.loads(Path(path).read_text(encoding="utf-8"))
    if doc.get("format") != "walkie-programmer-project":
        raise ValueError("not a walkie-programmer project file")
    out = []
    for r in doc["radios"]:
        img = None
        if r.get("image"):
            i = r["image"]
            img = RadioImage(i["model"], base64.b64decode(i["data_b64"]), i.get("meta", {}),
                             datetime.fromisoformat(i["read_at"]))
        out.append({"model": r["model"], "image": img,
                    "channels": [Channel.from_dict(c) if c else None for c in r["channels"]]})
    return out
