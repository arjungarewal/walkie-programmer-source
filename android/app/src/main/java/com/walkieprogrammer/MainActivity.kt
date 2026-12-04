package com.walkieprogrammer

import android.content.Intent
import android.net.Uri
import android.os.Build
import android.os.Bundle
import android.util.Log
import androidx.activity.ComponentActivity
import androidx.activity.compose.setContent
import androidx.activity.enableEdgeToEdge
import androidx.lifecycle.lifecycleScope
import com.walkieprogrammer.files.IncomingFile
import com.walkieprogrammer.files.SafFiles
import com.walkieprogrammer.py.WalkieError
import com.walkieprogrammer.radio.RadioService
import com.walkieprogrammer.ui.Texts
import com.walkieprogrammer.ui.WalkieApp
import com.walkieprogrammer.ui.theme.WalkieTheme
import kotlinx.coroutines.CoroutineScope
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.Job
import kotlinx.coroutines.SupervisorJob
import kotlinx.coroutines.delay
import kotlinx.coroutines.flow.first
import kotlinx.coroutines.launch
import kotlinx.coroutines.withContext
import java.io.File

class MainActivity : ComponentActivity() {
    override fun onCreate(savedInstanceState: Bundle?) {
        super.onCreate(savedInstanceState)
        enableEdgeToEdge()
        // once per process, on IO; a receive waits for it before copying
        if (sweep == null) { val app = applicationContext; sweep = sweepScope.launch { SafFiles.sweepCache(app) } }
        RadioService.init(this)
        setContent {
            WalkieTheme { WalkieApp() }
        }
        // a rotation re-creates the activity with the same intent; it was handled the first time
        if (savedInstanceState == null) receive(intent)
    }

    override fun onNewIntent(intent: Intent) {
        super.onNewIntent(intent)
        setIntent(intent)
        receive(intent)
    }

    /**
     * A `.walkie` (radio) or `.walkieplan` (channel plan) handed to the app (VIEW from a file manager or download, SEND from the share sheet): only a
     * `content://` URI from another app is read (never `file://`, never the app's own FileProvider). Once Python is up
     * and no job runs (else the status says "Busy: <label>" and nothing is copied), it is copied, capped in size, into
     * its own folder under the cache and imported: a radio as a new radio (spec 5.13: never merged, no "which radio"
     * step), a plan into the phone's plans (a newer version of a plan already here asks before it replaces it).
     * The copy is deleted once the import has settled.
     */
    private fun receive(intent: Intent?) {
        if (intent == null || !IncomingFile.isReceive(intent.action)) return
        // handled once: a later re-delivery of this intent (task restore) must not import it again
        val action = intent.action
        intent.action = null
        val uri = incomingUri(intent, action)
        if (uri == null || !SafFiles.receivable(this, uri)) {
            Log.w(TAG, "refused a received URI: scheme ${uri?.scheme}, authority ${uri?.authority}")
            RadioService.setStatus(Texts.RECEIVE_UNREADABLE)
            return
        }
        lifecycleScope.launch {
            sweep?.join()
            RadioService.state.first { it.ready }
            RadioService.busyText()?.let { RadioService.setStatus(it); return@launch }
            val received = try {
                withContext(Dispatchers.IO) {
                    val name = SafFiles.displayName(this@MainActivity, uri, "")
                    val mime = intent.type ?: contentResolver.getType(uri)
                    IncomingFile.kindOf(mime, name)?.let { it to SafFiles.receiveToCache(this@MainActivity, uri, it) }
                }
            } catch (e: WalkieError) {
                RadioService.setStatus(e.text)   // too large
                return@launch
            } catch (e: Exception) {
                Log.w(TAG, "cannot read the received file", e)
                RadioService.setStatus(Texts.RECEIVE_UNREADABLE)
                return@launch
            }
            if (received == null) { RadioService.setStatus(Texts.NOT_A_RADIO_FILE); return@launch }
            val (kind, file) = received
            val folder = file.parentFile ?: file
            // false: a job started while the file was copied (the status says "Busy: <label>")
            val started = if (kind == IncomingFile.Kind.PLAN) RadioService.importPlan(file) else RadioService.importPackage(file)
            if (!started) { folder.deleteRecursively(); return@launch }
            deleteWhenSettled(folder)
        }
    }

    /**
     * Delete a received copy once its import has settled: the job has ended and no error sheet is open (its Try again
     * reads the file again; pressing it closes the sheet first and then starts the job, hence the short wait).
     */
    private suspend fun deleteWhenSettled(folder: File) {
        while (true) {
            RadioService.state.first { !it.busy }
            if (RadioService.state.value.error != null) RadioService.state.first { it.error == null }
            delay(1_000)
            if (!RadioService.state.value.busy) break
        }
        withContext(Dispatchers.IO) { folder.deleteRecursively() }
    }

    private fun incomingUri(intent: Intent, action: String?): Uri? = when (action) {
        Intent.ACTION_SEND -> {
            val stream = if (Build.VERSION.SDK_INT >= 33) intent.getParcelableExtra(Intent.EXTRA_STREAM, Uri::class.java)
                else @Suppress("DEPRECATION") (intent.getParcelableExtra(Intent.EXTRA_STREAM) as? Uri)
            // some senders put the stream only in ClipData
            stream ?: intent.clipData?.takeIf { it.itemCount > 0 }?.getItemAt(0)?.uri
        }
        else -> intent.data
    }

    private companion object {
        const val TAG = "MainActivity"
        /** The once-per-process cache sweep; it outlives any one activity. */
        var sweep: Job? = null
        val sweepScope = CoroutineScope(SupervisorJob() + Dispatchers.IO)
    }
}
