package com.walkieprogrammer.ui.sheets

import androidx.compose.foundation.clickable
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.ExperimentalLayoutApi
import androidx.compose.foundation.layout.FlowRow
import androidx.compose.foundation.layout.Spacer
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.height
import androidx.compose.foundation.layout.heightIn
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.lazy.LazyColumn
import androidx.compose.foundation.lazy.items
import androidx.compose.material3.HorizontalDivider
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.Text
import androidx.compose.runtime.Composable
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.remember
import androidx.compose.runtime.saveable.rememberSaveable
import androidx.compose.runtime.setValue
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.unit.dp
import com.walkieprogrammer.model.ModelList
import com.walkieprogrammer.ui.Labels
import com.walkieprogrammer.ui.Texts
import com.walkieprogrammer.ui.theme.Palette
import com.walkieprogrammer.ui.widgets.Field
import com.walkieprogrammer.ui.widgets.QuietButton
import com.walkieprogrammer.ui.widgets.Sheet
import com.walkieprogrammer.ui.widgets.SheetTitle

/** "Choose the model": our drivers, Lab drivers, then CHIRP vendors A-Z, with a search box. Tapping a model calls [onChosen]. */
@OptIn(ExperimentalLayoutApi::class)
@Composable
fun ModelPickerSheet(models: ModelList?, onChosen: (String) -> Unit, onDismiss: () -> Unit) {
    var query by rememberSaveable { mutableStateOf("") }
    val groups = remember(models, query) { models?.let { modelGroups(it, query) }.orEmpty() }
    Sheet(onDismiss = onDismiss) {
        SheetTitle(Texts.PICKER_TITLE)
        Spacer(Modifier.height(6.dp))
        Text(Texts.PICKER_SUBTITLE, style = MaterialTheme.typography.bodySmall, color = Palette.dim)
        Spacer(Modifier.height(8.dp))
        Field(query, { query = it }, Texts.SEARCH_FIELD, modifier = Modifier.fillMaxWidth())
        Spacer(Modifier.height(8.dp))
        LazyColumn(Modifier.fillMaxWidth().heightIn(max = 420.dp)) {
            // the list arrives once Python has started; until then say so rather than "No model matches."
            if (groups.isEmpty()) item {
                Text(if (models == null) Texts.LOADING_MODELS else Texts.NO_MODEL_MATCHES, style = MaterialTheme.typography.bodyMedium, color = Palette.dim)
            }
            groups.forEach { g ->
                item(key = "group:${g.title}") {
                    Text(g.title.uppercase(), style = MaterialTheme.typography.labelLarge, color = Palette.accent2,
                        modifier = Modifier.padding(top = 12.dp, bottom = 4.dp))
                }
                items(g.models, key = { "${g.title}:$it" }) { m ->
                    Text(modelDisplayName(m), style = MaterialTheme.typography.bodyMedium, color = Palette.text,
                        modifier = Modifier.fillMaxWidth().clickable { onChosen(m) }.padding(vertical = 10.dp, horizontal = 4.dp))
                    HorizontalDivider(color = Palette.border)
                }
            }
        }
        Spacer(Modifier.height(10.dp))
        FlowRow(horizontalArrangement = Arrangement.spacedBy(8.dp, Alignment.End), modifier = Modifier.fillMaxWidth()) {
            QuietButton(Labels.CANCEL, onClick = onDismiss)
        }
    }
}
