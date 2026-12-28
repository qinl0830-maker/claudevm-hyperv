"""The window "授权与工具": the real helper with real folders and permissions of a throw-away place, and the real window driven off screen.

Only the workstation is a stand-in, its real answers are tested in test_toolbox.py."""
import json, os, subprocess, sys, tempfile, threading, time, unittest
from pathlib import Path
from unittest.mock import patch
ROOT = Path(__file__).resolve().parent
HF = next((ROOT/"src").rglob("project_shell.py")).parent
sys.path.insert(0, str(HF))
import files
import grants
import owner_desk as desk
import places
FX = Path(os.environ["SystemRoot"])/"Microsoft.NET/Framework64/v4.0.30319"
NOW = dict(folder="/home/me/.local/share/claudevm-tools", used_mb=512, older_mb=120, free_mb=29400, own=[["pandas==2.2.3"]], failed=[dict(sets=["video"], packages=[], error="网络断开了，请稍后再试。")],
           busy=[dict(sets=["data"], packages=[], percent=40)],
           sets=[dict(name=n, title=t, state=s, download_mb=m, versions=v) for n, t, s, m, v in (
               ("office", "Word、Excel、PPT", "ready", 14, {"python-docx": "1.2.0", "openpyxl": "3.1.5"}), ("pdf", "PDF", "damaged", 14, {"pypdf": "6.0"}),
               ("data", "数据分析", "missing", 54, {"pandas": "2.3"}), ("video", "视频和声音", "missing", 68, {"ffmpeg": "7.1"}), ("node", "Node.js", "missing", 61, {"node": "22"}))])


class Place(unittest.TestCase):
    """Folders and permissions of its own. No tests in here."""
    def setUp(self):
        self.enterContext(patch.dict(os.environ, CVM_STRICT="1"))
        self.root = Path(self.enterContext(tempfile.TemporaryDirectory(dir=ROOT, ignore_cleanup_errors=True)))
        self.projects = self.root/"Projects"; (self.projects/"网站").mkdir(parents=True)
        self.enterContext(patch.multiple(files, PROJECTS=self.projects, BASE=self.root/"bridge")); files.BASE.mkdir()
        # Not below the program's own folder, that one can never be shared.
        self.outside = Path(self.enterContext(tempfile.TemporaryDirectory(dir=ROOT, ignore_cleanup_errors=True)))/"桌面/合同 2026"; self.outside.mkdir(parents=True); (self.outside/"a.txt").write_text("原文", "utf8")
        self.asked = []
        self.enterContext(patch.object(desk, "workstation", side_effect=lambda ask: self.asked.append(ask) or NOW))

    def ask(self, **message): return desk.handle(message)
    def row(self, name, view=None): return next((r for r in (view or self.ask(action="view"))["projects"] if r["name"] == name), None)


class Helper(Place):
    def test_share_and_stop(self):
        view = self.ask(action="add", path=str(self.outside))
        self.assertEqual(str(self.outside), self.row("合同 2026", view)["folder"]); self.assertTrue(self.row("合同 2026", view)["added"]); self.assertFalse(self.row("网站", view)["added"])
        self.assertEqual("原文", files.reply(self.root, dict(name="read_file", arguments=dict(path="合同 2026/a.txt", workspace="projects")))["result"]["text"])
        view = self.ask(action="remove", name="合同 2026")
        self.assertIsNone(self.row("合同 2026", view)); self.assertEqual("原文", (self.outside/"a.txt").read_text("utf8"))
        self.assertFalse(files.reply(self.root, dict(name="read_file", arguments=dict(path="合同 2026/a.txt", workspace="projects")))["ok"])
        self.assertEqual(["停止共享文件夹", "共享文件夹"], [r["outcome"] for r in view["lines"] if r["what"] == "你"])
        self.assertIn("拒绝", [r["outcome"] for r in self.ask(action="view")["lines"]])

    def test_folder_that_is_gone_can_be_taken_back(self):
        self.ask(action="add", path=str(self.outside)); self.outside.rename(self.root/"移走")
        self.assertTrue(self.row("合同 2026")["offline"])
        self.assertIsNone(self.row("合同 2026", self.ask(action="remove", name="合同 2026")))

    def test_take_back_commands_and_downloads(self):
        root = self.projects/"网站"
        grants.set_host_requests(root, True); grants.record(root).write_bytes(b"v1")
        self.assertEqual((True, True), (self.row("网站")["host"], self.row("网站")["downloads"]))
        self.ask(action="host-off", name="网站"); self.assertFalse(grants.host_requests(root)); self.assertTrue(grants.allowed(root))
        view = self.ask(action="downloads-off", name="网站"); self.assertFalse(grants.allowed(root))
        self.assertEqual(["停止下载工具", "停止申请本机命令", "允许申请本机命令"], [r["outcome"] for r in view["lines"]])

    def test_working_alone_is_given_and_taken_back(self):
        root = self.projects/"网站"; self.assertFalse(self.row("网站")["work"])
        self.assertTrue(self.row("网站", self.ask(action="work-on", name="网站"))["work"]); self.assertTrue(grants.autonomous(root)); self.assertFalse(grants.host_requests(root))
        self.assertFalse(self.row("网站", self.ask(action="work-off", name="网站"))["work"]); self.assertFalse(grants.autonomous(root))
        grants.set_every_project(True); (self.projects/"新的").mkdir(); self.ask(action="add", path=str(self.outside)); view = self.ask(action="work-on", name="合同 2026")
        self.assertTrue(view["every"]); self.assertEqual(dict(网站=False, 新的=True) | {"合同 2026": True}, {r["name"]: r["work"] for r in view["projects"]})
        view = self.ask(action="every-off"); self.assertFalse(view["every"]); self.assertEqual(dict(网站=False, 新的=False) | {"合同 2026": True}, {r["name"]: r["work"] for r in view["projects"]})
        self.assertEqual(["新项目不再自动允许", "允许自主开发", "共享文件夹", "允许自主开发", "停止自主开发", "允许自主开发"], [r["outcome"] for r in view["lines"] if r["what"] == "你"])

    def test_single_file_is_taken_back(self):
        files.records._save([dict(ref=grants.record(self.projects/"网站").stem, project="网站", path="密码.txt", until=time.time()+100)])
        (self.projects/"网站/密码.txt").write_text("x"); self.assertTrue(files.records.allowed(self.projects/"网站/密码.txt"))
        self.assertEqual(["密码.txt"], [o["path"] for o in self.ask(action="view")["opened"]])
        self.assertEqual([], self.ask(action="close", name="网站", path="密码.txt")["opened"]); self.assertFalse(files.records.allowed(self.projects/"网站/密码.txt"))

    def test_window_can_only_ask_for_known_things(self):
        for message in (dict(action="run"), dict(action="tools", ask=dict(action="exec")), dict(action="tools", ask="status"), {}):
            with self.assertRaises(ValueError): desk.handle(message)
        self.assertEqual([], self.asked)
        import io
        out = io.BytesIO(); desk.serve(io.BytesIO(b'{"action":"remove","name":"x"}\nnonsense\n{"action":"host-off","name":"x"}\n'), out)
        rows = [json.loads(r) for r in out.getvalue().splitlines()]
        self.assertEqual([None, "这个项目不在清单里。", "没有完成，请刷新后再试。", "没有完成，请刷新后再试。"], [r.get("error") for r in rows])


class Workstation(unittest.TestCase):
    def test_workstation_is_off_or_older(self):
        import types
        class Older(Exception): pass
        for error, word in ((Older(), "旧版"), (TimeoutError(), "没有连上"), (ValueError(), "没有连上"), (FileNotFoundError(), "没有连上")):
            def workstation(ask, error=error): raise error
            made = types.SimpleNamespace(workstation=workstation, Older=Older)
            with patch.object(desk.importlib.util, "spec_from_file_location", return_value=types.SimpleNamespace(loader=types.SimpleNamespace(exec_module=lambda m: None))), patch.object(desk.importlib.util, "module_from_spec", return_value=made):
                self.assertIn(word, desk.workstation(dict(action="status"))["offline"])


@unittest.skipUnless(FX.is_dir(), "Windows .NET Framework")
class Window(Place):
    def program(self, *more, out="AccessDesk.exe"):
        exe = self.root/out
        done = subprocess.run([str(FX/"csc.exe"), "/nologo", "/warnaserror+", "/codepage:65001", "/platform:x64", "/target:winexe", *("/reference:"+str(FX/"WPF"/(n+".dll")) for n in ("WindowsBase", "PresentationCore", "PresentationFramework")),
                               "/reference:System.Xaml.dll", "/reference:System.Web.Extensions.dll", "/reference:System.Windows.Forms.dll", "/resource:"+str(HF/"AccessDesk.xaml")+",AccessDesk.xaml", "/out:"+str(exe), str(HF/"AccessDesk.cs"), *more],
                              capture_output=True, creationflags=subprocess.CREATE_NO_WINDOW)
        self.assertEqual(0, done.returncode, done.stdout.decode("utf8", "replace")); return exe

    def test_pictures_of_the_three_pages(self):
        self.ask(action="add", path=str(self.outside)); grants.set_host_requests(self.projects/"网站", True); grants.record(self.projects/"网站").write_bytes(b"v1")
        files.records._save([dict(ref="x", project="网站", path="config/.env", until=time.time()+80000)])
        for name, path, outcome, code in (("read_file", "合同 2026/报价.xlsx", "完成", ""), ("read_file", "网站/id_rsa", "拒绝", "keys"), ("project_command", "网站", "拒绝", "network-settings"), ("write_file", "网站/首页 与 介绍.html", "完成", "")): files.records.note(name, path, outcome, code)
        grants.set_autonomous(self.projects/"网站", True); grants.set_every_project(True)
        exe, view = self.program(), self.ask(action="view"); self.assertTrue(view["every"] and any(p["work"] for p in view["projects"]))
        keep = os.environ.get("CVM_SHOTS")
        for page, more in (("Folders", ""), ("Records", ""), ("Tools", json.dumps(dict(state="tools", tools=NOW)))):
            done = subprocess.run([str(exe), "--render", page], input=(json.dumps(view)+"\n"+more+"\n").encode(), capture_output=True, timeout=30, creationflags=subprocess.CREATE_NO_WINDOW)
            self.assertEqual(b"\x89PNG", done.stdout[:4], done.stderr.decode("utf8", "replace"))
            if keep: (Path(keep)/f"授权与工具-{page}.png").write_bytes(done.stdout)

    def drive(self, *steps, slow=0):
        """The real window with the real helper behind it. A fixture presses the buttons."""
        exe, seen = self.program("/main:ClaudeVM.AccessFixture", str(ROOT/"test_native/AccessFixture.cs"), out="AccessFixture.exe"), self.root/"seen.txt"
        real = desk.handle
        def handle(message):
            if message.get("action") == "view": time.sleep(slow)
            return real(message)
        with patch.object(desk, "handle", handle), subprocess.Popen([str(exe), str(seen), *steps], stdin=subprocess.PIPE, stdout=subprocess.PIPE, creationflags=subprocess.CREATE_NO_WINDOW) as child:
            stop = threading.Timer(40, child.kill); stop.start()
            desk.serve(child.stdout, child.stdin); child.stdin.close(); child.wait(); stop.cancel()
        text = seen.read_text("utf8"); self.assertNotIn("FAILED", text)
        return {part.split("\n", 1)[0]: part for part in text.split("== ")[1:]}

    def test_empty_grants_describe_actual_access(self):
        (self.projects/"网站").rmdir()
        with patch.dict(os.environ,CVM_STRICT="0"),patch.dict(files._mode,clear=True):
            standard=self.drive("#Folders")["#Folders"]
            self.assertIn("直接查找和读取",standard)
            self.assertIn("提前授权",standard)
        strict=self.drive("#Folders")["#Folders"]
        self.assertIn("只能访问已授权",strict)
        self.assertNotIn("直接查找和读取",strict)

    def test_windows_video_tool_setting(self):
        with patch.dict(os.environ,CVM_STRICT="0"),patch.dict(files._mode,clear=True):
            for name in ("ffmpeg.exe","ffprobe.exe"):
                (self.outside/name).write_bytes(b"MZ fixture")
            message=self.ask(action="video-pick",path=str(self.outside/"ffmpeg.exe"))
            self.assertTrue(message["video_set"])
            seen=self.drive("#Folders","恢复自动查找 视频工具")
            self.assertIn("本机视频审阅",seen["#Folders"])
            self.assertIn("自动查找 FFmpeg",seen["恢复自动查找 视频工具"])
            self.assertFalse(self.ask(action="view")["video_set"])
            keep=os.environ.get("CVM_SHOTS")
            if keep:
                exe=self.program(out="VideoWindow.exe")
                for tag,view in (("已选择",message),("自动查找",self.ask(action="view"))):
                    info=dict(view,disks=[],projects=[],lines=[],opened=[],message="")
                    done=subprocess.run([str(exe),"--render","Folders"],input=(json.dumps(info)+"\n\n").encode(),
                                        capture_output=True,timeout=20,creationflags=subprocess.CREATE_NO_WINDOW)
                    self.assertEqual(b"\x89PNG",done.stdout[:4])
                    (Path(keep)/f"本机视频-{tag}.png").write_bytes(done.stdout)

    def test_buttons_do_what_they_say(self):
        self.ask(action="add", path=str(self.outside)); grants.set_host_requests(self.projects/"网站", True)
        seen = self.drive("#Folders", "收回本机命令 网站", "停止共享 合同 2026", "#Records", "只看被拒绝的", "#Tools", "移除 Word、Excel、PPT", "修复 PDF", "再试一次 视频和声音")
        self.assertIn("可以申请运行本机命令", seen["#Folders"]); self.assertNotIn("可以申请运行本机命令", seen["收回本机命令 网站"])
        self.assertIn(str(self.outside), seen["#Folders"]); self.assertNotIn(str(self.outside), seen["停止共享 合同 2026"]); self.assertIn("已停止共享", seen["停止共享 合同 2026"])
        self.assertIn("停止共享文件夹", seen["#Records"]); self.assertIn("没有被拒绝的操作", seen["只看被拒绝的"])
        self.assertIn("正在准备，40%", seen["#Tools"]); self.assertIn("29.4 GB", seen["#Tools"])
        self.assertFalse(grants.host_requests(self.projects/"网站")); self.assertEqual({}, places.load())
        done = [(a["action"], a["name"]) for a in self.asked if a["action"] != "status"]
        self.assertEqual([("remove", "office"), ("repair", None), ("prepare", "video")], done)

    def test_working_alone_with_the_buttons(self):
        grants.set_every_project(True); self.ask(action="add", path=str(self.outside))
        seen = self.drive("#Folders", "收回自主开发 网站", "允许自主开发 合同 2026", "新项目先问我")
        self.assertIn("可以自主编译、测试、改名和删除，在 Windows 上这些命令没有网络，也打不开别的文件夹", seen["#Folders"]); self.assertIn("改名、删除和运行命令前会先问你", seen["#Folders"]); self.assertNotIn("可以自主编译", seen["收回自主开发 网站"])
        self.assertEqual((False, True, False), (grants.autonomous(self.projects/"网站"), grants.autonomous(self.outside), grants.every_project()))

    def test_a_click_during_a_quiet_look_is_not_lost(self):
        grants.set_host_requests(self.projects/"网站", True)
        self.drive("+收回本机命令 网站", slow=.4)
        self.assertFalse(grants.host_requests(self.projects/"网站"))


if __name__ == "__main__":
    unittest.main()
