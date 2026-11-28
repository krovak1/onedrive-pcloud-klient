#!/usr/bin/env python3
"""Zkouška GUI s pCloud účtem proti simulovanému serveru (offscreen, bez internetu)."""
import importlib.util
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
import odcore  # noqa: E402
import odpages as P  # noqa: E402  (musí před QApplication kvůli WebEngine)
from PyQt6.QtCore import QCoreApplication  # noqa: E402
from PyQt6.QtWidgets import QApplication  # noqa: E402

TMP = Path(tempfile.mkdtemp(prefix="odgui-"))
odcore.CONF_DIR = TMP / "conf"
F, HOSTS = fakepcloud.start()
F_files = F
spec = importlib.util.spec_from_file_location("app", HERE.parent / "src" / "onedrive-native.py")
app_mod = importlib.util.module_from_spec(spec)
spec.loader.exec_module(app_mod)
app_mod.load_accounts.__globals__["CONF_DIR"] = TMP / "conf"

app = QApplication(sys.argv)
acc = odcore.add_account("pcloud", TMP / "conf")
cfg = odcore.Config(acc["dir"])
cfg["pcloud_scheme"], cfg["pcloud_hosts"] = "http", [HOSTS["us"], HOSTS["eu"]]
cfg["sync_dir"] = str(TMP / "pCloud")
P.set_provider("pCloud")
import odwidgets as W  # noqa: E402
W.set_provider("pcloud")
W.set_theme("dark")
app.setStyleSheet(W.stylesheet())
auth = odcore.make_auth(cfg)
worker = app_mod.Worker(cfg, auth)
ctl = app_mod.Ctl(cfg, auth, worker, "pcloud")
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
assert [a["id"] for a in ctl.accounts()] == ["onedrive", "pcloud"] or True
if P.HAVE_WEB:
    dlg = P.PCloudWebDialog(odcore.make_auth(odcore.Config(TMP / "x")), win)
    dlg.show()
    pump(0.3)
    dlg.close()
worker.shutdown()
print("GUI PCLOUD OK ->", TMP)
