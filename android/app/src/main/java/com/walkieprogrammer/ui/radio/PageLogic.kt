package com.walkieprogrammer.ui.radio

import com.walkieprogrammer.model.RadioPage
import com.walkieprogrammer.model.Row
import com.walkieprogrammer.py.WalkieError
import com.walkieprogrammer.ui.Labels
import com.walkieprogrammer.ui.Texts

/** What the action rows under the banner offer: one entry per button, in order. */
data class PageAction(val id: Id, val label: String, val enabled: Boolean) {
    enum class Id { SELECT, BULK_ALL, EDIT_FIRST, BULK, MOVE, CLEAR, DONE }
}

/**
 * The second action row (spec 5.4): outside Select mode "Select" and "Bulk edit all" (the latter only when there is a
 * channel); in Select mode "Edit (first)", "Bulk edit (n)", "Move (n)", "Clear (n)" (each needs a selection) and "Done".
 * Everything that leads to a change is disabled while a job runs; Select and Done never are.
 */
fun selectActions(selectMode: Boolean, selected: Set<Int>, usedChannels: Int, busy: Boolean): List<PageAction> {
    val n = selected.size
    return if (!selectMode) listOf(
        PageAction(PageAction.Id.SELECT, Labels.SELECT, true),
        PageAction(PageAction.Id.BULK_ALL, Labels.BULK_EDIT_ALL, !busy && usedChannels > 0),
    ) else listOf(
        PageAction(PageAction.Id.EDIT_FIRST, Labels.EDIT_FIRST, n > 0),
        PageAction(PageAction.Id.BULK, Labels.bulkEditN(n), !busy && n > 0),
        PageAction(PageAction.Id.MOVE, Labels.moveN(n), !busy && n > 0),
        PageAction(PageAction.Id.CLEAR, Labels.clearN(n), !busy && n > 0),
        PageAction(PageAction.Id.DONE, Labels.DONE, true),
    )
}

/** Tap in Select mode: add or remove one channel number. */
fun toggled(selected: Set<Int>, number: Int): Set<Int> = if (number in selected) selected - number else selected + number

/** The channels "Bulk edit all" applies to: every used row. */
fun usedNumbers(rows: List<Row>): List<Int> = rows.filter { !it.empty }.map { it.number }

/**
 * "1–16" only for a contiguous set; otherwise the numbers ("1, 3, 5"), at most [RANGE_LIST_MAX] of them, then
 * "and N more". Never an ellipsis.
 */
fun rangeText(numbers: List<Int>): String {
    val s = numbers.distinct().sorted()
    if (s.isEmpty()) return "-"
    if (s.size == 1) return s.single().toString()
    if (s.last() - s.first() + 1 == s.size) return "${s.first()}–${s.last()}"
    val shown = s.take(RANGE_LIST_MAX).joinToString(", ")
    return if (s.size > RANGE_LIST_MAX) "$shown and ${s.size - RANGE_LIST_MAX} more" else shown
}

const val RANGE_LIST_MAX = 6

/** MHz text to Hz; null when it is not a number. */
fun mhzToHz(text: String): Long? = text.trim().toDoubleOrNull()?.takeIf { it.isFinite() }?.let { Math.round(it * 1e6) }

/** Which editor field a core validation message belongs under. */
enum class EditorField { RX, TX, TONE, OTHER }

/**
 * The core's band message starts "channel N: RX ..." or "channel N: TX ..."; tone messages mention "Tone"; anything
 * else goes under the whole form. The message itself is shown exactly as received.
 */
fun fieldFor(message: String): EditorField = when {
    Regex("""^channel \d+: RX """).containsMatchIn(message) -> EditorField.RX
    Regex("""^channel \d+: TX """).containsMatchIn(message) -> EditorField.TX
    message.startsWith("Tone ") || "tone" in message.lowercase() -> EditorField.TONE
    else -> EditorField.OTHER
}

/** How an editing dialog handles a failure from a RadioService suspend call. */
sealed class Failure {
    /** `invalid_channel`: show the message under the field, keep the dialog open. */
    data class Field(val message: String) : Failure()
    /** `busy`: show the message as a status line, keep the dialog open. */
    data class Busy(val message: String) : Failure()
    /** Anything else: close the dialog and let the service show it (error sheet). */
    data object Elsewhere : Failure()
}

const val BUSY_CODE = "busy"

fun classify(e: Throwable): Failure = when {
    e is WalkieError && e.code == WalkieError.INVALID_CHANNEL -> Failure.Field(e.text)
    e is WalkieError && e.code == BUSY_CODE -> Failure.Busy(e.text)
    else -> Failure.Elsewhere
}

/** Restoring replaces unwritten edits (state "edited" or "loaded"), so it asks first; a clean radio restores at once. */
fun restoreNeedsConfirm(pageState: String): Boolean = pageState == "edited" || pageState == "loaded"

/** How Delete treats one backup: the only one cannot go; the newest of a clean radio is what its channels are loaded from. */
enum class BackupDelete { ONLY, NEWEST_OF_CLEAN, NORMAL }

fun backupDelete(page: RadioPage, path: String): BackupDelete = when {
    page.backups.size <= 1 -> BackupDelete.ONLY
    page.state == "clean" && page.backups.first().path == path -> BackupDelete.NEWEST_OF_CLEAN
    else -> BackupDelete.NORMAL
}

/**
 * A Move as the core will do it: the used channels [numbers] so that the first lands on [start], keeping order and
 * gaps; [overwrites] are used channels outside the block that it replaces, [leftOut] the moved channels whose
 * destination is outside 1..channel count (the core leaves them out).
 */
data class MoveRequest(val numbers: List<Int>, val start: Int, val overwrites: List<Int>, val leftOut: List<Int> = emptyList()) {
    val destinations: List<Int> get() = numbers.map { it + start - numbers.first() }

    /** Ask first only when something is replaced or left out; anything else moves at once. */
    val needsConfirm: Boolean get() = overwrites.isNotEmpty() || leftOut.isNotEmpty()
}

/** [numbers] moved so that the first used one lands on [start], on a radio of [channelCount] channels; null when none is used. */
fun movePlan(numbers: List<Int>, start: Int, rows: List<Row>, channelCount: Int): MoveRequest? {
    val used = rows.filter { !it.empty }.map { it.number }.toSet()
    val moving = numbers.filter { it in used }.distinct().sorted()
    if (moving.isEmpty()) return null
    val shift = start - moving.first()
    val block = moving.toSet()
    val overwrites = moving.map { it + shift }.filter { it in 1..channelCount && it in used && it !in block }
    val leftOut = moving.filter { it + shift !in 1..channelCount }
    return MoveRequest(moving, start, overwrites, leftOut)
}

/**
 * The row a drag would drop on: the index into [rowTops] (the visible rows' tops, in the list's own pixels) whose band
 * holds [dragY]. A row runs from its top to the next row's top (cells wrap, so rows differ); the last one is
 * [rowHeight] tall. Null above the first row, below the last, or when nothing is shown.
 */
fun dropTarget(dragY: Float, rowTops: List<Float>, rowHeight: Float): Int? {
    if (rowTops.isEmpty() || dragY < rowTops.first()) return null
    for (i in rowTops.indices) {
        val bottom = if (i + 1 < rowTops.size) rowTops[i + 1] else rowTops[i] + rowHeight
        if (dragY < bottom) return i
    }
    return null
}

/**
 * Channel [dragged] dropped on row [target]. A row of the selection ([selected], empty outside Select mode) moves the
 * whole selection as a block, shifted by the same amount and keeping its order and gaps (the "Move (n)" semantics);
 * any other row moves alone. Empty rows are never moved. Null when there is nothing to do: an empty or unknown row, a
 * drop on itself, or a block that would push a channel past either end of the radio's [channelCount] channels (a drag
 * never deletes a channel). [MoveRequest.overwrites] lists the destinations that hold a used channel outside the block.
 */
fun dragPlan(selected: Set<Int>, dragged: Int, target: Int, rows: List<Row>, channelCount: Int): MoveRequest? {
    val used = rows.filter { !it.empty }.map { it.number }.toSet()
    if (dragged !in used || target == dragged) return null
    val numbers = if (dragged in selected) selected.filter { it in used }.sorted() else listOf(dragged)
    val plan = movePlan(numbers, numbers.first() + target - dragged, rows, channelCount) ?: return null
    return plan.takeIf { it.leftOut.isEmpty() }
}

/** "5 and 7" for two channels, else [rangeText] ("1–3", "1, 3, 5"). */
fun andText(numbers: List<Int>): String {
    val s = numbers.distinct().sorted()
    return if (s.size == 2) "${s[0]} and ${s[1]}" else rangeText(s)
}

/**
 * The Move confirm (the drop and the Move dialog): what moves where, what it replaces, and that the radio is not
 * touched yet. When a channel would be left out, the core's [notes] (plain sentences) say what happens to each one.
 */
fun moveConfirmText(plan: MoveRequest, notes: List<String>): String {
    val what = Texts.moveQuestion(plan.numbers, plan.destinations)
    val middle = when {
        plan.leftOut.isNotEmpty() -> notes.joinToString(" ").ifBlank { null }
        plan.overwrites.isNotEmpty() -> Texts.moveReplaced(plan.overwrites)
        else -> null
    }
    return listOfNotNull(what, middle, Texts.MOVE_NOT_ON_RADIO_YET).joinToString(" ")
}
