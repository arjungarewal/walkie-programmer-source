package com.walkieprogrammer.ui

import com.google.common.truth.Truth.assertThat
import com.google.common.truth.Truth.assertWithMessage
import com.walkieprogrammer.ui.LabelRules.MAX_LABEL
import com.walkieprogrammer.ui.LabelRules.hasEllipsis
import org.junit.Test
import java.io.File

/** Spec 5.10: every button label is a constant in `ui/Labels.kt`, never ends in an ellipsis and fits one line at 360 dp. */
class LabelsTest {

    @Test
    fun reflectionFindsTheConstants() {
        assertThat(LabelRules.labels).containsAtLeast(Labels.READ_FROM_RADIO, Labels.COPY_BETWEEN, Labels.LAB_PROBE, Labels.CHIRP_CHECK)
        assertThat(LabelRules.texts).containsAtLeast(Texts.NO_RADIOS, Texts.ADVANCED_LAB, Texts.ADVANCED_CHIRP)
    }

    @Test
    fun noLabelHasAnEllipsisOrIsTooLong() {
        val all = LabelRules.labels + listOf(Labels.writeTo("Kitchen"), Labels.backupsN(12), Labels.bulkEditN(1000), Labels.moveN(1000),
            Labels.clearN(1000), Labels.labRunProbe("the demo radio"), Labels.labRunListen("the demo radio"))
        all.forEach { label ->
            assertWithMessage(label).that(hasEllipsis(label)).isFalse()
            assertWithMessage(label).that(label.length).isAtMost(MAX_LABEL)
        }
    }

    @Test
    fun noTextHasAnEllipsis() {
        LabelRules.texts.forEach { assertWithMessage(it).that(hasEllipsis(it)).isFalse() }
    }

    @Test
    fun bluetoothWording() {
        assertThat(Labels.USE_BLUETOOTH).isEqualTo("Use Bluetooth instead")
        assertThat(Labels.USE_CABLE).isEqualTo("Use the cable")
        assertThat(Labels.BT_SHOW_ALL).isEqualTo("Show all devices")
        assertThat(Labels.BT_TURN_ON).isEqualTo("Turn on")
        assertThat(Texts.bluetoothPort("walkie-talkie (13:D7)")).isEqualTo("Bluetooth: walkie-talkie (13:D7) (tap to change)")
        assertThat(Texts.BT_TITLE).isEqualTo("Radios nearby")
        assertThat(Texts.BT_HINT).isEqualTo("On the radio: Menu > Wireless CPS > ON. Keep it close.")
        assertThat(Texts.BT_SCANNING).isEqualTo("Looking for radios")
        assertThat(Texts.BT_NONE).isEqualTo("No radio found yet.")
        assertThat(Texts.BT_OFF).isEqualTo("Bluetooth is off on this phone.")
        assertThat(Texts.btNoPermission(35)).isEqualTo(
            "The app needs the Nearby devices permission to find radios. Allow it in Settings > Apps > Walkie Programmer > Permissions.")
        assertThat(Texts.BT_UNAVAILABLE).isEqualTo("This phone has no Bluetooth LE.")
        assertThat(Texts.BT_LOCATION).isEqualTo("On this Android version, Location must also be on to find radios.")
        assertThat(Texts.LAB_NO_BLUETOOTH).isEqualTo("The Lab works over the cable only. Choose the cable on Home to use it.")
    }

    @Test
    fun thePermissionIsNamedAsThisAndroidVersionNamesIt() {
        // Android 12 (API 31) and newer ask for Nearby devices; Android 11 (API 30) and older ask for Location
        assertThat(Texts.btPermissionName(31)).isEqualTo("Nearby devices")
        assertThat(Texts.btPermissionName(36)).isEqualTo("Nearby devices")
        assertThat(Texts.btPermissionName(30)).isEqualTo("Location")
        assertThat(Texts.btPermissionName(24)).isEqualTo("Location")
        assertThat(Texts.btNoPermission(31)).isEqualTo(
            "The app needs the Nearby devices permission to find radios. Allow it in Settings > Apps > Walkie Programmer > Permissions.")
        assertThat(Texts.btNoPermission(30)).isEqualTo(
            "The app needs the Location permission to find radios. Allow it in Settings > Apps > Walkie Programmer > Permissions.")
    }

    @Test
    fun theSentencesBeforeAJobOverBluetooth() {
        assertThat(Texts.BT_OFF_JOB).isEqualTo("Bluetooth is off on this phone. Turn it on and try again.")
        assertThat(Texts.btJobNoPermission(31)).isEqualTo(
            "The app needs the Nearby devices permission to reach the radio. Allow it in Settings > Apps > Walkie Programmer > Permissions.")
        assertThat(Texts.btJobNoPermission(30)).isEqualTo(
            "The app needs the Location permission to reach the radio. Allow it in Settings > Apps > Walkie Programmer > Permissions.")
    }

    @Test
    fun theLineUnderTheProgressBarFollowsThePort() {
        assertThat(Texts.keepOn(bluetooth = false)).isEqualTo("Keep the radio on and the cable plugged in.")
        assertThat(Texts.keepOn(bluetooth = true)).isEqualTo("Keep the radio on and close to the phone.")
        assertThat(Texts.keepOn(bluetooth = true)).doesNotContain("cable")
    }

    @Test
    fun theLineUnderAnEmptyListFollowsThePort() {
        assertThat(Texts.noRadios(bluetooth = false)).isEqualTo(Texts.NO_RADIOS)
        assertThat(Texts.noRadios(bluetooth = true)).isEqualTo("No radios yet. Turn one on, keep it close and press Read.")
    }

    @Test
    fun noBluetoothSentenceHasAnEllipsisOrAnExclamationMark() {
        val all = listOf(24, 30, 31, 36).flatMap { listOf(Texts.btNoPermission(it), Texts.btJobNoPermission(it)) } +
            listOf(Texts.BT_OFF_JOB, Texts.keepOn(true), Texts.keepOn(false))
        all.forEach {
            assertWithMessage(it).that(hasEllipsis(it)).isFalse()
            assertWithMessage(it).that(it).doesNotContain("!")
        }
    }

    @Test
    fun theWriteConfirmationOverBluetoothNamesTheDevice() {
        assertThat(Texts.writeConfirmBluetooth("Mini", 17, "walkie-talkie (13:D7)")).isEqualTo(
            "Keep Mini on and close to the phone. The app will: 1 back it up, 2 write 17 channels, 3 read it back to verify. " +
                "Over Bluetooth: walkie-talkie (13:D7).")
        assertThat(Texts.writeConfirmBluetooth("Mini", 1, "x")).contains("2 write 1 channel,")
    }

    @Test
    fun theBluetoothPortLabelIsTheNameAndTheAddressTail() {
        assertThat(Texts.bluetoothLabel("walkie-talkie", "AA:BB:CC:DD:13:D7")).isEqualTo("walkie-talkie (13:D7)")
        assertThat(Texts.bluetoothLabel("", "AA:BB:CC:DD:13:D7")).isEqualTo("radio (13:D7)")
        assertThat(Texts.addressTail("AA:BB:CC:DD:13:D7")).isEqualTo("13:D7")
    }

    /** The source tree (the unit tests run in the module folder): no literal button label and no "…" anywhere in the app. */
    private val sources: List<File> by lazy {
        val root = File("src/main/java")
        assertThat(root.isDirectory).isTrue()
        root.walkTopDown().filter { it.extension == "kt" }.toList().also { assertThat(it).isNotEmpty() }
    }

    @Test
    fun buttonsTakeTheirLabelFromLabels() {
        val literal = Regex("""\b(NeonButton|QuietButton|BigButton|MenuItem)\(\s*"""")
        val offenders = sources.flatMap { f -> f.readLines().mapIndexedNotNull { i, line -> if (literal.containsMatchIn(line)) "${f.name}:${i + 1}" else null } }
        assertThat(offenders).isEmpty()
    }

    @Test
    fun noEllipsisCharacterInTheApp() {
        val offenders = sources.flatMap { f -> f.readLines().mapIndexedNotNull { i, line -> if (line.contains("…")) "${f.name}:${i + 1}" else null } }
        assertThat(offenders).isEmpty()
    }

    @Test
    fun textIsNeverCutWithAnEllipsis() {
        val offenders = sources.filter { it.readText().contains("TextOverflow.Ellipsis") }.map { it.name }
        assertThat(offenders).isEmpty()
    }
}
