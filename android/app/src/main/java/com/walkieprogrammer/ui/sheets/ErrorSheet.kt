package com.walkieprogrammer.ui.sheets

import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.ExperimentalLayoutApi
import androidx.compose.foundation.layout.FlowRow
import androidx.compose.foundation.layout.Spacer
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.height
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.Text
import androidx.compose.runtime.Composable
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.unit.dp
import com.walkieprogrammer.radio.UserFacingError
import com.walkieprogrammer.ui.Labels
import com.walkieprogrammer.ui.theme.Palette
import com.walkieprogrammer.ui.widgets.NeonButton
import com.walkieprogrammer.ui.widgets.QuietButton
import com.walkieprogrammer.ui.widgets.Sheet
import com.walkieprogrammer.ui.widgets.SheetTitle

/** An error: title = the message's first sentence, body = the rest (Python's text as received), then the next steps. */
@OptIn(ExperimentalLayoutApi::class)
@Composable
fun ErrorSheet(error: UserFacingError, onTryAgain: () -> Unit, onChooseModel: () -> Unit, onClose: () -> Unit) {
    Sheet(onDismiss = onClose) {
        SheetTitle(error.title)
        if (error.body.isNotEmpty()) {
            Spacer(Modifier.height(8.dp))
            Text(error.body, style = MaterialTheme.typography.bodyMedium, color = Palette.text)
        }
        Spacer(Modifier.height(14.dp))
        // reversed so the primary button sits at the right end, as in the mockups
        FlowRow(horizontalArrangement = Arrangement.spacedBy(8.dp, Alignment.End), verticalArrangement = Arrangement.spacedBy(4.dp), modifier = Modifier.fillMaxWidth()) {
            val buttons = errorSheetButtons(error)
            buttons.asReversed().forEach { label ->
                val primary = label == buttons.first() && label != Labels.CLOSE
                val onClick = when (label) {
                    Labels.TRY_AGAIN -> onTryAgain
                    Labels.CHOOSE_MODEL -> onChooseModel
                    else -> onClose
                }
                if (primary) NeonButton(label, onClick = onClick) else QuietButton(label, onClick = onClick)
            }
        }
    }
}
