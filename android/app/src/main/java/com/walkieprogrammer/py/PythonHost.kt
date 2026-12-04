package com.walkieprogrammer.py

import android.content.Context
import com.chaquo.python.PyObject
import com.chaquo.python.Python
import com.chaquo.python.android.AndroidPlatform
import java.io.File

/**
 * Owns the embedded Python interpreter and the `walkie_programmer.android_api` and `radio_api` modules.
 *
 * Order matters: the environment variables that `walkie_programmer.paths` reads (`WALKIE_APP_DIR`, `HOME`)
 * must be set before that package is imported for the first time, and the bundled fixtures must be on
 * disk before `android_api.init()` runs (the CHIRP self-check decodes one of them).
 */
object PythonHost {
    const val APP_DIR_NAME = "walkie"

    @Volatile private var apiModule: PyObject? = null
    @Volatile private var radioModule: PyObject? = null
    private val lock = Any()

    /** JSON returned by `android_api.init()` on this process's first import (python version, model count...). */
    @Volatile var initInfo: String = ""
        private set

    /** App-private directory that plays the role of the Windows app folder (backups/, logs/, lib/, ...). */
    fun appDir(context: Context): File = File(context.filesDir, APP_DIR_NAME).apply { mkdirs() }

    /** Start the interpreter (idempotent). Cheap; does not import the project yet. */
    fun startRuntime(context: Context) {
        if (!Python.isStarted()) {
            Python.start(AndroidPlatform(context.applicationContext))
        }
    }

    /**
     * Import `walkie_programmer.android_api` once and return it. Slow on first call (CHIRP driver import),
     * so callers use a background dispatcher.
     */
    fun api(context: Context): PyObject {
        apiModule?.let { return it }
        synchronized(lock) {
            apiModule?.let { return it }
            startRuntime(context)
            val dir = appDir(context)
            copyFixtures(context, File(dir, "fixtures"))
            val py = Python.getInstance()
            val environ = py.getModule("os").get("environ")!!
            environ.callAttr("__setitem__", "WALKIE_APP_DIR", dir.absolutePath)
            environ.callAttr("__setitem__", "HOME", dir.absolutePath) // CHIRP's UnixPlatform creates ~/.chirp
            val module = py.getModule("walkie_programmer.android_api")
            initInfo = module.callAttr("init", dir.absolutePath).toString()
            radioModule = py.getModule("walkie_programmer.radio_api").also { it.callAttr("init", dir.absolutePath) }
            apiModule = module
            return module
        }
    }

    /** The `walkie_programmer.radio_api` module; initialised together with [api]. */
    fun radio(context: Context): PyObject {
        api(context)
        return radioModule!!
    }

    /** The recorded radio images and traces shipped as assets: self-check input and lab demo material. */
    private fun copyFixtures(context: Context, target: File) {
        target.mkdirs()
        val assets = context.assets
        for (name in assets.list("fixtures") ?: emptyArray()) {
            val out = File(target, name)
            if (out.exists()) continue
            assets.open("fixtures/$name").use { input -> out.outputStream().use { input.copyTo(it) } }
        }
    }
}
