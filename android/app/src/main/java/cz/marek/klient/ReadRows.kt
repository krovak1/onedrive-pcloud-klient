package cz.marek.klient

import android.database.AbstractWindowedCursor
import android.database.Cursor
import android.database.sqlite.SQLiteDatabase
import android.os.Build

/** Při doplnění CursorWindow Android spouští dotaz znovu. Počet i všechny
 * řádky musí pocházet ze stejné verze indexu i během mazání a synchronizace. */
internal fun <T> SQLiteDatabase.readRows(sql: String, args: Array<String>, map: (Cursor) -> T): List<T> {
    fun collect(cursor: Cursor): List<T> {
        val result = ArrayList<T>(cursor.count)
        while (cursor.moveToNext()) result.add(map(cursor))
        return result
    }

    // Db.drop a Db.folder už mají vlastní transakci.
    if (inTransaction()) return rawQuery(sql, args).use { collect(it) }

    if (Build.VERSION.SDK_INT >= 35) {
        beginTransactionReadOnly()
    } else {
        // Starší Android by i při čtení blokoval zápis. Pokud je celý
        // výsledek v prvním okně, další dotaz ani zámek nepotřebujeme.
        rawQuery(sql, args).use { cursor ->
            val count = cursor.count
            val window = (cursor as? AbstractWindowedCursor)?.window
            if (window != null && window.startPosition == 0 && window.numRows == count) {
                return collect(cursor)
            }
        }
        beginTransactionNonExclusive()
    }
    try {
        val result = rawQuery(sql, args).use { collect(it) }
        setTransactionSuccessful()
        return result
    } finally {
        endTransaction()
    }
}
