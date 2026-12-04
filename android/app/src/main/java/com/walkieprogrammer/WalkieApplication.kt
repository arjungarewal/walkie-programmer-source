package com.walkieprogrammer

import android.app.Application
import com.walkieprogrammer.py.PythonHost

class WalkieApplication : Application() {
    override fun onCreate() {
        super.onCreate()
        // Chaquopy may be started only once per process and before any getInstance(); doing it here
        // means the :chirpcheck self-check process (later phase) gets its own fresh interpreter too.
        PythonHost.startRuntime(this)
    }
}
