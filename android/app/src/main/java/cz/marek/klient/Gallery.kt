package cz.marek.klient

import java.time.LocalDate

/** Výběr fotek pro galerii. */
object Gallery {
    private val COVER = setOf("cover", "folder", "front", "back", "albumart", "albumartsmall", "thumb", "thumbnail", "fanart", "poster", "backdrop", "banner", "logo", "disc")

    /**
     * Které složky galerie ukazuje. [only] = jen vybrané, jinak všechny. Rozhoduje nejbližší složka nad fotkou, u které si uživatel vybral;
     * ve vybrané složce jde proto vynechat jednu podsložku a naopak.
     */
    class Rules(val only: Boolean, val shown: Set<String>, val hidden: Set<String>, private val parents: Map<String, String>) {
        private val memo = HashMap<String, Boolean>()
        fun shows(id: String, depth: Int = 0): Boolean = memo[id] ?: (if (id in hidden) false else if (id in shown) true else parents[id]?.takeIf { depth < 60 }?.let { shows(it, depth + 1) } ?: !only).also { memo[id] = it }
        /** Nové výběry po přepnutí složky: (ukázané, skryté). Přepnutí platí i pro všechny podsložky. */
        fun flip(id: String): Pair<Set<String>, Set<String>> {
            val on = !shows(id)
            fun under(x: String): Boolean { var p: String? = x; var n = 0; while (p != null && n++ < 60) { if (p == id) return true; p = parents[p] }; return false }
            val s = shown.filterNot(::under).toSet(); val h = hidden.filterNot(::under).toSet()
            val same = Rules(only, s, h, parents).shows(id) == on
            return if (same) s to h else if (on) s + id to h else s to h + id
        }
    }
    fun rules() = App.prefs.run { Rules(bool("galerie_jen", false), set("ukazane"), set("skryte"), Db.parents()) }
    fun flip(id: String) { val (s, h) = rules().flip(id); App.prefs.put("ukazane", s); App.prefs.put("skryte", h); Db.changed(); Widgets.update() }
    /** Pro obrazovky: změní se s každou změnou výběru. */
    val key: String get() = App.prefs.live { "${bool("galerie_jen", false)} ${set("ukazane").sorted()} ${set("skryte").sorted()}" }

    private fun cover(i: Item) = i.name.startsWith(".") || i.name.substringBeforeLast('.').lowercase() in COVER
    /** Fotky a videa z vybraných složek, bez obalů desek a plakátů. */
    fun load(): List<Item> = filter(Db.media(), rules())
    fun filter(l: List<Item>, r: Rules): List<Item> = l.filter { !cover(it) && r.shows(it.parent) }
    /** Kolik fotek a videí je ve složkách včetně podsložek, bez ohledu na výběr. */
    fun counts(): Map<String, Int> {
        val parents = Db.parents(); val out = HashMap<String, Int>()
        Db.media().filter { !cover(it) }.groupingBy { it.parent }.eachCount().forEach { (id, n) -> var p: String? = id; var k = 0; while (p != null && k++ < 60) { out.merge(p, n, Int::plus); p = parents[p] } }
        return out
    }

    fun days(l: List<Item>): List<Pair<LocalDate, List<Item>>> = l.groupBy { Core.day(it.taken) }.toSortedMap(reverseOrder()).toList()

    /** Fotky z tohoto dne v minulých letech: (před kolika lety, fotky). */
    fun memories(l: List<Item>, now: LocalDate): List<Pair<Int, List<Item>>> =
        l.filter { val d = Core.day(it.taken); d.year < now.year && d.monthValue == now.monthValue && d.dayOfMonth == now.dayOfMonth }.groupBy { now.year - Core.day(it.taken).year }.toSortedMap().toList()

    /** Složky s fotkami, od nejnovější. */
    fun folders(l: List<Item>): List<Pair<String, List<Item>>> = l.groupBy { it.parent }.toList().filter { it.second.size > 1 }.sortedByDescending { it.second[0].taken }
}
