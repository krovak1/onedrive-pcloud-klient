package cz.marek.klient

import android.content.ClipData
import android.content.ClipboardManager
import android.content.Context
import androidx.compose.foundation.*
import androidx.compose.foundation.layout.*
import androidx.compose.foundation.lazy.*
import androidx.compose.foundation.lazy.grid.*
import androidx.compose.foundation.lazy.grid.items as gridItems
import androidx.compose.foundation.shape.*
import androidx.compose.foundation.text.KeyboardActions
import androidx.compose.foundation.text.KeyboardOptions
import androidx.compose.material.icons.Icons
import androidx.compose.material.icons.automirrored.filled.*
import androidx.compose.material.icons.filled.*
import androidx.compose.material3.*
import androidx.compose.runtime.*
import androidx.compose.ui.*
import androidx.compose.ui.draw.*
import androidx.compose.ui.focus.*
import androidx.compose.ui.graphics.Color
import androidx.compose.ui.graphics.vector.ImageVector
import androidx.compose.ui.platform.LocalContext
import androidx.compose.ui.text.TextRange
import androidx.compose.ui.text.font.FontWeight
import androidx.compose.ui.text.input.*
import androidx.compose.ui.text.style.TextOverflow
import androidx.compose.ui.unit.*
import androidx.compose.ui.window.Dialog
import androidx.compose.ui.window.DialogProperties
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.withContext

/** Akce s položkami: ukážou se hned v indexu, chyba se ohlásí. */
object Acts {
    private fun done() = App.ui { Nav.picked.clear() }

    fun newFolder(parent: String) { Ui.dialog = { NameDialog("Nová složka", "", "Vytvořit", false) { n -> App.run { Db.put(listOf(Cloud.now.mkdir(parent, n))) } } } }
    fun rename(i: Item) { Ui.dialog = { NameDialog("Přejmenovat", i.name, "Přejmenovat", !i.dir) { n -> if (n != i.name) App.run { Db.put(listOf(Cloud.now.rename(i, n))) } } } }

    fun move(l: List<Item>) { Ui.dialog = { FolderPicker("Přesunout " + Core.items(l.size), "Přesunout sem", { Ui.dialog = null }, l.filter { it.dir }.map { it.id }.toSet()) { to ->
        Ui.dialog = null; done()
        App.run { each(l.filter { it.parent != to }) { Db.put(listOf(Cloud.now.move(it, to))) }.let { n -> if (n > 0) Msg.show("Přesunuto: " + Core.items(n) + ".") } }
    } } }
    fun copy(l: List<Item>) { Ui.dialog = { FolderPicker("Kopírovat " + Core.items(l.size), "Kopírovat sem", { Ui.dialog = null }, l.filter { it.dir }.map { it.id }.toSet()) { to ->
        Ui.dialog = null; done()
        App.run {
            Msg.show("Kopíruje se přímo v cloudu…")
            val used = Cloud.now.children(to).map { it.name }.toHashSet()
            val n = each(l) { val name = Core.freeName(it.name, used); used += name; Cloud.now.copy(it, to, name) }
            Sync.folder(to); runCatching { Sync.run() }
            if (n > 0) Msg.show("Zkopírováno: " + Core.items(n) + ".")
        }
    } } }
    private val deleting = PendingDeletes()

    fun delete(l: List<Item>) {
        val items = l.distinctBy { it.id }
        if (items.isEmpty()) return
        val title = if (items.size == 1) "Smazat ${items.first().name}?" else "Smazat ${Core.items(items.size)}?"
        val warning = if (items.any { it.shared > 0 }) " Zmizí i lidem, se kterými je sdílíte." else ""
        Ui.dialog = {
            Confirm(title, "Přesune se do koše ${Cloud.now.title}, odkud jde obnovit.$warning", "Smazat") {
                val batch = deleting.reserve(items)
                done()
                if (batch.isNotEmpty()) deleteConfirmed(batch)
                else Msg.show("Mazání už probíhá.")
            }
        }
    }

    private fun deleteConfirmed(batch: List<Item>) {
        App.run {
            val removed = mutableSetOf<String>()
            try {
                each(batch) {
                    Cloud.now.delete(it)
                    Db.drop(listOf(it.id))
                    removed += it.id
                }
            } finally {
                App.ui {
                    deleting.release(batch)
                    if (removed.isNotEmpty()) {
                        Nav.show = Nav.show?.without(removed)
                        if (batch.any { it.media && it.id in removed }) Albums.rev++
                        if (removed.size == batch.size) Msg.show("V koši: ${Core.items(removed.size)}.")
                    }
                }
            }
            if (removed.isNotEmpty()) runCatching { Sync.refreshQuota() }
        }
    }
    fun share(i: Item) { Ui.dialog = { ShareDialog(i) } }
    fun info(i: Item) { Ui.dialog = { InfoDialog(i) } }
    fun versions(i: Item) { Ui.dialog = { VersionsDialog(i) } }
    fun toAlbum(l: List<Item>) { Ui.dialog = { AlbumDialog(l) } }

    /** Provede akci na všech; první chybu ohlásí a pokračuje dalšími. Vrací, kolik se povedlo. */
    private fun each(l: List<Item>, f: (Item) -> Unit): Int { var n = 0; var bad: Exception? = null; for (i in l) try { f(i); n++ } catch (e: Exception) { if (e is CloudError && e.code == 401) throw e; bad = bad ?: e }; bad?.let { Msg.error(it) }; return n }
}

fun clip(c: Context, t: String) { c.getSystemService(ClipboardManager::class.java).setPrimaryClip(ClipData.newPlainText("odkaz", t)); Msg.show("Odkaz je zkopírovaný.") }

// ============================================================ karta Soubory
@Composable
fun FilesTab(act: MainActivity) {
    val id = Nav.folder
    val mode = view("files")
    val sort = App.prefs.live { str("razeni", "name") }
    val l = live(id, sort) { Core.sort(Db.children(id), sort) }
    var error by remember(id) { mutableStateOf("") }
    var fresh by remember(id) { mutableStateOf(false) }
    // hned ukázat index, potom ho srovnat s cloudem
    LaunchedEffect(id) { withContext(Dispatchers.IO) { try { Sync.folder(id) } catch (e: Exception) { if (e is kotlinx.coroutines.CancellationException) throw e; error = if (e is CloudError) e.message.orEmpty() else "Bez připojení: seznam je z poslední synchronizace." } }; fresh = true }
    val m = marks()
    Box(Modifier.fillMaxSize()) {
        Column(Modifier.fillMaxSize()) {
            Crumbs(Nav.path) { n -> while (Nav.path.size > n) Nav.path.removeAt(Nav.path.size - 1); Nav.picked.clear() }
            if (error.isNotEmpty()) Text(error, fontSize = 12.sp, color = Dim, modifier = Modifier.padding(horizontal = 14.dp, vertical = 4.dp))
            Pull {
                val grid = remember(id) { LazyGridState() }
                LazyVerticalGrid(GridCells.Adaptive(when (mode) { "big" -> 260.dp; "card" -> 152.dp; else -> 330.dp }), Modifier.fillMaxSize(), grid, contentPadding = PaddingValues(14.dp, 6.dp, 14.dp, 96.dp), horizontalArrangement = Arrangement.spacedBy(9.dp), verticalArrangement = Arrangement.spacedBy(if (mode == "line") 0.dp else 8.dp)) {
                    gridItems(l.orEmpty(), key = { it.id }, contentType = { mode }) { ItemCard(it, mode, m, l.orEmpty(), "", Modifier.fillMaxWidth()) }
                    if (l != null && l.isEmpty()) item(span = { GridItemSpan(maxLineSpan) }) { if (fresh) Center("Složka je prázdná.", Icons.Default.FolderOpen, "Nahrát soubory") { act.pickFiles(id) } else Center("Načítám složku…") }
                    if (l != null && l.isNotEmpty()) item(span = { GridItemSpan(maxLineSpan) }) { val d = l.count { it.dir }; Text(listOf(if (d > 0) Core.plural(d, "složka", "složky", "složek") else "", if (l.size > d) Core.plural(l.size - d, "soubor", "soubory", "souborů") + ", " + Core.size(l.sumOf { it.size }) else "").filter { it.isNotEmpty() }.joinToString(" a "), fontSize = 12.sp, color = Dim, modifier = Modifier.padding(6.dp)) }
                }
            }
        }
        if (Nav.picked.isEmpty()) FloatingActionButton({ Ui.add = true }, Modifier.align(Alignment.BottomEnd).padding(18.dp), containerColor = MaterialTheme.colorScheme.primary, contentColor = MaterialTheme.colorScheme.onPrimary) { Icon(Icons.Default.Add, "Přidat") }
    }
}

@Composable
private fun Crumbs(path: List<Item>, go: (Int) -> Unit) {
    val st = rememberLazyListState()
    LaunchedEffect(path.size) { st.scrollToItem(path.size) }
    LazyRow(Modifier.fillMaxWidth(), st, contentPadding = PaddingValues(horizontal = 8.dp), verticalAlignment = Alignment.CenterVertically) {
        item { TextButton(onClick = { go(0) }, contentPadding = PaddingValues(horizontal = 8.dp)) { Icon(Icons.Default.Cloud, null, Modifier.size(18.dp)); Text(Cloud.now.title, Modifier.padding(start = 6.dp), fontWeight = if (path.isEmpty()) FontWeight.Bold else FontWeight.Normal) } }
        itemsIndexed(path.toList()) { n, i -> Row(verticalAlignment = Alignment.CenterVertically) { Icon(Icons.AutoMirrored.Filled.KeyboardArrowRight, null, Modifier.size(18.dp), tint = Dim); TextButton(onClick = { go(n + 1) }, contentPadding = PaddingValues(horizontal = 6.dp)) { Text(i.name, maxLines = 1, fontWeight = if (n == path.size - 1) FontWeight.Bold else FontWeight.Normal) } } }
    }
}

@Composable
private fun Entry(ic: ImageVector, t: String, sub: String = "", tint: Color = Accent, fn: () -> Unit) = Row(Modifier.fillMaxWidth().clickable { fn() }.padding(horizontal = 20.dp, vertical = 12.dp), verticalAlignment = Alignment.CenterVertically) {
    Icon(ic, null, tint = tint); Column(Modifier.padding(start = 16.dp)) { Text(t, fontSize = 15.sp); if (sub.isNotEmpty()) Text(sub, fontSize = 12.sp, lineHeight = 15.sp, color = Dim) }
}

@Composable
fun AddMenu(act: MainActivity) {
    val to = if (Nav.tab == "files") Nav.folder else Cloud.now.root
    val close = { Ui.add = false }
    ModalBottomSheet(onDismissRequest = close, containerColor = MaterialTheme.colorScheme.surface, sheetState = rememberModalBottomSheetState(true)) {
        Column(Modifier.verticalScroll(rememberScrollState()).padding(bottom = 18.dp)) {
            Text("Přidat do: " + if (Nav.tab == "files") Nav.path.lastOrNull()?.name ?: Cloud.now.title else Cloud.now.title, fontWeight = FontWeight.Bold, fontSize = 16.sp, modifier = Modifier.padding(horizontal = 20.dp, vertical = 6.dp))
            Entry(Icons.Default.CreateNewFolder, "Nová složka") { close(); Acts.newFolder(to) }
            Entry(Icons.Default.UploadFile, "Nahrát soubory") { close(); act.pickFiles(to) }
            Entry(Icons.Default.AddPhotoAlternate, "Nahrát fotky a videa") { close(); act.pickFiles(to, "image/*") }
            Entry(Icons.Default.PhotoCamera, "Vyfotit") { close(); act.takePhoto(to) }
            Entry(Icons.Default.DocumentScanner, "Skenovat dokument", "Víc stran do jednoho PDF") { close(); act.scanDocument(to) }
        }
    }
}

@Composable
fun ItemMenu(i: Item) {
    val c = LocalContext.current
    val close = { Ui.menu = null }
    val stars = live(i.id) { i.id in Db.stars() }
    val off = live(i.id) { i.id in Db.offline() }
    val linked = live(i.id) { Db.linked(i.id) }
    ModalBottomSheet(onDismissRequest = close, containerColor = MaterialTheme.colorScheme.surface, sheetState = rememberModalBottomSheetState(true)) {
        Column(Modifier.verticalScroll(rememberScrollState()).padding(bottom = 18.dp)) {
            Row(Modifier.padding(horizontal = 20.dp, vertical = 8.dp), verticalAlignment = Alignment.CenterVertically) {
                Thumb(i, Modifier.size(46.dp), 10.dp, 180, .56f)
                Column(Modifier.padding(start = 14.dp)) { Text(i.name, fontWeight = FontWeight.Bold, fontSize = 16.sp, maxLines = 2, overflow = TextOverflow.Ellipsis); Text(if (i.dir) "Složka" else Core.size(i.size) + "  ·  " + Core.time(i.modified), fontSize = 12.sp, color = Dim) }
            }
            HorizontalDivider(Modifier.padding(vertical = 6.dp), color = Border)
            Entry(Icons.Default.Link, "Sdílet odkazem") { close(); Acts.share(i) }
            if (!i.dir) Entry(Icons.Default.Share, "Odeslat soubor") { close(); Files.share(c, listOf(i)) }
            if (!i.dir) Entry(Icons.AutoMirrored.Filled.OpenInNew, "Otevřít v aplikaci", "Změny se samy nahrají zpátky") { close(); Files.openWith(c, i) }
            if (i.kind == Core.PHOTO) Entry(Icons.Default.Edit, "Upravit v aplikaci") { close(); Files.openWith(c, i, true) }
            Entry(if (off == true) Icons.Default.CloudQueue else Icons.Default.OfflinePin, if (off == true) "Nemít offline" else "Mít offline", if (off == true) "" else "Otevře se i bez připojení") { close(); App.run { Files.keep(listOf(i), off != true) } }
            Entry(Icons.Default.Download, "Uložit do telefonu") { close(); Files.toPhone(listOf(i)) }
            Entry(if (stars == true) Icons.Default.StarBorder else Icons.Default.Star, if (stars == true) "Odebrat z oblíbených" else "Přidat do oblíbených") { close(); App.run { Db.star(listOf(i.id), stars != true) } }
            if (Cloud.now.hasAlbums && i.media) Entry(Icons.Default.PhotoAlbum, "Přidat do alba") { close(); Acts.toAlbum(listOf(i)) }
            if (i.dir) { val k = Gallery.key; val on = live(i.id, k) { Gallery.rules().shows(i.id) }; if (on != null) Entry(if (on) Icons.Default.VisibilityOff else Icons.Default.Visibility, if (on) "Skrýt z Fotek" else "Ukazovat ve Fotkách", "Týká se jen galerie") { close(); App.run { Gallery.flip(i.id) } } }
            if (Nav.tab != "files" || Nav.query.isNotEmpty() || Nav.page.isNotEmpty()) Entry(Icons.Default.FolderOpen, "Ukázat ve složce") { close(); Nav.reveal(i) }
            Entry(Icons.Default.DriveFileRenameOutline, "Přejmenovat") { close(); Acts.rename(i) }
            Entry(Icons.AutoMirrored.Filled.DriveFileMove, "Přesunout") { close(); Acts.move(listOf(i)) }
            Entry(Icons.Default.ContentCopy, "Kopírovat do") { close(); Acts.copy(listOf(i)) }
            if (!i.dir) Entry(Icons.Default.History, "Starší verze") { close(); Acts.versions(i) }
            Entry(Icons.Default.Info, "Podrobnosti") { close(); Acts.info(i) }
            if (linked == true) Entry(Icons.Default.LinkOff, "Odebrat ze seznamu", "U majitele zůstane") { close(); App.run { Db.unlink(i.id) } }
            else Entry(Icons.Default.Delete, "Smazat", tint = Bad) { close(); Acts.delete(listOf(i)) }
        }
    }
}

// ============================================================ okna
@Composable
fun Confirm(title: String, text: String, ok: String, f: () -> Unit) = AlertDialog(onDismissRequest = { Ui.dialog = null }, title = { Text(title) }, text = { Text(text) }, confirmButton = { Button(onClick = { Ui.dialog = null; f() }) { Text(ok) } }, dismissButton = { TextButton(onClick = { Ui.dialog = null }) { Text("Zrušit") } })

@Composable
fun NameDialog(title: String, start: String, ok: String, keepExt: Boolean, f: (String) -> Unit) {
    // označí se jen název bez přípony
    val cut = if (keepExt && start.contains('.')) start.lastIndexOf('.') else start.length
    var v by remember { mutableStateOf(TextFieldValue(start, TextRange(0, cut))) }
    val bad = Core.badName(v.text, Cloud.now.id == "od")
    val fr = remember { FocusRequester() }
    LaunchedEffect(Unit) { runCatching { fr.requestFocus() } }
    val go = { if (bad.isEmpty()) { Ui.dialog = null; f(v.text) } }
    AlertDialog(onDismissRequest = { Ui.dialog = null }, title = { Text(title) }, text = {
        OutlinedTextField(v, { v = it }, Modifier.fillMaxWidth().focusRequester(fr), singleLine = true, label = { Text("Název") }, isError = bad.isNotEmpty() && v.text.isNotEmpty(), supportingText = { if (v.text.isNotEmpty()) Text(bad) }, keyboardOptions = KeyboardOptions(capitalization = KeyboardCapitalization.Sentences, imeAction = ImeAction.Done), keyboardActions = KeyboardActions(onDone = { go() }))
    }, confirmButton = { Button(onClick = { go() }, enabled = bad.isEmpty()) { Text(ok) } }, dismissButton = { TextButton(onClick = { Ui.dialog = null }) { Text("Zrušit") } })
}

/** Výběr složky přes celou obrazovku. [not] = složky, do kterých to nejde (přesun do sebe). */
@Composable
fun FolderPicker(title: String, ok: String, close: () -> Unit, not: Set<String> = emptySet(), pick: (String) -> Unit) {
    val path = remember { mutableStateListOf<Item>().apply { if (Nav.tab == "files" && Nav.path.none { it.id in not }) addAll(Nav.path) } }
    val id = path.lastOrNull()?.id ?: Cloud.now.root
    val l = live(id) { Core.sort(Db.children(id), "name") }
    LaunchedEffect(id) { withContext(Dispatchers.IO) { runCatching { Sync.folder(id) } } }
    var new by remember { mutableStateOf(false) }
    Dialog({ if (path.isNotEmpty()) path.removeAt(path.size - 1) else close() }, DialogProperties(usePlatformDefaultWidth = false)) {
        Surface(Modifier.fillMaxSize(), color = MaterialTheme.colorScheme.background, contentColor = MaterialTheme.colorScheme.onBackground) {
            Column(Modifier.fillMaxSize().safeDrawingPadding()) {
                Row(verticalAlignment = Alignment.CenterVertically) { IconButton(onClick = close) { Icon(Icons.Default.Close, "Zavřít") }; Text(title, Modifier.weight(1f), fontWeight = FontWeight.Bold, fontSize = 18.sp, maxLines = 1, overflow = TextOverflow.Ellipsis); IconButton(onClick = { new = true }) { Icon(Icons.Default.CreateNewFolder, "Nová složka", tint = Accent) } }
                Crumbs(path) { n -> while (path.size > n) path.removeAt(path.size - 1) }
                LazyColumn(Modifier.weight(1f), contentPadding = PaddingValues(14.dp)) {
                    items(l.orEmpty().filter { it.id !in not }, key = { it.id }) { i ->
                        Row(Modifier.fillMaxWidth().clip(RoundedCornerShape(10.dp)).clickable(i.dir) { path.add(i) }.alpha(if (i.dir) 1f else .45f).padding(8.dp), verticalAlignment = Alignment.CenterVertically) { Thumb(i, Modifier.size(36.dp), 8.dp, 180, .56f); Text(i.name, Modifier.padding(start = 12.dp), maxLines = 1, overflow = TextOverflow.Ellipsis) }
                    }
                    if (l != null && l.none { it.dir }) item { Text("Žádné další složky", color = Dim, fontSize = 13.sp, modifier = Modifier.padding(8.dp)) }
                }
                Button(onClick = { pick(id) }, Modifier.fillMaxWidth().padding(14.dp).height(48.dp)) { Text("$ok (${path.lastOrNull()?.name ?: Cloud.now.title})", maxLines = 1, overflow = TextOverflow.Ellipsis) }
            }
            if (new) {
                var n by remember { mutableStateOf("") }
                val bad = Core.badName(n, Cloud.now.id == "od")
                AlertDialog(onDismissRequest = { new = false }, title = { Text("Nová složka") }, text = { OutlinedTextField(n, { n = it }, singleLine = true, label = { Text("Název") }, supportingText = { if (n.isNotEmpty()) Text(bad) }) },
                    confirmButton = { Button(onClick = { new = false; App.run { val i = Cloud.now.mkdir(id, n); Db.put(listOf(i)); App.ui { path.add(i) } } }, enabled = bad.isEmpty()) { Text("Vytvořit") } }, dismissButton = { TextButton(onClick = { new = false }) { Text("Zrušit") } })
            }
        }
    }
}

@Composable
private fun ShareDialog(i: Item) {
    val c = LocalContext.current
    var edit by remember { mutableStateOf(false) }
    var days by remember { mutableStateOf("0") }
    var pass by remember { mutableStateOf("") }
    var url by remember { mutableStateOf("") }
    var busy by remember { mutableStateOf(false) }
    val od = Cloud.now.id == "od"
    AlertDialog(onDismissRequest = { Ui.dialog = null }, title = { Text("Sdílet odkazem") }, text = {
        Column(Modifier.verticalScroll(rememberScrollState()), verticalArrangement = Arrangement.spacedBy(8.dp)) {
            Text(i.name, color = Dim, fontSize = 13.sp, maxLines = 2, overflow = TextOverflow.Ellipsis)
            if (url.isEmpty()) {
                if (Cloud.now.canEditLink) Chips(listOf("0" to "Jen prohlížet", "1" to "Může upravovat"), if (edit) "1" else "0") { edit = it == "1" }
                Text("Platnost", fontSize = 13.sp, color = Dim)
                Chips(listOf("0" to "Bez omezení", "1" to "Den", "7" to "Týden", "30" to "Měsíc"), days) { days = it }
                OutlinedTextField(pass, { pass = it }, Modifier.fillMaxWidth(), singleLine = true, label = { Text("Heslo (nepovinné)") })
                Text(if (od) "Kdo má odkaz, soubor uvidí. Platnost a heslo dovolí Microsoft jen předplatitelům Microsoft 365." else "Kdo má odkaz, soubor uvidí. Heslo dovolí pCloud jen předplatitelům.", fontSize = 12.sp, lineHeight = 16.sp, color = Dim)
            } else {
                Text(url, Modifier.fillMaxWidth().clip(RoundedCornerShape(10.dp)).background(Surface2).padding(12.dp), fontSize = 13.sp)
                Row(horizontalArrangement = Arrangement.spacedBy(8.dp)) { Button(onClick = { Files.shareText(c, url) }) { Text("Poslat") }; OutlinedButton(onClick = { clip(c, url) }) { Text("Kopírovat") } }
            }
            if (busy) LinearProgressIndicator(Modifier.fillMaxWidth())
        }
    }, confirmButton = {
        if (url.isEmpty()) Button(enabled = !busy, onClick = { busy = true; App.run { try { val u = Cloud.now.link(i, edit, if (days == "0") 0 else System.currentTimeMillis() + days.toLong() * 86_400_000, pass); Db.get(i.id)?.let { x -> if (x.shared == 0) Db.put(listOf(x.copy(shared = 1))) }; App.ui { url = u } } finally { App.ui { busy = false } } } }) { Text("Vytvořit odkaz") }
        else TextButton(onClick = { Ui.dialog = null }) { Text("Hotovo") }
    }, dismissButton = { if (url.isEmpty()) TextButton(onClick = { Ui.dialog = null }) { Text("Zrušit") } })
}

@Composable
private fun InfoDialog(i: Item) {
    val where = live(i.id) { Db.where(i) }
    val inside = live(i.id) { if (!i.dir) null else { var n = 0; var s = 0L; val todo = ArrayDeque(listOf(i.id)); while (todo.isNotEmpty()) Db.children(todo.removeFirst()).forEach { if (it.dir) todo += it.id else { n++; s += it.size } }; n to s } }
    AlertDialog(onDismissRequest = { Ui.dialog = null }, title = { Text("Podrobnosti") }, text = {
        Column(Modifier.verticalScroll(rememberScrollState()), verticalArrangement = Arrangement.spacedBy(9.dp)) {
            @Composable fun R(a: String, b: String) { if (b.isNotEmpty()) Column { Text(a, fontSize = 12.sp, color = Dim); Text(b, fontSize = 14.sp) } }
            R("Název", i.name)
            R("Umístění", where.orEmpty())
            R("Typ", if (i.dir) "Složka" else KIND_NAMES[i.kind] + " (" + Core.mime(i.name) + ")")
            if (inside != null) R("Obsah", Core.plural(inside.first, "soubor", "soubory", "souborů") + ", " + Core.size(inside.second)) else if (!i.dir) R("Velikost", Core.size(i.size))
            if (i.media) R("Pořízeno", Core.time(i.taken))
            R("Změněno", Core.time(i.modified))
            if (i.w > 0) R("Rozměry", "${i.w} × ${i.h}" + if (i.w.toLong() * i.h > 1_000_000 && i.kind == Core.PHOTO) "  (%.1f Mpx)".format(i.w * i.h.toDouble() / 1_000_000) else "")
            if (i.dur > 0) R("Délka", Core.duration(i.dur))
            R("Sdílení", when (i.shared) { 1 -> "Sdílíte"; 2 -> "Sdílí s vámi někdo jiný"; else -> "Jen vaše" })
        }
    }, confirmButton = { TextButton(onClick = { Ui.dialog = null }) { Text("Zavřít") } })
}

@Composable
private fun VersionsDialog(i: Item) {
    var l by remember { mutableStateOf<List<Version>?>(null) }
    LaunchedEffect(i.id) { l = withContext(Dispatchers.IO) { try { Cloud.now.versions(i) } catch (e: Exception) { Msg.error(e); emptyList() } } }
    AlertDialog(onDismissRequest = { Ui.dialog = null }, title = { Text("Verze souboru") }, text = {
        Column(Modifier.verticalScroll(rememberScrollState())) {
            val x = l
            if (x == null) LinearProgressIndicator(Modifier.fillMaxWidth()) else if (x.isEmpty()) Text("Starší verze nejsou.")
            x?.forEach { v -> Row(Modifier.padding(vertical = 4.dp), verticalAlignment = Alignment.CenterVertically) { Column(Modifier.weight(1f)) { Text(Core.time(v.time), fontSize = 14.sp); Text(Core.size(v.size) + if (v.current) ", současná" else "", fontSize = 12.sp, color = Dim) }
                if (!v.current) TextButton(onClick = { Ui.dialog = null; App.run { Cloud.now.restoreVersion(i, v); Db.put(listOf(Cloud.now.item(i.id).copy(parent = i.parent))); Msg.show("Obnovena verze z " + Core.time(v.time) + ".") } }) { Text("Obnovit") } } }
        }
    }, confirmButton = { TextButton(onClick = { Ui.dialog = null }) { Text("Zavřít") } })
}

@Composable
private fun AlbumDialog(l: List<Item>) {
    var albums by remember { mutableStateOf<List<Album>?>(null) }
    var name by remember { mutableStateOf("") }
    LaunchedEffect(Unit) { albums = withContext(Dispatchers.IO) { try { Cloud.now.albums() } catch (e: Exception) { Msg.error(e); emptyList() } } }
    val go = { f: () -> Unit -> Ui.dialog = null; Nav.picked.clear(); App.run { f(); Msg.show("Přidáno do alba."); App.ui { Albums.rev++ } } }
    AlertDialog(onDismissRequest = { Ui.dialog = null }, title = { Text("Přidat do alba") }, text = {
        Column(Modifier.verticalScroll(rememberScrollState())) {
            Row(verticalAlignment = Alignment.CenterVertically) { OutlinedTextField(name, { name = it }, Modifier.weight(1f), singleLine = true, label = { Text("Nové album") }); IconButton(enabled = name.isNotBlank(), onClick = { go { Cloud.now.createAlbum(name.trim(), l) } }) { Icon(Icons.Default.Add, "Vytvořit album", tint = Accent) } }
            if (albums == null) LinearProgressIndicator(Modifier.fillMaxWidth().padding(top = 12.dp))
            albums?.forEach { a -> Row(Modifier.fillMaxWidth().clickable { go { Cloud.now.albumAdd(a.id, l) } }.padding(vertical = 12.dp), verticalAlignment = Alignment.CenterVertically) { Icon(Icons.Default.PhotoAlbum, null, tint = Accent); Text(a.name, Modifier.padding(start = 12.dp).weight(1f)); Text("${a.count}", color = Dim) } }
        }
    }, confirmButton = { TextButton(onClick = { Ui.dialog = null }) { Text("Zrušit") } })
}

// ============================================================ Sdílené a Přenosy
@Composable
fun SharedTab() {
    var part by remember { mutableStateOf("ja") }
    var rev by remember { mutableIntStateOf(0) }
    val c = LocalContext.current
    val m = marks()
    val mine by produceState<List<Link>?>(null, rev, Db.rev) { value = withContext(Dispatchers.IO) { try { Cloud.now.links() } catch (e: Exception) { if (value == null) Msg.error(e); value ?: emptyList() } } }
    val other = live { Db.sharedWithMe().distinctBy { it.id } }
    LazyColumn(Modifier.fillMaxSize(), contentPadding = PaddingValues(14.dp, 10.dp, 14.dp, 24.dp), verticalArrangement = Arrangement.spacedBy(8.dp)) {
        item { Row(verticalAlignment = Alignment.CenterVertically) { Chips(listOf("ja" to "Sdílím", "mne" to "Se mnou"), part, Modifier.weight(1f)) { part = it }; if (Cloud.now.opensLinks) TextButton(onClick = { Ui.dialog = { LinkDialog() } }) { Icon(Icons.Default.AddLink, null, Modifier.size(18.dp)); Text("Otevřít odkaz", Modifier.padding(start = 6.dp)) } } }
        if (part == "ja") {
            items(mine.orEmpty(), key = { it.id }) { l ->
                Row(verticalAlignment = Alignment.CenterVertically) {
                    l.item?.let { ItemCard(it, "row", m, emptyList(), l.note.ifEmpty { "Veřejný odkaz" }, Modifier.weight(1f)) } ?: Text(l.url, Modifier.weight(1f), maxLines = 1)
                    if (l.url.isNotEmpty()) IconButton(onClick = { clip(c, l.url) }) { Icon(Icons.Default.ContentCopy, "Kopírovat odkaz", tint = Dim) }
                    IconButton(onClick = { Ui.dialog = { Confirm("Zrušit sdílení?", "Odkazy na ${l.item?.name ?: "tento soubor"} přestanou fungovat. Soubor v cloudu zůstane.", "Zrušit sdílení") { App.run { Cloud.now.unshare(l); l.item?.let { i -> Db.get(i.id)?.let { Db.put(listOf(it.copy(shared = 0))) } }; App.ui { rev++ }; Msg.show("Sdílení je zrušené.") } } } }) { Icon(Icons.Default.LinkOff, "Zrušit sdílení", tint = Bad) }
                }
            }
            if (mine == null) item { Center("Načítám…") } else if (mine!!.isEmpty()) item { Center("Zatím nic nesdílíte. Odkaz vytvoříte z nabídky u souboru nebo složky.", Icons.Default.Link) }
        } else {
            items(other.orEmpty(), key = { it.id }) { ItemCard(it, "row", m, other.orEmpty(), if (it.dir) "Složka" else Core.size(it.size), Modifier.fillMaxWidth()) }
            if (other != null && other.isEmpty()) item { Center(if (Cloud.now.id == "od") "Seznam všeho, co s vámi kdo sdílí, Microsoft jiným aplikacím v listopadu 2026 vypnul. Uvidíte tu složky, které jste si přidali do svého OneDrivu, a odkazy otevřené tlačítkem nahoře." else "Nikdo s vámi žádnou složku nesdílí.", Icons.Default.People) }
        }
    }
}

@Composable
private fun LinkDialog() {
    var u by remember { mutableStateOf("") }
    AlertDialog(onDismissRequest = { Ui.dialog = null }, title = { Text("Otevřít sdílený odkaz") }, text = { Column { Text("Vložte odkaz OneDrive, který vám někdo poslal. Zůstane v seznamu Se mnou.", fontSize = 13.sp, color = Dim); OutlinedTextField(u, { u = it }, Modifier.fillMaxWidth().padding(top = 8.dp), singleLine = true, label = { Text("Odkaz") }) } },
        confirmButton = { Button(enabled = u.trim().startsWith("https://"), onClick = { Ui.dialog = null; App.run { val i = Cloud.now.openLink(u.trim()); Db.link(i); App.ui { if (i.dir) Nav.open(i) else openItem(i, listOf(i)) } } }) { Text("Otevřít") } }, dismissButton = { TextButton(onClick = { Ui.dialog = null }) { Text("Zrušit") } })
}

@Composable
fun JobsTab() {
    val l = live { Db.jobs() }.orEmpty()
    val b = Backup.state
    LazyColumn(Modifier.fillMaxSize(), contentPadding = PaddingValues(14.dp, 10.dp, 14.dp, 24.dp), verticalArrangement = Arrangement.spacedBy(8.dp)) {
        if (b.running) item { Card { Text("Automatické nahrávání", fontWeight = FontWeight.Bold); Text("${b.done + 1} z ${b.total}  ·  ${b.name}", fontSize = 12.sp, color = Dim, maxLines = 1, overflow = TextOverflow.Ellipsis); LinearProgressIndicator({ ((b.done + b.part) / b.total.coerceAtLeast(1)).coerceIn(0f, 1f) }, Modifier.fillMaxWidth().padding(top = 8.dp)) } }
        if (l.any { it.state == Db.DONE || it.state == Db.FAIL }) item { Row { if (l.any { it.state == Db.FAIL }) TextButton(onClick = { App.run { l.filter { it.state == Db.FAIL }.forEach { Jobs.retry(it) } } }) { Text("Zkusit znovu nezdařené") }; Spacer(Modifier.weight(1f)); if (l.any { it.state == Db.DONE }) TextButton(onClick = { App.run { Db.clearDone() } }) { Text("Vyčistit hotové") } } }
        items(l, key = { it.id }) { j ->
            val shape = RoundedCornerShape(14.dp)
            Row(Modifier.fillMaxWidth().clip(shape).background(MaterialTheme.colorScheme.surface).border(1.dp, Border, shape).padding(10.dp), verticalAlignment = Alignment.CenterVertically) {
                Box(Modifier.size(38.dp).clip(RoundedCornerShape(9.dp)).background(kindBrush(Core.kind(j.name))), contentAlignment = Alignment.Center) { Icon(if (j.up) Icons.Default.Upload else Icons.Default.Download, if (j.up) "nahrává se" else "stahuje se", tint = Color.White) }
                Column(Modifier.weight(1f).padding(start = 12.dp)) {
                    Text(j.name, fontSize = 14.sp, fontWeight = FontWeight.SemiBold, maxLines = 1, overflow = TextOverflow.Ellipsis)
                    val n = Jobs.done[j.id] ?: 0L
                    Text(when (j.state) { Db.WAIT -> "Čeká  ·  " + Core.size(j.size); Db.RUN -> Core.size(n) + " z " + Core.size(j.size); Db.DONE -> (if (j.up) "Nahráno  ·  " else "Uloženo do Download  ·  ") + Core.time(j.time); else -> j.error }, fontSize = 12.sp, color = if (j.state == Db.FAIL) Bad else Dim)
                    if (j.state == Db.RUN) LinearProgressIndicator({ if (j.size > 0) (n.toFloat() / j.size).coerceIn(0f, 1f) else 0f }, Modifier.fillMaxWidth().padding(top = 6.dp))
                }
                if (j.state == Db.FAIL) IconButton(onClick = { App.run { Jobs.retry(j) } }) { Icon(Icons.Default.Refresh, "Zkusit znovu", tint = Accent) }
                if (j.state != Db.DONE) IconButton(onClick = { App.run { Jobs.cancel(j) } }) { Icon(Icons.Default.Close, "Zrušit", tint = Dim) } else Icon(Icons.Default.Check, "hotovo", Modifier.padding(10.dp), tint = Ok)
            }
        }
        if (l.isEmpty() && !b.running) item { Center("Žádné přenosy. Nahrávání a stahování uvidíte tady.", Icons.Default.SwapVert) }
    }
}
