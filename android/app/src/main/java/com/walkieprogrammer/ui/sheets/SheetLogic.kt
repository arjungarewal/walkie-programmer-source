package com.walkieprogrammer.ui.sheets

import com.walkieprogrammer.model.ModelList
import com.walkieprogrammer.model.ReadStaged
import com.walkieprogrammer.radio.ModelChoice
import com.walkieprogrammer.radio.ProgressState
import com.walkieprogrammer.radio.UserFacingError
import com.walkieprogrammer.ui.Labels
import com.walkieprogrammer.ui.Texts
import com.walkieprogrammer.ui.radio.restoreNeedsConfirm

/** Pure logic behind the sheets (no Compose), so it can be tested on the JVM. */

/**
 * What the Reading sheet shows: the model once found, the active step (0..2), the step-0 and step-2 lines and the bar.
 * [searching]: the search is trying handshakes one family at a time ([identifyLine] names the current one) and the
 * bar is indeterminate.
 */
data class ReadingView(
    val found: String? = null,
    val step: Int = 0,
    val readLine: String = Texts.STEP_READ,
    val fraction: Float = 0f,
    val identifyLine: String = Texts.STEP_IDENTIFY,
    val searching: Boolean = false,
)

/**
 * Fold one progress report into the view. The step comes from the report itself, never from having seen an earlier
 * one (the UI's state flow conflates, so reports can be skipped): "Looking for the radio: <family>" is step 0 and,
 * while the search reports no count (total 0), becomes the step-0 line with an indeterminate bar;
 * "Found a <model>." fills [ReadingView.found] and is step 1; any other report ("Read channels · block i of n", or a
 * CHIRP driver's own text, which is not shown: the line stays "Read channels") is step 1, and the last block is step 2
 * ("Save a backup"). Steps never go back.
 */
fun nextReadingView(prev: ReadingView, p: ProgressState?): ReadingView {
    p ?: return prev
    val msg = p.msg.trim()
    val fraction = if (p.total > 0) (p.cur.toFloat() / p.total).coerceIn(0f, 1f) else prev.fraction
    return when {
        msg.startsWith(Texts.FOUND_PREFIX) ->
            prev.copy(found = msg.removePrefix(Texts.FOUND_PREFIX).removeSuffix("."), step = maxOf(prev.step, 1), fraction = 0f,
                identifyLine = Texts.STEP_IDENTIFY, searching = false)
        msg.startsWith(Texts.DETECTING_PREFIX) ->
            if (prev.step != 0) prev
            else if (p.total == 0) prev.copy(identifyLine = msg, searching = true)
            else prev.copy(fraction = fraction, identifyLine = Texts.STEP_IDENTIFY, searching = false)
        else -> prev.copy(
            identifyLine = Texts.STEP_IDENTIFY,
            searching = false,
            step = maxOf(prev.step, if (p.total > 0 && p.cur >= p.total) 2 else 1),
            readLine = if (msg.startsWith(Texts.STEP_READ)) msg else Texts.STEP_READ,
            fraction = fraction,
        )
    }
}

/** The model to preselect in "Which model?": the preferred one when it is listed, else the first (or "" for none). */
fun initialModel(choice: ModelChoice): String = choice.preferred.takeIf { it in choice.models } ?: choice.models.firstOrNull().orEmpty()

/** How "Which model?" lists a picker name: without the "CHIRP: " prefix (the full name is what is read with). */
fun modelDisplayName(model: String): String = model.removePrefix(CHIRP_PREFIX)

private const val CHIRP_PREFIX = "CHIRP: "

/**
 * The file name (no folders) of a pending read opened from a file, or null for a read from a radio. The core sends
 * `source` = "file:<name>"; a bare name or a path is accepted too.
 */
fun sourceFileName(source: String): String? =
    source.removePrefix("file:").takeIf { it.isNotBlank() }?.substringAfterLast('/')?.substringAfterLast('\\')

/** The Which-radio sheet's title: a read asks "This is a <model>. Which one?" / "Name it"; an opened file names the file. */
fun whichRadioTitle(pending: ReadStaged): String {
    val file = sourceFileName(pending.source)
    val first = pending.candidates.isEmpty()
    return when {
        file != null && first -> Texts.openAsNew(file)
        file != null -> Texts.openAsWhich(file)
        first -> Texts.nameIt(pending.model)
        else -> Texts.whichOne(pending.model)
    }
}

/** One group of the model picker. */
data class ModelGroup(val title: String, val models: List<String>)

/**
 * The picker's groups: "Walkie Programmer drivers" first, then "Lab drivers", then CHIRP vendors alphabetically.
 * A model already listed in an earlier group is not repeated. [query] filters by model or vendor name (case-insensitive);
 * a vendor whose name matches keeps all its models. Empty groups are left out.
 */
fun modelGroups(models: ModelList, query: String): List<ModelGroup> {
    val q = query.trim().lowercase()
    val seen = mutableSetOf<String>()
    fun pick(title: String, list: List<String>, titleMatches: Boolean): ModelGroup? {
        val fresh = list.filter { it != models.auto && seen.add(it) }
        val shown = if (q.isEmpty() || titleMatches) fresh else fresh.filter { it.lowercase().contains(q) }
        return if (shown.isEmpty()) null else ModelGroup(title, shown)
    }
    val out = mutableListOf<ModelGroup>()
    pick(Texts.GROUP_NATIVE, models.native, false)?.let(out::add)
    pick(Texts.GROUP_LAB, models.lab, false)?.let(out::add)
    models.vendors.keys.sortedBy { it.lowercase() }.forEach { vendor ->
        pick(vendor, models.vendors[vendor].orEmpty(), q.isNotEmpty() && vendor.lowercase().contains(q))?.let(out::add)
    }
    return out
}

/**
 * The sheet's buttons for [error], primary first: [UserFacingError.buttons] without "Choose the model" when nothing
 * would use the chosen model, without "Try again" when there is nothing to repeat, and without "OK" (a plain
 * "Close" is always offered last instead).
 */
/**
 * True when opening [pending] (a file, not a read) into the radio [radioId] would replace its unwritten edits
 * (candidate state "edited" or "loaded"), so the sheet asks first. A read never replaces edits; a new radio has none.
 */
fun openReplacesEdits(pending: ReadStaged, radioId: String): Boolean =
    pending.source.isNotEmpty() && restoreNeedsConfirm(pending.candidates.firstOrNull { it.id == radioId }?.state.orEmpty())

fun errorSheetButtons(error: UserFacingError): List<String> =
    error.buttons.filter {
        when (it) {
            Labels.CHOOSE_MODEL -> error.onModelChosen != null
            Labels.TRY_AGAIN -> error.retry != null
            Labels.OK -> false
            else -> true
        }
    } + Labels.CLOSE
