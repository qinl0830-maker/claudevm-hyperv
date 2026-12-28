"""The only mocks here are external Linux commands, time, and a temporary root filesystem."""
import hashlib
import importlib.util
import json
import tempfile
import subprocess
import sys
from pathlib import Path
import types
import unittest
from unittest.mock import patch
ROOT = Path(__file__).resolve().parent
WS=ROOT/"src/Claude-HyperV/workstation"


def guest():
    spec=importlib.util.spec_from_file_location("desktop_update",WS/"desktop_update.py")
    module=importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


class Update(unittest.TestCase):
    def setUp(self):
        u=self.u=guest()
        base=Path(self.enterContext(tempfile.TemporaryDirectory(dir=ROOT)))
        u.HOME=base/"private"
        u.KEY=base/"vendor.asc"
        u.SOURCE=base/"vendor.list"
        u.SOURCE.write_text(f"deb [signed-by={u.KEY.as_posix()}] {u.REPO} stable main\n")
        u.KEY.write_bytes(b"sample signing key")
        u.SIGNER_SHA256=hashlib.sha256(u.KEY.read_bytes()).hexdigest()
        u.GATE="192.0.2.1"
        u.IPV6=base/"disabled"
        u.IPV6.write_text("1")
        u.PROC=base/"proc"
        u.PROC.mkdir()
        u.BACKUP=base/"claude-desktop.deb"
        u.BACKUP.write_bytes(b"prior verified sample")
        u.MANIFEST=base/"verified.json"
        u.MANIFEST.write_text(json.dumps(dict(package="claude-desktop",version="18.1.0",sha256=u.sha(u.BACKUP))))
        self.ver="18.1.0"
        self.new="19.1.0"
        self.commands=[]
        self.invalid=False
        self.plan="Inst claude-desktop [18.1.0] (19.1.0 vendor [amd64])\nConf claude-desktop (19.1.0 vendor [amd64])\n1 upgraded, 0 newly installed, 0 to remove and 0 not upgraded."
        self.data=b"verified sample .deb"
        self.route="default via 192.0.2.1 dev cvmws0"
        self.enterContext(patch.object(u.subprocess,"run",side_effect=self.linux))
        self.enterContext(patch.object(u.os,"access",return_value=True))
        self.enterContext(patch.object(u.shutil,"disk_usage",return_value=types.SimpleNamespace(free=5*1024**3)))
        self.enterContext(patch.object(u,"trusted_file",side_effect=lambda p:p.is_file() and not p.is_symlink()))
        self.work=base
        u.STAMP=base/"state"
        u.STAMP.mkdir()
        for mark in u.MARKERS:(u.STAMP/mark).touch()

    def linux(self,cmd,**kwargs):
        self.commands.append(cmd)
        command=cmd[0]
        body=""
        if command=="dpkg-query":body="install ok installed|amd64|"+self.ver
        elif command=="dpkg":
            if "--compare-versions" in cmd:
                return subprocess.CompletedProcess(cmd,0 if cmd[2]>cmd[4] else 1,"")
        elif command=="ip":body=self.route if "-4" in cmd else ""
        elif command=="resolvectl":body="Link 2 (cvmws0): 192.0.2.1"
        elif command=="systemctl":body="active"
        elif command=="apt-cache":
            if "madison" in cmd:body=f"claude-desktop | {self.new} | {self.u.REPO} stable/main amd64 Packages"
            elif "policy" in cmd:body=f"Candidate: {self.new}"
            elif "show" in cmd:
                body="Architecture: amd64\nSHA256: "+hashlib.sha256(self.data).hexdigest()
                body+=f"\nFilename: pool/main/c/claude-desktop/claude-desktop_{self.new}_amd64.deb\n"
        elif command=="apt-get":
            self.assertIn("Acquire::https::Verify-Peer=true",cmd)
            self.assertIn("APT::Get::AllowUnauthenticated=false",cmd)
            self.assertIn("Dir::Etc::sourceparts=-",cmd)
            if "--simulate" in cmd:body=self.plan
            elif "--download-only" in cmd:
                folder=Path(next(v for v in cmd if v.startswith("Dir::Cache::archives=")).split("=",1)[1])
                (folder/"desktop.deb").write_bytes(self.data if not self.invalid else b"corrupt")
            elif "--no-download" in cmd:
                self.assertIn("--only-upgrade",cmd)
                self.assertIn("--no-remove",cmd)
                self.assertIn("claude-desktop="+self.new,cmd)
                self.ver=self.new
            elif "update" not in cmd:raise AssertionError(cmd)
        elif command=="dpkg-deb":
            body={"Package":"claude-desktop","Version":self.new,"Architecture":"amd64"}[cmd[-1]]
        else:raise AssertionError("unexpected command "+command)
        return subprocess.CompletedProcess(cmd,0,body)

    def run_mode(self, expected=None):
        with tempfile.TemporaryDirectory(dir=self.work) as folder:
            return self.u.ensure_package(Path(folder),expected)

    def test_only_check_no_package_change_then_install_exact_version(self):
        self.assertEqual(("available","19.1.0"),self.run_mode())
        self.assertFalse(any("--download-only" in cmd or "--no-download" in cmd for cmd in self.commands))
        self.assertEqual("18.1.0",self.ver)
        self.assertEqual(("updated","19.1.0"),self.run_mode("19.1.0"))
        self.assertEqual("19.1.0",self.ver)
        self.assertEqual(("current","19.1.0"),self.run_mode())

    def test_signature_source_route_or_pin_mismatch(self):
        original=self.u.SOURCE.read_text()
        for text in (original+"deb invalid",original.replace("stable main","development main"),original.replace("https:","http:")):
            self.u.SOURCE.write_text(text)
            with self.assertRaises(RuntimeError):
                self.run_mode()
        self.u.SOURCE.write_text(original)
        self.u.IPV6.write_text("0")
        with self.assertRaises(RuntimeError):
            self.run_mode()
        self.u.IPV6.write_text("1")
        self.route="default via 198.51.100.1 dev other"
        with self.assertRaises(RuntimeError):
            self.run_mode()
        self.u.KEY.write_bytes(b"changed")
        with self.assertRaises(RuntimeError):
            self.run_mode()
        self.assertFalse(any(c[0]=="apt-get" for c in self.commands))

    def test_never_accept_newer_than_confirmed_extra_dependency_or_modified_download(self):
        with self.assertRaises(RuntimeError):
            self.run_mode("18.9.0")
        plan=self.plan
        self.plan+="\nRemv not-claude"
        with self.assertRaises(RuntimeError):
            self.run_mode(self.new)
        self.plan=plan
        self.invalid=True
        with self.assertRaises(RuntimeError):
            self.run_mode(self.new)
        self.assertFalse(any("--no-download" in cmd for cmd in self.commands))
        self.assertEqual("18.1.0",self.ver)

    def test_active_client_is_not_terminated(self):
        p=self.u.PROC/"123"
        p.mkdir()
        (p/"comm").write_text("claude")
        with self.assertRaises(RuntimeError):
            self.run_mode(self.new)
        self.assertFalse(any("--no-download" in cmd or "--download-only" in cmd for cmd in self.commands))

    def test_lost_systemd_receipt_never_resubmits(self):
        u=self.u
        with patch.object(u.subprocess,"run",side_effect=subprocess.TimeoutExpired("systemd-run",15)) as launch:
            with self.assertRaises(ValueError):
                u.handle("desktop-check")
            self.assertEqual("checking",u.handle("desktop-state")["state"])
            launch.assert_called_once()
        tag=u.read()["ticket"]
        with patch.object(u.time,"monotonic",return_value=u.time.monotonic()+90):
            with patch.object(u.subprocess,"run",side_effect=OSError("unknown")):
                self.assertEqual("checking",u.handle("desktop-check")["state"])
            ended=subprocess.CompletedProcess(["systemctl"],0,"LoadState=not-found\nActiveState=inactive\n")
            with patch.object(u.subprocess,"run",return_value=ended) as show:
                result=u.handle("desktop-check")
                self.assertEqual(("failed","interrupted",tag),(result["state"],result["phase"],result["ticket"]))
                show.assert_called_once()
                self.assertEqual("systemctl",show.call_args.args[0][0])
                self.assertEqual(result,u.handle("desktop-state"))

    def test_two_phases_idempotence_expiry_and_readback(self):
        starts=[]
        def start(args,**kwargs):
            self.assertIn("systemd-run",args)
            starts.append(args)
            return subprocess.CompletedProcess(args,0,"")
        with patch.object(self.u.subprocess,"run",side_effect=start):
            state=self.u.handle("desktop-check")
            self.assertEqual(state,self.u.handle("desktop-check"))
            with self.assertRaises(ValueError):
                self.u.handle("desktop-install-"+state["ticket"])
        self.assertEqual(1,len(starts))
        with patch.object(self.u,"SCRATCH",self.work):
            self.u.worker(state["ticket"])
        after=self.u.handle("desktop-state")
        self.assertEqual(("available","18.1.0","19.1.0"),(after["state"],after["installed"],after["target"]))
        with self.assertRaises(ValueError):
            self.u.handle("desktop-install-"+"0"*32)
        with patch.object(self.u.time,"monotonic",return_value=self.u.time.monotonic()+1001):
            state2=self.u.handle("desktop-state")
            self.assertEqual(("failed","expired"),(state2["state"],state2["phase"]))
            with self.assertRaises(ValueError):
                self.u.handle("desktop-install-"+state["ticket"])
        with patch.object(self.u.subprocess,"run",side_effect=start):
            installing=self.u.handle("desktop-install-"+state["ticket"])
            with self.assertRaises(ValueError):
                self.u.handle("desktop-install-"+state["ticket"])
        self.assertEqual(2,len(starts))
        with patch.object(self.u,"SCRATCH",self.work):
            self.u.worker(installing["ticket"])
        result=self.u.handle("desktop-state")
        self.assertEqual("updated", result["state"])
        self.assertEqual("19.1.0",result["installed"])
        self.assertEqual("19.1.0",self.ver)
        with self.assertRaises(ValueError):
            self.u.handle("desktop-install-"+state["ticket"])


class Farewell(unittest.TestCase):
    """Before the installation Claude is asked to end. The table of programs is made up here, so no real program is ever asked."""
    def setUp(self):
        folder=ROOT/"src/Claude-HostFiles/view"
        spec=importlib.util.spec_from_file_location("claude_window_quit",folder/"claude_window.py")
        self.w=importlib.util.module_from_spec(spec);spec.loader.exec_module(self.w)
        self.time=0.0;self.asked=[];self.said=[]
        self.enterContext(patch.object(self.w,"time",types.SimpleNamespace(monotonic=lambda:self.time,sleep=self.sleep)))
        self.enterContext(patch.object(self.w.signal,"SIGTERM",15,create=True))
        self.line=types.SimpleNamespace(tell=lambda kind,**row:self.said.append((kind,row)))
    def sleep(self,seconds):self.time+=seconds
    def play(self,table,stubborn=()):
        self.table=dict(table)
        def end(number,signal):
            self.assertEqual(15,signal);self.asked.append(number)
            if number in stubborn:return
            gone={number}
            while True:
                more={p for p,(name,parent) in self.table.items() if parent in gone and p not in stubborn}-gone
                if not more:break
                gone|=more
            for p in gone:self.table.pop(p,None)
        self.w.farewell(self.line,find=lambda:dict(self.table),end=end)
        return self.said.pop()

    def test_only_the_first_program_is_asked(self):
        self.assertEqual(("quit",{"ok":True}),self.play({10:("claude-desktop",1),11:("claude-desktop",10),12:("claude-desktop",11),13:("claude",10)}))
        self.assertEqual([10],self.asked)

    def test_what_it_has_started_is_asked_later(self):
        """A child that outlives Claude is asked by itself, but a program that is no child never is."""
        table={10:("claude-desktop",1),13:("claude",10),20:("claude",900)};left=dict(table)
        def end(number,signal):self.asked.append(number);left.pop(number)
        self.w.farewell(self.line,find=lambda:dict(left),end=end)
        self.assertEqual([10,13],self.asked);self.assertEqual({20},set(left));self.assertEqual([("quit",{"ok":False})],self.said)

    def test_a_claude_in_a_terminal_is_left_alone(self):
        self.assertEqual(("quit",{"ok":False}),self.play({10:("claude-desktop",1),20:("claude",900)}))
        self.assertEqual([10],self.asked)
        self.assertGreater(self.time,15)

    def test_one_that_stays_is_never_forced(self):
        self.assertEqual(("quit",{"ok":False}),self.play({10:("claude-desktop",1)},stubborn={10}))
        self.assertEqual({10},set(self.asked));self.assertLessEqual(len(self.asked),2);self.assertLess(self.time,25)

    def test_nothing_to_end(self):
        self.assertEqual(("quit",{"ok":True}),self.play({}));self.assertEqual([],self.asked)

    @unittest.skipUnless(sys.platform=="linux","reads the programs of Linux")
    def test_the_table_reads_names_with_brackets(self):
        found=self.w.claudes()
        self.assertTrue(all(name in ("claude","claude-desktop","claude desktop") and parent>=0 for name,parent in found.values()))
