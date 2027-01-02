#!/usr/bin/env python3
"""Společná aplikace pro OneDrive Klient a pCloud Klient (profil určuje odbrand).

Spuštění:  onedrive-klient | pcloud-klient  [--background]
Pro Dolphin: <klient> --share|--link CESTA
"""
import getpass
import json
import logging
import os
import shutil
import subprocess
import sys
import threading
import time
from collections import deque
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from odbrand import BRAND  # noqa: E402
import odpages as P  # noqa: E402  (musí se importovat dřív než QApplication – kvůli WebEngine)
import odwidgets as W  # noqa: E402
from odcore import (IS_WIN, AuthError, Config, ConflictStore, Engine, GraphError, NetError, Stopped,  # noqa: E402
                    PROVIDER_NAMES, dolphin_plugin_installed, log as core_log, make_auth, migrate_legacy,
                    setup_logging)
from PyQt6.QtCore import QFileSystemWatcher, QObject, QRectF, Qt, QThread, QTimer, QUrl, pyqtSignal  # noqa: E402
from PyQt6.QtGui import QAction, QColor, QDesktopServices, QIcon, QLinearGradient, QPainter, QPainterPath, QPen, QPixmap  # noqa: E402
from PyQt6.QtNetwork import QLocalServer, QLocalSocket  # noqa: E402
from PyQt6.QtWidgets import QApplication, QMenu, QSystemTrayIcon  # noqa: E402

APP = P.APP
AUTOSTART = Path.home() / ".config/autostart" / f"{BRAND['cmd']}.desktop"
RUN_KEY = r"Software\Microsoft\Windows\CurrentVersion\Run"          # autostart na Windows
if IS_WIN:      # čte overlay plugin pro Průzkumníka (explorer/overlay.cpp)
    STATE_DIR = Path(os.environ.get("LOCALAPPDATA") or Path.home() / "AppData" / "Local") / BRAND["state"]
else:           # čte overlay plugin pro Dolphin
    STATE_DIR = Path(os.environ.get("XDG_RUNTIME_DIR", "/tmp")) / BRAND["state"]
STATE_FILE = STATE_DIR / "state.json"


# ---------------------------------------------------------------- ikona v liště
_tray_icons = {}


def tray_icon(state):
    colors = {"idle": "#22c55e", "syncing": "#6366f1", "paused": "#64748b", "offline": "#64748b",
              "error": "#ef4444", "noauth": "#f59e0b"}
    pc = W.PROVIDER["name"] == "pcloud"
    if (state, pc) in _tray_icons:
        return _tray_icons[(state, pc)]
    pm = QPixmap(64, 64)
    pm.fill(Qt.GlobalColor.transparent)
    p = QPainter(pm)
    p.setRenderHint(QPainter.RenderHint.Antialiasing)
    cloud = QPainterPath()
    cloud.setFillRule(Qt.FillRule.WindingFill)
    cloud.addEllipse(4, 24, 28, 28)
    cloud.addEllipse(18, 10, 32, 32)
    cloud.addEllipse(34, 22, 26, 28)
    cloud.addRoundedRect(16, 30, 34, 22, 11, 11)
    g = QLinearGradient(4, 10, 60, 52)
    a, b = W.service_colors()                   # OneDrive modrý, pCloud oranžový mrak
    g.setColorAt(0, QColor(a))
    g.setColorAt(1, QColor(b))
    p.fillPath(cloud, g)
    p.setBrush(QColor(colors.get(state, "#8b94a5")))
    p.setPen(QPen(QColor("#11151b"), 3))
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
    elif state in ("paused", "offline", "noauth"):
        p.drawLine(45, 43, 45, 55)
        p.drawLine(53, 43, 53, 55)
    else:
        p.drawLine(49, 42, 49, 51)
        p.drawPoint(49, 56)
    p.end()
    _tray_icons[(state, pc)] = QIcon(pm)
    return _tray_icons[(state, pc)]


# ---------------------------------------------------------------- měření rychlosti
class SpeedMeter:
    def __init__(self):
        self.samples, self.last = deque(), {}

    def feed(self, info):
        path, done = info["path"], info["done"]
        delta = done - self.last.get(path, 0)
        self.last[path] = done
        if done >= info["total"]:
            self.last.pop(path, None)
        if delta > 0:
            self.samples.append((time.monotonic(), delta))

    def speed(self):
        now = time.monotonic()
        while self.samples and now - self.samples[0][0] > 4:
            self.samples.popleft()
        if not self.samples:
            return 0.0
        return sum(b for _, b in self.samples) / max(now - self.samples[0][0], 1.0)


# ---------------------------------------------------------------- synchronizační vlákno
class Worker(QThread):
    state = pyqtSignal(str)
    evt = pyqtSignal(str, str, "qlonglong", str)
    cycle = pyqtSignal(dict)
    plan = pyqtSignal(dict)
    transfer = pyqtSignal(dict)
    quota = pyqtSignal("qlonglong", "qlonglong")
    active = pyqtSignal(set)
    account = pyqtSignal(str)
    schedule = pyqtSignal(float)
    alert = pyqtSignal(str)
    dirs = pyqtSignal(list)

    def __init__(self, cfg, auth):
        super().__init__()
        self.cfg, self.auth = cfg, auth
        self.trigger = threading.Event()
        self.paused, self.quit_ = bool(cfg["paused"]), False       # pauza platí i po restartu aplikace
        self.gate = threading.Lock()                # pauza a start průchodu se nesmí minout
        self.changes = None                         # nové nastavení složek čekající na použití (+ nová kontrola)
        self.engine = None

    def wake(self):
        self.trigger.set()

    def interrupt(self):
        """Přeruší běžící průchod včetně rozběhnutých přenosů. Další začne, až ho smyčka sama povolí."""
        with self.gate:
            if self.engine is not None:
                self.engine.stop.set()
        self.trigger.set()

    def set_paused(self, on):
        with self.gate:
            self.paused = bool(on)
            if on and self.engine is not None:
                self.engine.stop.set()
        self.cfg["paused"] = bool(on)
        self.trigger.set()

    def request_reset(self, changes=None):
        """Nová kontrola všech souborů. Změnu složky použije až vlákno synchronizace, nikdy uprostřed průchodu:
        jinak by nová prázdná složka vypadala jako smazání souborů."""
        with self.gate:
            self.changes = {**(self.changes or {}), **(changes or {})}
        self.interrupt()

    def run(self):
        eng = self.engine = Engine(
            self.cfg, self.auth, on_active=lambda s: self.active.emit(s),
            on_event=lambda k, p, s, n: self.evt.emit(k, p, int(s or 0), n),
            on_transfer=lambda d: self.transfer.emit(d), on_plan=lambda d: self.plan.emit(d))
        last_q, have_account, offline_told = 0.0, False, False
        while not self.quit_:
            with self.gate:
                changes, self.changes = self.changes, None
                blocked = self.paused or not self.auth.logged_in()
                if not blocked and not self.quit_:
                    eng.stop.clear()
            if changes is not None:
                for k, v in changes.items():
                    self.cfg[k] = v
                eng.reset()
                core_log.info("Spouštím novou kontrolu všech souborů")
            if blocked:
                self.state.emit("paused" if self.paused else "noauth")
                self.schedule.emit(0.0)
                self.trigger.wait(1)
                self.trigger.clear()
                continue
            wait = max(15, int(self.cfg["interval"]))
            try:
                self.state.emit("syncing")
                if eng.check_account:
                    have_account = False
                stats = eng.sync_once()
                if stats["stopped"]:
                    core_log.info("Synchronizace přerušena")
                    continue
                offline_told = False
                self.dirs.emit(list(eng.dirs))
                self.cycle.emit(stats)
                if stats["aborted"]:
                    self.alert.emit(eng.errs.get("") or "Synchronizace zastavena z bezpečnostních důvodů.")
                elif stats["errors"]:
                    self.alert.emit(f"{stats['errors']} souborů se nepodařilo zpracovat – podrobnosti v Historii.")
                else:
                    self.alert.emit("")
                self.state.emit("error" if stats["errors"] or stats["aborted"] else "idle")
                if not have_account or time.time() - last_q > 300:
                    try:
                        d = eng.g.drive()
                        owner = d.get("owner", {}).get("user", {})
                        self.account.emit(owner.get("displayName") or owner.get("email") or "")
                        q = d.get("quota", {})
                        self.quota.emit(int(q.get("used", 0)), int(q.get("total", 0)))
                    except GraphError:
                        pass
                    have_account, last_q = True, time.time()
                wait = 4 if stats["pending"] else wait
            except Stopped:
                continue
            except AuthError as e:
                core_log.error("Přihlášení: %s", e)
                self.alert.emit(f"Přihlášení: {e}")
                if e.reauth:
                    self.auth.logout()
                self.state.emit("noauth" if e.reauth else "error")
            except NetError as e:
                if not offline_told:
                    core_log.warning("Bez připojení: %s", e)
                    offline_told = True
                self.state.emit("offline")
            except Exception as e:  # noqa: BLE001
                core_log.exception("Neočekávaná chyba synchronizace")
                self.alert.emit(f"{type(e).__name__}: {e}")
                self.state.emit("error")
            self.schedule.emit(time.time() + wait)
            self.trigger.wait(wait)
            self.trigger.clear()

    def shutdown(self):
        self.quit_ = True
        self.interrupt()
        return self.wait(6000)


# ---------------------------------------------------------------- řadič (sdílený stav pro stránky)
class QtLogBridge(QObject):
    record = pyqtSignal(int, str, str)


class QtLogHandler(logging.Handler):
    def __init__(self, bridge):
        super().__init__(logging.DEBUG)
        self.bridge = bridge

    def emit(self, rec):
        self.bridge.record.emit(rec.levelno, time.strftime("%H:%M:%S", time.localtime(rec.created)), rec.getMessage())


class Ctl(QObject):
    state_changed = pyqtSignal(str)
    plan_changed = pyqtSignal(dict)
    transfer = pyqtSignal(dict)
    evt = pyqtSignal(str, str, "qlonglong", str, float)
    cycle = pyqtSignal(dict)
    quota = pyqtSignal("qlonglong", "qlonglong")
    account_changed = pyqtSignal(str)
    alert_changed = pyqtSignal(str)
    log_record = pyqtSignal(int, str, str)
    auth_changed = pyqtSignal()
    realtime_changed = pyqtSignal()
    conflicts_changed = pyqtSignal(int)

    def __init__(self, cfg, auth, worker):
        super().__init__()
        self.cfg, self.auth, self.worker = cfg, auth, worker
        self.provider = cfg["provider"]
        self.pname = PROVIDER_NAMES.get(self.provider, "OneDrive")
        self.hist = P.HistoryDB(cfg.dir / "state.db")
        self.conflicts = ConflictStore(cfg)
        self.conflicts_count = 0
        self.meter = SpeedMeter()
        self.state = "noauth" if not auth.logged_in() else "paused" if worker.paused else "syncing"
        self.plan = dict(down=0, up=0, done=0, bytes=0, bytes_done=0)
        self.partial, self.complete = {}, set()
        self.last_cycle, self.next_at = 0.0, 0.0
        self.account, self.alert, self.aborted = "", "", False
        self.tray = None
        self.last_notice = 0.0
        self.login_thread = None
        self.log_buf = deque(maxlen=4000)
        self._dolphin = (0.0, False)
        worker.state.connect(self._state)
        worker.plan.connect(self._plan)
        worker.transfer.connect(self._transfer)
        worker.evt.connect(self._event)
        worker.cycle.connect(self._cycle)
        worker.quota.connect(self.quota)
        worker.account.connect(self._account)
        worker.alert.connect(self._alert)
        worker.schedule.connect(lambda t: setattr(self, "next_at", t))

    # --- příjem signálů z vlákna
    def _log(self, lvl, t, msg):
        self.log_buf.append((lvl, t, msg))
        self.log_record.emit(lvl, t, msg)

    def _state(self, s):
        if self.worker.paused and s not in ("paused", "noauth"):
            return                              # opožděná zpráva z právě přerušeného průchodu
        if s != self.state:
            self.state = s
            self.state_changed.emit(s)
            if s == "noauth":                   # vypršelo přihlášení: okno se přepne na přihlašovací stránku
                self.auth_changed.emit()

    def _plan(self, pl):
        self.plan = pl
        if pl["done"] == 0 and pl["down"] + pl["up"] == 0:
            self.partial.clear()
        for p in self.complete:
            self.partial.pop(p, None)
        self.complete.clear()
        self.plan_changed.emit(pl)

    def _transfer(self, info):
        self.meter.feed(info)
        self.partial[info["path"]] = info["done"]
        if info["done"] >= info["total"]:
            self.complete.add(info["path"])
        self.transfer.emit(info)

    def dolphin_active(self):
        """Plugin pro Dolphin je volitelný; stav se zjišťuje jen občas a aplikace bez něj funguje stejně."""
        now = time.time()
        if now - self._dolphin[0] > 30:
            self._dolphin = (now, dolphin_plugin_installed())
        return self._dolphin[1]

    def refresh_conflicts(self):
        """Přepočítá počet čekajících konfliktů (stránka Konflikty, štítek v panelu, upozornění v přehledu)."""
        try:
            n = self.conflicts.count()
        except Exception:  # noqa: BLE001  (databáze je zrovna zaneprázdněná)
            return
        if n != self.conflicts_count:
            self.conflicts_count = n
            self.conflicts_changed.emit(n)

    def _event(self, kind, path, size, note):
        if kind == "conflict":
            QTimer.singleShot(300, self.refresh_conflicts)
        if kind in ("up", "down") and path:
            self.complete.add(path)        # soubor je hotový, i kdyby chybělo poslední hlášení průběhu
        self.evt.emit(kind, path, size, note, time.time())
        if kind in ("conflict", "error") and time.time() - self.last_notice > 8:
            self.last_notice = time.time()
            self.notify("Konflikt" if kind == "conflict" else "Chyba synchronizace",
                        (path + " – " if path else "") + (note or ""))

    def _cycle(self, stats):
        self.refresh_conflicts()
        self.last_cycle = time.time()
        self.aborted = bool(stats.get("aborted"))
        self.cycle.emit(stats)

    def _account(self, name):
        self.account = name
        self.account_changed.emit(name)

    def _alert(self, text):
        self.alert = text
        self.alert_changed.emit(text)

    # --- pomocné
    def fraction(self):
        pl = self.plan
        if pl["bytes"] > 0:
            return min(1.0, (pl["bytes_done"] + sum(self.partial.values())) / pl["bytes"])
        n = pl["down"] + pl["up"]
        return pl["done"] / n if n else 0.0

    @property
    def paused(self):
        return self.worker.paused

    def notify(self, title, text):
        if self.cfg["notifications"] and self.tray is not None:
            self.tray.showMessage(title, text, QSystemTrayIcon.MessageIcon.Information, 6000)

    # --- akce
    def open_folder(self):
        QDesktopServices.openUrl(QUrl.fromLocalFile(str(self.cfg.root)))

    def open_config_dir(self):
        QDesktopServices.openUrl(QUrl.fromLocalFile(str(self.cfg.dir)))

    def open_web(self):
        QDesktopServices.openUrl(QUrl("https://my.pcloud.com/" if self.provider == "pcloud" else "https://onedrive.live.com/"))

    def sync_now(self):
        if not self.paused:
            self.worker.wake()

    def toggle_pause(self):
        self.worker.set_paused(not self.worker.paused)
        core_log.info("Synchronizace pozastavena" if self.worker.paused else "Synchronizace pokračuje")
        self._state("noauth" if not self.auth.logged_in() else "paused" if self.worker.paused else "syncing")

    def allow_mass(self):
        self.cfg["allow_mass_delete"] = True
        self.worker.wake()

    def request_reset(self, changes=None):
        self.worker.request_reset(changes)

    def logged_in(self):
        """Společné dokončení každého přihlášení: ověří se, jestli nejde o jiný účet než minule."""
        if self.worker.engine is not None:
            self.worker.engine.check_account = True
        self._alert("")
        self._state("paused" if self.paused else "syncing")
        self.auth_changed.emit()
        self.worker.wake()

    def logout(self):
        self.auth.logout()
        self.worker.request_reset()
        self._alert("")
        self._account("")
        self._state("noauth")
        self.auth_changed.emit()

    @staticmethod
    def _command():
        if getattr(sys, "frozen", False):                       # zabalená aplikace (PyInstaller)
            return f'"{sys.executable}"'
        if IS_WIN:
            return f'"{sys.executable}" "{Path(__file__).resolve().with_name("pcloud-klient.py" if BRAND["id"] == "pcloud" else "onedrive-native.py")}"'
        return shutil.which(BRAND["cmd"]) or f"python3 {Path(__file__).resolve().with_name(BRAND['cmd'] + '.py' if BRAND['id'] == 'pcloud' else 'onedrive-native.py')}"

    def _autostart_file(self):
        return AUTOSTART

    def _run_key(self):
        return BRAND["winkey"]

    def _account_arg(self):
        return ""

    def autostart_enabled(self):
        if IS_WIN:
            import winreg
            try:
                with winreg.OpenKey(winreg.HKEY_CURRENT_USER, RUN_KEY) as k:
                    winreg.QueryValueEx(k, self._run_key())
                return True
            except OSError:
                return False
        return self._autostart_file().exists()

    def set_autostart(self, on):
        if IS_WIN:
            import winreg
            with winreg.OpenKey(winreg.HKEY_CURRENT_USER, RUN_KEY, 0, winreg.KEY_SET_VALUE) as k:
                if on:
                    winreg.SetValueEx(k, self._run_key(), 0, winreg.REG_SZ, self._command() + self._account_arg() + " --background")
                else:
                    try:
                        winreg.DeleteValue(k, self._run_key())
                    except OSError:
                        pass
            return
        if on:
            f = self._autostart_file()
            f.parent.mkdir(parents=True, exist_ok=True)
            exe = self._command()
            f.write_text(f"[Desktop Entry]\nType=Application\nName={APP}\n"
                         f"Exec={exe} --background\nIcon={BRAND['cmd']}\n")
        else:
            self._autostart_file().unlink(missing_ok=True)

    def set_theme(self, name):
        self.cfg["theme"] = name
        W.set_theme(name)
        QApplication.instance().setStyleSheet(W.stylesheet())

    def set_log_level(self, level):
        self.cfg["log_level"] = level
        setup_logging(self.cfg.dir, level)

    def login_pcloud(self, email, password, cb, code=""):
        def finished(res, err):
            ok = not err
            if ok:
                self.logged_in()
            cb(ok, err)
        self.login_thread = P.Task(lambda: self.auth.login(email, password, code))
        self.login_thread.result.connect(finished)
        self.login_thread.start()

    def login_pcloud_web(self, cid, parent, cb):
        """Přihlášení přes web pCloudu: OAuth v systémovém prohlížeči (vlastní nebo vestavěné ID aplikace)."""
        from odpcloud import DEFAULT_CLIENT_ID
        if cid:
            self.cfg["pcloud_client_id"] = cid
        if not (cid or DEFAULT_CLIENT_ID):
            if not P.HAVE_WEB:
                cb(False, "Chybí vestavěný prohlížeč (python3-pyqt6-webengine).")
                return
            ok = P.PCloudWebDialog(self.auth, parent).exec()
            if ok:
                self.logged_in()
            cb(bool(ok), "" if ok else "Přihlášení bylo zrušeno.")
            return

        def finished(ok, msg):
            if ok:
                self.logged_in()
            cb(ok, msg)
        self.login_thread = P.LoginThread(self.auth)
        self.login_thread.url.connect(lambda u: QDesktopServices.openUrl(QUrl(u)))
        self.login_thread.result.connect(finished)
        self.login_thread.start()

    def cancel_login(self):
        if isinstance(self.login_thread, P.LoginThread):
            self.login_thread.cancel.set()

    def login(self, cid, parent, cb):
        def finished(ok, msg):
            if ok:
                self.logged_in()
            cb(ok, msg)
        if cid is not None:
            self.cfg["client_id"] = cid
        # výchozí i vlastní ID: systémový prohlížeč + lokální přijímač kódu (http://localhost)
        self.login_thread = P.LoginThread(self.auth)
        self.login_thread.url.connect(lambda u: QDesktopServices.openUrl(QUrl(u)))
        self.login_thread.result.connect(finished)
        self.login_thread.start()


def sock_name():
    return f"{BRAND['lock']}-{getpass.getuser()}"


def show_instance():
    probe = QLocalSocket()
    probe.connectToServer(sock_name())
    if probe.waitForConnected(300):
        probe.write(b"show")
        probe.waitForBytesWritten(300)
        return True
    return False


# ---------------------------------------------------------------- CLI pro Dolphin
def notify_cli(msg):
    if IS_WIN:
        try:
            import ctypes
            box = getattr(ctypes.windll.user32, "MessageBoxTimeoutW", None)
            if box:
                box(0, msg, APP, 0x40, 0, 3500)          # MB_ICONINFORMATION, sám zmizí po 3,5 s
            else:
                ctypes.windll.user32.MessageBoxW(0, msg, APP, 0x40)
        except Exception:  # noqa: BLE001
            pass
        return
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
    migrate_legacy()
    cfg = Config()
    name = BRAND["service"]
    auth = make_auth(cfg)
    if not auth.logged_in():
        notify_cli(f"Nejsi přihlášen k službě {name}")
        return 1
    try:
        rel = Path(path).resolve().relative_to(cfg.root.resolve()).as_posix()
    except ValueError:
        notify_cli(f"Soubor není ve složce {name}")
        return 1
    eng = Engine(cfg, auth)
    i = eng.id_for_path(rel)
    if not i:
        notify_cli(f"Soubor ještě není nahraný ({name})")
        return 1
    try:
        url = eng.g.share_link(i) if mode == "--share" else eng.g.web_url(i)
    except (GraphError, NetError, AuthError) as e:
        notify_cli(f"Odkaz se nepodařilo získat: {e}")
        return 1
    if mode == "--link":
        if IS_WIN:
            os.startfile(url)  # noqa: S606
        else:
            subprocess.Popen(["xdg-open", url])
    else:
        copy_text(url)
        notify_cli("Sdílený odkaz zkopírován do schránky")
    return 0


# ---------------------------------------------------------------- main
def main():
    if len(sys.argv) == 3 and sys.argv[1] in ("--link", "--share"):
        sys.exit(file_action(sys.argv[1], sys.argv[2]))
    if sys.platform == "win32":     # na Windows dělá GPU vykreslování ve WebEngine často bílé okno -> software
        flags = os.environ.get("QTWEBENGINE_CHROMIUM_FLAGS", "")
        os.environ["QTWEBENGINE_CHROMIUM_FLAGS"] = (flags + " --disable-gpu --disable-gpu-compositing").strip()
    app = QApplication(sys.argv)
    # neošetřená chyba v okně se zapíše do logu; bez toho by PyQt celou aplikaci ukončilo
    sys.excepthook = lambda t, v, tb: core_log.error("Neočekávaná chyba v okně", exc_info=(t, v, tb))
    app.setQuitOnLastWindowClosed(False)
    app.setApplicationName(APP)
    app.setDesktopFileName(BRAND["cmd"])
    app.setStyle("Fusion")                      # stejný vzhled na Linuxu i Windows

    if show_instance():
        sys.exit(0)
    sock = sock_name()
    QLocalServer.removeServer(sock)
    server = QLocalServer()
    server.listen(sock)

    migrate_legacy()
    cfg = Config()
    pname = BRAND["service"]
    W.set_provider(cfg["provider"])
    setup_logging(cfg.dir, cfg["log_level"])
    W.set_theme(cfg["theme"])
    app.setStyleSheet(W.stylesheet())
    auth = make_auth(cfg)
    worker = Worker(cfg, auth)
    ctl = Ctl(cfg, auth, worker)
    bridge = QtLogBridge()
    core_log.addHandler(QtLogHandler(bridge))
    bridge.record.connect(ctl._log)
    core_log.info("%s %s spuštěn", APP, P.VERSION)
    win = P.MainWindow(ctl)

    # --- ikona v liště
    tray = QSystemTrayIcon(tray_icon("noauth"))
    ctl.tray = tray
    menu = QMenu()
    status_act = QAction("", menu)
    status_act.setEnabled(False)
    menu.addAction(status_act)
    menu.addSeparator()

    def act(text, fn):
        a = QAction(text, menu)
        a.triggered.connect(fn)
        menu.addAction(a)
        return a

    def show_win():
        win.show()
        win.raise_()
        win.activateWindow()

    act("Otevřít okno", show_win)
    act(f"Otevřít složku {pname}", ctl.open_folder)
    menu.addSeparator()
    act("Synchronizovat teď", ctl.sync_now)
    pause_act = act("Pozastavit synchronizaci", ctl.toggle_pause)
    menu.addSeparator()

    def quit_app():
        tray.hide()
        win.hide()
        ctl.cancel_login()
        finished = worker.shutdown()
        write_state("noauth", set())
        if not finished:                        # server neodpovídá: nečekat, rozdělaný stav se příště dožene
            core_log.warning("Synchronizaci se nepodařilo včas ukončit, zavírám aplikaci")
            logging.shutdown()
            os._exit(0)
        app.quit()
    act("Ukončit", quit_app)
    tray.setContextMenu(menu)
    tray.activated.connect(lambda r: show_win() if r == QSystemTrayIcon.ActivationReason.Trigger else None)
    server.newConnection.connect(lambda: (server.nextPendingConnection(), show_win()))
    tray.show()

    # --- stav pro Dolphin overlay plugin
    cur = {"state": "noauth", "active": set()}

    shell_paths = {"old": set()}

    def win_refresh(paths):
        """Řekne Průzkumníkovi, ať překreslí overlay ikony u změněných položek."""
        try:
            import ctypes
            notify = ctypes.windll.shell32.SHChangeNotify
            for path in list(paths)[:300]:
                notify(0x00002000, 0x0005, ctypes.c_wchar_p(path), None)        # SHCNE_UPDATEITEM, SHCNF_PATHW
                notify(0x00001000, 0x0005, ctypes.c_wchar_p(path), None)        # SHCNE_UPDATEDIR
        except Exception:  # noqa: BLE001
            pass

    def write_state(state, active):
        if not IS_WIN and not ctl.dolphin_active():     # na Linuxu jen pro nainstalovaný plugin pro Dolphin
            return
        try:
            STATE_DIR.mkdir(parents=True, exist_ok=True)
            tmp = STATE_FILE.with_suffix(".tmp")
            tmp.write_text(json.dumps({"root": str(cfg.root), "state": {"offline": "paused"}.get(state, state),
                                       "syncing": sorted(active)}))
            tmp.replace(STATE_FILE)
            if IS_WIN:
                changed = {str(cfg.root)} | set(active) | shell_paths["old"]
                shell_paths["old"] = set(active)
                win_refresh(changed)
        except OSError:
            pass
    wtimer = QTimer()
    wtimer.setSingleShot(True)
    wtimer.setInterval(250)
    wtimer.timeout.connect(lambda: write_state(cur["state"], cur["active"]))
    worker.active.connect(lambda paths: (cur.update(active=paths), wtimer.start()))

    # --- sledování lokálních změn
    watcher = QFileSystemWatcher()
    debounce = QTimer()
    debounce.setSingleShot(True)
    debounce.setInterval(3000)
    debounce.timeout.connect(worker.wake)

    def on_fs(_p):
        if cfg["realtime"]:
            debounce.start()
    watcher.directoryChanged.connect(on_fs)
    watcher.fileChanged.connect(on_fs)

    def rewatch(rels):
        """Seznam složek dodá synchronizace z posledního průchodu; mění se jen rozdíly (okno se nezasekává)."""
        root = str(cfg.root)
        want = {root} | {os.path.join(root, *d.split("/")) for d in rels[:4000]} if cfg["realtime"] else set()
        have = {os.path.normpath(d) for d in watcher.directories()}
        want = {os.path.normpath(d) for d in want}
        if have - want:
            watcher.removePaths(list(have - want))
        if want - have:
            watcher.addPaths(list(want - have))

    def on_state(s):
        cur["state"] = s
        tray.setIcon(tray_icon(s))
        tray.setToolTip(f"{APP}\n{P.TEXTS.get(s, s)}")
        status_act.setText(P.TEXTS.get(s, s))
        pause_act.setText("Pokračovat v synchronizaci" if worker.paused else "Pozastavit synchronizaci")
        wtimer.start()
    ctl.refresh_conflicts()
    ctl.state_changed.connect(on_state)
    worker.dirs.connect(rewatch)
    ctl.realtime_changed.connect(worker.wake)           # další průchod upraví sledované složky
    on_state(ctl.state)
    worker.start()
    if ctl.paused and auth.logged_in():
        ctl.notify(APP, "Synchronizace je pozastavená. Pokračovat můžeš z okna nebo z ikony v liště.")
    if "--background" not in sys.argv or not auth.logged_in():
        win.show()
    app.aboutToQuit.connect(worker.shutdown)
    code = app.exec()
    logging.shutdown()
    sys.exit(code)


if __name__ == "__main__":
    main()
