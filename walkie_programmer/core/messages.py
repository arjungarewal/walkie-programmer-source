"""User-facing strings, as plain functions returning text."""
from __future__ import annotations

from datetime import datetime

STEP_BACKING_UP = "backing up"
STEP_WRITING = "writing"
STEP_VERIFYING = "verifying"
CHIRP_PREFIX = "CHIRP: "   # the picker names of CHIRP models start with this (chirp_bridge.PREFIX); never in a sentence
# What to check when a Bluetooth radio fails; each Bluetooth sentence ends it with its own next step
BLUETOOTH_CHECK = "Check that the radio is on and Menu > Wireless CPS is set to ON, keep it within a metre or two,"


def display_model(model: str) -> str:
    """A model's name for a sentence: "CHIRP: Baofeng UV-5R" reads "Baofeng UV-5R"."""
    return model[len(CHIRP_PREFIX):] if model.startswith(CHIRP_PREFIX) else model


def bluetooth_write_unsupported(model: str) -> str:
    return f"Writing over Bluetooth isn't supported for {display_model(model)} yet. Use the cable for this radio."


def name_required() -> str:
    return "Give the radio a name."


def radio_unknown() -> str:
    return "That radio is no longer in your list."


def hint_same() -> str:
    return "same channels as this read"


def hint_differ(n: int) -> str:
    return f"{n} channel{'s' if n != 1 else ''} differ from this read"


def hint_no_backup() -> str:
    return "no backup yet"


def no_backup_yet() -> str:
    return "This radio has no backup yet. Plug it in and press Read."


def reading_block(i: int, total: int) -> str:
    return f"Read channels · block {i} of {total}"


def writing_block(i: int, total: int) -> str:
    return f"Write channels · block {i} of {total}"


def step(n: int, of: int, text: str) -> str:
    return f"Step {n} of {of}: {text}"


def cancelled() -> str:
    return "Cancelled."


def detecting(model: str) -> str:
    return looking_for(model)


def looking_for(family: str) -> str:
    return f"Looking for the radio: {family}"


def found_family(model: str, family: str) -> str:
    return f"{display_model(model)}, a radio of the {family}"


def which_model(family: str) -> str:
    return f"Several radios answer like this one (the {family}). Which one is it?"


def stopped_answering(model: str) -> str:
    return f"The {display_model(model)} stopped answering while it was being read. Check the plug, then press Read again."


def stopped_answering_bluetooth(model: str) -> str:
    return (f"The {display_model(model)} stopped answering over Bluetooth while it was being read. "
            f"{BLUETOOTH_CHECK} then press Read again.")


def file_model_unknown() -> str:
    return "The app can't tell which radio this file is for. Choose the model and try again."


def no_chirp_format(model: str) -> str:
    return f"{display_model(model)} has no CHIRP .img format; save a .bin instead."


def found(model: str) -> str:
    return f"Found a {display_model(model)}."


def not_answering(cable: str = "") -> str:
    """``cable`` is the cable's label as the app shows it; when it is unknown the sentence names no cable."""
    fine = f"The cable is fine ({cable})" if cable else "The cable is fine"
    return (f"The radio isn't answering. {fine}, but nothing on it replied. "
            "Check: the radio is on and the volume is up · the plug is pushed all the way in "
            "· it's a radio the app knows.")


def not_answering_bluetooth() -> str:
    return ("The radio isn't answering over Bluetooth. On the radio open Menu > Wireless CPS and set it to ON, "
            "keep it within a metre or two, and try again.")


def wrong_bluetooth_radio(name: str) -> str:
    return f"This is a different radio than {name}. Pick {name} under Bluetooth and try again."


def cable_error(cause: str) -> str:
    """The cable itself failed while the app was looking for the radio (``cause``: a sanitised first line)."""
    return f"The cable stopped working during the search: {cause}. Unplug it, plug it back in and press Read again."


def bluetooth_unreachable(cause: str) -> str:
    """The Bluetooth connection failed while the app was looking for the radio (``cause``: a sanitised first line)."""
    return (f"Couldn't reach the radio over Bluetooth ({cause}). On the radio open Menu > Wireless CPS and set it to ON, "
            "keep it within a metre or two, and press Read again.")


def wrong_radio(found_model: str, name: str, model: str) -> str:
    return (f"The radio plugged in is a {display_model(found_model)}, not {name} ({display_model(model)}). "
            f"Plug in {name} and try again.")


def not_responding_as(name: str, model: str) -> str:
    return f"The radio plugged in doesn't respond as {name} ({display_model(model)}). Plug in {name} and try again."


def not_responding_bluetooth(name: str, model: str, cause: str = "") -> str:
    """not_responding_as over Bluetooth; ``cause`` is the connection's own failure when there was one."""
    radio = f"{name} ({display_model(model)})"
    what = f"Couldn't reach {radio} over Bluetooth ({cause})." if cause else f"{radio} isn't answering over Bluetooth."
    return f"{what} {BLUETOOTH_CHECK} and try again."


def read_banner(time: str, unchanged_since: str | None = None) -> str:
    if unchanged_since:
        return f"Read {time} · unchanged since {unchanged_since}"
    return f"Read and backed up {time}"


def read_kept_edits(time: str) -> str:
    return f"Read and backed up {time}. Your unwritten edits are still here; Discard edits shows the radio's own channels."


def read_kept_edits_unchanged(time: str, since: str) -> str:
    return f"Read {time} · unchanged since {since}. Your unwritten edits are still here."


def restored(time: str, name: str) -> str:
    return f"Loaded the backup from {time}. Press Write to {name} to put it on the radio."


def wrong_radio_for_file(model: str, name: str, radio_model: str) -> str:
    model, radio_model = display_model(model), display_model(radio_model)
    return f"This read is a {model}, but {name} is a {radio_model}. Pick a {model} or add it as a new radio."


def edited_not_written() -> str:
    return "Edited, not written."


def loaded_not_written() -> str:
    return "Loaded, not written."


def edits_discarded() -> str:
    return "Edits discarded."


def not_a_backup() -> str:
    return "That file was opened from disk; it isn't a backup of a radio."


def backup_missing() -> str:
    return "That backup is no longer there."


def last_backup_kept(name: str) -> str:
    return f"{name} has only this backup. Read the radio again or save another backup before deleting it."


def edits_would_be_replaced(name: str) -> str:
    return f"{name} has unwritten edits. Open the file anyway to replace them, or write the radio first."


def deleted_radio() -> str:
    return "Deleted radio"


def write_ok(name: str) -> str:
    return f"Verified: {name} now matches what you sent."


def write_mismatch(numbers: list[int], backup_time: str) -> str:
    k = len(numbers)
    listed = ", ".join(str(n) for n in numbers)
    what = "1 channel reads" if k == 1 else f"{k} channels read"
    return f"{what} back differently: {listed}. The previous contents are in Backups ({backup_time})."


def written_not_verified(name: str, backup_time: str) -> str:
    return (f"Written to {name}, but the check read failed, so the radio was not verified. "
            f"Unplug it, plug it back in and press Read to check. The previous contents are in Backups ({backup_time}).")


def write_interrupted(name: str, backup_time: str) -> str:
    return (f"Writing to {name} was interrupted; the radio may be half-written. "
            f"Plug it in again and press Write to {name}. The previous contents are in Backups ({backup_time}).")


def write_interrupted_because(name: str, backup_time: str, cause: str) -> str:
    """write_interrupted with the short reason the write stopped (one line, no traceback) after its first sentence."""
    return (f"Writing to {name} was interrupted; the radio may be half-written. Reason: {cause.rstrip('.')}. "
            f"Plug it in again and press Write to {name}. The previous contents are in Backups ({backup_time}).")


def written_not_verified_bluetooth(name: str, backup_time: str) -> str:
    return (f"Written to {name}, but the check read failed, so the radio was not verified. "
            f"{BLUETOOTH_CHECK} and press Read to check. The previous contents are in Backups ({backup_time}).")


def write_interrupted_bluetooth(name: str, backup_time: str, cause: str) -> str:
    """write_interrupted_because over Bluetooth: the same facts, with what to do when there is no cable to plug in."""
    return (f"Writing to {name} was interrupted; the radio may be half-written. Reason: {cause.rstrip('.')}. "
            f"{BLUETOOTH_CHECK} and press Write to {name}. The previous contents are in Backups ({backup_time}).")


def upload_refused(text: str, backup_time: str) -> str:
    return (f"The radio refused the upload: {text.rstrip('.')}. Check that the chosen model matches the radio, "
            f"then try again. Your backup from {backup_time} is kept.")


def move_replaces(dest: int) -> str:
    return f"Channel {dest} is replaced."


def move_left_out(n: int, total: int) -> str:
    return f"Channel {n} has nowhere to go (this radio has {total} channels) and is left out."


def nothing_to_move() -> str:
    return "Nothing to move."


def step_settling() -> str:
    return "Giving the radio a moment"


def step_waiting_for_restart() -> str:
    return "Waiting for the radio to restart"


def copied_in(n: int, target: str) -> str:
    what = "1 channel" if n == 1 else f"{n} channels"
    return f"{what} copied in. Press Write to {target} when the target radio is plugged in."


def radio_unreadable() -> str:
    return "This radio's files can't be read. Delete it, or restore one of its backups."


def package_unreadable() -> str:
    return "This file isn't a radio the app can read. Ask the sender to share it again from the app."


def received(name: str) -> str:
    return f"Received {name}. It's in your radios now."


def loaded_from(name: str) -> str:
    return f"Loaded from {name}, not written."


def project_not_supported() -> str:
    return "Project files are opened radio by radio now: open the .bin backups inside instead."


def usb_refused() -> str:
    return "USB access was refused. Unplug the cable, plug it back in and press Read again."


def tone_invalid() -> str:
    return "Tone must be like 67.0 or D023N."


def freq_invalid(field: str) -> str:
    return f"{field} must be a number like 446.00625."


def freq_out_of_band(mhz: str, lo: int, hi: int) -> str:
    return f"{mhz} MHz is outside this radio's range {lo}–{hi} MHz."


def fmt_time(iso: str) -> str:
    try:
        d = datetime.fromisoformat(iso)
    except (TypeError, ValueError):
        return iso
    return f"{d.day} {d:%b %H:%M}"


def fmt_date(iso: str) -> str:
    try:
        d = datetime.fromisoformat(iso)
    except (TypeError, ValueError):
        return iso
    return f"{d.day} {d:%b}"


def plan_invalid(problem: str) -> str:
    return f"This plan can't be used: {problem}."


def plan_beyond_capacity(channels: int) -> str:
    return f"the radio only has {channels} channels"


def plan_out_of_band(mhz: str) -> str:
    return f"{mhz} MHz is outside the radio's bands"


def plan_digital_unsupported() -> str:
    return "a digital channel this radio does not support"


def plan_unknown() -> str:
    return "That plan is not in the app any more."


def plan_not_newer(name: str, revision: int, updated: str) -> str:
    when = f" ({fmt_date(updated)})" if updated else ""
    return f"The app already has version {revision} of {name}{when}, which is the same or newer."


def plan_same_version_kept(name: str, revision: int, updated: str) -> str:
    when = f" ({fmt_date(updated)})" if updated else ""
    return (f"The app already has a version {revision} of {name}{when}. "
            "To take this file instead, delete that one in Channel plans first.")


def plan_builtin_kept() -> str:
    return "Built-in plans can't be deleted."


def plan_kind(builtin: bool) -> str:
    return "Built-in" if builtin else "Added by you"


def plan_lands(n: int, first, last) -> str:
    if n == 0:
        return "No channel of this plan fits this radio."
    if n == 1:
        return f"1 channel lands on channel {first}."
    return f"{n} channels land on channels {first} to {last}."


def plan_replaces(n: int) -> str:
    return "It replaces 1 channel already on this radio." if n == 1 else f"It replaces {n} channels already on this radio."


def plan_clears(n: int, last: int) -> str:
    what = "1 channel" if n == 1 else f"{n} channels"
    return f"It also clears {what} after channel {last}."


def plan_loaded(name: str) -> str:
    return f"Loaded {name}: write it to the radio when ready."


def plan_already_there(name: str) -> str:
    return f"{name} is already on this radio: nothing was changed."


def plan_already_loaded(name: str) -> str:
    return f"{name} is already loaded here: write it to the radio when ready."


def plan_channel_refused(model: str) -> str:
    return f"This plan has a channel a {model} can't store, so nothing was changed."


def plan_name_required() -> str:
    return "Give the plan a name."


def plan_nothing_lands(radio: str) -> str:
    return f"No channel of this plan fits {radio}, so nothing was changed."


def plan_saved(name: str, revision: int) -> str:
    return f"Saved {name} (version {revision}) to your plans."


def plan_version_fewer(old_revision: int, old_count: int, new_count: int) -> str:
    return f"Version {old_revision} had {old_count} channels, this one has {new_count}."


def plan_version_names_lost(n: int) -> str:
    return "1 channel has no name in this version." if n == 1 else f"{n} channels have no name in this version."


def plan_empty(radio: str) -> str:
    return f"{radio} has no channels to make a plan from."


def plan_imported(name: str, revision: int) -> str:
    return f"Added {name} (version {revision}) to your plans."


def plan_replaced(name: str, revision: int) -> str:
    return f"{name} is now version {revision}."


def plan_replace_question(name: str, old: int, new: int, old_updated: str = "", new_updated: str = "") -> str:
    if old != new:
        return f"Replace {name} version {old} with version {new}?"

    def when(iso: str) -> str:
        return f" ({fmt_date(iso)})" if iso else ""
    return f"Replace {name} version {old}{when(old_updated)} with version {new}{when(new_updated)}?"


def plan_deleted(name: str) -> str:
    return f"Deleted {name}."


def plan_deleted_builtin_back(name: str) -> str:
    return f"Deleted your version of {name}. The built-in one is back."


def plan_offer(name: str) -> str:
    return f"Load {name} onto this radio?"


def plan_offer_new_version(name: str, revision: int) -> str:
    return f"{name} has a new version ({revision}). Load it onto this radio?"
