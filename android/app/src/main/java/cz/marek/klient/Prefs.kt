package cz.marek.klient

import android.content.Context
import android.security.keystore.KeyGenParameterSpec
import android.security.keystore.KeyProperties
import android.util.Base64
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableIntStateOf
import androidx.compose.runtime.setValue
import java.security.KeyStore
import javax.crypto.Cipher
import javax.crypto.KeyGenerator
import javax.crypto.SecretKey
import javax.crypto.spec.GCMParameterSpec

/** Nastavení. Změna se hned projeví na obrazovce (rev). Hesla a přihlášení ke cloudům jsou zašifrované klíčem, který neopustí telefon (Android Keystore). */
class Prefs(ctx: Context) {
    val p = ctx.getSharedPreferences("klient", Context.MODE_PRIVATE)
    private val sec = ctx.getSharedPreferences("tajne", Context.MODE_PRIVATE)

    private var rev by mutableIntStateOf(0)
    private fun edit(f: android.content.SharedPreferences.Editor.() -> Unit) { p.edit().apply(f).apply(); App.ui { rev++ } }

    fun str(k: String, d: String = "") = p.getString(k, d) ?: d
    fun put(k: String, v: String) = edit { putString(k, v) }
    fun long(k: String, d: Long = 0) = p.getLong(k, d)
    fun put(k: String, v: Long) = edit { putLong(k, v) }
    fun set(k: String): Set<String> = p.getStringSet(k, null)?.toSet().orEmpty()
    fun put(k: String, v: Set<String>) = edit { putStringSet(k, v) }
    /** Totéž pro obrazovky: přečte a zároveň sleduje změny. */
    fun <T> live(f: Prefs.() -> T): T { rev; return f() }
    fun bool(k: String, d: Boolean) = p.getBoolean(k, d)
    fun put(k: String, v: Boolean) = edit { putBoolean(k, v) }
    fun int(k: String, d: Int) = p.getInt(k, d)
    fun put(k: String, v: Int) = edit { putInt(k, v) }


    private fun key(): SecretKey {
        val ks = KeyStore.getInstance("AndroidKeyStore").apply { load(null) }
        (ks.getKey("cloudy", null) as? SecretKey)?.let { return it }
        return KeyGenerator.getInstance(KeyProperties.KEY_ALGORITHM_AES, "AndroidKeyStore").apply {
            init(KeyGenParameterSpec.Builder("cloudy", KeyProperties.PURPOSE_ENCRYPT or KeyProperties.PURPOSE_DECRYPT)
                .setBlockModes(KeyProperties.BLOCK_MODE_GCM).setEncryptionPaddings(KeyProperties.ENCRYPTION_PADDING_NONE).build())
        }.generateKey()
    }

    @Synchronized
    fun secret(k: String, v: String?) {
        if (v == null) return sec.edit().remove(k).apply()
        val c = Cipher.getInstance("AES/GCM/NoPadding").apply { init(Cipher.ENCRYPT_MODE, key()) }
        sec.edit().putString(k, Base64.encodeToString(c.iv + c.doFinal(v.toByteArray()), Base64.NO_WRAP)).apply()
    }

    @Synchronized
    fun secret(k: String): String {
        val b = Base64.decode(sec.getString(k, null) ?: return "", Base64.NO_WRAP)
        return runCatching {
            val c = Cipher.getInstance("AES/GCM/NoPadding").apply { init(Cipher.DECRYPT_MODE, key(), GCMParameterSpec(128, b, 0, 12)) }
            String(c.doFinal(b, 12, b.size - 12))
        }.getOrDefault("")
    }
}
