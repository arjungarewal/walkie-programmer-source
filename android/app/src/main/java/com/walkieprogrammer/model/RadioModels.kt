package com.walkieprogrammer.model

import kotlinx.serialization.Serializable

/** JSON shapes produced by walkie_programmer/radio_api.py. Field names follow the Python dicts. */

@Serializable
data class RadioSummary(
    val id: String,
    val name: String,
    val model: String,
    val last_read: String? = null,
    val last_read_text: String = "",
    val backups: Int = 0,
    val channels: Int = 0,
    val state: String = "",
    val banner: String = "",
)

@Serializable
data class Candidate(val id: String, val name: String, val last_read_text: String = "", val hint: String = "", val state: String = "")

/**
 * `radio_api.read` / `open_file`: either a staged read ([staged], [model], ...) or, when several models share the
 * handshake that answered, [needs_model] with the [models] to choose from (picker names), the [preferred] one and the
 * [question] to show; then nothing is staged and there is no `model` key. [family] is internal, never shown.
 */
@Serializable
data class ReadStaged(
    val staged: String,
    val model: String = "",
    val description: String = "",
    val candidates: List<Candidate> = emptyList(),
    val suggested_name: String = "",
    val source: String = "",
    val needs_model: Boolean = false,
    val family: String = "",
    val models: List<String> = emptyList(),
    val preferred: String = "",
    val question: String = "",
)

@Serializable
data class AssignResult(val radio_id: String, val banner: String = "", val edits_kept: Boolean = false)

@Serializable
data class BackupEntry(val path: String, val time_text: String, val kind: String, val same_as_text: String = "", val channels: Int = 0)

@Serializable
data class RadioPage(
    val id: String,
    val name: String,
    val model: String,
    val channel_count: Int,
    val rows: List<Row> = emptyList(),
    val state: String = "",
    val banner: String = "",
    val backups: List<BackupEntry> = emptyList(),
    /** Editor limits from the driver class (as android_api._tab_json): 0 = the radio has no channel names. */
    val name_length: Int = 0,
    val power_levels: List<String> = emptyList(),
    /** (lo_hz, hi_hz) pairs. */
    val bands: List<List<Long>> = emptyList(),
    /** The featured plan to offer loading ("Load Group plan onto this radio?"), or null. */
    val offer: PlanOffer? = null,
)

@Serializable
data class WriteResult(val ok: Boolean, val mismatch: List<Int> = emptyList(), val banner: String = "", val backup_time_text: String = "")

@Serializable
data class CopyResult(
    val count: Int,
    val first: Int? = null,
    val last: Int? = null,
    val overwrites: List<Int> = emptyList(),
    val notes: List<String> = emptyList(),
    val banner: String = "",
)

@Serializable
data class CopyTarget(val id: String, val name: String, val model: String, val has_image: Boolean = false, val state: String = "", val banner: String = "")

@Serializable
data class ImportResult(val count: Int, val first: Int? = null, val notes: List<String> = emptyList(), val applied: Boolean)

@Serializable
data class PackageResult(val radio_id: String, val name: String, val banner: String = "")

@Serializable
data class SavedFile(val path: String, val kind: String, val name: String, val model: String, val sha: String = "", val already: Boolean = false)

/** A backup that belongs to no radio yet. `unassigned()` entries carry no name or kind. */
@Serializable
data class OtherBackup(val path: String, val name: String = "", val model: String, val time_text: String, val kind: String = "")

// -- channel plans (radio_api section "channel plans") ----------------------------------------------------

/** One `radio_api.plans()` entry (built-in plans first). [kind_text] is "Built-in" or "Added by you", shown as is. */
@Serializable
data class PlanSummary(
    val id: String,
    val name: String = "",
    val description: String = "",
    val channels: Int = 0,
    val updated: String = "",
    val updated_text: String = "",
    val revision: Int = 1,
    val builtin: Boolean = false,
    val featured: Boolean = false,
    val kind_text: String = "",
)

/** `radio_api.plan_page`: the summary fields plus the plan's channels as grid rows (numbered by plan slot). */
@Serializable
data class PlanPage(
    val id: String,
    val name: String = "",
    val description: String = "",
    val channels: Int = 0,
    val updated: String = "",
    val updated_text: String = "",
    val revision: Int = 1,
    val builtin: Boolean = false,
    val featured: Boolean = false,
    val kind_text: String = "",
    val author: String = "",
    val channel_count: Int = 0,
    val rows: List<Row> = emptyList(),
)

/** One plan channel landing on radio channel [number]: [slot] is the plan's own slot, [was] null on an empty position. */
@Serializable
data class PlanLand(val number: Int, val slot: Int, val row: Row, val was: Row? = null, val changes: Boolean = true)

/** A plan slot that does not land on this radio, with the core's [reason]. */
@Serializable
data class PlanDropped(val slot: Int, val name: String = "", val reason: String = "")

/**
 * `radio_api.plan_load_preview` / `plan_load_apply`. [applied] is false for a preview and for an apply that changed
 * nothing (then [banner] says the plan is already on the radio); [first]/[last] are null when nothing lands.
 */
@Serializable
data class PlanFit(
    val plan_id: String,
    val plan_name: String = "",
    val radio_id: String,
    val count: Int = 0,
    val first: Int? = null,
    val last: Int? = null,
    val lands: List<PlanLand> = emptyList(),
    val replaces: List<Int> = emptyList(),
    val unchanged: Int = 0,
    val dropped: List<PlanDropped> = emptyList(),
    val notes: List<String> = emptyList(),
    val cleared: Int = 0,
    val summary: String = "",
    val replaces_text: String = "",
    val cleared_text: String = "",
    val banner: String = "",
    val applied: Boolean = false,
)

/** `radio_api.plan_from_radio`. */
@Serializable
data class PlanSaved(val plan_id: String, val name: String = "", val revision: Int = 1, val banner: String = "",
                     val notes: List<String> = emptyList())

/**
 * `radio_api.plan_import`: [status] "imported", "replaced" or "confirm". A "confirm" carries the [question] and the
 * [staged] copy to pass back with `replace = true`; nothing is saved until then.
 */
@Serializable
data class PlanImport(
    val status: String = "",
    val plan_id: String,
    val name: String = "",
    val revision: Int = 1,
    val banner: String = "",
    val question: String = "",
    val staged: String = "",
)

/** The featured plan a radio's page offers to load ([RadioPage.offer]); [text] is the question, shown as is. */
@Serializable
data class PlanOffer(val plan_id: String, val plan_name: String = "", val revision: Int = 1, val text: String = "")
