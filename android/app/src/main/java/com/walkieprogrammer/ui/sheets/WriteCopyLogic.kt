package com.walkieprogrammer.ui.sheets

import com.walkieprogrammer.model.BackupEntry
import com.walkieprogrammer.model.CopyResult
import com.walkieprogrammer.model.RadioSummary
import com.walkieprogrammer.radio.ProgressState
import com.walkieprogrammer.ui.Texts

/** Pure logic behind the Write and Copy sheets (no Compose), tested on the JVM. */

/**
 * What the Write sheet shows while a write runs: the active step (0 = identifying the radio, before step 1; then
 * 1..3), each step's line (the core's own "Step k of 3: ..." text once seen) and the block count of the active step.
 */
data class WriteView(val step: Int = 0, val lines: List<String> = Texts.WRITE_STEPS, val block: String = "", val fraction: Float = 0f)

private val STEP_RE = Regex("""^Step (\d) of 3""")

/**
 * Fold one progress report into the view. "Step k of 3: ..." (messages.step) moves to step k; a "Write channels ·
 * block" report means step 2 at least (the step report itself may have been conflated away); any report with a
 * block count updates the active step's count. Steps never go back.
 */
fun nextWriteView(prev: WriteView, p: ProgressState?): WriteView {
    p ?: return prev
    val msg = p.msg.trim()
    val k = STEP_RE.find(msg)?.groupValues?.get(1)?.toIntOrNull()
    if (k != null && k in 1..3) {
        if (k < prev.step) return prev
        val lines = prev.lines.toMutableList().also { it[k - 1] = msg }
        return prev.copy(step = k, lines = lines, block = if (k == prev.step) prev.block else "", fraction = if (k == prev.step) prev.fraction else 0f)
    }
    if (p.total <= 0) return prev   // "Looking for the radio", identity checks: no step change
    val step = when {
        msg.startsWith(Texts.WRITE_BLOCK_PREFIX) -> maxOf(prev.step, 2)
        else -> maxOf(prev.step, 1)
    }
    return prev.copy(step = step, block = Texts.block(p.cur, p.total), fraction = (p.cur.toFloat() / p.total).coerceIn(0f, 1f))
}

/** Cancel is offered before and during step 1 only; once writing starts the radio is finished and verified. */
fun writeCancelVisible(v: WriteView): Boolean = v.step <= 1

/** The line shown for step [k] (1..3): its text, plus " · block i of n" while it is the active step. */
fun writeStepLine(v: WriteView, k: Int): String = v.lines[k - 1] + if (k == v.step && v.block.isNotEmpty()) " · ${v.block}" else ""

/** The newest before-write backup (the undo after a mismatch), or null. Backups are listed newest first. */
fun previousBackup(backups: List<BackupEntry>): BackupEntry? = backups.firstOrNull { it.kind == "before-write" }

/** The copy sentence's [n]: the selection when there is one, else every used channel of the source. */
fun copyCount(selection: List<Int>, sourceUsed: Int): Int = if (selection.isNotEmpty()) selection.size else sourceUsed

/** A radio that has channels to copy from or into (the core's copy_targets rule). */
fun hasImage(r: RadioSummary): Boolean = r.state != "no-backup" && r.state != "unreadable"

/** The radio offered first as the source on the Home quick action: the first one with channels. */
fun defaultSource(radios: List<RadioSummary>): String? = radios.firstOrNull(::hasImage)?.id

/** Where the copy starts by default: the target's first free channel, or 1 when it is full. */
fun defaultStart(firstFree: Int, channelCount: Int): Int = if (firstFree in 1..channelCount) firstFree else 1

/** The preview's lines: what lands where, then the overwrite warning (null when nothing is overwritten). */
fun copySummary(res: CopyResult, target: String): String =
    if (res.count == 0) Texts.COPY_NOTHING else Texts.copyLands(res.count, res.first, res.last, target)

fun copyWarning(res: CopyResult): String? = res.overwrites.takeIf { it.isNotEmpty() }?.let(Texts::copyOverwrites)
