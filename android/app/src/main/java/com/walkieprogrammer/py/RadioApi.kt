package com.walkieprogrammer.py

import android.content.Context
import com.chaquo.python.PyObject
import com.walkieprogrammer.model.AssignResult
import com.walkieprogrammer.model.CopyResult
import com.walkieprogrammer.model.CopyTarget
import com.walkieprogrammer.model.ImportResult
import com.walkieprogrammer.model.MoveReport
import com.walkieprogrammer.model.OtherBackup
import com.walkieprogrammer.model.PackageResult
import com.walkieprogrammer.model.PlanFit
import com.walkieprogrammer.model.PlanImport
import com.walkieprogrammer.model.PlanPage
import com.walkieprogrammer.model.PlanSaved
import com.walkieprogrammer.model.PlanSummary
import com.walkieprogrammer.model.RadioPage
import com.walkieprogrammer.model.RadioSummary
import com.walkieprogrammer.model.ReadStaged
import com.walkieprogrammer.model.Row
import com.walkieprogrammer.model.SavedFile
import com.walkieprogrammer.model.WalkieJson
import com.walkieprogrammer.model.WriteResult
import com.walkieprogrammer.serial.SerialDevice
import kotlinx.serialization.builtins.ListSerializer
import kotlinx.serialization.builtins.serializer
import kotlinx.serialization.json.JsonElement

/**
 * Typed Kotlin face of `walkie_programmer.radio_api`: the user's named radios, their backups and working copies.
 * Same rules as [PyApi]: synchronous, call from `Dispatchers.IO`. Failures arrive as [WalkieError] with a `code`.
 */
class RadioApi(private val context: Context) : PyModuleApi() {

    override val module: PyObject get() = PythonHost.radio(context)

    // -- reading ----------------------------------------------------------------------------------
    /** [cable] is the cable's label as Home shows it (named when nothing answers; "" leaves it out). */
    fun read(device: SerialDevice, progress: Progress?, cancel: CancelToken?, model: String = AUTO_MODEL, cable: String = ""): ReadStaged =
        decode("read", device, progress, cancel, model, cable)
    fun assign(staged: String, radioId: String = "", newName: String = "", replaceEdits: Boolean = false): AssignResult =
        decode("assign", staged, radioId, newName, replaceEdits)
    fun unassigned(): List<OtherBackup> = decode("unassigned")

    // -- radios -----------------------------------------------------------------------------------
    fun radios(): List<RadioSummary> = decode("radios")
    fun radioPage(id: String): RadioPage = decode("radio_page", id)
    fun write(device: SerialDevice, id: String, progress: Progress?, cancel: CancelToken?): WriteResult =
        decode("write", device, id, progress, cancel)
    fun rename(id: String, name: String): String = text("rename", id, name)
    fun deleteRadio(id: String, deleteBackups: Boolean) { call("delete_radio", id, deleteBackups) }
    fun discardEdits(id: String): String = text("discard_edits", id)

    // -- backups ----------------------------------------------------------------------------------
    fun restoreBackup(id: String, path: String): String = text("restore_backup", id, path)
    fun deleteBackup(id: String, path: String) { call("delete_backup", id, path) }
    fun otherBackups(): List<OtherBackup> = decode("other_backups")
    fun adoptOther(path: String, id: String): AssignResult = decode("adopt_other", path, id)
    fun deleteOther(path: String) { call("delete_other", path) }

    // -- editing ----------------------------------------------------------------------------------
    fun editChannel(id: String, number: Int, fields: JsonElement): Row = decode("edit_channel", id, number, fields.toString())
    fun clearChannels(id: String, numbers: List<Int>): Int = call("clear_channels", id, jsonList(numbers))!!.toInt()
    fun bulkEdit(id: String, numbers: List<Int>, fields: JsonElement): Int = text("bulk_edit", id, jsonList(numbers), fields.toString()).toInt()
    fun moveChannels(id: String, numbers: List<Int>, start: Int, preview: Boolean): MoveReport =
        decode("move_channels", id, jsonList(numbers), start, preview)
    fun firstFree(id: String): Int = call("first_free", id)!!.toInt()
    fun defaultPrefix(id: String): String = text("default_prefix", id)

    // -- copying between radios -------------------------------------------------------------------
    fun copyPreview(src: String, dst: String, numbers: List<Int>, start: Int, prefix: String): CopyResult =
        decode("copy_preview", src, dst, jsonList(numbers), start, prefix)
    fun copyApply(src: String, dst: String, numbers: List<Int>, start: Int, prefix: String): CopyResult =
        decode("copy_apply", src, dst, jsonList(numbers), start, prefix)
    fun copyTargets(src: String): List<CopyTarget> = decode("copy_targets", src)

    // -- files ------------------------------------------------------------------------------------
    fun openFile(path: String, modelHint: String = AUTO_MODEL): ReadStaged = decode("open_file", path, modelHint)
    fun importCsv(id: String, path: String, preview: Boolean): ImportResult = decode("import_csv", id, path, preview)
    fun exportCsv(id: String, path: String): Int = call("export_csv", id, path)!!.toInt()
    fun saveBin(id: String, path: String): Int = call("save_bin", id, path)!!.toInt()
    fun saveImg(id: String, path: String): Int = call("save_img", id, path)!!.toInt()
    fun saveProject(id: String, path: String): Int = call("save_project", id, path)!!.toInt()

    // -- sharing ----------------------------------------------------------------------------------
    fun shareRadio(id: String, destDir: String, sender: String): String = text("share_radio", id, destDir, sender)
    fun shareBackup(id: String, path: String, destDir: String, sender: String): String = text("share_backup", id, path, destDir, sender)
    fun importPackage(path: String): PackageResult = decode("import_package", path)
    fun findSaved(folders: List<String>): List<SavedFile> =
        decode("find_saved", WalkieJson.encodeToString(ListSerializer(String.serializer()), folders))
    fun describeSaved(path: String): SavedFile? {
        val s = text("describe_saved", path)
        return if (s == "null") null else WalkieJson.decodeFromString(s)
    }

    // -- channel plans ----------------------------------------------------------------------------
    fun plans(): List<PlanSummary> = decode("plans")
    fun planPage(id: String): PlanPage = decode("plan_page", id)
    /** What loading [planId] onto [radioId] would do; [slots] are the plan's own slots to load (empty: all of it). */
    fun planLoadPreview(radioId: String, planId: String, start: Int = 1, clearRest: Boolean = false, slots: List<Int> = emptyList()): PlanFit =
        decode("plan_load_preview", radioId, planId, start, clearRest, jsonList(slots))
    /** Load the plan into the radio's working copy (Write puts it on the radio). */
    fun planLoadApply(radioId: String, planId: String, start: Int = 1, clearRest: Boolean = false, slots: List<Int> = emptyList()): PlanFit =
        decode("plan_load_apply", radioId, planId, start, clearRest, jsonList(slots))
    /** Save the radio's channels as a new plan, or (with [versionOf]) as the next version of that plan. */
    fun planFromRadio(radioId: String, name: String, description: String, versionOf: String = ""): PlanSaved =
        decode("plan_from_radio", radioId, name, description, versionOf)
    /** Write the plan as a `.walkieplan` file in [destDir] ("" = the exports folder); returns its path. */
    fun planShare(planId: String, destDir: String, sender: String): String = text("plan_share", planId, destDir, sender)
    fun planImport(path: String, replace: Boolean = false): PlanImport = decode("plan_import", path, replace)
    /** Returns the core's sentence. */
    fun planDelete(planId: String): String = text("plan_delete", planId)
    /** "Not now" on a radio's plan offer. */
    fun planOfferDecline(radioId: String, planId: String) { call("plan_offer_decline", radioId, planId) }

    companion object {
        /** `radio_api.AUTO`: let Python detect the model. */
        const val AUTO_MODEL = "Auto-detect"
    }
}
