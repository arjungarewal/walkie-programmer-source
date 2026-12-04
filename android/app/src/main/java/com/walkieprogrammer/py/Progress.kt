package com.walkieprogrammer.py

/**
 * Progress callback handed to Python. `android_api._progress()` calls `report(cur, total, msg)` on it
 * from the serial worker thread, so implementations must post to the main thread themselves.
 */
fun interface Progress {
    fun report(cur: Int, total: Int, msg: String)
}

/**
 * Cooperative cancellation. Python polls `isCancelled()` between serial frames; see the spec §4.4 for
 * what each operation does when it is set (a write ignores it once the radio is being written).
 */
class CancelToken {
    @Volatile
    private var cancelled = false

    fun cancel() {
        cancelled = true
    }

    fun isCancelled(): Boolean = cancelled
}
