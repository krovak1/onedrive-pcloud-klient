package cz.marek.klient

import androidx.activity.compose.BackHandler
import androidx.compose.foundation.*
import androidx.compose.foundation.layout.*
import androidx.compose.foundation.lazy.LazyColumn
import androidx.compose.foundation.lazy.items
import androidx.compose.foundation.shape.RoundedCornerShape
import androidx.compose.foundation.text.KeyboardOptions
import androidx.compose.material.icons.Icons
import androidx.compose.material.icons.automirrored.filled.*
import androidx.compose.material.icons.filled.*
import androidx.compose.material3.*
import androidx.compose.runtime.*
import androidx.compose.ui.*
import androidx.compose.ui.draw.clip
import androidx.compose.ui.graphics.Color
import androidx.compose.ui.text.font.FontWeight
import androidx.compose.ui.text.input.KeyboardCapitalization
import androidx.compose.ui.text.style.TextOverflow
import androidx.compose.ui.unit.*
import java.io.File
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.delay
import kotlinx.coroutines.withContext

private val MEDIA_KINDS = listOf(Core.PHOTO to "Fotky", Core.RAW to "RAW fotky", Core.VIDEO to "Videa")
private val FILE_KINDS = MEDIA_KINDS + listOf(Core.PDF to "PDF", Core.DOC to "Dokumenty", Core.SHEET to "Tabulky", Core.SLIDES to "Prezentace", Core.TEXT to "Texty", Core.AUDIO to "Hudba a zvuk", Core.ZIP to "Archivy a instalace", Core.OTHER to "Ostatní")
private fun kindText(r: Rule) = if (r.only.isNotBlank()) Core.exts(r.only).joinToString(", ") { ".$it" } else if (r.kinds.isEmpty()) "všechny typy" else (if (r.media) MEDIA_KINDS else FILE_KINDS).filter { it.first in r.kinds }.joinToString(", ") { it.second.replaceFirstChar { c -> if (it.second.startsWith("PDF") || it.second.startsWith("RAW")) c else c.lowercaseChar() } }

/** Nastavení → Automatické nahrávání: hlavní vypínač a seznam pravidel. */
@Composable
fun BackupSection(act: MainActivity) = Sect("Automatické nahrávání") {
    val on = Backup.on
    val rules = Backup.liveRules()
    Row(verticalAlignment = Alignment.CenterVertically) { Text("Nahrávat z telefonu do cloudu", Modifier.weight(1f), fontSize = 14.sp); Switch(on, { v -> if (v) backupOn(act) else { App.prefs.put("zaloha", false); App.run { Backup.stop() } } }) }
    Note("Každé pravidlo říká, které složky a typy souborů se nahrávají a kam. Co už v cloudu máte, se pozná a nenahraje znovu.")
    if (on && Backup.partial()) Text("Android aplikaci povolil jen vybrané fotky, záloha by nebyla úplná. Povolte přístup ke všem.", color = Bad, fontSize = 13.sp)
    rules.forEach { r ->
        val shape = RoundedCornerShape(12.dp)
        Row(Modifier.fillMaxWidth().clip(shape).border(1.dp, Border, shape).clickable { open(r.id) }.padding(10.dp), verticalAlignment = Alignment.CenterVertically) {
            Box(Modifier.size(38.dp).clip(RoundedCornerShape(9.dp)).background(kindBrush(if (r.media) Core.PHOTO else Core.DOC)), contentAlignment = Alignment.Center) { Icon(if (r.media) Icons.Default.PhotoCamera else Icons.Default.Folder, null, tint = Color.White) }
            Column(Modifier.weight(1f).padding(horizontal = 12.dp)) { Text(r.name, fontWeight = FontWeight.SemiBold, fontSize = 14.sp); Text(kindText(r), fontSize = 12.sp, color = Dim, maxLines = 1, overflow = TextOverflow.Ellipsis); Text((if (r.wifi) "Jen Wi-Fi" else "Wi-Fi i mobilní data") + " → " + r.target, fontSize = 12.sp, color = Dim, maxLines = 1, overflow = TextOverflow.Ellipsis) }
            Switch(r.on, { Backup.save(r.copy(on = it)) }, enabled = on)
        }
    }
    FlowRow(horizontalArrangement = Arrangement.spacedBy(8.dp)) {
        OutlinedButton(onClick = { add(true, act) }) { Icon(Icons.Default.Add, null, Modifier.size(18.dp)); Text("Fotky a videa", Modifier.padding(start = 6.dp)) }
        OutlinedButton(onClick = { add(false, act) }) { Icon(Icons.Default.Add, null, Modifier.size(18.dp)); Text("Soubory", Modifier.padding(start = 6.dp)) }
    }
    if (on) {
        Toggle("Na pozadí jen při nabíjení", "zaloha_nabijeni", false) { App.run { Backup.reschedule() } }
        val n = live { Db.backupCount() }
        Note("Nahráno a ověřeno: " + Core.items(n ?: 0) + ".")
        FlowRow(horizontalArrangement = Arrangement.spacedBy(8.dp)) { Button(onClick = { App.run { Backup.now(); Msg.show("Nahrávání začne, jakmile bude připojení.") } }) { Text("Nahrát teď") }; OutlinedButton(onClick = { Nav.settings = false; Nav.page = "misto" }) { Text("Uvolnit místo") } }
    }
}
private fun open(id: String) { Nav.settings = false; Nav.page = "pravidlo:$id" }
private fun add(media: Boolean, act: MainActivity) {
    val id = "p" + System.currentTimeMillis()
    // nové pravidlo je vypnuté, dokud si uživatel nevybere složky
    Backup.save(if (media) Rule(id, "Další fotky", false, true, emptySet(), target = Backup.home, by = "ym") else Rule(id, "Soubory z telefonu", false, false, emptySet(), kinds = emptySet(), target = (if (Cloud.now.id == "od") "" else "Data/") + "Dokumenty/Z telefonu", by = "strom"))
    open(id)
}

@Composable
fun RulePage(id: String, act: MainActivity) {
    val r = Backup.liveRules().firstOrNull { it.id == id } ?: return
    val put = { x: Rule -> Backup.save(x) }
    var pickPhone by remember { mutableStateOf(false) }
    val reload = Free.reload
    val filesOk = remember(reload) { Backup.filesAllowed() }
    val mediaOk = remember(reload) { Backup.allowed() }
    if (pickPhone) { PhoneFolders(r.from, { pickPhone = false }) { put(r.copy(from = it, on = r.on || r.from.isEmpty() && it.isNotEmpty())); pickPhone = false }; return }
    val found = live(r, reload) { val g = if (r.media) Backup.phone() else emptyList(); val m = Backup.matches(r, g); val have = Db.backedUp(); Triple(m.size, m.sumOf { it.size }, m.count { it.key !in have }) }
    TopLine(r.name, if (r.on) "" else "Vypnuté", { Nav.page = ""; Nav.settings = true }) {
        Switch(r.on, { v -> if (v && !r.media && r.from.isEmpty()) Msg.show("Nejdřív vyberte složky v telefonu.") else put(r.copy(on = v)) })
        if (Backup.rules().size > 1) IconButton(onClick = { Ui.dialog = { Confirm("Smazat pravidlo ${r.name}?", "Přestane se podle něj nahrávat. Soubory v telefonu i v cloudu zůstanou.", "Smazat") { Nav.page = ""; Nav.settings = true; Backup.remove(r.id) } } }) { Icon(Icons.Default.Delete, "Smazat pravidlo", tint = Dim) }
    }
    Column(Modifier.fillMaxSize().verticalScroll(rememberScrollState()).padding(14.dp), verticalArrangement = Arrangement.spacedBy(12.dp)) {
        Card {
            val f = found
            Text(if (f == null) "Počítám…" else Core.plural(f.first, "soubor", "soubory", "souborů") + ", " + Core.size(f.second), fontWeight = FontWeight.Bold, fontSize = 20.sp)
            Text(if (f == null) "" else if (f.first == 0) "Tomuhle výběru teď v telefonu nic neodpovídá." else if (f.third == 0) "Všechno už je nahrané." else "Na nahrání čeká ${f.third}.", color = Dim, fontSize = 13.sp)
        }
        Sect("Odkud") {
            if (r.media) {
                if (!mediaOk) { Text("Aplikace zatím nesmí číst fotky v telefonu.", fontSize = 14.sp); Button(onClick = { act.withMedia { Free.reload++ } }) { Text("Povolit") } }
                val folders = live(r.from, reload) { val p = Backup.phone(); Backup.folders(p) to Backup.chosen(r, p) }
                folders?.first?.forEach { (b, name, n) ->
                    val sel = folders.second
                    val flip = { val x = if (b in sel) sel - b else sel + b; if (x.isEmpty()) Msg.show("Aspoň jedna složka musí zůstat.") else put(r.copy(from = x)) }
                    Row(Modifier.fillMaxWidth().clip(RoundedCornerShape(8.dp)).clickable { flip() }, verticalAlignment = Alignment.CenterVertically) { Checkbox(b in sel, { flip() }); Text(if (name == "Camera") "Fotoaparát" else name, Modifier.weight(1f), fontSize = 14.sp); Text("$n", color = Dim, fontSize = 13.sp) }
                }
            } else if (!filesOk) {
                Text("Android k tomu potřebuje povolení přístupu ke všem souborům.", fontSize = 14.sp)
                Note("Aplikace čte jen složky, které tu vyberete, a posílá je jen do vašeho cloudu.")
                Button(onClick = { act.askFiles() }) { Text("Povolit v nastavení telefonu") }
            } else {
                r.from.forEach { p -> Row(verticalAlignment = Alignment.CenterVertically) { Icon(Icons.Default.Folder, null, tint = Accent); Text(shortPath(p), Modifier.weight(1f).padding(horizontal = 12.dp), fontSize = 14.sp); IconButton(onClick = { val x = r.from - p; put(r.copy(from = x, on = r.on && x.isNotEmpty())) }) { Icon(Icons.Default.Close, "Odebrat složku", tint = Dim) } } }
                if (r.from.isEmpty()) Note("Zatím žádná složka.")
                OutlinedButton(onClick = { pickPhone = true }) { Text("Vybrat složky v telefonu") }
                Line("Včetně podsložek", r.deep) { put(r.copy(deep = it)) }
            }
        }
        Sect("Jaké soubory") {
            val kinds = if (r.media) MEDIA_KINDS else FILE_KINDS
            val all = kinds.map { it.first }.toSet()
            val sel = r.kinds.ifEmpty { all }
            FlowRow(horizontalArrangement = Arrangement.spacedBy(7.dp)) {
                kinds.forEach { (k, n) -> FilterChip(k in sel, { val x = if (k in sel) sel - k else sel + k; if (x.isEmpty()) Msg.show("Aspoň jeden typ musí zůstat.") else put(r.copy(kinds = if (x == all) emptySet() else x)) }, { Text(n) }, enabled = r.only.isBlank(), leadingIcon = if (k in sel && r.only.isBlank()) { { Icon(Icons.Default.Check, null, Modifier.size(16.dp)) } } else null) }
            }
            Field("Jen tyto přípony", r.only, "třeba jpg, pdf", r.id) { put(r.copy(only = it)) }
            if (r.only.isNotBlank()) Note("Vyplněné přípony mají přednost před výběrem typů.")
            Field("Tyto přípony vynechat", r.skip, "třeba apk, tmp", r.id) { put(r.copy(skip = it)) }
            Text("Největší velikost souboru", fontSize = 13.sp, color = Dim)
            Chips(listOf(0 to "Bez omezení", 25 to "25 MB", 100 to "100 MB", 500 to "500 MB", 2048 to "2 GB").map { "${it.first}" to it.second }, "${r.maxMb}") { put(r.copy(maxMb = it.toInt())) }
            Text(if (r.media) "Které fotky" else "Které soubory", fontSize = 13.sp, color = Dim)
            Chips(listOf("vse" to "Všechny", "nove" to if (r.since > 0) "Od " + Core.date(r.since) else "Jen nové od teď"), if (r.since > 0) "nove" else "vse") { put(r.copy(since = if (it == "vse") 0 else if (r.since > 0) r.since else System.currentTimeMillis())) }
        }
        Sect("Kam v cloudu") {
            Row(verticalAlignment = Alignment.CenterVertically) { Text("/" + r.target, Modifier.weight(1f), fontSize = 14.sp); OutlinedButton(onClick = { Ui.dialog = { FolderPicker("Kam nahrávat", "Nahrávat sem", { Ui.dialog = null }) { to -> Ui.dialog = null; App.run { val p = Db.path(to).joinToString("/") { it.name }; if (p.isEmpty()) Msg.show("Vyberte nebo vytvořte složku.") else App.ui { put(r.copy(target = p)) } } } } }) { Text("Změnit") } }
            if (r.media && r.target != Backup.home) TextButton(onClick = { put(r.copy(target = Backup.home)) }) { Text("Vrátit výchozí /" + Backup.home) }
            Text("Dělit do podsložek", fontSize = 13.sp, color = Dim)
            Chips(listOf("" to "Nedělit", "y" to "Rok", "ym" to "Rok a měsíc") + if (r.media) emptyList() else listOf("strom" to "Jako v telefonu"), r.by) { put(r.copy(by = it)) }
        }
        Sect("Kdy") { Line("Jen přes Wi-Fi", r.wifi) { put(r.copy(wifi = it)) } }
        Field("Název pravidla", r.name, "", r.id) { if (it.isNotBlank()) put(r.copy(name = it)) }
        if (!Backup.on) Button(onClick = { backupOn(act) }) { Text("Zapnout automatické nahrávání") }
    }
}

@Composable
private fun Line(t: String, on: Boolean, set: (Boolean) -> Unit) = Row(Modifier.fillMaxWidth().clip(RoundedCornerShape(8.dp)).clickable { set(!on) }, verticalAlignment = Alignment.CenterVertically) { Text(t, Modifier.weight(1f), fontSize = 14.sp); Switch(on, { set(it) }) }

/** Textové pole, které se uloží chvíli po dopsání. */
@Composable
private fun Field(label: String, value: String, hint: String, key: String, save: (String) -> Unit) {
    var v by remember(key) { mutableStateOf(value) }
    val now by rememberUpdatedState(save)
    LaunchedEffect(v) { if (v != value) { delay(700); now(v.trim()) } }
    OutlinedTextField(v, { v = it }, Modifier.fillMaxWidth(), singleLine = true, label = { Text(label) }, placeholder = { Text(hint, color = Dim) }, keyboardOptions = KeyboardOptions(capitalization = KeyboardCapitalization.None, autoCorrectEnabled = false))
}

private fun shortPath(p: String) = p.removePrefix(Backup.storage.path).trim('/').ifEmpty { "Celé úložiště telefonu" }

/** Výběr složek v telefonu, i několika najednou. */
@Composable
private fun PhoneFolders(start: Set<String>, close: () -> Unit, done: (Set<String>) -> Unit) {
    var sel by remember { mutableStateOf(start) }
    var dir by remember { mutableStateOf(Backup.storage) }
    val top = Backup.storage
    val up = { if (dir == top) close() else dir = dir.parentFile ?: top }
    BackHandler { up() }
    val l by produceState<List<Triple<File, Int, Int>>?>(null, dir) { value = withContext(Dispatchers.IO) { dir.listFiles().orEmpty().filter { it.isDirectory && !it.name.startsWith(".") }.map { d -> d.listFiles().orEmpty().let { x -> Triple(d, x.count { it.isDirectory }, x.count { it.isFile }) } }.sortedWith { a, b -> Core.byName.compare(a.first.name, b.first.name) } } }
    // složka uvnitř už vybrané složky se bere s ní
    fun under(f: File) = generateSequence(f.parentFile) { it.parentFile }.any { it.path in sel }
    TopLine(if (dir == top) "Složky v telefonu" else dir.name, if (sel.isEmpty()) "Zaškrtněte složky, které se mají nahrávat" else "Vybráno: " + sel.joinToString(", ") { shortPath(it) }, up)
    Column(Modifier.fillMaxSize()) {
        LazyColumn(Modifier.weight(1f), contentPadding = PaddingValues(14.dp), verticalArrangement = Arrangement.spacedBy(6.dp)) {
            items(l.orEmpty(), { it.first.path }) { (d, dirs, files) ->
                val inside = under(d); val on = inside || d.path in sel
                Row(Modifier.fillMaxWidth().clip(RoundedCornerShape(12.dp)).background(MaterialTheme.colorScheme.surface).clickable { dir = d }.padding(start = 12.dp, top = 4.dp, bottom = 4.dp), verticalAlignment = Alignment.CenterVertically) {
                    Icon(Icons.Default.Folder, null, tint = Accent)
                    Column(Modifier.weight(1f).padding(start = 12.dp)) { Text(d.name, fontSize = 14.sp, fontWeight = FontWeight.SemiBold); Text(Core.plural(files, "soubor", "soubory", "souborů") + if (dirs > 0) ", " + Core.plural(dirs, "složka", "složky", "složek") else "", fontSize = 12.sp, color = Dim) }
                    Checkbox(on, { c -> sel = if (c) sel.filterNot { it.startsWith(d.path + "/") }.toSet() + d.path else sel - d.path }, enabled = !inside)
                }
            }
            if (l != null && l!!.isEmpty()) item { Center("Žádné další složky.") }
        }
        Button(onClick = { done(sel) }, Modifier.fillMaxWidth().padding(14.dp).height(48.dp)) { Text("Použít výběr") }
    }
}
