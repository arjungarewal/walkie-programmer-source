package com.walkieprogrammer.ui

import androidx.activity.compose.BackHandler
import androidx.activity.compose.rememberLauncherForActivityResult
import androidx.activity.result.contract.ActivityResultContracts
import androidx.compose.foundation.background
import androidx.compose.foundation.clickable
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.ExperimentalLayoutApi
import androidx.compose.foundation.layout.FlowRow
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.Spacer
import androidx.compose.foundation.layout.fillMaxSize
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.height
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.layout.safeDrawingPadding
import androidx.compose.foundation.layout.width
import androidx.compose.material3.AlertDialog
import androidx.compose.material3.HorizontalDivider
import androidx.compose.material3.LinearProgressIndicator
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.NavigationBar
import androidx.compose.material3.NavigationBarItem
import androidx.compose.material3.NavigationBarItemDefaults
import androidx.compose.material3.Text
import androidx.compose.material3.TextButton
import androidx.compose.runtime.Composable
import androidx.compose.runtime.DisposableEffect
import androidx.compose.runtime.LaunchedEffect
import androidx.compose.runtime.collectAsState
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.remember
import androidx.compose.runtime.saveable.rememberSaveable
import androidx.compose.runtime.setValue
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.platform.LocalUriHandler
import androidx.compose.ui.platform.LocalView
import androidx.compose.ui.unit.dp
import com.walkieprogrammer.radio.Cable
import com.walkieprogrammer.radio.Notice
import com.walkieprogrammer.radio.ProgressState
import com.walkieprogrammer.radio.RadioService
import com.walkieprogrammer.radio.UiState
import com.walkieprogrammer.radio.UserFacingError
import com.walkieprogrammer.ui.advanced.AdvancedScreen
import com.walkieprogrammer.ui.files.FilesScreen
import com.walkieprogrammer.ui.home.HomeScreen
import com.walkieprogrammer.ui.radio.RadioPageScreen
import com.walkieprogrammer.ui.radio.restoreNeedsConfirm
import com.walkieprogrammer.ui.dialogs.ConfirmDialog
import com.walkieprogrammer.ui.sheets.BluetoothSheet
import com.walkieprogrammer.ui.sheets.ChooseModelSheet
import com.walkieprogrammer.ui.sheets.CopyRequest
import com.walkieprogrammer.ui.sheets.CopySheet
import com.walkieprogrammer.ui.sheets.ErrorSheet
import com.walkieprogrammer.ui.sheets.PlanLoadRequest
import com.walkieprogrammer.ui.sheets.PlanLoadSheet
import com.walkieprogrammer.ui.sheets.WriteConfirmSheet
import com.walkieprogrammer.ui.sheets.WriteFlow
import com.walkieprogrammer.ui.sheets.WriteResultSheet
import com.walkieprogrammer.ui.sheets.WritingSheet
import com.walkieprogrammer.ui.sheets.previousBackup
import kotlinx.coroutines.flow.first
import com.walkieprogrammer.ui.sheets.ModelPickerSheet
import com.walkieprogrammer.ui.sheets.ReadingSheet
import com.walkieprogrammer.ui.sheets.NEW_RADIO_ID
import com.walkieprogrammer.ui.sheets.WhichRadioSheet
import com.walkieprogrammer.ui.sheets.initialChoice
import com.walkieprogrammer.ui.sheets.openReplacesEdits
import com.walkieprogrammer.ui.sheets.sourceFileName
import com.walkieprogrammer.model.Candidate
import com.walkieprogrammer.ui.theme.Palette

enum class Destination(val label: String) { RADIOS(Labels.NAV_RADIOS), FILES(Labels.NAV_FILES), ADVANCED(Labels.NAV_ADVANCED) }

/** The busy label of a read job (RadioService.readFromRadio); the Reading sheet shows while it runs. */
private const val READING_JOB = "Reading"
/** The busy label of a write job (RadioService.write). */
private const val WRITING_JOB = "Writing"

/** Where the model picker was opened from: the Home link reads with the model; an error sheet hands it to the error. */
private sealed class PickerFrom {
    data object Home : PickerFrom()
    data class Error(val error: UserFacingError) : PickerFrom()
}

/** The user's answer to "Which radio?" so far, held above the sheet. */
private class WhichAnswer(val choice: String, val onChoice: (String) -> Unit, val name: String, val onName: (String) -> Unit)

/** The whole window: header, the current destination, status line, bottom bar; the sheets are mounted here. */
@Composable
fun WalkieApp() {
    val state by RadioService.state.collectAsState()
    var destination by rememberSaveable { mutableStateOf(Destination.RADIOS) }
    var picker by remember { mutableStateOf<PickerFrom?>(null) }
    var writeFlow by remember { mutableStateOf<WriteFlow?>(null) }
    var copyRequest by remember { mutableStateOf<CopyRequest?>(null) }
    var planRequest by remember { mutableStateOf<PlanLoadRequest?>(null) }
    // "Radios nearby": opened from Home after the Bluetooth permissions were asked for (the sheet says so when refused)
    var bluetoothOpen by remember { mutableStateOf(false) }
    val askBluetooth = rememberLauncherForActivityResult(ActivityResultContracts.RequestMultiplePermissions()) { bluetoothOpen = true }
    val openBluetooth = {
        if (RadioService.ble.hasPermissions()) bluetoothOpen = true else askBluetooth.launch(RadioService.ble.permissions())
    }
    // the Which-radio answer lives here, keyed on the staged read, so an error sheet shown over it (a failed assign) keeps it
    val staged = state.pendingRead?.staged
    var whichChoice by remember(staged) { mutableStateOf(state.pendingRead?.let(::initialChoice) ?: NEW_RADIO_ID) }
    var whichName by remember(staged) { mutableStateOf(state.pendingRead?.suggested_name.orEmpty()) }

    // a read or an opened file lands on the page of its radio, also when that radio was already open (the tick)
    LaunchedEffect(state.openRadioId, state.showRadioTick) { if (state.openRadioId != null) destination = Destination.RADIOS }

    // while a job runs the screen stays on (a write over Bluetooth takes about 90 s, the usual screen timeout is 30 s)
    val view = LocalView.current
    DisposableEffect(view, state.busy) {
        view.keepScreenOn = state.busy
        onDispose { view.keepScreenOn = false }
    }

    Column(Modifier.fillMaxSize().background(Palette.bg).safeDrawingPadding()) {
        Header()
        HorizontalDivider(color = Palette.border, modifier = Modifier.padding(horizontal = 10.dp))
        Column(Modifier.weight(1f).fillMaxWidth()) {
            when (destination) {
                Destination.RADIOS -> {
                    val page = state.page
                    if (state.openRadioId != null && page != null) {
                        BackHandler { RadioService.closeRadio() }
                        RadioPageScreen(state, page, onWrite = { writeFlow = WriteFlow.Confirm(page.id) },
                            onCopy = { copyRequest = CopyRequest(page.id, it) }, onLoadPlan = { planRequest = it })
                    } else {
                        HomeScreen(
                            state,
                            onRead = { RadioService.readFromRadio() },
                            onChooseModel = { picker = PickerFrom.Home },
                            onOpenRadio = { RadioService.openRadio(it) },
                            onCopy = { copyRequest = CopyRequest(null) },
                            onOpenFile = { destination = Destination.FILES },
                            bluetoothAvailable = RadioService.ble.available,
                            onBluetooth = openBluetooth,
                        )
                    }
                }
                Destination.FILES -> FilesScreen(state, onLoadPlan = { planRequest = it })
                Destination.ADVANCED -> AdvancedScreen(state)
            }
        }
        CreditLine()
        StatusLine(state.status, state.progress, state.busy, isError = state.error != null)
        NavigationBar(containerColor = Palette.panel, contentColor = Palette.text, tonalElevation = 0.dp) {
            Destination.entries.forEach { d ->
                NavigationBarItem(
                    selected = destination == d,
                    onClick = { destination = d },
                    // the typography carries Palette.text, so the selected colour is set on the Text itself
                    icon = { Text(d.label, style = MaterialTheme.typography.labelLarge, color = if (destination == d) Palette.accent else Palette.text) },
                    colors = NavigationBarItemDefaults.colors(
                        selectedIconColor = Palette.accent, unselectedIconColor = Palette.text, indicatorColor = Palette.field,
                    ),
                )
            }
        }
    }

    Sheets(state, picker, onPicker = { picker = it }, WhichAnswer(whichChoice, { whichChoice = it }, whichName, { whichName = it }),
        writeFlow, onWriteFlow = { writeFlow = it }, onWriteEnded = { if (writeFlow is WriteFlow.Running) writeFlow = null },
        copyRequest, onCopyClosed = { copyRequest = null }, planRequest, onPlanClosed = { planRequest = null },
        bluetoothOpen, onBluetoothClosed = { bluetoothOpen = false })
    // a received plan that is a newer version of one already here: "Replace <plan> version N with version M?"
    state.planImport?.let { pending ->
        ConfirmDialog(Texts.PLAN_REPLACE_TITLE, pending.question, yes = Labels.REPLACE, yesEnabled = !state.busy,
            onYes = { RadioService.confirmPlanImport() }, onNo = { RadioService.dismissPlanImport() })
    }
    state.notice?.let { NoticeDialog(it) }
}

/**
 * One sheet at a time, in order of urgency: a running read, the model picker opened from an error, the error, the
 * "Which model?" question ([UiState.modelChoice]), the write, copy, Load a plan and Radios nearby sheets, the "Which radio?" question (the only
 * thing that answers [UiState.pendingRead]), the picker opened from Home.
 */
@Composable
private fun Sheets(
    state: UiState,
    picker: PickerFrom?,
    onPicker: (PickerFrom?) -> Unit,
    which: WhichAnswer,
    writeFlow: WriteFlow?,
    onWriteFlow: (WriteFlow?) -> Unit,
    onWriteEnded: () -> Unit,
    copyRequest: CopyRequest?,
    onCopyClosed: () -> Unit,
    planRequest: PlanLoadRequest?,
    onPlanClosed: () -> Unit,
    bluetoothOpen: Boolean,
    onBluetoothClosed: () -> Unit,
) {
    val error = state.error
    val pending = state.pendingRead
    // a write that ends without a result (cancelled, or an error the error sheet shows) closes its sheet
    val running = writeFlow is WriteFlow.Running
    LaunchedEffect(running) {
        if (!running) return@LaunchedEffect
        // (or its error is already up: a write refused before it began, such as Bluetooth switched off, is over before this looks)
        RadioService.state.first { (it.busy && it.busyLabel == WRITING_JOB) || it.error != null }
        RadioService.state.first { !it.busy }
        onWriteEnded()
    }
    val writePage = state.page?.takeIf { writeFlow != null && it.id == writeFlow.radioId }
    when {
        state.busy && state.busyLabel == READING_JOB -> ReadingSheet(state.progress, onCancel = { RadioService.cancelJob() }, bluetooth = state.bluetooth)
        picker is PickerFrom.Error -> ModelPickerSheet(
            state.models,
            onChosen = { model -> onPicker(null); picker.error.onModelChosen?.invoke(model) },
            onDismiss = { onPicker(null) },
        )
        error != null -> ErrorSheet(
            error,
            onTryAgain = { RadioService.dismissError(); error.retry?.invoke() },
            // after a failed read with a model from "Which model?", that question (under this sheet) is the way back
            onChooseModel = { if (state.modelChoice != null) RadioService.dismissError() else onPicker(PickerFrom.Error(error)) },
            onClose = { RadioService.dismissError(); RadioService.dismissModelChoice() },
        )
        state.modelChoice != null -> ChooseModelSheet(state.modelChoice, busy = state.busy,
            onRead = { model -> RadioService.chooseModelAndRead(model) },
            onCancel = { RadioService.dismissModelChoice() })
        writeFlow is WriteFlow.Running -> WritingSheet(writePage?.name.orEmpty(), state.progress.takeIf { state.busyLabel == WRITING_JOB },
            onCancel = { if (state.busy) RadioService.cancelJob() else onWriteFlow(null) }, bluetooth = state.bluetooth)
        writeFlow is WriteFlow.Confirm && writePage != null -> WriteConfirmSheet(writePage, state.busy,
            onWrite = {
                val id = writePage.id
                onWriteFlow(WriteFlow.Running(id))
                // "Try again" after a failure brings this confirm sheet back, so a retry is confirmed and shows its steps
                RadioService.write(id, onDone = { result -> onWriteFlow(WriteFlow.Done(id, result)) },
                    retry = { onWriteFlow(WriteFlow.Confirm(id)) })
            },
            onCancel = { onWriteFlow(null) },
            bluetoothDevice = (state.cable as? Cable.Bluetooth)?.label)
        writeFlow is WriteFlow.Done -> {
            val previous = writePage?.let { previousBackup(it.backups) }
            var confirmRestore by remember(writeFlow) { mutableStateOf(false) }
            fun restore() {
                val id = writeFlow.radioId
                onWriteFlow(null)
                previous?.let { b -> RadioService.restoreBackup(id, b.path) { onWriteFlow(WriteFlow.Confirm(id)) } }
            }
            WriteResultSheet(writeFlow.result, canRestore = previous != null, busy = state.busy,
                // after a mismatch the working copy still holds the edits that were sent: restoring replaces them, so ask
                onRestore = { if (restoreNeedsConfirm(writePage?.state.orEmpty())) confirmRestore = true else restore() },
                onClose = { onWriteFlow(null) })
            if (confirmRestore && previous != null && writePage != null) {
                ConfirmDialog(Texts.RESTORE_TITLE, Texts.restoreConfirm(previous.time_text, writePage.name), yes = Labels.RESTORE, danger = true,
                    yesEnabled = !state.busy, onNo = { confirmRestore = false }, onYes = { confirmRestore = false; restore() })
            }
        }
        copyRequest != null -> CopySheet(state, copyRequest, onClose = onCopyClosed)
        planRequest != null -> PlanLoadSheet(state, planRequest, onClose = onPlanClosed)
        bluetoothOpen -> BluetoothSheet(state, onClose = onBluetoothClosed)
        pending != null -> {
            // opening a file into a radio with unwritten edits replaces them: ask first (the core refuses otherwise)
            var replacing by remember(pending.staged) { mutableStateOf<Candidate?>(null) }
            WhichRadioSheet(
                pending, busy = state.busy,
                selected = which.choice, onSelect = which.onChoice, name = which.name, onName = which.onName,
                onOpen = { id, name ->
                    if (openReplacesEdits(pending, id)) replacing = pending.candidates.first { it.id == id }
                    else RadioService.assign(id, name)
                },
                onCancel = { RadioService.dismissPendingRead() },
            )
            replacing?.let { c ->
                ConfirmDialog(Texts.REPLACE_EDITS_TITLE, Texts.replaceEditsConfirm(c.name, sourceFileName(pending.source).orEmpty()),
                    yes = Labels.REPLACE, danger = true, yesEnabled = !state.busy, onNo = { replacing = null },
                    onYes = { replacing = null; RadioService.assign(c.id, "", replaceEdits = true) })
            }
        }
        picker is PickerFrom.Home -> ModelPickerSheet(
            state.models,
            onChosen = { model -> onPicker(null); RadioService.chooseModelAndRead(model) },
            onDismiss = { onPicker(null) },
        )
    }
}

@Composable
private fun Header() {
    Row(Modifier.fillMaxWidth().padding(horizontal = 14.dp, vertical = 10.dp), verticalAlignment = Alignment.CenterVertically) {
        Text(Texts.APP_TITLE, style = MaterialTheme.typography.titleLarge, color = Palette.accent2)
    }
}

/**
 * One quiet line above the status line on every page: who made the app, a size smaller than the status line, dim
 * with the names in the accent green. Each name opens that person's profile (the Instagram app or the browser). Wraps, never cut.
 */
@OptIn(ExperimentalLayoutApi::class)
@Composable
fun CreditLine() {
    val uriHandler = LocalUriHandler.current
    val style = MaterialTheme.typography.labelSmall
    FlowRow(
        Modifier.fillMaxWidth().background(Palette.bg).padding(horizontal = 12.dp),
        horizontalArrangement = Arrangement.spacedBy(6.dp),
        itemVerticalAlignment = Alignment.CenterVertically,
    ) {
        Text(Texts.MADE_BY_SHORT, style = style, color = Palette.dim)
        Texts.CREDITS.forEachIndexed { i, c ->
            if (i > 0) Text(Texts.CREDIT_SEPARATOR, style = style, color = Palette.dim)
            // the names in the accent green, so they read as links; the rest of the line stays dim
            Text(c.name, style = style, color = Palette.accent,
                modifier = Modifier
                    .clickable(onClickLabel = Texts.CREDIT_SITE) {
                        try {
                            uriHandler.openUri(c.url)
                        } catch (e: Exception) {
                            RadioService.setStatus(c.url)
                        }
                    }
                    .padding(vertical = 4.dp))
        }
    }
}

/** Short confirmations from the service, shown as received; errors in the danger colour. Wraps, never truncates. */
@Composable
fun StatusLine(status: String, progress: ProgressState?, busy: Boolean, isError: Boolean = false) {
    Column(Modifier.fillMaxWidth().background(Palette.bg)) {
        if (busy) {
            val fraction = progress?.let { if (it.total > 0) it.cur.toFloat() / it.total else 0f } ?: 0f
            LinearProgressIndicator(progress = { fraction }, modifier = Modifier.fillMaxWidth().height(3.dp), color = Palette.accent, trackColor = Palette.border)
        } else {
            HorizontalDivider(color = Palette.border, thickness = 1.dp, modifier = Modifier.padding(top = 2.dp))
        }
        val color = if (isError) Palette.danger else Palette.accent
        Row(Modifier.fillMaxWidth().padding(horizontal = 12.dp, vertical = 6.dp)) {
            Text("> ", style = MaterialTheme.typography.bodySmall, color = color)
            Text(status, style = MaterialTheme.typography.bodySmall, color = color)
        }
    }
}

@Composable
fun NoticeDialog(notice: Notice) {
    AlertDialog(
        onDismissRequest = { RadioService.cancelNotice() },
        containerColor = Palette.panel,
        titleContentColor = Palette.accent2,
        textContentColor = Palette.text,
        title = { Text(notice.title, style = MaterialTheme.typography.titleMedium) },
        text = { Text(notice.text, style = MaterialTheme.typography.bodyMedium) },
        confirmButton = {
            TextButton(onClick = { RadioService.dismissNotice(); notice.onOk?.invoke() }) {
                Text(notice.okLabel, color = Palette.accent)
            }
        },
        dismissButton = if (notice.cancelable) {
            { TextButton(onClick = { RadioService.cancelNotice() }) { Text(Labels.CANCEL, color = Palette.dim) } }
        } else null,
    )
}

@Composable
fun Gap(width: Int = 8) = Spacer(Modifier.width(width.dp))
