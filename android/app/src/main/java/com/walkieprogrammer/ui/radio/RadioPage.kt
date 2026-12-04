package com.walkieprogrammer.ui.radio

import android.content.Context
import androidx.activity.compose.BackHandler
import androidx.compose.foundation.background
import androidx.compose.foundation.clickable
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Box
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.ExperimentalLayoutApi
import androidx.compose.foundation.layout.FlowRow
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.Spacer
import androidx.compose.foundation.layout.fillMaxSize
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.height
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.layout.size
import androidx.compose.foundation.shape.RoundedCornerShape
import androidx.compose.material3.DropdownMenu
import androidx.compose.material3.DropdownMenuItem
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.Text
import androidx.compose.runtime.Composable
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.remember
import androidx.compose.runtime.rememberCoroutineScope
import androidx.compose.runtime.saveable.rememberSaveable
import androidx.compose.runtime.setValue
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.platform.LocalContext
import androidx.compose.ui.text.style.TextAlign
import androidx.compose.ui.unit.dp
import com.walkieprogrammer.files.SafFiles
import com.walkieprogrammer.model.RadioPage
import com.walkieprogrammer.model.Row as ChannelRow
import com.walkieprogrammer.radio.RadioService
import com.walkieprogrammer.radio.UiState
import com.walkieprogrammer.ui.Labels
import com.walkieprogrammer.ui.Texts
import com.walkieprogrammer.ui.dialogs.BulkEditDialog
import com.walkieprogrammer.ui.dialogs.ChannelEditorDialog
import com.walkieprogrammer.ui.dialogs.CheckRow
import com.walkieprogrammer.ui.dialogs.ConfirmDialog
import com.walkieprogrammer.ui.dialogs.MoveConfirm
import com.walkieprogrammer.ui.dialogs.MoveDialog
import com.walkieprogrammer.ui.dialogs.applyMove
import com.walkieprogrammer.ui.dialogs.RenameDialog
import com.walkieprogrammer.ui.dialogs.SavePlanDialog
import com.walkieprogrammer.ui.sheets.PlanLoadRequest
import com.walkieprogrammer.ui.theme.Palette
import com.walkieprogrammer.ui.widgets.BackArrow
import com.walkieprogrammer.ui.widgets.NeonButton
import com.walkieprogrammer.ui.widgets.QuietButton
import kotlinx.coroutines.CancellationException
import kotlinx.coroutines.CoroutineScope
import kotlinx.coroutines.launch

/** The dialog open over the page, if any. */
private sealed class PageDialog {
    data class Edit(val row: ChannelRow) : PageDialog()
    data class Bulk(val numbers: List<Int>) : PageDialog()
    data class Move(val numbers: List<Int>) : PageDialog()
    data class Clear(val numbers: List<Int>) : PageDialog()
    /** A drop that replaces used channels (or pushes some past the last one): the Move confirm with the core's notes. */
    data class DropMove(val plan: MoveRequest, val notes: List<String>) : PageDialog()
    data object Rename : PageDialog()
    data object SavePlan : PageDialog()
    data object Discard : PageDialog()
    data object Delete : PageDialog()
}

/**
 * A radio's page (spec 5.4): name with a pencil, "<model> · N channels", the core's banner, the three named actions,
 * then Select / Bulk edit all (or, in Select mode, the selection actions) over the grid. A tap edits; in Select mode
 * a tap toggles. Overflow: Rename, Share radio, Save as a plan, Discard edits, Delete radio, Close radio.
 */
@OptIn(ExperimentalLayoutApi::class)
@Composable
fun RadioPageScreen(state: UiState, page: RadioPage, onWrite: () -> Unit, onCopy: (List<Int>) -> Unit, onLoadPlan: (PlanLoadRequest) -> Unit) {
    var showBackups by rememberSaveable(page.id) { mutableStateOf(false) }
    if (showBackups) {
        BackupsScreen(state, page, onBack = { showBackups = false })
        return
    }
    var selectMode by rememberSaveable(page.id) { mutableStateOf(false) }
    var selected by remember(page.id) { mutableStateOf(emptySet<Int>()) }
    var dialog by remember(page.id) { mutableStateOf<PageDialog?>(null) }
    // a drop's preview or apply (with the reload after it) is running: no second drop, no second Yes, until it ends
    var moving by remember(page.id) { mutableStateOf(false) }
    val busy = state.busy
    val used = remember(page.rows) { usedNumbers(page.rows) }
    val context = LocalContext.current
    val scope = rememberCoroutineScope()

    fun leaveSelect() { selectMode = false; selected = emptySet() }

    /** One drag-and-drop Move at a time: [moving] stays true until [block] (apply + reload included) has finished. */
    fun move(block: suspend () -> Unit) {
        if (moving) return
        moving = true
        launchMove(scope) {
            try {
                block()
            } finally {
                moving = false
            }
        }
    }
    BackHandler(enabled = selectMode) { leaveSelect() }

    Column(Modifier.fillMaxSize()) {
        Column(Modifier.fillMaxWidth().padding(start = 14.dp, end = 6.dp, top = 8.dp)) {
            TitleRow(page, busy, onRename = { dialog = PageDialog.Rename }, onDiscard = { dialog = PageDialog.Discard },
                onDelete = { dialog = PageDialog.Delete }, onShare = { shareRadio(context, scope, page.id) },
                onSavePlan = { dialog = PageDialog.SavePlan })
            Text(Texts.modelLine(page.model, page.channel_count), style = MaterialTheme.typography.bodySmall, color = Palette.dim)
        }
        Column(Modifier.fillMaxWidth().padding(horizontal = 14.dp)) {
            if (page.banner.isNotBlank()) {
                Spacer(Modifier.height(8.dp))
                Text(page.banner, style = MaterialTheme.typography.bodyMedium, color = Palette.accent,
                    modifier = Modifier.fillMaxWidth().background(Palette.panel, RoundedCornerShape(8.dp)).padding(10.dp))
            }
            // after a read: the core offers the featured plan once, until it is loaded or declined
            page.offer?.let { offer ->
                Spacer(Modifier.height(8.dp))
                Column(Modifier.fillMaxWidth().background(Palette.panel, RoundedCornerShape(8.dp)).padding(10.dp)) {
                    Text(offer.text, style = MaterialTheme.typography.bodyMedium, color = Palette.text)
                    Spacer(Modifier.height(6.dp))
                    FlowRow(horizontalArrangement = Arrangement.spacedBy(8.dp), verticalArrangement = Arrangement.spacedBy(4.dp)) {
                        NeonButton(Labels.LOAD, enabled = !busy) { onLoadPlan(PlanLoadRequest(page.id, offer.plan_id)) }
                        QuietButton(Labels.NOT_NOW, enabled = !busy) { RadioService.declinePlanOffer(page.id, offer.plan_id) }
                    }
                }
            }
            Spacer(Modifier.height(8.dp))
            FlowRow(horizontalArrangement = Arrangement.spacedBy(8.dp), verticalArrangement = Arrangement.spacedBy(4.dp)) {
                // a long name wraps inside the button (FlowRow caps it at the row width); it is never cut
                NeonButton(Labels.writeTo(page.name), enabled = !busy, onClick = onWrite)
                // in Select mode the selection is copied; otherwise every used channel
                QuietButton(Labels.COPY_TO, enabled = !busy) { onCopy(if (selectMode) selected.sorted() else emptyList()) }
                QuietButton(Labels.LOAD_PLAN, enabled = !busy) { onLoadPlan(PlanLoadRequest(page.id, null)) }
                QuietButton(Labels.backupsN(page.backups.size)) { showBackups = true }
            }
            Spacer(Modifier.height(6.dp))
            Text(if (selectMode) Texts.SELECT_HINT + " " + Texts.selectedCount(selected.size) + "." else Texts.PAGE_HINT,
                style = MaterialTheme.typography.bodySmall, color = Palette.dim)
            Text(Texts.DRAG_HINT, style = MaterialTheme.typography.bodySmall, color = Palette.dim)
            Spacer(Modifier.height(6.dp))
            FlowRow(horizontalArrangement = Arrangement.spacedBy(8.dp), verticalArrangement = Arrangement.spacedBy(4.dp)) {
                selectActions(selectMode, selected, used.size, busy).forEach { a ->
                    val onClick: () -> Unit = when (a.id) {
                        PageAction.Id.SELECT -> { { selectMode = true } }
                        PageAction.Id.BULK_ALL -> { { dialog = PageDialog.Bulk(used) } }
                        PageAction.Id.EDIT_FIRST -> { { page.rows.firstOrNull { it.number == selected.min() }?.let { dialog = PageDialog.Edit(it) } } }
                        PageAction.Id.BULK -> { { dialog = PageDialog.Bulk(selected.sorted()) } }
                        PageAction.Id.MOVE -> { { dialog = PageDialog.Move(selected.sorted()) } }
                        PageAction.Id.CLEAR -> { { dialog = PageDialog.Clear(selected.sorted()) } }
                        PageAction.Id.DONE -> { { leaveSelect() } }
                    }
                    QuietButton(a.label, enabled = a.enabled, onClick = onClick)
                }
            }
            Spacer(Modifier.height(6.dp))
        }
        ChannelGrid(page.rows, selectMode, selected, onTap = { row ->
            if (selectMode) selected = toggled(selected, row.number) else dialog = PageDialog.Edit(row)
        }, modifier = Modifier.weight(1f).fillMaxWidth(),
            dragEnabled = !busy && !moving, onDrop = { dragged, target ->
                // the selection only counts in Select mode; a drop that changes nothing (or would push a channel past
                // either end of the radio) does nothing
                val plan = dragPlan(if (selectMode) selected else emptySet(), dragged, target, page.rows, page.channel_count)
                    ?: return@ChannelGrid
                move {
                    val rep = RadioService.moveChannels(page.id, plan.numbers, plan.start, preview = true)
                    if (plan.needsConfirm) dialog = PageDialog.DropMove(plan, rep.notes)
                    else { applyMove(page.id, plan); selected = emptySet() }
                }
            })
    }

    PageDialogs(page, busy, moving, dialog, onClose = { dialog = null }, onSelectionGone = { selected = emptySet() },
        onMove = { move(it) })
}

@OptIn(ExperimentalLayoutApi::class)
@Composable
private fun TitleRow(page: RadioPage, busy: Boolean, onRename: () -> Unit, onDiscard: () -> Unit, onDelete: () -> Unit, onShare: () -> Unit,
                     onSavePlan: () -> Unit) {
    var menu by remember { mutableStateOf(false) }
    // back arrow, pencil and overflow are fixed 48 dp squares: a long name wraps (the pencil follows it on the line it
    // fits) and none of the three touch targets overlaps another
    Row(Modifier.fillMaxWidth(), verticalAlignment = Alignment.CenterVertically) {
        BackArrow { RadioService.closeRadio() }
        FlowRow(Modifier.weight(1f)) {
            Text(page.name, style = MaterialTheme.typography.titleLarge, color = Palette.text, modifier = Modifier.align(Alignment.CenterVertically))
            Box(Modifier.size(48.dp).clickable(enabled = !busy, onClickLabel = Labels.RENAME, onClick = onRename), contentAlignment = Alignment.Center) {
                Text(Labels.PENCIL, style = MaterialTheme.typography.titleMedium, color = Palette.dim)
            }
        }
        Box {
            Box(Modifier.size(48.dp).clickable { menu = true }, contentAlignment = Alignment.Center) {
                Text(Labels.MORE, style = MaterialTheme.typography.titleLarge, color = Palette.text, textAlign = TextAlign.Center)
            }
            DropdownMenu(expanded = menu, onDismissRequest = { menu = false }, containerColor = Palette.field) {
                MenuItem(Labels.RENAME, enabled = !busy) { menu = false; onRename() }
                MenuItem(Labels.SHARE_RADIO, enabled = !busy) { menu = false; onShare() }
                MenuItem(Labels.SAVE_AS_PLAN, enabled = !busy) { menu = false; onSavePlan() }
                MenuItem(Labels.DISCARD_EDITS, enabled = !busy && page.state in setOf("edited", "loaded"), danger = true) { menu = false; onDiscard() }
                MenuItem(Labels.DELETE_RADIO, enabled = !busy, danger = true) { menu = false; onDelete() }
                MenuItem(Labels.CLOSE_RADIO) { menu = false; RadioService.closeRadio() }
            }
        }
    }
}

/** Run a drag-and-drop Move from the page: `busy` is a status line, anything else goes to the error sheet. */
private fun launchMove(scope: CoroutineScope, block: suspend () -> Unit) = scope.launch {
    try {
        block()
    } catch (e: CancellationException) {
        throw e
    } catch (e: Exception) {
        when (val f = classify(e)) {
            is Failure.Busy -> RadioService.setStatus(f.message)
            else -> RadioService.presentFailure(e)
        }
    }
}

/** Write the radio as a `.walkie` (spec 5.13) and hand it to the system share sheet; `busy` is a status line. */
private fun shareRadio(context: Context, scope: CoroutineScope, id: String) = scope.launch {
    try {
        val file = RadioService.shareRadio(id)
        SafFiles.share(context, file, SafFiles.mimeFor(file.name))
    } catch (e: CancellationException) {
        throw e
    } catch (e: Exception) {
        when (val f = classify(e)) {
            is Failure.Busy -> RadioService.setStatus(f.message)
            else -> RadioService.presentFailure(e)
        }
    }
}

@Composable
private fun MenuItem(label: String, enabled: Boolean = true, danger: Boolean = false, onClick: () -> Unit) {
    val color = when {
        !enabled -> Palette.dim
        danger -> Palette.danger
        else -> Palette.text
    }
    DropdownMenuItem(text = { Text(label, style = MaterialTheme.typography.bodyMedium, color = color) }, onClick = onClick, enabled = enabled)
}

@Composable
private fun PageDialogs(page: RadioPage, busy: Boolean, moving: Boolean, dialog: PageDialog?, onClose: () -> Unit, onSelectionGone: () -> Unit,
                        onMove: (suspend () -> Unit) -> Unit) {
    val scope = rememberCoroutineScope()
    when (dialog) {
        null -> Unit
        is PageDialog.Edit -> ChannelEditorDialog(page, dialog.row, onClose)
        is PageDialog.Bulk -> BulkEditDialog(page, dialog.numbers, onClose)
        is PageDialog.Move -> MoveDialog(page, dialog.numbers) { onClose(); onSelectionGone() }
        is PageDialog.Clear -> ConfirmDialog(Texts.clearTitle(dialog.numbers.size), Texts.clearText(dialog.numbers), yes = Labels.CLEAR, danger = true,
            yesEnabled = !busy, onNo = onClose, onYes = {
                onClose()
                scope.launch {
                    try {
                        RadioService.clearChannels(page.id, dialog.numbers)
                        RadioService.setStatus(Texts.cleared(dialog.numbers))
                        onSelectionGone()
                    } catch (e: CancellationException) {
                        throw e
                    } catch (e: Exception) {
                        // the confirm is already closed: busy goes to the status line, anything else to the error sheet
                        when (val f = classify(e)) {
                            is Failure.Busy -> RadioService.setStatus(f.message)
                            else -> RadioService.presentFailure(e)
                        }
                    }
                }
            })
        // the old selection no longer points anywhere once the drop is applied
        is PageDialog.DropMove -> MoveConfirm(dialog.plan, dialog.notes, yesEnabled = !busy && !moving, onNo = onClose,
            onYes = { onClose(); onMove { applyMove(page.id, dialog.plan); onSelectionGone() } })
        PageDialog.Rename -> RenameDialog(page, onClose)
        PageDialog.SavePlan -> SavePlanDialog(page, onClose)
        PageDialog.Discard -> ConfirmDialog(Texts.DISCARD_TITLE, Texts.discardText(page.name), yes = Labels.DISCARD_EDITS, danger = true,
            yesEnabled = !busy, onNo = onClose, onYes = { onClose(); RadioService.discardEdits(page.id) })
        PageDialog.Delete -> {
            var alsoBackups by remember { mutableStateOf(false) }
            ConfirmDialog(Texts.DELETE_TITLE, Texts.deleteText(page.name, keepsBackups = !alsoBackups), yes = Labels.DELETE_RADIO, danger = true,
                yesEnabled = !busy, onNo = onClose, onYes = { onClose(); RadioService.deleteRadio(page.id, alsoBackups) }) {
                CheckRow(Labels.ALSO_DELETE_BACKUPS, alsoBackups) { alsoBackups = it }
            }
        }
    }
}
