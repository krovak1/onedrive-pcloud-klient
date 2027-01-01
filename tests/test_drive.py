import os,sys,hashlib,tempfile,unittest,json
from pathlib import Path
from unittest.mock import Mock,patch,MagicMock
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/"src"))
import odcore as core
from drive import GoogleDrive,quoted,FOLDER,UPLOAD

def row(name="fotka.jpg",key="a",parent="r",mime="image/jpeg"):
    return dict(name=name,id=key,parents=[parent],mimeType=mime,size=3,version="1",
                sha1Checksum=hashlib.sha1(b"abc").hexdigest())

class Tests(unittest.TestCase):
    def setUp(self):
        d=tempfile.TemporaryDirectory()
        self.addCleanup(d.cleanup)
        self.cfg=core.Config(d.name)
        self.cfg["sync_dir"]=str(Path(d.name)/"local")
        self.g=GoogleDrive(self.cfg,Mock())
        self.g.root="r"
        self.g.root_id=Mock(return_value="r")
    def test_duplicates(self):
        with self.assertRaises(core.GraphError):
            self.g.snapshot_items([row(),row("FOTKA.jpg","b")])
    def test_unsafe(self):
        for name in ("..","../x","a/b","a\\b","C:evil"):
            with self.assertRaises(core.GraphError):
                self.g.snapshot_items([row(name)])
    def test_native(self):
        self.assertEqual(self.g.snapshot_items([row(mime="application/vnd.google-apps.document")]),[])
    def test_identity(self):
        self.g.account_guard(None)
        self.g.root_id.return_value="other"
        with self.assertRaises(core.AuthError):self.g.account_guard(None)
    def test_partial(self):
        self.g.api=Mock(return_value={"incompleteSearch":True})
        with self.assertRaises(core.NetError):list(self.g.files(""))
    def test_page(self):
        self.g.api=Mock(side_effect=[{"files":[row()],"nextPageToken":"x"},{"files":[row("other","y")]}])
        self.assertEqual(len(list(self.g.files(""))),2)
    def test_refresh(self):
        auth=core.Auth(self.cfg)
        auth._store(dict(access_token="unused",expires_in=0,refresh_token="fake"))
        with patch("odcore._form_post",return_value=dict(access_token="new")) as post:
            self.assertEqual(auth.access_token(),"new")
            self.assertEqual(post.call_args.args[0],"https://oauth2.googleapis.com/token")
            self.assertEqual(auth.tok["refresh_token"],"fake")
    def test_local_and_remote(self):
        e=core.Engine(self.cfg,self.g.auth,graph=self.g)
        self.addCleanup(e.db.close)
        self.g.api=Mock(return_value={"startPageToken":"s"})
        self.g.files=Mock(return_value=[row("Obrázky","dir",mime=FOLDER),row(parent="dir")])
        self.g.download=Mock(side_effect=lambda i,p,*a:Path(p).write_bytes(b"abc"))
        self.g.upload=Mock()
        self.assertEqual(e.sync_once()["down"],1)
        p=self.cfg.root/"Obrázky"/"fotka.jpg"
        self.assertEqual(p.read_bytes(),b"abc")
        self.g.api.return_value={"newStartPageToken":"s2"}
        self.assertEqual(e.sync_once()["down"],0)
        self.g.upload.assert_not_called()
        p.write_bytes(b"new")
        os.utime(p,(1500000000,1500000000))
        self.g.upload.return_value=dict(id="a",name=p.name,parentReference=dict(id="dir"),size=3,eTag="2")
        self.assertEqual(e.sync_once()["up"],1)
        p.unlink()
        self.g.delete=Mock()
        e.sync_once()
        self.g.delete.assert_called_once_with("a")
    def test_trash(self):
        self.g.api=Mock()
        self.g.delete("a")
        self.g.api.assert_called_once_with("files/a","PATCH",json={"trashed":True})
    def test_upload(self):
        self.g.find=Mock(return_value=None)
        a,b=MagicMock(),MagicMock()
        a.__enter__.return_value.headers={"Location":UPLOAD+"?upload_id=test"}
        b.__enter__.return_value.status_code=200
        b.__enter__.return_value.json.return_value=row()
        self.g.request=Mock(side_effect=[a,b])
        p=Path(self.cfg.dir)/"local"
        p.write_bytes(b"abc")
        self.assertEqual(self.g.upload("fotka.jpg",p)["id"],"a")
        self.assertEqual(self.g.request.call_args.kwargs["headers"]["Content-Range"],"bytes 0-2/3")
    def test_hidden_child_blocks_delete(self):
        self.g.files=Mock(return_value=[row(mime="application/vnd.google-apps.document")])
        with self.assertRaises(core.GraphError):self.g.verify_folder("r",set())
