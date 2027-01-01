package cz.marek.klient

import android.appwidget.AppWidgetManager
import android.content.ComponentName
import android.content.Intent
import android.net.Uri
import androidx.compose.foundation.*
import androidx.compose.foundation.layout.*
import androidx.compose.foundation.lazy.*
import androidx.compose.foundation.shape.*
import androidx.compose.material.icons.Icons
import androidx.compose.material.icons.automirrored.filled.*
import androidx.compose.material.icons.filled.*
import androidx.compose.material3.*
import androidx.compose.runtime.*
import androidx.compose.ui.*
import androidx.compose.ui.draw.*
import androidx.compose.ui.graphics.*
import androidx.compose.ui.graphics.vector.ImageVector
import androidx.compose.ui.platform.LocalContext
import androidx.compose.ui.res.stringResource
import androidx.compose.ui.text.font.FontWeight
import androidx.compose.ui.text.style.TextOverflow
import androidx.compose.ui.unit.*
import java.time.LocalDate
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.withContext

@Composable
fun HomeTab(act: MainActivity) {
    val gk = Gallery.key
    val mem = live(gk) { Gallery.memories(Gallery.load(), LocalDate.now()) }.orEmpty()
    val recent = live { Db.recent(24) }
    val photos = live(gk) { Gallery.load().take(12) }.orEmpty()
    val stars = live { Db.starred() }.orEmpty()
    val off = live { Db.offlineItems() }.orEmpty()
    val m = marks()
    val lay = homeLayout(App.prefs.live { str("domu") })
    Pull {
        LazyColumn(Modifier.fillMaxSize(), contentPadding = PaddingValues(bottom = 24.dp)) {
            item("brzdi") { NeedsCard() }
            for ((k, on) in lay) if (on) when (k) {
                "misto" -> item("misto") { StorageCard() }
                "zaloha" -> item("zaloha") { BackupCard(act) }
                "akce" -> item("akce") {
                    LazyRow(contentPadding = PaddingValues(horizontal = 14.dp, vertical = 10.dp), horizontalArrangement = Arrangement.spacedBy(8.dp)) {
                        val l = listOf<Triple<ImageVector, String, () -> Unit>>(Triple(Icons.Default.Upload, "Nahrát") { act.pickFiles(Cloud.now.root) }, Triple(Icons.Default.PhotoCamera, "Vyfotit") { act.takePhoto(Cloud.now.root) }, Triple(Icons.Default.DocumentScanner, "Skenovat") { act.scanDocument(Cloud.now.root) },
                            Triple(Icons.Default.OfflinePin, "Offline") { Nav.page = "offline" }, Triple(Icons.Default.Delete, "Koš") { Nav.page = "kos" }, Triple(Icons.Default.CleaningServices, "Uvolnit místo") { Nav.page = "misto" })
                        items(l) { (i, t, f) -> AssistChip(f, { Text(t) }, leadingIcon = { Icon(i, null, Modifier.size(18.dp), tint = Accent) }) }
                    }
                }
                "vzpominky" -> if (mem.isNotEmpty()) { item("vh") { Head("V tento den", Icons.Default.AutoAwesome, kindBrush(Core.VIDEO)) { Nav.go("photos"); Nav.photos = "vzpominky" } }; item("vz") { MemoryCard(Core.years(mem[0].first), Core.date(mem[0].second[0].taken), mem[0].second) } }
                "fotky" -> if (photos.isNotEmpty()) {
                    item("fh") { Head("Poslední fotky", Icons.Default.PhotoLibrary, kindBrush(Core.PHOTO)) { Nav.go("photos") } }
                    item("ff") { LazyRow(contentPadding = PaddingValues(horizontal = 14.dp), horizontalArrangement = Arrangement.spacedBy(8.dp)) { items(photos, { it.id }) { Box(Modifier.combinedClickable(onClickLabel = it.name) { openItem(it, photos) }) { Thumb(it, Modifier.size(116.dp), 12.dp, 360, .3f) } } } }
                }
                "hvezdy" -> if (stars.isNotEmpty()) { item("oh") { Head("Oblíbené", Icons.Default.Star, Brush.linearGradient(listOf(Color(0xFFF5B301), Color(0xFFC77F00)))) { Nav.page = "hvezdy" } }; items(stars.take(5), { "o" + it.id }) { ItemCard(it, "row", m, stars, "", Modifier.fillMaxWidth().padding(horizontal = 14.dp, vertical = 4.dp)) } }
                "nedavne" -> {
                    item("nh") { Head("Nedávné soubory", Icons.Default.Schedule, kindBrush(Core.DOC)) }
                    items(recent.orEmpty().take(12), { "n" + it.id }) { ItemCard(it, "row", m, recent.orEmpty(), "", Modifier.fillMaxWidth().padding(horizontal = 14.dp, vertical = 4.dp)) }
                    if (recent != null && recent.isEmpty()) item("np") { Center(if (Sync.ready) "Zatím tu nic není." else "Načítám seznam souborů z cloudu. U velkého cloudu to napoprvé trvá pár minut.") }
                }
                "offline" -> if (off.isNotEmpty()) { item("fo") { Head("Offline v telefonu", Icons.Default.OfflinePin, kindBrush(Core.SHEET)) { Nav.page = "offline" } }; items(off.take(4), { "f" + it.id }) { ItemCard(it, "row", m, off, "", Modifier.fillMaxWidth().padding(horizontal = 14.dp, vertical = 4.dp)) } }
            }
            item("upravit") { Box(Modifier.fillMaxWidth().padding(16.dp), contentAlignment = Alignment.Center) { OutlinedButton(onClick = { Ui.dialog = { HomeEdit() } }) { Icon(Icons.Default.Tune, null, Modifier.size(18.dp)); Text("Upravit Domů", Modifier.padding(start = 8.dp)) } } }
        }
    }
}

/** Části Domů: pořadí a co se ukazuje. Co v uloženém pořadí chybí (nová verze aplikace), přidá se na konec. */
val HOME = listOf("misto" to "Místo v cloudu", "zaloha" to "Automatické nahrávání", "akce" to "Rychlé akce", "vzpominky" to "V tento den", "fotky" to "Poslední fotky", "hvezdy" to "Oblíbené", "nedavne" to "Nedávné soubory", "offline" to "Offline v telefonu")
fun homeLayout(s: String): List<Pair<String, Boolean>> {
    val known = HOME.map { it.first }
    val l = s.split(',').map { it.removePrefix("-") to !it.startsWith("-") }.filter { it.first in known }.distinctBy { it.first }
    return l + known.filter { k -> l.none { it.first == k } }.map { it to true }
}

@Composable
fun HomeEdit() {
    var lay by remember { mutableStateOf(homeLayout(App.prefs.str("domu"))) }
    fun move(i: Int, d: Int) { val j = i + d; if (j in lay.indices) lay = lay.toMutableList().also { val x = it[i]; it[i] = it[j]; it[j] = x } }
    AlertDialog(onDismissRequest = { Ui.dialog = null }, title = { Text("Upravit Domů") }, text = {
        LazyColumn(Modifier.heightIn(max = 460.dp)) {
            itemsIndexed(lay, { _, s -> s.first }) { i, s ->
                val name = HOME.first { it.first == s.first }.second
                Row(verticalAlignment = Alignment.CenterVertically) {
                    Checkbox(s.second, { c -> lay = lay.map { if (it.first == s.first) it.first to c else it } })
                    Text(name, Modifier.weight(1f), fontSize = 14.sp)
                    IconButton(onClick = { move(i, -1) }, Modifier.size(36.dp), enabled = i > 0) { Icon(Icons.Default.KeyboardArrowUp, "Nahoru: $name") }
                    IconButton(onClick = { move(i, 1) }, Modifier.size(36.dp), enabled = i < lay.size - 1) { Icon(Icons.Default.KeyboardArrowDown, "Dolů: $name") }
                }
            }
            item { TextButton(onClick = { lay = homeLayout("") }) { Text("Výchozí") } }
        }
    }, confirmButton = { Button(onClick = { App.prefs.put("domu", lay.joinToString(",") { (if (it.second) "" else "-") + it.first }); Ui.dialog = null }) { Text("Uložit") } }, dismissButton = { TextButton(onClick = { Ui.dialog = null }) { Text("Zrušit") } })
}

@Composable
private fun StorageCard() {
    val q = Sync.quota
    Card(Modifier.padding(horizontal = 14.dp).padding(top = 10.dp), { Nav.page = "uloziste" }) {
        Row(verticalAlignment = Alignment.CenterVertically) {
            Box(Modifier.size(42.dp).clip(RoundedCornerShape(12.dp)).background(accentBrush()), contentAlignment = Alignment.Center) { Icon(Icons.Default.Cloud, null, tint = Color.White) }
            Column(Modifier.weight(1f).padding(start = 12.dp)) {
                Text(if (q == null) Cloud.now.title else "Volné " + Core.size((q.total - q.used).coerceAtLeast(0)), fontWeight = FontWeight.Bold, fontSize = 18.sp)
                Text(if (q == null) "Zjišťuji místo…" else "Obsazeno ${Core.size(q.used)} z ${Core.size(q.total)}", fontSize = 13.sp, color = Dim)
            }
            Icon(Icons.AutoMirrored.Filled.KeyboardArrowRight, "Co zabírá místo", tint = Dim)
        }
        if (q != null && q.total > 0) { val p = (q.used.toFloat() / q.total).coerceIn(0f, 1f); Box(Modifier.padding(top = 12.dp).fillMaxWidth().height(8.dp).clip(CircleShape).background(MaterialTheme.colorScheme.outline)) { Box(Modifier.fillMaxWidth(p.coerceAtLeast(.02f)).fillMaxHeight().clip(CircleShape).background(if (p > .92f) SolidColor(Bad) else accentBrush())) } }
        if (q != null && q.user.isNotEmpty()) Text(q.user + if (Sync.last > 0) "  ·  aktualizováno " + Core.time(Sync.last) else "", fontSize = 11.sp, color = Dim, maxLines = 1, overflow = TextOverflow.Ellipsis, modifier = Modifier.padding(top = 8.dp))
    }
}

/** Zapne zálohu: postupně se zeptá na fotky, oznámení a běh na pozadí. */
fun backupOn(act: MainActivity) = act.withMedia { App.prefs.put("zaloha", true); act.askNext(); App.run { Backup.reschedule() }; Msg.show("Automatické nahrávání je zapnuté.") }

@Composable
private fun BackupCard(act: MainActivity) {
    val on = Backup.on; val s = Backup.state
    val left = live(on, s.running) { if (on) Backup.missing().size else 0 }
    val err = App.prefs.live { str("zaloha_chyba") }
    Card(Modifier.padding(horizontal = 14.dp).padding(top = 10.dp), { if (on) Nav.settings = true }) {
        Row(verticalAlignment = Alignment.CenterVertically) {
            Icon(if (!on) Icons.Default.CloudOff else if (s.running) Icons.Default.CloudUpload else if ((left ?: 0) > 0 || err.isNotEmpty()) Icons.Default.CloudQueue else Icons.Default.CloudDone, null, Modifier.size(28.dp), tint = if (!on) Dim else if (err.isNotEmpty() && !s.running) Bad else Accent)
            Column(Modifier.weight(1f).padding(start = 12.dp)) {
                Text(if (!on) "Automatické nahrávání je vypnuté" else if (s.running) "Nahrává se ${s.done + 1} z ${s.total}" else if ((left ?: 0) > 0) "Čeká " + Core.plural(left!!, "soubor", "soubory", "souborů") else "Všechno je nahrané", fontWeight = FontWeight.SemiBold)
                Text(if (!on) "Nové fotky a videa se budou samy nahrávat do ${Cloud.now.title}." else if (s.running) s.name else err.ifEmpty { if ((left ?: 0) > 0) (if (Backup.liveRules().wifiOnly()) "Nahrají se přes Wi-Fi." else "Nahrají se, jakmile bude připojení.") else App.prefs.live { long("zaloha_kdy") }.let { if (it > 0) "Naposledy " + Core.time(it) else "Hotovo" } }, fontSize = 12.sp, lineHeight = 16.sp, color = Dim, maxLines = 3, overflow = TextOverflow.Ellipsis)
            }
            if (!on) Button(onClick = { backupOn(act) }) { Text("Zapnout") } else if (!s.running && (left ?: 0) > 0) TextButton(onClick = { App.run { Backup.now() } }) { Text("Teď") }
        }
        if (s.running) LinearProgressIndicator({ ((s.done + s.part) / s.total.coerceAtLeast(1)).coerceIn(0f, 1f) }, Modifier.fillMaxWidth().padding(top = 10.dp))
    }
}

// ============================================================ celostránkové přehledy
object Free { var reload by mutableIntStateOf(0) }

@Composable
fun PageScreen(page: String, act: MainActivity) = Surface(Modifier.fillMaxSize(), color = MaterialTheme.colorScheme.background) {
    // každá stránka má vlastní stav, jinak by se další pravidlo otevřelo odrolované jako to předchozí
    key(page) { Column(Modifier.fillMaxSize().safeDrawingPadding()) {
        when (page) { "kos" -> TrashPage(); "offline" -> ListPage("Offline v telefonu") { Db.offlineItems() }; "hvezdy" -> ListPage("Oblíbené") { Db.starred() }; "misto" -> FreePage(act); "uloziste" -> StoragePage(); "galerie" -> GalleryPage(); "povoleni" -> NeedsPage(act); else -> if (page.startsWith("pravidlo:")) RulePage(page.drop(9), act) }
    } }
}

@Composable
private fun ListPage(title: String, f: () -> List<Item>) {
    val l = live(title) { f() }
    val m = marks()
    val size = live(title) { if (title.startsWith("Off")) Files.offlineSize() else -1L }
    TopLine(title, if ((size ?: -1) >= 0) "V telefonu zabírá " + Core.size(size!!) else "")
    LazyColumn(Modifier.fillMaxSize(), contentPadding = PaddingValues(14.dp), verticalArrangement = Arrangement.spacedBy(8.dp)) {
        items(l.orEmpty(), { it.id }) { ItemCard(it, "row", m, l.orEmpty(), "", Modifier.fillMaxWidth()) }
        if (l != null && l.isEmpty()) item { Center(if (title.startsWith("Off")) "Z nabídky u souboru nebo složky zvolte Mít offline a otevřete ho i bez připojení." else "Oblíbené přidáte z nabídky u souboru nebo složky.", if (title.startsWith("Off")) Icons.Default.OfflinePin else Icons.Default.Star) }
    }
}

@Composable
private fun TrashPage() {
    val c = LocalContext.current
    var rev by remember { mutableIntStateOf(0) }
    val l by produceState<List<Trashed>?>(null, rev) { value = withContext(Dispatchers.IO) { try { Cloud.now.trash() } catch (e: Exception) { Msg.error(e); emptyList() } } }
    val od = !Cloud.now.canPurge
    TopLine("Koš", if (od) "Soubory smazané, co aplikaci používáte" else "") {
        if (od) TextButton(onClick = { runCatching { c.startActivity(Intent(Intent.ACTION_VIEW, Uri.parse(Cloud.now.web))) } }) { Text("Na webu") }
        else if (!l.isNullOrEmpty()) TextButton(onClick = { Ui.dialog = { Confirm("Vysypat koš?", "Všechno v koši se smaže natrvalo a nepůjde vrátit.", "Vysypat") { App.run { Cloud.now.purge(null); App.ui { rev++ }; Sync.refreshQuota() } } } }) { Text("Vysypat", color = Bad) }
    }
    LazyColumn(Modifier.fillMaxSize(), contentPadding = PaddingValues(14.dp), verticalArrangement = Arrangement.spacedBy(8.dp)) {
        if (od) item { Note("Celý koš Microsoft jiným aplikacím neukazuje. Tady je, co z OneDrivu zmizelo za posledních 30 dní od první synchronizace; ostatní najdete na webu.") }
        items(l.orEmpty(), { it.item.id }) { t ->
            Row(Modifier.fillMaxWidth().clip(RoundedCornerShape(14.dp)).background(MaterialTheme.colorScheme.surface).border(1.dp, Border, RoundedCornerShape(14.dp)).padding(9.dp), verticalAlignment = Alignment.CenterVertically) {
                Box(Modifier.size(42.dp).clip(RoundedCornerShape(10.dp)).background(kindBrush(t.item.kind)), contentAlignment = Alignment.Center) { Icon(kindIcon(t.item.kind), null, tint = Color.White) }
                Column(Modifier.weight(1f).padding(start = 12.dp)) { Text(t.item.name, fontWeight = FontWeight.SemiBold, fontSize = 14.sp, maxLines = 1, overflow = TextOverflow.Ellipsis); Text((if (t.item.dir) "Složka" else Core.size(t.item.size)) + "  ·  smazáno " + Core.date(t.time), fontSize = 12.sp, color = Dim) }
                TextButton(onClick = { App.run { try { Cloud.now.restore(t); Msg.show("${t.item.name} je zpátky.") } catch (e: CloudError) { if (e.code == 404) Db.forget(t.item.id); throw e } finally { App.ui { rev++ } }; Db.forget(t.item.id); Sync.run(); App.ui { rev++ } } }) { Text("Obnovit") }
                if (!od) IconButton(onClick = { Ui.dialog = { Confirm("Smazat natrvalo?", "${t.item.name} nepůjde vrátit.", "Smazat natrvalo") { App.run { Cloud.now.purge(t); App.ui { rev++ } } } } }) { Icon(Icons.Default.DeleteForever, "Smazat natrvalo", tint = Bad) }
            }
        }
        if (l == null) item { Center("Načítám koš…") } else if (l!!.isEmpty()) item { Center("Koš je prázdný.", Icons.Default.Delete) }
    }
}

/** Výběr složek pro galerii: strom celého cloudu, u každé složky zaškrtnutí a počet fotek i s podsložkami. */
@Composable
private fun GalleryPage() {
    val path = remember { mutableStateListOf<Item>() }
    val id = path.lastOrNull()?.id ?: Cloud.now.root
    val key = Gallery.key
    val only = App.prefs.live { bool("galerie_jen", false) }
    class Row1(val id: String, val item: Item?, val n: Int, val on: Boolean, val mixed: Boolean)
    val rows = live(id, key) {
        val r = Gallery.rules(); val n = Gallery.counts(); val parents = Db.parents()
        // ve složce je výběr u některé podsložky opačný
        val odd = HashSet<String>(); (r.shown + r.hidden).forEach { x -> val v = r.shows(x); var p = parents[x]; var k = 0; while (p != null && k++ < 60) { if (r.shows(p) != v) odd += p; p = parents[p] } }
        val sub = Core.sort(Db.children(id).filter { it.dir && (n[it.id] ?: 0) > 0 }, "name").map { Row1(it.id, it, n[it.id] ?: 0, r.shows(it.id), it.id in odd) }
        val here = Db.children(id).count { it.media }
        if (here > 0 && path.isEmpty()) sub + Row1(id, null, here, r.shows(id), false) else sub
    }
    val shown = live(key) { Gallery.load().size }
    androidx.activity.compose.BackHandler(path.isNotEmpty()) { path.removeAt(path.size - 1) }
    TopLine(path.lastOrNull()?.name ?: "Složky ve Fotkách", shown?.let { "Galerie ukazuje " + Core.plural(it, "fotku a video", "fotky a videa", "fotek a videí") }.orEmpty(), { if (path.isNotEmpty()) path.removeAt(path.size - 1) else Nav.back() })
    LazyColumn(Modifier.fillMaxSize(), contentPadding = PaddingValues(14.dp), verticalArrangement = Arrangement.spacedBy(8.dp)) {
        if (path.isEmpty()) item("rezim") {
            Column(verticalArrangement = Arrangement.spacedBy(6.dp)) {
                Chips(listOf("0" to "Všechny složky", "1" to "Jen vybrané"), if (only) "1" else "0") { App.prefs.put("galerie_jen", it == "1"); Db.changed() }
                Note(if (only) "Zaškrtněte složky, které chcete ve Fotkách vidět. Platí i pro jejich podsložky; klepnutím na složku ji otevřete a podsložky upravíte zvlášť." else "Ukazuje se všechno, i složky přidané později. Co vidět nechcete, odškrtněte.")
            }
        }
        items(rows.orEmpty(), { it.id }) { r ->
            val shape = RoundedCornerShape(14.dp)
            Row(Modifier.fillMaxWidth().clip(shape).background(MaterialTheme.colorScheme.surface).border(1.dp, if (r.on) Accent.copy(.55f) else Border, shape).clickable { if (r.item != null) path.add(r.item) else App.run { Gallery.flip(r.id) } }.padding(start = 9.dp, top = 6.dp, bottom = 6.dp), verticalAlignment = Alignment.CenterVertically) {
                Box(Modifier.size(42.dp).clip(RoundedCornerShape(10.dp)).background(kindBrush(Core.DIR)), contentAlignment = Alignment.Center) { Icon(if (r.item == null) Icons.Default.Cloud else Icons.Default.Folder, null, tint = Color.White) }
                Column(Modifier.weight(1f).padding(start = 12.dp)) { Text(r.item?.name ?: "Fotky mimo složky", fontWeight = FontWeight.SemiBold, fontSize = 14.sp, maxLines = 1, overflow = TextOverflow.Ellipsis); Text(Core.plural(r.n, "fotka nebo video", "fotky a videa", "fotek a videí") + if (r.mixed) "  ·  podsložky zvlášť" else "", fontSize = 12.sp, color = Dim) }
                Checkbox(r.on, { App.run { Gallery.flip(r.id) } })
            }
        }
        if (rows != null && rows.isEmpty()) item { Center(if (path.isEmpty()) (if (Sync.ready) "V cloudu žádné fotky nejsou." else "Načítám seznam složek…") else "Další podsložky s fotkami tu nejsou.", Icons.Default.PhotoLibrary) }
    }
}

@Composable
private fun FreePage(act: MainActivity) {
    var days by remember { mutableStateOf("30") }
    var allowed by remember { mutableStateOf(Backup.allowed()) }
    val l by produceState<List<Media>?>(null, days, Free.reload, allowed) { value = null; value = withContext(Dispatchers.IO) { try { Backup.removable(days.toInt()) } catch (e: Exception) { Msg.error(e); emptyList() } } }
    TopLine("Uvolnit místo v telefonu")
    Column(Modifier.fillMaxSize().verticalScroll(rememberScrollState()).padding(14.dp), verticalArrangement = Arrangement.spacedBy(12.dp)) {
        Note("Z telefonu se smažou fotky a videa, které už jsou v ${Cloud.now.title}. Aplikace teď znovu ověřila, že tam opravdu jsou a mají stejnou velikost. V cloudu zůstanou.")
        Text("Nechat v telefonu", fontSize = 13.sp, color = Dim)
        Chips(listOf("0" to "Nic", "7" to "Poslední týden", "30" to "Poslední měsíc", "180" to "Půl roku", "365" to "Rok"), days) { days = it }
        if (!allowed) Button(onClick = { act.withMedia { allowed = true } }) { Text("Povolit přístup k fotkám") }
        val x = l
        Card {
            if (x == null) { Text("Ověřuji zálohu…"); LinearProgressIndicator(Modifier.fillMaxWidth().padding(top = 10.dp)) }
            else { Text(Core.size(x.sumOf { it.size }), fontSize = 30.sp, fontWeight = FontWeight.Bold); Text(if (x.isEmpty()) "Teď není co mazat. Nabízejí se jen fotky, které zazálohovala tahle aplikace." else Core.items(x.size) + " jde bezpečně smazat", color = Dim, fontSize = 13.sp)
                if (x.isNotEmpty()) Button(onClick = { act.deletePhotos(x) }, Modifier.padding(top = 12.dp)) { Text("Smazat z telefonu") } }
        }
    }
}

@Composable
private fun StoragePage() {
    val kinds = live { Db.kinds() }.orEmpty()
    val big = live { Db.biggest() }.orEmpty()
    val m = marks()
    val sum = kinds.sumOf { it.third }.coerceAtLeast(1)
    TopLine("Co zabírá místo", if (Sync.ready) Core.plural(kinds.sumOf { it.second }, "soubor", "soubory", "souborů") + ", " + Core.size(sum) else "Seznam se ještě načítá")
    LazyColumn(Modifier.fillMaxSize(), contentPadding = PaddingValues(14.dp), verticalArrangement = Arrangement.spacedBy(8.dp)) {
        item {
            Card {
                kinds.forEach { (k, n, s) ->
                    Row(Modifier.padding(vertical = 5.dp), verticalAlignment = Alignment.CenterVertically) {
                        Box(Modifier.size(30.dp).clip(RoundedCornerShape(8.dp)).background(kindBrush(k)), contentAlignment = Alignment.Center) { Icon(kindIcon(k), null, Modifier.size(18.dp), tint = Color.White) }
                        Column(Modifier.weight(1f).padding(start = 12.dp)) {
                            Row { Text(KIND_NAMES[k], Modifier.weight(1f), fontSize = 14.sp); Text(Core.size(s), fontSize = 14.sp, fontWeight = FontWeight.SemiBold); Text("  ${n}×", fontSize = 12.sp, color = Dim) }
                            Box(Modifier.padding(top = 4.dp).fillMaxWidth().height(5.dp).clip(CircleShape).background(MaterialTheme.colorScheme.outline)) { Box(Modifier.fillMaxWidth((s.toFloat() / sum).coerceIn(.005f, 1f)).fillMaxHeight().background(kindBrush(k))) }
                        }
                    }
                }
            }
        }
        if (big.isNotEmpty()) item { Text("Největší soubory", fontWeight = FontWeight.Bold, fontSize = 18.sp, modifier = Modifier.padding(top = 10.dp)) }
        items(big, { it.id }) { ItemCard(it, "row", m, big, "", Modifier.fillMaxWidth()) }
    }
}

// ============================================================ Nastavení
@Composable fun Note(t: String) = Text(t, fontSize = 12.sp, lineHeight = 16.sp, color = Dim)
@Composable
fun Sect(title: String, content: @Composable ColumnScope.() -> Unit) = Card { Text(title, fontWeight = FontWeight.Bold, fontSize = 17.sp, modifier = Modifier.padding(bottom = 8.dp)); Column(verticalArrangement = Arrangement.spacedBy(8.dp), content = content) }
@Composable
fun Toggle(t: String, key: String, def: Boolean, sub: String = "", after: (Boolean) -> Unit = {}) {
    val on = App.prefs.live { bool(key, def) }
    val set = { v: Boolean -> App.prefs.put(key, v); after(v) }
    Row(Modifier.fillMaxWidth().clip(RoundedCornerShape(8.dp)).clickable { set(!on) }, verticalAlignment = Alignment.CenterVertically) { Column(Modifier.weight(1f).padding(end = 10.dp)) { Text(t, fontSize = 14.sp); if (sub.isNotEmpty()) Note(sub) }; Switch(on, { set(it) }) }
}

@Composable
fun SettingsScreen(act: MainActivity) = Surface(Modifier.fillMaxSize(), color = MaterialTheme.colorScheme.background) {
    Column(Modifier.fillMaxSize().safeDrawingPadding()) {
        TopLine("Nastavení", back = { Nav.settings = false })
        Column(Modifier.fillMaxSize().verticalScroll(rememberScrollState()).padding(14.dp), verticalArrangement = Arrangement.spacedBy(12.dp)) {
            val q = Sync.quota
            Sect("Účet") {
                Text(q?.user.orEmpty().ifEmpty { Cloud.now.title }, fontWeight = FontWeight.SemiBold)
                if (q != null) Note("Obsazeno ${Core.size(q.used)} z ${Core.size(q.total)}")
                OutlinedButton(onClick = { Ui.dialog = { Confirm("Odhlásit?", "Z telefonu se smažou offline kopie, fronta přenosů a seznam souborů. V cloudu i ve fotkách telefonu zůstane všechno, jak je.", "Odhlásit") { App.run { Sync.logout() } } } }) { Text("Odhlásit") }
            }
            BackupSection(act)
            Sect("Přenosy") {
                Toggle("Ruční přenosy jen přes Wi-Fi", "prenosy_wifi", false, "Automatické zálohy mají vlastní nastavení sítě u každého pravidla.") { App.run { Jobs.start(changed = true) } }
                Backup.liveRules().firstOrNull { it.id == "fotky" && it.media }?.let { rule ->
                    Row(Modifier.fillMaxWidth(), verticalAlignment = Alignment.CenterVertically) {
                        Text("Záloha fotek přes mobilní data", Modifier.weight(1f), fontSize = 14.sp)
                        Switch(!rule.wifi, { enabled -> Backup.save(rule.copy(wifi = !enabled)) })
                    }
                }
                Toggle("Offline soubory jen přes Wi-Fi", "offline_wifi", false)
                val bad = remember(Free.reload) { Needs.all().count { it.ok != true } }
                Row(verticalAlignment = Alignment.CenterVertically) { Column(Modifier.weight(1f)) { Text("Povolení a běh na pozadí", fontSize = 14.sp); Note(if (bad == 0) "Všechno je v pořádku" else "Zbývá vyřešit: $bad") }; OutlinedButton(onClick = { Nav.settings = false; Nav.page = "povoleni" }) { Text(if (bad == 0) "Ukázat" else "Vyřešit") } }
            }
            Sect("Vzhled") { Chips(listOf("system" to "Podle telefonu") + PALETTES.map { it.key to it.label }, App.prefs.live { str("motiv", "dark") }) { App.prefs.put("motiv", it) }; OutlinedButton(onClick = { Ui.dialog = { HomeEdit() } }) { Text("Upravit Domů") } }
            Sect("Fotky") {
                Toggle("Upozornit na vzpomínky", "vzpominky", true, "Jednou denně, když máte z tohoto dne fotky z minulých let") { if (it) act.askNotes() }
                Row(verticalAlignment = Alignment.CenterVertically) { Text(if (App.prefs.live { bool("galerie_jen", false) }) "Galerie ukazuje jen vybrané složky" else "Galerie ukazuje všechny složky" + if (App.prefs.live { set("skryte") }.isEmpty()) "" else " kromě skrytých", Modifier.weight(1f), fontSize = 14.sp); OutlinedButton(onClick = { Nav.settings = false; Nav.page = "galerie" }) { Text("Vybrat složky") } }
            }
            Sect("Zabezpečení") { Toggle("Zamykat aplikaci", "zamek", false, "Otiskem, obličejem nebo kódem telefonu po minutě mimo aplikaci. Skryje i widget s fotkou a cloud ve výběru souborů.") { on -> if (on && !act.getSystemService(android.app.KeyguardManager::class.java).isDeviceSecure) { App.prefs.put("zamek", false); Msg.show("Nejdřív si v telefonu nastavte zámek obrazovky.") }; Widgets.update(); act.contentResolver.notifyChange(android.provider.DocumentsContract.buildRootsUri(act.packageName + ".dokumenty"), null) } }
            Sect("Widgety") {
                val man = AppWidgetManager.getInstance(act)
                fun pin(k: Class<*>) { if (!man.isRequestPinAppWidgetSupported || !man.requestPinAppWidget(ComponentName(act, k), null, null)) Msg.show("Tahle plocha to neumí. Podržte prst na ploše a vyberte Widgety.") }
                Row(horizontalArrangement = Arrangement.spacedBy(8.dp)) { OutlinedButton(onClick = { pin(MemoryWidget::class.java) }) { Text("Vzpomínka") }; OutlinedButton(onClick = { pin(ActionsWidget::class.java) }) { Text("Rychlé akce") } }
                Note("Vzpomínka ukazuje fotku z tohoto dne v minulých letech. Rychlé akce mají nahrání, foťák, skener a volné místo.")
            }
            Sect("O aplikaci") {
                Text(stringResource(R.string.app_name) + " " + BuildConfig.VERSION_NAME, fontWeight = FontWeight.SemiBold)
                Note("Neoficiální aplikace Marka Chromého, není od ${if (Cloud.now.id == "od") "Microsoftu" else "pCloudu"}. Komunikuje jen přímo s cloudem, bez reklam a bez sledování.")
                OutlinedButton(onClick = { runCatching { act.startActivity(Intent(Intent.ACTION_VIEW, Uri.parse("https://github.com/krovak1/onedrive-pcloud-klient"))) } }) { Text("Web projektu") }
            }
        }
    }
}
