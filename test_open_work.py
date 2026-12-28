"""Standard-mode contract, using fresh folders, real file operations and a simulated owner's answer."""
import base64
import http.client
from contextlib import closing
import os
from pathlib import Path
import subprocess
import sys
import time
import uuid
from unittest.mock import patch

from test_autonomy import Work
import commands
from test_collab import f, grants, places, ps


class OpenWork(Work):
    def setUp(self):
        super().setUp()
        self.enterContext(patch.dict(os.environ, {"CVM_STRICT": "0"}))
        self.enterContext(patch.dict(f._mode, clear=True))
        self.enterContext(patch.dict(places._cards, clear=True))
        self.assertFalse(f.strict())
        (self.outside/"pyproject.toml").touch()
        self.doc = self.outside/"说明.txt"
        self.doc.write_text("一", "utf8")

    def read(self, path):
        return self.call("read_file", path=str(path))["text"]

    def write(self, path, text="新"):
        return self.call("write_file", path=str(path), expected=f.digest(path.read_bytes()) if path.exists() else "new", text=text)

    def test_read_without_grant(self):
        self.assertEqual(self.read(self.doc), "一")
        self.assertFalse(places.inside(self.doc))
        self.assertFalse(self.asked)

    def test_search_without_grant(self):
        matches = self.call("search_files", query="说明", folder=str(self.outside))["matches"]
        self.assertTrue(any(x["path"].endswith(self.doc.name) for x in matches))
        self.assertFalse(self.asked)

    def test_remove_grant_leaves_ordinary_read_only(self):
        name = places.add(str(self.outside))
        places.remove(name)
        self.assertEqual(self.read(self.doc), "一")
        self.assertFalse(self.asked)
        self.write(self.doc)
        self.assertEqual(len(self.asked), 1)

    def test_card_once(self):
        self.write(self.doc)
        self.write(self.outside/"第二份.txt")
        self.assertEqual(len(self.asked), 1)
        self.assertIn(str(self.outside), self.asked[0][1])
        self.assertEqual(self.read(self.doc), "新")
        self.assertTrue(places.inside(self.doc))

    def test_card_decline_and_expiry(self):
        self.answer = lambda *a: False
        for i in range(2):
            with self.assertRaises(ValueError):
                self.write(self.doc)
        self.assertEqual(len(self.asked), 1)
        self.assertEqual(self.read(self.doc), "一")
        card, = places._cards.values()
        card["at"] -= 3601
        self.answer = lambda *a: True
        self.write(self.doc)
        self.assertEqual(len(self.asked), 2)

    def test_folder_question_does_not_follow_substitution(self):
        def replace(*args):
            self.outside.rename(self.root/"第一次的目录")
            self.outside.mkdir()
            self.doc.write_text("替换后", "utf8")
            return True
        self.answer = replace
        with self.assertRaises(ValueError):
            self.write(self.doc)
        self.assertFalse(places.inside(self.doc))
        self.assertEqual("替换后", self.doc.read_text("utf8"))

    def test_folder_question_rereads_scope_in_the_queue(self):
        import threading
        with places._one_card:
            result = []
            def write():
                try:
                    places.need(self.doc)
                    result.append("ok")
                except Exception:
                    result.append("failed")
            turn = threading.Thread(target=write)
            turn.start()
            self.later(lambda: bool(places._cards))
            places.add(self.outside)
        turn.join(15)
        self.assertEqual(["ok"], result)
        self.assertFalse(self.asked)

    def test_folder_question_refuses_a_mode_change(self):
        def change(*args):
            os.environ["CVM_STRICT"] = "1"
            f._mode.clear()
            return True
        self.answer = change
        with self.assertRaises(ValueError):
            self.write(self.doc)
        self.assertFalse(places.inside(self.doc))
        self.assertEqual("一", self.doc.read_text("utf8"))

    def test_sibling_requires_another_grant(self):
        self.write(self.doc)
        sibling = self.root/"旁边"
        sibling.mkdir()
        (sibling/"pyproject.toml").touch()
        self.write(sibling/"文档.txt")
        self.assertEqual(len(self.asked), 2)

    def test_whole_work_drive_policy(self):
        # This is a policy check only, not a grant or a disk access. The build
        # directory can itself be on the system drive or the test profile's drive.
        keys = ("SystemRoot", "ProgramFiles", "ProgramFiles(x86)", "ProgramData", "USERPROFILE")
        protected = {Path(os.environ[k]).drive.upper() for k in keys if os.environ.get(k)}
        work = next(Path(d+":/") for d in "DEFGHIJKLMNOPQRSTUVWXYZ" if d+":" not in protected)
        places._allowed(work)
        with patch.dict(os.environ, USERPROFILE=str(work/"Users"/"Fixture")):
            with self.assertRaisesRegex(ValueError, "账号资料"):
                places._allowed(work)

    def test_no_system_drive(self):
        with self.assertRaises(ValueError):
            places._allowed(Path(os.environ["SystemRoot"]).parents[-1])

    def test_onedrive_expansion(self):
        with patch.dict(os.environ, ONEDRIVE=str(self.outside)):
            self.assertEqual(self.read(r"%OneDrive%\说明.txt"), "一")

    def link(self, target):
        alias = self.p/"链接"
        try:
            alias.symlink_to(target, target_is_directory=True)
        except OSError:
            subprocess.run(["cmd.exe", "/d", "/c", "mklink", "/J", str(alias), str(target)], check=True, capture_output=True)
        self.addCleanup(alias.unlink if alias.is_symlink() else alias.rmdir)
        return alias

    def test_link_read_real_location(self):
        alias = self.link(self.outside)
        self.assertEqual(self.read(alias/self.doc.name), "一")

    def test_link_write_asks_for_destination(self):
        alias = self.link(self.outside)
        self.write(alias/self.doc.name)
        self.assertIn(str(self.outside), self.asked[0][1])
        self.assertEqual(self.read(self.doc), "新")

    def test_link_to_keys(self):
        keys = self.folder(".ssh")
        (keys/"普通.txt").write_text("no")
        with self.assertRaises(ValueError):
            self.read(self.link(keys)/"普通.txt")

    def test_link_to_system(self):
        with self.assertRaises(ValueError):
            f.check(self.projects, str(self.link(Path(os.environ["SystemRoot"]))/"system.ini"))

    def test_hidden_key_value(self):
        body = base64.b64encode(bytes(range(96))).decode()
        value = "-----BEGIN PRIVATE KEY-----\n" + body + "\n-----END PRIVATE KEY-----"
        self.doc.write_text(value)
        self.assertNotIn(body, self.read(self.doc))
        self.assertIn(f.access.HIDDEN, self.read(self.doc))

    def test_image_name(self):
        from PIL import Image
        path = self.outside/"账号密码vpn.png"
        Image.new("RGB", (16, 16)).save(path)
        self.assertEqual(self.call("read_file", path=str(path))["sha256"], f.digest(path.read_bytes()))

    def test_git_internal(self):
        folder = self.p/".git"
        folder.mkdir()
        (folder/"HEAD").write_text("ref: refs/heads/main")
        self.assertIn("main", self.read(folder/"HEAD"))
        self.assertTrue(commands.looks("git status", "powershell", self.p))

    def install_blender(self, version):
        path = self.root / "Programs" / "Blender Foundation" / ("Blender " + version) / "blender.exe"
        path.parent.mkdir(parents=True)
        path.touch()
        return path

    def test_discover_installed_tools_at_project_inspection(self):
        app = self.install_blender("4.10")
        self.install_blender("4.9")
        self.install_blender("old")
        with patch.dict(os.environ, ProgramFiles=str(self.root/"Programs")), \
                patch.object(ps.offline, "_video_names", return_value=["NVIDIA GeForce RTX 4070"]):
            for action in ("inspect", "projects"):
                data = self.call("project_command", action=action)
                self.assertIn("blender", data["offline_programs"])
                self.assertEqual(data["display_adapters"], ["NVIDIA GeForce RTX 4070"])
                self.assertIn("--offline-mode", data["blender_background"])
                self.assertNotIn(str(app), str(data))
            self.assertEqual(self.asked, [])
            self.assertEqual(ps.offline._blender(), app)

    def test_strict_mode_never_looks_up_windows_apps(self):
        grants.set_strict(True)
        f._mode.clear()
        with patch.object(ps.offline, "_video_names", side_effect=AssertionError), \
                patch.object(ps.offline, "_blender", side_effect=AssertionError):
            for action in ("inspect", "projects"):
                data = self.call("project_command", action=action)
                self.assertNotIn("display_adapters", data)
                self.assertNotIn("blender_background", data)
                self.assertNotIn("blender", data.get("offline_programs", []))

    def test_blender_folders_are_private_to_each_job(self):
        app = self.install_blender("5.3")
        with patch.dict(os.environ, ProgramFiles=str(self.root/"Programs"), CVM_BLENDER="fake", BLENDER_USER_CONFIG="shared"):
            for name in ("job1", "job2"):
                job = self.root / name
                job.mkdir()
                env = ps.offline.everyday(job, self.outside, command="& $env:CVM_BLENDER --version")
                self.assertEqual(env["CVM_BLENDER"], str(app))
                for key in ("BLENDER_USER_CONFIG", "BLENDER_USER_SCRIPTS", "BLENDER_USER_EXTENSIONS", "CUDA_CACHE_PATH"):
                    self.assertTrue(Path(env[key]).is_relative_to(job))
            self.assertNotIn("CVM_BLENDER", ps.offline.everyday(self.root, self.outside, command="Write-Output ok"))

    def test_blender_never_searches_working_directory(self):
        self.install_blender("3.2")
        (self.p/"blender.exe").touch()
        with patch.dict(os.environ, ProgramFiles=str(self.root/"Programs"), PATH=str(self.p), CVM_BLENDER="fake"):
            self.assertIsNone(ps.offline._blender())
            self.assertNotIn("CVM_BLENDER", ps.offline.everyday(self.root, self.outside, command="& $env:CVM_BLENDER --version"))

    def test_blender_rejects_relocated_binary(self):
        app = self.install_blender("5.1")
        alternative = self.p/"foreign.exe"
        alternative.touch()
        original = Path.resolve
        with patch.dict(os.environ, ProgramFiles=str(self.root/"Programs")), \
                patch.object(Path, "resolve", lambda path, *a, **kw: alternative if path == app else original(path, *a, **kw)):
            self.assertIsNone(ps.offline._blender())

    def test_gpu_lookup_failure_does_not_block_project(self):
        with patch.object(ps.offline, "_video_names", side_effect=OSError):
            data = self.call("project_command", action="inspect")
            self.assertEqual(data["display_adapters"], [])
            self.assertEqual(data["project"], "项目")

    def test_run_local(self):
        result = self.do("Write-Output local-15", execution="local")
        self.assertEqual(result["state"], "completed", result)
        self.assertEqual(result["stdout"].strip(), "local-15")

    def test_preview_classification(self):
        self.assertTrue(commands.serves("python -m http.server 8000 --bind 127.0.0.1", "powershell"))
        self.assertEqual((ps.SERVERS, ps.SERVER_TIMEOUT), (8, 28800))

    def test_preview_loopback(self):
        # Bind an ephemeral loopback port and stop after a single local request.
        (self.p/"demo.py").write_text(
            "from http.server import HTTPServer, SimpleHTTPRequestHandler\n"
            "s=HTTPServer(('127.0.0.1',0),SimpleHTTPRequestHandler)\n"
            "open('port.txt','w').write(str(s.server_port))\ns.timeout=10\ns.handle_request()\ns.server_close()\n")
        (self.p/"index.html").write_text("test15")
        job = self.run_('& "'+sys.executable+'" demo.py', execution="local", server=True)
        result = self.p/"port.txt"
        self.later(lambda: result.exists() and result.stat().st_size)
        with closing(http.client.HTTPConnection("127.0.0.1", int(result.read_text()), timeout=5)) as conn:
            conn.request("GET", "/")
            self.assertEqual(conn.getresponse().read(), b"test15")
        self.assertEqual(self.finish(job)["state"], "completed")

    def test_undo_all(self):
        a, b = self.p/"一.txt", self.p/"二.txt"
        a.write_bytes(b"before")
        self.write(a)
        self.write(b)
        self.assertEqual(len(self.kinds("项目")), 2)
        self.assertEqual(self.review("项目", "undo", "*")["changes"], [])
        self.assertEqual(a.read_bytes(), b"before")
        self.assertFalse(b.exists())

    def test_strict_switch(self):
        grants.set_strict(True)
        f._mode.clear()
        self.assertTrue(f.strict())
        with self.assertRaises(ValueError):
            self.read(self.doc)
        self.assertIsNotNone(f.access.closed(".git", True))
        self.assertIsNotNone(f.access.closed("密码.txt", False))
        with self.assertRaises(ValueError):
            f.access.no_program("output.exe")
        with self.assertRaises(ValueError):
            places._allowed(Path(self.root.anchor))
        grants.set_strict(False)
        f._mode.clear()
        self.assertEqual(self.read(self.doc), "一")

    def test_strict_link(self):
        link = self.link(self.outside)
        with patch.dict(os.environ, CVM_STRICT="1"), self.assertRaises(ValueError):
            self.read("项目/链接/说明.txt")

    def document(self, name):
        path = self.outside/name
        path.write_text("普通文件", "utf8")
        self.assertEqual(self.read(path), "普通文件")

    def forbidden(self, name):
        path = self.outside/name
        path.parent.mkdir(exist_ok=True)
        path.write_bytes(b"fixture")
        with self.assertRaises(ValueError):
            self.read(path)

    def artifact(self, name):
        raw = b"MZ\x00\x01\x02" + bytes(range(256))
        ticket = uuid.uuid4().hex
        def copy(step, **kw):
            return self.call("copy_file", step=step, **kw)
        copy("part", ticket=ticket, offset=0, data=base64.b64encode(raw).decode())
        copy("save", ticket=ticket, path="项目/"+name, expected="new", sha256=f.digest(raw))
        self.assertEqual(base64.b64decode(copy("fetch", path="项目/"+name)["data"]), raw)

    def reject(self, cmd):
        # Only call the validator. Never launch a destructive command.
        with self.assertRaises(ValueError):
            ps._check_host_command(cmd, "powershell", self.p)


for action, values in [
    ("document", ["账号.txt", "密码.md", "vpn.txt"]),
    ("forbidden", [".ssh/note", ".env", "id_ed25519", "key.pem", "Login Data", "Cookies", "logins.json", "key4.db", ".git-credentials"]),
    ("artifact", ["build.exe", "build.dll", "build.lnk"]),
    ("reject", ["Stop-VM sample", "Disable-NetAdapter sample", "Set-NetFirewallProfile -Enabled False",
                "netsh winhttp reset proxy", "Set-ItemProperty sample ProxyEnable 0", "Stop-Process -Name ClaudeVM",
                "Set-DnsClientServerAddress sample", "Remove-VM sample"]),
]:
    for i, value in enumerate(values):
        setattr(OpenWork, f"test_{action}_{i}", lambda self, a=action, v=value: getattr(self, a)(v))
