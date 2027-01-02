"""odcore – OneDrive klient od nuly: OAuth2 (PKCE + loopback), Microsoft Graph, obousměrná synchronizace.

Bez externích závislostí (jen standardní knihovna). GUI je zvlášť (onedrive-native.py).
"""
import base64
import difflib
import fnmatch
import hashlib
import html
import http.client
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
from concurrent.futures import CancelledError, ThreadPoolExecutor, as_completed
from datetime import datetime
from logging.handlers import RotatingFileHandler
from pathlib import Path

log = logging.getLogger("odnative")
IS_WIN = sys.platform == "win32"


from odbrand import BRAND  # noqa: E402


def dolphin_plugin_installed():
    """Je nainstalovaný volitelný plugin pro Dolphin (overlay ikony)? Aplikace funguje i bez něj."""
    if IS_WIN:
        return False
    import glob
    so = BRAND["plugin"] + ".so"
    pats = (f"/usr/lib*/qt6/plugins/kf6/overlayicon/{so}",
            f"/usr/lib/*/qt6/plugins/kf6/overlayicon/{so}",
            f"/usr/local/lib*/qt6/plugins/kf6/overlayicon/{so}")
    return any(glob.glob(x) for x in pats)


def _conf_root():
    if IS_WIN:
        return Path(os.environ.get("APPDATA") or Path.home() / "AppData" / "Roaming")
    return Path(os.environ.get("XDG_CONFIG_HOME", Path.home() / ".config"))


CONF_DIR = _conf_root() / BRAND["conf"]
LEGACY_PCLOUD_DIR = _conf_root() / "onedrive-native" / "accounts" / "pcloud"       # pCloud z verze 3.4 (jeden program, více účtů)
SCOPES = "Files.ReadWrite Files.ReadWrite.All offline_access"
# Vlastní registrace aplikace OneDrive Klient v Microsoft Entra (veřejný klient, přesměrování http://localhost).
# ID je veřejné; tajný klíč se nepoužívá.
DEFAULT_CLIENT_ID = "e42f2a6e-a6ac-4eb8-8a51-2e8083291ecc"
# ID, které používaly verze do 4.1.4 (abraunegg/onedrive): kvůli už přihlášeným uživatelům, jejich refresh token patří k němu.
LEGACY_CLIENT_ID = "d50ca740-c83f-4d1b-b616-12c519384f0c"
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
            h.close()
    fh = RotatingFileHandler(Path(conf_dir) / f"{BRAND['cmd']}.log", maxBytes=1_000_000, backupCount=3,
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


class Stopped(Exception):
    """Synchronizace byla přerušena (zavření aplikace, pozastavení)."""


class RateLimiter:
    """Sdílené omezení rychlosti (bajty/s) pro všechny souběžné přenosy; 0 = bez omezení."""

    def __init__(self, stop=None):
        self.rate, self.stop = 0, stop
        self._lock, self._free = threading.Lock(), 0.0

    def set_rate(self, bps):
        self.rate = max(0, int(bps))

    def consume(self, n):
        """Počká, až smí přenos poslat dalších n bajtů. Vyhodí Stopped, pokud se synchronizace ruší."""
        if self.stop is not None and self.stop.is_set():
            raise Stopped()
        if self.rate <= 0 or n <= 0:
            return
        with self._lock:
            now = time.monotonic()
            start = max(now, self._free)
            self._free = start + n / self.rate
        while True:
            wait = start - time.monotonic()
            if wait <= 0:
                return
            if self.stop is not None and self.stop.is_set():
                raise Stopped()
            time.sleep(min(wait, 0.2))


def nap(stop, sec):
    """Čekání před dalším pokusem, které pozastavení nebo ukončení aplikace hned přeruší."""
    if stop is None:
        time.sleep(sec)
    elif stop.wait(sec):
        raise Stopped()


class BytesBody:
    """Tělo požadavku čtené po malých částech: pozastavení přeruší nahrávání hned a omezení rychlosti je plynulé."""

    def __init__(self, data, stop=None, limiter=None, progress=None):
        self.data, self.pos = memoryview(data), 0
        self.stop, self.limiter, self.progress = stop, limiter, progress

    def read(self, n=16384):
        if self.stop is not None and self.stop.is_set():
            raise Stopped()
        b = self.data[self.pos:self.pos + (n if n and n > 0 else len(self.data))]
        if b:
            if self.limiter is not None:
                self.limiter.consume(len(b))
            self.pos += len(b)
            if self.progress:
                self.progress(self.pos)
        return bytes(b)


NET_ERRORS = (urllib.error.URLError, TimeoutError, ConnectionError, OSError, http.client.HTTPException)


def stream_to(url, dest, progress=None, limiter=None, stop=None):
    """Stáhne adresu do souboru. Výpadek sítě = NetError, odmítnutí serverem = GraphError, chyba disku = OSError."""
    for attempt in range(3):
        last = attempt == 2
        try:
            resp = urllib.request.urlopen(urllib.request.Request(url), timeout=60)
        except urllib.error.HTTPError as e:
            e.close()
            if (e.code == 429 or e.code >= 500) and not last:
                nap(stop, 2 ** attempt)
                continue
            raise GraphError(e.code, "Soubor se nepodařilo stáhnout") from None
        except NET_ERRORS as e:
            if last:
                raise NetError(str(getattr(e, "reason", e))) from None
            nap(stop, 2 ** attempt)
            continue
        step = 64 * 1024 if (limiter is not None and limiter.rate) else 256 * 1024
        with resp, open(dest, "wb") as f:
            done, failed = 0, None
            while True:
                if stop is not None and stop.is_set():
                    raise Stopped()
                try:
                    b = resp.read(step)
                except NET_ERRORS as e:
                    failed = e
                    break
                if not b:
                    break
                if limiter is not None:
                    limiter.consume(len(b))
                f.write(b)
                done += len(b)
                if progress:
                    progress(done)
        if failed is None:
            return
        if last:
            raise NetError(str(getattr(failed, "reason", failed)))
        nap(stop, 2 ** attempt)


# ---------------------------------------------------------------- konfigurace
class Config:
    DEFAULTS = {
        "client_id": "", "tenant": "common",
        "sync_dir": str(Path.home() / (BRAND["sync_dir_win"] if IS_WIN else BRAND["sync_dir"])),
        "exclude": [], "interval": 60,
        "authority": "", "graph": "https://graph.microsoft.com/v1.0",
        "allow_mass_delete": False, "paused": False,
        "theme": "dark", "notifications": True, "realtime": True, "log_level": "INFO",
        "max_parallel": 4, "limit_down": 0, "limit_up": 0,          # souběžné přenosy; omezení v kB/s (0 = bez omezení)
        "provider": BRAND["provider"],                               # "onedrive" | "pcloud"
        "pcloud_hosts": [], "pcloud_scheme": "https",                # jen pro zkoušení; výchozí jsou servery pCloudu
    }

    def __init__(self, conf_dir=CONF_DIR):
        self.dir = Path(conf_dir)
        self.dir.mkdir(parents=True, exist_ok=True)
        self.file = self.dir / "config.json"
        self._lock = threading.Lock()
        self.data = json.loads(json.dumps(self.DEFAULTS))
        self.data.update(self._read())

    def _read(self):
        try:
            raw = self.file.read_bytes()
        except OSError:
            return {}
        for enc in ("utf-8", "cp1250"):              # starší verze ukládaly na Windows v kódování systému
            try:
                d = json.loads(raw.decode(enc))
                if isinstance(d, dict):
                    return d
            except ValueError:
                continue
        try:                                          # poškozené nastavení nezahodit, nechat ho vedle
            self.file.replace(self.file.with_suffix(".poskozeny.json"))
        except OSError:
            pass
        return {}

    def __getitem__(self, k):
        return self.data[k]

    def __setitem__(self, k, v):
        self.data[k] = v
        self.save()

    def save(self):
        with self._lock:                              # ukládá okno i vlákno synchronizace
            tmp = self.file.with_suffix(".tmp")
            tmp.write_text(json.dumps(self.data, indent=1, ensure_ascii=False), encoding="utf-8")
            tmp.replace(self.file)

    @property
    def authority(self):
        return self.data["authority"] or f"https://login.microsoftonline.com/{self.data['tenant']}/oauth2/v2.0"

    @property
    def root(self):
        return Path(self.data["sync_dir"]).expanduser()


PROVIDER_NAMES = {"onedrive": "OneDrive", "pcloud": "pCloud"}


def migrate_legacy():
    """pCloud Klient převezme přihlášení a stav z dřívější verze, kde pCloud běžel jako druhý účet OneDrive Klienta."""
    if BRAND["id"] != "pcloud" or (CONF_DIR / "config.json").exists() or not LEGACY_PCLOUD_DIR.exists():
        return False
    import shutil
    shutil.copytree(LEGACY_PCLOUD_DIR, CONF_DIR, dirs_exist_ok=True)
    return True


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
        if e.code == 429 or e.code >= 500:            # výpadek přihlašovacího serveru není chyba přihlášení
            raise NetError(f"Přihlašovací server neodpovídá (HTTP {e.code})") from None
        code = err.get("error", "")
        raise AuthError(err.get("error_description") or code or f"HTTP {e.code}",
                        reauth=code in ("invalid_grant", "interaction_required")) from None
    except (urllib.error.URLError, TimeoutError, OSError) as e:
        raise NetError(str(getattr(e, "reason", e))) from None


PAGE = ("<!doctype html><meta charset=utf-8><title>OneDrive Klient</title>"
        "<body style='font-family:sans-serif;background:#0d1014;color:#e8ebf0;text-align:center;padding-top:15vh'>"
        "<h1>{h}</h1><p>{p}</p>")


class _Callback(http.server.BaseHTTPRequestHandler):
    def do_GET(self):
        q = {k: v[0] for k, v in urllib.parse.parse_qs(urllib.parse.urlsplit(self.path).query).items()}
        if "code" in q or "error" in q:
            self.server.result = q
            self.server.done.set()
            body = PAGE.format(h="Přihlášení dokončeno", p="Toto okno můžeš zavřít.") if "code" in q else \
                PAGE.format(h="Přihlášení selhalo", p=html.escape(q.get("error_description", q.get("error", ""))))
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

    def _store(self, tok, cid=None):
        self.tok = {
            "access_token": tok["access_token"],
            "refresh_token": tok.get("refresh_token") or self.tok.get("refresh_token"),
            "expires_at": time.time() + int(tok.get("expires_in", 3600)),
            "client_id": cid or self.tok.get("client_id") or self._cid(),
        }
        tmp = self.file.with_suffix(".tmp")
        fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
        with os.fdopen(fd, "w") as f:
            json.dump(self.tok, f)
        tmp.replace(self.file)

    def _cid(self):
        """Vlastní ID z nastavení; jinak ID, se kterým vznikl uložený token (starší tokeny: původní ID), jinak výchozí."""
        if self.cfg["client_id"]:
            return self.cfg["client_id"]
        if self.tok.get("client_id"):
            return self.tok["client_id"]
        return LEGACY_CLIENT_ID if self.tok.get("refresh_token") else DEFAULT_CLIENT_ID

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
        cid = self.cfg["client_id"] or DEFAULT_CLIENT_ID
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
                "redirect_uri": redirect, "code_verifier": verifier, "scope": SCOPES}), cid)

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

    def __init__(self, cfg, auth, stop=None):
        self.cfg, self.auth, self.stop = cfg, auth, stop

    def account_key(self):
        return self.root_id()

    def _url(self, p):
        return p if p.startswith("http") else self.cfg["graph"] + p

    def req(self, method, url, body=None, headers=None, auth=True, limiter=None, progress=None):
        url = self._url(url)
        h = dict(headers or {})
        data = body
        if isinstance(body, (dict, list)):
            data = json.dumps(body).encode()
            h["Content-Type"] = "application/json"
        raw = isinstance(data, bytes) and method == "PUT"
        if raw:
            h["Content-Length"] = str(len(data))
        for attempt in range(6):
            if self.stop is not None and self.stop.is_set():
                raise Stopped()
            if auth:
                h["Authorization"] = "Bearer " + self.auth.access_token()
            rq = urllib.request.Request(url, BytesBody(data, self.stop, limiter, progress) if raw else data, h, method=method)
            try:
                r = _opener.open(rq, timeout=60)
                status, hdr, payload = r.status, r.headers, r.read()
            except urllib.error.HTTPError as e:
                status, hdr, payload = e.code, e.headers, e.read()
            except NET_ERRORS as e:
                if attempt < 3:
                    nap(self.stop, 2 ** attempt)
                    continue
                raise NetError(str(getattr(e, "reason", e))) from None
            if status in (429, 502, 503, 504) and attempt < 5:
                try:
                    wait = int(hdr.get("Retry-After", 2 ** attempt))
                except ValueError:
                    wait = 2 ** attempt
                nap(self.stop, max(0, min(wait, 60)))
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
    def download(self, item_id, dest, progress=None, limiter=None):
        st, hdr, p = self.req("GET", f"/me/drive/items/{item_id}/content")
        if st == 200:
            Path(dest).write_bytes(p)
            if progress:
                progress(len(p))
            return
        if st not in (301, 302, 303, 307, 308):
            raise GraphError(st, *_errmsg(p))
        stream_to(hdr["Location"], dest, progress, limiter, self.stop)

    def upload(self, rel, local, progress=None, limiter=None):
        size = os.path.getsize(local)
        qp = urllib.parse.quote(rel)
        if size <= self.small_max:
            item = self.j("PUT", f"/me/drive/root:/{qp}:/content?@microsoft.graph.conflictBehavior=replace",
                          Path(local).read_bytes(), ok=(200, 201),
                          headers={"Content-Type": "application/octet-stream"}, limiter=limiter,
                          progress=(lambda d: progress(min(d, size - 1), size)) if progress else None)
            if progress:
                progress(size, size)
            return item
        s = self.j("POST", f"/me/drive/root:/{qp}:/createUploadSession",
                   {"item": {"@microsoft.graph.conflictBehavior": "replace"}})
        sent = 0
        chunk_size = self.chunk
        if limiter is not None and limiter.rate:       # při omezení posílat menší části (násobky 320 KiB)
            chunk_size = max(327680, min(chunk_size, (limiter.rate // 327680) * 327680))
        with open(local, "rb") as f:
            while sent < size:
                chunk = f.read(chunk_size)
                if not chunk:                         # soubor se mezitím zkrátil
                    raise OSError("soubor se během nahrávání změnil")
                end = sent + len(chunk) - 1
                part = (lambda d, a=sent: progress(min(a + d, size - 1), size)) if progress else None
                st, _, p = self.req("PUT", s["uploadUrl"], chunk, auth=False, limiter=limiter, progress=part, headers={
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

    def move(self, item_id, name, parent_id):
        """Přejmenuje nebo přesune položku na serveru (bez nového nahrávání obsahu)."""
        return self.j("PATCH", f"/me/drive/items/{item_id}",
                      {"name": name, "parentReference": {"id": parent_id}}, ok=(200,))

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


def quickxor_file(path):
    """quickXorHash (Base64), jediný otisk obsahu, který OneDrive posílá vždy. Bajt i se přičte (XOR) na bit 11·i mod 160."""
    block, acc, size = 160 * 6554, 0, 0
    with open(path, "rb") as f:
        while True:
            b = f.read(block)
            if not b:
                break
            size += len(b)
            acc ^= int.from_bytes(b, "little")
    data, fold = acc.to_bytes(block, "little"), 0
    for k in range(0, block, 160):
        fold ^= int.from_bytes(data[k:k + 160], "little")
    h = 0
    for k, v in enumerate(fold.to_bytes(160, "little")):
        h ^= v << (k * 11 % 160)
    h = (h & ((1 << 160) - 1)) ^ (h >> 160)
    return base64.b64encode((h ^ (size << 96)).to_bytes(20, "little")).decode()


def is_quickxor(h):
    try:
        return bool(h) and len(base64.b64decode(h, validate=True)) == 20
    except ValueError:
        return False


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
CREATE TABLE IF NOT EXISTS conflicts(id INTEGER PRIMARY KEY AUTOINCREMENT, ts REAL, path TEXT, copy TEXT,
  status TEXT DEFAULT 'open', note TEXT);
"""
COLS = ("id", "parent_id", "name", "is_dir", "size", "etag", "rhash", "lsize", "lmtime")


def trash_path(cfg, path):
    """Přesune soubor do koše (send2trash / gio), jinak do složky trash v nastavení."""
    try:                                   # volitelná knihovna send2trash (Windows: Koš, Linux: koš desktopu)
        from send2trash import send2trash
        send2trash(str(path))
        return
    except Exception:  # noqa: BLE001  (knihovna chybí nebo selhala)
        pass
    if not IS_WIN and shutil.which("gio") and subprocess.run(
            ["gio", "trash", str(path)], capture_output=True).returncode == 0:
        return
    dest = cfg.dir / "trash" / time.strftime("%Y%m%d-%H%M%S")
    dest.mkdir(parents=True, exist_ok=True)
    shutil.move(str(path), str(dest / Path(path).name))


def _touch_for_upload(path):
    """Nastaví čas změny na „před chvílí“, aby synchronizace změnu poznala a hned ji nahrála (soubory mladší 2 s čekají)."""
    t = time.time() - 3
    os.utime(path, (t, t))


def read_text(path, limit=2_000_000):
    """Text souboru v UTF-8, nebo None (binární soubor, příliš velký, jiné kódování)."""
    try:
        if os.path.getsize(path) > limit:
            return None
        data = Path(path).read_bytes()
        if b"\0" in data:
            return None
        return data.decode("utf-8")
    except (OSError, UnicodeDecodeError):
        return None


def diff_segments(a_lines, b_lines):
    """Rozdělí dvě verze na shodné a rozdílné úseky: ('eq', řádky) a ('diff', řádky_a, řádky_b)."""
    sm = difflib.SequenceMatcher(None, a_lines, b_lines, autojunk=False)
    segs = []
    for tag, i1, i2, j1, j2 in sm.get_opcodes():
        if tag == "equal":
            segs.append(("eq", a_lines[i1:i2]))
        else:
            segs.append(("diff", a_lines[i1:i2], b_lines[j1:j2]))
    return segs


def build_merged(segs, choices):
    """Složí výsledek; choices = volba pro každý rozdílný úsek v pořadí: 'a' (serverová), 'b' (místní), 'ab' (obě)."""
    out, k = [], 0
    for sg in segs:
        if sg[0] == "eq":
            out += sg[1]
        else:
            c = choices[k]
            k += 1
            if c == "a":
                out += sg[1]
            elif c == "b":
                out += sg[2]
            else:                                          # obě: serverová + místní (první část musí končit novým řádkem)
                first = list(sg[1])
                if first and sg[2] and not first[-1].endswith(("\n", "\r")):
                    first[-1] += "\n"
                out += first + sg[2]
    return "".join(out)


class ConflictStore:
    """Seznam konfliktů (v databázi) a jejich řešení. Používá GUI i testy."""

    def __init__(self, cfg):
        self.cfg = cfg
        self.con = sqlite3.connect(cfg.dir / "state.db", timeout=8, check_same_thread=False)
        self.con.executescript(SCHEMA)

    def _info(self, rel):
        try:
            st = (self.cfg.root / rel).stat()
            return {"exists": True, "size": st.st_size, "mtime": st.st_mtime}
        except OSError:
            return {"exists": False, "size": 0, "mtime": 0.0}

    def open_list(self):
        out = []
        for cid, ts, path, copy in self.con.execute(
                "SELECT id,ts,path,copy FROM conflicts WHERE status='open' ORDER BY id DESC").fetchall():
            if not self._info(copy)["exists"]:         # kopie už neexistuje (smazána ručně) = vyřešeno
                self.con.execute("UPDATE conflicts SET status='gone' WHERE id=?", (cid,))
                continue
            out.append({"id": cid, "ts": ts, "path": path, "copy": copy,
                        "orig": self._info(path), "local": self._info(copy)})
        self.con.commit()
        return out

    def count(self):
        return len(self.open_list())

    def resolve(self, cid, action, merged_text=None):
        """action: 'remote' (ponechat serverovou), 'local' (ponechat místní), 'both', 'merged'."""
        row = self.con.execute("SELECT path,copy FROM conflicts WHERE id=?", (cid,)).fetchone()
        if not row:
            raise KeyError(cid)
        path, copy = row
        orig, cp = self.cfg.root / path, self.cfg.root / copy
        if action == "remote":
            if cp.exists():
                trash_path(self.cfg, cp)
            note = "ponechána serverová verze"
        elif action == "local":
            if not cp.exists():
                raise OSError("místní verze už neexistuje")
            os.replace(cp, orig)
            _touch_for_upload(orig)                    # nový čas změny: synchronizace soubor nahraje
            note = "ponechána místní verze"
        elif action == "both":
            note = "ponechány obě verze"
        elif action == "merged":
            if merged_text is None:
                raise ValueError("chybí sloučený text")
            tmp = orig.with_name(orig.name + ".odtmp")
            tmp.write_bytes(merged_text.encode("utf-8"))
            os.replace(tmp, orig)
            _touch_for_upload(orig)
            if cp.exists():
                trash_path(self.cfg, cp)
            note = "soubory sloučeny"
        else:
            raise ValueError(action)
        self.con.execute("UPDATE conflicts SET status=?, note=? WHERE id=?", (action, note, cid))
        self.con.execute("INSERT INTO history(ts,kind,path,size,note) VALUES(?,?,?,?,?)",
                         (time.time(), "conflict", path, 0, "Vyřešeno: " + note))
        self.con.commit()
        return note


def make_auth(cfg):
    """Přihlášení podle poskytovatele účtu."""
    if cfg["provider"] == "pcloud":
        from odpcloud import PCloudAuth
        return PCloudAuth(cfg)
    return Auth(cfg)


def make_backend(cfg, auth, stop=None):
    """Klient serveru podle poskytovatele účtu (stejné rozhraní: delta, download, upload, mkdir, move, delete…)."""
    if cfg["provider"] == "pcloud":
        from odpcloud import PCloudClient
        return PCloudClient(cfg, auth, stop)
    return Graph(cfg, auth, stop)


# ---------------------------------------------------------------- synchronizační engine
class Engine:
    def __init__(self, cfg, auth, graph=None, log=None, on_active=None, on_event=None,
                 on_transfer=None, on_plan=None):
        self.cfg, self.auth = cfg, auth
        self.stop = threading.Event()              # pozastavení, odhlášení nebo ukončení: přeruší i běžící přenosy
        self.g = graph or make_backend(cfg, auth, self.stop)
        self.tag = ""
        self.log_cb = log or (lambda kind, msg: None)
        self.on_active = on_active or (lambda paths: None)
        self.on_event = on_event or (lambda kind, path, size, note: None)
        self.on_transfer = on_transfer or (lambda info: None)
        self.on_plan = on_plan or (lambda plan: None)
        self.db = sqlite3.connect(cfg.dir / "state.db", check_same_thread=False)
        self.db.execute("PRAGMA journal_mode=WAL")
        self.db.execute("PRAGMA synchronous=NORMAL")
        self.db.executescript(SCHEMA)
        self._lc = 0.0
        self._plock = threading.Lock()
        self._prog = {}
        self._dl_jobs = []
        self.plan = dict(down=0, up=0, done=0, bytes=0, bytes_done=0)
        self.lim_down, self.lim_up = RateLimiter(self.stop), RateLimiter(self.stop)
        self.items, self.base, self.root_id = {}, {}, None
        self.active = set()
        self.warned = set()
        self.hold = set()              # cesty, jejichž serverová změna se nepovedla: místní stav se teď nesmí odeslat
        self.unseen = set()            # existují v počítači, ale nesynchronizují se (dočasné, odkazy, nečitelné)
        self.dirs = []                 # složky z posledního průchodu (pro sledování změn)
        self.errs, self.prev_errs = {}, {}
        self.allow = False
        self.check_account = True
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
        self.warned.clear()
        self.prev_errs = {}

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
        with self._plock:
            (self.active.add if on else self.active.discard)(str(path))
            snapshot = set(self.active)
        self.on_active(snapshot)

    def _mass(self, n):
        if self.allow:
            return False
        return n > 25 and n > 0.3 * max(len(self.items), 1)

    def apply_limits(self):
        """Použije aktuální omezení rychlosti z nastavení (platí hned i uprostřed synchronizace)."""
        self.lim_down.set_rate(int(self.cfg["limit_down"] or 0) * 1024)
        self.lim_up.set_rate(int(self.cfg["limit_up"] or 0) * 1024)

    def _trash(self, path):
        trash_path(self.cfg, path)

    def log(self, kind, msg):
        log.log(LEVELS.get(kind, logging.INFO), self.tag + msg)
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
        self._report(str(path), str(e) or type(e).__name__)

    def _report(self, path, text):
        """Stejná chyba se při opakovaných pokusech nezapisuje do historie pořád dokola."""
        self.errs[path] = text
        if self.prev_errs.get(path) != text:
            self._hist("error", path, 0, text)

    def _abort(self, text):
        self.stats["aborted"] = True
        self._report("", text)

    def _commit(self):
        """Ukončí zápis, aby databázi mohlo používat i okno aplikace a po pádu se nic neopakovalo."""
        self.db.commit()
        self._lc = time.time()

    def _progress(self, rel, direction, done, total):
        """Hlášení průběhu (volá se i z vláken přenosů): omezuje četnost po souborech a neposílá duplicity."""
        now = time.monotonic()
        with self._plock:
            last = self._prog.get((rel, direction))
            if last is not None and last[1] == done:
                return                                    # stejné hlášení dvakrát (např. dokončení)
            if done < total and last is not None and now - last[0] < 0.15:
                return
            self._prog[(rel, direction)] = (now, done)
        self.on_transfer({"path": rel, "dir": direction, "done": done, "total": total})

    def _plan(self, **inc):
        for k, v in inc.items():
            self.plan[k] += v
        self.on_plan(dict(self.plan))

    # --- jeden synchronizační průchod
    def sync_once(self):
        self.stats = dict(down=0, up=0, deleted=0, conflicts=0, moved=0, errors=0, aborted=False, stopped=False, pending=False)
        self.plan = dict(down=0, up=0, done=0, bytes=0, bytes_done=0)
        self._prog.clear()
        self.hold, self.errs = set(), {}
        self.allow = bool(self.cfg["allow_mass_delete"])
        self.apply_limits()
        self.on_plan(dict(self.plan))
        finished = False
        try:
            self._cycle()
            finished = not self.stop.is_set()
        except Stopped:
            pass
        finally:
            self.stats["stopped"] = not finished and self.stop.is_set()
            if finished:
                self.prev_errs = self.errs
                self.db.execute("DELETE FROM history WHERE id < (SELECT MAX(id) FROM history) - 50000")
                if self.allow:                        # jednorázové povolení platí pro dokončený průchod
                    self.cfg["allow_mass_delete"] = False
            self._commit()
        return self.stats

    def _root_lost(self):
        """Synchronizovaná složka zmizela nebo je prázdná (odpojený disk): nesmí to vypadat jako smazání všeho."""
        if self.allow:
            return False
        root = self.cfg.root
        known = sum(1 for i, r in self.items.items()
                    if not r["is_dir"] and r["lmtime"] is not None and not self.excluded(self.path_of(i) or ""))
        if not root.exists():
            return known > 0
        return known >= 3 and not any(root.iterdir())

    def _cycle(self):
        self._load()
        if self.check_account:
            key = self.g.account_key()
            old = self.getmeta("account") or (None if getattr(self.g, "static_root", False) else self.root_id)
            if key and old and key.lower() != old.lower():
                log.info("Přihlášen jiný účet, začínám s novým seznamem souborů")
                self.reset()
                self._load()
            if key:
                self.setmeta("account", key)
            self._commit()
            self.check_account = False
        if self._root_lost():
            self._abort(f"Složka {self.cfg.root} chybí nebo je prázdná (odpojený disk?). Nic se nesmazalo. Připoj disk, "
                        "nebo v Nastavení spusť novou kontrolu a soubory se stáhnou znovu.")
            return
        self.cfg.root.mkdir(parents=True, exist_ok=True)
        if not self.root_id:
            self.root_id = self.g.root_id()
            self.setmeta("root_id", self.root_id)
        link = self.getmeta("delta_link")
        self._commit()
        try:
            delta, new_link = self.g.delta(link)
        except ResyncRequired:
            link = None
            delta, new_link = self.g.delta(None)
        ok = self._apply_remote(delta, full=link is None)
        # přerušeno uprostřed: stav v paměti ještě neodpovídá složce, nic neposílat (hrozilo by smazání na serveru)
        if self.stop.is_set() or self.stats["aborted"]:
            return
        ok &= self._push_local()
        if ok and new_link and not self.stop.is_set():
            self.setmeta("delta_link", new_link)

    # --- vzdálené změny -> lokálně
    def _apply_remote(self, delta, full):
        ok = True
        self.base = {i: self.path_of(i) for i in self.items}
        changed, deleted, seen = {}, [], set()
        last = {}
        for d in delta:                               # platí poslední výskyt položky v seznamu změn
            last.pop(d["id"], None)
            last[d["id"]] = d
        delta = list(last.values())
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
        self._dl_jobs = []
        for i in order:
            if self.stop.is_set():
                return False
            c, path = changed[i], self.path_of(i)
            is_file = not self.items[i]["is_dir"]
            deferred = False
            try:
                if path is None:
                    raise ValueError("neznámá nadřazená složka")
                self._check_name(self.items[i]["name"])
                if self.excluded(path) or self._unstorable(path):
                    self.put(self.items[i])      # metadata ponecháme (cesty potomků), ale nic se nestahuje
                    continue
                deferred = bool(self._apply_item(i, path, self.base.get(i), c))
            except (GraphError, OSError, ValueError) as e:
                ok = False
                if c["orig"] is None:
                    self.items.pop(i, None)
                else:
                    self.items[i] = c["orig"]
                self.hold.update(x for x in (path, self.base.get(i)) if x)
                self._err(path or i, e)
            finally:
                if is_file and not deferred:
                    self._plan(done=1, bytes_done=c["size"])
        jobs, self._dl_jobs = self._dl_jobs, []
        if jobs:
            ok &= self._run_jobs(jobs, self._dl_work, self._dl_finish, self._dl_failed)
        return ok

    def _run_jobs(self, jobs, work, finish, failed):
        """Síťové části přenosů běží paralelně; změny stavu a databáze se dělají jen v tomto (hlavním) vlákně."""
        ok, fatal = True, None
        workers = max(1, min(8, int(self.cfg["max_parallel"] or 1)))
        self._commit()
        with ThreadPoolExecutor(max_workers=workers, thread_name_prefix="od-xfer") as ex:
            futs = {ex.submit(work, j): j for j in jobs}
            try:
                for fut in as_completed(futs):
                    j = futs[fut]
                    try:
                        res = fut.result()
                        if res is None:                       # přerušeno ještě před spuštěním
                            ok = False
                            failed(j, None)
                        else:
                            finish(j, res)
                            self._commit()
                    except (Stopped, CancelledError):
                        ok = False
                        failed(j, None)
                    except (NetError, AuthError) as e:
                        # další přenosy nezačínat, ale výsledky už běžících ještě zapsat (jinak by vznikaly falešné konflikty)
                        ok = False
                        failed(j, None)
                        if fatal is None:
                            fatal = e
                            for f in futs:
                                f.cancel()
                    except (GraphError, OSError, ValueError) as e:
                        ok = False
                        failed(j, e)
            except BaseException:
                for f in futs:
                    f.cancel()
                raise
        if fatal is not None:
            raise fatal
        return ok

    def _remote_deletes(self, ids):
        if self._mass(len(ids)):
            self._abort(f"Server hlásí smazání {len(ids)} položek – zastaveno z bezpečnostních důvodů. "
                        "Potvrď v přehledu, pokud je to záměr.")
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
            if self.stop.is_set():
                return False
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
        """Rozhodne, co s položkou. Vrací True, pokud se stažení odkládá do paralelní fáze."""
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
            return False
        if dst.is_dir():
            raise OSError("na místě souboru je lokálně složka")
        if not dst.exists():
            unchanged = row["lmtime"] is not None and (
                c["etag"] == row["etag"] or (c["rhash"] and c["rhash"] == row["rhash"]))
            if unchanged:           # lokálně smazáno a na serveru beze změny: smazání se pošle na server, nestahovat zpět
                row.update(etag=c["etag"], size=c["size"])
                self.put(row)
                return False
            return self._queue_download(i, dst, path, c)
        if row["lmtime"] is None:
            if self._same_content(i, dst, c):
                self._mark(i, dst, c)
                return False
            self._conflict(dst, path)
            return self._queue_download(i, dst, path, c)
        if c["etag"] == row["etag"] or (c["rhash"] and c["rhash"] == row["rhash"]):
            row.update(etag=c["etag"], size=c["size"])
            self.put(row)
            return False
        if sig(dst) == (row["lsize"], row["lmtime"]):
            return self._queue_download(i, dst, path, c)
        if self._same_content(i, dst, c):                 # obě strany se změnily stejně: to není konflikt
            self._mark(i, dst, c)
            return False
        self._conflict(dst, path)
        return self._queue_download(i, dst, path, c)

    def _same_content(self, i, dst, c):
        """Je místní soubor shodný se serverovým? Porovnává obsah, ne jen velikost."""
        if os.path.getsize(dst) != c["size"]:
            return False
        if not c["sha1"] and hasattr(self.g, "sha1_of"):
            c["sha1"] = self.g.sha1_of(i)                 # poskytovatel bez otisku v seznamu změn (pCloud): zjistit na požádání
        if c["sha1"]:
            return sha1_file(dst).lower() == c["sha1"].lower()
        if is_quickxor(c["rhash"]):
            return quickxor_file(dst) == c["rhash"]
        return c["size"] == 0                             # bez otisku se shoda nedá ověřit: raději ponechat obě verze

    @staticmethod
    def _check_name(name):
        if not name or name in (".", "..") or "/" in name or "\0" in name or (IS_WIN and "\\" in name):
            raise ValueError("neplatný název na serveru")

    def _unstorable(self, path):
        """Windows neumí uložit některé názvy; takové položky se vynechají, na serveru zůstanou beze změny."""
        if not IS_WIN or not any(bad_name(x) for x in path.split("/")):
            return False
        if path not in self.warned:
            self.warned.add(path)
            self._hist("error", path, 0, "Název nejde ve Windows uložit, soubor zůstává jen na serveru")
        return True

    def _mark(self, i, dst, c):
        row = self.items[i]
        s = sig(dst)
        row.update(size=c["size"], etag=c["etag"], rhash=c["rhash"], lsize=s[0], lmtime=s[1])
        self.put(row)

    # --- stahování (paralelní)
    def _queue_download(self, i, dst, rel, c):
        dst.parent.mkdir(parents=True, exist_ok=True)
        self._dl_jobs.append({"i": i, "dst": dst, "rel": rel, "c": c, "tmp": dst.with_name(dst.name + ".odtmp"),
                              "sig0": sig(dst) if dst.exists() else None})
        return True

    def _dl_work(self, j):
        if self.stop.is_set():
            return None
        rel, c = j["rel"], j["c"]
        self._active(j["dst"], True)
        try:
            self.g.download(j["i"], j["tmp"], lambda d: self._progress(rel, "down", d, c["size"]), self.lim_down)
        finally:
            self._active(j["dst"], False)
        return True

    def _dl_finish(self, j, _res):
        i, dst, rel, c, tmp = j["i"], j["dst"], j["rel"], j["c"], j["tmp"]
        try:
            if os.path.getsize(tmp) != c["size"]:
                raise OSError(f"velikost nesedí ({os.path.getsize(tmp)} ≠ {c['size']})")
            cur = sig(dst) if dst.exists() else None
            if cur != j["sig0"] and dst.exists():       # lokální soubor se během stahování změnil: nepřepsat
                self._conflict(dst, rel)
            if c["mtime"]:
                os.utime(tmp, (c["mtime"], c["mtime"]))
            os.replace(tmp, dst)
        finally:
            tmp.unlink(missing_ok=True)
        self._progress(rel, "down", c["size"], c["size"])
        self._mark(i, dst, c)
        self.stats["down"] += 1
        self._hist("down", rel, c["size"])
        self._plan(done=1, bytes_done=c["size"])

    def _dl_failed(self, j, e):
        c, i = j["c"], j["i"]
        j["tmp"].unlink(missing_ok=True)
        if c["orig"] is None:
            self.items.pop(i, None)
        else:
            self.items[i] = c["orig"]
        self.hold.update(x for x in (j["rel"], self.base.get(i)) if x)
        if e is not None:
            self._err(j["rel"], e)
            self._plan(done=1, bytes_done=c["size"])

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
        folder = rel.rpartition("/")[0]
        copy_rel = f"{folder}/{new.name}" if folder else new.name
        self.db.execute("INSERT INTO conflicts(ts,path,copy,status) VALUES(?,?,?,'open')", (time.time(), rel, copy_rel))
        self.stats["conflicts"] += 1
        self._hist("conflict", rel, 0, f"Lokální verze uložena jako {new.name}")

    # --- lokální změny -> server
    def _scan(self):
        root, out, stack = self.cfg.root, {}, [""]
        self.unseen = set()
        while stack:
            rel = stack.pop()
            try:
                entries = list(os.scandir(root / rel if rel else root))
            except OSError as e:
                if not rel:
                    raise
                self.unseen.add(rel)                      # nečitelná složka není smazaná složka
                self._err(rel, e)
                continue
            for e in entries:
                r = f"{rel}/{e.name}" if rel else e.name
                if ignored(e.name) or e.is_symlink():
                    self.unseen.add(r)
                    continue
                if bad_name(e.name):
                    self.unseen.add(r)
                    if r not in self.warned:
                        self.warned.add(r)
                        self._hist("error", r, 0, f"Název není na {BRAND['service']} povolen, přeskočeno")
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
                    else:
                        self.unseen.add(r)
                except OSError:
                    self.unseen.add(r)
        self.dirs = [p for p, v in out.items() if v[0]]
        return out

    @staticmethod
    def _under(path, group):
        """Je cesta nebo některá její nadřazená složka ve skupině?"""
        while path:
            if path in group:
                return True
            path = path.rpartition("/")[0]
        return False

    def _tracked(self):
        path2id = {}
        for i in self.items:
            p = self.path_of(i)
            if p:
                path2id[p] = i
        return path2id

    def _missing(self, local, path2id):
        return {p for p, i in path2id.items()
                if p not in local and self.items[i]["lmtime"] is not None and not self.excluded(p)
                and not self._under(p, self.unseen) and not self._under(p, self.hold)}

    def _do_move(self, item_id, old, new, path2id):
        """Přejmenování/přesun na serveru bez nového nahrání obsahu. False = nepovedlo se (použije se smazání + nahrání)."""
        parent_path, _, name = new.rpartition("/")
        pid = self.root_id if not parent_path else path2id.get(parent_path)
        if pid is None:
            return False
        try:
            it = self.g.move(item_id, name, pid)
        except GraphError as e:
            log.debug("přesun %s → %s se nepovedl (%s), použije se smazání a nahrání", old, new, e)
            return False
        row = self.items[item_id]
        row.update(parent_id=it.get("parentReference", {}).get("id", pid), name=it.get("name", name),
                   etag=it.get("eTag") or row["etag"])
        self.put(row)
        self.stats["moved"] += 1
        self._hist("move", new, row["lsize"] or 0, f"{old} → {new}")
        return True

    def _move_dirs(self, local, path2id, missing):
        """Složka zmizela a jinde se objevila složka se stejnými soubory (název, velikost, čas) = přejmenování."""
        new_all = {p for p in local if p not in path2id}
        miss_dirs = [p for p in missing if self.items[path2id[p]]["is_dir"] and p.rpartition("/")[0] not in missing]
        new_dirs = [p for p in new_all if local[p][0] and p.rpartition("/")[0] not in new_all]
        if not miss_dirs or not new_dirs:
            return False
        files_local = {p: (v[1], v[2]) for p, v in local.items() if not v[0]}

        def sub_local(d):
            n = len(d) + 1
            return tuple(sorted((q[n:], sg) for q, sg in files_local.items() if q.startswith(d + "/")))

        def sub_db(d):
            n = len(d) + 1
            return tuple(sorted((q[n:], (self.items[i]["lsize"], self.items[i]["lmtime"]))
                                for q, i in path2id.items()
                                if q.startswith(d + "/") and not self.items[i]["is_dir"]
                                and self.items[i]["lmtime"] is not None))
        by_new, by_old = defaultdict(list), defaultdict(list)
        for n in new_dirs:
            sg = sub_local(n)
            if sg:
                by_new[sg].append(n)
        sigs_old = {}
        for d in miss_dirs:
            sigs_old[d] = sub_db(d)
            if sigs_old[d]:
                by_old[sigs_old[d]].append(d)
        moved = False
        for d in sorted(miss_dirs):
            sg = sigs_old[d]
            if sg and len(by_old[sg]) == 1 and len(by_new.get(sg, [])) == 1:
                if self._do_move(path2id[d], d, by_new[sg][0], path2id):
                    moved = True
        return moved

    def _move_files(self, local, path2id, missing):
        """Soubor zmizel a jinde se objevil soubor se stejnou velikostí a časem změny = přejmenování/přesun."""
        miss_key, new_key = defaultdict(list), defaultdict(list)
        for p in missing:
            r = self.items[path2id[p]]
            if not r["is_dir"] and r["lsize"]:
                miss_key[(r["lsize"], r["lmtime"])].append(p)
        for p, (is_dir, size, mt) in local.items():
            if not is_dir and size and p not in path2id:
                new_key[(size, mt)].append(p)
        moved = False
        for key, olds in miss_key.items():
            news = new_key.get(key, [])
            if len(olds) == 1 and len(news) == 1 and self._do_move(path2id[olds[0]], olds[0], news[0], path2id):
                moved = True
        return moved

    def _push_local(self):
        ok = True
        local = self._scan()
        if self.hold:
            local = {p: v for p, v in local.items() if not self._under(p, self.hold)}
        path2id = self._tracked()
        missing = self._missing(local, path2id)
        if self.stop.is_set():
            return False
        # 1) přejmenované / přesunuté složky
        if missing and self._move_dirs(local, path2id, missing):
            path2id = self._tracked()
            missing = self._missing(local, path2id)
        # 2) nové složky (soubory v nich se nahrají až potom)
        for p in sorted((q for q, v in local.items() if v[0]), key=lambda x: (x.count("/"), x)):
            if self.stop.is_set():
                return False
            if p in path2id:
                continue
            try:
                it = self.g.mkdir(p)
                self.put({"id": it["id"], "parent_id": it["parentReference"]["id"], "name": it["name"],
                          "is_dir": 1, "size": 0, "etag": it.get("eTag"), "rhash": None, "lsize": 0, "lmtime": 0})
                path2id[p] = it["id"]
            except (GraphError, OSError) as e:
                ok = False
                self._err(p, e)
        # 3) přejmenované / přesunuté soubory
        if missing and self._move_files(local, path2id, missing):
            path2id = self._tracked()
            missing = self._missing(local, path2id)
        # 4) lokálně smazané -> smazat na serveru
        if missing:
            if self._mass(len(missing)):
                ok = False
                self._abort(f"V počítači zmizelo {len(missing)} položek – mazání na serveru zastaveno z bezpečnostních "
                            "důvodů (odpojený disk?). Potvrď v přehledu, pokud je to záměr.")
            else:
                for p in sorted(missing):
                    if self.stop.is_set():
                        return False
                    if p.rpartition("/")[0] in missing:
                        continue
                    if self.items[path2id[p]]["is_dir"] and any(
                            self._under(h, {p}) for h in self.hold):       # uvnitř je nedokončená změna ze serveru
                        ok = False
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
                    self._hist("del", p, 0, f"Smazáno na {BRAND['service']}")
                    self._commit()
        # 5) nahrání (paralelně)
        ups = []
        for p in sorted(local, key=lambda x: (x.count("/"), x)):
            is_dir, size, mt = local[p]
            if is_dir:
                continue
            i = path2id.get(p)
            if self._needs_upload(self.items.get(i) if i else None, local[p]):
                ups.append({"rel": p, "size": size, "mt": mt})
            elif not i or (size, mt) != (self.items[i]["lsize"], self.items[i]["lmtime"]):
                self.stats["pending"] = True              # soubor se právě zapisuje: zkusit znovu za chvíli
        self._plan(up=len(ups), bytes=sum(j["size"] for j in ups))
        if self.stop.is_set():
            return False
        if ups:
            ok &= self._run_jobs(ups, self._up_work, self._up_finish, self._up_failed)
        return ok

    @staticmethod
    def _needs_upload(row, v):
        _, size, mt = v
        if row and (size, mt) == (row["lsize"], row["lmtime"]):
            return False
        return abs(time.time() - mt / 1e9) >= 2   # soubor se právě nezapisuje (čas v budoucnosti nevadí)

    def _up_work(self, j):
        if self.stop.is_set():
            return None
        rel = j["rel"]
        path = self.cfg.root / rel
        try:
            j["size"], j["mt"] = sig(path)
        except FileNotFoundError:                         # mezitím smazán: vyřeší další průchod
            return None
        self._active(path, True)
        try:
            return self.g.upload(rel, path, lambda d, t: self._progress(rel, "up", d, t), self.lim_up)
        finally:
            self._active(path, False)

    def _up_finish(self, j, it):
        rel, size, mt = j["rel"], j["size"], j["mt"]
        self._progress(rel, "up", size, size)
        h = it.get("file", {}).get("hashes", {})
        self.put({"id": it["id"], "parent_id": it["parentReference"]["id"], "name": it["name"], "is_dir": 0,
                  "size": it.get("size", size), "etag": it.get("eTag"),
                  "rhash": h.get("quickXorHash") or h.get("sha1Hash"), "lsize": size, "lmtime": mt})
        self.stats["up"] += 1
        self._hist("up", rel, size)
        self._plan(done=1, bytes_done=size)

    def _up_failed(self, j, e):
        if e is not None:
            self._err(j["rel"], e)
            self._plan(done=1, bytes_done=j["size"])
