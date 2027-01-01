package cz.marek.klient

import java.time.LocalDate
import java.time.LocalDateTime
import java.time.ZoneId
import org.junit.Assert.*
import org.junit.Test

class CoreTest {
    @Test fun mobileBackupRespectsIndividualRules() {
        val wifi = Rule("fotky", "Fotky", target = "Foto")
        val mobile = wifi.copy(id = "mobil", wifi = false)
        assertTrue(listOf(wifi, mobile.copy(on = false)).wifiOnly())
        assertFalse(listOf(wifi, mobile).wifiOnly())
        assertFalse(wifi.canUpload(true))
        assertTrue(wifi.canUpload(false))
        assertTrue(mobile.canUpload(true))
        assertFalse(mobile.copy(on = false).canUpload(true))
    }

    @Test fun changedConstraintsReplaceWaitingBackup() {
        assertEquals(androidx.work.ExistingWorkPolicy.REPLACE, backupPolicy(true, true))
        assertEquals(androidx.work.ExistingWorkPolicy.KEEP, backupPolicy(true, false))
        assertEquals(androidx.work.ExistingWorkPolicy.REPLACE, backupPolicy(false, false))
    }
    @Test fun searchLimits() {
        assertTrue(Core.validQuery("  fotky  z dovolené "))
        assertTrue(Core.validQuery("a ".repeat(64)))
        assertFalse(Core.validQuery("a ".repeat(65)))
        assertFalse(Core.validQuery("a ".repeat(1001)))
        assertFalse(Core.validQuery("a".repeat(513)))
    }
    private fun ms(y: Int, m: Int, d: Int, h: Int = 12, i: Int = 0, s: Int = 0) = LocalDateTime.of(y, m, d, h, i, s).atZone(ZoneId.systemDefault()).toInstant().toEpochMilli()

    @Test fun otisk() {        // srovnáno s knihovnou quickxorhash
        assertEquals("AAAAAAAAAAAAAAAAAAAAAAAAAAA=", Core.quickXor(ByteArray(0).inputStream()))
        assertEquals("SgAAAAAAAAAAAAAAAQAAAAAAAAA=", Core.quickXor("J".byteInputStream()))
        assertEquals("aCgDG9jwBhDc4Q1yawMZAAAAAAA=", Core.quickXor("hello world".byteInputStream()))
        assertEquals("ltfqIF7AUGxzOxkqo8CiytRojTg=", Core.quickXor(ByteArray(100003) { (it * 7 + it / 256).toByte() }.inputStream()))
        assertEquals("2aae6c35c94fcfb415dbe95f408b9ce91ee846ed", Core.sha1("hello world".byteInputStream()))
    }
    @Test fun datumZNazvu() {
        assertEquals(ms(2026, 8, 14, 15, 30, 12), Core.takenFromName("IMG_20260814_153012.jpg"))
        assertEquals(ms(2026, 8, 14, 15, 30, 12), Core.takenFromName("20260814_153012123.jpg"))
        assertEquals(ms(2024, 2, 29), Core.takenFromName("IMG-20240229-WA0003.jpg"))
        assertEquals(ms(2023, 12, 24, 18, 5, 9), Core.takenFromName("2023-12-24 18.05.09.jpg"))
        for (n in listOf("DSC_0042.jpg", "faktura 1234567890.jpg", "20261399.jpg", "IMG_20230230.jpg", "9920240115000099.jpg")) assertEquals(n, 0, Core.takenFromName(n))
    }
    @Test fun datumPorizeni() {
        val mod = ms(2026, 12, 31, 1); val exif = ms(2026, 5, 10, 9)
        assertEquals(exif, Core.taken("IMG_20260101_101112.jpg", exif, mod))
        assertEquals(ms(2026, 5, 10, 10, 11, 12), Core.taken("IMG_20260510_101112.jpg", mod, mod))
        assertEquals(ms(2026, 5, 10, 10, 11, 12), Core.taken("IMG_20260510_101112.jpg", 0, mod))
        assertEquals(mod, Core.taken("IMG-20261231-WA0001.jpg", mod, mod)); assertEquals(mod, Core.taken("DSC_1.jpg", 0, mod))
    }
    @Test fun razeni() {
        val l = listOf("Obrázek 10.jpg", "obrázek 2.jpg", "Čáp.txt", "Alena.txt").map { Item(it, "", it, false) } + Item("z", "", "Žába", true)
        assertEquals(listOf("Žába", "Alena.txt", "Čáp.txt", "obrázek 2.jpg", "Obrázek 10.jpg"), Core.sort(l, "name").map { it.name })
        Core.sort((1..300).map { Item("$it", "", "a${it * 37 % 101}b${it % 7}", it % 5 == 0, it.toLong()) }, "kind")
    }
    @Test fun nazvy() {
        assertEquals("a (2).jpg", Core.freeName("a.jpg", setOf("A.jpg", "a (1).jpg")))
        assertEquals("a_b.jpg", Core.safeName("a:b.jpg", true)); assertEquals("a:b.jpg", Core.safeName("a:b.jpg", false))
        assertTrue(Core.badName("a?", true).isNotEmpty()); assertEquals("", Core.badName("a?", false)); assertTrue(Core.badName(" ", false).isNotEmpty())
        assertEquals("x (konflikt 2026-08-14 15.30).docx", Core.conflictName("x.docx", ms(2026, 8, 14, 15, 30)))
    }
    @Test fun texty() {
        assertEquals("1,5 MB", Core.size(1_572_864)); assertEquals("0 B", Core.size(0)); assertEquals("100 kB", Core.size(102_400)); assertEquals("2 TB", Core.size(2L shl 40))
        assertEquals("1:05", Core.duration(65_000)); assertEquals("Před rokem", Core.years(1)); assertEquals("Před 3 lety", Core.years(3))
        assertEquals("prilis zlutoucky", Core.norm("Příliš ŽLUŤOUČKÝ"))
        assertEquals("u!aHR0cHM6Ly8xZHJ2Lm1zL3UvcyFBYmM_ZT0x", Core.shareId("https://1drv.ms/u/s!Abc?e=1"))
        assertEquals(1379575906000, Core.parseRfc("Thu, 19 Sep 2013 07:31:46 +0000"))
    }
    @Test fun slozkyZalohy() {
        val t = ms(2026, 3, 5)
        assertEquals("Obrázky/F/2026/03", Core.backupDir("/Obrázky/F/", "ym", t)); assertEquals("F/2026", Core.backupDir("F", "y", t)); assertEquals("F", Core.backupDir("F", "", t)); assertEquals("F", Core.backupDir("F", "strom", t))
    }
    @Test fun pravidla() {
        val r = Rule("a", "A", target = "F")
        assertTrue(r.wants("a.JPG", 5, 9)); assertTrue(r.wants("a.dng", 5, 9)); assertTrue(r.wants("a.mp4", 5, 9)); assertFalse(r.wants("a.pdf", 5, 9)); assertFalse(r.wants("a.jpg", 0, 9))
        assertFalse(r.copy(kinds = setOf(Core.PHOTO)).wants("a.dng", 5, 9)); assertFalse(r.copy(kinds = setOf(Core.RAW)).wants("a.jpg", 5, 9))
        assertTrue(r.copy(only = "pdf, .XLSX").wants("a.xlsx", 5, 9)); assertFalse(r.copy(only = "pdf, .XLSX").wants("a.jpg", 5, 9))
        assertFalse(r.copy(skip = "*.jpg").wants("a.jpg", 5, 9)); assertFalse(r.copy(maxMb = 1).wants("a.jpg", 1_048_577, 9)); assertFalse(r.copy(since = 10).wants("a.jpg", 5, 9))
        assertTrue(r.copy(kinds = emptySet()).wants("cokoli", 5, 9))
    }
    @Test fun domu() {
        assertEquals(HOME.map { it.first to true }, homeLayout(""))
        val l = homeLayout("nedavne,-misto,neznámé,misto"); assertEquals(listOf("nedavne" to true, "misto" to false), l.take(2)); assertEquals(HOME.size, l.size)
    }
    @Test fun galerie() {
        // k ─ a ─ b,  k ─ c
        val p = mapOf("a" to "k", "b" to "a", "c" to "k")
        fun r(only: Boolean, s: Set<String> = emptySet(), h: Set<String> = emptySet()) = Gallery.Rules(only, s, h, p)
        assertTrue(r(false).shows("b")); assertFalse(r(true).shows("b")); assertTrue(r(true, setOf("a")).shows("b")); assertFalse(r(true, setOf("a")).shows("c"))
        assertFalse(r(true, setOf("a"), setOf("b")).shows("b")); assertFalse(r(false, h = setOf("a")).shows("b"))
        assertEquals(emptySet<String>() to setOf("a"), r(false).flip("a"))
        assertEquals(emptySet<String>() to emptySet<String>(), r(false, h = setOf("a")).flip("a"))
        assertEquals(setOf("a") to emptySet<String>(), r(true).flip("a"))
        assertEquals(setOf("a") to setOf("b"), r(true, setOf("a")).flip("b"))
        assertEquals(emptySet<String>() to emptySet<String>(), r(true, setOf("a"), setOf("b")).flip("a"))
        val l = listOf("x.jpg" to "a", "cover.jpg" to "a", "y.jpg" to "c").map { (n, d) -> Item(n, d, n, false) }
        assertEquals(listOf("x.jpg"), Gallery.filter(l, r(true, setOf("a"))).map { it.name })
        val now = LocalDate.of(2026, 12, 30)
        val m = Gallery.memories(listOf(Item("1", "", "1.jpg", false, taken = ms(2023, 12, 30)), Item("2", "", "2.jpg", false, taken = ms(2026, 12, 30)), Item("3", "", "3.jpg", false, taken = ms(2025, 12, 29))), now)
        assertEquals(listOf(3), m.map { it.first })
    }
}
