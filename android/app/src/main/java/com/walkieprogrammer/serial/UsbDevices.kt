package com.walkieprogrammer.serial

import android.app.PendingIntent
import android.content.BroadcastReceiver
import android.content.Context
import android.content.Intent
import android.content.IntentFilter
import android.content.pm.PackageManager
import android.hardware.usb.UsbConstants
import android.hardware.usb.UsbDevice
import android.hardware.usb.UsbManager
import android.os.Build
import androidx.core.content.ContextCompat
import com.hoho.android.usbserial.driver.CdcAcmSerialDriver
import com.hoho.android.usbserial.driver.UsbSerialDriver
import com.hoho.android.usbserial.driver.UsbSerialProber
import kotlinx.coroutines.CompletableDeferred
import kotlinx.coroutines.flow.MutableStateFlow
import kotlinx.coroutines.flow.StateFlow
import kotlinx.coroutines.flow.asStateFlow
import kotlinx.coroutines.withTimeoutOrNull

/** One selectable entry in the PORT picker. */
data class UsbPort(
    val id: String,              // "<deviceName>#<portIndex>", stable while the cable stays plugged in
    val label: String,           // "Ch34x (1a86:7523)"
    val driver: UsbSerialDriver,
    val portIndex: Int,
    val hasPermission: Boolean,
)

/**
 * Enumerates USB-serial cables, asks for permission, and follows attach/detach events.
 * The Connect toolbar observes [ports]; the radio jobs call [open] to get a [SerialDevice].
 */
class UsbDevices(private val context: Context) {
    private val manager = context.getSystemService(Context.USB_SERVICE) as UsbManager
    private val _ports = MutableStateFlow<List<UsbPort>>(emptyList())
    val ports: StateFlow<List<UsbPort>> = _ports.asStateFlow()

    val hasUsbHost: Boolean = context.packageManager.hasSystemFeature(PackageManager.FEATURE_USB_HOST)

    private val grantAction = context.packageName + ".GRANT_USB"
    private var pendingGrant: CompletableDeferred<Boolean>? = null

    private val receiver = object : BroadcastReceiver() {
        override fun onReceive(ctx: Context, intent: Intent) {
            when (intent.action) {
                grantAction -> {
                    val granted = intent.getBooleanExtra(UsbManager.EXTRA_PERMISSION_GRANTED, false)
                    pendingGrant?.complete(granted)
                    refresh()
                }
                UsbManager.ACTION_USB_DEVICE_ATTACHED, UsbManager.ACTION_USB_DEVICE_DETACHED -> refresh()
            }
        }
    }

    fun register() {
        val filter = IntentFilter().apply {
            addAction(grantAction)
            addAction(UsbManager.ACTION_USB_DEVICE_ATTACHED)
            addAction(UsbManager.ACTION_USB_DEVICE_DETACHED)
        }
        // The grant broadcast is ours (not exported); attach/detach come from the system and still arrive.
        ContextCompat.registerReceiver(context, receiver, filter, ContextCompat.RECEIVER_NOT_EXPORTED)
        refresh()
    }

    fun unregister() {
        try { context.unregisterReceiver(receiver) } catch (_: IllegalArgumentException) { }
    }

    /** Rescan the bus: known chips through the library's prober, then any CDC-ACM class device. */
    fun refresh() {
        val drivers = UsbSerialProber.getDefaultProber().findAllDrivers(manager).toMutableList()
        val known = drivers.map { it.device.deviceName }.toSet()
        for (device in manager.deviceList.values) {
            if (device.deviceName in known) continue
            if (isCdcAcm(device)) drivers += CdcAcmSerialDriver(device)
        }
        _ports.value = drivers.flatMap { drv ->
            drv.ports.indices.map { i ->
                UsbPort("${drv.device.deviceName}#$i", UsbSerialDevice.describe(drv, i), drv, i, manager.hasPermission(drv.device))
            }
        }.sortedBy { it.label }
    }

    private fun isCdcAcm(device: UsbDevice): Boolean {
        if (device.deviceClass == UsbConstants.USB_CLASS_COMM) return true
        for (i in 0 until device.interfaceCount) {
            if (device.getInterface(i).interfaceClass == UsbConstants.USB_CLASS_COMM) return true
        }
        return false
    }

    /** Ask Android for access to the cable. Returns true when granted (or already granted). */
    suspend fun requestPermission(port: UsbPort, timeoutMs: Long = 120_000): Boolean {
        if (manager.hasPermission(port.driver.device)) return true
        val deferred = CompletableDeferred<Boolean>()
        pendingGrant = deferred
        val flags = if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.M) PendingIntent.FLAG_MUTABLE else 0
        val intent = Intent(grantAction).setPackage(context.packageName)
        manager.requestPermission(port.driver.device, PendingIntent.getBroadcast(context, 0, intent, flags))
        val granted = withTimeoutOrNull(timeoutMs) { deferred.await() } ?: false
        pendingGrant = null
        refresh()
        return granted
    }

    fun open(port: UsbPort): UsbSerialDevice = UsbSerialDevice(manager, port.driver, port.portIndex)
}
