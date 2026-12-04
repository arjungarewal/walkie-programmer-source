package com.walkieprogrammer.ui

import com.google.common.truth.Truth.assertThat
import com.walkieprogrammer.model.ModelList
import com.walkieprogrammer.py.WalkieError
import com.walkieprogrammer.radio.ProgressState
import com.walkieprogrammer.radio.ModelChoice
import com.walkieprogrammer.radio.UserFacingError
import com.walkieprogrammer.radio.choiceAfterFailure
import com.walkieprogrammer.radio.experimentalNotice
import com.walkieprogrammer.radio.modelChoiceOf
import com.walkieprogrammer.ui.sheets.initialModel
import com.walkieprogrammer.ui.sheets.modelDisplayName
import com.walkieprogrammer.ui.sheets.ReadingView
import com.walkieprogrammer.ui.sheets.errorSheetButtons
import com.walkieprogrammer.ui.sheets.modelGroups
import com.walkieprogrammer.ui.sheets.nextReadingView
import com.walkieprogrammer.ui.sheets.whichRadioTitle
import com.walkieprogrammer.ui.sheets.openReplacesEdits
import com.walkieprogrammer.ui.sheets.NEW_RADIO_ID
import com.walkieprogrammer.model.Candidate
import com.walkieprogrammer.model.ReadStaged
import org.junit.Test

/** The pure parts of the sheets: reading steps, model-picker groups, error-sheet buttons, label rules. */
class SheetLogicTest {

    private fun fold(vararg p: ProgressState): ReadingView = p.fold(ReadingView()) { v, s -> nextReadingView(v, s) }

    @Test
    fun readingStepsFollowTheCoreProgressTexts() {
        assertThat(fold(ProgressState(1, 4, "Looking for the radio: BF-888SD")).step).isEqualTo(0)
        val found = fold(ProgressState(1, 4, "Looking for the radio: BF-888SD"), ProgressState(0, 0, "Found a BF-888SD."))
        assertThat(found.found).isEqualTo("BF-888SD")
        assertThat(found.step).isEqualTo(1)
        val mid = fold(ProgressState(0, 0, "Found a BF-888SD."), ProgressState(22, 48, "Read channels · block 22 of 48"))
        assertThat(mid.step).isEqualTo(1)
        assertThat(mid.readLine).isEqualTo("Read channels · block 22 of 48")
        assertThat(mid.found).isEqualTo("BF-888SD")
        val last = fold(ProgressState(0, 0, "Found a BF-888SD."), ProgressState(48, 48, "Read channels · block 48 of 48"))
        assertThat(last.step).isEqualTo(2)
    }

    @Test
    fun stepsAdvanceWithoutTheFoundReport() {
        // the state flow conflates: "Found a ..." can be skipped when the first block lands in the same frame
        val mid = fold(ProgressState(1, 4, "Looking for the radio: BF-888SD"), ProgressState(3, 48, "Read channels · block 3 of 48"))
        assertThat(mid.step).isEqualTo(1)
        assertThat(mid.found).isNull()
        assertThat(mid.readLine).isEqualTo("Read channels · block 3 of 48")
        assertThat(fold(ProgressState(48, 48, "Read channels · block 48 of 48")).step).isEqualTo(2)
        // a late detecting report never moves a step back
        assertThat(nextReadingView(mid, ProgressState(2, 4, "Looking for the radio: UV-5R")).step).isEqualTo(1)
    }

    @Test
    fun theSearchShowsEachFamilyOnTheIdentifyLine() {
        val first = fold(ProgressState(0, 0, "Looking for the radio: Baofeng GMSK"))
        assertThat(first.step).isEqualTo(0)
        assertThat(first.identifyLine).isEqualTo("Looking for the radio: Baofeng GMSK")
        assertThat(first.searching).isTrue()
        val later = nextReadingView(first, ProgressState(0, 0, "Looking for the radio: Baofeng UV-5R family"))
        assertThat(later.identifyLine).isEqualTo("Looking for the radio: Baofeng UV-5R family")
        assertThat(later.searching).isTrue()
        // once found, the line is the plain step again and the bar is determinate
        val found = nextReadingView(later, ProgressState(0, 0, "Found a BF-888SD."))
        assertThat(found.identifyLine).isEqualTo(Texts.STEP_IDENTIFY)
        assertThat(found.searching).isFalse()
        val block = nextReadingView(later, ProgressState(3, 48, "Read channels · block 3 of 48"))
        assertThat(block.identifyLine).isEqualTo(Texts.STEP_IDENTIFY)
        assertThat(block.searching).isFalse()
        assertThat(ReadingView().identifyLine).isEqualTo(Texts.STEP_IDENTIFY)
    }

    @Test
    fun whichModelPreselectsThePreferredModelAndHidesTheChirpPrefix() {
        val choice = ModelChoice("Which one is it?", listOf("CHIRP: Baofeng UV-82", "CHIRP: Baofeng UV-5R"), "CHIRP: Baofeng UV-5R")
        assertThat(initialModel(choice)).isEqualTo("CHIRP: Baofeng UV-5R")
        assertThat(initialModel(choice.copy(preferred = "CHIRP: Not listed"))).isEqualTo("CHIRP: Baofeng UV-82")
        assertThat(initialModel(choice.copy(models = emptyList(), preferred = ""))).isEmpty()
        assertThat(modelDisplayName("CHIRP: Baofeng UV-5R")).isEqualTo("Baofeng UV-5R")
        assertThat(modelDisplayName("BF-888SD")).isEqualTo("BF-888SD")
        assertThat(Texts.found("CHIRP: Baofeng UV-5R")).isEqualTo("Found a Baofeng UV-5R.")
        assertThat(Texts.found("BF-888SD")).startsWith(Texts.FOUND_PREFIX)
        assertThat(Texts.demoPort("demo radio")).isEqualTo("Demo port: demo radio")
        assertThat(Texts.modelLine("CHIRP: Baofeng UV-5R", 128)).isEqualTo("Baofeng UV-5R · 128 channels")
    }

    @Test
    fun aNeedsModelReadBecomesAModelChoiceAndAFailedChosenReadAsksAgain() {
        val needs = ReadStaged(staged = "", needs_model = true, family = "Baofeng UV-5R family",
            models = listOf("CHIRP: Baofeng UV-5R", "CHIRP: Baofeng UV-82"), preferred = "CHIRP: Baofeng UV-5R", question = "Which one is it?")
        val choice = modelChoiceOf(needs)!!
        assertThat(choice).isEqualTo(ModelChoice("Which one is it?", needs.models, "CHIRP: Baofeng UV-5R"))
        assertThat(modelChoiceOf(ReadStaged(staged = "s.bin", model = "BF-888SD"))).isNull()
        val stopped = WalkieError("UserError", "The radio stopped answering.", code = WalkieError.STOPPED_ANSWERING)
        val silent = WalkieError("UserError", "The radio isn't answering.", code = WalkieError.NOT_ANSWERING)
        val cancelled = WalkieError("UserError", "Cancelled.", code = WalkieError.CANCELLED)
        assertThat(choiceAfterFailure(choice, stopped)).isEqualTo(choice)
        assertThat(choiceAfterFailure(choice, silent)).isEqualTo(choice)
        assertThat(choiceAfterFailure(choice, cancelled)).isNull()
        assertThat(choiceAfterFailure(null, stopped)).isNull()
        assertThat(choiceAfterFailure(choice, IllegalStateException("x"))).isNull()
    }

    @Test
    fun cancellingTheExperimentalNoticeRunsItsCancelAndContinueAcknowledgesThenReads() {
        val log = mutableListOf<String>()
        val n = experimentalNotice("CHIRP: Baofeng UV-5R", "text", acknowledge = { log += "ack $it" }, run = { log += "read" },
            onCancel = { log += "choice back" })
        assertThat(n.cancelable).isTrue()
        n.onCancel!!.invoke()
        assertThat(log).containsExactly("choice back")
        log.clear()
        n.onOk!!.invoke()
        assertThat(log).containsExactly("ack CHIRP: Baofeng UV-5R", "read").inOrder()
        assertThat(experimentalNotice("m", "t", {}, {}).onCancel).isNull()
    }

    @Test
    fun uploadRefusedSheetOffersChooseTheModelTryAgainAndClose() {
        val refused = UserFacingError(WalkieError.UPLOAD_REFUSED,
            "The radio refused the upload: x. Check that the chosen model matches the radio, then try again.", retry = {}, onModelChosen = {})
        assertThat(errorSheetButtons(refused)).containsExactly("Choose the model", "Try again", "Close").inOrder()
    }

    @Test
    fun whichRadioTitleNamesAnOpenedFile() {
        val c = listOf(Candidate("r1", "Demo"))
        assertThat(whichRadioTitle(ReadStaged("s", "BF-888SD", candidates = c))).isEqualTo("This is a BF-888SD. Which one?")
        assertThat(whichRadioTitle(ReadStaged("s", "BF-888SD"))).isEqualTo("This is a BF-888SD. Name it")
        // a CHIRP model is named without the "CHIRP: " prefix in the title and the subtitle
        assertThat(whichRadioTitle(ReadStaged("s", "CHIRP: Baofeng UV-5R Mini"))).isEqualTo("This is a Baofeng UV-5R Mini. Name it")
        assertThat(whichRadioTitle(ReadStaged("s", "CHIRP: Baofeng UV-5R Mini", candidates = c))).isEqualTo("This is a Baofeng UV-5R Mini. Which one?")
        assertThat(Texts.onlyYour("CHIRP: Baofeng UV-5R Mini")).isEqualTo("Only your Baofeng UV-5R Mini radios are listed.")
        assertThat(whichRadioTitle(ReadStaged("s", "BF-888SD", candidates = c, source = "file:old.bin")))
            .isEqualTo("Open old.bin as which radio?")
        assertThat(whichRadioTitle(ReadStaged("s", "BF-888SD", source = "file:/storage/x/old.img")))
            .isEqualTo("Open old.img as a new radio. Name it")
    }

    @Test
    fun openingAFileIntoARadioWithUnwrittenEditsAsksFirst() {
        val c = listOf(Candidate("e", "Edited", state = "edited"), Candidate("l", "Loaded", state = "loaded"), Candidate("c", "Clean", state = "clean"))
        val file = ReadStaged("s", "BF-888SD", candidates = c, source = "file:old.bin")
        assertThat(openReplacesEdits(file, "e")).isTrue()
        assertThat(openReplacesEdits(file, "l")).isTrue()
        assertThat(openReplacesEdits(file, "c")).isFalse()
        assertThat(openReplacesEdits(file, NEW_RADIO_ID)).isFalse()
        // a read never replaces edits (the core keeps them and only backs the read up)
        assertThat(openReplacesEdits(file.copy(source = ""), "e")).isFalse()
        assertThat(Texts.replaceEditsConfirm("Kitchen", "old.bin"))
            .isEqualTo("Replace the unwritten edits of Kitchen with old.bin? Nothing changes on the radio until you write it.")
    }

    @Test
    fun chirpProgressTextIsNotShown() {
        val v = fold(ProgressState(0, 0, "Found a UV-5R."), ProgressState(3, 10, "Cloning from radio 0x0100"))
        assertThat(v.readLine).isEqualTo("Read channels")
        assertThat(v.fraction).isWithin(0.001f).of(0.3f)
    }

    private val models = ModelList(
        auto = "Auto-detect",
        native = listOf("BF-888SD", "UV-17 Pro"),
        lab = listOf("Lab: test"),
        vendors = mapOf("Retevis" to listOf("RT22"), "baofeng" to listOf("BF-888SD", "UV-5R"), "Alinco" to listOf("DJ-596")),
    )

    @Test
    fun pickerGroupsOursFirstThenLabThenVendorsAlphabetically() {
        val groups = modelGroups(models, "")
        assertThat(groups.map { it.title }).containsExactly("Walkie Programmer drivers", "Lab drivers", "Alinco", "baofeng", "Retevis").inOrder()
        assertThat(groups.first { it.title == "baofeng" }.models).containsExactly("UV-5R")   // BF-888SD is already under ours
    }

    @Test
    fun pickerSearchFiltersByModelOrVendor() {
        assertThat(modelGroups(models, "uv").map { it.title to it.models })
            .containsExactly("Walkie Programmer drivers" to listOf("UV-17 Pro"), "baofeng" to listOf("UV-5R")).inOrder()
        assertThat(modelGroups(models, "RETEVIS").single().models).containsExactly("RT22")
        assertThat(modelGroups(models, "nothing like this")).isEmpty()
    }

    @Test
    fun errorSheetAlwaysEndsWithCloseAndHidesWhatCannotRun() {
        val notAnswering = UserFacingError(WalkieError.NOT_ANSWERING, "The radio isn't answering. Check it.", retry = {}, onModelChosen = {})
        assertThat(errorSheetButtons(notAnswering)).containsExactly("Try again", "Choose the model", "Close").inOrder()
        assertThat(errorSheetButtons(notAnswering.copy(onModelChosen = null))).containsExactly("Try again", "Close").inOrder()
        assertThat(errorSheetButtons(notAnswering.copy(retry = null))).containsExactly("Choose the model", "Close").inOrder()
        val wrong = UserFacingError(WalkieError.WRONG_RADIO, "The radio plugged in is a BF-888SD, not X (UV-17 Pro). Plug in X and try again.", retry = null)
        assertThat(errorSheetButtons(wrong)).containsExactly("Close")
        assertThat(wrong.title).isEqualTo("The radio plugged in is a BF-888SD, not X (UV-17 Pro).")
        assertThat(wrong.body).isEqualTo("Plug in X and try again.")
    }

    @Test
    fun labelsAndTextsHaveNoEllipsis() {
        val labels = listOf(Labels.READ_FROM_RADIO, Labels.CHOOSE_MODEL, Labels.TRY_AGAIN, Labels.COPY_BETWEEN, Labels.OPEN_FILE,
            Labels.NEW_RADIO, Labels.CANCEL, Labels.OPEN, Labels.CLOSE, Labels.CLOSE_RADIO, Labels.LAB, Labels.CHIRP_LIBRARY,
            Labels.NAV_RADIOS, Labels.NAV_FILES, Labels.NAV_ADVANCED)
        val texts = LabelRules.texts
        assertThat(texts).containsAtLeast(Texts.NO_RADIOS, Texts.LOADING_MODELS)   // the reflection found the constants
        (labels + LabelRules.labels + texts).forEach { assertThat(LabelRules.hasEllipsis(it)).isFalse() }
    }
}
