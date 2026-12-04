package com.walkieprogrammer.ui.advanced

import androidx.activity.compose.BackHandler
import androidx.compose.foundation.background
import androidx.compose.foundation.border
import androidx.compose.foundation.clickable
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.Spacer
import androidx.compose.foundation.layout.fillMaxSize
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.height
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.rememberScrollState
import androidx.compose.foundation.shape.RoundedCornerShape
import androidx.compose.foundation.verticalScroll
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.Text
import androidx.compose.runtime.Composable
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.saveable.rememberSaveable
import androidx.compose.runtime.setValue
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.platform.LocalUriHandler
import androidx.compose.ui.text.SpanStyle
import androidx.compose.ui.text.buildAnnotatedString
import androidx.compose.ui.text.withStyle
import androidx.compose.ui.unit.dp
import com.walkieprogrammer.radio.RadioService
import com.walkieprogrammer.radio.UiState
import com.walkieprogrammer.ui.Labels
import com.walkieprogrammer.ui.Texts
import com.walkieprogrammer.ui.chirp.ChirpScreen
import com.walkieprogrammer.ui.lab.LabScreen
import com.walkieprogrammer.ui.theme.Palette

/** Which tool Advanced shows; null is the list itself. */
private enum class AdvancedTool { LAB, CHIRP }

/**
 * Advanced (spec 5.9): the Lab and the CHIRP library behind one screen, each with its one-line explanation. Both open
 * full screen with a back arrow (and the back key) returning here; their contents are unchanged.
 */
@Composable
fun AdvancedScreen(state: UiState) {
    var tool by rememberSaveable { mutableStateOf<AdvancedTool?>(null) }
    val uriHandler = LocalUriHandler.current
    when (tool) {
        AdvancedTool.LAB -> { BackHandler { tool = null }; LabScreen(state, onBack = { tool = null }) }
        AdvancedTool.CHIRP -> { BackHandler { tool = null }; ChirpScreen(state, onBack = { tool = null }) }
        null -> Column(
            Modifier.fillMaxSize().verticalScroll(rememberScrollState()).padding(horizontal = 14.dp, vertical = 10.dp),
            verticalArrangement = Arrangement.spacedBy(10.dp),
        ) {
            Text(Texts.ADVANCED_TITLE, style = MaterialTheme.typography.labelLarge, color = Palette.accent2)
            Entry(Labels.LAB, Texts.ADVANCED_LAB) { tool = AdvancedTool.LAB }
            Entry(Labels.CHIRP_LIBRARY, Texts.ADVANCED_CHIRP) { tool = AdvancedTool.CHIRP }
            Spacer(Modifier.height(8.dp))
            Text(Texts.MADE_BY, style = MaterialTheme.typography.labelLarge, color = Palette.accent2)
            Texts.CREDITS.forEach { c ->
                // opens the profile in the Instagram app or the browser; a phone with neither just shows the status line
                Entry(c.name, Texts.creditLine(c)) {
                    try {
                        uriHandler.openUri(c.url)
                    } catch (e: Exception) {
                        RadioService.setStatus(c.url)
                    }
                }
            }
        }
    }
}

/**
 * One tool: the spec's line ("Lab: for radios the app cannot read yet"), its name part ([title]) in the accent colour,
 * the whole card tappable; it wraps, never cut.
 */
@Composable
private fun Entry(title: String, line: String, onClick: () -> Unit) {
    Row(
        Modifier
            .fillMaxWidth()
            .background(Palette.panel, RoundedCornerShape(12.dp))
            .border(1.dp, Palette.border, RoundedCornerShape(12.dp))
            .clickable(onClick = onClick)
            .padding(horizontal = 12.dp, vertical = 12.dp),
        verticalAlignment = Alignment.CenterVertically,
    ) {
        Text(buildAnnotatedString {
            withStyle(SpanStyle(color = Palette.accent)) { append(title) }
            append(line.removePrefix(title))
        }, style = MaterialTheme.typography.bodyLarge, color = Palette.text, modifier = Modifier.weight(1f))
        Text("›", style = MaterialTheme.typography.titleLarge, color = Palette.dim, modifier = Modifier.padding(start = 8.dp))
    }
}
