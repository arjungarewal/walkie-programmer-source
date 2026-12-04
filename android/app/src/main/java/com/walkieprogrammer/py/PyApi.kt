package com.walkieprogrammer.py

import android.content.Context
import com.chaquo.python.PyException
import com.chaquo.python.PyObject
import com.walkieprogrammer.model.FileEntry
import com.walkieprogrammer.model.InitInfo
import com.walkieprogrammer.model.ModelList
import com.walkieprogrammer.model.WalkieJson
import com.walkieprogrammer.serial.SerialDevice
import kotlinx.serialization.json.JsonObject
import kotlinx.serialization.json.jsonObject

/**
 * A Python error surfaced to the user. `kind` is the Python exception class ("UserError", "RadioError", "LinkError",
 * "ValueError", ...); `text` is its message without the class prefix (and without the `[code]`), worded for the user
 * by the Python side. `code` is the stable `radio_api` error code of a `UserError`, else empty.
 */
class WalkieError(val kind: String, val text: String, cause: Throwable? = null, val code: String = "") : Exception("$kind: $text", cause) {
    val isCancelled: Boolean get() = code == CANCELLED || (kind == "LinkError" && text.startsWith("cancelled"))

    /** The Windows app's hint for radio/link failures. */
    val hint: String?
        get() = if (kind == "RadioError" || kind == "LinkError") {
            "Tips: radio on, volume up, plug pushed in fully, no other app using the cable."
        } else null

    companion object {
        const val CANCELLED = "cancelled"
        const val NOT_ANSWERING = "not_answering"
        const val CABLE_ERROR = "cable_error"
        const val STOPPED_ANSWERING = "stopped_answering"
        const val WRONG_RADIO = "wrong_radio"
        const val NOT_RESPONDING = "not_responding"
        const val NO_BACKUP = "no_backup"
        const val NAME_REQUIRED = "name_required"
        const val RADIO_UNKNOWN = "radio_unknown"
        const val RADIO_UNREADABLE = "radio_unreadable"
        const val BACKUP_MISSING = "backup_missing"
        const val NOT_A_BACKUP = "not_a_backup"
        const val FILE_MODEL_UNKNOWN = "file_model_unknown"
        const val PACKAGE_UNREADABLE = "package_unreadable"
        const val PROJECT_NOT_SUPPORTED = "project_not_supported"
        const val WRITE_INTERRUPTED = "write_interrupted"
        const val WRITTEN_NOT_VERIFIED = "written_not_verified"
        const val WRONG_RADIO_FOR_FILE = "wrong_radio_for_file"
        const val INVALID_CHANNEL = "invalid_channel"
        const val NO_CHIRP_FORMAT = "no_chirp_format"
        const val LAST_BACKUP = "last_backup"
        const val EDITS_WOULD_BE_REPLACED = "edits_would_be_replaced"
        const val UPLOAD_REFUSED = "upload_refused"
        const val PLAN_UNKNOWN = "plan_unknown"
        const val PLAN_INVALID = "plan_invalid"
        const val PLAN_NOT_NEWER = "plan_not_newer"
        const val PLAN_BUILTIN = "plan_builtin"
        const val PLAN_EMPTY = "plan_empty"
        const val PLAN_NOTHING_LANDS = "plan_nothing_lands"

        /** Every code in the `radio_api` docstring. */
        val CODES: List<String> = listOf(
            CANCELLED, NOT_ANSWERING, CABLE_ERROR, STOPPED_ANSWERING, WRONG_RADIO, NOT_RESPONDING, NO_BACKUP, NAME_REQUIRED, RADIO_UNKNOWN,
            RADIO_UNREADABLE, BACKUP_MISSING, NOT_A_BACKUP, FILE_MODEL_UNKNOWN, PACKAGE_UNREADABLE, PROJECT_NOT_SUPPORTED,
            WRITE_INTERRUPTED, WRITTEN_NOT_VERIFIED, WRONG_RADIO_FOR_FILE, INVALID_CHANNEL, NO_CHIRP_FORMAT,
            LAST_BACKUP, EDITS_WOULD_BE_REPLACED, UPLOAD_REFUSED,
            PLAN_UNKNOWN, PLAN_INVALID, PLAN_NOT_NEWER, PLAN_BUILTIN, PLAN_EMPTY, PLAN_NOTHING_LANDS,
        )

        private val PY_MESSAGE = Regex("""^([A-Za-z_][A-Za-z0-9_.]*(?:Error|Exception)):\s*(.*)$""", RegexOption.DOT_MATCHES_ALL)
        private val CODED = Regex("""^\[([a-z_]+)\]\s+(.*)$""", RegexOption.DOT_MATCHES_ALL)

        fun from(e: PyException): WalkieError = fromText(e.message ?: e.toString(), e)

        /** Parse `module.ClassName: text` (and a leading `[code] ` in the text); pure, so JVM tests can call it. */
        fun fromText(raw: String, cause: Throwable? = null): WalkieError {
            val m = PY_MESSAGE.find(raw) ?: return WalkieError("PythonError", raw, cause)
            val kind = m.groupValues[1].substringAfterLast('.')
            val message = m.groupValues[2].trim()
            val coded = CODED.find(message)
            return if (coded != null) WalkieError(kind, coded.groupValues[2].trim(), cause, coded.groupValues[1])
            else WalkieError(kind, message, cause)
        }
    }
}

/** The call/decode helpers shared by [PyApi] and [RadioApi]: each subclass names the Python module its calls go to. */
abstract class PyModuleApi {
    protected abstract val module: PyObject

    internal fun call(name: String, vararg args: Any?): PyObject? = try {
        module.callAttr(name, *args)
    } catch (e: PyException) {
        throw WalkieError.from(e)
    }

    internal fun text(name: String, vararg args: Any?): String = call(name, *args)?.toString() ?: "null"

    internal inline fun <reified T> decode(name: String, vararg args: Any?): T =
        WalkieJson.decodeFromString(text(name, *args))

    internal fun json(name: String, vararg args: Any?): JsonObject = WalkieJson.parseToJsonElement(text(name, *args)).jsonObject

    internal fun jsonList(items: List<Int>): String = items.joinToString(",", "[", "]")
}

/**
 * Typed Kotlin face of `walkie_programmer.android_api`. Every call runs Python synchronously, so callers
 * invoke these from `Dispatchers.IO`. Serial operations take the Kotlin [SerialDevice], [Progress] and
 * [CancelToken] objects, which Python uses directly through Chaquopy.
 */
class PyApi(private val context: Context) : PyModuleApi() {

    override val module: PyObject get() = PythonHost.api(context)

    // -- start-up ---------------------------------------------------------------------------------
    fun initInfo(): InitInfo = WalkieJson.decodeFromString(PythonHost.initInfo.ifEmpty { text("init", PythonHost.appDir(context).absolutePath) })
    fun listModels(): ModelList = decode("list_models")

    // -- app files (Files > Logs and Lab files, the Lab) ------------------------------------------
    fun listFiles(kind: String): List<FileEntry> = decode("list_files", kind)
    fun deleteFile(path: String) { call("delete_file", path) }

    // -- driver notices ---------------------------------------------------------------------------
    fun experimentalWarning(model: String): String? = call("experimental_warning", model)?.toString()
    fun instructions(model: String, action: String): String = text("instructions", model, action)

    // -- CHIRP library ----------------------------------------------------------------------------
    fun chirpInfo(): JsonObject = json("chirp_info")
    fun chirpCheck(): JsonObject = json("chirp_check")
    fun chirpInstallZip(zipPath: String, sha: String): JsonObject = json("chirp_install_zip", zipPath, sha)
    fun chirpSelfCheck(): JsonObject = json("chirp_self_check")
    fun chirpCommitUpdate(sha: String, problemsJson: String): JsonObject = json("chirp_commit_update", sha, problemsJson)
    fun chirpRollback(): JsonObject = json("chirp_rollback")

    // -- Radio Lab --------------------------------------------------------------------------------
    fun labProbe(device: SerialDevice, progress: Progress?, cancel: CancelToken?): JsonObject = json("lab_probe", device, progress, cancel)
    /** [bauds] is "" for every rate (8 s each) or one rate such as "9600" listened to for [seconds]. */
    fun labListen(device: SerialDevice, progress: Progress?, cancel: CancelToken?, seconds: Int = 8, bauds: String = ""): JsonObject =
        json("lab_listen", device, progress, cancel, seconds, bauds)
    fun labImportTrace(path: String): JsonObject = json("lab_import_trace", path)
    fun labAssemble(tracePath: String): JsonObject = json("lab_assemble", tracePath)
    fun labReplayRead(device: SerialDevice, tracePath: String, baud: Int, progress: Progress?, cancel: CancelToken?): JsonObject =
        json("lab_replay_read", device, tracePath, baud, progress, cancel)
    fun labReplayWrite(device: SerialDevice, tracePath: String, imagePath: String, baud: Int, progress: Progress?, cancel: CancelToken?): JsonObject =
        json("lab_replay_write", device, tracePath, imagePath, baud, progress, cancel)
    fun labWriteBlocks(tracePath: String): Int = call("lab_write_blocks", tracePath)!!.toInt()
    fun labFind(imagePath: String, knownJson: String, tone: String): JsonObject = json("lab_find", imagePath, knownJson, tone)
    fun labDiff(aPath: String, bPath: String, layoutJson: String?): JsonObject = json("lab_diff", aPath, bPath, layoutJson)
    fun labPreviewSpec(specJson: String, imagePath: String): JsonObject = json("lab_preview_spec", specJson, imagePath)
    fun labSaveSpec(specJson: String): JsonObject = json("lab_save_spec", specJson)
    fun labDeleteSpec(model: String): Boolean = call("lab_delete_spec", model)!!.toBoolean()
}
