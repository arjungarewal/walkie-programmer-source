package com.walkieprogrammer.chirp

import android.app.Service
import android.content.Context
import android.content.Intent
import android.os.Bundle
import android.os.Handler
import android.os.IBinder
import android.os.Looper
import android.os.ResultReceiver
import com.walkieprogrammer.py.PythonHost
import kotlinx.coroutines.CompletableDeferred
import kotlinx.coroutines.withTimeoutOrNull
import kotlin.concurrent.thread

/**
 * Runs the CHIRP self-check in its own process (`android:process=":chirpcheck"`), so the freshly installed
 * `lib/chirp` is imported by a fresh Python interpreter, like the Windows app's fresh subprocess. The main
 * process cannot do this itself: Chaquopy starts Python once per process and `chirp` is already imported.
 */
class SelfCheckService : Service() {
    override fun onBind(intent: Intent?): IBinder? = null

    override fun onStartCommand(intent: Intent?, flags: Int, startId: Int): Int {
        val receiver = intent?.getParcelableExtra<ResultReceiver>(EXTRA_RECEIVER)
        thread(name = "chirp-selfcheck") {
            val bundle = Bundle()
            try {
                val problems = PythonHost.api(this).callAttr("chirp_self_check").toString()
                bundle.putString(KEY_RESULT, problems)
            } catch (e: Exception) {
                bundle.putString(KEY_RESULT, """{"problems": ["self-check process failed: ${e.message?.replace('"', '\'')}"]}""")
            }
            receiver?.send(0, bundle)
            stopSelf(startId)
            // Exit the helper process so the next self-check starts a fresh interpreter again.
            Handler(Looper.getMainLooper()).postDelayed({ android.os.Process.killProcess(android.os.Process.myPid()) }, 500)
        }
        return START_NOT_STICKY
    }

    companion object {
        const val EXTRA_RECEIVER = "receiver"
        const val KEY_RESULT = "result"

        /** Start the helper process and wait for its JSON `{"problems": [...]}`. */
        suspend fun run(context: Context, timeoutMs: Long = 10 * 60_000): String {
            val deferred = CompletableDeferred<String>()
            val receiver = object : ResultReceiver(Handler(Looper.getMainLooper())) {
                override fun onReceiveResult(resultCode: Int, resultData: Bundle?) {
                    deferred.complete(resultData?.getString(KEY_RESULT) ?: """{"problems": ["self-check returned nothing"]}""")
                }
            }
            val intent = Intent(context, SelfCheckService::class.java).putExtra(EXTRA_RECEIVER, receiver)
            context.startService(intent)
            return withTimeoutOrNull(timeoutMs) { deferred.await() } ?: """{"problems": ["self-check timed out"]}"""
        }
    }
}
