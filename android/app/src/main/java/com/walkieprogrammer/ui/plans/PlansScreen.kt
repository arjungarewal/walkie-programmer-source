package com.walkieprogrammer.ui.plans

import androidx.activity.compose.BackHandler
import androidx.activity.compose.rememberLauncherForActivityResult
import androidx.activity.result.contract.ActivityResultContracts
import androidx.compose.foundation.background
import androidx.compose.foundation.border
import androidx.compose.foundation.clickable
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.ExperimentalLayoutApi
import androidx.compose.foundation.layout.FlowRow
import androidx.compose.foundation.layout.Spacer
import androidx.compose.foundation.layout.fillMaxSize
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.height
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.lazy.LazyColumn
import androidx.compose.foundation.lazy.items
import androidx.compose.foundation.shape.RoundedCornerShape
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
import com.walkieprogrammer.model.PlanSummary
import com.walkieprogrammer.radio.RadioService
import com.walkieprogrammer.radio.UiState
import com.walkieprogrammer.ui.Labels
import com.walkieprogrammer.ui.Texts
import com.walkieprogrammer.ui.radio.Failure
import com.walkieprogrammer.ui.radio.classify
import com.walkieprogrammer.ui.sheets.PlanLoadRequest
import com.walkieprogrammer.ui.theme.Palette
import com.walkieprogrammer.ui.widgets.BackTitle
import com.walkieprogrammer.ui.widgets.NeonButton
import kotlinx.coroutines.CancellationException
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.launch
import kotlinx.coroutines.withContext

/** A failed plan call from these screens: `busy` is a status line, anything else the service's error sheet. */
internal fun planFailed(e: Exception) {
    if (e is CancellationException) throw e
    when (val f = classify(e)) {
        is Failure.Busy -> RadioService.setStatus(f.message)
        else -> RadioService.presentFailure(e)
    }
}

/**
 * The channel plans (opened from Files): every plan in the order Python sent it (built-in ones first), each a card
 * with its name, description and "<kind> · N channels · Version N · <date>"; a tap opens its page. "Import a plan"
 * picks a file (any type: a `.walkieplan` is unknown to the picker) and hands it to the core; a newer version of a
 * plan already here is asked about by the replace confirm in WalkieApp. The list reloads when the plans change.
 */
@OptIn(ExperimentalLayoutApi::class)
@Composable
fun PlansScreen(state: UiState, onBack: () -> Unit, onLoadPlan: (PlanLoadRequest) -> Unit) {
    var openPlan by rememberSaveable { mutableStateOf<String?>(null) }
    openPlan?.let { id ->
        PlanPageScreen(state, id, onBack = { openPlan = null }, onLoadPlan = onLoadPlan)
        return
    }
    BackHandler(onBack = onBack)
    val context = LocalContext.current
    val scope = rememberCoroutineScope()
    val busy = state.busy || !state.ready
    var plans by remember { mutableStateOf<List<PlanSummary>?>(null) }

    // after a save, import, replace or delete (the tick), and again once a job that would refuse the query has ended
    LaunchedEffect(state.plansTick, state.ready, state.busy) {
        if (!state.ready || state.busy) return@LaunchedEffect
        try { plans = RadioService.plans() } catch (e: Exception) { planFailed(e) }
    }

    val pickPlan = rememberLauncherForActivityResult(ActivityResultContracts.OpenDocument()) { uri ->
        uri ?: return@rememberLauncherForActivityResult
        scope.launch {
            try {
                val file = withContext(Dispatchers.IO) { SafFiles.importToCache(context, uri) }
                RadioService.importPlan(file)   // refused while busy: the service says so on the status line
            } catch (e: Exception) { planFailed(e) }
        }
    }

    LazyColumn(Modifier.fillMaxSize().padding(horizontal = 14.dp), verticalArrangement = Arrangement.spacedBy(6.dp)) {
        item { BackTitle(Texts.PLANS_SECTION, onBack) }
        item {
            Text(Texts.PLANS_INTRO, style = MaterialTheme.typography.bodyMedium, color = Palette.text)
            Spacer(Modifier.height(6.dp))
            FlowRow { NeonButton(Labels.IMPORT_PLAN, enabled = !busy) { pickPlan.launch(arrayOf("*/*")) } }
            Text(Texts.PLANS_MAKE_HINT, style = MaterialTheme.typography.bodySmall, color = Palette.dim, modifier = Modifier.padding(vertical = 4.dp))
        }
        val list = plans
        if (list == null) item { Text(Texts.PLAN_WORKING, style = MaterialTheme.typography.bodySmall, color = Palette.dim) }
        else if (list.isEmpty()) item { Text(Texts.PLAN_NONE, style = MaterialTheme.typography.bodySmall, color = Palette.dim) }
        else items(list, key = { it.id }) { p -> PlanCard(p) { openPlan = p.id } }
        item { Spacer(Modifier.height(12.dp)) }
    }
}

/** One plan in the list: name, description, then the meta line; the whole card opens the plan's page. */
@Composable
private fun PlanCard(p: PlanSummary, onOpen: () -> Unit) {
    Column(
        Modifier
            .fillMaxWidth()
            .background(Palette.panel, RoundedCornerShape(12.dp))
            .border(1.dp, Palette.border, RoundedCornerShape(12.dp))
            .clickable(onClick = onOpen)
            .padding(horizontal = 12.dp, vertical = 10.dp),
    ) {
        Text(p.name, style = MaterialTheme.typography.bodyLarge, color = Palette.text)
        if (p.description.isNotBlank()) Text(p.description, style = MaterialTheme.typography.bodySmall, color = Palette.dim)
        Text(unbrokenParts(planMeta(p)), style = MaterialTheme.typography.labelMedium, color = Palette.accent2, modifier = Modifier.padding(top = 2.dp))
    }
}
