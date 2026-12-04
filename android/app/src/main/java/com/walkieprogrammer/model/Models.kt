package com.walkieprogrammer.model

import kotlinx.serialization.Serializable
import kotlinx.serialization.json.Json
import kotlinx.serialization.json.JsonObject

/** JSON shapes produced by walkie_programmer/android_api.py. Field names follow the Python dicts. */

val WalkieJson = Json {
    ignoreUnknownKeys = true
    explicitNulls = false
    coerceInputValues = true
}

@Serializable
data class ToneDto(val kind: String, val value: Double, val inverted: Boolean = false) {
    /** Same text as Python Tone.label(): "67.0" or "D023N". */
    fun label(): String = if (kind == "ctcss") "%.1f".format(value)
    else "D%03d%s".format(value.toInt(), if (inverted) "I" else "N")
}

@Serializable
data class ChannelDto(
    val number: Int,
    val rx_hz: Long,
    val tx_hz: Long,
    val name: String = "",
    val rx_tone: ToneDto? = null,
    val tx_tone: ToneDto? = null,
    val power: String = "high",
    val narrow: Boolean = false,
    val skip: Boolean = false,
    val tx_inhibit: Boolean = false,
    val extras: JsonObject = JsonObject(emptyMap()),
)

/** One grid row: the Windows columns (Ch, Name, RX, TX, RX tone, TX tone, Power, BW, Skip, Notes). */
@Serializable
data class Row(
    val number: Int,
    val empty: Boolean,
    val name: String = "",
    val rx: String = "",
    val tx: String = "",
    val rx_tone: String = "",
    val tx_tone: String = "",
    val power: String = "",
    val bw: String = "",
    val skip: String = "",
    val notes: String = "",
    val channel: ChannelDto? = null,
)

@Serializable
data class ModelList(
    val auto: String,
    val native: List<String> = emptyList(),
    val lab: List<String> = emptyList(),
    val vendors: Map<String, List<String>> = emptyMap(),
)

@Serializable
data class InitInfo(val python: String = "?", val radios: Int = 0, val native: List<String> = emptyList(), val app_dir: String = "")

@Serializable
data class MoveReport(val notes: List<String> = emptyList(), val applied: Boolean)

@Serializable
data class FileEntry(val name: String, val path: String, val size: Long, val modified: String)
