"""Náhradní OneDrive (Microsoft Graph) a pCloud nad jedním smyšleným stromem souborů. Jen pro zkoušky.
  python3 ci-server.py 8099        GET /stav vypíše, co v cloudu je, POST /pridej?cesta=… přidá soubor
"""
import base64, email.utils, hashlib, http.server, io, json, math, random, re, sys, threading, time, urllib.parse
from PIL import Image, ImageDraw, ImageFilter

PORT = int(sys.argv[1]) if len(sys.argv) > 1 else 8099
LOCK = threading.RLock()
T = {}          # číslo → položka
GONE = {}       # číslo → čas změny
OLD = {}        # koš
SEQ = [100]
VER = [1]
LINKS = {}
ALBUMS = {}
SESS = {}
REV = {}


def quickxor(b):
    v = 0
    for i, x in enumerate(b[:0]):
        pass
    cells = bytearray(20)
    # každý 160. bajt má stejný posun: xor po sloupcích
    col = bytearray(160)
    for s in range(0, len(b), 160):
        for i, x in enumerate(b[s:s + 160]):
            col[i] ^= x
    acc = 0
    for i, x in enumerate(col):
        sh = (i * 11) % 160
        y = x << sh
        acc ^= (y & ((1 << 160) - 1)) | 0
        acc ^= y >> 160
    cells = bytearray(acc.to_bytes(20, "little"))
    for i, x in enumerate(len(b).to_bytes(8, "little")):
        cells[12 + i] ^= x
    return base64.b64encode(cells).decode()


def scene(seed, w=1200, h=900):
    """Smyšlená krajina, pokaždé jiná."""
    r = random.Random(seed)
    top = [(38, 84, 160), (250, 150, 90), (120, 170, 220), (70, 60, 120), (150, 200, 230)][seed % 5]
    low = [(170, 205, 235), (255, 215, 150), (235, 240, 245), (230, 130, 130), (240, 235, 200)][seed % 5]
    im = Image.new("RGB", (w, h))
    d = ImageDraw.Draw(im)
    for y in range(h):
        k = y / h
        d.line([(0, y), (w, y)], tuple(int(a + (b - a) * k) for a, b in zip(top, low)))
    sx, sy = r.randint(150, w - 150), r.randint(100, h // 3)
    d.ellipse([sx - 60, sy - 60, sx + 60, sy + 60], (255, 244, 205))
    im = im.filter(ImageFilter.GaussianBlur(3)); d = ImageDraw.Draw(im)
    for n in range(4):
        base = h * (0.45 + n * 0.13)
        a, b, p = r.uniform(30, 90), r.uniform(1.2, 3.4), r.uniform(0, 6)
        c = [(96, 122, 140), (70, 110, 90), (52, 92, 60), (34, 66, 40)][n] if seed % 3 else [(150, 160, 180), (190, 200, 215), (220, 226, 236), (245, 247, 250)][n]
        d.polygon([(0, h)] + [(x, base + a * math.sin(x / w * b * 6.28 / 2 + p) + a / 3 * math.sin(x / 60 + p)) for x in range(0, w + 8, 8)] + [(w, h)], c)
    if seed % 2:
        for _ in range(9):
            x, y = r.randint(0, w), r.randint(int(h * .75), h - 40); s = r.randint(40, 110)
            d.polygon([(x, y - s * 2), (x - s // 2, y), (x + s // 2, y)], (24, 52, 34))
    b = io.BytesIO(); im.save(b, "JPEG", quality=82)
    return b.getvalue()


def add(parent, name, data=None, when=None, **kw):
    SEQ[0] += 1; VER[0] += 1
    i = SEQ[0]
    T[i] = dict(id=i, parent=parent, name=name, dir=data is None, data=data or b"", when=when or time.time(), ver=VER[0], **kw)
    REV.setdefault(i, [])
    return i


def child(p, name):
    return next((x for x in T.values() if x["parent"] == p and x["name"].lower() == name.lower()), None)


def mk(path):
    p = 0
    for n in path.split("/"):
        if n:
            c = child(p, n); p = c["id"] if c else add(p, n)
    return p


def drop(i):
    for c in [x["id"] for x in T.values() if x["parent"] == i]:
        drop(c); OLD.pop(c, None)
    x = T.pop(i, None)
    if x:
        VER[0] += 1; GONE[i] = VER[0]; OLD[i] = dict(x, gone=time.time(), sub=[])


def path_of(i):
    out = []
    while i:
        x = T[i]; out.insert(0, x["name"]); i = x["parent"]
    return "/".join(out)


def pdf():
    objs = ["<</Type/Catalog/Pages 2 0 R>>", "<</Type/Pages/Kids[3 0 R]/Count 1>>", "<</Type/Page/Parent 2 0 R/MediaBox[0 0 595 842]/Contents 4 0 R/Resources<</Font<</F 5 0 R>>>>>>"]
    s = "BT /F 28 Tf 60 760 Td (Zkusebni faktura) Tj 0 -40 Td /F 14 Tf (Polozka 1 ... 1 250 Kc) Tj 0 -22 Td (Polozka 2 ... 480 Kc) Tj ET"
    objs += [f"<</Length {len(s)}>>stream\n{s}\nendstream", "<</Type/Font/Subtype/Type1/BaseFont/Helvetica>>"]
    out, pos = "%PDF-1.4\n", []
    for n, o in enumerate(objs, 1):
        pos.append(len(out)); out += f"{n} 0 obj{o}endobj\n"
    x = len(out)
    return (out + f"xref\n0 {len(objs) + 1}\n0000000000 65535 f \n" + "".join(f"{p:010d} 00000 n \n" for p in pos) + f"trailer<</Size {len(objs) + 1}/Root 1 0 R>>\nstartxref\n{x}\n%%EOF").encode()


def seed():
    now = time.time(); lt = time.localtime(now)
    foto = mk("Obrázky/Z fotoaparátu")
    n = 0
    for days in [0, 0, 0, 1, 1, 3, 3, 3, 3, 9, 9, 24, 24, 24, 40, 41, 41, 70, 70, 71, 95, 130, 131, 200, 210]:
        n += 1; t = now - days * 86400 - n * 700
        add(foto, time.strftime("IMG_%Y%m%d_%H%M%S.jpg", time.localtime(t)), scene(n), t, w=1200, h=900)
    for years, cnt in ((1, 4), (3, 3), (6, 2)):
        for k in range(cnt):
            n += 1; t = time.mktime((lt.tm_year - years, lt.tm_mon, min(lt.tm_mday, 28) if lt.tm_mon == 2 else lt.tm_mday, 11, k * 7, 0, 0, 0, -1))
            add(mk("Obrázky/Z fotoaparátu/%d" % (lt.tm_year - years)), time.strftime("IMG_%Y%m%d_%H%M%S.jpg", time.localtime(t)), scene(n + 40), t, w=1200, h=900)
    dov = mk("Obrázky/Dovolená Šumava")
    for k in range(6):
        add(dov, f"Šumava {k + 1}.jpg", scene(80 + k), now - 86400 * (160 + k), w=1200, h=900)
    snim = mk("Obrázky/Snímky obrazovky")
    for k in range(3):
        add(snim, f"Screenshot_{k}.png", scene(100 + k), now - 86400 * (5 + k), w=1200, h=900)
    alba = mk("Hudba/Lucie")
    add(alba, "cover.jpg", scene(200), now - 9e6, w=600, h=600)
    add(alba, "01 Píseň.mp3", b"ID3" + b"\0" * 90000, now - 9e6)
    dok = mk("Dokumenty")
    add(dok, "Faktura 2026.pdf", pdf(), now - 3600 * 5)
    add(dok, "Rozpočet domu.xlsx", b"PK" + b"x" * 48000, now - 86400 * 2)
    add(dok, "Smlouva.docx", b"PK" + b"y" * 31000, now - 86400 * 12)
    add(dok, "Poznámky.txt", "Nakoupit dřevo\nZavolat na úřad\nPříliš žluťoučký kůň\n".encode(), now - 7200)
    add(mk("Dokumenty/Dům"), "Obrázek 10.jpg", scene(300), now - 5e6, w=1200, h=900)
    add(mk("Dokumenty/Dům"), "Obrázek 2.jpg", scene(301), now - 5e6, w=1200, h=900)
    add(mk("Zálohy"), "telefon.zip", b"PK" + b"z" * 900000, now - 86400 * 60)
    add(0, "Začínáme.pdf", pdf(), now - 86400 * 300)
    x = child(dok, "Smlouva.docx"); x["shared"] = True
    LINKS[x["id"]] = "https://1drv.ms/w/zkouska"
    REV[x["id"]] = [(b"PK" + b"y" * 29000, now - 86400 * 30)]


THUMBS = {}


def thumb(i, w, h, crop):
    k = (i, T[i]["ver"], w, h, crop)
    if k not in THUMBS:
        im = Image.open(io.BytesIO(T[i]["data"])).convert("RGB")
        if crop:
            s = max(w / im.width, h / im.height); im = im.resize((round(im.width * s), round(im.height * s))); l, t = (im.width - w) // 2, (im.height - h) // 2; im = im.crop((l, t, l + w, t + h))
        else:
            im.thumbnail((w, h))
        b = io.BytesIO(); im.save(b, "JPEG", quality=80); THUMBS[k] = b.getvalue()
    return THUMBS[k]


def iso(t): return time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime(t))
def rfc(t): return email.utils.formatdate(t)
def hashnum(x): return str(int(hashlib.sha1(x["data"]).hexdigest()[:15], 16))


class H(http.server.BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.1"
    def log_message(self, *a): pass

    def out(self, o=None, code=200, head=(), kind="application/json"):
        b = o if isinstance(o, bytes) else b"" if o is None else json.dumps(o).encode()
        self.send_response(code)
        for k, v in head: self.send_header(k, v)
        if b: self.send_header("Content-Type", kind)
        self.send_header("Content-Length", str(len(b))); self.end_headers(); self.wfile.write(b)

    def err(self, code, text): self.out({"error": {"code": "x", "message": text}}, code)
    @property
    def base(self): return "http://" + self.headers.get("Host", f"127.0.0.1:{PORT}")

    def g(self, x):
        d = {"id": f"I{x['id']}" if x["id"] else "ROOT", "name": x["name"], "size": len(x["data"]), "createdDateTime": iso(x["when"]), "lastModifiedDateTime": iso(x["when"]),
             "fileSystemInfo": {"createdDateTime": iso(x["when"]), "lastModifiedDateTime": iso(x["when"])}, "parentReference": {"id": f"I{x['parent']}" if x["parent"] else "ROOT", "driveId": "D1"}}
        if x["dir"]: d["folder"] = {"childCount": sum(c["parent"] == x["id"] for c in T.values())}
        else:
            d["file"] = {"hashes": {"quickXorHash": x.setdefault("qx" + str(x["ver"]), quickxor(x["data"]))}}; d["@microsoft.graph.downloadUrl"] = f"{self.base}/blob/{x['id']}"
        if "w" in x: d["photo"] = {"takenDateTime": iso(x["when"])}; d["image"] = {"width": x["w"], "height": x["h"]}
        if x.get("shared"): d["shared"] = {"scope": "anonymous"}
        return d

    def p(self, x, deep=False):
        d = {"name": x["name"], "isfolder": x["dir"], "parentfolderid": x["parent"], "created": rfc(x["when"]), "modified": rfc(x["when"]), "ismine": True, "isshared": bool(x.get("shared")), "id": ("d" if x["dir"] else "f") + str(x["id"])}
        if x["dir"]:
            d["folderid"] = x["id"]
            if deep: d["contents"] = [self.p(c, True) for c in T.values() if c["parent"] == x["id"]]
        else: d.update(fileid=x["id"], size=len(x["data"]), hash=int(hashnum(x)), thumb="w" in x)
        if "w" in x: d.update(width=x["w"], height=x["h"])
        return d

    def go(self):
        u = urllib.parse.urlsplit(self.path); path = urllib.parse.unquote(u.path); q = dict(urllib.parse.parse_qsl(u.query))
        n = int(self.headers.get("Content-Length") or 0); body = self.rfile.read(n) if n else b""
        with LOCK:
            if path == "/stav": return self.out({"soubory": {path_of(i): len(x["data"]) for i, x in T.items() if not x["dir"]}, "slozky": [path_of(i) for i, x in T.items() if x["dir"]]})
            if path == "/znovu":
                for x in (T, GONE, OLD, LINKS, ALBUMS, SESS, REV, THUMBS): x.clear()
                seed(); return self.out({})
            if path == "/pridej": c = q["cesta"].rpartition("/"); add(mk(c[0]), c[2], b"nove", None); return self.out({})
            m = re.match(r"/blob/(\d+)$", path)
            if m:
                x = T.get(int(m[1])); r = self.headers.get("Range")
                if not x: return self.err(404, "není")
                if r: s = int(r[6:].split("-")[0]); return self.out(x["data"][s:], 206, [("Content-Range", f"bytes {s}-{len(x['data']) - 1}/{len(x['data'])}")], "application/octet-stream")
                return self.out(x["data"], kind="application/octet-stream")
            m = re.match(r"/tb/(\d+)/(\d+)/(\d+)/(\d)$", path)
            if m: return self.out(thumb(int(m[1]), int(m[2]), int(m[3]), m[4] == "1"), kind="image/jpeg")
            if path.startswith("/auth/token"): return self.out({"access_token": "A", "refresh_token": "R2", "expires_in": 3600})
            if path.startswith("/up/"): return self.session(path[4:], body)
            if path.startswith("/graph"): return self.graph(self.command, path[6:], q, body)
            return self.pcloud(path[1:], q, body)
    do_GET = do_POST = do_PUT = do_PATCH = do_DELETE = go

    # ------------------------------------------------ Microsoft Graph
    def node(self, s):
        """/me/drive/root:/cesta: nebo /me/drive/items/číslo[:/jméno:] → (rodič, jméno, položka, zbytek)"""
        m = re.match(r"/(?:me/drive|drive)/(root|items/(\w+))(?::/(.*?):)?(/.*)?$", s)
        if not m: return None
        i = 0 if m[1] == "root" or m[2] == "ROOT" else int(m[2][1:]) if m[2][1:].isdigit() else -1
        if m[3]:
            parts = m[3].split("/")
            for a in parts[:-1]: i = child(i, a)["id"]
            c = child(i, parts[-1]); return i, parts[-1], c, m[4] or ""
        return None, None, T.get(i) if i else dict(id=0, parent=0, name="root", dir=True, data=b"", when=0, ver=0), m[4] or ""

    def save(self, parent, name, data, how, when=None):
        x = child(parent, name)
        if x and how == "rename":
            k = 1
            while child(parent, name.replace(".", f" {k}.", 1)): k += 1
            name, x = name.replace(".", f" {k}.", 1), None
        if x: REV[x["id"]].insert(0, (x["data"], x["when"])); VER[0] += 1; x.update(data=data, ver=VER[0], when=when or time.time()); return x
        kw = {}
        if name.lower().endswith((".jpg", ".png")):
            try: kw = dict(zip("wh", Image.open(io.BytesIO(data)).size))
            except Exception: pass
        return T[add(parent, name, data, when, **kw)] if data else self.empty(parent, name)
    def empty(self, parent, name): i = add(parent, name, b"x"); T[i]["data"] = b""; T[i]["dir"] = False; return T[i]

    def session(self, k, body):
        s = SESS.get(k)
        if not s: return self.err(404, "relace")
        if self.command == "DELETE": SESS.pop(k); return self.out(code=204)
        if self.command == "GET": return self.out({"nextExpectedRanges": [f"{len(s['data'])}-"]})
        a, b, total = map(int, re.match(r"bytes (\d+)-(\d+)/(\d+)", self.headers["Content-Range"]).groups())
        if a != len(s["data"]): return self.err(416, "posun")
        s["data"] += body
        if len(s["data"]) < total: return self.out({"nextExpectedRanges": [f"{len(s['data'])}-"]}, 202)
        SESS.pop(k); return self.out(self.g(self.save(s["parent"], s["name"], s["data"], s["how"], s["when"])), 201)

    def graph(self, m, s, q, body):
        j = json.loads(body) if body[:1] == b"{" else {}
        if not self.headers.get("Authorization"): return self.err(401, "bez přihlášení")
        if s == "/me/drive": return self.out({"id": "D1", "owner": {"user": {"email": "marek@example.cz"}}, "quota": {"used": 412 << 30, "total": 1 << 40}})
        if s == "/me/drive/root/delta":
            since = int(q.get("token", 0)); l = [self.g(x) for x in T.values() if x["ver"] > since]
            if not since: l.insert(0, {"id": "ROOT", "name": "root", "root": {}, "folder": {}})
            return self.out({"value": l + [{"id": f"I{i}", "deleted": {}} for i, v in GONE.items() if v > since and i not in T and since], "@odata.deltaLink": f"{self.base}/graph/me/drive/root/delta?token={VER[0]}"})
        r = re.match(r"/me/drive/root/search\(q='(.*)'\)$", s)
        if r: return self.out({"value": [self.g(x) for x in T.values() if r[1].lower() in x["name"].lower()]})
        if s == "/drive/bundles":
            if m == "GET": return self.out({"value": [{"id": k, "name": v["name"], "bundle": {"childCount": len(v["items"]), "album": {"coverImageItemId": v["items"][0] if v["items"] else ""}}} for k, v in ALBUMS.items()]})
            SEQ[0] += 1; ALBUMS[f"B{SEQ[0]}"] = {"name": j["name"], "items": [c["id"] for c in j["children"]]}; return self.out({"id": f"B{SEQ[0]}"}, 201)
        r = re.match(r"/drive/(?:bundles|items)/(B\d+)(/children)?(?:/(\w+))?$", s)
        if r:
            a = ALBUMS[r[1]]
            if m == "GET": return self.out({"value": [self.g(T[int(i[1:])]) for i in a["items"]]})
            if m == "POST": a["items"].append(j["id"])
            elif r[3]: a["items"].remove(r[3])
            else: ALBUMS.pop(r[1])
            return self.out(code=204)
        nd = self.node(s)
        if not nd: return self.err(400, "neznám " + s)
        parent, name, x, rest = nd
        if rest == "/createUploadSession":
            k = str(len(SESS) + 1) + str(time.time_ns()); f = j["item"].get("fileSystemInfo", {})
            SESS[k] = dict(parent=parent, name=name, how=j["item"]["@microsoft.graph.conflictBehavior"], data=b"", when=time.mktime(time.strptime(f["createdDateTime"], "%Y-%m-%dT%H:%M:%SZ")) - time.timezone if f else None)
            return self.out({"uploadUrl": f"{self.base}/up/{k}"})
        if rest == "/content" and m == "PUT": return self.out(self.g(self.save(parent, name, body, q.get("@microsoft.graph.conflictBehavior", "replace"))), 201)
        if rest == "/restore":
            i = int(re.search(r"I(\d+)", s)[1]); o = OLD.pop(i, None)
            if not o: return self.err(404, "není v koši")
            VER[0] += 1; o["ver"] = VER[0]; T[i] = o; return self.out(self.g(o))
        if x is None: return self.err(404, "Soubor není.")
        if rest == "/children":
            if m == "GET": return self.out({"value": [self.g(c) for c in T.values() if c["parent"] == x["id"]]})
            if child(x["id"], j["name"]): return self.err(409, "existuje")
            return self.out(self.g(T[add(x["id"], j["name"])]), 201)
        if rest.startswith("/thumbnails"):
            r = re.match(r"c(\d+)x(\d+)(_crop)?", q["select"])
            if "w" not in x: return self.out({"value": []})
            return self.out({"value": [{"id": "0", q["select"]: {"url": f"{self.base}/tb/{x['id']}/{r[1]}/{r[2]}/{1 if r[3] else 0}"}}]})
        if rest == "/createLink": x["shared"] = True; VER[0] += 1; x["ver"] = VER[0]; LINKS[x["id"]] = f"https://1drv.ms/u/{x['id']}"; return self.out({"link": {"webUrl": LINKS[x["id"]]}}, 201)
        if rest == "/permissions": return self.out({"value": [{"id": "vlastnik", "roles": ["owner"]}, {"id": "odkaz", "roles": ["read"], "link": {}}]})
        if rest.startswith("/permissions/"): x.pop("shared", 0); VER[0] += 1; x["ver"] = VER[0]; return self.out(code=204)
        if rest == "/versions": return self.out({"value": [{"id": "ted", "size": len(x["data"]), "lastModifiedDateTime": iso(x["when"])}] + [{"id": f"v{k}", "size": len(d), "lastModifiedDateTime": iso(t)} for k, (d, t) in enumerate(REV[x["id"]])]})
        if rest.endswith("/restoreVersion"): d, t = REV[x["id"]][int(re.search(r"v(\d+)", rest)[1])]; self.save(x["parent"], x["name"], d, "replace"); return self.out(code=204)
        if rest == "/copy": self.copy(x, int(j["parentReference"]["id"][1:]) if j["parentReference"]["id"] != "ROOT" else 0, j["name"]); return self.out(code=202, head=[("Location", f"{self.base}/kopie")])
        if m == "DELETE": drop(x["id"]); return self.out(code=204)
        if m == "PATCH":
            p = j.get("parentReference", {}).get("id"); p = x["parent"] if p is None else 0 if p == "ROOT" else int(p[1:])
            c = child(p, j["name"])
            if c and c is not x: return self.err(409, "existuje")
            VER[0] += 1; x.update(name=j["name"], parent=p, ver=VER[0]); return self.out(self.g(x))
        return self.out(self.g(x))

    def copy(self, x, to, name):
        i = add(to, name, None if x["dir"] else x["data"], x["when"], **{k: x[k] for k in "wh" if k in x})
        for c in [c for c in T.values() if c["parent"] == x["id"]] if x["dir"] else []: self.copy(c, i, c["name"])

    # ------------------------------------------------ pCloud
    def pcloud(self, m, q, body):
        if m == "kopie": return self.out({"status": "completed"})
        if self.headers.get("Content-Type", "").startswith("application/x-www-form"): q.update(urllib.parse.parse_qsl(body.decode()))
        ok = lambda **k: self.out(dict(result=0, **k)); bad = lambda c, t="chyba": self.out({"result": c, "error": t})
        if not q.get("access_token"): return bad(1000)
        F = lambda k="fileid": T.get(int(q[k])); root = dict(id=0, parent=0, name="/", dir=True, data=b"", when=0, ver=0)
        D = lambda k="folderid": root if q[k] == "0" else T.get(int(q[k]))
        if m == "userinfo": return ok(email="marek@example.cz", usedquota=684 << 30, quota=2 << 40)
        if m == "diff":
            if "last" in q: return ok(diffid=VER[0], entries=[])
            s = int(q["diffid"]); l = [(x["ver"], "createfolder" if x["dir"] else "createfile", self.p(x)) for x in T.values() if x["ver"] > s] + [(v, "deletefolder" if OLD.get(i, {}).get("dir") else "deletefile", self.p(OLD[i])) for i, v in GONE.items() if v > s and i in OLD and i not in T]
            l.sort(key=lambda e: e[0]); return ok(diffid=VER[0], entries=[{"diffid": v, "event": e, "metadata": d} for v, e, d in l])
        if m == "listfolder":
            x = D()
            if not x: return bad(2005)
            d = self.p(x, "recursive" in q)
            if "recursive" not in q: d["contents"] = [self.p(c) for c in T.values() if c["parent"] == x["id"] and not ("nofiles" in q and not c["dir"])]
            return ok(metadata=d)
        if m == "createfolderifnotexists": p = int(q["folderid"]); x = child(p, q["name"]); return ok(metadata=self.p(x or T[add(p, q["name"])]))
        if m == "uploadfile":
            b = body[body.index(b"\r\n\r\n") + 4:body.rindex(b"\r\n--")]
            x = self.save(int(q["folderid"]), q["filename"], b, "rename" if "renameifexists" in q else "replace", float(q["mtime"]))
            return ok(metadata=[self.p(x)], checksums=[{"sha1": hashlib.sha1(b).hexdigest()}], fileids=[x["id"]])
        if m == "trash_list": return ok(metadata={"contents": [dict(self.p(x), deleted=rfc(x["gone"])) for x in OLD.values()]})
        if m in ("trash_restore", "trash_clear"):
            i = int(q.get("fileid") or q["folderid"])
            if m == "trash_clear": OLD.clear() if not i else OLD.pop(i, 0); return ok()
            o = OLD.pop(i); VER[0] += 1; o["ver"] = VER[0]; T[i] = o; return ok(metadata=self.p(o))
        if m == "listpublinks": return ok(publinks=[{"linkid": i, "link": l.replace("1drv.ms/w", "u.pcloud.link"), "downloads": 3, "metadata": self.p(T[i])} for i, l in LINKS.items() if i in T])
        if m == "deletepublink": LINKS.pop(int(q["linkid"]), 0); return ok()
        if m == "changepublink": return ok()
        x = F() if "fileid" in q else D()
        if not x: return bad(2009)
        if m == "stat": return ok(metadata=self.p(x))
        if m == "getfilelink": return ok(hosts=[self.headers["Host"]], path=f"/blob/{x['id']}")
        if m == "getthumb":
            if "w" not in x: return bad(1014)
            w, h = map(int, q["size"].split("x")); assert (w % 4 == 0 or w % 5 == 0) and (h % 4 == 0 or h % 5 == 0) and 16 <= w <= 2048 and 16 <= h <= 1024, q["size"]
            return self.out(thumb(x["id"], w, h, "crop" in q), kind="image/jpeg")
        if m == "checksumfile": return ok(sha1=hashlib.sha1(x["data"]).hexdigest())
        if m in ("renamefile", "renamefolder"): VER[0] += 1; x.update(name=q.get("toname", x["name"]), parent=int(q.get("tofolderid", x["parent"])), ver=VER[0]); return ok(metadata=self.p(x))
        if m == "copyfile": self.copy(x, int(q["tofolderid"]), q["toname"]); return ok()
        if m == "copyfolder": [self.copy(c, int(q["tofolderid"]), c["name"]) for c in list(T.values()) if c["parent"] == x["id"]]; return ok()
        if m in ("deletefile", "deletefolderrecursive"): drop(x["id"]); return ok()
        if m in ("getfilepublink", "getfolderpublink"): x["shared"] = True; LINKS[x["id"]] = f"https://u.pcloud.link/{x['id']}"; return ok(link=LINKS[x["id"]], linkid=x["id"])
        if m == "listrevisions": return ok(revisions=[{"revisionid": 0, "size": len(x["data"]), "hash": int(hashnum(x)), "created": rfc(x["when"])}] + [{"revisionid": k + 1, "size": len(d), "hash": k + 5, "created": rfc(t)} for k, (d, t) in enumerate(REV[x["id"]])])
        if m == "revertrevision": d, t = REV[x["id"]][int(q["revisionid"]) - 1]; self.save(x["parent"], x["name"], d, "replace"); return ok()
        return bad(1, "neznám " + m)


if __name__ == "__main__":
    seed()
    print("server běží na", PORT, flush=True)
    http.server.ThreadingHTTPServer(("0.0.0.0", PORT), H).serve_forever()
