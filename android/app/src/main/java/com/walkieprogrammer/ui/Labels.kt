package com.walkieprogrammer.ui

import com.walkieprogrammer.model.PlanLand
import com.walkieprogrammer.radio.ErrorButtons
import com.walkieprogrammer.ui.radio.andText
import com.walkieprogrammer.ui.radio.rangeText
import com.walkieprogrammer.ui.sheets.modelDisplayName

/**
 * Every button label of the radio-first screens, in one place. Plain constants: none ends with an ellipsis and each
 * fits its button at 360 dp (longer wording belongs in the sheet body). Wording mirrors walkie_programmer/core/messages.py.
 */
object Labels {
    const val READ_FROM_RADIO = "Read from radio"
    const val CHOOSE_MODEL = ErrorButtons.CHOOSE_MODEL
    const val TRY_AGAIN = ErrorButtons.TRY_AGAIN
    const val OK = ErrorButtons.OK
    const val COPY_BETWEEN = "Copy channels between radios"
    const val OPEN_FILE = "Open a backup or file"
    const val NEW_RADIO = "New radio"
    const val CANCEL = "Cancel"
    const val OPEN = "Open"
    const val CLOSE = "Close"
    const val CLOSE_RADIO = "Close radio"
    const val LAB = "Lab"
    const val CHIRP_LIBRARY = "CHIRP library"
    const val READ_WITH_MODEL = "Read with this model"

    // radio page (spec 5.4)
    const val COPY_TO = "Copy channels to"
    fun writeTo(name: String) = "Write to $name"
    fun backupsN(n: Int) = "Backups ($n)"
    const val SELECT = "Select"
    const val BULK_EDIT_ALL = "Bulk edit all"
    const val EDIT_FIRST = "Edit (first)"
    fun bulkEditN(n: Int) = "Bulk edit ($n)"
    fun moveN(n: Int) = "Move ($n)"
    fun clearN(n: Int) = "Clear ($n)"
    const val DONE = "Done"
    const val RENAME = "Rename"
    const val DISCARD_EDITS = "Discard edits"
    const val DELETE_RADIO = "Delete radio"
    const val ALSO_DELETE_BACKUPS = "Also delete its backups"
    const val PENCIL = "✎"
    const val MORE = "⋮"
    const val BACK = "‹"
    const val BACK_DESCRIPTION = "Back"     // what a screen reader says for BACK

    // editing dialogs
    const val SAVE = "Save"
    const val APPLY = "Apply"
    const val CLEAR_CHANNEL = "Clear channel"
    const val CLEAR = "Clear"
    const val PREVIEW = "Preview"
    const val MOVE = "Move"
    const val KEEP = "(keep)"
    const val INCLUDE_IN_SCAN = "Include in scan"
    const val SKIP_IN_SCAN = "Skip in scan"
    const val TX_ALLOWED = "Transmit allowed"
    const val RX_ONLY = "Receive only"
    const val TX_INHIBIT = "TX inhibit (receive only)"
    const val FM = "FM"
    const val NFM = "NFM"

    // write sheet, copy sheet, backups (spec 5.5-5.7)
    const val WRITE_TO_RADIO = "Write to radio"
    const val RESTORE_PREVIOUS = "Restore previous backup"
    const val COPY = "Copy"
    const val READ_IT_FIRST = "Read it first"
    const val RESTORE = "Restore"
    const val REPLACE = "Replace"
    const val SHARE = "Share"
    const val DELETE = "Delete"
    const val PICK = "▾"

    // channel plans: the Load a plan sheet, the page action and the offer after a read
    const val LOAD_PLAN = "Load a plan"
    const val LOAD = "Load"
    const val NOT_NOW = "Not now"
    const val CLEAR_REST = "Also clear the channels after it"

    // channel plans: the Plans screen, a plan's page and Save as a plan
    const val PLANS = "Channel plans"
    const val IMPORT_PLAN = "Import a plan"
    const val LOAD_ONTO = "Load onto a radio"
    const val COPY_SELECTED = "Copy selected to a radio"
    const val SAVE_AS_PLAN = "Save as a plan"
    const val NEW_PLAN = "A new plan"
    const val NEW_VERSION_OF = "A new version of"

    // files screen (spec 5.8, 5.13)
    const val SAVE_PROJECT = "Save project"
    const val SAVE_BIN = "Save .bin"
    const val SAVE_IMG = "Save CHIRP .img"
    const val EXPORT_CSV = "Export CSV"
    const val CHOOSE_FOLDER = "Choose a folder"
    const val CHANGE_FOLDER = "Change folder"
    const val SEARCH_AGAIN = "Search again"
    const val IMPORT = "Import"
    const val ADD_TO_RADIO = "Add to a radio"
    const val SHARE_RADIO = "Share radio"
    const val SERIAL_LOGS = "Serial logs"
    const val TRACES = "Traces"
    const val LAB_DRIVERS = "Lab drivers"
    const val REFRESH = "Refresh"

    // Advanced (spec 5.9): Lab and CHIRP library, contents unchanged apart from these constants
    const val LAB_PROBE = "Probe"
    const val LAB_LISTEN = "Listen"
    const val LAB_TRACES = "Traces"
    const val LAB_REPLAY = "Replay"
    const val LAB_FIND = "Find fields"
    const val LAB_BUILD = "Build driver"
    fun labRunProbe(port: String) = "Run probe on $port"
    fun labRunListen(port: String) = "Listen on $port"
    const val LAB_IMPORT_TRACE = "Import trace"
    const val LAB_ASSEMBLE = "Assemble image from trace"
    const val LAB_REPLAY_READ = "Replay read to a backup"
    const val LAB_REPLAY_WRITE = "Restore with an image"
    const val LAB_BROWSE = "Browse"
    const val LAB_FIND_RUN = "Find"
    const val LAB_DIFF = "Diff A vs B"
    const val LAB_USE_TRACE = "Use selected trace"
    const val LAB_PREVIEW = "Preview decode of image A"
    const val LAB_SAVE_DRIVER = "Save driver"
    const val CHIRP_CHECK = "Check for updates"
    const val CHIRP_INSTALL = "Install update"
    const val CHIRP_ROLL_BACK = "Roll back"
    const val CLEAR_LOG = "Clear log"

    // Bluetooth: Home's link under the cable line and the Radios nearby sheet
    const val USE_BLUETOOTH = "Use Bluetooth instead"
    const val USE_CABLE = "Use the cable"
    const val BT_SHOW_ALL = "Show all devices"
    const val BT_TURN_ON = "Turn on"

    // bottom bar
    const val NAV_RADIOS = "Radios"
    const val NAV_FILES = "Files"
    const val NAV_ADVANCED = "Advanced"
}

/** Sentences and short texts authored in Kotlin (everything else on screen comes from Python as received). */
object Texts {
    const val APP_TITLE = "WALKIE PROGRAMMER"

    // Home
    const val CANT_FIND_RADIO = "Can't find your radio? Choose the model"
    const val MY_RADIOS = "MY RADIOS"
    const val QUICK_ACTIONS = "QUICK ACTIONS"
    const val NO_RADIOS = "No radios yet. Turn one on, plug in the cable and press Read."
    const val NO_RADIOS_BLUETOOTH = "No radios yet. Turn one on, keep it close and press Read."
    /** Home's line under an empty list; [bluetooth]: the port in use is a Bluetooth radio. */
    fun noRadios(bluetooth: Boolean) = if (bluetooth) NO_RADIOS_BLUETOOTH else NO_RADIOS
    const val NO_CABLE = "No cable: plug the programming cable into the USB-C port"
    const val NO_USB_HOST = "This phone has no USB host mode"
    const val CABLE_ASK = "Cable found; tap Read to allow access"
    fun cableFound(label: String) = "Cable: found ($label)"

    // Bluetooth (the Radios nearby sheet; the port's label is "<name> (<last five characters of the address>)")
    fun bluetoothPort(label: String) = "Bluetooth: $label (tap to change)"
    fun addressTail(address: String) = address.takeLast(5)
    fun bluetoothLabel(name: String, address: String) = "${name.ifBlank { "radio" }} (${addressTail(address)})"
    const val BT_TITLE = "Radios nearby"
    const val BT_HINT = "On the radio: Menu > Wireless CPS > ON. Keep it close."
    const val BT_SCANNING = "Looking for radios"
    const val BT_NONE = "No radio found yet."
    const val BT_OFF = "Bluetooth is off on this phone."
    /** The permission Android asks for before a scan or a connection: Nearby devices on Android 12+ ([sdk] 31+), Location before. */
    fun btPermissionName(sdk: Int) = if (sdk >= 31) "Nearby devices" else "Location"
    /** The way in once Android has stopped asking (after two refusals). */
    const val BT_ALLOW_IN_SETTINGS = "Allow it in Settings > Apps > Walkie Programmer > Permissions."
    /** In the Radios nearby sheet when the permission is not held; [sdk] is the phone's `Build.VERSION.SDK_INT`. */
    fun btNoPermission(sdk: Int) = "The app needs the ${btPermissionName(sdk)} permission to find radios. $BT_ALLOW_IN_SETTINGS"
    // before a job over Bluetooth (the pre-flight, radio/ErrorPresentation.kt): the error sheet's sentences
    const val BT_OFF_JOB = "Bluetooth is off on this phone. Turn it on and try again."
    fun btJobNoPermission(sdk: Int) = "The app needs the ${btPermissionName(sdk)} permission to reach the radio. $BT_ALLOW_IN_SETTINGS"
    const val BT_UNAVAILABLE = "This phone has no Bluetooth LE."
    const val BT_NO_NAME = "(no name)"
    /** Under the hint on Android 11 and older, where a scan finds nothing with Location off. */
    const val BT_LOCATION = "On this Android version, Location must also be on to find radios."
    fun signalDescription(bars: Int) = "Signal $bars of 4"
    const val LAB_NO_BLUETOOTH = "The Lab works over the cable only. Choose the cable on Home to use it."

    // radio state words (radio_api state codes: clean, edited, loaded, no-backup, unreadable). The only Kotlin copy
    // of these words: they mirror messages.edited_not_written() / messages.loaded_not_written(), lower case and
    // without the full stop, because they follow a radio's name on Home.
    const val STATE_EDITED = "edited, not written"      // messages.edited_not_written()
    const val STATE_LOADED = "loaded, not written"      // messages.loaded_not_written()
    const val STATE_NO_BACKUP = "no backup yet"          // messages.hint_no_backup()
    const val STATE_UNREADABLE = "can't be read"
    fun stateWord(state: String): String = when (state) {
        "edited" -> STATE_EDITED
        "loaded" -> STATE_LOADED
        "no-backup" -> STATE_NO_BACKUP
        "unreadable" -> STATE_UNREADABLE
        else -> ""
    }

    fun channels(n: Int) = if (n == 1) "1 channel" else "$n channels"
    fun backups(n: Int) = if (n == 1) "1 backup" else "$n backups"

    // Reading sheet
    const val READING_TITLE = "Reading the radio"
    const val STEP_IDENTIFY = "Identify the radio"
    const val STEP_READ = "Read channels"                 // messages.reading_block() starts with this
    const val STEP_SAVE = "Save a backup"
    const val KEEP_ON = "Keep the radio on and the cable plugged in."
    const val KEEP_ON_BLUETOOTH = "Keep the radio on and close to the phone."
    /** Under the bar of the Reading and Writing sheets; [bluetooth]: the port in use is a Bluetooth radio. */
    fun keepOn(bluetooth: Boolean) = if (bluetooth) KEEP_ON_BLUETOOTH else KEEP_ON
    const val FOUND_PREFIX = "Found a "                   // messages.found()
    /** The status after a read: the model without "CHIRP: " (messages.found()). */
    fun found(model: String) = FOUND_PREFIX + modelDisplayName(model) + "."
    /** Debug build only: what the demo port now answers like. */
    fun demoPort(label: String) = "Demo port: $label"
    const val DETECTING_PREFIX = "Looking for the radio"  // messages.detecting()

    // Which-radio sheet
    fun whichOne(model: String) = "This is a ${modelDisplayName(model)}. Which one?"
    fun onlyYour(model: String) = "Only your ${modelDisplayName(model)} radios are listed."
    fun nameIt(model: String) = "This is a ${modelDisplayName(model)}. Name it"
    fun openAsWhich(file: String) = "Open $file as which radio?"
    fun openAsNew(file: String) = "Open $file as a new radio. Name it"
    const val NAME_IS_LABEL = "The name is just a label for you; the app still identifies the radio by its model."
    const val NAME_FIELD = "Name"
    fun lastRead(text: String) = "last read $text"
    const val REPLACE_EDITS_TITLE = "Replace unwritten edits"
    fun replaceEditsConfirm(name: String, file: String) =
        "Replace the unwritten edits of $name with $file? Nothing changes on the radio until you write it."

    // Model picker
    const val PICKER_TITLE = "Choose the model"
    const val PICKER_SUBTITLE = "Pick your radio's model; the app reads it with that driver this time only."
    const val SEARCH_FIELD = "Search"
    const val GROUP_NATIVE = "Walkie Programmer drivers"
    const val GROUP_LAB = "Lab drivers"
    const val NO_MODEL_MATCHES = "No model matches."
    const val LOADING_MODELS = "Loading the model list"

    // Radio page
    fun modelLine(model: String, channels: Int) = "${modelDisplayName(model)} · ${channels(channels)}"
    const val PAGE_HINT = "Tap a channel to edit it. Use Select to pick several for Bulk edit, Move or Clear."
    const val SELECT_HINT = "Tap channels to select them."
    const val DRAG_HINT = "Hold a channel to drag it"
    fun selectedCount(n: Int) = if (n == 1) "1 channel selected" else "$n channels selected"
    const val RENAME_TITLE = "Rename radio"
    const val DISCARD_TITLE = "Discard edits"
    fun discardText(name: String) = "Discard the unwritten edits to $name? Its channels go back to the latest backup."
    const val DELETE_TITLE = "Delete radio"
    /** [keepsBackups]: the "Also delete its backups" box is unticked, so they stay reachable under Files. */
    fun deleteText(name: String, keepsBackups: Boolean = false) =
        "Delete $name from this phone? Its unwritten edits are lost." + if (keepsBackups) " Its backups stay under Files > Other backups." else ""
    fun clearTitle(n: Int) = if (n == 1) "Clear channel" else "Clear channels"
    fun clearText(numbers: List<Int>) =
        if (numbers.size == 1) "Clear channel ${numbers.single()}? It becomes empty. Nothing changes on the radio until you write it."
        else "Clear ${numbers.size} channels (${rangeText(numbers)})? They become empty. Nothing changes on the radio until you write it."

    // grid columns
    const val COL_CH = "Ch"
    const val COL_NAME = "Name"
    const val COL_RX = "RX MHz"
    const val COL_TX = "TX MHz"
    const val COL_RX_TONE = "RX tone"
    const val COL_TX_TONE = "TX tone"
    const val COL_POWER = "Power"
    const val COL_BW = "BW"
    const val COL_SKIP = "Skip"
    const val COL_NOTES = "Notes"

    // channel editor, bulk edit, move
    fun channelTitle(n: Int) = "Channel $n"
    const val FIELD_NAME = "Name"
    const val FIELD_RX = "RX MHz"
    const val FIELD_TX = "TX MHz"
    const val FIELD_RX_TONE = "RX tone"
    const val FIELD_TX_TONE = "TX tone"
    const val FIELD_PREFIX = "Name prefix"
    const val FIELD_DESTINATION = "Destination channel"
    const val POWER = "Power"
    const val BANDWIDTH = "Bandwidth"
    const val SCAN = "Scan"
    const val TX_INHIBIT = "TX inhibit"
    fun nameHint(max: Int) = if (max > 0) "Up to $max characters." else "This radio has no channel names."
    const val TX_HINT = "Blank = same as RX."
    const val TONE_HINT = "Like 67.0 or D023N; blank = none."
    const val BULK_TONE_HINT = "Like 67.0 or D023N, or none; blank keeps each channel's tone."
    const val PREFIX_HINT = "Renames as prefix + number; blank keeps the names."
    fun bands(text: String) = "Bands: $text"
    fun digital(key: String?) = "This is a GMSK digital channel (key $key). Tones do not apply."
    fun freqInvalid(field: String) = "$field must be a number like 446.00625."   // messages.freq_invalid()
    const val SAVING = "Saving"
    fun channelSaved(n: Int) = "Channel $n saved."
    fun cleared(numbers: List<Int>) = if (numbers.size == 1) "Channel ${numbers.single()} cleared." else "Cleared ${numbers.size} channels."
    fun changed(n: Int) = if (n == 1) "Changed 1 channel." else "Changed $n channels."
    const val BULK_TITLE = "Bulk edit"
    fun bulkApplies(n: Int, range: String) = "Applies to ${channels(n)} ($range). Fields left at (keep) are not changed."
    const val MOVE_TITLE = "Move channels"
    fun moveIntro(numbers: List<Int>) = "Move ${channels(numbers.size)} (${rangeText(numbers)}) so that channel ${numbers.min()} becomes:"
    const val MOVE_INFO = "The old slots are emptied. Channels already at the destination are overwritten."
    const val MOVE_NO_CONFLICTS = "No conflicts: nothing will be overwritten."
    const val MOVE_BAD_DESTINATION = "Destination must be a channel number."
    const val MOVE_CONFIRM_TITLE = "Move"
    fun moveQuestion(numbers: List<Int>, destinations: List<Int>) =
        if (numbers.size == 1) "Move channel ${numbers.single()} to ${destinations.single()}?"
        else "Move channels ${rangeText(numbers)} to ${rangeText(destinations)}?"
    fun moveReplaced(numbers: List<Int>) =
        if (numbers.size == 1) "Channel ${numbers.single()} is replaced." else "Channels ${andText(numbers)} are replaced."
    const val MOVE_NOT_ON_RADIO_YET = "Nothing changes on the radio until you write it."
    const val MOVED = "Channels moved."

    // Write sheet (spec 5.5); the step texts mirror messages.step() with STEP_BACKING_UP / STEP_WRITING / STEP_VERIFYING
    fun writeConfirm(name: String, n: Int) =
        "Plug in $name and keep it on. The app will: 1 back it up, 2 write ${channels(n)}, 3 read it back to verify. Don't unplug during this."
    /** The same over Bluetooth, naming the device the write goes to ([device] is the port's label). */
    fun writeConfirmBluetooth(name: String, n: Int, device: String) =
        "Keep $name on and close to the phone. The app will: 1 back it up, 2 write ${channels(n)}, 3 read it back to verify. Over Bluetooth: $device."
    fun writingTitle(name: String) = "Writing to $name"
    const val STEP_PREFIX = "Step "
    val WRITE_STEPS = listOf("Step 1 of 3: backing up", "Step 2 of 3: writing", "Step 3 of 3: verifying")
    const val WRITE_BLOCK_PREFIX = "Write channels"     // messages.writing_block() starts with this
    fun block(cur: Int, total: Int) = "block $cur of $total"
    const val WRITE_RESULT_TITLE = "Write finished"

    // Copy sheet (spec 5.6): "Copy [n] channels from <source> to [target] starting at channel [k]"
    const val COPY_TITLE = "Copy channels"
    const val COPY_WORD = "Copy"
    const val COPY_FROM = "from"
    const val COPY_TO_WORD = "to"
    const val COPY_STARTING = "starting at channel"
    const val COPY_CHOOSE = "choose a radio"
    const val COPY_NEED_TWO = "Copying needs two radios. Read the other radio first."
    const val COPY_NO_TARGET = "There is no other radio to copy to. Read the other radio first."
    const val COPY_BAD_START = "The start must be a channel number."
    const val COPY_NOTHING = "Nothing to copy."
    fun copyLands(count: Int, first: Int?, last: Int?, target: String) = when {
        count == 1 -> "1 channel goes to channel $first of $target."
        else -> "${channels(count)} go to channels $first–$last of $target."
    }
    fun copyOverwrites(numbers: List<Int>) =
        if (numbers.size == 1) "Overwrites channel ${numbers.single()}." else "Overwrites channels ${rangeText(numbers)}."
    const val COPY_CONFIRM_TITLE = "Overwrite channels"
    fun copyConfirm(numbers: List<Int>, target: String) =
        (if (numbers.size == 1) "Copying overwrites channel ${numbers.single()} of $target." else "Copying overwrites channels ${rangeText(numbers)} of $target.") +
            " Nothing changes on the radio until you write it. Copy anyway?"

    // Load a plan sheet
    const val PLAN_LOAD_TITLE = "Load a plan"
    const val PLAN_PICK = "Which plan?"
    const val PLAN_PICK_RADIO = "Onto which radio?"
    const val PLAN_NOT_CARRIED = "Not carried:"
    const val PLAN_START = "starting at channel"
    const val PLAN_WORKING = "Working it out"
    const val PLAN_NONE = "No plans yet."
    /** Under the Load sheet's summary: Apply changes the phone's copy only. */
    const val PLAN_NOT_WRITTEN_YET = "Nothing changes on the radio until you write it."
    /** The fresh check before Apply found a different outcome than the preview on screen (now replaced by it). */
    const val PLAN_CHANGED = "The plan or the radio changed. Check the preview again."
    fun planVersion(n: Int) = "Version $n"
    fun planOnto(plan: String, radio: String) = "Load $plan onto $radio"

    // Plans screen, plan page, Save as a plan
    const val PLANS_SECTION = "Channel plans"
    const val PLANS_INTRO = "A plan is a set of channels you can load onto any radio."
    const val PLANS_MAKE_HINT = "To make a plan, open a radio and choose Save as a plan from its menu."
    const val PLAN_REPLACE_TITLE = "Replace this plan?"
    const val DELETE_PLAN_TITLE = "Delete plan"
    fun deletePlanText(name: String) = "Delete $name from this phone?"
    /** Who made the plan, under its meta line on the plan's page. */
    fun planBy(author: String) = "From $author"
    const val FIELD_PLAN_NAME = "Plan name"
    const val FIELD_PLAN_DESCRIPTION = "What it is for"
    /** Under the plan picked for "A new version of": the version replaces that plan on this phone. */
    fun newVersionNote(name: String) = "This becomes $name on this phone."
    /** "<kind> · N channels · Version N · <date>"; the date part is left out when blank. */
    fun planMeta(kind: String, channels: Int, revision: Int, updated: String) =
        listOf(kind, channels(channels), planVersion(revision), updated).filter { it.isNotBlank() }.joinToString(" · ")
    /** "Slot 17 (Vertel-1): the radio only has 16 channels"; no bracket when the slot has no name. */
    fun planDroppedLine(slot: Int, name: String, reason: String) = if (name.isBlank()) "Slot $slot: $reason" else "Slot $slot ($name): $reason"
    /**
     * One changed channel of the preview: "<number>  <name>  <rx>  <tx tone or ->", the name left out when it has
     * none, and "  (was <rx> <tx tone or ->)" when it replaces a used channel.
     */
    fun planLandLine(l: PlanLand): String {
        fun tone(t: String) = t.ifBlank { "-" }
        val now = listOf(l.number.toString(), l.row.name, l.row.rx, tone(l.row.tx_tone)).filter { it.isNotBlank() }.joinToString("  ")
        val was = l.was?.takeIf { !it.empty }?.let { "  (was ${it.rx} ${tone(it.tx_tone)})" }.orEmpty()
        return now + was
    }

    // Backups screen (spec 5.7)
    fun backupsTitle(name: String) = "Backups of $name"
    const val BACKUPS_HINT = "Restore makes a backup the radio's channels again; nothing is written until you press Write."
    const val NO_BACKUPS = "No backups yet."
    fun kindWord(kind: String) = when (kind) {
        "read" -> "read"
        "before-write" -> "before write"
        "received" -> "received"
        else -> kind
    }
    fun backupLine(time: String, kind: String) = "$time · ${kindWord(kind)}"
    fun backupMeta(channels: Int, sameAs: String) = listOfNotNull(channels(channels), sameAs.takeIf { it.isNotBlank() }?.let { "same as $it" }).joinToString(" · ")
    const val DELETE_BACKUP_TITLE = "Delete backup"
    const val RESTORE_TITLE = "Restore backup"
    fun restoreConfirm(time: String, name: String) =
        "Restore the backup from $time? Your unwritten edits to $name are replaced. Nothing changes on the radio until you write it."
    fun onlyCopy(name: String) = "The only saved copy of $name"
    fun deleteNewestText(name: String) =
        "This backup is what $name's channels are loaded from. Delete it anyway? The next older backup becomes the channels."
    fun deleteBackupText(time: String, kind: String) = "Delete the backup from $time (${kindWord(kind)})? It can't be brought back."

    // Files screen (spec 5.8) and sharing (spec 5.13)
    const val FILES_OPEN = "Open"
    const val OPEN_HINT = "A backup (.bin), a CHIRP image (.img), a shared radio (.walkie) or channels (.csv)."
    fun saveFrom(name: String) = "Save from $name"
    const val SAVE_FROM_NONE = "Save from a radio"
    const val OPEN_RADIO_FIRST = "Open a radio first"
    fun saveHint(name: String) = "Saves $name's channels as they are now, unwritten edits included."
    fun saved(file: String) = "Saved $file."
    fun exported(n: Int, file: String) = "Exported ${channels(n)} to $file."
    const val FIND_SAVED = "Find saved radios"
    const val FIND_HINT = "Lists the radios saved in a folder and its subfolders: shared .walkie files and .bin backups."
    const val FIND_FIRST = "Choose the folder where they are saved. Android lets apps search a folder inside Download, not Download itself."
    fun folderLine(name: String) = "Folder: $name"
    const val SEARCHING = "Searching"
    const val NO_SAVED = "No saved radios in this folder."
    fun savedLine(name: String, model: String) = "$name · $model"
    const val ALREADY_IN_RADIOS = "Already in your radios"
    const val OTHER_BACKUPS = "Other backups"
    const val OTHER_HINT = "Backups that belong to no radio: reads you did not file, backups of deleted radios and backups from earlier versions."
    const val NO_OTHER = "No other backups."
    const val UNASSIGNED_READ = "Unassigned read"
    fun otherLine(name: String, model: String) = "$name · ${modelDisplayName(model)}"
    /** The title of an Other backups row: kind "unassigned", "flat" (earlier versions) or "orphan" (a deleted radio's). */
    fun otherTitle(kind: String, name: String) = when (kind) {
        "unassigned" -> UNASSIGNED_READ
        "orphan" -> "$name (deleted radio)"
        else -> name.ifBlank { UNASSIGNED_READ }
    }
    fun noRadioOfModel(model: String) = "None of your radios is a ${modelDisplayName(model)}. Read it first."
    const val ADD_TO_TITLE = "Add to which radio?"
    const val DELETE_OTHER_TITLE = "Delete backup"
    fun deleteOtherText(time: String) = "Delete the backup from $time? It can't be brought back."
    const val CSV_INTO = "Import CSV into"
    fun csvFrom(file: String) = "Channels from $file go after the radio's last used channel."
    const val CSV_NO_RADIOS = "Read a radio first: CSV channels go into one of your radios."
    const val CSV_TITLE = "Import CSV"
    fun csvPreview(n: Int, first: Int?, name: String) =
        "Adds ${channels(n)} to $name, starting at channel $first. Nothing changes on the radio until you write it."
    const val CSV_NOTHING = "The file has no channels this radio can use."
    fun csvImported(n: Int, name: String) = "Imported ${channels(n)} into $name."
    const val APP_FILES = "Logs and Lab files"
    const val LOGS_HINT = "Every message between the phone and the radio, one file per read or write."
    const val TRACES_HINT = "Recorded sessions the Lab can replay or build a driver from."
    const val LAB_DRIVERS_HINT = "Drivers made in the Lab; they appear as Lab: <name> in the model list."
    const val NO_FILES = "Nothing here yet."
    fun fileMeta(size: String, time: String) = "$size · $time"
    const val DELETE_FILE_TITLE = "Delete file"
    fun deleteFileText(name: String) = "Delete $name? It can't be brought back."
    /** A received file the app could not copy (the sender's app refused, or a file:// path it may not read). */
    const val RECEIVE_UNREADABLE = "The app couldn't read that file. Save it, then open it from Files."
    /** A received or picked file over the size cap (`IncomingFile.copyCapped`); no radio or plan file is this big. */
    const val TOO_LARGE = "That file is too large for the app to open."
    /** Mirrors `messages.package_unreadable()`: a VIEW/SEND that is neither a `.walkie` (radio) nor a `.walkieplan` (plan). */
    const val NOT_A_RADIO_FILE = "This file is neither a shared radio nor a channel plan the app can read. Ask the sender to share it again from the app."

    // Advanced (spec 5.9)
    const val ADVANCED_TITLE = "ADVANCED"
    const val ADVANCED_LAB = "Lab: for radios the app cannot read yet"
    const val ADVANCED_CHIRP = "CHIRP library: the driver collection the app uses for most radios; update or roll it back here"

    // Who made the app: shown at the bottom of Advanced, each line opening that person's Instagram profile
    const val MADE_BY = "MADE BY"
    /** The quiet line above the status line on every page: "Made by <name> · <name>", each name a link. */
    const val MADE_BY_SHORT = "Made by"
    const val CREDIT_SEPARATOR = "·"
    const val CREDIT_SITE = "Instagram"
    val CREDITS: List<Credit> = listOf(
        Credit("MudddMafia", "mudddmafia", "https://www.instagram.com/mudddmafia"),
        Credit("Arjun Garewal", "arjungarewal", "https://www.instagram.com/arjungarewal"),
    )
    /** "<name>: Instagram @<handle>": the name part is drawn in the accent colour, as the Advanced entries are. */
    fun creditLine(c: Credit): String = "${c.name}: $CREDIT_SITE @${c.handle}"
}

/** One maker of the app: the [name] shown, their [handle] on the site and the [url] a tap opens. */
data class Credit(val name: String, val handle: String, val url: String)
