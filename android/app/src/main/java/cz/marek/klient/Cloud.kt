package cz.marek.klient

import android.net.Uri
import android.util.Base64
import java.io.File
import java.io.IOException
import java.io.InputStream
import java.net.InetAddress
import java.net.ServerSocket
import java.net.SocketTimeoutException
import java.security.MessageDigest
import java.security.SecureRandom
import java.util.concurrent.TimeUnit
import okhttp3.HttpUrl.Companion.toHttpUrl
import okhttp3.OkHttpClient
import okhttp3.Request
import okhttp3.Response
import org.json.JSONArray
import org.json.JSONObject

class CloudError(msg: String, val code: Int = 0) : IOException(msg)
/** Cloud si nepamatuje, odkud pokračovat: index se musí načíst celý znovu. */
class Reset : IOException()
/** Přenos zrušil uživatel. */
class Cancelled : IOException("Zrušeno")

class Quota(val user: String, val used: Long, val total: Long)
class Link(val id: String, val url: String, val note: String, val item: Item?)
class Version(val id: String, val time: Long, val size: Long, val current: Boolean)
class Trashed(val item: Item, val time: Long)
class Album(val id: String, val name: String, val count: Int, val cover: String)

/** Odkud se nahrává: obsah se dá otevřít víckrát, aby šlo po výpadku pokračovat. */
class Source(val size: Long, val modified: Long, val made: Long = modified, val open: () -> InputStream)

typealias Progress = (Long) -> Unit

/**
 * OneDrive (Microsoft Graph) a pCloud za stejným rozhraním, stejně jako v klientovi pro počítač. Volat mimo hlavní vlákno.
 * Registrace obou aplikací patří Marku Chromému a jsou veřejné, bez tajného klíče.
 */
abstract class Cloud(val id: String, val title: String) {
    protected var acc: JSONObject
        get() = fake ?: runCatching { JSONObject(App.prefs.secret("ucet_$id")) }.getOrDefault(JSONObject())
        set(v) { if (fake != null) { fake = v; runCatching { App.prefs.secret("ucet_$id", v.toString()) } } else App.prefs.secret("ucet_$id", v.toString()) }
    fun logged() = acc.length() > 0
    open fun logout() { fake = null; App.prefs.secret("ucet_$id", null) }
    /** Jen ladicí sestavení: účet pro zkoušku proti náhradnímu serveru. */
    private var fake: JSONObject? = null
    fun inject(json: String) { if (BuildConfig.ZKOUSKA) { fake = JSONObject(json); runCatching { acc = JSONObject(json) } } }

    abstract val root: String
    abstract val web: String
    abstract fun login(open: (String) -> Unit, cancelled: () -> Boolean)
    abstract fun quota(): Quota

    abstract fun children(id: String): List<Item>
    abstract fun item(id: String): Item
    /** Změny od minula. Bez odkazu projde celý cloud. Vrací odkaz pro příště; [save] ukládá rozdělaný průchod. */
    abstract fun changes(from: String, save: (String) -> Unit, sink: (List<Item>, List<String>) -> Unit): String

    abstract fun mkdir(parent: String, name: String): Item
    abstract fun rename(item: Item, name: String): Item
    abstract fun move(item: Item, parent: String): Item
    /** Kopie na serveru, nic se nestahuje. */
    abstract fun copy(item: Item, parent: String, name: String)
    abstract fun delete(item: Item)

    /** Adresa ke stažení nebo přehrání, platí krátkou dobu. */
    abstract fun url(id: String): String
    abstract fun upload(parent: String, name: String, src: Source, replace: Boolean, progress: Progress): Item
    abstract fun thumb(id: String, px: Int, crop: Boolean): Request
    /** Druhý krok náhledu, když první vrátí jen adresu. */
    open fun thumbNext(r: Response): Request? = null

    /** Otisk souboru v telefonu stejným způsobem, jakým ho počítá cloud. */
    abstract fun localHash(s: InputStream): String
    /** Otisk souboru v cloudu; prázdný = cloud ho nezná. */
    abstract fun remoteHash(item: Item): String

    abstract fun link(item: Item, edit: Boolean, expires: Long, password: String): String
    abstract fun links(): List<Link>
    abstract fun unshare(l: Link)
    abstract val canEditLink: Boolean

    abstract fun versions(item: Item): List<Version>
    abstract fun restoreVersion(item: Item, v: Version)

    abstract fun trash(): List<Trashed>
    abstract fun restore(t: Trashed)
    abstract val canPurge: Boolean
    abstract fun purge(t: Trashed?)

    /** Alba umí jen osobní OneDrive; pCloud je pro cizí aplikace nemá, tam jsou alby složky s fotkami. */
    open val hasAlbums get() = false
    open fun albums(): List<Album> = emptyList()
    open fun album(id: String): List<Item> = emptyList()
    open fun createAlbum(name: String, items: List<Item>) {}
    open fun albumAdd(id: String, items: List<Item>) {}
    open fun albumRemove(id: String, items: List<Item>) {}
    open fun deleteAlbum(id: String) {}

    /** Hledání v obsahu souborů na serveru, kde to cloud umí. */
    open fun search(q: String): List<Item> = emptyList()
    /** Otevře odkaz, který poslal někdo jiný. */
    open val opensLinks get() = false
    open fun openLink(url: String): Item = throw CloudError("$title tohle neumí.")

    // ---------------------------------------------------------------- společné
    /** Jen ladicí sestavení: zkouška proti náhradnímu serveru. */
    protected val test: String get() = if (BuildConfig.ZKOUSKA) App.prefs.str("test") else ""

    companion object {
        val now: Cloud by lazy { if (BuildConfig.CLOUD == "pc") PCloud else OneDrive }

        private const val B64 = Base64.URL_SAFE or Base64.NO_PADDING or Base64.NO_WRAP
        fun random(n: Int): String = Base64.encodeToString(ByteArray(n).also { SecureRandom().nextBytes(it) }, B64)
        fun sha256(s: String): String = Base64.encodeToString(MessageDigest.getInstance("SHA-256").digest(s.toByteArray()), B64)

        /** Počká na odpověď z prohlížeče na adrese localhost v tomto telefonu. port 0 = libovolný volný. */
        fun listen(port: Int, title: String, cancelled: () -> Boolean, start: (String) -> Unit): Uri {
            val srv = try { ServerSocket(port, 5, InetAddress.getByName("127.0.0.1")) } catch (_: IOException) { throw CloudError("Přihlášení teď nejde spustit, port $port používá jiná aplikace.") }
            srv.use {
                srv.soTimeout = 500
                val back = "http://localhost:${srv.localPort}"
                start(back)
                val end = System.currentTimeMillis() + 900_000
                var late = false                       // po probuzení uspané aplikace ještě vyřídit čekající spojení
                while (!cancelled()) {
                    if (System.currentTimeMillis() > end) { if (late) break else late = true }
                    val s = try { srv.accept() } catch (_: SocketTimeoutException) { continue }
                    s.use {
                        it.soTimeout = 5000
                        val line = runCatching { it.getInputStream().bufferedReader().readLine() }.getOrNull().orEmpty()
                        val u = Uri.parse(back + line.split(' ').getOrElse(1) { "/ne" })
                        val ok = u.getQueryParameter("code") != null || u.getQueryParameter("access_token") != null
                        val done = ok || u.getQueryParameter("error") != null
                        val hash = !done && u.path == "/"      // pCloud vrací přihlášení za znakem #, který prohlížeč serveru neposílá; stránka ho předá sama
                        val text = if (ok) "Hotovo, $title je připojený." else if (hash) "Dokončuji přihlášení…" else "Přihlášení se nepovedlo."
                        val name = App.ctx.getString(R.string.app_name)
                        val html = "<!doctype html><meta charset=utf-8><meta name=viewport content='width=device-width'><title>$name</title>" +
                            "<body style='font:18px sans-serif;background:#0d1014;color:#e8ebf0;display:grid;place-items:center;height:90vh;text-align:center'>" +
                            "<div><h2>$text</h2><p><a style='color:#7fb2ff' href='${BuildConfig.APPLICATION_ID.substringAfterLast('.')}://zpet'>Zpět do aplikace $name</a></div>" +
                            if (hash) "<script>if(location.hash.length>1)location.replace('/cb?'+location.hash.substring(1))</script>" else ""
                        val body = (if (done || hash) html else "").toByteArray()
                        runCatching {
                            it.getOutputStream().apply {
                                write(("HTTP/1.1 ${if (done || hash) "200 OK" else "404 Not Found"}\r\nContent-Type: text/html; charset=utf-8\r\nContent-Length: ${body.size}\r\n" +
                                    "Cache-Control: no-store\r\nReferrer-Policy: no-referrer\r\nConnection: close\r\n\r\n").toByteArray())
                                write(body); flush()
                            }
                        }
                        if (done) return u
                    }
                }
            }
            throw CloudError(if (cancelled()) "" else "Přihlášení vypršelo, zkuste to znovu.")
        }

        fun check(q: Uri, state: String) {
            if (q.getQueryParameter("state") != state) throw CloudError("Neplatná odpověď přihlášení.")
            if (q.getQueryParameter("error") != null) throw CloudError(q.getQueryParameter("error_description") ?: "Přístup nebyl povolen.")
        }

        /** Po návratu z prohlížeče může být aplikace ještě bez sítě → zkoušet, dokud se nepřipojí. */
        fun <T> online(cancelled: () -> Boolean, fn: () -> T): T {
            val end = System.currentTimeMillis() + 180_000
            while (true) {
                try { return fn() } catch (e: CloudError) { throw e } catch (e: IOException) {
                    if (cancelled() || System.currentTimeMillis() > end) throw CloudError("Nejde se připojit k internetu.")
                    Thread.sleep(1500)
                }
            }
        }
    }
}

object Net {
    val http: OkHttpClient by lazy {
        OkHttpClient.Builder().connectTimeout(20, TimeUnit.SECONDS).readTimeout(60, TimeUnit.SECONDS).writeTimeout(120, TimeUnit.SECONDS).build()
    }

    fun error(x: Response): CloudError {
        val m = runCatching { JSONObject(x.body!!.string()).let { o -> o.optString("error_description").ifEmpty { o.optJSONObject("error")?.optString("message") ?: o.optString("error") } } }.getOrNull().orEmpty()
        return CloudError(m.lineSequence().first().ifEmpty { "Cloud odpověděl chybou ${x.code}." }, x.code)
    }

    /** Stáhne do vedlejšího souboru a až hotový přejmenuje; přerušené stahování naváže. */
    fun download(urlOf: () -> String, to: File, size: Long, progress: Progress) {
        to.parentFile?.mkdirs()
        val part = File(to.path + ".part")
        var tries = 0
        while (true) {
            try {
                val have = if (part.exists() && part.length() < size) part.length() else { part.delete(); 0L }
                val rq = Request.Builder().url(urlOf().toHttpUrl())
                if (have > 0) rq.header("Range", "bytes=$have-")
                http.newCall(rq.build()).execute().use { x ->
                    if (!x.isSuccessful) throw error(x)
                    val add = x.code == 206 && have > 0
                    var done = if (add) have else 0L
                    java.io.FileOutputStream(part, add).use { o ->
                        val s = x.body!!.byteStream()
                        val b = ByteArray(1 shl 16)
                        while (true) { val n = s.read(b); if (n < 0) break; o.write(b, 0, n); done += n; progress(done) }
                    }
                }
                if (size > 0 && part.length() != size) throw IOException("Soubor se nestáhl celý.")
                to.delete()
                if (!part.renameTo(to)) throw IOException("Soubor nejde uložit.")
                return
            } catch (e: Cancelled) { part.delete(); throw e } catch (e: CloudError) { if (e.code in 400..499 && e.code !in setOf(401, 403, 408, 410, 416, 429) || ++tries > 3) throw e; if (e.code == 416) part.delete() } catch (e: IOException) { if (++tries > 3) throw e }
            Thread.sleep(1000L shl tries)
        }
    }
}

fun JSONArray?.objects(): List<JSONObject> = if (this == null) emptyList() else (0 until length()).mapNotNull { optJSONObject(it) }
