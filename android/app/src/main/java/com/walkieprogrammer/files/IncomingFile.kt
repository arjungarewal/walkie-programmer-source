package com.walkieprogrammer.files

import com.walkieprogrammer.py.WalkieError
import com.walkieprogrammer.ui.Texts
import java.io.File
import java.io.InputStream

/**
 * The pure rule for files other apps hand to this one (VIEW from a file manager or a download, SEND from the share
 * sheet): a shared radio is a `.walkie` file and a channel plan a `.walkieplan` file, known by its MIME type or by its name, whichever the sender kept.
 */
object IncomingFile {
    const val ACTION_VIEW = "android.intent.action.VIEW"
    const val ACTION_SEND = "android.intent.action.SEND"
    private const val EXT = ".walkie"
    private const val PLAN_EXT = ".walkieplan"

    fun isReceive(action: String?): Boolean = action == ACTION_VIEW || action == ACTION_SEND

    /**
     * Largest received file (a `.walkie` radio or a `.walkieplan` plan) the app copies before Python sees it: a radio
     * image plus its CSV is a few KB, and Python refuses a plan over 1 MB.
     */
    const val MAX_WALKIE = 16L * 1024 * 1024
    /** Largest picked document or saved-radio file copied into the cache (`core/scan.py` MAX_FILE). */
    const val MAX_FILE = 8L * 1024 * 1024

    /**
     * Only `content://` is received: a `file://` path would be read with the app's own permissions (a sender could
     * point it at the app's private files), and other apps cannot hand over plain paths on current Android anyway.
     */
    fun acceptsScheme(scheme: String?): Boolean = scheme == "content"

    /**
     * True when a received URI's authority must be refused as (possibly) the app's own FileProvider (`<package>.files`),
     * which exposes its private folders. Any `userId@` prefix is refused outright (ContentResolver strips it, so
     * `0@<package>.files` still reaches our provider); otherwise a `:port` is dropped and the rest compared ignoring
     * case. [SafFiles.receivable] also asks the package manager who serves the authority.
     */
    fun isOwnProvider(authority: String?, packageName: String): Boolean {
        if (authority == null) return false
        if ('@' in authority) return true
        return authority.substringBefore(':').equals("$packageName.files", ignoreCase = true)
    }

    /**
     * Copy at most [limit] bytes of [input] into [out]; past the limit the partial file is deleted and the copy fails
     * with the plain sentence [Texts.TOO_LARGE]. Returns the number of bytes copied. [input] is closed.
     */
    fun copyCapped(input: InputStream, out: File, limit: Long): Long {
        var total = 0L
        try {
            input.use { i ->
                out.outputStream().use { o ->
                    val buf = ByteArray(64 * 1024)
                    while (true) {
                        val n = i.read(buf)
                        if (n < 0) break
                        total += n
                        if (total > limit) throw WalkieError("UserError", Texts.TOO_LARGE)
                        o.write(buf, 0, n)
                    }
                }
            }
        } catch (e: Exception) {
            out.delete()
            throw e
        }
        return total
    }

    /** What a received file is: a shared radio (`.walkie`) or a channel plan (`.walkieplan`). */
    enum class Kind(val ext: String) { RADIO(EXT), PLAN(PLAN_EXT) }

    /**
     * The kind of a received file, or null when it is neither. A name ending in `.walkieplan` or `.walkie` decides
     * (a plan sent with the radio MIME by a careless sender is still a plan); without such a name the MIME type does.
     */
    fun kindOf(mime: String?, name: String?): Kind? {
        val n = name?.substringAfterLast('/')?.trim().orEmpty()
        if (n.length > PLAN_EXT.length && n.endsWith(PLAN_EXT, ignoreCase = true)) return Kind.PLAN
        if (n.length > EXT.length && n.endsWith(EXT, ignoreCase = true)) return Kind.RADIO
        return when {
            mime.equals(SafFiles.PLAN_MIME, ignoreCase = true) -> Kind.PLAN
            mime.equals(SafFiles.WALKIE_MIME, ignoreCase = true) -> Kind.RADIO
            else -> null
        }
    }

    fun accepts(mime: String?, name: String?): Boolean = kindOf(mime, name) != null

    /** A safe file name for the cache copy, always ending in the extension of [kind] (no folders, no odd characters). */
    fun cacheName(name: String?, kind: Kind = Kind.RADIO): String {
        val base = plainName(name, "")
        if (base.isEmpty()) return "received${kind.ext}"
        return if (base.endsWith(kind.ext, ignoreCase = true)) base else base + kind.ext
    }

    /**
     * A plain file name for a copy in the app's cache: the last path part only (either slash), odd characters as `_`,
     * no leading dots (so never `.` or `..`); [fallback] when nothing is left.
     */
    fun plainName(name: String?, fallback: String): String {
        val base = name?.substringAfterLast('/')?.substringAfterLast('\\')?.replace(Regex("""[^\w.\-() ]"""), "_")?.trim().orEmpty()
            .trimStart('.')
        return base.ifEmpty { fallback }
    }
}
