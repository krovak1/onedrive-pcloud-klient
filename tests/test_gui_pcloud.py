#!/usr/bin/env python3
"""Zkouška GUI s pCloud účtem proti simulovanému serveru (offscreen, bez internetu)."""
import os
import sys
import tempfile
import time
from pathlib import Path

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
sys.path.insert(0, str(HERE.parent / "src"))
import fakepcloud  # noqa: E402
import odbrand  # noqa: E402

odbrand.use("pcloud")
import odapp  # noqa: E402
import odcore  # noqa: E402
import odpages as P  # noqa: E402  (musí před QApplication kvůli WebEngine)
from PyQt6.QtCore import QCoreApplication  # noqa: E402
from PyQt6.QtWidgets import QApplication  # noqa: E402

TMP = Path(tempfile.mkdtemp(prefix="odgui-"))
F, HOSTS = fakepcloud.start()
F_files = F
app_mod = odapp

app = QApplication(sys.argv)
cfg = odcore.Config(TMP / "conf")
cfg["pcloud_scheme"], cfg["pcloud_hosts"] = "http", [HOSTS["us"], HOSTS["eu"]]
cfg["sync_dir"] = str(TMP / "pCloud")
import odwidgets as W  # noqa: E402
W.set_provider("pcloud")
W.set_theme("dark")
app.setStyleSheet(W.stylesheet())
auth = odcore.make_auth(cfg)
worker = app_mod.Worker(cfg, auth)
ctl = app_mod.Ctl(cfg, auth, worker)
win = P.MainWindow(ctl)
win.resize(1100, 720)
win.show()


def pump(sec):
    end = time.time() + sec
    while time.time() < end:
        app.processEvents()
        time.sleep(0.02)


def find(cls, root):
    return root.findChildren(cls)


pump(0.5)
login = find(P.LoginPage, win)
assert login and login[0].pcloud, "má se zobrazit přihlášení pCloudu"
lp = login[0]
win.grab().save(str(TMP / "01-login.png"))
lp.email.setText("marek@example.com")
lp.passw.setText("špatné")
lp.login()
pump(1.5)
assert lp.msg.text(), "chybné heslo musí vypsat chybu: " + lp.msg.text()
print("chyba přihlášení:", lp.msg.text())
lp.email.setText("marek@example.com")
lp.passw.setText("tajne")
F.put_file("Dokumenty/ahoj.txt", b"ahoj") if hasattr(F, "put_file") else None
lp.login()
pump(1.5)
assert auth.logged_in(), "po správném hesle musí být přihlášeno"
worker.start()
pump(4)
win.grab().save(str(TMP / "02-prehled.png"))
sets = find(P.SettingsPage, win)[0]
win.centralWidget().show_page(P.PG_SET) if hasattr(win.centralWidget(), "show_page") else None
pump(0.3)
win.grab().save(str(TMP / "03-nastaveni.png"))
assert P.APP == "pCloud Klient" and P.PNAME == "pCloud"
if P.HAVE_WEB:
    dlg = P.PCloudWebDialog(odcore.make_auth(odcore.Config(TMP / "x")), win)
    dlg.show()
    pump(0.3)
    dlg.close()

# --- pozastavení uprostřed přenosu, pokračování, změna složky za běhu
def until(cond, sec=10):
    end = time.time() + sec
    while time.time() < end and not cond():
        pump(0.05)
    return cond()


ctl.toggle_pause() if ctl.paused else None
assert until(lambda: ctl.state == "idle"), ctl.state
states = []
ctl.state_changed.connect(states.append)
for k in range(4):
    F.put_file(f"Pauza/v{k}.bin", os.urandom(6_000_000))
F.throttle = 0.15
ctl.sync_now()
assert until(lambda: ctl.partial), "přenos se nerozběhl"
t0 = time.time()
ctl.toggle_pause()
assert ctl.state == "paused" and odcore.Config(cfg.dir)["paused"] is True
assert until(lambda: F.inflight == 0, 3), "po pozastavení se stále přenáší"
print(f"pauza zastavila přenosy za {time.time() - t0:.2f} s")
got = []
worker.transfer.connect(got.append)
del states[:]
ctl.sync_now()                                  # ani ruční synchronizace nesmí pauzu obejít
pump(2)
assert not got and not states and ctl.state == "paused", (len(got), states)
assert not list((cfg.root / "Pauza").glob("*.bin")) and not find(P.ActivityPage, win)[0].rows
F.throttle = 0
for _ in range(7):                              # rychlé přepínání se nesmí zaseknout
    ctl.toggle_pause()
    pump(0.03)
assert not ctl.paused
assert until(lambda: len(list((cfg.root / "Pauza").glob("*.bin"))) == 4 and ctl.state == "idle"), ctl.state
files = len(F.files)
F.put_file("Pauza/dalsi.bin", os.urandom(6_000_000))
F.throttle = 0.15
ctl.sync_now()
until(lambda: ctl.partial)
ctl.request_reset({"sync_dir": str(TMP / "Jinam")})
F.throttle = 0
assert until(lambda: (TMP / "Jinam/Pauza/dalsi.bin").exists() and ctl.state == "idle", 15), ctl.state
assert len(F.files) == files + 1, "změna složky nesmí nic smazat na serveru"
for t in W.THEME_NAMES:
    ctl.set_theme(t)
    pump(0.05)
ctl.set_theme("dark")
assert worker.shutdown(), "vlákno se musí ukončit"
w2 = odapp.Worker(odcore.Config(cfg.dir), auth)
assert w2.paused is False
print("GUI PCLOUD OK ->", TMP)
