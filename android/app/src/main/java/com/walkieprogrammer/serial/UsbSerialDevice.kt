package com.walkieprogrammer.serial

import android.hardware.usb.UsbDeviceConnection
import android.hardware.usb.UsbManager
import android.util.Log
import com.hoho.android.usbserial.driver.SerialTimeoutException
import com.hoho.android.usbserial.driver.UsbSerialDriver
import com.hoho.android.usbserial.driver.UsbSerialPort
import java.io.IOException

/**
 * [SerialDevice] over usb-serial-for-android. One instance per physical port; `open()` may be called
 * again after `close()` (Detect opens the same cable once per driver it tries).
 *
 * CH34x quirks handled here: no hardware purge (drain reads instead), no 1.5 stop bits (mapped to 2),
 * `read()` returns 0 on timeout and may return a partial message (the Python link accumulates).
 */
class UsbSerialDevice(
    private val manager: UsbManager,
    private val driver: UsbSerialDriver,
    private val portIndex: Int = 0,
) : SerialDevice {

    private val port: UsbSerialPort = driver.ports[portIndex]
    private val tolerant = TolerantPort(port, ::stillAttached)
    private var connection: UsbDeviceConnection? = null

    override val name: String = describe(driver, portIndex)

    val device get() = driver.device

    override fun open(baud: Int) {
        if (connection == null) {
            // Only a get_status failure during open is retried (on a fresh connection); other open failures, such as
            // the CH340's "Could not claim data interface" or "Failed send cmd", are rethrown at once.
            connection = tolerant.retrying("open", OPEN_RETRY_MS) { openPort() }
        }
        applyParameters(baud, 8, UsbSerialPort.STOPBITS_1, UsbSerialPort.PARITY_NONE, OPEN_RETRY_MS)
    }

    private fun openPort(): UsbDeviceConnection {
        val c = openConnection() ?: throw IOException(OPEN_REFUSED_TEXT)
        try {
            port.open(c)
        } catch (e: IOException) {
            try { port.close() } catch (_: IOException) { }
            c.close()
            throw e
        }
        return c
    }

    /**
     * Android can return null for a device closed a few milliseconds earlier: try again a few times before giving up.
     * (No JVM test: UsbManager and UsbDeviceConnection are final framework classes with no seam in the unit tests.)
     */
    private fun openConnection(): UsbDeviceConnection? {
        repeat(OPEN_RETRIES) {
            manager.openDevice(driver.device)?.let { return it }
            Thread.sleep(OPEN_RETRY_MS)
        }
        return manager.openDevice(driver.device)
    }

    override fun setParameters(baud: Int, dataBits: Int, stopBits: Int, parity: Int) =
        applyParameters(baud, dataBits, stopBits, parity, TolerantPort.RETRY_MS)

    private fun applyParameters(baud: Int, dataBits: Int, stopBits: Int, parity: Int, retryMs: Long) {
        val stop = if (stopBits == UsbSerialPort.STOPBITS_1_5) {
            try { tolerant.setParameters(baud, dataBits, stopBits, parity, retryMs); return } catch (_: UnsupportedOperationException) { UsbSerialPort.STOPBITS_2 }
        } else stopBits
        tolerant.setParameters(baud, dataBits, stop, parity, retryMs)
    }

    override fun write(data: ByteArray, timeoutMs: Int) {
        if (data.isEmpty()) return
        tolerant.write(data, timeoutMs)
    }

    override fun read(maxLen: Int, timeoutMs: Int): ByteArray {
        // Android < 9 caps a bulk read at 16 KiB; radios never send more than a few hundred bytes per reply.
        val buf = ByteArray(maxLen.coerceIn(1, 16384))
        val n = tolerant.read(buf, timeoutMs.coerceAtLeast(1))
        return if (n <= 0) ByteArray(0) else buf.copyOf(n)
    }

    /** True while Android still lists the cable (the library's status check can fail on a cable that is fine). */
    private fun stillAttached(): Boolean =
        manager.deviceList.values.any { it.deviceId == driver.device.deviceId }

    override fun purge(rx: Boolean, tx: Boolean) {
        try {
            tolerant.purgeHwBuffers(tx, rx)
        } catch (_: UnsupportedOperationException) {
            if (rx) drain()
        }
    }

    /** CH34x has no hardware purge: swallow whatever is already buffered with very short reads. */
    private fun drain() {
        val buf = ByteArray(512)
        repeat(16) {
            val n = try { port.read(buf, 5) } catch (_: IOException) { return }
            if (n <= 0) return
        }
    }

    override fun setRts(on: Boolean) {
        try { tolerant.setRts(on) } catch (_: UnsupportedOperationException) { }
    }

    override fun setDtr(on: Boolean) {
        try { tolerant.setDtr(on) } catch (_: UnsupportedOperationException) { }
    }

    override fun close() {
        try { port.close() } catch (_: IOException) { }
        connection?.close()
        connection = null
    }

    companion object {
        private const val OPEN_RETRIES = 3
        private const val OPEN_RETRY_MS = 150L
        /** The cause named in the cable_error sentence (plain words: no device name or USB ids). */
        const val OPEN_REFUSED_TEXT = "The phone would not open the cable"

        fun describe(driver: UsbSerialDriver, portIndex: Int): String {
            val d = driver.device
            val chip = driver.javaClass.simpleName.removeSuffix("SerialDriver")
            val ids = "%04x:%04x".format(d.vendorId, d.productId)
            val suffix = if (driver.ports.size > 1) " port ${portIndex + 1}" else ""
            return "$chip ($ids)$suffix"
        }
    }
}

/**
 * Port calls that survive a CH340 quirk. usb-serial-for-android checks the connection with a "get_status" control
 * request whenever a bulk read returns nothing, a write fails or a control request (baud rate, purge, DTR, RTS) fails;
 * some CH340 clones fail that request now and then, so the library throws for a cable that is fine. While the cable is
 * still attached: such a read counts as a timeout (0 bytes); an open, a write (only while none of its bytes went out,
 * see [write]) or a parameter change is tried again up to [MAX_RETRIES] times over about half a second (the glitch
 * sometimes lasts longer than one short pause); purge, DTR and RTS are tried the same way and then skipped (a probe does
 * not need them). When every try fails, the first exception is rethrown. Every other failure is rethrown at once.
 */
internal class TolerantPort(
    private val port: UsbSerialPort,
    private val stillAttached: () -> Boolean,
    private val warn: (String) -> Unit = { Log.w(TAG, it) },
) {
    private val warned = mutableSetOf<String>()

    /** Bytes read into [buf], 0 on a timeout or a tolerated status-request failure. */
    fun read(buf: ByteArray, timeoutMs: Int): Int = try {
        port.read(buf, timeoutMs)
    } catch (e: IOException) {
        if (!tolerated(e)) throw e
        warnOnce("read", "${e.message}; treated as a timeout")
        0
    }

    /**
     * The library sends [data] in chunks of the endpoint's packet size (32 bytes on a CH340), so a failure can come after
     * the radio already took the first chunks. Resending the whole buffer then would hand the radio "first chunks + whole
     * block again", so the write is retried (once, while the cable is attached) ONLY when nothing was sent: a
     * [SerialTimeoutException] with bytesTransferred == 0, an IOException whose message says "at offset 0", or a
     * get_status failure whose message names no offset. A failure at offset > 0, or any other message without an offset,
     * is rethrown unchanged (the Python side reports write_interrupted and keeps the backup).
     */
    fun write(data: ByteArray, timeoutMs: Int) =
        retrying("write", RETRY_MS, ::nothingWritten) { port.write(data, timeoutMs) }

    private fun nothingWritten(e: IOException): Boolean {
        if (e is SerialTimeoutException) return e.bytesTransferred == 0
        val offset = WRITE_OFFSET.find(e.message.orEmpty())?.groupValues?.get(1)?.toIntOrNull()
        return if (offset != null) offset == 0 else isStatusFailure(e)
    }

    fun setParameters(baud: Int, dataBits: Int, stopBits: Int, parity: Int, retryMs: Long = RETRY_MS) =
        retrying("setParameters", retryMs) { port.setParameters(baud, dataBits, stopBits, parity) }

    fun purgeHwBuffers(tx: Boolean, rx: Boolean) = bestEffort("purge") { port.purgeHwBuffers(tx, rx) }

    fun setDtr(on: Boolean) = bestEffort("DTR") { port.dtr = on }

    fun setRts(on: Boolean) = bestEffort("RTS") { port.rts = on }

    /**
     * Runs [block]; on a tolerated failure ([retryable] and the cable still attached) waits and runs it again, up to
     * [MAX_RETRIES] times, the pause doubling from [delayMs] and capped at [MAX_PAUSE_MS] (30 ms gives 30, 60, 120 and
     * 240 ms: about half a second in all). A failure that is not [retryable], on any try, ends the call at once (for a
     * write, that is how a part-sent block is never resent). When every try fails, the first exception is rethrown.
     */
    fun <T> retrying(
        what: String,
        delayMs: Long,
        retryable: (IOException) -> Boolean = ::isStatusFailure,
        block: () -> T,
    ): T {
        var first: IOException? = null
        var failures = 0
        var pause = delayMs
        while (true) {
            try {
                return block()
            } catch (e: IOException) {
                if (!retryable(e) || !stillAttached()) throw first ?: e
                if (first == null) warnOnce(what, "${e.message}; trying again")
                first = first ?: e
                if (++failures > MAX_RETRIES) throw first
                Thread.sleep(pause)
                pause = (pause * 2).coerceAtMost(MAX_PAUSE_MS)
            }
        }
    }

    /** Like [retrying], but when every try fails the failure is only logged: the call is not essential. */
    private fun bestEffort(what: String, block: () -> Unit) {
        try {
            retrying(what, RETRY_MS, block = block)
        } catch (e: IOException) {
            if (!tolerated(e)) throw e
            warn("$what: ${e.message}; kept failing, carrying on without it")
        }
    }

    private fun tolerated(e: IOException) = isStatusFailure(e) && stillAttached()

    private fun isStatusFailure(e: IOException) = e.message.orEmpty().contains("get_status", ignoreCase = true)

    /** One warning per kind of call: the search does hundreds of reads, a flaky cable must not flood the log. */
    private fun warnOnce(what: String, text: String) {
        if (warned.add(what)) warn("$what: $text")
    }

    companion object {
        private const val TAG = "UsbSerialDevice"
        const val RETRY_MS = 30L
        const val MAX_RETRIES = 4
        const val MAX_PAUSE_MS = 500L
        private val WRITE_OFFSET = Regex("""at offset (\d+)""")
    }
}
