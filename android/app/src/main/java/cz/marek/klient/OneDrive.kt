package cz.marek.klient

import android.net.Uri
import java.io.IOException
import java.io.InputStream
import okhttp3.FormBody
import okhttp3.MediaType.Companion.toMediaType
import okhttp3.Request
import okhttp3.RequestBody
import okhttp3.RequestBody.Companion.toRequestBody
import okhttp3.Response
import org.json.JSONArray
import org.json.JSONObject

/** OneDrive přes Microsoft Graph. Položka z cizího disku (sdílená) má číslo ve tvaru disk|položka. */
object OneDrive : Cloud("od", "OneDrive") {
    private const val CLIENT = "e42f2a6e-a6ac-4eb8-8a51-2e8083291ecc"
    private const val SCOPE = "Files.ReadWrite Files.ReadWrite.All offline_access"
    private const val FIELDS = "id,name,size,file,folder,root,photo,video,image,audio,parentReference,fileSystemInfo,createdDateTime,lastModifiedDateTime,deleted,shared,remoteItem,package"
    private const val CHUNK = 32 * 327_680                 // násobek 320 KiB, vyžaduje Graph
    private val JSON = "application/json".toMediaType()
    private val BIN = "application/octet-stream".toMediaType()
    private val auth get() = test.let { if (it.isEmpty()) "https://login.microsoftonline.com/common/oauth2/v2.0" else "$it/auth" }
    private val graph get() = test.let { if (it.isEmpty()) "https://graph.microsoft.com/v1.0" else "$it/graph" }
    private var access = "" to 0L

    override val root get() = "root"
    override val web get() = "https://onedrive.live.com"
    override val hasAlbums get() = true
    override val canEditLink get() = true
    override val canPurge get() = false
    override val opensLinks get() = true

    override fun logout() { access = "" to 0L; super.logout() }

    override fun login(open: (String) -> Unit, cancelled: () -> Boolean) {
        val ver = random(48)
        val state = random(16)
        var back = ""
        val q = listen(0, title, cancelled) {
            back = it
            open(Uri.parse("$auth/authorize").buildUpon().appendQueryParameter("client_id", CLIENT).appendQueryParameter("response_type", "code").appendQueryParameter("redirect_uri", back)
                .appendQueryParameter("response_mode", "query").appendQueryParameter("scope", SCOPE).appendQueryParameter("state", state).appendQueryParameter("code_challenge", sha256(ver))
                .appendQueryParameter("code_challenge_method", "S256").appendQueryParameter("prompt", "select_account").build().toString())
        }
        check(q, state)
        val t = online(cancelled) { token("grant_type" to "authorization_code", "code" to q.getQueryParameter("code").orEmpty(), "redirect_uri" to back, "code_verifier" to ver) }
        acc = JSONObject().put("refresh", t.getString("refresh_token"))
    }

    private fun token(vararg f: Pair<String, String>): JSONObject {
        val b = FormBody.Builder().add("client_id", CLIENT).add("scope", SCOPE)
        f.forEach { (k, v) -> b.add(k, v) }
        val t = Net.http.newCall(Request.Builder().url("$auth/token").post(b.build()).build()).execute().use { if (!it.isSuccessful) throw Net.error(it); JSONObject(it.body!!.string()) }
        access = t.getString("access_token") to System.currentTimeMillis() + (t.optLong("expires_in", 3600) - 120) * 1000
        return t
    }

    @Synchronized
    private fun bearer(): String {
        val a = acc
        if (a.length() == 0) throw CloudError("OneDrive není připojený.", 401)
        if (System.currentTimeMillis() > access.second) {
            val t = try { token("grant_type" to "refresh_token", "refresh_token" to a.getString("refresh")) } catch (e: CloudError) {
                throw if (e.code == 400) CloudError("Přihlášení k OneDrivu vypršelo, přihlaste se znovu.", 401) else e
            }
            t.optString("refresh_token").takeIf { it.isNotEmpty() }?.let { acc = a.put("refresh", it) }
        }
        return access.first
    }

    private fun api(url: String, method: String = "GET", body: JSONObject? = null, head: Pair<String, String>? = null): JSONObject = raw(url, method, body?.toString()?.toRequestBody(JSON), head).first

    /** Odpověď a adresa z hlavičky Location (kopírování). */
    private fun raw(url: String, method: String, body: RequestBody?, head: Pair<String, String>? = null): Pair<JSONObject, String> {
        var n = 0
        while (true) {
            val rq = Request.Builder().url(if (url.startsWith("http")) url else graph + url).header("Authorization", "Bearer " + bearer())
                .method(method, body ?: if (method == "POST" || method == "PUT" || method == "PATCH") ByteArray(0).toRequestBody(null) else null)
            if (head != null) rq.header(head.first, head.second)
            try {
                Net.http.newCall(rq.build()).execute().use { x ->
                    if (x.isSuccessful) { val s = x.body!!.string(); return (if (s.isEmpty() || s[0] != '{') JSONObject() else JSONObject(s)) to x.header("Location").orEmpty() }
                    if (x.code == 401 && n == 0) { access = "" to 0L; return@use }
                    if (x.code == 410) throw Reset()
                    if (x.code !in setOf(429, 500, 502, 503, 504) || n > 4) throw Net.error(x)
                    Thread.sleep((x.header("Retry-After")?.toLongOrNull()?.coerceAtMost(60) ?: (1L shl n)) * 1000)
                }
            } catch (e: CloudError) { throw e } catch (e: Reset) { throw e } catch (e: IOException) {
                // opakovat jen to, co se dvojím provedením nepokazí
                if (n > 2 || method == "POST") throw e
                Thread.sleep(1000L shl n)
            }
            n++
        }
    }

    private fun at(id: String): String = if ('|' in id) "/drives/${id.substringBefore('|')}/items/${id.substringAfter('|')}" else if (id == "root") "/me/drive/root" else "/me/drive/items/$id"
    /** Zástupce cizí složky v mém disku má vlastní číslo (uložené za @). Mazat, přesouvat a přejmenovat se smí jen on, ne originál u majitele. */
    private fun mine(i: Item) = at(if (i.hash.startsWith("@")) i.hash.drop(1) else i.id)
    private fun bare(id: String) = id.substringAfter('|')

    /** drive = disk, ze kterého se čte cizí obsah. */
    private fun item(o: JSONObject, drive: String = ""): Item {
        val r = o.optJSONObject("remoteItem")
        val x = r ?: o
        val fs = x.optJSONObject("fileSystemInfo") ?: x
        val media = x.optJSONObject("photo") ?: JSONObject()
        val video = x.optJSONObject("video"); val image = x.optJSONObject("image")
        val mod = Core.parseIso(fs.optString("lastModifiedDateTime").ifEmpty { x.optString("lastModifiedDateTime") })
        val made = Core.parseIso(fs.optString("createdDateTime").ifEmpty { x.optString("createdDateTime") })
        val name = o.optString("name").ifEmpty { x.optString("name") }
        val pre = if (drive.isEmpty()) "" else "$drive|"
        val id = if (r != null) (r.optJSONObject("parentReference")?.optString("driveId").orEmpty() + "|" + r.getString("id")) else pre + o.getString("id")
        val parent = o.optJSONObject("parentReference")
        val h = x.optJSONObject("file")?.optJSONObject("hashes")
        return Item(
            id, if (parent?.optString("path")?.endsWith("/root:") == true) "root" else pre + parent?.optString("id").orEmpty(), name, x.has("folder") || x.has("package"), x.optLong("size"), mod,
            Core.parseIso(media.optString("takenDateTime")).takeIf { it > 0 } ?: Core.takenFromName(name).takeIf { it > 0 } ?: listOf(made, mod).filter { it > 0 }.minOrNull() ?: 0,
            if (r != null) "@" + o.getString("id") else h?.optString("quickXorHash").orEmpty(), (image ?: video)?.optInt("width") ?: 0, (image ?: video)?.optInt("height") ?: 0, video?.optLong("duration") ?: x.optJSONObject("audio")?.optLong("duration") ?: 0,
            if (r != null || drive.isNotEmpty()) 2 else if (o.has("shared")) 1 else 0)
    }

    private fun list(first: String, drive: String = "", f: (JSONObject) -> Unit) {
        var url = first
        while (url.isNotEmpty()) { val d = api(url); d.optJSONArray("value").objects().forEach(f); url = d.optString("@odata.nextLink") }
    }

    override fun quota(): Quota {
        val d = api("/me/drive")
        val q = d.optJSONObject("quota") ?: JSONObject()
        val u = d.optJSONObject("owner")?.optJSONObject("user") ?: JSONObject()
        return Quota(u.optString("email").ifEmpty { u.optString("displayName") }, q.optLong("used"), q.optLong("total"))
    }

    override fun children(id: String): List<Item> {
        val out = ArrayList<Item>()
        val drive = if ('|' in id) id.substringBefore('|') else ""
        list(at(id) + "/children?\$top=200&\$select=$FIELDS", drive) { out += item(it, drive).copy(parent = id) }
        return out
    }

    override fun item(id: String) = item(api(at(id)), if ('|' in id) id.substringBefore('|') else "")

    override fun changes(from: String, save: (String) -> Unit, sink: (List<Item>, List<String>) -> Unit): String {
        var url = from.ifEmpty { "/me/drive/root/delta?\$top=1000&\$select=$FIELDS" }
        while (true) {
            val d = api(url)
            val add = ArrayList<Item>(); val del = ArrayList<String>()
            for (o in d.optJSONArray("value").objects()) when {
                o.has("deleted") -> del += o.getString("id")
                o.has("root") -> App.prefs.put("koren", o.getString("id"))
                else -> add += item(o)
            }
            // rodič položek v kořeni přichází pod skutečným číslem kořene
            val rid = App.prefs.str("koren")
            sink(if (rid.isEmpty()) add else add.map { if (it.parent == rid) it.copy(parent = "root") else it }, del)
            val next = d.optString("@odata.nextLink")
            if (next.isEmpty()) return d.getString("@odata.deltaLink")
            save(next); url = next
        }
    }

    private fun own(i: Item, parent: String) = i.copy(parent = parent)

    override fun mkdir(parent: String, name: String): Item = try {
        own(item(api(at(parent) + "/children", "POST", JSONObject().put("name", name).put("folder", JSONObject()).put("@microsoft.graph.conflictBehavior", "fail")), drive(parent)), parent)
    } catch (e: CloudError) { if (e.code != 409) throw e; children(parent).first { it.dir && it.name.equals(name, true) } }
    private fun drive(id: String) = if ('|' in id) id.substringBefore('|') else ""

    override fun rename(item: Item, name: String) = api(mine(item), "PATCH", JSONObject().put("name", name)).let { if (item.hash.startsWith("@")) item.copy(name = name) else own(item(it, drive(item.id)), item.parent) }

    override fun move(item: Item, parent: String): Item = try {
        api(mine(item), "PATCH", JSONObject().put("name", item.name).put("parentReference", ref(parent))).let { if (item.hash.startsWith("@")) item.copy(parent = parent) else own(item(it, drive(item.id)), parent) }
    } catch (e: CloudError) { throw if (e.code == 409) CloudError("V cílové složce už ${item.name} je.", 409) else e }
    private fun ref(parent: String) = JSONObject().put("id", if (parent == "root") api("/me/drive/root?\$select=id").getString("id") else bare(parent)).also { if ('|' in parent) it.put("driveId", drive(parent)) }

    override fun copy(item: Item, parent: String, name: String) {
        val r = ref(parent)
        if (!r.has("driveId")) r.put("driveId", api("/me/drive?\$select=id").getString("id"))
        val where = raw(at(item.id) + "/copy", "POST", JSONObject().put("name", name).put("parentReference", r).toString().toRequestBody(JSON)).second
        if (where.isEmpty()) return
        // kopíruje server; adresa průběhu je bez přihlášení
        for (n in 0..600) {
            val s = Net.http.newCall(Request.Builder().url(where).build()).execute().use { x -> if (!x.isSuccessful) throw Net.error(x); runCatching { JSONObject(x.body!!.string()) }.getOrDefault(JSONObject()) }
            when (s.optString("status")) { "completed", "" -> return; "failed" -> throw CloudError(s.optJSONObject("error")?.optString("message").orEmpty().ifEmpty { "Kopírování se nepovedlo." }) }
            Thread.sleep(1000)
        }
    }

    override fun delete(item: Item) { try { api(mine(item), "DELETE") } catch (e: CloudError) { if (e.code != 404) throw e } }

    override fun url(id: String): String = api(at(id)).optString("@microsoft.graph.downloadUrl").ifEmpty { throw CloudError("Soubor nejde stáhnout.") }

    override fun upload(parent: String, name: String, src: Source, replace: Boolean, progress: Progress): Item {
        val target = at(parent) + ":/" + Uri.encode(name) + ":"
        val mode = if (replace) "replace" else "rename"
        if (src.size == 0L) return own(item(raw("$target/content?@microsoft.graph.conflictBehavior=$mode", "PUT", ByteArray(0).toRequestBody(BIN)).first, drive(parent)), parent)
        val s = api("$target/createUploadSession", "POST", JSONObject().put("item", JSONObject().put("@microsoft.graph.conflictBehavior", mode)
            .put("fileSystemInfo", JSONObject().put("createdDateTime", Core.iso(src.made)).put("lastModifiedDateTime", Core.iso(src.modified)))))
        val to = s.getString("uploadUrl")
        var pos = 0L
        var bad = 0
        try {
            while (true) {
                try {
                    src.open().use { f ->
                        skip(f, pos)
                        while (pos < src.size) {
                            val n = minOf(CHUNK.toLong(), src.size - pos).toInt()
                            val b = ByteArray(n)
                            var r = 0
                            while (r < n) { val k = f.read(b, r, n - r); if (k < 0) throw CloudError("Soubor se během nahrávání změnil."); r += k }
                            val start = pos
                            val body = Body(b, BIN) { progress(start + it) }
                            Net.http.newCall(Request.Builder().url(to).put(body).header("Content-Range", "bytes $pos-${pos + n - 1}/${src.size}").build()).execute().use { x ->
                                val t = x.body!!.string()
                                when {
                                    x.code == 200 || x.code == 201 -> { progress(src.size); return own(item(JSONObject(t), drive(parent)), parent) }
                                    x.code == 202 -> pos += n
                                    x.code == 416 -> throw IOException("posun")
                                    x.code == 429 || x.code >= 500 -> { Thread.sleep((x.header("Retry-After")?.toLongOrNull() ?: 3L).coerceAtMost(60) * 1000); throw IOException("server ${x.code}") }
                                    else -> throw CloudError(runCatching { JSONObject(t).getJSONObject("error").getString("message") }.getOrDefault("Nahrávání skončilo chybou ${x.code}."), x.code)
                                }
                            }
                            bad = 0
                        }
                    }
                    throw CloudError("OneDrive nahrání nepotvrdil.")
                } catch (e: CloudError) { throw e } catch (e: Cancelled) { throw e } catch (e: IOException) {
                    if (++bad > 5) throw e
                    Thread.sleep(1000L shl bad)
                    // zeptat se, co už server má, a navázat
                    runCatching { Net.http.newCall(Request.Builder().url(to).build()).execute().use { x -> if (x.isSuccessful) JSONObject(x.body!!.string()).optJSONArray("nextExpectedRanges")?.optString(0)?.substringBefore('-')?.toLongOrNull()?.let { pos = it } } }
                }
            }
        } catch (e: Cancelled) { runCatching { Net.http.newCall(Request.Builder().url(to).delete().build()).execute().close() }; throw e }
    }
    private fun skip(f: InputStream, n: Long) { var left = n; while (left > 0) { val k = f.skip(left); if (k <= 0) { if (f.read() < 0) return; left-- } else left -= k } }

    override fun thumb(id: String, px: Int, crop: Boolean): Request {
        val size = "c${px}x$px" + if (crop) "_crop" else ""
        return Request.Builder().url(graph + at(id) + "/thumbnails?select=$size").header("Authorization", "Bearer " + bearer()).build()
    }
    override fun thumbNext(r: Response): Request? {
        if (r.header("Content-Type")?.contains("json") != true) return null
        val o = JSONObject(r.body!!.string()).optJSONArray("value")?.optJSONObject(0) ?: throw CloudError("Náhled není.", 404)
        val u = o.keys().asSequence().mapNotNull { o.optJSONObject(it)?.optString("url") }.firstOrNull { it.isNotEmpty() } ?: throw CloudError("Náhled není.", 404)
        return Request.Builder().url(u).build()
    }

    override fun localHash(s: InputStream) = Core.quickXor(s)
    override fun remoteHash(item: Item) = item.hash

    override fun link(item: Item, edit: Boolean, expires: Long, password: String): String {
        var last: CloudError? = null
        for (scope in listOf("anonymous", "organization")) try {
            val b = JSONObject().put("type", if (edit) "edit" else "view").put("scope", scope)
            if (expires > 0) b.put("expirationDateTime", Core.iso(expires))
            if (password.isNotEmpty()) b.put("password", password)
            return api(at(item.id) + "/createLink", "POST", b).getJSONObject("link").getString("webUrl")
        } catch (e: CloudError) { if (e.code == 401) throw e; last = last ?: e }
        throw if (expires > 0 || password.isNotEmpty()) CloudError("Platnost a heslo odkazu dovolí OneDrive jen s předplatným Microsoft 365. " + last!!.message, last.code) else last!!
    }

    /** Kdo všechno má přístup, zjistí se po jednom souboru; sdílené soubory zná místní index. */
    override fun links(): List<Link> = Db.sharedByMe().map { Link(it.id, "", if (it.dir) "Složka" else Core.size(it.size), it) }

    override fun unshare(l: Link) {
        val i = l.item ?: return
        for (p in api(at(i.id) + "/permissions").optJSONArray("value").objects()) {
            if (p.optJSONArray("roles")?.toString()?.contains("owner") == true || p.has("inheritedFrom")) continue
            api(at(i.id) + "/permissions/" + Uri.encode(p.getString("id")), "DELETE")
        }
    }

    override fun versions(item: Item) = api(at(item.id) + "/versions").optJSONArray("value").objects().mapIndexed { n, v -> Version(v.getString("id"), Core.parseIso(v.optString("lastModifiedDateTime")), v.optLong("size"), n == 0) }
    override fun restoreVersion(item: Item, v: Version) { api(at(item.id) + "/versions/${v.id}/restoreVersion", "POST") }

    /** Koš OneDrive jiným aplikacím neukáže. Index si proto pamatuje, co z něj za posledních 30 dní zmizelo, a obnovit to Microsoft už dovolí. */
    override fun trash(): List<Trashed> = Db.gone()
    override fun restore(t: Trashed) {
        try { api(at(t.item.id) + "/restore", "POST", JSONObject()) } catch (e: CloudError) {
            throw when (e.code) {
                404 -> CloudError("Tenhle soubor už v koši OneDrivu není.", 404)
                400, 403, 405, 501 -> CloudError("Obnovu dovolí jen osobní OneDrive. Použijte koš na webu.", e.code)
                else -> e
            }
        }
    }
    override fun purge(t: Trashed?) = throw CloudError("Koš OneDrivu se vysypává na webu.")

    override fun albums(): List<Album> {
        val out = ArrayList<Album>()
        list("/drive/bundles?\$filter=bundle/album%20ne%20null") { o -> val b = o.optJSONObject("bundle"); out += Album(o.getString("id"), o.optString("name"), b?.optInt("childCount") ?: 0, b?.optJSONObject("album")?.optString("coverImageItemId").orEmpty()) }
        return out
    }
    override fun album(id: String): List<Item> { val out = ArrayList<Item>(); list("/drive/items/$id/children?\$top=200") { out += item(it) }; return out }
    override fun createAlbum(name: String, items: List<Item>) {
        api("/drive/bundles", "POST", JSONObject().put("name", name).put("@microsoft.graph.conflictBehavior", "rename").put("bundle", JSONObject().put("album", JSONObject()))
            .put("children", JSONArray(items.map { JSONObject().put("id", it.id) })))
    }
    override fun albumAdd(id: String, items: List<Item>) = items.forEach { api("/drive/bundles/$id/children", "POST", JSONObject().put("id", it.id)) }
    override fun albumRemove(id: String, items: List<Item>) = items.forEach { api("/drive/bundles/$id/children/${it.id}", "DELETE") }
    override fun deleteAlbum(id: String) { api("/drive/bundles/$id", "DELETE") }

    override fun search(q: String): List<Item> {
        val d = api("/me/drive/root/search(q='" + Uri.encode(q.replace("'", "''")) + "')?\$top=100")
        return d.optJSONArray("value").objects().map { item(it) }
    }
    override fun openLink(url: String): Item {
        val o = api("/shares/${Core.shareId(url)}/driveItem", head = "Prefer" to "redeemSharingLink")
        return item(o, o.optJSONObject("parentReference")?.optString("driveId").orEmpty()).copy(parent = "", shared = 2)
    }
}

/** Kus souboru s hlášením průběhu. */
class Body(private val b: ByteArray, private val type: okhttp3.MediaType, private val progress: Progress) : RequestBody() {
    override fun contentType() = type
    override fun contentLength() = b.size.toLong()
    override fun writeTo(sink: okio.BufferedSink) { var i = 0; while (i < b.size) { val n = minOf(1 shl 16, b.size - i); sink.write(b, i, n); i += n; progress(i.toLong()) } }
}
