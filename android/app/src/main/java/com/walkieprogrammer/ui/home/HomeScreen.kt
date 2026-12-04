package com.walkieprogrammer.ui.home

import androidx.compose.foundation.clickable
import androidx.compose.foundation.gestures.detectTapGestures
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.Spacer
import androidx.compose.foundation.layout.fillMaxSize
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.height
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.lazy.LazyColumn
import androidx.compose.foundation.lazy.items
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.Text
import androidx.compose.runtime.Composable
import androidx.compose.ui.Modifier
import androidx.compose.ui.input.pointer.pointerInput
import com.walkieprogrammer.BuildConfig
import com.walkieprogrammer.radio.RadioService
import androidx.compose.ui.text.style.TextDecoration
import androidx.compose.ui.unit.dp
import com.walkieprogrammer.model.RadioSummary
import com.walkieprogrammer.radio.Cable
import com.walkieprogrammer.radio.UiState
import com.walkieprogrammer.ui.Labels
import com.walkieprogrammer.ui.Texts
import com.walkieprogrammer.ui.theme.Palette
import com.walkieprogrammer.ui.widgets.BigButton
import com.walkieprogrammer.ui.widgets.QuietButton
import com.walkieprogrammer.ui.widgets.RadioCard

/** The cable line above "Read from radio". */
fun cableLine(cable: Cable): String = when (cable) {
    is Cable.Found -> Texts.cableFound(cable.label)
    is Cable.AskPermission -> Texts.CABLE_ASK
    is Cable.Bluetooth -> Texts.bluetoothPort(cable.label)
    Cable.NoHost -> Texts.NO_USB_HOST
    Cable.None -> Texts.NO_CABLE
}

/** The card's second and third lines: "<model> · N channels" and "Read <when> · N backups". */
fun cardLines(r: RadioSummary): Pair<String, String> {
    val read = listOfNotNull(r.last_read_text.takeIf { it.isNotBlank() }?.let { "Read $it" }, Texts.backups(r.backups)).joinToString(" · ")
    return Texts.modelLine(r.model, r.channels) to read
}

/** Home (spec §5.3): cable line, "Read from radio", the model-picker link, My radios, Quick actions. */
@Composable
fun HomeScreen(
    state: UiState,
    onRead: () -> Unit,
    onChooseModel: () -> Unit,
    onOpenRadio: (String) -> Unit,
    onCopy: () -> Unit,
    onOpenFile: () -> Unit,
    bluetoothAvailable: Boolean = false,
    onBluetooth: () -> Unit = {},
) {
    LazyColumn(Modifier.fillMaxSize().padding(horizontal = 14.dp), verticalArrangement = Arrangement.spacedBy(6.dp)) {
        item {
            Spacer(Modifier.height(6.dp))
            if (state.bluetooth) {
                // "Bluetooth: <label> (tap to change)": reopens Radios nearby
                Text(cableLine(state.cable), style = MaterialTheme.typography.bodySmall.copy(textDecoration = TextDecoration.Underline),
                    color = if (state.busy) Palette.dim else Palette.accent2,
                    modifier = Modifier.clickable(enabled = !state.busy, onClick = onBluetooth).padding(vertical = 4.dp, horizontal = 2.dp))
            } else {
                // debug builds only: a long press switches the demo port between the BF-888SD recording and a UV-5R family radio
                Text(cableLine(state.cable), style = MaterialTheme.typography.bodySmall, color = Palette.dim,
                    modifier = if (BuildConfig.DEBUG) Modifier.pointerInput(Unit) { detectTapGestures(onLongPress = { RadioService.toggleDemoKind() }) }
                    else Modifier)
                if (bluetoothAvailable) {
                    Text(Labels.USE_BLUETOOTH, style = MaterialTheme.typography.bodySmall.copy(textDecoration = TextDecoration.Underline),
                        color = if (state.busy) Palette.dim else Palette.accent2,
                        modifier = Modifier.clickable(enabled = !state.busy, onClick = onBluetooth).padding(vertical = 8.dp, horizontal = 2.dp))
                }
            }
            Spacer(Modifier.height(8.dp))
            BigButton(Labels.READ_FROM_RADIO, enabled = !state.busy, onClick = onRead)
            Spacer(Modifier.height(4.dp))
            Text(Texts.CANT_FIND_RADIO, style = MaterialTheme.typography.bodySmall.copy(textDecoration = TextDecoration.Underline),
                color = if (state.busy) Palette.dim else Palette.accent2,
                modifier = Modifier.clickable(enabled = !state.busy, onClick = onChooseModel).padding(vertical = 8.dp, horizontal = 2.dp))
            Section(Texts.MY_RADIOS)
        }
        if (state.radios.isEmpty()) {
            item { Text(Texts.noRadios(state.bluetooth), style = MaterialTheme.typography.bodySmall, color = Palette.dim, modifier = Modifier.padding(horizontal = 2.dp)) }
        } else {
            items(state.radios, key = { it.id }) { r ->
                val (modelLine, readLine) = cardLines(r)
                RadioCard(r.name, modelLine, readLine, Texts.stateWord(r.state), enabled = !state.busy) { onOpenRadio(r.id) }
            }
        }
        item {
            Section(Texts.QUICK_ACTIONS)
            Column(verticalArrangement = Arrangement.spacedBy(6.dp)) {
                QuietButton(Labels.COPY_BETWEEN, enabled = !state.busy, onClick = onCopy)
                QuietButton(Labels.OPEN_FILE, onClick = onOpenFile)
            }
            Spacer(Modifier.height(12.dp))
        }
    }
}

@Composable
private fun Section(title: String) {
    Text(title, style = MaterialTheme.typography.labelLarge, color = Palette.accent2, modifier = Modifier.fillMaxWidth().padding(top = 14.dp, bottom = 4.dp, start = 2.dp))
}
