"""Simulovaný server pCloud API (jen pro testy): dvě oblasti (us/eu), diff události, multipart nahrávání."""
import hashlib
import http.server
import json
import re
import secrets
import threading
import time
import urllib.parse
from email.utils import formatdate


def rfc(ts):
    return formatdate(ts, usegmt=True)


class Fake:
    def __init__(self):
        self.lock = threading.RLock()
        self.stat_lock = threading.Lock()
        self.diffid, self.events = 0, []
        self.folders = {0: {"name": "", "parent": None, "mtime": time.time()}}
        self.files = {}
        self.seq = 100
        self.users = {"marek@example.com": ("tajne", "eu")}      # heslo, oblast
        self.tokens = {}
        self.require_tfa = False
        self.no_recursive_root = False
        self.throttle, self.inflight, self.max_inflight = 0, 0, 0
        self.uploads, self.renames = 0, 0

    # --- metadata
    def meta_file(self, fid):
        f = self.files[fid]
        return {"name": f["name"], "id": f"f{fid}", "fileid": fid, "isfolder": False, "parentfolderid": f["parent"],
                "size": len(f["data"]), "hash": int(hashlib.sha1(f["data"]).hexdigest()[:12], 16),
                "modified": rfc(f["mtime"]), "created": rfc(f["mtime"]), "contenttype": "application/octet-stream",
                "ismine": True}

    def meta_folder(self, did, contents=False, recursive=False, nofiles=False):
        d = self.folders[did]
        m = {"name": d["name"], "id": f"d{did}", "folderid": did, "isfolder": True, "parentfolderid": d["parent"] or 0,
             "modified": rfc(d["mtime"]), "created": rfc(d["mtime"]), "ismine": True}
        if contents:
            kids = [self.meta_folder(c, contents=recursive, recursive=recursive, nofiles=nofiles)
                    for c, v in sorted(self.folders.items()) if v["parent"] == did and c != 0]
            if not nofiles:
                kids += [self.meta_file(f) for f, v in sorted(self.files.items()) if v["parent"] == did]
            m["contents"] = kids
        return m

    def emit(self, event, meta):
        self.diffid += 1
        self.events.append({"diffid": self.diffid, "time": int(time.time()), "event": event, "metadata": meta})

    # --- hledání
    def folder_by_path(self, path):
        cur = 0
        for part in [x for x in path.split("/") if x]:
            nxt = next((i for i, v in self.folders.items() if v["parent"] == cur and v["name"] == part and i != 0), None)
            if nxt is None:
                return None
            cur = nxt
        return cur

    def file_in(self, parent, name):
        return next((i for i, v in self.files.items() if v["parent"] == parent and v["name"] == name), None)

    def folder_in(self, parent, name):
        return next((i for i, v in self.folders.items() if v["parent"] == parent and v["name"] == name and i != 0), None)

    def new_id(self):
        self.seq += 1
        return self.seq

    # --- operace „na serveru“ (z testů i z API)
    def mkdirs(self, path):
        cur = 0
        for part in [x for x in path.split("/") if x]:
            nxt = self.folder_in(cur, part)
            if nxt is None:
                nxt = self.new_id()
                self.folders[nxt] = {"name": part, "parent": cur, "mtime": time.time()}
                self.emit("createfolder", self.meta_folder(nxt))
            cur = nxt
        return cur

    def put_file(self, path, data, mtime=None):
        parent_path, _, name = path.rpartition("/")
        parent = self.mkdirs(parent_path)
        return self.put_in(parent, name, data, mtime)

    def put_in(self, parent, name, data, mtime=None):
        fid = self.file_in(parent, name)
        if fid:
            self.files[fid].update(data=data, mtime=mtime or time.time())
            self.emit("modifyfile", self.meta_file(fid))
        else:
            fid = self.new_id()
            self.files[fid] = {"name": name, "parent": parent, "data": data, "mtime": mtime or time.time()}
            self.emit("createfile", self.meta_file(fid))
        return fid

    def find(self, path):
        parent_path, _, name = path.rpartition("/")
        parent = self.folder_by_path(parent_path)
        if parent is None:
            return None
        fid = self.file_in(parent, name)
        return self.files[fid] | {"id": fid} if fid else None

    def delete_file(self, fid):
        meta = self.meta_file(fid)
        del self.files[fid]
        self.emit("deletefile", meta)

    def delete_folder(self, did):
        for f in [i for i, v in self.files.items() if v["parent"] == did]:
            del self.files[f]
        for c in [i for i, v in self.folders.items() if v["parent"] == did and i != 0]:
            self.delete_folder(c)
        meta = self.meta_folder(did)
        del self.folders[did]
        self.emit("deletefolder", meta)

    def rename_file(self, fid, to_parent, to_name):
        self.files[fid].update(parent=to_parent, name=to_name)
        self.emit("modifyfile", self.meta_file(fid))
        self.renames += 1

    def rename_folder(self, did, to_parent, to_name):
        self.folders[did].update(parent=to_parent, name=to_name)
        self.emit("modifyfolder", self.meta_folder(did))
        self.renames += 1


def parse_multipart(body, ctype):
    boundary = re.search(r"boundary=(.+)$", ctype).group(1).encode()
    for part in body.split(b"--" + boundary):
        if b"Content-Disposition" in part and b"filename=" in part:
            head, _, data = part.partition(b"\r\n\r\n")
            if data.endswith(b"\r\n"):
                data = data[:-2]
            return re.search(rb'filename="([^"]*)"', head).group(1).decode(), data
    return None, b""


class Handler(http.server.BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.1"

    def log_message(self, *a):
        pass

    def reply(self, obj=None, raw=None, code=200):
        body = raw if raw is not None else json.dumps(obj).encode()
        self.send_response(code)
        if raw is None:
            self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    do_GET = do_POST = lambda self: self.route()

    def route(self):
        F = self.server.fake
        u = urllib.parse.urlsplit(self.path)
        path = urllib.parse.unquote(u.path)
        p = {k: v[0] for k, v in urllib.parse.parse_qs(u.query).items()}
        n = int(self.headers.get("Content-Length", 0))
        body = self.rfile.read(n) if n else b""
        if len(body) < n:                                   # klient přenos přerušil: neúplný požadavek se zahodí
            self.close_connection = True
            return
        ctype = self.headers.get("Content-Type", "")
        m = re.match(r"^/dl/(\d+)$", path)
        if m:
            with F.lock:
                data = F.files[int(m[1])]["data"]
            return self.stream(F, data)
        upload = None
        if path == "/uploadfile" and ctype.startswith("multipart/"):
            upload = parse_multipart(body, ctype)
        elif body and "urlencoded" in ctype:
            p.update({k: v[0] for k, v in urllib.parse.parse_qs(body.decode()).items()})
        with F.lock:
            res = self.dispatch(F, path.lstrip("/"), p, upload)
        return self.reply(res)

    def stream(self, F, data):
        with F.stat_lock:
            F.inflight += 1
            F.max_inflight = max(F.max_inflight, F.inflight)
        try:
            if F.throttle:
                self.send_response(200)
                self.send_header("Content-Length", str(len(data)))
                self.end_headers()
                for k in range(0, len(data), 262144):
                    self.wfile.write(data[k:k + 262144])
                    self.wfile.flush()
                    if k + 262144 < len(data):
                        time.sleep(F.throttle)
                return
            return self.reply(raw=data)
        finally:
            with F.stat_lock:
                F.inflight -= 1

    # --- metody API
    def dispatch(self, F, method, p, upload):
        err = lambda code, text: {"result": code, "error": text}      # noqa: E731
        if method == "userinfo" and "username" in p:
            user = F.users.get(p["username"])
            if not user or user[0] != p.get("password") or user[1] != self.server.region:
                return err(2000, "Log in failed.")
            if F.require_tfa and p.get("tfa_code") != "123456":
                return err(2297, "Please provide code.")
            tok = secrets.token_hex(16)
            F.tokens[tok] = p["username"]
            return {"result": 0, "auth": tok, "email": p["username"], "quota": 10 ** 12, "usedquota": 5 * 10 ** 9}
        oauth = getattr(F, "oauth", set())
        if "access_token" in p:        # OAuth token se přijímá jen jako access_token (jinak „Log in failed.“ jako u pravého pCloudu)
            p["auth"] = p["access_token"] if p["access_token"] in oauth else None
        elif p.get("auth") in oauth:
            return err(2000, "Log in failed.")
        if p.get("auth") not in F.tokens:
            return err(2094, "Invalid 'auth' provided.")
        if method == "userinfo":
            return {"result": 0, "email": F.tokens[p["auth"]], "quota": 10 ** 12, "usedquota": 5 * 10 ** 9}
        if method in ("listfolder", "stat"):
            did = int(p["folderid"]) if "folderid" in p else F.folder_by_path(p.get("path", "/"))
            if method == "stat" and did is None:
                parent_path, _, name = p["path"].rpartition("/")
                parent = F.folder_by_path(parent_path)
                fid = F.file_in(parent, name) if parent is not None else None
                return {"result": 0, "metadata": F.meta_file(fid)} if fid else err(2009, "File or folder not found.")
            if did is None or did not in F.folders:
                return err(2005, "Directory does not exist.")
            if method == "stat":
                return {"result": 0, "metadata": F.meta_folder(did)}
            if F.no_recursive_root and did == 0 and p.get("recursive") == "1":
                return err(1101, "Invalid request.")
            return {"result": 0, "metadata": F.meta_folder(did, contents=True, recursive=p.get("recursive") == "1",
                                                           nofiles=p.get("nofiles") == "1")}
        if method == "diff":
            if "last" in p:
                ents = F.events[-int(p["last"]):] if int(p["last"]) > 0 else []
            else:
                ents = [e for e in F.events if e["diffid"] > int(p.get("diffid", 0))][:int(p.get("limit", 1000))]
            if "last" in p:         # skutečný server vrací vždy poslední diffid (i pro last=0)
                return {"result": 0, "diffid": F.events[-1]["diffid"] if F.events else 0, "entries": ents}
            return {"result": 0, "diffid": ents[-1]["diffid"] if ents else int(p.get("diffid", 0)), "entries": ents}
        if method == "getfilelink":
            fid = int(p["fileid"])
            if fid not in F.files:
                return err(2009, "File not found.")
            return {"result": 0, "hosts": [f"127.0.0.1:{self.server.server_address[1]}"], "path": f"/dl/{fid}"}
        if method == "uploadfile":
            did = int(p["folderid"]) if "folderid" in p else F.folder_by_path(p.get("path", "/"))
            if did is None:
                return err(2005, "Directory does not exist.")
            name, data = upload
            F.uploads += 1
            fid = F.put_in(did, p.get("filename", name), data, float(p["mtime"]) if "mtime" in p else None)
            return {"result": 0, "metadata": [F.meta_file(fid)], "fileids": [fid]}
        if method in ("createfolder", "createfolderifnotexists"):
            parent = int(p["folderid"])
            existing = F.folder_in(parent, p["name"])
            if existing:
                return {"result": 0, "metadata": F.meta_folder(existing), "created": False}
            did = F.new_id()
            F.folders[did] = {"name": p["name"], "parent": parent, "mtime": time.time()}
            F.emit("createfolder", F.meta_folder(did))
            return {"result": 0, "metadata": F.meta_folder(did), "created": True}
        if method == "renamefile":
            fid, to_parent, to_name = int(p["fileid"]), int(p["tofolderid"]), p["toname"]
            other = F.file_in(to_parent, to_name)
            if other and other != fid:
                return err(2004, "File or folder already exists.")
            F.rename_file(fid, to_parent, to_name)
            return {"result": 0, "metadata": F.meta_file(fid)}
        if method == "renamefolder":
            did, to_parent, to_name = int(p["folderid"]), int(p["tofolderid"]), p["toname"]
            other = F.folder_in(to_parent, to_name)
            if other and other != did:
                return err(2004, "File or folder already exists.")
            F.rename_folder(did, to_parent, to_name)
            return {"result": 0, "metadata": F.meta_folder(did)}
        if method == "deletefile":
            fid = int(p["fileid"])
            if fid not in F.files:
                return err(2009, "File not found.")
            F.delete_file(fid)
            return {"result": 0, "metadata": {}}
        if method == "deletefolderrecursive":
            did = int(p["folderid"])
            if did not in F.folders:
                return err(2005, "Directory does not exist.")
            F.delete_folder(did)
            return {"result": 0, "deletedfiles": 0, "deletedfolders": 1}
        if method == "checksumfile":
            data = F.files[int(p["fileid"])]["data"]
            return {"result": 0, "sha1": hashlib.sha1(data).hexdigest(), "md5": hashlib.md5(data).hexdigest(),
                    "sha256": hashlib.sha256(data).hexdigest()}
        if method in ("getfilepublink", "getfolderpublink"):
            return {"result": 0, "link": "https://u.pcloud.link/publink/show?code=TEST" + p.get("fileid", p.get("folderid", ""))}
        return err(2012, "Unknown method")


def start():
    """Dva servery (us, eu) nad jedním stavem. Vrací (fake, {oblast: 'host:port'})."""
    fake, hosts = Fake(), {}
    for region in ("us", "eu"):
        srv = http.server.ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        srv.fake, srv.region = fake, region
        threading.Thread(target=srv.serve_forever, daemon=True).start()
        hosts[region] = f"127.0.0.1:{srv.server_address[1]}"
    return fake, hosts
