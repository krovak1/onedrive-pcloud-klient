package cz.marek.klient

import android.content.ContentValues
import android.content.Context
import android.database.Cursor
import android.database.sqlite.SQLiteDatabase
import android.database.sqlite.SQLiteOpenHelper
import android.os.Handler
import android.os.Looper
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableIntStateOf
import androidx.compose.runtime.setValue

/** Jeden přenos ve frontě. */
data class Job(val id: Long, val up: Boolean, val name: String, val src: String, val target: String, val size: Long, val state: Int, val error: String, val time: Long, val modified: Long, val made: Long, val replace: Boolean, val hash: String)

/** Místní index celého cloudu: seznamy, galerie, hledání i nedávné jdou z něj a fungují bez připojení. */
object Db {
    private lateinit var h: SQLiteOpenHelper
    private val db: SQLiteDatabase get() = h.writableDatabase
    /** Změní se při každé změně dat; obrazovky podle něj čtou znovu. */
    var rev by mutableIntStateOf(0)
        private set
    private val main = Handler(Looper.getMainLooper())
    @Volatile private var waiting = false

    const val WAIT = 0
    const val RUN = 1
    const val DONE = 2
    const val FAIL = 3

    fun open(c: Context) {
        waiting = false
        h = object : SQLiteOpenHelper(c, "index.db", null, 1) {
            override fun onConfigure(db: SQLiteDatabase) { db.enableWriteAheadLogging() }
            override fun onCreate(db: SQLiteDatabase) {
                """
                CREATE TABLE items(id TEXT PRIMARY KEY, parent TEXT, name TEXT, norm TEXT, dir INTEGER, size INTEGER, modified INTEGER, taken INTEGER, hash TEXT, w INTEGER, h INTEGER, dur INTEGER, shared INTEGER, kind INTEGER, gen INTEGER DEFAULT 0);
                CREATE INDEX i_parent ON items(parent);
                CREATE INDEX i_kind ON items(kind, taken);
                CREATE INDEX i_mod ON items(modified);
                CREATE INDEX i_name ON items(name);
                CREATE TABLE gone(id TEXT PRIMARY KEY, parent TEXT, name TEXT, dir INTEGER, size INTEGER, hash TEXT, time INTEGER);
                CREATE TABLE recent(id TEXT PRIMARY KEY, time INTEGER);
                CREATE TABLE star(id TEXT PRIMARY KEY);
                CREATE TABLE linked(id TEXT PRIMARY KEY, name TEXT, dir INTEGER, size INTEGER);
                CREATE TABLE offline(id TEXT PRIMARY KEY);
                CREATE TABLE local(id TEXT PRIMARY KEY, hash TEXT);
                CREATE TABLE opened(id TEXT PRIMARY KEY, path TEXT, hash TEXT, mtime INTEGER, size INTEGER);
                CREATE TABLE backup(key TEXT PRIMARY KEY, media INTEGER, video INTEGER, size INTEGER, cloud TEXT, time INTEGER, path TEXT);
                CREATE INDEX i_path ON backup(path);
                CREATE INDEX i_media ON backup(media);
                CREATE TABLE jobs(id INTEGER PRIMARY KEY AUTOINCREMENT, up INTEGER, name TEXT, src TEXT, target TEXT, size INTEGER, state INTEGER, error TEXT, time INTEGER, modified INTEGER, made INTEGER, repl INTEGER, hash TEXT)
                """.trimIndent().split(';').forEach { if (it.isNotBlank()) db.execSQL(it) }
            }
            override fun onUpgrade(db: SQLiteDatabase, old: Int, new: Int) {}
        }
    }
    fun close() = h.close()

    fun changed() { if (!waiting) { waiting = true; main.postDelayed({ waiting = false; rev++ }, 120) } }
    fun clear() { for (t in listOf("items", "gone", "recent", "star", "linked", "offline", "local", "opened", "backup", "jobs")) db.delete(t, null, null); changed() }

    private fun <T> rows(sql: String, vararg a: Any, f: (Cursor) -> T): List<T> = db.rawQuery(sql, a.map { "$it" }.toTypedArray()).use { c -> ArrayList<T>(c.count).also { while (c.moveToNext()) it += f(c) } }
    private fun one(sql: String, vararg a: Any): Long = rows(sql, *a) { it.getLong(0) }.firstOrNull() ?: 0
    private fun exec(sql: String, vararg a: Any) = db.execSQL(sql, a)
    private inline fun tx(f: () -> Unit) { val d = db; d.beginTransactionNonExclusive(); try { f(); d.setTransactionSuccessful() } finally { d.endTransaction() } }

    private const val COLS = "i.id, i.parent, i.name, i.dir, i.size, i.modified, i.taken, i.hash, i.w, i.h, i.dur, i.shared"
    private fun item(c: Cursor) = Item(c.getString(0), c.getString(1), c.getString(2), c.getInt(3) == 1, c.getLong(4), c.getLong(5), c.getLong(6), c.getString(7), c.getInt(8), c.getInt(9), c.getLong(10), c.getInt(11))

    // ---------------------------------------------------------------- položky
    private fun write(i: Item, gen: Long) = db.insertWithOnConflict("items", null, ContentValues().apply {
        put("id", i.id); put("parent", i.parent); put("name", i.name); put("norm", Core.norm(i.name)); put("dir", if (i.dir) 1 else 0); put("size", i.size); put("modified", i.modified); put("taken", i.taken); put("hash", i.hash)
        put("w", i.w); put("h", i.h); put("dur", i.dur); put("shared", i.shared); put("kind", i.kind); put("gen", gen)
    }, SQLiteDatabase.CONFLICT_REPLACE)

    fun put(l: List<Item>, gen: Long = gen()) { if (l.isEmpty()) return; tx { l.forEach { write(it, gen); exec("DELETE FROM gone WHERE id=?", it.id) } }; changed() }
    fun gen() = App.prefs.long("prubeh", 1)

    /** Smazané položky i s obsahem složek. Nejvyšší z nich si pamatuje kvůli koši. */
    fun drop(ids: List<String>) {
        if (ids.isEmpty()) return
        tx {
            val all = ids.flatMap { id -> rows("SELECT id FROM items WHERE id=? OR hash=?", id, "@$id") { it.getString(0) } }.toSet()
            val now = System.currentTimeMillis()
            for (id in all) {
                val i = get(id) ?: continue
                if (i.parent !in all && !i.hash.startsWith("@")) exec("INSERT OR REPLACE INTO gone VALUES(?,?,?,?,?,?,?)", i.id, i.parent, i.name, if (i.dir) 1 else 0, i.size, i.hash, now)
                erase(id)
            }
            exec("DELETE FROM gone WHERE time<?", now - 30 * 86_400_000L)
        }
        changed()
    }
    private fun erase(id: String) { val todo = ArrayDeque(listOf(id)); while (todo.isNotEmpty()) { val x = todo.removeFirst(); rows("SELECT id FROM items WHERE parent=?", x) { it.getString(0) }.forEach { todo += it }; exec("DELETE FROM items WHERE id=?", x) } }

    /** Čerstvý výpis složky ze serveru nahradí to, co o ní ví index. */
    fun folder(parent: String, l: List<Item>) {
        val have = l.map { it.id }.toSet()
        val old = children(parent).associateBy { it.id }
        val dead = old.keys.filter { it !in have }
        val new = l.filter { old[it.id] != it }
        if (dead.isEmpty() && new.isEmpty()) return
        val g = gen()
        tx { new.forEach { write(it, g) }; dead.forEach { d -> if (get(d)?.parent == parent) erase(d) } }
        changed()
    }
    /** Po úplném průchodu smaže, co v něm nebylo. */
    fun sweep(gen: Long) { exec("DELETE FROM items WHERE gen<?", gen); changed() }

    fun get(id: String): Item? = rows("SELECT $COLS FROM items i WHERE id=?", id, f = ::item).firstOrNull()
    fun children(id: String): List<Item> = rows("SELECT $COLS FROM items i WHERE parent=?", id, f = ::item)
    fun count(): Int = one("SELECT count(*) FROM items").toInt()
    fun media(): List<Item> = rows("SELECT $COLS FROM items i WHERE kind IN (1,2) ORDER BY taken DESC, name DESC", f = ::item)
    fun recent(n: Int = 60): List<Item> = rows("SELECT $COLS FROM items i LEFT JOIN recent r ON r.id=i.id WHERE i.dir=0 AND (i.kind NOT IN (1,2) OR r.time IS NOT NULL) ORDER BY max(coalesce(r.time,0), i.modified) DESC LIMIT $n", f = ::item)
    fun sharedByMe(): List<Item> = rows("SELECT $COLS FROM items i WHERE shared=1 AND parent NOT IN (SELECT id FROM items WHERE shared=1) ORDER BY dir DESC, norm", f = ::item)
    fun sharedWithMe(): List<Item> = rows("SELECT $COLS FROM items i WHERE shared=2 AND parent NOT IN (SELECT id FROM items WHERE shared=2) AND i.parent<>'' ORDER BY dir DESC, norm", f = ::item) +
        rows("SELECT id, name, dir, size FROM linked ORDER BY name") { Item(it.getString(0), "", it.getString(1), it.getInt(2) == 1, it.getLong(3), shared = 2) }
    fun search(q: String, kind: Int = -1): List<Item> {
        val w = Core.norm(q).split(' ').filter { it.isNotEmpty() }
        if (w.isEmpty() && kind < 0) return emptyList()
        return rows("SELECT $COLS FROM items i WHERE " + (w.map { "norm LIKE ? ESCAPE '\\'" } + if (kind >= 0) listOf("kind=$kind") else emptyList()).joinToString(" AND ") + " ORDER BY dir DESC, modified DESC LIMIT 400",
            *w.map { "%" + it.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_") + "%" }.toTypedArray(), f = ::item)
    }
    fun same(name: String, size: Long): List<Item> = rows("SELECT $COLS FROM items i WHERE name=? AND size=? AND dir=0", name, size, f = ::item)
    fun kinds(): List<Triple<Int, Int, Long>> = rows("SELECT kind, count(*), sum(size) FROM items WHERE dir=0 GROUP BY kind ORDER BY 3 DESC") { Triple(it.getInt(0), it.getInt(1), it.getLong(2)) }
    fun biggest(n: Int = 40): List<Item> = rows("SELECT $COLS FROM items i WHERE dir=0 ORDER BY size DESC LIMIT $n", f = ::item)
    fun parents(): Map<String, String> = rows("SELECT id, parent FROM items WHERE dir=1") { it.getString(0) to it.getString(1) }.toMap()

    /** Složky od kořene k položce, bez kořene. */
    fun path(id: String): List<Item> { val out = ArrayList<Item>(); var x = id; while (out.size < 60) { val i = get(x) ?: break; out.add(0, i); x = i.parent }; return out }
    fun where(i: Item) = path(i.parent).joinToString("/") { it.name }.ifEmpty { Cloud.now.title }

    fun touch(id: String) { exec("INSERT OR REPLACE INTO recent VALUES(?,?)", id, System.currentTimeMillis()); changed() }
    fun stars(): Set<String> = rows("SELECT id FROM star") { it.getString(0) }.toSet()
    fun starred(): List<Item> = rows("SELECT $COLS FROM items i JOIN star s ON s.id=i.id ORDER BY dir DESC, norm", f = ::item)
    fun star(ids: List<String>, on: Boolean) { ids.forEach { exec(if (on) "INSERT OR IGNORE INTO star VALUES(?)" else "DELETE FROM star WHERE id=?", it) }; changed() }
    fun link(i: Item) { exec("INSERT OR REPLACE INTO linked VALUES(?,?,?,?)", i.id, i.name, if (i.dir) 1 else 0, i.size); changed() }
    fun unlink(id: String) { exec("DELETE FROM linked WHERE id=?", id); changed() }
    fun linked(id: String) = one("SELECT count(*) FROM linked WHERE id=?", id) > 0

    fun gone(): List<Trashed> = rows("SELECT id, parent, name, dir, size, hash, time FROM gone ORDER BY time DESC") { Trashed(Item(it.getString(0), it.getString(1), it.getString(2), it.getInt(3) == 1, it.getLong(4), hash = it.getString(5)), it.getLong(6)) }
    fun forget(id: String) { exec("DELETE FROM gone WHERE id=?", id); changed() }

    // ---------------------------------------------------------------- offline
    fun offline(): Set<String> = rows("SELECT id FROM offline") { it.getString(0) }.toSet()
    fun offlineItems(): List<Item> = rows("SELECT $COLS FROM items i JOIN offline o ON o.id=i.id ORDER BY dir DESC, norm", f = ::item)
    fun setOffline(id: String, on: Boolean) { exec(if (on) "INSERT OR IGNORE INTO offline VALUES(?)" else "DELETE FROM offline WHERE id=?", id); changed() }
    fun localHash(id: String): String? = rows("SELECT hash FROM local WHERE id=?", id) { it.getString(0) }.firstOrNull()
    fun locals(): Map<String, String> = rows("SELECT id, hash FROM local") { it.getString(0) to it.getString(1) }.toMap()
    fun setLocal(id: String, hash: String?) { if (hash == null) exec("DELETE FROM local WHERE id=?", id) else exec("INSERT OR REPLACE INTO local VALUES(?,?)", id, hash); changed() }

    class Opened(val id: String, val path: String, val hash: String, val mtime: Long, val size: Long)
    fun opened(): List<Opened> = rows("SELECT id, path, hash, mtime, size FROM opened") { Opened(it.getString(0), it.getString(1), it.getString(2), it.getLong(3), it.getLong(4)) }
    fun setOpened(o: Opened) = exec("INSERT OR REPLACE INTO opened VALUES(?,?,?,?,?)", o.id, o.path, o.hash, o.mtime, o.size)
    fun closeOpened(id: String) = exec("DELETE FROM opened WHERE id=?", id)

    // ---------------------------------------------------------------- záloha
    class Saved(val key: String, val media: Long, val video: Boolean, val size: Long, val cloud: String, val path: String = "")
    /** Pod jakým číslem je v cloudu dřívější verze souboru z této cesty. */
    fun savedAs(path: String): String? = rows("SELECT cloud FROM backup WHERE path=? ORDER BY time DESC LIMIT 1", path) { it.getString(0) }.firstOrNull()
    fun backedUp(): Set<String> = rows("SELECT key FROM backup") { it.getString(0) }.toSet()
    fun saved(): List<Saved> = rows("SELECT key, media, video, size, cloud FROM backup WHERE media>0") { Saved(it.getString(0), it.getLong(1), it.getInt(2) == 1, it.getLong(3), it.getString(4)) }
    fun addBackup(s: Saved) { exec("INSERT OR REPLACE INTO backup VALUES(?,?,?,?,?,?,?)", s.key, s.media, if (s.video) 1 else 0, s.size, s.cloud, System.currentTimeMillis(), s.path); changed() }
    fun dropBackup(keys: List<String>) { tx { keys.forEach { exec("DELETE FROM backup WHERE key=?", it) } }; changed() }
    fun backupCount() = one("SELECT count(*) FROM backup").toInt()

    // ---------------------------------------------------------------- přenosy
    private fun job(c: Cursor) = Job(c.getLong(0), c.getInt(1) == 1, c.getString(2), c.getString(3), c.getString(4), c.getLong(5), c.getInt(6), c.getString(7), c.getLong(8), c.getLong(9), c.getLong(10), c.getInt(11) == 1, c.getString(12))
    fun jobs(): List<Job> = rows("SELECT id, up, name, src, target, size, state, error, time, modified, made, repl, hash FROM jobs ORDER BY CASE state WHEN 1 THEN 0 WHEN 0 THEN 1 WHEN 3 THEN 2 ELSE 3 END, CASE WHEN state=2 THEN -time ELSE id END LIMIT 500", f = ::job)
    fun addJob(up: Boolean, name: String, src: String, target: String, size: Long, modified: Long = 0, made: Long = 0, replace: Boolean = false, hash: String = "") {
        db.insert("jobs", null, ContentValues().apply { put("up", if (up) 1 else 0); put("name", name); put("src", src); put("target", target); put("size", size); put("state", WAIT); put("error", ""); put("time", System.currentTimeMillis()); put("modified", modified); put("made", made); put("repl", if (replace) 1 else 0); put("hash", hash) })
        changed()
    }
    /** Vezme další čekající přenos a rovnou ho označí jako běžící. */
    @Synchronized fun takeJob(): Job? = rows("SELECT id, up, name, src, target, size, state, error, time, modified, made, repl, hash FROM jobs WHERE state=0 ORDER BY id LIMIT 1", f = ::job).firstOrNull()?.also { state(it.id, RUN) }
    fun state(id: Long, s: Int, error: String = "") { exec("UPDATE jobs SET state=?, error=?, time=? WHERE id=?", s, error, System.currentTimeMillis(), id); changed() }
    fun job(id: Long) = rows("SELECT id, up, name, src, target, size, state, error, time, modified, made, repl, hash FROM jobs WHERE id=?", id, f = ::job).firstOrNull()
    fun dropJob(id: Long) { exec("DELETE FROM jobs WHERE id=?", id); changed() }
    fun requeue() { exec("UPDATE jobs SET state=0 WHERE state=1"); changed() }
    fun trimJobs() { exec("DELETE FROM jobs WHERE state=2 AND id NOT IN (SELECT id FROM jobs WHERE state=2 ORDER BY time DESC LIMIT 200)"); changed() }
    fun clearDone() { exec("DELETE FROM jobs WHERE state=2"); changed() }
    fun waitingJobs() = one("SELECT count(*) FROM jobs WHERE state IN (0,1)").toInt()
}
