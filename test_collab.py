"""Added folders, the record of every change, undo, and work side by side. Real files, locks, processes and pipes.

The review engine is the compiled C# one: set CVM_REVIEW to StoreFixture.exe from compile_check.py.
"""
import json, os, subprocess, sys, tempfile, threading, time, unittest
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from unittest.mock import patch
ROOT = Path(__file__).resolve().parent
HF = next((ROOT/"src").rglob("relay.py")).parent
sys.path[:0] = [str(HF), str(ROOT/"test_native")]
import files as f
import changes, grants, places, project_shell as ps, review_batches as rb
FIXTURE = os.environ.get("CVM_REVIEW", "")


class Base(unittest.TestCase):
    def setUp(self):
        # Existing contracts are strict. OpenWork selects the standard policy explicitly.
        self.enterContext(patch.dict(os.environ, CVM_STRICT="1"))
        self.root = Path(self.enterContext(tempfile.TemporaryDirectory(dir=ROOT)))
        self.base, self.projects, self.outside = self.root/"inst/Bridge", self.root/"Projects", self.root/"我的文档"
        for d in (self.base, self.projects, self.outside, self.root/"inst/vm"): d.mkdir(parents=True)
        for obj, name, value in ((f, "PROJECTS", self.projects), (f, "BASE", self.base), (f, "VM", self.root/"inst/vm"),
                                 (ps, "SHELL_DIR", self.base/"project-shell"), (ps, "JOBS_DIR", self.base/"jobs"), (ps, "TOOLS_DIR", self.base/"tools")):
            self.enterContext(patch.object(obj, name, value))
        places._seen.clear()

    def call(self, name, **args): return f.perform(self.base.parent, name, args)

    def folder(self, *parts):
        path = self.outside.joinpath(*parts); path.mkdir(parents=True); return path

    def review(self, project, verb="list", *names, code=0):
        if not FIXTURE: self.skipTest("CVM_REVIEW is not set")
        done = subprocess.run([FIXTURE, str(self.base/"changes"), str(self.base/"review-store"), project, verb, *map(str, names)], capture_output=True, timeout=60, creationflags=subprocess.CREATE_NO_WINDOW)
        self.assertEqual(code, done.returncode, done.stderr.decode("utf-8", "replace")); return json.loads(done.stdout) if done.stdout else None

    def kinds(self, project): return {c["path"]: c["kind"] for c in self.review(project)["changes"]}

    def command(self, project, text, **more):
        return self.call("project_command", action="run", project=project, execution="host", shell="cmd", command=text, timeout_sec=30, **more)

    def finish(self, job, *, wait=20):
        deadline = time.monotonic() + wait
        while True:
            row = self.call("project_command", action="status", job_id=job["job_id"])
            if row["state"] in ("completed", "failed", "error", "declined", "cancelled", "timed_out"): return row
            if time.monotonic() >= deadline: self.fail(row)
            time.sleep(0.05)


class Folders(Base):
    def test_use_a_folder_where_it_is(self):
        real = self.folder("客户", "合同 2026"); (real/"报价.md").write_text("单价 100", "utf-8")
        self.assertEqual("合同 2026", places.add(str(real)))
        info = self.call("read_file", path="合同 2026/报价.md"); self.assertEqual("单价 100", info["text"])
        self.call("write_file", path="合同 2026/报价.md", text="单价 120", expected=info["sha256"])
        self.call("create_directory", path="合同 2026/附件")
        self.assertEqual("单价 120", (real/"报价.md").read_text("utf-8")); self.assertTrue((real/"附件").is_dir())
        self.assertIn("合同 2026/报价.md", [m["path"] for m in self.call("search_files", query="报价")["matches"]])
        self.assertIn("合同 2026/报价.md", [m["path"] for m in self.call("search_files", query="120", content=True, folder="合同 2026")["matches"]])
        self.assertIn("合同 2026", self.call("project_command", action="projects")["projects"])
        self.assertNotIn(str(self.outside), json.dumps(self.call("project_command", action="projects"), ensure_ascii=False))
        back = [m for m in self.call("search_files", query="*")["matches"]]; self.assertIn("合同 2026", [m["path"] for m in back])
        places.remove("合同 2026"); self.assertTrue((real/"报价.md").is_file())
        with self.assertRaises((ValueError, OSError)): self.call("read_file", path="合同 2026/报价.md")

    def test_restore_older_version_of_added_folder(self):
        real = self.folder("资料"); (real/"a.txt").write_text("旧", "utf-8"); places.add(str(real))
        done = self.call("write_file", path="资料/a.txt", text="新", expected=self.call("read_file", path="资料/a.txt")["sha256"])
        self.call("restore_file", backup=done["backup"]); self.assertEqual("旧", (real/"a.txt").read_text("utf-8"))

    def test_places_that_are_refused(self):
        inner = self.folder("甲", "乙"); places.add(str(inner))
        home = Path(os.environ["USERPROFILE"])
        for path, reason in ((inner, "已经添加"), (inner.parent, "互相包含"), (Path(os.environ["SystemRoot"])/"System32", "系统"), (Path("C:/"), "整个磁盘"), (home, "账号"),
                             (home/"AppData", "账号"), (self.projects, "项目目录"), (self.root/"inst", "工作台自己"), (self.outside/"没有", "找不到")):
            with self.subTest(path=path), self.assertRaisesRegex(ValueError, reason): places.add(str(path))
        with self.assertRaises(ValueError): places.add(r"\\server\share")
        self.assertEqual(["乙"], list(places.load()))

    def test_a_different_folder_never_inherits_access(self):
        real = self.folder("预算"); (real/"x.txt").write_text("1"); places.add(str(real))
        real.rename(real.with_name("预算-旧")); real.mkdir(); (real/"x.txt").write_text("private")
        with self.assertRaisesRegex(ValueError, "更换"): self.call("read_file", path="预算/x.txt")
        self.assertNotIn("预算", self.call("project_command", action="projects")["projects"])

    def test_same_names_and_no_way_out(self):
        (self.projects/"报表").mkdir(); one, two = self.folder("a", "报表"), self.folder("b", "报表")
        self.assertEqual(["报表 (2)", "报表 (3)"], [places.add(str(one)), places.add(str(two))])
        (self.outside/"secret.txt").write_text("no")
        for path in ("报表 (2)/../secret.txt", "报表 (2)/../../secret.txt", str(self.outside/"secret.txt")):
            with self.subTest(path=path), self.assertRaises(ValueError): self.call("read_file", path=path)
        self.call("create_directory", path="报表 (2)"); self.assertFalse((self.projects/"报表 (2)").exists())


class Undo(Base):
    def setUp(self):
        super().setUp(); self.p = self.projects/"项目"; self.p.mkdir()

    def write(self, name, text):
        path = self.p/name; expected = f.digest(path.read_bytes()) if path.exists() else "new"
        return self.call("write_file", path="项目/"+name, text=text, expected=expected)

    def test_every_change_can_go_back_and_return(self):
        (self.p/"旧.txt").write_bytes("第一行\r\n第二行\r\n".encode("gbk")); (self.p/"b.md").write_text("一\n", "utf-8"); original = (self.p/"b.md").read_bytes()
        self.write("b.md", "二\n"); self.write("b.md", "三\n"); self.write("新.md", "新的\n")
        self.assertEqual({"b.md": "Modified", "新.md": "Added"}, self.kinds("项目"))
        rows = self.review("项目", "text", "b.md")["text"]; self.assertTrue(any("一" in r for r in rows) and any("三" in r for r in rows), rows)
        reply = self.review("项目", "undo", "*"); self.assertEqual([], reply["changes"]); self.assertEqual(original, (self.p/"b.md").read_bytes()); self.assertFalse((self.p/"新.md").exists())
        reply = self.review("项目", "toggle", 0); self.assertEqual(2, len(reply["changes"])); self.assertEqual("三\n", (self.p/"b.md").read_text("utf-8")); self.assertEqual("新的\n", (self.p/"新.md").read_text("utf-8"))
        self.assertEqual([], self.review("项目", "keep", "*")["changes"]); self.assertEqual("三\n", (self.p/"b.md").read_text("utf-8"))
        self.assertEqual(2, len(self.review("项目", "toggle", 0)["changes"])); self.review("项目", "undo", "b.md"); self.assertEqual(original, (self.p/"b.md").read_bytes())

    def test_after_keeping_only_new_changes_show(self):
        self.write("a.md", "1"); self.review("项目", "keep", "*"); self.write("a.md", "2"); self.assertEqual({"a.md": "Modified"}, self.kinds("项目"))
        self.review("项目", "undo", "*"); self.assertEqual("1", (self.p/"a.md").read_text())

    def test_edits_by_the_owner_are_noticed(self):
        (self.p/"a.md").write_text("原"); self.write("a.md", "改"); (self.p/"a.md").write_text("改+机主")
        row, = self.review("项目")["changes"]; self.assertTrue(row["mixed"])
        self.write("a.md", "再改"); row, = self.review("项目")["changes"]; self.assertTrue(row["mixed"])
        self.review("项目", "undo", "*"); self.assertEqual("原", (self.p/"a.md").read_text())
        (self.p/"b.md").write_text("原"); self.write("b.md", "改"); self.write("b.md", "又改"); self.assertFalse(self.review("项目")["changes"][0]["mixed"])

    def test_failed_write_leaves_no_note(self):
        (self.p/"a.md").write_text("原")
        with patch.object(changes, "_keep", side_effect=OSError("disk full")):
            with self.assertRaises((OSError, ValueError)): self.write("a.md", "改")
        self.assertEqual("原", (self.p/"a.md").read_text()); self.assertEqual([], list((self.base/"changes").rglob("inbox/*")))

    def test_interrupted_undo_repairs_itself(self):
        for i in range(4): (self.p/f"{i}.md").write_text(f"原{i}"); self.write(f"{i}.md", f"改{i}")
        self.review("项目", "crash", 2, "*", code=9); mixed = {(self.p/f"{i}.md").read_text()[0] for i in range(4)}; self.assertEqual({"原", "改"}, mixed)
        reply = self.review("项目"); self.assertIn("恢复到操作前", reply["recovered"]); self.assertEqual(4, len(reply["changes"]))
        self.assertEqual({"改"}, {(self.p/f"{i}.md").read_text()[0] for i in range(4)}); self.review("项目", "undo", "*")
        self.assertEqual([f"原{i}" for i in range(4)], [(self.p/f"{i}.md").read_text() for i in range(4)])

    def test_open_file_stops_the_whole_undo(self):
        for n in "ab": (self.p/f"{n}.md").write_text("原"); self.write(f"{n}.md", "改")
        with (self.p/"b.md").open("rb"): self.assertIn("打开", self.review("项目", "undo", "*")["error"])
        self.assertEqual("改改", (self.p/"a.md").read_text()+(self.p/"b.md").read_text())

    def test_approved_command_can_be_undone(self):
        (self.p/"留.txt").write_text("原"); (self.p/"删.txt").write_text("要删的"); (self.p/"同.txt").write_text("不动"); grants.set_host_requests(self.p, True)
        with patch.object(ps, "_confirm_host", return_value=True):
            row = self.finish(self.command("项目", "echo changed> 留.txt & del 删.txt & echo new> 新.txt"))
        self.assertEqual(("completed", 3, "ready"), (row["state"], row.get("changed_files"), row.get("undo")), row)
        self.assertEqual({"留.txt": "Modified", "删.txt": "Deleted", "新.txt": "Added"}, self.kinds("项目")); self.review("项目", "undo", "*")
        self.assertEqual({"留.txt": "原", "删.txt": "要删的", "同.txt": "不动"}, {p.name: p.read_text() for p in self.p.iterdir()})


class Together(Base):
    def setUp(self):
        super().setUp()
        for n in ("一", "二"): grants.set_host_requests(grants.create_project(n), True)
        self.enterContext(patch.object(ps, "_confirm_host", return_value=True)); self.free = 8 << 30  # not what this PC happens to have at the moment
        self.enterContext(patch.object(ps.jobs, "memory", lambda: (16 << 30, self.free)))

    def test_a_second_command_waits_while_memory_is_short(self):
        """It is not refused. It says why it waits and begins as soon as there is room, also while the first one still runs."""
        grants.set_host_requests(grants.create_project("三"), True); self.free = 1 << 30; a = self.command("一", "ping -n 9 127.0.0.1 >nul")
        later = [self.command("二", "echo b> b.txt", queue=True), self.command("三", "echo b> b.txt")]; time.sleep(1.2)  # the second one as an earlier client asks
        for job in later: row = self.call("project_command", action="status", job_id=job["job_id"]); self.assertEqual("queued", row["state"]); self.assertIn("内存", row["hint"])
        self.assertFalse(any((self.projects/n/"b.txt").exists() for n in "二三")); self.free = 8 << 30
        for job in later: self.assertEqual("completed", self.finish(job)["state"])
        self.assertEqual("running", self.call("project_command", action="status", job_id=a["job_id"])["state"]); self.finish(a)

    def test_commands_in_two_projects(self):
        began = time.monotonic(); a = self.command("一", "ping -n 3 127.0.0.1 >nul & echo a> a.txt"); b = self.command("二", "ping -n 3 127.0.0.1 >nul & echo b> b.txt")
        with self.assertRaisesRegex(ValueError, "currently running"): self.command("一", "echo again")
        time.sleep(0.6); t = time.monotonic(); self.call("create_directory", path="三"); self.call("write_file", path="三/x.md", text="同时", expected="new"); quick = time.monotonic()-t
        self.assertEqual(["completed"]*2, [self.finish(a)["state"], self.finish(b)["state"]]); took = time.monotonic()-began
        self.assertLess(took, 3.9); self.assertLess(quick, 1.0); self.assertTrue((self.projects/"一/a.txt").is_file() and (self.projects/"二/b.txt").is_file())
        print(f"two commands of 2 s each: {took:.1f} s, a write meanwhile: {quick*1000:.0f} ms")

    def test_no_undo_while_a_command_runs(self):
        # Keep the command alive until the review process has actually tried to undo.
        # A fixed sleep cannot guarantee overlap on a busy Windows machine.
        self.call("write_file", path="一/a.md", text="改", expected="new")
        project = self.projects/"一"
        # Use the granted folder explicitly. The readiness signal must not depend
        # on a particular PowerShell provider, profile or module load time.
        job = self.call("project_command", action="run", project="一", execution="host",
                        shell="powershell", timeout_sec=45,
                        command="$ErrorActionPreference='Stop'; "
                                "$go=[IO.Path]::Combine($env:PROJECT_ROOT,'proceed'); "
                                "[IO.File]::WriteAllText([IO.Path]::Combine($env:PROJECT_ROOT,'ready'),'1'); "
                                "while(![IO.File]::Exists($go)){ [Threading.Thread]::Sleep(50) }")
        try:
            end = time.monotonic()+20
            while not (project/"ready").exists():
                state = self.call("project_command", action="status", job_id=job["job_id"])
                self.assertNotEqual(state.get("stage"), "done", state)
                self.assertLess(time.monotonic(), end, state)
                time.sleep(.05)
            self.assertEqual("running", self.call("project_command", action="status", job_id=job["job_id"])["state"])
            self.assertIn("正在运行命令", self.review("一", "undo", "*").get("error", ""))
            self.assertTrue((project/"a.md").exists())
        finally:
            (project/"proceed").touch()
            result = self.finish(job)
        self.assertEqual(result["state"], "completed", result)
        self.assertEqual([], self.review("一", "undo", "*")["changes"]); self.assertFalse((self.projects/"一/a.md").exists())

    def test_many_writers(self):
        self.call("write_file", path="一/同一个.md", text="0", expected="new"); same = f.digest(b"0")
        def write(i):
            self.call("write_file", path=f"{'一二'[i%2]}/{i}.md", text=str(i)*100, expected="new")
            try: self.call("write_file", path="一/同一个.md", text=f"第 {i} 个", expected=same); return 1
            except ValueError: return 0
        with ThreadPoolExecutor(8) as pool: self.assertEqual(1, sum(pool.map(write, range(24))))
        self.assertEqual(24, sum(len(list((self.projects/n).glob("[0-9]*.md"))) for n in "一二"))


class Wire(unittest.TestCase):
    """Sessions through the real client, relay, pipes and host program."""
    def test_folder_added_in_the_window(self):
        """places.py as the window starts it, while a session is open."""
        import wire
        with tempfile.TemporaryDirectory(dir=ROOT) as folder, wire.Lab(Path(folder)/"lab", ROOT, next((ROOT/"src").rglob("client.in"))) as lab:
            def window(verb, value):
                done = subprocess.run([sys.executable, "-I", "-B", "-X", "utf8", str(lab.base/"places.py"), verb], input=value.encode(), capture_output=True, timeout=30, creationflags=subprocess.CREATE_NO_WINDOW)
                self.assertEqual((0, b""), (done.returncode, done.stderr)); return json.loads(done.stdout)
            real = Path(folder)/"季度 报告"; real.mkdir(); (real/"说明.md").write_text("原文", "utf-8"); s = lab.session()
            self.assertIsNotNone(s.call("read_file", path="季度 报告/说明.md")[1])
            reply = window("--add", str(real)); self.assertEqual("季度 报告", reply["name"]); self.assertEqual([("季度 报告", True)], [(p["name"], p["added"]) for p in reply["projects"]])
            with patch.dict(os.environ, CVM_STRICT="0"):
                self.assertEqual({"strict": False, "projects": []}, window("--overview", ""))
            with patch.dict(os.environ, CVM_STRICT="1"):
                self.assertEqual({"strict": True, "projects": window("--list", "")["projects"]}, window("--overview", ""))
            self.assertEqual([("季度 报告", str(real), False)], [(p["name"], p["folder"], p["offline"]) for p in window("--list", "")["projects"]])
            away = real.rename(real.with_name("挪走")); self.assertEqual([("季度 报告", True)], [(p["name"], p["offline"]) for p in window("--list", "")["projects"]]); away.rename(real)
            value, error = s.call("read_file", path="季度 报告/说明.md"); self.assertEqual((None, "原文"), (error, value and value["text"]))
            self.assertIsNone(s.call("write_file", path="季度 报告/说明.md", text="改过", expected=value["sha256"])[1]); self.assertEqual("改过", (real/"说明.md").read_text("utf-8"))
            for verb, bad in (("--add", str(real)), ("--add", "C:/Windows"), ("--add", "没有这个"), ("--remove", "没有"), ("--other", "x")): self.assertRegex(window(verb, bad)["error"], "[\u4e00-\u9fff]")
            self.assertEqual([], window("--remove", "季度 报告")["projects"]); self.assertIsNotNone(s.call("read_file", path="季度 报告/说明.md")[1]); self.assertTrue((real/"说明.md").is_file())

    def test_three_sessions(self):
        import wire
        client = next((ROOT/"src").rglob("client.in"))
        with tempfile.TemporaryDirectory(dir=ROOT) as folder, wire.Lab(folder, ROOT, client) as lab:
            s = [lab.session() for _ in range(3)]; self.assertIsNone(s[0].call("create_directory", path="项目")[1])
            def work(n):
                errors = []
                for i in range(6):
                    done, error = s[n].call("write_file", path=f"项目/{n}-{i}.md", text=f"{n}{i}", expected="new"); errors.append(error)
                    value, error = s[n].call("read_file", path=f"项目/{n}-{i}.md"); errors.append(error); self.assertEqual(f"{n}{i}", value and value["text"])
                return [e for e in errors if e]
            with ThreadPoolExecutor(3) as pool: self.assertEqual([[]]*3, list(pool.map(work, range(3))))
            self.assertEqual(18, len(list((lab.projects/"项目").glob("*.md"))))
            tries = [x.call("write_file", path="项目/冲突.md", text=str(i), expected="new")[1] for i, x in enumerate(s)]; self.assertEqual(1, tries.count(None), tries)


class Held(Base):
    """A virus scanner or the search of Windows opens a new file for a moment."""

    def hold(self, path, seconds):
        import ctypes
        create = ctypes.windll.kernel32.CreateFileW
        create.restype = ctypes.c_void_p
        handle = create(str(path), 0x80000000, 1, None, 3, 0, None)  # others may read, not replace
        self.assertNotIn(handle, (None, ctypes.c_void_p(-1).value))
        timer = threading.Timer(seconds, lambda: ctypes.windll.kernel32.CloseHandle(ctypes.c_void_p(handle)))
        timer.start()
        self.addCleanup(timer.join)

    def test_saving_waits_a_moment(self):
        (self.projects/"甲").mkdir()
        note = self.projects/"甲/记.md"
        sha = self.call("write_file", path="甲/记.md", text="一", expected="new")["sha256"]
        self.hold(note, .3)
        began = time.monotonic()
        sha = self.call("write_file", path="甲/记.md", text="二", expected=sha)["sha256"]
        self.assertGreater(time.monotonic()-began, .15)
        self.assertEqual("二", note.read_text("utf8"))
        self.hold(note, 2.5)
        with self.assertRaises(OSError):
            self.call("write_file", path="甲/记.md", text="三", expected=sha)
        self.assertEqual("二", note.read_text("utf8"))
        self.assertEqual(["记.md"], [p.name for p in note.parent.iterdir()])

    def test_only_a_held_file_is_tried_again(self):
        tried = []

        def step():
            tried.append(1)
            if len(tried) < 3:
                raise PermissionError()
            raise f.access.Refusal("changed", "x", "y")
        with self.assertRaises(f.access.Refusal):
            f.access.settled(step)
        self.assertEqual(3, len(tried))


if __name__ == "__main__": unittest.main()
