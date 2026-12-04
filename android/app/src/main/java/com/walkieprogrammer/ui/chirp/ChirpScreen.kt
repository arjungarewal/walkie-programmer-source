package com.walkieprogrammer.ui.chirp

import androidx.compose.foundation.background
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.ExperimentalLayoutApi
import androidx.compose.foundation.layout.FlowRow
import androidx.compose.foundation.layout.fillMaxSize
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.heightIn
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.rememberScrollState
import androidx.compose.foundation.verticalScroll
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.Text
import androidx.compose.runtime.Composable
import androidx.compose.runtime.LaunchedEffect
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.remember
import androidx.compose.runtime.rememberCoroutineScope
import androidx.compose.runtime.setValue
import androidx.compose.ui.Modifier
import androidx.compose.ui.platform.LocalContext
import androidx.compose.ui.unit.dp
import com.walkieprogrammer.chirp.ChirpUpdater
import com.walkieprogrammer.radio.RadioService
import com.walkieprogrammer.radio.UiState
import com.walkieprogrammer.ui.dialogs.Note
import com.walkieprogrammer.ui.theme.Palette
import com.walkieprogrammer.ui.widgets.NeonButton
import com.walkieprogrammer.ui.widgets.QuietButton
import com.walkieprogrammer.ui.widgets.BackTitle
import com.walkieprogrammer.ui.Labels
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.launch
import kotlinx.coroutines.withContext
import kotlinx.serialization.json.JsonObject
import kotlinx.serialization.json.jsonObject
import kotlinx.serialization.json.jsonPrimitive

private fun JsonObject.str(key: String): String? = this[key]?.let { v -> if (v is kotlinx.serialization.json.JsonNull) null else v.jsonPrimitive.content }

/** CHIRP library: installed commit, check for updates, install with self-check and rollback, roll back. [onBack] returns to Advanced. */
@OptIn(ExperimentalLayoutApi::class)
@Composable
fun ChirpScreen(state: UiState, onBack: () -> Unit) {
    val context = LocalContext.current
    val scope = rememberCoroutineScope()
    var info by remember { mutableStateOf<JsonObject?>(null) }
    var check by remember { mutableStateOf<JsonObject?>(null) }
    var log by remember { mutableStateOf("") }
    var busy by remember { mutableStateOf(false) }
    fun say(line: String) { log += line + "\n" }

    suspend fun refreshInfo() {
        info = try { withContext(Dispatchers.IO) { RadioService.api.chirpInfo() } } catch (e: Exception) { say("cannot read library info: ${e.message}"); null }
    }
    LaunchedEffect(state.ready) { if (state.ready) refreshInfo() }

    val stateObj = info?.get("state")?.jsonObject
    val summary = info?.let { i ->
        "Installed: ${i.str("radios") ?: "?"} radios, commit ${(i.str("commit") ?: "?").take(10)}" +
            (stateObj?.str("verified_at")?.let { ", verified ${it.take(10)}" } ?: "") +
            ". Native drivers always take priority over CHIRP's for the same radio."
    } ?: "CHIRP library: reading."
    val canRollback = stateObj?.str("previous_commit") != null
    val target = check?.get("target")?.let { if (it is JsonObject) it else null }
    val updateAvailable = check?.str("update_available") == "true" && target != null

    Column(Modifier.fillMaxSize().padding(horizontal = 8.dp).verticalScroll(rememberScrollState())) {
        BackTitle(Labels.CHIRP_LIBRARY, onBack)
        Text("CHIRP driver library", style = MaterialTheme.typography.titleMedium, color = Palette.accent2, modifier = Modifier.padding(vertical = 6.dp))
        Text(summary, style = MaterialTheme.typography.bodyMedium)
        Note("CHIRP (GPL v3, github.com/kk7ds/chirp) is embedded as a driver library, separate from the CHIRP program. " +
            "Check asks CHIRP's own 'latest build' endpoint and GitHub for the matching commit. Install downloads that commit's source, " +
            "swaps lib/chirp, keeps the previous copy, and runs a self-check in a fresh Python process: every driver must load and the " +
            "fixture image must decode and re-encode byte for byte, else the previous copy is restored.")
        FlowRow(horizontalArrangement = Arrangement.spacedBy(6.dp), verticalArrangement = Arrangement.spacedBy(4.dp), modifier = Modifier.padding(vertical = 6.dp)) {
            NeonButton(Labels.CHIRP_CHECK, enabled = state.ready && !busy) {
                busy = true; say("Asking chirpmyradio.com and GitHub.")
                scope.launch {
                    try {
                        val r = ChirpUpdater.check()
                        check = r
                        val t = r["target"]?.let { if (it is JsonObject) it else null }
                        say("CHIRP's published build: ${r.str("official_latest") ?: "unknown"}")
                        say("Matching commit: ${(t?.str("sha") ?: "?").take(10)} (${t?.str("date") ?: "?"})")
                        say("Installed commit: ${(r.str("installed_commit") ?: "?").take(10)}")
                        say(if (r.str("update_available") == "true") "An update is available. Install runs a self-check and rolls back on failure." else "You are up to date.")
                    } catch (e: Exception) { say("check failed: ${e.message}") } finally { busy = false }
                }
            }
            NeonButton(Labels.CHIRP_INSTALL, enabled = state.ready && !busy && updateAvailable) {
                val sha = target!!.str("sha")!!
                busy = true; say("Downloading commit ${sha.take(10)} from GitHub.")
                scope.launch {
                    try {
                        var lastPct = -1
                        val zip = ChirpUpdater.download(context, sha) { done, total ->
                            val pct = if (total > 0) (done * 100 / total).toInt() else -1
                            if (pct != lastPct && pct % 10 == 0) { lastPct = pct; scope.launch { say("  downloaded $pct%") } }
                        }
                        say("downloaded ${zip.length() / 1024} KB")
                        val r = ChirpUpdater.installAndVerify(context, zip, sha) { say(it) }
                        if (r.str("ok") == "true") {
                            say("Installed and verified ${sha.take(10)}. Restart the app to use the new drivers.")
                            RadioService.notify(com.walkieprogrammer.radio.Notice("CHIRP library updated", "Restart the app to load the new drivers."))
                        } else {
                            say("Self-check failed; rolled back to ${(r.str("rolled_back_to") ?: "bundled copy").take(10)}.")
                        }
                        refreshInfo(); check = null
                    } catch (e: Exception) { say("update failed: ${e.message}") } finally { busy = false }
                }
            }
            QuietButton(Labels.CHIRP_ROLL_BACK, enabled = state.ready && !busy && canRollback) {
                busy = true; say("Rolling back to the previous commit.")
                scope.launch {
                    try {
                        val r = ChirpUpdater.rollback { say(it) }
                        say("Rolled back to ${(r.str("rolled_back_to") ?: "?").take(10)}. Restart the app.")
                        refreshInfo()
                    } catch (e: Exception) { say("rollback failed: ${e.message}") } finally { busy = false }
                }
            }
            QuietButton(Labels.CLEAR_LOG) { log = "" }
        }
        Column(Modifier.fillMaxWidth().heightIn(min = 160.dp).background(Palette.field).padding(6.dp)) {
            Text(log.ifEmpty { "> ready" }, style = MaterialTheme.typography.bodySmall, color = Palette.text)
        }
        Note(state.pythonInfo)
    }
}
