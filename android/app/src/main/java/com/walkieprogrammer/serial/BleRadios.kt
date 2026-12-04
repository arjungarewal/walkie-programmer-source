package com.walkieprogrammer.serial

import android.Manifest
import android.annotation.SuppressLint
import android.bluetooth.BluetoothAdapter
import android.bluetooth.BluetoothDevice
import android.bluetooth.BluetoothManager
import android.bluetooth.le.BluetoothLeScanner
import android.bluetooth.le.ScanCallback
import android.bluetooth.le.ScanResult
import android.bluetooth.le.ScanSettings
import android.content.Context
import android.content.pm.PackageManager
import android.os.Build
import android.os.Handler
import android.os.Looper
import android.util.Log
import androidx.core.content.ContextCompat
import kotlinx.coroutines.flow.MutableStateFlow
import kotlinx.coroutines.flow.StateFlow
import kotlinx.coroutines.flow.asStateFlow
import kotlinx.coroutines.flow.update
import java.util.UUID

/**
 * One device seen by the Bluetooth LE scan. [looksLikeRadio]: it advertises the serial service or the Mini's name.
 * [firstSeen]: its place in the order of first sightings within one scan ([BleRadios.merge] sets it).
 * [device]: the scan's own device object, which knows the address type (a radio's address is a random-type LE one);
 * the connection is made with it. Null only where no scan made the row (tests).
 */
data class BleRadio(
    val address: String,
    val name: String,
    val rssi: Int,
    val looksLikeRadio: Boolean,
    val firstSeen: Int = 0,
    val device: BluetoothDevice? = null,
)

/**
 * The Bluetooth LE scan behind the "Radios nearby" sheet. [start] runs a low-latency scan without a filter (the sheet
 * shows radios first and, behind "Show all devices", everything else) and stops itself after [SCAN_MS]; [stop] is
 * safe to call at any time. Every Bluetooth call is guarded: a missing permission or an adapter switched off means
 * no scan, never a crash.
 */
class BleRadios(context: Context) {
    private val appContext = context.applicationContext
    private val manager = appContext.getSystemService(Context.BLUETOOTH_SERVICE) as? BluetoothManager
    private val adapter: BluetoothAdapter? get() = manager?.adapter
    private val handler = Handler(Looper.getMainLooper())
    private val selfStop = Runnable { stop() }
    /** The scanner of the scan in progress (null: none runs). Main thread. */
    private var scanner: BluetoothLeScanner? = null

    private val _radios = MutableStateFlow<List<BleRadio>>(emptyList())
    /** What the current (or last) scan found, strongest first; cleared by [start]. */
    val radios: StateFlow<List<BleRadio>> = _radios.asStateFlow()
    private val _scanning = MutableStateFlow(false)
    /** True while a scan runs. */
    val scanning: StateFlow<Boolean> = _scanning.asStateFlow()

    /** The phone has Bluetooth LE. */
    val available: Boolean =
        appContext.packageManager.hasSystemFeature(PackageManager.FEATURE_BLUETOOTH_LE) && manager?.adapter != null

    /** The adapter is switched on. */
    val enabled: Boolean
        get() = try { adapter?.isEnabled == true } catch (e: SecurityException) { false }

    /** The runtime permissions a scan and a connection need on this Android version. */
    fun permissions(): Array<String> =
        if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.S) arrayOf(Manifest.permission.BLUETOOTH_SCAN, Manifest.permission.BLUETOOTH_CONNECT)
        else arrayOf(Manifest.permission.ACCESS_FINE_LOCATION)

    fun hasPermissions(): Boolean = held(permissions())

    /** The runtime permissions a job on a Bluetooth port needs: connecting on Android 12+, before that what the scan asks for. */
    fun jobPermissions(): Array<String> =
        if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.S) arrayOf(Manifest.permission.BLUETOOTH_CONNECT) else permissions()

    fun hasJobPermissions(): Boolean = held(jobPermissions())

    private fun held(permissions: Array<String>): Boolean =
        permissions.all { ContextCompat.checkSelfPermission(appContext, it) == PackageManager.PERMISSION_GRANTED }

    private val callback = object : ScanCallback() {
        override fun onScanResult(callbackType: Int, result: ScanResult) = seen(result)
        override fun onBatchScanResults(results: MutableList<ScanResult>) = results.forEach(::seen)
        override fun onScanFailed(errorCode: Int) {
            Log.w(TAG, "scan failed: $errorCode")
            handler.post { stop() }
        }
    }

    @SuppressLint("MissingPermission")   // checked by hasPermissions(); a SecurityException is caught all the same
    private fun seen(result: ScanResult) {
        try {
            val record = result.scanRecord
            val name = record?.deviceName ?: try { result.device.name } catch (e: SecurityException) { null }
            val uuids = record?.serviceUuids?.map { it.uuid }.orEmpty()
            val radio = BleRadio(result.device.address, name.orEmpty().trim(), result.rssi, looksLikeRadio(name, uuids), device = result.device)
            _radios.update { merge(it, radio) }
        } catch (e: Exception) {
            Log.w(TAG, "unreadable scan result", e)
        }
    }

    /**
     * Start a fresh scan (the list is cleared). False when it could not start: no Bluetooth LE, the adapter is off,
     * or the permission is missing. Main thread.
     */
    @SuppressLint("MissingPermission")
    fun start(): Boolean {
        stop()
        _radios.value = emptyList()
        if (!available || !hasPermissions()) return false
        return try {
            val s = adapter?.takeIf { it.isEnabled }?.bluetoothLeScanner ?: return false
            val settings = ScanSettings.Builder().setScanMode(ScanSettings.SCAN_MODE_LOW_LATENCY).build()
            s.startScan(null, settings, callback)
            scanner = s
            _scanning.value = true
            handler.postDelayed(selfStop, SCAN_MS)
            true
        } catch (e: Exception) {   // SecurityException (permission withdrawn), IllegalStateException (adapter turning off)
            Log.w(TAG, "scan did not start", e)
            false
        }
    }

    /** Stop the scan; does nothing when none runs. The list stays as it is. Main thread. */
    @SuppressLint("MissingPermission")
    fun stop() {
        handler.removeCallbacks(selfStop)
        val s = scanner
        scanner = null
        _scanning.value = false
        if (s == null) return
        try { s.stopScan(callback) } catch (e: Exception) { Log.w(TAG, "stopScan", e) }
    }

    companion object {
        private const val TAG = "BleRadios"
        /** A scan stops itself after this long. */
        const val SCAN_MS = 20_000L
        /** The name every UV-5R Mini advertises in Wireless CPS mode. */
        const val MINI_NAME = "walkie-talkie"

        /** The device advertises the serial service `ffe0`, or is called `walkie-talkie` (any case). */
        fun looksLikeRadio(name: String?, serviceUuids: List<UUID>): Boolean =
            BleUart.SERVICE in serviceUuids || name?.trim().equals(MINI_NAME, ignoreCase = true)

        /**
         * [list] with [seen] merged in: one row per address carrying the newest rssi (a name, the radio mark or the
         * device object seen earlier is kept when this one lacks it), strongest first by [signalBars], ties in the order the
         * devices were first seen. So a row moves only when its signal changes by a whole bar: every Mini has the same
         * name, and rows that swapped on every advertisement would let a tap land on another radio.
         */
        fun merge(list: List<BleRadio>, seen: BleRadio): List<BleRadio> {
            val old = list.firstOrNull { it.address == seen.address }
            val row = if (old == null) seen.copy(firstSeen = (list.maxOfOrNull { it.firstSeen } ?: -1) + 1)
                else seen.copy(name = seen.name.ifBlank { old.name }, looksLikeRadio = seen.looksLikeRadio || old.looksLikeRadio, firstSeen = old.firstSeen,
                    device = seen.device ?: old.device)
            return (list.filter { it.address != seen.address } + row)
                .sortedWith(compareByDescending<BleRadio> { signalBars(it.rssi) }.thenBy { it.firstSeen })
        }

        /** Signal bars, 1 to 4, from an rssi in dBm. */
        fun signalBars(rssi: Int): Int = when {
            rssi >= -60 -> 4
            rssi >= -70 -> 3
            rssi >= -80 -> 2
            else -> 1
        }
    }
}
