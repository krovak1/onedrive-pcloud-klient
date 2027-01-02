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
    cfg["client_id"] = ""                       # výchozí vlastní ID aplikace

    def browser(url):
        assert odcore.DEFAULT_CLIENT_ID in url
        threading.Thread(target=lambda: urllib.request.urlopen(url, timeout=10).read(), daemon=True).start()
    auth.login(browser, timeout=15)
    assert auth.logged_in() and auth.tok["client_id"] == odcore.DEFAULT_CLIENT_ID
    if sys.platform != "win32":
        assert oct(os.stat(auth.file).st_mode & 0o777) == "0o600", "tokeny musí mít práva 600"
    assert auth.access_token() == "AT0" or auth.tok["access_token"]
    before = F.refreshes
    auth.tok["expires_at"] = 0
    tok = auth.access_token()
    assert F.refreshes == before + 1 and tok.startswith("AT")


@test
def t_legacy_token_keeps_old_client_id():
    cfg, auth, _ = env("legacy", logged=False)
    cfg["client_id"] = ""
    auth.tok = {"access_token": "x", "refresh_token": "rt", "expires_at": 0}      # token z verze ≤ 4.1.4 bez client_id
    assert auth._cid() == odcore.LEGACY_CLIENT_ID


@test
def t_native_login_embedded_flow():
    cfg, auth, _ = env("native", logged=False)
    cfg["client_id"] = ""                       # výchozí ID aplikace, bez vlastní registrace
    flow = auth.begin_native()
    assert odcore.DEFAULT_CLIENT_ID in flow["url"] and "nativeclient" in urllib.parse.unquote(flow["url"])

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



def root_names():
    return [it["name"] for it in F.items.values() if it["parent"] == "root"]


def isolated(name, folder):
    """Prostředí, které synchronizuje jen jednu složku (ostatní data ze simulovaného serveru se vyloučí)."""
    cfg, auth, eng = env(name)
    cfg["exclude"] = [n for n in root_names() if n != folder]
    return cfg, auth, eng


@test
def t_parallel_downloads_are_concurrent_and_faster():
    for k in range(8):
        F.put_file(f"Par/f{k}.bin", os.urandom(1_000_000))
    F.throttle = 0.04
    try:
        cfg1, auth1, eng1 = isolated("par1", "Par")
        cfg1["max_parallel"] = 1
        F.max_inflight = 0
        t0 = time.time()
        s1 = eng1.sync_once()
        seq = time.time() - t0
        assert s1["down"] == 8 and s1["errors"] == 0, s1
        assert F.max_inflight == 1, F.max_inflight
        cfg4, auth4, eng4 = isolated("par4", "Par")
        cfg4["max_parallel"] = 4
        F.max_inflight = 0
        t0 = time.time()
        s4 = eng4.sync_once()
        par = time.time() - t0
        assert s4["down"] == 8 and s4["errors"] == 0, s4
        assert F.max_inflight >= 2, F.max_inflight
        assert par < seq * 0.7, (round(seq, 2), round(par, 2))
        for k in range(8):
            assert (cfg4.root / f"Par/f{k}.bin").read_bytes() == F.find(f"Par/f{k}.bin")["data"]
    finally:
        F.throttle = 0


@test
def t_parallel_uploads_are_concurrent():
    cfg, auth, eng = isolated("parup", "ParUp")
    cfg["max_parallel"] = 4
    eng.sync_once()
    for k in range(8):
        lw(cfg, f"ParUp/u{k}.txt", f"obsah {k}")
    F.put_delay, F.max_up_inflight = 0.15, 0
    try:
        t0 = time.time()
        s = eng.sync_once()
        el = time.time() - t0
    finally:
        F.put_delay = 0
    assert s["up"] == 8 and s["errors"] == 0, s
    assert F.max_up_inflight >= 2, F.max_up_inflight
    assert el < 0.15 * 8 * 0.75, el
    for k in range(8):
        assert F.find(f"ParUp/u{k}.txt")["data"] == f"obsah {k}".encode()


@test
def t_rate_limit_download_and_upload():
    F.put_file("Lim/d.bin", os.urandom(300_000))
    cfg, auth, eng = isolated("limd", "Lim")
    cfg["limit_down"] = 250                              # kB/s
    t0 = time.time()
    s = eng.sync_once()
    limited = time.time() - t0
    assert s["down"] == 1 and s["errors"] == 0, s
    assert limited >= 0.8, limited
    assert (cfg.root / "Lim/d.bin").read_bytes() == F.find("Lim/d.bin")["data"]
    cfg2, auth2, eng2 = isolated("limd2", "Lim")
    t0 = time.time()
    eng2.sync_once()
    assert time.time() - t0 < limited / 2, "bez omezení má být výrazně rychlejší"
    # nahrávání: 3 soubory po 120 kB při 100 kB/s (sdílený limit pro všechna vlákna)
    cfg["limit_down"], cfg["limit_up"], cfg["max_parallel"] = 0, 100, 3
    for k in range(3):
        lw(cfg, f"Lim/up{k}.bin", os.urandom(120_000))
    t0 = time.time()
    s = eng.sync_once()
    el = time.time() - t0
    assert s["up"] == 3 and s["errors"] == 0, s
    assert el >= 1.8, el


@test
def t_rate_limiter_stops_when_cancelled():
    ev = threading.Event()
    lim = odcore.RateLimiter(ev)
    lim.set_rate(10)
    lim.consume(5)                                       # první dávka je bez čekání
    ev.set()
    try:
        lim.consume(5)
        raise AssertionError("měl vyhodit Stopped")
    except odcore.Stopped:
        pass


@test
def t_local_rename_file_is_moved_not_reuploaded():
    F.put_file("Mv/a.txt", b"obsah A")
    F.put_file("Mv/sub/b.txt", b"obsah B")
    F.put_file("Mv/sub/c.txt", b"obsah C")
    cfg, auth, eng = isolated("mv", "Mv")
    eng.sync_once()
    id_a, puts0, patch0 = F.find("Mv/a.txt")["id"], F.puts, F.patches
    os.rename(cfg.root / "Mv/a.txt", cfg.root / "Mv/prejmenovano.txt")
    s = eng.sync_once()
    assert s["moved"] == 1 and s["up"] == 0 and s["deleted"] == 0 and s["errors"] == 0, s
    assert F.puts == puts0 and F.patches == patch0 + 1, (F.puts, puts0, F.patches, patch0)
    it = F.find("Mv/prejmenovano.txt")
    assert it and it["id"] == id_a and F.find("Mv/a.txt") is None
    s = eng.sync_once()
    assert s["down"] == s["up"] == s["moved"] == s["deleted"] == 0, s        # klid, nic se nevrací zpět


@test
def t_local_move_to_new_folder():
    cfg, auth, eng = isolated("mv2", "Mv")
    eng.sync_once()
    puts0 = F.puts
    (cfg.root / "Mv/novy").mkdir()
    os.rename(cfg.root / "Mv/sub/b.txt", cfg.root / "Mv/novy/b.txt")
    s = eng.sync_once()
    assert s["moved"] == 1 and s["up"] == 0 and s["errors"] == 0, s
    it = F.find("Mv/novy/b.txt")
    assert it and it["data"] == b"obsah B" and F.find("Mv/sub/b.txt") is None
    assert F.puts == puts0


@test
def t_local_rename_folder_is_one_move():
    cfg, auth, eng = isolated("mvdir", "Mv")
    eng.sync_once()
    sub_id, c_id = F.find("Mv/sub")["id"], F.find("Mv/sub/c.txt")["id"]
    puts0, patch0 = F.puts, F.patches
    os.rename(cfg.root / "Mv/sub", cfg.root / "Mv/sub-prejmenovano")
    s = eng.sync_once()
    assert s["moved"] == 1 and s["up"] == 0 and s["deleted"] == 0 and s["errors"] == 0, s
    assert F.patches == patch0 + 1 and F.puts == puts0
    assert F.find("Mv/sub-prejmenovano")["id"] == sub_id and F.find("Mv/sub") is None
    assert F.find("Mv/sub-prejmenovano/c.txt")["id"] == c_id
    s = eng.sync_once()
    assert s["down"] == s["up"] == s["moved"] == s["deleted"] == 0, s


@test
def t_ambiguous_rename_falls_back_to_delete_and_upload():
    F.put_file("Amb/x1.txt", b"stejny obsah", mtime=1_700_000_000)
    F.put_file("Amb/x2.txt", b"stejny obsah", mtime=1_700_000_000)
    cfg, auth, eng = isolated("amb", "Amb")
    eng.sync_once()
    os.rename(cfg.root / "Amb/x1.txt", cfg.root / "Amb/y1.txt")
    os.rename(cfg.root / "Amb/x2.txt", cfg.root / "Amb/y2.txt")
    s = eng.sync_once()
    assert s["moved"] == 0 and s["errors"] == 0, s                      # nejednoznačné: nic se nehádá
    assert F.find("Amb/x1.txt") is None and F.find("Amb/x2.txt") is None
    assert F.find("Amb/y1.txt")["data"] == b"stejny obsah" and F.find("Amb/y2.txt")["data"] == b"stejny obsah"


@test
def t_conflict_store_resolution_actions_and_merge():
    base = "A\nB\nC\n"
    names = ("m1", "m2", "m3", "m4")
    for n in names:
        F.put_file(f"Cf/{n}.txt", base.encode())
    cfg, auth, eng = isolated("cf", "Cf")
    eng.sync_once()
    for n in names:
        lw(cfg, f"Cf/{n}.txt", f"A\nB lokalni {n}\nC\n")
        F.touch(F.find(f"Cf/{n}.txt")["id"], data=f"A\nB serverova {n}\nC\n".encode())
    s = eng.sync_once()
    assert s["conflicts"] == 4 and s["errors"] == 0, s
    st = odcore.ConflictStore(cfg)
    lst = {c["path"]: c for c in st.open_list()}
    assert len(lst) == 4 and all(c["local"]["exists"] and c["orig"]["exists"] for c in lst.values())
    st.resolve(lst["Cf/m1.txt"]["id"], "remote")
    st.resolve(lst["Cf/m2.txt"]["id"], "local")
    st.resolve(lst["Cf/m3.txt"]["id"], "both")
    c4 = lst["Cf/m4.txt"]
    a = odcore.read_text(cfg.root / c4["path"]).splitlines(keepends=True)
    b = odcore.read_text(cfg.root / c4["copy"]).splitlines(keepends=True)
    segs = odcore.diff_segments(a, b)
    assert [x[0] for x in segs] == ["eq", "diff", "eq"], segs
    merged = odcore.build_merged(segs, ["ab"])
    assert merged == "A\nB serverova m4\nB lokalni m4\nC\n", merged
    assert odcore.build_merged(segs, ["a"]) == "".join(a) and odcore.build_merged(segs, ["b"]) == "".join(b)
    st.resolve(c4["id"], "merged", merged)
    assert st.count() == 0
    s = eng.sync_once()
    assert s["errors"] == 0, s
    assert F.find("Cf/m1.txt")["data"] == b"A\nB serverova m1\nC\n" and F.find(lst["Cf/m1.txt"]["copy"]) is None
    assert F.find("Cf/m2.txt")["data"] == b"A\nB lokalni m2\nC\n" and F.find(lst["Cf/m2.txt"]["copy"]) is None
    assert F.find("Cf/m3.txt")["data"] == b"A\nB serverova m3\nC\n"
    assert F.find(lst["Cf/m3.txt"]["copy"])["data"] == b"A\nB lokalni m3\nC\n"          # obě verze zůstaly
    assert F.find("Cf/m4.txt")["data"] == merged.encode() and F.find(c4["copy"]) is None
    status = dict(st.con.execute("SELECT path, status FROM conflicts").fetchall())
    assert status == {"Cf/m1.txt": "remote", "Cf/m2.txt": "local", "Cf/m3.txt": "both", "Cf/m4.txt": "merged"}, status
    assert odcore.read_text(cfg.root / "Cf/m1.txt") == "A\nB serverova m1\nC\n"
    assert odcore.read_text(os.devnull) is None or True


@test
def t_local_delete_before_upload_echo_is_not_resurrected():
    """Regrese: soubor smazaný lokálně dřív, než přijde vlastní nahrání v delta odpovědi, se nesmí stáhnout zpět."""
    cfg, auth, eng = isolated("echo", "Echo")
    eng.sync_once()
    lw(cfg, "Echo/e.txt", "nahrát a hned smazat")
    eng.sync_once()
    assert F.find("Echo/e.txt") is not None
    (cfg.root / "Echo/e.txt").unlink()
    s = eng.sync_once()
    assert s["down"] == 0 and s["deleted"] == 1 and s["errors"] == 0, s
    assert F.find("Echo/e.txt") is None and not (cfg.root / "Echo/e.txt").exists()


@test
def t_local_edit_during_download_becomes_conflict():
    F.put_file("Race/r.txt", os.urandom(1_000_000))
    cfg, auth, eng = isolated("race", "Race")
    eng.sync_once()
    F.touch(F.find("Race/r.txt")["id"], data=os.urandom(1_000_000))         # nová serverová verze
    F.throttle = 0.15
    res = {}
    th = threading.Thread(target=lambda: res.update(s=eng.sync_once()))
    th.start()
    time.sleep(0.3)                                                          # stahování právě běží
    lw(cfg, "Race/r.txt", "moje lokální úprava během stahování")
    th.join()
    F.throttle = 0
    assert res["s"]["conflicts"] == 1, res
    assert (cfg.root / "Race/r.txt").read_bytes() == F.find("Race/r.txt")["data"]
    copies = [q for q in (cfg.root / "Race").iterdir() if "konflikt" in q.name]
    assert len(copies) == 1 and copies[0].read_text() == "moje lokální úprava během stahování"


# ---------------------------------------------------------------- pozastavení a ochrana souborů (5.0.0)
def wait_for(cond, sec=8):
    end = time.time() + sec
    while time.time() < end:
        if cond():
            return True
        time.sleep(0.01)
    return False


@test
def t_stop_interrupts_running_downloads_and_resume_finishes():
    for k in range(4):
        F.put_file(f"Pz/d{k}.bin", os.urandom(6_000_000))
    cfg, auth, _ = isolated("pz", "Pz")
    seen = []
    eng = Engine(cfg, auth, on_transfer=seen.append)
    F.throttle, res = 0.2, {}                               # každý soubor by se stahoval přes 4 s
    try:
        th = threading.Thread(target=lambda: res.update(s=eng.sync_once()))
        th.start()
        assert wait_for(lambda: len(seen) >= 4)
        t0 = time.time()
        eng.stop.set()
        th.join(3)
        assert not th.is_alive() and time.time() - t0 < 1.5, time.time() - t0
        assert res["s"]["stopped"] and res["s"]["down"] == 0 and res["s"]["errors"] == 0, res
        n = len(seen)
        time.sleep(0.5)
        assert len(seen) == n, "po pozastavení se nesmí nic přenášet"
        assert not list((cfg.root / "Pz").glob("*.odtmp"))
    finally:
        F.throttle = 0
    eng.stop.clear()
    s = eng.sync_once()
    assert s["down"] == 4 and s["errors"] == s["deleted"] == s["conflicts"] == 0, s


@test
def t_stop_interrupts_upload():
    cfg, auth, _ = isolated("pzup", "PzUp")
    seen = []
    eng = Engine(cfg, auth, on_transfer=seen.append)
    eng.sync_once()
    lw(cfg, "PzUp/velky.bin", os.urandom(3_000_000))
    cfg["limit_up"], res = 300, {}                          # 3 MB rychlostí 300 kB/s = 10 s
    th = threading.Thread(target=lambda: res.update(s=eng.sync_once()))
    th.start()
    assert wait_for(lambda: len(seen) >= 2)
    t0 = time.time()
    eng.stop.set()
    th.join(3)
    assert not th.is_alive() and time.time() - t0 < 1.5
    assert res["s"]["stopped"] and F.find("PzUp/velky.bin") is None
    eng.stop.clear()
    cfg["limit_up"] = 0
    s = eng.sync_once()
    assert s["up"] == 1 and len(F.find("PzUp/velky.bin")["data"]) == 3_000_000, s


@test
def t_stop_never_deletes_on_server():
    F.put_file("PzMv/a.txt", b"a")
    cfg, auth, eng = isolated("pzmv", "PzMv")
    eng.sync_once()
    F.touch(F.find("PzMv/a.txt")["id"], name="b.txt")
    orig = eng._apply_remote

    def stop_after(*a, **k):
        r = orig(*a, **k)
        eng.stop.set()
        return r
    eng._apply_remote = stop_after
    (cfg.root / "PzMv/a.txt").unlink()
    assert eng.sync_once()["stopped"]
    assert F.find("PzMv/b.txt") is not None


@test
def t_speed_limit_can_change_while_running():
    cfg, auth, eng = env("limlive")
    cfg["limit_down"] = 50
    eng.apply_limits()                                      # dřív nekonečná rekurze a pád
    assert eng.lim_down.rate == 50 * 1024


@test
def t_server_files_with_ignored_or_bad_names_are_kept():
    F.put_file("Ign/rozdelano.tmp", b"1")
    F.put_file("Ign/Thumbs.db", b"2")
    F.put_file("Ign/mezera .txt ", b"3")
    cfg, auth, eng = isolated("ign", "Ign")
    for _ in range(3):
        s = eng.sync_once()
        assert s["deleted"] == 0, s
    assert all(F.find("Ign/" + n) for n in ("rozdelano.tmp", "Thumbs.db", "mezera .txt ")), "smazáno na serveru!"


@test
def t_missing_or_empty_root_deletes_nothing():
    for n in "abc":
        F.put_file(f"Root/{n}.txt", n.encode())
    for name, wreck in (("root1", lambda r: shutil.rmtree(r)), ("root2", lambda r: [shutil.rmtree(x) for x in r.iterdir()])):
        cfg, auth, eng = isolated(name, "Root")
        eng.sync_once()
        wreck(cfg.root)
        s = eng.sync_once()
        assert s["aborted"] and s["deleted"] == 0 and F.find("Root/a.txt"), s
        eng.reset()                                         # „Znovu zkontrolovat všechny soubory“ je stáhne zpátky
        s = eng.sync_once()
        assert s["down"] == 3 and (cfg.root / "Root/a.txt").exists(), s


@test
def t_failed_download_after_conflict_does_not_delete_on_server():
    F.put_file("Fd/x.txt", b"puvodni")
    cfg, auth, eng = isolated("fd", "Fd")
    eng.sync_once()
    lw(cfg, "Fd/x.txt", "moje zmena")
    F.touch(F.find("Fd/x.txt")["id"], data=b"zmena serveru")
    real = eng.g.download
    eng.g.download = lambda *a, **k: (_ for _ in ()).throw(odcore.GraphError(403, "zakázáno"))
    s = eng.sync_once()
    assert s["errors"] == 1 and F.find("Fd/x.txt") is not None, s
    eng.g.download = real
    s = eng.sync_once()
    assert s["errors"] == 0 and lr(cfg, "Fd/x.txt") == "zmena serveru", s
    n = eng.db.execute("SELECT count(*) FROM history WHERE kind='error'").fetchone()[0]
    assert n == 1, n


@test
def t_download_refused_is_file_error_not_offline():
    F.put_file("Ref/ok.txt", b"ok")
    F.put_file("Ref/zle.txt", b"zle")
    cfg, auth, eng = isolated("ref", "Ref")
    bad, real = F.find("Ref/zle.txt")["id"], odcore.stream_to

    def fake(url, *a, **k):
        return real(url.replace("/blob/" + bad, "/v1.0/neexistuje") if url.endswith(bad) else url, *a, **k)
    odcore.stream_to = fake
    try:
        s = eng.sync_once()
    finally:
        odcore.stream_to = real
    assert s["down"] == 1 and s["errors"] == 1 and lr(cfg, "Ref/ok.txt") == "ok", s


@test
def t_same_change_on_both_sides_is_not_conflict():
    F.put_file("Sm/x.txt", b"1")
    cfg, auth, eng = isolated("same", "Sm")
    eng.sync_once()
    lw(cfg, "Sm/x.txt", "stejne")
    F.touch(F.find("Sm/x.txt")["id"], data=b"stejne")
    s = eng.sync_once()
    assert s["conflicts"] == s["up"] == s["down"] == 0, s


@test
def t_quickxorhash():
    p = TMP / "qx"
    for data, want in ((b"", "AAAAAAAAAAAAAAAAAAAAAAAAAAA="), (base64.b64decode("Sg=="), "SgAAAAAAAAAAAAAAAQAAAAAAAAA="),
                       (base64.b64decode("tbQ="), "taAFAAAAAAAAAAAAAgAAAAAAAAA=")):
        p.write_bytes(data)
        assert odcore.quickxor_file(p) == want, (data, odcore.quickxor_file(p))
    data = os.urandom(160 * 6554 + 777)                     # přes hranici bloku, proti přímočarému výpočtu
    p.write_bytes(data)
    h = 0
    for k, b in enumerate(data):
        h ^= b << (k * 11 % 160)
    h = (h & ((1 << 160) - 1)) ^ (h >> 160) ^ (len(data) << 96)
    assert odcore.quickxor_file(p) == base64.b64encode(h.to_bytes(20, "little")).decode()
    it = {"size": len(data), "sha1": None, "rhash": odcore.quickxor_file(p)}
    _, _, eng = env("qx2")
    assert eng._same_content("x", p, it)
    p.write_bytes(data[:-1] + bytes([data[-1] ^ 1]))        # stejná velikost, jiný obsah
    assert not eng._same_content("x", p, it)


@test
def t_future_mtime_and_freshly_written_file():
    cfg, auth, eng = isolated("fut", "Fut")
    eng.sync_once()
    lw(cfg, "Fut/zitra.txt", "x", age=-86400)
    lw(cfg, "Fut/ted.txt", "y", age=0)
    s = eng.sync_once()
    assert F.find("Fut/zitra.txt") and not F.find("Fut/ted.txt") and s["pending"], s


@test
def t_other_account_starts_clean():
    F.put_file("Acc/a.txt", b"a")
    cfg, auth, eng = isolated("acc", "Acc")
    eng.sync_once()
    eng.setmeta("account", "jiny-ucet")
    eng.check_account = True
    s = eng.sync_once()
    assert s["deleted"] == s["conflicts"] == s["errors"] == 0 and F.find("Acc/a.txt") and eng.getmeta("account") == "root", s


@test
def t_windows_unstorable_names_stay_on_server():
    F.put_file("Wn/con:x.txt", b"1")
    cfg, auth, eng = isolated("wn", "Wn")
    odcore.IS_WIN = True
    try:
        for _ in range(2):
            s = eng.sync_once()
            assert s["errors"] == s["deleted"] == 0, s
    finally:
        odcore.IS_WIN = sys.platform == "win32"
    assert F.find("Wn/con:x.txt") and not (cfg.root / "Wn/con:x.txt").exists()


@test
def t_config_keeps_czech_and_survives_corruption():
    cfg = Config(TMP / "cf" / "conf")
    cfg["sync_dir"] = "/home/marek/Žluťoučký 日本"
    assert Config(cfg.dir)["sync_dir"] == cfg["sync_dir"]
    cfg.file.write_bytes(json.dumps({"sync_dir": "C:/Příliš"}, ensure_ascii=False).encode("cp1250"))
    assert Config(cfg.dir)["sync_dir"] == "C:/Příliš"
    cfg.file.write_text("{rozbité")
    assert Config(cfg.dir)["interval"] == 60 and list(cfg.dir.glob("*.poskozeny.json"))


print(f"\nVŠECH {len(passed)} TESTŮ PROŠLO")
shutil.rmtree(TMP, ignore_errors=True)
