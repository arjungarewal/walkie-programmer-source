package com.walkieprogrammer.ui

import com.google.common.truth.Truth.assertThat
import org.junit.Test

/** The "Made by" section of Advanced: who is named, and where each line leads. */
class CreditsTest {
    @Test
    fun theTwoMakersAndTheirProfiles() {
        assertThat(Texts.CREDITS.map { it.name to it.url }).containsExactly(
            "MudddMafia" to "https://www.instagram.com/mudddmafia",
            "Arjun Garewal" to "https://www.instagram.com/arjungarewal",
        ).inOrder()
    }

    @Test
    fun everyLinkIsAnHttpsInstagramProfileOfItsHandle() {
        Texts.CREDITS.forEach { c ->
            assertThat(c.url).isEqualTo("https://www.instagram.com/" + c.handle)
            assertThat(c.handle).matches("[a-z0-9._]+")
        }
    }

    @Test
    fun theQuietLineOnEveryPageReadsMadeByBothNames() {
        val line = (listOf(Texts.MADE_BY_SHORT) + Texts.CREDITS.map { it.name }).joinToString(" ")
        assertThat(line).isEqualTo("Made by MudddMafia Arjun Garewal")
        assertThat(Texts.CREDIT_SEPARATOR).isEqualTo("\u00b7")
    }

    @Test
    fun theLineStartsWithTheNameSoItCanBeDrawnInTheAccentColour() {
        val c = Texts.CREDITS.first()
        assertThat(Texts.creditLine(c)).isEqualTo("MudddMafia: Instagram @mudddmafia")
        assertThat(Texts.creditLine(c)).startsWith(c.name)
    }
}
