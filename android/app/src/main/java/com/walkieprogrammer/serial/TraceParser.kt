package com.walkieprogrammer.serial

/**
 * Reads serial traces the way `walkie_programmer/lab/trace.py` does, for the Kotlin-side fakes.
 *
 * Our format: `<seconds> W|R <hex bytes>`, `# comment` lines ignored.
 * CHIRP serialtrace: `  0.012 W 000: 50 52 ...   ascii`; continuation lines carry offsets 016, 032, ...
 * Grouping into exchanges follows the Python rules: consecutive R frames merge; consecutive W frames
 * closer than 50 ms merge (a request seen byte by byte); an empty read is dropped.
 */
object TraceParser {
    data class Frame(val t: Double, val dir: Char, val data: ByteArray)

    private val ours = Regex("""^(\d+(?:\.\d+)?)\s+([WR])\s+((?:[0-9a-fA-F]{2}(?:\s|$))*)\s*$""")
    private val chirp = Regex("""^\s*(\d+\.\d+)\s+([WR])\s+(\d{3}):\s+((?:[0-9a-fA-F]{2}\s)+)""")
    private val chirpTimeout = Regex("""^\s*(\d+\.\d+)\s+R\s+#""")
    private const val WRITE_MERGE_GAP = 0.05

    fun parse(text: String): List<Frame> {
        val head = text.trimStart().take(200)
        val isChirp = head.startsWith("# Serial trace") || chirp.containsMatchIn(text.take(2000))
        return if (isChirp) parseChirp(text) else parseOurs(text)
    }

    fun parseOurs(text: String): List<Frame> = text.lineSequence().mapNotNull { raw ->
        val line = raw.trim()
        if (line.isEmpty() || line.startsWith("#")) return@mapNotNull null
        val m = ours.matchEntire(line) ?: return@mapNotNull null
        Frame(m.groupValues[1].toDouble(), m.groupValues[2][0], hexToBytes(m.groupValues[3]))
    }.toList()

    fun parseChirp(text: String): List<Frame> {
        val frames = mutableListOf<Frame>()
        for (line in text.lineSequence()) {
            if (chirpTimeout.containsMatchIn(line)) continue
            val m = chirp.find(line) ?: continue
            val t = m.groupValues[1].toDouble()
            val dir = m.groupValues[2][0]
            val offset = m.groupValues[3].toInt()
            val data = hexToBytes(m.groupValues[4])
            val last = frames.lastOrNull()
            if (offset != 0 && last != null && last.dir == dir && last.data.size == offset) {
                frames[frames.lastIndex] = Frame(last.t, dir, last.data + data)
            } else {
                frames += Frame(t, dir, data)
            }
        }
        return frames
    }

    fun mergeReads(frames: List<Frame>): List<Frame> {
        val out = mutableListOf<Frame>()
        for (f in frames) {
            val last = out.lastOrNull()
            when {
                last != null && f.dir == 'R' && last.dir == 'R' ->
                    out[out.lastIndex] = Frame(last.t, 'R', last.data + f.data)
                last != null && f.dir == 'W' && last.dir == 'W' && f.t - last.t in 0.0..<WRITE_MERGE_GAP ->
                    out[out.lastIndex] = Frame(last.t, 'W', last.data + f.data)
                else -> out += Frame(f.t, f.dir, f.data.copyOf())
            }
        }
        return out
    }

    /** (tx, reply) pairs; the reply is split back into the chunks the radio sent, like a USB port would. */
    fun exchanges(frames: List<Frame>): List<FakeSerialDevice.Exchange> {
        val out = mutableListOf<Pair<ByteArray, MutableList<ByteArray>>>()
        for (f in mergeReads(frames.filter { it.dir == 'W' || it.data.isNotEmpty() })) {
            if (f.dir == 'W') out += f.data to mutableListOf()
            else out.lastOrNull()?.second?.add(f.data)
        }
        return out.map { FakeSerialDevice.Exchange(it.first, it.second) }
    }

    fun hexToBytes(hex: String): ByteArray {
        val clean = hex.replace(" ", "").trim()
        return ByteArray(clean.length / 2) { i -> clean.substring(2 * i, 2 * i + 2).toInt(16).toByte() }
    }
}
