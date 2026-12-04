package com.walkieprogrammer.ui.widgets

import androidx.compose.foundation.BorderStroke
import androidx.compose.foundation.background
import androidx.compose.foundation.border
import androidx.compose.foundation.clickable
import androidx.compose.foundation.layout.Box
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.ColumnScope
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.shape.RoundedCornerShape
import androidx.compose.material3.Button
import androidx.compose.material3.ExperimentalMaterial3Api
import androidx.compose.material3.ModalBottomSheet
import androidx.compose.material3.ModalBottomSheetProperties
import androidx.compose.material3.SheetValue
import androidx.compose.material3.rememberModalBottomSheetState
import androidx.compose.ui.text.style.TextAlign
import androidx.compose.foundation.layout.PaddingValues
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.heightIn
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.layout.widthIn
import androidx.compose.foundation.layout.size
import androidx.compose.ui.semantics.selected
import androidx.compose.ui.semantics.semantics
import androidx.compose.material3.ButtonDefaults
import androidx.compose.material3.DropdownMenu
import androidx.compose.material3.DropdownMenuItem
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.OutlinedButton
import androidx.compose.material3.OutlinedTextField
import androidx.compose.material3.OutlinedTextFieldDefaults
import androidx.compose.material3.Text
import androidx.compose.runtime.Composable
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.remember
import androidx.compose.runtime.setValue
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.graphics.Color
import androidx.compose.ui.text.style.TextOverflow
import androidx.compose.ui.unit.dp
import com.walkieprogrammer.ui.theme.Palette

/** Primary action: outlined neon-green button like ttk "TButton" in ui/theme.py. */
@Composable
fun NeonButton(text: String, enabled: Boolean = true, danger: Boolean = false, onClick: () -> Unit) {
    val color = if (danger) Palette.danger else Palette.accent
    OutlinedButton(
        onClick = onClick, enabled = enabled,
        border = BorderStroke(1.dp, if (enabled) color else Palette.border),
        colors = ButtonDefaults.outlinedButtonColors(containerColor = Palette.panel, contentColor = color, disabledContentColor = Palette.dim),
        contentPadding = PaddingValues(horizontal = 12.dp, vertical = 4.dp),
        modifier = Modifier.heightIn(min = 36.dp),
    ) { Text(text, style = MaterialTheme.typography.labelLarge, color = if (enabled) color else Palette.dim) }   // the style carries a colour
}

/**
 * The selected one of a row of tab buttons (Lab stations, Files' app-file lists): filled, and not a button, since
 * tapping it would do nothing. Screen readers hear it as selected.
 */
@Composable
fun SelectedButton(text: String) {
    // 48 dp tall like the outlined buttons' touch area, so it lines up with them in a row
    Box(Modifier.heightIn(min = 48.dp).semantics { selected = true }, contentAlignment = Alignment.Center) {
        Box(
            Modifier
                .heightIn(min = 36.dp)
                .background(Palette.accent, RoundedCornerShape(50))
                .padding(horizontal = 12.dp, vertical = 8.dp),
            contentAlignment = Alignment.Center,
        ) { Text(text, style = MaterialTheme.typography.labelLarge, color = Palette.selFg) }
    }
}

/** A screen title with a back arrow (48 dp touch target), for screens opened from another (Advanced's Lab and CHIRP). */
@Composable
fun BackTitle(title: String, onBack: () -> Unit) {
    Row(Modifier.fillMaxWidth(), verticalAlignment = Alignment.CenterVertically) {
        BackArrow(onBack)
        Text(title, style = MaterialTheme.typography.titleMedium, color = Palette.accent2, modifier = Modifier.weight(1f))
    }
}

/** The back arrow: a 48 dp square, so its touch target never overlaps what follows it. */
@Composable
fun BackArrow(onBack: () -> Unit) {
    Box(Modifier.size(48.dp).clickable(onClickLabel = com.walkieprogrammer.ui.Labels.BACK_DESCRIPTION, onClick = onBack), contentAlignment = Alignment.Center) {
        Text(com.walkieprogrammer.ui.Labels.BACK, style = MaterialTheme.typography.titleLarge, color = Palette.accent2)
    }
}

/** Secondary action: dim border, text colour, like "Quiet.TButton". */
@Composable
fun QuietButton(text: String, enabled: Boolean = true, onClick: () -> Unit) {
    OutlinedButton(
        onClick = onClick, enabled = enabled,
        border = BorderStroke(1.dp, Palette.border),
        colors = ButtonDefaults.outlinedButtonColors(containerColor = Palette.panel, contentColor = Palette.text, disabledContentColor = Palette.dim),
        contentPadding = PaddingValues(horizontal = 10.dp, vertical = 4.dp),
        modifier = Modifier.heightIn(min = 36.dp),
    ) { Text(text, style = MaterialTheme.typography.labelMedium, color = if (enabled) Palette.text else Palette.dim) }
}

/** A read-only combobox: tap to open the list. */
@Composable
fun Dropdown(options: List<String>, selected: String, onSelected: (String) -> Unit, modifier: Modifier = Modifier, enabled: Boolean = true) {
    var open by remember { mutableStateOf(false) }
    Box(modifier) {
        Row(
            Modifier
                .background(Palette.field)
                .border(1.dp, if (enabled) Palette.border else Palette.panel)
                .clickable(enabled = enabled && options.isNotEmpty()) { open = true }   // an empty list opens nothing
                .padding(horizontal = 8.dp, vertical = 8.dp),
            verticalAlignment = Alignment.CenterVertically,
        ) {
            // a long value wraps onto a second line; it is never cut
            Text(selected, style = MaterialTheme.typography.bodyMedium, color = if (enabled) Palette.text else Palette.dim,
                maxLines = 2, overflow = TextOverflow.Clip, modifier = Modifier.weight(1f, fill = false))
            Text(" ▾", color = Palette.accent)
        }
        DropdownMenu(expanded = open, onDismissRequest = { open = false }, containerColor = Palette.field, modifier = Modifier.widthIn(max = 360.dp)) {
            options.forEach { option ->
                DropdownMenuItem(
                    text = { Text(option, style = MaterialTheme.typography.bodyMedium, color = if (option == selected) Palette.accent else Palette.text) },
                    onClick = { open = false; onSelected(option) },
                )
            }
        }
    }
}

/** Single-line text field in the terminal palette. */
@Composable
fun Field(value: String, onValueChange: (String) -> Unit, label: String, modifier: Modifier = Modifier, enabled: Boolean = true, singleLine: Boolean = true) {
    OutlinedTextField(
        value = value, onValueChange = onValueChange, label = { Text(label, color = Palette.dim) }, singleLine = singleLine, enabled = enabled,
        textStyle = MaterialTheme.typography.bodyMedium.copy(color = Palette.text),
        colors = OutlinedTextFieldDefaults.colors(
            focusedBorderColor = Palette.accent, unfocusedBorderColor = Palette.border, cursorColor = Palette.accent,
            focusedContainerColor = Palette.field, unfocusedContainerColor = Palette.field, disabledContainerColor = Palette.panel,
            disabledTextColor = Palette.dim, disabledBorderColor = Palette.panel,
        ),
        modifier = modifier,
    )
}

@Composable
fun Label(text: String, color: Color = Palette.dim) = Text(text, style = MaterialTheme.typography.bodySmall, color = color)

/** The one primary action of a screen (Home's "Read from radio"): full width, filled neon green, wraps rather than truncates. */
@Composable
fun BigButton(text: String, enabled: Boolean = true, modifier: Modifier = Modifier, onClick: () -> Unit) {
    Button(
        onClick = onClick, enabled = enabled, shape = RoundedCornerShape(12.dp),
        colors = ButtonDefaults.buttonColors(
            containerColor = Palette.accent, contentColor = Palette.selFg,
            disabledContainerColor = Palette.border, disabledContentColor = Palette.dim,
        ),
        contentPadding = PaddingValues(horizontal = 16.dp, vertical = 14.dp),
        modifier = modifier.fillMaxWidth().heightIn(min = 52.dp),
    ) {
        // the typography carries Palette.text, so the colour is set here rather than through contentColor
        Text(text, style = MaterialTheme.typography.titleMedium, color = if (enabled) Palette.selFg else Palette.dim, textAlign = TextAlign.Center)
    }
}

/** A radio on Home: name, "<model> · N channels", "Read <when> · N backups", and the state word (warn colour) if any. */
@Composable
fun RadioCard(name: String, modelLine: String, readLine: String, stateWord: String, enabled: Boolean = true, onClick: () -> Unit) {
    Row(
        Modifier
            .fillMaxWidth()
            .background(Palette.panel, RoundedCornerShape(12.dp))
            .border(1.dp, Palette.border, RoundedCornerShape(12.dp))
            .clickable(enabled = enabled, onClick = onClick)
            .padding(horizontal = 12.dp, vertical = 10.dp),
        verticalAlignment = Alignment.CenterVertically,
    ) {
        Column(Modifier.weight(1f)) {
            Text(name, style = MaterialTheme.typography.bodyLarge, color = Palette.text)
            Text(modelLine, style = MaterialTheme.typography.labelMedium, color = Palette.dim)
            if (readLine.isNotEmpty()) Text(readLine, style = MaterialTheme.typography.labelMedium, color = Palette.dim)
            if (stateWord.isNotEmpty()) Text(stateWord, style = MaterialTheme.typography.labelMedium, color = Palette.warn)
        }
        Text("›", style = MaterialTheme.typography.titleLarge, color = Palette.dim, modifier = Modifier.padding(start = 8.dp))
    }
}

/**
 * A bottom sheet in the terminal palette. [dismissible] = false keeps it open against swipes and the back key
 * (the Reading sheet: only Cancel stops a read); otherwise a swipe or back calls [onDismiss].
 */
@OptIn(ExperimentalMaterial3Api::class)
@Composable
fun Sheet(onDismiss: () -> Unit, dismissible: Boolean = true, content: @Composable ColumnScope.() -> Unit) {
    val state = rememberModalBottomSheetState(skipPartiallyExpanded = true, confirmValueChange = { dismissible || it != SheetValue.Hidden })
    ModalBottomSheet(
        onDismissRequest = { if (dismissible) onDismiss() },
        sheetState = state,
        containerColor = Palette.panel,
        contentColor = Palette.text,
        scrimColor = Palette.bg.copy(alpha = 0.6f),
        properties = ModalBottomSheetProperties(shouldDismissOnBackPress = dismissible),
    ) {
        Column(Modifier.fillMaxWidth().padding(start = 16.dp, end = 16.dp, bottom = 16.dp), content = content)
    }
}

/** A sheet's title line. */
@Composable
fun SheetTitle(text: String) = Text(text, style = MaterialTheme.typography.titleMedium, color = Palette.accent2)
