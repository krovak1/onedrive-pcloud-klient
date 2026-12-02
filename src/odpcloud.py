"""odpcloud – klient pro pCloud: přihlášení jménem a heslem, seznam změn (diff), přenosy souborů.

Má stejné rozhraní jako Graph (OneDrive) z odcore.py, takže ho synchronizační engine používá beze změn.
Identifikátory jsou předpony: "d123" = složka, "f456" = soubor (ve pCloudu mají složky a soubory vlastní číslování).
"""
import email.utils
import http.server
import base64
import json
import os
import secrets
import shutil
import threading
import time
import urllib.error
import urllib.parse
import urllib.request
from datetime import timezone
from pathlib import Path

from odcore import AuthError, GraphError, NetError, ResyncRequired, log

HOSTS = ("api.pcloud.com", "eapi.pcloud.com")          # USA a Evropa; účet je jen v jednom z nich


# ---------------------------------------------------------------- pomocné funkce
def _iso(s):
    """Datum z pCloudu (RFC 2822) -> ISO 8601 v UTC."""
    try:
        return email.utils.parsedate_to_datetime(s).astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
    except (TypeError, ValueError):
        return None


def to_item(m):
    """Metadata pCloudu -> slovník ve tvaru položky OneDrive/Graph (to engine očekává)."""
    mod = _iso(m.get("modified"))
    it = {"id": m["id"], "name": m["name"], "parentReference": {"id": f"d{m.get('parentfolderid', 0)}"},
          "lastModifiedDateTime": mod, "fileSystemInfo": {"lastModifiedDateTime": mod}}
    if m.get("isfolder"):
        it.update(folder={}, size=0, eTag=f"d{m.get('modified', '')}")
    else:
        h = str(m.get("hash", ""))
        it.update(size=int(m.get("size", 0)), eTag=h, file={"hashes": {"quickXorHash": "pc" + h}})
    return it


def _num(item_id):
    return int(str(item_id)[1:])


# ---------------------------------------------------------------- přihlášení
# ID aplikace „OneDrive Klient“ registrované v pCloud My Apps (veřejné; tajný klíč aplikace se nepoužívá)
DEFAULT_CLIENT_ID = "FP1Y84oXQ18"


class PCloudAuth:
    """Přihlášení jménem a heslem. Token (auth) se uloží do souboru s právy 600, heslo se nikam neukládá."""

    def __init__(self, cfg):
        self.cfg = cfg
        self.file = cfg.dir / "pcloud-token.json"
        self.lock = threading.Lock()
        try:
            self.tok = json.loads(self.file.read_text())
        except (OSError, ValueError):
            self.tok = {}
        log.info("pCloud: soubor s tokenem %s, přihlášen: %s", self.file, bool(self.tok.get("auth")))

    @property
    def scheme(self):
        return self.cfg["pcloud_scheme"] or "https"

    @property
    def host(self):
        hosts = self.cfg["pcloud_hosts"] or HOSTS
        return self.tok.get("host") or hosts[0]

    @property
    def email(self):
        return self.tok.get("email", "")

    def logged_in(self):
        return bool(self.tok.get("auth"))

    def token(self):
        t = self.tok.get("auth")
        if not t:
            raise AuthError("Nepřihlášeno", reauth=True)
        return t

    access_token = token                               # kompatibilita s Auth (OneDrive)

    @property
    def param(self):
        """OAuth tokeny pCloud přijímá jen v parametru access_token, tokeny z přihlášení heslem / webu v parametru auth."""
        return "access_token" if self.tok.get("oauth") else "auth"

    def invalidate(self):
        pass

    def logout(self):
        self.tok = {}
        self.file.unlink(missing_ok=True)

    def _store(self, tok):
        self.tok = tok
        tmp = self.file.with_suffix(".tmp")
        fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
        with os.fdopen(fd, "w") as f:
            json.dump(tok, f)
        tmp.replace(self.file)

    def _userinfo(self, host, email_, password, code=""):
        q = {"getauth": 1, "username": email_, "password": password}
        if code:        # dvoufázové ověření: pCloud název parametru nedokumentuje, posílají se běžné varianty
            q.update({"code": code, "tfa_code": code, "tfacode": code})
        body = urllib.parse.urlencode(q).encode()
        req = urllib.request.Request(f"{self.scheme}://{host}/userinfo", body,
                                     {"Content-Type": "application/x-www-form-urlencoded"})
        try:
            with urllib.request.urlopen(req, timeout=30) as r:
                res = json.load(r)
        except (urllib.error.URLError, TimeoutError, OSError, ValueError) as e:
            raise NetError(str(getattr(e, "reason", e))) from None
        code = res.get("result", -1)
        if code == 0 and res.get("auth"):
            return res
        text = res.get("error", "")
        if code == 4000:
            raise AuthError("Příliš mnoho pokusů o přihlášení, zkus to za chvíli.")
        if code == 2297 or "provide code" in text.lower() or "invalid code" in text.lower():
            self.need_code = True
            raise AuthError("Účet má dvoufázové ověření. Zadej šestimístný kód z ověřovací aplikace.", reauth=False)
        if code == 1141 or "tfa" in text.lower() or "two-factor" in text.lower() or "factor" in text.lower():
            raise AuthError("Účet má zapnuté dvoufázové ověření, které přihlášení jménem a heslem nepodporuje. "
                            "Vypni ho v nastavení pCloudu, nebo použij účet bez něj.")
        if code in (2000, 2012):
            raise AuthError("Nesprávný e-mail nebo heslo.", reauth=False)
        raise AuthError(text or "Přihlášení se nezdařilo", reauth=False)

    need_code = False
    REDIRECT = "http://localhost:53682/"

    def begin_web(self):
        """Přihlášení přes web pCloudu (OAuth2, token flow). Vyžaduje ID vlastní aplikace z pCloud My Apps."""
        cid = (self.cfg.data.get("pcloud_client_id") or "").strip() or DEFAULT_CLIENT_ID
        if not cid:
            raise AuthError("Chybí ID aplikace pCloudu.", reauth=False)
        state = base64.urlsafe_b64encode(os.urandom(12)).decode().rstrip("=")
        q = urllib.parse.urlencode({"client_id": cid, "response_type": "token",
                                    "redirect_uri": self.REDIRECT, "state": state})
        return {"url": "https://my.pcloud.com/oauth2/authorize?" + q, "state": state, "redirect": self.REDIRECT}

    def finish_token(self, token):
        """Ověří přístupový token (např. z přihlášení na webu my.pcloud.com) a uloží ho."""
        last = None
        for host in (self.tok.get("host"),) + tuple(self.cfg["pcloud_hosts"] or HOSTS):
            if not host:
                continue
            req = urllib.request.Request(f"{self.scheme}://{host}/userinfo?" + urllib.parse.urlencode({"auth": token}))
            try:
                with urllib.request.urlopen(req, timeout=30) as r:
                    res = json.load(r)
            except (urllib.error.URLError, TimeoutError, OSError, ValueError) as e:
                last = NetError(str(getattr(e, "reason", e)))
                continue
            if res.get("result") == 0:
                with self.lock:
                    self._store({"auth": token, "host": host, "email": res.get("email", "")})
                return
            last = AuthError(res.get("error") or "Token nebyl přijat.", reauth=False)
        raise last or AuthError("Token nebyl přijat.", reauth=False)

    def finish_web(self, flow, url):
        frag = urllib.parse.parse_qs(urllib.parse.urlsplit(url).fragment or urllib.parse.urlsplit(url).query)
        f = {k: v[0] for k, v in frag.items()}
        if not f.get("access_token"):
            log.warning("pCloud OAuth: odpověď bez tokenu, přišly parametry: %s", ", ".join(sorted(f)) or "žádné")
        if f.get("error") or not f.get("access_token"):
            raise AuthError(f.get("error_description") or f.get("error") or "pCloud nevrátil přístupový token.", reauth=False)
        if f.get("state") != flow["state"]:
            raise AuthError("Neplatná odpověď (state).", reauth=False)
        host = f.get("hostname") or (HOSTS[1] if f.get("locationid") == "2" else HOSTS[0])
        req = urllib.request.Request(f"{self.scheme}://{host}/userinfo?" + urllib.parse.urlencode({"access_token": f["access_token"]}))
        try:
            with urllib.request.urlopen(req, timeout=30) as r:
                res = json.load(r)
        except (urllib.error.URLError, TimeoutError, OSError, ValueError) as e:
            raise NetError(str(getattr(e, "reason", e))) from None
        if res.get("result") != 0:
            raise AuthError(res.get("error") or "Token nebyl přijat.", reauth=False)
        with self.lock:
            self._store({"auth": f["access_token"], "oauth": True, "host": host, "email": res.get("email", "")})

    PAGE = ("<!doctype html><meta charset=utf-8><title>pCloud</title><body style=\"font-family:sans-serif;text-align:center;margin-top:20vh\">"
            "<h2 id=m>Dokončuji přihlášení…</h2><script>"
            "var q=location.hash.substring(1)||location.search.substring(1);"
            "fetch('/cb?'+q).then(function(){document.getElementById('m').textContent='Hotovo, toto okno můžeš zavřít a vrátit se do aplikace.'})"
            ".catch(function(){document.getElementById('m').textContent='Nepodařilo se předat přihlášení aplikaci.'});"
            "</script></body>")

    def login_browser(self, open_url, cancel=None, timeout=300):
        """Přihlášení v systémovém prohlížeči: OAuth (token flow), odpověď zachytí lokální server na localhost:53682."""
        flow = self.begin_web()
        got = {}

        class H(http.server.BaseHTTPRequestHandler):
            def log_message(self, *a):
                pass

            def do_GET(self):
                if self.path.startswith("/cb"):
                    got["q"] = self.path[4:]
                    body = b"ok"
                    ctype = "text/plain"
                else:
                    body = PCloudAuth.PAGE.encode()
                    ctype = "text/html; charset=utf-8"
                self.send_response(200)
                self.send_header("Content-Type", ctype)
                self.send_header("Content-Length", str(len(body)))
                self.end_headers()
                self.wfile.write(body)

        port = int(urllib.parse.urlsplit(self.REDIRECT).port or 53682)
        try:
            srv = http.server.HTTPServer(("127.0.0.1", port), H)
        except OSError as e:
            raise AuthError(f"Nelze otevřít lokální port {port} pro přihlášení: {e}", reauth=False) from None
        srv.timeout = 0.4
        try:
            open_url(flow["url"])
            end = time.time() + timeout
            while "q" not in got:
                if (cancel is not None and cancel.is_set()) or time.time() > end:
                    raise AuthError("Přihlášení bylo zrušeno nebo vypršel čas.", reauth=False)
                srv.handle_request()
        finally:
            srv.server_close()
        self.finish_web(flow, self.REDIRECT + "#" + got["q"])

    def login(self, email_, password, code=""):
        """Zkusí obě oblasti pCloudu (USA a Evropa); účet je vždy jen v jedné z nich."""
        email_ = email_.strip()
        if not email_ or not password:
            raise AuthError("Zadej e-mail a heslo.")
        errors = []
        self.need_code = False
        for host in (self.cfg["pcloud_hosts"] or HOSTS):
            try:
                res = self._userinfo(host, email_, password, code.strip())
            except AuthError as e:
                errors.append(e)
                continue
            with self.lock:
                self._store({"auth": res["auth"], "host": host, "email": res.get("email", email_)})
            return
        raise errors[-1] if errors else AuthError("Přihlášení se nezdařilo")


# ---------------------------------------------------------------- klient
class _Upload:
    """Tělo multipart požadavku čtené po blocích: hlavička + soubor (s omezením rychlosti a hlášením průběhu) + patička."""

    def __init__(self, head, path, tail, size, progress, limiter):
        self.head, self.tail, self.size = head, tail, size
        self.f = open(path, "rb")
        self.sent, self.progress, self.limiter = 0, progress, limiter

    def read(self, n=8192):
        if self.head:
            b, self.head = self.head[:n], self.head[n:]
            return b
        if self.f is not None:
            b = self.f.read(n)
            if b:
                if self.limiter is not None:
                    self.limiter.consume(len(b))
                self.sent += len(b)
                if self.progress:
                    self.progress(self.sent, self.size)
                return b
            self.f.close()
            self.f = None
        if self.tail:
            b, self.tail = self.tail[:n], self.tail[n:]
            return b
        return b""

    def close(self):
        if self.f is not None:
            self.f.close()
            self.f = None


class PCloudClient:
    def __init__(self, cfg, auth):
        self.cfg, self.auth = cfg, auth

    # --- nízká úroveň
    def _url(self, method):
        return f"{self.auth.scheme}://{self.auth.host}/{method}"

    def call(self, method, **params):
        """Zavolá metodu API a vrátí odpověď; chyby API se mění na GraphError / AuthError, výpadky sítě na NetError."""
        params = {k: v for k, v in params.items() if v is not None}
        for attempt in range(5):
            params[self.auth.param] = self.auth.token()
            req = urllib.request.Request(self._url(method), urllib.parse.urlencode(params).encode(),
                                         {"Content-Type": "application/x-www-form-urlencoded"})
            try:
                with urllib.request.urlopen(req, timeout=60) as r:
                    res = json.load(r)
            except (urllib.error.URLError, TimeoutError, ConnectionError, OSError, ValueError) as e:
                if attempt < 3:
                    time.sleep(2 ** attempt)
                    continue
                raise NetError(str(getattr(e, "reason", e))) from None
            code = res.get("result", -1)
            if code == 0:
                log.debug("pCloud %s → ok", method)
                return res
            if code in (4000, 5000, 5001) and attempt < 4:       # omezení počtu požadavků / chyba serveru: zkusit znovu
                time.sleep(min(2 ** attempt * 2, 30))
                continue
            shown = {k: v for k, v in params.items() if k not in ("auth", "access_token", "password")}
            log.warning("pCloud %s selhalo: %s %s (parametry: %s)", method, code, res.get("error", ""), shown)
            self._raise(code, f'{method}: {res.get("error", "")}')
        raise NetError("Příliš mnoho pokusů")

    @staticmethod
    def _raise(code, text):
        if code in (1000, 2094, 2095):
            raise AuthError(text or "Přihlášení vypršelo", reauth=True)
        status = {2005: 404, 2009: 404, 2004: 409, 2003: 403, 2008: 507}.get(code, 400)
        raise GraphError(status, text, str(code))

    def _folder_id(self, path):
        """Číslo složky podle cesty ('' = kořen)."""
        if not path:
            return 0
        return self.call("stat", path="/" + path)["metadata"]["folderid"]

    # --- informace o účtu
    def root_id(self):
        return "d0"

    def drive(self):
        u = self.call("userinfo")
        return {"owner": {"user": {"displayName": u.get("email", ""), "email": u.get("email", "")}},
                "quota": {"used": int(u.get("usedquota", 0)), "total": int(u.get("quota", 0))}}

    def me(self):
        u = self.call("userinfo")
        return {"displayName": u.get("email", ""), "userPrincipalName": u.get("email", "")}

    def child_folders(self, rel=""):
        r = self.call("listfolder", path="/" + rel, nofiles=1)
        return sorted((c["name"] for c in r["metadata"].get("contents", []) if c.get("isfolder")), key=str.lower)

    def root_folders(self):
        return self.child_folders("")

    def by_path(self, rel):
        try:
            return to_item(self.call("stat", path="/" + rel)["metadata"])
        except GraphError as e:
            if e.status == 404:
                return None
            raise

    def share_link(self, item_id):
        if str(item_id).startswith("f"):
            return self.call("getfilepublink", fileid=_num(item_id))["link"]
        return self.call("getfolderpublink", folderid=_num(item_id))["link"]

    web_url = share_link

    def sha1_of(self, item_id):
        return self.call("checksumfile", fileid=_num(item_id)).get("sha1")

    # --- změny
    def _current_diffid(self):
        return int(self.call("diff", last=0).get("diffid", 0))

    @staticmethod
    def _flatten(contents, out):
        for m in contents:
            out.append(to_item(m))
            if m.get("isfolder"):
                PCloudClient._flatten(m.get("contents", []), out)

    def _walk(self, items):
        """Výpis stromu po složkách (několik dotazů souběžně)."""
        from concurrent.futures import ThreadPoolExecutor
        todo = [0]
        with ThreadPoolExecutor(max_workers=6) as ex:
            while todo:
                batch, todo = todo, []
                for res in ex.map(lambda fid: self.call("listfolder", folderid=fid)["metadata"], batch):
                    for m in res.get("contents", []):
                        items.append(to_item(m))
                        if m.get("isfolder"):
                            todo.append(_num(m["id"]) if "folderid" not in m else m["folderid"])

    def delta(self, link=None):
        """Bez odkazu: celý strom (listfolder) + aktuální diffid. S odkazem: změny od posledního diffid."""
        if link is None:
            base = self._current_diffid()               # nejdřív diffid, potom výpis: změny mezi tím se jen zopakují
            items = [{"id": "d0", "name": "root", "root": {}, "folder": {}}]
            try:
                tree = self.call("listfolder", folderid=0, recursive=1)["metadata"]
                self._flatten(tree.get("contents", []), items)
            except GraphError as e:
                if e.code != "1101":           # některé účty rekurzivní výpis kořene odmítají: projde se složku po složce
                    raise
                log.info("pCloud: rekurzivní výpis nejde, procházím složky postupně")
                self._walk(items)
            return items, f"pc:{base}"
        diffid = int(str(link).split(":", 1)[1])
        last = {}                                        # id -> poslední událost (vytvoření i smazání v jedné dávce se sloučí)
        while True:
            r = self.call("diff", diffid=diffid, limit=1000)
            entries = r.get("entries", [])
            for e in entries:
                ev, m = e.get("event", ""), e.get("metadata")
                if ev == "reset":
                    raise ResyncRequired()
                if not isinstance(m, dict) or "id" not in m:
                    continue
                if ev in ("deletefile", "deletefolder", "deletefolderrecursive"):
                    last[m["id"]] = {"id": m["id"], "deleted": {}}
                elif ev in ("createfile", "modifyfile", "createfolder", "modifyfolder"):
                    last[m["id"]] = to_item(m)
            if entries:
                diffid = int(entries[-1].get("diffid", r.get("diffid", diffid)))
            if len(entries) < 1000:
                break
        return list(last.values()), f"pc:{diffid}"

    # --- přenosy
    def download(self, item_id, dest, progress=None, limiter=None):
        r = self.call("getfilelink", fileid=_num(item_id))
        url = f"{self.auth.scheme}://{r['hosts'][0]}{r['path']}"
        for attempt in range(3):
            try:
                done = 0
                step = 64 * 1024 if (limiter is not None and limiter.rate) else 256 * 1024
                with urllib.request.urlopen(urllib.request.Request(url), timeout=60) as resp, open(dest, "wb") as f:
                    while True:
                        b = resp.read(step)
                        if not b:
                            break
                        if limiter is not None:
                            limiter.consume(len(b))
                        f.write(b)
                        done += len(b)
                        if progress:
                            progress(done)
                return
            except (urllib.error.URLError, TimeoutError, ConnectionError, OSError) as e:
                if attempt == 2:
                    raise NetError(str(getattr(e, "reason", e))) from None
                time.sleep(2 ** attempt)

    def upload(self, rel, local, progress=None, limiter=None):
        parent, _, name = rel.rpartition("/")
        size = os.path.getsize(local)
        q = {"path": "/" + parent if parent else "/", "filename": name, "nopartial": 1,
             "mtime": int(os.path.getmtime(local)), self.auth.param: self.auth.token()}
        boundary = "----odk" + secrets.token_hex(12)
        safe = name.replace('"', "%22").replace("\r", "").replace("\n", "")
        head = (f'--{boundary}\r\nContent-Disposition: form-data; name="file"; filename="{safe}"\r\n'
                "Content-Type: application/octet-stream\r\n\r\n").encode()
        tail = f"\r\n--{boundary}--\r\n".encode()
        url = self._url("uploadfile") + "?" + urllib.parse.urlencode(q)
        for attempt in range(3):
            body = _Upload(head, local, tail, size, progress, limiter)
            req = urllib.request.Request(url, body, {"Content-Type": f"multipart/form-data; boundary={boundary}",
                                                       "Content-Length": str(len(head) + size + len(tail))}, method="POST")
            try:
                with urllib.request.urlopen(req, timeout=120) as r:
                    res = json.load(r)
            except (urllib.error.URLError, TimeoutError, ConnectionError, OSError, ValueError) as e:
                if attempt == 2:
                    raise NetError(str(getattr(e, "reason", e))) from None
                time.sleep(2 ** attempt)
                continue
            finally:
                body.close()
            code = res.get("result", -1)
            if code != 0:
                if code in (5000, 5001, 4000) and attempt < 2:
                    time.sleep(2 ** attempt)
                    continue
                self._raise(code, res.get("error", ""))
            if progress:
                progress(size, size)
            return to_item(res["metadata"][0])
        raise NetError("Nahrávání se nepodařilo")

    def mkdir(self, rel):
        parent, _, name = rel.rpartition("/")
        r = self.call("createfolderifnotexists", folderid=self._folder_id(parent), name=name)
        return to_item(r["metadata"])

    def move(self, item_id, name, parent_id):
        pid = _num(parent_id)
        if str(item_id).startswith("f"):
            r = self.call("renamefile", fileid=_num(item_id), tofolderid=pid, toname=name)
        else:
            r = self.call("renamefolder", folderid=_num(item_id), tofolderid=pid, toname=name)
        return to_item(r["metadata"])

    def delete(self, item_id):
        try:
            if str(item_id).startswith("f"):
                self.call("deletefile", fileid=_num(item_id))
            else:
                self.call("deletefolderrecursive", folderid=_num(item_id))
        except GraphError as e:
            if e.status != 404:
                raise
