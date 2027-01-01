package cz.marek.klient

import android.app.KeyguardManager
import android.content.Intent
import android.graphics.Color
import android.net.Uri
import android.os.Build
import android.os.Bundle
import android.provider.MediaStore
import android.view.WindowManager
import androidx.activity.ComponentActivity
import androidx.activity.SystemBarStyle
import androidx.activity.compose.setContent
import androidx.activity.enableEdgeToEdge
import androidx.activity.result.IntentSenderRequest
import androidx.activity.result.contract.ActivityResultContracts
import androidx.compose.runtime.DisposableEffect
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableStateListOf
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.setValue
import com.google.mlkit.vision.documentscanner.GmsDocumentScannerOptions
import com.google.mlkit.vision.documentscanner.GmsDocumentScanning
import com.google.mlkit.vision.documentscanner.GmsDocumentScanningResult
import java.io.File
import java.time.LocalDateTime
import java.time.format.DateTimeFormatter
import kotlinx.coroutines.Job as Task
import kotlinx.coroutines.delay
import kotlinx.coroutines.launch

/** Kde se uživatel v aplikaci nachází. */
object Nav {
    val TABS = listOf("home" to "Domů", "files" to "Soubory", "photos" to "Fotky", "shared" to "Sdílené", "prenosy" to "Přenosy")
    var tab by mutableStateOf("home")
    /** Otevřené složky od kořene, bez kořene. */
    val path = mutableStateListOf<Item>()
    /** Část Fotek: vse, vzpominky, videa, alba, slozky. */
    var photos by mutableStateOf("vse")
    var album by mutableStateOf<Album?>(null)
    var query by mutableStateOf("")
    var search by mutableStateOf(false)
    var settings by mutableStateOf(false)
    /** Celostránkové přehledy: kos, offline, misto, uloziste, hvezdy. */
    var page by mutableStateOf("")
    var show by mutableStateOf<Show?>(null)
    val picked = mutableStateListOf<Item>()
    var crash by mutableStateOf<String?>(null)
    var locked by mutableStateOf(false)
    /** Soubory poslané z jiné aplikace, čekají na výběr složky. */
    var incoming by mutableStateOf<List<Uri>>(emptyList())

    val folder: String get() = path.lastOrNull()?.id ?: Cloud.now.root
    fun go(t: String) { Ui.close(); settings = false; page = ""; show = null; search = false; query = ""; picked.clear(); if (tab == t && t == "files") path.clear(); if (tab == t && t == "photos") { photos = "vse"; album = null }; tab = t }
    fun open(i: Item) { picked.clear(); if (tab == "files" && page.isEmpty() && query.isEmpty() && (i.parent == folder || '|' in i.id)) path.add(i) else { val p = Db.path(i.id).ifEmpty { listOf(i) }; go("files"); path.clear(); path.addAll(p) } }
    /** Otevře složku, ve které položka leží. */
    fun reveal(i: Item) { val p = Db.path(i.parent); show = null; page = ""; settings = false; search = false; query = ""; picked.clear(); tab = "files"; path.clear(); path.addAll(p) }
    fun home() = tab == "home" && !settings && page.isEmpty() && show == null && !search && query.isEmpty() && picked.isEmpty()
    fun back() {
        when {
            show != null -> show = null
            picked.isNotEmpty() -> picked.clear()
            settings -> settings = false
            page.startsWith("pravidlo:") -> { page = ""; settings = true }
            page.isNotEmpty() -> page = ""
            search || query.isNotEmpty() -> { search = false; query = "" }
            tab == "files" && path.isNotEmpty() -> path.removeAt(path.size - 1)
            tab == "photos" && album != null -> album = null
            tab == "photos" && photos != "vse" -> photos = "vse"
            else -> tab = "home"
        }
    }
    fun reset() { tab = "home"; path.clear(); album = null; photos = "vse"; query = ""; search = false; settings = false; page = ""; show = null; picked.clear(); Ui.close() }
}

/** Ikony stavového řádku čitelné na světlém i tmavém motivu aplikace, ať je telefon přepnutý jakkoli. */
fun ComponentActivity.bars(dark: Boolean) = Color.TRANSPARENT.let { t -> (if (dark) SystemBarStyle.dark(t) else SystemBarStyle.light(t, t)).let { enableEdgeToEdge(it, it) } }

class MainActivity : ComponentActivity() {
    private var clock: Task? = null
    private var left = 0L

    // cílová složka se ukládá, protože Android může aplikaci během focení ukončit
    private var into: String get() = App.prefs.str("kam").ifEmpty { Cloud.now.root }; set(v) = App.prefs.put("kam", v)
    private fun camera() = File(cacheDir, "fotak/foto.jpg").also { it.parentFile?.mkdirs() }

    private val pick = registerForActivityResult(ActivityResultContracts.GetMultipleContents()) { Files.upload(it, into) }
    private val shoot = registerForActivityResult(ActivityResultContracts.TakePicture()) { ok -> if (ok && camera().length() > 0) App.run { Files.enqueue(camera(), "IMG_${stamp()}.jpg", into); Msg.show("Fotka se nahrává.") } }
    private val scan = registerForActivityResult(ActivityResultContracts.StartIntentSenderForResult()) { r ->
        val pdf = GmsDocumentScanningResult.fromActivityResultIntent(r.data)?.pdf ?: return@registerForActivityResult
        App.run { val f = File(cacheDir, "fotak/sken.pdf").also { it.parentFile?.mkdirs() }; contentResolver.openInputStream(pdf.uri)!!.use { s -> f.outputStream().use { s.copyTo(it) } }; Files.enqueue(f, "Sken ${stamp()}.pdf", into); Msg.show("Sken se nahrává.") }
    }
    private var granted: () -> Unit = {}
    private val media = registerForActivityResult(ActivityResultContracts.RequestMultiplePermissions()) { if (Backup.allowed()) granted() else Msg.show(if (Backup.partial()) "Pro zálohu povolte přístup ke všem fotkám." else "Bez přístupu k fotkám záloha nejde zapnout.") }
    private var after: () -> Unit = {}
    private val notes = registerForActivityResult(ActivityResultContracts.RequestPermission()) { Free.reload++; after(); after = {} }
    private var removed: List<Media> = emptyList()
    private val erase = registerForActivityResult(ActivityResultContracts.StartIntentSenderForResult()) { r ->
        val batch = removed
        removed = emptyList()
        if (r.resultCode == RESULT_OK && batch.isNotEmpty()) freed(batch) else Free.reload++
    }
    private val key = registerForActivityResult(ActivityResultContracts.StartActivityForResult()) { if (it.resultCode == RESULT_OK) { Nav.locked = false; left = System.currentTimeMillis() } }

    private fun stamp() = LocalDateTime.now().format(DateTimeFormatter.ofPattern("yyyyMMdd_HHmmss"))

    fun pickFiles(to: String, type: String = "*/*") { into = to; leave { pick.launch(type) } }
    fun takePhoto(to: String) { into = to; leave { camera().delete(); shoot.launch(Files.uri(camera())) } }
    fun scanDocument(to: String) {
        into = to
        val o = GmsDocumentScannerOptions.Builder().setGalleryImportAllowed(true).setResultFormats(GmsDocumentScannerOptions.RESULT_FORMAT_PDF).setScannerMode(GmsDocumentScannerOptions.SCANNER_MODE_FULL).build()
        try {
            GmsDocumentScanning.getClient(o).getStartScanIntent(this).addOnSuccessListener { leave { scan.launch(IntentSenderRequest.Builder(it).build()) } }.addOnFailureListener { Msg.show("Skener potřebuje Služby Google Play, v tomto telefonu nejsou nebo jsou zastaralé.") }
        } catch (_: Exception) { Msg.show("Skener v tomto telefonu nefunguje.") }
    }
    private fun leave(f: () -> Unit) { try { f() } catch (_: Exception) { Msg.show("V telefonu na to není aplikace.") } }
    fun withMedia(f: () -> Unit) { if (Backup.allowed()) f() else { granted = f; media.launch(Backup.permissions()) } }
    /** Přístup ke všem souborům zapíná uživatel na obrazovce systému; po návratu se seznam sám obnoví. */
    fun askFiles() {
        if (Build.VERSION.SDK_INT >= 30) { val u = Uri.parse("package:$packageName"); try { startActivity(Intent(android.provider.Settings.ACTION_MANAGE_APP_ALL_FILES_ACCESS_PERMISSION, u)) } catch (_: Exception) { leave { startActivity(Intent(android.provider.Settings.ACTION_MANAGE_ALL_FILES_ACCESS_PERMISSION)) } } }
        else withMedia { Free.reload++ }
    }
    override fun onResume() { super.onResume(); Free.reload++ }
    /** Po zapnutí nahrávání postupně, jedno okno po druhém: oznámení, pak běh na pozadí. Zbytek ukáže karta na Domů. */
    fun askNext() { if (Build.VERSION.SDK_INT >= 33 && checkSelfPermission(android.Manifest.permission.POST_NOTIFICATIONS) != android.content.pm.PackageManager.PERMISSION_GRANTED) { after = { askBattery() }; askNotes() } else askBattery() }
    fun askNotes() { App.prefs.put("oznameni_ptano", true); if (Build.VERSION.SDK_INT >= 33 && checkSelfPermission(android.Manifest.permission.POST_NOTIFICATIONS) != android.content.pm.PackageManager.PERMISSION_GRANTED) notes.launch(android.Manifest.permission.POST_NOTIFICATIONS) }
    fun askBattery() { if (!Jobs.free()) runCatching { startActivity(Intent(android.provider.Settings.ACTION_REQUEST_IGNORE_BATTERY_OPTIMIZATIONS, Uri.parse("package:$packageName"))) } }

    /** Smazání fotek z telefonu: od Androidu 11 ho potvrzuje systém. */
    fun deletePhotos(l: List<Media>) {
        if (l.isEmpty()) return
        // systém unese v jednom dotazu jen omezený počet
        val part = l.take(1500)
        if (removed.isNotEmpty()) return
        removed = part
        if (Build.VERSION.SDK_INT >= 30) {
            try {
                val request = MediaStore.createDeleteRequest(contentResolver, part.map { it.uri })
                erase.launch(IntentSenderRequest.Builder(request.intentSender).build())
            } catch (e: Exception) {
                removed = emptyList()
                Free.reload++
                Msg.error(e)
            }
        } else App.run {
            val ok = part.filter { runCatching { contentResolver.delete(it.uri, null, null) }.getOrDefault(0) > 0 }
            App.ui {
                removed = emptyList()
                freed(ok)
                if (ok.size != part.size) Msg.show("Některé soubory se nepodařilo smazat z telefonu.")
            }
        }
    }
    private fun freed(l: List<Media>) { Msg.show("Uvolnilo se ${Core.size(l.sumOf { it.size })}. V cloudu fotky zůstaly."); Free.reload++ }

    fun unlock() {
        @Suppress("DEPRECATION") val i = getSystemService(KeyguardManager::class.java).createConfirmDeviceCredentialIntent(getString(R.string.app_name), "Odemkněte stejně jako telefon")
        if (i == null) { Nav.locked = false; App.prefs.put("zamek", false); Msg.show("Telefon nemá zámek obrazovky, zámek aplikace se vypnul.") } else key.launch(i)
    }

    override fun onCreate(b: Bundle?) {
        super.onCreate(b)
        if (b == null) { Nav.crash = App.crashFile().takeIf { it.exists() }?.readText(); Nav.locked = App.prefs.bool("zamek", false); open(intent) }
        Sync.loadQuota()
        enableEdgeToEdge()
        setContent {
            val mode = App.prefs.live { str("motiv", "dark") }
            val dark = isDark(mode)
            val lock = App.prefs.live { bool("zamek", false) }
            DisposableEffect(dark) { bars(dark); onDispose {} }
            DisposableEffect(lock) { if (lock) window.addFlags(WindowManager.LayoutParams.FLAG_SECURE) else window.clearFlags(WindowManager.LayoutParams.FLAG_SECURE); onDispose {} }
            ForgeTheme(mode) { Root(this) }
        }
    }

    private fun open(i: Intent?) {
        if (i == null) return
        if (BuildConfig.ZKOUSKA) {
            i.getStringExtra("test")?.let { App.prefs.put("test", it) }
            i.getStringExtra("motiv")?.let { App.prefs.put("motiv", it) }
            i.getStringExtra("ucet")?.let { t -> Cloud.now.inject(if (Cloud.now.id == "pc") """{"token":"$t","host":"x"}""" else """{"refresh":"$t"}""") }
        }
        val l: List<Uri> = @Suppress("DEPRECATION") when (i.action) {
            Intent.ACTION_SEND -> listOfNotNull(i.getParcelableExtra<Uri>(Intent.EXTRA_STREAM))
            Intent.ACTION_SEND_MULTIPLE -> i.getParcelableArrayListExtra<Uri>(Intent.EXTRA_STREAM).orEmpty()
            else -> emptyList()
        }.filter { it.scheme == "content" && it.authority != "$packageName.soubory" }          // jen obsah, který nám jiná aplikace opravdu půjčila
        if (l.isNotEmpty()) { Nav.incoming = l; i.action = null }
        val k = i.getStringExtra("karta").orEmpty()
        i.removeExtra("karta")
        if (k.isEmpty() || !Cloud.now.logged()) return
        when (k) {
            "vzpominky" -> { Nav.go("photos"); Nav.photos = "vzpominky" }
            "nahrat" -> { Nav.go("files"); Ui.add = true }
            "vyfotit" -> window.decorView.post { takePhoto(Cloud.now.root) }
            "skenovat" -> window.decorView.post { scanDocument(Cloud.now.root) }
            "set" -> Nav.settings = true
            "kos", "offline", "misto", "uloziste", "galerie", "povoleni" -> { Nav.go("home"); Nav.page = k }
            else -> if (k in Nav.TABS.map { it.first }) Nav.go(k)
        }
    }

    override fun onNewIntent(intent: Intent) { super.onNewIntent(intent); open(intent) }

    override fun onStart() {
        super.onStart()
        if (App.prefs.bool("zamek", false) && left > 0 && System.currentTimeMillis() - left > 60_000) Nav.locked = true
        clock?.cancel()
        clock = App.scope.launch {
            if (Cloud.now.logged()) launchQuiet { Files.checkOpened(); Sync.run(); if (App.prefs.bool("zaloha", false) && Backup.missing().isNotEmpty()) Backup.now(true) }
            // otevřená aplikace si sama říká o změny
            while (true) { delay(60_000); launchQuiet { Sync.run() } }
        }
    }
    override fun onStop() { left = System.currentTimeMillis(); clock?.cancel(); super.onStop() }
}
