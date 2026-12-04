package com.walkieprogrammer.serial

/**
 * What the Python link (`walkie_programmer.android_link.AndroidLink`) needs from a serial port.
 *
 * Implemented by [UsbSerialDevice] for real cables, by [BleSerialDevice] for radios over Bluetooth LE and by
 * [FakeSerialDevice] for tests and the demo entry.
 * Method names and argument order are part of the contract with the Python side, which calls them
 * through Chaquopy with normal attribute syntax: `device.read(maxLen, timeoutMs)`.
 */
interface SerialDevice {
    /** Human-readable label shown in the PORT picker and used as pyserial's `port` name. */
    val name: String

    /** Open the port at [baud], 8 data bits, 1 stop bit, no parity. */
    fun open(baud: Int)

    /**
     * Reconfigure an open port. [dataBits] 5..8; [stopBits] 1 = one, 2 = two, 3 = one and a half;
     * [parity] 0 none, 1 odd, 2 even, 3 mark, 4 space (usb-serial-for-android's constants).
     */
    fun setParameters(baud: Int, dataBits: Int, stopBits: Int, parity: Int)

    /** Write all of [data] or throw (an incomplete write within [timeoutMs] is an error). */
    fun write(data: ByteArray, timeoutMs: Int)

    /** Return whatever arrived within [timeoutMs], at most [maxLen] bytes; empty array on timeout. */
    fun read(maxLen: Int, timeoutMs: Int): ByteArray

    /** Discard buffered input and/or output. Implementations without hardware purge drain reads instead. */
    fun purge(rx: Boolean, tx: Boolean)

    fun setRts(on: Boolean)

    fun setDtr(on: Boolean)

    fun close()

    /**
     * True for a Bluetooth LE radio ([BleSerialDevice]), false for a cable or the fake. A method, not a property: the
     * Python link calls `device.isBluetooth()` through Chaquopy to pick CHIRP's Bluetooth paths (block size, wording).
     */
    fun isBluetooth(): Boolean = false

    /** The radio's Bluetooth address (`AA:BB:CC:DD:EE:FF`) for a Bluetooth device, "" otherwise. A method for Chaquopy. */
    fun address(): String = ""
}
