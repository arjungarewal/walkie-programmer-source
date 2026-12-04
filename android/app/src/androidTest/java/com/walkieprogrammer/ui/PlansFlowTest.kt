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

/**
 * Channel plans driven through accessibility (UiAutomator), the same way as [RadioFirstFlowTest]: the debug build,
 * the demo recorded BF-888SD, every label from [Labels] / [Texts], the core's sentences matched by their start, and
 * the values checked in-process through [RadioApi].
 *
 * Each test starts and ends with no radios, no other backups and no plans of the user's (the three built-in plans
 * stay); the clean-up runs in [leaveClean] as well, so a failed assertion leaves nothing behind.
 */
@RunWith(AndroidJUnit4::class)
class PlansFlowTest {
    private val instrumentation = InstrumentationRegistry.getInstrumentation()
    private val device = UiDevice.getInstance(instrumentation)
    private val context = instrumentation.targetContext
    private val radioApi by lazy { RadioApi(context) }
    private val pkg = "com.walkieprogrammer"
    @get:Rule val testName = TestName()
    /** This test's failure dump (screen.png, window.xml): one folder per test. */
    private val failureDir: File get() = File(context.filesDir, "ui-failure/${testName.methodName}")

    private val offerText = "Load Group plan onto this radio?"
    /** A plan file this test wrote (deleted in [leaveClean], also after a failed assertion). */
    private var exported: File? = null

    // ------------------------------------------------------------------ the flows

    /**
     * After the first read the page offers the Group plan; Load opens the preview, Apply loads it. Nothing is written:
     * the demo radio replays a recorded session and accepts a write only of the channels it was read with.
     */
    @Test
    fun offerLoadApplyAndNoOfferAfter() {
        freshWorkspace()
        launch()
        val id = readNewRadio("Offer")
        waitFor(By.text(offerText))
        assertThat(radioApi.radioPage(id).offer?.plan_id).isEqualTo("group-default")

        tapButton(Labels.LOAD)
        waitFor(By.text(Texts.planOnto("Group plan", "Offer")))
        // Apply is enabled only once the preview on screen matches the inputs: wait for its summary first
        waitFor(By.text("16 channels land on channels 1 to 16."), 30_000)
        // the demo radio's channel 2 does not have the plan's transmit tone yet: Apply is what puts it there
        assertThat(radioApi.radioPage(id).rows[1].tx_tone).isNotEqualTo("D047N")
        tapButton(Labels.APPLY)
        waitFor(By.textStartsWith("Loaded Group plan"), 30_000)
        waitGone(By.text(offerText))
        radioApi.radioPage(id).let {
            assertThat(it.rows[1].tx_tone).isEqualTo("D047N")
            assertThat(it.offer).isNull()
            assertThat(it.state).isEqualTo("edited")
        }
        tap(Labels.BACK)
        waitFor(By.text(Labels.READ_FROM_RADIO))
    }

    /**
     * Files > Channel plans lists the three built-in plans; Save as a plan from a radio's menu adds "Flow plan"
     * (version 1), which the list then shows; its page deletes it again.
     */
    @Test
    fun plansListAndSaveAsPlan() {
        freshWorkspace()
        launch()
        val builtins = radioApi.plans().filter { it.builtin }.map { it.name }
        assertThat(builtins).containsExactly("Group plan", "PMR446 channels 1-16", "Vertel Team Talky (channels 1-16)").inOrder()

        openPlansScreen()
        builtins.forEach { scrollTo(By.text(it)) }

        // a radio to save from
        tap(Labels.NAV_RADIOS)
        val id = readNewRadio("Flow")
        tap(Labels.MORE)
        tap(Labels.SAVE_AS_PLAN)
        waitFor(By.text(Texts.FIELD_PLAN_NAME))
        editTexts().first().text = "Flow plan"
        tapButton(Labels.SAVE)
        waitFor(By.text("Saved Flow plan (version 1) to your plans."), 30_000)
        radioApi.plans().single { it.name == "Flow plan" }.let {
            assertThat(it.builtin).isFalse()
            assertThat(it.revision).isEqualTo(1)
            assertThat(it.channels).isEqualTo(radioApi.radioPage(id).rows.count { r -> !r.empty })
        }

        // the list shows it; its page deletes it
        tap(Labels.BACK)
        waitFor(By.text(Labels.READ_FROM_RADIO))
        openPlansScreen()
        scrollTo(By.text("Flow plan"))
        tap("Flow plan")
        waitFor(By.text(Labels.LOAD_ONTO))
        tapButton(Labels.DELETE)
        tapButtonNear(Texts.deletePlanText("Flow plan"), Labels.DELETE)
        waitFor(By.text(Texts.PLANS_INTRO))
        waitGone(By.text("Flow plan"))
        assertThat(radioApi.plans().map { it.name }).doesNotContain("Flow plan")
        builtins.forEach { scrollTo(By.text(it)) }
        tap(Labels.NAV_RADIOS)
        waitFor(By.text(Labels.READ_FROM_RADIO))
    }

    /**
     * Not now hides the offer, and it stays hidden after the app starts again.
     *
     * The test runs inside the app's process, so the full suite cannot force-stop the app without killing the test:
     * there the restart is stood in for by closing the page and starting the activity afresh (the decline is kept by
     * the core on disk). The real force-stop runs as two instrumentations:
     *   am instrument -w -e class com.walkieprogrammer.ui.PlansFlowTest#notNowIsRemembered -e offerPhase stage <runner>
     *   am force-stop com.walkieprogrammer
     *   am instrument -w -e class com.walkieprogrammer.ui.PlansFlowTest#notNowIsRemembered -e offerPhase check <runner>
     */
    @Test
    fun notNowIsRemembered() {
        val phase = InstrumentationRegistry.getArguments().getString("offerPhase").orEmpty()
        if (phase != "check") {
            freshWorkspace()
            launch()
            val id = readNewRadio("Later")
            waitFor(By.text(offerText))
            tapButton(Labels.NOT_NOW)
            waitGone(By.text(offerText))     // the page reloads before the offer goes
            assertThat(radioApi.radioPage(id).offer).isNull()
            if (phase == "stage") return     // the caller force-stops the app
            RadioService.closeRadio()
        }
        launch(reset = phase != "check")
        tap("Later")
        waitFor(By.text(Labels.writeTo("Later")))
        waitFor(By.textStartsWith("Read and backed up"))
        assertThat(device.hasObject(By.text(offerText))).isFalse()
        val id = radioApi.radios().single { it.name == "Later" }.id
        assertThat(radioApi.radioPage(id).offer).isNull()
        tap(Labels.BACK)
        waitFor(By.text(Labels.READ_FROM_RADIO))
    }

    /**
     * A version-3 file of the Group plan (as the group's maintainer would send it) opened through the service: the app
     * asks before it replaces the built-in version 2, Replace replaces it, and the status says so.
     */
    @Test
    fun importAsksBeforeReplacingAndThenReplaces() {
        freshWorkspace()
        launch()
        val id = readNewRadio("Source")
        val saved = radioApi.planFromRadio(id, "", "", versionOf = "group-default")
        assertThat(saved.revision).isEqualTo(3)
        val folder = File(context.cacheDir, "plans-flow-test").apply { mkdirs() }
        val file = File(radioApi.planShare("group-default", folder.absolutePath, "Test")).also { exported = it }
        assertThat(file.isFile).isTrue()
        radioApi.planDelete("group-default")             // only the built-in version 2 is left
        radioApi.plans().single { it.id == "group-default" }.let {
            assertThat(it.builtin).isTrue()
            assertThat(it.revision).isEqualTo(2)
        }
        tap(Labels.BACK)
        waitFor(By.text(Labels.READ_FROM_RADIO))

        var started = false
        instrumentation.runOnMainSync { started = RadioService.importPlan(file) }
        assertThat(started).isTrue()
        waitFor(By.text("Replace Group plan version 2 with version 3?"), 30_000)
        assertThat(radioApi.plans().single { it.id == "group-default" }.revision).isEqualTo(2)   // nothing saved yet
        tapButton(Labels.REPLACE)
        waitFor(By.text("Group plan is now version 3."), 30_000)
        radioApi.plans().single { it.id == "group-default" }.let {
            assertThat(it.revision).isEqualTo(3)
            assertThat(it.builtin).isFalse()
        }
    }

    @After
    fun leaveClean() {
        device.unfreezeRotation()
        exported?.let { it.delete(); it.parentFile?.delete() }
        if (InstrumentationRegistry.getArguments().getString("offerPhase") == "stage") return
        if (RadioService.state.value.ready) {
            RadioService.dismissPendingRead()
            RadioService.closeRadio()
        }
        freshWorkspace()
        if (RadioService.state.value.ready) RadioService.refreshRadios()
    }

    // ------------------------------------------------------------------ helpers

    /** Read the demo BF-888SD as a new radio named [name] and wait for its page; returns its id. */
    private fun readNewRadio(name: String): String {
        RadioService.setDemoKind(DemoKind.RECORDED_888SD)
        tap(Labels.READ_FROM_RADIO)
        waitFor(By.text(Texts.nameIt("BF-888SD")), 60_000)
        editText().text = name
        tap(Labels.OPEN)
        waitFor(By.text(Labels.writeTo(name)))
        waitFor(By.textStartsWith("Read and backed up"))
        return radioApi.radios().single { it.name == name }.id
    }

    /** Files > Channel plans (the Plans screen may still be open from an earlier visit). */
    private fun openPlansScreen() {
        tap(Labels.NAV_FILES)
        if (device.wait(Until.hasObject(By.text(Texts.PLANS_INTRO)), 2_000) && device.hasObject(By.text(Labels.IMPORT_PLAN))) return
        for (i in 1..10) {
            if (clickableButton(Labels.PLANS) != null) break
            device.findObjects(By.scrollable(true)).maxByOrNull { it.visibleBounds.height() }?.scroll(Direction.DOWN, 0.8f)
        }
        tapButton(Labels.PLANS)
        waitFor(By.text(Labels.IMPORT_PLAN))
    }

    /** Every radio, backup and plan of the user's goes; the built-in plans stay. */
    private fun freshWorkspace() {
        radioApi.radios().forEach { radioApi.deleteRadio(it.id, deleteBackups = true) }
        radioApi.otherBackups().forEach { radioApi.deleteOther(it.path) }
        radioApi.plans().filter { !it.builtin }.forEach { radioApi.planDelete(it.id) }
        assertThat(radioApi.radios()).isEmpty()
        assertThat(radioApi.otherBackups()).isEmpty()
        assertThat(radioApi.plans().filter { !it.builtin }).isEmpty()
    }

    /** Start the activity in a fresh task (never force-stop: the test runs in the app's process) and wait for Python. */
    private fun launch(reset: Boolean = true) {
        failureDir.deleteRecursively()
        val intent = context.packageManager.getLaunchIntentForPackage(pkg)!!
            .addFlags(Intent.FLAG_ACTIVITY_NEW_TASK or Intent.FLAG_ACTIVITY_CLEAR_TASK)
        context.startActivity(intent)
        device.setOrientationPortrait()
        val deadline = SystemClock.uptimeMillis() + 60_000
        while (!RadioService.state.value.ready && SystemClock.uptimeMillis() < deadline) SystemClock.sleep(100)
        assertWithMessage("Python ready").that(RadioService.state.value.ready).isTrue()
        if (reset) {
            RadioService.dismissPendingRead()
            RadioService.dismissError()
            RadioService.dismissNotice()
            RadioService.closeRadio()
        }
        waitFor(By.text(Labels.READ_FROM_RADIO), 60_000)
    }

    private fun dumpFailure(what: String): Nothing {
        val dir = failureDir.apply { mkdirs() }
        device.takeScreenshot(File(dir, "screen.png"))
        device.dumpWindowHierarchy(File(dir, "window.xml"))
        assertWithMessage(what).fail()
        error(what)
    }

    private fun waitFor(sel: BySelector, ms: Long = 20_000): UiObject2 {
        if (!device.wait(Until.hasObject(sel), ms)) dumpFailure("waiting for $sel")
        return device.findObject(sel)
    }

    private fun waitGone(sel: BySelector, ms: Long = 20_000) {
        if (!device.wait(Until.gone(sel), ms)) dumpFailure("waiting for $sel to go")
    }

    private fun tap(text: String) = waitFor(By.text(text)).click()

    private fun clickableButton(text: String): UiObject2? =
        device.findObjects(By.text(text)).map { it.parent }.firstOrNull { it != null && it.isClickable && it.isEnabled }

    /** The enabled button labelled [text] (a clickable node whose label is a separate text child). */
    private fun tapButton(text: String) {
        val deadline = SystemClock.uptimeMillis() + 20_000
        while (SystemClock.uptimeMillis() < deadline) {
            clickableButton(text)?.let { it.click(); return }
            device.waitForIdle(500)
        }
        dumpFailure("no enabled button \"$text\"")
    }

    /** The button labelled [text] in the same dialog as the text containing [anchor]. */
    private fun tapButtonNear(anchor: String, text: String) {
        var box: UiObject2? = waitFor(By.textContains(anchor)).parent
        while (box != null) {
            val button = box.findObjects(By.text(text)).map { it.parent }.firstOrNull { it != null && it.isClickable }
            if (button != null) { button.click(); return }
            box = box.parent
        }
        dumpFailure("no $text button next to \"$anchor\"")
    }

    private fun editText(): UiObject2 = waitFor(By.clazz("android.widget.EditText"))

    /** The text fields on screen, top first. */
    private fun editTexts(): List<UiObject2> {
        editText()
        return device.findObjects(By.clazz("android.widget.EditText")).sortedBy { it.visibleBounds.top }
    }

    /** Scroll the tallest scrollable list down until [sel] shows. */
    private fun scrollTo(sel: BySelector) {
        if (device.wait(Until.hasObject(sel), 1_500)) return
        repeat(15) {
            device.findObjects(By.scrollable(true)).maxByOrNull { it.visibleBounds.height() }?.scroll(Direction.DOWN, 0.8f)
            if (device.wait(Until.hasObject(sel), 1_500)) return
        }
        waitFor(sel, 5_000)
    }
}
