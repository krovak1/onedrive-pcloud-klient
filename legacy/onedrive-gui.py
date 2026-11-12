#!/usr/bin/env python3
"""OneDrive Klient – PyQt6 GUI + tray nad enginem abraunegg/onedrive."""
import json
import os
import re
import shutil
import signal
import subprocess
import sys
import time
from pathlib import Path

from PyQt6.QtCore import (QProcess, QRectF, Qt, QTimer, QUrl,
                          pyqtSignal)
from PyQt6.QtNetwork import QLocalServer, QLocalSocket
from PyQt6.QtGui import (QAction, QColor, QDesktopServices, QIcon, QPainter,
                         QPainterPath, QPen, QPixmap)
from PyQt6.QtWidgets import (QApplication, QCheckBox, QDialog, QFileDialog,
                             QHBoxLayout, QLabel, QLineEdit, QListWidget,
                             QMenu, QMessageBox, QPlainTextEdit, QPushButton,
                             QSystemTrayIcon, QTabWidget, QVBoxLayout, QWidget)

APP = "OneDrive Klient"
BIN = shutil.which("onedrive")
CONF = Path(os.environ.get("XDG_CONFIG_HOME", Path.home() / ".config")) / "onedrive"
CONF_FILE = CONF / "config"
SYNC_LIST = CONF / "sync_list"
TOKEN = CONF / "refresh_token"
AUTOSTART = Path.home() / ".config/autostart/onedrive-gui.desktop"

COLORS = {"idle": "#2ea043", "syncing": "#388bfd", "paused": "#8b949e",
          "error": "#f85149", "noauth": "#d29922"}
TEXTS = {"idle": "Vše je synchronizováno", "syncing": "Synchronizuje se…",
         "paused": "Synchronizace pozastavena", "error": "Chyba synchronizace",
         "noauth": "Nepřihlášeno"}

STYLE = """
QWidget { background:#1b1f24; color:#e6edf3; font-size:13px; }
QTabWidget::pane { border:1px solid #30363d; }
QTabBar::tab { background:#21262d; padding:8px 16px; }
QTabBar::tab:selected { background:#2b88d8; }
QPushButton { background:#2b88d8; border:none; padding:7px 14px; border-radius:5px; }
QPushButton:hover { background:#4599e6; }
QPushButton[flat="true"] { background:#30363d; }
QLineEdit, QPlainTextEdit, QListWidget { background:#0d1117; border:1px solid #30363d; border-radius:4px; padding:4px; }
QMenu { background:#21262d; border:1px solid #30363d; }
QMenu::item:selected { background:#2b88d8; }
"""

STATE_DIR = Path(os.environ.get("XDG_RUNTIME_DIR", "/tmp")) / "onedrive-gui"
STATE_FILE = STATE_DIR / "state.json"

_icons = {}


def make_icon(state):
    if state in _icons:
        return _icons[state]
    pm = QPixmap(64, 64)
    pm.fill(Qt.GlobalColor.transparent)
    p = QPainter(pm)
    p.setRenderHint(QPainter.RenderHint.Antialiasing)
    cloud = QPainterPath()
    cloud.addEllipse(4, 24, 28, 28)
    cloud.addEllipse(18, 10, 32, 32)
    cloud.addEllipse(34, 22, 26, 28)
    cloud.addRoundedRect(16, 30, 34, 22, 11, 11)
    p.fillPath(cloud, QColor("#2b88d8"))
    p.setBrush(QColor(COLORS.get(state, "#8b949e")))
    p.setPen(QPen(QColor("#1b1f24"), 3))
    p.drawEllipse(36, 36, 26, 26)
    pen = QPen(QColor("white"), 3.5)
    pen.setCapStyle(Qt.PenCapStyle.RoundCap)
    p.setPen(pen)
    p.setBrush(Qt.BrushStyle.NoBrush)
    if state == "idle":
        p.drawLine(43, 49, 47, 53)
        p.drawLine(47, 53, 55, 44)
    elif state == "syncing":
        p.drawArc(QRectF(42, 42, 14, 14), 30 * 16, 270 * 16)
    elif state in ("paused", "stopped"):
        p.drawLine(45, 43, 45, 55)
        p.drawLine(53, 43, 53, 55)
    else:
        p.drawLine(49, 42, 49, 51)
        p.drawPoint(49, 56)
    p.end()
    _icons[state] = QIcon(pm)
    return _icons[state]


# ---------- konfigurace ----------
def read_conf():
    d = {}
    if CONF_FILE.exists():
        for line in CONF_FILE.read_text(errors="replace").splitlines():
            if "=" in line and not line.strip().startswith("#"):
                k, v = line.split("=", 1)
                d[k.strip()] = v.strip().strip('"')
    return d


def set_conf(key, value):
    CONF.mkdir(parents=True, exist_ok=True)
    lines = CONF_FILE.read_text().splitlines() if CONF_FILE.exists() else []
    new = f'{key} = "{value}"'
    for i, line in enumerate(lines):
        if line.split("=")[0].strip() == key and not line.strip().startswith("#"):
            lines[i] = new
            break
    else:
        lines.append(new)
    CONF_FILE.write_text("\n".join(lines) + "\n")


def sync_dir():
    return Path(read_conf().get("sync_dir", "~/OneDrive")).expanduser()


def extract_path(line):
    """Z řádku logu enginu vytáhne cestu souboru (best effort)."""
    m = re.match(r"(?i)^(uploading|downloading|deleting|creating|moving)\b(.*)$", line)
    if not m:
        return None
    rest = re.split(r"\s+\.\.\.", m.group(2))[0]
    if m.group(1).lower() == "moving" and " to " in rest:
        rest = rest.split(" to ")[-1]
    rest = re.sub(r"(?i)^[\s:]*(?:(?:new|modified|differences of|local|remote|file|item|folder|"
                  r"directory|from onedrive|to onedrive|from|to)\b[\s:]*)+", "", rest)
    rest = rest.strip().strip("'\"")
    return rest or None


def to_abs(rel):
    if rel.startswith("/"):
        return rel
    if rel.startswith("./"):
        rel = rel[2:]
    return str(sync_dir() / rel)


def notify(msg):
    if shutil.which("notify-send"):
        subprocess.run(["notify-send", "-i", "folder-cloud", APP, msg])


def copy_text(text):
    for cmd in (["wl-copy"], ["xclip", "-selection", "clipboard"]):
        if shutil.which(cmd[0]):
            subprocess.run(cmd, input=text.encode())
            return
    app = QApplication(sys.argv)
    app.clipboard().setText(text)
    QTimer.singleShot(3000, app.quit)
    app.exec()


def file_action(mode, path):
    """Volá se z Dolphinu: --link (otevřít na webu) / --share (zkopírovat sdílený odkaz)."""
    if not BIN:
        notify("Chybí engine 'onedrive'")
        return 1
    try:
        rel = Path(path).resolve().relative_to(sync_dir().resolve())
    except ValueError:
        notify("Soubor není ve složce OneDrive")
        return 1
    flag = "--create-share-link" if mode == "--share" else "--get-file-link"
    try:
        r = subprocess.run([BIN, flag, str(rel)], capture_output=True, text=True, timeout=120)
    except subprocess.TimeoutExpired:
        notify("Vypršel čas při získávání odkazu")
        return 1
    m = re.search(r"https?://\S+", r.stdout + r.stderr)
    if not m:
        notify("Odkaz se nepodařilo získat (je soubor už nahraný?)")
        return 1
    if mode == "--link":
        subprocess.Popen(["xdg-open", m.group(0)])
    else:
        copy_text(m.group(0))
        notify("Sdílený odkaz zkopírován do schránky")
    return 0


# ---------- engine ----------
class Engine(QProcess):
    """Řídí `onedrive --monitor` a překládá jeho výstup na stavy."""

    state_changed = pyqtSignal(str)
    activity = pyqtSignal(str)

    def __init__(self):
        super().__init__()
        self.state = "paused"
        self.user_paused = False
        self.resync = False
        self.syncing = set()
        self.wtimer = QTimer(self)
        self.wtimer.setSingleShot(True)
        self.wtimer.setInterval(250)
        self.wtimer.timeout.connect(self.write_state)
        self.setProcessChannelMode(QProcess.ProcessChannelMode.MergedChannels)
        self.readyRead.connect(self._read)
        self.finished.connect(self._finished)

    def set_state(self, s):
        if s != self.state:
            self.state = s
            self.state_changed.emit(s)
            self.wtimer.start()

    def write_state(self):
        """Stav pro Dolphin overlay plugin (atomicky přepsaný JSON v $XDG_RUNTIME_DIR)."""
        try:
            STATE_DIR.mkdir(parents=True, exist_ok=True)
            data = {"root": str(sync_dir()), "state": self.state, "syncing": sorted(self.syncing)}
            tmp = STATE_FILE.with_suffix(".tmp")
            tmp.write_text(json.dumps(data))
            tmp.replace(STATE_FILE)
        except OSError:
            pass

    def running(self):
        return QProcess.state(self) != QProcess.ProcessState.NotRunning

    def start_sync(self):
        self.user_paused = False
        if not TOKEN.exists():
            self.set_state("noauth")
            return
        if self.running():
            return
        args = ["--monitor", "--verbose"]
        if self.resync:
            args += ["--resync", "--resync-auth"]
            self.resync = False
        self.start(BIN, args)
        self.set_state("syncing")

    def pause(self):
        self.user_paused = True
        if self.running():
            self.terminate()
            self.waitForFinished(3000)
        self.set_state("paused")

    def restart(self):
        if self.running():
            self.terminate()
            self.waitForFinished(3000)
        self.start_sync()

    def sync_now(self):
        if self.running():
            os.kill(self.processId(), signal.SIGUSR1)
            self.set_state("syncing")

    def _read(self):
        text = bytes(self.readAll()).decode(errors="replace")
        for line in text.splitlines():
            line = line.strip()
            if not line:
                continue
            low = line.lower()
            rel = extract_path(line)
            if rel:
                full = to_abs(rel)
                if re.search(r"(?i)\bdone\b\.?\s*$", line):
                    self.syncing.discard(full)
                else:
                    self.syncing.add(full)
                self.wtimer.start()
            if "sync with" in low and "complete" in low:
                self.syncing.clear()
                self.set_state("idle")
                self.wtimer.start()
            elif low.startswith(("uploading", "downloading", "deleting", "moving",
                                 "creating", "starting a sync", "downloading file",
                                 "uploading file", "syncing changes")):
                self.set_state("syncing")
                self.activity.emit(line)
            elif "error" in low or "authorisation" in low or "authorization" in low:
                self.set_state("error")
                self.activity.emit("⚠ " + line)

    def _finished(self):
        if self.user_paused:
            return
        self.set_state("error" if self.exitCode() else "paused")
        self.activity.emit(f"Engine skončil (kód {self.exitCode()})")


# ---------- přihlášení ----------
AUTH_URL = ("https://login.microsoftonline.com/common/oauth2/v2.0/authorize?"
            "client_id=d50ca740-c83f-4d1b-b616-12c519384f0c&"
            "scope=Files.ReadWrite%20Files.ReadWrite.All%20Sites.ReadWrite.All%20offline_access&"
            "response_type=code&prompt=login&"
            "redirect_uri=https://login.microsoftonline.com/common/oauth2/nativeclient")


try:
    from PyQt6.QtWebEngineCore import QWebEnginePage, QWebEngineProfile
    from PyQt6.QtWebEngineWidgets import QWebEngineView
    HAVE_WEB = True
except ImportError:
    HAVE_WEB = False

if HAVE_WEB:
    class AuthPage(QWebEnginePage):
        """Zachytí přesměrování na nativeclient dřív, než ho Microsoft pošle na /wrongplace."""
        captured = pyqtSignal(str)

        def acceptNavigationRequest(self, url, nav_type, is_main_frame):
            s = url.toString()
            if "/oauth2/nativeclient" in s:
                self.captured.emit(s)
                return False
            return super().acceptNavigationRequest(url, nav_type, is_main_frame)


class AuthDialog(QDialog):
    """Přihlášení: vestavěný prohlížeč zachytí kód sám; bez QtWebEngine ruční vložení adresy."""

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setWindowTitle("Přihlášení k OneDrive")
        self.resize(560, 360)
        rt = Path(os.environ.get("XDG_RUNTIME_DIR", "/tmp"))
        self.url_f, self.resp_f = rt / "od-auth-url", rt / "od-auth-resp"
        for f in (self.url_f, self.resp_f):
            f.unlink(missing_ok=True)
        self.opened = self.via_files = self.confirmed = self.got_code = False
        self.cur_url = AUTH_URL
        self.ticks = 0
        lay = QVBoxLayout(self)
        self.info = QLabel("Připravuji přihlášení…")
        self.info.setWordWrap(True)
        self.log = QPlainTextEdit()
        self.log.setReadOnly(True)
        self.log.setMaximumHeight(120)
        self.resp = QLineEdit()
        self.resp.setPlaceholderText("Sem vlož celou adresu z prohlížeče (…nativeclient?code=…)")
        self.resp.setEnabled(False)
        self.btn = QPushButton("Potvrdit")
        self.btn.setEnabled(False)
        self.btn.clicked.connect(self.confirm)
        self.again = QPushButton("Otevřít přihlašovací stránku znovu")
        self.again.setProperty("flat", True)
        self.again.setVisible(False)
        self.again.clicked.connect(lambda: QDesktopServices.openUrl(QUrl(self.cur_url)))
        self.view = None
        lay.addWidget(self.info)
        if HAVE_WEB:
            self.profile = QWebEngineProfile(self)  # bez názvu = soukromý profil, nic se neukládá
            self.page = AuthPage(self.profile, self)
            self.page.captured.connect(self.on_captured)
            self.view = QWebEngineView(self)
            self.view.setPage(self.page)
            lay.addWidget(self.view, 1)
            self.log.setMaximumHeight(70)
            self.resize(640, 780)
        else:
            for w in (self.again, self.resp, self.btn):
                lay.addWidget(w)
        lay.addWidget(self.log)
        CONF.mkdir(parents=True, exist_ok=True)
        self.proc = None
        self.spawn(["--auth-files", f"{self.url_f}:{self.resp_f}"])
        self.timer = QTimer(self)
        self.timer.timeout.connect(self.poll)
        self.timer.start(500)

    def spawn(self, args):
        if self.proc is not None:
            self.proc.blockSignals(True)
            self.proc.kill()
        p = QProcess(self)
        p.setProcessChannelMode(QProcess.ProcessChannelMode.MergedChannels)
        p.readyRead.connect(lambda: self.log.appendPlainText(
            bytes(p.readAll()).decode(errors="replace").rstrip()))
        p.finished.connect(lambda *_: self.on_finished(p))
        p.start(BIN, args)
        self.proc = p

    def open_url(self, url, via_files):
        self.opened, self.via_files, self.cur_url = True, via_files, url
        if self.view is not None:
            self.info.setText("Přihlas se k Microsoft účtu v okně níže. Zbytek proběhne automaticky.")
            self.view.load(QUrl(url))
            return
        QDesktopServices.openUrl(QUrl(url))
        self.info.setText("Otevřel se prohlížeč. Přihlas se k Microsoft účtu a povol přístup. "
                          "Skončíš na prázdné stránce – zkopíruj celou její adresu z adresního řádku "
                          "(do 3 sekund, nebo z historie prohlížeče) a vlož ji níže.")
        self.again.setVisible(True)
        self.resp.setEnabled(True)
        self.btn.setEnabled(True)

    def on_captured(self, url):
        if self.got_code:
            return
        if "code=" in url:
            self.got_code = True
            self.info.setText("Přihlášení zachyceno, ověřuji…")
            self.view.setVisible(False)
            self.resp.setText(url)
            self.confirm()
        else:
            m = re.search(r"error_description=([^&]+)", url)
            from urllib.parse import unquote_plus
            self.info.setText("Microsoft přihlášení odmítl: " + (unquote_plus(m.group(1)) if m else url[:200]))

    def poll(self):
        self.ticks += 1
        if TOKEN.exists():
            self.timer.stop()
            if self.proc is not None:
                self.proc.blockSignals(True)
                self.proc.kill()
            self.accept()
            return
        if not self.opened:
            if self.url_f.exists() and self.url_f.read_text().strip():
                self.open_url(self.url_f.read_text().strip(), True)
            elif self.ticks > 12 or self.proc.state() == QProcess.ProcessState.NotRunning:
                self.open_url(AUTH_URL, False)

    def confirm(self):
        text = self.resp.text().strip()
        if not text.startswith("http") or "code=" not in text:
            self.info.setText("Adresa musí začínat https:// a obsahovat 'code='. "
                              "Zkopíruj ji celou z adresního řádku po přihlášení.")
            return
        self.confirmed = True
        self.btn.setEnabled(False)
        self.info.setText("Ověřuji…")
        if self.via_files and self.proc.state() != QProcess.ProcessState.NotRunning:
            self.resp_f.write_text(text)
        else:
            self.spawn(["--auth-response", text])

    def on_finished(self, p):
        if p is not self.proc or TOKEN.exists():
            return
        if self.confirmed:
            self.confirmed = False
            self.btn.setEnabled(True)
            if self.view is not None:
                # kód je jednorázový: začni přihlášení znovu (záložní cesta přes --auth-response)
                self.got_code = False
                self.via_files = False
                self.cur_url = AUTH_URL
                self.view.setVisible(True)
                self.view.load(QUrl(AUTH_URL))
            self.info.setText("Přihlášení se nepodařilo (výpis enginu je níže). Přihlas se prosím znovu.")

    def done(self, r):
        self.timer.stop()
        if self.proc is not None:
            self.proc.blockSignals(True)
            self.proc.kill()
        if self.view is not None:
            self.view.deleteLater()
            self.page.destroyed.connect(self.profile.deleteLater)
            self.page.deleteLater()
        super().done(r)


# ---------- hlavní okno ----------
class Window(QWidget):
    def __init__(self, engine):
        super().__init__()
        self.engine = engine
        self.setWindowTitle(APP)
        self.resize(560, 520)
        tabs = QTabWidget()
        lay = QVBoxLayout(self)
        lay.addWidget(tabs)

        # přehled
        home = QWidget()
        h = QVBoxLayout(home)
        self.icon_lbl = QLabel()
        self.status = QLabel()
        self.status.setStyleSheet("font-size:18px; font-weight:bold;")
        top = QHBoxLayout()
        top.addWidget(self.icon_lbl)
        top.addWidget(self.status, 1)
        h.addLayout(top)
        row = QHBoxLayout()
        for text, fn in (("Otevřít složku", self.open_folder), ("OneDrive online", self.open_web),
                         ("Synchronizovat teď", engine.sync_now), ("Úložiště", self.quota)):
            b = QPushButton(text)
            b.clicked.connect(fn)
            row.addWidget(b)
        self.pause_btn = QPushButton("Pozastavit")
        self.pause_btn.setProperty("flat", True)
        self.pause_btn.clicked.connect(self.toggle_pause)
        row.addWidget(self.pause_btn)
        h.addLayout(row)
        self.login_btn = QPushButton("Přihlásit se k OneDrive")
        self.login_btn.clicked.connect(self.login)
        h.addWidget(self.login_btn)
        h.addWidget(QLabel("Poslední aktivita:"))
        self.log = QListWidget()
        h.addWidget(self.log, 1)
        tabs.addTab(home, "Přehled")

        # nastavení
        st = QWidget()
        s = QVBoxLayout(st)
        s.addWidget(QLabel("Synchronizovaná složka:"))
        r = QHBoxLayout()
        self.dir_edit = QLineEdit(str(sync_dir()))
        br = QPushButton("Procházet")
        br.clicked.connect(self.browse)
        r.addWidget(self.dir_edit, 1)
        r.addWidget(br)
        s.addLayout(r)
        s.addWidget(QLabel("Selektivní sync – jedna cesta na řádek (např. /Dokumenty). Prázdné = vše:"))
        self.list_edit = QPlainTextEdit(SYNC_LIST.read_text() if SYNC_LIST.exists() else "")
        s.addWidget(self.list_edit, 1)
        self.auto = QCheckBox("Spouštět po přihlášení do systému")
        self.auto.setChecked(AUTOSTART.exists())
        s.addWidget(self.auto)
        save = QPushButton("Uložit a použít")
        save.clicked.connect(self.save)
        out = QPushButton("Odhlásit účet")
        out.setProperty("flat", True)
        out.clicked.connect(self.logout)
        s.addWidget(save)
        s.addWidget(out)
        tabs.addTab(st, "Nastavení")

        engine.state_changed.connect(self.refresh)
        engine.activity.connect(self.add_log)
        self.refresh(engine.state)

    def refresh(self, state):
        self.icon_lbl.setPixmap(make_icon(state).pixmap(48, 48))
        self.status.setText(TEXTS.get(state, state))
        self.pause_btn.setText("Pokračovat" if self.engine.user_paused else "Pozastavit")
        self.login_btn.setVisible(state == "noauth")

    def add_log(self, text):
        self.log.insertItem(0, f"{time.strftime('%H:%M:%S')}  {text}")
        while self.log.count() > 200:
            self.log.takeItem(self.log.count() - 1)

    def open_folder(self):
        QDesktopServices.openUrl(QUrl.fromLocalFile(str(sync_dir())))

    def open_web(self):
        QDesktopServices.openUrl(QUrl("https://onedrive.live.com"))

    def toggle_pause(self):
        self.engine.start_sync() if self.engine.user_paused else self.engine.pause()

    def quota(self):
        p = QProcess(self)
        p.setProcessChannelMode(QProcess.ProcessChannelMode.MergedChannels)
        p.finished.connect(lambda: QMessageBox.information(
            self, "Úložiště", bytes(p.readAll()).decode(errors="replace").strip() or "Bez údajů"))
        p.start(BIN, ["--display-quota"])

    def login(self):
        if AuthDialog(self).exec():
            self.engine.start_sync()

    def logout(self):
        self.engine.pause()
        TOKEN.unlink(missing_ok=True)
        self.engine.set_state("noauth")

    def browse(self):
        d = QFileDialog.getExistingDirectory(self, "Vyber složku", self.dir_edit.text())
        if d:
            self.dir_edit.setText(d)

    def save(self):
        changed = False
        new_dir = self.dir_edit.text().strip()
        if new_dir != str(sync_dir()):
            set_conf("sync_dir", new_dir)
            Path(new_dir).expanduser().mkdir(parents=True, exist_ok=True)
            changed = True
        new_list = self.list_edit.toPlainText().strip()
        old_list = SYNC_LIST.read_text().strip() if SYNC_LIST.exists() else ""
        if new_list != old_list:
            if new_list:
                SYNC_LIST.write_text(new_list + "\n")
            else:
                SYNC_LIST.unlink(missing_ok=True)
            changed = True
        if self.auto.isChecked():
            AUTOSTART.parent.mkdir(parents=True, exist_ok=True)
            AUTOSTART.write_text(
                "[Desktop Entry]\nType=Application\nName=OneDrive Klient\n"
                f"Exec=python3 {Path(__file__).resolve()} --background\nIcon=folder-cloud\n")
        else:
            AUTOSTART.unlink(missing_ok=True)
        if changed:
            self.engine.resync = True
            self.engine.restart()
            self.add_log("Nastavení uloženo, probíhá nová synchronizace")

    def closeEvent(self, e):
        e.ignore()
        self.hide()


def main():
    if len(sys.argv) == 3 and sys.argv[1] in ("--link", "--share"):
        sys.exit(file_action(sys.argv[1], sys.argv[2]))
    app = QApplication(sys.argv)
    app.setQuitOnLastWindowClosed(False)
    app.setStyleSheet(STYLE)
    app.setApplicationName(APP)
    # jedna instance: druhé spuštění jen ukáže okno té první
    sock_name = f"onedrive-gui-{os.getuid()}"
    probe = QLocalSocket()
    probe.connectToServer(sock_name)
    if probe.waitForConnected(300):
        probe.write(b"show")
        probe.waitForBytesWritten(300)
        sys.exit(0)
    QLocalServer.removeServer(sock_name)
    server = QLocalServer()
    server.listen(sock_name)
    if not BIN:
        QMessageBox.critical(None, APP, "Chybí engine 'onedrive'.\nFedora: sudo dnf install onedrive")
        sys.exit(1)

    engine = Engine()
    win = Window(engine)

    def show_win():
        win.show()
        win.raise_()
        win.activateWindow()
    server.newConnection.connect(lambda: (server.nextPendingConnection(), show_win()))

    tray = QSystemTrayIcon(make_icon("paused"))
    menu = QMenu()
    act = lambda text, fn: menu.addAction(QAction(text, menu, triggered=fn))
    act("Otevřít složku OneDrive", win.open_folder)
    act("Otevřít okno", lambda: (win.show(), win.raise_(), win.activateWindow()))
    menu.addSeparator()
    act("Synchronizovat teď", engine.sync_now)
    act("Pozastavit / pokračovat", win.toggle_pause)
    menu.addSeparator()
    act("Ukončit", lambda: (engine.pause(), app.quit()))
    tray.setContextMenu(menu)

    def on_state(s):
        tray.setIcon(make_icon(s))
        tray.setToolTip(f"{APP}\n{TEXTS.get(s, s)}")
    engine.state_changed.connect(on_state)
    tray.activated.connect(lambda r: win.show() if r == QSystemTrayIcon.ActivationReason.Trigger else None)
    tray.show()

    engine.start_sync()
    on_state(engine.state)
    if engine.state == "noauth" or "--background" not in sys.argv:
        win.show()
    app.aboutToQuit.connect(engine.pause)
    sys.exit(app.exec())


if __name__ == "__main__":
    main()
