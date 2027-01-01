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

    companion object {
        val now: Cloud get() = Drive
    }
}

object Net {
    val http: OkHttpClient by lazy {
        OkHttpClient.Builder().addNetworkInterceptor { c ->
            val r = c.request()
            val u = r.url
            if (u.isHttps && u.host == "www.googleapis.com" && u.port == 443 &&
                (u.encodedPath.startsWith("/drive/v3/") || u.encodedPath.startsWith("/upload/drive/v3/")) && r.header("Authorization") == null)
                c.proceed(r.newBuilder().header("Authorization", "Bearer " + Drive.token()).build())
            else c.proceed(r)
        }.connectTimeout(20, TimeUnit.SECONDS).readTimeout(60, TimeUnit.SECONDS).writeTimeout(120, TimeUnit.SECONDS).build()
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
