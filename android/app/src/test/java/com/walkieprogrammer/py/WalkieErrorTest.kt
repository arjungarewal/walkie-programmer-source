package com.walkieprogrammer.py

import com.google.common.truth.Truth.assertThat
import org.junit.Test
import java.io.File

/** WalkieError.fromText is the pure part of from(PyException): no Chaquopy needed. */
class WalkieErrorTest {

    @Test
    fun userErrorCodeIsSplitOff() {
        val e = WalkieError.fromText("walkie_programmer.core.errors.UserError: [not_answering] The radio isn't answering. The cable is fine (CH340), but nothing on it replied.")
        assertThat(e.kind).isEqualTo("UserError")
        assertThat(e.code).isEqualTo("not_answering")
        assertThat(e.text).startsWith("The radio isn't answering.")
        assertThat(e.text).doesNotContain("[")
        assertThat(e.hint).isNull()
    }

    @Test
    fun nonUserErrorsHaveNoCode() {
        assertThat(WalkieError.fromText("ValueError: x").code).isEmpty()
    }

    @Test
    fun bracketsThatAreNotACodeStayInTheText() {
        val e = WalkieError.fromText("ValueError: [Not A Code] x")
        assertThat(e.code).isEmpty()
        assertThat(e.text).isEqualTo("[Not A Code] x")
    }

    @Test
    fun cancelledByCodeOrByOldLinkError() {
        assertThat(WalkieError.fromText("walkie_programmer.core.errors.UserError: [cancelled] Stopped.").isCancelled).isTrue()
        assertThat(WalkieError.fromText("walkie_programmer.core.link.LinkError: cancelled by user").isCancelled).isTrue()
        assertThat(WalkieError.fromText("ValueError: cancelled").isCancelled).isFalse()
    }

    @Test
    fun oldRadioErrorsKeepTheirHint() {
        assertThat(WalkieError.fromText("walkie_programmer.core.driver.RadioError: no reply").hint).isNotNull()
    }

    @Test
    fun codeConstantsMatchThePythonList() {
        assertThat(WalkieError.NOT_ANSWERING).isEqualTo("not_answering")
        assertThat(WalkieError.CODES).contains("no_chirp_format")
        assertThat(WalkieError.CODES).contains("edits_would_be_replaced")
        assertThat(WalkieError.UPLOAD_REFUSED).isEqualTo("upload_refused")
        assertThat(WalkieError.CODES).contains("upload_refused")
        assertThat(WalkieError.CABLE_ERROR).isEqualTo("cable_error")
        assertThat(WalkieError.CODES).contains("cable_error")
        assertThat(WalkieError.PLAN_UNKNOWN).isEqualTo("plan_unknown")
        assertThat(WalkieError.PLAN_INVALID).isEqualTo("plan_invalid")
        assertThat(WalkieError.PLAN_NOT_NEWER).isEqualTo("plan_not_newer")
        assertThat(WalkieError.PLAN_BUILTIN).isEqualTo("plan_builtin")
        assertThat(WalkieError.PLAN_EMPTY).isEqualTo("plan_empty")
        assertThat(WalkieError.PLAN_NOTHING_LANDS).isEqualTo("plan_nothing_lands")
        assertThat(WalkieError.CODES).containsAtLeast("plan_unknown", "plan_invalid", "plan_not_newer", "plan_builtin", "plan_empty", "plan_nothing_lands")
        assertThat(WalkieError.CODES).containsNoDuplicates()
        assertThat(WalkieError.CODES).hasSize(29)
    }

    @Test
    fun codesAreExactlyTheRadioApiDocstringList() {
        // Gradle runs JVM tests from android/app; the docstring's "(code, code, ...)" list is the Python side's word
        val source = listOf("../../walkie_programmer/radio_api.py", "../../../walkie_programmer/radio_api.py", "walkie_programmer/radio_api.py")
            .map { File(it).absoluteFile.normalize() }.first { it.isFile }.readText()
        val list = Regex("""front end to branch on \(([^)]*)\)""").find(source)!!.groupValues[1]
        val codes = list.split(',').map { it.trim() }.filter { it.isNotEmpty() }
        assertThat(WalkieError.CODES).containsExactlyElementsIn(codes)
    }
}
