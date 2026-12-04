package com.walkieprogrammer.serial

import android.annotation.SuppressLint
import android.bluetooth.BluetoothDevice
import android.bluetooth.BluetoothGatt
import android.bluetooth.BluetoothGattCallback
import android.bluetooth.BluetoothGattCharacteristic
import android.bluetooth.BluetoothGattDescriptor
import android.bluetooth.BluetoothManager
import android.bluetooth.BluetoothProfile
import android.bluetooth.BluetoothStatusCodes
import android.content.Context
import android.os.Build
import android.os.SystemClock
import java.io.IOException
import java.util.UUID
import java.util.concurrent.CompletableFuture
import java.util.concurrent.ExecutionException
import java.util.concurrent.LinkedBlockingQueue
import java.util.concurrent.TimeUnit
import java.util.concurrent.TimeoutException

/**
 * [SerialDevice] over a Bluetooth LE GATT serial pair (on the UV-5R Mini: characteristic `ffe1` of service `ffe0`,
 * notify for radio-to-phone, write-without-response for phone-to-radio). The pure choices live in [BleUart].
 *
 * Threading: every method is a blocking call from Python's thread; GATT callbacks arrive on binder threads. They meet
 * through plain Java concurrency: one GATT operation at a time, each a [CompletableFuture] in [pending] that the
 * callback completes and the caller awaits with a timeout; notifications go into [queue]. A disconnect, at any time,
 * marks the device not connected, closes the GATT and fails every waiter at once (pending operation, connect wait,
 * read), so nothing waits out a timeout on a dead link; the next [open] reconnects from scratch.
 *
 * Each connection attempt has its own [Link] (the callback object); callbacks from an older link are ignored.
 *
 * [scanned] is the device object of the scan that found the radio. It carries the address type (a radio's address is
 * a random-type LE one), so the connection is made with it; without it the device is looked up by [deviceAddress],
 * which Android 13+ takes for a public address and can only connect while the stack still remembers the scan.
 */
@SuppressLint("MissingPermission")
class BleSerialDevice(
    private val context: Context,
    private val deviceAddress: String,
    override val name: String,
    private val scanned: BluetoothDevice? = null,
) : SerialDevice {

    /** One GATT operation the callbacks may complete: [kind] keeps a stray callback from completing the wrong one. */
    private class Op(val kind: Kind, val future: CompletableFuture<Int> = CompletableFuture())

    private enum class Kind { MTU, DISCOVER, DESCRIPTOR, WRITE }

    /** A wait that ran out of time (as opposed to a failure the callback reported). */
    private class OpTimeout(message: String) : IOException(message)

    @Volatile private var link: Link? = null
    @Volatile private var gatt: BluetoothGatt? = null
    @Volatile private var connected = false
    @Volatile private var pending: Op? = null
    @Volatile private var rx: BluetoothGattCharacteristic? = null
    @Volatile private var tx: BluetoothGattCharacteristic? = null
    @Volatile private var mtu = DEFAULT_MTU
    /** Bumped by [close]: an [open] in progress on another thread stops retrying. */
    @Volatile private var closes = 0

    /** Notifications, oldest first; [LOST] wakes a waiting [read] on a disconnect. */
    private val queue = LinkedBlockingQueue<ByteArray>()
    /** Bytes taken from [queue] but not yet returned (a notification larger than `maxLen`). Python's thread only. */
    private var carry = ByteArray(0)

    override fun isBluetooth(): Boolean = true

    override fun address(): String = deviceAddress

    override fun open(baud: Int) {
        if (connected && link?.dropped == false && gatt != null) return
        permissionGuard({ teardown() }) { connect() }
    }

    override fun setParameters(baud: Int, dataBits: Int, stopBits: Int, parity: Int) = Unit

    override fun write(data: ByteArray, timeoutMs: Int) {
        if (data.isEmpty()) return
        permissionGuard {
            val l = liveLink() ?: throw IOException(LOST_TEXT)
            val g = gatt ?: throw IOException(LOST_TEXT)
            val c = tx ?: throw IOException(LOST_TEXT)
            val type = if (c.properties and BluetoothGattCharacteristic.PROPERTY_WRITE_NO_RESPONSE != 0) {
                BluetoothGattCharacteristic.WRITE_TYPE_NO_RESPONSE
            } else {
                BluetoothGattCharacteristic.WRITE_TYPE_DEFAULT
            }
            val waitMs = timeoutMs.toLong().coerceAtLeast(MIN_WRITE_WAIT_MS)
            for (chunk in BleUart.chunks(data, mtu)) {
                // onCharacteristicWrite comes for write-without-response too: it is the flow control.
                val status = try {
                    run(l, Kind.WRITE, waitMs, WRITE_TIMEOUT_TEXT) { writeChunk(g, c, chunk, type) }
                } catch (e: OpTimeout) {
                    // A timed-out chunk may still complete late and release a newer wait: the link counts as dead
                    // (as on a disconnect), so nothing more is sent on it and the next open reconnects.
                    teardown()
                    throw e
                }
                if (status != BluetoothGatt.GATT_SUCCESS) throw IOException(WRITE_FAILED_TEXT)
            }
        }
    }

    @Suppress("DEPRECATION")
    private fun writeChunk(g: BluetoothGatt, c: BluetoothGattCharacteristic, chunk: ByteArray, type: Int): Boolean =
        if (Build.VERSION.SDK_INT >= 33) {
            g.writeCharacteristic(c, chunk, type) == BluetoothStatusCodes.SUCCESS
        } else {
            c.writeType = type
            c.value = chunk
            g.writeCharacteristic(c)
        }

    override fun read(maxLen: Int, timeoutMs: Int): ByteArray {
        val limit = maxLen.coerceAtLeast(1)
        if (carry.isEmpty()) {
            takeQueued()
            if (carry.isEmpty()) {
                if (!isLive()) throw IOException(LOST_TEXT)
                // Wait for the first bytes only, in short slices so a disconnect is seen even if its wake-up was purged.
                val deadline = SystemClock.elapsedRealtime() + timeoutMs.coerceAtLeast(0)
                while (carry.isEmpty()) {
                    val left = deadline - SystemClock.elapsedRealtime()
                    if (left <= 0) return ByteArray(0)
                    val got = try {
                        queue.poll(minOf(left, READ_SLICE_MS), TimeUnit.MILLISECONDS)
                    } catch (_: InterruptedException) {
                        Thread.currentThread().interrupt()
                        throw IOException(LOST_TEXT)
                    }
                    if (got != null && got !== LOST) carry = got
                    if (carry.isEmpty() && !isLive()) {
                        takeQueued()
                        if (carry.isEmpty()) throw IOException(LOST_TEXT)
                    }
                }
            }
        }
        // Whatever else has already arrived, without waiting, up to maxLen.
        if (carry.size < limit) takeQueued(limit)
        val n = minOf(limit, carry.size)
        val out = carry.copyOf(n)
        carry = carry.copyOfRange(n, carry.size)
        return out
    }

    /** Moves queued notifications (skipping [LOST]) into [carry] until it holds at least [upTo] bytes or the queue is empty. */
    private fun takeQueued(upTo: Int = Int.MAX_VALUE) {
        while (carry.size < upTo) {
            val next = queue.poll() ?: return
            if (next !== LOST && next.isNotEmpty()) carry += next
        }
    }

    override fun purge(rx: Boolean, tx: Boolean) {
        if (rx) {
            queue.clear()
            carry = ByteArray(0)
        }
    }

    override fun setRts(on: Boolean) = Unit

    override fun setDtr(on: Boolean) = Unit

    override fun close() {
        closes++
        try {
            teardown()
        } catch (_: SecurityException) {
            // Permission revoked: the GATT object is dropped all the same.
        }
    }

    // --- Connecting ---

    private fun connect() {
        val adapter = (context.getSystemService(Context.BLUETOOTH_SERVICE) as? BluetoothManager)?.adapter
            ?: throw IOException(NO_BLUETOOTH_TEXT)
        if (!adapter.isEnabled) throw IOException(BLUETOOTH_OFF_TEXT)
        val device = scanned ?: try {
            adapter.getRemoteDevice(deviceAddress)
        } catch (_: IllegalArgumentException) {
            throw IOException(NOT_FOUND_TEXT)
        }
        val deadline = SystemClock.elapsedRealtime() + OPEN_BUDGET_MS
        val closesAtStart = closes
        var last = IOException(FAILED_TEXT)
        for (attempt in 1..OPEN_ATTEMPTS) {
            if (attempt > 1) {
                if (closes != closesAtStart) break // closed meanwhile: give up instead of reconnecting
                if (SystemClock.elapsedRealtime() + RETRY_PAUSE_MS >= deadline) break
                pause(RETRY_PAUSE_MS)
            }
            try {
                attempt(device, deadline)
                return
            } catch (e: IOException) {
                last = e
                teardown()
            }
            if (SystemClock.elapsedRealtime() >= deadline) break
        }
        throw last
    }

    /** One connection attempt: connect, MTU, services, the serial pair, notifications on. Throws on any failure. */
    private fun attempt(device: BluetoothDevice, deadline: Long) {
        teardown()
        val l = Link()
        link = l
        val g = device.connectGatt(context, false, l, BluetoothDevice.TRANSPORT_LE)
            ?: throw IOException(FAILED_TEXT)
        gatt = g
        if (l.dropped) throw IOException(FAILED_TEXT) // dropped before gatt was set: the callback could not close it

        await(l.up, budget(deadline, CONNECT_WAIT_MS), NOT_FOUND_TEXT)

        mtu = DEFAULT_MTU
        // A refused or slow MTU change is not an error: 23 still works, only slower. Android 14+ negotiates 517 by
        // itself and may report it unsolicited (recorded in l.mtu): then the request is still made but waited briefly.
        val mtuWait = if (l.mtuSeen) MTU_SEEN_WAIT_MS else MTU_WAIT_MS
        try {
            run(l, Kind.MTU, budget(deadline, mtuWait), FAILED_TEXT) { g.requestMtu(REQUESTED_MTU) }
        } catch (e: IOException) {
            if (l.dropped) throw e
        }
        mtu = if (l.mtuSeen) l.mtu else DEFAULT_MTU

        val found = run(l, Kind.DISCOVER, budget(deadline, DISCOVER_WAIT_MS), FAILED_TEXT) { g.discoverServices() }
        if (found != BluetoothGatt.GATT_SUCCESS) throw IOException(FAILED_TEXT)

        val table = g.services.flatMap { s -> s.characteristics.map { c -> describe(s.uuid, c) to c } }
        val pair = BleUart.choose(table.map { it.first }) ?: throw IOException(NO_SERIAL_TEXT)
        val rxChar = table.first { it.first == pair.rx }.second
        val txChar = table.first { it.first == pair.tx }.second
        rx = rxChar
        tx = txChar

        if (!g.setCharacteristicNotification(rxChar, true)) throw IOException(FAILED_TEXT)
        val cccd = rxChar.getDescriptor(BleUart.CCCD)
        if (cccd != null) {
            val enable = BluetoothGattDescriptor.ENABLE_NOTIFICATION_VALUE
            val status = run(l, Kind.DESCRIPTOR, budget(deadline, DESCRIPTOR_WAIT_MS), FAILED_TEXT) {
                writeDescriptor(g, cccd, enable)
            }
            if (status != BluetoothGatt.GATT_SUCCESS) throw IOException(FAILED_TEXT)
        }
        g.requestConnectionPriority(BluetoothGatt.CONNECTION_PRIORITY_HIGH)

        queue.clear()
        carry = ByteArray(0)
        connected = true
        // A disconnect between the last step and here: its callback saw connected == false, so undo it here.
        if (l.dropped) {
            connected = false
            throw IOException(LOST_TEXT)
        }
    }

    @Suppress("DEPRECATION")
    private fun writeDescriptor(g: BluetoothGatt, d: BluetoothGattDescriptor, value: ByteArray): Boolean =
        if (Build.VERSION.SDK_INT >= 33) {
            g.writeDescriptor(d, value) == BluetoothStatusCodes.SUCCESS
        } else {
            d.value = value
            g.writeDescriptor(d)
        }

    private fun describe(service: UUID, c: BluetoothGattCharacteristic): BleUart.Char {
        val p = c.properties
        return BleUart.Char(
            service = service,
            uuid = c.uuid,
            notify = p and BluetoothGattCharacteristic.PROPERTY_NOTIFY != 0,
            write = p and BluetoothGattCharacteristic.PROPERTY_WRITE != 0,
            writeNoResponse = p and BluetoothGattCharacteristic.PROPERTY_WRITE_NO_RESPONSE != 0,
        )
    }

    // --- One GATT operation at a time ---

    /**
     * Starts one GATT operation with [start] and waits up to [waitMs] for its callback's status. A refused start,
     * a timeout or a disconnect throws ([LOST_TEXT] once the link is gone, else [failText]).
     */
    private fun run(l: Link, kind: Kind, waitMs: Long, failText: String, start: () -> Boolean): Int {
        val op = Op(kind)
        pending = op
        try {
            // Volatile write of pending, then read of dropped (the callback does the reverse): one of the two sees the other.
            if (l.dropped) throw IOException(LOST_TEXT)
            if (!start()) throw IOException(if (l.dropped) LOST_TEXT else failText)
            return await(op.future, waitMs, failText)
        } finally {
            if (pending === op) pending = null
        }
    }

    private fun <T> await(f: CompletableFuture<T>, waitMs: Long, timeoutText: String): T = try {
        f.get(waitMs.coerceAtLeast(1), TimeUnit.MILLISECONDS)
    } catch (_: TimeoutException) {
        throw OpTimeout(timeoutText)
    } catch (e: ExecutionException) {
        throw (e.cause as? IOException) ?: IOException(timeoutText)
    } catch (_: InterruptedException) {
        Thread.currentThread().interrupt()
        throw IOException(timeoutText)
    }

    private fun complete(l: Link, kind: Kind, status: Int) {
        if (l !== link) return
        val op = pending ?: return
        if (op.kind == kind) op.future.complete(status)
    }

    private fun liveLink(): Link? = link?.takeIf { connected && !it.dropped }

    private fun isLive(): Boolean = liveLink() != null

    /** Wait time for one step: [stepMs], cut short by the open's overall deadline (at least 1 ms). */
    private fun budget(deadline: Long, stepMs: Long): Long =
        minOf(stepMs, deadline - SystemClock.elapsedRealtime()).coerceAtLeast(1)

    private fun pause(ms: Long) {
        try {
            Thread.sleep(ms)
        } catch (_: InterruptedException) {
            Thread.currentThread().interrupt()
            throw IOException(FAILED_TEXT)
        }
    }

    /** Drops the current link: fails its waiters, disconnects and closes the GATT, clears the buffers. Idempotent. */
    private fun teardown() {
        val l = link
        link = null
        connected = false
        l?.drop()
        val g = gatt
        gatt = null
        rx = null
        tx = null
        queue.clear()
        carry = ByteArray(0)
        if (g != null) {
            try { g.disconnect() } finally { g.close() }
        }
    }

    private fun <T> permissionGuard(cleanup: () -> Unit = {}, block: () -> T): T = try {
        block()
    } catch (e: SecurityException) {
        try { cleanup() } catch (_: SecurityException) { }
        throw IOException(PERMISSION_TEXT, e)
    }

    // --- Callbacks (binder threads) ---

    private inner class Link : BluetoothGattCallback() {
        /** Completed when the link is up; failed when it drops first. */
        val up = CompletableFuture<Unit>()
        @Volatile var dropped = false
        /** The link's MTU from any successful onMtuChanged, asked for or not; [mtuSeen] once one arrived. */
        @Volatile var mtu = DEFAULT_MTU
        @Volatile var mtuSeen = false

        /** Fails every waiter on this link. Safe to call more than once and from any thread. */
        fun drop() {
            dropped = true
            up.completeExceptionally(IOException(NOT_FOUND_TEXT))
            pending?.future?.completeExceptionally(IOException(LOST_TEXT))
            queue.offer(LOST)
        }

        override fun onConnectionStateChange(g: BluetoothGatt, status: Int, newState: Int) {
            if (this !== link) return
            if (newState == BluetoothProfile.STATE_CONNECTED && status == BluetoothGatt.GATT_SUCCESS) {
                up.complete(Unit)
                return
            }
            if (newState == BluetoothProfile.STATE_CONNECTED) return // connected with an error status: wait it out
            // Disconnected (or a failed connect): mark not connected first, then release every waiter, then close.
            if (newState == BluetoothProfile.STATE_DISCONNECTED || status != BluetoothGatt.GATT_SUCCESS) {
                connected = false
                // An event with an error status (133 and friends) is a failed connection; only a connect wait that
                // sees no event at all reports the radio as not found. No effect once the link was up.
                up.completeExceptionally(IOException(FAILED_TEXT))
                drop()
                if (gatt === g) gatt = null
                try { g.close() } catch (_: SecurityException) { }
            }
        }

        override fun onMtuChanged(g: BluetoothGatt, mtu: Int, status: Int) {
            if (this !== link) return
            if (status == BluetoothGatt.GATT_SUCCESS) {
                this.mtu = mtu
                mtuSeen = true
                if (connected) this@BleSerialDevice.mtu = mtu // a renegotiation on a link already in use
            }
            complete(this, Kind.MTU, status)
        }

        override fun onServicesDiscovered(g: BluetoothGatt, status: Int) = complete(this, Kind.DISCOVER, status)

        override fun onDescriptorWrite(g: BluetoothGatt, d: BluetoothGattDescriptor, status: Int) =
            complete(this, Kind.DESCRIPTOR, status)

        override fun onCharacteristicWrite(g: BluetoothGatt, c: BluetoothGattCharacteristic, status: Int) =
            complete(this, Kind.WRITE, status)

        /** API 33+: Android calls only this one, with the value (the characteristic's own value is not updated). */
        override fun onCharacteristicChanged(g: BluetoothGatt, c: BluetoothGattCharacteristic, value: ByteArray) =
            received(c, value)

        /** API < 33. On 33+ Android calls the overload above instead; skipped there so nothing is delivered twice. */
        @Deprecated("Replaced by the overload with the value on API 33")
        @Suppress("DEPRECATION")
        override fun onCharacteristicChanged(g: BluetoothGatt, c: BluetoothGattCharacteristic) {
            if (Build.VERSION.SDK_INT >= 33) return
            received(c, c.value ?: return)
        }

        private fun received(c: BluetoothGattCharacteristic, value: ByteArray) {
            if (this !== link || dropped) return
            val r = rx ?: return
            if (c.uuid != r.uuid || c.service?.uuid != r.service?.uuid) return
            if (value.isNotEmpty()) queue.offer(value.copyOf())
        }
    }

    companion object {
        /** Wakes a waiting read on a disconnect; never returned. */
        private val LOST = ByteArray(0)

        const val REQUESTED_MTU = 517
        const val DEFAULT_MTU = 23
        const val OPEN_ATTEMPTS = 5
        const val OPEN_BUDGET_MS = 20_000L
        const val RETRY_PAUSE_MS = 1_000L
        const val CONNECT_WAIT_MS = 6_000L
        const val MTU_WAIT_MS = 3_000L
        /** The MTU wait when Android already reported one on its own (Android 14+). */
        const val MTU_SEEN_WAIT_MS = 1_000L
        const val DISCOVER_WAIT_MS = 6_000L
        const val DESCRIPTOR_WAIT_MS = 3_000L
        const val MIN_WRITE_WAIT_MS = 2_000L
        const val READ_SLICE_MS = 200L

        const val LOST_TEXT = "Bluetooth connection lost"
        const val PERMISSION_TEXT = "Bluetooth permission is missing"
        const val NOT_FOUND_TEXT = "Bluetooth radio not found"
        const val FAILED_TEXT = "Bluetooth connection failed"
        const val NO_SERIAL_TEXT = "This device has no serial channel"
        const val NO_BLUETOOTH_TEXT = "This phone has no Bluetooth"
        const val BLUETOOTH_OFF_TEXT = "Bluetooth is switched off"
        const val WRITE_FAILED_TEXT = "Bluetooth write failed"
        const val WRITE_TIMEOUT_TEXT = "Bluetooth write timed out"
    }
}
