package com.walkieprogrammer.chirp

import android.content.Context
import com.walkieprogrammer.model.WalkieJson
import com.walkieprogrammer.radio.RadioService
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.withContext
import kotlinx.serialization.json.JsonObject
import kotlinx.serialization.json.jsonArray
import kotlinx.serialization.json.jsonObject
import kotlinx.serialization.json.jsonPrimitive
import java.io.File
import java.net.HttpURLConnection
import java.net.URL

/**
 * The CHIRP library update, same policy as the Windows app: manual check, install the commit that matches
 * CHIRP's published build, self-check in a fresh interpreter, roll back on failure.
 *
 * Kotlin downloads the source archive (progress, Android's TLS stack); Python does the swap and the checks.
 */
object ChirpUpdater {
    private const val REPO = "kk7ds/chirp"

    suspend fun check(): JsonObject = withContext(Dispatchers.IO) { RadioService.api.chirpCheck() }

    /** Download `https://codeload.github.com/<repo>/zip/<sha>` into the cache with progress (bytes so far, total or -1). */
    suspend fun download(context: Context, sha: String, progress: (Long, Long) -> Unit): File = withContext(Dispatchers.IO) {
        val dir = File(context.cacheDir, "chirp-update").apply { mkdirs() }
        val out = File(dir, "chirp-$sha.zip")
        val conn = URL("https://codeload.github.com/$REPO/zip/$sha").openConnection() as HttpURLConnection
        conn.connectTimeout = 20_000
        conn.readTimeout = 120_000
        conn.setRequestProperty("User-Agent", "walkie-programmer-android")
        try {
            if (conn.responseCode != 200) throw IllegalStateException("GitHub answered HTTP ${conn.responseCode} for commit $sha")
            val total = conn.contentLengthLong
            conn.inputStream.use { input ->
                out.outputStream().use { output ->
                    val buf = ByteArray(64 * 1024)
                    var done = 0L
                    while (true) {
                        val n = input.read(buf)
                        if (n < 0) break
                        output.write(buf, 0, n)
                        done += n
                        progress(done, total)
                    }
                }
            }
        } finally {
            conn.disconnect()
        }
        out
    }

    /**
     * Install the downloaded archive, run the self-check in the `:chirpcheck` process, record or roll back.
     * Returns the Python report: {"ok", "commit" | "problems", "rolled_back_to", "log"}.
     */
    suspend fun installAndVerify(context: Context, zip: File, sha: String, log: (String) -> Unit): JsonObject {
        val installed = withContext(Dispatchers.IO) { RadioService.api.chirpInstallZip(zip.absolutePath, sha) }
        installed["log"]?.jsonArray?.forEach { log(it.jsonPrimitive.content) }
        log("installed; running the self-check in a fresh Python process.")
        val checkJson = SelfCheckService.run(context)
        val problems = WalkieJson.parseToJsonElement(checkJson).jsonObject["problems"]?.jsonArray
        val problemsJson = problems?.toString() ?: "[]"
        if (problems != null && problems.isNotEmpty()) problems.forEach { log("problem: ${it.jsonPrimitive.content}") }
        val result = withContext(Dispatchers.IO) { RadioService.api.chirpCommitUpdate(sha, problemsJson) }
        result["log"]?.jsonArray?.forEach { log(it.jsonPrimitive.content) }
        zip.delete()
        return result
    }

    suspend fun rollback(log: (String) -> Unit): JsonObject {
        val r = withContext(Dispatchers.IO) { RadioService.api.chirpRollback() }
        r["log"]?.jsonArray?.forEach { log(it.jsonPrimitive.content) }
        return r
    }
}
