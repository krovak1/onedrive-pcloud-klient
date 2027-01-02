"""Simulovaný Microsoft Graph + OAuth server pro testy (jen pro vývoj)."""
import base64
import hashlib
import http.server
import json
import re
import secrets
import threading
import time
import urllib.parse
from datetime import datetime, timezone


def iso(ts):
    return datetime.fromtimestamp(ts, timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


class Fake:
    def __init__(self):
        self.lock = threading.RLock()
        self.ver, self.seq, self.refreshes, self.chunks, self.expires = 1, 0, 0, 0, 3600
        self.items = {"root": {"id": "root", "name": "root", "parent": None, "dir": True, "ver": 1, "data": b""}}
        self.gone, self.sessions, self.codes = {}, {}, {}
        self.stat_lock = threading.Lock()
        self.inflight = self.max_inflight = self.up_inflight = self.max_up_inflight = 0
        self.puts = self.patches = 0
        self.throttle = self.put_delay = 0

    def bump(self):
        self.ver += 1
        return self.ver

    def child(self, parent, name):
        for it in self.items.values():
            if it["parent"] == parent and it["name"].lower() == name.lower():
                return it
        return None

    def add(self, parent, name, dir=False, data=b""):
        self.seq += 1
        it = {"id": f"ID{self.seq}", "name": name, "parent": parent, "dir": dir, "data": data,
              "ver": self.bump(), "mtime": int(time.time())}
        self.items[it["id"]] = it
        return it

    def mkdirs(self, parts):
        cur = "root"
        for p in parts:
            c = self.child(cur, p) or self.add(cur, p, dir=True)
            cur = c["id"]
        return cur

    def find(self, path):
        cur = self.items["root"]
        for p in [x for x in path.split("/") if x]:
            cur = self.child(cur["id"], p)
            if cur is None:
                return None
        return cur

    def put_file(self, path, data, mtime=None):
        parts = path.split("/")
        parent = self.mkdirs(parts[:-1])
        it = self.child(parent, parts[-1])
        if it:
            it.update(data=data, ver=self.bump(), mtime=mtime or int(time.time()))
            return it, 200
        it = self.add(parent, parts[-1], data=data)
        if mtime:
            it["mtime"] = mtime
        return it, 201

    def delete(self, i):
        for c in [x["id"] for x in self.items.values() if x["parent"] == i]:
            self.delete(c)
            self.gone.pop(c, None)
        self.items.pop(i, None)
        self.gone[i] = self.bump()

    def touch(self, i, **kw):
        self.items[i].update(kw)
        self.items[i]["ver"] = self.bump()

    def jitem(self, it):
        d = {"id": it["id"], "name": it["name"], "eTag": f'"{it["id"]}.{it["ver"]}"',
             "parentReference": {"id": it["parent"]}, "lastModifiedDateTime": iso(it.get("mtime", 0)),
             "fileSystemInfo": {"lastModifiedDateTime": iso(it.get("mtime", 0))}}
        if it["dir"]:
            d["folder"] = {"childCount": 0}
            d["size"] = 0
        else:
            sha = hashlib.sha1(it["data"]).hexdigest().upper()
            d["size"] = len(it["data"])
            d["file"] = {"hashes": {"sha1Hash": sha, "quickXorHash": "QX" + sha[:12]}}
        return d


class Handler(http.server.BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.1"

    def log_message(self, *a):
        pass

    def send(self, code, obj=None, raw=None, headers=None):
        body = raw if raw is not None else (json.dumps(obj).encode() if obj is not None else b"")
        self.send_response(code)
        for k, v in (headers or {}).items():
            self.send_header(k, v)
        if obj is not None:
            self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    do_GET = do_POST = do_PUT = do_DELETE = do_PATCH = lambda self: self.route(self.command)

    def route(self, method):
        F = self.server.fake
        u = urllib.parse.urlsplit(self.path)
        path, q = urllib.parse.unquote(u.path), urllib.parse.parse_qs(u.query)
        n = int(self.headers.get("Content-Length", 0))
        body = self.rfile.read(n) if n else b""
        if len(body) < n:                                   # klient přenos přerušil: neúplný požadavek se zahodí
            self.close_connection = True
            return
        base = f"http://127.0.0.1:{self.server.server_address[1]}"
        mb = re.match(r"^/blob/(.+)$", path)
        if mb:                                              # obsah se posílá mimo zámek: umožní souběžná stahování
            with F.lock:
                data = F.items[mb[1]]["data"]
            return self.stream_blob(F, data)
        if method == "PUT" and path.endswith(":/content") and F.put_delay:
            with F.stat_lock:
                F.up_inflight += 1
                F.max_up_inflight = max(F.max_up_inflight, F.up_inflight)
            time.sleep(F.put_delay)
            with F.stat_lock:
                F.up_inflight -= 1
        with F.lock:
            if path == "/oauth2/v2.0/authorize":
                code = secrets.token_hex(8)
                F.codes[code] = q["code_challenge"][0]
                return self.send(302, headers={"Location": f'{q["redirect_uri"][0]}/?code={code}&state={q["state"][0]}'})
            if path == "/oauth2/v2.0/token":
                f = {k: v[0] for k, v in urllib.parse.parse_qs(body.decode()).items()}
                if f["grant_type"] == "authorization_code":
                    ch = base64.urlsafe_b64encode(hashlib.sha256(f["code_verifier"].encode()).digest()).rstrip(b"=").decode()
                    if F.codes.pop(f["code"], None) != ch:
                        return self.send(400, {"error": "invalid_grant", "error_description": "PKCE"})
                else:
                    F.refreshes += 1
                    if f["refresh_token"] != "RT":
                        return self.send(400, {"error": "invalid_grant", "error_description": "bad rt"})
                return self.send(200, {"access_token": f"AT{F.refreshes}", "refresh_token": "RT", "expires_in": F.expires})
            m = re.match(r"^/upload/(.+)$", path)
            if m:
                s = F.sessions[m[1]]
                a, b, total = map(int, re.match(r"bytes (\d+)-(\d+)/(\d+)", self.headers["Content-Range"]).groups())
                assert a == len(s["buf"]), "chunk mimo pořadí"
                s["buf"] += body
                F.chunks += 1
                if b + 1 == total:
                    F.puts += 1
                    it, code = F.put_file(s["path"], bytes(s["buf"]))
                    return self.send(code, F.jitem(it))
                return self.send(202, {"nextExpectedRanges": [f"{b + 1}-"]})
            if not self.headers.get("Authorization", "").startswith("Bearer AT"):
                return self.send(401, {"error": {"code": "InvalidAuthenticationToken", "message": "x"}})
            p = path[len("/v1.0"):]
            if p == "/me":
                return self.send(200, {"displayName": "Test"})
            if p == "/me/drive":
                return self.send(200, {"owner": {"user": {"displayName": "Marek Chromý"}},
                                       "quota": {"total": 1099511627776, "used": 268435456000}})
            if p == "/me/drive/root":
                return self.send(200, {"id": "root", "name": "root"})
            if p == "/me/drive/root/children" and method == "GET":
                return self.send(200, {"value": [F.jitem(i) for i in F.items.values() if i["parent"] == "root" and i["dir"]]})
            if p == "/me/drive/root/delta":
                since, skip = int(q.get("token", ["0"])[0]), int(q.get("skip", ["0"])[0])
                ent = [F.jitem(i) for i in F.items.values() if i["id"] != "root" and i["ver"] > since]
                ent += [{"id": g, "deleted": {}} for g, v in F.gone.items() if v > since]
                ent.sort(key=lambda e: e["id"], reverse=True)       # záměrně neuspořádané
                if since == 0:
                    ent.insert(0, {"id": "root", "name": "root", "root": {}, "folder": {}})
                page = ent[skip:skip + 3]
                if skip + 3 < len(ent):
                    return self.send(200, {"value": page, "@odata.nextLink":
                                           f"{base}/v1.0/me/drive/root/delta?token={since}&skip={skip + 3}"})
                return self.send(200, {"value": page, "@odata.deltaLink": f"{base}/v1.0/me/drive/root/delta?token={F.ver}"})
            m = re.match(r"^/me/drive/items/(.+)/content$", p)
            if m and method == "GET":
                return self.send(302, headers={"Location": f"{base}/blob/{m[1]}"})
            m = re.match(r"^/me/drive/items/([^/]+)$", p)
            if m and method == "PATCH":
                it = F.items.get(m[1])
                if not it:
                    return self.send(404, {"error": {"code": "itemNotFound", "message": "x"}})
                b = json.loads(body)
                new_name = b.get("name", it["name"])
                new_parent = b.get("parentReference", {}).get("id", it["parent"])
                other = F.child(new_parent, new_name)
                if other and other["id"] != it["id"]:
                    return self.send(409, {"error": {"code": "nameAlreadyExists", "message": "x"}})
                F.patches += 1
                it.update(name=new_name, parent=new_parent, ver=F.bump())
                return self.send(200, F.jitem(it))
            if m and method == "DELETE":
                if m[1] in F.items:
                    F.delete(m[1])
                    return self.send(204)
                return self.send(404, {"error": {"code": "itemNotFound", "message": "x"}})
            m = re.match(r"^/me/drive/root:/(.*?):/(content|createUploadSession|children)$", p)
            if m:
                rel, what = m[1], m[2]
                if what == "content" and method == "PUT":
                    F.puts += 1
                    it, code = F.put_file(rel, body)
                    return self.send(code, F.jitem(it))
                if what == "createUploadSession":
                    sid = secrets.token_hex(6)
                    F.sessions[sid] = {"path": rel, "buf": bytearray()}
                    return self.send(200, {"uploadUrl": f"{base}/upload/{sid}"})
                if what == "children" and method == "GET":
                    par = F.find(rel)
                    return self.send(200, {"value": [F.jitem(i) for i in F.items.values()
                                                     if par and i["parent"] == par["id"] and i["dir"]]})
                if what == "children":
                    return self.mk(F, F.find(rel)["id"], json.loads(body))
            if p == "/me/drive/root/children" and method == "POST":
                return self.mk(F, "root", json.loads(body))
            m = re.match(r"^/me/drive/root:/(.*)$", p)
            if m and method == "GET":
                it = F.find(m[1])
                return self.send(200, F.jitem(it)) if it else self.send(404, {"error": {"code": "itemNotFound", "message": "x"}})
        return self.send(404, {"error": {"code": "nope", "message": p}})

    def stream_blob(self, F, data):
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
                    if k + 262144 < len(data):          # po posledním bloku už se nečeká (klient má vše)
                        time.sleep(F.throttle)
                return
            return self.send(200, raw=data)
        finally:
            with F.stat_lock:
                F.inflight -= 1

    def mk(self, F, parent, b):
        if F.child(parent, b["name"]):
            return self.send(409, {"error": {"code": "nameAlreadyExists", "message": "x"}})
        return self.send(201, F.jitem(F.add(parent, b["name"], dir=True)))


def start():
    srv = http.server.ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    srv.fake = Fake()
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    return srv, srv.fake, f"http://127.0.0.1:{srv.server_address[1]}"
