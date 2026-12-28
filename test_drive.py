"""Exercise the actual ordinary host, its policy, change store and the paired channel."""
import base64
import contextlib
import errno
import os
import secrets
import socket
import threading
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from unittest.mock import patch

from test_collab import Base, f, grants, places
from dev import drive_link as wire
import drive_host as drive


class Folders(Base):
    def setUp(self):
        super().setUp()
        self.enterContext(patch.dict(os.environ, CVM_STRICT="0"))
        self.enterContext(patch.dict(f._mode, clear=True))
        self.enterContext(patch.dict(places._cards, clear=True))
        self.host = drive.Windows()
        self.addCleanup(self.host.close)
        self.project = places.add(str(self.outside))
        self.rootname = "/" + self.project
        self.p = self.outside/"纸张.txt"
        self.p.write_bytes(b"old")
        self.path = self.rootname + "/" + self.p.name

    def metadata(self, path=None):
        return self.host(dict(op="attr", path=path or self.path))["v"]

    def write(self, body, path=None, version=None):
        packet = dict(op="put", path=path or self.path, v=version or self.metadata(path),
                      ticket=secrets.token_hex(16))
        for i in range(0, max(1,len(body)),wire.CHUNK):
            part = body[i:i+wire.CHUNK]
            row = self.host(dict(packet, offset=i, data=base64.b64encode(part).decode(), end=i+len(part)==len(body)))
        return row

    def test_only_shared(self):
        (self.projects/"未交给 Claude").mkdir()
        self.assertEqual([x[0] for x in self.host(dict(op="list",path="/"))["entries"]],[self.project])
        self.assertTrue(self.host(dict(op="status"))["enabled"])
        with self.assertRaises(OSError):
            self.host(dict(op="list",path="/未交给 Claude"))

    def test_windows_picker_gets_exact_scope(self):
        import dev.review
        (self.projects/"未共享").mkdir()
        new = self.root/"另一处"/"资料"
        new.mkdir(parents=True)
        (new.parent / "pyproject.toml").touch()
        with patch.object(drive,"_picker_dialog",return_value=new), patch.object(dev.review,"confirm",return_value=True) as card:
            drive._picker.acquire()
            drive._select()
            self.assertEqual(card.call_count,1)
        self.assertTrue(places.inside(new))
        self.assertFalse(places.inside(new.parent))
        self.assertIn("资料",dict(self.host(dict(op="list",path="/"))["entries"]))

    def test_only_the_windows_owner_can_choose(self):
        import dev.review
        new=self.root/"取消"
        new.mkdir()
        with patch.object(drive,"_picker_dialog",return_value=new), patch.object(dev.review,"confirm",return_value=False):
            drive._picker.acquire()
            drive._select()
        self.assertFalse(places.inside(new))

    def test_paths(self):
        for path in ("/", "../", self.rootname+"/../x", self.rootname+"/./x", self.rootname+"//x",
                     self.rootname+"/C:/x", self.rootname+"/a\\b", self.rootname+"/file:stream",
                     self.rootname+"/.ssh/id_rsa",self.rootname+"/Cookies",self.rootname+"/Login Data",
                     self.rootname+"/.aws/credentials",self.rootname+"/secret.key"):
            with self.subTest(path=path), self.assertRaises((ValueError,OSError)):
                self.metadata(path)

    def test_protected_items_are_not_listed(self):
        (self.outside/".ssh").mkdir()
        for name in ("Cookies","Login Data","id_ed25519","账号密码vpn.txt"):
            (self.outside/name).write_bytes(b"example")
        names = dict(self.host(dict(op="list",path=self.rootname))["entries"])
        self.assertEqual(set(names),{self.p.name, "账号密码vpn.txt"})

    def test_false_key_example_does_not_grant_real_keys(self):
        # A string of repeated X characters is a documented safe placeholder.
        self.p.write_text("api_key="+"sk-"+secrets.token_hex(24),"utf8")
        with self.assertRaises(ValueError):
            self.host(dict(op="read",path=self.path,v=self.metadata()))

    def test_replaced_project_loses_access(self):
        tag = self.metadata()
        self.outside.rename(self.root/"previous")
        self.outside.mkdir()
        self.p.write_bytes(b"other")
        with self.assertRaises((ValueError,OSError)):
            self.write(b"bad",version=tag)
        self.assertEqual(self.p.read_bytes(),b"other")

    def test_ordinary_link_to_outside_stays_out(self):
        os.link(self.p, self.root/"outside")
        with self.assertRaises((ValueError,OSError)):
            self.metadata()

    def test_strict_immediate_and_after_read(self):
        self.host(dict(op="read",path=self.path,v=self.metadata()))
        grants.set_strict(True)
        self.assertFalse(self.host(dict(op="status"))["enabled"])
        for op in ("attr","list","read","put","pick","mkdir","rename"):
            with self.subTest(op=op), self.assertRaises(PermissionError):
                self.host(dict(op=op,path=self.path))

    def test_revocation_mid_write(self):
        row = dict(path=self.path,v=self.metadata(), ticket=secrets.token_hex(16), op="put")
        self.host(dict(row,offset=0,data="AQ==",end=False))
        self.assertEqual(self.p.read_bytes(),b"old")
        places.remove(self.project)
        with self.assertRaises((OSError, ValueError)):
            self.host(dict(row,offset=1,data="Ag==",end=True))
        self.assertEqual(self.p.read_bytes(),b"old")

    def test_review_only_and_conflicts(self):
        ver=self.metadata()
        self.p.write_bytes(b"local change")
        with self.assertRaises(OSError):
            self.write(b"new",version=ver)
        grants.set_review(self.outside,True,grants.record(self.outside),False)
        with self.assertRaises((ValueError,OSError)):
            self.write(b"bad")
        self.assertEqual(self.p.read_bytes(),b"local change")

    def test_preview_merge_and_undo(self):
        self.write(b"one")
        self.write(b"two")
        tmp=self.rootname+"/.new.tmp"
        temp=self.write(b"three",tmp,"new")
        self.host(dict(op="rename",path=tmp,v=temp["v"],to=self.path,dest=self.metadata()))
        self.assertEqual(self.p.read_bytes(),b"three")
        self.assertEqual(set(self.kinds(self.project)),{self.p.name})
        self.assertFalse(self.review(self.project,"undo","*")["changes"])
        self.assertEqual(self.p.read_bytes(),b"old")
        self.assertFalse((self.outside/".new.tmp").exists())

    def test_chunk_and_empty_files(self):
        blob = b"\0a"*(wire.CHUNK+50)
        ver=self.write(blob)
        self.assertEqual(self.p.read_bytes(),blob)
        body=bytearray()
        for offset in range(0,len(blob),wire.CHUNK):
            part=self.host(dict(op="read",path=self.path,v=ver["v"],offset=offset))
            data=base64.b64decode(part["data"])
            self.assertLessEqual(len(data),wire.CHUNK)
            body.extend(data)
        self.assertEqual(bytes(body),blob)
        self.write(b"")
        self.assertEqual(self.p.read_bytes(),b"")

    def test_directory_lifecycle_and_undo_remove(self):
        path=self.rootname+"/目录"
        tag=self.host(dict(op="mkdir",path=path))
        self.host(dict(op="rmdir",path=path,v=tag["v"]))
        self.host(dict(op="unlink",path=self.path,v=self.metadata()))
        self.assertFalse(self.p.exists())
        self.assertFalse(self.review(self.project,"undo","*")["changes"])
        self.assertEqual(self.p.read_bytes(),b"old")

    def test_unknown_operation(self):
        with self.assertRaises(OSError):
            self.host(dict(op="run",path=self.path))

    def connect(self, route, bad=False):
        a,b=socket.socketpair()
        key=secrets.token_bytes(32)
        def serve():
            with a,contextlib.suppress(OSError,ValueError,EOFError):
                wire.serve(wire.Stream(a),key,route)
        worker=threading.Thread(target=serve,daemon=True)
        worker.start()
        self.addCleanup(worker.join,1)
        self.addCleanup(b.close)
        c=wire.Calls(b,secrets.token_bytes(32) if bad else key)
        self.addCleanup(c.close)
        return c

    def test_pair_required(self):
        with self.assertRaises((OSError,ValueError,EOFError)):
            self.connect(self.host,True)

    def test_timeout_does_not_repeat(self):
        called=[]
        def stall(data):
            called.append(data)
            time.sleep(.3)
            return True
        c=self.connect(stall)
        started=time.monotonic()
        with self.assertRaises(TimeoutError):
            c.call("put",timeout=.08)
        self.assertLess(time.monotonic()-started,1)
        self.assertEqual(len(called),1)

    def test_eight_in_flight_preserve_ids(self):
        group=threading.Barrier(8)
        def route(data):
            group.wait(3)
            time.sleep((7-data["n"])*.01)
            return data["n"]
        c=self.connect(route)
        with ThreadPoolExecutor(8) as pool:
            rows=list(pool.map(lambda i:c.call("info",n=i),range(8)))
        self.assertEqual(rows,list(range(8)))
