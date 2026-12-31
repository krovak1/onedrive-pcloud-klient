package cz.marek.klient

/** Prohlížeč má po celou dobu života pageru stejný seznam. */
class Show(val items: List<Item>, val index: Int, val album: String = "") {
    var currentPage = index

    fun without(ids: Set<String>): Show? {
        val remaining = items.filterNot { it.id in ids }
        if (remaining.size == items.size) return this
        if (remaining.isEmpty()) return null
        // Během čekání na cloud mohl uživatel přelistovat na jinou fotku.
        val before = items.subList(0, currentPage.coerceIn(0, items.size)).count { it.id !in ids }
        return Show(remaining, before.coerceAtMost(remaining.lastIndex))
    }
}

/** Rezervace a uvolnění probíhají na hlavním vlákně, síťové volání mimo něj. */
class PendingDeletes {
    private val pending = mutableSetOf<String>()
    fun reserve(items: List<Item>) = items.filter { pending.add(it.id) }
    fun release(items: List<Item>) { items.forEach { pending.remove(it.id) } }
}
