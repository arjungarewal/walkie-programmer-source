package com.walkieprogrammer

import java.io.File

/** The recorded sessions and images shared with the Python test suite (repository `tests/fixtures`). */
object Fixtures {
    private val dir: File by lazy {
        // Gradle runs JVM tests with the module directory (android/app) as the working directory.
        listOf(File("../../tests/fixtures"), File("../../../tests/fixtures"), File("tests/fixtures"))
            .map { it.absoluteFile.normalize() }
            .firstOrNull { it.isDirectory }
            ?: error("tests/fixtures not found from ${File(".").absolutePath}")
    }

    fun bytes(name: String): ByteArray = File(dir, name).readBytes()
    fun text(name: String): String = File(dir, name).readText()
}
