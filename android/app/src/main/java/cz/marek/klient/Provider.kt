package cz.marek.klient

import android.content.res.AssetFileDescriptor
import android.database.Cursor
import android.database.MatrixCursor
import android.graphics.Point
import android.os.CancellationSignal
import android.os.Handler
import android.os.HandlerThread
import android.os.ParcelFileDescriptor
import android.provider.DocumentsContract
import android.provider.DocumentsContract.Document
import android.provider.DocumentsContract.Root
import android.provider.DocumentsProvider
import java.io.File
import java.io.FileNotFoundException

/** Cloud ve výběru souborů Androidu: ostatní aplikace z něj můžou otevírat a ukládat do něj. Se zapnutým zámkem aplikace je schovaný. */
class Provider : DocumentsProvider() {
    private val auth get() = context!!.packageName + ".dokumenty"
    private val roots = arrayOf(Root.COLUMN_ROOT_ID, Root.COLUMN_DOCUMENT_ID, Root.COLUMN_TITLE, Root.COLUMN_SUMMARY, Root.COLUMN_ICON, Root.COLUMN_FLAGS, Root.COLUMN_AVAILABLE_BYTES)
    private val docs = arrayOf(Document.COLUMN_DOCUMENT_ID, Document.COLUMN_DISPLAY_NAME, Document.COLUMN_MIME_TYPE, Document.COLUMN_SIZE, Document.COLUMN_LAST_MODIFIED, Document.COLUMN_FLAGS)
    private val handler by lazy { Handler(HandlerThread("dokumenty").apply { start() }.looper) }

    override fun onCreate() = true
    /** Poskytovatel vzniká dřív než aplikace, data jsou ale až po ní. */
    private fun ready() = runCatching { Cloud.now.logged() && !App.prefs.bool("zamek", false) }.getOrDefault(false)
    private fun need() { if (!ready()) throw FileNotFoundException("Nepřihlášeno nebo zamčeno") }

    override fun queryRoots(projection: Array<String>?): Cursor = MatrixCursor(projection ?: roots).apply {
        if (ready()) newRow().add(Root.COLUMN_ROOT_ID, "cloud").add(Root.COLUMN_DOCUMENT_ID, Cloud.now.root).add(Root.COLUMN_TITLE, context!!.getString(R.string.app_name)).add(Root.COLUMN_SUMMARY, App.prefs.str("kvota").substringBefore('\n'))
            .add(Root.COLUMN_ICON, R.mipmap.ic_launcher).add(Root.COLUMN_FLAGS, Root.FLAG_SUPPORTS_CREATE or Root.FLAG_SUPPORTS_SEARCH or Root.FLAG_SUPPORTS_RECENTS or Root.FLAG_SUPPORTS_IS_CHILD)
            .add(Root.COLUMN_AVAILABLE_BYTES, App.prefs.str("kvota").split('\n').let { if (it.size == 3) it[2].toLong() - it[1].toLong() else null })
    }

    private fun MatrixCursor.add(i: Item) {
        val dir = i.dir
        newRow().add(Document.COLUMN_DOCUMENT_ID, i.id).add(Document.COLUMN_DISPLAY_NAME, i.name).add(Document.COLUMN_MIME_TYPE, if (dir) Document.MIME_TYPE_DIR else Core.mime(i.name)).add(Document.COLUMN_SIZE, if (dir) null else i.size).add(Document.COLUMN_LAST_MODIFIED, i.modified)
            .add(Document.COLUMN_FLAGS, Document.FLAG_SUPPORTS_DELETE or Document.FLAG_SUPPORTS_RENAME or if (dir) Document.FLAG_DIR_SUPPORTS_CREATE else Document.FLAG_SUPPORTS_WRITE or if (i.media) Document.FLAG_SUPPORTS_THUMBNAIL else 0)
    }
    private fun item(id: String): Item = if (id == Cloud.now.root) Item(id, "", Cloud.now.title, true) else Db.get(id) ?: throw FileNotFoundException(id)

    override fun queryDocument(id: String, projection: Array<String>?): Cursor { need(); return MatrixCursor(projection ?: docs).apply { add(item(id)) } }
    override fun queryChildDocuments(parent: String, projection: Array<String>?, sort: String?): Cursor {
        need()
        val u = DocumentsContract.buildChildDocumentsUri(auth, parent)
        // hned se ukáže index, čerstvý stav se dotáhne a seznam se překreslí
        App.scope.launchQuiet { val old = Db.children(parent); Sync.folder(parent); if (Db.children(parent) != old) context!!.contentResolver.notifyChange(u, null) }
        return MatrixCursor(projection ?: docs).apply { Core.sort(Db.children(parent), "name").forEach { add(it) }; setNotificationUri(context!!.contentResolver, u) }
    }
    override fun querySearchDocuments(root: String, q: String, projection: Array<String>?): Cursor { need(); return MatrixCursor(projection ?: docs).apply { Db.search(q).forEach { add(it) } } }
    override fun queryRecentDocuments(root: String, projection: Array<String>?): Cursor { need(); return MatrixCursor(projection ?: docs).apply { Db.recent(64).forEach { add(it) } } }
    override fun isChildDocument(parent: String, id: String) = parent == Cloud.now.root || Db.path(id).any { it.id == parent }

    private fun <T> net(f: () -> T): T = try { f() } catch (e: java.io.IOException) { throw FileNotFoundException(e.message) }

    override fun openDocument(id: String, mode: String, signal: CancellationSignal?): ParcelFileDescriptor {
        need()
        val i = item(id)
        val m = ParcelFileDescriptor.parseMode(mode)
        if ('w' !in mode) return ParcelFileDescriptor.open(Files.local(i) ?: net { Files.prepare(i) }, m)
        val f = File(context!!.cacheDir, "zapis/${System.nanoTime()}").also { it.parentFile?.mkdirs() }
        if ('t' in mode || mode == "w") f.createNewFile() else net { Files.prepare(i) }.copyTo(f)
        return ParcelFileDescriptor.open(f, m or ParcelFileDescriptor.MODE_CREATE, handler) { e -> if (e == null) Files.writeBack(i, f); f.delete() }
    }
    override fun openDocumentThumbnail(id: String, size: Point, signal: CancellationSignal?): AssetFileDescriptor {
        need()
        val f = File(context!!.cacheDir, "nahled/${id.hashCode()}").also { it.parentFile?.mkdirs() }
        if (!f.exists()) net {
            Net.http.newCall(Cloud.now.thumb(id, 400, true)).execute().use { r -> val n = Cloud.now.thumbNext(r); (if (n == null) r else Net.http.newCall(n).execute()).use { x -> if (!x.isSuccessful || x.header("Content-Type")?.contains("json") == true) throw FileNotFoundException(); f.writeBytes(x.body!!.bytes()) } }
        }
        return AssetFileDescriptor(ParcelFileDescriptor.open(f, ParcelFileDescriptor.MODE_READ_ONLY), 0, AssetFileDescriptor.UNKNOWN_LENGTH)
    }

    override fun createDocument(parent: String, mime: String, name: String): String {
        need()
        val used = Db.children(parent).map { it.name }.toSet()
        val n = Core.freeName(Core.safeName(name, Cloud.now.id == "od"), used)
        val i = net { if (mime == Document.MIME_TYPE_DIR) Cloud.now.mkdir(parent, n) else Cloud.now.upload(parent, n, Source(0, System.currentTimeMillis()) { ByteArray(0).inputStream() }, false) {} }
        Db.put(listOf(i))
        return i.id
    }
    override fun deleteDocument(id: String) { need(); net { Cloud.now.delete(item(id)) }; Db.drop(listOf(id)) }
    override fun renameDocument(id: String, name: String): String { need(); val i = net { Cloud.now.rename(item(id), Core.safeName(name, Cloud.now.id == "od")) }; Db.put(listOf(i)); return i.id }
}
