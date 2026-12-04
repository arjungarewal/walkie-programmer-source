package com.walkieprogrammer.serial

import com.google.common.truth.Truth.assertThat
import com.hoho.android.usbserial.driver.SerialTimeoutException
import com.hoho.android.usbserial.driver.UsbSerialPort
import org.junit.Assert.assertThrows
import org.junit.Test
import java.io.IOException
import java.lang.reflect.Proxy

/**
 * The CH340 status-request quirk (hardware session 8): [TolerantPort] turns the library's "get_status" failure into a
 * quiet read and retries a failed write once, but only while the cable is still attached.
 */
class UsbSerialDeviceTest {

    /** A [UsbSerialPort] whose read, write and control calls answer from queues; each queued item is a result or an exception. */
    private class FakePort {
        val reads = ArrayDeque<Any>()
        val writes = ArrayDeque<Any>()
        val written = mutableListOf<ByteArray>()
        /** Failures queued per control call (setParameters, setDTR, setRTS, purgeHwBuffers); empty means success. */
        val controlFailures = mutableMapOf<String, ArrayDeque<IOException>>()
        val controlCalls = mutableListOf<String>()

        val port: UsbSerialPort = Proxy.newProxyInstance(
            UsbSerialPort::class.java.classLoader, arrayOf(UsbSerialPort::class.java),
        ) { _, method, args ->
            when (method.name) {
                "read" -> when (val next = reads.removeFirst()) {
                    is IOException -> throw next
                    else -> {
                        val bytes = next as ByteArray
                        bytes.copyInto(args[0] as ByteArray)
                        bytes.size
                    }
                }
                "write" -> {
                    written += (args[0] as ByteArray).copyOf()
                    val next = writes.removeFirstOrNull()
                    if (next is IOException) throw next
                    null
                }
                "setParameters", "setDTR", "setRTS", "purgeHwBuffers" -> {
                    controlCalls += method.name
                    controlFailures[method.name]?.removeFirstOrNull()?.let { throw it }
                    null
                }
                else -> throw UnsupportedOperationException(method.name)
            }
        } as UsbSerialPort
    }

    private val warnings = mutableListOf<String>()
    private val fake = FakePort()

    private fun tolerant(attached: Boolean) = TolerantPort(fake.port, { attached }, { warnings += it })

    @Test
    fun statusFailureOnReadIsATimeoutWhileAttached() {
        fake.reads += IOException("USB get_status request failed")
        fake.reads += IOException("USB GET_STATUS request failed")
        fake.reads += byteArrayOf(6)
        val t = tolerant(attached = true)
        val buf = ByteArray(8)
        assertThat(t.read(buf, 100)).isEqualTo(0)
        assertThat(t.read(buf, 100)).isEqualTo(0)
        assertThat(t.read(buf, 100)).isEqualTo(1)
        assertThat(buf[0]).isEqualTo(6.toByte())
        assertThat(warnings).hasSize(1)
    }

    @Test
    fun statusFailureOnReadIsRethrownWhenDetached() {
        fake.reads += IOException("USB get_status request failed")
        val e = assertThrows(IOException::class.java) { tolerant(attached = false).read(ByteArray(8), 100) }
        assertThat(e).hasMessageThat().contains("get_status")
    }

    @Test
    fun otherReadFailuresAreRethrown() {
        fake.reads += IOException("Connection closed")
        assertThrows(IOException::class.java) { tolerant(attached = true).read(ByteArray(8), 100) }
    }

    @Test
    fun writeFailingOnceIsRetried() {
        fake.writes += IOException("Error writing 8 bytes at offset 0 of total 8 after 0msec, rc=-1")
        val data = "PROGRAM!".toByteArray()
        tolerant(attached = true).write(data, 100)
        assertThat(fake.written).hasSize(2)
        assertThat(fake.written[1]).isEqualTo(data)
    }

    @Test
    fun writeStatusFailureIsRetried() {
        fake.writes += IOException("USB get_status request failed")
        tolerant(attached = true).write(byteArrayOf(1), 100)
        assertThat(fake.written).hasSize(2)
    }

    @Test
    fun writeFailingThreeTimesThenSucceeding() {
        // the glitch can outlast one short pause: up to MAX_RETRIES tries, the pause doubling (30, 60, 120, 240 ms)
        repeat(3) { fake.writes += IOException("USB get_status request failed") }
        val data = "PROGRAM!".toByteArray()
        tolerant(attached = true).write(data, 100)
        assertThat(fake.written).hasSize(4)
        assertThat(fake.written.last()).isEqualTo(data)
        assertThat(warnings).hasSize(1)   // one warning per kind of call, however many tries
    }

    @Test
    fun writeFailingEveryTimeRethrowsTheFirstError() {
        val first = IOException("Error writing 8 bytes at offset 0 of total 8 after 0msec, rc=-1")
        fake.writes += first
        repeat(TolerantPort.MAX_RETRIES) {
            fake.writes += IOException("Error writing 8 bytes at offset 0 of total 8 after 30msec, rc=-1")
        }
        val e = assertThrows(IOException::class.java) { tolerant(attached = true).write(ByteArray(8), 100) }
        assertThat(e).isSameInstanceAs(first)
        assertThat(fake.written).hasSize(1 + TolerantPort.MAX_RETRIES)
    }

    @Test
    fun aRetryThatSendsPartOfTheBlockEndsTheWriteAtOnce() {
        val first = IOException("USB get_status request failed")
        fake.writes += first
        fake.writes += IOException("Error writing 32 bytes at offset 32 of total 68 after 0msec, rc=-1")
        val e = assertThrows(IOException::class.java) { tolerant(attached = true).write(ByteArray(68), 100) }
        assertThat(e).isSameInstanceAs(first)
        assertThat(fake.written).hasSize(2)   // never a third write once bytes went out
    }

    @Test
    fun writeFailureIsNotRetriedWhenDetached() {
        fake.writes += IOException("Error writing 8 bytes at offset 0 of total 8 after 0msec, rc=-1")
        assertThrows(IOException::class.java) { tolerant(attached = false).write(ByteArray(8), 100) }
        assertThat(fake.written).hasSize(1)
    }

    // The library writes in 32-byte chunks: once a chunk has gone out, resending the whole block would hand the radio
    // "first chunks + block again", so only a write that sent nothing is retried.

    @Test
    fun writeFailingPartWayIsRethrownNotResent() {
        val partial = IOException("Error writing 32 bytes at offset 32 of total 68 after 0msec, rc=-1")
        fake.writes += partial
        val e = assertThrows(IOException::class.java) { tolerant(attached = true).write(ByteArray(68), 100) }
        assertThat(e).isSameInstanceAs(partial)
        assertThat(fake.written).hasSize(1)
    }

    @Test
    fun writeTimeoutPartWayIsRethrownNotResent() {
        val partial = SerialTimeoutException("Error writing 32 bytes at offset 32 of total 68 after 100msec, rc=-1", 32)
        fake.writes += partial
        val e = assertThrows(IOException::class.java) { tolerant(attached = true).write(ByteArray(68), 100) }
        assertThat(e).isSameInstanceAs(partial)
        assertThat(fake.written).hasSize(1)
    }

    @Test
    fun writeTimeoutBeforeAnyByteIsRetried() {
        fake.writes += SerialTimeoutException("Error writing 32 bytes at offset 0 of total 68 after 100msec, rc=-1", 0)
        val data = ByteArray(68) { it.toByte() }
        tolerant(attached = true).write(data, 100)
        assertThat(fake.written).hasSize(2)
        assertThat(fake.written[1]).isEqualTo(data)
    }

    @Test
    fun writeFailureWithoutOffsetIsRethrownUnlessStatus() {
        fake.writes += IOException("Connection closed")
        assertThrows(IOException::class.java) { tolerant(attached = true).write(ByteArray(8), 100) }
        assertThat(fake.written).hasSize(1)
    }

    private fun failControl(call: String, times: Int) {
        fake.controlFailures[call] = ArrayDeque(List(times) { IOException("USB get_status request failed") })
    }

    @Test
    fun setParametersStatusFailureIsRetriedOnce() {
        failControl("setParameters", 1)
        tolerant(attached = true).setParameters(115200, 8, UsbSerialPort.STOPBITS_1, UsbSerialPort.PARITY_NONE)
        assertThat(fake.controlCalls).containsExactly("setParameters", "setParameters")
    }

    @Test
    fun setParametersFailingEveryTimeRethrows() {
        failControl("setParameters", 1 + TolerantPort.MAX_RETRIES)
        assertThrows(IOException::class.java) {
            tolerant(attached = true).setParameters(115200, 8, UsbSerialPort.STOPBITS_1, UsbSerialPort.PARITY_NONE)
        }
        assertThat(fake.controlCalls).hasSize(1 + TolerantPort.MAX_RETRIES)
    }

    @Test
    fun setParametersFailingTwiceThenSucceeding() {
        failControl("setParameters", 2)
        tolerant(attached = true).setParameters(115200, 8, UsbSerialPort.STOPBITS_1, UsbSerialPort.PARITY_NONE)
        assertThat(fake.controlCalls).hasSize(3)
    }

    @Test
    fun setParametersStatusFailureIsRethrownWhenDetached() {
        failControl("setParameters", 1)
        assertThrows(IOException::class.java) {
            tolerant(attached = false).setParameters(115200, 8, UsbSerialPort.STOPBITS_1, UsbSerialPort.PARITY_NONE)
        }
        assertThat(fake.controlCalls).hasSize(1)
    }

    @Test
    fun dtrFailingEveryTimeIsLoggedNotThrown() {
        failControl("setDTR", 1 + TolerantPort.MAX_RETRIES)
        tolerant(attached = true).setDtr(true)
        assertThat(fake.controlCalls).hasSize(1 + TolerantPort.MAX_RETRIES)
        assertThat(warnings.last()).contains("carrying on")
    }

    @Test
    fun dtrFailingWhenDetachedIsRethrown() {
        failControl("setDTR", 1)
        assertThrows(IOException::class.java) { tolerant(attached = false).setDtr(true) }
    }

    @Test
    fun purgeFailingEveryTimeIsLoggedNotThrown() {
        failControl("purgeHwBuffers", 1 + TolerantPort.MAX_RETRIES)
        tolerant(attached = true).purgeHwBuffers(true, true)
        assertThat(fake.controlCalls).hasSize(1 + TolerantPort.MAX_RETRIES)
    }
}
