package com.walkieprogrammer.serial

import java.io.IOException

/**
 * A [SerialDevice] that replays a recorded conversation: the same idea as the Python `FakeLink` and
 * `tests/fakes.FakeDevice`, so the real drivers run against real frames on the JVM, on the phone and
 * in the debug build's "Demo radio (recorded BF-888SD)" port entry.
 *
 * Each [Exchange] is one frame the PC sent and the reply chunks the radio answered with. A `tx` of null
 * accepts any frame. Replies are handed out chunk by chunk so the Python link's accumulation loop is
 * exercised like it is with a real USB port.
 */
class FakeSerialDevice(
    script: List<Exchange>,
    override val name: String = "Demo radio (recorded session)",
    /**
     * Strict (tests): every frame must match the script in order. Lenient (the demo radio): behaves like a
     * real radio that answers the recorded conversation whenever it is asked. A frame that does not match the
     * next step jumps to the next matching step (searching forward, then from the start), the exit byte `E`
     * is ignored anywhere, and an unknown frame gets silence instead of an error. Detect followed by Read
     * then works on one device, as it does with hardware.
     */
    private val strict: Boolean = true,
) : SerialDevice {

    class Exchange(val tx: ByteArray?, val rx: List<ByteArray>)

    data class Params(val baud: Int, val dataBits: Int, val stopBits: Int, val parity: Int)

    private val script = script.toList()
    private val pending = ArrayDeque<ByteArray>()

    var position = 0
        private set
    var openedBaud: Int? = null
        private set
    val params = mutableListOf<Params>()
    var rts: Boolean? = null
        private set
    var dtr: Boolean? = null
        private set
    val purges = mutableListOf<Pair<Boolean, Boolean>>()
    var closed = false
        private set
    val reads = mutableListOf<Pair<Int, Int>>()

    val finished: Boolean get() = position == script.size

    override fun open(baud: Int) {
        openedBaud = baud
    }

    override fun setParameters(baud: Int, dataBits: Int, stopBits: Int, parity: Int) {
        params += Params(baud, dataBits, stopBits, parity)
    }

    override fun write(data: ByteArray, timeoutMs: Int) {
        if (strict) {
            if (position >= script.size) {
                throw IOException("FakeSerialDevice: unexpected frame after the script ended: ${data.hex()}")
            }
            val step = script[position++]
            val expected = step.tx
            if (expected != null && !expected.contentEquals(data)) {
                throw IOException("FakeSerialDevice step $position: expected ${expected.hex()} got ${data.hex()}")
            }
            pending.clear()
            pending.addAll(step.rx)
            return
        }
        // lenient: find the step this frame belongs to
        pending.clear()
        val matches = { i: Int -> script[i].tx?.contentEquals(data) ?: true }
        // searching forward from the current step, then wrapping to the start, so a conversation can repeat
        val next = (position until script.size).firstOrNull(matches) ?: (0 until script.size).firstOrNull(matches)
        if (next == null) {
            if (data.size == 1 && data[0] == 'E'.code.toByte()) return   // exit: a real radio answers nothing
            return                                                       // unknown frame: silence
        }
        position = next + 1
        pending.addAll(script[next].rx)
    }

    override fun read(maxLen: Int, timeoutMs: Int): ByteArray {
        reads += maxLen to timeoutMs
        val chunk = pending.removeFirstOrNull() ?: return ByteArray(0)
        if (chunk.size <= maxLen) return chunk
        pending.addFirst(chunk.copyOfRange(maxLen, chunk.size))
        return chunk.copyOfRange(0, maxLen)
    }

    override fun purge(rx: Boolean, tx: Boolean) {
        purges += rx to tx
        if (rx) pending.clear()
    }

    override fun setRts(on: Boolean) {
        rts = on
    }

    override fun setDtr(on: Boolean) {
        dtr = on
    }

    override fun close() {
        closed = true
    }

    companion object {
        /** Build a device from a trace in our frame-log format or CHIRP's serialtrace format. */
        fun fromTrace(text: String, name: String = "Demo radio (recorded session)", strict: Boolean = true): FakeSerialDevice =
            FakeSerialDevice(TraceParser.exchanges(TraceParser.parse(text)), name, strict)

        /**
         * A lenient demo radio for a write conversation. The app builds a NEW device for every operation, so the
         * script is the write-session exchanges followed by the read exchanges: a fresh read's probe and handshake
         * match the write log's leading frames and its block reads forward-search into the read copy, ending on its
         * silent `E`; a fresh write's mid-session `E` matches the write log's `E` (answered `46`). Within one device
         * the lenient matcher wraps to the start, so repeated operations keep working.
         */
        fun demoRadio(readLog: String, writeLog: String, name: String = "Demo radio (recorded BF-888SD)"): FakeSerialDevice {
            val read = TraceParser.exchanges(TraceParser.parse(readLog))
            val write = TraceParser.exchanges(TraceParser.parse(writeLog))
            return FakeSerialDevice(write + read, name, strict = false)
        }

        /**
         * Debug only: a radio of the Baofeng UV-5R family as the handshake search sees it. It ACKs the first UV-5R
         * magic of `lab/probe.py` (`_UV5R_MAGICS`, fw 291+) and answers the probe's ident follow-up (0x02 -> an
         * 8-byte ident, 0x06 -> ACK); everything else, including CHIRP's byte-by-byte clone handshake, gets silence.
         * So Read ends in "Which model?", and the read with the chosen model then fails (stopped/not answering).
         */
        /** Debug only: a cable with nothing on it that answers; the search tries everything, then "isn't answering". */
        fun silent(name: String = "Demo radio (never answers)"): FakeSerialDevice = FakeSerialDevice(emptyList(), name, strict = false)

        fun uv5rFamily(name: String = "Demo radio (UV-5R family)"): FakeSerialDevice {
            val ack = byteArrayOf(0x06)
            val magic = byteArrayOf(0x50, 0xBB.toByte(), 0xFF.toByte(), 0x20, 0x12, 0x07, 0x25)
            // a BFB291-style ident: AA ... DD
            val ident = byteArrayOf(0xAA.toByte(), 0x30, 0x76, 0x04, 0x00, 0x05, 0x20, 0xDD.toByte())
            val script = listOf(
                Exchange(magic, listOf(ack)),
                Exchange(byteArrayOf(0x02), listOf(ident)),
                Exchange(ack, listOf(ack)),
            )
            return FakeSerialDevice(script, name, strict = false)
        }
    }
}

internal fun ByteArray.hex(): String = joinToString(" ") { "%02x".format(it.toInt() and 0xff) }
