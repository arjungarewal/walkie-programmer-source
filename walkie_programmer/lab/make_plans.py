"""Generate the three built-in channel plans (.walkieplan files) from the measured Team Talky table.

    python -m walkie_programmer.lab.make_plans

Reads walkie_programmer/data/vertel_team_talky.json and PMR446_HZ and writes group-default, vertel-team-talky and
pmr446 into walkie_programmer/data/plans/. Runs on the PC only; the apps ship the generated files.
"""
from __future__ import annotations

import json
from pathlib import Path

from ..core import plans
from ..core.channel import Tone
from ..core.plans import Plan, PlanChannel
from .pmr_finder import PMR446_HZ

AUTHOR = "Walkie Programmer"
UPDATED = "2026-11-27"
UNKNOWN_TONE_NOTE = "tone unknown: you will hear the Team Talky, it will not hear you"


def _table() -> dict:
    path = Path(__file__).resolve().parents[1] / "data" / "vertel_team_talky.json"
    chans = json.loads(path.read_text(encoding="utf-8"))["channels"]
    return {n: chans[str(n)] for n in range(1, 17)}  # keys 1-16 only; ignore stale entries


def _tone(entry: dict):
    return Tone.parse(entry["tone"]) if entry.get("tone") else None


def _group(table: dict) -> Plan:
    chans = []
    for n in range(1, 17):
        tx = _tone(table[n]) if n >= 2 else None   # slot 1 stays plain: Team Talky 1 is on another frequency
        chans.append(PlanChannel(slot=n, name=f"Com-{n}", rx_hz=PMR446_HZ[n - 1], tx_tone=tx))
    chans.append(PlanChannel(slot=17, name="Vertel-1", rx_hz=table[1]["frequency_hz"], tx_tone=_tone(table[1])))
    return Plan(id="group-default", name="Group plan", channels=chans, featured=True, author=AUTHOR, updated=UPDATED,
                revision=2,
                description="Com-1..Com-16 on every radio (PMR446 1-16); Com-2..16 send the Vertel Team Talky's tone "
                            "so it hears you; slot 17 (radios with more than 16 channels) is Team Talky channel 1.")


def _vertel(table: dict) -> Plan:
    chans = []
    for n in range(1, 17):
        tone = _tone(table[n])
        chans.append(PlanChannel(slot=n, name=f"Vertel-{n}", rx_hz=table[n]["frequency_hz"], rx_tone=tone,
                                 tx_tone=tone, note="" if tone else UNKNOWN_TONE_NOTE))
    return Plan(id="vertel-team-talky", name="Vertel Team Talky (channels 1-16)", channels=chans, author=AUTHOR,
                updated=UPDATED, revision=1,
                description="The Vertel Team Talky's 16 measured channels, tones on both sides.")


def _pmr() -> Plan:
    chans = [PlanChannel(slot=n + 1, name=f"PMR {n + 1}", rx_hz=hz) for n, hz in enumerate(PMR446_HZ)]
    return Plan(id="pmr446", name="PMR446 channels 1-16", channels=chans, author=AUTHOR, updated=UPDATED, revision=1,
                description="The 16 PMR446 channels, no tones, narrow, low power.")


def build() -> dict[str, Plan]:
    table = _table()
    return {"group-default": _group(table), "vertel-team-talky": _vertel(table), "pmr446": _pmr()}


def main() -> int:
    out = Path(__file__).resolve().parents[1] / "data" / "plans"
    for stem, plan in build().items():
        path = out / f"{stem}{plans.EXTENSION}"
        path.write_text(plans.dumps(plan), encoding="utf-8", newline="\n")
        print(path)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
