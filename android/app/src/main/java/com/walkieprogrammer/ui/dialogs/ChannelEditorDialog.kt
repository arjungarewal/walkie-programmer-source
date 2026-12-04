package com.walkieprogrammer.ui.dialogs

import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.Spacer
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.height
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.layout.width
import androidx.compose.material3.Checkbox
import androidx.compose.material3.CheckboxDefaults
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
import com.walkieprogrammer.model.Row as ChannelRow
import com.walkieprogrammer.radio.RadioService
import com.walkieprogrammer.ui.Labels
import com.walkieprogrammer.ui.Texts
import com.walkieprogrammer.ui.radio.EditorField
import com.walkieprogrammer.ui.radio.fieldFor
import com.walkieprogrammer.ui.radio.mhzToHz
import com.walkieprogrammer.ui.theme.Palette
import com.walkieprogrammer.ui.widgets.Dropdown
import com.walkieprogrammer.ui.widgets.Field
import kotlinx.coroutines.launch
import kotlinx.serialization.json.JsonNull
import kotlinx.serialization.json.JsonPrimitive
import kotlinx.serialization.json.buildJsonObject
import kotlinx.serialization.json.jsonPrimitive

/**
 * Single-channel editor, field for field the Windows `ChannelEditor`. Validation messages come from the core and are
 * shown under the field they belong to; "Clear channel" asks first.
 */
@Composable
fun ChannelEditorDialog(page: RadioPage, row: ChannelRow, onClose: () -> Unit) {
    val ui by RadioService.state.collectAsState()
    val ch = row.channel
    val scope = rememberCoroutineScope()
    val powers = page.power_levels.ifEmpty { listOfNotNull(ch?.power) }
    var name by remember { mutableStateOf(ch?.name ?: "") }
    var rx by remember { mutableStateOf(if (ch != null) row.rx else "") }
    var tx by remember { mutableStateOf(if (ch != null && ch.tx_hz != ch.rx_hz) row.tx else "") }
    var rxTone by remember { mutableStateOf(row.rx_tone) }
    var txTone by remember { mutableStateOf(row.tx_tone) }
    var power by remember { mutableStateOf(ch?.power ?: powers.firstOrNull() ?: "") }
    var bw by remember { mutableStateOf(if (ch?.narrow == true) Labels.NFM else Labels.FM) }
    var skip by remember { mutableStateOf(ch?.skip ?: false) }
    var txInhibit by remember { mutableStateOf(ch?.tx_inhibit ?: false) }
    var errors by remember { mutableStateOf<Map<EditorField, String>>(emptyMap()) }
    var status by remember { mutableStateOf<String?>(null) }
    var saving by remember { mutableStateOf(false) }
    var confirmClear by remember { mutableStateOf(false) }
    val digital = ch?.extras?.get("digital")?.jsonPrimitive?.content == "true"
    val key = ch?.extras?.get("key")?.jsonPrimitive?.content

    fun save() {
        val rxHz = mhzToHz(rx)
        if (rxHz == null) { errors = mapOf(EditorField.RX to Texts.freqInvalid("RX")); return }
        val txHz = if (tx.isBlank()) null else mhzToHz(tx) ?: run { errors = mapOf(EditorField.TX to Texts.freqInvalid("TX")); return }
        val fields = buildJsonObject {
            put("rx_hz", JsonPrimitive(rxHz)); put("tx_hz", txHz?.let { JsonPrimitive(it) } ?: JsonNull)
            put("name", JsonPrimitive(name)); put("rx_tone", JsonPrimitive(rxTone.trim())); put("tx_tone", JsonPrimitive(txTone.trim()))
            put("power", JsonPrimitive(power)); put("narrow", JsonPrimitive(bw == Labels.NFM))
            put("skip", JsonPrimitive(skip)); put("tx_inhibit", JsonPrimitive(txInhibit))
        }
        errors = emptyMap(); status = null; saving = true
        scope.launch {
            guarded(onField = { errors = mapOf(fieldFor(it) to it) }, onBusy = { status = it }, onClose = onClose) {
                RadioService.editChannel(page.id, row.number, fields)
                RadioService.setStatus(Texts.channelSaved(row.number))
                onClose()
            }
            saving = false
        }
    }

    fun clear() {
        confirmClear = false
        scope.launch {
            guarded(onField = { errors = mapOf(EditorField.OTHER to it) }, onBusy = { status = it }, onClose = onClose) {
                RadioService.clearChannels(page.id, listOf(row.number))
                RadioService.setStatus(Texts.cleared(listOf(row.number)))
                onClose()
            }
        }
    }

    if (confirmClear) {
        ConfirmDialog(Texts.clearTitle(1), Texts.clearText(listOf(row.number)), yes = Labels.CLEAR, danger = true, yesEnabled = !ui.busy,
            onYes = ::clear, onNo = { confirmClear = false })
    }
    val locked = ui.busy || saving
    val disabled = when {
        locked -> setOf(Labels.SAVE, Labels.CLEAR_CHANNEL)
        row.empty -> setOf(Labels.CLEAR_CHANNEL)
        else -> emptySet()
    }
    WalkieDialog(Texts.channelTitle(row.number), onDismiss = onClose, buttons = {
        DialogButtons(Labels.CLEAR_CHANNEL to { confirmClear = true }, Labels.CANCEL to onClose, Labels.SAVE to ::save,
            primary = Labels.SAVE, disabled = disabled)
    }) {
        Column(verticalArrangement = Arrangement.spacedBy(4.dp)) {
            Field(name, { name = it.take(maxOf(page.name_length, 0)) }, Texts.FIELD_NAME, Modifier.fillMaxWidth(), enabled = page.name_length > 0)
            Note(Texts.nameHint(page.name_length))
            Field(rx, { rx = it }, Texts.FIELD_RX, Modifier.fillMaxWidth())
            ErrorText(errors[EditorField.RX])
            Field(tx, { tx = it }, Texts.FIELD_TX, Modifier.fillMaxWidth(), enabled = !txInhibit)
            Note(Texts.TX_HINT)
            ErrorText(errors[EditorField.TX])
            Field(rxTone, { rxTone = it }, Texts.FIELD_RX_TONE, Modifier.fillMaxWidth(), enabled = !digital)
            Field(txTone, { txTone = it }, Texts.FIELD_TX_TONE, Modifier.fillMaxWidth(), enabled = !digital)
            Note(Texts.TONE_HINT)
            ErrorText(errors[EditorField.TONE])
            Row(verticalAlignment = Alignment.CenterVertically) {
                Text(Texts.POWER, style = MaterialTheme.typography.bodyMedium, modifier = Modifier.width(96.dp))
                Dropdown(powers, power, { power = it }, Modifier.width(150.dp))
            }
            Row(verticalAlignment = Alignment.CenterVertically) {
                Text(Texts.BANDWIDTH, style = MaterialTheme.typography.bodyMedium, modifier = Modifier.width(96.dp))
                Dropdown(listOf(Labels.FM, Labels.NFM), bw, { bw = it }, Modifier.width(150.dp))
            }
            CheckRow(Labels.SKIP_IN_SCAN, skip) { skip = it }
            CheckRow(Labels.TX_INHIBIT, txInhibit) { txInhibit = it }
            if (digital) Note(Texts.digital(key), Palette.warn)
            if (page.bands.isNotEmpty()) {
                Note(Texts.bands(page.bands.joinToString(", ") { "%.3f–%.3f MHz".format(it[0] / 1e6, it[1] / 1e6) }))
            }
            ErrorText(errors[EditorField.OTHER])
            status?.let { Note(it, Palette.warn) }
            if (saving) Note(Texts.SAVING, Palette.accent)
            Spacer(Modifier.height(2.dp))
        }
    }
}

@Composable
fun CheckRow(label: String, checked: Boolean, onChange: (Boolean) -> Unit) {
    Row(verticalAlignment = Alignment.CenterVertically, modifier = Modifier.padding(vertical = 0.dp)) {
        Checkbox(checked, onChange, colors = CheckboxDefaults.colors(checkedColor = Palette.accent, checkmarkColor = Palette.selFg, uncheckedColor = Palette.border))
        Text(label, style = MaterialTheme.typography.bodyMedium)
    }
}
