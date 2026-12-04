package com.walkieprogrammer.ui.plans

import androidx.activity.compose.BackHandler
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.ExperimentalLayoutApi
import androidx.compose.foundation.layout.FlowRow
import androidx.compose.foundation.layout.Spacer
import androidx.compose.foundation.layout.fillMaxSize
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.height
import androidx.compose.foundation.layout.padding
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.Text
import androidx.compose.runtime.Composable
import androidx.compose.runtime.LaunchedEffect
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.remember
import androidx.compose.runtime.rememberCoroutineScope
import androidx.compose.runtime.saveable.rememberSaveable
import androidx.compose.runtime.setValue
import androidx.compose.ui.Modifier
import androidx.compose.ui.platform.LocalContext
import androidx.compose.ui.unit.dp
import com.walkieprogrammer.files.SafFiles
import com.walkieprogrammer.model.PlanPage
import com.walkieprogrammer.model.PlanSummary
import com.walkieprogrammer.py.WalkieError
import com.walkieprogrammer.radio.RadioService
import com.walkieprogrammer.radio.UiState
import com.walkieprogrammer.ui.Labels
import com.walkieprogrammer.ui.Texts
import com.walkieprogrammer.ui.dialogs.ConfirmDialog
import com.walkieprogrammer.ui.radio.ChannelGrid
import com.walkieprogrammer.ui.radio.toggled
import com.walkieprogrammer.ui.sheets.PlanLoadRequest
import com.walkieprogrammer.ui.theme.Palette
import com.walkieprogrammer.ui.widgets.BackTitle
import com.walkieprogrammer.ui.widgets.NeonButton
import com.walkieprogrammer.ui.widgets.QuietButton
import kotlinx.coroutines.launch

/**
 * One plan: its name, description, meta line and author, then Load onto a radio, Share, Delete (a plan the user
 * added only, after a confirm) and Select; in Select mode, Copy selected to a radio (the chosen slots, packed from a
 * start channel the Load sheet asks for) and Done. The rows are the radio grid's columns, read-only: a tap toggles a
 * row in Select mode and does nothing otherwise. `number` is the plan's slot.
 */
@OptIn(ExperimentalLayoutApi::class)
@Composable
fun PlanPageScreen(state: UiState, planId: String, onBack: () -> Unit, onLoadPlan: (PlanLoadRequest) -> Unit) {
    val context = LocalContext.current
    val scope = rememberCoroutineScope()
    var plan by remember(planId) { mutableStateOf<PlanPage?>(null) }
    var selectMode by rememberSaveable(planId) { mutableStateOf(false) }
    var selected by remember(planId) { mutableStateOf(emptySet<Int>()) }
    var deleting by remember(planId) { mutableStateOf(false) }
    val busy = state.busy || !state.ready

    fun leaveSelect() { selectMode = false; selected = emptySet() }
    BackHandler { if (selectMode) leaveSelect() else onBack() }

    // reloaded when the plans change (a newer version imported over this one) and once a refusing job has ended
    LaunchedEffect(planId, state.plansTick, state.ready, state.busy) {
        if (!state.ready || state.busy) return@LaunchedEffect
        try {
            plan = RadioService.planPage(planId)
        } catch (e: Exception) {
            // the plan is gone (deleted elsewhere): back to the list rather than an error
            if (e is WalkieError && e.code == WalkieError.PLAN_UNKNOWN) onBack() else planFailed(e)
        }
    }

    val p = plan
    Column(Modifier.fillMaxSize()) {
        Column(Modifier.fillMaxWidth().padding(start = 6.dp, end = 14.dp, top = 4.dp)) {
            BackTitle(p?.name.orEmpty(), onBack)
        }
        if (p == null) {
            Text(Texts.PLAN_WORKING, style = MaterialTheme.typography.bodySmall, color = Palette.dim, modifier = Modifier.padding(horizontal = 14.dp))
            return@Column
        }
        Column(Modifier.fillMaxWidth().padding(horizontal = 14.dp)) {
            if (p.description.isNotBlank()) Text(p.description, style = MaterialTheme.typography.bodyMedium, color = Palette.text)
            Text(unbrokenParts(planMeta(p)), style = MaterialTheme.typography.labelMedium, color = Palette.accent2, modifier = Modifier.padding(top = 2.dp))
            if (p.author.isNotBlank()) Text(Texts.planBy(p.author), style = MaterialTheme.typography.labelMedium, color = Palette.dim)
            Spacer(Modifier.height(8.dp))
            FlowRow(horizontalArrangement = Arrangement.spacedBy(8.dp), verticalArrangement = Arrangement.spacedBy(4.dp)) {
                if (selectMode) {
                    NeonButton(Labels.COPY_SELECTED, enabled = !busy && selected.isNotEmpty()) {
                        onLoadPlan(PlanLoadRequest(null, p.id, selected.sorted()))
                    }
                    QuietButton(Labels.DONE) { leaveSelect() }
                } else {
                    NeonButton(Labels.LOAD_ONTO, enabled = !busy) { onLoadPlan(PlanLoadRequest(null, p.id)) }
                    QuietButton(Labels.SHARE, enabled = !busy) {
                        scope.launch {
                            try {
                                val file = RadioService.sharePlan(p.id)
                                SafFiles.share(context, file, SafFiles.PLAN_MIME)
                            } catch (e: Exception) { planFailed(e) }
                        }
                    }
                    if (canDelete(p.summary())) QuietButton(Labels.DELETE, enabled = !busy) { deleting = true }
                    QuietButton(Labels.SELECT) { selectMode = true }
                }
            }
            if (selectMode) {
                Spacer(Modifier.height(6.dp))
                Text(Texts.SELECT_HINT + " " + Texts.selectedCount(selected.size) + ".", style = MaterialTheme.typography.bodySmall, color = Palette.dim)
            }
            Spacer(Modifier.height(6.dp))
        }
        ChannelGrid(p.rows, selectMode, selected, onTap = { row -> if (selectMode) selected = toggled(selected, row.number) },
            modifier = Modifier.weight(1f).fillMaxWidth(), dragEnabled = false)
    }

    if (deleting && p != null) {
        ConfirmDialog(Texts.DELETE_PLAN_TITLE, Texts.deletePlanText(p.name), yes = Labels.DELETE, danger = true, yesEnabled = !busy,
            onNo = { deleting = false },
            onYes = {
                deleting = false
                scope.launch {
                    try {
                        RadioService.deletePlan(p.id)   // the core's sentence becomes the status
                        onBack()
                    } catch (e: Exception) { planFailed(e) }
                }
            })
    }
}

/** The page's own head as a list entry, for the rules that take one. */
private fun PlanPage.summary() = PlanSummary(id = id, name = name, description = description, channels = channels, updated = updated,
    updated_text = updated_text, revision = revision, builtin = builtin, featured = featured, kind_text = kind_text)
