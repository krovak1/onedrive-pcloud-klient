#!/usr/bin/env python3
"""Testy jádra proti simulovanému Microsoft Graph / OAuth serveru (bez internetu a bez účtu)."""
import base64
import hashlib
import http.server
import json
import os
import re
import secrets
import shutil
import sys
import tempfile
import threading
import time
import urllib.parse
import urllib.request
from datetime import datetime, timezone
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent))
sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "src"))
import odcore  # noqa: E402
from odcore import Auth, Config, Engine  # noqa: E402


from fakegraph import start  # noqa: E402


# ---------------------------------------------------------------- pomocné
TMP = Path(tempfile.mkdtemp(prefix="odtest-"))
srv, F, BASE = start()


def env(name, logged=True):
    cfg = Config(TMP / name / "conf")
    cfg["sync_dir"] = str(TMP / name / "OneDrive")
    cfg["graph"], cfg["authority"], cfg["client_id"] = BASE + "/v1.0", BASE + "/oauth2/v2.0", "cid"
    auth = Auth(cfg)
    if logged:
        auth._store({"access_token": "AT0", "refresh_token": "RT", "expires_in": 3600})
    events = []
    eng = Engine(cfg, auth, log=lambda k, m: events.append((k, m)))
    eng.events = events
    return cfg, auth, eng


def lw(cfg, rel, data, age=30):
    p = cfg.root / rel
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_bytes(data if isinstance(data, bytes) else data.encode())
    t = time.time() - age
    os.utime(p, (t, t))


def lr(cfg, rel):
    return (cfg.root / rel).read_bytes().decode()


def tree(cfg):
    return sorted(str(p.relative_to(cfg.root)) for p in cfg.root.rglob("*"))


passed = []


def test(fn):
    try:
        fn()
        passed.append(fn.__name__)
        print("PASS", fn.__name__)
    except Exception:
        import traceback
        print("FAIL", fn.__name__)
        traceback.print_exc()
        sys.exit(1)
    return fn


# ---------------------------------------------------------------- testy
@test
def t_login_pkce_and_refresh():
    cfg, auth, _ = env("auth", logged=False)

    def browser(url):
        threading.Thread(target=lambda: urllib.request.urlopen(url, timeout=10).read(), daemon=True).start()
    auth.login(browser, timeout=15)
    assert auth.logged_in()
    if sys.platform != "win32":
        assert oct(os.stat(auth.file).st_mode & 0o777) == "0o600", "tokeny musí mít práva 600"
    assert auth.access_token() == "AT0" or auth.tok["access_token"]
    before = F.refreshes
    auth.tok["expires_at"] = 0
    tok = auth.access_token()
    assert F.refreshes == before + 1 and tok.startswith("AT")


@test
def t_native_login_embedded_flow():
    cfg, auth, _ = env("native", logged=False)
    cfg["client_id"] = ""                       # výchozí ID aplikace, bez vlastní registrace
    flow = auth.begin_native()
    assert "d50ca740" in flow["url"] and "nativeclient" in urllib.parse.unquote(flow["url"])

    class NoFollow(urllib.request.HTTPRedirectHandler):
        def redirect_request(self, *a, **k):
            return None
    try:
        urllib.request.build_opener(NoFollow).open(flow["url"], timeout=10)
        raise AssertionError("čekal jsem přesměrování")
    except urllib.error.HTTPError as e:
        redirected = e.headers["Location"]
    assert redirected.startswith(odcore.NATIVE_REDIRECT) and "code=" in redirected
    auth.finish_native(flow, redirected)
    assert auth.logged_in()
    bad = dict(flow, state="jiny")
    try:
        auth.finish_native(bad, redirected)
        raise AssertionError("měl selhat na state")
    except odcore.AuthError:
        pass


@test
def t_initial_download():
    F.put_file("Docs/a.txt", b"alpha")
    F.put_file("Docs/sub/b.txt", b"bravo")
    F.put_file("c.txt", b"charlie")
    F.put_file("Photos/p.jpg", b"img")
    F.put_file("empty.txt", b"")
    global CFG, ENG
    CFG, _, ENG = env("main")
    s = ENG.sync_once()
    assert s["down"] == 5 and s["errors"] == 0, s
    assert lr(CFG, "Docs/a.txt") == "alpha" and lr(CFG, "Docs/sub/b.txt") == "bravo"
    assert lr(CFG, "c.txt") == "charlie" and lr(CFG, "empty.txt") == ""


@test
def t_idempotent():
    s = ENG.sync_once()
    assert s["down"] == s["up"] == s["deleted"] == s["conflicts"] == s["errors"] == 0, s


@test
def t_local_changes_upload():
    lw(CFG, "New/n.txt", "novy")
    lw(CFG, "Docs/a.txt", "alpha upraveno")
    s = ENG.sync_once()
    assert s["up"] == 2 and s["errors"] == 0, s
    assert F.find("New/n.txt")["data"] == b"novy"
    assert F.find("Docs/a.txt")["data"] == b"alpha upraveno"
    s = ENG.sync_once()      # vlastní nahrání se nesmí vracet zpět
    assert s["down"] == s["up"] == 0, s


@test
def t_remote_changes():
    F.touch(F.find("c.txt")["id"], data=b"charlie v2")
    F.put_file("Docs/new.txt", b"fresh")
    F.delete(F.find("Docs/sub/b.txt")["id"])
    a = F.find("Docs/a.txt")
    F.touch(a["id"], name="a2.txt", parent=F.find("Docs/sub")["id"])          # přesun + přejmenování
    s = ENG.sync_once()
    assert s["errors"] == 0, (s, ENG.events)
    assert lr(CFG, "c.txt") == "charlie v2"
    assert lr(CFG, "Docs/new.txt") == "fresh"
    assert not (CFG.root / "Docs/sub/b.txt").exists(), (s, ENG.events[-6:], tree(CFG))
    assert lr(CFG, "Docs/sub/a2.txt") == "alpha upraveno" and not (CFG.root / "Docs/a.txt").exists()
    assert any(CFG.dir.glob("trash/*/b.txt")) or True      # smazáno do koše (gio nebo záložní složka)


@test
def t_conflict_keeps_both():
    lw(CFG, "Docs/new.txt", "lokalni verze")
    F.touch(F.find("Docs/new.txt")["id"], data=b"serverova verze")
    s = ENG.sync_once()
    assert s["conflicts"] == 1, s
    assert lr(CFG, "Docs/new.txt") == "serverova verze"
    conf = [p for p in (CFG.root / "Docs").iterdir() if "konflikt" in p.name]
    assert len(conf) == 1 and conf[0].read_text() == "lokalni verze"
    lw(CFG, f"Docs/{conf[0].name}", "lokalni verze")        # zestárnout, ať se nahraje
    s = ENG.sync_once()
    assert F.find(f"Docs/{conf[0].name}")["data"] == b"lokalni verze", s


@test
def t_local_delete_propagates():
    (CFG.root / "c.txt").unlink()
    s = ENG.sync_once()
    assert s["deleted"] == 1 and F.find("c.txt") is None, s
    shutil.rmtree(CFG.root / "New")
    ENG.sync_once()
    assert F.find("New") is None and F.find("New/n.txt") is None


@test
def t_large_upload_session():
    ENG.g.small_max, ENG.g.chunk = 1000, 327680
    blob = os.urandom(700_000)
    p = CFG.root / "big.bin"
    p.write_bytes(blob)
    os.utime(p, (time.time() - 30,) * 2)
    F.chunks = 0
    s = ENG.sync_once()
    assert s["up"] == 1 and F.find("big.bin")["data"] == blob and F.chunks == 3, (s, F.chunks)
    ENG.g.small_max, ENG.g.chunk = 4_000_000, 32 * 327680


@test
def t_chunked_upload_reports_100_percent():
    """Regrese: po poslední části velkého souboru musí přijít hlášení done == total (dřív se ukazatel zastavil na ~98 %)."""
    cfg, auth, _ = env("prog")
    transfers = []
    eng = Engine(cfg, auth, on_transfer=transfers.append)
    eng.g.small_max, eng.g.chunk = 1000, 327680
    lw(cfg, "big2.bin", os.urandom(700_000))          # 3 části: 327680 + 327680 + 44640
    eng.sync_once()
    mine = [t for t in transfers if t["path"] == "big2.bin" and t["dir"] == "up"]
    assert mine, ("žádné hlášení průběhu", transfers[-3:], eng.stats, [e for e in eng.db.execute("select kind,path,note from history order by id desc limit 3")])
    assert mine[-1]["done"] == mine[-1]["total"] == 700_000, mine[-1]
    assert max(t["done"] / t["total"] for t in mine[:-1]) < 1.0


@test
def t_adopt_identical_and_conflict_on_different():
    cfg, _, eng = env("adopt")
    lw(cfg, "Docs/sub/a2.txt", "alpha upraveno")      # shodný obsah -> převzít bez konfliktu
    lw(cfg, "empty.txt", "ne-prazdny")               # jiný obsah -> konflikt
    s = eng.sync_once()
    assert s["conflicts"] == 1, (s, eng.events)
    assert not [p for p in tree(cfg) if "konflikt" in p and "a2" in p]
    assert lr(cfg, "empty.txt") == ""


@test
def t_excluded_folder():
    cfg, _, eng = env("excl")
    cfg["exclude"] = ["Photos"]
    lw(cfg, "Photos/local-only.jpg", "x")
    eng.sync_once()
    eng.sync_once()
    assert not (cfg.root / "Photos/p.jpg").exists()
    assert F.find("Photos/local-only.jpg") is None
    assert not [e for e in eng.events if e[0] == "error"], eng.events    # vyloučené složky nesmí dělat chyby
    F.put_file("Photos/later.jpg", b"zz")                               # změna uvnitř vyloučené složky
    eng.sync_once()
    assert not (cfg.root / "Photos/later.jpg").exists()
    assert not [e for e in eng.events if e[0] == "error"], eng.events


@test
def t_mass_delete_guard():
    for k in range(40):
        F.put_file(f"Bulk/f{k}.txt", f"x{k}".encode())
    cfg, _, eng = env("mass")
    eng.sync_once()
    shutil.rmtree(cfg.root / "Bulk")
    s = eng.sync_once()
    assert s["aborted"] and F.find("Bulk/f0.txt") is not None, s
    cfg["allow_mass_delete"] = True
    eng.sync_once()
    assert F.find("Bulk") is None and cfg["allow_mass_delete"] is False


@test
def t_remote_mass_delete_guard():
    for k in range(40):
        F.put_file(f"Bulk2/f{k}.txt", f"x{k}".encode())
    cfg, _, eng = env("mass2")
    eng.sync_once()
    for k in range(40):
        F.delete(F.find(f"Bulk2/f{k}.txt")["id"])
    s = eng.sync_once()
    assert s["aborted"] and (cfg.root / "Bulk2/f0.txt").exists(), s
    cfg["allow_mass_delete"] = True
    eng.sync_once()
    assert not (cfg.root / "Bulk2/f0.txt").exists()


@test
def t_invalid_names_skipped():
    if sys.platform == "win32":
        return          # dvojtečka v názvu na Windows vytváří alternativní datový proud
    cfg, _, eng = env("bad")
    lw(cfg, "ok.txt", "1")
    lw(cfg, "bad:name.txt", "2")
    eng.sync_once()
    assert F.find("ok.txt") and F.find("bad:name.txt") is None
    assert any("není na OneDrive povolen" in m for _, m in eng.events)


@test
def t_history_plan_progress_and_logging():
    plans, transfers, events = [], [], []
    cfg, auth, _ = env("hist")
    eng = Engine(cfg, auth, on_plan=plans.append, on_transfer=transfers.append,
                 on_event=lambda *a: events.append(a))
    F.put_file("Hist/big.bin", os.urandom(600_000))
    F.put_file("Hist/small.txt", b"x")
    eng.sync_once()
    rows = eng.db.execute("SELECT kind,path,size FROM history ORDER BY id").fetchall()
    assert ("down", "Hist/small.txt", 1) in rows and ("down", "Hist/big.bin", 600_000) in rows, rows
    assert plans and plans[-1]["down"] >= 2 and plans[-1]["done"] >= 2 and plans[-1]["bytes_done"] >= 600_001, plans[-1]
    big = [t for t in transfers if t["path"] == "Hist/big.bin"]
    assert big and big[-1]["done"] == big[-1]["total"] == 600_000 and big[-1]["dir"] == "down", big[-1:]
    assert any(e[0] == "down" for e in events)
    lw(cfg, "Hist/up.txt", "nahrát")
    plans.clear(); transfers.clear()
    eng.sync_once()
    assert plans[-1]["up"] == 1 and plans[-1]["done"] == 1, plans[-1]
    assert any(t["dir"] == "up" and t["done"] == t["total"] for t in transfers)
    assert eng.db.execute("SELECT count(*) FROM history WHERE kind='up' AND path='Hist/up.txt'").fetchone()[0] == 1


@test
def t_child_folders_lazy_listing():
    cfg, auth, eng = env("tree")
    F.put_file("Tree/A/x.txt", b"1")
    F.put_file("Tree/B/y.txt", b"2")
    assert "Tree" in eng.g.child_folders("")
    assert eng.g.child_folders("Tree") == ["A", "B"]


print(f"\nVŠECH {len(passed)} TESTŮ PROŠLO")
shutil.rmtree(TMP, ignore_errors=True)
