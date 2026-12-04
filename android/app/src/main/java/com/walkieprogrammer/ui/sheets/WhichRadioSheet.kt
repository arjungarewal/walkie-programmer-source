package com.walkieprogrammer.ui.sheets

import androidx.compose.foundation.background
import androidx.compose.foundation.border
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
import androidx.compose.foundation.selection.selectable
import androidx.compose.foundation.shape.RoundedCornerShape
import androidx.compose.foundation.verticalScroll
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.RadioButton
import androidx.compose.material3.RadioButtonDefaults
import androidx.compose.material3.Text
import androidx.compose.runtime.Composable
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.semantics.Role
import androidx.compose.ui.unit.dp
import com.walkieprogrammer.model.Candidate
import com.walkieprogrammer.model.ReadStaged
import com.walkieprogrammer.ui.Labels
import com.walkieprogrammer.ui.Texts
import com.walkieprogrammer.ui.theme.Palette
import com.walkieprogrammer.ui.widgets.Field
import com.walkieprogrammer.ui.widgets.NeonButton
import com.walkieprogrammer.ui.widgets.QuietButton
import com.walkieprogrammer.ui.widgets.Sheet
import com.walkieprogrammer.ui.widgets.SheetTitle

/** The id used in the selection for "New radio" (radio ids are never empty). */
const val NEW_RADIO_ID = ""
private const val NEW = NEW_RADIO_ID

/** The first choice offered for [pending]: its first candidate, else a new radio. */
fun initialChoice(pending: ReadStaged): String = pending.candidates.firstOrNull()?.id ?: NEW_RADIO_ID

/**
 * "This is a <model>. Which one?": the user's radios of that model plus "New radio" with a name box; on the first
 * read of a model only the name box ("Name it"). [onOpen] gets (radioId, newName); radioId is "" for a new radio.
 * The choice and the name are held by the caller, so they survive an error sheet shown over this one.
 */
@OptIn(ExperimentalLayoutApi::class)
@Composable
fun WhichRadioSheet(
    pending: ReadStaged,
    busy: Boolean,
    selected: String,
    onSelect: (String) -> Unit,
    name: String,
    onName: (String) -> Unit,
    onOpen: (String, String) -> Unit,
    onCancel: () -> Unit,
) {
    val candidates = pending.candidates
    val canOpen = !busy && (selected != NEW || name.isNotBlank())

    Sheet(onDismiss = onCancel) {
        if (candidates.isEmpty()) {
            SheetTitle(whichRadioTitle(pending))
            Spacer(Modifier.height(6.dp))
            Text(Texts.NAME_IS_LABEL, style = MaterialTheme.typography.bodySmall, color = Palette.dim)
            Spacer(Modifier.height(10.dp))
            Field(name, onName, Texts.NAME_FIELD, modifier = Modifier.fillMaxWidth())
        } else {
            SheetTitle(whichRadioTitle(pending))
            Spacer(Modifier.height(6.dp))
            Text(Texts.onlyYour(pending.model), style = MaterialTheme.typography.bodySmall, color = Palette.dim)
            Spacer(Modifier.height(8.dp))
            Column(Modifier.heightIn(max = 360.dp).verticalScroll(rememberScrollState())) {
                candidates.forEach { c ->
                    Option(selected == c.id, onSelect = { onSelect(c.id) }) { CandidateText(c) }
                }
                Option(selected == NEW, onSelect = { onSelect(NEW) }) {
                    Text(Labels.NEW_RADIO, style = MaterialTheme.typography.bodyLarge, color = Palette.text)
                    if (selected == NEW) {
                        Spacer(Modifier.height(4.dp))
                        Field(name, onName, Texts.NAME_FIELD, modifier = Modifier.fillMaxWidth())
                    }
                }
            }
        }
        Spacer(Modifier.height(12.dp))
        FlowRow(horizontalArrangement = Arrangement.spacedBy(8.dp, Alignment.End), modifier = Modifier.fillMaxWidth()) {
            QuietButton(Labels.CANCEL, onClick = onCancel)
            NeonButton(Labels.OPEN, enabled = canOpen) { onOpen(selected, if (selected == NEW) name.trim() else "") }
        }
    }
}

@Composable
private fun Option(on: Boolean, onSelect: () -> Unit, content: @Composable () -> Unit) {
    Row(
        Modifier
            .fillMaxWidth()
            .padding(vertical = 3.dp)
            .background(if (on) Palette.field else Palette.panel, RoundedCornerShape(10.dp))
            .border(1.dp, if (on) Palette.accent else Palette.border, RoundedCornerShape(10.dp))
            .selectable(selected = on, onClick = onSelect, role = Role.RadioButton)
            .padding(end = 10.dp, top = 4.dp, bottom = 4.dp),
        verticalAlignment = Alignment.CenterVertically,
    ) {
        RadioButton(selected = on, onClick = null, colors = RadioButtonDefaults.colors(selectedColor = Palette.accent, unselectedColor = Palette.dim),
            modifier = Modifier.padding(horizontal = 10.dp))
        Column(Modifier.weight(1f)) { content() }
    }
}

@Composable
private fun CandidateText(c: Candidate) {
    Text(c.name, style = MaterialTheme.typography.bodyLarge, color = Palette.text)
    val meta = listOf(c.last_read_text.takeIf { it.isNotBlank() }?.let(Texts::lastRead), c.hint.takeIf { it.isNotBlank() })
        .filterNotNull().joinToString(" · ")
    if (meta.isNotEmpty()) Text(meta, style = MaterialTheme.typography.labelMedium, color = Palette.dim)
    val word = Texts.stateWord(c.state)
    if (word.isNotEmpty() && word != c.hint) Text(word, style = MaterialTheme.typography.labelMedium, color = Palette.warn)
}
