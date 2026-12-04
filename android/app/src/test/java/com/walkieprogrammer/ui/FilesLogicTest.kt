package com.walkieprogrammer.ui

import com.google.common.truth.Truth.assertThat
import com.walkieprogrammer.model.RadioSummary
import com.walkieprogrammer.ui.files.OpenRoute
import com.walkieprogrammer.ui.files.openRoute
import com.walkieprogrammer.ui.files.plainSize
import com.walkieprogrammer.ui.files.plainTime
import com.walkieprogrammer.ui.files.radiosOfModel
import org.junit.Test

/** The pure parts of the Files screen. */
class FilesLogicTest {

    @Test
    fun openRoutesByExtension() {
        assertThat(openRoute("Abrar.WALKIE")).isEqualTo(OpenRoute.PACKAGE)
        assertThat(openRoute("channels.csv")).isEqualTo(OpenRoute.CSV)
        assertThat(openRoute("m13pro_chirp_5rm.img")).isEqualTo(OpenRoute.FILE)
        assertThat(openRoute("backup.bin")).isEqualTo(OpenRoute.FILE)
        assertThat(openRoute("project.json")).isEqualTo(OpenRoute.FILE)
        assertThat(openRoute("noext")).isEqualTo(OpenRoute.FILE)
    }

    @Test
    fun aZipWithoutItsExtensionIsASharedRadio() {
        val zip = byteArrayOf(0x50, 0x4B, 0x03, 0x04)
        assertThat(openRoute("Kitchen", zip)).isEqualTo(OpenRoute.PACKAGE)
        assertThat(openRoute("document(3)", zip + byteArrayOf(0x14))).isEqualTo(OpenRoute.PACKAGE)
        assertThat(openRoute("Kitchen", byteArrayOf(0x50, 0x4B))).isEqualTo(OpenRoute.FILE)   // too short
        assertThat(openRoute("Kitchen", byteArrayOf(0, 1, 2, 3))).isEqualTo(OpenRoute.FILE)
        assertThat(openRoute("Kitchen", null)).isEqualTo(OpenRoute.FILE)
        // a recognised extension is never sniffed
        assertThat(openRoute("backup.bin", zip)).isEqualTo(OpenRoute.FILE)
        assertThat(openRoute("channels.csv", zip)).isEqualTo(OpenRoute.CSV)
    }

    @Test
    fun onlyRadiosOfTheSameModelTakeABackup() {
        val radios = listOf(RadioSummary("a", "Kitchen", "BF-888SD"), RadioSummary("b", "Car", "M-13 Pro"), RadioSummary("c", "Spare", "BF-888SD"))
        assertThat(radiosOfModel(radios, "BF-888SD").map { it.id }).containsExactly("a", "c").inOrder()
        assertThat(radiosOfModel(radios, "UV-5R")).isEmpty()
    }

    @Test
    fun timesAndSizesArePlain() {
        assertThat(plainTime("2026-11-04T09:05:59")).isEqualTo("4 Nov 09:05")
        assertThat(plainTime("2026-11-24T19:58:03")).isEqualTo("24 Nov 19:58")
        assertThat(plainTime("yesterday")).isEqualTo("yesterday")
        assertThat(plainSize(1)).isEqualTo("1 byte")
        assertThat(plainSize(512)).isEqualTo("512 bytes")
        assertThat(plainSize(12345)).isEqualTo("12 KB")
        assertThat(plainSize(1468006)).isEqualTo("1.4 MB")
    }

    @Test
    fun filesLabelsHaveNoEllipsisAndFitOneLine() {
        val labels = listOf(Labels.SAVE_PROJECT, Labels.SAVE_BIN, Labels.SAVE_IMG, Labels.EXPORT_CSV, Labels.CHOOSE_FOLDER,
            Labels.CHANGE_FOLDER, Labels.SEARCH_AGAIN, Labels.IMPORT, Labels.ADD_TO_RADIO, Labels.SHARE_RADIO, Labels.SERIAL_LOGS,
            Labels.TRACES, Labels.LAB_DRIVERS, Labels.REFRESH)
        labels.forEach {
            assertThat(LabelRules.hasEllipsis(it)).isFalse()
            assertThat(it.length).isAtMost(LabelRules.MAX_LABEL)   // the 360 dp one-line rule (LabelsTest)
        }
        // the Files sentences too
        assertThat(LabelRules.texts).contains(Texts.OPEN_HINT)
        LabelRules.texts.forEach { assertThat(LabelRules.hasEllipsis(it)).isFalse() }
    }

    @Test
    fun backupsOfADeletedRadioAreNamedAfterIt() {
        assertThat(Texts.otherLine(Texts.otherTitle("orphan", "Garage"), "BF-888SD")).isEqualTo("Garage (deleted radio) · BF-888SD")
        assertThat(Texts.otherLine("Shed", "CHIRP: Baofeng 5RM")).isEqualTo("Shed · Baofeng 5RM")
        assertThat(Texts.noRadioOfModel("CHIRP: Baofeng 5RM")).isEqualTo("None of your radios is a Baofeng 5RM. Read it first.")
        assertThat(Texts.otherTitle("unassigned", "20261125-read")).isEqualTo("Unassigned read")
        assertThat(Texts.otherTitle("flat", "Old")).isEqualTo("Old")
        assertThat(Texts.deleteText("Garage", keepsBackups = true))
            .isEqualTo("Delete Garage from this phone? Its unwritten edits are lost. Its backups stay under Files > Other backups.")
        assertThat(Texts.deleteText("Garage")).isEqualTo("Delete Garage from this phone? Its unwritten edits are lost.")
    }
}
