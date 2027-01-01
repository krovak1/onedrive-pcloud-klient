package cz.marek.klient

import android.Manifest
import android.content.ContentUris
import android.content.Context
import android.content.pm.PackageManager
import android.net.Uri
import android.os.Build
import android.os.Environment
import android.provider.MediaStore
import android.util.Log
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.setValue
import androidx.core.app.NotificationManagerCompat
import androidx.work.*
import java.io.File
import java.io.IOException
import java.io.InputStream
import java.util.concurrent.TimeUnit
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.launch
import kotlinx.coroutines.withContext
import org.json.JSONArray
import org.json.JSONObject

/** Soubor v telefonu: fotka nebo video z galerie telefonu (id > 0), nebo soubor podle cesty. */
class Media(val id: Long, val video: Boolean, val name: String, val bucket: String, val folder: String, val size: Long, val taken: Long, val modified: Long, val path: String = "", /** podsložka uvnitř zvolené složky */ val sub: String = "") {
    val key get() = if (path.isNotEmpty()) "s$path:$size:$modified" else (if (video) "v" else "f") + "$id:$size"
    val uri: Uri get() = ContentUris.withAppendedId(if (video) MediaStore.Video.Media.EXTERNAL_CONTENT_URI else MediaStore.Images.Media.EXTERNAL_CONTENT_URI, id)
}

/** Co se má samo nahrávat: odkud, jaké typy, kam. */
data class Rule(
    val id: String, val name: String, val on: Boolean = true,
    /** true = fotky a videa z galerie telefonu, false = jakékoli soubory ze složek */
    val media: Boolean = true,
    /** Označení složek galerie, u souborů cesty. Prázdné u fotek = fotoaparát. */
    val from: Set<String> = emptySet(), val deep: Boolean = true,
    /** Typy souborů; prázdné = všechny. */
    val kinds: Set<Int> = setOf(Core.PHOTO, Core.RAW, Core.VIDEO),
    /** Jen tyto přípony / tyto vynechat. */
    val only: String = "", val skip: String = "", val maxMb: Int = 0, val target: String, val by: String = "ym", val since: Long = 0, val wifi: Boolean = true,
) {
    fun json(): JSONObject = JSONObject().put("id", id).put("name", name).put("on", on).put("media", media).put("from", JSONArray(from.toList())).put("deep", deep).put("kinds", JSONArray(kinds.toList())).put("only", only).put("skip", skip).put("maxMb", maxMb).put("target", target).put("by", by).put("since", since).put("wifi", wifi)

    /** Vyhovuje soubor typem, příponou, velikostí a datem? */
    fun wants(name: String, size: Long, taken: Long): Boolean {
        val e = Core.ext(name)
        val o = Core.exts(only)
        return size > 0 && taken >= since && (maxMb == 0 || size <= maxMb * 1_048_576L) && e !in Core.exts(skip) && (if (o.isNotEmpty()) e in o else kinds.isEmpty() || Core.type(name) in kinds)
    }

    companion object {
        fun of(o: JSONObject) = Rule(o.getString("id"), o.optString("name"), o.optBoolean("on", true), o.optBoolean("media", true), o.optJSONArray("from").let { a -> (0 until (a?.length() ?: 0)).map { a!!.getString(it) }.toSet() }, o.optBoolean("deep", true),
            o.optJSONArray("kinds").let { a -> (0 until (a?.length() ?: 0)).map { a!!.getInt(it) }.toSet() }, o.optString("only"), o.optString("skip"), o.optInt("maxMb"), o.getString("target"), o.optString("by", "ym"), o.optLong("since"), o.optBoolean("wifi", true))
    }
}

/**
 * Automatické nahrávání z telefonu podle pravidel. V telefonu se nic nemaže. Co už v cloudu je (třeba z oficiální aplikace), pozná podle otisku a nenahrává znovu.
 * Za zálohovaný se soubor počítá, až když jeho otisk v cloudu souhlasí s telefonem.
 */
internal fun List<Rule>.wifiOnly() = none { it.on && !it.wifi }
internal fun Rule.canUpload(metered: Boolean) = on && (!metered || !wifi)
internal fun backupPolicy(auto: Boolean, changed: Boolean) =
    if (auto && !changed) ExistingWorkPolicy.KEEP else ExistingWorkPolicy.REPLACE

object Backup {
    data class State(val running: Boolean = false, val total: Int = 0, val done: Int = 0, val name: String = "", val part: Float = 0f)
    var state by mutableStateOf(State())

    val on: Boolean get() = App.prefs.live { bool("zaloha", false) }
    /** Výchozí složka fotek v cloudu. */
    val home: String get() = if (Cloud.now.id == "od") "Obrázky/Z fotoaparátu" else "Data/Obrázky/Z fotoaparátu"

    fun rules(): List<Rule> = App.prefs.str("pravidla").let { s -> if (s.isEmpty()) listOf(Rule("fotky", "Fotky a videa", target = home)) else runCatching { JSONArray(s).objects().map { Rule.of(it) } }.getOrDefault(emptyList()) }
    fun liveRules() = App.prefs.live { str("pravidla") }.let { rules() }
    fun save(r: Rule) { val l = rules(); store(if (l.any { it.id == r.id }) l.map { if (it.id == r.id) r else it } else l + r) }
    fun remove(id: String) = store(rules().filter { it.id != id })
    private fun store(l: List<Rule>) { App.prefs.put("pravidla", JSONArray(l.map { it.json() }).toString()); forgetDirs(); App.scope.launch { reschedule() } }

    fun permissions(): Array<String> = when {
        Build.VERSION.SDK_INT >= 34 -> arrayOf(Manifest.permission.READ_MEDIA_IMAGES, Manifest.permission.READ_MEDIA_VIDEO, Manifest.permission.READ_MEDIA_VISUAL_USER_SELECTED, Manifest.permission.ACCESS_MEDIA_LOCATION)
        Build.VERSION.SDK_INT >= 33 -> arrayOf(Manifest.permission.READ_MEDIA_IMAGES, Manifest.permission.READ_MEDIA_VIDEO, Manifest.permission.ACCESS_MEDIA_LOCATION)
        Build.VERSION.SDK_INT >= 30 -> arrayOf(Manifest.permission.READ_EXTERNAL_STORAGE, Manifest.permission.ACCESS_MEDIA_LOCATION)
        Build.VERSION.SDK_INT == 29 -> arrayOf(Manifest.permission.READ_EXTERNAL_STORAGE, Manifest.permission.WRITE_EXTERNAL_STORAGE, Manifest.permission.ACCESS_MEDIA_LOCATION)
        else -> arrayOf(Manifest.permission.READ_EXTERNAL_STORAGE, Manifest.permission.WRITE_EXTERNAL_STORAGE)
    }
    private fun has(p: String) = App.ctx.checkSelfPermission(p) == PackageManager.PERMISSION_GRANTED
    private fun canRead(video: Boolean) = if (Build.VERSION.SDK_INT < 33)
        has(Manifest.permission.READ_EXTERNAL_STORAGE)
    else has(if (video) Manifest.permission.READ_MEDIA_VIDEO else Manifest.permission.READ_MEDIA_IMAGES)
    fun allowed() = canRead(false) || canRead(true)
    /** Android 14: uživatel povolil jen vybrané fotky, takže záloha ostatní nevidí. */
    fun partial() = Build.VERSION.SDK_INT >= 34 && !allowed() && has(Manifest.permission.READ_MEDIA_VISUAL_USER_SELECTED)
    /** Jiné soubory než fotky pustí Android 11 a novější jen se zvláštním povolením přístupu ke všem souborům. */
    fun filesAllowed() = if (Build.VERSION.SDK_INT >= 30) Environment.isExternalStorageManager() else has(Manifest.permission.READ_EXTERNAL_STORAGE)

    fun phone(): List<Media> {
        if (!allowed()) return emptyList()
        val out = ArrayList<Media>()
        for (video in listOf(false, true)) {
            if (!canRead(video)) continue
            val u = if (video) MediaStore.Video.Media.EXTERNAL_CONTENT_URI else MediaStore.Images.Media.EXTERNAL_CONTENT_URI
            val cols = arrayOf("_id", "_display_name", "bucket_id", "bucket_display_name", "_size", "datetaken", "date_modified", "date_added")
            App.ctx.contentResolver.query(u, cols, null, null, "date_added DESC")?.use { c ->
                while (c.moveToNext()) {
                    val name = c.getString(1) ?: continue
                    val size = c.getLong(4)
                    if (size <= 0) continue
                    val mod = c.getLong(6) * 1000
                    val taken = Core.taken(name, c.getLong(5), mod.takeIf { it > 0 } ?: (c.getLong(7) * 1000))
                    out += Media(c.getLong(0), video, name, c.getString(2).orEmpty(), c.getString(3) ?: "Telefon", size, taken, mod)
                }
            }
        }
        return out
    }

    /** Složky galerie v telefonu: označení, název, počet. */
    fun folders(l: List<Media> = phone()): List<Triple<String, String, Int>> = l.groupBy { it.bucket }.map { (b, x) -> Triple(b, x[0].folder, x.size) }.sortedWith(compareByDescending<Triple<String, String, Int>> { it.second == "Camera" }.thenByDescending { it.third })
    fun chosen(r: Rule, l: List<Media>): Set<String> = r.from.ifEmpty { folders(l).let { f -> (f.filter { it.second.equals("Camera", true) }.ifEmpty { f.take(1) }).map { it.first }.toSet() } }

    @Suppress("DEPRECATION") val storage: File get() = Environment.getExternalStorageDirectory()
    /** Soubory ze složek podle cesty. Vybraná podsložka vybrané složky se nepočítá dvakrát; skryté a dočasné soubory se vynechají. */
    fun walk(r: Rule): List<Media> {
        val out = LinkedHashMap<String, Media>()
        for (root in r.from.map { File(it) }) {
            fun go(d: File, sub: String, depth: Int) {
                for (f in d.listFiles().orEmpty()) {
                    if (f.name.startsWith(".") || depth > 40) continue
                    if (f.isDirectory) { if (r.deep) go(f, (if (sub.isEmpty()) "" else "$sub/") + f.name, depth + 1) }
                    else if (f.path !in out && Core.ext(f.name) !in Core.TEMP) out[f.path] = Media(0, false, f.name, root.path, root.name, f.length(), f.lastModified(), f.lastModified(), f.path, if (r.from.size > 1) root.name + (if (sub.isEmpty()) "" else "/$sub") else sub)
                }
            }
            go(root, "", 0)
        }
        return out.values.toList()
    }

    /** Všechno, co pravidlo zahrnuje, i už nahrané. */
    fun matches(r: Rule, gallery: List<Media>): List<Media> = (if (r.media) chosen(r, gallery).let { sel -> gallery.filter { it.bucket in sel } } else if (filesAllowed()) walk(r) else emptyList()).filter { r.wants(it.name, it.size, it.taken) }

    /** Co čeká na nahrání, s pravidlem, podle kterého se nahraje. Soubor ve více pravidlech patří prvnímu. */
    fun missing(metered: Boolean = false): List<Pair<Media, Rule>> {
        val rules = rules().filter { it.canUpload(metered) }
        val gallery = if (rules.any { it.media }) phone() else emptyList()
        val have = Db.backedUp(); val seen = HashSet<String>()
        return rules.flatMap { r -> matches(r, gallery).filter { it.key !in have && seen.add(it.key) }.sortedByDescending { it.taken }.map { it to r } }
    }
    fun metered() = App.ctx.getSystemService(android.net.ConnectivityManager::class.java).isActiveNetworkMetered

    fun open(m: Media): InputStream {
        if (m.path.isNotEmpty()) return File(m.path).inputStream()
        // bez tohohle Android z fotky vystřihne místo pořízení
        val u = if (Build.VERSION.SDK_INT >= 29 && has(Manifest.permission.ACCESS_MEDIA_LOCATION)) MediaStore.setRequireOriginal(m.uri) else m.uri
        return App.ctx.contentResolver.openInputStream(u) ?: throw CloudError("Soubor nejde přečíst.")
    }

    // ---------------------------------------------------------------- plánování
    private val man get() = WorkManager.getInstance(App.ctx)
    private fun limits(auto: Boolean) = Constraints.Builder().setRequiredNetworkType(if (rules().wifiOnly()) NetworkType.UNMETERED else NetworkType.CONNECTED).setRequiresCharging(auto && App.prefs.bool("zaloha_nabijeni", false))

    fun plan() { runCatching {
        if (!App.prefs.bool("zaloha", false)) return stop()
        // hned po vyfocení; čeká se chvíli, ať se nahraje celá série najednou
        val c = Constraints.Builder().addContentUriTrigger(MediaStore.Images.Media.EXTERNAL_CONTENT_URI, true).addContentUriTrigger(MediaStore.Video.Media.EXTERNAL_CONTENT_URI, true)
            .apply { if (rules().any { it.on && !it.media }) addContentUriTrigger(MediaStore.Files.getContentUri("external"), true) }
            .setTriggerContentUpdateDelay(10, TimeUnit.SECONDS).setTriggerContentMaxDelay(2, TimeUnit.MINUTES).build()
        man.enqueueUniqueWork("fotak", ExistingWorkPolicy.KEEP, OneTimeWorkRequestBuilder<Shot>().setConstraints(c).build())
        man.enqueueUniquePeriodicWork("zaloha_denne", ExistingPeriodicWorkPolicy.UPDATE, PeriodicWorkRequestBuilder<BackupWork>(6, TimeUnit.HOURS).setConstraints(limits(true).build()).build())
    }.onFailure { Log.w(App.TAG, "plán zálohy", it) } }
    fun reschedule() {
        plan()
        if (App.prefs.bool("zaloha", false)) now(auto = true, changed = true)
    }
    fun now(auto: Boolean = false, changed: Boolean = false) { runCatching { man.enqueueUniqueWork("zaloha", backupPolicy(auto, changed), OneTimeWorkRequestBuilder<BackupWork>().setConstraints(limits(auto).build()).setBackoffCriteria(BackoffPolicy.EXPONENTIAL, 30, TimeUnit.SECONDS).build()) } }
    fun stop() { for (n in listOf("fotak", "zaloha", "zaloha_denne")) man.cancelUniqueWork(n) }

    // ---------------------------------------------------------------- jedna fotka
    private val dirs = java.util.concurrent.ConcurrentHashMap<String, String>()
    fun forgetDirs() = dirs.clear()
    fun dir(path: String): String {
        dirs[path]?.let { return it }
        var id = Cloud.now.root; var cur = ""
        for (p in path.split('/').filter { it.isNotEmpty() }) {
            cur += "/$p"
            id = dirs[cur] ?: (Db.children(id).firstOrNull { it.dir && it.name.equals(p, true) } ?: Cloud.now.mkdir(id, p).also { Db.put(listOf(it)) }).id.also { dirs[cur] = it }
        }
        dirs[path] = id
        return id
    }

    /** Nahraje soubor a ověří ho. Vrací číslo v cloudu. */
    fun one(m: Media, r: Rule, progress: Progress): String {
        val cloud = Cloud.now
        var size = 0L
        val hash = open(m).use { s -> cloud.localHash(object : java.io.FilterInputStream(s) { override fun read(b: ByteArray, o: Int, l: Int) = super.read(b, o, l).also { if (it > 0) size += it } }) }
        val name = Core.safeName(m.name, cloud.id == "od")
        val path = Core.backupDir(r.target, r.by, m.taken).let { if (r.by == "strom" && m.sub.isNotEmpty()) "$it/" + m.sub.split('/').joinToString("/") { p -> Core.safeName(p, cloud.id == "od") } else it }
        // fotka se pozná kdekoli v cloudu, jiný soubor jen na svém místě, aby se složka zazálohovala celá
        val old = Db.same(name, size).firstOrNull { (r.media || Db.path(it.parent).joinToString("/") { p -> p.name }.equals(path.trim('/'), true)) && runCatching { cloud.remoteHash(it) }.getOrDefault("").equals(hash, true) }
        if (old != null) { Db.addBackup(Db.Saved(m.key, m.id, m.video, m.size, old.id, m.path)); return old.id }
        // změněný soubor nahradí svou dřívější zálohu (cloud si starší verzi nechá), cizí soubor stejného jména nikdy
        val before = if (m.path.isEmpty()) null else Db.savedAs(m.path)?.let { Db.get(it) }?.takeIf { it.name == name && Db.path(it.parent).joinToString("/") { p -> p.name }.equals(path.trim('/'), true) }
        val src = Source(size, m.modified.takeIf { it > 0 } ?: m.taken, m.taken) { open(m) }
        val i = try { cloud.upload(dir(path), name, src, before != null, progress) } catch (e: CloudError) {
            if (e.code != 404) throw e
            forgetDirs()                                   // cílovou složku mezitím někdo smazal
            Db.folder(cloud.root, cloud.children(cloud.root))
            cloud.upload(dir(path), name, src, before != null, progress)
        }
        val there = cloud.remoteHash(i)
        if (i.size != size || there.isNotEmpty() && !there.equals(hash, true)) { if (before == null) runCatching { cloud.delete(i) }; throw CloudError("${m.name}: soubor v cloudu nesouhlasí s telefonem, nahraje se znovu.") }
        Db.put(listOf(i.copy(taken = m.taken)))
        Db.addBackup(Db.Saved(m.key, m.id, m.video, m.size, i.id, m.path))
        return i.id
    }

    // ---------------------------------------------------------------- uvolnění místa
    /** Fotky, které jsou bezpečně v cloudu a dají se z telefonu smazat. Přítomnost v cloudu se ověřuje teď, ne podle starého seznamu. */
    fun removable(days: Int): List<Media> {
        val until = System.currentTimeMillis() - days * 86_400_000L
        val saved = Db.saved().associateBy { it.key }
        val l = phone().filter { it.key in saved && it.taken < until }
        val live = HashMap<String, Map<String, Long>>()
        val lost = ArrayList<String>()
        val ok = l.filter { m ->
            val s = saved.getValue(m.key)
            val i = Db.get(s.cloud)
            val there = if (i == null) null else live.getOrPut(i.parent) { Cloud.now.children(i.parent).associate { it.id to it.size } }[s.cloud]
            if (there == null) lost += m.key
            there != null && there == i!!.size && there > 0
        }
        if (lost.isNotEmpty()) Db.dropBackup(lost)                  // v cloudu už nejsou: nahrají se znovu
        return ok
    }
}

/** Telefon hlásí novou fotku. */
class Shot(c: Context, p: WorkerParameters) : CoroutineWorker(c, p) {
    override suspend fun doWork(): Result {
        Backup.now(true)
        // hlídání dalších fotek se smí naplánovat, až tahle práce skončí
        runCatching { WorkManager.getInstance(applicationContext).enqueue(OneTimeWorkRequestBuilder<Rearm>().setInitialDelay(5, TimeUnit.SECONDS).build()) }
        return Result.success()
    }
}
class Rearm(c: Context, p: WorkerParameters) : CoroutineWorker(c, p) { override suspend fun doWork(): Result { Backup.plan(); return Result.success() } }

class BackupWork(c: Context, p: WorkerParameters) : Long1(c, p) {
    override suspend fun getForegroundInfo() = Jobs.info(3, "Automatické nahrávání", "Připravuji…", "home", 0)
    override suspend fun doWork(): Result = withContext(Dispatchers.IO) {
        val p = App.prefs
        if (!p.bool("zaloha", false) || !Cloud.now.logged()) return@withContext Result.success()
        if (!lock.tryLock()) return@withContext Result.retry()
        var bad = ""; var errors = 0
        try {
            val rules = Backup.rules().filter { it.on }
            if (rules.any { it.media } && !Backup.allowed()) { p.put("zaloha_chyba", "Aplikace nesmí číst fotky v telefonu."); return@withContext Result.failure() }
            if (rules.any { !it.media } && !Backup.filesAllowed()) { p.put("zaloha_chyba", "Aplikace nesmí číst soubory v telefonu."); if (rules.none { it.media }) return@withContext Result.failure() }
            var l = Backup.missing(Backup.metered())
            if (l.isEmpty()) { p.put("zaloha_chyba", ""); p.put("zaloha_kdy", System.currentTimeMillis()); return@withContext Result.success() }
            App.ui { Backup.state = Backup.State(true, l.size, 0) }
            front(3, "Automatické nahrávání", Core.plural(l.size, "položka", "položky", "položek"), "home", 0)
            // index je potřeba, aby se poznalo, co už v cloudu je
            Sync.run()
            Backup.forgetDirs()
            val failed = HashSet<String>()
            var n = 0
            while (l.isNotEmpty()) {
                val total = n + l.size
                for ((m, r) in l) {
                    if (!r.canUpload(Backup.metered())) continue
                    if (isStopped || !p.bool("zaloha", false)) return@withContext Result.retry()
                    App.ui { Backup.state = Backup.State(true, total, n, m.name) }
                    Jobs.show(3, Jobs.note("prenosy", "Automatické nahrávání", "${n + 1} z $total", "home", 100 * n / total))
                    var last = 0L
                    try {
                        Backup.one(m, r) { b -> if (isStopped) throw Cancelled(); val t = System.currentTimeMillis(); if (t - last > 250) { last = t; App.ui { if (Backup.state.running) Backup.state = Backup.state.copy(part = b.toFloat() / m.size.coerceAtLeast(1)) } } }
                    } catch (e: CloudError) {
                        if (e.code == 401 || e.code == 507) throw e
                        failed += m.key; errors++; bad = e.message.orEmpty(); Log.w(App.TAG, "záloha ${m.name}", e)
                    } catch (e: SecurityException) { failed += m.key; errors++; bad = "${m.name} nejde přečíst." } catch (_: java.io.FileNotFoundException) { failed += m.key }          // mezitím smazaná
                    n++
                }
                l = Backup.missing(Backup.metered()).filter { it.first.key !in failed }           // co se mezitím vyfotilo
            }
            p.put("zaloha_kdy", System.currentTimeMillis())
            p.put("zaloha_chyba", if (errors > 0) Core.plural(errors, "položka se nenahrála", "položky se nenahrály", "položek se nenahrálo") + ". $bad" else "")
            if (errors > 0) Result.retry() else Result.success()
        } catch (_: Cancelled) { Result.retry() } catch (e: CloudError) {
            p.put("zaloha_chyba", e.message.orEmpty())
            Jobs.show(5, Jobs.note("potize", "Automatické nahrávání stojí", e.message.orEmpty(), "home"))
            Result.failure()
        } catch (e: IOException) { Log.i(App.TAG, "záloha počká: ${e.message}"); Result.retry() } finally {
            lock.unlock()
            App.ui { Backup.state = Backup.State() }
            NotificationManagerCompat.from(App.ctx).cancel(3)
        }
    }
    /** Zámek nemá majitele: práce smí pokračovat na jiném vlákně. */
    private object lock { private val b = java.util.concurrent.atomic.AtomicBoolean(); fun tryLock() = b.compareAndSet(false, true); fun unlock() = b.set(false) }
}
