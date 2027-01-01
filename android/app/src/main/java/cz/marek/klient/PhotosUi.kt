package cz.marek.klient

import androidx.compose.animation.AnimatedVisibility
import androidx.compose.animation.fadeIn
import androidx.compose.animation.fadeOut
import androidx.compose.foundation.*
import androidx.compose.foundation.gestures.*
import androidx.compose.foundation.layout.*
import androidx.compose.foundation.lazy.*
import androidx.compose.foundation.lazy.grid.*
import androidx.compose.foundation.pager.*
import androidx.compose.foundation.shape.*
import androidx.compose.material.icons.Icons
import androidx.compose.material.icons.automirrored.filled.*
import androidx.compose.material.icons.filled.*
import androidx.compose.material3.*
import androidx.compose.runtime.*
import androidx.compose.ui.*
import androidx.compose.ui.draw.*
import androidx.compose.ui.geometry.Offset
import androidx.compose.ui.graphics.*
import androidx.compose.ui.input.pointer.*
import androidx.compose.ui.layout.ContentScale
import androidx.compose.ui.layout.onSizeChanged
import androidx.compose.ui.platform.LocalContext
import androidx.compose.ui.text.font.FontFamily
import androidx.compose.ui.text.font.FontWeight
import androidx.compose.ui.text.style.TextOverflow
import androidx.compose.ui.unit.*
import androidx.compose.ui.viewinterop.AndroidView
import androidx.media3.common.MediaItem
import androidx.media3.common.PlaybackException
import androidx.media3.common.Player
import androidx.media3.exoplayer.ExoPlayer
import androidx.media3.ui.PlayerView
import coil.compose.AsyncImage
import coil.request.ImageRequest
import java.time.LocalDate
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.delay
import kotlinx.coroutines.launch
import kotlinx.coroutines.withContext

object Albums { var rev by mutableIntStateOf(0) }

@Composable
fun PhotosTab() {
    val key = Gallery.key
    val all = live(key) { Gallery.load() }
    val part = Nav.photos
    Column(Modifier.fillMaxSize()) {
        val album = Nav.album
        if (album != null) { AlbumPage(album); return@Column }
        Chips(listOf("vse" to "Všechno", "vzpominky" to "Vzpomínky", "videa" to "Videa") + (if (Cloud.now.hasAlbums) listOf("alba" to "Alba") else emptyList()) + listOf("slozky" to "Složky"), part, Modifier.padding(horizontal = 14.dp, vertical = 4.dp)) { Nav.photos = it }
        when {
            all == null -> Center("Načítám fotky…")
            all.isEmpty() && App.prefs.live { bool("galerie_jen", false) } -> Center("Ve vybraných složkách žádné fotky nejsou.", Icons.Default.PhotoLibrary, "Vybrat složky") { Nav.page = "galerie" }
            all.isEmpty() -> Pull { LazyColumn(Modifier.fillMaxSize()) { item { Center(if (!Sync.ready) "Načítám seznam fotek z cloudu…" else "V cloudu zatím žádné fotky nejsou. Zapněte zálohování a objeví se tu samy.", Icons.Default.PhotoLibrary) } } }
            part == "vzpominky" -> Memories(all)
            part == "alba" -> AlbumList()
            part == "slozky" -> FolderList(all)
            part == "videa" -> { val v = remember(all) { all.filter { it.kind == Core.VIDEO } }; if (v.isEmpty()) Center("Žádná videa.", Icons.Default.Movie) else Pull { DayGrid(v) } }
            else -> Pull { DayGrid(all) }
        }
    }
}

/** Mřížka po dnech s posuvníkem, který ukazuje měsíc. */
@Composable
fun DayGrid(l: List<Item>, state: LazyGridState = rememberLazyGridState()) {
    val cols = App.prefs.live { int("sloupce", 3) } * if (wide()) 2 else 1
    val days = remember(l) { Gallery.days(l) }
    val scope = rememberCoroutineScope()
    // pořadí prvního prvku každého dne v mřížce
    val starts = remember(days) { var n = 0; days.map { (d, x) -> (n to d).also { n += x.size + 1 } } }
    val total = l.size + days.size
    Box(Modifier.fillMaxSize()) {
        LazyVerticalGrid(GridCells.Fixed(cols), Modifier.fillMaxSize(), state, contentPadding = PaddingValues(6.dp, 0.dp, 6.dp, 24.dp), horizontalArrangement = Arrangement.spacedBy(3.dp), verticalArrangement = Arrangement.spacedBy(3.dp)) {
            days.forEachIndexed { n, (d, x) ->
                item("d$d", { GridItemSpan(maxLineSpan) }, "den") {
                    val first = n == 0 || days[n - 1].first.let { it.month != d.month || it.year != d.year }
                    Column(Modifier.fillMaxWidth().padding(start = 8.dp, top = if (first) 14.dp else 8.dp, bottom = 5.dp)) {
                        if (first) Text(Core.month(d), fontSize = 20.sp, fontWeight = FontWeight.Bold)
                        Row(verticalAlignment = Alignment.CenterVertically) {
                            Text(Core.dayName(d), fontSize = 13.sp, color = Dim, modifier = Modifier.weight(1f))
                            if (Nav.picked.isNotEmpty()) { val on = x.all { i -> Nav.picked.any { it.id == i.id } }; IconButton(onClick = { val ids = x.map { it.id }.toSet(); Nav.picked.removeAll { it.id in ids }; if (!on) Nav.picked.addAll(x) }, Modifier.size(34.dp)) { Icon(if (on) Icons.Default.CheckCircle else Icons.Default.RadioButtonUnchecked, "Vybrat celý den", tint = if (on) Accent else Dim) } }
                        }
                    }
                }
                items(x, { it.id }, null, { "foto" }) { Cell(it, l, cols) }
            }
        }
        if (total > cols * 12) Scroller(state, total, starts) { scope.launch { state.scrollToItem(it) } }
    }
}

@Composable
private fun Cell(i: Item, l: List<Item>, cols: Int) {
    val on = Nav.picked.any { it.id == i.id }
    Box(Modifier.aspectRatio(1f).combinedClickable(onLongClickLabel = "Vybrat", onLongClick = { toggle(i) }, onClickLabel = i.name) { click(i, l) }) {
        Thumb(i, Modifier.fillMaxSize().padding(if (on) 9.dp else 0.dp), if (on) 10.dp else 3.dp, if (cols <= 2) 640 else if (cols <= 4) 360 else 200, .3f)
        if (i.kind == Core.VIDEO && i.dur > 0) Text(Core.duration(i.dur), color = Color.White, fontSize = 11.sp, modifier = Modifier.align(Alignment.BottomEnd).padding(4.dp).background(Color.Black.copy(.5f), RoundedCornerShape(4.dp)).padding(horizontal = 4.dp))
        if (Nav.picked.isNotEmpty()) Icon(if (on) Icons.Default.CheckCircle else Icons.Default.RadioButtonUnchecked, if (on) "vybráno" else null, Modifier.padding(5.dp).size(22.dp), tint = if (on) Accent else Color.White.copy(.85f))
    }
}

@Composable
private fun BoxScope.Scroller(state: LazyGridState, total: Int, starts: List<Pair<Int, LocalDate>>, go: (Int) -> Unit) {
    var height by remember { mutableIntStateOf(1) }
    var drag by remember { mutableStateOf<Float?>(null) }
    val pos by remember(total) { derivedStateOf { val vis = state.layoutInfo.visibleItemsInfo.size.coerceAtLeast(1); (state.firstVisibleItemIndex.toFloat() / (total - vis).coerceAtLeast(1)).coerceIn(0f, 1f) } }
    val p = drag ?: pos
    val dens = LocalContext.current.resources.displayMetrics.density
    val knob = 46 * dens
    Box(Modifier.align(Alignment.CenterEnd).fillMaxHeight().padding(vertical = 8.dp).width(30.dp).onSizeChanged { height = it.height }) {
        AnimatedVisibility(state.isScrollInProgress || drag != null, enter = fadeIn(), exit = fadeOut(), modifier = Modifier.align(Alignment.TopEnd).offset { IntOffset(0, (p * (height - knob)).toInt()) }) {
            Box(Modifier.size(30.dp, 46.dp).pointerInput(total) {
                detectVerticalDragGestures(onDragStart = { drag = pos }, onDragEnd = { drag = null }, onDragCancel = { drag = null }) { ch, d -> ch.consume(); val v = ((drag ?: pos) + d / (height - knob).coerceAtLeast(1f)).coerceIn(0f, 1f); drag = v; go((v * (total - 1)).toInt()) }
            }, contentAlignment = Alignment.CenterEnd) { Box(Modifier.size(14.dp, 40.dp).clip(RoundedCornerShape(topStart = 7.dp, bottomStart = 7.dp)).background(Accent)) }
        }
    }
    if (drag != null) starts.lastOrNull { it.first <= (p * (total - 1)).toInt() }?.let { (_, d) ->
        Text(Core.month(d), color = MaterialTheme.colorScheme.onPrimary, fontWeight = FontWeight.Bold, modifier = Modifier.align(Alignment.TopEnd).offset { IntOffset((-40 * dens).toInt(), (p * (height - knob) + 12 * dens).toInt()) }.clip(RoundedCornerShape(12.dp)).background(Accent).padding(horizontal = 12.dp, vertical = 6.dp))
    }
}

@Composable
private fun Memories(all: List<Item>) {
    val now = LocalDate.now()
    val today = remember(all) { Gallery.memories(all, now) }
    // a co se dělo kolem tohoto dne, po letech
    val week = remember(all) { all.filter { val d = Core.day(it.taken); d.year < now.year && kotlin.math.abs(java.time.temporal.ChronoUnit.DAYS.between(runCatching { d.withYear(now.year) }.getOrDefault(d.plusYears((now.year - d.year).toLong())), now)) in 1..7 }.groupBy { Core.day(it.taken).year }.toSortedMap(reverseOrder()).toList() }
    LazyColumn(Modifier.fillMaxSize(), contentPadding = PaddingValues(bottom = 24.dp)) {
        item { Head("V tento den", Icons.Default.AutoAwesome, kindBrush(Core.VIDEO)) }
        if (today.isEmpty()) item { Center("Z ${now.dayOfMonth}. ${now.monthValue}. v minulých letech tu žádné fotky nejsou.") }
        items(today, key = { "t${it.first}" }) { (n, x) -> MemoryCard(Core.years(n), Core.date(x[0].taken), x) }
        if (week.isNotEmpty()) item { Head("Kolem tohoto dne", Icons.Default.DateRange, kindBrush(Core.PHOTO)) }
        items(week, key = { "w${it.first}" }) { (y, x) -> MemoryCard("$y", Core.plural(x.size, "fotka", "fotky", "fotek"), x) }
    }
}

@Composable
fun MemoryCard(title: String, sub: String, l: List<Item>) = Box(Modifier.padding(horizontal = 14.dp, vertical = 5.dp).fillMaxWidth().height(230.dp).clip(RoundedCornerShape(18.dp)).clickable { Nav.show = Show(l, 0) }) {
    Thumb(l.firstOrNull { it.kind == Core.PHOTO } ?: l[0], Modifier.fillMaxSize(), 0.dp, 1080, .3f)
    Column(Modifier.fillMaxSize().background(Brush.verticalGradient(0f to Color.Transparent, .45f to Color.Black.copy(.1f), 1f to Color.Black.copy(.85f))).padding(16.dp), verticalArrangement = Arrangement.Bottom) {
        Text(title, color = Color.White, fontWeight = FontWeight.Bold, fontSize = 22.sp)
        Text("$sub  ·  " + Core.items(l.size), color = Color.White.copy(.85f), fontSize = 13.sp)
    }
}

@Composable
private fun AlbumList() {
    val l by produceState<List<Album>?>(null, Albums.rev) { value = withContext(Dispatchers.IO) { try { Cloud.now.albums() } catch (e: Exception) { Msg.error(e); value ?: emptyList() } } }
    val covers = live(l) { l.orEmpty().associate { a -> a.id to Db.get(a.cover) } }.orEmpty()
    if (l == null) Center("Načítám alba…") else if (l!!.isEmpty()) Center("Alba zatím nemáte. Podržte prst na fotce, vyberte další a zvolte Přidat do alba.", Icons.Default.PhotoAlbum)
    else LazyVerticalGrid(GridCells.Adaptive(160.dp), contentPadding = PaddingValues(14.dp), horizontalArrangement = Arrangement.spacedBy(12.dp), verticalArrangement = Arrangement.spacedBy(12.dp)) { items(l!!, { it.id }) { a -> Cover(a.name, a.count, covers[a.id]) { Nav.album = a } } }
}

@Composable
private fun FolderList(all: List<Item>) {
    val l = remember(all) { Gallery.folders(all) }
    val names = live(l) { l.associate { it.first to Db.get(it.first) } }.orEmpty()
    LazyVerticalGrid(GridCells.Adaptive(160.dp), contentPadding = PaddingValues(14.dp), horizontalArrangement = Arrangement.spacedBy(12.dp), verticalArrangement = Arrangement.spacedBy(12.dp)) {
        items(l, { it.first }) { (id, x) -> Cover(names[id]?.name ?: Cloud.now.title, x.size, x[0]) { Nav.album = Album("slozka:$id", names[id]?.name ?: Cloud.now.title, x.size, "") } }
    }
}

@Composable
private fun Cover(name: String, n: Int, i: Item?, open: () -> Unit) = Column(Modifier.clip(RoundedCornerShape(14.dp)).clickable { open() }) {
    if (i != null) Thumb(i, Modifier.fillMaxWidth().aspectRatio(1.15f), 14.dp, 420, .3f) else Box(Modifier.fillMaxWidth().aspectRatio(1.15f).clip(RoundedCornerShape(14.dp)).background(kindBrush(Core.PHOTO)), contentAlignment = Alignment.Center) { Icon(Icons.Default.PhotoAlbum, null, Modifier.size(44.dp), tint = Color.White) }
    Text(name, fontWeight = FontWeight.SemiBold, fontSize = 14.sp, maxLines = 1, overflow = TextOverflow.Ellipsis, modifier = Modifier.padding(start = 4.dp, top = 6.dp))
    Text("$n", color = Dim, fontSize = 12.sp, modifier = Modifier.padding(start = 4.dp, bottom = 6.dp))
}

@Composable
private fun AlbumPage(a: Album) {
    val dir = a.id.startsWith("slozka:")
    val l by produceState<List<Item>?>(null, a.id, Albums.rev, Db.rev) { value = withContext(Dispatchers.IO) { try { if (dir) Gallery.load().filter { it.parent == a.id.drop(7) } else value?.takeIf { Albums.rev == 0 } ?: Cloud.now.album(a.id).map { Db.get(it.id) ?: it }.filter { it.media }.sortedByDescending { it.taken } } catch (e: Exception) { Msg.error(e); value ?: emptyList() } } }
    TopLine(a.name, l?.let { Core.items(it.size) }.orEmpty(), { Nav.album = null }) {
        if (!l.isNullOrEmpty()) IconButton(onClick = { Nav.show = Show(l!!, 0, "prezentace") }) { Icon(Icons.Default.Slideshow, "Prezentace", tint = Accent) }
        if (dir) IconButton(onClick = { App.run { Db.get(a.id.drop(7))?.let { f -> App.ui { Nav.open(f) } } } }) { Icon(Icons.Default.FolderOpen, "Ukázat ve složce", tint = Dim) }
        else IconButton(onClick = { Ui.dialog = { Confirm("Smazat album ${a.name}?", "Smaže se jen album, fotky v cloudu zůstanou.", "Smazat album") { App.run { Cloud.now.deleteAlbum(a.id); App.ui { Nav.album = null; Albums.rev++ } } } } }) { Icon(Icons.Default.Delete, "Smazat album", tint = Dim) }
    }
    if (l == null) Center("Načítám…") else if (l!!.isEmpty()) Center("Album je prázdné.") else DayGrid(l!!)
}

// ============================================================ prohlížeč
@Composable
fun ViewerScreen(s: Show, act: MainActivity) {
    key(s) { ViewerContent(s, act) }
}

@Composable
private fun ViewerContent(s: Show, act: MainActivity) {
    val items = s.items
    val single = items.getOrNull(s.index) ?: run {
        LaunchedEffect(s) { if (Nav.show === s) Nav.show = null }
        return
    }
    if (single.kind == Core.PDF) return PdfScreen(single)
    if (single.kind == Core.TEXT) return TextScreen(single)
    val pager = rememberPagerState(s.index) { items.size }
    var bars by remember { mutableStateOf(true) }
    var play by remember { mutableStateOf(s.album == "prezentace") }
    var zoomed by remember { mutableStateOf(false) }
    SideEffect { s.currentPage = pager.currentPage }
    val i = items[pager.currentPage.coerceIn(0, items.size - 1)]
    LaunchedEffect(play, pager.currentPage) { if (play && i.kind == Core.PHOTO) { bars = false; delay(4000); if (items.size > 1) pager.animateScrollToPage((pager.currentPage + 1) % items.size) else play = false } }
    LaunchedEffect(pager.currentPage) { zoomed = false }
    DisposableEffect(play) { if (play) act.window.addFlags(android.view.WindowManager.LayoutParams.FLAG_KEEP_SCREEN_ON); onDispose { act.window.clearFlags(android.view.WindowManager.LayoutParams.FLAG_KEEP_SCREEN_ON) } }
    DisposableEffect(Unit) { act.bars(true); onDispose { act.bars(Pal0.dark) } }
    Box(Modifier.fillMaxSize().background(Color.Black)) {
        CompositionLocalProvider(LocalContentColor provides Color.White) {
            HorizontalPager(pager, Modifier.fillMaxSize(), key = { items.getOrNull(it)?.id ?: it }, beyondViewportPageCount = 1, pageSpacing = 12.dp, userScrollEnabled = !zoomed) { p ->
                val x = items.getOrNull(p) ?: return@HorizontalPager
                if (x.kind == Core.PHOTO) ZoomPhoto(x, { bars = !bars; play = false }) { zoomed = it } else PlayerPage(x, p == pager.currentPage) { bars = it }
            }
            AnimatedVisibility(bars, enter = fadeIn(), exit = fadeOut()) {
                Box(Modifier.fillMaxSize()) {
                    Row(Modifier.fillMaxWidth().background(Brush.verticalGradient(listOf(Color.Black.copy(.7f), Color.Transparent))).safeDrawingPadding().padding(bottom = 16.dp), verticalAlignment = Alignment.CenterVertically) {
                        IconButton(onClick = { Nav.show = null }) { Icon(Icons.AutoMirrored.Filled.ArrowBack, "Zpět") }
                        Column(Modifier.weight(1f)) { Text(i.name, fontWeight = FontWeight.SemiBold, maxLines = 1, overflow = TextOverflow.Ellipsis); Text(if (i.kind == Core.AUDIO) Core.size(i.size) else Core.time(i.taken), fontSize = 12.sp, color = Color.White.copy(.75f)) }
                        if (items.size > 1 && i.kind == Core.PHOTO) IconButton(onClick = { play = true }) { Icon(Icons.Default.Slideshow, "Prezentace") }
                        IconButton(onClick = { Ui.menu = i }) { Icon(Icons.Default.MoreVert, "Nabídka") }
                    }
                    if (i.kind == Core.PHOTO) Row(Modifier.align(Alignment.BottomCenter).fillMaxWidth().background(Brush.verticalGradient(listOf(Color.Transparent, Color.Black.copy(.75f)))).safeDrawingPadding().padding(top = 18.dp, bottom = 6.dp), horizontalArrangement = Arrangement.SpaceEvenly) {
                        @Composable fun B(ic: androidx.compose.ui.graphics.vector.ImageVector, t: String, f: () -> Unit) = Column(Modifier.clip(RoundedCornerShape(12.dp)).clickable { f() }.padding(horizontal = 10.dp, vertical = 7.dp), horizontalAlignment = Alignment.CenterHorizontally) { Icon(ic, null); Text(t, fontSize = 11.sp) }
                        B(Icons.Default.Share, "Odeslat") { Files.share(act, listOf(i)) }
                        B(Icons.Default.Link, "Odkaz") { Acts.share(i) }
                        B(Icons.Default.Edit, "Upravit") { Files.openWith(act, i, true) }
                        B(Icons.Default.Info, "Info") { Acts.info(i) }
                        B(Icons.Default.Delete, "Smazat") { Acts.delete(listOf(i)) }
                    }
                }
            }
        }
    }
}

@Composable
private fun ZoomPhoto(i: Item, tap: () -> Unit, zoom: (Boolean) -> Unit) {
    var scale by remember { mutableFloatStateOf(1f) }
    var off by remember { mutableStateOf(Offset.Zero) }
    var box by remember { mutableStateOf(IntSize.Zero) }
    var sharp by remember { mutableStateOf(false) }
    fun set(z: Float, o: Offset) { scale = z.coerceIn(1f, 8f); val mx = box.width * (scale - 1) / 2; val my = box.height * (scale - 1) / 2; off = if (scale == 1f) Offset.Zero else Offset(o.x.coerceIn(-mx, mx), o.y.coerceIn(-my, my)); if (scale > 1.4f) sharp = true; zoom(scale > 1f) }
    Box(Modifier.fillMaxSize().onSizeChanged { box = it }.clipToBounds()
        .pointerInput(i.id) { detectTapGestures(onTap = { tap() }, onDoubleTap = { p -> if (scale > 1f) set(1f, Offset.Zero) else { val c = Offset(box.width / 2f, box.height / 2f); set(3f, (c - p) * 2f) } }) }
        .pointerInput(i.id) {
            awaitEachGesture {
                awaitFirstDown(false)
                do {
                    val e = awaitPointerEvent()
                    if (e.changes.count { it.pressed } > 1 || scale > 1f) {
                        val z = e.calculateZoom(); val pan = e.calculatePan()
                        if (z != 1f || pan != Offset.Zero) {
                            val c = e.calculateCentroid(false).let { if (it == Offset.Unspecified) Offset.Zero else it - Offset(box.width / 2f, box.height / 2f) }
                            val new = (scale * z).coerceIn(1f, 8f)
                            set(new, c - (c - off) * (new / scale) + pan)
                            e.changes.forEach { it.consume() }
                        }
                    }
                } while (e.changes.any { it.pressed })
            }
        }, contentAlignment = Alignment.Center) {
        val m = Modifier.fillMaxSize().graphicsLayer { scaleX = scale; scaleY = scale; translationX = off.x; translationY = off.y }
        val c = LocalContext.current
        var state by remember(i.id) { mutableIntStateOf(0) }
        AsyncImage(ImageRequest.Builder(c).data(Files.picture(i, 1600, false)).crossfade(120).build(), i.name, m, contentScale = ContentScale.Fit, onSuccess = { state = 1 }, onError = { state = 2; sharp = true })
        // plné rozlišení až po přiblížení, ať se zbytečně nestahuje
        if (sharp) AsyncImage(ImageRequest.Builder(c).data(Files.local(i) ?: App.thumb(i, 0)).size(4096).build(), null, m, contentScale = ContentScale.Fit, onSuccess = { state = 1 }, onError = { if (state != 1) state = 3 })
        if (state == 0 || state == 2) CircularProgressIndicator(color = Color.White) else if (state == 3) Column(horizontalAlignment = Alignment.CenterHorizontally) { Text("Obrázek nejde zobrazit."); TextButton(onClick = { Files.openWith(c, i) }) { Text("Otevřít v aplikaci") } }
    }
}

@Composable
private fun PlayerPage(i: Item, active: Boolean, bars: (Boolean) -> Unit) {
    val c = LocalContext.current
    var url by remember(i.id) { mutableStateOf<String?>(null) }
    var error by remember(i.id) { mutableStateOf("") }
    LaunchedEffect(i.id, active) { if (active && url == null) url = withContext(Dispatchers.IO) { try { Files.local(i)?.let { android.net.Uri.fromFile(it).toString() } ?: Cloud.now.url(i.id) } catch (e: Exception) { error = if (e is CloudError) e.message.orEmpty() else "Bez připojení nejde přehrát."; null } } }
    Box(Modifier.fillMaxSize(), contentAlignment = Alignment.Center) {
        val u = url
        if (i.kind == Core.AUDIO) Thumb(i, Modifier.size(200.dp), 28.dp, 400)
        if (error.isNotEmpty()) Column(horizontalAlignment = Alignment.CenterHorizontally) { Text(error); TextButton(onClick = { Files.openWith(c, i) }) { Text("Otevřít v aplikaci") } }
        else if (u == null || !active) { if (i.kind == Core.VIDEO) AsyncImage(App.thumb(i, 1000, false), null, Modifier.fillMaxSize(), contentScale = ContentScale.Fit); if (active) CircularProgressIndicator(color = Color.White) }
        else {
            val p = remember(u) { ExoPlayer.Builder(c).apply { if (u.startsWith("https://www.googleapis.com/")) setMediaSourceFactory(androidx.media3.exoplayer.source.DefaultMediaSourceFactory(androidx.media3.datasource.okhttp.OkHttpDataSource.Factory(Net.http))) }.build().apply { setAudioAttributes(androidx.media3.common.AudioAttributes.DEFAULT, true); setHandleAudioBecomingNoisy(true); setMediaItem(MediaItem.fromUri(u)); addListener(object : Player.Listener { override fun onPlayerError(e: PlaybackException) { error = "Tenhle formát telefon nepřehraje." } }); prepare(); playWhenReady = true } }
            DisposableEffect(p) { onDispose { p.release() } }
            androidx.lifecycle.compose.LifecycleEventEffect(androidx.lifecycle.Lifecycle.Event.ON_STOP) { p.pause() }
            AndroidView({ PlayerView(it).apply { player = p; controllerAutoShow = true; if (i.kind == Core.AUDIO) { controllerShowTimeoutMs = 0; controllerHideOnTouch = false; setShutterBackgroundColor(0); showController() }; setShowNextButton(false); setShowPreviousButton(false); keepScreenOn = true; setControllerVisibilityListener(PlayerView.ControllerVisibilityListener { v -> bars(v == android.view.View.VISIBLE) }) } }, Modifier.fillMaxSize().safeDrawingPadding(), onRelease = { it.player = null })
        }
    }
}

/** PDF přímo v aplikaci, stránky se kreslí, až když jsou vidět. */
@Composable
private fun PdfScreen(i: Item) = Surface(Modifier.fillMaxSize(), color = MaterialTheme.colorScheme.background) {
    val c = LocalContext.current
    var pdf by remember { mutableStateOf<Pair<android.graphics.pdf.PdfRenderer, Int>?>(null) }
    var error by remember { mutableStateOf("") }
    val lock = remember { Any() }
    LaunchedEffect(i.id) { withContext(Dispatchers.IO) { try { val r = android.graphics.pdf.PdfRenderer(android.os.ParcelFileDescriptor.open(Files.local(i) ?: Files.prepare(i), android.os.ParcelFileDescriptor.MODE_READ_ONLY)); pdf = r to r.pageCount } catch (_: Cancelled) { App.ui { Nav.show = null } } catch (e: Exception) { error = if (e is SecurityException) "PDF je chráněné heslem." else if (e is CloudError) e.message.orEmpty() else "PDF se nepodařilo otevřít." } } }
    DisposableEffect(Unit) { onDispose { val r = pdf?.first; App.scope.launch { synchronized(lock) { runCatching { r?.close() } } } } }
    Column(Modifier.fillMaxSize().safeDrawingPadding()) {
        TopLine(i.name, pdf?.let { Core.plural(it.second, "strana", "strany", "stran") }.orEmpty()) { IconButton(onClick = { Ui.menu = i }) { Icon(Icons.Default.MoreVert, "Nabídka") } }
        val p = pdf
        if (error.isNotEmpty()) Center(error, Icons.Default.PictureAsPdf, "Otevřít v aplikaci") { Files.openWith(c, i) }
        else if (p != null) {
            var zoom by remember { mutableFloatStateOf(1f) }
            val side = rememberScrollState()
            BoxWithConstraints(Modifier.fillMaxSize()) {
                val w = maxWidth
                LazyColumn(Modifier.fillMaxSize().horizontalScroll(side, zoom > 1f).pointerInput(Unit) { detectTapGestures(onDoubleTap = { zoom = if (zoom > 1f) 1f else 2f }) }, contentPadding = PaddingValues(8.dp), verticalArrangement = Arrangement.spacedBy(8.dp)) {
                    items(p.second) { n ->
                        val b by produceState<android.graphics.Bitmap?>(null, n, zoom) { value = withContext(Dispatchers.IO) { synchronized(lock) { runCatching { p.first.openPage(n).use { pg -> val pw = (1100 * zoom).toInt(); val o = android.graphics.Bitmap.createBitmap(pw, (pw.toLong() * pg.height / pg.width.coerceAtLeast(1)).toInt().coerceIn(1, 6000), android.graphics.Bitmap.Config.ARGB_8888); o.eraseColor(android.graphics.Color.WHITE); pg.render(o, null, null, android.graphics.pdf.PdfRenderer.Page.RENDER_MODE_FOR_DISPLAY); o } }.getOrNull() } } }
                        val x = b
                        if (x == null) Box(Modifier.width((w - 16.dp) * zoom).aspectRatio(.707f).background(Color.White)) else Image(x.asImageBitmap(), "strana ${n + 1}", Modifier.width((w - 16.dp) * zoom).aspectRatio(x.width.toFloat() / x.height), contentScale = ContentScale.FillBounds)
                    }
                }
            }
        }
    }
}

@Composable
private fun TextScreen(i: Item) = Surface(Modifier.fillMaxSize(), color = MaterialTheme.colorScheme.background) {
    var t by remember { mutableStateOf<String?>(null) }
    LaunchedEffect(i.id) { t = withContext(Dispatchers.IO) { try { (Files.local(i) ?: Files.prepare(i)).readText() } catch (_: Cancelled) { App.ui { Nav.show = null }; "" } catch (e: Exception) { Msg.error(e); "" } } }
    Column(Modifier.fillMaxSize().safeDrawingPadding()) {
        TopLine(i.name, Core.size(i.size)) { IconButton(onClick = { Ui.menu = i }) { Icon(Icons.Default.MoreVert, "Nabídka") } }
        val lines = remember(t) { t.orEmpty().lines() }
        androidx.compose.foundation.text.selection.SelectionContainer { LazyColumn(Modifier.fillMaxSize(), contentPadding = PaddingValues(14.dp)) { items(lines.size) { Text(lines[it], fontFamily = FontFamily.Monospace, fontSize = 13.sp, lineHeight = 18.sp) } } }
    }
}
