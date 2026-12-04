package com.walkieprogrammer.radio

import com.walkieprogrammer.py.WalkieError
import com.walkieprogrammer.ui.Texts

/** Button labels of the error sheet. Plain constants; no label has an ellipsis. */
object ErrorButtons {
    const val TRY_AGAIN = "Try again"
    const val CHOOSE_MODEL = "Choose the model"
    const val OK = "OK"
}

/** The Kotlin-side code for a refused USB permission (the sentence is `messages.usb_refused()`). */
const val USB_REFUSED = "usb_refused"
const val USB_REFUSED_TEXT = "USB access was refused. Unplug the cable, plug it back in and press Read again."

/** The error raised when Android's USB permission prompt was answered "no" (or timed out). */
fun usbRefused(): WalkieError = WalkieError("UserError", USB_REFUSED_TEXT, code = USB_REFUSED)

/** The Kotlin-side codes of the check before a job over Bluetooth ([bluetoothPreflight]); the sheet offers Try again. */
const val BLUETOOTH_OFF = "bluetooth_off"
const val BLUETOOTH_REFUSED = "bluetooth_refused"

/**
 * The check before a job on a Bluetooth port, made before Python runs: null when the job may start, else the error to
 * show. [permitted]: the permission a connection needs is held; [enabled]: the phone's Bluetooth is on; [sdk]: the
 * phone's `Build.VERSION.SDK_INT` (the permission is called Nearby devices from Android 12, Location before).
 */
fun bluetoothPreflight(permitted: Boolean, enabled: Boolean, sdk: Int): WalkieError? = when {
    !permitted -> WalkieError("UserError", Texts.btJobNoPermission(sdk), code = BLUETOOTH_REFUSED)
    !enabled -> WalkieError("UserError", Texts.BT_OFF_JOB, code = BLUETOOTH_OFF)
    else -> null
}

/** The code of a Lab failure shown with its own text (`presentError(showRaw = true)`); the sheet offers OK. */
const val RAW = "raw"

/** A code for failures that are not a Python UserError (a bug); the sheet shows a plain sentence and OK. */
const val INTERNAL = "internal"
const val INTERNAL_TEXT = "Something went wrong inside the app. Try again; if it keeps happening, send the app's logs from Files > Serial logs."

/**
 * What the error sheet shows: [message] is the Python sentence exactly as received (never the `[code]` prefix).
 * [retry] repeats the action that failed ("Try again"); [onModelChosen] is what "Choose the model" leads to once a
 * model is picked (read with it, or re-open the file with it).
 */
data class UserFacingError(
    val code: String,
    val message: String,
    val retry: (() -> Unit)?,
    val onModelChosen: ((String) -> Unit)? = null,
) {
    /** The sheet's buttons, in order (the first is the primary one). */
    val buttons: List<String>
        get() = when (code) {
            WalkieError.NOT_ANSWERING, WalkieError.STOPPED_ANSWERING, WalkieError.NOT_RESPONDING ->
                listOfNotNull(ErrorButtons.TRY_AGAIN.takeIf { retry != null }, ErrorButtons.CHOOSE_MODEL)
            WalkieError.FILE_MODEL_UNKNOWN -> listOf(ErrorButtons.CHOOSE_MODEL)
            // the radio refused a CHIRP upload: most likely the wrong model, so choosing it comes first
            WalkieError.UPLOAD_REFUSED -> listOfNotNull(ErrorButtons.CHOOSE_MODEL, ErrorButtons.TRY_AGAIN.takeIf { retry != null })
            // the cable failed during the search: unplugging and trying again is the fix; the sheet adds Close
            // (the same for Bluetooth switched off or its permission missing: put it right, then try again)
            WalkieError.CABLE_ERROR, USB_REFUSED, BLUETOOTH_OFF, BLUETOOTH_REFUSED ->
                if (retry != null) listOf(ErrorButtons.TRY_AGAIN) else listOf(ErrorButtons.OK)
            else -> listOf(ErrorButtons.OK)   // wrong_radio, wrong_radio_for_file and everything else
        }

    /** The sheet's title: the first sentence of the message; [body] is the rest. */
    val title: String get() = splitSentence(message).first
    val body: String get() = splitSentence(message).second
}

/** The outcome of an error: a sheet ([error]) and/or a status-line text. */
data class Presentation(val error: UserFacingError?, val status: String)

/**
 * Map a failure to what the user sees. `cancelled` only sets the status line. [showRaw] (the Lab, a power-user tool)
 * shows the text of a failure that is not a UserError, such as a RadioError or LinkError from a probe or a replay,
 * instead of the generic sentence; everywhere else it stays false.
 */
fun presentError(e: WalkieError, retry: (() -> Unit)?, onModelChosen: ((String) -> Unit)? = null, showRaw: Boolean = false): Presentation {
    if (e.isCancelled) return Presentation(null, if (e.code == WalkieError.CANCELLED) e.text else "Cancelled.")
    // Only a UserError (coded or not) or a known code carries a sentence meant for the user; anything else escaping
    // Python (KeyError, ValueError, ...) is a bug whose text would show internals. The caller logs it.
    if (e.kind != "UserError" && e.code !in KNOWN_CODES) {
        if (!showRaw || e.text.isBlank()) return presentUnexpected(retry)
        val raw = UserFacingError(e.code.ifEmpty { RAW }, e.text, retry, onModelChosen)
        return Presentation(raw, raw.title)
    }
    val error = UserFacingError(e.code, e.text, retry, onModelChosen)
    return Presentation(error, error.title)
}

/** The radio_api codes plus the Kotlin-side ones. */
private val KNOWN_CODES: Set<String> = (WalkieError.CODES + USB_REFUSED + BLUETOOTH_OFF + BLUETOOTH_REFUSED).toSet()

/** True when [presentError] hid the text of [e] behind the generic sentence (so the caller should log it). */
fun isUnexpected(e: WalkieError): Boolean = !e.isCancelled && e.kind != "UserError" && e.code !in KNOWN_CODES

/** The sheet for an exception that is not a [WalkieError]: no class names or stack traces reach the user. */
fun presentUnexpected(retry: (() -> Unit)?): Presentation =
    Presentation(UserFacingError(INTERNAL, INTERNAL_TEXT, retry), INTERNAL_TEXT.substringBefore(". ") + ".")

private fun splitSentence(text: String): Pair<String, String> {
    val i = Regex("""[.!?](\s+)""").find(text)?.range?.first ?: return text.trim() to ""
    return text.substring(0, i + 1).trim() to text.substring(i + 1).trim()
}
