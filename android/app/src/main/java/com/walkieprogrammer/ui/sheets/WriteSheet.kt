package com.walkieprogrammer.ui.sheets

import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.ExperimentalLayoutApi
import androidx.compose.foundation.layout.FlowRow
import androidx.compose.foundation.layout.Spacer
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.height
import androidx.compose.foundation.layout.padding
import androidx.compose.material3.LinearProgressIndicator
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.Text
import androidx.compose.runtime.Composable
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.remember
import androidx.compose.runtime.setValue
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.unit.dp
import com.walkieprogrammer.model.RadioPage
import com.walkieprogrammer.model.WriteResult
import com.walkieprogrammer.radio.ProgressState
import com.walkieprogrammer.ui.Labels
import com.walkieprogrammer.ui.Texts
import com.walkieprogrammer.ui.radio.usedNumbers
import com.walkieprogrammer.ui.theme.Palette
import com.walkieprogrammer.ui.widgets.NeonButton
import com.walkieprogrammer.ui.widgets.QuietButton
import com.walkieprogrammer.ui.widgets.Sheet
import com.walkieprogrammer.ui.widgets.SheetTitle

/** Where the write of one radio stands (spec 5.5): the question, the running job, the result. */
sealed class WriteFlow {
    abstract val radioId: String
    data class Confirm(override val radioId: String) : WriteFlow()
    data class Running(override val radioId: String) : WriteFlow()
    data class Done(override val radioId: String, val result: WriteResult) : WriteFlow()
}

/**
 * "Plug in <name> and keep it on. The app will: 1 back it up, 2 write N channels, 3 read it back to verify."
 * Cancel and "Write to radio" look alike: neither is the default. Over Bluetooth ([bluetoothDevice], the port's label)
 * the text also names the device the write goes to.
 */
@OptIn(ExperimentalLayoutApi::class)
@Composable
fun WriteConfirmSheet(page: RadioPage, busy: Boolean, onWrite: () -> Unit, onCancel: () -> Unit, bluetoothDevice: String? = null) {
    Sheet(onDismiss = onCancel) {
        SheetTitle(Labels.writeTo(page.name))
        Spacer(Modifier.height(8.dp))
        val n = usedNumbers(page.rows).size
        Text(if (bluetoothDevice != null) Texts.writeConfirmBluetooth(page.name, n, bluetoothDevice) else Texts.writeConfirm(page.name, n),
            style = MaterialTheme.typography.bodyMedium, color = Palette.text)
        Spacer(Modifier.height(14.dp))
        FlowRow(horizontalArrangement = Arrangement.spacedBy(8.dp, Alignment.End), verticalArrangement = Arrangement.spacedBy(4.dp),
            modifier = Modifier.fillMaxWidth()) {
            QuietButton(Labels.CANCEL, onClick = onCancel)
            QuietButton(Labels.WRITE_TO_RADIO, enabled = !busy, onClick = onWrite)
        }
    }
}

/**
 * While the write runs: the three steps with ✓ / ● / ○ and the block count, a bar; Cancel in step 1 only.
 * [bluetooth]: the write runs over Bluetooth, so the line under the bar does not speak of a cable.
 */
@OptIn(ExperimentalLayoutApi::class)
@Composable
fun WritingSheet(name: String, progress: ProgressState?, onCancel: () -> Unit, bluetooth: Boolean = false) {
    var view by remember { mutableStateOf(WriteView()) }
    var last by remember { mutableStateOf<ProgressState?>(null) }
    if (progress != last) {
        view = nextWriteView(view, progress)
        last = progress
    }
    Sheet(onDismiss = {}, dismissible = false) {
        SheetTitle(Texts.writingTitle(name))
        Spacer(Modifier.height(10.dp))
        for (k in 1..3) StepLine(writeStepLine(view, k), k, view.step)
        Spacer(Modifier.height(10.dp))
        LinearProgressIndicator(progress = { view.fraction }, modifier = Modifier.fillMaxWidth().height(4.dp), color = Palette.accent, trackColor = Palette.border)
        Spacer(Modifier.height(10.dp))
        Text(Texts.keepOn(bluetooth), style = MaterialTheme.typography.bodySmall, color = Palette.dim)
        if (writeCancelVisible(view)) {
            Spacer(Modifier.height(10.dp))
            FlowRow(horizontalArrangement = Arrangement.spacedBy(8.dp, Alignment.End), modifier = Modifier.fillMaxWidth()) {
                QuietButton(Labels.CANCEL, onClick = onCancel)
            }
        }
    }
}

/**
 * The result, as the core words it: "Verified: <name> now matches what you sent." with Done, or the mismatch
 * sentence with "Restore previous backup" (only when a before-write backup exists) and Close.
 */
@OptIn(ExperimentalLayoutApi::class)
@Composable
fun WriteResultSheet(result: WriteResult, canRestore: Boolean, busy: Boolean, onRestore: () -> Unit, onClose: () -> Unit) {
    Sheet(onDismiss = onClose) {
        SheetTitle(Texts.WRITE_RESULT_TITLE)
        Spacer(Modifier.height(8.dp))
        Text(result.banner, style = MaterialTheme.typography.bodyMedium, color = if (result.ok) Palette.accent else Palette.warn)
        Spacer(Modifier.height(14.dp))
        FlowRow(horizontalArrangement = Arrangement.spacedBy(8.dp, Alignment.End), verticalArrangement = Arrangement.spacedBy(4.dp),
            modifier = Modifier.fillMaxWidth()) {
            if (result.ok) {
                NeonButton(Labels.DONE, onClick = onClose)
            } else {
                QuietButton(Labels.CLOSE, onClick = onClose)
                if (canRestore) NeonButton(Labels.RESTORE_PREVIOUS, enabled = !busy, onClick = onRestore)
            }
        }
    }
}

@Composable
private fun StepLine(text: String, index: Int, active: Int) {
    val (mark, color) = when {
        index < active -> "✓" to Palette.accent
        index == active -> "●" to Palette.text
        else -> "○" to Palette.dim
    }
    Text("$mark $text", style = MaterialTheme.typography.bodyMedium, color = color, modifier = Modifier.padding(vertical = 2.dp))
}
