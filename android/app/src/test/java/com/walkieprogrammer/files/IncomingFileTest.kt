package com.walkieprogrammer.files

import com.google.common.truth.Truth.assertThat
import com.walkieprogrammer.py.WalkieError
import com.walkieprogrammer.ui.Texts
import org.junit.Test
import java.io.ByteArrayInputStream
import java.io.File
import java.nio.file.Files

/** Which incoming VIEW/SEND intents the app takes as a shared radio (`.walkie`). */
class IncomingFileTest {

    @Test
    fun acceptsTheWalkieMimeAndTheExtension() {
        assertThat(IncomingFile.accepts("application/x-walkie-radio", "x.walkie")).isTrue()
        assertThat(IncomingFile.accepts("application/octet-stream", "Abrar.walkie")).isTrue()
        assertThat(IncomingFile.accepts("text/plain", "notes.txt")).isFalse()
    }

    @Test
    fun theMimeAloneOrTheExtensionAloneIsEnough() {
        assertThat(IncomingFile.accepts(SafFiles.WALKIE_MIME, null)).isTrue()        // a sender that drops the name
        assertThat(IncomingFile.accepts(null, "Kitchen.WALKIE")).isTrue()            // case does not matter
        assertThat(IncomingFile.accepts("application/zip", "Kitchen.walkie")).isTrue() // a sender that guesses zip
        assertThat(IncomingFile.accepts("application/octet-stream", "backup.bin")).isFalse()
        assertThat(IncomingFile.accepts(null, null)).isFalse()
        assertThat(IncomingFile.accepts("application/octet-stream", "walkie")).isFalse()
    }

    @Test
    fun kindOfTellsRadiosFromPlans() {
        val plan = IncomingFile.Kind.PLAN
        val radio = IncomingFile.Kind.RADIO
        assertThat(IncomingFile.kindOf("application/octet-stream", "Group plan v3.walkieplan")).isEqualTo(plan)
        assertThat(IncomingFile.kindOf("application/json", "g.walkieplan")).isEqualTo(plan)
        assertThat(IncomingFile.kindOf("application/x-walkie-plan", "noext")).isEqualTo(plan)
        assertThat(IncomingFile.kindOf("application/x-walkie-plan", null)).isEqualTo(plan)
        assertThat(IncomingFile.kindOf("application/x-walkie-radio", "a.walkie")).isEqualTo(radio)
        assertThat(IncomingFile.kindOf("application/x-walkie-radio", "g.walkieplan")).isEqualTo(plan)
        assertThat(IncomingFile.kindOf("application/x-walkie-plan", "a.walkie")).isEqualTo(radio)
        assertThat(IncomingFile.kindOf("text/plain", "notes.txt")).isNull()
        assertThat(IncomingFile.kindOf(null, "x.walkie")).isEqualTo(radio)
        assertThat(IncomingFile.kindOf(null, "X.WALKIEPLAN")).isEqualTo(plan)
        assertThat(IncomingFile.kindOf(null, null)).isNull()
        assertThat(IncomingFile.kindOf("application/octet-stream", ".walkieplan")).isNull()
    }

    @Test
    fun cacheNameKeepsThePlanExtension() {
        assertThat(IncomingFile.cacheName("g.walkieplan", IncomingFile.Kind.PLAN)).isEqualTo("g.walkieplan")
        assertThat(IncomingFile.cacheName("g", IncomingFile.Kind.PLAN)).isEqualTo("g.walkieplan")
        assertThat(IncomingFile.cacheName(null, IncomingFile.Kind.PLAN)).isEqualTo("received.walkieplan")
        assertThat(IncomingFile.cacheName("../x.walkieplan", IncomingFile.Kind.PLAN)).isEqualTo("x.walkieplan")
        assertThat(IncomingFile.cacheName("g.walkie", IncomingFile.Kind.PLAN)).isEqualTo("g.walkie.walkieplan")
        assertThat(IncomingFile.cacheName("g.walkieplan")).isEqualTo("g.walkieplan.walkie")
        assertThat(IncomingFile.cacheName("g.walkie")).isEqualTo("g.walkie")
    }

    @Test
    fun onlyViewAndSendAreReceived() {
        assertThat(IncomingFile.isReceive("android.intent.action.VIEW")).isTrue()
        assertThat(IncomingFile.isReceive("android.intent.action.SEND")).isTrue()
        assertThat(IncomingFile.isReceive("android.intent.action.MAIN")).isFalse()
        assertThat(IncomingFile.isReceive(null)).isFalse()
    }

    @Test
    fun theCacheCopyAlwaysEndsInWalkie() {
        assertThat(IncomingFile.cacheName("Abrar's BF-888SD.walkie")).isEqualTo("Abrar_s BF-888SD.walkie")
        assertThat(IncomingFile.cacheName(null)).isEqualTo("received.walkie")
        assertThat(IncomingFile.cacheName("radio")).isEqualTo("radio.walkie")
        assertThat(IncomingFile.cacheName("../../x.walkie")).isEqualTo("x.walkie")
    }

    @Test
    fun oddNamesStillGiveAPlainWalkieName() {
        val cases = mapOf(
            ".." to "received.walkie",
            "." to "received.walkie",
            "\\" to "received.walkie",
            "\\\\" to "received.walkie",
            "" to "received.walkie",
            "/data/data/com.walkieprogrammer/files/walkie/radios.json" to "radios.json.walkie",
            "C:\\Users\\x\\Kitchen.walkie" to "Kitchen.walkie",
            "...walkie" to "walkie.walkie",
        )
        cases.forEach { (name, expected) ->
            val out = IncomingFile.cacheName(name)
            assertThat(out).isEqualTo(expected)
            assertThat(out).doesNotContain("/")
            assertThat(out).doesNotContain("\\")
            assertThat(out).doesNotMatch("""^\..*""")
            assertThat(out).endsWith(".walkie")
            // stays inside the folder it is put in
            val dir = File("received").absoluteFile
            assertThat(File(dir, out).canonicalFile.parentFile).isEqualTo(dir.canonicalFile)
        }
    }

    @Test
    fun onlyContentUrisAreReceived() {
        assertThat(IncomingFile.acceptsScheme("content")).isTrue()
        assertThat(IncomingFile.acceptsScheme("file")).isFalse()
        assertThat(IncomingFile.acceptsScheme("http")).isFalse()
        assertThat(IncomingFile.acceptsScheme(null)).isFalse()
    }

    @Test
    fun theAppsOwnFileProviderIsRefused() {
        assertThat(IncomingFile.isOwnProvider("com.walkieprogrammer.files", "com.walkieprogrammer")).isTrue()
        assertThat(IncomingFile.isOwnProvider("com.android.providers.downloads.documents", "com.walkieprogrammer")).isFalse()
        assertThat(IncomingFile.isOwnProvider(null, "com.walkieprogrammer")).isFalse()
    }

    @Test
    fun theOwnProviderIsRefusedWithAUserIdPrefixAnyCaseOrAPort() {
        val pkg = "com.walkieprogrammer"
        // ContentResolver strips "userId@", so these still reach the app's own FileProvider
        assertThat(IncomingFile.isOwnProvider("0@com.walkieprogrammer.files", pkg)).isTrue()
        assertThat(IncomingFile.isOwnProvider("10@com.walkieprogrammer.files", pkg)).isTrue()
        assertThat(IncomingFile.isOwnProvider("COM.WALKIEPROGRAMMER.FILES", pkg)).isTrue()
        assertThat(IncomingFile.isOwnProvider("com.walkieprogrammer.files:80", pkg)).isTrue()
        assertThat(IncomingFile.isOwnProvider("com.walkieprogrammer.files:1", pkg)).isTrue()
        // any userId prefix is refused, whatever follows it
        assertThat(IncomingFile.isOwnProvider("0@com.android.providers.downloads.documents", pkg)).isTrue()
        assertThat(IncomingFile.isOwnProvider("com.android.providers.downloads.documents", pkg)).isFalse()
    }

    @Test
    fun aCappedCopyStopsAtTheLimitAndLeavesNothing() {
        val dir = Files.createTempDirectory("capped").toFile()
        try {
            val ok = File(dir, "ok.walkie")
            assertThat(IncomingFile.copyCapped(ByteArrayInputStream(ByteArray(10)), ok, 10)).isEqualTo(10L)
            assertThat(ok.length()).isEqualTo(10L)

            val big = File(dir, "big.walkie")
            val e = runCatching { IncomingFile.copyCapped(ByteArrayInputStream(ByteArray(11)), big, 10) }.exceptionOrNull()
            assertThat(e).isInstanceOf(WalkieError::class.java)
            assertThat((e as WalkieError).text).isEqualTo(Texts.TOO_LARGE)
            assertThat(Texts.TOO_LARGE).isEqualTo("That file is too large for the app to open.")
            assertThat(e.kind).isEqualTo("UserError")
            assertThat(big.exists()).isFalse()
        } finally {
            dir.deleteRecursively()
        }
    }
}
