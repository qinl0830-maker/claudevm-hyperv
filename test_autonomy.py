"""Working without a question for each step: one permission for a project, commands that Windows keeps inside it, several files
at once, and the way back. Real processes, real permissions, real files in a throw-away folder. Only the answer of the owner is given
by the test."""
import base64, hashlib, json, os, shutil, socket, subprocess, sys, threading, time, unittest, zlib
from unittest.mock import patch
import test_collab
from test_collab import Base, f, grants, places, ps
import enclosed, offline, together
from dev import review

SAID = "允许 Claude 在这个项目里自主工作？"


class Work(Base):
    def setUp(self):
        super().setUp()
        self.p = self.projects/"项目"; self.p.mkdir(); self.asked = []
        self.answer = lambda title, detail, text, offer: True
        def confirm(title, detail, text, offer=None, *more):
            self.asked.append((title, detail)); return self.answer(title, detail, text, offer)
        self.enterContext(patch.object(review, "confirm", confirm))
        for name in ("_work_asked",): self.enterContext(patch.dict(getattr(grants, name), clear=True))
        self.enterContext(patch.object(ps.jobs, "memory", lambda: (16 << 30, 8 << 30)))
        self.addCleanup(self.calm)

    def kinds(self, project): return {n.replace("\\", "/"): k for n, k in super().kinds(project).items()}

    def calm(self):
        for job in list(ps._host):
            try: ps.dispatch("cancel", job_id=job)
            except ValueError: pass
        end = time.monotonic()+10
        while ps._host and time.monotonic() < end: time.sleep(.05)
        for ref in list(offline._book()): offline.take_back(ref)

    def run_(self, text, project="项目", shell="powershell", **more):
        return self.call("project_command", **{**dict(action="run", project=project, execution="offline", shell=shell, command=text, timeout_sec=60, queue=True), **more})

    def do(self, text, **more): return self.finish(self.run_(text, **more))

    def refused(self, code, name, **args):
        with self.assertRaises(f.access.Refusal) as caught: self.call(name, **args)
        self.assertEqual(code, caught.exception.code, caught.exception); return caught.exception

    def later(self, check):
        end = time.monotonic()+10
        while not check(): self.assertLess(time.monotonic(), end); time.sleep(.02)


class SharedQuestion(Work):
    """Separate request threads, one project identity. The Windows answer is scripted."""

    def together(self, permit):
        from concurrent.futures import ThreadPoolExecutor
        self.answer = lambda *args: permit
        start = threading.Barrier(8, timeout=12)
        def ask(_):
            start.wait()
            return grants.ask_work(self.p, commands=True)
        with ThreadPoolExecutor(8) as pool:
            self.assertEqual([permit] * 8, list(pool.map(ask, range(8))))
        self.assertEqual(1, len(self.asked))
        self.assertEqual(permit, grants.may_run(self.p))

    def test_allow_once_for_eight_sessions(self):
        self.together(True)

    def test_decline_once_for_eight_sessions(self):
        self.together(False)
        self.assertFalse(grants.ask_work(self.p))
        self.assertEqual(1, len(self.asked))
        key = grants.record(self.p).stem
        grants._work_asked[key] = ("declined", time.time() - 3601)
        self.answer = lambda *args: True
        self.assertTrue(grants.ask_work(self.p, commands=True))
        self.assertEqual(2, len(self.asked))

    def test_command_respects_declined_file_question(self):
        self.answer = lambda *args: False
        with self.assertRaises(ValueError):
            grants.need_work(self.p)
        self.later(lambda: grants._work_asked.get(grants.record(self.p).stem, ("",))[0] == "declined")
        self.assertEqual("declined", self.do("Set-Content held.txt x")["state"])
        self.assertEqual(1, len(self.asked))
        self.assertFalse((self.p/"held.txt").exists())

    def test_answers_do_not_follow_replacements(self):
        def answer(title, detail, text, offer):
            self.p.rename(self.projects/"原项目")
            self.p.mkdir()
            if offer:
                offer[1]()
            return True
        self.answer = answer
        self.assertFalse(grants.ask_work(self.p, commands=True))
        self.assertFalse(grants.may_run(self.p))
        self.assertFalse(grants.every_project())

    def test_closed_in_consent_cannot_turn_into_host_consent(self):
        with patch.object(f.access, "strict", return_value=True) as mode:
            def switch(title, detail, text, offer):
                mode.return_value = False
                return True
            self.answer = switch
            self.assertFalse(grants.ask_work(self.p, commands=True))
            self.assertFalse(grants.may_run(self.p))

    def test_stricter_approval_requires_one_new_answer_in_standard_mode(self):
        with patch.object(f.access, "strict", return_value=True):
            self.assertTrue(grants.ask_work(self.p, commands=True))
        with patch.object(f.access, "strict", return_value=False):
            self.assertFalse(grants.may_run(self.p))
            self.assertTrue(grants.ask_work(self.p, commands=True))
            self.assertTrue(grants.ask_work(self.p, commands=True))
        self.assertEqual(2, len(self.asked))

    def test_refusal_is_scoped_and_owner_can_override(self):
        self.answer = lambda *args: False
        self.assertFalse(grants.ask_work(self.p))
        other = self.projects/"其他目录"
        other.mkdir()
        self.answer = lambda *args: True
        self.assertTrue(grants.ask_work(other))
        self.assertFalse(grants.ask_work(self.p))
        grants.set_autonomous(self.p, True)
        self.assertTrue(grants.ask_work(self.p))
        self.assertEqual(2, len(self.asked))


class Permission(Work):
    def test_one_question_for_a_project(self):
        (self.p/"a.txt").write_text("1"); steps = [dict(do="move", path="项目/a.txt", to="项目/b.txt")]
        self.refused("needs-work", "organize_files", steps=steps); self.later(lambda: grants.autonomous(self.p))
        self.assertEqual("b.txt", (self.call("organize_files", steps=steps), next(self.p.iterdir()).name)[1])
        self.assertEqual("completed", self.do("Set-Content c.txt x")["state"]); (self.p/"子").mkdir()
        self.assertEqual("completed", self.do("Set-Content d.txt x", cwd="子")["state"]); self.assertEqual([SAID], [t for t, _ in self.asked]); self.assertIn("项目", self.asked[0][1])

    def test_a_command_waits_for_the_answer(self):
        go = threading.Event(); self.answer = lambda *a: go.wait(20)
        job = self.run_("Set-Content a.txt x"); self.later(lambda: self.call("project_command", action="status", job_id=job["job_id"])["state"] == "awaiting_approval")
        self.assertFalse((self.p/"a.txt").exists()); go.set(); self.assertEqual("completed", self.finish(job)["state"]); self.assertTrue((self.p/"a.txt").exists())

    def test_no_means_no(self):
        (self.p/"a.txt").write_text("1"); self.answer = lambda *a: False; step = dict(steps=[dict(do="delete", path="项目/a.txt")])
        self.refused("needs-work", "organize_files", **step); self.later(lambda: self.asked and grants._work_asked.get(grants.record(self.p).stem, ("",))[0] == "declined")
        self.assertIn("没有同意", str(self.refused("needs-work", "organize_files", **step))); self.assertEqual(1, len(self.asked)); self.assertTrue((self.p/"a.txt").exists())
        self.assertEqual("declined", self.do("Set-Content b.txt x")["state"]); self.assertFalse((self.p/"b.txt").exists())

    def test_later_projects_belong_to_it(self):
        self.answer = lambda title, detail, text, offer: offer[1]() or True
        self.assertEqual("completed", self.do("Set-Content a.txt 1")["state"]); self.call("create_directory", path="第二个")
        self.assertEqual("completed", self.do("Set-Content a.txt 1", project="第二个")["state"]); self.assertEqual(1, len(self.asked))
        far = self.folder("合同"); places.add(str(far)); self.assertFalse(grants.autonomous(far)); self.assertFalse(grants.autonomous(self.outside))
        grants.set_autonomous(self.projects/"第二个", False); self.assertFalse(grants.autonomous(self.projects/"第二个")); self.assertTrue(grants.autonomous(self.p))
        grants.set_every_project(False); (self.projects/"三").mkdir(); self.assertFalse(grants.autonomous(self.projects/"三")); self.assertTrue(grants.autonomous(self.p))

    def test_taking_it_back_removes_every_key(self):
        (self.p/"a.txt").write_text("1"); (self.p/".env").write_text("K=1"); (self.p/"子").mkdir(); names = [self.p, self.p/"a.txt", self.p/".env", self.p/"子"]
        before = [enclosed.rights(x) for x in names]; grants.set_autonomous(self.p, True); self.do("Get-Content a.txt"); self.do("Set-Content n.txt 1", cwd="子")
        self.assertNotEqual(before, [enclosed.rights(x) for x in names]); grants.set_autonomous(self.p, False)
        left = [enclosed.rights(x) for x in names]; self.assertFalse(any("S-1-15-2" in x for x in left), left); self.assertEqual(enclosed._entries(before[2]), enclosed._entries(left[2])); self.assertEqual({}, offline._book())

    def test_review_first_stays(self):
        (self.p/"a.txt").write_text("1"); grants.set_autonomous(self.p, True)
        with patch.object(grants, "review_only", lambda root: True):
            self.assertFalse(grants.autonomous(self.p))
            with self.assertRaisesRegex(ValueError, "先审阅"): self.run_("Set-Content a.txt 2")
            with self.assertRaisesRegex(ValueError, "先审阅"): self.call("organize_files", steps=[dict(do="delete", path="项目/a.txt")])
        self.assertEqual("1", (self.p/"a.txt").read_text())


class Inside(Work):
    """What Windows itself keeps such a command from doing."""
    def setUp(self): super().setUp(); grants.set_autonomous(self.p, True)

    def test_edit_build_run_undo(self):
        (self.p/"main.cs").write_text("class P{static int Main(){System.Console.WriteLine(\"你好\");return 0;}}", "utf8"); (self.p/"旧.txt").write_text("原")
        row = self.do("$csc=Join-Path $env:SystemRoot 'Microsoft.NET\\Framework64\\v4.0.30319\\csc.exe'; & $csc /nologo /utf8output /out:out.exe main.cs; if($LASTEXITCODE){exit 1}; .\\out.exe | Out-Null; Rename-Item 旧.txt 新.txt; exit $LASTEXITCODE")
        self.assertEqual(("completed", 0), (row["state"], row["exit_code"]), row); self.assertIn("没有网络", row["where"]); self.assertEqual([], self.asked)
        self.assertEqual(0, subprocess.run([str(self.p/"out.exe")], capture_output=True).returncode); self.assertEqual({"out.exe": "Added", "旧.txt": "Deleted", "新.txt": "Added"}, self.kinds("项目"))
        self.review("项目", "undo", "*"); self.assertEqual(["main.cs", "旧.txt"], sorted(p.name for p in self.p.iterdir()))

    def completed_probe(self, text):
        # A denied Windows TCP connect can take more than 20 s without an adapter.
        # Let the command's own 60 s limit expire first. A timeout is never evidence of denial.
        row = self.finish(self.run_(text, timeout_sec=60), wait=70)
        self.assertEqual(("completed", 0), (row["state"], row["exit_code"]), row)
        self.assertIn("没有网络", row["where"])
        return row["stdout"].strip()

    def test_no_network(self):
        self.assertTrue(f.strict())
        server = socket.create_server(("127.0.0.1", 0))
        self.addCleanup(server.close)
        port = server.getsockname()[1]
        answer = self.completed_probe(f"$c=New-Object Net.Sockets.TcpClient; try {{ $c.Connect('127.0.0.1',{port}); 'open' }} catch {{ 'closed' }} finally {{ $c.Dispose() }}")
        self.assertEqual("closed", answer)

    @unittest.skipUnless(os.environ.get("CVM_OFFLINE_PROBES") == "1", "needs a disconnected Windows lab with no uplink")
    def test_external_denial_in_disconnected_lab(self):
        # Keep the original negative probe in a machine without a physical link or a default route.
        self.assertTrue(f.strict())
        check = "$ErrorActionPreference='Stop'; if (@(Get-NetAdapter -Physical|Where-Object Status -eq 'Up').Count -or @(Get-NetRoute|Where-Object DestinationPrefix -match '/0$').Count) {exit 1}"
        subprocess.run(["powershell.exe", "-NoProfile", "-NonInteractive", "-Command", check],
                       creationflags=subprocess.CREATE_NO_WINDOW, timeout=30, check=True)
        server = socket.create_server(("127.0.0.1", 0)); self.addCleanup(server.close); server.settimeout(3); port = server.getsockname()[1]
        answer = self.completed_probe(f"$ok=0; foreach($t in @('127.0.0.1',{port}),@('1.1.1.1',443)) {{ $c=New-Object Net.Sockets.TcpClient; try {{ $c.Connect($t[0],$t[1]); $ok++ }} catch {{}} }}; try {{ [Net.Dns]::GetHostAddresses('example.com')|Out-Null; $ok++ }} catch {{}}; \"open $ok\"")
        self.assertEqual("open 0", answer)

    def test_other_places_stay_closed(self):
        (self.projects/"别的").mkdir(); (self.projects/"别的/x.txt").write_text("private"); (self.outside/"y.txt").write_text("private")
        paths = [self.projects/"别的/x.txt", self.outside/"y.txt", self.base/"access/records.json", self.projects/"别的"/"new.txt"]
        for path in paths:
            text = str(path).replace("'", "''"); row = self.do(f"try {{ [IO.File]::ReadAllText('{text}') }} catch {{ 'closed' }}; try {{ [IO.File]::WriteAllText('{text}','x'); 'written' }} catch {{ 'closed' }}")
            with self.subTest(path=path.name): self.assertEqual(["closed", "closed"], row["stdout"].split(), row)
        self.assertEqual("private", paths[0].read_text()); home = self.do("(Test-Path (Join-Path $env:SystemDrive\\Users $env:USERNAME)); try { Get-ChildItem C:\\Users -ErrorAction Stop | Out-Null; 'listed' } catch { 'closed' }"); self.assertNotIn("listed", home["stdout"])

    def test_keys_stay_closed(self):
        (self.p/".env").write_text("TOKEN=abc"); (self.p/"config").mkdir(); (self.p/"config/id_rsa").write_text("private"); (self.p/"passwords.py").write_bytes(b"password = input()\n")
        row = self.do("foreach($n in '.env','config\\id_rsa','passwords.py') { try { \"$n \" + [IO.File]::ReadAllText((Join-Path $env:PROJECT_ROOT $n)).Length } catch { \"$n closed\" } }")
        self.assertEqual([".env closed", "config\\id_rsa closed", "passwords.py 19"], row["stdout"].split("\r\n")[:3] if "\r\n" in row["stdout"] else row["stdout"].split("\n")[:3], row)
        self.assertEqual("TOKEN=abc", (self.p/".env").read_text()); os.replace(self.p/"config/id_rsa", self.p/"plan.txt"); self.assertIn("private", self.do("Get-Content plan.txt")["stdout"])
        shutil.copy(self.p/"plan.txt", self.p/"new_id_rsa"); (self.p/"id_ed25519").write_text("private"); self.assertNotIn("private", self.do("try{[IO.File]::ReadAllText((Join-Path $env:PROJECT_ROOT id_ed25519))}catch{'closed'}")["stdout"])

    def test_a_password_in_the_output_is_covered(self):
        key = "sk-" + "ant-" + "api03-" + "Zx9Qw7Er5Ty3Ui1Op0As8Df6Gh4Jk2LmNbVcXz"; (self.p/"log.txt").write_text("start\n" + "x"*16370 + "\nkey " + key + "\nend\n")
        job = self.run_("[Console]::Out.Write([IO.File]::ReadAllText((Join-Path $env:PROJECT_ROOT log.txt)))"); row = self.finish(job); text, at = "", 0
        while at is not None: row = self.call("project_command", action="status", job_id=job["job_id"], stdout_offset=at); text += row["stdout"]; at = row["stdout_next_offset"]
        self.assertTrue(text.startswith("start") and text.rstrip().endswith("end")); self.assertNotIn(key[12:], text); self.assertEqual(1, text.count(f.access.HIDDEN)); self.assertEqual(16370, text.count("x"))

    def test_only_reading_is_enforced(self):
        (self.p/"a.txt").write_text("1"); row = self.do("Get-Content a.txt; try { [IO.File]::WriteAllText((Join-Path $env:PROJECT_ROOT a.txt),'2'); 'written' } catch { 'closed' }", reads_only=True)
        self.assertEqual(["1", "closed"], row["stdout"].split()); self.assertEqual("1", (self.p/"a.txt").read_text())
        (self.p/"子").mkdir(); row = self.do("try { [IO.File]::WriteAllText((Join-Path $env:PROJECT_ROOT a.txt),'2'); 'written' } catch { 'closed' }; Set-Content in.txt 1; Get-Content ..\\a.txt", cwd="子")
        self.assertEqual(["closed", "1"], row["stdout"].split(), row); self.assertEqual({"子/in.txt": "Added"}, self.kinds("项目"))

    def test_git(self):
        if not shutil.which("git"): self.skipTest("no git")
        # Git for Windows opens NUL read/write at startup, even for --version.
        # Some Windows Server images deny that device to AppContainers. Verify
        # the independent OS denial AND Git's refusal before reporting that
        # unavailable prerequisite. Never skip this test on desktop Windows.
        if sys.getwindowsversion().product_type != 1:
            device = self.do("cmd.exe /d /c 'echo READY >nul'; exit $LASTEXITCODE")
            if device["state"] == "failed" and device["exit_code"] == 1:
                self.assertIn("access is denied", device["stderr"].lower(), device)
                denied = self.do("git --version; exit $LASTEXITCODE")
                self.assertEqual(("offline", "failed", 128), (denied["execution"], denied["state"], denied["exit_code"]), denied)
                self.assertIn("could not open '/dev/null' for reading and writing: Permission denied", denied["stderr"], denied)
                self.assertFalse((self.p/".git").exists())
                self.assertEqual([], self.asked)
                self.skipTest("Windows Server denied NUL in AppContainer; git --version failed closed, no host fallback")
        (self.p/"a.txt").write_text("1\n"); row = self.do("git init -q; git add -A; git commit -qm 一; git branch b; git log --oneline --all | Measure-Object -Line | ForEach-Object Lines; git status --short")
        self.assertEqual(("completed", "1"), (row["state"], row["stdout"].strip()), row); (self.p/"a.txt").write_text("2\n")
        self.assertIn("a.txt", self.do("git status --short")["stdout"]); self.assertIn("2", self.do("git commit -qam 二; git rev-list --count HEAD")["stdout"])

    def test_a_link_leads_nowhere(self):
        (self.outside/"y.txt").write_text("private"); before = enclosed.rights(self.outside/"y.txt")
        if subprocess.run(["cmd", "/c", "mklink", "/J", str(self.p/"link"), str(self.outside)], capture_output=True).returncode: self.skipTest("no junctions")
        self.addCleanup(lambda: os.path.lexists(self.p/"link") and os.rmdir(self.p/"link"))
        row = self.do("try { [IO.File]::ReadAllText((Join-Path $env:PROJECT_ROOT 'link\\y.txt')) } catch { 'closed' }"); self.assertNotIn("private", row["stdout"], row); self.assertEqual(before, enclosed.rights(self.outside/"y.txt"))

    def test_stopped_with_everything_it_started(self):
        job = self.run_("Start-Process ping -ArgumentList '-n','40','127.0.0.1' -NoNewWindow; Set-Content a.txt 1; Start-Sleep 40"); self.later(lambda: (self.p/"a.txt").exists())
        self.call("project_command", action="cancel", job_id=job["job_id"]); row = self.finish(job); self.assertEqual("cancelled", row["state"], row); self.assertEqual({"a.txt": "Added"}, self.kinds("项目"))
        row = self.do("Start-Process ping -ArgumentList '-n','40','127.0.0.1' -NoNewWindow; 'done'"); self.assertEqual(("completed", ""), (row["state"], row["stderr"])); self.assertLess(row["elapsed_sec"], 20)

    def test_too_many_files(self):
        (self.p/"a.txt").write_text("1")
        with patch.object(ps.changes if hasattr(ps, "changes") else sys.modules["changes"], "WIDE", (0, 1, 5)): row = self.do("Set-Content a.txt 2")
        self.assertEqual("error", row["state"], row); self.assertIn("子文件夹", json.dumps(row, ensure_ascii=False)); self.assertEqual("1", (self.p/"a.txt").read_text())


class SideBySide(Work):
    def setUp(self): super().setUp(); grants.set_autonomous(self.p, True)

    def test_reading_while_something_is_built(self):
        (self.p/"a.txt").write_text("内容"); (self.p/"甲").mkdir(); (self.p/"乙").mkdir(); wait = "Set-Content started 1; while(-not (Test-Path (Join-Path $env:PROJECT_ROOT go))) { Start-Sleep -Milliseconds 50 }"
        build = self.run_(wait, cwd="甲"); other = self.run_(wait, cwd="乙"); self.later(lambda: (self.p/"甲/started").exists() and (self.p/"乙/started").exists())
        same = self.run_("Set-Content later 1", cwd="甲"); whole = self.run_("Set-Content whole 1; Set-Content 甲/top 1"); self.assertEqual("completed", self.finish(whole)["state"])  # the top is no barrier, and none is in its way
        self.assertEqual({"甲/started": "Added", "乙/started": "Added", "甲/top": "Added", "whole": "Added"}, self.kinds("项目"))
        self.assertIn("内容", self.do("[Console]::OutputEncoding=[Text.Encoding]::UTF8; Get-Content a.txt -Encoding UTF8", reads_only=True)["stdout"]); self.assertEqual("内容", self.call("read_file", path="项目/a.txt")["text"]); self.assertTrue(self.call("search_files", query="a.txt", folder="项目")["matches"])
        row = self.call("project_command", action="status", job_id=same["job_id"]); self.assertEqual("queued", row["state"], row); self.assertIn("一个接一个", row["hint"])
        (self.p/"go").write_text("1"); rows = [self.finish(j) for j in (build, other, same)]; self.assertEqual(["completed"]*3, [r["state"] for r in rows]); self.assertTrue((self.p/"甲/later").exists() and (self.p/"whole").exists())
        self.review("项目", "undo", "*"); self.assertEqual(["a.txt", "go"], sorted(p.name for p in self.p.rglob("*") if p.is_file()))


class Files(Work):
    def setUp(self): super().setUp(); grants.set_autonomous(self.p, True)

    def test_move_delete_and_back(self):
        for n, t in (("a.txt", "一"), ("旧/b.txt", "二"), ("旧/深/c.txt", "三"), ("删.txt", "四")): (self.p/n).parent.mkdir(parents=True, exist_ok=True); (self.p/n).write_text(t, "utf8")
        (self.p/"旧/node_modules").mkdir(); (self.p/"旧/node_modules/m.js").write_text("m"); sha = self.call("read_file", path="项目/删.txt")["sha256"]
        row = self.call("organize_files", steps=[dict(do="move", path="项目/a.txt", to="项目/子/A.txt"), dict(do="move", path="项目/旧", to="项目/新"), dict(do="delete", path="项目/删.txt", expected=sha)]); self.assertEqual(4, row["files"], row)
        self.assertEqual(["子/A.txt", "新/b.txt", "新/node_modules/m.js", "新/深/c.txt"], sorted((p.relative_to(self.p).as_posix() for p in self.p.rglob("*") if p.is_file()), key=lambda x: ("子新".index(x[0]), x))); self.assertFalse((self.p/"旧").exists())
        self.assertEqual({"a.txt": "Deleted", "子/A.txt": "Added", "旧/b.txt": "Deleted", "新/b.txt": "Added", "旧/深/c.txt": "Deleted", "新/深/c.txt": "Added", "删.txt": "Deleted"}, self.kinds("项目"))
        self.assertEqual(4, self.call("restore_file", backup=row["backup"])["restored"]); self.assertEqual("一二三四", "".join((self.p/n).read_text("utf8") for n in ("a.txt", "旧/b.txt", "旧/深/c.txt", "删.txt")))

    def test_all_or_nothing(self):
        for n in "abc": (self.p/f"{n}.txt").write_text(n)
        self.refused("changed", "organize_files", steps=[dict(do="delete", path="项目/a.txt"), dict(do="delete", path="项目/b.txt", expected="0"*64)]); self.refused("taken", "organize_files", steps=[dict(do="move", path="项目/a.txt", to="项目/b.txt")])
        real, count = together._do, []
        def broken(step):
            count.append(1)
            if len(count) == 3: raise OSError("disk")
            return real(step)
        with patch.object(together, "_do", broken), self.assertRaises(OSError): self.call("organize_files", steps=[dict(do="delete", path=f"项目/{n}.txt") for n in "abc"])
        self.assertEqual("abc", "".join((self.p/f"{n}.txt").read_text() for n in "abc")); (self.p/".env").write_text("K=1")
        with self.assertRaises(ValueError): self.call("organize_files", steps=[dict(do="delete", path="项目/.env")])
        with self.assertRaises(ValueError): self.call("organize_files", steps=[dict(do="move", path="项目/a.txt", to="../x.txt")])
        with self.assertRaises(ValueError): self.call("organize_files", steps=[dict(do="delete", path="项目")])
        (self.p/"夹").mkdir(); (self.p/"夹/.env").write_text("K=1"); (self.p/"夹/x.txt").write_text("x"); self.refused("cannot-keep", "organize_files", steps=[dict(do="delete", path="项目/夹")]); self.assertTrue((self.p/"夹/x.txt").exists())

    def test_many_in_one_answer(self):
        for i in range(12): (self.p/f"{i}.py").write_text(f"password = read()  # {i}\n"*3)
        row = self.call("read_file", paths=[f"项目/{i}.py" for i in range(12)]+["项目/没有.py"]); self.assertEqual(13, len(row["files"])); self.assertIn("# 7", row["files"][7]["text"]); self.assertNotIn(f.access.HIDDEN, row["files"][7]["text"]); self.assertIn("error", row["files"][12])
        self.assertIn("next_paths", (lambda: [(self.p/f"g{i}.txt").write_text("行\n"*60000, "utf8") for i in range(30)] and self.call("read_file", paths=[f"项目/g{i}.txt" for i in range(30)]))())


class Copy(Work):
    """The steps the workstation uses for its copy of a project."""
    def setUp(self): super().setUp(); grants.set_autonomous(self.p, True)

    def ask(self, step, **more): return self.call("copy_file", step=step, **more)

    def tree(self): return json.loads(zlib.decompress(base64.b64decode(self.ask("tree", path="项目")["pack"])))

    def fetch(self, *names):
        reply = self.ask("many", path="项目", names=list(names)); body, at, out = base64.b64decode(reply["body"]), 0, {}
        for name, row in reply["files"].items(): out[name] = zlib.decompress(body[at:at+row["packed"]]); at += row["packed"]
        return reply, out

    def hand(self, rows, remove=(), order=None):
        """rows: (name, expected, data, masked)"""
        whole, ticket = b"".join(r[2] for r in rows), os.urandom(16).hex(); sha = lambda d: hashlib.sha256(d).hexdigest(); at, changes = 0, []
        if whole: self.ask("part", ticket=ticket, offset=0, data=base64.b64encode(whole).decode())
        for name, expected, data, masked in rows: changes.append(dict(path=name, expected=expected, sha256=sha(data), size=len(data), ticket=0, offset=at, masked=masked)); at += len(data)
        return self.ask("apply", order=order or os.urandom(16).hex(), path="项目", tickets=[dict(id=ticket, sha256=sha(whole), size=len(whole))] if whole else [], changes=changes, remove=[dict(path=n, expected=e) for n, e in remove])

    def test_there_and_back(self):
        secret = "DB_PASSWORD = 'Zq8vR2mK9xT4wL7p'\nx = 1\n"; (self.p/"a.py").write_text("一\n", "utf8"); (self.p/"c.py").write_text(secret); (self.p/".env").write_text("K=1"); (self.p/"b.txt").write_text("b"); (self.p/"空").write_text("")
        tree = self.tree(); self.assertEqual({"a.py", "c.py", "b.txt", "空"}, set(tree["files"])); self.assertEqual([".env"], [n for n, _ in tree["left"]]); reply, data = self.fetch(*tree["files"])
        self.assertTrue(reply["files"]["c.py"]["masked"]); self.assertNotIn(b"Zq8v", data["c.py"]); sha = {n: r["sha"] for n, r in tree["files"].items()}; order = os.urandom(16).hex()
        rows = [("a.py", sha["a.py"], "二\n".encode(), False), ("c.py", sha["c.py"], data["c.py"].replace(b"x = 1", b"x = 2"), True), ("新/n.py", "new", b"n", False), ("空2", "new", b"", False)]
        done = self.hand(rows, [("b.txt", sha["b.txt"])], order); self.assertEqual((4, True), (len(done["files"]), done["removed"]), done); self.assertEqual(secret.replace("x = 1", "x = 2"), (self.p/"c.py").read_text()); self.assertFalse((self.p/"b.txt").exists())
        self.assertEqual(done["files"]["c.py"], self.tree()["files"]["c.py"]["sha"]); self.assertEqual(done, self.ask("apply", order=order, path="项目", tickets=[], changes=[], remove=[])); self.assertEqual({"a.py": "Modified", "c.py": "Modified", "新/n.py": "Added", "空2": "Added", "b.txt": "Deleted"}, self.kinds("项目"))
        self.call("restore_file", backup=done["backup"]); self.assertEqual((secret, "b", "一\n"), ((self.p/"c.py").read_text(), (self.p/"b.txt").read_text(), (self.p/"a.py").read_text("utf8"))); self.assertFalse((self.p/"新/n.py").exists())

    def test_one_bad_file_stops_all(self):
        (self.p/"a.py").write_text("1"); (self.p/"c.py").write_text("DB_PASSWORD = 'Zq8vR2mK9xT4wL7p'\n"); sha = {n: r["sha"] for n, r in self.tree()["files"].items()}
        (self.p/".env").write_text("K=1")
        for row, key in ((("c.py", sha["c.py"], b"DB_PASSWORD = 'x'\n", True), "refused"), (("c.py", "0"*64, b"y", False), "state"), (("x.exe", "new", b"MZ", False), "refused"), (("../x.py", "new", b"1", False), "refused"), ((".env", "new", b"K=2", False), "refused")):
            with self.subTest(row=row[0]): self.assertIn(key, self.hand([("a.py", sha["a.py"], b"2", False), row])); self.assertEqual("1", (self.p/"a.py").read_text())
        self.assertFalse((self.projects/"x.py").exists()); self.assertEqual("K=1", (self.p/".env").read_text()); (self.p/".env").unlink()
        done = self.hand([(".env", "new", b"K=2", False)]); self.assertEqual("K=2", (self.p/".env").read_text()); self.assertIn(".env", self.tree()["files"]); self.call("restore_file", backup=done["backup"]); self.assertFalse((self.p/".env").exists())

    def test_without_the_permission_nothing_is_removed(self):
        (self.p/"a.py").write_text("1"); sha = self.tree()["files"]["a.py"]["sha"]; grants.set_autonomous(self.p, False); self.assertFalse(self.hand([], [("a.py", sha)])["removed"]); self.assertTrue((self.p/"a.py").exists())

    def test_a_change_in_the_same_moment_is_seen(self):
        (self.p/"a.py").write_text("1"); one = self.tree()["files"]["a.py"]["sha"]; at = (self.p/"a.py").stat().st_mtime_ns; (self.p/"a.py").write_text("2"); os.utime(self.p/"a.py", ns=(at, at)); self.assertNotEqual(one, self.tree()["files"]["a.py"]["sha"])


if __name__ == "__main__": unittest.main()
