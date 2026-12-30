package cz.marek.klient

import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableIntStateOf
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.setValue
import java.util.concurrent.locks.ReentrantLock

/** Udržuje místní index: poprvé projde celý cloud, potom si říká jen o změny. */
object Sync {
    var busy by mutableStateOf(false); private set
    /** Kolik položek už první průchod našel; 0 = neprobíhá. */
    var found by mutableIntStateOf(0); private set
    var quota by mutableStateOf<Quota?>(null)
    /** Přihlášení vypršelo, je potřeba se přihlásit znovu. */
    var expired by mutableStateOf(false)
    private val lock = ReentrantLock()

    val ready: Boolean get() = App.prefs.live { str("znacka") }.isNotEmpty()
    val last: Long get() = App.prefs.live { long("naposledy") }

    fun loadQuota() { val p = App.prefs.str("kvota").split('\n'); if (p.size == 3) App.ui { quota = Quota(p[0], p[1].toLong(), p[2].toLong()) } }

    /** Vrací, jestli se to povedlo. Souběžné volání se přeskočí. */
    fun run(): Boolean {
        val c = Cloud.now
        if (!c.logged() || !lock.tryLock()) return false
        App.ui { busy = true }
        try {
            refreshQuota()
            try { pull() } catch (_: Reset) { App.prefs.put("znacka", ""); App.prefs.put("rozdelane", ""); pull() }
            App.prefs.put("naposledy", System.currentTimeMillis())
            App.ui { expired = false }
            Files.afterSync()
            Widgets.update()
            return true
        } catch (e: CloudError) { if (e.code == 401) App.ui { expired = true }; throw e } finally { lock.unlock(); App.ui { busy = false; found = 0 } }
    }

    fun refreshQuota() { val q = Cloud.now.quota(); App.prefs.put("kvota", "${q.user}\n${q.used}\n${q.total}"); App.ui { quota = q } }

    private fun pull() {
        val p = App.prefs
        val from = p.str("znacka")
        if (from.isNotEmpty()) {
            // smazané až po zapsaných: přesunutá složka nesmí s sebou vzít obsah
            p.put("znacka", Cloud.now.changes(from, { p.put("znacka", it) }) { add, del -> Db.put(add); Db.drop(del) })
            return
        }
        val resume = p.str("rozdelane")
        if (resume.isEmpty()) p.put("prubeh", Db.gen() + 1)
        val g = Db.gen()
        var n = 0
        // číslo průběhu zůstává, takže přerušený první průchod OneDrivu naváže tam, kde skončil
        val mark = Cloud.now.changes(resume, { p.put("rozdelane", it) }) { add, del -> Db.put(add, g); Db.drop(del); n += add.size; App.ui { found = n } }
        Db.sweep(g)
        p.put("rozdelane", "")
        p.put("znacka", mark)
    }

    fun folder(id: String) = Db.folder(id, Cloud.now.children(id))

    fun logout() {
        Cloud.now.logout()
        Jobs.stop()
        Files.clear()
        Db.clear()
        for (k in listOf("znacka", "rozdelane", "kvota", "koren")) App.prefs.put(k, "")
        App.prefs.put("naposledy", 0L)
        App.prefs.put("zaloha", false)
        App.ui { quota = null; expired = false; Nav.reset() }
        Widgets.update()
    }
}
