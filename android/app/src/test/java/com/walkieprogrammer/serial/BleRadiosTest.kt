package com.walkieprogrammer.serial

import com.google.common.truth.Truth.assertThat
import org.junit.Test
import java.util.UUID

/** The pure parts of the Bluetooth LE scan: which devices look like a radio, merging results, signal bars. */
class BleRadiosTest {

    private fun u(short: String): UUID = UUID.fromString("0000$short-0000-1000-8000-00805f9b34fb")

    @Test
    fun theMiniLooksLikeARadioByItsName() {
        assertThat(BleRadios.looksLikeRadio("walkie-talkie", emptyList())).isTrue()
        assertThat(BleRadios.looksLikeRadio("Walkie-Talkie", emptyList())).isTrue()
    }

    @Test
    fun theSerialServiceLooksLikeARadioWithoutAName() {
        assertThat(BleRadios.looksLikeRadio(null, listOf(u("ffe0")))).isTrue()
        assertThat(BleRadios.looksLikeRadio(null, listOf(u("180f"), u("ffe0")))).isTrue()
    }

    @Test
    fun otherDevicesDoNot() {
        assertThat(BleRadios.looksLikeRadio("JioTag 2", emptyList())).isFalse()
        assertThat(BleRadios.looksLikeRadio(null, emptyList())).isFalse()
        assertThat(BleRadios.looksLikeRadio("Band 7", listOf(u("180d")))).isFalse()
    }

    @Test
    fun mergeKeepsOneRowPerAddressWithTheNewestRssi() {
        var list = emptyList<BleRadio>()
        list = BleRadios.merge(list, BleRadio("AA:BB:CC:DD:13:D7", "walkie-talkie", -80, true))
        list = BleRadios.merge(list, BleRadio("11:22:33:44:55:66", "JioTag 2", -70, false))
        list = BleRadios.merge(list, BleRadio("AA:BB:CC:DD:13:D7", "walkie-talkie", -55, true))
        assertThat(list.map { it.address }).containsExactly("AA:BB:CC:DD:13:D7", "11:22:33:44:55:66").inOrder()
        assertThat(list.first().rssi).isEqualTo(-55)
    }

    @Test
    fun mergeSortsStrongestFirst() {
        var list = emptyList<BleRadio>()
        list = BleRadios.merge(list, BleRadio("01", "a", -90, true))
        list = BleRadios.merge(list, BleRadio("02", "b", -50, true))
        list = BleRadios.merge(list, BleRadio("03", "c", -70, false))
        assertThat(list.map { it.rssi }).containsExactly(-50, -70, -90).inOrder()
        // a weaker newest reading moves the row down
        list = BleRadios.merge(list, BleRadio("02", "b", -95, true))
        assertThat(list.map { it.address }).containsExactly("03", "01", "02").inOrder()
    }

    @Test
    fun mergeKeepsANameAndTheRadioMarkSeenEarlier() {
        // a scan response without the name (or the service list) does not forget what an earlier one said
        var list = BleRadios.merge(emptyList(), BleRadio("01", "walkie-talkie", -60, true))
        list = BleRadios.merge(list, BleRadio("01", "", -62, false))
        val row = list.single()
        assertThat(row.name).isEqualTo("walkie-talkie")
        assertThat(row.rssi).isEqualTo(-62)
        assertThat(row.looksLikeRadio).isTrue()
    }

    @Test
    fun aRowMadeWithoutAScanCarriesNoDeviceObject() {
        // the scan adds its own device object to each row; the pure helpers work without one
        var list = BleRadios.merge(emptyList(), BleRadio("01", "walkie-talkie", -60, true))
        assertThat(list.single().device).isNull()
        list = BleRadios.merge(list, BleRadio("01", "", -62, false))
        assertThat(list.single().device).isNull()
    }

    @Test
    fun rowsWithinOneSignalBarKeepTheOrderTheyWereFirstSeenIn() {
        // two Minis, same name: a stronger reading inside the same bar must not swap them under the user's finger
        var list = BleRadios.merge(emptyList(), BleRadio("AA:01", "walkie-talkie", -68, true))
        list = BleRadios.merge(list, BleRadio("AA:02", "walkie-talkie", -62, true))
        assertThat(list.map { it.address }).containsExactly("AA:01", "AA:02").inOrder()
        list = BleRadios.merge(list, BleRadio("AA:01", "walkie-talkie", -70, true))
        list = BleRadios.merge(list, BleRadio("AA:02", "walkie-talkie", -61, true))
        assertThat(list.map { it.address }).containsExactly("AA:01", "AA:02").inOrder()
        assertThat(list.map { it.rssi }).containsExactly(-70, -61).inOrder()
    }

    @Test
    fun aRowMovingUpABarMoves() {
        var list = BleRadios.merge(emptyList(), BleRadio("AA:01", "walkie-talkie", -68, true))
        list = BleRadios.merge(list, BleRadio("AA:02", "walkie-talkie", -65, true))
        list = BleRadios.merge(list, BleRadio("AA:02", "walkie-talkie", -55, true))
        assertThat(list.map { it.address }).containsExactly("AA:02", "AA:01").inOrder()
        // and back down into the same bar: first seen comes first again
        list = BleRadios.merge(list, BleRadio("AA:02", "walkie-talkie", -66, true))
        assertThat(list.map { it.address }).containsExactly("AA:01", "AA:02").inOrder()
    }

    @Test
    fun signalBars() {
        assertThat(BleRadios.signalBars(-40)).isEqualTo(4)
        assertThat(BleRadios.signalBars(-60)).isEqualTo(4)
        assertThat(BleRadios.signalBars(-61)).isEqualTo(3)
        assertThat(BleRadios.signalBars(-70)).isEqualTo(3)
        assertThat(BleRadios.signalBars(-80)).isEqualTo(2)
        assertThat(BleRadios.signalBars(-81)).isEqualTo(1)
        assertThat(BleRadios.signalBars(-100)).isEqualTo(1)
    }
}
