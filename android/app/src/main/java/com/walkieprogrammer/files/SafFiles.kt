package com.walkieprogrammer.files

import android.content.ComponentName
import android.content.Context
import android.content.Intent
import android.content.pm.PackageManager
import android.net.Uri
import android.os.Build
import android.provider.DocumentsContract
import android.provider.OpenableColumns
import androidx.core.content.FileProvider
import com.walkieprogrammer.MainActivity
import java.io.File

/**
 * Storage Access Framework plumbing. Python only ever sees paths inside the app's private storage, so
 * documents the user picks are copied into `cacheDir/import/` first and documents the user creates are
 * filled from a file Python wrote into `cacheDir/export/`.
 */
object SafFiles {
    fun displayName(context: Context, uri: Uri, fallback: String = "file"): String {
        context.contentResolver.query(uri, arrayOf(OpenableColumns.DISPLAY_NAME), null, null, null)?.use { c ->
            if (c.moveToFirst()) {
                val i = c.getColumnIndex(OpenableColumns.DISPLAY_NAME)
                if (i >= 0) c.getString(i)?.let { return it }
            }
        }
        return uri.lastPathSegment?.substringAfterLast('/') ?: fallback
    }

    /** Copy a picked document into the import cache; returns the local file. */
    fun importToCache(context: Context, uri: Uri): File {
        val dir = File(context.cacheDir, "import").apply { mkdirs() }
        val name = IncomingFile.plainName(displayName(context, uri), "file")
        val out = File(dir, name)
        val input = context.contentResolver.openInputStream(uri) ?: throw IllegalStateException("cannot read $name")
        IncomingFile.copyCapped(input, out, IncomingFile.MAX_FILE)
        return out
    }

    /** A scratch path for Python to write into before the bytes are copied to the user's document. */
    fun exportScratch(context: Context, name: String): File {
        val dir = File(context.cacheDir, "export").apply { mkdirs() }
        return File(dir, name)
    }

    fun copyToDocument(context: Context, file: File, uri: Uri) {
        context.contentResolver.openOutputStream(uri, "wt")?.use { out -> file.inputStream().use { it.copyTo(out) } }
            ?: throw IllegalStateException("cannot write to the chosen document")
    }

    /** Share a file from the app's data folders through the FileProvider declared in the manifest. */
    fun share(context: Context, file: File, mime: String = "application/octet-stream") {
        val uri = FileProvider.getUriForFile(context, context.packageName + ".files", file)
        val intent = Intent(Intent.ACTION_SEND).apply {
            type = mime
            putExtra(Intent.EXTRA_STREAM, uri)
            putExtra(Intent.EXTRA_SUBJECT, file.name)
            addFlags(Intent.FLAG_GRANT_READ_URI_PERMISSION)
        }
        // the app itself takes .walkie files; sharing one to itself would only make a copy of the radio
        val self = arrayOf(ComponentName(context, MainActivity::class.java))
        context.startActivity(Intent.createChooser(intent, "Share ${file.name}").putExtra(Intent.EXTRA_EXCLUDE_COMPONENTS, self)
            .addFlags(Intent.FLAG_ACTIVITY_NEW_TASK))
    }

    // ---------------------------------------------------------------- received files (VIEW / SEND)
    /**
     * True when a received URI may be read at all: `content://` only, never the app's own FileProvider: refused by
     * name ([IncomingFile.isOwnProvider]) and, whatever the name, when the package manager says this app serves the
     * authority (refused too when that question fails).
     */
    fun receivable(context: Context, uri: Uri): Boolean {
        if (!IncomingFile.acceptsScheme(uri.scheme) || IncomingFile.isOwnProvider(uri.authority, context.packageName)) return false
        val authority = uri.authority ?: return false
        return try {
            val pm = context.packageManager
            val provider = if (Build.VERSION.SDK_INT >= 33) pm.resolveContentProvider(authority, PackageManager.ComponentInfoFlags.of(0))
                else @Suppress("DEPRECATION") pm.resolveContentProvider(authority, 0)
            provider?.packageName != context.packageName
        } catch (e: Exception) {
            false
        }
    }

    /**
     * Copy a received `.walkie` or `.walkieplan` (a `content://` URI from another app) into a fresh folder under `cacheDir/received/`,
     * at most [IncomingFile.MAX_WALKIE] bytes; returns the local file. The caller deletes its folder when done.
     */
    fun receiveToCache(context: Context, uri: Uri, kind: IncomingFile.Kind = IncomingFile.Kind.RADIO): File {
        require(receivable(context, uri)) { "refusing ${uri.scheme} URI from ${uri.authority}" }
        val parent = File(context.cacheDir, RECEIVED).apply { mkdirs() }
        // a fresh folder per receive (java.nio's createTempDirectory needs API 26), so two files of one name never meet
        val dir = generateSequence { File(parent, "r" + java.util.UUID.randomUUID().toString().take(12)) }.first { it.mkdir() }
        val out = File(dir, IncomingFile.cacheName(displayName(context, uri, ""), kind))
        val input = context.contentResolver.openInputStream(uri) ?: throw IllegalStateException("cannot read the received file")
        try {
            IncomingFile.copyCapped(input, out, IncomingFile.MAX_WALKIE)
        } catch (e: Exception) {
            dir.deleteRecursively()
            throw e
        }
        return out
    }

    private const val RECEIVED = "received"

    /**
     * Remove what earlier runs left in the cache: received, picked and found copies. Called once per process, off the
     * main thread ([MainActivity] waits for it before copying a received file).
     */
    fun sweepCache(context: Context) {
        listOf(RECEIVED, "import", "saved").forEach { File(context.cacheDir, it).deleteRecursively() }
    }

    // ---------------------------------------------------------------- "Find saved radios" folder (spec 5.13)
    private const val PREFS = "files"
    private const val TREE_KEY = "saved_tree"
    /** Nothing a radio produces is bigger (`core/scan.py` MAX_FILE). */
    const val MAX_SAVED = 8L * 1024 * 1024
    /** Folders below the chosen one that are searched (`core/scan.py` MAX_DEPTH). */
    private const val MAX_DEPTH = 4

    /** The Download folder, as the folder picker's first suggestion (Android may still ask for a folder inside it). */
    fun downloadsUri(): Uri = DocumentsContract.buildDocumentUri("com.android.externalstorage.documents", "primary:Download")

    /** Keep read access to the folder the user picked, across restarts, and remember it. */
    fun keepTree(context: Context, tree: Uri) {
        val resolver = context.contentResolver
        savedTree(context)?.takeIf { it != tree }?.let { old ->
            try { resolver.releasePersistableUriPermission(old, Intent.FLAG_GRANT_READ_URI_PERMISSION) } catch (_: SecurityException) { }
        }
        resolver.takePersistableUriPermission(tree, Intent.FLAG_GRANT_READ_URI_PERMISSION)
        context.getSharedPreferences(PREFS, Context.MODE_PRIVATE).edit().putString(TREE_KEY, tree.toString()).apply()
    }

    /** Forget the remembered folder (its grant was revoked); the screen offers "Choose a folder" again. */
    fun forgetTree(context: Context) {
        context.getSharedPreferences(PREFS, Context.MODE_PRIVATE).edit().remove(TREE_KEY).apply()
    }

    /** The remembered folder while its grant is still held, else null (the picker is offered again). */
    fun savedTree(context: Context): Uri? {
        val text = context.getSharedPreferences(PREFS, Context.MODE_PRIVATE).getString(TREE_KEY, null) ?: return null
        val uri = Uri.parse(text)
        return uri.takeIf { u -> context.contentResolver.persistedUriPermissions.any { it.uri == u && it.isReadPermission } }
    }

    /** The folder's name as the system shows it ("Download", "Radios"). */
    fun treeName(context: Context, tree: Uri): String {
        val doc = DocumentsContract.buildDocumentUriUsingTree(tree, DocumentsContract.getTreeDocumentId(tree))
        return displayName(context, doc, DocumentsContract.getTreeDocumentId(tree).substringAfterLast(':').substringAfterLast('/'))
    }

    /**
     * Copy every `.walkie`, and every `.bin` that has its `.json` sidecar next to it, under [tree] (and up to four
     * folders below) into `cacheDir/saved/`, skipping files over 8 MB (a size the provider does not report is checked
     * by the capped copy). Python describes the copies (`describe_saved`); a `.bin` and its sidecar land in the same
     * folder with the same names. Runs on IO. A revoked grant throws [SecurityException] for the caller to handle.
     */
    fun walkWalkieFiles(context: Context, tree: Uri): List<File> {
        val root = File(context.cacheDir, "saved").apply { deleteRecursively(); mkdirs() }
        val out = mutableListOf<File>()
        var folderIndex = 0
        fun walk(docId: String, depth: Int) {
            val children = DocumentsContract.buildChildDocumentsUriUsingTree(tree, docId)
            val cols = arrayOf(DocumentsContract.Document.COLUMN_DOCUMENT_ID, DocumentsContract.Document.COLUMN_DISPLAY_NAME,
                DocumentsContract.Document.COLUMN_MIME_TYPE, DocumentsContract.Document.COLUMN_SIZE)
            data class Doc(val id: String, val name: String, val dir: Boolean, val size: Long?)
            val docs = mutableListOf<Doc>()
            context.contentResolver.query(children, cols, null, null, null)?.use { c ->
                while (c.moveToNext()) {
                    val mime = c.getString(2).orEmpty()
                    docs += Doc(c.getString(0), c.getString(1).orEmpty(), mime == DocumentsContract.Document.MIME_TYPE_DIR,
                        if (c.isNull(3)) null else c.getLong(3))
                }
            }
            val here = File(root, (folderIndex++).toString())
            val byName = docs.filter { !it.dir }.associateBy { it.name.lowercase() }
            for (d in docs.filter { !it.dir }.sortedBy { it.name.lowercase() }) {
                if ((d.size ?: 0L) > MAX_SAVED) continue
                val lower = d.name.lowercase()
                val pair = when {
                    lower.endsWith(".walkie") -> listOf(d)
                    lower.endsWith(".bin") -> byName[lower.removeSuffix(".bin") + ".json"]?.takeIf { (it.size ?: 0L) <= MAX_SAVED }?.let { listOf(d, it) }
                    else -> null
                } ?: continue
                try {
                    here.mkdirs()
                    pair.forEach { p ->
                        val target = File(here, safe(p.name))
                        val input = context.contentResolver.openInputStream(DocumentsContract.buildDocumentUriUsingTree(tree, p.id))
                            ?: throw IllegalStateException("cannot read ${p.name}")
                        IncomingFile.copyCapped(input, target, MAX_SAVED)
                    }
                    out += File(here, safe(d.name))
                } catch (e: SecurityException) {
                    throw e
                } catch (_: Exception) {
                    // a file that cannot be read is not a saved radio; the rest are still listed
                }
            }
            if (depth < MAX_DEPTH) docs.filter { it.dir }.sortedBy { it.name.lowercase() }.forEach { walk(it.id, depth + 1) }
        }
        walk(DocumentsContract.getTreeDocumentId(tree), 0)
        return out
    }

    private fun safe(name: String): String = IncomingFile.plainName(name, "file")

    /** The MIME type of a shared radio (`.walkie`), also used by the intent filter that opens one. */
    const val WALKIE_MIME = "application/x-walkie-radio"

    /** The MIME type of a shared channel plan (`.walkieplan`). */
    const val PLAN_MIME = "application/x-walkie-plan"

    fun mimeFor(name: String): String = when (name.substringAfterLast('.', "").lowercase()) {
        "walkie" -> WALKIE_MIME
        "walkieplan" -> PLAN_MIME
        "csv" -> "text/csv"
        "json" -> "application/json"
        "log", "txt" -> "text/plain"
        else -> "application/octet-stream"
    }
}
