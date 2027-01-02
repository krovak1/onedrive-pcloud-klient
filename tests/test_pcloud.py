#!/usr/bin/env python3
"""Testy integrace pCloudu proti simulovanému pCloud API (bez internetu a bez účtu)."""
import os
import shutil
import sys
import tempfile
import threading
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent))
sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "src"))
import fakepcloud  # noqa: E402
import odcore  # noqa: E402
import odpcloud  # noqa: E402
from odcore import Config, Engine  # noqa: E402

TMP = Path(tempfile.mkdtemp(prefix="odpc-"))
F, HOSTS = fakepcloud.start()
PW = ("marek@example.com", "tajne")


def env(name, login=True):
    cfg = Config(TMP / name / "conf")
    cfg["provider"], cfg["pcloud_scheme"] = "pcloud", "http"
    cfg["pcloud_hosts"] = [HOSTS["us"], HOSTS["eu"]]
    cfg["sync_dir"] = str(TMP / name / "pCloud")
    auth = odcore.make_auth(cfg)
    if login:
        auth.login(*PW)
    events = []
    eng = Engine(cfg, auth, log=lambda k, m: events.append((k, m)))
    eng.events = events
    return cfg, auth, eng


def root_names():
    return ([v["name"] for i, v in F.folders.items() if v["parent"] == 0 and i != 0]
            + [v["name"] for v in F.files.values() if v["parent"] == 0])


def isolated(name, folder):
    cfg, auth, eng = env(name)
    cfg["exclude"] = [n for n in root_names() if n != folder]
    return cfg, auth, eng


def lw(cfg, rel, data, age=30):
    p = cfg.root / rel
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_bytes(data if isinstance(data, bytes) else data.encode())
    t = time.time() - age
    os.utime(p, (t, t))


def lr(cfg, rel):
    return (cfg.root / rel).read_bytes().decode()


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


@test
def t_login_region_fallback_and_errors():
    cfg, auth, _ = env("login", login=False)
    assert not auth.logged_in()
    auth.login(*PW)                       # účet je v Evropě: první (US) server odmítne, druhý (EU) přijme
    assert auth.logged_in() and auth.host == HOSTS["eu"] and auth.email == PW[0]
    if sys.platform != "win32":
        assert oct(os.stat(auth.file).st_mode & 0o777) == "0o600", "token musí mít práva 600"
    assert odcore.make_auth(cfg).logged_in()                          # přežije restart
    _, a2, _ = env("login2", login=False)
    for args, text in (((PW[0], "spatne"), "Nesprávný e-mail"), (("", ""), "Zadej e-mail")):
        try:
            a2.login(*args)
            raise AssertionError("měl selhat")
        except odcore.AuthError as e:
            assert text in str(e), str(e)
    F.require_tfa = True
    try:
        a2.login(*PW)
        raise AssertionError("měl selhat na dvoufázovém ověření")
    except odcore.AuthError as e:
        assert "dvoufázové" in str(e) and a2.need_code, str(e)
        a2.login(*PW, code="123456")
        assert a2.logged_in()
        a2.logout()
    finally:
        F.require_tfa = False
    a2.login(*PW)
    a2.logout()
    assert not a2.logged_in() and not a2.file.exists()


@test
def t_initial_download_and_idempotent():
    F.put_file("Docs/a.txt", b"alpha")
    F.put_file("Docs/sub/b.txt", b"bravo")
    F.put_file("c.txt", b"charlie")
    F.put_file("empty.txt", b"")
    global CFG, ENG
    CFG, _, ENG = env("main")
    s = ENG.sync_once()
    assert s["down"] == 4 and s["errors"] == 0, s
    assert lr(CFG, "Docs/a.txt") == "alpha" and lr(CFG, "Docs/sub/b.txt") == "bravo"
    assert lr(CFG, "c.txt") == "charlie" and lr(CFG, "empty.txt") == ""
    s = ENG.sync_once()
    assert s["down"] == s["up"] == s["deleted"] == s["conflicts"] == s["errors"] == 0, s


@test
def t_local_changes_upload_without_echo():
    lw(CFG, "New/n.txt", "novy")
    lw(CFG, "Docs/a.txt", "alpha upraveno")
    s = ENG.sync_once()
    assert s["up"] == 2 and s["errors"] == 0, s
    assert F.find("New/n.txt")["data"] == b"novy" and F.find("Docs/a.txt")["data"] == b"alpha upraveno"
    s = ENG.sync_once()                                # vlastní nahrání se nesmí vracet zpět
    assert s["down"] == s["up"] == 0, s


@test
def t_remote_changes_via_diff():
    F.put_file("c.txt", b"charlie v2")
    F.put_file("Docs/new.txt", b"fresh")
    F.delete_file(F.find("Docs/sub/b.txt")["id"])
    a = F.find("Docs/a.txt")
    F.rename_file(a["id"], F.folder_by_path("Docs/sub"), "a2.txt")     # přesun + přejmenování
    s = ENG.sync_once()
    assert s["errors"] == 0, (s, ENG.events)
    assert lr(CFG, "c.txt") == "charlie v2" and lr(CFG, "Docs/new.txt") == "fresh"
    assert not (CFG.root / "Docs/sub/b.txt").exists()
    assert lr(CFG, "Docs/sub/a2.txt") == "alpha upraveno" and not (CFG.root / "Docs/a.txt").exists()


@test
def t_remote_folder_delete_event():
    F.put_file("Tmp/x/1.txt", b"jedna")
    F.put_file("Tmp/y.txt", b"y")
    ENG.sync_once()
    assert (CFG.root / "Tmp/x/1.txt").exists()
    F.delete_folder(F.folder_by_path("Tmp"))             # přijde jen událost smazání složky
    s = ENG.sync_once()
    assert s["errors"] == 0 and not (CFG.root / "Tmp").exists(), (s, ENG.events)


@test
def t_local_delete_propagates():
    (CFG.root / "c.txt").unlink()
    s = ENG.sync_once()
    assert s["deleted"] == 1 and F.find("c.txt") is None, s
    shutil.rmtree(CFG.root / "New")
    ENG.sync_once()
    assert F.folder_by_path("New") is None and F.find("New/n.txt") is None


@test
def t_local_rename_uses_rename_not_upload():
    fid = F.find("Docs/new.txt")["id"]
    up0, rn0 = F.uploads, F.renames
    os.rename(CFG.root / "Docs/new.txt", CFG.root / "Docs/umisteno.txt")
    s = ENG.sync_once()
    assert s["moved"] == 1 and s["up"] == 0 and s["deleted"] == 0 and s["errors"] == 0, s
    assert F.uploads == up0 and F.renames == rn0 + 1
    it = F.find("Docs/umisteno.txt")
    assert it and it["id"] == fid and F.find("Docs/new.txt") is None
    s = ENG.sync_once()
    assert s["down"] == s["up"] == s["moved"] == s["deleted"] == 0, s
    # složka
    sub_id = F.folder_by_path("Docs/sub")
    os.rename(CFG.root / "Docs/sub", CFG.root / "Docs/sub2")
    rn0, up0 = F.renames, F.uploads
    s = ENG.sync_once()
    assert s["moved"] == 1 and s["up"] == 0 and F.renames == rn0 + 1 and F.uploads == up0, s
    assert F.folder_by_path("Docs/sub2") == sub_id and F.folder_by_path("Docs/sub") is None


@test
def t_conflict_keeps_both_versions():
    F.put_file("Cf/n.txt", b"A\nB\nC\n")
    cfg, auth, eng = isolated("cf", "Cf")
    eng.sync_once()
    lw(cfg, "Cf/n.txt", "A\nB lokalni\nC\n")
    F.put_file("Cf/n.txt", b"A\nB serverova\nC\n")
    s = eng.sync_once()
    assert s["conflicts"] == 1 and s["errors"] == 0, s
    assert lr(cfg, "Cf/n.txt") == "A\nB serverova\nC\n"
    copies = [p for p in (cfg.root / "Cf").iterdir() if "konflikt" in p.name]
    assert len(copies) == 1 and copies[0].read_text() == "A\nB lokalni\nC\n"
    st = odcore.ConflictStore(cfg)
    c = st.open_list()[0]
    st.resolve(c["id"], "local")
    s = eng.sync_once()
    assert s["errors"] == 0 and F.find("Cf/n.txt")["data"] == b"A\nB lokalni\nC\n", s


@test
def t_adoption_verifies_content_with_checksum():
    F.put_file("Ad/same.txt", "identický obsah".encode())
    F.put_file("Ad/diff.txt", b"AAAA")
    cfg, auth, eng = isolated("ad", "Ad")
    lw(cfg, "Ad/same.txt", "identický obsah")
    lw(cfg, "Ad/diff.txt", b"BBBB")                      # stejná velikost, jiný obsah
    s = eng.sync_once()
    assert s["conflicts"] == 1 and s["errors"] == 0, (s, eng.events)
    copies = [p.name for p in (cfg.root / "Ad").iterdir() if "konflikt" in p.name]
    assert len(copies) == 1 and copies[0].startswith("diff"), copies
    assert lr(cfg, "Ad/same.txt") == "identický obsah" and (cfg.root / "Ad/diff.txt").read_bytes() == b"AAAA"


@test
def t_parallel_downloads_and_rate_limit():
    for k in range(6):
        F.put_file(f"Par/f{k}.bin", os.urandom(1_000_000))
    F.throttle = 0.04
    try:
        cfg1, _, eng1 = isolated("par1", "Par")
        cfg1["max_parallel"] = 1
        F.max_inflight = 0
        t0 = time.time()
        s1 = eng1.sync_once()
        seq = time.time() - t0
        assert s1["down"] == 6 and F.max_inflight == 1, (s1, F.max_inflight)
        cfg4, _, eng4 = isolated("par4", "Par")
        cfg4["max_parallel"] = 4
        F.max_inflight = 0
        t0 = time.time()
        s4 = eng4.sync_once()
        par = time.time() - t0
        assert s4["down"] == 6 and F.max_inflight >= 2 and par < seq * 0.75, (F.max_inflight, seq, par)
        for k in range(6):
            assert (cfg4.root / f"Par/f{k}.bin").read_bytes() == F.find(f"Par/f{k}.bin")["data"]
    finally:
        F.throttle = 0
    # omezení nahrávání: dva soubory po 150 kB při 200 kB/s sdílené mezi vlákny
    cfg4["limit_up"], cfg4["max_parallel"] = 200, 2
    for k in range(2):
        lw(cfg4, f"Par/u{k}.bin", os.urandom(150_000))
    t0 = time.time()
    s = eng4.sync_once()
    assert s["up"] == 2 and s["errors"] == 0 and time.time() - t0 >= 0.5, s


@test
def t_upload_reports_progress_to_100_percent():
    cfg, auth, eng = isolated("prog", "Prog")
    transfers = []
    eng2 = Engine(cfg, auth, on_transfer=transfers.append)
    eng2.sync_once()
    lw(cfg, "Prog/velky.bin", os.urandom(500_000))
    eng2.sync_once()
    mine = [t for t in transfers if t["path"] == "Prog/velky.bin" and t["dir"] == "up"]
    assert mine and mine[-1]["done"] == mine[-1]["total"] == 500_000, mine[-1:]
    assert F.find("Prog/velky.bin")["data"] == (cfg.root / "Prog/velky.bin").read_bytes()


@test
def t_reset_event_triggers_full_resync():
    F.put_file("Rs/a.txt", b"a")
    cfg, auth, eng = isolated("rs", "Rs")
    eng.sync_once()
    F.emit("reset", {})
    F.put_file("Rs/b.txt", b"b")
    s = eng.sync_once()
    assert s["errors"] == 0 and lr(cfg, "Rs/b.txt") == "b" and lr(cfg, "Rs/a.txt") == "a", (s, eng.events)


@test
def t_expired_token_asks_for_new_login():
    cfg, auth, eng = isolated("tok", "Rs")
    eng.sync_once()
    F.tokens.clear()
    try:
        eng.sync_once()
        raise AssertionError("měl vyhodit AuthError")
    except odcore.AuthError as e:
        assert e.reauth, e
    auth.login(*PW)
    assert eng.sync_once()["errors"] == 0


@test
def t_client_helpers_share_links_folders_and_quota():
    cfg, auth, _ = env("helpers")
    cl = odpcloud.PCloudClient(cfg, auth)
    d = cl.drive()
    assert d["quota"]["total"] > d["quota"]["used"] > 0 and d["owner"]["user"]["displayName"] == PW[0]
    assert "Docs" in cl.child_folders("") and cl.child_folders("Docs") == sorted(cl.child_folders("Docs"), key=str.lower)
    fid = "f" + str(F.find("Docs/a2.txt" if F.find("Docs/a2.txt") else "Docs/umisteno.txt")["id"])
    assert cl.share_link(fid).startswith("https://") and cl.web_url(fid)
    assert "my.pcloud.com" in cl.web_url(fid), "otevření na webu nesmí vytvářet veřejný odkaz"
    assert cl.by_path("Docs/umisteno.txt")["id"] == fid and cl.by_path("Docs/neexistuje.txt") is None
    assert cl.sha1_of(fid)


@test
def t_brand_profiles_and_legacy_migration():
    import subprocess
    home = TMP / "home"
    env_ = dict(os.environ, HOME=str(home), XDG_CONFIG_HOME=str(home / ".config"),
                APPDATA=str(home / ".config"), PYTHONDONTWRITEBYTECODE="1")
    code = ("import sys; sys.path.insert(0, %r); import odbrand; odbrand.use(%r); import odcore; "
            "c = odcore.Config(); print(odcore.CONF_DIR.name, c['provider'], __import__('pathlib').Path(c['sync_dir']).name, odbrand.BRAND['plugin'])")
    src = str(Path(__file__).resolve().parent.parent / "src")
    win = "-Klient" if sys.platform == "win32" else ""
    for brand, want in (("onedrive", f"onedrive-native onedrive OneDrive{win} onedriveoverlay"),
                        ("pcloud", f"pcloud-klient pcloud pCloud{win} pcloudoverlay")):
        out = subprocess.run([sys.executable, "-I", "-c", code % (src, brand)], env=env_, capture_output=True, text=True)
        assert out.stdout.strip() == want, (brand, out.stdout, out.stderr)
    # pCloud z verze 3.4 (druhý účet OneDrive Klienta) se převezme do pCloud Klienta
    legacy = home / ".config" / "onedrive-native" / "accounts" / "pcloud"
    legacy.mkdir(parents=True)
    (legacy / "config.json").write_text('{"provider": "pcloud", "sync_dir": "/tmp/x"}')
    (legacy / "pcloud-token.json").write_text('{"auth": "t"}')
    code2 = ("import sys; sys.path.insert(0, %r); import odbrand; odbrand.use('pcloud'); import odcore; "
             "print(odcore.migrate_legacy(), (odcore.CONF_DIR / 'pcloud-token.json').exists(), odcore.migrate_legacy())")
    out = subprocess.run([sys.executable, "-I", "-c", code2 % src], env=env_, capture_output=True, text=True)
    assert out.stdout.strip() == "True True False", (out.stdout, out.stderr)
    assert (legacy / "pcloud-token.json").exists()          # původní soubory zůstávají


@test
def t_web_login_token_flow():
    cfg = Config(TMP / "web" / "conf")
    cfg["provider"], cfg["pcloud_scheme"] = "pcloud", "http"
    auth = odcore.make_auth(cfg)
    import odpcloud
    assert "client_id=" + odpcloud.DEFAULT_CLIENT_ID in auth.begin_web()["url"]     # vestavěné ID aplikace
    cfg["pcloud_client_id"] = "ABC123"
    flow = auth.begin_web()
    assert "my.pcloud.com/oauth2/authorize" in flow["url"] and "client_id=ABC123" in flow["url"]
    assert "response_type=token" in flow["url"]
    F.tokens["webtok"] = "marek@example.com"
    F.oauth = getattr(F, "oauth", set()) | {"webtok", "brtok"}
    url = f"{flow['redirect']}#access_token=webtok&token_type=bearer&uid=1&state={flow['state']}&locationid=1&hostname={HOSTS['us']}"
    auth.finish_web(flow, url)
    assert auth.logged_in() and auth.email == "marek@example.com" and auth.host == HOSTS["us"] and auth.param == "access_token"
    assert odpcloud.PCloudClient(cfg, auth).call("userinfo")["email"] == "marek@example.com"
    try:
        auth.finish_web(flow, url.replace(flow["state"], "jine"))
        raise AssertionError("špatný state musí selhat")
    except odcore.AuthError:
        pass


@test
def t_browser_oauth_login():
    import threading
    import urllib.request
    cfg = Config(TMP / "brw" / "conf")
    cfg["provider"], cfg["pcloud_scheme"] = "pcloud", "http"
    auth = odcore.make_auth(cfg)
    F.tokens["brtok"] = "marek@example.com"

    def open_url(u):                  # „prohlížeč“: načte stránku přijímače a předá fragment jako JS
        import urllib.parse
        st = urllib.parse.parse_qs(urllib.parse.urlsplit(u).query)["state"][0]
        def go():
            page = urllib.request.urlopen("http://127.0.0.1:53682/", timeout=5).read().decode()
            assert "fetch('/cb?'" in page
            urllib.request.urlopen(f"http://127.0.0.1:53682/cb?access_token=brtok&state={st}&locationid=1&hostname={HOSTS['us']}", timeout=5).read()
        threading.Thread(target=go, daemon=True).start()
    auth.login_browser(open_url, timeout=20)
    assert auth.logged_in() and auth.email == "marek@example.com"


@test
def t_token_from_web_session():
    cfg = Config(TMP / "tok" / "conf")
    cfg["provider"], cfg["pcloud_scheme"] = "pcloud", "http"
    cfg["pcloud_hosts"] = [HOSTS["us"], HOSTS["eu"]]
    auth = odcore.make_auth(cfg)
    try:
        auth.finish_token("neplatny-token")
        raise AssertionError("neplatný token musí selhat")
    except odcore.AuthError:
        pass
    F.tokens["cookie-token"] = "marek@example.com"
    auth.finish_token("cookie-token")
    assert auth.logged_in() and auth.email == "marek@example.com"


@test
def t_root_listing_fallback_when_recursive_refused():
    F.put_file("Fb/a/b.txt", b"hluboko")
    F.put_file("Fb/c.txt", b"x")
    F.no_recursive_root = True
    try:
        cfg, auth, eng = env("fb")
        eng.sync_once()
    finally:
        F.no_recursive_root = False
    root = Path(cfg["sync_dir"])
    assert (root / "Fb/a/b.txt").read_bytes() == b"hluboko" and (root / "Fb/c.txt").exists()


print(f"\nVŠECH {len(passed)} TESTŮ PCLOUDU PROŠLO")
shutil.rmtree(TMP, ignore_errors=True)
