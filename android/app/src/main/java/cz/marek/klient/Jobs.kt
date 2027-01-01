package cz.marek.klient

import android.Manifest
import android.app.Notification
import android.app.PendingIntent
import android.content.Context
import android.content.Intent
import android.content.pm.PackageManager
import android.content.pm.ServiceInfo
import android.net.Uri
import android.os.Build
import android.util.Log
import androidx.compose.runtime.mutableStateMapOf
import androidx.core.app.NotificationCompat
import androidx.core.app.NotificationManagerCompat
import androidx.work.*
import java.io.File
import java.io.IOException
import java.time.LocalDate
import java.util.concurrent.TimeUnit
import kotlinx.coroutines.CancellationException
import kotlinx.coroutines.async
import kotlinx.coroutines.awaitAll
import kotlinx.coroutines.coroutineScope
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.withContext

/** Práce na pozadí: přenosy, offline kopie, zálohování a pravidelná obnova. */
object Jobs {
    /** Průběh běžících přenosů v bajtech. */
    val done = mutableStateMapOf<Long, Long>()
    private val dead = java.util.Collections.synchronizedSet(HashSet<Long>())
    private val man get() = WorkManager.getInstance(App.ctx)
    private fun net(wifi: Boolean) = Constraints.Builder().setRequiredNetworkType(if (wifi) NetworkType.UNMETERED else NetworkType.CONNECTED)
    fun free(): Boolean = App.ctx.getSystemService(android.os.PowerManager::class.java).isIgnoringBatteryOptimizations(App.ctx.packageName)

    fun plan() { runCatching {
        Db.requeue()
        man.enqueueUniquePeriodicWork("obnova", ExistingPeriodicWorkPolicy.UPDATE, PeriodicWorkRequestBuilder<Refresh>(3, TimeUnit.HOURS).setConstraints(net(false).build()).build())
        // Zruší stará omezení uložená WorkManagerem před aktualizací.
        val migrate = !App.prefs.bool("fronty_103", false)
        if (migrate) Backup.reschedule() else Backup.plan()
        if (Db.waitingJobs() > 0) start(migrate)
        if (migrate) App.prefs.put("fronty_103", true)
    }.onFailure { Log.w(App.TAG, "plán", it) } }

    fun start(changed: Boolean = false) { runCatching { man.enqueueUniqueWork("prenosy", if (changed) ExistingWorkPolicy.REPLACE else ExistingWorkPolicy.APPEND_OR_REPLACE, OneTimeWorkRequestBuilder<Transfer>().setConstraints(net(App.prefs.bool("prenosy_wifi", false)).build()).setBackoffCriteria(BackoffPolicy.EXPONENTIAL, 15, TimeUnit.SECONDS).build()) }.onFailure { Log.w(App.TAG, "přenosy", it) } }
    fun offline() { runCatching { man.enqueueUniqueWork("offline", ExistingWorkPolicy.KEEP, OneTimeWorkRequestBuilder<Offline>().setConstraints(net(App.prefs.bool("offline_wifi", false)).build()).build()) }.onFailure { Log.w(App.TAG, "offline", it) } }
    fun stop() { runCatching { man.cancelUniqueWork("prenosy"); man.cancelUniqueWork("offline"); Backup.stop() } }

    fun cancel(j: Job) { dead += j.id; Db.dropJob(j.id); if (j.up) cleanup(j) }
    fun retry(j: Job) { Db.state(j.id, Db.WAIT); start() }
    private fun cleanup(j: Job) { if (j.src.startsWith("/")) File(j.src).parentFile?.deleteRecursively() }

    /** Hlášení průběhu jde na obrazovku nejvýš pětkrát za vteřinu. */
    private fun meter(id: Long): Progress { var last = 0L; return { n -> if (id in dead) throw Cancelled(); val t = System.currentTimeMillis(); if (t - last > 200) { last = t; App.ui { done[id] = n } } } }

    fun work(j: Job) {
        try {
            if (j.up) {
                val src = if (j.src.startsWith("/")) File(j.src).let { f -> if (!f.exists()) throw CloudError("Soubor už v telefonu není."); Source(f.length(), j.modified, j.made) { f.inputStream() } }
                    else Source(j.size, j.modified, j.made) { App.ctx.contentResolver.openInputStream(Uri.parse(j.src)) ?: throw CloudError("Soubor už nejde přečíst.") }
                val i = Cloud.now.upload(j.target, j.name, src, j.replace, meter(j.id))
                Db.put(listOf(i))
                // vlastní úprava otevřeného souboru není cizí změna
                if (j.replace) Db.opened().firstOrNull { it.id == i.id }?.let { Db.setOpened(Db.Opened(it.id, it.path, i.hash, it.mtime, it.size)) }
                cleanup(j)
            } else {
                val t = File(App.ctx.cacheDir, "stahovani/${j.id}")
                Net.download({ Cloud.now.url(j.src) }, t, j.size, meter(j.id))
                Files.publish(t, j.name, j.target, j.modified)
            }
            Db.state(j.id, Db.DONE)
        } catch (_: Cancelled) {
        } catch (e: CloudError) { Db.state(j.id, Db.FAIL, e.message.orEmpty()) } catch (e: CancellationException) { Db.state(j.id, Db.WAIT); throw e } catch (e: IOException) { Db.state(j.id, Db.WAIT); throw e } catch (e: Exception) { Log.w(App.TAG, "přenos", e); Db.state(j.id, Db.FAIL, "${e.message}") } finally { App.ui { done.remove(j.id) }; dead -= j.id }
    }

    // ---------------------------------------------------------------- oznámení
    fun note(channel: String, title: String, text: String, page: String = "", percent: Int = -1): Notification {
        val p = PendingIntent.getActivity(App.ctx, page.hashCode(), Intent(App.ctx, MainActivity::class.java).putExtra("karta", page).addFlags(Intent.FLAG_ACTIVITY_SINGLE_TOP), PendingIntent.FLAG_UPDATE_CURRENT or PendingIntent.FLAG_IMMUTABLE)
        val b = NotificationCompat.Builder(App.ctx, channel).setSmallIcon(R.drawable.ic_oznameni).setColor(BRAND.toInt()).setContentTitle(title).setContentText(text).setContentIntent(p).setOnlyAlertOnce(true)
        if (percent >= 0) b.setProgress(100, percent, false).setOngoing(true) else b.setAutoCancel(true)
        return b.build()
    }
    fun show(id: Int, n: Notification) { if (Build.VERSION.SDK_INT < 33 || App.ctx.checkSelfPermission(Manifest.permission.POST_NOTIFICATIONS) == PackageManager.PERMISSION_GRANTED) runCatching { NotificationManagerCompat.from(App.ctx).notify(id, n) } }
    fun info(id: Int, title: String, text: String, page: String, percent: Int) = ForegroundInfo(id, note("prenosy", title, text, page, percent), if (Build.VERSION.SDK_INT >= 29) ServiceInfo.FOREGROUND_SERVICE_TYPE_DATA_SYNC else 0)
}

/** Základ: dlouhá práce s oznámením. Když ho Android z pozadí nepovolí, pracuje se bez něj po kratších úsecích. */
abstract class Long1(c: Context, p: WorkerParameters) : CoroutineWorker(c, p) {
    protected suspend fun front(id: Int, title: String, text: String, page: String, percent: Int) { try { setForeground(Jobs.info(id, title, text, page, percent)) } catch (e: CancellationException) { throw e } catch (e: Exception) { Log.i(App.TAG, "bez popředí: ${e.message}") } }
}

class Transfer(c: Context, p: WorkerParameters) : Long1(c, p) {
    override suspend fun getForegroundInfo() = Jobs.info(1, "Přenosy", "Připravuji…", "prenosy", 0)
    override suspend fun doWork(): Result = withContext(Dispatchers.IO) {
        if (!Cloud.now.logged() || Db.waitingJobs() == 0) return@withContext Result.success()
        front(1, "Přenosy", Core.plural(Db.waitingJobs(), "soubor", "soubory", "souborů"), "prenosy", 0)
        var broken = false
        val total = Db.waitingJobs().coerceAtLeast(1)
        coroutineScope {
            (1..3).map { async {
                while (!isStopped && !broken) {
                    val j = Db.takeJob() ?: break
                    try { Jobs.work(j) } catch (e: IOException) { Log.i(App.TAG, "přenos počká: ${e.message}"); broken = true }
                    val left = Db.waitingJobs()
                    if (left > 0) Jobs.show(1, Jobs.note("prenosy", "Přenosy", "Zbývá " + Core.plural(left, "soubor", "soubory", "souborů"), "prenosy", (100 * (total - left) / total).coerceIn(0, 100)))
                }
            } }.awaitAll()
        }
        NotificationManagerCompat.from(App.ctx).cancel(1)
        Db.trimJobs()
        runCatching { Sync.refreshQuota() }
        if (broken) Result.retry() else Result.success()
    }
}

class Offline(c: Context, p: WorkerParameters) : Long1(c, p) {
    override suspend fun getForegroundInfo() = Jobs.info(2, "Offline soubory", "Stahuji…", "home", 0)
    override suspend fun doWork(): Result = withContext(Dispatchers.IO) {
        if (!Cloud.now.logged()) return@withContext Result.success()
        var l = Files.missing()
        if (l.isEmpty()) return@withContext Result.success()
        front(2, "Offline soubory", Core.plural(l.size, "soubor", "soubory", "souborů"), "home", 0)
        val failed = HashSet<String>()
        try {
            while (l.isNotEmpty()) {
                l.forEachIndexed { n, i ->
                    if (isStopped) return@withContext Result.retry()
                    if (n % 5 == 0) Jobs.show(2, Jobs.note("prenosy", "Offline soubory", i.name, "home", 100 * n / l.size))
                    try { Files.fetchOffline(i) { if (isStopped) throw Cancelled() } } catch (e: CloudError) { if (e.code == 401) return@withContext Result.failure(); failed += i.id }
                }
                l = Files.missing().filter { it.id !in failed }          // co přibylo mezitím
            }
        } catch (_: IOException) { return@withContext Result.retry() } finally { NotificationManagerCompat.from(App.ctx).cancel(2) }
        Result.success()
    }
}

/** Po třech hodinách: změny v cloudu, offline kopie, upravené soubory, vzpomínky a widgety. */
class Refresh(c: Context, p: WorkerParameters) : CoroutineWorker(c, p) {
    override suspend fun doWork(): Result = withContext(Dispatchers.IO) {
        if (!Cloud.now.logged()) return@withContext Result.success()
        try { Sync.run() } catch (e: CloudError) { if (e.code == 401) Jobs.show(5, Jobs.note("potize", "Přihlaste se znovu", "Přihlášení k ${Cloud.now.title} vypršelo, zálohování stojí.", "home")) } catch (_: Exception) { }
        memories()
        // oprávnění mohl mezitím vzít systém: říct to dřív, než si toho někdo všimne podle chybějících fotek
        val lost = Needs.missing().filter { it.id in setOf("fotky", "soubory") }
        val day = "${LocalDate.now()}"
        if (lost.isNotEmpty() && App.prefs.str("chybi_den") != day) { App.prefs.put("chybi_den", day); Jobs.show(6, Jobs.note("potize", "Automatické nahrávání stojí", "Chybí: " + lost.joinToString(", ") { it.title.replaceFirstChar { c -> c.lowercase() } }, "povoleni")) }
        Backup.plan()
        Result.success()
    }
    private fun memories() {
        val now = LocalDate.now()
        if (!App.prefs.bool("vzpominky", true) || java.time.LocalTime.now().hour !in 9..20 || App.prefs.str("vzpominka_den") == "$now") return
        val l = Gallery.memories(Gallery.load(), now)
        if (l.isEmpty()) return
        App.prefs.put("vzpominka_den", "$now")
        val n = l.sumOf { it.second.size }
        Jobs.show(4, Jobs.note("vzpominky", "V tento den", Core.years(l[0].first) + if (l.size > 1) " a dřív: " + Core.plural(n, "fotka", "fotky", "fotek") else ": " + Core.plural(n, "fotka", "fotky", "fotek"), "vzpominky"))
    }
}
