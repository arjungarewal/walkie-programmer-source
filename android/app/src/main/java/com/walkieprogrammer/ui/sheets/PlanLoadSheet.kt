package com.walkieprogrammer.ui.sheets

import androidx.compose.foundation.background
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.ExperimentalLayoutApi
import androidx.compose.foundation.layout.FlowRow
import androidx.compose.foundation.layout.Spacer
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.height
import androidx.compose.foundation.layout.heightIn
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.rememberScrollState
import androidx.compose.foundation.shape.RoundedCornerShape
import androidx.compose.foundation.verticalScroll
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.Text
import androidx.compose.runtime.Composable
import androidx.compose.runtime.LaunchedEffect
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.remember
import androidx.compose.runtime.rememberCoroutineScope
import androidx.compose.runtime.setValue
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.unit.dp
import com.walkieprogrammer.model.PlanFit
import com.walkieprogrammer.model.PlanSummary
import com.walkieprogrammer.radio.RadioService
import com.walkieprogrammer.radio.UiState
import com.walkieprogrammer.ui.Labels
import com.walkieprogrammer.ui.Texts
import com.walkieprogrammer.ui.dialogs.CheckRow
import com.walkieprogrammer.ui.theme.Palette
import com.walkieprogrammer.ui.widgets.NeonButton
import com.walkieprogrammer.ui.widgets.QuietButton
import com.walkieprogrammer.ui.widgets.Sheet
import com.walkieprogrammer.ui.widgets.SheetTitle
import kotlinx.coroutines.delay
import kotlinx.coroutines.launch

/**
 * Open the Load a plan sheet. [radioId] null: the sheet first asks which radio; [planId] null: which plan.
 * [slots] empty loads the whole plan from channel 1; otherwise only those plan slots, packed from a start channel.
 */
data class PlanLoadRequest(val radioId: String?, val planId: String?, val slots: List<Int> = emptyList())

private const val PREVIEW_DEBOUNCE_MS = 300L

/**
 * "Load <plan> onto <radio>": the core's summary, what it replaces or clears, its notes, the plan slots that are not
 * carried and every channel that changes, then Apply. The preview follows the switch and the start field (300 ms
 * after the last change) and is the confirm: Apply is offered only while the preview on screen was computed from the
 * inputs the sheet holds now, and applies exactly those. Afterwards the service opens the radio's page with the
 * core's banner ("Loaded ..." or "... is already on this radio").
 */
@OptIn(ExperimentalLayoutApi::class)
@Composable
fun PlanLoadSheet(state: UiState, request: PlanLoadRequest, onClose: () -> Unit) {
    val scope = rememberCoroutineScope()
    // keyed on the request: a sheet opened for another plan, radio or slot set starts afresh
    var planId by remember(request) { mutableStateOf(request.planId) }
    var radioId by remember(request) { mutableStateOf(request.radioId) }
    var plans by remember(request) { mutableStateOf<List<PlanSummary>?>(null) }
    var clearRest by remember(request) { mutableStateOf(false) }
    // chosen slots: null until the radio's first free channel is known; a whole plan always starts at 1
    var start by remember(request) { mutableStateOf(if (showStart(request)) null else "1") }
    // the preview on screen and the inputs it was computed from
    var preview by remember(request) { mutableStateOf<PlanFit?>(null) }
    var shownFor by remember(request) { mutableStateOf<PlanLoadInputs?>(null) }
    var message by remember(request) { mutableStateOf<String?>(null) }
    var working by remember(request) { mutableStateOf(false) }

    val radio = state.radios.firstOrNull { it.id == radioId }
    val current = currentInputs(request, radioId, planId, start, clearRest)

    fun fail(e: Exception) = sheetFailure(e, { message = it }, onClose)

    // the plan list (also once a job that refused it has ended)
    LaunchedEffect(request, state.busy) {
        if (request.planId != null || plans != null || state.busy) return@LaunchedEffect
        try { plans = RadioService.plans(); message = null } catch (e: Exception) { fail(e) }
    }

    // chosen slots start at the radio's first free channel (or 1 when it is full)
    LaunchedEffect(request, radioId, state.busy) {
        val r = radioId ?: return@LaunchedEffect
        if (!showStart(request) || start != null || state.busy) return@LaunchedEffect
        try {
            start = defaultStart(RadioService.firstFree(r), RadioService.pageOf(r).channel_count).toString()
        } catch (e: Exception) { fail(e) }
    }

    // not while a job runs (the sheet's own Apply included); it is recomputed once the job has ended
    LaunchedEffect(request, current, state.busy) {
        if (state.busy) return@LaunchedEffect
        delay(PREVIEW_DEBOUNCE_MS)
        val c = current
        if (c == null) {
            if (radioId != null && planId != null && start != null) { preview = null; shownFor = null; message = Texts.COPY_BAD_START }
            return@LaunchedEffect
        }
        try {
            val fit = RadioService.planLoadPreview(c.radioId, c.planId, c.start, c.clearRest, c.slots)
            preview = fit; shownFor = c; message = null
        } catch (e: Exception) { preview = null; shownFor = null; fail(e) }
    }

    /** Apply the preview on screen, with exactly its inputs; a fresh check that says something else is shown instead. */
    fun apply() {
        val seen = preview ?: return
        val c = shownFor ?: return
        if (!canApply(seen, c, current, state.busy, working)) return
        working = true
        scope.launch {
            try {
                val fresh = RadioService.planLoadPreview(c.radioId, c.planId, c.start, c.clearRest, c.slots)
                if (!sameOutcome(seen, fresh)) { preview = fresh; message = Texts.PLAN_CHANGED; return@launch }
                // applied or already there: either way the service opens the radio with the core's banner
                RadioService.planLoadApply(c.radioId, c.planId, c.start, c.clearRest, c.slots)
                onClose()
            } catch (e: Exception) {
                fail(e)
            } finally {
                working = false
            }
        }
    }

    Sheet(onDismiss = onClose) {
        val fit = preview
        SheetTitle(if (fit != null && radio != null) Texts.planOnto(fit.plan_name, radio.name) else Texts.PLAN_LOAD_TITLE)
        Spacer(Modifier.height(10.dp))
        // the body takes the room the title and the buttons leave, and scrolls: the buttons always stay on screen
        Column(Modifier.weight(1f, fill = false).verticalScroll(rememberScrollState())) {
            val list = plans
            when {
                planId == null -> {
                    Body(Texts.PLAN_PICK)
                    when {
                        list == null -> if (message == null) Dim(Texts.PLAN_WORKING)
                        list.isEmpty() -> Dim(Texts.PLAN_NONE)
                        else -> list.forEach { p ->
                            PickOption(p.name, listOf(planPickLine(p), p.description), on = false, enabled = true, banner = "") { planId = p.id }
                        }
                    }
                }
                radioId == null -> {
                    Body(Texts.PLAN_PICK_RADIO)
                    if (state.radios.isEmpty()) Dim(Texts.NO_RADIOS)
                    state.radios.forEach { r ->
                        PickOption(r.name, listOf(modelDisplayName(r.model)), on = false, enabled = hasImage(r), banner = r.banner) { radioId = r.id }
                    }
                }
                fit != null -> Preview(fit)
                message == null -> Dim(Texts.PLAN_WORKING)
            }
            if (radioId != null && planId != null) {
                if (showClearRest(request)) CheckRow(Labels.CLEAR_REST, clearRest) { clearRest = it }
                if (showStart(request)) {
                    FlowRow(horizontalArrangement = Arrangement.spacedBy(8.dp), itemVerticalAlignment = Alignment.CenterVertically) {
                        Body(Texts.PLAN_START)
                        StartField(start.orEmpty()) { start = it.filter(Char::isDigit).take(4) }
                    }
                }
            }
            message?.let { Text(it, style = MaterialTheme.typography.bodyMedium, color = Palette.warn, modifier = Modifier.padding(top = 6.dp)) }
        }
        Spacer(Modifier.height(14.dp))
        FlowRow(horizontalArrangement = Arrangement.spacedBy(8.dp, Alignment.End), verticalArrangement = Arrangement.spacedBy(4.dp),
            modifier = Modifier.fillMaxWidth()) {
            QuietButton(Labels.CANCEL, onClick = onClose)
            if (radioId != null && planId != null) NeonButton(Labels.APPLY, enabled = canApply(fit, shownFor, current, state.busy, working)) { apply() }
        }
    }
}

/** What the load does, top to bottom: summary, replaces and clears (warning colour), notes, not carried, changed channels. */
@Composable
private fun Preview(fit: PlanFit) {
    Body(fit.summary)
    if (fit.count > 0) Text(Texts.PLAN_NOT_WRITTEN_YET, style = MaterialTheme.typography.bodyMedium, color = Palette.dim, modifier = Modifier.padding(bottom = 2.dp))
    if (fit.replaces_text.isNotBlank()) Text(fit.replaces_text, style = MaterialTheme.typography.bodyMedium, color = Palette.warn, modifier = Modifier.padding(top = 4.dp))
    if (fit.cleared_text.isNotBlank()) Text(fit.cleared_text, style = MaterialTheme.typography.bodyMedium, color = Palette.warn, modifier = Modifier.padding(top = 4.dp))
    fit.notes.forEach { Text(it, style = MaterialTheme.typography.bodyMedium, color = Palette.dim, modifier = Modifier.padding(top = 4.dp)) }
    val dropped = droppedLines(fit)
    if (dropped.isNotEmpty()) {
        Text(Texts.PLAN_NOT_CARRIED, style = MaterialTheme.typography.bodyMedium, color = Palette.text, modifier = Modifier.padding(top = 8.dp))
        dropped.forEach { Text(it, style = MaterialTheme.typography.bodyMedium, color = Palette.dim, modifier = Modifier.padding(start = 8.dp, top = 2.dp)) }
    }
    val lines = landLines(fit)
    if (lines.isNotEmpty()) {
        Spacer(Modifier.height(8.dp))
        // capped in height and scrolled on its own, so a long plan does not push the buttons away; each line may wrap
        Column(
            Modifier.fillMaxWidth().heightIn(max = 240.dp).background(Palette.field, RoundedCornerShape(8.dp))
                .verticalScroll(rememberScrollState()).padding(horizontal = 10.dp, vertical = 6.dp),
        ) {
            lines.forEach { Text(it, style = MaterialTheme.typography.bodySmall, color = Palette.text, modifier = Modifier.padding(vertical = 2.dp)) }
        }
    }
    Spacer(Modifier.height(6.dp))
}

@Composable
private fun Dim(text: String) = Text(text, style = MaterialTheme.typography.bodyMedium, color = Palette.dim, modifier = Modifier.padding(vertical = 4.dp))

@Composable
private fun Body(text: String) = Text(text, style = MaterialTheme.typography.bodyLarge, color = Palette.text, modifier = Modifier.padding(bottom = 4.dp))
