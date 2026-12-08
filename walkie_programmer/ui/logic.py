"""The rules behind the Windows screens, with no Tk in them so they can be tested directly.

Each function mirrors one in the Android app's *Logic.kt files; the two apps must decide the same things.
"""
from __future__ import annotations

import re
from dataclasses import dataclass, field, replace
from typing import Optional

from . import texts

RANGE_LIST_MAX = 6


# ---------------------------------------------------------------------------- numbers as words

def range_text(numbers) -> str:
    """"1–16" only for a contiguous set; otherwise the numbers, at most six, then "and N more". Never an ellipsis."""
    s = sorted(set(numbers))
    if not s:
        return "-"
    if len(s) == 1:
        return str(s[0])
    if s[-1] - s[0] + 1 == len(s):
        return f"{s[0]}–{s[-1]}"
    shown = ", ".join(str(n) for n in s[:RANGE_LIST_MAX])
    return f"{shown} and {len(s) - RANGE_LIST_MAX} more" if len(s) > RANGE_LIST_MAX else shown


def and_text(numbers) -> str:
    s = sorted(set(numbers))
    return f"{s[0]} and {s[1]}" if len(s) == 2 else range_text(s)


def mhz_to_hz(text: str) -> Optional[int]:
    """MHz text to Hz; None when it is not a number."""
    try:
        value = float(text.strip())
    except ValueError:
        return None
    if value != value or value in (float("inf"), float("-inf")):
        return None
    return int(round(value * 1e6))


def split_sentence(text: str) -> tuple[str, str]:
    """A message as a title (its first sentence) and a body (the rest)."""
    m = re.search(r"[.!?](\s+)", text)
    if not m:
        return text.strip(), ""
    return text[: m.start() + 1].strip(), text[m.start() + 1:].strip()


def clear_text(numbers) -> str:
    if len(numbers) == 1:
        return f"Clear channel {numbers[0]}? It becomes empty. Nothing changes on the radio until you write it."
    return (f"Clear {len(numbers)} channels ({range_text(numbers)})? They become empty. "
            "Nothing changes on the radio until you write it.")


def bulk_applies(n: int, numbers) -> str:
    return f"Applies to {texts.channels(n)} ({range_text(numbers)}). Fields left at (keep) are not changed."


# ---------------------------------------------------------------------------- reading and writing progress

@dataclass(frozen=True)
class ReadingView:
    """What the Reading dialog shows: the model once found, the active step (0..2), its lines and the bar."""
    found: Optional[str] = None
    step: int = 0
    read_line: str = texts.STEP_READ
    fraction: float = 0.0
    identify_line: str = texts.STEP_IDENTIFY
    searching: bool = False


def next_reading_view(prev: ReadingView, cur: int, total: int, msg: str) -> ReadingView:
    """Fold one progress report into the view. The step comes from the report itself; steps never go back."""
    msg = msg.strip()
    fraction = min(1.0, max(0.0, cur / total)) if total > 0 else prev.fraction
    if msg.startswith(texts.FOUND_PREFIX):
        found = msg[len(texts.FOUND_PREFIX):]
        found = found[:-1] if found.endswith(".") else found
        return replace(prev, found=found, step=max(prev.step, 1), fraction=0.0,
                       identify_line=texts.STEP_IDENTIFY, searching=False)
    if msg.startswith(texts.DETECTING_PREFIX):
        if prev.step != 0:
            return prev
        if total == 0:
            return replace(prev, identify_line=msg, searching=True)
        return replace(prev, fraction=fraction, identify_line=texts.STEP_IDENTIFY, searching=False)
    return replace(prev, identify_line=texts.STEP_IDENTIFY, searching=False,
                   step=max(prev.step, 2 if total > 0 and cur >= total else 1),
                   read_line=msg if msg.startswith(texts.STEP_READ) else texts.STEP_READ, fraction=fraction)


@dataclass(frozen=True)
class WriteView:
    """What the Write dialog shows while a write runs: the active step (0 = identifying), each step's line, the block."""
    step: int = 0
    lines: tuple = texts.WRITE_STEPS
    block: str = ""
    fraction: float = 0.0


_STEP_RE = re.compile(r"^Step (\d) of 3")


def next_write_view(prev: WriteView, cur: int, total: int, msg: str) -> WriteView:
    msg = msg.strip()
    m = _STEP_RE.match(msg)
    k = int(m.group(1)) if m else None
    if k is not None and 1 <= k <= 3:
        if k < prev.step:
            return prev
        lines = list(prev.lines)
        lines[k - 1] = msg
        same = k == prev.step
        return replace(prev, step=k, lines=tuple(lines), block=prev.block if same else "",
                       fraction=prev.fraction if same else 0.0)
    if total <= 0:
        return prev   # "Looking for the radio", identity checks: no step change
    step = max(prev.step, 2) if msg.startswith(texts.WRITE_BLOCK_PREFIX) else max(prev.step, 1)
    return replace(prev, step=step, block=texts.block(cur, total), fraction=min(1.0, max(0.0, cur / total)))


def write_cancel_visible(view: WriteView) -> bool:
    """Cancel is offered before and during step 1 only; once writing starts the radio is finished and verified."""
    return view.step <= 1


def write_step_line(view: WriteView, k: int) -> str:
    return view.lines[k - 1] + (f" · {view.block}" if k == view.step and view.block else "")


def previous_backup(backups: list) -> Optional[dict]:
    """The newest before-write backup (the undo after a mismatch), or None. Backups are listed newest first."""
    return next((b for b in backups if b.get("kind") == "before-write"), None)


# ---------------------------------------------------------------------------- errors

RETRY_FIRST = ("not_answering", "stopped_answering", "not_responding")
RETRY_ONLY = ("cable_error",)


def error_buttons(code: str, can_retry: bool, can_choose_model: bool) -> list[str]:
    """The error dialog's buttons, primary first; Close is always last."""
    if code in RETRY_FIRST:
        wanted = [texts.TRY_AGAIN, texts.CHOOSE_MODEL]
    elif code == "file_model_unknown":
        wanted = [texts.CHOOSE_MODEL]
    elif code == "upload_refused":   # most likely the wrong model, so choosing it comes first
        wanted = [texts.CHOOSE_MODEL, texts.TRY_AGAIN]
    elif code in RETRY_ONLY:
        wanted = [texts.TRY_AGAIN]
    else:
        wanted = []
    out = [b for b in wanted if (b != texts.TRY_AGAIN or can_retry) and (b != texts.CHOOSE_MODEL or can_choose_model)]
    return out + [texts.CLOSE]


# ---------------------------------------------------------------------------- which radio, which model

def source_file_name(source: str) -> Optional[str]:
    """The file name of a pending read opened from a file, or None for a read from a radio."""
    name = source[5:] if source.startswith("file:") else source
    if not name.strip():
        return None
    return name.replace("\\", "/").rsplit("/", 1)[-1]


def which_radio_title(pending: dict) -> str:
    file = source_file_name(pending.get("source", ""))
    first = not pending.get("candidates")
    if file is not None:
        return texts.open_as_new(file) if first else texts.open_as_which(file)
    return texts.name_it(pending["model"]) if first else texts.which_one(pending["model"])


def restore_needs_confirm(state: str) -> bool:
    """Restoring or opening a file replaces unwritten edits, so it asks first; a clean radio is replaced at once."""
    return state in ("edited", "loaded")


def open_replaces_edits(pending: dict, radio_id: str) -> bool:
    if not pending.get("source"):
        return False
    state = next((c.get("state", "") for c in pending.get("candidates", []) if c["id"] == radio_id), "")
    return restore_needs_confirm(state)


def unique_labels(items: list) -> list[str]:
    """One distinct label per radio or plan for a chooser. Names are not unique, so a chooser that looked an item up
    by its name could act on the wrong one: a repeated name gets its model, and a number if that still repeats."""
    names = [item["name"] for item in items]
    first = [f"{item['name']} ({texts.model_name(item['model'])})" if names.count(item["name"]) > 1 and item.get("model")
             else item["name"] for item in items]
    seen: dict[str, int] = {}
    out = []
    for label in first:
        seen[label] = seen.get(label, 0) + 1
        out.append(label if first.count(label) == 1 else f"{label} #{seen[label]}")
    return out


def initial_choice(candidates: list) -> str:
    """The radio offered first for a read: the only one whose channels match it, else the first one ("" = a new radio)."""
    same = [c for c in candidates if c.get("hint") == "same channels as this read"]
    if len(same) == 1:
        return same[0]["id"]
    return candidates[0]["id"] if candidates else ""


def initial_model(models: list, preferred: str) -> str:
    return preferred if preferred in models else (models[0] if models else "")


def model_groups(models: dict, query: str) -> list[tuple[str, list[str]]]:
    """The picker's groups: our drivers, Lab drivers, then CHIRP vendors by name. A model is listed once."""
    q = query.strip().lower()
    seen: set[str] = set()
    out: list[tuple[str, list[str]]] = []

    def pick(title: str, names: list, title_matches: bool) -> None:
        fresh = []
        for name in names:
            if name != models.get("auto") and name not in seen:
                seen.add(name)
                fresh.append(name)
        shown = fresh if (not q or title_matches) else [n for n in fresh if q in n.lower()]
        if shown:
            out.append((title, shown))

    pick(texts.GROUP_NATIVE, models.get("native", []), False)
    pick(texts.GROUP_LAB, models.get("lab", []), False)
    vendors = models.get("vendors", {})
    for vendor in sorted(vendors, key=str.lower):
        pick(vendor, vendors[vendor], bool(q) and q in vendor.lower())
    return out


# ---------------------------------------------------------------------------- the radio page

@dataclass(frozen=True)
class PageAction:
    id: str
    label: str
    enabled: bool


def select_actions(select_mode: bool, selected: int, used_channels: int, busy: bool) -> list[PageAction]:
    """The second action row: Select and Bulk edit all, or in Select mode the four actions and Done."""
    if not select_mode:
        return [PageAction("select", texts.SELECT, True),
                PageAction("bulk_all", texts.BULK_EDIT_ALL, not busy and used_channels > 0)]
    n = selected
    return [PageAction("edit_first", texts.EDIT_FIRST, n > 0),
            PageAction("bulk", texts.bulk_edit_n(n), not busy and n > 0),
            PageAction("move", texts.move_n(n), not busy and n > 0),
            PageAction("clear", texts.clear_n(n), not busy and n > 0),
            PageAction("done", texts.DONE, True)]


def used_numbers(rows: list) -> list[int]:
    return [r["number"] for r in rows if not r["empty"]]


def field_for(message: str) -> str:
    """Which editor field a core validation message belongs under: rx, tx, tone or other."""
    if re.match(r"^channel \d+: RX ", message):
        return "rx"
    if re.match(r"^channel \d+: TX ", message):
        return "tx"
    if message.startswith("Tone ") or "tone" in message.lower():
        return "tone"
    return "other"


def backup_delete(page: dict, path: str) -> str:
    """How Delete treats one backup: "only" cannot go; "newest_of_clean" is what the channels are loaded from."""
    backups = page["backups"]
    if len(backups) <= 1:
        return "only"
    if page["state"] == "clean" and backups[0]["path"] == path:
        return "newest_of_clean"
    return "normal"


@dataclass(frozen=True)
class MoveRequest:
    """A Move as the core will do it: the used channels so that the first lands on ``start``, keeping order and gaps."""
    numbers: tuple
    start: int
    overwrites: tuple = ()
    left_out: tuple = field(default=())

    @property
    def destinations(self) -> list[int]:
        return [n + self.start - self.numbers[0] for n in self.numbers]

    @property
    def needs_confirm(self) -> bool:
        return bool(self.overwrites or self.left_out)


def move_plan(numbers, start: int, rows: list, channel_count: int) -> Optional[MoveRequest]:
    used = set(used_numbers(rows))
    moving = sorted({n for n in numbers if n in used})
    if not moving:
        return None
    shift = start - moving[0]
    block = set(moving)
    overwrites = tuple(n + shift for n in moving if 1 <= n + shift <= channel_count and n + shift in used and n + shift not in block)
    left_out = tuple(n for n in moving if not 1 <= n + shift <= channel_count)
    return MoveRequest(tuple(moving), start, overwrites, left_out)


def drag_plan(selected, dragged: int, target: int, rows: list, channel_count: int) -> Optional[MoveRequest]:
    """Channel ``dragged`` dropped on row ``target``. A row of the selection moves the whole selection as a block;
    any other row moves alone. None when there is nothing to do, or the block would leave the radio's channels
    (a drag never deletes a channel)."""
    used = set(used_numbers(rows))
    if dragged not in used or target == dragged:
        return None
    numbers = sorted(n for n in selected if n in used) if dragged in selected else [dragged]
    plan = move_plan(numbers, numbers[0] + target - dragged, rows, channel_count)
    return plan if plan is not None and not plan.left_out else None


def move_question(numbers, destinations) -> str:
    if len(numbers) == 1:
        return f"Move channel {numbers[0]} to {destinations[0]}?"
    return f"Move channels {range_text(numbers)} to {range_text(destinations)}?"


def move_replaced(numbers) -> str:
    return f"Channel {numbers[0]} is replaced." if len(numbers) == 1 else f"Channels {and_text(numbers)} are replaced."


def move_confirm_text(plan: MoveRequest, notes: list) -> str:
    """What moves where, what it replaces, and that the radio is not touched yet."""
    middle = None
    if plan.left_out:
        middle = " ".join(notes) or None
    elif plan.overwrites:
        middle = move_replaced(plan.overwrites)
    return " ".join(p for p in (move_question(list(plan.numbers), plan.destinations), middle, texts.MOVE_NOT_ON_RADIO_YET) if p)


def move_intro(numbers) -> str:
    return f"Move {texts.channels(len(numbers))} ({range_text(numbers)}) so that channel {min(numbers)} becomes:"


# ---------------------------------------------------------------------------- copy

def copy_count(selection, source_used: int) -> int:
    return len(selection) if selection else source_used


def has_image(radio: dict) -> bool:
    return radio.get("state") not in ("no-backup", "unreadable")


def default_start(first_free: int, channel_count: int) -> int:
    return first_free if 1 <= first_free <= channel_count else 1


def copy_lands(count: int, first, last, target: str) -> str:
    if count == 0:
        return texts.COPY_NOTHING
    if count == 1:
        return f"1 channel goes to channel {first} of {target}."
    return f"{texts.channels(count)} go to channels {first}–{last} of {target}."


def copy_overwrites(numbers) -> str:
    return f"Overwrites channel {numbers[0]}." if len(numbers) == 1 else f"Overwrites channels {range_text(numbers)}."


def copy_confirm(numbers, target: str) -> str:
    what = (f"Copying overwrites channel {numbers[0]} of {target}." if len(numbers) == 1
            else f"Copying overwrites channels {range_text(numbers)} of {target}.")
    return what + " Nothing changes on the radio until you write it. Copy anyway?"
