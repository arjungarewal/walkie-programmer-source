package com.walkieprogrammer.serial

import com.google.common.truth.Truth.assertThat
import com.walkieprogrammer.Fixtures
import org.junit.Assert.assertThrows
import org.junit.Test
import java.io.IOException

/**
 * Known-answer tests: the recorded BF-888SD read session replayed through the fake yields the
 * factory image, exactly as `tests/test_lab.py` asserts for the Python replayer.
 */
class FakeSerialDeviceTest {

    private val factory = Fixtures.bytes("bf888sd_factory.bin")

    @Test
    fun ourTraceGroupsInto111Exchanges() {
        val frames = TraceParser.parse(Fixtures.text("bf888sd_read_session.log"))
        val ex = TraceParser.exchanges(frames)
        assertThat(ex).hasSize(111)
        assertThat(ex.first().tx).isEqualTo("02 70 72 4f 47 52 41 4d".hexBytes())
        assertThat(ex.first().rx.single()).isEqualTo("00 01 02 18".hexBytes())
        assertThat(ex.last().tx).isEqualTo(byteArrayOf('E'.code.toByte()))
        assertThat(ex.last().rx).isEmpty()
    }

    @Test
    fun chirpTraceMergesContinuationLines() {
        val frames = TraceParser.parse(Fixtures.text("chirp_trace_sample.txt"))
        assertThat(frames.first().data).isEqualTo("PROGRAMBFNORMALU".toByteArray())
        assertThat(frames[1].data).isEqualTo(byteArrayOf(0x06))
        val big = frames.filter { it.dir == 'R' && it.data.size == 68 }
        assertThat(big).isNotEmpty()
        assertThat(big.first().data.copyOfRange(0, 4)).isEqualTo("52 00 00 40".hexBytes())
    }

    @Test
    fun splitWritesMergeButDeliberatePausesStaySeparate() {
        val frames = listOf(
            TraceParser.Frame(0.000, 'W', "52".hexBytes()), TraceParser.Frame(0.004, 'W', "00 10".hexBytes()),
            TraceParser.Frame(0.009, 'W', "08".hexBytes()),
            TraceParser.Frame(0.040, 'R', "08 10".hexBytes()), TraceParser.Frame(0.045, 'R', "00 52 11 11 11 11 11 11 11 11".hexBytes()),
            TraceParser.Frame(0.100, 'W', "02".hexBytes()), TraceParser.Frame(0.210, 'W', "PROGRAM".toByteArray()),
            TraceParser.Frame(0.230, 'R', "06".hexBytes()),
        )
        val ex = TraceParser.exchanges(frames)
        assertThat(ex.map { it.tx!!.hex() }).containsExactly("52 00 10 08", "02", "50 52 4f 47 52 41 4d").inOrder()
        assertThat(ex[0].rx.reduce { a, b -> a + b }).isEqualTo("08 10 00 52 11 11 11 11 11 11 11 11".hexBytes())
        assertThat(ex[1].rx).isEmpty()
    }

    @Test
    fun replayingTheReadSessionAssemblesTheFactoryImage() {
        val session = TraceParser.exchanges(TraceParser.parse(Fixtures.text("bf888sd_read_session.log")))
        val device = FakeSerialDevice.fromTrace(Fixtures.text("bf888sd_read_session.log"))
        device.open(9600)
        val image = ByteArray(0x3E0) { 0xFF.toByte() }
        var blocks = 0
        for (ex in session) {
            device.write(ex.tx!!, 2000)
            val want = ex.rx.sumOf { it.size }
            val reply = readExactly(device, want)
            assertThat(reply).isEqualTo(ex.rx.fold(ByteArray(0)) { a, b -> a + b })
            val tx = ex.tx
            // Block replies carry a 4-byte header + 8 data bytes. The clone-probe `R 01 30 08` is answered with
            // `W 01 30 08` + 8xFF and is not memory, so skip replies that start with 'W'.
            if (tx.size == 4 && tx[0] == 'R'.code.toByte() && reply.size == 12 && reply[0] != 'W'.code.toByte()) {
                val addr = ((tx[1].toInt() and 0xff) shl 8) or (tx[2].toInt() and 0xff)
                reply.copyInto(image, addr, 4, 12)
                blocks++
            }
        }
        assertThat(blocks).isEqualTo(50)
        assertThat(image).isEqualTo(factory)
        assertThat(device.finished).isTrue()
    }

    @Test
    fun repliesComeOutInRecordedChunksAndHonourMaxLen() {
        val device = FakeSerialDevice(listOf(FakeSerialDevice.Exchange(null, listOf("00 01".hexBytes(), "02 18".hexBytes()))))
        device.write(byteArrayOf(1), 100)
        assertThat(device.read(1, 10)).isEqualTo("00".hexBytes())
        assertThat(device.read(10, 10)).isEqualTo("01".hexBytes())
        assertThat(device.read(10, 10)).isEqualTo("02 18".hexBytes())
        assertThat(device.read(10, 10)).isEmpty()
    }

    @Test
    fun unexpectedFrameIsAnError() {
        val device = FakeSerialDevice(listOf(FakeSerialDevice.Exchange("02".hexBytes(), listOf("06".hexBytes()))))
        assertThrows(IOException::class.java) { device.write("03".hexBytes(), 100) }
    }

    @Test
    fun lenientDeviceAnswersDetectThenReadLikeARealRadio() {
        val text = Fixtures.text("bf888sd_read_session.log")
        val device = FakeSerialDevice.fromTrace(text, strict = false)
        val probe = "02 70 72 4f 47 52 41 4d".hexBytes()
        // Detect: probe, then exit
        device.write(probe, 100)
        assertThat(readExactly(device, 4)).isEqualTo("00 01 02 18".hexBytes())
        device.write("45".hexBytes(), 100)
        assertThat(device.read(4, 10)).isEmpty()
        // Read: the whole session again from the probe
        val session = TraceParser.exchanges(TraceParser.parse(text))
        for (ex in session) {
            device.write(ex.tx!!, 100)
            assertThat(readExactly(device, ex.rx.sumOf { it.size })).isEqualTo(ex.rx.fold(ByteArray(0)) { a, b -> a + b })
        }
        // An unknown frame is silence, not an error
        device.write("ff ff".hexBytes(), 100)
        assertThat(device.read(8, 10)).isEmpty()
    }

    /** What the Python link does: accumulate until the expected length, with the fake never timing out. */
    private fun readExactly(device: SerialDevice, n: Int): ByteArray {
        var out = ByteArray(0)
        var guard = 0
        while (out.size < n && guard++ < 64) {
            val chunk = device.read(n - out.size, 250)
            if (chunk.isEmpty()) break
            out += chunk
        }
        return out
    }

    // ---- demo radio: identify -> backup read -> write -> verify read, all from one lenient device

    private fun txFrames(log: String) = TraceParser.exchanges(TraceParser.parse(log)).map { it.tx!! }

    private fun send(dev: FakeSerialDevice, tx: ByteArray): ByteArray {
        dev.write(tx, 100)
        var out = ByteArray(0)
        while (true) {
            val chunk = dev.read(4096, 10)
            if (chunk.isEmpty()) return out
            out += chunk
        }
    }

    private fun isW(tx: ByteArray) = tx.isNotEmpty() && tx[0] == 'W'.code.toByte() && tx.size > 4

    private fun replay(dev: FakeSerialDevice, log: String): List<ByteArray> = txFrames(log).map { send(dev, it) }

    @Test
    fun demoRadioAnswersAWriteOnAFreshDevicePerOperation() {
        val readLog = Fixtures.text("bf888sd_read_session.log")
        val writeLog = Fixtures.text("bf888sd_write_session.log")
        fun fresh() = FakeSerialDevice.demoRadio(readLog, writeLog)

        // the app builds a new device for every operation: backup read, write, verify read
        val backup = replay(fresh(), readLog)
        assertThat(backup.any { it.size > 8 }).isTrue()

        val writeEx = TraceParser.exchanges(TraceParser.parse(writeLog))
        val dev = fresh()
        writeEx.forEachIndexed { i, ex ->
            val reply = send(dev, ex.tx!!)
            val expected = ex.rx.fold(ByteArray(0)) { acc, c -> acc + c }
            assertThat(reply.toList()).isEqualTo(expected.toList())
            if (isW(ex.tx)) assertThat(reply).isEqualTo(byteArrayOf(0x06))
            if (i == 0) assertThat(reply).isEqualTo("00 01 02 18".hexBytes())
        }
        assertThat(writeEx.count { isW(it.tx!!) }).isGreaterThan(0)
        assertThat(writeEx.any { it.tx!!.contentEquals(byteArrayOf('E'.code.toByte())) && it.rx.isNotEmpty() }).isTrue()

        val verify = replay(fresh(), readLog)
        assertThat(verify.map { it.toList() }).isEqualTo(backup.map { it.toList() })
    }

    @Test
    fun demoRadioSingleDeviceReadWriteReadWraps() {
        val readLog = Fixtures.text("bf888sd_read_session.log")
        val writeLog = Fixtures.text("bf888sd_write_session.log")
        val dev = FakeSerialDevice.demoRadio(readLog, writeLog)
        val first = replay(dev, readLog)
        val writeEx = TraceParser.exchanges(TraceParser.parse(writeLog))
        writeEx.filter { isW(it.tx!!) }.forEach { assertThat(send(dev, it.tx!!)).isEqualTo(byteArrayOf(0x06)) }
        val second = replay(dev, readLog)
        assertThat(second.map { it.toList() }).isEqualTo(first.map { it.toList() })
    }

    @Test
    fun uv5rFamilyAnswersTheMagicAndTheIdentOnly() {
        val dev = FakeSerialDevice.uv5rFamily()
        assertThat(send(dev, "50 bb ff 20 12 07 25".hexBytes())).isEqualTo(byteArrayOf(0x06))
        val ident = send(dev, byteArrayOf(0x02))
        assertThat(ident).hasLength(8)
        assertThat(ident.first()).isEqualTo(0xAA.toByte())
        assertThat(ident.last()).isEqualTo(0xDD.toByte())
        assertThat(send(dev, byteArrayOf(0x06))).isEqualTo(byteArrayOf(0x06))
        // the native handshakes, other magics and CHIRP's byte-by-byte clone ident get silence
        assertThat(send(dev, "02 70 72 4f 47 52 41 4d".hexBytes())).isEmpty()
        assertThat(send(dev, "50 bb ff 01 25 98 4d".hexBytes())).isEmpty()
        assertThat(send(dev, byteArrayOf(0x50))).isEmpty()
    }
}

private fun String.hexBytes(): ByteArray = TraceParser.hexToBytes(this)
