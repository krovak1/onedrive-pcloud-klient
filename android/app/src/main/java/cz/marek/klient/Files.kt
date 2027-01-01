package cz.marek.klient

import android.content.ClipData
import android.content.ContentValues
import android.content.Context
import android.content.Intent
import android.net.Uri
import android.os.Build
import android.os.Environment
import android.provider.MediaStore
import android.provider.OpenableColumns
import kotlinx.coroutines.flow.MutableStateFlow
import kotlinx.coroutines.flow.asStateFlow
import androidx.core.content.FileProvider
import java.io.File
import java.io.IOException

/** Soubory v telefonu: offline kopie, otevírání v jiných aplikacích, ukládání do telefonu, fronta nahrávání. */
object Files {
    private val ctx get() = App.ctx
    private val offline get() = File(ctx.filesDir, "offline")
    private val open get() = File(ctx.filesDir, "otevrene")
    private val queue get() = File(ctx.filesDir, "fronta")
    /** Probíhající příprava souboru k otevření: název a podíl 0..1. */
    private val progress = MutableStateFlow<Pair<String, Float>?>(null)
    val opening = progress.asStateFlow()
    @Volatile var cancelOpen = false

    private fun safe(id: String) = id.replace(Regex("[^A-Za-z0-9._!-]"), "_")
    private fun offFile(i: Item) = File(offline, safe(i.id) + "/" + Core.safeName(i.name, true))
    /** Offline kopie, pokud je v telefonu a odpovídá verzi v cloudu (bez připojení platí i starší). */
    fun local(i: Item): File? = offFile(i).takeIf { it.exists() && Db.localHash(i.id) != null }
    /** Čím ukázat obrázek: offline kopie, nebo náhled z cloudu. */
    fun picture(i: Item, px: Int, crop: Boolean = true): Any = local(i) ?: App.thumb(i, px, crop)

    // ---------------------------------------------------------------- offline
    fun keep(l: List<Item>, on: Boolean) { l.forEach { Db.setOffline(it.id, on) }; if (on) Jobs.offline() else cleanOffline(); Msg.show(if (on) "Stahuje se do telefonu, půjde otevřít i bez připojení." else "Offline kopie se smazala, v cloudu soubor zůstává.") }

    /** Všechny soubory, které mají být offline: vybrané a obsah vybraných složek. */
    fun wanted(): List<Item> {
        val out = LinkedHashMap<String, Item>()
        val todo = ArrayDeque(Db.offlineItems())
        while (todo.isNotEmpty()) { val i = todo.removeFirst(); if (i.dir) Db.children(i.id).forEach { todo += it } else out[i.id] = i }
        return out.values.toList()
    }
    fun missing(): List<Item> { val have = Db.locals(); return wanted().filter { have[it.id] != it.hash || !offFile(it).exists() } }
    fun fetchOffline(i: Item, progress: Progress) {
        val f = offFile(i)
        f.parentFile?.listFiles()?.forEach { if (it != f && !it.name.endsWith(".part")) it.delete() }          // po přejmenování
        Net.download({ Cloud.now.url(i.id) }, f, i.size, progress)
        Db.setLocal(i.id, i.hash)
    }
    private fun cleanOffline() {
        val want = wanted().map { it.id }.toSet()
        Db.locals().keys.filter { it !in want }.forEach { File(offline, safe(it)).deleteRecursively(); Db.setLocal(it, null) }
    }
    fun offlineSize() = offline.walkBottomUp().filter { it.isFile }.sumOf { it.length() }

    fun afterSync() { cleanOffline(); if (missing().isNotEmpty()) Jobs.offline(); checkOpened() }
    fun clear() { offline.deleteRecursively(); open.deleteRecursively(); queue.deleteRecursively(); ctx.cacheDir.resolve("sdileni").deleteRecursively() }

    // ---------------------------------------------------------------- otevření v jiné aplikaci
    fun uri(f: File): Uri = FileProvider.getUriForFile(ctx, ctx.packageName + ".soubory", f)

    /** Připraví soubor k otevření. Kopie je oddělená od offline kopie, protože ji jiná aplikace smí změnit. */
    fun prepare(i: Item): File {
        val dir = File(open, safe(i.id))
        val f = File(dir, Core.safeName(i.name, true))
        val o = Db.opened().firstOrNull { it.id == i.id }
        if (f.exists() && o != null && (o.hash == i.hash || f.lastModified() != o.mtime)) return f            // stejná verze, nebo ještě nenahrané změny
        val keep = local(i)
        if (keep != null && Db.localHash(i.id) == i.hash) { dir.mkdirs(); keep.copyTo(f, true) }
        else fetch(i, f)
        Db.setOpened(Db.Opened(i.id, f.path, i.hash, f.lastModified(), f.length()))
        return f
    }
    private fun fetch(i: Item, f: File) {
        cancelOpen = false
        try { App.ui { progress.value = i.name to 0f }; Net.download({ Cloud.now.url(i.id) }, f, i.size) { n -> if (cancelOpen) throw Cancelled(); if (i.size > 0) App.ui { if (progress.value != null) progress.value = i.name to n.toFloat() / i.size } } } finally { App.ui { progress.value = null } }
    }

    fun openWith(c: Context, i: Item, edit: Boolean = false) = App.run {
        val f = prepare(i)
        Db.touch(i.id)
        val u = uri(f)
        val flags = Intent.FLAG_GRANT_READ_URI_PERMISSION or Intent.FLAG_GRANT_WRITE_URI_PERMISSION
        val it = Intent(if (edit) Intent.ACTION_EDIT else Intent.ACTION_VIEW).setDataAndType(u, Core.mime(i.name)).addFlags(flags)
        it.clipData = ClipData.newRawUri(i.name, u)
        App.ui { try { c.startActivity(Intent.createChooser(it, if (edit) "Upravit v aplikaci" else "Otevřít v aplikaci").addFlags(flags)) } catch (_: Exception) { Msg.show("V telefonu není aplikace, která ${i.name} otevře.") } }
    }

    fun share(c: Context, l: List<Item>) = App.run {
        val dir = ctx.cacheDir.resolve("sdileni").also { it.deleteRecursively() }
        val used = HashSet<String>()
        val uris = ArrayList(l.filter { !it.dir }.map { i -> val f = File(dir, Core.freeName(Core.safeName(i.name, true), used).also { used += it }); val k = local(i); if (k != null) { dir.mkdirs(); k.copyTo(f) } else fetch(i, f); uri(f) })
        if (uris.isEmpty()) return@run Msg.show("Složku pošlete jako odkaz.")
        val types = l.filter { !it.dir }.map { Core.mime(it.name) }.toSet()
        val type = if (types.size == 1) types.first() else types.map { it.substringBefore('/') }.toSet().singleOrNull()?.let { "$it/*" } ?: "*/*"
        val s = if (uris.size == 1) Intent(Intent.ACTION_SEND).putExtra(Intent.EXTRA_STREAM, uris[0]) else Intent(Intent.ACTION_SEND_MULTIPLE).putParcelableArrayListExtra(Intent.EXTRA_STREAM, uris)
        s.setType(type).addFlags(Intent.FLAG_GRANT_READ_URI_PERMISSION).clipData = ClipData.newRawUri("", uris[0]).apply { uris.drop(1).forEach { addItem(ClipData.Item(it)) } }
        App.ui { runCatching { c.startActivity(Intent.createChooser(s, "Odeslat")) } }
    }
    fun shareText(c: Context, t: String) { runCatching { c.startActivity(Intent.createChooser(Intent(Intent.ACTION_SEND).setType("text/plain").putExtra(Intent.EXTRA_TEXT, t), "Poslat odkaz")) } }

    /** Změnila jiná aplikace otevřený soubor? Nahraje novou verzi; když se mezitím změnil i v cloudu, uloží ji vedle jako konflikt. */
    fun checkOpened() {
        for (o in Db.opened()) {
            val f = File(o.path)
            if (!f.exists()) { Db.closeOpened(o.id); continue }
            if (f.lastModified() == o.mtime && f.length() == o.size) {
                if (System.currentTimeMillis() - f.lastModified().coerceAtLeast(o.mtime) > 14 * 86_400_000L && Db.jobs().none { it.src == f.path && it.state != Db.DONE }) { f.parentFile?.deleteRecursively(); Db.closeOpened(o.id) }
                continue
            }
            if (System.currentTimeMillis() - f.lastModified() < 1500 || f.length() == 0L) continue               // ještě se ukládá
            val i = Db.get(o.id) ?: continue
            val same = i.hash == o.hash
            enqueueCopy(f, if (same) i.name else Core.conflictName(i.name), i.parent, same)
            Db.setOpened(Db.Opened(o.id, o.path, i.hash, f.lastModified(), f.length()))
            Msg.show(if (same) "Změny v ${i.name} se nahrávají." else "${i.name} se změnil i v cloudu. Vaše verze se uloží vedle jako konflikt.")
        }
    }

    // ---------------------------------------------------------------- nahrávání
    private fun slot(name: String) = File(queue, "${System.nanoTime()}/" + Core.safeName(name, true)).also { it.parentFile?.mkdirs() }
    private fun enqueueCopy(f: File, name: String, parent: String, replace: Boolean) {
        val t = slot(name); f.copyTo(t, true); val m = f.lastModified()
        Db.addJob(true, name, t.path, parent, t.length(), m, m, replace); Jobs.start()
    }
    fun enqueue(f: File, name: String, parent: String) { val t = slot(name); if (!f.renameTo(t)) { f.copyTo(t, true); f.delete() }; val m = System.currentTimeMillis(); Db.addJob(true, name, t.path, parent, t.length(), m, m); Jobs.start() }
    fun writeBack(i: Item, f: File) = enqueueCopy(f, i.name, i.parent, true)

    /** Soubory z jiných aplikací. Povolení ke čtení platí jen chvíli, proto se nejdřív zkopírují do fronty; velké, na které není místo, se nahrají rovnou. */
    fun upload(uris: List<Uri>, parent: String) = App.run {
        if (uris.isEmpty()) return@run
        Msg.show("Nahrává se " + Core.plural(uris.size, "soubor", "soubory", "souborů") + ".")
        var bad = 0
        for (u in uris) try {
            var name = ""; var size = -1L; var mod = 0L
            ctx.contentResolver.query(u, null, null, null, null)?.use { c ->
                if (c.moveToFirst()) {
                    c.getColumnIndex(OpenableColumns.DISPLAY_NAME).takeIf { it >= 0 }?.let { name = c.getString(it).orEmpty() }
                    c.getColumnIndex(OpenableColumns.SIZE).takeIf { it >= 0 && !c.isNull(it) }?.let { size = c.getLong(it) }
                    c.getColumnIndex("last_modified").takeIf { it >= 0 }?.let { mod = c.getLong(it) }
                    if (mod == 0L) c.getColumnIndex("date_modified").takeIf { it >= 0 }?.let { mod = c.getLong(it) * 1000 }
                }
            }
            if (name.isEmpty()) name = u.lastPathSegment?.substringAfterLast('/') ?: "soubor"
            name = Core.safeName(name, Cloud.now.id == "od")
            if ('.' !in name) android.webkit.MimeTypeMap.getSingleton().getExtensionFromMimeType(ctx.contentResolver.getType(u))?.let { name += ".$it" }
            if (mod == 0L) mod = System.currentTimeMillis()
            val made = Core.takenFromName(name).takeIf { it in 1..mod } ?: mod
            if (size > ctx.filesDir.usableSpace - (500L shl 20)) { Db.addJob(true, name, "$u", parent, size, mod, made); continue }
            val t = slot(name)
            (ctx.contentResolver.openInputStream(u) ?: throw IOException("nejde přečíst")).use { s -> t.outputStream().use { s.copyTo(it) } }
            Db.addJob(true, name, t.path, parent, t.length(), mod, made)
        } catch (e: Exception) { android.util.Log.w(App.TAG, "nahrání $u", e); bad++ }
        Jobs.start()
        if (bad > 0) Msg.show(Core.plural(bad, "soubor nejde", "soubory nejdou", "souborů nejde") + " přečíst.")
    }

    // ---------------------------------------------------------------- uložení do telefonu
    fun toPhone(l: List<Item>) = App.run {
        fun add(i: Item, dir: String) { if (i.dir) { runCatching { Sync.folder(i.id) }; Db.children(i.id).forEach { add(it, "$dir/${Core.safeName(i.name, true)}") } } else Db.addJob(false, i.name, i.id, dir.trim('/'), i.size, i.modified, i.taken, hash = i.hash) }
        l.forEach { add(it, "") }
        Jobs.start()
        Msg.show("Stahuje se do složky Download/${ctx.getString(R.string.app_name)}.")
    }

    /** Hotový soubor přesune do veřejné složky Download. */
    fun publish(f: File, name: String, dir: String, modified: Long) {
        val rel = Environment.DIRECTORY_DOWNLOADS + "/" + ctx.getString(R.string.app_name) + if (dir.isEmpty()) "" else "/$dir"
        if (Build.VERSION.SDK_INT >= 29) {
            val v = ContentValues().apply { put(MediaStore.MediaColumns.DISPLAY_NAME, name); put(MediaStore.MediaColumns.MIME_TYPE, Core.mime(name)); put(MediaStore.MediaColumns.RELATIVE_PATH, rel); put(MediaStore.MediaColumns.IS_PENDING, 1); put(MediaStore.MediaColumns.DATE_MODIFIED, modified / 1000) }
            val r = ctx.contentResolver
            val u = r.insert(MediaStore.Downloads.EXTERNAL_CONTENT_URI, v) ?: throw IOException("Do složky Download nejde zapsat.")
            try { r.openOutputStream(u)!!.use { o -> f.inputStream().use { it.copyTo(o) } }; r.update(u, ContentValues().apply { put(MediaStore.MediaColumns.IS_PENDING, 0) }, null, null) } catch (e: Exception) { r.delete(u, null, null); throw e }
        } else {
            @Suppress("DEPRECATION") val d = File(Environment.getExternalStorageDirectory(), rel)
            if (!d.exists() && !d.mkdirs()) throw CloudError("Povolte aplikaci v nastavení telefonu přístup k úložišti.")
            val t = File(d, Core.freeName(name, d.list().orEmpty().toSet())); f.copyTo(t); t.setLastModified(modified)
            android.media.MediaScannerConnection.scanFile(ctx, arrayOf(t.path), null, null)
        }
        f.delete()
    }
}
