package com.walkieprogrammer.ui.dialogs

import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.ExperimentalLayoutApi
import androidx.compose.foundation.layout.FlowRow
import androidx.compose.foundation.layout.Spacer
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.height
import androidx.compose.runtime.Composable
import androidx.compose.runtime.LaunchedEffect
import androidx.compose.runtime.collectAsState
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.remember
import androidx.compose.runtime.rememberCoroutineScope
import androidx.compose.runtime.setValue
import androidx.compose.ui.Modifier
import androidx.compose.ui.unit.dp
import com.walkieprogrammer.model.PlanSummary
import com.walkieprogrammer.model.RadioPage
import com.walkieprogrammer.radio.RadioService
import com.walkieprogrammer.ui.Labels
import com.walkieprogrammer.ui.Texts
import com.walkieprogrammer.ui.plans.canSave
import com.walkieprogrammer.ui.plans.planNameInput
import com.walkieprogrammer.ui.sheets.PickOption
import com.walkieprogrammer.ui.sheets.sheetFailure
import com.walkieprogrammer.ui.widgets.Field
import com.walkieprogrammer.ui.widgets.QuietButton
import com.walkieprogrammer.ui.widgets.SelectedButton
import kotlinx.coroutines.launch

/**
 * Save as a plan, from a radio's page: the radio's used channels become A new plan (a name is required) or A new
 * version of a plan already here (built-in ones included; the fields start as that plan's and may be left, so the
 * group's maintainer publishes the next version this way). A core sentence (`name_required`, `plan_empty`, ...)
 * shows under the fields; on success the dialog closes and the status line carries the core's banner.
 */
@OptIn(ExperimentalLayoutApi::class)
@Composable
fun SavePlanDialog(page: RadioPage, onClose: () -> Unit) {
    val ui by RadioService.state.collectAsState()
    val scope = rememberCoroutineScope()
    var versionMode by remember { mutableStateOf(false) }
    var chosen by remember { mutableStateOf<PlanSummary?>(null) }
    var plans by remember { mutableStateOf<List<PlanSummary>?>(null) }
    var name by remember { mutableStateOf("") }
    var description by remember { mutableStateOf("") }
    var message by remember { mutableStateOf<String?>(null) }
    var working by remember { mutableStateOf(false) }

    val versionOf = if (versionMode) chosen?.id.orEmpty() else null
    val usable = canSave(versionOf, name) && !ui.busy && !working

    fun fail(e: Exception) = sheetFailure(e, { message = it }, onClose)

    // the plans a new version can follow (also once a job that refused the query has ended)
    LaunchedEffect(versionMode, ui.busy) {
        if (!versionMode || plans != null || ui.busy) return@LaunchedEffect
        try { plans = RadioService.plans() } catch (e: Exception) { fail(e) }
    }

    // reads the live state, not the composition's: a second tap before the next frame finds working already true
    fun save() {
        val of = if (versionMode) chosen?.id.orEmpty() else null
        if (working || ui.busy || !canSave(of, name)) return
        working = true
        scope.launch {
            try {
                RadioService.planFromRadio(page.id, name.trim(), description.trim(), of.orEmpty())
                onClose()
            } catch (e: Exception) {
                fail(e)
            } finally {
                working = false
            }
        }
    }

    WalkieDialog(Labels.SAVE_AS_PLAN, onDismiss = onClose, buttons = {
        DialogButtons(Labels.CANCEL to onClose, Labels.SAVE to ::save, primary = Labels.SAVE,
            disabled = if (usable) emptySet() else setOf(Labels.SAVE))
    }) {
        FlowRow(horizontalArrangement = Arrangement.spacedBy(8.dp), verticalArrangement = Arrangement.spacedBy(4.dp)) {
            if (!versionMode) SelectedButton(Labels.NEW_PLAN)
            else QuietButton(Labels.NEW_PLAN) { versionMode = false; chosen = null; name = ""; description = ""; message = null }
            if (versionMode) SelectedButton(Labels.NEW_VERSION_OF)
            else QuietButton(Labels.NEW_VERSION_OF) { versionMode = true; message = null }
        }
        if (versionMode) {
            val list = plans
            when {
                list == null -> { if (message == null) Note(Texts.PLAN_WORKING) }
                list.isEmpty() -> Note(Texts.PLAN_NONE)
                else -> list.forEach { p ->
                    PickOption(p.name, listOf(Texts.planVersion(p.revision)), on = chosen?.id == p.id, enabled = true, banner = "") {
                        chosen = p; name = planNameInput(p.name); description = p.description; message = null
                    }
                }
            }
            chosen?.let { Note(Texts.newVersionNote(it.name)) }
        }
        if (!versionMode || chosen != null) {
            Spacer(Modifier.height(8.dp))
            Field(name, { name = planNameInput(it) }, Texts.FIELD_PLAN_NAME, Modifier.fillMaxWidth())
            Spacer(Modifier.height(6.dp))
            Field(description, { description = it }, Texts.FIELD_PLAN_DESCRIPTION, Modifier.fillMaxWidth(), singleLine = false)
        }
        ErrorText(message)
    }
}
