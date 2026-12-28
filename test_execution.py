"""Project and mode separation through the installed bridge API, with OS boundaries isolated."""
import json
import os
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

ROOT = Path(__file__).resolve().parent
HF = ROOT/"src/Claude-HostFiles"
sys.path.insert(0, str(HF))
import files as f
import grants
import project_shell as ps


class Projects(unittest.TestCase):
    def setUp(self):
        self.enterContext(patch.dict(os.environ, CVM_STRICT="1"))
        self.root = Path(self.enterContext(tempfile.TemporaryDirectory(dir=ROOT)))
        self.workspace = self.root/"Projects"
        self.workspace.mkdir()
        self.base = self.root/"Bridge"
        self.base.mkdir()
        for obj, name, value in ((f, "PROJECTS", self.workspace), (f, "BASE", self.base),
                                 (ps, "SHELL_DIR", self.base/"project-shell"),
                                 (ps, "JOBS_DIR", self.base/"jobs"), (ps, "TOOLS_DIR", self.base/"tools"),
                                 (ps, "WIN", self.root/"Windows")):
            self.enterContext(patch.object(obj, name, value))
        self.enterContext(patch.object(Path, "home", return_value=self.root))
        self.enterContext(patch.object(ps.ctypes.windll.shell32, "IsUserAnAdmin", return_value=0))
        self.enterContext(patch.object(ps.subprocess, "Popen", side_effect=AssertionError("unexpected OS process")))

    def call(self, action, **kw):
        return f.perform(self.root, "project_command", dict(action=action, **kw))

    def test_no_implicit_host(self):
        self.assertEqual({}, self.call("projects")["projects"])
        grants.create_project("host")
        listing = self.call("projects")
        self.assertEqual("readonly", listing["projects"]["host"]["mode"])
        self.assertIn("kind", listing["projects"]["host"])
        self.assertFalse(listing["projects"]["host"]["host_requests"])
        self.assertEqual([], listing["available_tools"])
        with self.assertRaisesRegex(ValueError, "沙盒"):
            self.call("run", project="host", command="echo ok")
        self.assertFalse(ps.JOBS_DIR.exists())

    def test_registry_loss_never_starts_anything(self):
        grants.create_project("normal")
        with self.assertRaisesRegex(ValueError, "未登记"):
            self.call("run", project="ghost", command="echo OK")
        self.workspace.rename(self.root/"Removed")
        with self.assertRaisesRegex(ValueError, "工作区|workspace"):
            self.call("run", project="normal", command="echo OK")
        self.assertFalse(ps.JOBS_DIR.exists())

    def test_host_requires_owner_opt_in_and_no_cross_drive(self):
        project = grants.create_project("host")
        req = dict(project="host", execution="host", command="echo ok")
        with self.assertRaisesRegex(ValueError, "没有开启本机命令"):
            self.call("run", **req)
        self.assertFalse(ps.JOBS_DIR.exists())
        grants.set_host_requests(project, True)
        self.assertTrue(self.call("projects")["projects"]["host"]["host_requests"])
        for folder in ("../", str(self.root), "/", r"\\remote\folder", ".hidden", "missing"):
            with self.subTest(cwd=folder), self.assertRaises(ValueError):
                self.call("run", **req, cwd=folder)
        for command in ("@ensure fd", "@task ok", "echo one\u202Etwo", "echo X\x00echo Y"):
            with self.subTest(command=command), self.assertRaises(ValueError):
                self.call("run", **dict(req, command=command))
        self.assertFalse(ps.JOBS_DIR.exists())
        project.rename(self.workspace/"renamed")
        grants.create_project("host")
        self.assertFalse(self.call("projects")["projects"]["host"]["host_requests"])

    def test_awaiting_review_then_declined_reconnect(self):
        import threading
        import time
        project = grants.create_project("host")
        grants.set_host_requests(project, True)
        shown, dismiss = threading.Event(), threading.Event()
        import base64
        from dev import review
        dialog = self.root/"Review.exe"
        dialog.write_bytes(b"test dialog boundary")
        self.enterContext(patch.object(review,"DIALOG",dialog))
        self.enterContext(patch.object(review,"EXPECTED",f.digest(dialog.read_bytes()).upper()))
        requests = []
        def deny(*args, **kw):
            requests.append([base64.b64decode(x).decode() for x in kw["input"].splitlines()[1:]])
            shown.set()
            dismiss.wait(4)
            return ps.subprocess.CompletedProcess(args, 0, stdout=b"cancel")
        with patch.object(ps.subprocess, "run", side_effect=deny):
            job = self.call("run", project="host", execution="host", command="echo test", timeout_sec=30)
            jid = job["job_id"]
            try:
                self.assertTrue(shown.wait(2))
                self.assertEqual("awaiting_approval", self.call("status", job_id=jid)["state"])
                recent = self.call("run", project="host", command="@recent")["recent"][0]
                self.assertEqual((jid, "host", "awaiting_approval"), (recent["job_id"], recent["execution"], recent["state"]))
                title, detail, text, offer = requests[0]
                self.assertIn("2 小时", offer)
                self.assertIn("Windows 本机", title)
                self.assertIn("echo test", text)
                self.assertIn(str(project), text)
                self.assertIn("本机网络", detail)
                self.assertIn("30 秒", detail)
            finally:
                dismiss.set()
                for _ in range(75):
                    if not self.call("projects")["active"]:
                        break
                    time.sleep(.02)
            self.assertEqual("declined", self.call("status", job_id=jid)["state"])
            self.assertEqual("declined", self.call("run", project="host", command="@recent")["recent"][0]["state"])
            self.assertEqual(1, len(requests))
            self.assertFalse((ps.JOBS_DIR/jid/"in").exists())

    def test_sandbox_job_survives_lost_response_and_never_replays(self):
        import time
        import threading
        import xml.etree.ElementTree as ET
        p = grants.create_project("host")
        (p/"note.txt").write_text("readonly", encoding="utf8")
        cli = ps.WIN/"System32/wsb.exe"
        cli.parent.mkdir(parents=True)
        cli.touch()
        executions = []
        active, finish = threading.Event(), threading.Event()
        def wsb(args, **kw):
            self.assertEqual(Path(args[0]), cli)
            if args[1]=="start":
                conf = ET.fromstring(args[args.index("--config")+1])
                self.assertEqual("Disable", conf.findtext("Networking"))
                return ps.subprocess.CompletedProcess(args,0,b'{"Id":"lab"}',b'')
            if args[1]=="exec":
                jobdir = next(ps.JOBS_DIR.iterdir())
                executions.append((jobdir/"project/note.txt").read_text())
                active.set()
                finish.wait(4)
                (jobdir/"out/done.flag").touch()
                (jobdir/"out/stdout.txt").write_text("readonly",encoding="utf8")
            return ps.subprocess.CompletedProcess(args,0,b'{"ExitCode":0}',b'')
        params = dict(project="host", request_id="b"*32, command="Get-Content note.txt")
        with patch.object(ps.subprocess, "run", side_effect=wsb):
            self.call("run", **params)   # dropped first reply
            try:
                self.assertTrue(active.wait(2))
                row = self.call("run",project="host",command="@recent")["recent"][0]
                self.assertEqual(("sandbox","running"), (row["execution"],row["state"]))
                jid = row["job_id"]
                self.assertEqual(jid, self.call("run", **params)["job_id"])
                with self.assertRaises(ValueError):
                    self.call("run", **dict(params,command="echo changed"))
            finally:
                finish.set()
                for _ in range(80):
                    if not self.call("projects")["active"]:
                        break
                    time.sleep(.02)
            self.assertEqual("completed", self.call("run", **params)["state"])
            self.assertEqual("readonly", self.call("status", job_id=jid)["stdout"])
            self.assertEqual(["readonly"], executions)
            (p/"note.txt").unlink()
            p.rename(p.with_name("elsewhere"))
            grants.create_project("host")
            with self.assertRaises(ValueError):
                self.call("status", job_id=jid)

    def test_host_revoke_during_consent_does_not_execute(self):
        import time
        project=grants.create_project("测试")
        grants.set_host_requests(project,True)
        def revoke(*args):
            grants.set_host_requests(project,False)
            return True
        with patch.object(ps,"_confirm_host",side_effect=revoke):
            job=self.call("run",project="测试",execution="host",command="echo sample")
            for _ in range(90):
                if not self.call("projects")["active"]:
                    break
                time.sleep(.02)
            row=self.call("status",job_id=job["job_id"])
        self.assertEqual(row["state"],"error")
        self.assertIn("撤销",row["error"])
        self.assertFalse((ps.JOBS_DIR/job["job_id"]/"in").exists())

    def test_host_identity_times_and_recent_receipt_with_mock_process(self):
        import threading
        import time
        import review_batches
        entered,released=threading.Event(),threading.Event()
        class Fixture:
            pid=123
            def wait(self,timeout):
                entered.set()
                if timeout!=25:
                    raise AssertionError("timeout")
                released.wait(3)
                return 0
        project=grants.create_project("测试")
        d=project/"一"
        d.mkdir()
        grants.set_host_requests(project,True)
        query=dict(project="测试",execution="host",command="echo sample",cwd="一",timeout_sec=25,
                   request_id="f"*32,shell="cmd")
        with (patch.object(ps,"_confirm_host",return_value=True) as approval,
              patch.object(ps.subprocess,"Popen",return_value=Fixture()) as spawn):
            result=self.call("run",**query)
            try:
                self.assertTrue(entered.wait(1.5))
                jid=result["job_id"]
                state=self.call("status",job_id=jid)
                self.assertEqual(("host_normal_user","running"),(state["networking"],state["state"]))
                self.assertEqual(str(d),spawn.call_args.kwargs["cwd"])
                with self.assertRaisesRegex(ValueError,"正在运行"), review_batches.command(project):
                    self.fail("a second command entered the project")
                with review_batches.exclusive():
                    pass # files of other projects stay available
                with patch.object(ps,"_RUN_ID","later-worker"):
                    uncertain=self.call("run",**query)
                    self.assertTrue(uncertain["recovered"])
                    self.assertEqual("unknown",uncertain["state"])
            finally:
                released.set()
                for _ in range(75):
                    if not self.call("projects")["active"]:
                        break
                    time.sleep(.02)
            self.assertEqual("completed",self.call("run",**query)["state"])
            self.assertEqual("completed",self.call("run",project="测试", command="@recent")["recent"][0]["state"])
            spawn.assert_called_once()
            approval.assert_called_once()
