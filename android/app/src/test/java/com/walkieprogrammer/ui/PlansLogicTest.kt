package com.walkieprogrammer.ui

import com.google.common.truth.Truth.assertThat
import com.walkieprogrammer.files.SafFiles
import com.walkieprogrammer.model.PlanPage
import com.walkieprogrammer.model.PlanSummary
import com.walkieprogrammer.ui.plans.canDelete
import com.walkieprogrammer.ui.plans.PLAN_NAME_MAX
import com.walkieprogrammer.ui.plans.canSave
import com.walkieprogrammer.ui.plans.planNameInput
import com.walkieprogrammer.ui.plans.planMeta
import com.walkieprogrammer.ui.plans.unbrokenParts
import org.junit.Test

/** The pure parts of the Plans screen, the plan page and the Save as a plan dialog. */
class PlansLogicTest {

    private val group = PlanSummary(id = "group-default", name = "Group plan", channels = 17, revision = 2, builtin = true,
        kind_text = "Built-in")
    private val mine = PlanSummary(id = "a1b2c3d4", name = "Demo plan", channels = 16, revision = 1, builtin = false,
        kind_text = "Added by you", updated = "2026-11-27", updated_text = "27 Nov 2026")

    @Test
    fun theMetaLineLeavesOutABlankDate() {
        assertThat(Texts.planMeta("Built-in", 17, 2, "")).isEqualTo("Built-in · 17 channels · Version 2")
        assertThat(planMeta(group)).isEqualTo("Built-in · 17 channels · Version 2")
    }

    @Test
    fun theMetaLineEndsWithTheDateWhenThereIsOne() {
        assertThat(Texts.planMeta("Added by you", 1, 3, "27 Nov 2026")).isEqualTo("Added by you · 1 channel · Version 3 · 27 Nov 2026")
        assertThat(planMeta(mine)).isEqualTo("Added by you · 16 channels · Version 1 · 27 Nov 2026")
        val page = PlanPage(id = "a1b2c3d4", channels = 16, revision = 1, kind_text = "Added by you", updated_text = "27 Nov 2026")
        assertThat(planMeta(page)).isEqualTo("Added by you · 16 channels · Version 1 · 27 Nov 2026")
    }

    @Test
    fun theShownMetaLineWrapsOnlyBetweenItsParts() {
        assertThat(unbrokenParts("Added by you · 16 channels · Version 1 · 27 Nov"))
            .isEqualTo("Added by you · 16 channels · Version 1 · 27 Nov")
    }

    @Test
    fun onlyAPlanThatIsNotBuiltInCanBeDeleted() {
        assertThat(canDelete(group)).isFalse()
        assertThat(canDelete(mine)).isTrue()
    }

    @Test
    fun aNewPlanNeedsANameAndANewVersionNeedsAChosenPlan() {
        assertThat(canSave(null, "Demo plan")).isTrue()
        assertThat(canSave(null, "")).isFalse()
        assertThat(canSave(null, "   ")).isFalse()
        // a new version may keep the plan's own name: only the chosen plan counts
        assertThat(canSave("group-default", "")).isTrue()
        assertThat(canSave("", "Demo plan")).isFalse()
    }

    @Test
    fun theNameFieldTakesAtMostSixtyCharacters() {
        assertThat(PLAN_NAME_MAX).isEqualTo(60)
        assertThat(planNameInput("a".repeat(61))).isEqualTo("a".repeat(60))
        assertThat(planNameInput("Group plan")).isEqualTo("Group plan")
    }

    @Test
    fun aNewVersionSaysWhatItBecomes() {
        assertThat(com.walkieprogrammer.ui.Texts.newVersionNote("Group plan")).isEqualTo("This becomes Group plan on this phone.")
    }

    @Test
    fun aPlanFileHasThePlanMimeType() {
        assertThat(SafFiles.PLAN_MIME).isEqualTo("application/x-walkie-plan")
        assertThat(SafFiles.mimeFor("demo-plan-v2.walkieplan")).isEqualTo(SafFiles.PLAN_MIME)
        assertThat(SafFiles.mimeFor("X.WALKIEPLAN")).isEqualTo(SafFiles.PLAN_MIME)
    }

    @Test
    fun theWordingFromTheBrief() {
        assertThat(Labels.PLANS).isEqualTo("Channel plans")
        assertThat(Labels.IMPORT_PLAN).isEqualTo("Import a plan")
        assertThat(Labels.LOAD_ONTO).isEqualTo("Load onto a radio")
        assertThat(Labels.COPY_SELECTED).isEqualTo("Copy selected to a radio")
        assertThat(Labels.SAVE_AS_PLAN).isEqualTo("Save as a plan")
        assertThat(Labels.NEW_PLAN).isEqualTo("A new plan")
        assertThat(Labels.NEW_VERSION_OF).isEqualTo("A new version of")
        assertThat(Texts.PLANS_SECTION).isEqualTo("Channel plans")
        assertThat(Texts.PLANS_INTRO).isEqualTo("A plan is a set of channels you can load onto any radio.")
        assertThat(Texts.PLANS_MAKE_HINT).isEqualTo("To make a plan, open a radio and choose Save as a plan from its menu.")
        assertThat(Texts.PLAN_REPLACE_TITLE).isEqualTo("Replace this plan?")
        assertThat(Texts.deletePlanText("Demo plan")).isEqualTo("Delete Demo plan from this phone?")
        assertThat(Texts.FIELD_PLAN_NAME).isEqualTo("Plan name")
        assertThat(Texts.FIELD_PLAN_DESCRIPTION).isEqualTo("What it is for")
    }
}
