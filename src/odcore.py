"""odcore – OneDrive klient od nuly: OAuth2 (PKCE + loopback), Microsoft Graph, obousměrná synchronizace.

Bez externích závislostí (jen standardní knihovna). GUI je zvlášť (onedrive-native.py).
"""
import base64
import fnmatch
import hashlib
import http.server
import json
import logging
import os
import re
import secrets
import shutil
import sqlite3
import subprocess
import sys
import threading
import time
import urllib.error
import urllib.parse
import urllib.request
from collections import defaultdict
from datetime import datetime
from logging.handlers import RotatingFileHandler
from pathlib import Path

log = logging.getLogger("odnative")
IS_WIN = sys.platform == "win32"


def dolphin_plugin_installed():
    """Je nainstalovaný volitelný plugin pro Dolphin (overlay ikony)? Aplikace funguje i bez něj."""
    if IS_WIN:
        return False
    import glob
    pats = ("/usr/lib*/qt6/plugins/kf6/overlayicon/onedriveoverlay.so",
            "/usr/lib/*/qt6/plugins/kf6/overlayicon/onedriveoverlay.so",
            "/usr/local/lib*/qt6/plugins/kf6/overlayicon/onedriveoverlay.so")
    return any(glob.glob(x) for x in pats)


def _conf_root():
    if IS_WIN:
        return Path(os.environ.get("APPDATA") or Path.home() / "AppData" / "Roaming")
    return Path(os.environ.get("XDG_CONFIG_HOME", Path.home() / ".config"))


CONF_DIR = _conf_root() / "onedrive-native"
SCOPES = "Files.ReadWrite Files.ReadWrite.All Sites.ReadWrite.All offline_access"
# Veřejné ID aplikace open-source klienta abraunegg/onedrive (registrované pro osobní i pracovní účty).
# Díky němu není potřeba vlastní registrace; přesměrování je na "nativeclient" a zachytává ho vestavěné okno.
DEFAULT_CLIENT_ID = "d50ca740-c83f-4d1b-b616-12c519384f0c"
NATIVE_REDIRECT = "https://login.microsoftonline.com/common/oauth2/nativeclient"
IGNORE = ("~$*", ".~lock.*", "*.odtmp", "*.part", "*.crdownload", ".DS_Store",
          "Thumbs.db", "desktop.ini", "*.tmp")
BAD_CHARS = set('"*:<>?/\\|')
LABELS = {"down": "Staženo", "up": "Nahráno", "del": "Smazáno", "move": "Přesunuto",
          "conflict": "Konflikt", "error": "Chyba"}
LEVELS = {"error": logging.ERROR, "conflict": logging.WARNING}


def setup_logging(conf_dir, level="INFO"):
    """Soubor s logem (rotace 3 × 1 MB) v konfigurační složce."""
    log.setLevel(logging.DEBUG)
    for h in list(log.handlers):
        if getattr(h, "_od_file", False):
            log.removeHandler(h)
    fh = RotatingFileHandler(Path(conf_dir) / "onedrive-klient.log", maxBytes=1_000_000, backupCount=3,
                             encoding="utf-8")
    fh._od_file = True
    fh.setLevel(getattr(logging, level.upper(), logging.INFO))
    fh.setFormatter(logging.Formatter("%(asctime)s  %(levelname)-7s %(message)s", "%Y-%m-%d %H:%M:%S"))
    log.addHandler(fh)


# ---------------------------------------------------------------- výjimky
class AuthError(Exception):
    def __init__(self, msg, reauth=False):
        super().__init__(msg)
        self.reauth = reauth


class NetError(Exception):
    pass


class GraphError(Exception):
    def __init__(self, status, msg, code=""):
        super().__init__(f"{status} {code} {msg}".strip())
        self.status, self.code = status, code


class ResyncRequired(Exception):
    pass


class SyncAbort(Exception):
    pass


# ---------------------------------------------------------------- konfigurace
class Config:
    DEFAULTS = {
        "client_id": "", "tenant": "common",
        "sync_dir": str(Path.home() / ("OneDrive-Klient" if IS_WIN else "OneDrive")),
        "exclude": [], "interval": 60,
        "authority": "", "graph": "https://graph.microsoft.com/v1.0",
        "allow_mass_delete": False,
        "theme": "dark", "notifications": True, "realtime": True, "log_level": "INFO",
    }

    def __init__(self, conf_dir=CONF_DIR):
        self.dir = Path(conf_dir)
        self.dir.mkdir(parents=True, exist_ok=True)
        self.file = self.dir / "config.json"
        self.data = json.loads(json.dumps(self.DEFAULTS))
        if self.file.exists():
            try:
                self.data.update(json.loads(self.file.read_text()))
            except (OSError, ValueError):
                pass

    def __getitem__(self, k):
        return self.data[k]

    def __setitem__(self, k, v):
        self.data[k] = v
        self.save()

    def save(self):
        tmp = self.file.with_suffix(".tmp")
        tmp.write_text(json.dumps(self.data, indent=1, ensure_ascii=False))
        tmp.replace(self.file)

    @property
    def authority(self):
        return self.data["authority"] or f"https://login.microsoftonline.com/{self.data['tenant']}/oauth2/v2.0"

    @property
    def root(self):
        return Path(self.data["sync_dir"]).expanduser()


# ---------------------------------------------------------------- OAuth2
def _b64u(b):
    return base64.urlsafe_b64encode(b).rstrip(b"=").decode()


def _form_post(url, data, timeout=30):
    req = urllib.request.Request(url, urllib.parse.urlencode(data).encode(),
                                 {"Content-Type": "application/x-www-form-urlencoded"})
    try:
        with urllib.request.urlopen(req, timeout=timeout) as r:
            return json.load(r)
    except urllib.error.HTTPError as e:
        try:
            err = json.load(e)
        except ValueError:
            err = {}
        code = err.get("error", "")
        raise AuthError(err.get("error_description") or code or f"HTTP {e.code}",
                        reauth=code in ("invalid_grant", "interaction_required")) from None
    except (urllib.error.URLError, TimeoutError, OSError) as e:
        raise NetError(str(getattr(e, "reason", e))) from None


PAGE = ("<!doctype html><meta charset=utf-8><title>OneDrive Klient</title>"
        "<body style='font-family:sans-serif;background:#1b1f24;color:#e6edf3;text-align:center;padding-top:15vh'>"
        "<h1>{h}</h1><p>{p}</p>")


class _Callback(http.server.BaseHTTPRequestHandler):
    def do_GET(self):
        q = {k: v[0] for k, v in urllib.parse.parse_qs(urllib.parse.urlsplit(self.path).query).items()}
        if "code" in q or "error" in q:
            self.server.result = q
            self.server.done.set()
            body = PAGE.format(h="Přihlášení dokončeno", p="Toto okno můžeš zavřít.") if "code" in q else \
                PAGE.format(h="Přihlášení selhalo", p=q.get("error_description", q.get("error", "")))
            code = 200
        else:
            body, code = "", 404
        data = body.encode()
        self.send_response(code)
        self.send_header("Content-Type", "text/html; charset=utf-8")
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)

    def log_message(self, *a):
        pass


class Auth:
    def __init__(self, cfg):
        self.cfg = cfg
        self.file = cfg.dir / "tokens.json"
        self.lock = threading.Lock()
        try:
            self.tok = json.loads(self.file.read_text())
        except (OSError, ValueError):
            self.tok = {}

    def logged_in(self):
        return bool(self.tok.get("refresh_token"))

    def logout(self):
        self.tok = {}
        self.file.unlink(missing_ok=True)

    def _store(self, tok):
        self.tok = {
            "access_token": tok["access_token"],
            "refresh_token": tok.get("refresh_token") or self.tok.get("refresh_token"),
            "expires_at": time.time() + int(tok.get("expires_in", 3600)),
        }
        tmp = self.file.with_suffix(".tmp")
        fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
        with os.fdopen(fd, "w") as f:
            json.dump(self.tok, f)
        tmp.replace(self.file)

    def _cid(self):
        return self.cfg["client_id"] or DEFAULT_CLIENT_ID

    def begin_native(self):
        """Začátek přihlášení ve vestavěném okně (bez vlastní registrace): vrátí URL stránky Microsoftu."""
        verifier = _b64u(secrets.token_bytes(48))
        state = _b64u(secrets.token_bytes(12))
        url = self.cfg.authority + "/authorize?" + urllib.parse.urlencode({
            "client_id": self._cid(), "response_type": "code", "redirect_uri": NATIVE_REDIRECT,
            "response_mode": "query", "scope": SCOPES, "state": state,
            "code_challenge": _b64u(hashlib.sha256(verifier.encode()).digest()),
            "code_challenge_method": "S256", "prompt": "select_account"})
        return {"url": url, "verifier": verifier, "state": state}

    def finish_native(self, flow, redirected_url):
        """Dokončení: z adresy, na kterou Microsoft přesměroval, vezme kód a vymění ho za tokeny."""
        q = {k: v[0] for k, v in urllib.parse.parse_qs(urllib.parse.urlsplit(redirected_url).query).items()}
        if "error" in q:
            raise AuthError(q.get("error_description") or q["error"])
        if q.get("state") != flow["state"]:
            raise AuthError("Neplatná odpověď přihlášení (state)")
        if "code" not in q:
            raise AuthError("Odpověď neobsahuje kód")
        with self.lock:
            self._store(_form_post(self.cfg.authority + "/token", {
                "client_id": self._cid(), "grant_type": "authorization_code", "code": q["code"],
                "redirect_uri": NATIVE_REDIRECT, "code_verifier": flow["verifier"], "scope": SCOPES}))

    def login(self, open_url, timeout=300, cancel=None):
        """Authorization Code + PKCE, přesměrování na http://localhost:<port> (kód zachytí lokální server)."""
        cid = self.cfg["client_id"]
        if not cid:
            raise AuthError("Chybí Client ID aplikace")
        verifier = _b64u(secrets.token_bytes(48))
        challenge = _b64u(hashlib.sha256(verifier.encode()).digest())
        state = _b64u(secrets.token_bytes(12))
        srv = http.server.ThreadingHTTPServer(("127.0.0.1", 0), _Callback)
        srv.done, srv.result = threading.Event(), None
        threading.Thread(target=srv.serve_forever, daemon=True).start()
        redirect = f"http://localhost:{srv.server_address[1]}"
        url = self.cfg.authority + "/authorize?" + urllib.parse.urlencode({
            "client_id": cid, "response_type": "code", "redirect_uri": redirect,
            "response_mode": "query", "scope": SCOPES, "state": state,
            "code_challenge": challenge, "code_challenge_method": "S256", "prompt": "select_account"})
        try:
            open_url(url)
            t0 = time.time()
            while not srv.done.wait(0.3):
                if time.time() - t0 > timeout or (cancel is not None and cancel.is_set()):
                    raise AuthError("Přihlášení vypršelo nebo bylo zrušeno")
        finally:
            srv.shutdown()
            srv.server_close()
        r = srv.result
        if r.get("state") != state:
            raise AuthError("Neplatná odpověď přihlášení (state)")
        if "error" in r:
            raise AuthError(r.get("error_description") or r["error"])
        with self.lock:
            self._store(_form_post(self.cfg.authority + "/token", {
                "client_id": cid, "grant_type": "authorization_code", "code": r["code"],
                "redirect_uri": redirect, "code_verifier": verifier, "scope": SCOPES}))

    def access_token(self):
        with self.lock:
            if self.tok.get("access_token") and time.time() < self.tok.get("expires_at", 0) - 120:
                return self.tok["access_token"]
            rt = self.tok.get("refresh_token")
            if not rt:
                raise AuthError("Nepřihlášeno", reauth=True)
            self._store(_form_post(self.cfg.authority + "/token", {
                "client_id": self._cid(), "grant_type": "refresh_token",
                "refresh_token": rt, "scope": SCOPES}))
            return self.tok["access_token"]

    def invalidate(self):
        self.tok["expires_at"] = 0


# ---------------------------------------------------------------- Graph API
class _NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, *a, **k):
        return None


_opener = urllib.request.build_opener(_NoRedirect)


def _errmsg(payload):
    try:
        e = json.loads(payload)["error"]
        return e.get("message", ""), e.get("code", "")
    except (ValueError, KeyError, TypeError):
        return payload[:200].decode(errors="replace") if payload else "", ""


class Graph:
    small_max = 4_000_000          # limit jednoduchého nahrání
    chunk = 32 * 327680            # násobek 320 KiB (požadavek Graph)

    def __init__(self, cfg, auth):
        self.cfg, self.auth = cfg, auth

    def _url(self, p):
        return p if p.startswith("http") else self.cfg["graph"] + p

    def req(self, method, url, body=None, headers=None, auth=True):
        url = self._url(url)
        h = dict(headers or {})
        data = body
        if isinstance(body, (dict, list)):
            data = json.dumps(body).encode()
            h["Content-Type"] = "application/json"
        for attempt in range(6):
            if auth:
                h["Authorization"] = "Bearer " + self.auth.access_token()
            rq = urllib.request.Request(url, data, h, method=method)
            try:
                r = _opener.open(rq, timeout=60)
                status, hdr, payload = r.status, r.headers, r.read()
            except urllib.error.HTTPError as e:
                status, hdr, payload = e.code, e.headers, e.read()
            except (urllib.error.URLError, TimeoutError, ConnectionError, OSError) as e:
                if attempt < 3:
                    time.sleep(2 ** attempt)
                    continue
                raise NetError(str(getattr(e, "reason", e))) from None
            if status in (429, 502, 503, 504) and attempt < 5:
                try:
                    wait = int(hdr.get("Retry-After", 2 ** attempt))
                except ValueError:
                    wait = 2 ** attempt
                time.sleep(min(wait, 60))
                continue
            if status == 401 and auth and attempt < 2:
                self.auth.invalidate()
                continue
            log.debug("%s %s → %s", method, url.split("?")[0][:140], status)
            return status, hdr, payload
        raise NetError("Příliš mnoho pokusů")

    def j(self, method, url, body=None, ok=(200, 201, 202, 204), **kw):
        st, _, p = self.req(method, url, body, **kw)
        if st not in ok:
            msg, code = _errmsg(p)
            raise GraphError(st, msg, code)
        return json.loads(p) if p else {}

    # --- informace
    def me(self):
        return self.j("GET", "/me")

    def drive(self):
        return self.j("GET", "/me/drive")

    def root_id(self):
        return self.j("GET", "/me/drive/root")["id"]

    def root_folders(self):
        return self.child_folders("")

    def child_folders(self, rel=""):
        base = f"/me/drive/root:/{urllib.parse.quote(rel)}:/children" if rel else "/me/drive/root/children"
        out, url = [], base + "?$select=id,name,folder&$top=200"
        while url:
            d = self.j("GET", url)
            out += [x["name"] for x in d.get("value", []) if "folder" in x]
            url = d.get("@odata.nextLink")
        return sorted(out, key=str.lower)

    def by_path(self, rel):
        st, _, p = self.req("GET", f"/me/drive/root:/{urllib.parse.quote(rel)}")
        if st == 404:
            return None
        if st != 200:
            raise GraphError(st, *_errmsg(p))
        return json.loads(p)

    def share_link(self, item_id):
        for scope in ("anonymous", "organization"):
            st, _, p = self.req("POST", f"/me/drive/items/{item_id}/createLink", {"type": "view", "scope": scope})
            if st in (200, 201):
                return json.loads(p)["link"]["webUrl"]
        raise GraphError(st, *_errmsg(p))

    def web_url(self, item_id):
        return self.j("GET", f"/me/drive/items/{item_id}?$select=webUrl")["webUrl"]

    # --- delta
    def delta(self, link=None):
        url, items = link or "/me/drive/root/delta", []
        while True:
            st, _, p = self.req("GET", url)
            if st == 410:
                raise ResyncRequired()
            if st != 200:
                raise GraphError(st, *_errmsg(p))
            d = json.loads(p)
            items += d.get("value", [])
            if d.get("@odata.nextLink"):
                url = d["@odata.nextLink"]
                continue
            return items, d.get("@odata.deltaLink")

    # --- přenosy
    def download(self, item_id, dest, progress=None):
        st, hdr, p = self.req("GET", f"/me/drive/items/{item_id}/content")
        if st == 200:
            Path(dest).write_bytes(p)
            if progress:
                progress(len(p))
            return
        if st not in (301, 302, 303, 307, 308):
            raise GraphError(st, *_errmsg(p))
        loc = hdr["Location"]
        for attempt in range(3):
            try:
                done = 0
                with urllib.request.urlopen(urllib.request.Request(loc), timeout=60) as r, open(dest, "wb") as f:
                    while True:
                        b = r.read(256 * 1024)
                        if not b:
                            break
                        f.write(b)
                        done += len(b)
                        if progress:
                            progress(done)
                return
            except (urllib.error.URLError, TimeoutError, ConnectionError, OSError) as e:
                if attempt == 2:
                    raise NetError(str(getattr(e, "reason", e))) from None
                time.sleep(2 ** attempt)

    def upload(self, rel, local, progress=None):
        size = os.path.getsize(local)
        qp = urllib.parse.quote(rel)
        if size <= self.small_max:
            item = self.j("PUT", f"/me/drive/root:/{qp}:/content?@microsoft.graph.conflictBehavior=replace",
                          Path(local).read_bytes(), ok=(200, 201),
                          headers={"Content-Type": "application/octet-stream"})
            if progress:
                progress(size, size)
            return item
        s = self.j("POST", f"/me/drive/root:/{qp}:/createUploadSession",
                   {"item": {"@microsoft.graph.conflictBehavior": "replace"}})
        sent = 0
        with open(local, "rb") as f:
            while sent < size:
                chunk = f.read(self.chunk)
                end = sent + len(chunk) - 1
                st, _, p = self.req("PUT", s["uploadUrl"], chunk, auth=False, headers={
                    "Content-Range": f"bytes {sent}-{end}/{size}", "Content-Type": "application/octet-stream"})
                if st in (200, 201):
                    if progress:
                        progress(size, size)          # poslední část: dokončeno
                    return json.loads(p)
                if st != 202:
                    raise GraphError(st, *_errmsg(p))
                sent = end + 1
                if progress:
                    progress(sent, size)
        raise GraphError(0, "Nahrávání neskončilo")

    def mkdir(self, rel):
        parent, _, name = rel.rpartition("/")
        url = f"/me/drive/root:/{urllib.parse.quote(parent)}:/children" if parent else "/me/drive/root/children"
        st, _, p = self.req("POST", url, {"name": name, "folder": {}, "@microsoft.graph.conflictBehavior": "fail"})
        if st == 409:
            item = self.by_path(rel)
            if item:
                return item
        if st not in (200, 201):
            raise GraphError(st, *_errmsg(p))
        return json.loads(p)

    def delete(self, item_id):
        st, _, p = self.req("DELETE", f"/me/drive/items/{item_id}")
        if st not in (200, 204, 404):
            raise GraphError(st, *_errmsg(p))


# ---------------------------------------------------------------- pomocné funkce
def parse_ts(s):
    if not s:
        return None
    s = re.sub(r"(\.\d{6})\d+", r"\1", s.replace("Z", "+00:00"))
    try:
        return datetime.fromisoformat(s).timestamp()
    except ValueError:
        return None


def ignored(name):
    return any(fnmatch.fnmatch(name, p) for p in IGNORE)


def bad_name(name):
    return (any(c in BAD_CHARS for c in name) or name.endswith((" ", ".")) or name.startswith(" ")
            or len(name) > 255)


def sha1_file(path):
    h = hashlib.sha1()
    with open(path, "rb") as f:
        for b in iter(lambda: f.read(1 << 20), b""):
            h.update(b)
    return h.hexdigest()


def sig(path):
    st = os.stat(path)
    return (st.st_size, st.st_mtime_ns)


SCHEMA = """
CREATE TABLE IF NOT EXISTS items(id TEXT PRIMARY KEY, parent_id TEXT, name TEXT, is_dir INTEGER,
  size INTEGER, etag TEXT, rhash TEXT, lsize INTEGER, lmtime INTEGER);
CREATE TABLE IF NOT EXISTS meta(k TEXT PRIMARY KEY, v TEXT);
CREATE TABLE IF NOT EXISTS history(id INTEGER PRIMARY KEY AUTOINCREMENT, ts REAL, kind TEXT, path TEXT,
  size INTEGER, note TEXT);
CREATE INDEX IF NOT EXISTS history_ts ON history(ts);
"""
COLS = ("id", "parent_id", "name", "is_dir", "size", "etag", "rhash", "lsize", "lmtime")


# ---------------------------------------------------------------- synchronizační engine
class Engine:
    def __init__(self, cfg, auth, graph=None, log=None, on_active=None, on_event=None,
                 on_transfer=None, on_plan=None):
        self.cfg, self.auth = cfg, auth
        self.g = graph or Graph(cfg, auth)
        self.log_cb = log or (lambda kind, msg: None)
        self.on_active = on_active or (lambda paths: None)
        self.on_event = on_event or (lambda kind, path, size, note: None)
        self.on_transfer = on_transfer or (lambda info: None)
        self.on_plan = on_plan or (lambda plan: None)
        self.db = sqlite3.connect(cfg.dir / "state.db", check_same_thread=False)
        self.db.execute("PRAGMA journal_mode=WAL")
        self.db.execute("PRAGMA synchronous=NORMAL")
        self.db.executescript(SCHEMA)
        self._tp = self._lc = 0.0
        self._tp_path = None
        self._last_prog = None
        self.plan = dict(down=0, up=0, done=0, bytes=0, bytes_done=0)
        self.stop = threading.Event()
        self.items, self.base, self.root_id = {}, {}, None
        self.active = set()
        self.warned = set()
        self.stats = {}

    # --- databáze
    def getmeta(self, k):
        r = self.db.execute("SELECT v FROM meta WHERE k=?", (k,)).fetchone()
        return r[0] if r else None

    def setmeta(self, k, v):
        if v is None:
            self.db.execute("DELETE FROM meta WHERE k=?", (k,))
        else:
            self.db.execute("INSERT OR REPLACE INTO meta VALUES(?,?)", (k, v))

    def _load(self):
        self.items = {r[0]: dict(zip(COLS, r)) for r in self.db.execute(f"SELECT {','.join(COLS)} FROM items")}
        self.root_id = self.getmeta("root_id")

    def put(self, row):
        self.items[row["id"]] = row
        self.db.execute(f"INSERT OR REPLACE INTO items VALUES({','.join('?' * len(COLS))})",
                        tuple(row[c] for c in COLS))

    def drop(self, i):
        self.items.pop(i, None)
        self.db.execute("DELETE FROM items WHERE id=?", (i,))

    def reset(self):
        self.db.execute("DELETE FROM items")
        self.db.execute("DELETE FROM meta")
        self.db.commit()

    def path_of(self, i):
        parts, cur = [], i
        for _ in range(256):
            if cur is None or cur == self.root_id:
                return "/".join(reversed(parts))
            r = self.items.get(cur)
            if r is None:
                return None
            parts.append(r["name"])
            cur = r["parent_id"]
        return None

    def id_for_path(self, rel):
        self._load()
        for i in self.items:
            if self.path_of(i) == rel:
                return i
        return None

    def excluded(self, rel):
        r = rel.lower()
        for e in self.cfg["exclude"]:
            e = e.strip("/").lower()
            if e and (r == e or r.startswith(e + "/")):
                return True
        return False

    def _active(self, path, on):
        (self.active.add if on else self.active.discard)(str(path))
        self.on_active(set(self.active))

    def _mass(self, n):
        if self.cfg["allow_mass_delete"]:
            return False
        return n > 25 and n > 0.3 * max(len(self.items), 1)

    def _trash(self, path):
        try:                                   # volitelná knihovna send2trash (Windows: Koš, Linux: koš desktopu)
            from send2trash import send2trash
            send2trash(str(path))
            return
        except Exception:  # noqa: BLE001  (knihovna chybí nebo selhala)
            pass
        if not IS_WIN and shutil.which("gio") and subprocess.run(
                ["gio", "trash", str(path)], capture_output=True).returncode == 0:
            return
        dest = self.cfg.dir / "trash" / time.strftime("%Y%m%d-%H%M%S")
        dest.mkdir(parents=True, exist_ok=True)
        shutil.move(str(path), str(dest / Path(path).name))

    def log(self, kind, msg):
        log.log(LEVELS.get(kind, logging.INFO), msg)
        self.log_cb(kind, msg)

    def _hist(self, kind, path, size=0, note=""):
        """Záznam do historie (trvalé), do logu a do GUI."""
        self.db.execute("INSERT INTO history(ts,kind,path,size,note) VALUES(?,?,?,?,?)",
                        (time.time(), kind, path, size, note))
        if time.time() - self._lc > 1.5:
            self.db.commit()
            self._lc = time.time()
        self.log(kind, f"{LABELS.get(kind, kind)}: {path}" + (f" – {note}" if note else ""))
        self.on_event(kind, path, size, note)

    def _err(self, path, e):
        self.stats["errors"] += 1
        self._hist("error", str(path), 0, str(e))

    def _progress(self, rel, direction, done, total):
        now = time.monotonic()
        if (rel, direction, done) == self._last_prog:
            return                                    # stejné hlášení dvakrát (např. dokončení)
        if done < total and rel == self._tp_path and now - self._tp < 0.15:
            return
        self._tp, self._tp_path, self._last_prog = now, rel, (rel, direction, done)
        self.on_transfer({"path": rel, "dir": direction, "done": done, "total": total})

    def _plan(self, **inc):
        for k, v in inc.items():
            self.plan[k] += v
        self.on_plan(dict(self.plan))

    # --- jeden synchronizační průchod
    def sync_once(self):
        self.stats = dict(down=0, up=0, deleted=0, conflicts=0, errors=0, aborted=False)
        self.plan = dict(down=0, up=0, done=0, bytes=0, bytes_done=0)
        self.on_plan(dict(self.plan))
        self.cfg.root.mkdir(parents=True, exist_ok=True)
        self._load()
        if not self.root_id:
            self.root_id = self.g.root_id()
            self.setmeta("root_id", self.root_id)
        link = self.getmeta("delta_link")
        try:
            delta, new_link = self.g.delta(link)
        except ResyncRequired:
            link = None
            delta, new_link = self.g.delta(None)
        try:
            ok = self._apply_remote(delta, full=link is None)
            ok &= self._push_local()
            if ok and new_link:
                self.setmeta("delta_link", new_link)
        finally:
            self.db.execute("DELETE FROM history WHERE id < (SELECT MAX(id) FROM history) - 50000")
            self.db.commit()
            if self.cfg["allow_mass_delete"]:
                self.cfg["allow_mass_delete"] = False
        return self.stats

    # --- vzdálené změny -> lokálně
    def _apply_remote(self, delta, full):
        ok = True
        self.base = {i: self.path_of(i) for i in self.items}
        changed, deleted, seen = {}, [], set()
        for d in delta:
            i = d["id"]
            if "root" in d:
                self.root_id = i
                self.setmeta("root_id", i)
                continue
            if "deleted" in d:
                deleted.append(i)
                continue
            if "package" in d or "remoteItem" in d or "parentReference" not in d:
                continue
            seen.add(i)
            orig = self.items.get(i)
            hashes = d.get("file", {}).get("hashes", {})
            changed[i] = {
                "orig": dict(orig) if orig else None,
                "etag": d.get("eTag"), "size": d.get("size", 0),
                "rhash": hashes.get("quickXorHash") or hashes.get("sha1Hash") or hashes.get("sha256Hash"),
                "sha1": hashes.get("sha1Hash"),
                "mtime": parse_ts(d.get("fileSystemInfo", {}).get("lastModifiedDateTime")
                                  or d.get("lastModifiedDateTime"))}
            row = dict(orig) if orig else {"id": i, "etag": None, "rhash": None, "lsize": None, "lmtime": None}
            row.update(parent_id=d["parentReference"]["id"], name=d["name"],
                       is_dir=1 if "folder" in d else 0, size=d.get("size", 0))
            self.items[i] = row
        if full:
            deleted += [i for i in self.items if i not in seen and i not in changed]
        dels = [i for i in dict.fromkeys(deleted) if i in self.items and i not in changed]
        if dels:
            ok &= self._remote_deletes(dels)
        order = sorted(changed, key=lambda i: ((self.path_of(i) or "~").count("/"), not self.items[i]["is_dir"]))
        files = [i for i in order if not self.items[i]["is_dir"]]
        self._plan(down=len(files), bytes=sum(changed[i]["size"] for i in files))
        for i in order:
            if self.stop.is_set():
                return False
            c, path = changed[i], self.path_of(i)
            is_file = not self.items[i]["is_dir"]
            try:
                if path is None:
                    raise ValueError("neznámá nadřazená složka")
                if self.excluded(path):
                    self.put(self.items[i])      # metadata ponecháme (cesty potomků), ale nic se nestahuje
                    continue
                self._apply_item(i, path, self.base.get(i), c)
            except (GraphError, OSError, ValueError) as e:
                ok = False
                if c["orig"] is None:
                    self.items.pop(i, None)
                else:
                    self.items[i] = c["orig"]
                self._err(path or i, e)
            finally:
                if is_file:
                    self._plan(done=1, bytes_done=c["size"])
        return ok

    def _remote_deletes(self, ids):
        if self._mass(len(ids)):
            self.stats["aborted"] = True
            self._hist("error", "", 0, f"Server hlásí smazání {len(ids)} položek – zastaveno z bezpečnostních "
                                       "důvodů. Potvrď v přehledu, pokud je to záměr.")
            return False
        children = defaultdict(list)
        for i, r in self.items.items():
            children[r["parent_id"]].append(i)
        order, stack = [], [(i, False) for i in ids]
        while stack:
            i, visited = stack.pop()
            if visited:
                order.append(i)
                continue
            stack.append((i, True))
            stack += [(c, False) for c in children.get(i, [])]
        root = self.cfg.root
        for i in order:
            r, path = self.items.get(i), self.base.get(i)
            if r is None:
                continue
            if path:
                p = root / path
                try:
                    if r["is_dir"]:
                        os.rmdir(p)
                    elif p.exists():
                        if r["lmtime"] is not None and sig(p) == (r["lsize"], r["lmtime"]):
                            self._trash(p)
                            self.stats["deleted"] += 1
                            self._hist("del", path, r["lsize"] or 0, "Smazáno na serveru, soubor je v koši")
                        else:
                            self._hist("conflict", path, 0, "Smazáno na serveru, ale lokálně změněno – ponecháno")
                except OSError:
                    pass
            self.drop(i)
        return True

    def _apply_item(self, i, path, old_path, c):
        root, dst, row = self.cfg.root, self.cfg.root / path, self.items[i]
        if old_path and old_path != path:
            src = root / old_path
            if (src.exists() or src.is_symlink()) and not dst.exists():
                dst.parent.mkdir(parents=True, exist_ok=True)
                os.rename(src, dst)
                self._hist("move", path, 0, f"{old_path} → {path}")
        if row["is_dir"]:
            dst.mkdir(parents=True, exist_ok=True)
            row.update(etag=c["etag"], lsize=0, lmtime=0)
            self.put(row)
            return
        if dst.is_dir():
            raise OSError("na místě souboru je lokálně složka")
        if not dst.exists():
            self._download(i, dst, path, c)
        elif row["lmtime"] is None:
            if self._same(dst, c):
                self._mark(i, dst, c)
            else:
                self._conflict(dst, path)
                self._download(i, dst, path, c)
        elif c["etag"] == row["etag"] or (c["rhash"] and c["rhash"] == row["rhash"]):
            row.update(etag=c["etag"], size=c["size"])
            self.put(row)
        elif sig(dst) == (row["lsize"], row["lmtime"]):
            self._download(i, dst, path, c)
        else:
            self._conflict(dst, path)
            self._download(i, dst, path, c)

    @staticmethod
    def _same(dst, c):
        if os.path.getsize(dst) != c["size"]:
            return False
        return not c["sha1"] or sha1_file(dst).lower() == c["sha1"].lower()

    def _mark(self, i, dst, c):
        row = self.items[i]
        s = sig(dst)
        row.update(size=c["size"], etag=c["etag"], rhash=c["rhash"], lsize=s[0], lmtime=s[1])
        self.put(row)

    def _download(self, i, dst, rel, c):
        dst.parent.mkdir(parents=True, exist_ok=True)
        tmp = dst.with_name(dst.name + ".odtmp")
        self._active(dst, True)
        try:
            self.g.download(i, tmp, lambda d: self._progress(rel, "down", d, c["size"]))
            if os.path.getsize(tmp) != c["size"]:
                raise OSError(f"velikost nesedí ({os.path.getsize(tmp)} ≠ {c['size']})")
            if c["mtime"]:
                os.utime(tmp, (c["mtime"], c["mtime"]))
            os.replace(tmp, dst)
            self._progress(rel, "down", c["size"], c["size"])
        finally:
            tmp.unlink(missing_ok=True)
            self._active(dst, False)
        self._mark(i, dst, c)
        self.stats["down"] += 1
        self._hist("down", rel, c["size"])

    def _conflict(self, dst, rel):
        stamp = time.strftime("%Y-%m-%d")
        n = 0
        while True:
            suffix = f" (konflikt {stamp}{'' if n == 0 else ' ' + str(n + 1)})"
            new = dst.with_name(dst.stem + suffix + dst.suffix)
            if not new.exists():
                break
            n += 1
        os.rename(dst, new)
        self.stats["conflicts"] += 1
        self._hist("conflict", rel, 0, f"Lokální verze uložena jako {new.name}")

    # --- lokální změny -> server
    def _scan(self):
        root, out, stack = self.cfg.root, {}, [""]
        while stack:
            rel = stack.pop()
            try:
                entries = list(os.scandir(root / rel if rel else root))
            except OSError:
                continue
            for e in entries:
                r = f"{rel}/{e.name}" if rel else e.name
                if ignored(e.name) or e.is_symlink():
                    continue
                if bad_name(e.name):
                    if r not in self.warned:
                        self.warned.add(r)
                        self._hist("error", r, 0, "Název není na OneDrive povolen, přeskočeno")
                    continue
                if self.excluded(r):
                    continue
                try:
                    if e.is_dir(follow_symlinks=False):
                        out[r] = (True, 0, 0)
                        stack.append(r)
                    elif e.is_file(follow_symlinks=False):
                        st = e.stat(follow_symlinks=False)
                        out[r] = (False, st.st_size, st.st_mtime_ns)
                except OSError:
                    pass
        return out

    def _push_local(self):
        ok = True
        root = self.cfg.root
        local = self._scan()
        path2id = {}
        for i in self.items:
            p = self.path_of(i)
            if p:
                path2id[p] = i
        missing = {p for p, i in path2id.items()
                   if p not in local and self.items[i]["lmtime"] is not None and not self.excluded(p)}
        if missing:
            if self._mass(len(missing)):
                self.stats["aborted"] = True
                ok = False
                self._hist("error", "", 0, f"Lokálně zmizelo {len(missing)} položek – mazání na serveru zastaveno z "
                                           "bezpečnostních důvodů (odpojený disk?). Potvrď v přehledu, pokud je to záměr.")
            else:
                for p in sorted(missing):
                    if p.rpartition("/")[0] in missing:
                        continue
                    try:
                        self.g.delete(path2id[p])
                    except GraphError as e:
                        ok = False
                        self._err(p, f"smazání: {e}")
                        continue
                    for q in [q for q in path2id if q == p or q.startswith(p + "/")]:
                        self.drop(path2id[q])
                    self.stats["deleted"] += 1
                    self._hist("del", p, 0, "Smazáno na OneDrive")
        todo = [(p, v) for p, v in local.items() if not v[0] and self._needs_upload(self.items.get(path2id.get(p)), v)]
        self._plan(up=len(todo), bytes=sum(v[1] for _, v in todo))
        for p in sorted(local, key=lambda x: (x.count("/"), x)):
            if self.stop.is_set():
                return False
            is_dir, size, mt = local[p]
            i = path2id.get(p)
            try:
                if is_dir:
                    if i is None:
                        it = self.g.mkdir(p)
                        self.put({"id": it["id"], "parent_id": it["parentReference"]["id"], "name": it["name"],
                                  "is_dir": 1, "size": 0, "etag": it.get("eTag"), "rhash": None,
                                  "lsize": 0, "lmtime": 0})
                    continue
                row = self.items.get(i) if i else None
                if not self._needs_upload(row, local[p]):
                    continue
                try:
                    self._upload(p, size, mt)
                finally:
                    self._plan(done=1, bytes_done=size)
            except (GraphError, OSError) as e:
                ok = False
                self._err(p, e)
        return ok

    @staticmethod
    def _needs_upload(row, v):
        _, size, mt = v
        if row and (size, mt) == (row["lsize"], row["lmtime"]):
            return False
        return time.time() - mt / 1e9 >= 2        # soubor se ještě nezapisuje

    def _upload(self, rel, size, mt):
        path = self.cfg.root / rel
        self._active(path, True)
        try:
            it = self.g.upload(rel, path, lambda d, t: self._progress(rel, "up", d, t))
            self._progress(rel, "up", size, size)
        finally:
            self._active(path, False)
        h = it.get("file", {}).get("hashes", {})
        self.put({"id": it["id"], "parent_id": it["parentReference"]["id"], "name": it["name"], "is_dir": 0,
                  "size": it.get("size", size), "etag": it.get("eTag"),
                  "rhash": h.get("quickXorHash") or h.get("sha1Hash"), "lsize": size, "lmtime": mt})
        self.stats["up"] += 1
        self._hist("up", rel, size)
