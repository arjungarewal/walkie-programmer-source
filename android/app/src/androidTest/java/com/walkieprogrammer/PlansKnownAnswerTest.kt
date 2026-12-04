package com.walkieprogrammer

import androidx.test.ext.junit.runners.AndroidJUnit4
import androidx.test.platform.app.InstrumentationRegistry
import com.google.common.truth.Truth.assertThat
import com.walkieprogrammer.py.RadioApi
import com.walkieprogrammer.serial.FakeSerialDevice
import org.junit.Test
import org.junit.runner.RunWith
import java.io.File
import java.security.MessageDigest

/**
 * Channel plans on the device: the real Python core through [RadioApi], with the recorded BF-888SD read session.
 * These tests share the app's data folder, so every radio, plan and file they make is removed in `finally`.
 */
@RunWith(AndroidJUnit4::class)
class PlansKnownAnswerTest {

    private val context = InstrumentationRegistry.getInstrumentation().targetContext
    private val radioApi by lazy { RadioApi(context) }

    private fun asset(name: String): ByteArray = context.assets.open("fixtures/$name").use { it.readBytes() }

    /** Read the recorded BF-888SD and give it to a new radio named [name]; returns the radio id. */
    private fun newRecordedRadio(name: String): String {
        // lenient: radio_api.read detects on one link and reads on a fresh one (see PythonKnownAnswerTest)
        val device = FakeSerialDevice.fromTrace(String(asset("bf888sd_read_session.log")), strict = false)
        val staged = radioApi.read(device, null, null)
        assertThat(staged.model).isEqualTo("BF-888SD")
        return radioApi.assign(staged.staged, "", name).radio_id
    }

    private fun sha256Hex(bytes: ByteArray): String = MessageDigest.getInstance("SHA-256").digest(bytes).joinToString("") { "%02x".format(it) }

    @Test
    fun plansListsTheThreeBuiltIns() {
        val builtins = radioApi.plans().filter { it.builtin }
        assertThat(builtins.map { it.id }).containsExactly("group-default", "pmr446", "vertel-team-talky")
        assertThat(builtins.filter { it.featured }.map { it.id }).containsExactly("group-default")
        assertThat(builtins.first { it.id == "group-default" }.kind_text).isEqualTo("Built-in")
    }

    @Test
    fun loadingTheGroupPlanGivesTheSameImageAsTheCli() {
        val id = newRecordedRadio("Plans known answer")
        val out = File(context.cacheDir, "group-plan-888sd.bin")
        try {
            val preview = radioApi.planLoadPreview(id, "group-default")
            assertThat(preview.count).isEqualTo(16)
            assertThat(preview.applied).isFalse()
            assertThat(preview.dropped.map { it.slot }).containsExactly(17)
            assertThat(radioApi.radioPage(id).state).isEqualTo("clean")   // a preview changes nothing

            val applied = radioApi.planLoadApply(id, "group-default")
            assertThat(applied.applied).isTrue()
            assertThat(applied.banner).isEqualTo("Loaded Group plan: write it to the radio when ready.")
            radioApi.saveBin(id, out.absolutePath)
            assertThat(sha256Hex(out.readBytes())).isEqualTo(KNOWN_GROUP_888SD_SHA)

            val again = radioApi.planLoadApply(id, "group-default")
            assertThat(again.applied).isFalse()
            // not written yet: the plan is in the phone's copy only
            assertThat(again.banner).isEqualTo("Group plan is already loaded here: write it to the radio when ready.")
        } finally {
            out.delete()
            radioApi.deleteRadio(id, deleteBackups = true)
        }
    }

    @Test
    fun aPlanMadeFromARadioImportsAsNewerVersion() {
        val id = newRecordedRadio("Plans known answer KAT")
        var planId: String? = null
        val files = mutableListOf<File>()
        try {
            val v1 = radioApi.planFromRadio(id, "KAT plan", "")
            planId = v1.plan_id
            assertThat(v1.revision).isEqualTo(1)
            val file1 = File(radioApi.planShare(v1.plan_id, "", "test")).also { files += it }
            assertThat(file1.name).isEqualTo("kat-plan-v1.walkieplan")

            val v2 = radioApi.planFromRadio(id, "", "", versionOf = v1.plan_id)
            assertThat(v2.plan_id).isEqualTo(v1.plan_id)
            assertThat(v2.revision).isEqualTo(2)
            val file2 = File(radioApi.planShare(v2.plan_id, "", "test")).also { files += it }
            assertThat(file2.name).isEqualTo("kat-plan-v2.walkieplan")

            radioApi.planDelete(v1.plan_id)
            assertThat(radioApi.plans().map { it.id }).doesNotContain(v1.plan_id)

            val first = radioApi.planImport(file1.absolutePath)
            assertThat(first.status).isEqualTo("imported")
            assertThat(first.revision).isEqualTo(1)

            val second = radioApi.planImport(file2.absolutePath)
            assertThat(second.status).isEqualTo("confirm")
            assertThat(second.question).isEqualTo("Replace KAT plan version 1 with version 2?")
            assertThat(second.staged).isNotEmpty()
            assertThat(radioApi.planPage(v1.plan_id).revision).isEqualTo(1)   // nothing saved before the yes

            val replaced = radioApi.planImport(second.staged, true)
            assertThat(replaced.status).isEqualTo("replaced")
            assertThat(replaced.revision).isEqualTo(2)
            assertThat(radioApi.planPage(v1.plan_id).revision).isEqualTo(2)
        } finally {
            planId?.let { p -> runCatching { radioApi.planDelete(p) } }   // already gone when an assertion failed mid-way
            files.forEach { it.delete() }
            radioApi.deleteRadio(id, deleteBackups = true)
        }
    }

    companion object {
        /** sha256 of the image the CLI writes when it loads the group plan onto tests/fixtures/bf888sd_factory.bin. */
        const val KNOWN_GROUP_888SD_SHA = "7025b9626acd35b7f6bc74e96737cf00400c73ce0dd7fbce5c860dfb1e67204e"
    }
}
