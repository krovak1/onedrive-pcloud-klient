"""Google Drive v3 adapter for the SQLite synchronization engine."""
import os
import hashlib
from pathlib import Path
import requests
from odcore import GraphError, NetError, AuthError, ResyncRequired, bad_name, ignored

API = "https://www.googleapis.com/drive/v3/"
UPLOAD = "https://www.googleapis.com/upload/drive/v3/files"
FOLDER = "application/vnd.google-apps.folder"
FIELDS = "id,name,parents,mimeType,modifiedTime,size,sha1Checksum,version,trashed"

def quoted(s):
    return s.replace("\\", "\\\\").replace("'", "\\'")

def convert(f):
    item = dict(id=f["id"], name=f["name"], eTag=str(f.get("version","")),
                size=int(f.get("size",0)), lastModifiedDateTime=f.get("modifiedTime"),
                parentReference={"id": f["parents"][0]})
    if f["mimeType"] == FOLDER:
        item["folder"] = {}
    else:
        item["file"] = {"hashes":{"sha1Hash":f.get("sha1Checksum")}}
    return item

class GoogleDrive:
    def __init__(self,cfg,auth):
        self.cfg,self.auth=cfg,auth
        self.snapshot=False
        self.hashes={}

    def request(self,method,path,**kw):
        url = path if path.startswith("https://") else API+path
        if not url.startswith((API,UPLOAD)):
            raise GraphError(400,"Neplatná adresa Disku.")
        for attempt in range(2):
            headers=dict(kw.get("headers",{}))
            headers["Authorization"]="Bearer "+self.auth.access_token()
            try:
                r=requests.request(method,url,timeout=(15,120),allow_redirects=False,**dict(kw,headers=headers))
            except requests.RequestException:
                raise NetError("Spojení s Diskem Google přerušeno.") from None
            if r.status_code==401 and not attempt:
                r.close()
                self.auth.invalidate()
                continue
            if 200<=r.status_code<300 or (method=="PUT" and r.status_code==308):
                return r
            with r:
                if r.status_code==410 and path=="changes":
                    raise ResyncRequired()
                try:
                    msg=r.json()["error"]["message"]
                except Exception:
                    msg="Chyba služby Disk Google."
                raise GraphError(r.status_code,msg)

    def api(self,path,method="GET",**kw):
        with self.request(method,path,**kw) as r:
            return r.json()

    def drive(self):
        d=self.api("about",params={"fields":"user,storageQuota"})
        q=d["storageQuota"]
        return {"owner":{"user":d["user"]},"quota":{"used":q.get("usage",0),"total":q.get("limit",0)}}

    def root_id(self):
        return self.api("files/root",params={"fields":"id"})["id"]

    def account_guard(self,previous):
        self.root=self.root_id()
        key="account_root"
        if (previous and previous!=self.root) or self.cfg.data.get(key,self.root)!=self.root:
            raise AuthError("Jiný účet Google. Přihlas se k původnímu účtu, aby se nesmíchaly soubory.",reauth=True)
        if key not in self.cfg.data:
            self.cfg[key]=self.root

    def files(self,q):
        params={"q":"trashed=false"+(" and ("+q+")" if q else ""),"pageSize":1000,"spaces":"drive",
                "fields":"nextPageToken,incompleteSearch,files("+FIELDS+")"}
        while True:
            d=self.api("files",params=params)
            if d.get("incompleteSearch") or "files" not in d:
                raise NetError("Neúplný seznam souborů, synchronizace zastavena.")
            yield from d["files"]
            if not d.get("nextPageToken"): break
            params["pageToken"]=d["nextPageToken"]

    def find(self,parent,name):
        matches=list(self.files(f"'{quoted(parent)}' in parents and name='{quoted(name)}'"))
        if len(matches)>1:
            raise GraphError(409,"Více položek stejného jména: "+name)
        return matches[0] if matches else None

    def folder(self,rel):
        p="root"
        for name in filter(None,rel.split("/")):
            f=self.find(p,name)
            if not f or f["mimeType"]!=FOLDER:
                raise GraphError(404,"Chybí složka: "+name)
            p=f["id"]
        return p

    def child_folders(self,rel=""):
        parent=self.folder(rel)
        return sorted([f["name"] for f in self.files(f"'{parent}' in parents and mimeType='{FOLDER}'")],key=str.casefold)

    def delta(self,link=None):
        self.snapshot=False
        if link:
            d=self.api("changes",params={"pageToken":link,"pageSize":1,"spaces":"drive","fields":"nextPageToken,newStartPageToken,changes(fileId)"})
            if not d.get("changes") and d.get("newStartPageToken"):
                return [],d["newStartPageToken"]
        start=self.api("changes/startPageToken")["startPageToken"]
        out=self.snapshot_items(self.files(""))
        self.snapshot=True
        return out,start

    def snapshot_items(self,items):
        children={}
        for f in items:
            if f.get("parents"):
                children.setdefault(f["parents"][0],[]).append(f)
        stack=[(self.root,Path(self.cfg.root))]
        out=[]
        while stack:
            parent,path=stack.pop()
            names=set()
            for f in children.get(parent,[]):
                name=f["name"]
                if not name or name in (".","..") or bad_name(name) or ignored(name) or any(ord(c)<32 for c in name):
                    raise GraphError(409,"Neplatný název pro místní disk: "+repr(name))
                if name.casefold() in names:
                    raise GraphError(409,"Duplicitní název na Disku, přejmenuj jednu z položek: "+name)
                names.add(name.casefold())
                dst=path/name
                if dst.is_symlink() or (hasattr(dst,"is_junction") and dst.is_junction()):
                    raise GraphError(409,"Symbolický odkaz v cestě: "+str(dst))
                if f["mimeType"]==FOLDER:
                    stack.append((f["id"],dst))
                elif f["mimeType"].startswith("application/vnd.google-apps."):
                    continue
                out.append(convert(f))
                self.hashes[f["id"]]=f.get("sha1Checksum")
        return out

    def download(self,item_id,dest,progress=None,limiter=None):
        h=hashlib.sha1()
        n=0
        with self.request("GET","files/"+item_id,params={"alt":"media"},stream=True) as r,open(dest,"wb") as file:
            for chunk in r.iter_content(128*1024):
                if limiter: limiter.consume(len(chunk))
                file.write(chunk)
                n+=len(chunk)
                h.update(chunk)
                if progress: progress(n)
            if self.hashes.get(item_id) and self.hashes[item_id].lower()!=h.hexdigest():
                raise NetError("Obsah souboru se během stahování změnil.")
            if r.headers.get("Content-Length") and int(r.headers["Content-Length"])!=n:
                raise NetError("Neúplné stažení.")

    def upload(self,rel,local,progress=None,limiter=None):
        parent,_,name=rel.rpartition("/")
        pid=self.folder(parent)
        existing=self.find(pid,name)
        if existing and existing["mimeType"].startswith("application/vnd.google-apps."):
            raise GraphError(409,"Kolize s dokumentem Google: "+name)
        size=os.path.getsize(local)
        with self.request("PATCH" if existing else "POST",UPLOAD+("/"+existing["id"] if existing else ""),
                          params={"uploadType":"resumable","fields":FIELDS},
                          json={} if existing else {"name":name,"parents":[pid]},
                          headers={"X-Upload-Content-Length":str(size)}) as r:
            session=r.headers["Location"]
        if not session.startswith(UPLOAD):
            raise NetError("Neplatná relace nahrávání.")
        with open(local,"rb") as f:
            n=0
            while True:
                block=f.read(4*1024*1024)
                if not block and size:
                    raise NetError("Neúplné nahrání.")
                if limiter: limiter.consume(len(block))
                headers={"Content-Range":f"bytes {n}-{n+len(block)-1}/{size}"} if size else {}
                with self.request("PUT",session,data=block,headers=headers) as r:
                    n+=len(block)
                    if progress: progress(n,size)
                    if r.status_code!=308:
                        result=convert(r.json())
                        if result["size"]!=size:
                            raise NetError("Nahraná velikost nesouhlasí.")
                        return result
                    if not block or r.headers.get("Range")!=f"bytes=0-{n-1}":
                        raise NetError("Nepotvrzená část souboru.")

    def mkdir(self,rel):
        parent,_,name=rel.rpartition("/")
        pid=self.folder(parent)
        f=self.find(pid,name)
        if f and f["mimeType"]!=FOLDER: raise GraphError(409,"Kolize se souborem.")
        return convert(f or self.api("files","POST",params={"fields":FIELDS},json={"name":name,"parents":[pid],"mimeType":FOLDER}))

    def move(self,item_id,name,parent_id):
        path="files/"+item_id
        old=self.api(path,params={"fields":"parents"})["parents"][0]
        params={"fields":FIELDS}
        if parent_id!=old: params.update(addParents=parent_id,removeParents=old)
        return convert(self.api(path,"PATCH",params=params,json={"name":name}))

    def delete(self,item_id):
        self.api("files/"+item_id,"PATCH",json={"trashed":True})

    def web_url(self,item_id):
        return self.api("files/"+item_id,params={"fields":"webViewLink"})["webViewLink"]

    def share_link(self,item_id):
        url=self.web_url(item_id)
        self.api("files/"+item_id+"/permissions","POST",json={"type":"anyone","role":"reader","allowFileDiscovery":False})
        return url

    def verify_folder(self,parent,expected):
        pending=[parent]
        while pending:
            pid=pending.pop()
            for f in self.files(f"'{quoted(pid)}' in parents"):
                if f["id"] not in expected:
                    raise GraphError(409,"Složka obsahuje nesynchronizované položky. Smazání zastaveno.")
                if f["mimeType"]==FOLDER:
                    pending.append(f["id"])
