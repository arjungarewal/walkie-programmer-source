"""Every label and sentence the Windows screens write themselves.

The words mirror the Android app's Labels.kt (and through it core/messages.py), so both apps say the same thing;
"PC" stands where Android says "phone". No label ends with an ellipsis. Sentences that come from the Python core
are shown as received and are not repeated here.
"""
from __future__ import annotations

CHIRP_PREFIX = "CHIRP: "


def model_name(model: str) -> str:
    """How a model is shown: without the "CHIRP: " prefix (the full name is what is read with)."""
    return model[len(CHIRP_PREFIX):] if model.startswith(CHIRP_PREFIX) else model


def channels(n: int) -> str:
    return "1 channel" if n == 1 else f"{n} channels"


def backups(n: int) -> str:
    return "1 backup" if n == 1 else f"{n} backups"


APP_TITLE = "WALKIE PROGRAMMER"


def version(number: str) -> str:
    return f"version {number}"


WINDOW_TITLE = "Walkie Programmer"

# buttons
READ_FROM_RADIO = "Read from radio"
CHOOSE_MODEL = "Choose the model"
TRY_AGAIN = "Try again"
OK = "OK"
CANCEL = "Cancel"
CLOSE = "Close"
OPEN = "Open"
NEW_RADIO = "New radio"
READ_WITH_MODEL = "Read with this model"
COPY_BETWEEN = "Copy channels between radios"
OPEN_FILE = "Open a backup or file"
PLANS = "Channel plans"
FILES = "Find saved radios and backups"
LAB = "Lab"
CHIRP_LIBRARY = "CHIRP library"

# home
CANT_FIND_RADIO = "Can't find your radio? Choose the model"
MY_RADIOS = "MY RADIOS"
QUICK_ACTIONS = "QUICK ACTIONS"
ADVANCED_TITLE = "ADVANCED"
NO_RADIOS = "No radios yet. Turn one on, plug in the cable and press Read."
NO_CABLE = "No cable: plug the programming cable into a USB port"
NO_RADIO_OPEN = "Choose a radio on the left, or read one."
ADVANCED_LAB = "For radios the app cannot read yet"
ADVANCED_CHIRP = "The driver collection the app uses for most radios; update or roll it back here"
MADE_BY_SHORT = "Made by"
CREDITS = (("MudddMafia", "https://www.instagram.com/mudddmafia"),
           ("Arjun Garewal", "https://www.instagram.com/arjungarewal"))


def cable_found(label: str) -> str:
    return f"Cable: {label}"


def cables_found(n: int) -> str:
    return f"{n} cables found:"


STATE_WORDS = {"edited": "edited, not written", "loaded": "loaded, not written", "no-backup": "no backup yet",
               "unreadable": "can't be read"}


def state_word(state: str) -> str:
    return STATE_WORDS.get(state, "")


def last_read(text: str) -> str:
    return f"last read {text}"


def model_line(model: str, n: int) -> str:
    return f"{model_name(model)} · {channels(n)}"


# Bluetooth: the link under the cable line and the Radios nearby dialog
USE_BLUETOOTH = "Use Bluetooth instead"
USE_CABLE = "Use the cable"
BT_SHOW_ALL = "Show all devices"
BT_USE = "Use this radio"
BT_TITLE = "Radios nearby"
BT_HINT = "On the radio: Menu > Wireless CPS > ON. Keep it close."
BT_SCANNING = "Looking for radios"
BT_NONE = "No radio found yet."
BT_NO_NAME = "(no name)"
BT_COLUMNS = (("name", "Radio", 230), ("address", "Address", 90), ("signal", "Signal", 90))
NO_RADIOS_BLUETOOTH = "No radios yet. Turn one on, keep it close and press Read."
KEEP_ON_BLUETOOTH = "Keep the radio on and close to the PC."


def bluetooth_port(label: str) -> str:
    return f"Bluetooth: {label} (click to change)"


def signal(bars: int) -> str:
    return f"{bars} of 4"


def no_radios(bluetooth: bool) -> str:
    return NO_RADIOS_BLUETOOTH if bluetooth else NO_RADIOS


def keep_on(bluetooth: bool) -> str:
    return KEEP_ON_BLUETOOTH if bluetooth else KEEP_ON


# reading
READING_TITLE = "Reading the radio"
STEP_IDENTIFY = "Identify the radio"
STEP_READ = "Read channels"            # messages.reading_block() starts with this
STEP_SAVE = "Save a backup"
KEEP_ON = "Keep the radio on and the cable plugged in."
FOUND_PREFIX = "Found a "              # messages.found()
DETECTING_PREFIX = "Looking for the radio"   # messages.detecting()

# which radio
NAME_IS_LABEL = "The name is just a label for you; the app still identifies the radio by its model."
NAME_FIELD = "Name"
REPLACE_EDITS_TITLE = "Replace unwritten edits"


def which_one(model: str) -> str:
    return f"This is a {model_name(model)}. Which one?"


def only_your(model: str) -> str:
    return f"Only your {model_name(model)} radios are listed."


def name_it(model: str) -> str:
    return f"This is a {model_name(model)}. Name it"


def open_as_which(file: str) -> str:
    return f"Open {file} as which radio?"


def open_as_new(file: str) -> str:
    return f"Open {file} as a new radio. Name it"


def replace_edits_confirm(name: str, file: str) -> str:
    return f"Replace the unwritten edits of {name} with {file}? Nothing changes on the radio until you write it."


# model picker
PICKER_TITLE = "Choose the model"
PICKER_SUBTITLE = "Pick your radio's model; the app reads it with that driver this time only."
SEARCH_FIELD = "Search"
GROUP_NATIVE = "Walkie Programmer drivers"
GROUP_LAB = "Lab drivers"
NO_MODEL_MATCHES = "No model matches."
PICKER_CABLE = "Cable or port"
WHICH_MODEL_TITLE = "Which model?"

# radio page
COPY_TO = "Copy channels to"
SELECT = "Select"
BULK_EDIT_ALL = "Bulk edit all"
EDIT_FIRST = "Edit (first)"
DONE = "Done"
RENAME = "Rename"
MORE = "More"
DISCARD_EDITS = "Discard edits"
DELETE_RADIO = "Delete radio"
ALSO_DELETE_BACKUPS = "Also delete its backups"
PAGE_HINT = "Click a channel to edit it. Drag a channel to move it. Use Select to pick several for Bulk edit, Move or Clear."
SELECT_HINT = "Click channels to select them; Shift and Ctrl pick several. Drag one to move them all."
RENAME_TITLE = "Rename radio"
DISCARD_TITLE = "Discard edits"
DELETE_TITLE = "Delete radio"
COLUMNS = (("ch", "Ch", 40), ("name", "Name", 104), ("rx", "RX MHz", 92), ("tx", "TX MHz", 92), ("rx_tone", "RX tone", 70),
           ("tx_tone", "TX tone", 70), ("power", "Power", 62), ("bw", "BW", 44), ("skip", "Skip", 44), ("notes", "Notes", 150))


def write_to(name: str) -> str:
    return f"Write to {name}"


def backups_n(n: int) -> str:
    return f"Backups ({n})"


def bulk_edit_n(n: int) -> str:
    return f"Bulk edit ({n})"


def move_n(n: int) -> str:
    return f"Move ({n})"


def clear_n(n: int) -> str:
    return f"Clear ({n})"


def selected_count(n: int) -> str:
    return "1 channel selected" if n == 1 else f"{n} channels selected"


def discard_text(name: str) -> str:
    return f"Discard the unwritten edits to {name}? Its channels go back to the latest backup."


def delete_text(name: str, keeps_backups: bool) -> str:
    return (f"Delete {name} from this PC? Its unwritten edits are lost."
            + (" Its backups stay under Other backups." if keeps_backups else ""))


def clear_title(n: int) -> str:
    return "Clear channel" if n == 1 else "Clear channels"


# editing dialogs
SAVE = "Save"
APPLY = "Apply"
CLEAR_CHANNEL = "Clear channel"
PREVIEW = "Preview"
MOVE = "Move"
KEEP = "(keep)"
INCLUDE_IN_SCAN = "Include in scan"
SKIP_IN_SCAN = "Skip in scan"
TX_ALLOWED = "Transmit allowed"
RX_ONLY = "Receive only"
TX_INHIBIT = "TX inhibit (receive only)"
FIELD_NAME = "Name"
FIELD_RX = "RX MHz"
FIELD_TX = "TX MHz"
FIELD_RX_TONE = "RX tone"
FIELD_TX_TONE = "TX tone"
FIELD_PREFIX = "Name prefix"
FIELD_DESTINATION = "Destination channel"
POWER = "Power"
BANDWIDTH = "Bandwidth"
SCAN = "Scan"
TX_INHIBIT_SHORT = "TX inhibit"
TX_HINT = "Blank = same as RX."
TONE_HINT = "Like 67.0 or D023N; blank = none."
BULK_TONE_HINT = "Like 67.0 or D023N, or none; blank keeps each channel's tone."
PREFIX_HINT = "Renames as prefix + number; blank keeps the names."
BULK_TITLE = "Bulk edit"
MOVE_TITLE = "Move channels"
MOVE_INFO = "The old slots are emptied. Channels already at the destination are overwritten."
MOVE_NO_CONFLICTS = "No conflicts: nothing will be overwritten."
MOVE_BAD_DESTINATION = "Destination must be a channel number."
MOVE_CONFIRM_TITLE = "Move"
MOVE_NOT_ON_RADIO_YET = "Nothing changes on the radio until you write it."
MOVED = "Channels moved."


def channel_title(n: int) -> str:
    return f"Channel {n}"


def name_hint(max_len: int) -> str:
    return f"Up to {max_len} characters." if max_len > 0 else "This radio has no channel names."


def bands(pairs) -> str:
    return "Bands: " + ", ".join(f"{lo / 1e6:g}–{hi / 1e6:g} MHz" for lo, hi in pairs)


def digital(key) -> str:
    return f"This is a GMSK digital channel (key {key}). Tones do not apply."


def freq_invalid(field: str) -> str:
    return f"{field} must be a number like 446.00625."   # messages.freq_invalid()


def channel_saved(n: int) -> str:
    return f"Channel {n} saved."


def cleared(numbers) -> str:
    return f"Channel {numbers[0]} cleared." if len(numbers) == 1 else f"Cleared {len(numbers)} channels."


def changed(n: int) -> str:
    return "Changed 1 channel." if n == 1 else f"Changed {n} channels."


# write
WRITE_TO_RADIO = "Write to radio"
RESTORE_PREVIOUS = "Restore previous backup"
WRITE_STEPS = ("Step 1 of 3: backing up", "Step 2 of 3: writing", "Step 3 of 3: verifying")
WRITE_BLOCK_PREFIX = "Write channels"   # messages.writing_block() starts with this
WRITE_RESULT_TITLE = "Write finished"
EXPERIMENTAL_TITLE = "Before you write"


def write_confirm(name: str, n: int) -> str:
    return (f"Plug in {name} and keep it on. The app will: 1 back it up, 2 write {channels(n)}, "
            "3 read it back to verify. Don't unplug during this.")


def write_confirm_bluetooth(name: str, n: int, device: str) -> str:
    """The same over Bluetooth, naming the device the write goes to."""
    return (f"Keep {name} on and close to the PC. The app will: 1 back it up, 2 write {channels(n)}, "
            f"3 read it back to verify. Over Bluetooth: {device}.")


def writing_title(name: str) -> str:
    return f"Writing to {name}"


def block(cur: int, total: int) -> str:
    return f"block {cur} of {total}"


# copy
COPY = "Copy"
COPY_TITLE = "Copy channels"
COPY_STARTING = "starting at channel"
COPY_CHOOSE = "choose a radio"
COPY_NEED_TWO = "Copying needs two radios. Read the other radio first."
COPY_NO_TARGET = "There is no other radio to copy to. Read the other radio first."
COPY_BAD_START = "The start must be a channel number."
COPY_NOTHING = "Nothing to copy."
COPY_CONFIRM_TITLE = "Overwrite channels"
READ_IT_FIRST = "Read it first"


def no_image_yet(name: str) -> str:
    return f"{name} has no channels yet. Read it first."


# backups
RESTORE = "Restore"
SHARE = "Share"
DELETE = "Delete"
BACKUPS_HINT = "Restore makes a backup the radio's channels again; nothing is written until you press Write."
NO_BACKUPS = "No backups yet."
DELETE_BACKUP_TITLE = "Delete backup"
RESTORE_TITLE = "Restore backup"
KIND_WORDS = {"read": "read", "before-write": "before write", "received": "received"}


def backups_title(name: str) -> str:
    return f"Backups of {name}"


def kind_word(kind: str) -> str:
    return KIND_WORDS.get(kind, kind)


def backup_line(time: str, kind: str) -> str:
    return f"{time} · {kind_word(kind)}"


def backup_meta(n: int, same_as: str) -> str:
    return " · ".join(p for p in (channels(n), f"same as {same_as}" if same_as else "") if p)


def restore_confirm(time: str, name: str) -> str:
    return (f"Restore the backup from {time}? Your unwritten edits to {name} are replaced. "
            "Nothing changes on the radio until you write it.")


def only_copy(name: str) -> str:
    return f"The only saved copy of {name}"


def delete_newest_text(name: str) -> str:
    return (f"This backup is what {name}'s channels are loaded from. Delete it anyway? "
            "The next older backup becomes the channels.")


def delete_backup_text(time: str, kind: str) -> str:
    return f"Delete the backup from {time} ({kind_word(kind)})? It can't be brought back."


def shared_to(path: str) -> str:
    return f"Saved {path}. Send that file to the other device."


# plans
LOAD_PLAN = "Load a plan"
LOAD = "Load"
NOT_NOW = "Not now"
CLEAR_REST = "Also clear the channels after it"
IMPORT_PLAN = "Import a plan"
LOAD_ONTO = "Load onto a radio"
COPY_SELECTED = "Copy selected to a radio"
SAVE_AS_PLAN = "Save as a plan"
NEW_PLAN = "A new plan"
NEW_VERSION_OF = "A new version of"
PLAN_LOAD_TITLE = "Load a plan"
PLAN_PICK = "Which plan?"
PLAN_PICK_RADIO = "Onto which radio?"
PLAN_NOT_CARRIED = "Not carried:"
PLAN_START = "starting at channel"
PLAN_NONE = "No plans yet."
PLAN_NOT_WRITTEN_YET = "Nothing changes on the radio until you write it."
PLAN_CHANGED = "The plan or the radio changed. Check the preview again."
PLANS_INTRO = "A plan is a set of channels you can load onto any radio."
PLANS_MAKE_HINT = "To make a plan, open a radio and choose Save as a plan from its More menu."
PLAN_REPLACE_TITLE = "Replace this plan?"
DELETE_PLAN_TITLE = "Delete plan"
FIELD_PLAN_NAME = "Plan name"
FIELD_PLAN_DESCRIPTION = "What it is for"
PLAN_NO_RADIO = "Read a radio first: a plan loads onto one of your radios."


def plan_version(n: int) -> str:
    return f"Version {n}"


def plan_onto(plan: str, radio: str) -> str:
    return f"Load {plan} onto {radio}"


def delete_plan_text(name: str) -> str:
    return f"Delete {name} from this PC?"


def plan_by(author: str) -> str:
    return f"From {author}"


def new_version_note(name: str) -> str:
    return f"This becomes {name} on this PC."


def plan_meta(kind: str, n: int, revision: int, updated: str) -> str:
    return " · ".join(p for p in (kind, channels(n), plan_version(revision), updated) if p)


def plan_dropped_line(slot: int, name: str, reason: str) -> str:
    return f"Slot {slot} ({name}): {reason}" if name else f"Slot {slot}: {reason}"


def plan_land_line(land: dict) -> str:
    """One changed channel of the preview: number, name, RX, TX tone, and what it replaces."""
    def tone(t: str) -> str:
        return t or "-"
    row = land["row"]
    now = "  ".join(p for p in (str(land["number"]), row["name"], row["rx"], tone(row["tx_tone"])) if p)
    was = land.get("was")
    return now + (f"  (was {was['rx']} {tone(was['tx_tone'])})" if was and not was.get("empty") else "")


# files
SAVE_PROJECT = "Save project"
SAVE_BIN = "Save .bin"
SAVE_IMG = "Save CHIRP .img"
EXPORT_CSV = "Export CSV"
IMPORT_CSV = "Import CSV"
SHARE_RADIO = "Share radio"
IMPORT = "Import"
ADD_TO_RADIO = "Add to a radio"
SEARCH_AGAIN = "Search again"
ADD_FOLDER = "Add a folder"
SERIAL_LOGS = "Serial logs"
OPEN_FOLDER = "Open the folder"
OPEN_HINT = "A backup (.bin), a CHIRP image (.img), a shared radio (.walkie) or a channel plan (.walkieplan)."
FIND_SAVED = "Find saved radios"
FIND_HINT = "Lists the radios saved in Downloads, Desktop and Documents: shared .walkie files and .bin backups."
SEARCHING = "Searching"
NO_SAVED = "No saved radios in these folders."
ALREADY_IN_RADIOS = "Already in your radios"
OTHER_BACKUPS = "Other backups"
OTHER_HINT = ("Backups that belong to no radio: reads you did not file, backups of deleted radios "
              "and backups from earlier versions.")
NO_OTHER = "No other backups."
UNASSIGNED_READ = "Unassigned read"
ADD_TO_TITLE = "Add to which radio?"
LOGS_HINT = "Every message between the PC and the radio, one file per read or write."
CSV_TITLE = "Import CSV"
CSV_NOTHING = "The file has no channels this radio can use."
NOT_A_RADIO_FILE = ("This file is neither a shared radio nor a channel plan the app can read. "
                    "Ask the sender to share it again from the app.")
INTERNAL_TEXT = ("Something went wrong inside the app. Try again; if it keeps happening, "
                 "send the app's logs from the logs folder.")
BUSY_TEXT = "The app is busy with the radio. Wait for it to finish."


def saved(file: str) -> str:
    return f"Saved {file}."


def exported(n: int, file: str) -> str:
    return f"Exported {channels(n)} to {file}."


def saved_line(name: str, model: str) -> str:
    return f"{name} · {model_name(model)}"


def other_title(kind: str, name: str) -> str:
    if kind == "unassigned":
        return UNASSIGNED_READ
    if kind == "orphan":
        return f"{name} (deleted radio)"
    return name or UNASSIGNED_READ


def no_radio_of_model(model: str) -> str:
    return f"None of your radios is a {model_name(model)}. Read it first."


def delete_other_text(time: str) -> str:
    return f"Delete the backup from {time}? It can't be brought back."


def csv_preview(n: int, first, name: str) -> str:
    return f"Adds {channels(n)} to {name}, starting at channel {first}. Nothing changes on the radio until you write it."


def csv_imported(n: int, name: str) -> str:
    return f"Imported {channels(n)} into {name}."
