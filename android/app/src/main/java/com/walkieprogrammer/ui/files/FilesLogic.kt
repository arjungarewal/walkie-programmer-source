package com.walkieprogrammer.ui.files

import com.walkieprogrammer.model.RadioSummary

/** Where "Open a backup or file" sends a picked document, by its extension. */
enum class OpenRoute {
    /** `.walkie`: a shared radio, imported as a new radio. */
    PACKAGE,
    /** `.csv`: channels, imported into a radio the user picks. */
    CSV,
    /** Anything else (`.bin`, `.img`, `.json`): the core opens it or says why not, as received. */
    FILE,
}

/** The extensions the core opens itself. */
private val FILE_EXTENSIONS = setOf("bin", "img", "json")

/** The first bytes of a zip file (a `.walkie` is a zip). */
private val ZIP_MAGIC = byteArrayOf(0x50, 0x4B, 0x03, 0x04)

/**
 * By extension; a name with no recognised extension (a sender that dropped ".walkie") is sniffed: a zip ([head] starts
 * with `PK`) is a shared radio, anything else goes to the core, which says what it is not.
 */
fun openRoute(name: String, head: ByteArray? = null): OpenRoute = when (name.substringAfterLast('.', "").lowercase()) {
    "walkie" -> OpenRoute.PACKAGE
    "csv" -> OpenRoute.CSV
    in FILE_EXTENSIONS -> OpenRoute.FILE
    else -> if (head != null && head.size >= ZIP_MAGIC.size && head.copyOf(ZIP_MAGIC.size).contentEquals(ZIP_MAGIC)) OpenRoute.PACKAGE
        else OpenRoute.FILE
}

/** The radios a backup of [model] can be given to (Other backups > Add to a radio). */
fun radiosOfModel(radios: List<RadioSummary>, model: String): List<RadioSummary> = radios.filter { it.model == model }

private val MONTHS = listOf("Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec")

/** "2026-11-24T19:58:03" -> "24 Nov 19:58" (as `messages.fmt_time`); anything else is returned unchanged. */
fun plainTime(iso: String): String {
    val m = Regex("""^\d{4}-(\d{2})-(\d{2})[T ](\d{2}):(\d{2})""").find(iso) ?: return iso
    val (month, day, hour, minute) = m.destructured
    val monthName = MONTHS.getOrNull(month.toInt() - 1) ?: return iso
    return "${day.toInt()} $monthName $hour:$minute"
}

/** 512 -> "512 bytes", 12345 -> "12 KB", 1468006 -> "1.4 MB". */
fun plainSize(bytes: Long): String = when {
    bytes < 1024 -> if (bytes == 1L) "1 byte" else "$bytes bytes"
    bytes < 1024 * 1024 -> "${(bytes + 512) / 1024} KB"
    else -> {
        val tenths = (bytes * 10 + 512 * 1024) / (1024 * 1024)
        "${tenths / 10}.${tenths % 10} MB"
    }
}
