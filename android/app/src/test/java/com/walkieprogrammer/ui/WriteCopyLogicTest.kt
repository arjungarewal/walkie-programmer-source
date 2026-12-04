package com.walkieprogrammer.ui

import com.google.common.truth.Truth.assertThat
import com.walkieprogrammer.model.BackupEntry
import com.walkieprogrammer.model.CopyResult
import com.walkieprogrammer.model.CopyTarget
import com.walkieprogrammer.model.RadioSummary
import com.walkieprogrammer.model.WalkieJson
import com.walkieprogrammer.files.SafFiles
import com.walkieprogrammer.model.RadioPage
import com.walkieprogrammer.py.WalkieError
import com.walkieprogrammer.radio.ProgressState
import com.walkieprogrammer.ui.radio.BackupDelete
import com.walkieprogrammer.ui.radio.backupDelete
import com.walkieprogrammer.ui.radio.restoreNeedsConfirm
import com.walkieprogrammer.ui.sheets.WriteView
import com.walkieprogrammer.ui.sheets.copyCount
import com.walkieprogrammer.ui.sheets.copySummary
import com.walkieprogrammer.ui.sheets.copyWarning
import com.walkieprogrammer.ui.sheets.defaultSource
import com.walkieprogrammer.ui.sheets.defaultStart
import com.walkieprogrammer.ui.sheets.nextWriteView
import com.walkieprogrammer.ui.sheets.previousBackup
import com.walkieprogrammer.ui.sheets.writeCancelVisible
import com.walkieprogrammer.ui.sheets.writeStepLine
import org.junit.Test

/** The pure parts of the Write sheet, Copy sheet and Backups screen. */
class WriteCopyLogicTest {

    private fun fold(vararg p: ProgressState): WriteView = p.fold(WriteView()) { v, s -> nextWriteView(v, s) }

    @Test
    fun cancelOnlyUntilWritingStarts() {
        assertThat(writeCancelVisible(WriteView())).isTrue()
        val backingUp = fold(ProgressState(0, 0, "Step 1 of 3: backing up"), ProgressState(3, 48, "Read channels · block 3 of 48"))
        assertThat(backingUp.step).isEqualTo(1)
        assertThat(writeCancelVisible(backingUp)).isTrue()
        assertThat(writeStepLine(backingUp, 1)).isEqualTo("Step 1 of 3: backing up · block 3 of 48")
        assertThat(writeStepLine(backingUp, 2)).isEqualTo("Step 2 of 3: writing")

        val writing = nextWriteView(backingUp, ProgressState(0, 0, "Step 2 of 3: writing"))
        assertThat(writeCancelVisible(writing)).isFalse()
        assertThat(writing.block).isEmpty()
        val verifying = fold(ProgressState(0, 0, "Step 3 of 3: verifying"))
        assertThat(writeCancelVisible(verifying)).isFalse()
    }

    @Test
    fun aWriteBlockMeansStepTwoEvenWhenItsStepReportWasMissed() {
        val v = fold(ProgressState(0, 0, "Step 1 of 3: backing up"), ProgressState(5, 20, "Write channels · block 5 of 20"))
        assertThat(v.step).isEqualTo(2)
        assertThat(writeCancelVisible(v)).isFalse()
        assertThat(writeStepLine(v, 2)).isEqualTo("Step 2 of 3: writing · block 5 of 20")
        // the verify read's blocks stay in step 3; a late step report never moves back
        val later = nextWriteView(nextWriteView(v, ProgressState(0, 0, "Step 3 of 3: verifying")), ProgressState(0, 0, "Step 1 of 3: backing up"))
        assertThat(later.step).isEqualTo(3)
        assertThat(nextWriteView(later, ProgressState(7, 48, "Read channels · block 7 of 48")).step).isEqualTo(3)
    }

    @Test
    fun theRestoreOfferUsesTheNewestBeforeWriteBackup() {
        val backups = listOf(
            BackupEntry("c.bin", "25 Nov 12:40", "read"),
            BackupEntry("b.bin", "25 Nov 12:39", "before-write"),
            BackupEntry("a.bin", "24 Nov 18:11", "before-write"),
        )
        assertThat(previousBackup(backups)?.path).isEqualTo("b.bin")
        assertThat(previousBackup(backups.take(1))).isNull()
    }

    @Test
    fun backupWordsAndLines() {
        assertThat(Texts.kindWord("read")).isEqualTo("read")
        assertThat(Texts.kindWord("before-write")).isEqualTo("before write")
        assertThat(Texts.kindWord("received")).isEqualTo("received")
        assertThat(Texts.backupLine("24 Nov 19:58", "before-write")).isEqualTo("24 Nov 19:58 · before write")
        assertThat(Texts.backupMeta(16, "18:41")).isEqualTo("16 channels · same as 18:41")
        assertThat(Texts.backupMeta(1, "")).isEqualTo("1 channel")
    }

    @Test
    fun copySelectionAndPreviewTexts() {
        assertThat(copyCount(emptyList(), 16)).isEqualTo(16)
        assertThat(copyCount(listOf(3), 16)).isEqualTo(1)
        val res = CopyResult(count = 16, first = 1, last = 16, overwrites = (1..16).toList())
        assertThat(copySummary(res, "Demo 2")).isEqualTo("16 channels go to channels 1–16 of Demo 2.")
        assertThat(copyWarning(res)).isEqualTo("Overwrites channels 1–16.")
        assertThat(copyWarning(res.copy(overwrites = listOf(1, 3, 5)))).isEqualTo("Overwrites channels 1, 3, 5.")
        assertThat(copyWarning(res.copy(overwrites = listOf(7)))).isEqualTo("Overwrites channel 7.")
        assertThat(copyWarning(res.copy(overwrites = emptyList()))).isNull()
        assertThat(copySummary(CopyResult(count = 1, first = 9, last = 9), "Demo 2")).isEqualTo("1 channel goes to channel 9 of Demo 2.")
        assertThat(copySummary(CopyResult(count = 0), "Demo 2")).isEqualTo("Nothing to copy.")
        assertThat(Texts.copyConfirm(listOf(1, 2, 3), "Demo 2"))
            .isEqualTo("Copying overwrites channels 1–3 of Demo 2. Nothing changes on the radio until you write it. Copy anyway?")
    }

    @Test
    fun copyDefaults() {
        assertThat(defaultStart(17, 16)).isEqualTo(1)
        assertThat(defaultStart(5, 16)).isEqualTo(5)
        val radios = listOf(
            RadioSummary("a", "A", "BF-888SD", state = "no-backup"),
            RadioSummary("b", "B", "BF-888SD", state = "clean"),
        )
        assertThat(defaultSource(radios)).isEqualTo("b")
        assertThat(defaultSource(radios.take(1))).isNull()
    }

    @Test
    fun copyTargetCarriesStateAndBanner() {
        val t = WalkieJson.decodeFromString<List<CopyTarget>>(
            """[{"id": "x", "name": "X", "model": "BF-888SD", "has_image": false, "state": "unreadable", "banner": "This radio's files can't be read."}]""")
        assertThat(t.single().state).isEqualTo("unreadable")
        assertThat(t.single().banner).isEqualTo("This radio's files can't be read.")
    }

    @Test
    fun newLabelsHaveNoEllipsis() {
        listOf(Labels.WRITE_TO_RADIO, Labels.RESTORE_PREVIOUS, Labels.COPY, Labels.READ_IT_FIRST, Labels.RESTORE, Labels.SHARE,
            Labels.DELETE, Labels.DONE, Labels.CLOSE, Labels.COPY_TO).forEach {
            assertThat(it).doesNotContain("…")
            assertThat(it).doesNotContain("...")
        }
        Texts.WRITE_STEPS.forEach { assertThat(it).doesNotContain("…") }
    }

    @Test
    fun restoreAsksOnlyWhenEditsWouldBeReplaced() {
        assertThat(restoreNeedsConfirm("edited")).isTrue()
        assertThat(restoreNeedsConfirm("loaded")).isTrue()
        assertThat(restoreNeedsConfirm("clean")).isFalse()
        assertThat(Texts.restoreConfirm("25 Nov 20:06", "Demo 2")).isEqualTo(
            "Restore the backup from 25 Nov 20:06? Your unwritten edits to Demo 2 are replaced. Nothing changes on the radio until you write it.")
    }

    @Test
    fun deleteGuardsTheOnlyAndTheLoadedFromBackup() {
        val two = listOf(BackupEntry("new.bin", "25 Nov 20:07", "before-write"), BackupEntry("old.bin", "25 Nov 20:06", "read"))
        val clean = RadioPage("r", "Demo", "BF-888SD", 16, state = "clean", backups = two)
        assertThat(backupDelete(clean, "new.bin")).isEqualTo(BackupDelete.NEWEST_OF_CLEAN)
        assertThat(backupDelete(clean, "old.bin")).isEqualTo(BackupDelete.NORMAL)
        assertThat(backupDelete(clean.copy(state = "loaded"), "new.bin")).isEqualTo(BackupDelete.NORMAL)
        assertThat(backupDelete(clean.copy(backups = two.take(1)), "new.bin")).isEqualTo(BackupDelete.ONLY)
        assertThat(Texts.onlyCopy("Demo 2")).isEqualTo("The only saved copy of Demo 2")
        assertThat(Texts.deleteNewestText("Demo")).isEqualTo(
            "This backup is what Demo's channels are loaded from. Delete it anyway? The next older backup becomes the channels.")
    }

    @Test
    fun walkieFilesShareWithTheirOwnMimeAndLastBackupIsAKnownCode() {
        assertThat(SafFiles.mimeFor("Demo.walkie")).isEqualTo("application/x-walkie-radio")
        assertThat(SafFiles.mimeFor("a.csv")).isEqualTo("text/csv")
        assertThat(SafFiles.mimeFor("a.bin")).isEqualTo("application/octet-stream")
        assertThat(WalkieError.CODES).contains("last_backup")
    }
}
