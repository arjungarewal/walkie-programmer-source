package com.walkieprogrammer.ui.dialogs

import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.ExperimentalLayoutApi
import androidx.compose.foundation.layout.FlowRow
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.Spacer
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.height
import androidx.compose.foundation.layout.heightIn
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.rememberScrollState
import androidx.compose.foundation.verticalScroll
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.Surface
import androidx.compose.material3.Text
import androidx.compose.runtime.Composable
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.graphics.Color
import androidx.compose.ui.unit.dp
import androidx.compose.ui.window.Dialog
import androidx.compose.ui.window.DialogProperties
import com.walkieprogrammer.radio.RadioService
import com.walkieprogrammer.ui.Labels
import com.walkieprogrammer.ui.radio.Failure
import com.walkieprogrammer.ui.radio.classify
import com.walkieprogrammer.ui.theme.Palette
import com.walkieprogrammer.ui.widgets.NeonButton
import com.walkieprogrammer.ui.widgets.QuietButton
import kotlinx.coroutines.CancellationException

/** A Toplevel in the Windows app: panel background, cyan title, scrollable body, buttons bottom-right. */
@Composable
fun WalkieDialog(
    title: String,
    onDismiss: () -> Unit,
    buttons: @Composable () -> Unit,
    content: @Composable () -> Unit,
) {
    Dialog(onDismissRequest = onDismiss, properties = DialogProperties(usePlatformDefaultWidth = false)) {
        Surface(color = Palette.panel, contentColor = Palette.text, modifier = Modifier.fillMaxWidth(0.94f).padding(vertical = 24.dp)) {
            Column(Modifier.padding(16.dp)) {
                Text(title, style = MaterialTheme.typography.titleMedium, color = Palette.accent2)
                Spacer(Modifier.height(10.dp))
                Column(Modifier.weight(1f, fill = false).heightIn(max = 560.dp).verticalScroll(rememberScrollState())) { content() }
                Spacer(Modifier.height(12.dp))
                Row(Modifier.fillMaxWidth(), horizontalArrangement = Arrangement.End) { buttons() }
            }
        }
    }
}

/** The dialog's buttons; they wrap onto a second line rather than squeeze a label. */
@OptIn(ExperimentalLayoutApi::class)
@Composable
fun DialogButtons(
    vararg actions: Pair<String, () -> Unit>,
    primary: String? = null,
    danger: Set<String> = emptySet(),
    disabled: Set<String> = emptySet(),
) {
    FlowRow(horizontalArrangement = Arrangement.spacedBy(8.dp, Alignment.End), verticalArrangement = Arrangement.spacedBy(4.dp)) {
        actions.forEach { (label, onClick) ->
            val enabled = label !in disabled
            if (label == primary || label in danger) NeonButton(label, enabled = enabled, danger = label in danger, onClick = onClick)
            else QuietButton(label, enabled = enabled, onClick = onClick)
        }
    }
}

/**
 * Run an editing call from a dialog. A field error (`invalid_channel`) goes to [onField] (shown under the field as
 * received); `busy` goes to the status line and [onBusy] (the dialog stays open); anything else closes the dialog
 * ([onClose]) and is shown by the service's error sheet.
 */
suspend fun guarded(onField: (String) -> Unit, onBusy: (String) -> Unit, onClose: () -> Unit, block: suspend () -> Unit) {
    try {
        block()
    } catch (e: CancellationException) {
        throw e
    } catch (e: Exception) {
        when (val f = classify(e)) {
            is Failure.Field -> onField(f.message)
            is Failure.Busy -> { RadioService.setStatus(f.message); onBusy(f.message) }
            Failure.Elsewhere -> { onClose(); RadioService.presentFailure(e) }
        }
    }
}

@Composable
fun ErrorText(text: String?) {
    if (!text.isNullOrBlank()) {
        Text(text, color = Palette.danger, style = MaterialTheme.typography.bodySmall, modifier = Modifier.padding(top = 6.dp))
    }
}

@Composable
fun Note(text: String, color: Color = Palette.dim) {
    Text(text, color = color, style = MaterialTheme.typography.bodySmall, modifier = Modifier.padding(vertical = 2.dp))
}

/** Yes/No confirmation; [extra] goes under the text (the Delete radio checkbox). */
@Composable
fun ConfirmDialog(
    title: String,
    text: String,
    yes: String = "Yes",
    danger: Boolean = false,
    yesEnabled: Boolean = true,
    onYes: () -> Unit,
    onNo: () -> Unit,
    extra: @Composable () -> Unit = {},
) {
    WalkieDialog(title, onDismiss = onNo, buttons = {
        DialogButtons(Labels.CANCEL to onNo, yes to onYes, primary = yes, danger = if (danger) setOf(yes) else emptySet(),
            disabled = if (yesEnabled) emptySet() else setOf(yes))
    }) {
        Text(text, style = MaterialTheme.typography.bodyMedium)
        extra()
    }
}
