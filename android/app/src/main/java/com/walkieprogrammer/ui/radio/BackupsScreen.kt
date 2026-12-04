package com.walkieprogrammer.ui.radio

import androidx.activity.compose.BackHandler
import androidx.compose.foundation.background
import androidx.compose.foundation.border
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.ExperimentalLayoutApi
import androidx.compose.foundation.layout.FlowRow
import androidx.compose.foundation.layout.Row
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
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.remember
import androidx.compose.runtime.rememberCoroutineScope
import androidx.compose.runtime.setValue
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.platform.LocalContext
import androidx.compose.ui.unit.dp
import com.walkieprogrammer.files.SafFiles
import com.walkieprogrammer.model.BackupEntry
import com.walkieprogrammer.model.RadioPage
import com.walkieprogrammer.radio.RadioService
import com.walkieprogrammer.radio.UiState
import com.walkieprogrammer.ui.Labels
import com.walkieprogrammer.ui.Texts
import com.walkieprogrammer.ui.dialogs.ConfirmDialog
import com.walkieprogrammer.ui.theme.Palette
import com.walkieprogrammer.ui.widgets.BackArrow
import com.walkieprogrammer.ui.widgets.NeonButton
import com.walkieprogrammer.ui.widgets.QuietButton
import kotlinx.coroutines.CancellationException
import kotlinx.coroutines.launch

/**
 * A radio's backups (spec 5.7), newest first: "<time> · read / before write / received", then "N channels" and
 * "same as <time>". Restore makes it the radio's channels (nothing is written) and returns to the page; Share sends
 * it as a .walkie file; Delete asks first.
 */
@OptIn(ExperimentalLayoutApi::class)
@Composable
fun BackupsScreen(state: UiState, page: RadioPage, onBack: () -> Unit) {
    val context = LocalContext.current
    val scope = rememberCoroutineScope()
    var deleting by remember { mutableStateOf<BackupEntry?>(null) }
    var restoring by remember { mutableStateOf<BackupEntry?>(null) }
    val busy = state.busy
    BackHandler(onBack = onBack)

    fun share(b: BackupEntry) = scope.launch {
        try {
            val file = RadioService.shareBackup(page.id, b.path)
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

    Column(Modifier.fillMaxSize().padding(horizontal = 14.dp)) {
        Row(Modifier.fillMaxWidth().padding(top = 8.dp), verticalAlignment = Alignment.CenterVertically) {
            BackArrow(onBack)
            Text(Texts.backupsTitle(page.name), style = MaterialTheme.typography.titleLarge, color = Palette.text, modifier = Modifier.weight(1f))
        }
        Text(Texts.BACKUPS_HINT, style = MaterialTheme.typography.bodySmall, color = Palette.dim)
        Spacer(Modifier.height(8.dp))
        if (page.backups.isEmpty()) {
            Text(Texts.NO_BACKUPS, style = MaterialTheme.typography.bodyMedium, color = Palette.dim)
        }
        LazyColumn(Modifier.weight(1f).fillMaxWidth(), verticalArrangement = Arrangement.spacedBy(6.dp)) {
            items(page.backups, key = { it.path }) { b ->
                Column(
                    Modifier
                        .fillMaxWidth()
                        .background(Palette.panel, RoundedCornerShape(12.dp))
                        .border(1.dp, Palette.border, RoundedCornerShape(12.dp))
                        .padding(horizontal = 12.dp, vertical = 10.dp),
                ) {
                    Text(Texts.backupLine(b.time_text, b.kind), style = MaterialTheme.typography.bodyLarge, color = Palette.text)
                    Text(Texts.backupMeta(b.channels, b.same_as_text), style = MaterialTheme.typography.labelMedium, color = Palette.dim)
                    Spacer(Modifier.height(6.dp))
                    FlowRow(horizontalArrangement = Arrangement.spacedBy(8.dp), verticalArrangement = Arrangement.spacedBy(4.dp)) {
                        NeonButton(Labels.RESTORE, enabled = !busy) {
                            if (restoreNeedsConfirm(page.state)) restoring = b else RadioService.restoreBackup(page.id, b.path, onDone = onBack)
                        }
                        QuietButton(Labels.SHARE, enabled = !busy) { share(b) }
                        val only = backupDelete(page, b.path) == BackupDelete.ONLY
                        NeonButton(Labels.DELETE, enabled = !busy && !only, danger = true) { deleting = b }
                    }
                    if (backupDelete(page, b.path) == BackupDelete.ONLY) {
                        Text(Texts.onlyCopy(page.name), style = MaterialTheme.typography.labelMedium, color = Palette.dim, modifier = Modifier.padding(top = 4.dp))
                    }
                }
            }
            item { Spacer(Modifier.height(8.dp)) }
        }
    }

    restoring?.let { b ->
        ConfirmDialog(Texts.RESTORE_TITLE, Texts.restoreConfirm(b.time_text, page.name), yes = Labels.RESTORE, danger = true,
            yesEnabled = !busy, onNo = { restoring = null },
            onYes = { restoring = null; RadioService.restoreBackup(page.id, b.path, onDone = onBack) })
    }
    deleting?.let { b ->
        val text = if (backupDelete(page, b.path) == BackupDelete.NEWEST_OF_CLEAN) Texts.deleteNewestText(page.name)
            else Texts.deleteBackupText(b.time_text, b.kind)
        ConfirmDialog(Texts.DELETE_BACKUP_TITLE, text, yes = Labels.DELETE, danger = true,
            yesEnabled = !busy, onNo = { deleting = null }, onYes = { deleting = null; RadioService.deleteBackup(page.id, b.path) })
    }
}
