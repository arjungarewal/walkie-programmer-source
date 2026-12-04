package com.walkieprogrammer.radio

import com.google.common.truth.Truth.assertThat
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.async
import kotlinx.coroutines.awaitAll
import kotlinx.coroutines.delay
import kotlinx.coroutines.runBlocking
import org.junit.Test
import java.util.concurrent.atomic.AtomicInteger

/** The gate RadioService puts around every Python mutation: concurrent callers run one after another. */
class PythonGateTest {

    @Test
    fun concurrentMutationsRunOneAtATime() = runBlocking {
        val gate = PythonGate()
        val inside = AtomicInteger(0)
        val maxInside = AtomicInteger(0)
        val order = java.util.Collections.synchronizedList(mutableListOf<String>())
        (1..8).map { i ->
            async(Dispatchers.Default) {
                gate.mutate {
                    maxInside.accumulateAndGet(inside.incrementAndGet(), ::maxOf)
                    order += "start $i"
                    delay(20)
                    order += "end $i"
                    inside.decrementAndGet()
                }
            }
        }.awaitAll()
        assertThat(maxInside.get()).isEqualTo(1)
        // every start is immediately followed by its own end: no interleaving
        order.chunked(2).forEach { (s, e) -> assertThat(e).isEqualTo(s.replace("start", "end")) }
        assertThat(gate.isLocked).isFalse()
    }

    @Test
    fun aFailingMutationReleasesTheGate() = runBlocking {
        val gate = PythonGate()
        runCatching { gate.mutate { error("boom") } }
        assertThat(gate.isLocked).isFalse()
        assertThat(gate.mutate { 42 }).isEqualTo(42)
    }
}
