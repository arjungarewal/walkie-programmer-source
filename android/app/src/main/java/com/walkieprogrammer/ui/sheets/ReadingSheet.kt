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
import androidx.compose.runtime.remember
import androidx.compose.ui.Modifier
import androidx.compose.ui.text.SpanStyle
import androidx.compose.ui.text.buildAnnotatedString
import androidx.compose.ui.text.font.FontWeight
import androidx.compose.ui.text.withStyle
import androidx.compose.ui.unit.dp
import com.walkieprogrammer.radio.ProgressState
import com.walkieprogrammer.ui.Labels
import com.walkieprogrammer.ui.Texts
import com.walkieprogrammer.ui.theme.Palette
import com.walkieprogrammer.ui.widgets.QuietButton
import com.walkieprogrammer.ui.widgets.Sheet
import com.walkieprogrammer.ui.widgets.SheetTitle

/**
 * While a read runs (Cancel stays enabled throughout, the handshake search included): what was found, three steps with ✓ / ● / ○, a bar, and Cancel (the only way out).
 * [bluetooth]: the read runs over Bluetooth, so the line under the bar does not speak of a cable.
 */
@OptIn(ExperimentalLayoutApi::class)
@Composable
fun ReadingSheet(progress: ProgressState?, onCancel: () -> Unit, bluetooth: Boolean = false) {
    // fold each new report into the view once; no state is written during composition (the holder is a plain field)
    val folded = remember { ViewHolder() }
    val view = remember(progress) { nextReadingView(folded.view, progress).also { folded.view = it } }
    Sheet(onDismiss = {}, dismissible = false) {
        SheetTitle(Texts.READING_TITLE)
        view.found?.let { model ->
            Spacer(Modifier.height(6.dp))
            Text(buildAnnotatedString {
                append(Texts.FOUND_PREFIX)
                withStyle(SpanStyle(fontWeight = FontWeight.Bold, color = Palette.accent)) { append(model) }
                append(".")
            }, style = MaterialTheme.typography.bodyMedium, color = Palette.text)
        }
        Spacer(Modifier.height(10.dp))
        // during the handshake search the step-0 line names the family being tried
        StepLine(view.identifyLine, 0, view.step)
        StepLine(view.readLine, 1, view.step)
        StepLine(Texts.STEP_SAVE, 2, view.step)
        Spacer(Modifier.height(10.dp))
        if (view.searching) {
            LinearProgressIndicator(modifier = Modifier.fillMaxWidth().height(4.dp), color = Palette.accent, trackColor = Palette.border)
        } else {
            LinearProgressIndicator(progress = { view.fraction }, modifier = Modifier.fillMaxWidth().height(4.dp), color = Palette.accent, trackColor = Palette.border)
        }
        Spacer(Modifier.height(10.dp))
        Text(Texts.keepOn(bluetooth), style = MaterialTheme.typography.bodySmall, color = Palette.dim)
        Spacer(Modifier.height(10.dp))
        FlowRow(horizontalArrangement = Arrangement.spacedBy(8.dp, androidx.compose.ui.Alignment.End), modifier = Modifier.fillMaxWidth()) {
            QuietButton(Labels.CANCEL, onClick = onCancel)
        }
    }
}

/** The last folded view, kept across recompositions without being snapshot state. */
private class ViewHolder { var view = ReadingView() }

@Composable
private fun StepLine(text: String, index: Int, active: Int) {
    val (mark, color) = when {
        index < active -> "✓" to Palette.accent
        index == active -> "●" to Palette.text
        else -> "○" to Palette.dim
    }
    Text("$mark $text", style = MaterialTheme.typography.bodyMedium, color = color, modifier = Modifier.padding(vertical = 2.dp))
}
