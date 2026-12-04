package com.walkieprogrammer.ui

import android.content.Intent
import android.os.SystemClock
import androidx.test.ext.junit.runners.AndroidJUnit4
import androidx.test.platform.app.InstrumentationRegistry
import androidx.test.uiautomator.By
import androidx.test.uiautomator.BySelector
import androidx.test.uiautomator.Direction
import androidx.test.uiautomator.UiDevice
import androidx.test.uiautomator.UiObject2
import androidx.test.uiautomator.Until
import com.google.common.truth.Truth.assertThat
import com.google.common.truth.Truth.assertWithMessage
import com.walkieprogrammer.py.RadioApi
import com.walkieprogrammer.radio.DemoKind
import com.walkieprogrammer.radio.RadioService
import org.junit.After
import org.junit.Rule
import org.junit.Test
import org.junit.rules.TestName
import org.junit.runner.RunWith
import java.io.File
import java.util.regex.Pattern

/**
 * The radio-first flow driven through accessibility (UiAutomator; Compose's own test input injection does not work
 * on the API 36 emulator). The app is the debug build: with no cable attached, "Read from radio" reads the demo
 * recorded BF-888SD. Every label comes from [Labels] / [Texts]; sentences from the core are matched by their start.
 * Channel values are checked in-process through [RadioApi] (the test runs inside the app's process).
 *
 * Each test starts from an empty workspace (no radios, no other backups) and leaves it empty.
 */
@RunWith(AndroidJUnit4::class)
class RadioFirstFlowTest {
    private val instrumentation = InstrumentationRegistry.getInstrumentation()
    private val device = UiDevice.getInstance(instrumentation)
    private val context = instrumentation.targetContext
    private val radioApi by lazy { RadioApi(context) }
    private val pkg = "com.walkieprogrammer"
    @get:Rule val testName = TestName()
    /** This test's failure dump (screen.png, window.xml): one folder per test, so a later test never wipes another's. */
    private val failureDir: File get() = File(context.filesDir, "ui-failure/${testName.methodName}")

    // ------------------------------------------------------------------ the flow

    @Test
    fun firstReadNameEditWriteReadAgainCopy() {
        freshWorkspace()
        launch()
        waitFor(By.textStartsWith("No radios yet"))

        // first read of a BF-888SD: "Name it" -> Demo -> its page
        tap(Labels.READ_FROM_RADIO)
        waitFor(By.text(Texts.nameIt("BF-888SD")), 60_000)
        editText().text = "Demo"
        tap(Labels.OPEN)
        waitFor(By.textStartsWith("Read and backed up"))
        waitFor(By.text("Demo"))
        val demo = radioApi.radios().single { it.name == "Demo" }.id
        assertThat(radioApi.radioPage(demo).rows[0].rx).isEqualTo("430.12500")

        // write with verify. The demo radio replays a recorded session, so it accepts only a write of the channels
        // it was read with (an edited write stops answering at the changed block); the edit therefore comes after.
        tap(Labels.writeTo("Demo"))
        tap(Labels.WRITE_TO_RADIO)
        waitFor(By.text("Verified: Demo now matches what you sent."), 60_000)
        tap(Labels.DONE)
        waitFor(By.text(Labels.backupsN(2)))
        radioApi.radioPage(demo).let {
            assertThat(it.state).isEqualTo("clean")
            assertThat(it.backups.map { b -> b.kind }).containsExactly("read", "before-write")
        }

        // second read: Demo is offered as "same channels as this read"; file it as a new radio, Demo 2
        tap(Labels.BACK)
        tap(Labels.READ_FROM_RADIO)
        waitFor(By.text(Texts.whichOne("BF-888SD")), 60_000)
        waitFor(By.textContains("same channels as this read"))
        assertThat(device.hasObject(By.text("Demo"))).isTrue()
        tap(Labels.NEW_RADIO)
        editText().text = "Demo 2"
        tap(Labels.OPEN)
        waitFor(By.text("Demo 2"))
        waitFor(By.textStartsWith("Read and backed up"))
        val demo2 = radioApi.radios().single { it.name == "Demo 2" }.id
        assertThat(radioApi.radioPage(demo2).rows[0].rx).isEqualTo("430.12500")

        // Demo's page again: channel 1 -> RX 446.00625 -> Save -> "edited, not written"
        tap(Labels.BACK)
        tap("Demo")
        waitFor(By.text(Labels.writeTo("Demo")))
        tap("430.12500")
        waitFor(By.text(Texts.channelTitle(1)))
        waitFor(By.text(Texts.FIELD_RX))
        editText("430.12500").text = "446.00625"
        tap(Labels.SAVE)
        waitFor(By.text("446.00625"))
        waitFor(By.text(Pattern.compile("(?i).*edited, not written.*")))
        radioApi.radioPage(demo).let {
            assertThat(it.rows[0].rx).isEqualTo("446.00625")
            assertThat(it.state).isEqualTo("edited")
        }

        // copy every channel of Demo to Demo 2 (overwrites 1-16, asks first)
        tap(Labels.COPY_TO)
        waitFor(By.text(Texts.COPY_TITLE))
        if (!device.wait(Until.hasObject(By.text("Demo 2 ${Labels.PICK}")), 5_000)) {
            tap("${Texts.COPY_CHOOSE} ${Labels.PICK}")
            tap("Demo 2")
        }
        waitFor(By.textStartsWith("Overwrites channels"))
        tapButton(Labels.COPY)
        waitFor(By.textContains("Copy anyway?"))
        tapButtonNear("Copy anyway?", Labels.COPY)
        waitFor(By.textContains("copied in"))
        waitFor(By.text(Labels.writeTo("Demo 2")))
        radioApi.radioPage(demo2).let {
            assertThat(it.rows[0].rx).isEqualTo("446.00625")
            // the "copied in" sentence is the page banner the app shows (checked above); Python's own stays its state
            assertThat(it.state).isEqualTo("edited")
        }

        // Demo's backups: the read and the one taken before the write
        tap(Labels.BACK)
        tap("Demo")
        tap(Labels.backupsN(2))
        waitFor(By.text(Texts.backupsTitle("Demo")))
        waitFor(By.textEndsWith("· ${Texts.kindWord("read")}"))
        waitFor(By.textEndsWith("· ${Texts.kindWord("before-write")}"))
        tap(Labels.BACK)
        tap(Labels.BACK)
        waitFor(By.text(Labels.READ_FROM_RADIO))
    }

    /**
     * The app dies while "Name it" is open; the read was already staged on disk, so after a relaunch Home shows
     * and Files > Other backups lists it as an unassigned read.
     *
     * The test runs inside the app's process, so the full suite cannot kill the app without killing the test. In
     * the full suite the death is stood in for by dropping the in-memory question (what dying loses) and starting
     * the activity afresh. The real process death runs as two instrumentations with a force-stop between:
     *   am instrument -w -e class com.walkieprogrammer.ui.RadioFirstFlowTest#processDeathDuringWhichRadio -e deathPhase stage <runner>
     *   am force-stop com.walkieprogrammer
     *   am instrument -w -e class com.walkieprogrammer.ui.RadioFirstFlowTest#processDeathDuringWhichRadio -e deathPhase check <runner>
     */
    @Test
    fun processDeathDuringWhichRadio() {
        val phase = InstrumentationRegistry.getArguments().getString("deathPhase").orEmpty()
        if (phase != "check") {
            freshWorkspace()
            launch()
            tap(Labels.READ_FROM_RADIO)
            waitFor(By.text(Texts.nameIt("BF-888SD")), 60_000)
            assertThat(radioApi.unassigned()).hasSize(1)
            if (phase == "stage") return     // leave the question open; the caller force-stops the app
            device.pressHome()
            RadioService.dismissPendingRead()
        }
        launch(reset = false)
        waitFor(By.text(Labels.READ_FROM_RADIO))
        assertThat(RadioService.state.value.pendingRead).isNull()
        assertThat(device.hasObject(By.text(Texts.nameIt("BF-888SD")))).isFalse()
        tap(Labels.NAV_FILES)
        scrollTo(By.textStartsWith(Texts.UNASSIGNED_READ))
        assertThat(device.findObjects(By.textStartsWith(Texts.UNASSIGNED_READ))).hasSize(1)
        assertThat(radioApi.otherBackups().filter { it.kind == "unassigned" }).hasSize(1)
        tap(Labels.NAV_RADIOS)
        waitFor(By.text(Labels.READ_FROM_RADIO))
    }

    /**
     * Drag and drop (spec 3): hold channel 1 and drop it on channel 3's row. 3 is used, so the Move confirm asks first
     * ("Move channel 1 to 3? Channel 3 is replaced. ..."); after Move, channel 1's values sit at 3 and 1 is empty.
     */
    @Test
    fun dragReordersAChannel() {
        freshWorkspace()
        launch()
        // the demo must be the recorded BF-888SD (a debug long press on Home's cable line may have left another one)
        RadioService.setDemoKind(DemoKind.RECORDED_888SD)
        tap(Labels.READ_FROM_RADIO)
        waitFor(By.text(Texts.nameIt("BF-888SD")), 60_000)
        editText().text = "Drag"
        tap(Labels.OPEN)
        waitFor(By.text(Labels.writeTo("Drag")))
        waitFor(By.text(Texts.DRAG_HINT))
        val id = radioApi.radios().single { it.name == "Drag" }.id
        val before = radioApi.radioPage(id).rows
        assertThat(before[0].empty).isFalse()
        assertThat(before[2].empty).isFalse()

        // the "Ch" cells: hold row 1, move slowly onto the middle of row 3 (UiObject2.drag holds for the long-press
        // timeout before it moves)
        val row1 = waitFor(By.text("1"))
        val row3 = waitFor(By.text("3"))
        row1.drag(row3.visibleCenter, 300)

        val question = Texts.moveQuestion(listOf(1), listOf(3))
        waitFor(By.text("$question ${Texts.moveReplaced(listOf(3))} ${Texts.MOVE_NOT_ON_RADIO_YET}"))
        tapButtonNear(question, Labels.MOVE)
        waitFor(By.text(Texts.MOVED))
        radioApi.radioPage(id).rows.let {
            assertThat(it[0].empty).isTrue()
            assertThat(it[2].empty).isFalse()
            assertThat(it[2].rx).isEqualTo(before[0].rx)
            assertThat(it[2].name).isEqualTo(before[0].name)
            assertThat(it[1].rx).isEqualTo(before[1].rx)     // the row in between is untouched
        }
        tap(Labels.BACK)
        waitFor(By.text(Labels.READ_FROM_RADIO))
    }

    @After
    fun leaveClean() {
        device.unfreezeRotation()
        if (InstrumentationRegistry.getArguments().getString("deathPhase") == "stage") return
        if (RadioService.state.value.ready) {
            RadioService.dismissPendingRead()
            RadioService.closeRadio()
        }
        freshWorkspace()
        if (RadioService.state.value.ready) RadioService.refreshRadios()
    }

    // ------------------------------------------------------------------ helpers

    /** Delete every radio (with its backups) and every backup that belongs to no radio. */
    private fun freshWorkspace() {
        radioApi.radios().forEach { radioApi.deleteRadio(it.id, deleteBackups = true) }
        radioApi.otherBackups().forEach { radioApi.deleteOther(it.path) }
        assertThat(radioApi.radios()).isEmpty()
        assertThat(radioApi.otherBackups()).isEmpty()
    }

    /**
     * Start the activity in a fresh task (never force-stop: the test runs in the app's process) and wait for Python.
     * [reset] drops a question or page left by an earlier test and re-reads the radio list.
     */
    private fun launch(reset: Boolean = true) {
        failureDir.deleteRecursively()     // this test's dump from an earlier run would mislead
        val intent = context.packageManager.getLaunchIntentForPackage(pkg)!!
            .addFlags(Intent.FLAG_ACTIVITY_NEW_TASK or Intent.FLAG_ACTIVITY_CLEAR_TASK)
        context.startActivity(intent)
        device.setOrientationPortrait()     // the radio page's grid needs the height; landscape leaves it no rows
        val deadline = SystemClock.uptimeMillis() + 60_000
        while (!RadioService.state.value.ready && SystemClock.uptimeMillis() < deadline) SystemClock.sleep(100)
        assertWithMessage("Python ready").that(RadioService.state.value.ready).isTrue()
        if (reset) {
            // radios deleted behind the service's back: make Home re-read the list; drop a question, sheet or page
            // an earlier test left open
            RadioService.dismissPendingRead()
            RadioService.dismissError()
            RadioService.dismissNotice()
            RadioService.closeRadio()
        }
        waitFor(By.text(Labels.READ_FROM_RADIO), 60_000)
    }

    private fun waitFor(sel: BySelector, ms: Long = 20_000): UiObject2 {
        if (!device.wait(Until.hasObject(sel), ms)) {
            // what the screen showed instead, kept in the app's files/ui-failure/<test>/ (screen.png, window.xml)
            val dir = failureDir.apply { mkdirs() }
            device.takeScreenshot(File(dir, "screen.png"))
            device.dumpWindowHierarchy(File(dir, "window.xml"))
            assertWithMessage("waiting for $sel").fail()
        }
        return device.findObject(sel)
    }

    private fun tap(text: String) = waitFor(By.text(text)).click()

    /**
     * The enabled button labelled [text], not a plain word that reads the same. Compose exposes a button as a
     * clickable node whose label is a separate, non-clickable text child.
     */
    private fun tapButton(text: String) {
        val deadline = SystemClock.uptimeMillis() + 20_000
        while (SystemClock.uptimeMillis() < deadline) {
            device.findObjects(By.text(text)).map { it.parent }.firstOrNull { it != null && it.isClickable && it.isEnabled }?.let { it.click(); return }
            device.waitForIdle(500)
        }
        error("no enabled button \"$text\"")
    }

    /** The button labelled [text] in the same dialog as the text containing [anchor]. */
    private fun tapButtonNear(anchor: String, text: String) {
        var box: UiObject2? = waitFor(By.textContains(anchor)).parent
        while (box != null) {
            val button = box.findObjects(By.text(text)).map { it.parent }.firstOrNull { it != null && it.isClickable }
            if (button != null) { button.click(); return }
            box = box.parent
        }
        error("no $text button next to \"$anchor\"")
    }

    /** The one text field on screen, or the one holding [value]. */
    private fun editText(value: String? = null): UiObject2 {
        val sel = By.clazz("android.widget.EditText").let { if (value != null) it.text(value) else it }
        return waitFor(sel)
    }

    /** Scroll the tallest scrollable list down until [sel] shows. */
    private fun scrollTo(sel: BySelector) {
        waitFor(By.scrollable(true))
        repeat(15) {
            if (device.wait(Until.hasObject(sel), 1_500)) return
            device.findObjects(By.scrollable(true)).maxByOrNull { it.visibleBounds.height() }?.scroll(Direction.DOWN, 0.8f)
        }
        waitFor(sel, 5_000)
    }
}
