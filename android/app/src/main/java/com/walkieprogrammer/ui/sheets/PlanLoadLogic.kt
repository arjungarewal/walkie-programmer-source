package com.walkieprogrammer.ui.sheets

import com.walkieprogrammer.model.PlanFit
import com.walkieprogrammer.model.PlanSummary
import com.walkieprogrammer.ui.Texts

/** Pure logic behind the Load a plan sheet (no Compose), tested on the JVM. */

/** What a preview was computed from; Apply applies exactly the inputs of the preview on screen. */
data class PlanLoadInputs(val radioId: String, val planId: String, val start: Int, val clearRest: Boolean, val slots: List<Int>)

/**
 * The inputs the sheet holds now, or null while the radio, the plan or a valid start (a channel number, 1 or more)
 * is missing. "Also clear" only counts for a whole-plan load.
 */
fun currentInputs(request: PlanLoadRequest, radioId: String?, planId: String?, start: String?, clearRest: Boolean): PlanLoadInputs? {
    val r = radioId ?: return null
    val p = planId ?: return null
    val k = start?.trim()?.toIntOrNull()?.takeIf { it >= 1 } ?: return null
    return PlanLoadInputs(r, p, k, clearRest && showClearRest(request), request.slots)
}

/**
 * Apply is offered only for the preview on screen ([fit], computed from [shownFor]) when it matches the [current]
 * inputs: a change disables it at once until its own preview shows. Something must land, and neither a job nor the
 * sheet's own apply may be running.
 */
fun canApply(fit: PlanFit?, shownFor: PlanLoadInputs?, current: PlanLoadInputs?, busy: Boolean, working: Boolean): Boolean =
    fit != null && shownFor != null && shownFor == current && fit.count > 0 && !busy && !working

/** Two previews tell the user the same thing: what lands where, what it replaces, what is not carried or cleared. */
fun sameOutcome(a: PlanFit, b: PlanFit): Boolean =
    a.count == b.count && a.first == b.first && a.last == b.last && a.replaces == b.replaces && a.dropped == b.dropped &&
        a.cleared == b.cleared && landLines(a) == landLines(b)

/** The preview's channel lines: only the channels the load changes (one already the same is left out). */
fun landLines(fit: PlanFit?): List<String> = fit?.lands.orEmpty().filter { it.changes }.map(Texts::planLandLine)

/** One line per plan slot that does not land on the radio, with the core's reason. */
fun droppedLines(fit: PlanFit?): List<String> = fit?.dropped.orEmpty().map { Texts.planDroppedLine(it.slot, it.name, it.reason) }

/** "Also clear the channels after it" is for a whole-plan load only (chosen slots never clear). */
fun showClearRest(request: PlanLoadRequest): Boolean = request.slots.isEmpty()

/** The start field is for chosen slots only; a whole plan always starts at channel 1. */
fun showStart(request: PlanLoadRequest): Boolean = request.slots.isNotEmpty()

/** A plan's line under its name in the plan list: "Built-in · 17 channels · Version 1". */
fun planPickLine(p: PlanSummary): String =
    listOf(p.kind_text, Texts.channels(p.channels), Texts.planVersion(p.revision)).filter { it.isNotBlank() }.joinToString(" · ")
