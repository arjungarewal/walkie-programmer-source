package com.walkieprogrammer.serial

import com.google.common.truth.Truth.assertThat
import org.junit.Test
import java.util.UUID

/** The pure Bluetooth LE serial helpers: which characteristic pair carries the serial bytes, and write chunking. */
class BleUartTest {

    private fun u(short: String): UUID = UUID.fromString("0000$short-0000-1000-8000-00805f9b34fb")

    private fun c(
        service: String,
        uuid: String,
        notify: Boolean = false,
        write: Boolean = false,
        writeNoResponse: Boolean = false,
    ) = BleUart.Char(u(service), u(uuid), notify, write, writeNoResponse)

    /** The UV-5R Mini's GATT table as read on the PC hardware test (read and indicate-only map to false here). */
    private val generic = listOf(
        c("1800", "2a00", write = true),
        c("1801", "2a05"),
    )
    private val vendor = listOf(
        c("ae30", "ae01", writeNoResponse = true),
        c("ae30", "ae02", notify = true),
        c("ae30", "ae03", writeNoResponse = true),
        c("ae30", "ae04", notify = true),
        c("ae30", "ae05"),
        c("ae30", "ae10", write = true),
        c("ae3a", "ae3b", writeNoResponse = true),
        c("ae3a", "ae3c", notify = true),
    )
    private val serial = listOf(
        c("ffe0", "ff31", write = true),
        c("ffe0", "ffe1", notify = true, write = true, writeNoResponse = true),
    )

    @Test
    fun `the minis table picks ffe1 for both directions`() {
        val table = listOf(generic[0]) + vendor + listOf(generic[1]) + serial
        val pair = BleUart.choose(table)!!
        assertThat(pair.rx.uuid).isEqualTo(u("ffe1"))
        assertThat(pair.tx.uuid).isEqualTo(u("ffe1"))
        assertThat(pair.rx.uuid).isEqualTo(BleUart.CHARACTERISTIC)
        assertThat(pair.rx.service).isEqualTo(BleUart.SERVICE)
    }

    @Test
    fun `without ffe1 the first vendor notify and write pair is used`() {
        val table = listOf(generic[0]) + vendor + listOf(generic[1])
        val pair = BleUart.choose(table)!!
        assertThat(pair.rx.uuid).isEqualTo(u("ae02"))
        assertThat(pair.tx.uuid).isEqualTo(u("ae01"))
    }

    @Test
    fun `only generic services gives null`() {
        assertThat(BleUart.choose(generic)).isNull()
        assertThat(BleUart.choose(emptyList())).isNull()
    }

    @Test
    fun `a characteristic that notifies and writes is preferred for both directions`() {
        val table = listOf(
            c("aaaa", "a001", writeNoResponse = true),
            c("aaaa", "a002", notify = true, write = true),
        )
        val pair = BleUart.choose(table)!!
        assertThat(pair.rx.uuid).isEqualTo(u("a002"))
        assertThat(pair.tx.uuid).isEqualTo(u("a002"))
    }

    @Test
    fun `chunks split at mtu minus three capped at 244`() {
        val big = ByteArray(300) { it.toByte() }
        assertThat(BleUart.chunks(big, 517).map { it.size }).containsExactly(244, 56).inOrder()
        val small = ByteArray(50) { it.toByte() }
        assertThat(BleUart.chunks(small, 23).map { it.size }).containsExactly(20, 20, 10).inOrder()
        assertThat(BleUart.chunks(small, 10).map { it.size }).containsExactly(20, 20, 10).inOrder()
        assertThat(BleUart.chunks(ByteArray(0), 517)).isEmpty()
        assertThat(BleUart.chunks(big, 517).reduce { a, b -> a + b }).isEqualTo(big)
        assertThat(BleUart.chunks(small, 23).reduce { a, b -> a + b }).isEqualTo(small)
    }
}
