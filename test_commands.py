"""Commands on Windows before they start: their own temporary folder, files without an original, two hours without a question."""
import json
import os
import subprocess
import sys
import tempfile
import time
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

ROOT = Path(__file__).resolve().parent
BRIDGE = next(p for p in (ROOT/"src").iterdir() if (p/"project_shell.py").is_file())
sys.path.insert(0, str(BRIDGE))
import access
import changes
import commands
import files as f
import grants
import places
import project_shell as ps
import records
from dev import review


class Lab(unittest.TestCase):
    def setUp(self):
        self.root = Path(self.enterContext(tempfile.TemporaryDirectory())).resolve()
        self.projects, self.base = self.root/"我的 项目", self.root/"bridge"
        self.project = self.projects/"甲"
        for folder in (self.project/"src", self.base/"project-shell/jobs/other", self.root/"private"):
            folder.mkdir(parents=True)
        for name in ("app.py", "note.txt", "src/main.py"):
            (self.project/name).write_text("x = 1\n", "utf8")
        for obj, name, value in ((f, "PROJECTS", self.projects), (f, "BASE", self.base), (ps, "JOBS_DIR", self.base/"jobs")):
            self.enterContext(patch.object(obj, name, value))
        self.guarded = (self.base, self.root/"machine")


class OwnTemporaryFolder(Lab):
    """Up to 1.4 test build 3, %TEMP% was read as the folder of the service itself, and such commands were refused."""

    def setUp(self):
        super().setUp()
        (self.base/"tmp").mkdir()
        self.enterContext(patch.dict(os.environ, TEMP=str(self.base/"tmp"), TMP=str(self.base/"tmp")))

    def look(self, command, shell="powershell"):
        commands.check(command, shell, self.project, self.guarded)

    def test_a_command_may_use_its_temporary_folder(self):
        for shell, command in (("cmd", 'echo x > "%TEMP%\\同名.txt"'), ("cmd", "type %tmp%\\a.txt"), ("cmd", "cd /d %TEMP%"),
                               ("powershell", 'Set-Content "$env:TEMP\\同名.txt" x'), ("powershell", "Get-Content ${env:TMP}\\sub\\a.txt"),
                               ("powershell", 'cmd /c "type %TEMP%\\a.txt"')):
            with self.subTest(command):
                self.look(command, shell)

    def test_the_way_out_of_it_is_judged_as_before(self):
        for shell, command in (("cmd", "type %TEMP%\\..\\info.json"), ("cmd", "type %TEMP%\\..\\..\\other\\out.txt"), ("powershell", "Get-Content $env:TEMP\\..\\..\\..\\..\\pair.bin"),
                               ("cmd", f'type "{self.base}\\tmp\\a.txt"'), ("cmd", f'type "{self.base}\\project-shell\\jobs\\other\\a.txt"')):
            with self.subTest(command), self.assertRaises(access.Refusal) as caught:
                self.look(command, shell)
            self.assertEqual("program", caught.exception.code)


class OrdinaryWork(Lab):
    def plain(self, command, shell="powershell", folder=None):
        return commands.ordinary(command, shell, folder or self.project, self.project, self.guarded)

    def test_building_testing_and_looking(self):
        for command in ("python -B app.py", "python -X utf8 -m unittest -v", "py -3.12 src\\main.py --name=甲", "npm run build:prod", "npm test", "dotnet build -c Release",
                        "git status; git diff", 'git add note.txt\ngit commit -m "整理 说明: 第二版"', "Get-ChildItem src -Recurse | Select-String x", "Get-Content note.txt",
                        "Set-Content $env:TEMP\\a.txt x", "cd src; python main.py", f'type "{self.project}\\note.txt"', "Get-ChildItem *.py", "node --test", "node src\\index.js"):
            with self.subTest(command):
                self.assertTrue(self.plain(command))

    def test_everything_else_is_asked(self):
        for command in ("", "Remove-Item note.txt", "del note.txt", "git push", "git reset --hard", "git clean -fd", "git checkout .", "npm install left-pad", "pip install x", "python -m pip install x",
                        "curl https://example.com -o a.exe", "Invoke-WebRequest https://example.com", "python -c 'import os'", "node -e 'x()'", "node -p 1", "python -", "echo 1 | python",
                        "powershell -EncodedCommand AAAA", "cmd /c del note.txt", "iex $x", "$x = 1; & $x", "Get-Content $(Remove-Item a)", "Get-Content (Remove-Item a)",
                        "Get-ChildItem | ForEach-Object { Remove-Item $_ }", "Start-Process notepad", "git -c core.pager=x log", "git -C ..\\other status", "my-tool.exe", "src\\tool.exe"):
            with self.subTest(command):
                self.assertFalse(self.plain(command))

    def test_places_outside_the_project_are_asked(self):
        away = self.root/"private"
        for command in (f'type "{away}\\a.txt"', "type ..\\乙\\a.txt", "Get-Content $home\\a.txt", "Get-Content $home\\*", "Get-ChildItem C:\\Users\\*\\x", "Get-Content $env:APPDATA\\x\\a.txt",
                        "Copy-Item note.txt \\\\server\\share\\x", "dir D:", "dir env:", "Get-ChildItem HKCU:\\Software", "Get-Content $unknown\\a.txt", "cd ..", f'python "{away}\\a.py"',
                        "git diff --output=..\\x.txt", "echo x > ..\\x.txt", "Get-Content Microsoft.PowerShell.Core\\FileSystem::C:\\x.txt"):
            with self.subTest(command):
                self.assertFalse(self.plain(command))
        # From a folder below, one step up is still the project, two are not, also after a change of folder.
        sub = self.project/"src"
        self.assertTrue(self.plain("type ..\\note.txt", "cmd", sub))
        self.assertFalse(self.plain("type ..\\..\\note.txt", "cmd", sub))
        self.assertFalse(self.plain("cd ..\ntype ..\\note.txt", "cmd", sub))

    def test_a_link_that_leads_out_is_asked(self):
        made = subprocess.run(["cmd", "/d", "/c", "mklink", "/J", str(self.project/"link"), str(self.root/"private")], capture_output=True)
        self.assertEqual(0, made.returncode, made)
        self.addCleanup(os.rmdir, self.project/"link")
        self.assertFalse(self.plain("type link\\a.txt", "cmd"))


class Exit(Lab):
    """What leaves the PC outside the protected exit is not done by the way."""
    def test_what_needs_the_internet(self):
        for command in ("npm install", "pip install x", "python -m pip install x", "git clone https://example.com/a.git", "git push", "curl https://example.com", "cmd /c npm ci", "echo a; & 'npm.cmd' install",
                        "powershell -Command \"iwr https://example.com -OutFile a.zip\"", "ssh me@example.com", "winget install x", "dotnet restore", "curl http://localhost:3000 https://example.com/x"):
            with self.subTest(command): self.assertTrue(commands.online(command, "powershell"))
        for command in ("npm test", "python a.py", "git commit -m 'pip install x'", "echo 'npm install'", "curl http://localhost:3000/api", "Invoke-WebRequest http://127.0.0.1:8080", "Select-String -Pattern 'git clone' note.txt", "dotnet build", "git status"):
            with self.subTest(command): self.assertIsNone(commands.online(command, "powershell"))

    def test_it_goes_to_the_workstation_unless_the_owner_wants_it(self):
        grants.set_host_requests(self.project, True); seen = []
        with patch.object(review, "confirm", lambda title, detail, text, offer=None: seen.append(text) and False):
            with self.assertRaisesRegex(f.access.Refusal, "固定出口.*workstation_run"): ps.dispatch("run", project="甲", execution="host", command="npm install")
            self.assertEqual([], seen); job = ps.dispatch("run", project="甲", execution="host", command="npm install", pc_network=True)
            for _ in range(200):
                if seen and ps.dispatch("status", job_id=job["job_id"])["state"] == "declined": break
                time.sleep(.05)
        self.assertIn("这台电脑自己的网络和 DNS", seen[0]); self.assertEqual("declined", ps.dispatch("status", job_id=job["job_id"])["state"])


class FilesWithoutOriginal(Lab):
    def test_they_are_named_before_the_question(self):
        self.assertEqual([], changes.unkept(self.project))
        (self.project/"big.bin").write_bytes(b"0"*2000)
        (self.project/".env").write_text("A=1\n")
        os.link(self.project/"note.txt", self.root/"private/second name.txt")
        with patch.object(f.fmt, "MAX", 1000):
            self.assertEqual({"big.bin", ".env", "note.txt"}, set(changes.unkept(self.project)))
            earlier = changes.remember("甲", self.project)
        self.assertEqual({k for k, v in earlier.items() if changes.LARGE in v} if earlier else None, {"big.bin", ".env", "note.txt"})
        with patch.object(changes, "FILES", 2):
            self.assertIsNone(changes.unkept(self.project))

    def ask(self, info, command="Remove-Item note.txt", answer=True):
        seen = []
        def confirm(title, detail, text, offer=None):
            seen.append(SimpleNamespace(title=title, detail=detail, text=text, offer=offer))
            return answer
        info = dict(project="甲", project_ref=grants.record(self.project).stem, shell="powershell", timeout_sec=30, **info)
        with patch.object(review, "confirm", confirm):
            result = ps._confirm_host(info, self.project, command)
        return result, seen, info

    def test_the_question_says_what_cannot_be_undone(self):
        _, (one,), _ = self.ask(dict(keeps_originals=True))
        self.assertIn("可以在审阅窗口撤销", one.detail)
        self.assertNotIn("注意", one.detail)
        _, (one,), _ = self.ask(dict(keeps_originals=True, no_copy=["big.bin", ".env", "a", "b", "c"], no_copy_count=12))
        for part in ("12 个文件", "big.bin", ".env", " 等", "不能撤销"):
            self.assertIn(part, one.detail)
        _, (one,), _ = self.ask(dict(keeps_originals=False))
        self.assertIn("无法一键撤销", one.detail)

    def test_two_hours_only_after_the_box_and_only_for_ordinary_work(self):
        plain = "python app.py"
        result, (one,), info = self.ask(dict(keeps_originals=True), plain)
        self.assertTrue(result and one.offer)
        self.assertEqual("", records.trusted(info["project_ref"]))  # approved once, box not ticked
        one.offer[1]()
        self.assertRegex(records.trusted(info["project_ref"]), r"^\d\d:\d\d$")
        result, seen, info = self.ask(dict(keeps_originals=True), plain)
        self.assertEqual((True, [], "standing"), (result, seen, info["approval"]))
        for more, command in ((dict(keeps_originals=True), "Remove-Item note.txt"), (dict(keeps_originals=False), plain), (dict(keeps_originals=True, no_copy=["big.bin"], no_copy_count=1), plain)):
            with self.subTest(command, **more):
                result, (one,), _ = self.ask(more, command, False)
                self.assertFalse(result)
                self.assertIsNone(one.offer)
        records.distrust("甲")
        self.assertEqual(1, len(self.ask(dict(keeps_originals=True), plain)[1]))

    def test_it_ends_by_itself_and_belongs_to_this_folder_only(self):
        ref = grants.record(self.project).stem
        records.trust(ref, "甲")
        file = self.base/"access/standing.json"
        now = time.time()
        for ahead, expected in ((records.STANDING+1, False), (records.STANDING-60, True), (-60, False)):
            with patch.object(records.time, "time", return_value=now+ahead):
                self.assertEqual(expected, bool(records.trusted(ref)))
        doc = json.loads(file.read_text("utf8"))
        doc["projects"][ref]["until"] = now+99999  # nobody gets longer than two hours, whatever the file says
        file.write_text(json.dumps(doc), "utf8")
        self.assertEqual("", records.trusted(ref))
        file.write_text("{", "utf8")
        self.assertEqual("", records.trusted(ref))
        records.trust(ref, "甲")
        self.project.rename(self.projects/"旧")
        self.project.mkdir()
        self.assertEqual("", records.trusted(grants.record(self.project).stem))

    def test_taking_back_local_commands_takes_this_back_too(self):
        grants.create_project("乙")
        root = self.projects/"乙"
        grants.set_host_requests(root, True)
        ref = grants.record(root).stem
        records.trust(ref, "乙")
        grants.set_host_requests(root, False)
        self.assertEqual("", records.trusted(ref))


class Answer(unittest.TestCase):
    def setUp(self):
        self.enterContext(patch.object(review, "DIALOG", Path(review.__file__)))
        self.enterContext(patch.object(review, "EXPECTED", f.digest(Path(review.__file__).read_bytes()).upper()))

    def reply(self, tail, offer, code=0):
        calls = []
        def run(args, **kw):
            lines = kw["input"].splitlines()
            self.assertEqual(5 if offer else 4, len(lines))
            return SimpleNamespace(returncode=code, stdout=lines[0]+tail)
        with patch.object(review.subprocess, "run", side_effect=run):
            return review.confirm("a", "b", "c", ("两小时", lambda: calls.append(1)) if offer else None), calls

    def test_the_box_counts_only_when_it_was_offered_and_approved(self):
        self.assertEqual((True, []), self.reply(b"", True))
        self.assertEqual((True, [1]), self.reply(b"+", True))
        self.assertEqual((False, []), self.reply(b"+", False))
        self.assertEqual((False, []), self.reply(b"+", True, 1))
        self.assertEqual((False, []), self.reply(b"++", True))


class Question(Lab):
    """The real window with its real Main. It runs on a desktop of its own, so nothing appears on the screen."""

    def test_box_and_buttons_of_the_real_window(self):
        folder = Path(self.enterContext(tempfile.TemporaryDirectory(ignore_cleanup_errors=True)))
        exe, keep = folder/"Ask.exe", os.environ.get("CVM_SHOTS")
        csc = Path(os.environ["SystemRoot"])/"Microsoft.NET/Framework64/v4.0.30319/csc.exe"
        made = subprocess.run([str(csc), "/nologo", "/warnaserror+", "/codepage:65001", "/platform:x64", "/target:winexe", "/main:ClaudeVM.AskFixture", "/reference:System.Windows.Forms.dll",
                               "/reference:System.Drawing.dll", f"/out:{exe}", str(BRIDGE/"dev/Review.cs"), str(ROOT/"test_native/AskFixture.cs")], capture_output=True, creationflags=subprocess.CREATE_NO_WINDOW)
        self.assertEqual(0, made.returncode, made.stdout.decode("utf8", "replace"))
        challenge = b"a1"*24
        ASKED = []
        with patch.object(review, "confirm", lambda *a: ASKED.append(SimpleNamespace(offer=a[3], rows=a[:3]))), patch.object(records, "trusted", return_value=""):
            ps._confirm_host(dict(project="甲", project_ref="x", shell="cmd", timeout_sec=1, keeps_originals=True), folder, "echo 1")
            ps._confirm_host(dict(project="甲", project_ref="x", shell="cmd", timeout_sec=1, keeps_originals=True, pc_network=True), folder, "npm install")
        self.assertIn("自己的网络和 DNS", ASKED[1].rows[2]); self.assertRegex(grants.WORK, "工作机.*联网.*固定出口")
        rows = ("在 Windows 本机运行", "任务  整理报价\n当前 Windows 用户权限，能改动其他目录并使用本机网络。本机流量不受虚拟机出口保护。\n解释器  powershell      超时  300 秒      仅限这一次\n"
                "运行前会保存原版，改动可以在审阅窗口撤销。", "工作目录    D:\\资料\\报价\n\npython 整理.py --月份 12",
                ASKED[0].offer[0])
        import base64
        lines = [base64.b64encode(r.encode()) for r in rows]
        def press(name, box, button, fields):
            shot = [str(Path(keep)/f"本机命令确认-{name}.png")] if keep else []
            return subprocess.Popen([str(exe), box, button, *shot], stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.PIPE, creationflags=subprocess.CREATE_NO_WINDOW), b"\n".join([challenge, *fields])+b"\n"
        # Exercise the real standard-mode first write, including the parent's identity.
        parent = self.root/"报表 2026"
        parent.mkdir()
        spot = parent/"新的"
        with patch.dict(os.environ, CVM_STRICT="0"), patch.dict(f._mode, clear=True), patch.dict(places._cards, clear=True), \
                patch.object(review, "confirm", lambda *a: ASKED.append(a)), patch.object(records, "note"):
            with self.assertRaisesRegex(access.Refusal, "机主没有同意"):
                places.need(spot/"汇总.xlsx", make=True)
        self.assertEqual(len(ASKED), 3)
        self.assertIn(str(spot), ASKED[2][1])
        self.assertFalse(spot.exists())
        started = [press("勾选", "tick", "yes", lines), press("只这一次", "leave", "yes", lines), press("拒绝", "tick", "no", lines), press("没有选项", "leave", "yes", lines[:3])]
        coded = lambda *rows: [base64.b64encode(r.encode()) for r in rows]
        started += [press("自主工作", "tick", "yes", coded("允许 Claude 在这个项目里自主工作？", "项目  我的 网站\n位置  D:\\资料\\我的 网站", grants.WORK, grants.EVERY)), press("用电脑的网络", "leave", "no", coded(*ASKED[1].rows))]
        started += [press("文件夹", "leave", "no", coded(*ASKED[2][:3], ASKED[2][3][0]))]
        for (_, text) in started:
            self.assertNotIn(b"\r", text)
        for (process, text) in started:
            process.stdin.write(text)
            process.stdin.close()
            process.stdin = None
        told = [p.communicate(timeout=30) for p, _ in started]
        answers = [(out, p.returncode) for (out, _), (p, _) in zip(told, started)]
        self.assertEqual([(challenge+b"+", 0), (challenge, 0), (b"", 1), (challenge, 0), (challenge+b"+", 0), (b"", 1), (b"", 1)], answers, [err.decode("utf8", "replace") for _, err in told])
        for wrong in (lines[:2], [*lines, lines[0]], [*lines[:3], b""]):
            done = subprocess.run([str(exe), "leave", "yes"], input=b"\n".join([challenge, *wrong])+b"\n", capture_output=True, timeout=30, creationflags=subprocess.CREATE_NO_WINDOW)
            self.assertEqual((2, b""), (done.returncode, done.stdout))


if __name__ == "__main__":
    unittest.main()
