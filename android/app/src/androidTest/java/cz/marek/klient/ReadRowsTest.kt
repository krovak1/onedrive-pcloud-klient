package cz.marek.klient

import android.database.sqlite.SQLiteDatabase
import android.os.Build
import androidx.test.core.app.ApplicationProvider
import androidx.test.ext.junit.runners.AndroidJUnit4
import java.io.File
import java.util.concurrent.Executors
import java.util.concurrent.TimeUnit
import org.junit.Assert.*
import org.junit.Test
import org.junit.runner.RunWith

@RunWith(AndroidJUnit4::class)
class ReadRowsTest {
    @Test fun deleteWhileReadingLargeGallery() {
        val dir = ApplicationProvider.getApplicationContext<App>().cacheDir
        val file = File.createTempFile("gallery", ".db", dir)
        val worker = Executors.newSingleThreadExecutor()
        try {
            SQLiteDatabase.openOrCreateDatabase(file, null).use { db ->
                assertTrue(db.enableWriteAheadLogging())
                db.execSQL("CREATE TABLE photos(id INTEGER PRIMARY KEY)")
                db.execSQL("WITH RECURSIVE n(i) AS (VALUES(1) UNION ALL SELECT i+1 FROM n WHERE i<3000) INSERT INTO photos SELECT i FROM n")
                // 12 MB výsledku vyžaduje více oken. Mažeme po načtení prvního.
                val ids = db.readRows("SELECT id, zeroblob(4096) FROM photos ORDER BY id", emptyArray()) { c ->
                    val id = c.getInt(0)
                    if (id == 1) {
                        assertTrue(db.inTransaction())
                        if (Build.VERSION.SDK_INT >= 35) {
                            worker.submit { db.execSQL("DELETE FROM photos WHERE id=2557") }.get(10, TimeUnit.SECONDS)
                        }
                    }
                    id
                }
                assertEquals((1..3000).toList(), ids)
                assertFalse(db.inTransaction())
                if (Build.VERSION.SDK_INT >= 35) {
                    assertEquals(listOf(2999), db.readRows("SELECT count(*) FROM photos", emptyArray()) { it.getInt(0) })
                }
            }
        } finally {
            worker.shutdownNow()
            SQLiteDatabase.deleteDatabase(file)
        }
    }
}
