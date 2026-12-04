package com.walkieprogrammer

import androidx.test.ext.junit.runners.AndroidJUnit4
import androidx.test.platform.app.InstrumentationRegistry
import com.google.common.truth.Truth.assertThat
import com.walkieprogrammer.py.PyApi
import com.walkieprogrammer.py.Progress
import com.walkieprogrammer.py.PythonHost
import com.walkieprogrammer.py.RadioApi
import com.walkieprogrammer.py.WalkieError
import com.walkieprogrammer.serial.FakeSerialDevice
import kotlinx.serialization.json.jsonPrimitive
import org.junit.Assert.assertThrows
import org.junit.Test
import org.junit.runner.RunWith
import java.io.File

/**
 * Known-answer tests on the device: the real Python core, driven through android_api with a fake
 * serial port that replays the recorded BF-888SD session. Expected values come from the Windows test suite.
 */
@RunWith(AndroidJUnit4::class)
class PythonKnownAnswerTest {

    private val context = InstrumentationRegistry.getInstrumentation().targetContext
    private val api by lazy { PyApi(context) }
    private val radioApi by lazy { RadioApi(context) }

    private fun asset(name: String): ByteArray = context.assets.open("fixtures/$name").use { it.readBytes() }

    @Test
    fun pythonStartsWithAllModels() {
        val info = api.initInfo()
        assertThat(info.python).startsWith("3.13")
        assertThat(info.native).containsExactly("BF-888SD", "BF-V12D", "BF-T20D", "W31D", "M-13 Pro (UV-5RM Plus / 5RM)").inOrder()
        assertThat(info.radios).isGreaterThan(500)
        val models = api.listModels()
        assertThat(models.vendors.keys).contains("Baofeng")
        assertThat(models.vendors.values.sumOf { it.size }).isGreaterThan(400)
    }

    @Test
    fun readingThe888sdThroughTheFakeDetectsItStagesTheFactoryImageAndLogs() {
        // lenient: radio_api.read detects on one link and reads on a fresh one, which the single recorded session does not replay in strict order
        val device = FakeSerialDevice.fromTrace(String(asset("bf888sd_read_session.log")), strict = false)
        val calls = mutableListOf<Int>()
        val staged = radioApi.read(device, Progress { cur, _, _ -> calls += cur }, null)
        assertThat(staged.model).isEqualTo("BF-888SD")
        assertThat(staged.description).contains("firmware 0x0218")
        assertThat(File(staged.staged).readBytes()).isEqualTo(asset("bf888sd_factory.bin"))
        assertThat(calls.last()).isEqualTo(50)
        val logs = File(PythonHost.appDir(context), "logs").listFiles { f -> f.name.startsWith("serial-read-BF-888SD") }
        assertThat(logs).isNotEmpty()

        val id = radioApi.assign(staged.staged, "", "Known answer").radio_id
        try {
            val page = radioApi.radioPage(id)
            assertThat(page.rows.count { !it.empty }).isEqualTo(16)
            assertThat(page.rows[0].rx).isEqualTo("430.12500")
            assertThat(page.rows[0].rx_tone).isEqualTo("67.0")
            assertThat(page.rows[8].rx).isEqualTo("438.12750")
            assertThat(page.rows[10].notes).contains("GMSK digital, key 1")
        } finally {
            radioApi.deleteRadio(id, deleteBackups = true)   // a failed assertion must not leave a radio behind
        }
    }

    @Test
    fun chirpImageOfTheM13ProDecodesAndRoundTrips() {
        val fixture = File(PythonHost.appDir(context), "fixtures/m13pro_chirp_5rm.img")
        PythonHost.api(context) // ensures fixtures were copied
        assertThat(fixture.exists()).isTrue()
        val staged = radioApi.openFile(fixture.absolutePath)
        val id = radioApi.assign(staged.staged, "", "Known answer M-13").radio_id
        try {
            val page = radioApi.radioPage(id)
            assertThat(page.channel_count).isEqualTo(1000)
            assertThat(page.rows.count { !it.empty }).isEqualTo(22)
            val out = File(context.cacheDir, "roundtrip.img")
            radioApi.saveImg(id, out.absolutePath)
            val original = fixture.readBytes()
            assertThat(out.readBytes().copyOfRange(0, 0x8380)).isEqualTo(original.copyOfRange(0, 0x8380))
            val csv = File(context.cacheDir, "m13.csv")
            assertThat(radioApi.exportCsv(id, csv.absolutePath)).isEqualTo(22)
            assertThat(csv.readLines().first()).startsWith("Location,Name,Frequency,Duplex")
        } finally {
            radioApi.deleteRadio(id, deleteBackups = true)
        }
    }

    @Test
    fun chirpLibraryIsInstalledAndReportsItsCommit() {
        val info = api.chirpInfo()
        assertThat(info["installed"]!!.jsonPrimitive.content).isEqualTo("true")
        assertThat(info["radios"]!!.jsonPrimitive.content.toInt()).isGreaterThan(400)
        assertThat(info["commit"]!!.jsonPrimitive.content).isNotEmpty()
    }

    @Test
    fun labAssemblesTheRecordedTraceIntoTheFactoryImage() {
        val trace = File(PythonHost.appDir(context), "fixtures/bf888sd_read_session.log")
        PythonHost.api(context)
        val res = api.labAssemble(trace.absolutePath)
        assertThat(File(res["bin_path"]!!.jsonPrimitive.content).readBytes()).isEqualTo(asset("bf888sd_factory.bin"))
    }

    @Test
    fun radioApiReadsAndAssignsTheDemo() {
        val device = FakeSerialDevice.fromTrace(String(asset("bf888sd_read_session.log")), strict = false)
        val staged = radioApi.read(device, null, null)
        assertThat(staged.model).isEqualTo("BF-888SD")
        val assigned = radioApi.assign(staged.staged, "", "Demo")
        try {
            val page = radioApi.radioPage(assigned.radio_id)
            assertThat(page.name).isEqualTo("Demo")
            assertThat(page.rows).hasSize(16)
            assertThat(page.state).isEqualTo("clean")
            assertThat(radioApi.radios().map { it.id }).contains(assigned.radio_id)
        } finally {
            radioApi.deleteRadio(assigned.radio_id, deleteBackups = true)
        }
    }

    @Test
    fun radioApiErrorsCarryCodes() {
        val e = assertThrows(WalkieError::class.java) { radioApi.assign("nope", "", "x") }
        assertThat(e.code).isEqualTo(WalkieError.BACKUP_MISSING)
        assertThat(e.text).doesNotContain("[")
    }

    @Test
    fun theThreeBuiltInPlansLoadFromTheApk() {
        radioApi.radios()   // starts Python and imports the package
        val plans = com.chaquo.python.Python.getInstance().getModule("walkie_programmer.core.plans")
        val ids = plans.callAttr("builtin_plans").asList().map { it.get("id").toString() }
        assertThat(ids).containsExactly("group-default", "pmr446", "vertel-team-talky")
    }

}
