package cz.marek.klient

import android.app.Activity
import android.app.Application
import android.app.NotificationChannel
import android.app.NotificationManager
import android.os.Build
import android.os.Bundle
import android.os.Handler
import android.os.Looper
import android.util.Log
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.setValue
import coil.ImageLoader
import coil.ImageLoaderFactory
import coil.decode.VideoFrameDecoder
import coil.disk.DiskCache
import coil.memory.MemoryCache
import java.io.File
import java.io.IOException
import kotlinx.coroutines.CoroutineExceptionHandler
import kotlinx.coroutines.CoroutineScope
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.SupervisorJob
import kotlinx.coroutines.launch
import okhttp3.Dispatcher
import okhttp3.Interceptor

/** Krátká zpráva dole na obrazovce. */
object Msg {
    var text by mutableStateOf<String?>(null)
    fun show(s: String) { if (s.isNotEmpty()) App.ui { text = s } }
    fun error(e: Throwable) {
        if (e is Cancelled || e is kotlinx.coroutines.CancellationException) return
        Log.w(App.TAG, "chyba", e)
        show(if (e is CloudError) e.message.orEmpty() else if (e is IOException) "Nejde se spojit s cloudem, zkontrolujte připojení." else "Nepovedlo se: ${e.message}")
    }
}

/** Společné součásti aplikace. Pád zapíše do crash.txt a příští spuštění chybu ukáže. */
class App : Application(), ImageLoaderFactory {
    /** Právě otevřená obrazovka, pro spouštění jiných aplikací. */
    var top: MainActivity? = null

    override fun onCreate() {
        super.onCreate()
        ctx = this
        val previous = Thread.getDefaultUncaughtExceptionHandler()
        Thread.setDefaultUncaughtExceptionHandler { t, e ->
            runCatching {
                crashFile().writeText("${getString(R.string.app_name)} ${BuildConfig.VERSION_NAME} (${BuildConfig.VERSION_CODE})\nČas: ${Core.time(System.currentTimeMillis())}\n" +
                    "Zařízení: ${Build.MANUFACTURER} ${Build.MODEL}, Android ${Build.VERSION.RELEASE} (API ${Build.VERSION.SDK_INT})\nVlákno: ${t.name}\n\n" + e.stackTraceToString().take(60_000))
            }
            previous?.uncaughtException(t, e)
        }
        registerActivityLifecycleCallbacks(object : ActivityLifecycleCallbacks {
            override fun onActivityResumed(a: Activity) { if (a is MainActivity) top = a }
            override fun onActivityDestroyed(a: Activity) { if (a === top) top = null }
            override fun onActivityCreated(a: Activity, b: Bundle?) {}
            override fun onActivityStarted(a: Activity) {}
            override fun onActivityPaused(a: Activity) {}
            override fun onActivityStopped(a: Activity) {}
            override fun onActivitySaveInstanceState(a: Activity, b: Bundle) {}
        })
        prefs = Prefs(this)
        Db.open(this)
        getSystemService(NotificationManager::class.java).createNotificationChannels(listOf(
            NotificationChannel("prenosy", "Přenosy a zálohování", NotificationManager.IMPORTANCE_LOW),
            NotificationChannel("prihlaseni", "Přihlašování", NotificationManager.IMPORTANCE_LOW),
            NotificationChannel("vzpominky", "Vzpomínky", NotificationManager.IMPORTANCE_DEFAULT),
            NotificationChannel("potize", "Potíže se zálohou", NotificationManager.IMPORTANCE_DEFAULT)))
        Jobs.plan()
    }

    /** Náhledy z cloudu mají vymyšlenou adresu nahled.invalid/číslo/velikost; teprve tady se z ní stane dotaz s přihlášením. */
    override fun newImageLoader(): ImageLoader {
        val thumbs = Interceptor { chain ->
            val u = chain.request().url
            if (u.host != "nahled.invalid") return@Interceptor chain.proceed(chain.request())
            try {
                val id = u.pathSegments[0]
                val px = u.pathSegments[1].toInt()
                val cloud = Cloud.now
                var r = chain.proceed(if (px == 0) okhttp3.Request.Builder().url(cloud.url(id)).build()
                    else cloud.thumb(id, px, u.pathSegments[2] == "1"))
                if (px > 0 && r.isSuccessful) {
                    val next = try { cloud.thumbNext(r) } catch (e: Exception) { r.close(); throw e }
                    if (next != null) { r.close(); r = chain.proceed(next) }
                }
                if (r.header("Content-Type")?.contains("json", true) == true) {
                    r.close()
                    throw IOException("Náhled není k dispozici.")
                }
                r
            } catch (e: IOException) {
                throw e
            } catch (e: Exception) {
                throw IOException("Náhled se nepodařilo načíst.", e)
            }
        }
        return ImageLoader.Builder(this)
            .okHttpClient(Net.http.newBuilder().dispatcher(Dispatcher().apply { maxRequests = 12; maxRequestsPerHost = 8 }).addInterceptor(thumbs).build())
            .components { add(VideoFrameDecoder.Factory()) }
            .memoryCache { MemoryCache.Builder(this).maxSizePercent(.25).build() }
            .diskCache { DiskCache.Builder().directory(cacheDir.resolve("nahledy")).maxSizeBytes(700L shl 20).build() }
            .respectCacheHeaders(false).build()
    }

    companion object {
        const val TAG = "Klient"
        lateinit var ctx: App
        lateinit var prefs: Prefs
        /** Práce, která má běžet, i když se obrazovka zavře. Nečekaná chyba na pozadí aplikaci neshodí. */
        val scope = CoroutineScope(SupervisorJob() + Dispatchers.IO + CoroutineExceptionHandler { _, e -> Log.w(TAG, "práce na pozadí", e) })
        private val main = Handler(Looper.getMainLooper())
        fun ui(f: () -> Unit) { if (Looper.myLooper() == Looper.getMainLooper()) f() else main.post(f) }
        /** Spustí práci s cloudem a chybu ukáže uživateli. */
        fun run(f: suspend () -> Unit) = scope.launch { try { f() } catch (e: Exception) { Msg.error(e) } }
        fun crashFile() = File(ctx.filesDir, "crash.txt")
        fun thumb(i: Item, px: Int, crop: Boolean = true) = "https://nahled.invalid/${android.net.Uri.encode(i.id)}/$px/${if (crop) 1 else 0}?v=${android.net.Uri.encode(i.hash)}"
    }
}
fun kotlinx.coroutines.CoroutineScope.launchQuiet(f: suspend () -> Unit) = launch { try { f() } catch (e: java.io.IOException) { Log.i(App.TAG, "bez spojení: ${e.message}") } }
