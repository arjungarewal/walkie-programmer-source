package com.walkieprogrammer.radio

import com.google.common.truth.Truth.assertThat
import com.walkieprogrammer.py.WalkieError
import org.junit.Test

/** Which buttons the error sheet offers for each radio_api code; pure, so no Android or Chaquopy needed. */
class ErrorPresentationTest {

    private val retry: () -> Unit = {}

    @Test
    fun uploadRefusedOffersChooseTheModelThenTryAgain() {
        val text = "The radio refused the upload: Radio identification failed. Check that the chosen model matches the radio, then try again."
        val p = presentError(WalkieError("UserError", text, code = WalkieError.UPLOAD_REFUSED), retry, onModelChosen = {})
        assertThat(p.error!!.buttons).containsExactly("Choose the model", "Try again").inOrder()
        assertThat(p.error!!.message).isEqualTo(text)
        assertThat(presentError(WalkieError("UserError", text, code = WalkieError.UPLOAD_REFUSED), null).error!!.buttons)
            .containsExactly("Choose the model")
    }

    @Test
    fun writeInterruptedStillOffersOnlyOk() {
        val p = presentError(WalkieError("UserError", "Writing to Kitchen was interrupted; the radio may be half-written. Reason: USB gone.",
            code = WalkieError.WRITE_INTERRUPTED), retry)
        assertThat(p.error!!.buttons).containsExactly("OK")
    }

    @Test
    fun notAnsweringOffersTryAgainAndChooseTheModel() {
        val p = presentError(WalkieError("UserError", "The radio isn't answering.", code = WalkieError.NOT_ANSWERING), retry)
        assertThat(p.error!!.buttons).containsExactly("Try again", "Choose the model").inOrder()
        assertThat(p.error!!.message).isEqualTo("The radio isn't answering.")
        assertThat(p.error!!.code).isEqualTo("not_answering")
    }

    @Test
    fun unknownFileModelOffersOnlyChooseTheModel() {
        val p = presentError(WalkieError("UserError", "This file doesn't say which radio it is from.", code = WalkieError.FILE_MODEL_UNKNOWN), retry)
        assertThat(p.error!!.buttons).containsExactly("Choose the model")
    }

    @Test
    fun cancelledOnlySetsTheStatusLine() {
        val p = presentError(WalkieError("UserError", "Cancelled.", code = WalkieError.CANCELLED), retry)
        assertThat(p.error).isNull()
        assertThat(p.status).isEqualTo("Cancelled.")
    }

    @Test
    fun usbRefusedOffersTryAgain() {
        val p = presentError(usbRefused(), retry)
        assertThat(p.error!!.message).isEqualTo("USB access was refused. Unplug the cable, plug it back in and press Read again.")
        assertThat(p.error!!.code).isEqualTo("usb_refused")
        assertThat(p.error!!.buttons).containsExactly("Try again")
    }

    @Test
    fun aBluetoothJobStartsWhenThePermissionIsHeldAndBluetoothIsOn() {
        assertThat(bluetoothPreflight(permitted = true, enabled = true, sdk = 35)).isNull()
        assertThat(bluetoothPreflight(permitted = true, enabled = true, sdk = 30)).isNull()
    }

    @Test
    fun bluetoothOffBeforeAJobOffersTryAgain() {
        val e = bluetoothPreflight(permitted = true, enabled = false, sdk = 35)!!
        assertThat(isUnexpected(e)).isFalse()
        val p = presentError(e, retry)
        assertThat(p.error!!.message).isEqualTo("Bluetooth is off on this phone. Turn it on and try again.")
        assertThat(p.error!!.code).isEqualTo("bluetooth_off")
        assertThat(p.error!!.title).isEqualTo("Bluetooth is off on this phone.")
        assertThat(p.error!!.body).isEqualTo("Turn it on and try again.")
        assertThat(p.status).isEqualTo("Bluetooth is off on this phone.")
        assertThat(p.error!!.buttons).containsExactly("Try again")
        assertThat(com.walkieprogrammer.ui.sheets.errorSheetButtons(p.error!!)).containsExactly("Try again", "Close").inOrder()
        assertThat(presentError(e, null).error!!.buttons).containsExactly("OK")
    }

    @Test
    fun aMissingBluetoothPermissionBeforeAJobNamesItForThisAndroidVersion() {
        val p = presentError(bluetoothPreflight(permitted = false, enabled = true, sdk = 31)!!, retry)
        assertThat(p.error!!.message).isEqualTo(
            "The app needs the Nearby devices permission to reach the radio. Allow it in Settings > Apps > Walkie Programmer > Permissions.")
        assertThat(p.error!!.code).isEqualTo("bluetooth_refused")
        assertThat(p.error!!.title).isEqualTo("The app needs the Nearby devices permission to reach the radio.")
        assertThat(p.error!!.body).isEqualTo("Allow it in Settings > Apps > Walkie Programmer > Permissions.")
        assertThat(p.error!!.buttons).containsExactly("Try again")
        val old = presentError(bluetoothPreflight(permitted = false, enabled = true, sdk = 30)!!, retry)
        assertThat(old.error!!.message).isEqualTo(
            "The app needs the Location permission to reach the radio. Allow it in Settings > Apps > Walkie Programmer > Permissions.")
        // both wrong: the permission comes first, as in the Radios nearby sheet
        assertThat(bluetoothPreflight(permitted = false, enabled = false, sdk = 35)!!.code).isEqualTo("bluetooth_refused")
    }

    @Test
    fun cableErrorOffersTryAgainThenClose() {
        val text = "The cable stopped working during the search: The phone would not open the cable. Unplug it, plug it back in and press Read again."
        val p = presentError(WalkieError("UserError", text, code = WalkieError.CABLE_ERROR), retry)
        assertThat(p.error!!.buttons).containsExactly("Try again")
        assertThat(com.walkieprogrammer.ui.sheets.errorSheetButtons(p.error!!)).containsExactly("Try again", "Close").inOrder()
        assertThat(p.error!!.message).isEqualTo(text)
        assertThat(p.error!!.title).isEqualTo("The cable stopped working during the search: The phone would not open the cable.")
        assertThat(presentError(WalkieError("UserError", text, code = WalkieError.CABLE_ERROR), null).error!!.buttons).containsExactly("OK")
    }

    @Test
    fun wrongRadioAndEverythingElseOfferOk() {
        assertThat(presentError(WalkieError("UserError", "x", code = WalkieError.WRONG_RADIO), retry).error!!.buttons).containsExactly("OK")
        assertThat(presentError(WalkieError("UserError", "x", code = WalkieError.BACKUP_MISSING), retry).error!!.buttons).containsExactly("OK")
    }

    @Test
    fun noLabelHasAnEllipsis() {
        val all = WalkieError.CODES.plus(listOf("usb_refused", "bluetooth_off", "bluetooth_refused")).flatMap { presentError(WalkieError("UserError", "x", code = it), retry).error?.buttons ?: emptyList() }
        assertThat(all.none { it.contains("…") || it.contains("...") }).isTrue()
    }

    @Test
    fun stoppedAnsweringAndNotRespondingOfferTryAgainAndChooseTheModel() {
        for (code in listOf(WalkieError.STOPPED_ANSWERING, WalkieError.NOT_RESPONDING)) {
            val p = presentError(WalkieError("UserError", "x.", code = code), retry)
            assertThat(p.error!!.buttons).containsExactly("Try again", "Choose the model").inOrder()
        }
    }

    @Test
    fun withoutARetryThereIsNoTryAgain() {
        assertThat(presentError(WalkieError("UserError", "x.", code = WalkieError.NOT_ANSWERING), null).error!!.buttons)
            .containsExactly("Choose the model")
        assertThat(presentError(usbRefused(), null).error!!.buttons).containsExactly("OK")
    }

    @Test
    fun uncodedNonUserErrorsAreShownGenerically() {
        val e = WalkieError.fromText("KeyError: 'channels' in walkie_programmer/core/workspace.py line 88")
        assertThat(isUnexpected(e)).isTrue()
        val p = presentError(e, retry)
        assertThat(p.error!!.code).isEqualTo(INTERNAL)
        assertThat(p.error!!.message).isEqualTo(INTERNAL_TEXT)
        assertThat(p.error!!.message).doesNotContain("KeyError")
        assertThat(p.status).doesNotContain("channels")
    }

    @Test
    fun aUserErrorWithoutACodeKeepsItsSentence() {
        val e = WalkieError.fromText("walkie_programmer.core.errors.UserError: Give the radio a name.")
        assertThat(isUnexpected(e)).isFalse()
        assertThat(presentError(e, retry).error!!.message).isEqualTo("Give the radio a name.")
    }

    @Test
    fun theLabSeesARadioErrorsOwnText() {
        val e = WalkieError.fromText("walkie_programmer.core.errors.RadioError: no answer to the UV-5R handshake at 9600 baud")
        val generic = presentError(e, retry)
        assertThat(generic.error!!.message).isEqualTo(INTERNAL_TEXT)
        val lab = presentError(e, retry, showRaw = true)
        assertThat(lab.error!!.code).isEqualTo(RAW)
        assertThat(lab.error!!.message).isEqualTo("no answer to the UV-5R handshake at 9600 baud")
        assertThat(lab.error!!.buttons).containsExactly("OK")
        // a UserError is shown the same way either way, and cancelled still only sets the status line
        val user = WalkieError("UserError", "The radio isn't answering.", code = WalkieError.NOT_ANSWERING)
        assertThat(presentError(user, retry, showRaw = true).error!!.code).isEqualTo(WalkieError.NOT_ANSWERING)
        assertThat(presentError(WalkieError("LinkError", "cancelled"), retry, showRaw = true).error).isNull()
    }
}
