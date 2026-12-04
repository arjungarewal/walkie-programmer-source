package com.walkieprogrammer.ui.dialogs

import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.runtime.Composable
import androidx.compose.runtime.collectAsState
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.remember
import androidx.compose.runtime.setValue
import androidx.compose.ui.Modifier
import com.walkieprogrammer.model.RadioPage
import com.walkieprogrammer.radio.RadioService
import com.walkieprogrammer.ui.Labels
import com.walkieprogrammer.ui.Texts
import com.walkieprogrammer.ui.widgets.Field

/** The longest radio name, in characters (`core.radios.MAX_NAME`; the core also cleans and caps what it is given). */
const val MAX_NAME = 60

/** Rename a radio: the name is only a label (the core keeps the id); a refusal from the core shows the error sheet. */
@Composable
fun RenameDialog(page: RadioPage, onClose: () -> Unit) {
    val ui by RadioService.state.collectAsState()
    var name by remember { mutableStateOf(page.name) }
    val usable = name.isNotBlank() && !ui.busy

    fun rename() {
        if (!usable) return
        if (name.trim() != page.name) RadioService.rename(page.id, name.trim())
        onClose()
    }

    WalkieDialog(Texts.RENAME_TITLE, onDismiss = onClose, buttons = {
        DialogButtons(Labels.CANCEL to onClose, Labels.RENAME to ::rename, primary = Labels.RENAME,
            disabled = if (usable) emptySet() else setOf(Labels.RENAME))
    }) {
        Field(name, { name = it.take(MAX_NAME) }, Texts.NAME_FIELD, Modifier.fillMaxWidth())
        Note(Texts.NAME_IS_LABEL)
    }
}
