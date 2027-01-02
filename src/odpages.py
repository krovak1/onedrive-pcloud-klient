"""odpages – stránky, dialogy a hlavní okno GUI (Přehled, Průběh, Historie, Logy, Nastavení)."""
import csv
import html
import logging
import re
import shutil
import sqlite3
import subprocess
import threading
import time
from collections import deque
from datetime import datetime, timedelta
from pathlib import Path

from PyQt6.QtCore import QAbstractTableModel, QModelIndex, QProcess, QSize, Qt, QThread, QTimer, QUrl, pyqtSignal
from PyQt6.QtGui import QColor, QDesktopServices, QGuiApplication, QKeySequence, QShortcut, QTextFormat
from PyQt6.QtWidgets import (QAbstractItemView, QButtonGroup, QComboBox, QDialog, QFileDialog, QFrame,
                             QHBoxLayout, QHeaderView, QLabel, QLineEdit, QListWidget, QListWidgetItem, QMainWindow, QMenu,
                             QMessageBox, QPlainTextEdit, QProgressBar, QPushButton, QRadioButton, QScrollArea, QSizePolicy,
                             QSpinBox, QStackedWidget, QTableView, QTextEdit, QTreeWidget, QTreeWidgetItem, QVBoxLayout, QWidget)

try:    # musí se importovat dřív než vznikne QApplication
    from PyQt6.QtWebEngineCore import QWebEnginePage, QWebEngineProfile
    from PyQt6.QtWebEngineWidgets import QWebEngineView
    HAVE_WEB = True
except ImportError:
    HAVE_WEB = False

import odwidgets as W
from odbrand import BRAND  # noqa: E402
from odcore import CONF_DIR, SCHEMA, build_merged, diff_segments, make_backend, read_text
from odwidgets import (BarChart, C, Card, Donut, Dot, IconLabel, RoundIcon, StatusRing, Toggle, hline, icon,
                       kind_style, label)

APP = BRAND["app"]                      # OneDrive Klient | pCloud Klient
PNAME = BRAND["service"]                # OneDrive | pCloud


def _p(text):
    return text.replace("OneDrive", PNAME)
VERSION = "5.0.0"
PG_HOME, PG_ACT, PG_CONF, PG_HIST, PG_LOGS, PG_SET = range(6)     # pořadí stránek v postranním panelu
WEEKDAYS = ["Po", "Út", "St", "Čt", "Pá", "So", "Ne"]
TEXTS = {"idle": "Vše je aktuální", "syncing": "Synchronizuji…", "paused": "Synchronizace pozastavena",
         "offline": "Žádné připojení", "error": "Vyžaduje pozornost", "noauth": "Nepřihlášeno"}


# ---------------------------------------------------------------- formátování
def fmt_size(n):
    n = float(n or 0)
    for u in ("B", "kB", "MB", "GB", "TB"):
        if n < 1024 or u == "TB":
            return f"{n:.0f} {u}" if u == "B" else f"{n:.1f} {u}".replace(".", ",")
        n /= 1024


def fmt_speed(bps):
    return fmt_size(bps) + "/s"


def fmt_eta(sec):
    if sec < 60:
        return "méně než minuta"
    if sec < 3600:
        return f"{int(sec // 60)} min"
    return f"{int(sec // 3600)} h {int(sec % 3600 // 60)} min"


def plural(n, one, few, many):
    return one if n == 1 else few if 2 <= n <= 4 else many


def stamp(ts):
    d = datetime.fromtimestamp(ts)
    today = datetime.now().date()
    if d.date() == today:
        return d.strftime("dnes %H:%M")
    if d.date() == today - timedelta(days=1):
        return d.strftime("včera %H:%M")
    return f"{d.day}. {d.month}. {d:%H:%M}"


def rel_time(ts):
    if not ts:
        return "zatím nikdy"
    diff = time.time() - ts
    if diff < 45:
        return "právě teď"
    if diff < 3600:
        return f"před {int(diff // 60) or 1} min"
    return stamp(ts)


class ElideLabel(QLabel):
    def __init__(self, text="", name=None, mode=Qt.TextElideMode.ElideMiddle):
        super().__init__()
        if name:
            self.setObjectName(name)
        self._full, self._mode = text, mode
        self.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Preferred)
        self.setMinimumWidth(30)
        self._elide()

    def setText(self, t):
        self._full = t
        self._elide()

    def resizeEvent(self, e):
        self._elide()
        super().resizeEvent(e)

    def _elide(self):
        super().setText(self.fontMetrics().elidedText(self._full, self._mode, max(10, self.width() - 2)))
        self.setToolTip(self._full if len(self._full) > 20 else "")


def scroll_wrap(widget):
    sa = QScrollArea()
    sa.setWidgetResizable(True)
    sa.setFrameShape(QFrame.Shape.NoFrame)
    sa.setWidget(widget)
    return sa


def fit_scroll(inner):
    """Po dynamické změně obsahu přepočítá minimální výšku, aby se stránka posouvala místo stlačení karet."""
    lay = inner.layout()
    lay.invalidate()
    inner.setMinimumHeight(lay.minimumSize().height())
    inner.updateGeometry()


def open_in_folder(root, rel):
    p = Path(root) / rel
    QDesktopServices.openUrl(QUrl.fromLocalFile(str(p.parent if p.exists() or rel else p)))


# ---------------------------------------------------------------- vlákna
_TASKS = set()


class Task(QThread):
    result = pyqtSignal(object, str)

    def __init__(self, fn, parent=None):
        super().__init__()                     # bez rodiče: zavření dialogu nesmí zničit běžící vlákno
        self.fn = fn
        _TASKS.add(self)
        self.finished.connect(lambda: _TASKS.discard(self))

    def run(self):
        try:
            self.result.emit(self.fn(), "")
        except Exception as e:  # noqa: BLE001
            self.result.emit(None, str(e) or type(e).__name__)


class LoginThread(QThread):
    url = pyqtSignal(str)
    result = pyqtSignal(bool, str)

    def __init__(self, auth):
        super().__init__()
        self.auth, self.cancel = auth, threading.Event()

    def run(self):
        try:
            if hasattr(self.auth, "login_browser"):      # pCloud (OAuth v prohlížeči)
                self.auth.login_browser(lambda u: self.url.emit(u), cancel=self.cancel)
            else:
                self.auth.login(lambda u: self.url.emit(u), cancel=self.cancel)
            self.result.emit(True, "")
        except Exception as e:  # noqa: BLE001
            self.result.emit(False, str(e) or type(e).__name__)


# ---------------------------------------------------------------- historie (čtení z databáze)
class HistoryDB:
    def __init__(self, path):
        self.path, self._con = path, None

    @property
    def con(self):
        if self._con is None:
            self._con = sqlite3.connect(self.path, timeout=8, check_same_thread=False)
            self._con.executescript(SCHEMA)
        return self._con

    def today(self):
        t0 = datetime.now().replace(hour=0, minute=0, second=0, microsecond=0).timestamp()
        return {k: (n, s) for k, n, s in self.con.execute(
            "SELECT kind, COUNT(*), COALESCE(SUM(size),0) FROM history WHERE ts>=? GROUP BY kind", (t0,))}

    def week(self):
        out, today = [], datetime.now().date()
        for d in range(6, -1, -1):
            day = today - timedelta(days=d)
            t0 = datetime.combine(day, datetime.min.time()).timestamp()
            r = self.con.execute("SELECT COALESCE(SUM(kind='down'),0), COALESCE(SUM(kind='up'),0) FROM history "
                                 "WHERE ts>=? AND ts<?", (t0, t0 + 86400)).fetchone()
            out.append((WEEKDAYS[day.weekday()], r[0], r[1]))
        return out

    def recent(self, n=6):
        return self.con.execute("SELECT ts,kind,path,size,note FROM history ORDER BY id DESC LIMIT ?", (n,)).fetchall()

    def query(self, kinds=None, text="", limit=3000):
        sql, args = "SELECT ts,kind,path,size,note FROM history WHERE 1=1", []
        if kinds:
            sql += f" AND kind IN ({','.join('?' * len(kinds))})"
            args += list(kinds)
        if text:
            sql += " AND (path LIKE ? OR note LIKE ?)"
            args += [f"%{text}%", f"%{text}%"]
        return self.con.execute(sql + " ORDER BY id DESC LIMIT ?", args + [limit]).fetchall()

    def last_ts(self):
        r = self.con.execute("SELECT MAX(ts) FROM history").fetchone()
        return r[0] or 0

    def clear(self):
        self.con.execute("DELETE FROM history")
        self.con.commit()


class HistoryModel(QAbstractTableModel):
    HEAD = ["Akce", "Soubor", "Velikost", "Čas", "Poznámka"]

    def __init__(self, db):
        super().__init__()
        self.db, self.rows = db, []

    def reload(self, kinds, text):
        self.beginResetModel()
        self.rows = self.db.query(kinds, text)
        self.endResetModel()

    def rowCount(self, parent=QModelIndex()):
        return 0 if parent.isValid() else len(self.rows)

    def columnCount(self, parent=QModelIndex()):
        return 5

    def headerData(self, s, orient, role=Qt.ItemDataRole.DisplayRole):
        if orient == Qt.Orientation.Horizontal and role == Qt.ItemDataRole.DisplayRole:
            return self.HEAD[s]

    def data(self, idx, role=Qt.ItemDataRole.DisplayRole):
        ts, kind, path, size, note = self.rows[idx.row()]
        c = idx.column()
        ic, col, name = kind_style(kind)
        if role == Qt.ItemDataRole.DisplayRole:
            return [name, path or "—", fmt_size(size) if size else "", stamp(ts), note or ""][c]
        if role == Qt.ItemDataRole.DecorationRole and c == 0:
            return icon(ic, col, 18)
        if role == Qt.ItemDataRole.ForegroundRole:
            if c == 0:
                return QColor(col)
            if c in (2, 3, 4):
                return QColor(C["muted"])
        if role == Qt.ItemDataRole.TextAlignmentRole and c == 2:
            return int(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
        if role == Qt.ItemDataRole.ToolTipRole:
            return f"{path}\n{note}".strip()
        return None


# ---------------------------------------------------------------- přihlášení ve vestavěném okně
if HAVE_WEB:

    def web_diagnostics(view, page, info, log=logging.getLogger("odnative")):
        """Při bílé stránce aspoň zjistit proč: chyba načtení / pád procesu WebEngine se zapíše do logu a ukáže v okně."""
        def loaded(ok):
            if not ok:
                log.warning("WebEngine: stránku se nepodařilo načíst: %s", view.url().toString())
                info.setText("Stránku se nepodařilo načíst (zkontroluj připojení k internetu). Zkus to znovu nebo se přihlas e-mailem a heslem.")
        def crashed(status, code):
            log.error("WebEngine: vykreslovací proces skončil (%s, kód %s)", status, code)
            info.setText("Webové okno selhalo. Zavři ho a přihlas se e-mailem a heslem, případně přes vlastní client ID.")
        page.loadFinished.connect(loaded)
        page.renderProcessTerminated.connect(crashed)
        page.javaScriptConsoleMessage = lambda lvl, msg, line, src: log.debug("web: %s (%s:%s)", msg, src, line)
    

    class LoginPageWeb(QWebEnginePage):
        captured = pyqtSignal(str)
        marker = "/oauth2/nativeclient"

        def acceptNavigationRequest(self, url, nav_type, is_main_frame):
            s = url.toString()
            if self.marker in s:      # zachytit kód dřív, než Microsoft přesměruje na /wrongplace
                self.captured.emit(s)
                return False
            return super().acceptNavigationRequest(url, nav_type, is_main_frame)

    class LoginDialog(QDialog):
        def __init__(self, auth, parent=None, pcloud=False):
            super().__init__(parent)
            self.auth, self.busy, self.task, self.pcloud = auth, False, None, pcloud
            self.setWindowTitle("Přihlášení k pCloudu" if pcloud else "Přihlášení k Microsoft účtu")
            self.resize(520, 720)
            lay = QVBoxLayout(self)
            lay.setContentsMargins(0, 0, 0, 0)
            self.info = label("Přihlas se ke svému pCloudu." if pcloud else "Přihlas se svým Microsoft účtem.", "muted", True)
            self.info.setContentsMargins(16, 12, 16, 8)
            lay.addWidget(self.info)
            self.profile = QWebEngineProfile(self)      # soukromý profil, nic se neukládá
            self.page = LoginPageWeb(self.profile, self)
            if pcloud:
                self.page.marker = "localhost:53682"
            self.page.captured.connect(self.on_captured)
            self.view = QWebEngineView(self)
            self.view.setPage(self.page)
            lay.addWidget(self.view, 1)
            web_diagnostics(self.view, self.page, self.info)
            self.restart()

        def restart(self):
            self.flow = self.auth.begin_web() if self.pcloud else self.auth.begin_native()
            self.view.setVisible(True)
            self.view.load(QUrl(self.flow["url"]))

        def on_captured(self, url):
            if self.busy:
                return
            self.busy = True
            self.view.setVisible(False)
            self.info.setText("Dokončuji přihlášení…")
            fin = self.auth.finish_web if self.pcloud else self.auth.finish_native
            self.task = Task(lambda: fin(self.flow, url), self)
            self.task.result.connect(self.on_finished)
            self.task.start()

        def on_finished(self, _res, err):
            self.busy = False
            if err:
                self.info.setText("Přihlášení se nezdařilo: " + err + " – zkus to prosím znovu.")
                self.restart()
            else:
                self.accept()

        def done(self, r):
            self.view.deleteLater()
            self.page.destroyed.connect(self.profile.deleteLater)
            self.page.deleteLater()
            super().done(r)


    class PCloudWebDialog(QDialog):
        """Přihlášení na webu my.pcloud.com (funguje i s ověřovacím kódem); přístupový token se vezme z cookies přihlášené relace."""

        def __init__(self, auth, parent=None):
            super().__init__(parent)
            self.auth, self.tried, self.task, self.queue = auth, set(), None, []
            self.setWindowTitle("Přihlášení k pCloudu")
            self.resize(560, 740)
            lay = QVBoxLayout(self)
            lay.setContentsMargins(0, 0, 0, 0)
            self.info = label("Přihlas se na stránce pCloudu. Okno se zavře samo (příště už přihlášení pamatuje).", "muted", True)
            self.info.setContentsMargins(16, 12, 16, 8)
            lay.addWidget(self.info)
            # trvalý profil: web pCloudu zůstane přihlášený, takže po vypršení tokenu stačí okno otevřít a samo se zavře
            self.profile = QWebEngineProfile("pcloud-web", self)
            try:
                store = CONF_DIR / "webprofile"
                store.mkdir(parents=True, exist_ok=True)
                self.profile.setPersistentStoragePath(str(store))
                self.profile.setCachePath(str(store / "cache"))
                self.profile.setPersistentCookiesPolicy(QWebEngineProfile.PersistentCookiesPolicy.AllowPersistentCookies)
            except OSError:
                pass
            self.profile.cookieStore().cookieAdded.connect(self.on_cookie)
            self.profile.cookieStore().loadAllCookies()
            self.page = QWebEnginePage(self.profile, self)
            self.view = QWebEngineView(self)
            self.view.setPage(self.page)
            lay.addWidget(self.view, 1)
            web_diagnostics(self.view, self.page, self.info)
            self.view.load(QUrl("https://my.pcloud.com/"))

        def on_cookie(self, c):
            name = bytes(c.name()).decode(errors="ignore")
            val = bytes(c.value()).decode(errors="ignore")
            if "pcloud" not in c.domain() or len(val) < 20 or "auth" not in name.lower() or val in self.tried:
                return
            self.tried.add(val)
            self.queue.append(val)
            self.next_token()

        def next_token(self):
            if self.task is not None or not self.queue:
                return
            val = self.queue.pop(0)
            self.task = Task(lambda: self.auth.finish_token(val), self)
            self.task.result.connect(self.on_done)
            self.task.start()

        def on_done(self, _res, err):
            self.task = None
            if not err:
                self.accept()
            else:
                self.next_token()

        def done(self, r):
            self.view.deleteLater()
            self.page.destroyed.connect(self.profile.deleteLater)
            self.page.deleteLater()
            super().done(r)


# ---------------------------------------------------------------- společné prvky
class Page(QWidget):
    title = ""

    def __init__(self):
        super().__init__()
        self.setObjectName("page")
        self.setAttribute(Qt.WidgetAttribute.WA_StyledBackground, True)

    def on_show(self):
        pass


def page_header(title, subtitle=""):
    box = QVBoxLayout()
    box.setSpacing(2)
    box.addWidget(label(title, "h1"))
    if subtitle:
        box.addWidget(label(subtitle, "muted"))
    return box


ROW_H = 52


def event_row(kind, path, size, note, ts):
    w = QWidget()
    w.setFixedHeight(ROW_H)
    lay = QHBoxLayout(w)
    lay.setContentsMargins(0, 8, 0, 8)
    lay.setSpacing(12)
    ic, _col, name = kind_style(kind)
    lay.addWidget(RoundIcon(ic, W.KIND_TILE.get(kind, "muted"), 32))
    box = QVBoxLayout()
    box.setSpacing(1)
    p = Path(path) if path else None
    title = p.name if p else (note or name)
    folder = str(p.parent) if p and str(p.parent) != "." else _p("OneDrive")
    sub = f"{name} · {folder}" + (f" · {fmt_size(size)}" if size else "") + (f" · {note}" if note and p else "")
    box.addWidget(ElideLabel(title))
    box.addWidget(ElideLabel(sub, "small", Qt.TextElideMode.ElideRight))
    lay.addLayout(box, 1)
    lay.addWidget(label(stamp(ts), "small"))
    return w


def clear_layout(lay):
    while lay.count():
        it = lay.takeAt(0)
        w = it.widget()
        if w:
            w.hide()
            w.setParent(None)
            w.deleteLater()


class StatTile(QFrame):
    def __init__(self, icon_name, color, caption):
        super().__init__()
        self.setObjectName("tile")
        lay = QHBoxLayout(self)
        lay.setContentsMargins(16, 14, 16, 14)
        lay.setSpacing(14)
        lay.addWidget(RoundIcon(icon_name, color, 42))
        box = QVBoxLayout()
        box.setSpacing(0)
        self.value = label("0", "big")
        self.cap = ElideLabel(caption, "small", Qt.TextElideMode.ElideRight)
        self.sub = ElideLabel("", "small", Qt.TextElideMode.ElideRight)
        for w in (self.value, self.cap, self.sub):
            box.addWidget(w)
        lay.addLayout(box, 1)

    def set(self, value, sub=""):
        self.value.setText(str(value))
        self.sub.setText(sub)


# ---------------------------------------------------------------- Přehled
class DashboardPage(Page):
    title = "Přehled"

    def __init__(self, ctl, go):
        super().__init__()
        self.ctl, self.go = ctl, go
        outer = QVBoxLayout(self)
        outer.setContentsMargins(0, 0, 0, 0)
        inner = QWidget()
        inner.setObjectName("page")
        lay = QVBoxLayout(inner)
        lay.setContentsMargins(30, 26, 30, 26)
        lay.setSpacing(16)
        outer.addWidget(scroll_wrap(inner))
        self.inner = inner

        head = QHBoxLayout()
        head.addLayout(page_header("Přehled", "Stav synchronizace a poslední aktivita"), 1)
        self.account = label("", "muted")
        head.addWidget(self.account)
        lay.addLayout(head)

        # upozornění
        self.banner = QFrame()
        self.banner.setObjectName("banner")
        bl = QHBoxLayout(self.banner)
        bl.setContentsMargins(14, 10, 14, 10)
        bl.addWidget(IconLabel("warn", "err", 20))
        self.banner_text = ElideLabel("", None, Qt.TextElideMode.ElideRight)
        bl.addWidget(self.banner_text, 1)
        self.allow_btn = QPushButton("Povolit mazání")
        self.allow_btn.clicked.connect(ctl.allow_mass)
        logs = QPushButton("Zobrazit logy")
        logs.clicked.connect(lambda: go(PG_LOGS))
        bl.addWidget(self.allow_btn)
        bl.addWidget(logs)
        self.banner.setVisible(False)
        lay.addWidget(self.banner)

        self.cbanner = QFrame()                                   # čekající konflikty
        self.cbanner.setObjectName("bannerw")
        cl = QHBoxLayout(self.cbanner)
        cl.setContentsMargins(14, 10, 14, 10)
        cl.addWidget(IconLabel("warn", "warn", 20))
        self.cbanner_text = ElideLabel("", None, Qt.TextElideMode.ElideRight)
        cl.addWidget(self.cbanner_text, 1)
        cb = QPushButton("Vyřešit konflikty")
        cb.setObjectName("primary")
        cb.clicked.connect(lambda: go(PG_CONF))
        cl.addWidget(cb)
        self.cbanner.setVisible(False)
        lay.addWidget(self.cbanner)

        # hlavní karta
        hero = Card(name="hero")
        hero.lay.setContentsMargins(22, 20, 22, 18)
        hero.lay.setSpacing(16)
        hl = QHBoxLayout()
        hl.setSpacing(20)
        self.ring = StatusRing(92)
        hl.addWidget(self.ring)
        col = QVBoxLayout()
        col.setSpacing(6)
        self.title_lb = label("", "state")
        self.sub_lb = ElideLabel("", "muted", Qt.TextElideMode.ElideRight)
        self.bar = QProgressBar()
        self.bar.setRange(0, 1000)
        self.bar.setTextVisible(False)
        keep = self.bar.sizePolicy()
        keep.setRetainSizeWhenHidden(True)                 # karta při zobrazení ukazatele neposkočí
        self.bar.setSizePolicy(keep)
        self.bar.setVisible(False)
        col.addStretch(1)
        for w in (self.title_lb, self.sub_lb, self.bar):
            col.addWidget(w)
        col.addStretch(1)
        hl.addLayout(col, 1)
        pc = QVBoxLayout()
        pc.setSpacing(4)
        self.pause_btn = W.PlayButton(62)
        self.pause_btn.clicked.connect(ctl.toggle_pause)
        self.pause_lb = label("", "small")
        self.pause_lb.setAlignment(Qt.AlignmentFlag.AlignHCenter)
        self.pause_lb.setMinimumWidth(84)
        pc.addStretch(1)
        pc.addWidget(self.pause_btn, 0, Qt.AlignmentFlag.AlignHCenter)
        pc.addWidget(self.pause_lb)
        pc.addStretch(1)
        hl.addLayout(pc)
        hero.lay.addLayout(hl)
        btns = QHBoxLayout()
        btns.setSpacing(8)
        self.sync_btn = QPushButton(" Synchronizovat teď")
        self.sync_btn.setObjectName("primary")
        self.sync_btn.clicked.connect(ctl.sync_now)
        self.open_btn = QPushButton(" Otevřít složku")
        self.open_btn.clicked.connect(ctl.open_folder)
        self.web_btn = QPushButton(_p(" Otevřít OneDrive na webu"))
        self.web_btn.clicked.connect(ctl.open_web)
        for b in (self.sync_btn, self.open_btn, self.web_btn):
            btns.addWidget(b)
        btns.addStretch(1)
        hero.lay.addLayout(btns)
        lay.addWidget(hero)
        W.BUS.changed.connect(self.repaint_icons)
        self.repaint_icons()

        # dlaždice
        tiles = QHBoxLayout()
        tiles.setSpacing(14)
        self.t_down = StatTile("down", "accent", "Staženo dnes")
        self.t_up = StatTile("up", "ok", "Nahráno dnes")
        self.t_conf = StatTile("warn", "warn", "Konflikty dnes")
        self.t_err = StatTile("error", "err", "Chyby dnes")
        for t in (self.t_down, self.t_up, self.t_conf, self.t_err):
            tiles.addWidget(t, 1)
        lay.addLayout(tiles)

        # graf + úložiště
        row = QHBoxLayout()
        row.setSpacing(14)
        cc = Card()
        top = QHBoxLayout()
        top.addWidget(label("Aktivita za 7 dní", "h2"), 1)
        top.addWidget(Dot("accent"))
        top.addWidget(label("staženo", "small"))
        top.addWidget(Dot("ok"))
        top.addWidget(label("nahráno", "small"))
        cc.lay.addLayout(top)
        self.chart = BarChart()
        cc.lay.addWidget(self.chart)
        row.addWidget(cc, 3)
        qc = Card()
        qc.lay.addWidget(label("Úložiště", "h2"))
        qrow = QHBoxLayout()
        qrow.setSpacing(16)
        self.donut = Donut(118)
        qrow.addWidget(self.donut)
        qbox = QVBoxLayout()
        qbox.setSpacing(2)
        self.q_used = label("–", "h2")
        self.q_free = label("", "muted")
        qbox.addStretch(1)
        qbox.addWidget(self.q_used)
        qbox.addWidget(self.q_free)
        qbox.addStretch(1)
        qrow.addLayout(qbox, 1)
        qc.lay.addLayout(qrow)
        row.addWidget(qc, 2)
        lay.addLayout(row)

        # poslední změny
        rc = Card()
        rc.setMinimumHeight(74 + 6 * ROW_H)       # pevné minimum: seznam se nikdy nestlačí
        self.recent_card = rc
        rh = QHBoxLayout()
        rh.addWidget(label("Poslední změny", "h2"), 1)
        allb = QPushButton("Zobrazit vše")
        allb.setObjectName("ghost")
        allb.clicked.connect(lambda: go(PG_HIST))
        rh.addWidget(allb)
        rc.lay.addLayout(rh)
        self.recent = QVBoxLayout()
        self.recent.setSpacing(0)
        rc.lay.addLayout(self.recent)
        self.empty = label("Zatím tu nic není. Jakmile se začnou synchronizovat soubory, objeví se tady.", "muted", True)
        rc.lay.addWidget(self.empty)
        lay.addWidget(rc)
        lay.addStretch(1)

        self.deb = QTimer(self)
        self.deb.setSingleShot(True)
        self.deb.setInterval(900)
        self.deb.timeout.connect(self.refresh_data)
        self.tick = QTimer(self)
        self.tick.setInterval(1000)
        self.tick.timeout.connect(self.update_hero)
        self.tick.start()
        ctl.state_changed.connect(lambda s: (self.update_hero(), self.deb.start()))
        ctl.plan_changed.connect(lambda p: self.update_hero())
        ctl.evt.connect(lambda *a: self.deb.start())
        ctl.cycle.connect(self.on_cycle)
        ctl.quota.connect(self.on_quota)
        ctl.account_changed.connect(lambda n: self.account.setText(n))
        ctl.alert_changed.connect(self.on_alert)
        ctl.conflicts_changed.connect(self.on_conflicts)
        self.on_conflicts(ctl.conflicts_count)
        self.account.setText(ctl.account)
        self.update_hero()
        self.refresh_data()

    def on_show(self):
        self.refresh_data()

    def repaint_icons(self):
        self.sync_btn.setIcon(icon("refresh", W.on_accent(), 18))
        self.open_btn.setIcon(icon("folder", "warn", 18))
        self.web_btn.setIcon(icon("external", "accent", 18))
        QTimer.singleShot(0, self.refresh_data)            # řádky a graf v barvách nového motivu

    def showEvent(self, e):
        super().showEvent(e)
        QTimer.singleShot(0, self.relayout)       # po zobrazení a použití stylů znovu přepočítat rozvržení
        QTimer.singleShot(300, self.relayout)

    def on_cycle(self, stats):
        self.allow_btn.setVisible(bool(stats.get("aborted")))
        self.deb.start()

    def on_conflicts(self, n):
        self.cbanner.setVisible(n > 0)
        self.cbanner_text.setText(f"{n} {plural(n, 'soubor čeká', 'soubory čekají', 'souborů čeká')} na vyřešení konfliktu verzí")
        QTimer.singleShot(0, lambda: fit_scroll(self.inner))

    def on_alert(self, text):
        self.banner.setVisible(bool(text))
        self.banner_text.setText(text)
        self.allow_btn.setVisible(bool(self.ctl.aborted))

    def on_quota(self, used, total):
        if total:
            self.donut.set_values(used / total, f"{used * 100 // total} %", "využito")
            self.q_used.setText(f"{fmt_size(used)} z {fmt_size(total)}")
            self.q_free.setText(f"Volné místo: {fmt_size(max(total - used, 0))}")

    def update_hero(self):
        ctl, st = self.ctl, self.ctl.state
        self.ring.set_state(st)
        self.title_lb.setText(TEXTS.get(st, st))
        pl = ctl.plan
        total = pl["down"] + pl["up"]
        show_bar = False
        if st == "syncing":
            if total == 0:
                sub = _p("Zjišťuji změny na OneDrive a v počítači…")
            else:
                sub = f"{pl['done']} z {total} souborů"
                if ctl.meter.speed() > 0:
                    sub += f" · {fmt_speed(ctl.meter.speed())}"
                self.bar.setValue(int(1000 * ctl.fraction()))
                show_bar = True
        elif st == "idle":
            last = max(ctl.last_cycle, ctl.hist.last_ts()) if ctl.last_cycle else ctl.hist.last_ts()
            sub = f"Naposledy zkontrolováno {rel_time(last)}"
            if ctl.next_at > time.time():
                sub += f" · další kontrola za {int(ctl.next_at - time.time())} s"
        elif st == "paused":
            sub = "Nic se nepřenáší. Synchronizace se spustí, až klikneš na Pokračovat."
        elif st == "offline":
            sub = "Bez internetu. Zkusím to znovu automaticky."
        else:
            sub = ctl.alert or "Podrobnosti najdeš v historii a v lozích."
        self.sub_lb.setText(sub)
        self.bar.setVisible(show_bar)
        self.sync_btn.setEnabled(st not in ("syncing", "noauth", "paused"))
        paused = ctl.paused
        self.pause_btn.set_glyph("play" if paused else "pause",
                                 "Pokračovat v synchronizaci" if paused else "Pozastavit synchronizaci")
        self.pause_btn.setEnabled(st != "noauth")
        self.pause_lb.setText("Pokračovat" if paused else "Pozastavit")

    def refresh_data(self):
        try:
            t = self.ctl.hist.today()
            d, u = t.get("down", (0, 0)), t.get("up", (0, 0))
            self.t_down.set(d[0], fmt_size(d[1]) if d[0] else "žádné soubory")
            self.t_up.set(u[0], fmt_size(u[1]) if u[0] else "žádné soubory")
            self.t_conf.set(t.get("conflict", (0, 0))[0], "viz Historie")
            self.t_err.set(t.get("error", (0, 0))[0], "viz Historie")
            self.chart.set_data(self.ctl.hist.week())
            rows = self.ctl.hist.recent(6)
            clear_layout(self.recent)
            for ts, kind, path, size, note in rows:
                self.recent.addWidget(event_row(kind, path, size, note, ts))
            self.empty.setVisible(not rows)
            self.relayout()
        except sqlite3.Error:
            pass

    def relayout(self):
        """Dynamicky přidané řádky: Qt si jinak nechá starou minimální výšku a obsah se stlačí."""
        self.recent_card.layout().invalidate()
        self.recent_card.layout().activate()
        self.recent_card.updateGeometry()
        fit_scroll(self.inner)


# ---------------------------------------------------------------- Průběh
class TransferRow(QFrame):
    def __init__(self, info):
        super().__init__()
        self.setObjectName("tile")
        self.path = info["path"]
        lay = QHBoxLayout(self)
        lay.setContentsMargins(14, 12, 14, 12)
        lay.setSpacing(12)
        down = info["dir"] == "down"
        lay.addWidget(RoundIcon("down" if down else "up", "accent" if down else "ok", 36))
        box = QVBoxLayout()
        box.setSpacing(3)
        p = Path(self.path)
        box.addWidget(ElideLabel(p.name))
        self.sub = ElideLabel(str(p.parent) if str(p.parent) != "." else _p("OneDrive"), "small", Qt.TextElideMode.ElideMiddle)
        box.addWidget(self.sub)
        self.bar = QProgressBar()
        self.bar.setRange(0, 1000)
        self.bar.setTextVisible(False)
        box.addWidget(self.bar)
        lay.addLayout(box, 1)
        self.right = label("", "small")
        self.right.setMinimumWidth(130)
        self.right.setAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
        lay.addWidget(self.right)
        self.update_info(info)

    def finish(self):
        self.bar.setValue(1000)
        self.right.setText("hotovo")

    def update_info(self, info):
        total = max(info["total"], 1)
        self.bar.setValue(int(1000 * info["done"] / total))
        self.right.setText(f"{fmt_size(info['done'])} / {fmt_size(info['total'])}\n{100 * info['done'] // total} %")


class ActivityPage(Page):
    title = "Průběh"

    def __init__(self, ctl):
        super().__init__()
        self.ctl, self.rows, self.new = ctl, {}, deque(maxlen=120)
        outer = QVBoxLayout(self)
        outer.setContentsMargins(0, 0, 0, 0)
        inner = QWidget()
        inner.setObjectName("page")
        lay = QVBoxLayout(inner)
        lay.setContentsMargins(30, 26, 30, 26)
        lay.setSpacing(16)
        outer.addWidget(scroll_wrap(inner))
        lay.addLayout(page_header("Průběh", "Co se právě přenáší a co je hotovo"))

        top = Card()
        self.head = label("Nic se právě nepřenáší", "h2")
        self.detail = label("", "muted")
        self.bar = QProgressBar()
        self.bar.setRange(0, 1000)
        self.bar.setTextVisible(False)
        top.lay.addWidget(self.head)
        top.lay.addWidget(self.bar)
        top.lay.addWidget(self.detail)
        lay.addWidget(top)

        lay.addWidget(label("Právě se přenáší", "h2"))
        self.rows_lay = QVBoxLayout()
        self.rows_lay.setSpacing(8)
        lay.addLayout(self.rows_lay)
        self.idle = label("Žádné aktivní přenosy.", "muted")
        lay.addWidget(self.idle)

        lay.addWidget(label("Dokončeno v této relaci", "h2"))
        fc = Card()
        self.feed_card = fc
        self.inner = inner
        self.feed = QVBoxLayout()
        self.feed.setSpacing(0)
        fc.lay.addLayout(self.feed)
        self.feed_empty = label("Zatím nic.", "muted")
        fc.lay.addWidget(self.feed_empty)
        lay.addWidget(fc)
        lay.addStretch(1)

        ctl.transfer.connect(self.on_transfer)
        ctl.plan_changed.connect(self.on_plan)
        self.relayout = lambda: fit_scroll(self.inner)
        ctl.evt.connect(self.on_event)
        ctl.state_changed.connect(self.on_state)
        self.tick = QTimer(self)
        self.tick.setInterval(500)
        self.tick.timeout.connect(self.on_tick)
        self.tick.start()

    def showEvent(self, e):
        super().showEvent(e)
        QTimer.singleShot(0, self.relayout)
        QTimer.singleShot(300, self.relayout)

    def on_transfer(self, info):
        if self.ctl.paused:
            return
        row = self.rows.get(info["path"])
        if row is None:
            row = self.rows[info["path"]] = TransferRow(info)
            self.rows_lay.addWidget(row)
        row.update_info(info)
        self.idle.setVisible(False)
        if info["done"] >= info["total"]:
            QTimer.singleShot(1300, lambda p=info["path"]: self.drop_row(p))

    def drop_row(self, path):
        row = self.rows.pop(path, None)
        if row:
            row.deleteLater()
        self.idle.setVisible(not self.rows)

    def on_event(self, kind, path, size, note, ts):
        row = self.rows.get(path)
        if row is not None and kind in ("up", "down"):     # soubor je dokončen – ukazatel nikdy nezůstane viset
            row.finish()
            QTimer.singleShot(1000, lambda p=path: self.drop_row(p))
        self.new.append((kind, path, size, note, ts))      # do okna se přidají najednou, tisíce souborů ho nezaseknou

    def on_tick(self):
        if not self.isVisible():
            return
        self.on_plan(self.ctl.plan)
        if not self.new:
            return
        for ev in self.new:
            self.feed.insertWidget(0, event_row(*ev))
        self.new.clear()
        while self.feed.count() > 120:
            w = self.feed.takeAt(self.feed.count() - 1).widget()
            w.setParent(None)
            w.deleteLater()
        self.feed_empty.setVisible(False)
        self.feed_card.layout().invalidate()
        self.feed_card.updateGeometry()
        fit_scroll(self.inner)

    def on_state(self, s):
        if s != "syncing":                                  # pozastaveno nebo hotovo: nedokončené přenosy nezůstanou viset
            for path in list(self.rows):
                self.drop_row(path)
        self.on_plan(self.ctl.plan)

    def on_plan(self, pl):
        ctl = self.ctl
        total = pl["down"] + pl["up"]
        if ctl.state == "syncing" and total:
            self.head.setText(f"Synchronizace běží – {pl['done']} z {total} souborů")
            self.bar.setValue(int(1000 * ctl.fraction()))
            moved = min(pl["bytes"], pl["bytes_done"] + sum(ctl.partial.values()))
            parts = [f"{fmt_size(moved)} z {fmt_size(pl['bytes'])}"]
            sp = ctl.meter.speed()
            if sp > 0:
                parts.append(fmt_speed(sp))
                remain = max(pl["bytes"] - moved, 0)
                if remain:
                    parts.append(f"zbývá asi {fmt_eta(remain / sp)}")
            self.detail.setText(" · ".join(parts))
        elif ctl.state == "syncing":
            self.head.setText("Zjišťuji změny…")
            self.bar.setValue(0)
            self.detail.setText("")
        else:
            self.head.setText(TEXTS.get(ctl.state, "Nic se právě nepřenáší") if ctl.state != "idle" else "Nic se právě nepřenáší")
            self.bar.setValue(1000 if ctl.state == "idle" and total else 0)
            self.detail.setText(f"Poslední synchronizace: {rel_time(ctl.last_cycle)}" if ctl.last_cycle else "")


# ---------------------------------------------------------------- Konflikty
class VersionBox(QFrame):
    """Jedna ze dvou verzí souboru: velikost, čas změny a tlačítko pro otevření."""

    def __init__(self, title, color_key):
        super().__init__()
        self.setObjectName("tile")
        self.path = None
        lay = QVBoxLayout(self)
        lay.setContentsMargins(16, 14, 16, 14)
        lay.setSpacing(5)
        head = QHBoxLayout()
        head.setSpacing(8)
        head.addWidget(Dot(color_key))
        head.addWidget(label(title, "h2"), 1)
        lay.addLayout(head)
        self.size_lb = label("", "muted")
        self.time_lb = label("", "muted")
        lay.addWidget(self.size_lb)
        lay.addWidget(self.time_lb)
        self.open_btn = QPushButton(" Otevřít")
        self.open_btn.setIcon(icon("external", "accent", 18))
        lay.addWidget(self.open_btn, 0, Qt.AlignmentFlag.AlignLeft)

    def set(self, info, abs_path):
        self.size_lb.setText(f"Velikost: {fmt_size(info['size'])}")
        self.time_lb.setText(f"Změněno: {stamp(info['mtime'])}")
        try:
            self.open_btn.clicked.disconnect()
        except TypeError:
            pass
        self.open_btn.clicked.connect(lambda: QDesktopServices.openUrl(QUrl.fromLocalFile(str(abs_path))))


class ConflictsPage(Page):
    title = "Konflikty"

    def __init__(self, ctl):
        super().__init__()
        self.ctl, self.items, self.cur = ctl, [], None
        lay = QVBoxLayout(self)
        lay.setContentsMargins(30, 26, 30, 20)
        lay.setSpacing(14)
        lay.addLayout(page_header("Konflikty", _p("Soubor se změnil na OneDrive i v tomto počítači najednou. "
                                                "Žádná verze se neztratila – vyber, kterou ponechat.")))
        self.empty = Card()
        er = QVBoxLayout()
        er.setAlignment(Qt.AlignmentFlag.AlignCenter)
        er.addWidget(IconLabel("check", "ok", 40), 0, Qt.AlignmentFlag.AlignHCenter)
        t = label("Žádné konflikty", "h2")
        t.setAlignment(Qt.AlignmentFlag.AlignCenter)
        er.addWidget(t)
        d = label("Všechny soubory jsou synchronizované. Pokud se někdy změní stejný soubor na dvou místech, "
                  "objeví se tady a můžeš ho vyřešit.", "muted", True)
        d.setAlignment(Qt.AlignmentFlag.AlignCenter)
        er.addWidget(d)
        self.empty.lay.addStretch(1)
        self.empty.lay.addLayout(er)
        self.empty.lay.addStretch(1)
        lay.addWidget(self.empty, 1)

        self.body = QWidget()
        bl = QHBoxLayout(self.body)
        bl.setContentsMargins(0, 0, 0, 0)
        bl.setSpacing(14)
        lc = Card()
        lc.setFixedWidth(330)
        lc.lay.setContentsMargins(8, 8, 8, 8)
        self.list = QListWidget()
        self.list.setIconSize(QSize(20, 20))
        self.list.currentRowChanged.connect(self.select)
        lc.lay.addWidget(self.list)
        bl.addWidget(lc)
        dc = Card()
        dc.lay.setSpacing(12)
        self.title_lb = ElideLabel("", "h1", Qt.TextElideMode.ElideMiddle)
        self.path_lb = ElideLabel("", "muted", Qt.TextElideMode.ElideMiddle)
        dc.lay.addWidget(self.title_lb)
        dc.lay.addWidget(self.path_lb)
        vr = QHBoxLayout()
        vr.setSpacing(12)
        self.box_remote = VersionBox(_p("Na OneDrive (serverová)"), "accent")
        self.box_local = VersionBox("V tomto počítači (vaše)", "ok")
        vr.addWidget(self.box_remote)
        vr.addWidget(self.box_local)
        dc.lay.addLayout(vr)
        dc.lay.addWidget(label("Co s tím?", "h2"))
        ar = QHBoxLayout()
        ar.setSpacing(8)
        self.b_local = QPushButton("Ponechat moji verzi")
        self.b_local.setObjectName("primary")
        self.b_remote = QPushButton(_p("Ponechat verzi z OneDrive"))
        self.b_both = QPushButton("Ponechat obě")
        for b in (self.b_local, self.b_remote, self.b_both):
            ar.addWidget(b)
        ar.addStretch(1)
        dc.lay.addLayout(ar)
        tr = QHBoxLayout()
        tr.setSpacing(8)
        self.b_compare = QPushButton(" Porovnat…")
        self.b_compare.setIcon(icon("search", "accent", 18))
        self.b_merge = QPushButton(" Sloučit…")
        self.b_merge.setIcon(icon("swap", "ok", 18))
        tr.addWidget(self.b_compare)
        tr.addWidget(self.b_merge)
        tr.addStretch(1)
        dc.lay.addLayout(tr)
        self.hint = label("", "small", True)
        dc.lay.addWidget(self.hint)
        dc.lay.addStretch(1)
        bl.addWidget(dc, 1)
        lay.addWidget(self.body, 1)
        self.b_local.clicked.connect(lambda: self.resolve("local"))
        self.b_remote.clicked.connect(lambda: self.resolve("remote"))
        self.b_both.clicked.connect(lambda: self.resolve("both"))
        self.b_compare.clicked.connect(self.compare)
        self.b_merge.clicked.connect(self.merge)
        ctl.conflicts_changed.connect(lambda _n: self.reload())
        self.reload()

    def on_show(self):
        self.reload()

    def reload(self):
        try:
            self.items = self.ctl.conflicts.open_list()
        except Exception:  # noqa: BLE001  (databáze je zrovna zaneprázdněná)
            return
        keep = self.cur["id"] if self.cur else None
        self.list.blockSignals(True)
        self.list.clear()
        row = 0
        for k, c in enumerate(self.items):
            p = Path(c["path"])
            folder = str(p.parent) if str(p.parent) != "." else _p("OneDrive")
            it = QListWidgetItem(icon("warn", "warn", 20), f"{p.name}\n{folder} · {stamp(c['ts'])}")
            it.setSizeHint(QSize(0, 54))
            self.list.addItem(it)
            if c["id"] == keep:
                row = k
        self.list.blockSignals(False)
        has = bool(self.items)
        self.empty.setVisible(not has)
        self.body.setVisible(has)
        if has:
            self.list.setCurrentRow(row)
            self.select(row)
        else:
            self.cur = None

    def select(self, row):
        if row < 0 or row >= len(self.items):
            self.cur = None
            return
        c = self.cur = self.items[row]
        root = self.ctl.cfg.root
        self.title_lb.setText(Path(c["path"]).name)
        self.path_lb.setText(c["path"])
        self.box_remote.set(c["orig"], root / c["path"])
        self.box_local.set(c["local"], root / c["copy"])
        textual = read_text(root / c["path"]) is not None and read_text(root / c["copy"]) is not None
        self.b_compare.setEnabled(textual)
        self.b_merge.setEnabled(textual)
        self.hint.setText("Porovnání a slučování je k dispozici u textových souborů." if not textual
                          else "Sloučení umožní vybrat u každého rozdílu serverovou nebo místní část, případně obě.")

    def resolve(self, action):
        c = self.cur
        if not c:
            return
        texts = {"local": _p("Verze z OneDrive se nahradí tvou místní verzí (po synchronizaci). Pokračovat?"),
                 "remote": _p("Tvoje místní verze se přesune do koše a zůstane jen verze z OneDrive. Pokračovat?")}
        if action in texts and QMessageBox.question(self, APP, texts[action]) != QMessageBox.StandardButton.Yes:
            return
        self.apply(c, action)

    def apply(self, c, action, merged=None):
        try:
            self.ctl.conflicts.resolve(c["id"], action, merged)
        except (OSError, ValueError, KeyError, sqlite3.Error) as e:
            QMessageBox.warning(self, APP, f"Konflikt se nepodařilo vyřešit: {e}")
            return
        self.cur = None
        self.ctl.refresh_conflicts()
        self.ctl.sync_now()
        self.reload()

    def compare(self):
        if self.cur:
            CompareDialog(self.ctl, self.cur, self).exec()

    def merge(self):
        if not self.cur:
            return
        dlg = MergeDialog(self.ctl, self.cur, self)
        if dlg.exec() and dlg.merged is not None:
            self.apply(self.cur, "merged", dlg.merged)


class CompareDialog(QDialog):
    """Dvě verze vedle sebe; změněné řádky jsou zvýrazněné, posouvají se společně."""

    def __init__(self, ctl, c, parent=None):
        super().__init__(parent)
        root = ctl.cfg.root
        self.setWindowTitle(f"Porovnání – {Path(c['path']).name}")
        self.resize(1040, 640)
        lay = QVBoxLayout(self)
        lay.setContentsMargins(20, 18, 20, 18)
        lay.setSpacing(10)
        a, b = read_text(root / c["path"]), read_text(root / c["copy"])
        if a is None or b is None:
            lay.addWidget(label("Tento soubor nelze porovnat v aplikaci (není to text v UTF-8 nebo je příliš velký). "
                                "Otevři obě verze v příslušném programu.", "muted", True))
            return
        segs = diff_segments(a.splitlines(), b.splitlines())
        left, right, lch, rch = [], [], set(), set()
        for sg in segs:
            if sg[0] == "eq":
                left += sg[1]
                right += sg[1]
                continue
            for k in range(max(len(sg[1]), len(sg[2]))):
                left.append(sg[1][k] if k < len(sg[1]) else "")
                right.append(sg[2][k] if k < len(sg[2]) else "")
                if k < len(sg[1]):
                    lch.add(len(left) - 1)
                if k < len(sg[2]):
                    rch.add(len(right) - 1)
        n = sum(1 for sg in segs if sg[0] == "diff")
        lay.addWidget(label("Žádné rozdíly – soubory jsou shodné." if n == 0 else
                            _p(f"{n} {plural(n, 'rozdíl', 'rozdíly', 'rozdílů')}. Červeně: verze z OneDrive, zeleně: tvoje místní verze."),
                            "muted"))
        row = QHBoxLayout()
        row.setSpacing(12)
        views = []
        for title, lines, changed, color in ((_p("Na OneDrive (serverová)"), left, lch, C["err"]),
                                             ("V tomto počítači (vaše)", right, rch, C["ok"])):
            col = QVBoxLayout()
            col.addWidget(label(title, "h2"))
            ed = QPlainTextEdit()
            ed.setObjectName("logview")
            ed.setReadOnly(True)
            ed.setLineWrapMode(QPlainTextEdit.LineWrapMode.NoWrap)
            ed.setPlainText("\n".join(lines))
            sels = []
            for idx in sorted(changed):
                sel = QTextEdit.ExtraSelection()
                cur = ed.textCursor()
                cur.movePosition(cur.MoveOperation.Start)
                cur.movePosition(cur.MoveOperation.Down, cur.MoveMode.MoveAnchor, idx)
                sel.cursor = cur
                fmt = sel.format
                bg = QColor(color)
                bg.setAlpha(60)
                fmt.setBackground(bg)
                fmt.setProperty(QTextFormat.Property.FullWidthSelection, True)
                sels.append(sel)
            ed.setExtraSelections(sels)
            col.addWidget(ed, 1)
            row.addLayout(col, 1)
            views.append(ed)
        views[0].verticalScrollBar().valueChanged.connect(views[1].verticalScrollBar().setValue)
        views[1].verticalScrollBar().valueChanged.connect(views[0].verticalScrollBar().setValue)
        views[0].horizontalScrollBar().valueChanged.connect(views[1].horizontalScrollBar().setValue)
        views[1].horizontalScrollBar().valueChanged.connect(views[0].horizontalScrollBar().setValue)
        lay.addLayout(row, 1)
        close = QPushButton("Zavřít")
        close.clicked.connect(self.accept)
        br = QHBoxLayout()
        br.addStretch(1)
        br.addWidget(close)
        lay.addLayout(br)


class MergeDialog(QDialog):
    """Slučování textu: u každého rozdílu se vybere serverová, místní nebo obě části."""

    def __init__(self, ctl, c, parent=None):
        super().__init__(parent)
        self.merged = None
        root = ctl.cfg.root
        self.setWindowTitle(f"Sloučit – {Path(c['path']).name}")
        self.resize(900, 700)
        lay = QVBoxLayout(self)
        lay.setContentsMargins(20, 18, 20, 18)
        lay.setSpacing(10)
        a, b = read_text(root / c["path"]), read_text(root / c["copy"])
        self.segs, self.groups = [], []
        if a is None or b is None:
            lay.addWidget(label("Tento soubor nelze sloučit v aplikaci.", "muted", True))
            return
        self.segs = diff_segments(a.splitlines(keepends=True), b.splitlines(keepends=True))
        diffs = [sg for sg in self.segs if sg[0] == "diff"]
        lay.addWidget(label("U každého rozdílu vyber, co se má ve výsledném souboru objevit." if diffs else
                            "Žádné rozdíly – soubory jsou shodné.", "muted", True))
        quick = QHBoxLayout()
        for text, val in ((_p("Vše z OneDrive"), 0), ("Vše moje", 1), ("Vše obě", 2)):
            qb = QPushButton(text)
            qb.setObjectName("chip")
            qb.clicked.connect(lambda _c, v=val: [g.button(v).setChecked(True) for g in self.groups])
            quick.addWidget(qb)
        quick.addStretch(1)
        lay.addLayout(quick)
        inner = QWidget()
        il = QVBoxLayout(inner)
        il.setContentsMargins(0, 0, 8, 0)
        il.setSpacing(10)
        n = 0
        for sg in self.segs:
            if sg[0] == "eq":
                il.addWidget(label(f"… {len(sg[1])} {plural(len(sg[1]), 'shodný řádek', 'shodné řádky', 'shodných řádků')} …", "small"))
                continue
            n += 1
            card = Card()
            card.lay.setSpacing(8)
            card.lay.addWidget(label(f"Rozdíl {n}", "h2"))
            cols = QHBoxLayout()
            cols.setSpacing(10)
            for title, lines in ((_p("Na OneDrive"), sg[1]), ("Moje", sg[2])):
                col = QVBoxLayout()
                col.addWidget(label(title, "small"))
                ed = QPlainTextEdit()
                ed.setObjectName("logview")
                ed.setReadOnly(True)
                ed.setLineWrapMode(QPlainTextEdit.LineWrapMode.NoWrap)
                ed.setPlainText("".join(lines).rstrip("\n") if lines else "(nic)")
                ed.setFixedHeight(min(170, 28 + 18 * max(1, len(lines))))
                col.addWidget(ed)
                cols.addLayout(col, 1)
            card.lay.addLayout(cols)
            rr = QHBoxLayout()
            grp = QButtonGroup(self)
            for k, text in enumerate((_p("Použít verzi z OneDrive"), "Použít moji verzi", "Použít obě")):
                rb = QRadioButton(text)
                grp.addButton(rb, k)
                rr.addWidget(rb)
                if k == 0:
                    rb.setChecked(True)
            rr.addStretch(1)
            card.lay.addLayout(rr)
            self.groups.append(grp)
            il.addWidget(card)
        il.addStretch(1)
        lay.addWidget(scroll_wrap(inner), 1)
        row = QHBoxLayout()
        row.addStretch(1)
        cancel = QPushButton("Zrušit")
        cancel.clicked.connect(self.reject)
        ok = QPushButton("Použít sloučenou verzi")
        ok.setObjectName("primary")
        ok.setEnabled(bool(diffs))
        ok.clicked.connect(self.finish)
        row.addWidget(cancel)
        row.addWidget(ok)
        lay.addLayout(row)

    def finish(self):
        choices = ["a" if g.checkedId() == 0 else "b" if g.checkedId() == 1 else "ab" for g in self.groups]
        self.merged = build_merged(self.segs, choices)
        self.accept()


# ---------------------------------------------------------------- Historie
class HistoryPage(Page):
    title = "Historie"
    FILTERS = [("Vše", None), ("Staženo", ["down"]), ("Nahráno", ["up"]), ("Smazáno", ["del"]),
               ("Konflikty", ["conflict"]), ("Chyby", ["error"])]

    def __init__(self, ctl):
        super().__init__()
        self.ctl, self.kinds = ctl, None
        lay = QVBoxLayout(self)
        lay.setContentsMargins(30, 26, 30, 20)
        lay.setSpacing(14)
        head = QHBoxLayout()
        head.addLayout(page_header("Historie", "Všechny provedené změny, uložené i po restartu"), 1)
        exp = QPushButton(" Export CSV")
        exp.setIcon(icon("down", "ok", 18))
        exp.clicked.connect(self.export)
        clr = QPushButton(" Vymazat")
        clr.setIcon(icon("trash", "err", 18))
        clr.setObjectName("danger")
        clr.clicked.connect(self.clear)
        head.addWidget(exp)
        head.addWidget(clr)
        lay.addLayout(head)

        bar = QHBoxLayout()
        bar.setSpacing(8)
        grp = QButtonGroup(self)
        for k, (name, kinds) in enumerate(self.FILTERS):
            b = QPushButton(name)
            b.setObjectName("chip")
            b.setCheckable(True)
            b.setChecked(k == 0)
            b.clicked.connect(lambda _c, kk=kinds: self.set_kinds(kk))
            grp.addButton(b)
            bar.addWidget(b)
        bar.addStretch(1)
        self.search = QLineEdit()
        self.search.setPlaceholderText("Hledat soubor nebo poznámku…")
        self.search.setMinimumWidth(260)
        self.search.addAction(icon("search", None, 16), QLineEdit.ActionPosition.LeadingPosition)
        self.search.setClearButtonEnabled(True)
        bar.addWidget(self.search)
        lay.addLayout(bar)

        card = Card()
        card.lay.setContentsMargins(6, 6, 6, 6)
        self.model = HistoryModel(ctl.hist)
        self.table = QTableView()
        self.table.setModel(self.model)
        self.table.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        self.table.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        self.table.setAlternatingRowColors(True)
        self.table.setShowGrid(False)
        self.table.verticalHeader().setVisible(False)
        self.table.verticalHeader().setDefaultSectionSize(36)
        hh = self.table.horizontalHeader()
        hh.setDefaultAlignment(Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter)
        hh.setStretchLastSection(True)
        hh.setSectionResizeMode(1, QHeaderView.ResizeMode.Stretch)
        for col, w in ((0, 130), (2, 90), (3, 120)):
            hh.setSectionResizeMode(col, QHeaderView.ResizeMode.Fixed)
            self.table.setColumnWidth(col, w)
        self.table.setContextMenuPolicy(Qt.ContextMenuPolicy.CustomContextMenu)
        self.table.customContextMenuRequested.connect(self.menu)
        self.table.doubleClicked.connect(lambda i: self.open_row(i.row()))
        card.lay.addWidget(self.table)
        self.empty = label("Žádné záznamy.", "muted")
        self.empty.setAlignment(Qt.AlignmentFlag.AlignCenter)
        card.lay.addWidget(self.empty)
        lay.addWidget(card, 1)
        self.count = label("", "small")
        lay.addWidget(self.count)

        self.deb = QTimer(self)
        self.deb.setSingleShot(True)
        self.deb.setInterval(250)
        self.deb.timeout.connect(self.reload)
        self.search.textChanged.connect(lambda _t: self.deb.start())
        ctl.evt.connect(lambda *a: self.deb.start())
        self.reload()

    def on_show(self):
        self.reload()

    def set_kinds(self, kinds):
        self.kinds = kinds
        self.reload()

    def reload(self):
        try:
            self.model.reload(self.kinds, self.search.text().strip())
        except sqlite3.Error:
            return
        n = self.model.rowCount()
        self.empty.setVisible(n == 0)
        self.table.setVisible(n > 0)
        self.count.setText(f"{n} {plural(n, 'záznam', 'záznamy', 'záznamů')}" + (" (zobrazeno posledních 3000)" if n >= 3000 else ""))

    def open_row(self, r):
        path = self.model.rows[r][2]
        if path:
            open_in_folder(self.ctl.cfg.root, path)

    def menu(self, pos):
        idx = self.table.indexAt(pos)
        if not idx.isValid():
            return
        r, m = idx.row(), QMenu(self)
        path = self.model.rows[r][2]
        if path:
            m.addAction("Otevřít složku", lambda: self.open_row(r))
            m.addAction("Kopírovat cestu", lambda: QGuiApplication.clipboard().setText(path))
        m.addAction("Kopírovat řádek", lambda: QGuiApplication.clipboard().setText(
            " | ".join(str(self.model.data(self.model.index(r, c)) or "") for c in range(5))))
        m.exec(self.table.viewport().mapToGlobal(pos))

    def export(self):
        fn, _ = QFileDialog.getSaveFileName(self, "Exportovat historii", f"historie-{BRAND['id']}.csv", "CSV (*.csv)")
        if not fn:
            return
        try:
            rows = self.ctl.hist.query(self.kinds, self.search.text().strip(), 200000)
            with open(fn, "w", newline="", encoding="utf-8-sig") as f:
                w = csv.writer(f, delimiter=";")
                w.writerow(["Čas", "Akce", "Soubor", "Velikost (B)", "Poznámka"])
                for ts, kind, path, size, note in rows:
                    w.writerow([datetime.fromtimestamp(ts).strftime("%Y-%m-%d %H:%M:%S"), kind_style(kind)[2], path, size, note])
        except (OSError, sqlite3.Error) as e:
            QMessageBox.warning(self, APP, f"Export se nepodařil: {e}")

    def clear(self):
        if QMessageBox.question(self, APP, "Opravdu smazat celou historii? Soubory se nezmění.") \
                == QMessageBox.StandardButton.Yes:
            try:
                self.ctl.hist.clear()
            except sqlite3.Error:
                QMessageBox.warning(self, APP, "Historie se právě zapisuje, zkus to za chvíli znovu.")
            self.reload()


# ---------------------------------------------------------------- Logy
class LogsPage(Page):
    title = "Logy"
    LEVELS = [("Vše (včetně ladění)", 10), ("Informace", 20), ("Varování", 30), ("Chyby", 40)]

    def __init__(self, ctl):
        super().__init__()
        self.ctl, self.buf = ctl, deque(maxlen=4000)
        lay = QVBoxLayout(self)
        lay.setContentsMargins(30, 26, 30, 20)
        lay.setSpacing(14)
        head = QHBoxLayout()
        head.addLayout(page_header("Logy", "Podrobný záznam činnosti aplikace"), 1)
        for text, ic, fn in (("Kopírovat", "copy", self.copy_all), ("Uložit…", "down", self.save),
                             ("Otevřít složku", "folder", ctl.open_config_dir), ("Vymazat", "trash", self.clear)):
            b = QPushButton(" " + text)
            b.setIcon(icon(ic, {"copy": "accent", "down": "ok", "folder": "warn", "trash": "err"}[ic], 18))
            b.clicked.connect(fn)
            head.addWidget(b)
        lay.addLayout(head)
        bar = QHBoxLayout()
        self.level = QComboBox()
        for name, _ in self.LEVELS:
            self.level.addItem(name)
        self.level.setCurrentIndex(1)
        self.level.currentIndexChanged.connect(self.render)
        self.search = QLineEdit()
        self.search.setPlaceholderText("Filtrovat…")
        self.search.addAction(icon("search", None, 16), QLineEdit.ActionPosition.LeadingPosition)
        self.search.setClearButtonEnabled(True)
        self.search.textChanged.connect(self.render)
        bar.addWidget(self.level)
        bar.addWidget(self.search, 1)
        lay.addLayout(bar)
        self.view = QPlainTextEdit()
        self.view.setObjectName("logview")
        self.view.setReadOnly(True)
        self.view.setMaximumBlockCount(4000)
        self.view.setLineWrapMode(QPlainTextEdit.LineWrapMode.NoWrap)
        lay.addWidget(self.view, 1)
        self.info = label("", "small")
        lay.addWidget(self.info)
        for lvl, t, msg in list(ctl.log_buf):
            self.buf.append((lvl, t, msg))
        self.render()
        ctl.log_record.connect(self.on_record)

    COLORS = {10: "muted", 20: "text", 30: "warn", 40: "err", 50: "err"}
    NAMES = {10: "DEBUG", 20: "INFO", 30: "WARN", 40: "ERROR", 50: "FATAL"}

    def _html(self, rec):
        lvl, t, msg = rec
        col = C[self.COLORS.get(lvl, "text")]
        return (f'<span style="color:{C["muted"]}">{t}</span>&nbsp;&nbsp;'
                f'<span style="color:{col};font-weight:600">{self.NAMES.get(lvl, "INFO"):<5}</span>&nbsp;&nbsp;'
                f'<span style="color:{col if lvl >= 30 else C["text"]}">{html.escape(msg)}</span>')

    def _match(self, rec):
        return rec[0] >= self.LEVELS[self.level.currentIndex()][1] and self.search.text().lower() in rec[2].lower()

    def on_record(self, lvl, t, msg):
        rec = (lvl, t, msg)
        self.buf.append(rec)
        if self._match(rec):
            sb = self.view.verticalScrollBar()
            stick = sb.value() >= sb.maximum() - 4
            self.view.appendHtml(self._html(rec))
            if stick:
                sb.setValue(sb.maximum())

    def render(self, *_):
        self.view.clear()
        shown = [r for r in self.buf if self._match(r)]
        self.view.appendHtml("<br>".join(self._html(r) for r in shown) if shown else "")
        self.view.verticalScrollBar().setValue(self.view.verticalScrollBar().maximum())
        self.info.setText(f"{len(shown)} z {len(self.buf)} řádků · soubor s logem: {self.ctl.cfg.dir / (BRAND['cmd'] + '.log')}")

    def on_show(self):
        self.render()

    def _text(self):
        return "\n".join(f"{t}  {self.NAMES.get(l, 'INFO'):<5} {m}" for l, t, m in self.buf if self._match((l, t, m)))

    def copy_all(self):
        QGuiApplication.clipboard().setText(self._text())

    def save(self):
        fn, _ = QFileDialog.getSaveFileName(self, "Uložit log", BRAND["cmd"] + ".log", "Text (*.log *.txt)")
        if fn:
            Path(fn).write_text(self._text(), encoding="utf-8")

    def clear(self):
        self.buf.clear()
        self.view.clear()
        self.info.setText("")


def explorer_status():
    """(menu pravého tlačítka, overlay ikony) – zjištění z registru Windows."""
    try:
        import winreg
    except ImportError:
        return False, False
    key = BRAND["winkey"]

    def exists(root, path):
        try:
            winreg.CloseKey(winreg.OpenKey(root, path, 0, winreg.KEY_READ | winreg.KEY_WOW64_64KEY))
            return True
        except OSError:
            return False
    menu = exists(winreg.HKEY_CURRENT_USER, rf"Software\Classes\*\shell\{key}")
    overlay = exists(winreg.HKEY_LOCAL_MACHINE,
                     rf"SOFTWARE\Microsoft\Windows\CurrentVersion\Explorer\ShellIconOverlayIdentifiers\  {key}1Synced")
    return menu, overlay


# ---------------------------------------------------------------- instalace pluginu pro Dolphin
ANSI = re.compile(r"\x1b\[[0-9;?]*[A-Za-z]")


def plugin_install_command():
    """(příkaz, chyba): přeloží a nainstaluje plugin s právy správce přes pkexec."""
    here = Path(__file__).resolve().parent
    script = here / "install-dolphin-plugin.sh"
    src = here / "dolphin"
    if not (src / "CMakeLists.txt").exists():
        src = here.parent / BRAND["dolphin_src"]         # spuštění ze zdrojového stromu
    if not script.exists() or not (src / "CMakeLists.txt").exists():
        return None, "Zdrojové soubory pluginu nebyly nalezeny."
    if shutil.which("pkexec"):
        return ["pkexec", "bash", str(script), str(src)], ""
    return None, f"Chybí nástroj pkexec (polkit). Spusť ručně v terminálu:\nsudo bash {script} {src}"


class PluginInstallDialog(QDialog):
    def __init__(self, ctl, cmd, parent=None):
        super().__init__(parent)
        self.ctl = ctl
        self.setWindowTitle("Instalace pluginu pro Dolphin")
        self.resize(660, 470)
        lay = QVBoxLayout(self)
        lay.setContentsMargins(20, 18, 20, 18)
        lay.setSpacing(12)
        self.info = label("Zadej heslo správce, až se objeví výzva. Instalace může trvat několik minut.", "muted", True)
        lay.addWidget(self.info)
        self.log = QPlainTextEdit()
        self.log.setObjectName("logview")
        self.log.setReadOnly(True)
        self.log.setLineWrapMode(QPlainTextEdit.LineWrapMode.NoWrap)
        lay.addWidget(self.log, 1)
        row = QHBoxLayout()
        row.addStretch(1)
        self.restart = QPushButton("Restartovat Dolphin")
        self.restart.setVisible(False)
        self.restart.clicked.connect(self.restart_dolphin)
        self.close_btn = QPushButton("Pracuji…")
        self.close_btn.setEnabled(False)
        self.close_btn.clicked.connect(self.accept)
        row.addWidget(self.restart)
        row.addWidget(self.close_btn)
        lay.addLayout(row)
        self.ok = False
        self.proc = QProcess(self)
        self.proc.setProcessChannelMode(QProcess.ProcessChannelMode.MergedChannels)
        self.proc.readyRead.connect(self.on_out)
        self.proc.finished.connect(self.on_done)
        self.proc.errorOccurred.connect(self.on_error)
        self.proc.start(cmd[0], cmd[1:])

    def reject(self):
        if self.proc.state() == QProcess.ProcessState.NotRunning:
            super().reject()                    # během instalace okno nejde zavřít

    def on_out(self):
        txt = ANSI.sub("", bytes(self.proc.readAll()).decode(errors="replace")).replace("\r", "\n")
        if txt.strip():
            self.log.appendPlainText(txt.rstrip("\n"))

    def on_error(self, err):
        if err == QProcess.ProcessError.FailedToStart:
            self.info.setText("Nepodařilo se spustit instalaci (chybí pkexec nebo bash).")
            self.close_btn.setEnabled(True)
            self.close_btn.setText("Zavřít")

    def on_done(self, code, _status):
        self.ctl._dolphin = (0.0, False)         # vynutí nové zjištění, jestli je plugin nainstalovaný
        self.close_btn.setEnabled(True)
        self.close_btn.setText("Zavřít")
        if code == 0:
            self.ok = True
            self.info.setText("Hotovo, plugin je nainstalovaný. Restartuj Dolphin, aby se ikony načetly.")
            self.restart.setVisible(True)
        elif code in (126, 127):
            self.info.setText("Instalace byla zrušena nebo nebylo uděleno oprávnění.")
        else:
            self.info.setText(f"Instalace selhala (kód {code}). Podrobnosti jsou ve výpisu níže.")

    def restart_dolphin(self):
        if not (shutil.which("kquitapp6") and shutil.which("dolphin")):
            self.info.setText("Dolphin zavři a spusť ručně.")
            return
        subprocess.run(["kquitapp6", "dolphin"], capture_output=True)
        QTimer.singleShot(1200, lambda: subprocess.Popen(["dolphin"], start_new_session=True,
                                                         stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL))
        self.restart.setEnabled(False)
        self.info.setText("Dolphin se restartuje…")


# ---------------------------------------------------------------- výběr složek
class FoldersDialog(QDialog):
    PH = "__placeholder__"

    def __init__(self, ctl, parent=None):
        super().__init__(parent)
        self.ctl, self.tasks, self.loaded_parents, self.closed = ctl, [], set(), False
        self.old = [e.strip("/") for e in ctl.cfg["exclude"]]
        self.setWindowTitle("Výběr složek")
        self.resize(480, 560)
        lay = QVBoxLayout(self)
        lay.setContentsMargins(20, 18, 20, 18)
        lay.setSpacing(12)
        lay.addWidget(label("Které složky se mají synchronizovat", "h2"))
        lay.addWidget(label("Odškrtnuté složky se nebudou stahovat ani nahrávat. Podsložky se načtou po rozbalení.",
                            "muted", True))
        self.tree = QTreeWidget()
        self.tree.setHeaderHidden(True)
        self.tree.itemExpanded.connect(self.on_expand)
        self.tree.itemChanged.connect(self.on_changed)
        lay.addWidget(self.tree, 1)
        self.msg = label(_p("Načítám složky z OneDrive…"), "muted")
        lay.addWidget(self.msg)
        row = QHBoxLayout()
        row.addStretch(1)
        cancel = QPushButton("Zrušit")
        cancel.clicked.connect(self.reject)
        ok = QPushButton("Uložit")
        ok.setObjectName("primary")
        ok.clicked.connect(self.accept)
        row.addWidget(cancel)
        row.addWidget(ok)
        lay.addLayout(row)
        self.load(None, "")

    def excluded(self, path):
        p = path.lower()
        return any(p == e.lower() or p.startswith(e.lower() + "/") for e in self.old)

    def load(self, parent_item, rel):
        g = make_backend(self.ctl.cfg, self.ctl.auth)        # vlastní spojení: funguje i při pozastavené synchronizaci
        t = Task(lambda: g.child_folders(rel), self)
        t.result.connect(lambda names, err, pi=parent_item, r=rel: self.loaded(pi, r, names, err))
        self.tasks.append(t)
        t.start()

    def done(self, r):
        self.closed = True
        super().done(r)

    def loaded(self, pi, rel, names, err):
        if self.closed:
            return
        if err:
            self.msg.setText("Složky se nepodařilo načíst: " + err)
            return
        self.msg.setText("")
        self.loaded_parents.add(rel)
        self.tree.blockSignals(True)
        for n in names:
            path = f"{rel}/{n}".strip("/")
            it = QTreeWidgetItem([n])
            it.setData(0, Qt.ItemDataRole.UserRole, path)
            it.setIcon(0, icon("folder", "warn", 18))
            it.setFlags(it.flags() | Qt.ItemFlag.ItemIsUserCheckable)
            it.setCheckState(0, Qt.CheckState.Unchecked if self.excluded(path) else Qt.CheckState.Checked)
            ph = QTreeWidgetItem([""])
            ph.setData(0, Qt.ItemDataRole.UserRole, self.PH)
            it.addChild(ph)
            (pi.addChild if pi else self.tree.addTopLevelItem)(it)
            if pi is not None and pi.checkState(0) == Qt.CheckState.Unchecked:
                it.setCheckState(0, Qt.CheckState.Unchecked)
                it.setFlags(it.flags() & ~Qt.ItemFlag.ItemIsEnabled)
        if pi is not None and pi.childCount() and pi.child(0).data(0, Qt.ItemDataRole.UserRole) == self.PH:
            pi.removeChild(pi.child(0))
        self.tree.blockSignals(False)

    def on_expand(self, it):
        if it.childCount() == 1 and it.child(0).data(0, Qt.ItemDataRole.UserRole) == self.PH:
            self.load(it, it.data(0, Qt.ItemDataRole.UserRole))

    def on_changed(self, it, _col):
        off = it.checkState(0) == Qt.CheckState.Unchecked
        self.tree.blockSignals(True)
        for k in range(it.childCount()):
            ch = it.child(k)
            fl = ch.flags()
            ch.setFlags(fl & ~Qt.ItemFlag.ItemIsEnabled if off else fl | Qt.ItemFlag.ItemIsEnabled)
        self.tree.blockSignals(False)

    def result_excludes(self):
        out = []

        def walk(it):
            path = it.data(0, Qt.ItemDataRole.UserRole)
            if path == self.PH:
                return
            if it.checkState(0) == Qt.CheckState.Unchecked:
                out.append(path)
                return
            for k in range(it.childCount()):
                walk(it.child(k))
        for k in range(self.tree.topLevelItemCount()):
            walk(self.tree.topLevelItem(k))
        keep = [e for e in self.old if e.rpartition("/")[0] not in self.loaded_parents]   # nenačtené části beze změny
        return sorted(set(out + keep))


# ---------------------------------------------------------------- Nastavení
def setting_row(title, subtitle, widget):
    w = QWidget()
    lay = QHBoxLayout(w)
    lay.setContentsMargins(0, 8, 0, 8)
    lay.setSpacing(16)
    box = QVBoxLayout()
    box.setSpacing(2)
    box.addWidget(label(title))
    if subtitle:
        box.addWidget(label(subtitle, "small", True))
    lay.addLayout(box, 1)
    lay.addWidget(widget, 0, Qt.AlignmentFlag.AlignVCenter)
    return w


class SettingsPage(Page):
    title = "Nastavení"

    def __init__(self, ctl):
        super().__init__()
        self.ctl = ctl
        cfg = ctl.cfg
        outer = QVBoxLayout(self)
        outer.setContentsMargins(0, 0, 0, 0)
        inner = QWidget()
        inner.setObjectName("page")
        lay = QVBoxLayout(inner)
        lay.setContentsMargins(30, 26, 30, 26)
        lay.setSpacing(16)
        outer.addWidget(scroll_wrap(inner))
        lay.addLayout(page_header("Nastavení", "Změny se použijí okamžitě"))

        def section(title, rows):
            c = Card()
            c.lay.setSpacing(0)
            h = label(title, "h2")
            h.setContentsMargins(0, 0, 0, 6)
            c.lay.addWidget(h)
            for k, r in enumerate(rows):
                if k:
                    c.lay.addWidget(hline())
                c.lay.addWidget(r)
            lay.addWidget(c)

        # účet
        acct_default = "Účet pCloud" if PNAME == "pCloud" else "Microsoft účet"
        self.acct_lb = label(ctl.account or acct_default, "h2")
        out = QPushButton("Odhlásit")
        out.setObjectName("danger")
        out.clicked.connect(self.logout)
        row = QWidget()
        rl = QHBoxLayout(row)
        rl.setContentsMargins(0, 8, 0, 8)
        rl.addWidget(RoundIcon("user", "accent", 44))
        box = QVBoxLayout()
        box.setSpacing(1)
        box.addWidget(self.acct_lb)
        box.addWidget(label("pCloud" if PNAME == "pCloud" else "Microsoft OneDrive", "small"))
        rl.addLayout(box, 1)
        rl.addWidget(out)
        section("Účet", [row])
        ctl.account_changed.connect(lambda n: self.acct_lb.setText(n or acct_default))

        # synchronizace
        self.dir_lb = ElideLabel(str(cfg.root), "muted", Qt.TextElideMode.ElideMiddle)
        self.dir_lb.setAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
        chg = QPushButton("Změnit…")
        chg.clicked.connect(self.change_dir)
        dir_w = QWidget()
        dl = QHBoxLayout(dir_w)
        dl.setContentsMargins(0, 0, 0, 0)
        dl.setSpacing(12)
        dl.addWidget(self.dir_lb, 1)
        dl.addWidget(chg)
        dir_w.setMinimumWidth(400)
        sel = QPushButton("Vybrat složky…")
        sel.clicked.connect(self.pick_folders)
        self.interval = QSpinBox()
        self.interval.setRange(15, 3600)
        self.interval.setSuffix(" s")
        self.interval.setValue(int(cfg["interval"]))
        self.interval.editingFinished.connect(lambda: self.set("interval", self.interval.value(), wake=True))
        self.t_real = Toggle(bool(cfg["realtime"]))
        self.t_real.toggled.connect(lambda v: self.set("realtime", v))
        self.par = QSpinBox()
        self.par.setRange(1, 8)
        self.par.setValue(int(cfg["max_parallel"]))
        self.par.editingFinished.connect(lambda: self.set("max_parallel", self.par.value()))
        self.lim_d, self.lim_u = QSpinBox(), QSpinBox()
        for sp, key in ((self.lim_d, "limit_down"), (self.lim_u, "limit_up")):
            sp.setRange(0, 1_000_000)
            sp.setSingleStep(100)
            sp.setSuffix(" kB/s")
            sp.setSpecialValueText("Bez omezení")
            sp.setMinimumWidth(130)
            sp.setValue(int(cfg[key]))
            sp.editingFinished.connect(lambda sp=sp, key=key: self.set(key, sp.value()))
        rs = QPushButton("Spustit")
        rs.clicked.connect(self.rescan)
        section("Synchronizace", [
            setting_row(_p("Složka OneDrive"), "Sem se soubory stahují a odtud se nahrávají.", dir_w),
            setting_row("Vybrané složky", _p("Zvol, které složky z OneDrive chceš mít v počítači."), sel),
            setting_row("Kontrola serveru", _p("Jak často se zjišťují změny na OneDrive."), self.interval),
            setting_row("Okamžitá synchronizace", "Změny v počítači se odešlou do pár sekund.", self.t_real),
            setting_row("Souběžné přenosy", "Kolik souborů se přenáší najednou (1 = postupně).", self.par),
            setting_row("Omezení stahování", "Nejvyšší rychlost stahování pro všechny přenosy dohromady.", self.lim_d),
            setting_row("Omezení nahrávání", "Nejvyšší rychlost nahrávání pro všechny přenosy dohromady.", self.lim_u),
            setting_row("Znovu zkontrolovat všechny soubory", _p("Projde se celý OneDrive i složka v počítači. Nic se nemaže."), rs)])

        # systém
        self.t_auto = Toggle(ctl.autostart_enabled())
        self.t_auto.toggled.connect(ctl.set_autostart)
        self.t_notif = Toggle(bool(cfg["notifications"]))
        self.t_notif.toggled.connect(lambda v: self.set("notifications", v))
        self.theme = QComboBox()
        for key, name in W.THEME_NAMES.items():
            self.theme.addItem(name, key)
        self.theme.setCurrentIndex(max(0, self.theme.findData(cfg["theme"])))
        self.theme.currentIndexChanged.connect(lambda i: ctl.set_theme(self.theme.itemData(i)))
        self.loglvl = QComboBox()
        self.loglvl.addItems(["Informace", "Ladění (podrobné)"])
        self.loglvl.setCurrentIndex(1 if cfg["log_level"] == "DEBUG" else 0)
        self.loglvl.currentIndexChanged.connect(lambda i: ctl.set_log_level("DEBUG" if i else "INFO"))
        import sys as _sys
        self.dolphin_lb = label("", "small")
        self.dolphin_lb.setAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
        self.dolphin_btn = QPushButton("Instalovat plugin")
        self.dolphin_btn.clicked.connect(self.install_plugin)
        self.dolphin_w = QWidget()
        dv = QVBoxLayout(self.dolphin_w)
        dv.setContentsMargins(0, 0, 0, 0)
        dv.setSpacing(6)
        dv.addWidget(self.dolphin_lb)
        dv.addWidget(self.dolphin_btn, 0, Qt.AlignmentFlag.AlignRight)
        self.refresh_dolphin()
        sys_rows = [
            setting_row("Spouštět po přihlášení do systému", "Aplikace se spustí minimalizovaná do lišty.", self.t_auto),
            setting_row("Upozornění", "Oznámení o konfliktech a chybách.", self.t_notif),
            setting_row("Vzhled", "Stejné motivy jako v AudioForge a NewsForge.", self.theme),
            setting_row("Podrobnost logu v souboru", "V okně Logy je vždy vidět vše.", self.loglvl)]
        if _sys.platform.startswith("linux"):
            sys_rows.append(setting_row("Integrace s Dolphinem (KDE)",
                                        "Volitelný plugin pro overlay ikony. Menu „Sdílený odkaz“ funguje i bez něj.",
                                        self.dolphin_w))
        if _sys.platform.startswith("win"):
            menu_on, overlay_on = explorer_status()
            st = label(("menu: ano" if menu_on else "menu: ne") + " · " + ("overlay ikony: ano" if overlay_on else "overlay ikony: ne"), "small")
            st.setAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
            sys_rows.append(setting_row("Integrace s Průzkumníkem",
                                        "Menu pravého tlačítka (sdílený odkaz) a overlay ikony stavu. Instalují se spolu s "
                                        "aplikací; chybějící část doinstaluješ spuštěním instalátoru znovu.", st))
        section("Systém", sys_rows)

        # pokročilé
        self.cid = QLineEdit(cfg["client_id"])
        self.cid.setPlaceholderText("výchozí")
        self.cid.setMinimumWidth(260)
        self.cid.editingFinished.connect(lambda: self.set("client_id", self.cid.text().strip()))
        cfgb = QPushButton("Otevřít")
        cfgb.clicked.connect(ctl.open_config_dir)
        section("Pokročilé", ([] if PNAME == "pCloud" else [
            setting_row("Vlastní Client ID", "Jen pokud máš vlastní registraci aplikace v Microsoft Entra.", self.cid)]) + [
            setting_row("Složka s nastavením a logy", str(cfg.dir), cfgb),
            setting_row(f"{APP} {VERSION}", f"Samostatný klient {PNAME} pro Linux a Windows.", label(""))])
        lay.addStretch(1)
        for w in inner.findChildren(QWidget):
            if isinstance(w, (QSpinBox, QComboBox)):        # kolečko myši posouvá stránku, nemění hodnoty
                w.setFocusPolicy(Qt.FocusPolicy.StrongFocus)
                w.installEventFilter(self)

    def eventFilter(self, obj, ev):
        if ev.type() == ev.Type.Wheel and not obj.hasFocus():
            ev.ignore()
            return True
        return super().eventFilter(obj, ev)

    def set(self, key, value, wake=False):
        self.ctl.cfg[key] = value
        if key in ("limit_down", "limit_up") and self.ctl.worker.engine is not None:
            self.ctl.worker.engine.apply_limits()           # omezení platí hned i uprostřed synchronizace
        if key == "realtime":
            self.ctl.realtime_changed.emit()
        if wake:
            self.ctl.worker.wake()

    def change_dir(self):
        d = QFileDialog.getExistingDirectory(self, _p("Vyber složku pro OneDrive"), str(self.ctl.cfg.root))
        if not d or Path(d) == self.ctl.cfg.root:
            return
        if QMessageBox.question(self, APP, f"Soubory se budou synchronizovat do:\n{d}\n\nSpustí se nová kontrola. Pokračovat?") \
                != QMessageBox.StandardButton.Yes:
            return
        self.dir_lb.setText(d)
        self.ctl.request_reset({"sync_dir": d})

    def pick_folders(self):
        dlg = FoldersDialog(self.ctl, self)
        if dlg.exec():
            new = dlg.result_excludes()
            if sorted(new) != sorted(self.ctl.cfg["exclude"]):
                self.ctl.request_reset({"exclude": new})

    def rescan(self):
        self.ctl.request_reset()

    def refresh_dolphin(self):
        self.ctl._dolphin = (0.0, False)
        on = self.ctl.dolphin_active()
        self.dolphin_lb.setText("Plugin nalezen – overlay ikony jsou aktivní" if on
                                else "Plugin nenainstalován – aplikace funguje i bez něj")
        self.dolphin_btn.setText("Přeinstalovat plugin" if on else "Instalovat plugin")
        self.dolphin_btn.setObjectName("" if on else "primary")
        self.dolphin_btn.style().unpolish(self.dolphin_btn)
        self.dolphin_btn.style().polish(self.dolphin_btn)

    def install_plugin(self):
        cmd, err = plugin_install_command()
        if not cmd:
            QMessageBox.warning(self, APP, err)
            return
        if QMessageBox.question(
                self, APP, "Plugin se přeloží ze zdrojových kódů a nainstaluje do systému.\n\n"
                           "Stáhnou se vývojové balíčky (cmake, KDE Frameworks) a budeš vyzván k zadání hesla správce.\n\n"
                           "Pokračovat?") != QMessageBox.StandardButton.Yes:
            return
        PluginInstallDialog(self.ctl, cmd, self).exec()
        self.refresh_dolphin()

    def logout(self):
        if QMessageBox.question(self, APP, "Odhlásit účet? Soubory v počítači zůstanou.") == QMessageBox.StandardButton.Yes:
            self.ctl.logout()


# ---------------------------------------------------------------- úvodní přihlášení
class LoginPage(Page):
    def __init__(self, ctl):
        super().__init__()
        self.wait_btn, self.wait_text = None, ""
        self.ctl = ctl
        outer = QVBoxLayout(self)
        outer.addStretch(1)
        row = QHBoxLayout()
        row.addStretch(1)
        card = Card()
        card.setFixedWidth(470)
        card.lay.setContentsMargins(34, 32, 34, 30)
        card.lay.setSpacing(14)
        logo = label()
        logo.setPixmap(W.svg_pixmap(W.app_svg(), 84))
        card.lay.addWidget(logo, 0, Qt.AlignmentFlag.AlignHCenter)
        self.pcloud = PNAME == "pCloud"
        t = label(APP, "h1")
        t.setAlignment(Qt.AlignmentFlag.AlignHCenter)
        card.lay.addWidget(t)
        d = label("Přihlas se e-mailem a heslem k pCloudu. Heslo se pošle jen serveru pCloudu, "
                  "aplikace si uloží pouze přístupový token." if self.pcloud else
                  "Přihlas se svým Microsoft účtem. Přihlašovací stránka Microsoftu se otevře v prohlížeči, "
                  "heslo aplikace nikdy nevidí.", "muted", True)
        d.setAlignment(Qt.AlignmentFlag.AlignHCenter)
        card.lay.addWidget(d)
        self.email = QLineEdit()
        self.email.setPlaceholderText("E-mail")
        self.passw = QLineEdit()
        self.passw.setPlaceholderText("Heslo")
        self.passw.setEchoMode(QLineEdit.EchoMode.Password)
        for w in (self.email, self.passw):
            w.setMinimumHeight(38)
            w.setVisible(self.pcloud)
            w.returnPressed.connect(self.login)
            card.lay.addWidget(w)
        self.code = QLineEdit()
        self.code.setPlaceholderText("Kód z ověřovací aplikace (dvoufázové ověření)")
        self.code.setMinimumHeight(38)
        self.code.setVisible(False)
        self.code.returnPressed.connect(self.login)
        card.lay.addWidget(self.code)
        self.btn = QPushButton("Přihlásit se" if self.pcloud else "Přihlásit se k Microsoft účtu")
        self.btn.setObjectName("primary")
        self.btn.setMinimumHeight(42)
        self.btn.clicked.connect(self.login)
        card.lay.addWidget(self.btn)
        self.msg = label("", "muted", True)
        self.msg.setAlignment(Qt.AlignmentFlag.AlignHCenter)
        card.lay.addWidget(self.msg)
        card.lay.addWidget(hline())
        frow = QHBoxLayout()
        self.folder = ElideLabel(f"Složka: {ctl.cfg.root}", "small", Qt.TextElideMode.ElideMiddle)
        frow.addWidget(self.folder, 1)
        chg = QPushButton("Změnit")
        chg.setObjectName("ghost")
        chg.clicked.connect(self.change_folder)
        frow.addWidget(chg)
        card.lay.addLayout(frow)
        self.adv_btn = QPushButton("Pokročilé: vlastní registrace aplikace")
        self.adv_btn.setObjectName("ghost")
        self.adv_btn.clicked.connect(lambda: self.cid.setVisible(not self.cid.isVisible()))
        if self.pcloud:
            self.adv_btn.setText("Pokročilé: vlastní ID aplikace pCloudu (OAuth)")
        card.lay.addWidget(self.adv_btn)
        self.cid = QLineEdit(ctl.cfg.data.get("pcloud_client_id", "") if self.pcloud else ctl.cfg["client_id"])
        self.cid.setPlaceholderText("ID aplikace z pCloud My Apps (Redirect URI: http://localhost:53682/)" if self.pcloud
                                    else "ID aplikace (GUID) – přihlášení proběhne v prohlížeči")
        self.cid.setVisible(bool(self.cid.text()))
        card.lay.addWidget(self.cid)
        self.web_btn = QPushButton("Přihlásit přes web pCloudu")
        self.web_btn.setMinimumHeight(40)
        self.web_btn.setVisible(self.pcloud)
        self.web_btn.clicked.connect(self.login_web)
        card.lay.addWidget(self.web_btn)
        row.addWidget(card)
        row.addStretch(1)
        outer.addLayout(row)
        outer.addStretch(2)

    def change_folder(self):
        d = QFileDialog.getExistingDirectory(self, _p("Vyber složku pro OneDrive"), str(self.ctl.cfg.root))
        if d:
            self.ctl.request_reset({"sync_dir": d})
            self.folder.setText(f"Složka: {d}")

    def waiting(self, button):
        """Čeká se na prohlížeč: tlačítko přihlášení zruší, druhé přihlášení zároveň spustit nejde."""
        self.wait_btn, self.wait_text = button, button.text()
        for b in (self.btn, self.web_btn):
            b.setEnabled(b is button)
        button.setText("Zrušit přihlášení")
        self.msg.setText("Dokonči přihlášení v prohlížeči…")

    def login(self):
        if self.wait_btn is not None:
            self.ctl.cancel_login()
            return
        if not self.btn.isEnabled():                        # Enter v poli během ověřování hesla
            return
        if self.pcloud:
            if not self.email.text().strip() or not self.passw.text():
                self.msg.setText("Zadej e-mail i heslo.")
                return
            self.msg.setText("")
            self.btn.setEnabled(False)
            self.web_btn.setEnabled(False)
            self.ctl.login_pcloud(self.email.text().strip(), self.passw.text(), self.done, self.code.text().strip())
            return
        cid = self.cid.text().strip()
        if cid and not re.fullmatch(r"[0-9a-fA-F-]{36}", cid):
            self.msg.setText("ID aplikace má tvar GUID (36 znaků).")
            return
        self.waiting(self.btn)
        self.ctl.login(cid, self.parent_window(), self.done)

    def login_web(self):
        if self.wait_btn is not None:
            self.ctl.cancel_login()
            return
        self.waiting(self.web_btn)
        self.ctl.login_pcloud_web(self.cid.text().strip() if self.cid.isVisible() else "", self.window(), self.done)

    def parent_window(self):
        return self.window()

    def done(self, ok, text):
        if self.wait_btn is not None:
            self.wait_btn.setText(self.wait_text)
            self.wait_btn = None
        self.btn.setEnabled(True)
        self.web_btn.setEnabled(True)
        if not ok and getattr(self.ctl.auth, "need_code", False):
            self.code.setVisible(True)
            self.code.setFocus()
            self.code.clear()
        if ok:
            self.passw.clear()
            self.code.clear()
        self.msg.setText("" if ok else text)


# ---------------------------------------------------------------- hlavní okno
class NavButton(QPushButton):
    def __init__(self, ic, text):
        super().__init__("  " + text)
        self.ic = ic
        self.setObjectName("nav")
        self.setCheckable(True)
        self.setIconSize(QSize(25, 25))
        self.setMinimumHeight(40)
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        W.BUS.changed.connect(self.paint_icon)
        self.paint_icon()

    def paint_icon(self):
        self.setIcon(W.tile_icon(self.ic, W.service_colors() if self.ic == "home" else W.tile_colors(self.ic)))


class Shell(QWidget):
    def __init__(self, ctl):
        super().__init__()
        self.setObjectName("root")
        self.setAttribute(Qt.WidgetAttribute.WA_StyledBackground, True)
        self.ctl = ctl
        lay = QHBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(0)
        side = QWidget()
        side.setObjectName("sidebar")
        side.setFixedWidth(212)
        sl = QVBoxLayout(side)
        sl.setContentsMargins(13, 18, 13, 12)
        sl.setSpacing(3)
        brand = QHBoxLayout()
        brand.setContentsMargins(0, 0, 0, 14)
        brand.setSpacing(9)
        logo = label()
        logo.setPixmap(W.svg_pixmap(W.app_svg(), 38))
        brand.addWidget(logo)
        bx = QVBoxLayout()
        bx.setSpacing(0)
        bx.addWidget(label(APP, "brand"))
        bx.addWidget(label("synchronizace souborů", "small"))
        brand.addLayout(bx, 1)
        sl.addLayout(brand)
        self.pages = QStackedWidget()
        self.p_dash = DashboardPage(ctl, self.show_page)
        self.p_act = ActivityPage(ctl)
        self.p_conf = ConflictsPage(ctl)
        self.p_hist = HistoryPage(ctl)
        self.p_log = LogsPage(ctl)
        self.p_set = SettingsPage(ctl)
        self.nav = []
        for ic, text, pg in (("home", "Přehled", self.p_dash), ("activity", "Průběh", self.p_act),
                             ("warn", "Konflikty", self.p_conf), ("history", "Historie", self.p_hist),
                             ("log", "Logy", self.p_log), ("settings", "Nastavení", self.p_set)):
            b = NavButton(ic, text)
            k = len(self.nav)
            if pg is self.p_set:
                sl.addStretch(1)
            b.clicked.connect(lambda _c, kk=k: self.show_page(kk))
            sl.addWidget(b)
            self.nav.append(b)
            self.pages.addWidget(pg)
        st = QHBoxLayout()
        st.setContentsMargins(4, 8, 0, 0)
        self.dot = Dot("muted")
        self.st_lb = ElideLabel("", "small", Qt.TextElideMode.ElideRight)
        st.addWidget(self.dot)
        st.addWidget(self.st_lb, 1)
        sl.addLayout(st)
        sl.addWidget(label(f"v{VERSION}", "small"))
        lay.addWidget(side)
        lay.addWidget(self.pages, 1)
        ctl.state_changed.connect(self.on_state)
        ctl.conflicts_changed.connect(self.on_conflicts)
        self.on_state(ctl.state)
        self.on_conflicts(ctl.conflicts_count)
        self.show_page(0)
        for k in range(len(self.nav)):
            QShortcut(QKeySequence(f"Ctrl+{k + 1}"), self).activated.connect(lambda kk=k: self.show_page(kk))
        QShortcut(QKeySequence("F5"), self).activated.connect(ctl.sync_now)

    def on_conflicts(self, n):
        self.nav[PG_CONF].setText("  Konflikty" + (f" ({n})" if n else ""))

    def on_state(self, s):
        self.dot.set_key(W.STATE_COLOR.get(s, "muted"))
        self.st_lb.setText(TEXTS.get(s, s))

    def show_page(self, k):
        for i, b in enumerate(self.nav):
            b.setChecked(i == k)
        self.pages.setCurrentIndex(k)
        pg = self.pages.widget(k)
        if hasattr(pg, "on_show"):
            pg.on_show()


class MainWindow(QMainWindow):
    def __init__(self, ctl):
        super().__init__()
        self.ctl = ctl
        self.setWindowTitle(APP)
        self.setWindowIcon(W.app_icon())
        self.resize(1180, 800)
        self.setMinimumSize(960, 620)
        self.stack = QStackedWidget()
        self.setCentralWidget(self.stack)
        self.login = LoginPage(ctl)
        self.login.setObjectName("root")
        self.login.setAttribute(Qt.WidgetAttribute.WA_StyledBackground, True)
        self.shell = Shell(ctl)
        self.stack.addWidget(self.login)
        self.stack.addWidget(self.shell)
        self.refresh_page()
        ctl.auth_changed.connect(self.refresh_page)

    def refresh_page(self):
        self.stack.setCurrentIndex(1 if self.ctl.auth.logged_in() else 0)

    def closeEvent(self, e):
        e.ignore()
        self.hide()
