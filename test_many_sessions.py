"""1, 3, 5 and 10 Claude sessions at the same time, and what becomes of their commands when a session or the service ends.

Real processes, files and commands through the shipped client, relay, pipes and host program, as in test_sessions.py.
Two stand-ins: the socket between the two machines, and the owner's click on "allow". Numbers go to CVM_NUMBERS if set."""
import json, os, statistics, subprocess, sys, tempfile, threading, time, unittest
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from unittest.mock import patch

ROOT = Path(__file__).resolve().parent
SOURCE = Path(os.environ.get("CVM_SOURCE") or ROOT)  # an older version, to compare
CLIENT = Path(os.environ.get("CVM_CLIENT") or next((SOURCE/"src").rglob("client.in")))  # the helper in the workstation, which may still be an earlier one
sys.path.insert(0, str(ROOT/"test_native"))
GRANT = "import sys;sys.path.insert(0,sys.argv[1]);import files,grants\nfor n in sys.argv[2:]:grants.set_host_requests(grants.create_project(n),True)"
NAMES = [f"项目 {i+1}" for i in range(10)]
DONE = ("completed", "failed", "error", "declined", "cancelled", "timed_out", "interrupted", "unknown")


def pause(seconds): return f"ping -n {seconds+1} 127.0.0.1 >nul"


@unittest.skipUnless(os.name == "nt", "runs on Windows")
class Case(unittest.TestCase):
    RESERVE = 0  # who runs beside whom does not depend on the memory this PC has free at the moment. Class Short is about that

    def setUp(self):
        self.enterContext(patch.dict(os.environ, CVM_STRICT="1"))
        import wire
        folder = self.enterContext(tempfile.TemporaryDirectory(dir=ROOT, prefix="多 会话 (", ignore_cleanup_errors=True))  # blanks and brackets are normal
        self.lab = self.enterContext(wire.Lab(folder, SOURCE, CLIENT, approve=True, reserve=self.RESERVE))
        done = subprocess.run([sys.executable, "-I", "-B", "-X", "utf8", "-c", GRANT, str(self.lab.base), *NAMES], capture_output=True, creationflags=subprocess.CREATE_NO_WINDOW)
        self.assertEqual(0, done.returncode, done.stderr.decode("utf-8", "replace"))

    def session(self):
        s = self.lab.session(); self.assertIsNone(s.call("search_files", query="*")[1]); return s

    def at(self, path): return self.lab.projects/path

    def run_(self, s, project, text, **more):
        value, error = s.call("project_command", **{**dict(action="run", project=project, execution="host", shell="cmd", command=text, timeout_sec=60), **more})
        self.assertIsNone(error); return value["job_id"]

    def status(self, s, job):
        row, error = s.call("project_command", action="status", job_id=job); self.assertIsNone(error); return row

    def until(self, s, job, states=DONE, limit=60):
        stop = time.monotonic()+limit
        while time.monotonic() < stop:
            row = self.status(s, job)
            if row["state"] in states: return row
            time.sleep(.05)
        self.fail(row)

    def soon(self, check, limit=15):
        stop = time.monotonic()+limit
        while not check():
            self.assertLess(time.monotonic(), stop); time.sleep(.03)


class Load(Case):
    RESERVE = None  # as on the computer of a user

    def test_1_3_5_10_sessions(self):
        """Everybody reads, writes, searches and runs a two second command in a project of their own, all at once."""
        import psutil
        for n in NAMES:
            (self.at(n)/"资料").mkdir()
            for i in range(300): (self.at(n)/f"资料/{i}.txt").write_text(f"{n} 第 {i} 份\n" + "普通内容 "*800, "utf-8")
        table = []
        for count in (1, 3, 5, 10):
            sessions = [self.session() for _ in range(count)]; took = {k: [] for k in ("read", "edit", "name", "content")}; errors, lock = [], threading.Lock()
            host = psutil.Process(self.lab.host.pid); cpu = sum(host.cpu_times()[:2]); peak = [0]; over = threading.Event()
            def watch():
                while not over.wait(.05): peak[0] = max(peak[0], host.memory_info().rss)
            observer = threading.Thread(target=watch, daemon=True)
            observer.start()

            def work(k):
                s, name = sessions[k], NAMES[k]; waits = []
                def timed(kind, tool, **args):
                    t = time.monotonic(); value, error = s.call(tool, **args); t = time.monotonic()-t
                    with lock:
                        took[kind].append(t)
                        if error: errors.append(error)
                    return value
                (self.at(name)/"记.md").write_text("第 0 次\n", "utf-8"); submitted = time.time()
                job = self.run_(s, name, f"> 开始.txt echo {name}& > \"%TEMP%\\同名.txt\" echo {name}& {pause(2)} & type \"%TEMP%\\同名.txt\"", **({} if SOURCE != ROOT else dict(title=f"测试 {name}")))
                for i in range(1, 13):
                    for j in range(4):
                        value = timed("read", "read_file", path=f"{name}/资料/{i*20+j}.txt")
                        if value and not value["text"].startswith(f"{name} 第 {i*20+j} 份"): errors.append("mixed up")
                    now = timed("read", "read_file", path=f"{name}/记.md"); timed("edit", "write_file", path=f"{name}/记.md", text=f"第 {i} 次\n", expected=now["sha256"])
                    if i % 4 == 0:
                        timed("name", "search_files", query="28", folder=name)
                        value = timed("content", "search_files", query="第 288 份", folder=name, content=True)
                        if value and [m["path"] for m in value["matches"]] != [f"{name}/资料/288.txt"]: errors.append("search")
                row = self.until(s, job)
                if (row["state"], row["stdout"].strip()) != ("completed", name): errors.append(str(row))
                return (self.at(name)/"开始.txt").stat().st_mtime-submitted

            t = time.monotonic()
            try:
                with ThreadPoolExecutor(count) as pool: waits = list(pool.map(work, range(count)))
            finally:
                over.set()
                observer.join(2)
            whole = time.monotonic()-t; reads = sorted(took["read"])
            row = dict(sessions=count, seconds=round(whole, 1), requests=sum(map(len, took.values())), errors=len(errors),
                       read_ms=round(statistics.median(reads)*1000), read_95_ms=round(reads[int(len(reads)*.95)]*1000), read_max_ms=round(reads[-1]*1000),
                       write_ms=round(statistics.median(took["edit"])*1000), search_ms=round(statistics.median(took["content"])*1000), search_max_ms=round(max(took["content"])*1000),
                       command_wait_s=round(statistics.median(waits), 1), command_wait_max_s=round(max(waits), 1),
                       service_cpu_s=round(sum(host.cpu_times()[:2])-cpu, 1), service_memory_mb=round(peak[0]/1048576))
            table.append(row); print("LOAD", json.dumps(row)); self.assertEqual([], errors[:3])
            for s in sessions: s.p.stdin.close(); s.p.wait(5); self.lab.sessions.remove(s)
        if os.environ.get("CVM_NUMBERS"): Path(os.environ["CVM_NUMBERS"]).write_text(json.dumps(table, indent=1), "utf-8")
        self.assertLess(table[-1]["read_95_ms"], 1500)

    def test_reads_while_three_sessions_search(self):
        for n in NAMES[:3]:
            for i in range(700): (self.at(n)/f"{i}.txt").write_text("普通内容 "*2500, "utf-8")
        self.at(NAMES[3]+"/a.md").write_text("好", "utf-8"); s = [self.session() for _ in range(4)]
        with ThreadPoolExecutor(3) as pool:
            jobs = [pool.submit(s[k].call, "search_files", query="没有这几个字", folder=NAMES[k], content=True) for k in range(3)]; time.sleep(.2); slow = []; good = 0
            while not all(j.done() for j in jobs):
                t = time.monotonic(); value, error = s[3].call("read_file", path=NAMES[3]+"/a.md"); slow.append(time.monotonic()-t); good += not error and value["text"] == "好"
        self.assertEqual([None]*3, [j.result()[1] for j in jobs]); self.assertEqual(len(slow), good); self.assertGreater(good, 5)
        print(f"SEARCHES 3 long ones at once, meanwhile {good}/{len(slow)} reads, slowest {max(slow)*1000:.0f} ms"); self.assertLess(max(slow), 1.5)


class Commands(Case):
    def test_only_reading_commands_of_one_project_overlap(self):
        s = self.session(); a, b, c = [self.run_(s, NAMES[0], f"echo x> \"%TEMP%\\a\" & {pause(4)} & echo {i}", reads_only=i < 2) for i in range(3)]
        self.soon(lambda: [self.status(s, j)["state"] for j in (a, b, c)] == ["running"]*3)  # who only reads waits for nobody, and nobody waits for it
        d = self.run_(s, NAMES[0], "echo 4"); self.soon(lambda: self.status(s, d)["state"] == "queued" and "一个接一个" in self.status(s, d)["hint"])
        self.assertEqual([["completed", "0"], ["completed", "1"], ["completed", "2"]], [[r["state"], r["stdout"].strip()] for r in (self.until(s, j) for j in (a, b, c))])

    def test_a_reading_command_that_writes_is_noticed(self):
        s = self.session(); row = self.until(s, self.run_(s, NAMES[0], "echo x> 新.txt", reads_only=True)); self.assertEqual(1, row["changed_files"]); self.assertIn("改动已记录", row["hint"])

    def test_more_projects_than_places(self):
        """Eight run, the others wait in line and nobody has to ask again. A project with many commands does not hold up the rest."""
        s = self.session(); greedy = [self.run_(s, NAMES[0], pause(2)) for _ in range(4)]; others = [self.run_(s, n, f"{pause(2)} & echo {n}") for n in NAMES[1:]]; most = []
        listed = s.call("project_command", action="jobs")[0]; self.assertEqual((13, 8), (len(listed["active"]), listed["parallel"]))
        def full(): most.append(sum(j["state"] == "running" for j in s.call("project_command", action="jobs")[0]["active"])); return most[-1] == 8
        self.soon(full); rows = [self.until(s, j) for j in others]; self.assertLessEqual(max(most), 8); self.assertEqual(["completed"]*9, [r["state"] for r in rows]); self.assertNotEqual("completed", self.status(s, greedy[-1])["state"])
        for j in greedy: self.assertEqual("completed", self.until(s, j)["state"])

    def test_cancel_and_time_limit_stop_everything_a_command_started(self):
        s = self.session(); child = f"start \"\" /b cmd /c \"{pause(7)} & echo late> 晚.txt\" & {pause(30)}"
        job = self.run_(s, NAMES[0], child); self.soon(lambda: self.status(s, job)["state"] == "running"); time.sleep(.4)
        t = time.monotonic(); s.call("project_command", action="cancel", job_id=job); row = self.until(s, job); self.assertEqual("cancelled", row["state"]); self.assertLess(time.monotonic()-t, 3)
        slow = self.run_(s, NAMES[1], child, timeout_sec=5); self.assertEqual("timed_out", self.until(s, slow)["state"]); time.sleep(3)
        self.assertFalse(self.at(NAMES[0]+"/晚.txt").exists() or self.at(NAMES[1]+"/晚.txt").exists())
        waiting = [self.run_(s, NAMES[2], pause(3)), self.run_(s, NAMES[2], "echo no> 不该有.txt")]; s.call("project_command", action="cancel", job_id=waiting[1])
        row = self.until(s, waiting[1]); self.assertEqual("cancelled", row["state"]); self.until(s, waiting[0]); self.assertFalse(self.at(NAMES[2]+"/不该有.txt").exists())

    def test_another_session_finds_the_job(self):
        """The session that asked is gone, also while the command was still waiting. The next one finds both by their titles."""
        a, b = self.session(), self.session(); first = self.run_(a, NAMES[0], f"{pause(2)} & echo 1> 一.txt", title="编译"); second = self.run_(a, NAMES[0], "echo 2> 二.txt", title="检查")
        a.p.kill(); a.p.wait(); rows = {r["job_id"]: r for r in b.call("project_command", action="jobs")[0]["active"]}
        self.assertEqual(["编译", "检查"], [rows[j]["title"] for j in (first, second)])
        self.assertEqual(["completed"]*2, [self.until(b, j)["state"] for j in (first, second)]); self.assertTrue(self.at(NAMES[0]+"/二.txt").exists())

    def test_the_same_request_never_runs_twice(self):
        s = self.session(); mine = dict(request_id="ab"*16); text = f"echo x>> 次数.txt & {pause(1)}"
        self.assertEqual("ab"*16, self.run_(s, NAMES[0], text, **mine)); value, error = s.call("project_command", action="run", project=NAMES[0], execution="host", shell="cmd", command=text, timeout_sec=60, **mine)
        self.assertIsNone(error); self.assertTrue(value["recovered"]); self.until(s, "ab"*16); self.assertEqual(1, self.at(NAMES[0]+"/次数.txt").read_text().count("x"))


class Short(Case):
    RESERVE = 1 << 50  # never enough memory for a second command

    def test_projects_take_turns_when_only_one_command_fits(self):
        s = self.session(); greedy = [self.run_(s, NAMES[0], pause(1)) for _ in range(5)]; others = [self.run_(s, n, f"echo {n}") for n in NAMES[1:3]]
        listed = s.call("project_command", action="jobs")[0]["active"]; self.assertLessEqual(sum(j["state"] == "running" for j in listed), 1); self.assertIn("内存", self.status(s, others[-1])["hint"])
        self.assertEqual(["completed"]*2, [self.until(s, j)["state"] for j in others]); self.assertNotIn("completed", [self.status(s, j)["state"] for j in greedy[3:]])
        self.assertEqual(["completed"]*5, [self.until(s, j)["state"] for j in greedy])


class Busy(Case):
    """Other programs keep the processors busy. Only two processors are used for this, so the PC stays usable."""
    def setUp(self):
        import psutil; me = psutil.Process(); before = me.cpu_affinity(); self.addCleanup(me.cpu_affinity, before)
        me.cpu_affinity(before[-2:]); super().setUp()  # everything started from here on stays on these two

    def test_a_command_gets_its_turn_on_a_busy_computer(self):
        s = self.session(); spin = "import time; end = time.time()+20\nwhile time.time() < end: pass"
        busy = [subprocess.Popen([sys.executable, "-I", "-c", spin], creationflags=subprocess.CREATE_NO_WINDOW) for _ in range(4)]
        try:
            time.sleep(.5); began = time.monotonic(); job = self.run_(s, NAMES[0], "echo 有> 有.txt"); self.soon(self.at(NAMES[0]+"/有.txt").exists, 6)
            print(f"BUSY computer: a command began after {time.monotonic()-began:.1f} s")
        finally:
            for p in busy: p.kill(); p.wait()
        self.assertEqual("completed", self.until(s, job)["state"])

    def test_one_command_leaves_room(self):
        import ctypes; sys.path.insert(0, str(self.lab.base))
        import jobs
        tree = jobs.Tree("0"*31+"7"); rate = (ctypes.c_uint32*2)()
        try:
            self.assertTrue(tree.k.QueryInformationJobObject(tree.handle, 15, ctypes.byref(rate), 8, None)); self.assertEqual([5, 8000], list(rate))
        finally: tree.close()


class Restart(Case):
    def test_service_killed_while_commands_run_and_wait(self):
        """One command ends while the service is away, one still runs when it is back, one was only waiting. Each is told for what it is."""
        s = self.session(); old = self.at(NAMES[1]+"/旧.md"); old.write_text("原来", "utf-8")
        ended = self.run_(s, NAMES[0], f"{pause(1)} & echo 完成& exit /b 3"); runs = self.run_(s, NAMES[1], f"echo 新的> 旧.md & {pause(6)} & echo 到底")
        waits = self.run_(s, NAMES[1], "echo no> 不该有.txt")
        self.soon(lambda: [self.status(s, j)["state"] for j in (ended, runs)] == ["running"]*2); time.sleep(.3); self.lab.stop(); time.sleep(2.2); self.lab.start()
        s = self.session(); rows = [self.status(s, j) for j in (ended, runs, waits)]
        self.assertEqual(["failed", "running", "interrupted"], [r["state"] for r in rows], rows); self.assertEqual((3, "完成"), (rows[0]["exit_code"], rows[0]["stdout"].strip()))
        self.assertIn("可以重新提交", rows[2]["hint"]); self.assertIn("重新接管", rows[1]["hint"])
        blocked = self.run_(s, NAMES[1], "echo 后来"); self.soon(lambda: self.status(s, blocked)["state"] != "awaiting_approval"); self.assertEqual("queued", self.status(s, blocked)["state"])  # still one at a time in this project
        row = self.until(s, runs); self.assertEqual(("completed", "到底", 1), (row["state"], row["stdout"].strip(), row["changed_files"])); self.assertEqual("completed", self.until(s, blocked)["state"])
        self.assertFalse(self.at(NAMES[1]+"/不该有.txt").exists())

    def test_service_killed_and_the_command_with_it(self):
        s = self.session(); job = self.run_(s, NAMES[0], f"echo 半> 半.txt & {pause(20)}"); self.soon(self.at(NAMES[0]+"/半.txt").exists); time.sleep(.3); self.lab.stop()
        import ctypes; sys.path.insert(0, str(self.lab.base))
        import jobs
        tree = jobs.Tree(job, create=False); self.assertTrue(tree.stop()); tree.close(); self.lab.start(); s = self.session()
        row = self.status(s, job); self.assertEqual("interrupted", row["state"]); self.assertEqual(1, row["changed_files"]); self.assertIn("先核对", row["hint"])

    def test_adopted_command_can_be_cancelled(self):
        s = self.session(); job = self.run_(s, NAMES[0], pause(30)); self.soon(lambda: self.status(s, job)["state"] == "running"); time.sleep(.3); self.lab.stop(); self.lab.start(); s = self.session()
        self.assertEqual("running", self.status(s, job)["state"]); self.assertIsNone(s.call("project_command", action="cancel", job_id=job)[1]); self.assertEqual("cancelled", self.until(s, job)["state"])


if __name__ == "__main__": unittest.main()
