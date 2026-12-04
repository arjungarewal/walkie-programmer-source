package com.walkieprogrammer.ui

import com.google.common.truth.Truth.assertThat
import com.walkieprogrammer.model.Row
import com.walkieprogrammer.py.WalkieError
import com.walkieprogrammer.ui.radio.EditorField
import com.walkieprogrammer.ui.radio.Failure
import com.walkieprogrammer.ui.radio.PageAction
import com.walkieprogrammer.ui.radio.classify
import com.walkieprogrammer.ui.radio.MoveRequest
import com.walkieprogrammer.ui.radio.dragPlan
import com.walkieprogrammer.ui.radio.moveConfirmText
import com.walkieprogrammer.ui.radio.movePlan
import com.walkieprogrammer.ui.radio.dropTarget
import com.walkieprogrammer.ui.radio.fieldFor
import com.walkieprogrammer.ui.radio.mhzToHz
import com.walkieprogrammer.ui.radio.rangeText
import com.walkieprogrammer.ui.radio.selectActions
import com.walkieprogrammer.ui.radio.toggled
import com.walkieprogrammer.ui.radio.usedNumbers
import org.junit.Test

/** The pure parts of the radio page: the Select-mode action row, selection, field errors, failure routing, labels. */
class PageLogicTest {

    @Test
    fun outsideSelectModeOffersSelectAndBulkEditAll() {
        val a = selectActions(selectMode = false, selected = emptySet(), usedChannels = 16, busy = false)
        assertThat(a.map { it.label }).containsExactly("Select", "Bulk edit all").inOrder()
        assertThat(a.all { it.enabled }).isTrue()
        // nothing to bulk edit on an empty radio; a running job disables it but never Select
        assertThat(selectActions(false, emptySet(), 0, false).single { it.id == PageAction.Id.BULK_ALL }.enabled).isFalse()
        val busy = selectActions(false, emptySet(), 16, true)
        assertThat(busy.map { it.enabled }).containsExactly(true, false).inOrder()
    }

    @Test
    fun selectModeCountsTheSelection() {
        val a = selectActions(selectMode = true, selected = setOf(3, 1), usedChannels = 16, busy = false)
        assertThat(a.map { it.label }).containsExactly("Edit (first)", "Bulk edit (2)", "Move (2)", "Clear (2)", "Done").inOrder()
        assertThat(a.all { it.enabled }).isTrue()
        val none = selectActions(true, emptySet(), 16, false)
        assertThat(none.filter { it.enabled }.map { it.id }).containsExactly(PageAction.Id.DONE)
        val busy = selectActions(true, setOf(1), 16, true)
        assertThat(busy.filter { it.enabled }.map { it.id }).containsExactly(PageAction.Id.EDIT_FIRST, PageAction.Id.DONE).inOrder()
    }

    @Test
    fun toggleAddsAndRemoves() {
        assertThat(toggled(emptySet(), 4)).containsExactly(4)
        assertThat(toggled(setOf(4, 5), 4)).containsExactly(5)
    }

    @Test
    fun bulkEditAllTakesUsedRows() {
        val rows = listOf(Row(1, empty = false), Row(2, empty = true), Row(3, empty = false))
        assertThat(usedNumbers(rows)).containsExactly(1, 3).inOrder()
        assertThat(rangeText(listOf(1, 2, 3))).isEqualTo("1–3")
        assertThat(rangeText(listOf(5, 1, 3))).isEqualTo("1, 3, 5")
        assertThat(rangeText(listOf(7))).isEqualTo("7")
        // a scattered set never reads as a range
        assertThat(rangeText(listOf(1, 3, 5, 7, 9))).isEqualTo("1, 3, 5, 7, 9")
        assertThat(rangeText(listOf(1, 3, 5, 7, 9, 11, 13, 15))).isEqualTo("1, 3, 5, 7, 9, 11 and 2 more")
        assertThat(rangeText((1..1000).toList())).isEqualTo("1–1000")
        assertThat(rangeText(listOf(1, 3, 5, 7, 9, 11, 13, 15))).doesNotContain("…")
        assertThat(Texts.clearText(listOf(1, 3, 5, 7, 9))).startsWith("Clear 5 channels (1, 3, 5, 7, 9)?")
    }

    @Test
    fun coreMessagesGoUnderTheirField() {
        assertThat(fieldFor("channel 1: RX 999.00000 MHz is outside this radio's range 400–480 MHz.")).isEqualTo(EditorField.RX)
        assertThat(fieldFor("channel 12: TX 500.00000 MHz is outside this radio's range 400–480 MHz.")).isEqualTo(EditorField.TX)
        assertThat(fieldFor("Tone must be like 67.0 or D023N.")).isEqualTo(EditorField.TONE)
        assertThat(fieldFor("Something else.")).isEqualTo(EditorField.OTHER)
        assertThat(mhzToHz("446.00625")).isEqualTo(446_006_250L)
        assertThat(mhzToHz(" 446.5 ")).isEqualTo(446_500_000L)
        assertThat(mhzToHz("abc")).isNull()
        assertThat(mhzToHz("NaN")).isNull()
    }

    @Test
    fun failuresAreRoutedByCode() {
        val field = WalkieError("UserError", "Tone must be like 67.0 or D023N.", code = WalkieError.INVALID_CHANNEL)
        assertThat(classify(field)).isEqualTo(Failure.Field("Tone must be like 67.0 or D023N."))
        assertThat(classify(WalkieError("UserError", "Busy: Writing", code = "busy"))).isEqualTo(Failure.Busy("Busy: Writing"))
        assertThat(classify(WalkieError("UserError", "No such radio.", code = WalkieError.RADIO_UNKNOWN))).isEqualTo(Failure.Elsewhere)
        assertThat(classify(IllegalStateException("x"))).isEqualTo(Failure.Elsewhere)
    }

    @Test
    fun pageLabelsHaveNoEllipsisAndKeepTheWholeName() {
        assertThat(Labels.writeTo("Abrar's BF-V12D")).isEqualTo("Write to Abrar's BF-V12D")
        assertThat(Labels.backupsN(3)).isEqualTo("Backups (3)")
        val labels = listOf(Labels.COPY_TO, Labels.SELECT, Labels.BULK_EDIT_ALL, Labels.EDIT_FIRST, Labels.DONE, Labels.RENAME,
            Labels.DISCARD_EDITS, Labels.DELETE_RADIO, Labels.ALSO_DELETE_BACKUPS, Labels.SAVE, Labels.APPLY, Labels.CLEAR_CHANNEL,
            Labels.CLEAR, Labels.PREVIEW, Labels.MOVE, Labels.KEEP, Labels.INCLUDE_IN_SCAN, Labels.SKIP_IN_SCAN, Labels.TX_ALLOWED,
            Labels.RX_ONLY, Labels.TX_INHIBIT, Labels.writeTo("A very long radio name indeed"), Labels.bulkEditN(1000),
            Labels.moveN(1000), Labels.clearN(1000), Texts.clearText(listOf(1)), Texts.clearText(listOf(1, 2)),
            Texts.discardText("A"), Texts.deleteText("A"), Texts.nameHint(0), Texts.nameHint(6), Texts.freqInvalid("RX"))
        labels.forEach { assertThat(it).doesNotContain("…"); assertThat(it).doesNotContain("...") }
        assertThat(Labels.writeTo("A very long radio name indeed")).endsWith("indeed")
        assertThat(Texts.freqInvalid("RX")).isEqualTo("RX must be a number like 446.00625.")
    }

    // ------------------------------------------------------------------ drag and drop (Task 6)

    @Test
    fun dropTargetIsTheRowUnderThePointer() {
        // three 40 px rows, the first scrolled 10 px out of view
        val tops = listOf(-10f, 30f, 70f)
        assertThat(dropTarget(-10f, tops, 40f)).isEqualTo(0)       // a row's top edge belongs to it
        assertThat(dropTarget(29.9f, tops, 40f)).isEqualTo(0)
        assertThat(dropTarget(30f, tops, 40f)).isEqualTo(1)
        assertThat(dropTarget(109.9f, tops, 40f)).isEqualTo(2)     // the last row ends at its top + rowHeight
        // rows of different heights (wrapped cells): the next row's top ends the previous one
        assertThat(dropTarget(60f, listOf(0f, 50f, 82f), 32f)).isEqualTo(1)
    }

    @Test
    fun dropTargetIsNullOutsideTheList() {
        val tops = listOf(0f, 32f, 64f)
        assertThat(dropTarget(-0.1f, tops, 32f)).isNull()
        assertThat(dropTarget(96f, tops, 32f)).isNull()
        assertThat(dropTarget(500f, tops, 32f)).isNull()
        assertThat(dropTarget(10f, emptyList(), 32f)).isNull()
    }

    private fun rows(used: Set<Int>, last: Int = 16) = (1..last).map { Row(it, empty = it !in used) }

    @Test
    fun aSelfDropOrAnEmptyRowIsNoMove() {
        val r = rows(used = setOf(1, 2, 3))
        assertThat(dragPlan(emptySet(), dragged = 2, target = 2, rows = r, channelCount = 16)).isNull()
        assertThat(dragPlan(setOf(1, 2), dragged = 2, target = 2, rows = r, channelCount = 16)).isNull()
        assertThat(dragPlan(emptySet(), dragged = 9, target = 1, rows = r, channelCount = 16)).isNull()      // empty row: nothing to move
        assertThat(dragPlan(emptySet(), dragged = 99, target = 1, rows = r, channelCount = 16)).isNull()     // not a row of the page
    }

    @Test
    fun oneRowMovesAndReportsWhatItOverwrites() {
        val r = rows(used = setOf(1, 2, 3))
        assertThat(dragPlan(emptySet(), 1, 3, r, 16)).isEqualTo(MoveRequest(listOf(1), 3, listOf(3)))
        assertThat(dragPlan(emptySet(), 1, 7, r, 16)).isEqualTo(MoveRequest(listOf(1), 7, emptyList()))
        // in Select mode an unselected row moves alone
        assertThat(dragPlan(setOf(2, 3), 1, 7, r, 16)).isEqualTo(MoveRequest(listOf(1), 7, emptyList()))
    }

    @Test
    fun aSelectedRowDragsTheWholeSelectionInOrder() {
        val r = rows(used = setOf(1, 2, 3, 5, 8))
        // 2 and 3 selected, 3 dropped on 6: the block shifts by 3 (2 -> 5, 3 -> 6) and keeps its order; 5 is overwritten
        assertThat(dragPlan(setOf(3, 2), 3, 6, r, 16)).isEqualTo(MoveRequest(listOf(2, 3), 5, listOf(5)))
        // gaps are kept (the core's Move): 1 and 3 dropped one lower land on 2 and 4; 2 is used, 4 is empty
        assertThat(dragPlan(setOf(1, 3), 1, 2, r, 16)).isEqualTo(MoveRequest(listOf(1, 3), 2, listOf(2)))
        // a destination the block itself vacates is not an overwrite
        assertThat(dragPlan(setOf(1, 2, 3), 1, 2, r, 16)).isEqualTo(MoveRequest(listOf(1, 2, 3), 2, emptyList()))
        // empty rows in the selection are not moved
        assertThat(dragPlan(setOf(3, 4), 3, 10, r, 16)).isEqualTo(MoveRequest(listOf(3), 10, emptyList()))
    }

    @Test
    fun aBlockDragThatWouldPushAChannelPastEitherEndIsNoMove() {
        val r = rows(used = setOf(1, 2, 3, 15, 16))
        // 1-3 selected, 3 dropped on 1: the block would start at -1, channels 1 and 2 would be lost
        assertThat(dragPlan(setOf(1, 2, 3), 3, 1, r, 16)).isNull()
        // 1-3 selected, 1 dropped on 15: 3 would land on 17 on a 16-channel radio
        assertThat(dragPlan(setOf(1, 2, 3), 1, 15, r, 16)).isNull()
        // right at both ends is fine
        assertThat(dragPlan(setOf(1, 2, 3), 1, 14, r, 16)).isEqualTo(MoveRequest(listOf(1, 2, 3), 14, listOf(15, 16)))
        assertThat(dragPlan(setOf(15, 16), 16, 2, r, 16)).isEqualTo(MoveRequest(listOf(15, 16), 1, listOf(1, 2)))
    }

    @Test
    fun aMoveAsksFirstOnlyWhenItReplacesOrLeavesOutAChannel() {
        val r = rows(used = setOf(1, 2, 3, 7))
        assertThat(movePlan(listOf(1), 9, r, 16)!!.needsConfirm).isFalse()
        assertThat(movePlan(listOf(1), 7, r, 16)!!.needsConfirm).isTrue()
        val pushed = movePlan(listOf(1, 2, 3), 15, r, 16)!!
        assertThat(pushed.leftOut).containsExactly(3)      // 1 lands on 15, 2 on 16, 3 has nowhere to go
        assertThat(pushed.needsConfirm).isTrue()
        assertThat(movePlan(listOf(9, 10), 1, r, 16)).isNull()      // only empty rows: nothing to move
    }

    @Test
    fun theMoveConfirmSaysWhatMovesAndWhatIsReplaced() {
        val r = rows(used = setOf(1, 2, 3, 5, 7))
        val one = movePlan(listOf(1), 3, r, 16)!!
        assertThat(moveConfirmText(one, listOf("Channel 3 is replaced."))).isEqualTo(
            "Move channel 1 to 3? Channel 3 is replaced. Nothing changes on the radio until you write it.")
        val block = movePlan(listOf(1, 2, 3), 5, r, 16)!!
        assertThat(moveConfirmText(block, listOf("Channel 5 is replaced.", "Channel 7 is replaced."))).isEqualTo(
            "Move channels 1–3 to 5–7? Channels 5 and 7 are replaced. Nothing changes on the radio until you write it.")
        // a channel with nowhere to go: the core's notes say what is replaced and what is left out
        val pushed = movePlan(listOf(2, 3), 16, r, 16)!!
        val notes = listOf("Channel 3 has nowhere to go (this radio has 16 channels) and is left out.")
        assertThat(moveConfirmText(pushed, notes)).isEqualTo(
            "Move channels 2–3 to 16–17? Channel 3 has nowhere to go (this radio has 16 channels) and is left out. " +
                "Nothing changes on the radio until you write it.")
        listOf(moveConfirmText(one, emptyList()), moveConfirmText(block, emptyList())).forEach {
            assertThat(it).doesNotContain("->")
            assertThat(it).doesNotContain("ch ")
        }
        assertThat(Texts.MOVE_CONFIRM_TITLE).isEqualTo("Move")
        assertThat(Texts.DRAG_HINT).isEqualTo("Hold a channel to drag it")
    }
}
