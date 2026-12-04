package com.walkieprogrammer.ui.dialogs

import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.Text
import androidx.compose.runtime.Composable
import androidx.compose.runtime.collectAsState
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.remember
import androidx.compose.runtime.rememberCoroutineScope
import androidx.compose.runtime.setValue
import androidx.compose.ui.Modifier
import androidx.compose.ui.unit.dp
import com.walkieprogrammer.model.RadioPage
import com.walkieprogrammer.radio.RadioService
import com.walkieprogrammer.ui.Labels
import com.walkieprogrammer.ui.Texts
import com.walkieprogrammer.ui.radio.MoveRequest
import com.walkieprogrammer.ui.radio.moveConfirmText
import com.walkieprogrammer.ui.radio.movePlan
import com.walkieprogrammer.ui.theme.Palette
import com.walkieprogrammer.ui.widgets.Field
import kotlinx.coroutines.launch

/**
 * The Move confirm shared by a drop and the Move dialog: title Move, the plain sentence of [moveConfirmText], buttons
 * Cancel / Move. [yesEnabled] is false while a job or a move runs.
 */
@Composable
fun MoveConfirm(plan: MoveRequest, notes: List<String>, yesEnabled: Boolean, onYes: () -> Unit, onNo: () -> Unit) {
    ConfirmDialog(Texts.MOVE_CONFIRM_TITLE, moveConfirmText(plan, notes), yes = Labels.MOVE, danger = true,
        yesEnabled = yesEnabled, onYes = onYes, onNo = onNo)
}

/** Apply a Move (a drop or the Move dialog): the core's move, the page reloaded, then the status "Channels moved.". */
suspend fun applyMove(id: String, plan: MoveRequest) {
    RadioService.moveChannels(id, plan.numbers, plan.start, preview = false)
    RadioService.setStatus(Texts.MOVED)
}

/** Renumber a block of channels so the first selected lands on N (Windows MoveDialog). Overwrites ask first. */
@Composable
fun MoveDialog(page: RadioPage, numbers: List<Int>, onClose: () -> Unit) {
    val ui by RadioService.state.collectAsState()
    val scope = rememberCoroutineScope()
    val sorted = numbers.sorted()
    var start by remember { mutableStateOf(sorted.first().toString()) }
    var info by remember { mutableStateOf(Texts.MOVE_INFO) }
    var status by remember { mutableStateOf<String?>(null) }
    var confirm by remember { mutableStateOf<Pair<MoveRequest, List<String>>?>(null) }
    var working by remember { mutableStateOf(false) }

    fun destination(): Int? = start.trim().toIntOrNull().also { if (it == null) info = Texts.MOVE_BAD_DESTINATION }

    /** One call at a time: Preview and Move stay disabled while [working], so a double tap cannot start a second move. */
    fun launchOnce(block: suspend () -> Unit) {
        if (working) return
        working = true
        scope.launch {
            try {
                guarded(onField = { info = it }, onBusy = { status = it }, onClose = onClose) { block() }
            } finally {
                working = false
            }
        }
    }

    suspend fun apply(plan: MoveRequest) {
        applyMove(page.id, plan)
        onClose()
    }

    fun preview() {
        val n = destination() ?: return
        status = null
        launchOnce {
            val rep = RadioService.moveChannels(page.id, sorted, n, preview = true)
            info = if (rep.notes.isEmpty()) Texts.MOVE_NO_CONFLICTS else rep.notes.joinToString("\n")
        }
    }

    fun move() {
        val n = destination() ?: return
        status = null
        launchOnce {
            val rep = RadioService.moveChannels(page.id, sorted, n, preview = true)
            // ask first only when something is replaced or left out (worked out from the rows, not the notes' words)
            val plan = movePlan(sorted, n, page.rows, page.channel_count)
            when {
                plan == null -> info = rep.notes.joinToString("\n")   // only empty rows: the core's "Nothing to move."
                plan.needsConfirm -> confirm = plan to rep.notes
                else -> apply(plan)
            }
        }
    }

    confirm?.let { (plan, notes) ->
        MoveConfirm(plan, notes, yesEnabled = !ui.busy && !working,
            onYes = { confirm = null; launchOnce { apply(plan) } }, onNo = { confirm = null })
    }
    WalkieDialog(Texts.MOVE_TITLE, onDismiss = onClose, buttons = {
        DialogButtons(Labels.PREVIEW to ::preview, Labels.CANCEL to onClose, Labels.MOVE to ::move, primary = Labels.MOVE,
            disabled = when {
                working -> setOf(Labels.PREVIEW, Labels.MOVE)
                ui.busy -> setOf(Labels.MOVE)
                else -> emptySet()
            })
    }) {
        Column(verticalArrangement = Arrangement.spacedBy(8.dp)) {
            Text(Texts.moveIntro(sorted), style = MaterialTheme.typography.bodyMedium)
            Field(start, { start = it }, Texts.FIELD_DESTINATION, Modifier.fillMaxWidth())
            Note(info)
            status?.let { Note(it, Palette.warn) }
        }
    }
}
