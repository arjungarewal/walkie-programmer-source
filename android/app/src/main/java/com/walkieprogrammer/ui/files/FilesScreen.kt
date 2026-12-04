package com.walkieprogrammer.ui.files

import android.net.Uri
import androidx.activity.compose.rememberLauncherForActivityResult
import androidx.activity.result.contract.ActivityResultContracts
import androidx.compose.foundation.background
import androidx.compose.foundation.border
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.ColumnScope
import androidx.compose.foundation.layout.ExperimentalLayoutApi
import androidx.compose.foundation.layout.FlowRow
import androidx.compose.foundation.layout.Spacer
import androidx.compose.foundation.layout.fillMaxSize
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.height
import androidx.compose.foundation.layout.heightIn
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.lazy.LazyColumn
import androidx.compose.foundation.lazy.items
import androidx.compose.foundation.rememberScrollState
import androidx.compose.foundation.shape.RoundedCornerShape
import androidx.compose.foundation.verticalScroll
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.Text
import androidx.compose.runtime.Composable
import androidx.compose.runtime.LaunchedEffect
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableIntStateOf
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.remember
import androidx.compose.runtime.rememberCoroutineScope
import androidx.compose.runtime.saveable.rememberSaveable
import androidx.compose.runtime.setValue
import androidx.compose.ui.Modifier
import androidx.compose.ui.platform.LocalContext
import androidx.compose.ui.unit.dp
import com.walkieprogrammer.files.SafFiles
import com.walkieprogrammer.model.FileEntry
import com.walkieprogrammer.model.ImportResult
import com.walkieprogrammer.model.OtherBackup
import com.walkieprogrammer.model.RadioPage
import com.walkieprogrammer.model.RadioSummary
import com.walkieprogrammer.model.SavedFile
import com.walkieprogrammer.radio.RadioService
import com.walkieprogrammer.radio.UiState
import com.walkieprogrammer.ui.Labels
import com.walkieprogrammer.ui.Texts
import com.walkieprogrammer.ui.dialogs.ConfirmDialog
import com.walkieprogrammer.ui.dialogs.DialogButtons
import com.walkieprogrammer.ui.dialogs.WalkieDialog
import com.walkieprogrammer.ui.home.cardLines
import com.walkieprogrammer.ui.plans.PlansScreen
import com.walkieprogrammer.ui.radio.Failure
import com.walkieprogrammer.ui.radio.classify
import com.walkieprogrammer.ui.sheets.PlanLoadRequest
import com.walkieprogrammer.ui.theme.Palette
import com.walkieprogrammer.ui.widgets.NeonButton
import com.walkieprogrammer.ui.widgets.QuietButton
import com.walkieprogrammer.ui.widgets.SelectedButton
import com.walkieprogrammer.ui.widgets.RadioCard
import com.walkieprogrammer.ui.widgets.Sheet
import com.walkieprogrammer.ui.widgets.SheetTitle
import kotlinx.coroutines.CancellationException
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.launch
import kotlinx.coroutines.withContext
import java.io.File

/** The app's own data folders still listed as files (spec 5.8), with their one-line explanations. */
private val APP_KINDS = listOf(
    Triple("logs", Labels.SERIAL_LOGS, Texts.LOGS_HINT),
    Triple("traces", Labels.TRACES, Texts.TRACES_HINT),
    Triple("lab_drivers", Labels.LAB_DRIVERS, Texts.LAB_DRIVERS_HINT),
)

/** What the four Save buttons write, with the file name suggested to the system's save dialog. */
private enum class SaveKind(val mime: String, val ext: String) {
    PROJECT("application/json", "json"), BIN("application/octet-stream", "bin"), IMG("application/octet-stream", "img"), CSV("text/csv", "csv")
}

/** A CSV picked for import: first the radio, then the core's preview. */
private data class CsvImport(val file: File, val radio: RadioSummary? = null, val preview: ImportResult? = null)

/**
 * Files (spec 5.8 and 5.13), one scrolling list of sections: Open a backup or file; Channel plans (opens the Plans
 * screen in place); Save from the open radio; Find
 * saved radios (a folder the user grants once); Other backups (unassigned reads and old flat backups); then the
 * serial logs, traces and Lab drivers. Everything that changes something is disabled while a job runs, and a query
 * refused as busy shows "Busy: <label>" on the status line.
 */
@OptIn(ExperimentalLayoutApi::class)
@Composable
fun FilesScreen(state: UiState, onLoadPlan: (PlanLoadRequest) -> Unit) {
    var showPlans by rememberSaveable { mutableStateOf(false) }
    if (showPlans) {
        PlansScreen(state, onBack = { showPlans = false }, onLoadPlan = onLoadPlan)
        return
    }
    val context = LocalContext.current
    val scope = rememberCoroutineScope()
    val busy = state.busy || !state.ready
    val page = state.page?.takeIf { state.openRadioId != null }

    var csv by remember { mutableStateOf<CsvImport?>(null) }
    var tree by remember { mutableStateOf(SafFiles.savedTree(context)) }
    var treeName by remember(tree) { mutableStateOf(tree?.let { runCatching { SafFiles.treeName(context, it) }.getOrNull() }.orEmpty()) }
    var copies by remember { mutableStateOf<List<File>>(emptyList()) }
    var saved by remember { mutableStateOf<List<SavedFile>?>(null) }
    var searching by remember { mutableStateOf(false) }
    var others by remember { mutableStateOf<List<OtherBackup>>(emptyList()) }
    var othersKey by remember { mutableIntStateOf(0) }
    var adopting by remember { mutableStateOf<OtherBackup?>(null) }
    var deletingOther by remember { mutableStateOf<OtherBackup?>(null) }
    var kind by remember { mutableStateOf(APP_KINDS.first().first) }
    var entries by remember { mutableStateOf<List<FileEntry>>(emptyList()) }
    var filesKey by remember { mutableIntStateOf(0) }
    var deletingFile by remember { mutableStateOf<FileEntry?>(null) }

    /** A query or save that failed: `busy` is a status line, anything else the service's error sheet. */
    fun failed(e: Exception) {
        when (val f = classify(e)) {
            is Failure.Busy -> RadioService.setStatus(f.message)
            else -> RadioService.presentFailure(e)
        }
    }

    fun guarded(block: suspend () -> Unit) = scope.launch {
        try { block() } catch (e: CancellationException) { throw e } catch (e: Exception) { failed(e) }
    }

    // ---------------------------------------------------------------- open
    val openDoc = rememberLauncherForActivityResult(ActivityResultContracts.OpenDocument()) { uri ->
        uri ?: return@rememberLauncherForActivityResult
        guarded {
            val file = withContext(Dispatchers.IO) { SafFiles.importToCache(context, uri) }
            val head = withContext(Dispatchers.IO) { file.inputStream().use { i -> ByteArray(4).let { b -> b.copyOf(i.read(b).coerceAtLeast(0)) } } }
            when (openRoute(file.name, head)) {
                OpenRoute.PACKAGE -> RadioService.importPackage(file)
                OpenRoute.CSV -> if (state.radios.isEmpty()) RadioService.setStatus(Texts.CSV_NO_RADIOS) else csv = CsvImport(file)
                OpenRoute.FILE -> RadioService.openFile(file)
            }
        }
    }

    // ---------------------------------------------------------------- save from the open radio
    var saving by remember { mutableStateOf<SaveKind?>(null) }
    fun save(kindToSave: SaveKind, radio: RadioPage, uri: Uri) = guarded {
        val name = withContext(Dispatchers.IO) { SafFiles.displayName(context, uri, "${radio.name}.${kindToSave.ext}") }
        val scratch = SafFiles.exportScratch(context, "save.${kindToSave.ext}")
        val n = when (kindToSave) {
            SaveKind.PROJECT -> RadioService.saveProject(radio.id, scratch)
            SaveKind.BIN -> RadioService.saveBin(radio.id, scratch)
            SaveKind.IMG -> RadioService.saveImg(radio.id, scratch)
            SaveKind.CSV -> RadioService.exportCsv(radio.id, scratch)
        }
        withContext(Dispatchers.IO) { SafFiles.copyToDocument(context, scratch, uri); scratch.delete() }
        RadioService.setStatus(if (kindToSave == SaveKind.CSV) Texts.exported(n, name) else Texts.saved(name))
    }
    val saveLaunchers = SaveKind.entries.associateWith { k ->
        rememberLauncherForActivityResult(ActivityResultContracts.CreateDocument(k.mime)) { uri ->
            val radio = page
            if (uri != null && radio != null) save(k, radio, uri)
            saving = null
        }
    }

    // ---------------------------------------------------------------- find saved radios
    fun search(folder: Uri) {
        if (state.busy) { RadioService.busyText()?.let(RadioService::setStatus); return }
        searching = true
        guarded {
            try {
                val files = withContext(Dispatchers.IO) { SafFiles.walkWalkieFiles(context, folder) }
                copies = files
                saved = RadioService.findSaved(files)
            } catch (_: SecurityException) {
                // the folder's grant was revoked (Settings, or the folder is gone): back to "Choose a folder"
                SafFiles.forgetTree(context)
                tree = null
                copies = emptyList()
                saved = null
            } finally {
                searching = false
            }
        }
    }
    val pickTree = rememberLauncherForActivityResult(ActivityResultContracts.OpenDocumentTree()) { uri ->
        uri ?: return@rememberLauncherForActivityResult
        try {
            SafFiles.keepTree(context, uri)
            tree = uri
            search(uri)
        } catch (e: Exception) {
            failed(e)
        }
    }
    // first visit with a folder already granted: search it once
    LaunchedEffect(tree, state.ready) { val t = tree; if (t != null && saved == null && state.ready && !state.busy) search(t) }
    // after an import the "already in your radios" marks change: describe the same copies again (no new walk)
    LaunchedEffect(state.radios) {
        if (copies.isNotEmpty() && !state.busy) try { saved = RadioService.findSaved(copies) } catch (_: Exception) { }
    }

    // ---------------------------------------------------------------- other backups and app files
    LaunchedEffect(state.radios, state.busy, state.ready, othersKey) {
        if (state.ready && !state.busy) others = try { RadioService.otherBackups() } catch (_: Exception) { others }
    }
    // the list changes when the user picks another list, presses Refresh or deletes a file; not on every status change
    LaunchedEffect(kind, filesKey, state.ready) {
        if (state.ready) entries = try { withContext(Dispatchers.IO) { RadioService.api.listFiles(kind) } } catch (_: Exception) { emptyList() }
    }

    LazyColumn(Modifier.fillMaxSize().padding(horizontal = 14.dp), verticalArrangement = Arrangement.spacedBy(6.dp)) {
        item { SectionTitle(Texts.FILES_OPEN) }
        item {
            Note(Texts.OPEN_HINT)
            Spacer(Modifier.height(4.dp))
            FlowRow { NeonButton(Labels.OPEN_FILE, enabled = !busy) { openDoc.launch(arrayOf("*/*")) } }
        }

        item { SectionTitle(Texts.PLANS_SECTION) }
        item {
            Note(Texts.PLANS_INTRO)
            Spacer(Modifier.height(4.dp))
            FlowRow { QuietButton(Labels.PLANS) { showPlans = true } }
        }

        item { SectionTitle(page?.let { Texts.saveFrom(it.name) } ?: Texts.SAVE_FROM_NONE) }
        item {
            Note(page?.let { Texts.saveHint(it.name) } ?: Texts.OPEN_RADIO_FIRST)
            Spacer(Modifier.height(4.dp))
            FlowRow(horizontalArrangement = Arrangement.spacedBy(8.dp), verticalArrangement = Arrangement.spacedBy(4.dp)) {
                listOf(SaveKind.PROJECT to Labels.SAVE_PROJECT, SaveKind.BIN to Labels.SAVE_BIN, SaveKind.IMG to Labels.SAVE_IMG,
                    SaveKind.CSV to Labels.EXPORT_CSV).forEach { (k, label) ->
                    QuietButton(label, enabled = page != null && !busy && saving == null) {
                        val radio = page ?: return@QuietButton
                        saving = k
                        saveLaunchers.getValue(k).launch("${radio.name}.${k.ext}")
                    }
                }
            }
        }

        item { SectionTitle(Texts.FIND_SAVED) }
        item {
            Note(Texts.FIND_HINT)
            val t = tree
            if (t == null) Note(Texts.FIND_FIRST) else Note(Texts.folderLine(treeName), Palette.text)
            Spacer(Modifier.height(4.dp))
            FlowRow(horizontalArrangement = Arrangement.spacedBy(8.dp), verticalArrangement = Arrangement.spacedBy(4.dp)) {
                if (t == null) {
                    NeonButton(Labels.CHOOSE_FOLDER, enabled = !busy) { pickTree.launch(SafFiles.downloadsUri()) }
                } else {
                    QuietButton(Labels.SEARCH_AGAIN, enabled = !busy && !searching) { search(t) }
                    QuietButton(Labels.CHANGE_FOLDER, enabled = !busy && !searching) { pickTree.launch(t) }
                }
            }
            if (searching) Note(Texts.SEARCHING, Palette.accent)
            else if (t != null && saved?.isEmpty() == true) Note(Texts.NO_SAVED)
        }
        items(saved.orEmpty(), key = { "saved:" + it.path }) { f ->
            Card {
                Text(Texts.savedLine(f.name, f.model), style = MaterialTheme.typography.bodyLarge, color = Palette.text)
                Text(File(f.path).name, style = MaterialTheme.typography.labelMedium, color = Palette.dim)
                Spacer(Modifier.height(4.dp))
                if (f.already) {
                    Text(Texts.ALREADY_IN_RADIOS, style = MaterialTheme.typography.labelMedium, color = Palette.accent2)
                } else {
                    FlowRow {
                        NeonButton(Labels.IMPORT, enabled = !busy) {
                            val file = File(f.path)
                            if (f.kind == "walkie") RadioService.importPackage(file) else RadioService.openFile(file)
                        }
                    }
                }
            }
        }

        item { SectionTitle(Texts.OTHER_BACKUPS) }
        item { Note(if (others.isEmpty()) Texts.NO_OTHER else Texts.OTHER_HINT) }
        items(others, key = { "other:" + it.path }) { o ->
            val targets = radiosOfModel(state.radios, o.model)
            Card {
                Text(Texts.otherLine(Texts.otherTitle(o.kind, o.name), o.model), style = MaterialTheme.typography.bodyLarge, color = Palette.text)
                Text(o.time_text, style = MaterialTheme.typography.labelMedium, color = Palette.dim)
                Spacer(Modifier.height(4.dp))
                FlowRow(horizontalArrangement = Arrangement.spacedBy(8.dp), verticalArrangement = Arrangement.spacedBy(4.dp)) {
                    NeonButton(Labels.ADD_TO_RADIO, enabled = !busy && targets.isNotEmpty()) { adopting = o }
                    NeonButton(Labels.DELETE, enabled = !busy, danger = true) { deletingOther = o }
                }
                if (targets.isEmpty()) Note(Texts.noRadioOfModel(o.model))
            }
        }

        item { SectionTitle(Texts.APP_FILES) }
        item {
            FlowRow(horizontalArrangement = Arrangement.spacedBy(8.dp), verticalArrangement = Arrangement.spacedBy(4.dp)) {
                APP_KINDS.forEach { (k, label, _) -> if (k == kind) SelectedButton(label) else QuietButton(label) { kind = k } }
                QuietButton(Labels.REFRESH) { filesKey++ }
            }
            Note(APP_KINDS.first { it.first == kind }.third)
            if (entries.isEmpty()) Note(Texts.NO_FILES)
        }
        items(entries, key = { "file:" + it.path }) { f ->
            Card {
                // a long file name wraps; it is never cut
                Text(f.name, style = MaterialTheme.typography.bodyMedium, color = Palette.text)
                Text(Texts.fileMeta(plainSize(f.size), plainTime(f.modified)), style = MaterialTheme.typography.labelMedium, color = Palette.dim)
                Spacer(Modifier.height(4.dp))
                FlowRow(horizontalArrangement = Arrangement.spacedBy(8.dp), verticalArrangement = Arrangement.spacedBy(4.dp)) {
                    QuietButton(Labels.SHARE) { SafFiles.share(context, File(f.path), SafFiles.mimeFor(f.name)) }
                    NeonButton(Labels.DELETE, enabled = !busy, danger = true) { deletingFile = f }
                }
            }
        }
        item { Spacer(Modifier.height(12.dp)) }
    }

    // ---------------------------------------------------------------- sheets and dialogs
    csv?.let { c ->
        val radio = c.radio
        val preview = c.preview
        if (radio == null) {
            RadioPickSheet(Texts.CSV_INTO, Texts.csvFrom(c.file.name), state.radios, busy, onDismiss = { csv = null }) { r ->
                guarded { csv = c.copy(radio = r, preview = RadioService.importCsv(r.id, c.file, preview = true)) }
            }
        } else if (preview != null) {
            CsvPreviewDialog(radio, preview, busy, onCancel = { csv = null }) {
                csv = null
                guarded {
                    val res = RadioService.importCsv(radio.id, c.file, preview = false)
                    RadioService.setStatus(Texts.csvImported(res.count, radio.name))
                    RadioService.openRadio(radio.id)
                }
            }
        }
    }
    adopting?.let { o ->
        RadioPickSheet(Texts.ADD_TO_TITLE, Texts.onlyYour(o.model), radiosOfModel(state.radios, o.model), busy, onDismiss = { adopting = null }) { r ->
            adopting = null
            RadioService.adoptOther(o.path, r.id) { othersKey++ }
        }
    }
    deletingOther?.let { o ->
        ConfirmDialog(Texts.DELETE_OTHER_TITLE, Texts.deleteOtherText(o.time_text), yes = Labels.DELETE, danger = true, yesEnabled = !busy,
            onNo = { deletingOther = null }, onYes = { deletingOther = null; RadioService.deleteOther(o.path) { othersKey++ } })
    }
    deletingFile?.let { f ->
        ConfirmDialog(Texts.DELETE_FILE_TITLE, Texts.deleteFileText(f.name), yes = Labels.DELETE, danger = true, yesEnabled = !busy,
            onNo = { deletingFile = null },
            onYes = {
                deletingFile = null
                guarded {
                    withContext(Dispatchers.IO) { RadioService.api.deleteFile(f.path) }
                    filesKey++
                    if (f.path.contains("lab_drivers")) RadioService.refreshModelsAsync()
                }
            })
    }
}

@Composable
private fun SectionTitle(text: String) =
    Text(text, style = MaterialTheme.typography.titleMedium, color = Palette.accent2, modifier = Modifier.padding(top = 12.dp))

@Composable
private fun Note(text: String, color: androidx.compose.ui.graphics.Color = Palette.dim) =
    Text(text, style = MaterialTheme.typography.bodySmall, color = color, modifier = Modifier.padding(vertical = 2.dp))

@Composable
private fun Card(content: @Composable ColumnScope.() -> Unit) = Column(
    Modifier
        .fillMaxWidth()
        .background(Palette.panel, RoundedCornerShape(12.dp))
        .border(1.dp, Palette.border, RoundedCornerShape(12.dp))
        .padding(horizontal = 12.dp, vertical = 10.dp),
    content = content,
)

/** Pick one of [radios] (CSV import target, or the radio an other backup is given to). */
@Composable
private fun RadioPickSheet(title: String, subtitle: String, radios: List<RadioSummary>, busy: Boolean, onDismiss: () -> Unit, onPick: (RadioSummary) -> Unit) {
    Sheet(onDismiss = onDismiss) {
        SheetTitle(title)
        Text(subtitle, style = MaterialTheme.typography.bodySmall, color = Palette.dim, modifier = Modifier.padding(vertical = 4.dp))
        Column(Modifier.heightIn(max = 420.dp).verticalScroll(rememberScrollState()), verticalArrangement = Arrangement.spacedBy(6.dp)) {
            radios.forEach { r ->
                val (modelLine, readLine) = cardLines(r)
                RadioCard(r.name, modelLine, readLine, Texts.stateWord(r.state), enabled = !busy) { onPick(r) }
            }
        }
        Spacer(Modifier.height(8.dp))
        DialogButtons(Labels.CANCEL to onDismiss)
    }
}

/** The core's preview of a CSV import: how many channels land where, and its notes exactly as received. */
@Composable
private fun CsvPreviewDialog(radio: RadioSummary, preview: ImportResult, busy: Boolean, onCancel: () -> Unit, onApply: () -> Unit) {
    WalkieDialog(Texts.CSV_TITLE, onDismiss = onCancel, buttons = {
        DialogButtons(Labels.CANCEL to onCancel, Labels.IMPORT to onApply, primary = Labels.IMPORT,
            disabled = if (busy || preview.count == 0) setOf(Labels.IMPORT) else emptySet())
    }) {
        Text(if (preview.count == 0) Texts.CSV_NOTHING else Texts.csvPreview(preview.count, preview.first, radio.name),
            style = MaterialTheme.typography.bodyMedium)
        preview.notes.forEach { n -> Note(n) }
    }
}
