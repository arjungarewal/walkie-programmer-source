package com.walkieprogrammer.ui

import com.google.common.truth.Truth.assertThat
import com.walkieprogrammer.model.PlanDropped
import com.walkieprogrammer.model.PlanFit
import com.walkieprogrammer.model.PlanLand
import com.walkieprogrammer.model.PlanSummary
import com.walkieprogrammer.model.Row
import com.walkieprogrammer.ui.sheets.PlanLoadInputs
import com.walkieprogrammer.ui.sheets.PlanLoadRequest
import com.walkieprogrammer.ui.sheets.canApply
import com.walkieprogrammer.ui.sheets.currentInputs
import com.walkieprogrammer.ui.sheets.droppedLines
import com.walkieprogrammer.ui.sheets.landLines
import com.walkieprogrammer.ui.sheets.planPickLine
import com.walkieprogrammer.ui.sheets.sameOutcome
import com.walkieprogrammer.ui.sheets.showClearRest
import com.walkieprogrammer.ui.sheets.showStart
import org.junit.Test

/** The pure parts of the Load a plan sheet. */
class PlanLoadLogicTest {

    private fun row(n: Int, rx: String, txTone: String = "", name: String = "") =
        Row(number = n, empty = false, name = name, rx = rx, tx = rx, tx_tone = txTone)

    private val fresh = PlanLand(number = 2, slot = 2, row = row(2, "446.01875", "D047N"), was = null)
    private val replacing = PlanLand(number = 1, slot = 1, row = row(1, "446.00625", name = "PMR1"), was = row(1, "430.12500", "67.0"))
    private val unchanged = PlanLand(number = 3, slot = 3, row = row(3, "446.03125"), was = row(3, "446.03125"), changes = false)

    private fun fit(count: Int = 3, lands: List<PlanLand> = listOf(replacing, fresh, unchanged), dropped: List<PlanDropped> = emptyList()) =
        PlanFit(plan_id = "group-default", radio_id = "r1", count = count, lands = lands, dropped = dropped)

    private val request = PlanLoadRequest("r1", "group-default")
    private val shownFor = PlanLoadInputs("r1", "group-default", 1, clearRest = false, slots = emptyList())

    @Test
    fun applyNeedsTheShownPreviewToMatchTheInputsSomethingLandingAndNothingRunning() {
        val now = currentInputs(request, "r1", "group-default", "1", clearRest = false)
        assertThat(now).isEqualTo(shownFor)
        assertThat(canApply(fit(), shownFor, now, busy = false, working = false)).isTrue()
        assertThat(canApply(fit(count = 0, lands = emptyList()), shownFor, now, busy = false, working = false)).isFalse()
        assertThat(canApply(null, null, now, busy = false, working = false)).isFalse()
        assertThat(canApply(fit(), shownFor, now, busy = true, working = false)).isFalse()
        assertThat(canApply(fit(), shownFor, now, busy = false, working = true)).isFalse()
    }

    @Test
    fun changingAnInputDisablesApplyUntilItsPreviewShows() {
        // the clear switch flipped: the preview on screen does not show the clearing yet
        val cleared = currentInputs(request, "r1", "group-default", "1", clearRest = true)
        assertThat(canApply(fit(), shownFor, cleared, busy = false, working = false)).isFalse()
        assertThat(canApply(fit(), cleared, cleared, busy = false, working = false)).isTrue()
        // chosen slots: a new start is a new load
        val slots = PlanLoadRequest(null, "group-default", listOf(3, 4))
        val at5 = currentInputs(slots, "r1", "group-default", "5", clearRest = false)
        val at6 = currentInputs(slots, "r1", "group-default", "6", clearRest = false)
        assertThat(canApply(fit(), at5, at6, busy = false, working = false)).isFalse()
        // no valid start, no radio or no plan: nothing to apply
        assertThat(currentInputs(slots, "r1", "group-default", "0", clearRest = false)).isNull()
        assertThat(currentInputs(slots, "r1", "group-default", "", clearRest = false)).isNull()
        assertThat(currentInputs(request, null, "group-default", "1", clearRest = false)).isNull()
        assertThat(canApply(fit(), at5, null, busy = false, working = false)).isFalse()
    }

    @Test
    fun clearRestOnlyCountsForAWholePlan() {
        val slots = PlanLoadRequest(null, "group-default", listOf(3))
        assertThat(currentInputs(slots, "r1", "group-default", "2", clearRest = true)!!.clearRest).isFalse()
        assertThat(currentInputs(request, "r1", "group-default", "1", clearRest = true)!!.clearRest).isTrue()
    }

    @Test
    fun aFreshPreviewThatSaysSomethingElseIsNotTheSameOutcome() {
        assertThat(sameOutcome(fit(), fit())).isTrue()
        assertThat(sameOutcome(fit(), fit(count = 2, lands = listOf(replacing, fresh)))).isFalse()
        assertThat(sameOutcome(fit(), fit().copy(replaces = listOf(1)))).isFalse()
        assertThat(sameOutcome(fit(), fit().copy(cleared = 3))).isFalse()
        assertThat(sameOutcome(fit(), fit(dropped = listOf(PlanDropped(17, "Vertel-1", "too far"))))).isFalse()
    }

    @Test
    fun aNewChannelLineHasNoWas() {
        assertThat(Texts.planLandLine(fresh)).isEqualTo("2  446.01875  D047N")
        // a channel with no TX tone shows a dash
        assertThat(Texts.planLandLine(PlanLand(5, 5, row(5, "446.05625")))).isEqualTo("5  446.05625  -")
    }

    @Test
    fun aReplacingLineSaysWhatWasThere() {
        assertThat(Texts.planLandLine(replacing)).isEqualTo("1  PMR1  446.00625  -  (was 430.12500 67.0)")
        // an empty slot underneath is not a replacement
        val overEmpty = PlanLand(4, 4, row(4, "446.04375"), was = Row(number = 4, empty = true))
        assertThat(Texts.planLandLine(overEmpty)).isEqualTo("4  446.04375  -")
    }

    @Test
    fun onlyChangedChannelsAreListed() {
        assertThat(landLines(fit())).containsExactly(Texts.planLandLine(replacing), Texts.planLandLine(fresh)).inOrder()
        assertThat(landLines(null)).isEmpty()
    }

    @Test
    fun droppedSlotsHaveTheirReason() {
        assertThat(Texts.planDroppedLine(17, "Vertel-1", "the radio only has 16 channels")).isEqualTo("Slot 17 (Vertel-1): the radio only has 16 channels")
        assertThat(Texts.planDroppedLine(9, "", "470.00000 MHz is outside the radio's bands")).isEqualTo("Slot 9: 470.00000 MHz is outside the radio's bands")
        val f = fit(dropped = listOf(PlanDropped(17, "Vertel-1", "the radio only has 16 channels"), PlanDropped(18, "", "too far")))
        assertThat(droppedLines(f)).containsExactly("Slot 17 (Vertel-1): the radio only has 16 channels", "Slot 18: too far").inOrder()
        assertThat(droppedLines(null)).isEmpty()
    }

    @Test
    fun theWholePlanOffersClearRestChosenSlotsOfferAStart() {
        val whole = PlanLoadRequest("r1", "group-default")
        val chosen = PlanLoadRequest(null, "group-default", listOf(3, 4))
        assertThat(showClearRest(whole)).isTrue()
        assertThat(showStart(whole)).isFalse()
        assertThat(showClearRest(chosen)).isFalse()
        assertThat(showStart(chosen)).isTrue()
    }

    @Test
    fun theTextsFollowTheBrief() {
        assertThat(Texts.planVersion(3)).isEqualTo("Version 3")
        assertThat(Texts.planOnto("Group plan", "Kitchen")).isEqualTo("Load Group plan onto Kitchen")
        assertThat(Labels.LOAD_PLAN).isEqualTo("Load a plan")
        assertThat(Labels.CLEAR_REST).isEqualTo("Also clear the channels after it")
        assertThat(Texts.PLAN_NOT_WRITTEN_YET).isEqualTo("Nothing changes on the radio until you write it.")
        assertThat(Texts.PLAN_CHANGED).isEqualTo("The plan or the radio changed. Check the preview again.")
        assertThat(Texts.NO_RADIOS).isEqualTo("No radios yet. Turn one on, plug in the cable and press Read.")
    }

    @Test
    fun aPlanInThePickerShowsItsKindSizeAndVersion() {
        val p = PlanSummary(id = "group-default", name = "Group plan", channels = 17, revision = 2, kind_text = "Built-in")
        assertThat(planPickLine(p)).isEqualTo("Built-in · 17 channels · Version 2")
    }
}
