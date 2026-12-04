package com.walkieprogrammer.ui.sheets

import android.bluetooth.BluetoothAdapter
import android.content.BroadcastReceiver
import android.content.Context
import android.content.Intent
import android.content.IntentFilter
import android.os.Build
import android.util.Log
import androidx.activity.compose.rememberLauncherForActivityResult
import androidx.activity.result.contract.ActivityResultContracts
import androidx.compose.foundation.background
import androidx.compose.foundation.border
import androidx.compose.foundation.clickable
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Box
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
import androidx.compose.foundation.selection.toggleable
import androidx.compose.foundation.shape.RoundedCornerShape
import androidx.compose.foundation.verticalScroll
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.Switch
import androidx.compose.material3.SwitchDefaults
import androidx.compose.material3.Text
import androidx.compose.runtime.Composable
import androidx.compose.runtime.DisposableEffect
import androidx.compose.runtime.LaunchedEffect
import androidx.compose.runtime.collectAsState
import androidx.compose.runtime.getValue
import androidx.compose.runtime.key
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.remember
import androidx.compose.runtime.setValue
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.graphics.Color
import androidx.compose.ui.platform.LocalContext
import androidx.compose.ui.semantics.Role
import androidx.compose.ui.semantics.contentDescription
import androidx.compose.ui.semantics.semantics
import androidx.compose.ui.unit.dp
import androidx.core.content.ContextCompat
import androidx.lifecycle.compose.LifecycleResumeEffect
import com.walkieprogrammer.radio.RadioService
import com.walkieprogrammer.radio.UiState
import com.walkieprogrammer.serial.BleRadio
import com.walkieprogrammer.serial.BleRadios
import com.walkieprogrammer.ui.Labels
import com.walkieprogrammer.ui.Texts
import com.walkieprogrammer.ui.theme.Palette
import com.walkieprogrammer.ui.widgets.NeonButton
import com.walkieprogrammer.ui.widgets.QuietButton
import com.walkieprogrammer.ui.widgets.Sheet
import com.walkieprogrammer.ui.widgets.SheetTitle
import kotlinx.coroutines.delay

/** What the sheet's body shows under the hint. */
private enum class BtView { UNAVAILABLE, NO_PERMISSION, OFF, SCANNING, NONE, LIST }

/**
 * "Radios nearby": the Bluetooth LE scan. It scans while shown (when the phone has Bluetooth LE, the permission is
 * held and Bluetooth is on) and stops when it leaves the screen, however that happens. Picking a row makes that radio
 * the port ([RadioService.useBluetooth]) and closes; with a Bluetooth port chosen, "Use the cable" goes back to the cable.
 */
@OptIn(ExperimentalLayoutApi::class)
@Composable
fun BluetoothSheet(state: UiState, onClose: () -> Unit) {
    val ble = RadioService.ble
    val context = LocalContext.current
    var enabled by remember { mutableStateOf(ble.enabled) }
    var permitted by remember { mutableStateOf(ble.hasPermissions()) }
    var showAll by remember { mutableStateOf(false) }
    // bumped by "Search again": a fresh scan; [started]: the first scan was asked for (until then the sheet says scanning)
    var attempt by remember { mutableStateOf(0) }
    var started by remember { mutableStateOf(false) }
    val radios by ble.radios.collectAsState()
    val scanning by ble.scanning.collectAsState()

    // Bluetooth switched on or off while the sheet is open (the system's enable dialog, or quick settings). The state
    // broadcast comes from the system only, so the receiver is exported (delivered on every Android version).
    DisposableEffect(Unit) {
        val receiver = object : BroadcastReceiver() {
            override fun onReceive(ctx: Context, intent: Intent) { enabled = ble.enabled }
        }
        val registered = try {
            ContextCompat.registerReceiver(context, receiver, IntentFilter(BluetoothAdapter.ACTION_STATE_CHANGED), ContextCompat.RECEIVER_EXPORTED)
            true
        } catch (e: Exception) { Log.w("BluetoothSheet", "no state receiver", e); false }
        onDispose {
            ble.stop()
            if (registered) try { context.unregisterReceiver(receiver) } catch (_: IllegalArgumentException) { }
        }
    }
    // also when the app comes back to the front (Bluetooth turned on, or the permission allowed, in the system settings)
    LifecycleResumeEffect(Unit) {
        enabled = ble.enabled
        permitted = ble.hasPermissions()
        onPauseOrDispose { }
    }
    LaunchedEffect(enabled, permitted, attempt) {
        if (ble.available && permitted && enabled) {
            // just after the adapter comes on its scanner can be missing for a moment: one more try a second later
            if (!ble.start()) { delay(1_000); if (ble.enabled) ble.start() }
        } else ble.stop()
        started = true
    }
    val turnOn = rememberLauncherForActivityResult(ActivityResultContracts.StartActivityForResult()) { enabled = ble.enabled }

    val radioRows = radios.filter { it.looksLikeRadio }
    val shown = if (showAll) radioRows + radios.filterNot { it.looksLikeRadio } else radioRows
    val view = when {
        !ble.available -> BtView.UNAVAILABLE
        !permitted -> BtView.NO_PERMISSION
        !enabled -> BtView.OFF
        shown.isNotEmpty() -> BtView.LIST
        scanning || !started -> BtView.SCANNING
        else -> BtView.NONE
    }
    fun close() { ble.stop(); onClose() }

    Sheet(onDismiss = ::close) {
        SheetTitle(Texts.BT_TITLE)
        Spacer(Modifier.height(6.dp))
        Text(Texts.BT_HINT, style = MaterialTheme.typography.bodyMedium, color = Palette.text)
        if (Build.VERSION.SDK_INT <= Build.VERSION_CODES.R) {
            Text(Texts.BT_LOCATION, style = MaterialTheme.typography.bodySmall, color = Palette.dim, modifier = Modifier.padding(top = 4.dp))
        }
        Spacer(Modifier.height(10.dp))
        when (view) {
            BtView.UNAVAILABLE -> Line(Texts.BT_UNAVAILABLE, Palette.warn)
            BtView.NO_PERMISSION -> Line(Texts.btNoPermission(Build.VERSION.SDK_INT), Palette.warn)
            BtView.OFF -> {
                Line(Texts.BT_OFF, Palette.warn)
                Spacer(Modifier.height(6.dp))
                NeonButton(Labels.BT_TURN_ON) {
                    try { turnOn.launch(Intent(BluetoothAdapter.ACTION_REQUEST_ENABLE)) }
                    catch (e: Exception) { Log.w("BluetoothSheet", "no enable dialog", e) }   // SecurityException, no activity
                }
            }
            BtView.SCANNING -> Line(Texts.BT_SCANNING, Palette.dim)
            BtView.NONE -> Line(Texts.BT_NONE, Palette.dim)
            BtView.LIST -> Column(Modifier.fillMaxWidth().heightIn(max = 340.dp).verticalScroll(rememberScrollState())) {
                // keyed by address: a tap stays on the radio under the finger when the rows reorder
                shown.forEach { r -> key(r.address) { RadioRow(r, enabled = !state.busy) { ble.stop(); RadioService.useBluetooth(r); onClose() } } }
            }
        }
        if (view == BtView.LIST || view == BtView.SCANNING || view == BtView.NONE) {
            Spacer(Modifier.height(6.dp))
            Row(
                Modifier.fillMaxWidth()
                    .toggleable(value = showAll, role = Role.Switch, onValueChange = { showAll = it })
                    .padding(vertical = 4.dp),
                verticalAlignment = Alignment.CenterVertically,
            ) {
                Text(Labels.BT_SHOW_ALL, style = MaterialTheme.typography.bodyMedium, color = Palette.text, modifier = Modifier.weight(1f))
                Switch(checked = showAll, onCheckedChange = null, colors = SwitchDefaults.colors(checkedTrackColor = Palette.accent))
            }
        }
        Spacer(Modifier.height(12.dp))
        FlowRow(horizontalArrangement = Arrangement.spacedBy(8.dp, Alignment.End), verticalArrangement = Arrangement.spacedBy(4.dp),
            modifier = Modifier.fillMaxWidth()) {
            QuietButton(Labels.CANCEL, onClick = ::close)
            if (state.bluetooth) QuietButton(Labels.USE_CABLE, enabled = !state.busy) { ble.stop(); RadioService.useCable(); onClose() }
            if (view == BtView.NONE || (view == BtView.LIST && !scanning)) QuietButton(Labels.SEARCH_AGAIN) { attempt++ }
        }
    }
}

@Composable
private fun Line(text: String, color: Color) =
    Text(text, style = MaterialTheme.typography.bodyMedium, color = color, modifier = Modifier.padding(vertical = 4.dp))

/** One device: its name (or "(no name)") over the address tail, signal bars on the right. */
@Composable
private fun RadioRow(r: BleRadio, enabled: Boolean, onPick: () -> Unit) {
    Row(
        Modifier
            .fillMaxWidth()
            .padding(vertical = 3.dp)
            .background(Palette.panel, RoundedCornerShape(10.dp))
            .border(1.dp, if (r.looksLikeRadio) Palette.accent else Palette.border, RoundedCornerShape(10.dp))
            .clickable(enabled = enabled, onClick = onPick)
            .padding(horizontal = 12.dp, vertical = 8.dp),
        verticalAlignment = Alignment.CenterVertically,
    ) {
        Column(Modifier.weight(1f)) {
            Text(r.name.ifBlank { Texts.BT_NO_NAME }, style = MaterialTheme.typography.bodyLarge, color = if (enabled) Palette.text else Palette.dim)
            Text(Texts.addressTail(r.address), style = MaterialTheme.typography.labelMedium, color = Palette.dim)
        }
        SignalBars(BleRadios.signalBars(r.rssi))
    }
}

/** Four bars of rising height, [bars] of them lit. */
@Composable
private fun SignalBars(bars: Int) {
    val description = Texts.signalDescription(bars)
    Row(Modifier.semantics { contentDescription = description }, horizontalArrangement = Arrangement.spacedBy(2.dp), verticalAlignment = Alignment.Bottom) {
        for (i in 1..4) {
            Box(Modifier.width(4.dp).height((4 + 4 * i).dp).background(if (i <= bars) Palette.accent else Palette.border, RoundedCornerShape(1.dp)))
        }
    }
}
