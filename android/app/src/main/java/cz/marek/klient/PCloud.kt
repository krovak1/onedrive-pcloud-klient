package cz.marek.klient

import android.net.Uri
import android.util.JsonReader
import android.util.JsonToken
import java.io.IOException
import java.io.InputStream
import okhttp3.FormBody
import okhttp3.MediaType.Companion.toMediaType
import okhttp3.MultipartBody
import okhttp3.Request
import okhttp3.RequestBody
import org.json.JSONObject

/** pCloud. Účet je buď v Evropě, nebo v USA; token se nesmí poslat nikam jinam. Čísla: d123 = složka, f456 = soubor. */
object PCloud : Cloud("pc", "pCloud") {
    private const val CLIENT = "FP1Y84oXQ18"
    private const val PORT = 53682          // návratová adresa je u registrace napevno
    private val HOSTS = listOf("api.pcloud.com", "eapi.pcloud.com")
    private fun base(a: JSONObject = acc) = test.ifEmpty { "https://" + a.optString("host").takeIf { it in HOSTS }.orEmpty().ifEmpty { HOSTS[0] } }
    private fun num(id: String) = id.drop(1)
    private fun key(i: Item) = (if (i.dir) "folderid" else "fileid") to num(i.id)

    override val root get() = "d0"
    override val web get() = "https://my.pcloud.com"
    override val canEditLink get() = false
    override val canPurge get() = true

    override fun login(open: (String) -> Unit, cancelled: () -> Boolean) {
        val state = random(16)
        val q = listen(PORT, title, cancelled) { back ->
            open(Uri.parse("https://my.pcloud.com/oauth2/authorize").buildUpon().appendQueryParameter("client_id", CLIENT).appendQueryParameter("response_type", "token")
                .appendQueryParameter("redirect_uri", "$back/").appendQueryParameter("state", state).build().toString())
        }
        check(q, state)
        val token = q.getQueryParameter("access_token") ?: throw CloudError("pCloud nevrátil přihlášení.")
        val host = q.getQueryParameter("hostname")?.takeIf { it in HOSTS } ?: HOSTS[if (q.getQueryParameter("locationid") == "2") 1 else 0]
        val a = JSONObject().put("token", token).put("host", host)
        online(cancelled) { api("userinfo", a = a) }
        acc = a
    }

    /** null = zkusit znovu */
    private fun check(o: JSONObject): JSONObject? = when (val r = o.optInt("result", -1)) {
        0 -> o
        1000, 2000, 2094, 2095 -> throw CloudError("Přihlášení k pCloudu vypršelo, přihlaste se znovu.", 401)
        2002, 2005, 2009, 2010, 2055 -> throw CloudError("V pCloudu už to není.", 404)
        2003 -> throw CloudError("K tomu nemáte v pCloudu oprávnění.", 403)
        2004 -> throw CloudError("Tenhle název už ve složce je.", 409)
        2008 -> throw CloudError("V pCloudu není místo.", 507)
        4000, 5000, 5001, 5002 -> null
        else -> throw CloudError(o.optString("error").ifEmpty { "pCloud: chyba $r" }, r)
    }

    private fun request(method: String, a: JSONObject, q: Array<out Pair<String, Any>>): Request {
        if (a.length() == 0) throw CloudError("pCloud není připojený.", 401)
        val b = FormBody.Builder().add("access_token", a.getString("token"))
        q.forEach { (k, v) -> b.add(k, "$v") }
        return Request.Builder().url("${base(a)}/$method").post(b.build()).build()
    }

    private fun api(method: String, vararg q: Pair<String, Any>, a: JSONObject = acc): JSONObject {
        for (n in 0..4) {
            try {
                val o = Net.http.newCall(request(method, a, q)).execute().use { if (!it.isSuccessful && it.code < 500) throw Net.error(it); if (it.isSuccessful) JSONObject(it.body!!.string()) else JSONObject().put("result", 5000) }
                check(o)?.let { return it }
            } catch (e: CloudError) { throw e } catch (e: IOException) { if (n > 2) throw e }
            Thread.sleep(1000L shl n)
        }
        throw CloudError("pCloud neodpovídá.")
    }

    private fun item(m: JSONObject): Item {
        val name = m.optString("name")
        val dir = m.optBoolean("isfolder")
        return make(name, dir, if (dir) "d" + m.optLong("folderid") else "f" + m.optLong("fileid"), "d" + m.optLong("parentfolderid"), m.optLong("size"), Core.parseRfc(m.optString("modified")), Core.parseRfc(m.optString("created")),
            m.optString("hash"), m.optInt("width"), m.optInt("height"), (m.optDouble("duration", 0.0) * 1000).toLong(), m.optBoolean("ismine", true), m.optBoolean("isshared"))
    }
    private fun make(name: String, dir: Boolean, id: String, parent: String, size: Long, mod: Long, made: Long, hash: String, w: Int, h: Int, dur: Long, mine: Boolean, shared: Boolean) =
        Item(id, parent, name, dir, size, mod, Core.takenFromName(name).takeIf { it > 0 } ?: listOf(mod, made).filter { it > 0 }.minOrNull() ?: 0, hash, w, h, dur, if (!mine) 2 else if (shared) 1 else 0)

    override fun quota() = api("userinfo").let { Quota(it.optString("email"), it.optLong("usedquota"), it.optLong("quota")) }

    override fun children(id: String) = api("listfolder", "folderid" to num(id)).getJSONObject("metadata").optJSONArray("contents").objects().map { item(it) }
    override fun item(id: String) = item(if (id[0] == 'd') api("listfolder", "folderid" to num(id), "nofiles" to 1).getJSONObject("metadata") else api("stat", "fileid" to num(id)).getJSONObject("metadata"))

    override fun changes(from: String, save: (String) -> Unit, sink: (List<Item>, List<String>) -> Unit): String {
        if (from.isEmpty()) {
            val start = api("diff", "last" to 0).optLong("diffid")          // nejdřív značka, pak výpis: co se změní mezi tím, přijde příště znovu
            try { tree(sink) } catch (e: CloudError) { if (e.code != 1101) throw e; walk(sink) }        // některé účty výpis celého stromu odmítají
            return "$start"
        }
        var pos = from
        while (true) {
            val r = api("diff", "diffid" to pos, "limit" to 1000)
            val l = r.optJSONArray("entries").objects()
            val last = LinkedHashMap<String, Item?>()
            for (e in l) {
                val ev = e.optString("event")
                if (ev == "reset") throw Reset()
                val m = e.optJSONObject("metadata") ?: continue
                val i = item(m)
                when (ev) { "createfile", "modifyfile", "createfolder", "modifyfolder" -> last[i.id] = i; "deletefile", "deletefolder" -> last[i.id] = null }
            }
            sink(last.values.filterNotNull(), last.filter { it.value == null }.keys.toList())
            if (l.isEmpty()) return pos
            pos = l.last().optString("diffid").ifEmpty { r.optString("diffid") }
            save(pos)
            if (l.size < 1000) return pos
        }
    }

    /** Strom celého cloudu je jedna odpověď o desítkách MB: čte se průběžně, do paměti by se nevešel. */
    private fun tree(sink: (List<Item>, List<String>) -> Unit) {
        val long = Net.http.newBuilder().readTimeout(5, java.util.concurrent.TimeUnit.MINUTES).build()
        long.newCall(request("listfolder", acc, arrayOf("folderid" to 0, "recursive" to 1))).execute().use { x ->
            if (!x.isSuccessful) throw Net.error(x)
            val buf = ArrayList<Item>(500)
            val flush = { if (buf.isNotEmpty()) { sink(ArrayList(buf), emptyList()); buf.clear() } }
            var ok = false
            val r = JsonReader(x.body!!.charStream())
            r.beginObject()
            var code = 0; var err = ""
            while (r.hasNext()) when (r.nextName()) {
                "result" -> code = r.nextInt()
                "error" -> err = r.nextString()
                "metadata" -> { node(r) { buf += it; if (buf.size >= 500) flush() }; ok = true }
                else -> r.skipValue()
            }
            check(JSONObject().put("result", code).put("error", err)) ?: throw CloudError("pCloud je přetížený, zkuste to později.")
            if (!ok) throw CloudError("pCloud neposlal seznam souborů.")
            flush()
        }
    }

    private fun node(r: JsonReader, out: (Item) -> Unit) {
        var name = ""; var dir = false; var id = ""; var parent = "d0"; var size = 0L; var mod = 0L; var made = 0L; var hash = ""; var w = 0; var h = 0; var dur = 0L; var mine = true; var shared = false
        r.beginObject()
        while (r.hasNext()) {
            val k = r.nextName()
            if (r.peek() == JsonToken.NULL) { r.skipValue(); continue }
            when (k) {
                "name" -> name = r.nextString()
                "isfolder" -> dir = r.nextBoolean()
                "folderid" -> id = "d" + r.nextString()
                "fileid" -> id = "f" + r.nextString()
                "parentfolderid" -> parent = "d" + r.nextString()
                "size" -> size = r.nextLong()
                "modified" -> mod = Core.parseRfc(r.nextString())
                "created" -> made = Core.parseRfc(r.nextString())
                "hash" -> hash = r.nextString()
                "width" -> w = r.nextString().toDoubleOrNull()?.toInt() ?: 0
                "height" -> h = r.nextString().toDoubleOrNull()?.toInt() ?: 0
                "duration" -> dur = ((r.nextString().toDoubleOrNull() ?: 0.0) * 1000).toLong()
                "ismine" -> mine = r.nextBoolean()
                "isshared" -> shared = r.nextBoolean()
                "contents" -> { r.beginArray(); while (r.hasNext()) node(r, out); r.endArray() }
                else -> r.skipValue()
            }
        }
        r.endObject()
        if (id.isNotEmpty() && id != "d0") out(make(name, dir, id, parent, size, mod, made, hash, w, h, dur, mine, shared))
    }

    private fun walk(sink: (List<Item>, List<String>) -> Unit) {
        val todo = ArrayDeque(listOf(root))
        while (todo.isNotEmpty()) { val l = children(todo.removeFirst()); sink(l, emptyList()); l.filter { it.dir }.forEach { todo += it.id } }
    }

    override fun mkdir(parent: String, name: String) = item(api("createfolderifnotexists", "folderid" to num(parent), "name" to name).getJSONObject("metadata"))
    override fun rename(item: Item, name: String) = change(item, "toname" to name)
    override fun move(item: Item, parent: String): Item {
        if (children(parent).any { it.name == item.name }) throw CloudError("V cílové složce už ${item.name} je.", 409)       // pCloud by soubor bez ptaní přepsal
        return change(item, "tofolderid" to num(parent))
    }
    private fun change(i: Item, v: Pair<String, Any>) = item(api(if (i.dir) "renamefolder" else "renamefile", key(i), v).getJSONObject("metadata"))
    override fun copy(item: Item, parent: String, name: String) {
        if (item.dir) { val d = mkdir(parent, name); api("copyfolder", "folderid" to num(item.id), "tofolderid" to num(d.id), "copycontentonly" to 1) }
        else api("copyfile", "fileid" to num(item.id), "tofolderid" to num(parent), "toname" to name, "noover" to 1)
    }
    override fun delete(item: Item) { try { api(if (item.dir) "deletefolderrecursive" else "deletefile", key(item)) } catch (e: CloudError) { if (e.code != 404) throw e } }

    override fun url(id: String) = address(api("getfilelink", "fileid" to num(id)))
    private fun address(o: JSONObject) = (if (test.isEmpty()) "https://" else "http://") + o.getJSONArray("hosts").getString(0) + o.getString("path")

    override fun upload(parent: String, name: String, src: Source, replace: Boolean, progress: Progress): Item {
        val a = acc
        if (a.length() == 0) throw CloudError("pCloud není připojený.", 401)
        val body = object : RequestBody() {
            override fun contentType() = "application/octet-stream".toMediaType()
            override fun contentLength() = src.size
            override fun writeTo(sink: okio.BufferedSink) = src.open().use { f ->
                val b = ByteArray(1 shl 16); var n = 0L
                while (n < src.size) { val k = f.read(b, 0, minOf(b.size.toLong(), src.size - n).toInt()); if (k < 0) throw CloudError("Soubor se během nahrávání změnil."); sink.write(b, 0, k); n += k; progress(n) }
            }
        }
        // parametry v adrese: pCloud je potřebuje znát dřív, než začne číst obsah
        val u = Uri.parse("${base(a)}/uploadfile").buildUpon().appendQueryParameter("folderid", num(parent)).appendQueryParameter("filename", name).appendQueryParameter("nopartial", "1")
            .appendQueryParameter("mtime", "${src.modified / 1000}").appendQueryParameter("ctime", "${src.made / 1000}").appendQueryParameter("access_token", a.getString("token"))
            .apply { if (!replace) appendQueryParameter("renameifexists", "1") }.build().toString()
        for (n in 0..3) {
            try {
                val form = MultipartBody.Builder().setType(MultipartBody.FORM).addFormDataPart("file", name, body).build()
                val o = Net.http.newCall(Request.Builder().url(u).post(form).build()).execute().use { if (!it.isSuccessful && it.code < 500) throw Net.error(it); if (it.isSuccessful) JSONObject(it.body!!.string()) else JSONObject().put("result", 5000) }
                check(o)?.let { r -> return item(r.getJSONArray("metadata").getJSONObject(0)).also { i -> r.optJSONArray("checksums")?.optJSONObject(0)?.optString("sha1")?.takeIf { it.isNotEmpty() }?.let { sums[i.id + i.hash] = it } } }
            } catch (e: CloudError) { throw e } catch (e: Cancelled) { throw e } catch (e: IOException) { if (n == 3) throw e }
            Thread.sleep(2000L shl n)
        }
        throw CloudError("pCloud neodpovídá.")
    }

    override fun thumb(id: String, px: Int, crop: Boolean): Request {
        val s = (px / 20 * 20).coerceIn(40, 2040)          // obě strany musí jít dělit 4 nebo 5, výška nejvýš 1024
        return request("getthumb", acc, if (crop) arrayOf("fileid" to num(id), "size" to "${s.coerceAtMost(1020)}x${s.coerceAtMost(1020)}", "crop" to 1) else arrayOf("fileid" to num(id), "size" to "${s}x${s.coerceAtMost(1020)}"))
    }

    private val sums = java.util.concurrent.ConcurrentHashMap<String, String>()
    override fun localHash(s: InputStream) = Core.sha1(s)
    override fun remoteHash(item: Item): String = sums.getOrPut(item.id + item.hash) { api("checksumfile", "fileid" to num(item.id)).optString("sha1") }

    override fun link(item: Item, edit: Boolean, expires: Long, password: String): String {
        val r = api(if (item.dir) "getfolderpublink" else "getfilepublink", key(item))
        val id = r.optLong("linkid")
        // konec platnosti se nastavuje i ruší, protože pCloud vrací pro soubor pořád stejný odkaz
        if (expires > 0) api("changepublink", "linkid" to id, "expire" to expires / 1000)
        if (password.isNotEmpty()) try { api("changepublink", "linkid" to id, "linkpassword" to password) } catch (e: CloudError) { throw CloudError("Heslo k odkazu dovolí pCloud jen s předplatným. ${e.message}", e.code) }
        return r.getString("link")
    }
    override fun links() = api("listpublinks").optJSONArray("publinks").objects().map { o ->
        val n = o.optInt("downloads")
        Link(o.optString("linkid"), o.optString("link"), listOf(if (n > 0) Core.plural(n, "stažení", "stažení", "stažení") else "", o.optString("expires").let { if (it.isEmpty()) "" else "platí do " + Core.date(Core.parseRfc(it)) }).filter { it.isNotEmpty() }.joinToString(", "), o.optJSONObject("metadata")?.let { item(it) })
    }
    override fun unshare(l: Link) { api("deletepublink", "linkid" to l.id) }

    override fun versions(item: Item): List<Version> {
        val l = api("listrevisions", "fileid" to num(item.id)).optJSONArray("revisions").objects().map { Version(it.optString("revisionid"), Core.parseRfc(it.optString("created")), it.optLong("size"), it.optString("hash") == item.hash) }
        return l.sortedByDescending { it.time }
    }
    override fun restoreVersion(item: Item, v: Version) { api("revertrevision", "fileid" to num(item.id), "revisionid" to v.id) }

    override fun trash() = api("trash_list", "folderid" to 0).let { it.optJSONObject("metadata")?.optJSONArray("contents") ?: it.optJSONArray("contents") }.objects().map { Trashed(item(it), Core.parseRfc(it.optString("deleted").ifEmpty { it.optString("modified") })) }
    override fun restore(t: Trashed) { api("trash_restore", key(t.item)) }
    override fun purge(t: Trashed?) { if (t == null) api("trash_clear", "folderid" to 0) else api("trash_clear", key(t.item)) }
}
