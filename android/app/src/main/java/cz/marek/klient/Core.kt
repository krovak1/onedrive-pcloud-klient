package cz.marek.klient

import java.io.InputStream
import java.security.MessageDigest
import java.text.Normalizer
import java.time.Instant
import java.time.LocalDate
import java.time.LocalDateTime
import java.time.ZoneId
import java.time.ZoneOffset
import java.time.format.DateTimeFormatter
import java.util.Base64
import java.util.Locale

/** Soubor nebo složka v cloudu. Číslování je z cloudu, u pCloudu s předponou d (složka) a f (soubor). */
data class Item(
    val id: String, val parent: String, val name: String, val dir: Boolean, val size: Long = 0,
    val modified: Long = 0, val taken: Long = 0, val hash: String = "", val w: Int = 0, val h: Int = 0, val dur: Long = 0,
    /** 0 = jen moje, 1 = sdílím, 2 = sdílí někdo se mnou */
    val shared: Int = 0,
) {
    val kind: Int get() = if (dir) Core.DIR else Core.kind(name)
    val media: Boolean get() = kind == Core.PHOTO || kind == Core.VIDEO
}

/** Čistá logika bez Androidu, ať se dá zkoušet na počítači. */
object Core {
    const val DIR = 0
    const val PHOTO = 1
    const val VIDEO = 2
    const val AUDIO = 3
    const val PDF = 4
    const val DOC = 5
    const val SHEET = 6
    const val SLIDES = 7
    const val ZIP = 8
    const val TEXT = 9
    const val OTHER = 10
    /** Jen pro výběr typů k nahrání: surové fotky zvlášť. */
    const val RAW = 11
    private val RAWS = setOf("dng", "cr2", "cr3", "nef", "arw", "orf", "rw2", "raf")
    val TEMP = setOf("tmp", "part", "crdownload", "odtmp", "partial")
    fun type(name: String) = if (ext(name) in RAWS) RAW else kind(name)
    /** „jpg, .PNG heic“ → jpg, png, heic */
    fun exts(s: String): Set<String> = s.lowercase().split(',', ';', ' ', '\n').map { it.trim().removePrefix("*").removePrefix(".") }.filter { it.isNotEmpty() }.toSet()

    private val CS = Locale("cs", "CZ")
    private val EXT: Map<String, Int> = buildMap {
        fun add(k: Int, s: String) = s.split(' ').forEach { put(it, k) }
        add(PHOTO, "jpg jpeg png gif webp bmp heic heif avif tif tiff dng cr2 cr3 nef arw orf rw2 raf")
        add(VIDEO, "mp4 m4v mov mkv avi webm 3gp 3g2 mpg mpeg ts mts m2ts wmv flv")
        add(AUDIO, "mp3 flac ogg opus m4a aac wav wma aiff mid")
        add(PDF, "pdf")
        add(DOC, "doc docx odt rtf dotx pages epub")
        add(SHEET, "xls xlsx xlsm ods csv numbers")
        add(SLIDES, "ppt pptx pps ppsx odp key")
        add(ZIP, "zip rar 7z tar gz bz2 xz zst rpm deb apk iso")
        add(TEXT, "txt md log json xml html htm css js kt java py sh bat ini cfg conf yml yaml c cpp h srt sub nfo")
    }
    private val MIME = mapOf(
        "jpg" to "image/jpeg", "jpeg" to "image/jpeg", "png" to "image/png", "gif" to "image/gif", "webp" to "image/webp", "heic" to "image/heic", "heif" to "image/heif", "avif" to "image/avif", "bmp" to "image/bmp", "dng" to "image/x-adobe-dng",
        "mp4" to "video/mp4", "m4v" to "video/mp4", "mov" to "video/quicktime", "mkv" to "video/x-matroska", "avi" to "video/x-msvideo", "webm" to "video/webm", "3gp" to "video/3gpp",
        "mp3" to "audio/mpeg", "flac" to "audio/flac", "ogg" to "audio/ogg", "opus" to "audio/ogg", "m4a" to "audio/mp4", "aac" to "audio/aac", "wav" to "audio/wav",
        "pdf" to "application/pdf", "doc" to "application/msword", "docx" to "application/vnd.openxmlformats-officedocument.wordprocessingml.document",
        "xls" to "application/vnd.ms-excel", "xlsx" to "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
        "ppt" to "application/vnd.ms-powerpoint", "pptx" to "application/vnd.openxmlformats-officedocument.presentationml.presentation",
        "odt" to "application/vnd.oasis.opendocument.text", "ods" to "application/vnd.oasis.opendocument.spreadsheet", "odp" to "application/vnd.oasis.opendocument.presentation",
        "txt" to "text/plain", "md" to "text/plain", "log" to "text/plain", "csv" to "text/csv", "json" to "application/json", "xml" to "text/xml", "html" to "text/html", "htm" to "text/html",
        "zip" to "application/zip", "rar" to "application/vnd.rar", "7z" to "application/x-7z-compressed", "apk" to "application/vnd.android.package-archive", "epub" to "application/epub+zip",
    )

    fun ext(name: String) = name.substringAfterLast('.', "").lowercase()
    fun kind(name: String) = EXT[ext(name)] ?: OTHER
    fun mime(name: String): String = MIME[ext(name)] ?: when (kind(name)) { PHOTO -> "image/*"; VIDEO -> "video/*"; AUDIO -> "audio/*"; TEXT -> "text/plain"; else -> "application/octet-stream" }

    /** Bez diakritiky a velikosti písmen, pro hledání. */
    fun validQuery(q: String) = q.length <= 512 && q.split(' ').count { it.isNotEmpty() } <= 64

    fun norm(s: String): String = Normalizer.normalize(s, Normalizer.Form.NFD).replace(Regex("\\p{Mn}+"), "").lowercase()

    fun size(b: Long): String {
        if (b < 1000) return "$b B"
        var v = b / 1024.0
        for (u in listOf("kB", "MB", "GB")) { if (v < 1000) return num(v) + " " + u; v /= 1024 }
        return num(v) + " TB"
    }
    private fun num(v: Double) = if (v >= 100) "%.0f".format(CS, v) else if (v >= 10) "%.1f".format(CS, v).removeSuffix(",0") else "%.2f".format(CS, v).trimEnd('0').removeSuffix(",")

    fun plural(n: Int, one: String, few: String, many: String) = "$n " + if (n == 1) one else if (n in 2..4) few else many
    fun items(n: Int) = plural(n, "položka", "položky", "položek")

    private val D = DateTimeFormatter.ofPattern("d. M. yyyy", CS)
    private val DT = DateTimeFormatter.ofPattern("d. M. yyyy H:mm", CS)
    private fun at(ms: Long) = Instant.ofEpochMilli(ms).atZone(ZoneId.systemDefault())
    fun date(ms: Long): String = if (ms <= 0) "" else at(ms).format(D)
    fun time(ms: Long): String = if (ms <= 0) "" else at(ms).format(DT)
    fun day(ms: Long): LocalDate = at(ms).toLocalDate()
    val MONTHS = listOf("leden", "únor", "březen", "duben", "květen", "červen", "červenec", "srpen", "září", "říjen", "listopad", "prosinec")
    private val DAYS = listOf("Pondělí", "Úterý", "Středa", "Čtvrtek", "Pátek", "Sobota", "Neděle")
    fun month(d: LocalDate) = MONTHS[d.monthValue - 1].replaceFirstChar { it.uppercase() } + " ${d.year}"
    fun dayName(d: LocalDate, now: LocalDate = LocalDate.now()) = when (d) {
        now -> "Dnes"
        now.minusDays(1) -> "Včera"
        else -> DAYS[d.dayOfWeek.value - 1] + " ${d.dayOfMonth}. ${d.monthValue}." + if (d.year != now.year) " ${d.year}" else ""
    }
    fun duration(ms: Long): String { val s = ms / 1000; return if (s >= 3600) "%d:%02d:%02d".format(s / 3600, s / 60 % 60, s % 60) else "%d:%02d".format(s / 60, s % 60) }
    fun years(n: Int) = "Před " + if (n == 1) "rokem" else "$n lety"

    fun iso(ms: Long): String = DateTimeFormatter.ISO_INSTANT.format(Instant.ofEpochSecond(ms / 1000))
    fun parseIso(s: String): Long = if (s.isEmpty()) 0 else runCatching { Instant.parse(s).toEpochMilli() }.getOrDefault(0)
    /** Datum z pCloudu: Thu, 19 Sep 2013 07:31:46 +0000 */
    fun parseRfc(s: String): Long = if (s.isEmpty()) 0 else runCatching { Instant.from(DateTimeFormatter.RFC_1123_DATE_TIME.parse(s)).toEpochMilli() }.getOrDefault(0)

    private val STAMP = Regex("(?<!\\d)((?:19|20)\\d\\d)[-_.]?(0[1-9]|1[0-2])[-_.]?([0-2]\\d|3[01])(?:[-_ .T]+([01]\\d|2[0-3])[-_.:h]?([0-5]\\d)[-_.:m]?([0-5]\\d))?(?!\\d{5})")
    /** Datum pořízení z názvu, třeba IMG_20260814_153012.jpg nebo IMG-20260814-WA0003.jpg. 0 = v názvu není. */
    fun takenFromName(name: String, zone: ZoneId = ZoneId.systemDefault()): Long {
        val m = STAMP.find(name) ?: return 0
        val g = m.groupValues
        return runCatching {
            val d = LocalDate.of(g[1].toInt(), g[2].toInt(), g[3].toInt())
            val t = if (g[4].isEmpty()) d.atTime(12, 0) else LocalDateTime.of(d, java.time.LocalTime.of(g[4].toInt(), g[5].toInt(), g[6].toInt()))
            t.atZone(zone).toInstant().toEpochMilli().takeIf { it < System.currentTimeMillis() + 86_400_000 } ?: 0
        }.getOrDefault(0)
    }

    /** Datum pořízení fotky v telefonu. Starší Android vydává za pořízení i pouhou změnu souboru (třeba po zkopírování); pak platí datum z názvu. */
    fun taken(name: String, exif: Long, modified: Long): Long {
        if (exif > 0 && kotlin.math.abs(exif - modified) > 2000) return exif
        val n = takenFromName(name)
        return if (n > 0 && (modified <= 0 || day(n) != day(modified))) n else if (exif > 0) exif else modified
    }

    /** Přirozené řazení: Obrázek 2 před Obrázek 10, bez ohledu na diakritiku. */
    val byName = Comparator<String> { a, b -> natural(norm(a), norm(b)).let { if (it != 0) it else a.compareTo(b) } }
    private fun natural(a: String, b: String): Int {
        var i = 0; var j = 0
        while (i < a.length && j < b.length) {
            if (a[i].isDigit() && b[j].isDigit()) {
                val x = a.substring(i).takeWhile { it.isDigit() }; val y = b.substring(j).takeWhile { it.isDigit() }
                val p = x.trimStart('0'); val q = y.trimStart('0')
                if (p.length != q.length) return p.length - q.length
                p.compareTo(q).let { if (it != 0) return it }
                i += x.length; j += y.length
            } else { if (a[i] != b[j]) return a[i].compareTo(b[j]); i++; j++ }
        }
        return (a.length - i) - (b.length - j)
    }

    val SORTS = listOf("name" to "Název A–Z", "name-" to "Název Z–A", "date-" to "Nejnovější", "date" to "Nejstarší", "size-" to "Největší", "size" to "Nejmenší", "kind" to "Typ")
    fun sort(l: List<Item>, by: String): List<Item> {
        val name = Comparator<Item> { a, b -> byName.compare(a.name, b.name) }
        val c = when (by) {
            "name-" -> name.reversed()
            "date-" -> compareByDescending<Item> { it.modified }.then(name)
            "date" -> compareBy<Item> { it.modified }.then(name)
            "size-" -> compareByDescending<Item> { it.size }.then(name)
            "size" -> compareBy<Item> { it.size }.then(name)
            "kind" -> compareBy<Item> { it.kind }.thenBy { ext(it.name) }.then(name)
            else -> name
        }
        return l.sortedWith(compareByDescending<Item> { it.dir }.then(c))
    }

    /** Proč takový název nejde použít; prázdné = jde. OneDrive navíc nedovolí znaky zakázané ve Windows. */
    fun badName(s: String, od: Boolean): String = when {
        s.isBlank() -> "Zadejte název."
        s.length > 250 -> "Název je moc dlouhý."
        '/' in s -> "Název nesmí obsahovat lomítko."
        od && s.any { it in "\"*:<>?\\|" } -> "OneDrive v názvu nedovolí znaky \" * : < > ? \\ |"
        s != s.trim() || s.endsWith(".") -> "Název nesmí začínat ani končit mezerou nebo tečkou."
        else -> ""
    }
    /** Opraví název z telefonu, který by cloud odmítl. */
    fun safeName(s: String, od: Boolean): String {
        var x = s.replace('/', '_').trim().trimEnd('.')
        if (od) x = x.map { if (it in "\"*:<>?\\|") '_' else it }.joinToString("")
        return x.ifEmpty { "soubor" }
    }
    /** Fotka.jpg → Fotka (2).jpg */
    fun numbered(name: String, n: Int): String { val e = name.substringAfterLast('.', ""); val b = if (e.isEmpty()) name else name.dropLast(e.length + 1); return "$b ($n)" + if (e.isEmpty()) "" else ".$e" }
    fun freeName(name: String, used: Set<String>): String { val u = used.map { it.lowercase() }.toSet(); if (name.lowercase() !in u) return name; var n = 1; while (true) { val x = numbered(name, n++); if (x.lowercase() !in u) return x } }
    fun conflictName(name: String, now: Long = System.currentTimeMillis()): String {
        val e = name.substringAfterLast('.', ""); val b = if (e.isEmpty()) name else name.dropLast(e.length + 1)
        return b + " (konflikt " + at(now).format(DateTimeFormatter.ofPattern("yyyy-MM-dd HH.mm")) + ")" + if (e.isEmpty()) "" else ".$e"
    }

    /** Složka zálohy podle data pořízení: "" = vše dohromady, y = rok, ym = rok/měsíc. */
    fun backupDir(base: String, by: String, taken: Long): String {
        val d = day(taken)
        val b = base.trim('/')
        return when (by) { "y" -> "$b/${d.year}"; "ym" -> "$b/${d.year}/%02d".format(d.monthValue); else -> b }
    }

    /** Odkaz ze sdílení → označení pro Microsoft Graph. */
    fun shareId(url: String): String = "u!" + Base64.getUrlEncoder().withoutPadding().encodeToString(url.trim().toByteArray())

    fun sha1(s: InputStream): String { val d = MessageDigest.getInstance("SHA-1"); read(s) { b, n -> d.update(b, 0, n) }; return d.digest().joinToString("") { "%02x".format(it) } }
    fun quickXor(s: InputStream): String { val q = QuickXor(); read(s) { b, n -> q.update(b, n) }; return q.done() }
    private inline fun read(s: InputStream, f: (ByteArray, Int) -> Unit) { val b = ByteArray(1 shl 16); while (true) { val n = s.read(b); if (n < 0) break; f(b, n) } }

    val utc: ZoneOffset = ZoneOffset.UTC
}

/** QuickXorHash, otisk souborů OneDrive: 160 bitů, každý bajt se přičte (xor) posunutý o 11 bitů proti předchozímu, nakonec délka. */
class QuickXor {
    private val v = ByteArray(20)
    private var len = 0L
    private var bit = 0

    fun update(b: ByteArray, n: Int) {
        for (i in 0 until n) {
            val x = b[i].toInt() and 0xff
            val at = bit shr 3
            val sh = bit and 7
            v[at] = (v[at].toInt() xor (x shl sh)).toByte()
            if (sh > 0) { val q = if (at == 19) 0 else at + 1; v[q] = (v[q].toInt() xor (x ushr (8 - sh))).toByte() }
            bit += 11
            if (bit >= 160) bit -= 160
        }
        len += n
    }

    fun done(): String {
        val r = v.copyOf()
        for (i in 0..7) r[12 + i] = (r[12 + i].toInt() xor (len ushr (8 * i)).toInt()).toByte()
        return Base64.getEncoder().encodeToString(r)
    }
}
