package com.walkieprogrammer

import androidx.test.ext.junit.runners.AndroidJUnit4
import androidx.test.platform.app.InstrumentationRegistry
import com.chaquo.python.Python
import com.google.common.truth.Truth.assertThat
import com.walkieprogrammer.chirp.SelfCheckService
import com.walkieprogrammer.model.WalkieJson
import com.walkieprogrammer.py.PyApi
import com.walkieprogrammer.py.PythonHost
import kotlinx.coroutines.runBlocking
import kotlinx.serialization.json.jsonArray
import kotlinx.serialization.json.jsonObject
import kotlinx.serialization.json.jsonPrimitive
import org.junit.Test
import org.junit.runner.RunWith
import java.io.File
import java.util.zip.ZipEntry
import java.util.zip.ZipOutputStream

/**
 * The update path end to end on the device, with the bundled CHIRP tree standing in for a GitHub archive:
 * install into lib/chirp, self-check in the :chirpcheck process, record, then roll back to the bundled copy.
 */
@RunWith(AndroidJUnit4::class)
class ChirpUpdateTest {
    private val context = InstrumentationRegistry.getInstrumentation().targetContext
    private val api by lazy { PyApi(context) }

    private fun bundledChirpDir(): File {
        PythonHost.api(context)
        val path = Python.getInstance().getModule("chirp").get("__file__").toString()
        return File(path).parentFile!!
    }

    private fun zipLikeGitHub(src: File, sha: String): File {
        val zip = File(context.cacheDir, "chirp-$sha.zip")
        ZipOutputStream(zip.outputStream().buffered()).use { out ->
            src.walkTopDown().filter { it.isFile && !it.path.contains("__pycache__") && it.extension != "pyc" }.forEach { f ->
                out.putNextEntry(ZipEntry("chirp-$sha/chirp/" + f.relativeTo(src).path.replace('\\', '/')))
                f.inputStream().use { it.copyTo(out) }
                out.closeEntry()
            }
        }
        return zip
    }

    @Test
    fun installSelfCheckCommitAndRollback() = runBlocking {
        val before = api.chirpInfo()["commit"]!!.jsonPrimitive.content
        val sha = "deadbeef0123456789"
        val zip = zipLikeGitHub(bundledChirpDir(), sha)
        assertThat(zip.length()).isGreaterThan(100_000)

        val installed = api.chirpInstallZip(zip.absolutePath, sha)
        assertThat(installed["ok"]!!.jsonPrimitive.content).isEqualTo("true")
        val lib = File(PythonHost.appDir(context), "lib/chirp")
        assertThat(File(lib, "INSTALLED_COMMIT").readText()).isEqualTo(sha)

        val checkJson = SelfCheckService.run(context, timeoutMs = 5 * 60_000)
        val problems = WalkieJson.parseToJsonElement(checkJson).jsonObject["problems"]!!.jsonArray
        assertThat(problems.map { it.jsonPrimitive.content }).isEmpty()

        val committed = api.chirpCommitUpdate(sha, problems.toString())
        assertThat(committed["ok"]!!.jsonPrimitive.content).isEqualTo("true")
        assertThat(api.chirpInfo()["state"]!!.jsonObject["verified_commit"]!!.jsonPrimitive.content).isEqualTo(sha)

        val rolled = api.chirpRollback()
        assertThat(rolled["rolled_back_to"]!!.jsonPrimitive.content).isNotEmpty()
        // The previous copy was the bundled one (no lib/chirp before), so lib/chirp is gone again
        assertThat(lib.exists()).isFalse()
        assertThat(api.chirpInfo()["state"]!!.jsonObject["verified_commit"]!!.jsonPrimitive.content).isEqualTo(before)
    }

    @Test
    fun brokenArchiveRollsBackAfterFailedSelfCheck() = runBlocking {
        val sha = "badbadbad0000000001"
        val zip = File(context.cacheDir, "chirp-$sha.zip")
        ZipOutputStream(zip.outputStream()).use { out ->
            out.putNextEntry(ZipEntry("chirp-$sha/chirp/__init__.py")); out.write("CHIRP_VERSION='x'\n".toByteArray()); out.closeEntry()
            out.putNextEntry(ZipEntry("chirp-$sha/chirp/directory.py")); out.write("raise ImportError('broken on purpose')\n".toByteArray()); out.closeEntry()
        }
        api.chirpInstallZip(zip.absolutePath, sha)
        val problems = WalkieJson.parseToJsonElement(SelfCheckService.run(context, timeoutMs = 5 * 60_000)).jsonObject["problems"]!!.jsonArray
        assertThat(problems).isNotEmpty()
        val result = api.chirpCommitUpdate(sha, problems.toString())
        assertThat(result["ok"]!!.jsonPrimitive.content).isEqualTo("false")
        assertThat(File(PythonHost.appDir(context), "lib/chirp").exists()).isFalse()
        assertThat(api.chirpInfo()["state"]!!.jsonObject["last_failed_commit"]!!.jsonPrimitive.content).isEqualTo(sha)
    }
}
