"""Copy channels from one radio to another, adapting what the target cannot do."""
from __future__ import annotations

from dataclasses import replace
from typing import Optional, Type

from . import messages
from .channel import Channel
from .driver import RadioDriver


def convert_channels(source: list[Optional[Channel]], target: Type[RadioDriver],
                     start_number: int = 1, name_prefix: str = "") -> tuple[list[Channel], list[str]]:
    """Return (converted channels numbered from start_number, human-readable notes)."""
    out: list[Channel] = []
    notes: list[str] = []
    n = start_number
    for ch in source:
        if ch is None:
            continue
        if n > target.CHANNELS:
            notes.append(f"ch {ch.number}: dropped, target only has {target.CHANNELS} channels")
            continue
        if not any(lo <= ch.rx_hz <= hi for lo, hi in target.BANDS):
            notes.append(f"ch {ch.number}: dropped, {ch.rx_hz / 1e6:.5f} MHz is outside the target's bands")
            continue
        new = replace(ch, number=n, extras={})
        if ch.extras.get("digital") and not target.SUPPORTS_DIGITAL:
            new.rx_tone = new.tx_tone = None
            notes.append(f"ch {ch.number} -> {n}: GMSK digital (key {ch.extras.get('key')}) "
                         "copied as plain analog FM, no tone")
        if new.power not in target.POWER_LEVELS:
            new.power = "high" if "high" in target.POWER_LEVELS else target.POWER_LEVELS[0]
        if target.NAME_LENGTH:
            if not new.name:
                new.name = f"{name_prefix}{ch.number:02d}" if name_prefix else f"CH{ch.number:02d}"
            if len(new.name) > target.NAME_LENGTH:
                notes.append(f"ch {ch.number} -> {n}: name '{new.name}' truncated to {target.NAME_LENGTH}")
                new.name = new.name[:target.NAME_LENGTH]
        else:
            new.name = ""
        if ch.extras.get("comment"):
            new.extras["comment"] = ch.extras["comment"]
        out.append(new)
        n += 1
    return out, notes


def first_free_channel(channels: list[Optional[Channel]]) -> int:
    for i, ch in enumerate(channels):
        if ch is None:
            return i + 1
    return len(channels) + 1


UNCHANGED = object()  # sentinel for bulk_edit: leave this field alone


def bulk_edit(channels: list[Optional[Channel]], numbers: list[int], *, skip=UNCHANGED, power=UNCHANGED,
              narrow=UNCHANGED, rx_tone=UNCHANGED, tx_tone=UNCHANGED, tx_inhibit=UNCHANGED,
              name_prefix=UNCHANGED) -> list[Optional[Channel]]:
    """Return a copy with the given fields changed on every non-empty channel in numbers.

    Pass a value to set it, or leave the keyword out to keep the channel's own.
    name_prefix renames the channels to <prefix><two-digit number>.
    """
    out = list(channels)
    for n in numbers:
        if not 1 <= n <= len(out) or out[n - 1] is None:
            continue
        ch = replace(out[n - 1], extras=dict(out[n - 1].extras))
        if skip is not UNCHANGED:
            ch.skip = bool(skip)
        if power is not UNCHANGED:
            ch.power = power
        if narrow is not UNCHANGED:
            ch.narrow = bool(narrow)
        if rx_tone is not UNCHANGED and not ch.extras.get("digital"):
            ch.rx_tone = rx_tone
        if tx_tone is not UNCHANGED and not ch.extras.get("digital"):
            ch.tx_tone = tx_tone
        if tx_inhibit is not UNCHANGED:
            ch.tx_inhibit = bool(tx_inhibit)
        if name_prefix is not UNCHANGED:
            ch.name = f"{name_prefix}{n:02d}"
        out[n - 1] = ch
    return out


def move_channels(channels: list[Optional[Channel]], numbers: list[int], start: int,
                  total: int) -> tuple[list[Optional[Channel]], list[str]]:
    """Move the channels with the given numbers so the first lands on `start`,
    keeping their order and gaps. Source slots are cleared; a slot that another
    moved channel vacated may be reused. Returns (channels, notes)."""
    numbers = sorted(n for n in numbers if 1 <= n <= len(channels) and channels[n - 1] is not None)
    if not numbers:
        return list(channels), [messages.nothing_to_move()]
    shift = start - numbers[0]
    out: list[Optional[Channel]] = list(channels) + [None] * max(0, total - len(channels))
    moving = {n: out[n - 1] for n in numbers}
    for n in numbers:
        out[n - 1] = None
    notes = []
    for n in numbers:
        dest = n + shift
        if not 1 <= dest <= total:
            notes.append(messages.move_left_out(n, total))
            continue
        if out[dest - 1] is not None:
            notes.append(messages.move_replaces(dest))
        out[dest - 1] = replace(moving[n], number=dest, extras=dict(moving[n].extras))
    return out[:total], notes


def merge(existing: list[Optional[Channel]], incoming: list[Channel], total: int) -> list[Optional[Channel]]:
    """Place incoming channels (already numbered) into a copy of existing."""
    out: list[Optional[Channel]] = list(existing) + [None] * max(0, total - len(existing))
    for ch in incoming:
        if 1 <= ch.number <= total:
            out[ch.number - 1] = ch
    return out[:total]
