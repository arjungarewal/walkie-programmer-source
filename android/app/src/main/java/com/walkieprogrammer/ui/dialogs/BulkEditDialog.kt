package com.walkieprogrammer.ui.dialogs

import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.width
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.Text
import androidx.compose.runtime.Composable
import androidx.compose.runtime.collectAsState
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.remember
import androidx.compose.runtime.rememberCoroutineScope
import androidx.compose.runtime.setValue
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.unit.dp
import com.walkieprogrammer.model.RadioPage
import com.walkieprogrammer.radio.RadioService
import com.walkieprogrammer.ui.Labels
import com.walkieprogrammer.ui.Texts
import com.walkieprogrammer.ui.radio.rangeText
import com.walkieprogrammer.ui.theme.Palette
import com.walkieprogrammer.ui.widgets.Dropdown
import com.walkieprogrammer.ui.widgets.Field
import kotlinx.coroutines.launch
import kotlinx.serialization.json.JsonPrimitive
import kotlinx.serialization.json.buildJsonObject

/** Change scan, power, bandwidth, tones, TX inhibit or names on many channels at once (Windows BulkEditDialog). */
@Composable
fun BulkEditDialog(page: RadioPage, numbers: List<Int>, onClose: () -> Unit) {
    val ui by RadioService.state.collectAsState()
    val scope = rememberCoroutineScope()
    var scan by remember { mutableStateOf(Labels.KEEP) }
    var power by remember { mutableStateOf(Labels.KEEP) }
    var bw by remember { mutableStateOf(Labels.KEEP) }
    var txInhibit by remember { mutableStateOf(Labels.KEEP) }
    var rxTone by remember { mutableStateOf("") }
    var txTone by remember { mutableStateOf("") }
    var prefix by remember { mutableStateOf("") }
    var error by remember { mutableStateOf<String?>(null) }
    var status by remember { mutableStateOf<String?>(null) }
    var applying by remember { mutableStateOf(false) }

    fun apply() {
        val fields = buildJsonObject {
            if (scan != Labels.KEEP) put("skip", JsonPrimitive(scan == Labels.SKIP_IN_SCAN))
            if (power != Labels.KEEP) put("power", JsonPrimitive(power))
            if (bw != Labels.KEEP) put("narrow", JsonPrimitive(bw == Labels.NFM))
            if (txInhibit != Labels.KEEP) put("tx_inhibit", JsonPrimitive(txInhibit == Labels.RX_ONLY))
            if (rxTone.isNotBlank()) put("rx_tone", JsonPrimitive(rxTone.trim()))
            if (txTone.isNotBlank()) put("tx_tone", JsonPrimitive(txTone.trim()))
            if (prefix.isNotBlank() && page.name_length > 0) put("name_prefix", JsonPrimitive(prefix.trim()))
        }
        if (fields.isEmpty()) { onClose(); return }
        error = null; status = null; applying = true
        scope.launch {
            guarded(onField = { error = it }, onBusy = { status = it }, onClose = onClose) {
                val n = RadioService.bulkEdit(page.id, numbers, fields)
                RadioService.setStatus(Texts.changed(n))
                onClose()
            }
            applying = false
        }
    }

    WalkieDialog(Texts.BULK_TITLE, onDismiss = onClose, buttons = {
        DialogButtons(Labels.CANCEL to onClose, Labels.APPLY to ::apply, primary = Labels.APPLY,
            disabled = if (ui.busy || applying) setOf(Labels.APPLY) else emptySet())
    }) {
        Column(verticalArrangement = Arrangement.spacedBy(6.dp)) {
            Note(Texts.bulkApplies(numbers.size, rangeText(numbers)))
            ChoiceRow(Texts.SCAN, scan, listOf(Labels.KEEP, Labels.INCLUDE_IN_SCAN, Labels.SKIP_IN_SCAN)) { scan = it }
            ChoiceRow(Texts.POWER, power, listOf(Labels.KEEP) + page.power_levels) { power = it }
            ChoiceRow(Texts.BANDWIDTH, bw, listOf(Labels.KEEP, Labels.FM, Labels.NFM)) { bw = it }
            ChoiceRow(Texts.TX_INHIBIT, txInhibit, listOf(Labels.KEEP, Labels.TX_ALLOWED, Labels.RX_ONLY)) { txInhibit = it }
            Field(rxTone, { rxTone = it }, Texts.FIELD_RX_TONE, Modifier.fillMaxWidth())
            Field(txTone, { txTone = it }, Texts.FIELD_TX_TONE, Modifier.fillMaxWidth())
            Note(Texts.BULK_TONE_HINT)
            ErrorText(error)
            if (page.name_length > 0) {
                Field(prefix, { prefix = it.take(maxOf(page.name_length - 2, 0)) }, Texts.FIELD_PREFIX, Modifier.fillMaxWidth())
                Note(Texts.PREFIX_HINT)
            }
            status?.let { Note(it, Palette.warn) }
        }
    }
}

@Composable
fun ChoiceRow(label: String, value: String, options: List<String>, onChange: (String) -> Unit) {
    Row(verticalAlignment = Alignment.CenterVertically) {
        Text(label, style = MaterialTheme.typography.bodyMedium, modifier = Modifier.width(100.dp))
        Dropdown(options, value, onChange, Modifier.weight(1f))
    }
}
