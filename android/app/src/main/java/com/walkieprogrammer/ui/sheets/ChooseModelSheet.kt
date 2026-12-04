package com.walkieprogrammer.ui.sheets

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
import androidx.compose.foundation.layout.width
import androidx.compose.foundation.rememberScrollState
import androidx.compose.foundation.selection.selectable
import androidx.compose.foundation.verticalScroll
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.RadioButton
import androidx.compose.material3.RadioButtonDefaults
import androidx.compose.material3.Text
import androidx.compose.runtime.Composable
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.saveable.rememberSaveable
import androidx.compose.runtime.setValue
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.semantics.Role
import androidx.compose.ui.unit.dp
import com.walkieprogrammer.radio.ModelChoice
import com.walkieprogrammer.ui.Labels
import com.walkieprogrammer.ui.theme.Palette
import com.walkieprogrammer.ui.widgets.NeonButton
import com.walkieprogrammer.ui.widgets.QuietButton
import com.walkieprogrammer.ui.widgets.Sheet
import com.walkieprogrammer.ui.widgets.SheetTitle

/**
 * "Which model?": the question as Python asked it, one radio button per model (shown without "CHIRP: "), the
 * preferred one preselected. [onRead] gets the full picker name; nothing is filed until that read succeeds.
 */
@OptIn(ExperimentalLayoutApi::class)
@Composable
fun ChooseModelSheet(choice: ModelChoice, busy: Boolean, onRead: (String) -> Unit, onCancel: () -> Unit) {
    // kept across rotation (a String is saveable); a new question starts from its own preferred model
    var selected by rememberSaveable(choice) { mutableStateOf(initialModel(choice)) }
    Sheet(onDismiss = onCancel) {
        SheetTitle(choice.question)
        Spacer(Modifier.height(8.dp))
        Column(Modifier.heightIn(max = 360.dp).verticalScroll(rememberScrollState())) {
            choice.models.forEach { m ->
                Row(
                    Modifier.fillMaxWidth()
                        .selectable(selected = selected == m, enabled = !busy, role = Role.RadioButton, onClick = { selected = m })
                        .padding(vertical = 4.dp),
                    verticalAlignment = Alignment.CenterVertically,
                ) {
                    RadioButton(selected = selected == m, onClick = null, enabled = !busy,
                        colors = RadioButtonDefaults.colors(selectedColor = Palette.accent, unselectedColor = Palette.dim))
                    Spacer(Modifier.width(8.dp))
                    Text(modelDisplayName(m), style = MaterialTheme.typography.bodyMedium, color = Palette.text)
                }
            }
        }
        Spacer(Modifier.height(14.dp))
        FlowRow(horizontalArrangement = Arrangement.spacedBy(8.dp, Alignment.End), modifier = Modifier.fillMaxWidth()) {
            QuietButton(Labels.CANCEL, onClick = onCancel)
            NeonButton(Labels.READ_WITH_MODEL, enabled = !busy && selected.isNotEmpty(), onClick = { onRead(selected) })
        }
    }
}
