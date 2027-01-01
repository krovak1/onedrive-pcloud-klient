package cz.marek.klient

import androidx.activity.compose.BackHandler
import androidx.compose.animation.*
import androidx.compose.foundation.*
import androidx.compose.foundation.layout.*
import androidx.compose.foundation.lazy.*
import androidx.compose.foundation.shape.*
import androidx.compose.foundation.text.*
import androidx.compose.material.icons.Icons
import androidx.compose.material.icons.automirrored.filled.*
import androidx.compose.material.icons.filled.*
import androidx.compose.material3.*
import androidx.compose.material3.pulltorefresh.PullToRefreshBox
import androidx.compose.runtime.*
import androidx.compose.ui.*
import androidx.compose.ui.draw.*
import androidx.compose.ui.focus.*
import androidx.compose.ui.graphics.*
import androidx.compose.ui.graphics.vector.ImageVector
import androidx.compose.ui.layout.ContentScale
import androidx.compose.ui.platform.*
import androidx.compose.ui.res.painterResource
import androidx.compose.ui.res.stringResource
import androidx.compose.ui.semantics.*
import androidx.compose.ui.text.*
import androidx.compose.ui.text.font.*
import androidx.compose.ui.text.input.*
import androidx.compose.ui.text.style.*
import androidx.compose.ui.unit.*
import coil.compose.AsyncImage
import coil.request.ImageRequest
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.delay
import kotlinx.coroutines.launch
import kotlinx.coroutines.withContext

val VIEWS = listOf("big" to "Velké karty", "card" to "Karty", "row" to "Řádky", "line" to "Kompaktní")
fun viewIcon(k: String) = when (k) { "big" -> Icons.Default.CropLandscape; "row" -> Icons.AutoMirrored.Filled.ViewList; "line" -> Icons.Default.ViewHeadline; else -> Icons.Default.GridView }
fun kindIcon(k: Int): ImageVector = when (k) {
    Core.DIR -> Icons.Default.Folder; Core.PHOTO -> Icons.Default.Image; Core.VIDEO -> Icons.Default.Movie; Core.AUDIO -> Icons.Default.MusicNote; Core.PDF -> Icons.Default.PictureAsPdf; Core.DOC -> Icons.Default.Description
    Core.SHEET -> Icons.Default.TableChart; Core.SLIDES -> Icons.Default.Slideshow; Core.ZIP -> Icons.Default.FolderZip; Core.TEXT -> Icons.AutoMirrored.Filled.Article; else -> Icons.AutoMirrored.Filled.InsertDriveFile
}
private fun kindColors(k: Int): Pair<Long, Long> = when (k) {
    Core.DIR -> if (BuildConfig.CLOUD == "pc") 0xFFF5A623 to 0xFFD9661E else 0xFF5B9BFF to 0xFF2A62CC
    Core.PHOTO -> 0xFF22B8A0 to 0xFF0E7C86; Core.VIDEO -> 0xFF9B6BF2 to 0xFF6236B8; Core.AUDIO -> 0xFFF0569A to 0xFFB02A68; Core.PDF -> 0xFFEF5B50 to 0xFFB3261E; Core.DOC -> 0xFF4F8DF0 to 0xFF2456A8
    Core.SHEET -> 0xFF35B36B to 0xFF1B7443; Core.SLIDES -> 0xFFF28B4B to 0xFFBF4C1B; Core.ZIP -> 0xFFC9A25A to 0xFF8A6A2C; Core.TEXT -> 0xFF8593A8 to 0xFF56637A; else -> 0xFF7F8A9A to 0xFF515B69
}
fun kindBrush(k: Int): Brush = kindColors(k).let { Brush.linearGradient(listOf(Color(it.first), Color(it.second))) }
val KIND_NAMES = listOf("Složky", "Fotky", "Videa", "Hudba", "PDF", "Dokumenty", "Tabulky", "Prezentace", "Archivy a instalace", "Texty", "Ostatní")
@Composable fun wide() = LocalConfiguration.current.screenWidthDp >= 600
fun view(page: String): String = App.prefs.live { str("vzhled.$page", if (page == "files") "row" else "card") }

/** Okna a nabídky přes obrazovku. */
object Ui {
    var menu by mutableStateOf<Item?>(null)
    var add by mutableStateOf(false)
    var dialog by mutableStateOf<(@Composable () -> Unit)?>(null)
    fun close() { menu = null; dialog = null; add = false }
}

/** Data z indexu, která se sama obnoví, když se index změní. null = ještě se čtou. */
@Composable
fun <T> live(vararg keys: Any?, f: () -> T): T? {
    val rev = Db.rev
    var v by remember(*keys) { mutableStateOf<T?>(null) }
    LaunchedEffect(rev, *keys) {
        try {
            v = withContext(Dispatchers.IO) { f() }
        } catch (e: kotlinx.coroutines.CancellationException) {
            throw e
        } catch (e: Exception) {
            Msg.error(e)
        }
    }
    return v
}

// ============================================================ okno
@Composable
fun Root(act: MainActivity) {
    val focus = LocalFocusManager.current
    var logged by remember { mutableStateOf(Cloud.now.logged()) }
    val q = Sync.quota
    LaunchedEffect(q, Sync.expired) { logged = Cloud.now.logged() }
    LaunchedEffect(Nav.settings, Nav.page, Nav.show != null, Nav.tab) { focus.clearFocus(true) }
    BackHandler(enabled = logged && !Nav.home()) { Nav.back() }
    Surface(Modifier.fillMaxSize().background(bgBrush()), color = Color.Transparent, contentColor = MaterialTheme.colorScheme.onBackground) {
        val crash = Nav.crash
        when {
            crash != null -> CrashScreen(crash)
            Nav.locked -> LockScreen(act)
            !logged || Nav.page == "login" -> LoginScreen(act) { logged = true; Nav.page = "" }
            else -> Box(Modifier.fillMaxSize()) {
                Column(Modifier.fillMaxSize().safeDrawingPadding()) { MainPane(act) }
                AnimatedVisibility(Nav.page.isNotEmpty(), enter = slideInHorizontally { it }, exit = slideOutHorizontally { it }) {
                    var last by remember { mutableStateOf(Nav.page) }
                    if (Nav.page.isNotEmpty()) last = Nav.page
                    PageScreen(last, act)
                }
                AnimatedVisibility(Nav.settings, enter = slideInHorizontally { it }, exit = slideOutHorizontally { it }) { SettingsScreen(act) }
                Nav.show?.let { ViewerScreen(it, act) }
            }
        }
        Box(Modifier.fillMaxSize()) {
            Files.opening.collectAsState().value?.let { (name, part) ->
                AlertDialog(onDismissRequest = {}, title = { Text("Stahuje se") }, text = { Column { Text(name, maxLines = 2, overflow = TextOverflow.Ellipsis); LinearProgressIndicator({ part }, Modifier.fillMaxWidth().padding(top = 14.dp)) } }, confirmButton = { TextButton(onClick = { Files.cancelOpen = true }) { Text("Zrušit") } })
            }
            Msg.text?.let { m ->
                LaunchedEffect(m) { delay(2500L + 45 * m.length); if (Msg.text == m) Msg.text = null }
                Snackbar(Modifier.align(Alignment.BottomCenter).safeDrawingPadding().padding(start = 14.dp, end = 14.dp, bottom = if (Nav.tab == "files" && Nav.show == null) 84.dp else 14.dp)) { Text(m) }
            }
        }
    }
    if (logged && !Nav.locked) {
        Ui.menu?.let { ItemMenu(it) }
        if (Ui.add) AddMenu(act)
        Ui.dialog?.invoke()
        if (Nav.incoming.isNotEmpty()) FolderPicker("Nahrát " + Core.plural(Nav.incoming.size, "soubor", "soubory", "souborů"), "Nahrát sem", { Nav.incoming = emptyList() }) { id -> Files.upload(Nav.incoming, id); Nav.incoming = emptyList(); Nav.go("prenosy") }
    }
}

@Composable
private fun MainPane(act: MainActivity) {
    if (Nav.picked.isNotEmpty()) PickedBar() else Row(Modifier.fillMaxWidth().padding(start = 14.dp, end = 4.dp, top = 6.dp).heightIn(min = 48.dp), verticalAlignment = Alignment.CenterVertically) {
        if (Nav.search || Nav.query.isNotEmpty()) {
            val fr = remember { FocusRequester() }
            LaunchedEffect(Unit) { if (Nav.search) runCatching { fr.requestFocus() } }
            SearchField(Nav.query, "Hledat v celém cloudu…", { if (Core.validQuery(it)) Nav.query = it else Msg.show("Zadejte nejvýše 64 slov a 512 znaků.") }, Modifier.weight(1f).focusRequester(fr))
            IconButton(onClick = { Nav.search = false; Nav.query = "" }) { Icon(Icons.Default.Close, "Zavřít hledání", tint = Dim) }
        } else {
            val w = LocalConfiguration.current.screenWidthDp
            val small = Modifier.size(if (w < 400) 42.dp else 46.dp)
            Image(painterResource(R.drawable.ic_fg), null, Modifier.size(34.dp).clip(RoundedCornerShape(9.dp)).background(Brush.linearGradient(listOf(Color(BRAND), if (BuildConfig.CLOUD == "pc") Color(0xFFD9680F) else Color(0xFF2459C2)))).scale(1.35f))
            Text(if (w < 340) "" else stringResource(R.string.app_name), fontWeight = FontWeight.Bold, fontSize = if (w < 400) 16.sp else 19.sp, softWrap = false, maxLines = 1, overflow = TextOverflow.Ellipsis, modifier = Modifier.weight(1f).padding(start = 10.dp))
            IconButton(onClick = { Nav.search = true }, small) { Icon(Icons.Default.Search, "Hledat", tint = Dim) }
            if (Nav.tab == "files") SortButton(small)
            if (Nav.tab == "files") ViewButton("files", small)
            if (Nav.tab == "photos") { IconButton(onClick = { Nav.page = "galerie" }, small) { Icon(Icons.Default.FolderSpecial, "Které složky ukazovat", tint = Dim) }; ColumnsButton(small) }
            IconButton(onClick = { Nav.settings = true }, small) { Icon(Icons.Default.Settings, "Nastavení", tint = Dim) }
        }
    }
    val at = Nav.TABS.indexOfFirst { it.first == Nav.tab }.coerceAtLeast(0)
    ScrollableTabRow(at, containerColor = Color.Transparent, edgePadding = 6.dp) {
        Nav.TABS.forEachIndexed { i, (k, n) ->
            Tab(at == i, { Nav.go(k) }, unselectedContentColor = Dim) { Text(n, maxLines = 1, softWrap = false, fontSize = 14.sp, fontWeight = FontWeight.SemiBold, modifier = Modifier.padding(horizontal = 14.dp, vertical = 13.dp)) }
        }
    }
    if (Sync.expired) Row(Modifier.fillMaxWidth().background(Bad.copy(.16f)).padding(start = 14.dp, end = 6.dp), verticalAlignment = Alignment.CenterVertically) {
        Text("Přihlášení vypršelo. Offline soubory fungují dál.", fontSize = 13.sp, modifier = Modifier.weight(1f)); TextButton(onClick = { Nav.page = "login" }) { Text("Přihlásit") }
    }
    if (Sync.busy) LinearProgressIndicator(Modifier.fillMaxWidth().height(2.dp)) else Spacer(Modifier.height(2.dp))
    if (!Sync.ready && Sync.found > 0) Text("První načtení cloudu: " + Core.items(Sync.found) + ". Prohlížet můžete už teď.", fontSize = 12.sp, color = Dim, modifier = Modifier.padding(horizontal = 14.dp, vertical = 4.dp))
    Box(Modifier.fillMaxSize()) {
        if (Nav.query.isNotBlank()) SearchResults() else when (Nav.tab) {
            "files" -> FilesTab(act)
            "photos" -> PhotosTab()
            "shared" -> SharedTab()
            "prenosy" -> JobsTab()
            else -> HomeTab(act)
        }
    }
}

@Composable
fun Pull(content: @Composable () -> Unit) {
    var on by remember { mutableStateOf(false) }
    val scope = rememberCoroutineScope()
    PullToRefreshBox(on, { on = true; scope.launch { withContext(Dispatchers.IO) { try { Sync.run() } catch (e: Exception) { Msg.error(e) } }; on = false } }, Modifier.fillMaxSize()) { content() }
}

@Composable
fun SearchField(value: String, hint: String, onChange: (String) -> Unit, modifier: Modifier) {
    BasicTextField(value, onChange, modifier.height(42.dp), singleLine = true, cursorBrush = SolidColor(Accent), textStyle = TextStyle(color = MaterialTheme.colorScheme.onSurface, fontSize = 15.sp), keyboardOptions = KeyboardOptions(imeAction = ImeAction.Search)) { inner ->
        Row(Modifier.fillMaxSize().clip(RoundedCornerShape(21.dp)).background(Surface2).padding(horizontal = 14.dp), verticalAlignment = Alignment.CenterVertically) {
            Icon(Icons.Default.Search, null, tint = Dim, modifier = Modifier.size(18.dp))
            Box(Modifier.padding(start = 8.dp)) { if (value.isEmpty()) Text(hint, color = Dim, fontSize = 15.sp, maxLines = 1); inner() }
        }
    }
}

@Composable
private fun <T> Choice(icon: ImageVector, label: String, modifier: Modifier, l: List<Pair<T, String>>, cur: T, ic: (T) -> ImageVector?, pick: (T) -> Unit) {
    var open by remember { mutableStateOf(false) }
    Box {
        IconButton(onClick = { open = true }, modifier) { Icon(icon, label, tint = Dim) }
        DropdownMenu(open, { open = false }) {
            l.forEach { (k, n) -> DropdownMenuItem({ Text(n, fontWeight = if (cur == k) FontWeight.Bold else FontWeight.Normal) }, { pick(k); open = false }, leadingIcon = ic(k)?.let { i -> { Icon(i, null, tint = if (cur == k) Accent else Dim) } }, trailingIcon = { if (cur == k) Icon(Icons.Default.Check, "vybráno", tint = Accent) }) }
        }
    }
}
@Composable fun ViewButton(page: String, m: Modifier = Modifier) = Choice(viewIcon(view(page)), "Vzhled", m, VIEWS, view(page), ::viewIcon) { App.prefs.put("vzhled.$page", it) }
@Composable fun SortButton(m: Modifier = Modifier) = Choice(Icons.AutoMirrored.Filled.Sort, "Řazení", m, Core.SORTS, App.prefs.live { str("razeni", "name") }, { null }) { App.prefs.put("razeni", it) }
@Composable fun ColumnsButton(m: Modifier = Modifier) = Choice(Icons.Default.GridView, "Velikost náhledů", m, listOf(2 to "Velké", 3 to "Střední", 4 to "Menší", 6 to "Malé"), App.prefs.live { int("sloupce", 3) }, { null }) { App.prefs.put("sloupce", it) }

@Composable
fun Center(text: String, icon: ImageVector? = null, action: String = "", onClick: () -> Unit = {}) = Column(Modifier.fillMaxWidth().padding(28.dp), horizontalAlignment = Alignment.CenterHorizontally) {
    if (icon != null) Icon(icon, null, Modifier.size(52.dp).padding(bottom = 12.dp), tint = Dim)
    Text(text, color = Dim, textAlign = TextAlign.Center)
    if (action.isNotEmpty()) Button(onClick = onClick, Modifier.padding(top = 14.dp)) { Text(action) }
}

@Composable
fun Chips(l: List<Pair<String, String>>, cur: String, modifier: Modifier = Modifier, pick: (String) -> Unit) = LazyRow(modifier, horizontalArrangement = Arrangement.spacedBy(7.dp)) {
    items(l, key = { it.first }) { (k, n) -> FilterChip(cur == k, { pick(k) }, { Text(n, maxLines = 1) }) }
}

@Composable
fun TopLine(title: String, sub: String = "", back: () -> Unit = { Nav.back() }, more: @Composable RowScope.() -> Unit = {}) = Row(Modifier.fillMaxWidth().padding(end = 6.dp), verticalAlignment = Alignment.CenterVertically) {
    IconButton(onClick = back) { Icon(Icons.AutoMirrored.Filled.ArrowBack, "Zpět") }
    Column(Modifier.weight(1f).padding(vertical = 6.dp)) { Text(title, fontWeight = FontWeight.Bold, fontSize = 20.sp, maxLines = 1, overflow = TextOverflow.Ellipsis, modifier = Modifier.semantics { heading() }); if (sub.isNotEmpty()) Text(sub, color = Dim, fontSize = 12.sp, lineHeight = 16.sp) }
    more()
}

@Composable
fun Head(title: String, icon: ImageVector, brush: Brush, more: (() -> Unit)? = null) = Row(Modifier.fillMaxWidth().then(if (more != null) Modifier.clickable { more() } else Modifier).padding(horizontal = 14.dp).padding(top = 16.dp, bottom = 8.dp), verticalAlignment = Alignment.CenterVertically) {
    Box(Modifier.size(24.dp).clip(RoundedCornerShape(7.dp)).background(brush), contentAlignment = Alignment.Center) { Icon(icon, null, Modifier.size(15.dp), tint = Color.White) }
    Text(title, fontSize = 18.sp, fontWeight = FontWeight.Bold, modifier = Modifier.padding(start = 10.dp).weight(1f).semantics { heading() })
    if (more != null) Icon(Icons.AutoMirrored.Filled.KeyboardArrowRight, "Zobrazit víc", tint = Dim)
}

@Composable
fun Card(modifier: Modifier = Modifier, click: (() -> Unit)? = null, content: @Composable ColumnScope.() -> Unit) = Column(modifier.fillMaxWidth().clip(RoundedCornerShape(18.dp)).background(Brush.linearGradient(listOf(MaterialTheme.colorScheme.surface, Surface2))).border(1.dp, Border, RoundedCornerShape(18.dp)).then(if (click != null) Modifier.clickable { click() } else Modifier).padding(14.dp), content = content)

// ============================================================ položky
/** Náhled: obrázek z cloudu, nebo barevná dlaždice s ikonou typu. */
@Composable
fun Thumb(i: Item, modifier: Modifier, corner: Dp, px: Int = 360, icon: Float = .5f) {
    val pic = i.media || i.kind == Core.PDF
    Box(modifier.clip(RoundedCornerShape(corner)).background(kindBrush(i.kind)), contentAlignment = Alignment.Center) {
        Icon(kindIcon(i.kind), null, Modifier.fillMaxSize(icon), tint = Color.White.copy(if (pic) .5f else .95f))
        if (pic) AsyncImage(ImageRequest.Builder(LocalContext.current).data(if (i.kind == Core.PHOTO) Files.picture(i, px) else App.thumb(i, px)).size(px).crossfade(120).build(), null, Modifier.fillMaxSize(), contentScale = ContentScale.Crop)
        if (i.kind == Core.VIDEO) Icon(Icons.Default.PlayCircle, "video", Modifier.fillMaxSize(.34f), tint = Color.White.copy(.92f))
    }
}

fun click(i: Item, siblings: List<Item>) {
    if (Nav.picked.isNotEmpty()) toggle(i) else if (i.dir) Nav.open(i) else openItem(i, siblings)
}
fun toggle(i: Item) { val n = Nav.picked.indexOfFirst { it.id == i.id }; if (n >= 0) Nav.picked.removeAt(n) else Nav.picked.add(i) }
fun openItem(i: Item, siblings: List<Item>) {
    App.scope.launch { Db.touch(i.id) }
    when (i.kind) {
        Core.PHOTO, Core.VIDEO, Core.AUDIO -> { val l = siblings.filter { if (i.kind == Core.AUDIO) it.kind == Core.AUDIO else it.media }.ifEmpty { listOf(i) }; Nav.show = Show(l, l.indexOfFirst { it.id == i.id }.coerceAtLeast(0)) }
        Core.PDF -> Nav.show = Show(listOf(i), 0)
        Core.TEXT -> if (i.size < 1_000_000) Nav.show = Show(listOf(i), 0) else Files.openWith(App.ctx.top ?: return, i)
        else -> Files.openWith(App.ctx.top ?: return, i)
    }
}

/** Značky u názvu: hvězdička, offline, sdílení. */
class Marks(val stars: Set<String>, val offline: Set<String>, val local: Map<String, String>)
@Composable fun marks(): Marks = live { Marks(Db.stars(), Db.offline(), Db.locals()) } ?: Marks(emptySet(), emptySet(), emptyMap())

@Composable
private fun MarkRow(i: Item, m: Marks) {
    if (i.id in m.stars) Icon(Icons.Default.Star, "oblíbené", Modifier.padding(start = 5.dp).size(14.dp), tint = Color(0xFFF5B301))
    if (i.id in m.offline || m.local[i.id] != null) Icon(if (i.dir || m.local[i.id] == i.hash) Icons.Default.OfflinePin else Icons.Default.Downloading, if (i.dir || m.local[i.id] == i.hash) "offline" else "stahuje se", Modifier.padding(start = 5.dp).size(14.dp), tint = Ok)
    if (i.shared > 0) Icon(Icons.Default.People, "sdílené", Modifier.padding(start = 5.dp).size(14.dp), tint = Dim)
}

@Composable
fun ItemCard(i: Item, mode: String, m: Marks, siblings: List<Item>, sub: String = "", modifier: Modifier = Modifier) {
    val on = Nav.picked.any { it.id == i.id }
    val shape = RoundedCornerShape(if (mode == "line") 8.dp else 14.dp)
    val base = modifier.clip(shape).then(if (on) Modifier.background(Sel).border(1.5.dp, Accent, shape) else if (mode == "line") Modifier else Modifier.background(MaterialTheme.colorScheme.surface).border(1.dp, Border, shape))
        .combinedClickable(onLongClickLabel = "Vybrat", onLongClick = { toggle(i) }) { click(i, siblings) }
    val info = sub.ifEmpty { if (i.dir) Core.date(i.modified) else Core.size(i.size) + "  ·  " + Core.date(i.modified) }
    @Composable fun Dots() = if (on) Icon(Icons.Default.CheckCircle, "vybráno", Modifier.padding(9.dp).size(22.dp), tint = Accent) else IconButton(onClick = { Ui.menu = i }, Modifier.size(40.dp)) { Icon(Icons.Default.MoreVert, "Nabídka: ${i.name}", tint = Dim) }
    when (mode) {
        "row", "line" -> Row(base.padding(start = if (mode == "row") 9.dp else 4.dp, top = if (mode == "row") 8.dp else 4.dp, bottom = if (mode == "row") 8.dp else 4.dp), verticalAlignment = Alignment.CenterVertically) {
            Thumb(i, Modifier.size(if (mode == "row") 46.dp else 30.dp), if (mode == "row") 10.dp else 7.dp, 180, .56f)
            Column(Modifier.weight(1f).padding(start = 12.dp)) {
                Row(verticalAlignment = Alignment.CenterVertically) { Text(i.name, fontWeight = FontWeight.SemiBold, fontSize = 14.sp, maxLines = 1, overflow = TextOverflow.Ellipsis, modifier = Modifier.weight(1f, false)); MarkRow(i, m) }
                if (mode == "row") Text(info, fontSize = 12.sp, color = Dim, maxLines = 1, overflow = TextOverflow.Ellipsis)
            }
            if (mode == "line" && !i.dir) Text(Core.size(i.size), fontSize = 12.sp, color = Dim, maxLines = 1, modifier = Modifier.padding(start = 8.dp))
            Dots()
        }
        else -> Column(base.padding(7.dp)) {
            Thumb(i, Modifier.fillMaxWidth().height(if (mode == "big") 170.dp else 104.dp), 9.dp, if (mode == "big") 720 else 420, .42f)
            Row(Modifier.padding(start = 6.dp, top = 4.dp), verticalAlignment = Alignment.CenterVertically) {
                Column(Modifier.weight(1f)) {
                    Row(verticalAlignment = Alignment.CenterVertically) { Text(i.name, fontWeight = FontWeight.SemiBold, fontSize = 13.sp, maxLines = 1, overflow = TextOverflow.Ellipsis, modifier = Modifier.weight(1f, false)); MarkRow(i, m) }
                    Text(if (i.dir) Core.date(i.modified) else Core.size(i.size), fontSize = 11.sp, color = Dim, maxLines = 1)
                }
                Dots()
            }
        }
    }
}

@Composable
private fun PickedBar() = Row(Modifier.fillMaxWidth().background(Sel).padding(horizontal = 4.dp).heightIn(min = 54.dp), verticalAlignment = Alignment.CenterVertically) {
    val l = Nav.picked.toList()
    val c = LocalContext.current
    IconButton(onClick = { Nav.picked.clear() }) { Icon(Icons.Default.Close, "Zrušit výběr") }
    Text("${l.size}", fontWeight = FontWeight.Bold, fontSize = 18.sp, modifier = Modifier.weight(1f))
    val clear = { Nav.picked.clear() }
    IconButton(onClick = { Files.share(c, l); clear() }) { Icon(Icons.Default.Share, "Odeslat") }
    IconButton(onClick = { Files.toPhone(l); clear() }) { Icon(Icons.Default.Download, "Uložit do telefonu") }
    IconButton(onClick = { Acts.move(l) }) { Icon(Icons.AutoMirrored.Filled.DriveFileMove, "Přesunout") }
    IconButton(onClick = { Acts.delete(l) }) { Icon(Icons.Default.Delete, "Smazat") }
    var open by remember { mutableStateOf(false) }
    Box {
        IconButton(onClick = { open = true }) { Icon(Icons.Default.MoreVert, "Další") }
        DropdownMenu(open, { open = false }) {
            @Composable fun It(ic: ImageVector, t: String, f: () -> Unit) = DropdownMenuItem({ Text(t) }, { open = false; f() }, leadingIcon = { Icon(ic, null, tint = Accent) })
            It(Icons.Default.ContentCopy, "Kopírovat do") { Acts.copy(l) }
            It(Icons.Default.OfflinePin, "Mít offline") { App.run { Files.keep(l, true) }; clear() }
            It(Icons.Default.Star, "Přidat do oblíbených") { App.run { Db.star(l.map { it.id }, true) }; clear() }
            if (Cloud.now.hasAlbums && l.all { it.media }) It(Icons.Default.PhotoAlbum, "Přidat do alba") { Acts.toAlbum(l) }
            Nav.album?.let { a -> It(Icons.Default.RemoveCircleOutline, "Odebrat z alba") { App.run { Cloud.now.albumRemove(a.id, l); Msg.show("Odebráno z alba, v cloudu fotky zůstaly."); Albums.rev++ }; clear() } }
        }
    }
}

@Composable
private fun SearchResults() {
    val q = Nav.query
    var kind by remember { mutableStateOf("-1") }
    val l = live(q, kind) { Db.search(q, kind.toInt()) }
    var more by remember(q) { mutableStateOf<List<Item>>(emptyList()) }
    // obsah dokumentů prohledává server, proto až po chvíli bez psaní
    LaunchedEffect(q) { delay(700); if (q.trim().length > 2) more = withContext(Dispatchers.IO) { runCatching { Cloud.now.search(q.trim()) }.getOrDefault(emptyList()) } }
    val all = remember(l, more, kind) { val have = l.orEmpty().map { it.id }.toSet(); l.orEmpty() + more.filter { it.id !in have && (kind == "-1" || it.kind == kind.toInt()) } }
    val m = marks()
    val where = live(all) { all.associate { it.id to Db.where(it) } }.orEmpty()
    LazyColumn(Modifier.fillMaxSize(), contentPadding = PaddingValues(14.dp, 10.dp, 14.dp, 90.dp), verticalArrangement = Arrangement.spacedBy(8.dp)) {
        item { Chips(listOf("-1" to "Všechno") + listOf(Core.DIR, Core.PHOTO, Core.VIDEO, Core.PDF, Core.DOC, Core.SHEET, Core.AUDIO, Core.ZIP).map { "$it" to KIND_NAMES[it] }, kind) { kind = it } }
        items(all, key = { it.id }) { ItemCard(it, "row", m, all, where[it.id].orEmpty(), Modifier.fillMaxWidth()) }
        if (l != null && all.isEmpty()) item { Center("Nic takového v cloudu není." + if (!Sync.ready) " Seznam souborů se ještě načítá." else "", Icons.Default.SearchOff) }
    }
}

// ============================================================ přihlášení, zámek, pád
@Composable
private fun LoginScreen(act: MainActivity, done: () -> Unit) = Column(Modifier.fillMaxSize().safeDrawingPadding().verticalScroll(rememberScrollState()).padding(24.dp), horizontalAlignment = Alignment.CenterHorizontally, verticalArrangement = Arrangement.Center) {
    val t = Cloud.now.title
    Image(painterResource(R.drawable.ic_fg), null, Modifier.size(108.dp).clip(RoundedCornerShape(28.dp)).background(Brush.linearGradient(listOf(Color(BRAND), if (BuildConfig.CLOUD == "pc") Color(0xFFD9680F) else Color(0xFF2459C2)))).scale(1.35f))
    Text(stringResource(R.string.app_name), fontSize = 28.sp, fontWeight = FontWeight.Bold, modifier = Modifier.padding(top = 18.dp))
    Text(if (Sync.expired) "Přihlášení vypršelo. Přihlaste se prosím znovu, soubory a nastavení zůstaly." else "Soubory, fotky a záloha telefonu v jednom.", color = Dim, textAlign = TextAlign.Center, modifier = Modifier.padding(top = 6.dp, bottom = 22.dp))
    if (!Sync.expired) Card(Modifier.widthIn(max = 460.dp)) {
        listOf(Icons.Default.Folder to "Správce souborů s offline kopiemi, verzemi a košem", Icons.Default.PhotoLibrary to "Galerie podle dnů, alba a vzpomínky", Icons.Default.CloudUpload to "Automatická záloha fotek a videí", Icons.Default.Share to "Sdílení odkazem a skenování dokumentů").forEach { (i, s) ->
            Row(Modifier.padding(vertical = 7.dp), verticalAlignment = Alignment.CenterVertically) { Icon(i, null, tint = Accent); Text(s, Modifier.padding(start = 14.dp), fontSize = 14.sp) }
        }
    }
    val auth = com.google.android.gms.auth.api.identity.Identity.getAuthorizationClient(act)
    var busy by remember { mutableStateOf(false) }
    fun accept(result: com.google.android.gms.auth.api.identity.AuthorizationResult) {
        App.run {
            try {
                Drive.connect(result.accessToken ?: throw CloudError("Přístup k Disku nebyl udělen."))
                App.ui { Sync.expired = false; done() }
                Sync.run()
            } finally { App.ui { busy = false } }
        }
    }
    val prompt = androidx.activity.compose.rememberLauncherForActivityResult(
        androidx.activity.result.contract.ActivityResultContracts.StartIntentSenderForResult()
    ) { r ->
        busy = false
        if (r.resultCode == android.app.Activity.RESULT_OK && r.data != null) {
            try { accept(auth.getAuthorizationResultFromIntent(r.data!!)) }
            catch (e: Exception) { Msg.error(e) }
        }
    }
    Button(onClick = {
        busy = true
        auth.authorize(Drive.authRequest()).addOnSuccessListener { result ->
            try {
                val pi = result.pendingIntent
                if (pi == null) accept(result)
                else prompt.launch(androidx.activity.result.IntentSenderRequest.Builder(pi.intentSender).build())
            } catch (e: Exception) { busy = false; Msg.error(e) }
        }.addOnFailureListener { busy = false; Msg.error(it) }
    }, enabled = !busy, modifier = Modifier.padding(top = 24.dp).height(50.dp)) {
        Text(if (busy) "Připojuji…" else "Přihlásit se přes Google", fontSize = 16.sp)
    }
    Text("Účet vyberete v dialogu Google. Heslo aplikace neuvidí, přihlášení zůstává zašifrované v telefonu.", color = Dim, fontSize = 12.sp, lineHeight = 16.sp, textAlign = TextAlign.Center, modifier = Modifier.padding(top = 14.dp).widthIn(max = 420.dp))
}

@Composable
private fun LockScreen(act: MainActivity) = Column(Modifier.fillMaxSize().safeDrawingPadding(), horizontalAlignment = Alignment.CenterHorizontally, verticalArrangement = Arrangement.Center) {
    LaunchedEffect(Unit) { act.unlock() }
    Icon(Icons.Default.Lock, null, Modifier.size(64.dp), tint = Accent)
    Text(stringResource(R.string.app_name) + " je zamčený", fontSize = 20.sp, fontWeight = FontWeight.Bold, modifier = Modifier.padding(16.dp))
    Button(onClick = { act.unlock() }) { Text("Odemknout") }
}

@Composable
private fun CrashScreen(text: String) {
    val c = LocalContext.current
    Column(Modifier.fillMaxSize().safeDrawingPadding().padding(16.dp)) {
        Text("Aplikace minule spadla", fontSize = 22.sp, fontWeight = FontWeight.Bold)
        Text("Pošlete prosím text chyby autorovi.", color = Dim, fontSize = 13.sp, modifier = Modifier.padding(vertical = 8.dp))
        Box(Modifier.weight(1f).fillMaxWidth().clip(RoundedCornerShape(8.dp)).background(Surface2).padding(10.dp).verticalScroll(rememberScrollState())) { Text(text, fontFamily = FontFamily.Monospace, fontSize = 11.sp) }
        Row(Modifier.padding(top = 10.dp), horizontalArrangement = Arrangement.spacedBy(8.dp)) {
            OutlinedButton(onClick = { Files.shareText(c, text) }) { Text("Poslat") }
            Button(onClick = { App.crashFile().delete(); Nav.crash = null }) { Text("Pokračovat") }
        }
    }
}
