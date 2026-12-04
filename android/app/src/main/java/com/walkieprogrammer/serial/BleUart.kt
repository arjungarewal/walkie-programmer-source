package com.walkieprogrammer.serial

import java.util.UUID

/**
 * The pure parts of [BleSerialDevice], kept free of `android.*` so they run as JVM unit tests: which GATT
 * characteristic pair carries a radio's serial bytes, and how a write is split into GATT-sized pieces.
 *
 * Proven on a Baofeng UV-5R Mini in Wireless CPS mode: one characteristic ([CHARACTERISTIC] on [SERVICE]) carries
 * both directions (notify for radio-to-phone, write-without-response for phone-to-radio), the same bytes as the cable.
 */
object BleUart {
    val SERVICE: UUID = UUID.fromString("0000ffe0-0000-1000-8000-00805f9b34fb")
    val CHARACTERISTIC: UUID = UUID.fromString("0000ffe1-0000-1000-8000-00805f9b34fb")
    /** The Client Characteristic Configuration descriptor: writing it switches notifications on. */
    val CCCD: UUID = UUID.fromString("00002902-0000-1000-8000-00805f9b34fb")

    /** The Generic Access (0x1800) and Generic Attribute (0x1801) services: never a serial channel. */
    private val GENERIC_SERVICES = setOf(
        UUID.fromString("00001800-0000-1000-8000-00805f9b34fb"),
        UUID.fromString("00001801-0000-1000-8000-00805f9b34fb"),
    )

    /** Largest write payload used (the PC test's ceiling; a 517 MTU would allow 514). */
    const val MAX_CHUNK = 244
    /** Payload of the default 23-byte ATT MTU: the floor, whatever MTU is reported. */
    const val MIN_CHUNK = 20

    /** One discovered characteristic with the properties that matter here. */
    data class Char(
        val service: UUID,
        val uuid: UUID,
        val notify: Boolean,
        val write: Boolean,
        val writeNoResponse: Boolean,
    ) {
        val writable: Boolean get() = write || writeNoResponse
    }

    /** [rx] notifies (radio-to-phone), [tx] is written (phone-to-radio); often the same characteristic. */
    data class Pair(val rx: Char, val tx: Char)

    /**
     * The serial pair in a device's characteristic table: [CHARACTERISTIC] when it notifies and writes; else the first
     * characteristic outside the generic services that notifies, paired with the first that writes (the notifying one
     * itself when it also writes, and the first that both notifies and writes over any split pair); null when there is none.
     */
    fun choose(chars: List<Char>): Pair? {
        chars.firstOrNull { it.uuid == CHARACTERISTIC && it.notify && it.writable }?.let { return Pair(it, it) }
        val vendor = chars.filter { it.service !in GENERIC_SERVICES }
        vendor.firstOrNull { it.notify && it.writable }?.let { return Pair(it, it) }
        val rx = vendor.firstOrNull { it.notify } ?: return null
        val tx = vendor.firstOrNull { it.writable } ?: return null
        return Pair(rx, tx)
    }

    /** [data] in pieces of `mtu - 3` bytes, at most [MAX_CHUNK] and at least [MIN_CHUNK]; empty input gives none. */
    fun chunks(data: ByteArray, mtu: Int): List<ByteArray> {
        val size = (mtu - 3).coerceIn(MIN_CHUNK, MAX_CHUNK)
        return (data.indices step size).map { data.copyOfRange(it, minOf(it + size, data.size)) }
    }
}
