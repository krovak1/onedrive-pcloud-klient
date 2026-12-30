package cz.marek.klient

import android.os.Build
import androidx.test.core.app.ApplicationProvider
import androidx.test.ext.junit.runners.AndroidJUnit4
import java.io.File
import java.net.ServerSocket
import java.net.URL
import org.json.JSONObject
import org.junit.After
import org.junit.Assert.*
import org.junit.Before
import org.junit.Test
import org.junit.runner.RunWith

/** Skutečný klient proti náhradnímu serveru (scripts/ci-server.py), v každé variantě aplikace její cloud. Běží na počítači i v emulátoru; tam server čeká na portu 8099. */
@RunWith(AndroidJUnit4::class)
class CloudTest {
    private val pc = Build.FINGERPRINT.contains("robolectric")
    private val port = if (pc) ServerSocket(0).use { it.localPort } else 8099
    private val base = if (pc) "http://127.0.0.1:$port" else "http://10.0.2.2:$port"
    private var srv: Process? = null
    private val c get() = Cloud.now
    private fun state() = JSONObject(URL("$base/stav").readText()).getJSONObject("soubory")
    private fun find(path: String): Item { var id = c.root; var i: Item? = null; for (p in path.split('/')) { i = Db.children(id).firstOrNull { it.name == p } ?: throw AssertionError("chybí $path v ${Db.children(id).map { it.name }}"); id = i.id }; return i!! }

    @Before fun start() {
        ApplicationProvider.getApplicationContext<App>()
        if (pc) srv = ProcessBuilder("python3", File("../scripts/ci-server.py").canonicalPath, "$port").redirectErrorStream(true).redirectOutput(File("build/server-${BuildConfig.CLOUD}.log")).start()
        for (n in 0..150) { if (runCatching { state() }.isSuccess) break; Thread.sleep(200) }
        URL("$base/znovu").readText()
        for (k in listOf("znacka", "rozdelane", "koren", "pravidla")) App.prefs.put(k, "")
        for (k in listOf("ukazane", "skryte")) App.prefs.put(k, emptySet())
        App.prefs.put("galerie_jen", false); App.prefs.put("zaloha", false)
        Db.clear(); Files.clear(); Backup.forgetDirs()
        App.prefs.put("test", base)
        c.inject("""{"token":"T","refresh":"R","host":"x"}""")
        Sync.run()
    }
    @After fun stop() { if (pc) { srv?.destroy(); Db.close() } }

    @Test fun indexAZmeny() {
        assertEquals(state().length(), Db.media().size + Db.search("", Core.PDF).size + Db.search("", Core.DOC).size + Db.search("", Core.SHEET).size + Db.search("", Core.TEXT).size + Db.search("", Core.ZIP).size + Db.search("", Core.AUDIO).size)
        assertEquals("Obrázky/Z fotoaparátu", Db.path(find("Obrázky/Z fotoaparátu").id).joinToString("/") { it.name })
        assertTrue(Gallery.load().none { it.name == "cover.jpg" })
        assertEquals(listOf(1, 3, 6), Gallery.memories(Gallery.load(), java.time.LocalDate.now()).map { it.first })
        assertEquals(1, Db.search("smlouva").size); assertEquals(1, Db.search("POZNAMKY").size); assertEquals(0, Db.search("100%").size)
        URL("$base/pridej?cesta=/Dokumenty/z%20pocitace.txt").readText()
        Sync.run(); find("Dokumenty/z pocitace.txt")
        // výpis složky ze serveru se shoduje s indexem
        for (p in listOf("Dokumenty", "Obrázky")) { val d = find(p); assertEquals(Db.children(d.id).toSet(), c.children(d.id).toSet()) }
        assertNotNull(Sync.quota)
    }

    @Test fun operace() {
        val doc = find("Dokumenty")
        val d = c.mkdir(doc.id, "Nová"); Db.put(listOf(d)); assertTrue(d.dir); assertEquals(doc.id, d.parent)
        assertEquals(d.id, c.mkdir(doc.id, "Nová").id)
        val t = find("Dokumenty/Poznámky.txt")
        val r = c.rename(t, "Seznam.txt"); assertEquals("Seznam.txt", r.name); assertEquals(t.id, r.id); assertEquals(doc.id, r.parent); Db.put(listOf(r))
        val m = c.move(r, d.id); assertEquals(d.id, m.parent); Db.put(listOf(m))
        c.copy(m, doc.id, "Kopie.txt"); Sync.folder(doc.id); val k = find("Dokumenty/Kopie.txt")
        // přesun na místo, kde soubor stejného jména je, nesmí nic přepsat
        val same = c.rename(k, "Seznam.txt")
        try { c.move(same, d.id); fail("přepsalo by soubor") } catch (e: CloudError) { assertEquals(409, e.code) }
        c.copy(d, c.root, "Kopie složky"); Sync.run(); find("Kopie složky/Seznam.txt")
        // smazaná složka zmizí i s obsahem a jde obnovit
        c.delete(d); Db.drop(listOf(d.id)); assertNull(Db.get(m.id))
        Sync.run()
        val bin = c.trash(); val back = bin.first { it.item.name == "Nová" }
        c.restore(back); Sync.run(); find("Dokumenty/Nová")
        if (c.canPurge) { c.delete(find("Začínáme.pdf")); c.purge(null); assertTrue(c.trash().isEmpty()) }
    }

    @Test fun prenosy() {
        val doc = find("Dokumenty")
        val data = ByteArray(23_000_000) { (it * 31 + it / 7).toByte() }          // u OneDrivu na tři části
        val when1 = 1_700_000_000_000L
        var last = 0L
        val i = c.upload(doc.id, "Velký soubor #1.bin", Source(data.size.toLong(), when1) { data.inputStream() }, false) { assertTrue(it >= 0); last = it }
        assertEquals(data.size.toLong(), i.size); assertEquals(data.size.toLong(), last); assertEquals(doc.id, i.parent); assertEquals(when1, i.modified)
        assertEquals(c.localHash(data.inputStream()).lowercase(), c.remoteHash(i).lowercase())
        // stejný název bez přepsání dostane číslo, s přepsáním zůstane a přibude verze
        val two = c.upload(doc.id, "Velký soubor #1.bin", Source(5, when1) { "ahoj1".byteInputStream() }, false) {}
        assertNotEquals(i.name, two.name)
        val rep = c.upload(doc.id, "Velký soubor #1.bin", Source(5, when1) { "ahoj2".byteInputStream() }, true) {}
        assertEquals(i.id, rep.id); assertEquals(5, rep.size)
        val v = c.versions(rep); assertEquals(2, v.size); assertTrue(v[0].current)
        c.restoreVersion(rep, v[1]); assertEquals(data.size.toLong(), c.item(i.id).size)
        c.upload(doc.id, "prázdný.txt", Source(0, when1) { ByteArray(0).inputStream() }, false) {}.let { assertEquals(0, it.size) }
        // stažení i navázání na přerušené
        val f = File(App.ctx.cacheDir, "x/a.bin"); f.parentFile!!.mkdirs(); File(f.path + ".part").writeBytes(data.copyOf(9_000_000))
        Net.download({ c.url(i.id) }, f, data.size.toLong()) {}
        assertArrayEquals(data, f.readBytes())
        try { c.upload(doc.id, "zrušený.bin", Source(data.size.toLong(), when1) { data.inputStream() }, false) { if (it > 1_000_000) throw Cancelled() }; fail() } catch (_: Cancelled) { }
        assertFalse(state().has("Dokumenty/zrušený.bin"))
        // fronta: nahrání i stažení
        val q = File(App.ctx.filesDir, "fronta/1/z fronty.txt"); q.parentFile!!.mkdirs(); q.writeText("fronta")
        Db.addJob(true, "z fronty.txt", q.path, doc.id, 6, when1, when1); Jobs.work(Db.takeJob()!!)
        assertEquals(Db.DONE, Db.jobs()[0].state); assertEquals(6, state().getInt("Dokumenty/z fronty.txt")); assertFalse(q.exists())
    }

    @Test fun nahledyASdileni() {
        val i = Gallery.load()[0]
        for ((px, crop) in listOf(360 to true, 1600 to false, 200 to true, 1000 to false)) {
            val b = Net.http.newCall(c.thumb(i.id, px, crop)).execute().use { r -> val n = c.thumbNext(r); if (n == null) r.body!!.bytes() else Net.http.newCall(n).execute().use { it.body!!.bytes() } }
            assertEquals("náhled $px", 0xFF.toByte(), b[0])
        }
        val s = find("Dokumenty/Smlouva.docx"); assertEquals(1, s.shared)
        assertTrue(c.links().any { it.item?.id == s.id })
        val p = find("Dokumenty/Faktura 2026.pdf"); assertTrue(c.link(p, false, 0, "").startsWith("https://"))
        Sync.run()
        c.links().filter { it.item?.id == p.id || it.item?.id == s.id }.also { assertEquals(2, it.size) }.forEach { c.unshare(it) }
        if (c.hasAlbums) {
            val l = Gallery.load().take(3); c.createAlbum("Léto", l); val a = c.albums()[0]
            assertEquals("Léto", a.name); assertEquals(3, c.album(a.id).size)
            c.albumRemove(a.id, l.take(1)); c.albumAdd(a.id, Gallery.load().drop(5).take(2)); assertEquals(4, c.album(a.id).size); c.deleteAlbum(a.id); assertTrue(c.albums().isEmpty())
        }
    }

    @Test fun nahravaniPodlePravidel() {
        assertEquals(if (c.id == "od") "Obrázky/Z fotoaparátu" else "Data/Obrázky/Z fotoaparátu", Backup.rules()[0].target)
        val root = File(App.ctx.filesDir, "telefon/Stažené"); File(root, "Práce/2026").mkdirs()
        File(root, "a.pdf").writeText("pdf"); File(root, "b.apk").writeText("apk"); File(root, "Práce/2026/c.xlsx").writeText("tabulka 1"); File(root, ".skryté.pdf").writeText("x"); File(root, "d.pdf.part").writeText("x")
        val r = Rule("s", "S", true, false, setOf(root.path), true, setOf(Core.PDF, Core.SHEET), target = "Zálohy/Telefon", by = "strom")
        assertEquals(setOf("a.pdf", "c.xlsx"), Backup.walk(r).filter { r.wants(it.name, it.size, it.taken) }.map { it.name }.toSet())
        assertEquals(setOf("a.pdf"), Backup.walk(r.copy(deep = false)).filter { r.wants(it.name, it.size, it.taken) }.map { it.name }.toSet())
        assertEquals(r, Rule.of(JSONObject(r.json().toString())))
        fun send() = Backup.walk(r).filter { r.wants(it.name, it.size, it.taken) && it.key !in Db.backedUp() }.onEach { Backup.one(it, r) {} }.size
        assertEquals(2, send()); assertEquals(0, send())
        assertEquals(3, state().getInt("Zálohy/Telefon/a.pdf")); assertEquals(9, state().getInt("Zálohy/Telefon/Práce/2026/c.xlsx")); assertFalse(state().has("Zálohy/Telefon/b.apk"))
        // změněný soubor nahradí svou zálohu
        File(root, "Práce/2026/c.xlsx").writeText("tabulka 22"); assertEquals(1, send())
        assertEquals(10, state().getInt("Zálohy/Telefon/Práce/2026/c.xlsx")); assertEquals(2, state().keys().asSequence().count { it.startsWith("Zálohy/Telefon") })
        // cizí soubor stejného jména se nepřepíše
        val n = state().length()
        URL("$base/pridej?cesta=/Zálohy/Telefon/e.pdf").readText(); Sync.run()
        File(root, "e.pdf").writeText("moje"); assertEquals(1, send()); assertEquals(n + 2, state().length()); assertEquals(4, state().getInt("Zálohy/Telefon/e.pdf"))
        // fotka, která v cloudu už je jinde, se podruhé nenahraje
        val i = find("Obrázky/Dovolená Šumava/Šumava 1.jpg"); val f = File(root, i.name); Net.download({ c.url(i.id) }, f, i.size) {}
        val m = Media(0, false, i.name, "b", "Camera", i.size, i.taken, f.lastModified(), f.path)
        val before = state().length(); assertEquals(i.id, Backup.one(m, Backup.rules()[0]) {}); assertEquals(before, state().length())
        // offline kopie a její obnovení
        Db.setOffline(find("Dokumenty").id, true); val miss = Files.missing(); assertTrue(miss.size >= 6); miss.forEach { Files.fetchOffline(it) {} }; assertTrue(Files.missing().isEmpty())
        assertEquals("Nakoupit", Files.local(find("Dokumenty/Poznámky.txt"))!!.readText().substringBefore(' '))
        Db.setOffline(find("Dokumenty").id, false); Files.afterSync(); assertEquals(0L, Files.offlineSize())
        // úprava otevřeného souboru se vrátí do cloudu
        val t = find("Dokumenty/Poznámky.txt"); val o = Files.prepare(t); o.writeText("změna z jiné aplikace"); o.setLastModified(System.currentTimeMillis() - 5000)
        Files.checkOpened(); Jobs.work(Db.takeJob()!!); assertEquals("změna z jiné aplikace".toByteArray().size, state().getInt("Dokumenty/Poznámky.txt"))
    }
}
