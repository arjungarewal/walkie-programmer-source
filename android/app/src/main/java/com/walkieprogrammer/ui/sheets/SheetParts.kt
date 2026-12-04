package com.walkieprogrammer.ui.sheets

import androidx.compose.foundation.background
import androidx.compose.foundation.border
import androidx.compose.foundation.clickable
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.layout.width
import androidx.compose.foundation.shape.RoundedCornerShape
import androidx.compose.foundation.text.KeyboardOptions
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.OutlinedTextField
import androidx.compose.material3.OutlinedTextFieldDefaults
import androidx.compose.material3.Text
import androidx.compose.runtime.Composable
import androidx.compose.ui.Modifier
import androidx.compose.ui.text.input.KeyboardType
import androidx.compose.ui.unit.dp
import com.walkieprogrammer.py.WalkieError
import com.walkieprogrammer.radio.RadioService
import com.walkieprogrammer.ui.Labels
import com.walkieprogrammer.ui.radio.BUSY_CODE
import com.walkieprogrammer.ui.theme.Palette
import kotlinx.coroutines.CancellationException

/** Parts shared by the Copy and Load a plan sheets. */

/**
 * Where a failed call inside a sheet goes: busy -> the status line and the sheet ([setMessage]); a core sentence
 * (a `UserError`) -> the sheet; anything else closes the sheet ([onClose]) and goes to the error sheet.
 */
internal fun sheetFailure(e: Exception, setMessage: (String) -> Unit, onClose: () -> Unit) {
    if (e is CancellationException) throw e
    when {
        e is WalkieError && e.code == BUSY_CODE -> { RadioService.setStatus(e.text); setMessage(e.text) }
        e is WalkieError && e.kind == "UserError" -> setMessage(e.text)
        else -> { onClose(); RadioService.presentFailure(e) }
    }
}

/** The "starting at channel [k]" field: digits only, narrow. */
@Composable
internal fun StartField(value: String, onChange: (String) -> Unit) {
    OutlinedTextField(
        value = value, onValueChange = onChange, singleLine = true,
        keyboardOptions = KeyboardOptions(keyboardType = KeyboardType.Number),
        textStyle = MaterialTheme.typography.bodyLarge.copy(color = Palette.text),
        colors = OutlinedTextFieldDefaults.colors(
            focusedBorderColor = Palette.accent, unfocusedBorderColor = Palette.border, cursorColor = Palette.accent,
            focusedContainerColor = Palette.field, unfocusedContainerColor = Palette.field,
        ),
        modifier = Modifier.width(84.dp),
    )
}

/**
 * One radio or plan in a pick list: the name, then [lines] (the model, or a plan's kind and size), then the core's
 * [banner]; one that is not [enabled] is dimmed and says "Read it first".
 */
@Composable
internal fun PickOption(name: String, lines: List<String>, on: Boolean, enabled: Boolean, banner: String, onPick: () -> Unit) {
    Column(
        Modifier
            .fillMaxWidth()
            .padding(vertical = 3.dp)
            .background(if (on) Palette.field else Palette.panel, RoundedCornerShape(10.dp))
            .border(1.dp, if (on) Palette.accent else Palette.border, RoundedCornerShape(10.dp))
            .clickable(enabled = enabled, onClick = onPick)
            .padding(horizontal = 12.dp, vertical = 8.dp),
    ) {
        Text(name, style = MaterialTheme.typography.bodyLarge, color = if (enabled) Palette.text else Palette.dim)
        lines.filter { it.isNotBlank() }.forEach { Text(it, style = MaterialTheme.typography.labelMedium, color = Palette.dim) }
        if (banner.isNotBlank()) Text(banner, style = MaterialTheme.typography.labelMedium, color = Palette.warn)
        if (!enabled) Text(Labels.READ_IT_FIRST, style = MaterialTheme.typography.labelMedium, color = Palette.warn)
    }
}
