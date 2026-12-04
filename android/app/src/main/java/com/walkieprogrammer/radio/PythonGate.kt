package com.walkieprogrammer.radio

import kotlinx.coroutines.sync.Mutex
import kotlinx.coroutines.sync.withLock

/**
 * One Python mutation at a time. Serial jobs hold it for the whole job; every call that changes radio_api state
 * (assign, rename, edits, copy apply, imports, ...) holds it for its Python call(s). Pure reads stay outside.
 * Python file I/O releases the GIL, so without this two quick taps could interleave inside the core.
 */
class PythonGate {
    private val mutex = Mutex()

    /** True while a mutation (or a job) holds the gate. */
    val isLocked: Boolean get() = mutex.isLocked

    suspend fun <T> mutate(block: suspend () -> T): T = mutex.withLock { block() }
}
