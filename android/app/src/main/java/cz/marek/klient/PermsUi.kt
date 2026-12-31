package cz.marek.klient

import android.content.ComponentName
import android.content.Intent
import android.net.ConnectivityManager
import android.net.Uri
import android.os.Build
import android.provider.Settings
import androidx.compose.foundation.layout.*
import androidx.compose.foundation.lazy.LazyColumn
import androidx.compose.foundation.lazy.items
import androidx.compose.material.icons.Icons
import androidx.compose.material.icons.filled.*
import androidx.compose.material3.*
import androidx.compose.runtime.*
import androidx.compose.ui.*
import androidx.compose.ui.text.font.FontWeight
import androidx.compose.ui.unit.*
import androidx.core.app.NotificationManagerCompat

/** Jedno povolení nebo nastavení telefonu, bez kterého nahrávání na pozadí nefunguje spolehlivě. ok = null: Android stav neprozradí. */
class Need(val id: String, val title: String, val why: String, val ok: Boolean?, val must: Boolean, val fix: (MainActivity) -> Unit)

object Needs {
    private val ctx get() = App.ctx
    private fun details(a: MainActivity) = go(a, Intent(Settings.ACTION_APPLICATION_DETAILS_SETTINGS, Uri.parse("package:${ctx.packageName}")))
    private fun go(a: MainActivity, i: Intent, other: () -> Unit = {}) { try { a.startActivity(i) } catch (_: Exception) { other() } }

    /** Obrazovky výrobců pro automatické spouštění; Android o nich neví a nejde zjistit, jestli je zapnuté. */
    private val MAKERS = mapOf(
        "xiaomi" to listOf("com.miui.securitycenter/com.miui.permcenter.autostart.AutoStartManagementActivity"),
        "huawei" to listOf("com.huawei.systemmanager/com.huawei.systemmanager.startupmgr.ui.StartupNormalAppListActivity", "com.huawei.systemmanager/com.huawei.systemmanager.optimize.process.ProtectActivity"),
        "honor" to listOf("com.hihonor.systemmanager/com.hihonor.systemmanager.startupmgr.ui.StartupNormalAppListActivity", "com.huawei.systemmanager/com.huawei.systemmanager.startupmgr.ui.StartupNormalAppListActivity"),
        "oppo" to listOf("com.coloros.safecenter/com.coloros.safecenter.permission.startup.StartupAppListActivity", "com.oplus.safecenter/com.oplus.safecenter.startupapp.view.StartupAppListActivity"),
        "vivo" to listOf("com.vivo.permissionmanager/com.vivo.permissionmanager.activity.BgStartUpManagerActivity", "com.iqoo.secure/com.iqoo.secure.ui.phoneoptimize.BgStartUpManager"),
        "samsung" to listOf("com.samsung.android.lool/com.samsung.android.sm.battery.ui.BatteryActivity", "com.samsung.android.lool/com.samsung.android.sm.ui.battery.BatteryActivity"),
    )
    private val maker: String? get() = Build.MANUFACTURER.lowercase().let { m -> when { m in MAKERS -> m; m in setOf("redmi", "poco") -> "xiaomi"; m in setOf("realme", "oneplus") -> "oppo"; m == "iqoo" -> "vivo"; else -> null } }

    fun all(): List<Need> {
        val rules = Backup.rules().filter { it.on }
        val out = ArrayList<Need>()
        if (rules.any { it.media }) out += Need("fotky", "Přístup ke všem fotkám a videím", if (Backup.partial()) "Android teď pouští jen vybrané fotky, ostatní by se nenahrály." else "Bez něj není co nahrávat.", Backup.allowed(), true) { a -> a.withMedia { Free.reload++ } }
        if (rules.any { !it.media }) out += Need("soubory", "Přístup ke všem souborům", "Potřebuje ho pravidlo, které nahrává jiné soubory než fotky.", Backup.filesAllowed(), true) { it.askFiles() }
        out += Need("baterie", "Běh na pozadí bez omezení", "Jinak Android nahrávání při šetření baterie odkládá nebo zastaví.", Jobs.free(), true) { it.askBattery() }
        out += Need("oznameni", "Oznámení", "Průběh nahrávání, potíže a vzpomínky.", NotificationManagerCompat.from(ctx).areNotificationsEnabled(), true) { a -> if (Build.VERSION.SDK_INT >= 33 && !App.prefs.bool("oznameni_ptano", false)) a.askNotes() else go(a, Intent(Settings.ACTION_APP_NOTIFICATION_SETTINGS).putExtra(Settings.EXTRA_APP_PACKAGE, ctx.packageName)) { details(a) } }
        if (Build.VERSION.SDK_INT >= 30) out += Need("uspani", "Neodebírat oprávnění nepoužívané aplikaci", "Když aplikaci pár měsíců neotevřete, Android jí jinak vezme oprávnění a nahrávání potichu skončí. Vypněte volbu pro pozastavení nepoužívané aplikace.", ctx.packageManager.isAutoRevokeWhitelisted, true) { a -> go(a, Intent(Intent.ACTION_AUTO_REVOKE_PERMISSIONS, Uri.parse("package:${ctx.packageName}"))) { details(a) } }
        val net = ctx.getSystemService(ConnectivityManager::class.java)
        if (net.restrictBackgroundStatus != ConnectivityManager.RESTRICT_BACKGROUND_STATUS_DISABLED) out += Need("data", "Data na pozadí i se spořičem dat", "Telefon má zapnutý spořič dat. Bez výjimky se přes mobilní data na pozadí nic nenahraje.", net.restrictBackgroundStatus == ConnectivityManager.RESTRICT_BACKGROUND_STATUS_WHITELISTED, rules.any { !it.wifi }) { a -> go(a, Intent(Settings.ACTION_IGNORE_BACKGROUND_DATA_RESTRICTIONS_SETTINGS, Uri.parse("package:${ctx.packageName}"))) { details(a) } }
        maker?.let { m -> out += Need("vyrobce", if (m == "samsung") "Neuspávat aplikaci (Samsung)" else "Automatické spouštění (${Build.MANUFACTURER.replaceFirstChar { it.uppercase() }})", if (m == "samsung") "V nastavení baterie přidejte aplikaci mezi ty, které se nikdy neuspí." else "Výrobce má vlastní vypínač, který aplikace na pozadí ukončuje. Povolte aplikaci automatické spouštění a běh na pozadí.",
            if (App.prefs.bool("vyrobce_hotovo", false)) true else null, true) { a -> for (c in MAKERS.getValue(m)) try { a.startActivity(Intent().setComponent(ComponentName.unflattenFromString(c))); return@Need } catch (_: Exception) { }; details(a) } }
        return out
    }
    /** Co chybí, když má nahrávání běžet. */
    fun missing(): List<Need> = if (App.prefs.bool("zaloha", false)) all().filter { it.must && it.ok != true } else emptyList()
}

/** Upozornění na Domů, dokud nahrávání na pozadí něco brzdí. */
@Composable
fun NeedsCard() {
    val on = Backup.on
    val rules = Backup.liveRules()
    val done = App.prefs.live { bool("vyrobce_hotovo", false) }
    val l = remember(on, rules, done, Free.reload) { Needs.missing() }
    if (l.isEmpty()) return
    Card(Modifier.padding(horizontal = 14.dp).padding(top = 10.dp), { Nav.page = "povoleni" }) {
        Row(verticalAlignment = Alignment.CenterVertically) {
            Icon(Icons.Default.Warning, null, Modifier.size(28.dp), tint = androidx.compose.ui.graphics.Color(0xFFF5B301))
            Column(Modifier.weight(1f).padding(horizontal = 12.dp)) { Text("Nahrávání na pozadí něco brzdí", fontWeight = FontWeight.SemiBold); Text(l.joinToString(", ") { it.title.replaceFirstChar { c -> c.lowercase() } }, fontSize = 12.sp, lineHeight = 16.sp, color = Dim) }
            TextButton(onClick = { Nav.page = "povoleni" }) { Text("Vyřešit") }
        }
    }
}

@Composable
fun NeedsPage(act: MainActivity) {
    val rules = Backup.liveRules()
    val done = App.prefs.live { bool("vyrobce_hotovo", false) }
    val l = remember(rules, done, Free.reload) { Needs.all() }
    val bad = l.count { it.ok != true }
    TopLine("Povolení a běh na pozadí", if (bad == 0) "Všechno je v pořádku" else "Zbývá vyřešit: $bad")
    LazyColumn(Modifier.fillMaxSize(), contentPadding = PaddingValues(14.dp), verticalArrangement = Arrangement.spacedBy(10.dp)) {
        items(l, { it.id }) { n ->
            Card {
                Row(verticalAlignment = Alignment.CenterVertically) {
                    Icon(if (n.ok == true) Icons.Default.CheckCircle else Icons.Default.ErrorOutline, if (n.ok == true) "v pořádku" else "chybí", tint = if (n.ok == true) Ok else androidx.compose.ui.graphics.Color(0xFFF5B301))
                    Column(Modifier.weight(1f).padding(start = 12.dp)) { Text(n.title, fontWeight = FontWeight.SemiBold, fontSize = 15.sp); Note(n.why) }
                }
                if (n.ok != true) Row(Modifier.fillMaxWidth().padding(top = 8.dp), horizontalArrangement = Arrangement.End) {
                    if (n.ok == null) TextButton(onClick = { App.prefs.put("vyrobce_hotovo", true) }) { Text("Mám zapnuté") }
                    Button(onClick = { n.fix(act) }) { Text(if (n.ok == null || n.id == "uspani") "Otevřít nastavení" else "Povolit") }
                }
            }
        }
        item { Note("Po restartu telefonu se nahrávání rozběhne samo. Když ale aplikaci v nastavení telefonu ukončíte tlačítkem Vynutit ukončení, Android ji pustí až po dalším otevření.") }
    }
}
