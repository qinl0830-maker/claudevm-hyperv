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
from dev import drive_mount as mount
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

    def test_mount_ack_is_bound_to_machine_and_local_revision(self):
        import hashlib
        import tempfile
        with tempfile.TemporaryDirectory() as tmp, patch.object(f, "VM", Path(tmp).resolve()):
            state = f.VM / "state"
            state.mkdir()
            machine = "88888888-1234-4abc-bbbb-aaaaaaaaaaaa"
            (state / "WS.id").write_text(machine)
            folder = f.VM / "workstation"
            folder.mkdir()
            (folder / "picker_portal.py").write_bytes(b"fixture")
            digest = hashlib.sha256(b"fixture").hexdigest()
            for bad in ("../outside", 1, {}, "0" * 64):
                self.host(dict(op="status", picker=bad))
            self.host(dict(op="status", picker=digest, path="bad"))
            self.assertFalse(list(state.glob("*.ready")))
            for _ in range(2):
                self.assertTrue(self.host(dict(op="status", picker=digest))["enabled"])
            marker, = state.glob("*.ready")
            self.assertEqual(marker.name, "picker-v1-%s-%s.ready" % (machine, digest))
            self.assertEqual(marker.stat().st_size, 0)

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
        with patch.object(drive,"_picker_dialog",return_value=[new]), patch.object(dev.review,"confirm") as card:
            self.assertEqual(self.pick("folder"), {"folder":"/资料"})
            card.assert_not_called()
        self.assertTrue(places.inside(new))
        self.assertFalse(places.inside(new.parent))
        self.assertIn("资料",dict(self.host(dict(op="list",path="/"))["entries"]))

    def test_only_the_windows_owner_can_choose(self):
        import dev.review
        new=self.root/"取消"
        new.mkdir()
        with patch.object(drive,"_picker_dialog",return_value=[]) as dialog:
            self.assertEqual(self.pick("folder"), {})
            dialog.assert_called_once()
        self.assertFalse(places.inside(new))

    def pick(self, kind):
        self.assertTrue(self.host(dict(op="choose",kind=kind)))
        for _ in range(200):
            value=self.host(dict(op="chosen"))
            if value is not None:
                return value
            time.sleep(.01)
        self.fail("picker timed out")

    def test_uploads_are_immutable_not_a_folder_grant(self):
        root=self.root/"private"
        root.mkdir()
        files=[root/"一.txt",root/"two.txt"]
        for i,p in enumerate(files):
            p.write_bytes(b"local"+bytes([65+i]))
        for n,kind in enumerate(("file","files"),1):
            with patch.object(drive,"_picker_dialog",return_value=files[:n]):
                reply=self.pick(kind)
                self.assertEqual(reply,{"files":[(p.name,6) for p in files[:n]]})
            files[0].write_bytes(b"future")
            self.assertEqual(base64.b64decode(self.host(dict(op="selected",index=0,offset=0))),b"localA")
            for i in [-1,n,False]:
                with self.assertRaises(OSError):
                    self.host(dict(op="selected",index=i,offset=0))
            self.host(dict(op="dismiss"))
            with self.assertRaises(OSError):
                self.host(dict(op="selected",index=0,offset=0))
            files[0].write_bytes(b"localA")
            self.assertFalse(places.inside(root))

    def test_no_path_command_or_title_from_vm(self):
        with patch.object(drive,"_picker_dialog") as dialog:
            for args in [dict(kind="file",path="x"),dict(kind="file",title="x"),dict(kind="powershell"),
                         dict(kind="folder",confirmed=True),dict(kind=["files"])]:
                with self.assertRaises(OSError):
                    self.host(dict(op="choose",**args))
            with patch.object(drive,"strict",return_value=True), self.assertRaises(OSError):
                self.host(dict(op="choose",kind="file"))
            dialog.assert_not_called()

    def test_picker_sensitive_and_partial_selection(self):
        folder=self.root/".ssh"
        folder.mkdir()
        p=folder/"id_rsa"
        p.write_bytes(b"dummy")
        for kind,paths in [("folder",[folder]),("files",[self.p,p]),("file",[p]),("folder",[f.BASE])]:
            with patch.object(drive,"_picker_dialog",return_value=paths):
                self.assertEqual(self.pick(kind),{})
                self.host(dict(op="dismiss"))
        self.assertFalse(places.inside(folder))

    def test_strict_during_dialog_revokes_pending(self):
        done=threading.Event()
        def wait(kind,stop):
            stop.wait(2)
            done.set()
            return [self.root]
        with patch.object(drive,"_picker_dialog",side_effect=wait):
            self.assertTrue(self.host(dict(op="choose",kind="folder")))
            self.assertFalse(self.host(dict(op="choose",kind="folder")))
            with patch.object(drive,"strict",return_value=True):
                self.assertFalse(self.host(dict(op="status"))["enabled"])
            self.assertTrue(done.wait(1))
        self.assertFalse(places.inside(self.root))

    def test_existing_folder_uses_exact_subdirectory_and_invalidates_cache(self):
        child=self.outside/"下一级"
        child.mkdir()
        drivefs=mount.Drive()
        class Calls:
            closed=threading.Event()
            def call(_,op,timeout=None,**kwargs):
                return self.host(dict(op=op,**kwargs))
        drivefs.attach(Calls())
        drivefs.listing("/")
        with patch.object(drive,"_picker_dialog",return_value=[child]):
            paths=mount.pick_paths(drivefs,self.root,"folder",lambda t:threading.Event().wait(t))
        self.assertEqual(paths,[self.root/self.project/child.name])
        self.assertFalse(drivefs.lists)
        self.assertEqual(list(places.names()),[self.project])
        self.assertIsNone(self.host.picking)

    def test_picker_scope_and_limits(self):
        root=self.root/"uploads"
        root.mkdir()
        oversized=root/"large.txt"
        with oversized.open("wb") as out:
            out.truncate(wire.LIMIT+1)
        secret=root/"Cookies"
        secret.write_bytes(b"fixture")
        for files in ([oversized],[secret],[self.p,self.p],[self.p]*11):
            with self.assertRaises((ValueError,OSError)):
                drive._attachments(files)
        self.assertFalse(places.inside(root))

    def test_timeout_cannot_replay_or_leave_live_selection(self):
        calls=[]
        class Silent:
            closed=threading.Event()
            def call(_,op,timeout=None,**args):
                calls.append(op)
                if op=="status":return dict(enabled=True)
                if op=="chosen":
                    self.assertLessEqual(timeout,3)
                    raise TimeoutError()
                return True
        view=mount.Drive()
        view.attach(Silent())
        with self.assertRaises(TimeoutError):
            mount.pick_paths(view,self.root,"folder",lambda _:False)
        self.assertEqual(calls,["status","choose","chosen","dismiss"])

    def test_no_fabricated_mount_path(self):
        class Bad:
            closed=threading.Event()
            def call(_,op,timeout=None,**args):
                if op=="status":return dict(enabled=True)
                if op=="chosen":return dict(folder="/../escape")
                return True
        view=mount.Drive()
        view.attach(Bad())
        with self.assertRaises(OSError):
            mount.pick_paths(view,self.root,"folder",lambda _:False)

    def test_legacy_browse_entry_is_first_and_pathless(self):
        events=[]
        class Calls:
            closed=threading.Event()
            def call(_,op,**args):
                events.append((op,args))
                return self.host(dict(op=op,**args)) if op=="list" else True
        view=mount.Drive()
        view.attach(Calls())
        self.assertEqual(view.listing("/")[0],mount.PICK[1:])
        self.assertEqual(view.listing(mount.PICK),[])
        self.assertEqual(events[-1],("pick",{}))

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
