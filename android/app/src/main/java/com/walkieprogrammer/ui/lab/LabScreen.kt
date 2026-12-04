package com.walkieprogrammer.ui.lab

import androidx.activity.compose.rememberLauncherForActivityResult
import androidx.activity.result.contract.ActivityResultContracts
import androidx.compose.foundation.background
import androidx.compose.foundation.horizontalScroll
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.ExperimentalLayoutApi
import androidx.compose.foundation.layout.FlowRow
import androidx.compose.foundation.layout.fillMaxSize
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.heightIn
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.layout.width
import androidx.compose.foundation.rememberScrollState
import androidx.compose.foundation.verticalScroll
import androidx.compose.material3.HorizontalDivider
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.Text
import androidx.compose.runtime.Composable
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.remember
import androidx.compose.runtime.rememberCoroutineScope
import androidx.compose.runtime.setValue
import androidx.compose.ui.Modifier
import androidx.compose.ui.platform.LocalContext
import androidx.compose.ui.unit.dp
import com.walkieprogrammer.files.SafFiles
import com.walkieprogrammer.model.FileEntry
import com.walkieprogrammer.py.WalkieError
import com.walkieprogrammer.radio.Notice
import com.walkieprogrammer.radio.RadioService
import com.walkieprogrammer.radio.UiState
import com.walkieprogrammer.radio.portLabel
import com.walkieprogrammer.ui.dialogs.CheckRow
import com.walkieprogrammer.ui.dialogs.ConfirmDialog
import com.walkieprogrammer.ui.dialogs.Note
import com.walkieprogrammer.ui.theme.Palette
import com.walkieprogrammer.ui.widgets.Dropdown
import com.walkieprogrammer.ui.widgets.Field
import com.walkieprogrammer.ui.widgets.NeonButton
import com.walkieprogrammer.ui.widgets.QuietButton
import com.walkieprogrammer.ui.widgets.SelectedButton
import com.walkieprogrammer.ui.widgets.BackTitle
import com.walkieprogrammer.ui.Labels
import com.walkieprogrammer.ui.Texts
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.launch
import kotlinx.coroutines.withContext
import kotlinx.serialization.json.JsonArray
import kotlinx.serialization.json.JsonObject
import kotlinx.serialization.json.JsonPrimitive
import kotlinx.serialization.json.buildJsonArray
import kotlinx.serialization.json.buildJsonObject
import kotlinx.serialization.json.int
import kotlinx.serialization.json.jsonArray
import kotlinx.serialization.json.jsonObject
import kotlinx.serialization.json.jsonPrimitive
import java.io.File

private enum class Station(val label: String) {
    PROBE(Labels.LAB_PROBE), LISTEN(Labels.LAB_LISTEN), TRACES(Labels.LAB_TRACES), REPLAY(Labels.LAB_REPLAY), FIND(Labels.LAB_FIND), BUILD(Labels.LAB_BUILD)
}

/** Shared between the stations, like the Windows RadioLabWindow's instance state. */
private class LabState {
    var tracePath by mutableStateOf("")
    var baud by mutableStateOf("9600")
    var imageA by mutableStateOf("")
    var imageB by mutableStateOf("")
    var known by mutableStateOf("1=430.125, 2=431.125")
    var tone by mutableStateOf("67.0")
    var layoutJson by mutableStateOf<String?>(null)
    val spec = mutableMapOf<String, String>().withDefault { "" }
    var specVersion by mutableStateOf(0)
    var skipMeansScan by mutableStateOf(false)
    val logs = mutableMapOf<Station, String>()
    var logVersion by mutableStateOf(0)

    fun say(st: Station, line: String) { logs[st] = (logs[st] ?: "") + line + "\n"; logVersion++ }
    fun clear(st: Station) { logs[st] = ""; logVersion++ }
    fun setSpec(key: String, value: String) { spec[key] = value; specVersion++ }
}

private val SPEC_DEFAULTS = mapOf(
    "name" to "", "vendor" to "", "model" to "", "baud" to "9600", "read_trace" to "", "write_trace" to "",
    "count" to "16", "base" to "16", "stride" to "16", "rx_offset" to "0", "rx_nbytes" to "4", "rx_enc" to "bcd_le",
    "rx_unit" to "10", "tx_offset" to "4", "rx_tone_offset" to "", "tx_tone_offset" to "", "tone_enc" to "tone888",
    "flags_offset" to "", "high_power_bit" to "", "narrow_bit" to "", "skip_bit" to "", "name_offset" to "",
    "name_length" to "", "band_lo" to "400", "band_hi" to "480",
)

/** RADIO LAB: the stations of the Windows lab window (Probe, Listen, Replay, Find fields, Build driver), with Traces (import) in place of Capture. [onBack] returns to Advanced. */
@OptIn(ExperimentalLayoutApi::class)
@Composable
fun LabScreen(state: UiState, onBack: () -> Unit) {
    val lab = remember { LabState().also { l -> SPEC_DEFAULTS.forEach { (k, v) -> l.spec[k] = v } } }
    var station by remember { mutableStateOf(Station.PROBE) }
    Column(Modifier.fillMaxSize().padding(horizontal = 8.dp)) {
        BackTitle(Labels.LAB, onBack)
        // the probe walks every family at every baud: cable only (the Bluetooth design's ruling)
        if (state.bluetooth) Note(Texts.LAB_NO_BLUETOOTH, Palette.warn)
        FlowRow(horizontalArrangement = Arrangement.spacedBy(6.dp), verticalArrangement = Arrangement.spacedBy(4.dp), modifier = Modifier.padding(vertical = 6.dp)) {
            Station.entries.forEach { s -> if (s == station) SelectedButton(s.label) else QuietButton(s.label) { station = s } }
        }
        HorizontalDivider(color = Palette.border)
        Column(Modifier.fillMaxSize().verticalScroll(rememberScrollState()).padding(top = 6.dp)) {
            when (station) {
                Station.PROBE -> ProbeStation(state, lab)
                Station.LISTEN -> ListenStation(state, lab)
                Station.TRACES -> TracesStation(state, lab)
                Station.REPLAY -> ReplayStation(state, lab)
                Station.FIND -> FindStation(state, lab)
                Station.BUILD -> BuildStation(state, lab)
            }
        }
    }
}

@Composable
private fun LogBox(lab: LabState, st: Station) {
    lab.logVersion // read for recomposition
    Column(Modifier.fillMaxWidth().heightIn(min = 120.dp, max = 420.dp).background(Palette.field).padding(6.dp).verticalScroll(rememberScrollState())) {
        Text(lab.logs[st] ?: "", style = MaterialTheme.typography.bodySmall, color = Palette.text, modifier = Modifier.horizontalScroll(rememberScrollState()))
    }
}

/** The port the Lab's buttons name: the cable's label or the demo radio; with a Bluetooth port (buttons off) its label. */
private fun labPortLabel(state: UiState): String =
    if (state.bluetooth) state.cable.portLabel()
    else state.ports.firstOrNull { it.id == state.selectedPortId }?.label
        ?: if (state.selectedPortId == com.walkieprogrammer.radio.DEMO_PORT_ID) "the demo radio" else state.selectedPortId ?: "(no port)"

private fun fail(e: Exception) {
    val text = (e as? WalkieError)?.text ?: "${e::class.simpleName}: ${e.message}"
    RadioService.setStatus("Failed: $text")
    RadioService.notify(Notice("Lab", text))
}

// ------------------------------------------------------------------------------------------ Probe
@Composable
private fun ProbeStation(state: UiState, lab: LabState) {
    val portLabel = labPortLabel(state)
    Note("Sends every known handshake (CHIRP families, Baofeng GMSK with its dealer passwords, UV-5R, UV-17 Pro, Retevis, " +
        "Quansheng and others) at each common baud rate and shows what the radio answers. Read-only. Takes about a minute.")
    NeonButton(Labels.labRunProbe(portLabel), enabled = state.ready && !state.busy && !state.bluetooth) {
        lab.clear(Station.PROBE); lab.say(Station.PROBE, "Probing $portLabel (about a minute).")
        RadioService.run("Probing", showRaw = true) { device, progress, cancel ->
            val r = RadioService.api.labProbe(device!!, progress, cancel)
            lab.say(Station.PROBE, r["report"]!!.jsonPrimitive.content)
            lab.say(Station.PROBE, "\nSilent handshakes:")
            r["silent"]!!.jsonArray.forEach { lab.say(Station.PROBE, "  " + it.jsonPrimitive.content) }
            "Probe finished: ${r["answered"]!!.jsonPrimitive.content} of ${r["total"]!!.jsonPrimitive.content} handshakes answered."
        }
    }
    LogBox(lab, Station.PROBE)
}

// ------------------------------------------------------------------------------------------ Listen
@Composable
private fun ListenStation(state: UiState, lab: LabState) {
    val portLabel = labPortLabel(state)
    // 0 = every rate for 8 s each; a rate = that rate alone for ONE_BAUD_SECONDS (a radio can take 6 s to power off and on)
    var baud by remember { mutableStateOf(0) }
    val seconds = if (baud == 0) 8 else ONE_BAUD_SECONDS
    Note("Pick a baud rate, or all of them. Press Listen, then switch the radio off and on again while the status line " +
        "counts down; a radio that takes a few seconds to power up needs one baud rate and the long window. Press PTT or " +
        "turn the knob only if you are told to. The app sends nothing to the radio; it only records what the radio " +
        "sends: ${if (baud == 0) "about 8 seconds per baud rate" else "$ONE_BAUD_SECONDS seconds at $baud baud"}.")
    FlowRow(horizontalArrangement = Arrangement.spacedBy(6.dp), verticalArrangement = Arrangement.spacedBy(4.dp), modifier = Modifier.padding(vertical = 4.dp)) {
        (listOf(0) + LISTEN_BAUDS).forEach { b ->
            val label = if (b == 0) "All" else b.toString()
            if (b == baud) SelectedButton(label) else QuietButton(label, enabled = !state.busy) { baud = b }
        }
    }
    NeonButton(Labels.labRunListen(portLabel), enabled = state.ready && !state.busy && !state.bluetooth) {
        val where = if (baud == 0) "about 8 seconds per baud rate" else "$ONE_BAUD_SECONDS seconds at $baud baud"
        lab.clear(Station.LISTEN); lab.say(Station.LISTEN, "Listening on $portLabel, $where. Watch the status line.")
        val rates = if (baud == 0) "" else baud.toString()
        RadioService.run("Listening", showRaw = true) { device, progress, cancel ->
            val r = RadioService.api.labListen(device!!, progress, cancel, seconds, rates)
            lab.say(Station.LISTEN, r["report"]!!.jsonPrimitive.content)
            val heard = r["heard"]!!.jsonPrimitive.int
            val listened = r["listened"]!!.jsonPrimitive.int
            when {
                heard > 0 -> "Listen finished: the radio sent $heard ${if (heard == 1) "byte" else "bytes"}."
                listened == 0 && r["errors"]!!.jsonPrimitive.int > 0 -> "Listen finished: could not listen: the cable did not open."
                else -> "Listen finished: the radio sent nothing at $listened ${if (listened == 1) "baud rate" else "baud rates"}."
            }
        }
    }
    LogBox(lab, Station.LISTEN)
}

private val LISTEN_BAUDS = listOf(1200, 2400, 4800, 9600, 19200, 38400, 57600, 115200)
private const val ONE_BAUD_SECONDS = 30

// ------------------------------------------------------------------------------------------ Traces
@Composable
private fun TracesStation(state: UiState, lab: LabState) {
    val context = LocalContext.current
    val scope = rememberCoroutineScope()
    var traces by remember { mutableStateOf<List<FileEntry>>(emptyList()) }
    var refresh by remember { mutableStateOf(0) }
    androidx.compose.runtime.LaunchedEffect(refresh, lab.logVersion) {
        traces = try { withContext(Dispatchers.IO) { RadioService.api.listFiles("traces") } } catch (_: Exception) { emptyList() }
    }
    val pick = rememberLauncherForActivityResult(ActivityResultContracts.OpenDocument()) { uri ->
        uri ?: return@rememberLauncherForActivityResult
        scope.launch {
            try {
                val file = withContext(Dispatchers.IO) { SafFiles.importToCache(context, uri) }
                val r = withContext(Dispatchers.IO) { RadioService.api.labImportTrace(file.absolutePath) }
                lab.tracePath = r["path"]!!.jsonPrimitive.content
                lab.say(Station.TRACES, "imported ${File(lab.tracePath).name}: ${r["frames"]!!.jsonPrimitive.content} frames, " +
                    "${r["exchanges"]!!.jsonPrimitive.content} exchanges, ${r["blocks"]!!.jsonPrimitive.content} read blocks; ${r["how"]!!.jsonPrimitive.content}" +
                    (if (r["has_write"]!!.jsonPrimitive.content == "true") "; write session with ${r["write_blocks"]!!.jsonPrimitive.content} blocks" else "; no write session"))
                refresh++
            } catch (e: Exception) { fail(e) }
        }
    }
    Note("Capture is not possible on Android (no virtual COM ports). Record the factory software or CHIRP on a PC and import the " +
        "trace here: our frame-log format or CHIRP's chirp-trace-*.txt. Traces feed Replay and Build driver.")
    FlowRow(horizontalArrangement = Arrangement.spacedBy(6.dp)) {
        NeonButton(Labels.LAB_IMPORT_TRACE, enabled = state.ready) { pick.launch(arrayOf("*/*")) }
        QuietButton(Labels.LAB_ASSEMBLE, enabled = lab.tracePath.isNotEmpty()) {
            scope.launch {
                try {
                    val r = withContext(Dispatchers.IO) { RadioService.api.labAssemble(lab.tracePath) }
                    lab.imageA = r["bin_path"]!!.jsonPrimitive.content
                    lab.say(Station.TRACES, "${r["how"]!!.jsonPrimitive.content}; saved ${lab.imageA} (now image A in Find fields)")
                } catch (e: Exception) { fail(e) }
            }
        }
    }
    Note("Selected trace: ${lab.tracePath.ifEmpty { "none" }}", Palette.accent)
    if (traces.isNotEmpty()) {
        Text("Imported traces", style = MaterialTheme.typography.labelLarge, color = Palette.accent2)
        traces.forEach { t -> QuietButton(t.name) { lab.tracePath = t.path; lab.say(Station.TRACES, "selected ${t.name}") } }
    }
    LogBox(lab, Station.TRACES)
}

// ------------------------------------------------------------------------------------------ Replay
@Composable
private fun ReplayStation(state: UiState, lab: LabState) {
    val context = LocalContext.current
    val scope = rememberCoroutineScope()
    var restoreImage by remember { mutableStateOf<String?>(null) }
    var restoreBlocks by remember { mutableStateOf(0) }
    val pickImage = rememberLauncherForActivityResult(ActivityResultContracts.OpenDocument()) { uri ->
        uri ?: return@rememberLauncherForActivityResult
        scope.launch {
            try {
                val file = withContext(Dispatchers.IO) { SafFiles.importToCache(context, uri) }
                restoreBlocks = withContext(Dispatchers.IO) { RadioService.api.labWriteBlocks(lab.tracePath) }
                restoreImage = file.absolutePath
            } catch (e: Exception) { fail(e) }
        }
    }
    Note("Replays a recorded read session on the radio and saves the replies as an image (a backup of any radio whose factory " +
        "software works). Restore replays a recorded write session with the payloads taken from an image.")
    Note("Trace: ${lab.tracePath.ifEmpty { "none (import one under Traces)" }}", Palette.accent)
    Field(lab.baud, { lab.baud = it }, "Baud", Modifier.width(160.dp))
    FlowRow(horizontalArrangement = Arrangement.spacedBy(6.dp), verticalArrangement = Arrangement.spacedBy(4.dp)) {
        NeonButton(Labels.LAB_REPLAY_READ, enabled = state.ready && !state.busy && !state.bluetooth && lab.tracePath.isNotEmpty()) {
            val trace = lab.tracePath; val baud = lab.baud.toIntOrNull() ?: 9600
            lab.say(Station.REPLAY, "replaying ${File(trace).name} @ $baud.")
            RadioService.run("Replaying", showRaw = true) { device, progress, cancel ->
                val r = RadioService.api.labReplayRead(device!!, trace, baud, progress, cancel)
                lab.imageA = r["bin_path"]!!.jsonPrimitive.content
                lab.say(Station.REPLAY, "ok (${r["mismatches"]!!.jsonPrimitive.content} replies differed from the recording, normal for data); ${r["how"]!!.jsonPrimitive.content}")
                lab.say(Station.REPLAY, "backup saved: ${lab.imageA}")
                "Replay backup saved: ${File(lab.imageA).name}"
            }
        }
        QuietButton(Labels.LAB_REPLAY_WRITE, enabled = state.ready && !state.busy && !state.bluetooth && lab.tracePath.isNotEmpty()) { pickImage.launch(arrayOf("*/*")) }
    }
    LogBox(lab, Station.REPLAY)
    restoreImage?.let { img ->
        ConfirmDialog(Labels.RESTORE, "Replay the write session of ${File(lab.tracePath).name} including $restoreBlocks write blocks with data from " +
            "${File(img).name} to the radio?\n\nThis changes the radio. Acks must match the recording or the replay stops.", yes = Labels.RESTORE, danger = true, yesEnabled = !state.bluetooth,
            onYes = {
                restoreImage = null
                val trace = lab.tracePath; val baud = lab.baud.toIntOrNull() ?: 9600
                RadioService.run("Restoring", showRaw = true) { device, progress, cancel ->
                    val r = RadioService.api.labReplayWrite(device!!, trace, img, baud, progress, cancel)
                    val ok = r["ok"]!!.jsonPrimitive.content == "true"
                    lab.say(Station.REPLAY, if (ok) "write replay complete" else "stopped: ${r["error"]!!.jsonPrimitive.content}")
                    if (ok) "Restore complete." else "Restore stopped: ${r["error"]!!.jsonPrimitive.content}"
                }
            }, onNo = { restoreImage = null })
    }
}

// ------------------------------------------------------------------------------------------ Find fields
@Composable
private fun FindStation(state: UiState, lab: LabState) {
    val context = LocalContext.current
    val scope = rememberCoroutineScope()
    var backups by remember { mutableStateOf<List<FileEntry>>(emptyList()) }
    androidx.compose.runtime.LaunchedEffect(Unit) {
        backups = try { withContext(Dispatchers.IO) { RadioService.api.listFiles("backups") + RadioService.api.listFiles("exports") } } catch (_: Exception) { emptyList() }
    }
    var target by remember { mutableStateOf("A") }
    val pick = rememberLauncherForActivityResult(ActivityResultContracts.OpenDocument()) { uri ->
        uri ?: return@rememberLauncherForActivityResult
        scope.launch {
            try {
                val f = withContext(Dispatchers.IO) { SafFiles.importToCache(context, uri) }
                if (target == "A") lab.imageA = f.absolutePath else lab.imageB = f.absolutePath
            } catch (e: Exception) { fail(e) }
        }
    }
    val images = backups.filter { it.name.endsWith(".bin") || it.name.endsWith(".img") }
    Note("Image A is the radio as read. Tell the lab two or more channel frequencies you know are on the radio and it finds the " +
        "channel table. Read the radio again after changing one setting and load it as image B to see which bytes changed.")
    ImagePicker("Image A", lab.imageA, images, { lab.imageA = it }) { target = "A"; pick.launch(arrayOf("*/*")) }
    ImagePicker("Image B", lab.imageB, images, { lab.imageB = it }) { target = "B"; pick.launch(arrayOf("*/*")) }
    Field(lab.known, { lab.known = it }, "Known channels (N=MHz, comma separated)", Modifier.fillMaxWidth())
    Field(lab.tone, { lab.tone = it }, "Tone", Modifier.width(160.dp))
    FlowRow(horizontalArrangement = Arrangement.spacedBy(6.dp)) {
        NeonButton(Labels.LAB_FIND_RUN, enabled = lab.imageA.isNotEmpty()) {
            scope.launch {
                try {
                    val known = buildJsonArray {
                        lab.known.split(",").forEach { item ->
                            val (n, mhz) = item.split("=").map { it.trim() }.let { if (it.size == 2) it else return@forEach }
                            add(buildJsonArray { add(JsonPrimitive(n.toInt())); add(JsonPrimitive(mhz.toDouble())) })
                        }
                    }
                    val r = withContext(Dispatchers.IO) { RadioService.api.labFind(lab.imageA, known.toString(), lab.tone) }
                    lab.clear(Station.FIND)
                    lab.say(Station.FIND, "image ${r["size"]!!.jsonPrimitive.content} bytes")
                    r["hits"]!!.jsonObject.forEach { (n, hits) -> lab.say(Station.FIND, "ch $n found at: " + (hits.jsonArray.joinToString(", ") { it.jsonPrimitive.content }.ifEmpty { "nowhere" })) }
                    val layouts = r["layouts"]!!.jsonArray
                    if (layouts.isNotEmpty()) {
                        lab.say(Station.FIND, "Best channel layout: " + layouts[0].jsonObject["label"]!!.jsonPrimitive.content)
                        layouts.drop(1).forEach { lab.say(Station.FIND, "  also possible: " + it.jsonObject["label"]!!.jsonPrimitive.content) }
                        lab.layoutJson = layouts[0].toString()
                    } else if (known.size >= 2) lab.say(Station.FIND, "no consistent layout; try different channels or units")
                    val th = r["tone_hits"]!!.jsonArray
                    if (th.isNotEmpty()) lab.say(Station.FIND, "tone inside channel 1's record at: " + th.joinToString(", ") { "record offset ${it.jsonObject["record_offset"]!!.jsonPrimitive.content} (${it.jsonObject["enc"]!!.jsonPrimitive.content})" })
                    r["spec"]!!.jsonObject.forEach { (k, v) -> lab.setSpec(k, v.jsonPrimitive.content) }
                    if (lab.spec.getValue("read_trace").isEmpty()) lab.setSpec("read_trace", lab.tracePath)
                    if (r["spec"]!!.jsonObject.isNotEmpty()) lab.say(Station.FIND, "Build driver form filled from this layout.")
                } catch (e: Exception) { fail(e) }
            }
        }
        QuietButton(Labels.LAB_DIFF, enabled = lab.imageA.isNotEmpty() && lab.imageB.isNotEmpty()) {
            scope.launch {
                try {
                    val r = withContext(Dispatchers.IO) { RadioService.api.labDiff(lab.imageA, lab.imageB, lab.layoutJson) }
                    val ranges = r["ranges"]!!.jsonArray
                    lab.say(Station.FIND, "${ranges.size} changed ranges:")
                    ranges.forEach { x ->
                        val o = x.jsonObject
                        val extra = o["channel"]?.let { "   (channel ${it.jsonPrimitive.content}, record offset ${o["record_offset"]!!.jsonPrimitive.content})" } ?: ""
                        lab.say(Station.FIND, "  " + o["label"]!!.jsonPrimitive.content + extra)
                    }
                    r["bits"]!!.jsonArray.forEach { b ->
                        val o = b.jsonObject
                        lab.say(Station.FIND, "  byte 0x%04x: bits %s changed (%02x -> %02x)".format(o["offset"]!!.jsonPrimitive.content.toInt(),
                            o["bits"]!!.jsonArray.map { it.jsonPrimitive.content }, o["before"]!!.jsonPrimitive.content.toInt(), o["after"]!!.jsonPrimitive.content.toInt()))
                    }
                } catch (e: Exception) { fail(e) }
            }
        }
    }
    LogBox(lab, Station.FIND)
}

@Composable
private fun ImagePicker(label: String, value: String, choices: List<FileEntry>, onPick: (String) -> Unit, onBrowse: () -> Unit) {
    Text(label, style = MaterialTheme.typography.labelLarge, color = Palette.accent2)
    FlowRow(horizontalArrangement = Arrangement.spacedBy(6.dp), verticalArrangement = Arrangement.spacedBy(4.dp)) {
        Dropdown(options = choices.map { it.name }, selected = if (value.isEmpty()) "(none)" else File(value).name,
            onSelected = { name -> choices.firstOrNull { it.name == name }?.let { onPick(it.path) } }, modifier = Modifier.width(300.dp))
        QuietButton(Labels.LAB_BROWSE, onClick = onBrowse)
    }
}

// ------------------------------------------------------------------------------------------ Build driver
@OptIn(ExperimentalLayoutApi::class)
@Composable
private fun BuildStation(state: UiState, lab: LabState) {
    val scope = rememberCoroutineScope()
    lab.specVersion
    val fields = listOf(
        "Name" to "name", "Vendor" to "vendor", "Model" to "model", "Baud" to "baud", "Read trace" to "read_trace", "Write trace (optional)" to "write_trace",
        "Channel count" to "count", "Table base (bytes)" to "base", "Record stride" to "stride", "RX offset" to "rx_offset", "RX bytes" to "rx_nbytes",
        "RX encoding (bcd_le/bcd_be/u_le/u_be)" to "rx_enc", "RX unit Hz" to "rx_unit", "TX offset (blank = same as RX)" to "tx_offset",
        "RX tone offset" to "rx_tone_offset", "TX tone offset" to "tx_tone_offset", "Tone encoding (tone888/uv17/u16be_tenths/bcd_be_tenths)" to "tone_enc",
        "Flags byte offset" to "flags_offset", "High-power bit" to "high_power_bit", "Narrow bit" to "narrow_bit", "Skip bit" to "skip_bit",
        "Name offset" to "name_offset", "Name length" to "name_length", "Band low MHz" to "band_lo", "Band high MHz" to "band_hi",
    )

    fun spec(): JsonObject {
        val v = lab.spec
        fun i(k: String) = v.getValue(k).trim().toInt()
        if (v.getValue("name").isBlank()) throw IllegalArgumentException("give the driver a name")
        val rx = buildJsonObject { put("offset", JsonPrimitive(i("rx_offset"))); put("nbytes", JsonPrimitive(i("rx_nbytes"))); put("enc", JsonPrimitive(v.getValue("rx_enc"))); put("unit", JsonPrimitive(i("rx_unit"))) }
        val ch = buildJsonObject {
            put("count", JsonPrimitive(i("count"))); put("base", JsonPrimitive(i("base"))); put("stride", JsonPrimitive(i("stride"))); put("rx", rx)
            if (v.getValue("tx_offset").isNotBlank()) put("tx", buildJsonObject { put("offset", JsonPrimitive(i("tx_offset"))); put("nbytes", JsonPrimitive(i("rx_nbytes"))); put("enc", JsonPrimitive(v.getValue("rx_enc"))); put("unit", JsonPrimitive(i("rx_unit"))) })
            if (v.getValue("rx_tone_offset").isNotBlank()) put("rx_tone", buildJsonObject { put("offset", JsonPrimitive(i("rx_tone_offset"))); put("enc", JsonPrimitive(v.getValue("tone_enc"))) })
            if (v.getValue("tx_tone_offset").isNotBlank()) put("tx_tone", buildJsonObject { put("offset", JsonPrimitive(i("tx_tone_offset"))); put("enc", JsonPrimitive(v.getValue("tone_enc"))) })
            if (v.getValue("flags_offset").isNotBlank()) put("flags", buildJsonObject {
                put("offset", JsonPrimitive(i("flags_offset"))); put("skip_means_scan", JsonPrimitive(lab.skipMeansScan))
                listOf("high_power" to "high_power_bit", "narrow" to "narrow_bit", "skip" to "skip_bit").forEach { (key, bit) -> if (v.getValue(bit).isNotBlank()) put(key, JsonPrimitive(i(bit))) }
            })
            if (v.getValue("name_offset").isNotBlank() && v.getValue("name_length").isNotBlank()) put("name", buildJsonObject { put("offset", JsonPrimitive(i("name_offset"))); put("length", JsonPrimitive(i("name_length"))); put("pad", JsonPrimitive(255)) })
        }
        return buildJsonObject {
            put("name", JsonPrimitive(v.getValue("name"))); put("vendor", JsonPrimitive(v.getValue("vendor").ifBlank { "Lab" })); put("model", JsonPrimitive(v.getValue("model").ifBlank { v.getValue("name") }))
            put("baud", JsonPrimitive(v.getValue("baud").trim().toIntOrNull() ?: 9600)); put("read_trace", JsonPrimitive(v.getValue("read_trace"))); put("channels", ch)
            put("bands", JsonArray(listOf(JsonArray(listOf(JsonPrimitive(Math.round(v.getValue("band_lo").toDouble() * 1e6)), JsonPrimitive(Math.round(v.getValue("band_hi").toDouble() * 1e6)))))))
            if (v.getValue("write_trace").isNotBlank()) put("write_trace", JsonPrimitive(v.getValue("write_trace")))
            if (lab.imageA.isNotEmpty()) put("image_size", JsonPrimitive(File(lab.imageA).length()))
        }
    }

    Note("Fill in what the lab found (offsets are inside one channel record) and save. The radio then appears in the RADIO picker as " +
        "'Lab: <name>' with read via replay, editing, and write via the recorded write session.")
    FlowRow(horizontalArrangement = Arrangement.spacedBy(6.dp), verticalArrangement = Arrangement.spacedBy(2.dp)) {
        fields.forEach { (label, key) ->
            Field(lab.spec.getValue(key), { lab.setSpec(key, it) }, label, Modifier.width(if (key.endsWith("trace")) 330.dp else 200.dp))
        }
    }
    CheckRow("skip bit set means 'included in scan'", lab.skipMeansScan) { lab.skipMeansScan = it }
    FlowRow(horizontalArrangement = Arrangement.spacedBy(6.dp)) {
        QuietButton(Labels.LAB_USE_TRACE, enabled = lab.tracePath.isNotEmpty()) { lab.setSpec("read_trace", lab.tracePath) }
        QuietButton(Labels.LAB_PREVIEW, enabled = lab.imageA.isNotEmpty()) {
            scope.launch {
                try {
                    val r = withContext(Dispatchers.IO) { RadioService.api.labPreviewSpec(spec().toString(), lab.imageA) }
                    lab.clear(Station.BUILD)
                    r["rows"]!!.jsonArray.forEach { x ->
                        val o = x.jsonObject
                        lab.say(Station.BUILD, "%3s %10s %10s %7s %7s %-6s %s %s %s".format(o["number"]!!.jsonPrimitive.content, o["rx"]!!.jsonPrimitive.content,
                            o["tx"]!!.jsonPrimitive.content, o["rx_tone"]!!.jsonPrimitive.content.ifEmpty { "-" }, o["tx_tone"]!!.jsonPrimitive.content.ifEmpty { "-" },
                            o["power"]!!.jsonPrimitive.content, o["bw"]!!.jsonPrimitive.content, if (o["skip"]!!.jsonPrimitive.content == "S") "skip" else "", o["name"]!!.jsonPrimitive.content))
                    }
                    lab.say(Station.BUILD, "${r["count"]!!.jsonPrimitive.content} channels decoded")
                } catch (e: Exception) { if (e is IllegalArgumentException) lab.say(Station.BUILD, "cannot decode: ${e.message}") else fail(e) }
            }
        }
        NeonButton(Labels.LAB_SAVE_DRIVER, enabled = state.ready) {
            scope.launch {
                try {
                    val r = withContext(Dispatchers.IO) { RadioService.api.labSaveSpec(spec().toString()) }
                    lab.say(Station.BUILD, "saved ${r["path"]!!.jsonPrimitive.content}; it is now in the RADIO picker under Lab drivers as ${r["model"]!!.jsonPrimitive.content}")
                    RadioService.refreshModelsAsync()
                    RadioService.setStatus("Lab driver saved: ${r["model"]!!.jsonPrimitive.content}")
                } catch (e: Exception) { if (e is IllegalArgumentException) lab.say(Station.BUILD, "cannot save: ${e.message}") else fail(e) }
            }
        }
    }
    LogBox(lab, Station.BUILD)
}
