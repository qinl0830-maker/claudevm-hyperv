"""Four Claude sessions at the same time, through the shipped client, relay, pipes, host program and undo engine.

Real processes, real files and real commands in a throw-away folder. Two things are stand-ins: the socket between the
two machines, and the owner's click on "allow" for each command. What runs side by side and what waits is measured.
"""
import os, subprocess, sys, tempfile, threading, time, unittest
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from unittest.mock import patch

ROOT = Path(__file__).resolve().parent
sys.path.insert(0, str(ROOT/"test_native"))
FIXTURE = os.environ.get("CVM_REVIEW", "")
GRANT = "import sys;sys.path.insert(0,sys.argv[1]);import files,grants\nfor n in sys.argv[2:]:grants.set_host_requests(grants.create_project(n),True)"
NAMES = ("甲", "乙", "丙", "丁")
WAIT = "ping -n 3 127.0.0.1 >nul"  # two seconds


@unittest.skipUnless(os.name == "nt", "runs on Windows")
class Sessions(unittest.TestCase):
    def setUp(self):
        self.enterContext(patch.dict(os.environ, CVM_STRICT="1"))
        import wire
        folder = self.enterContext(tempfile.TemporaryDirectory(dir=ROOT, ignore_cleanup_errors=True))
        self.lab = self.enterContext(wire.Lab(folder, ROOT, next((ROOT/"src").rglob("client.in")), approve=True, reserve=0))  # not what this PC happens to have at the moment
        done = subprocess.run([sys.executable, "-I", "-B", "-X", "utf8", "-c", GRANT, str(self.lab.base), *NAMES], capture_output=True, creationflags=subprocess.CREATE_NO_WINDOW)
        self.assertEqual(0, done.returncode, done.stderr.decode("utf-8", "replace"))
        self.s = [self.lab.session() for _ in range(4)]
        for s in self.s: self.assertIsNone(s.call("search_files", query="*")[1])

    def at(self, path): return self.lab.projects/path

    def whole(self, path):
        """Reads a file that is possibly being replaced at this moment. Windows then refuses for an instant."""
        for _ in range(100):
            try: return self.at(path).read_text("utf-8")
            except PermissionError: time.sleep(.02)
        return self.at(path).read_text("utf-8")

    def write(self, s, path, text):
        now, _ = s.call("read_file", path=path)
        return s.call("write_file", path=path, text=text, expected=now["sha256"] if now else "new")

    def command(self, s, project, text):
        value, error = s.call("project_command", action="run", project=project, execution="host", shell="cmd", command=text, timeout_sec=20)
        self.assertIsNone(error); return value

    def finish(self, s, job):
        for _ in range(400):
            row, error = s.call("project_command", action="status", job_id=job["job_id"])
            if error: return dict(state="error", error=error)
            if row["state"] in ("completed", "failed", "error", "declined", "cancelled", "timed_out"): return row
            time.sleep(.05)
        self.fail(row)

    def review(self, project, verb, *names):
        done = subprocess.run([FIXTURE, str(self.lab.base/"changes"), str(self.lab.base/"review-store"), project, verb, *names], capture_output=True, timeout=60, creationflags=subprocess.CREATE_NO_WINDOW)
        self.assertEqual(0, done.returncode, done.stderr.decode("utf-8", "replace"))
        import json; row = json.loads(done.stdout) if done.stdout else None
        if row and "error" in row: print("REVIEW", project, verb, "answered:", row["error"], flush=True)
        return row


class Swapped(unittest.TestCase):
    """No service: only the check whether a file really lies where it seems to."""
    def test_a_file_that_is_being_replaced_is_still_the_same_file(self):
        sys.path.insert(0, str(next((ROOT/"src").rglob("access.py")).parent)); import access, ctypes
        with tempfile.TemporaryDirectory() as folder:
            base = Path(folder).resolve(); (base/"共同.md").write_text("0", "utf-8"); stop = threading.Event()
            def swap(k):
                n = 0
                while not stop.is_set():
                    n += 1; new = base/f"{k}.tmp"; new.write_text(str(n), "utf-8")
                    ctypes.windll.kernel32.ReplaceFileW(str(base/"共同.md"), str(new), None, 0, None, None)  # the way the file service does it
                return n
            wrong = []
            with ThreadPoolExecutor(3) as pool:
                jobs = [pool.submit(swap, k) for k in range(3)]; end = time.monotonic()+4; n = 0
                while time.monotonic() < end:
                    n += 1
                    try: access.reach(base, ["共同.md"])
                    except (access.Refusal, OSError) as problem: wrong.append(getattr(problem, "code", type(problem).__name__))
                stop.set(); swaps = sum(j.result() for j in jobs)
            print(f"SWAPPED {swaps} times while it was checked {n} times, refused {len(wrong)}"); self.assertEqual([], wrong[:5])

    def test_a_replacement_that_takes_half_a_second(self):
        """Seen on a busy PC. A place that stays wrong is refused as before."""
        from unittest import mock
        sys.path.insert(0, str(next((ROOT/"src").rglob("access.py")).parent)); import access
        with tempfile.TemporaryDirectory() as folder:
            base = Path(folder).resolve(); (base/"共同.md").write_text("0", "utf-8"); real = access._final
            def told(until): return lambda path: real(path) if Path(path) == base or time.monotonic() > until else str(base/"另一个名字.tmp")
            with mock.patch.object(access, "_final", told(time.monotonic()+.5)): self.assertEqual(base/"共同.md", access.reach(base, ["共同.md"]))
            with mock.patch.object(access, "_final", told(time.monotonic()+3600)), self.assertRaises(access.Refusal) as caught: access.reach(base, ["共同.md"])
            self.assertEqual("elsewhere", caught.exception.code)


class Together(Sessions):
    def test_reading_during_a_long_search(self):
        """One session searches the text of many files. The other three keep reading."""
        big = self.at("甲/资料"); big.mkdir()
        for i in range(1200): (big/f"{i}.txt").write_text(f"第 {i} 份\n" + "普通内容 " * 1500, "utf-8")
        for n in NAMES[1:]: self.at(n+"/a.md").write_text(n, "utf-8")
        with ThreadPoolExecutor(4) as pool:
            began = time.monotonic(); search = pool.submit(self.s[0].call, "search_files", query="第 1177 份", content=True, folder="甲/资料"); time.sleep(.15)
            def read(k):
                slow = 0
                for _ in range(25):
                    t = time.monotonic(); value, error = self.s[k].call("read_file", path=NAMES[k]+"/a.md"); slow = max(slow, time.monotonic()-t)
                    if error or value["text"] != NAMES[k]: return None
                return slow, time.monotonic()-began
            rows = list(pool.map(read, (1, 2, 3))); found, error = search.result(); took = time.monotonic()-began
        self.assertIsNone(error); self.assertEqual(["甲/资料/1177.txt"], [m["path"] for m in found["matches"]]); self.assertNotIn(None, rows)
        print(f"PARALLEL search {took:.1f} s; 3 sessions x 25 reads done after {max(r[1] for r in rows):.1f} s, slowest single read {max(r[0] for r in rows)*1000:.0f} ms")
        self.assertLess(max(r[1] for r in rows), took)

    def test_commands_in_different_projects_overlap_and_in_one_project_wait(self):
        began = time.monotonic(); run = lambda k, project, tag: self.command(self.s[k], project, f"type nul > {tag}-1.txt & {WAIT} & type nul > {tag}-2.txt")
        with ThreadPoolExecutor(4) as pool: jobs = list(pool.map(run, range(3), NAMES, "abc"))
        waits = run(3, "甲", "d"); time.sleep(.3); self.assertEqual("queued", self.s[3].call("project_command", action="status", job_id=waits["job_id"])[0]["state"])
        t = time.monotonic(); self.assertIsNone(self.write(self.s[3], "丁/笔记.md", "同时")[1]); quick = time.monotonic()-t
        with ThreadPoolExecutor(4) as pool: rows = list(pool.map(self.finish, self.s, jobs+[waits]))
        self.assertEqual(["completed"]*4, [r["state"] for r in rows], rows); took = time.monotonic()-began
        when = lambda name: self.at(name).stat().st_mtime
        starts, ends = zip(*[(when(f"{n}/{t}-1.txt"), when(f"{n}/{t}-2.txt")) for n, t in zip(NAMES, "abc")])
        print(f"PARALLEL 3 projects: all three ran together for {min(ends)-max(starts):.1f} s; QUEUED same project started {when('甲/d-1.txt')-ends[0]:.1f} s after the first ended; "
              f"a write in a fourth project meanwhile {quick*1000:.0f} ms; everything {took:.1f} s")
        self.assertGreater(min(ends)-max(starts), .8); self.assertGreaterEqual(when("甲/d-1.txt"), ends[0]); self.assertLess(quick, 1)

    def test_same_file(self):
        """Every session adds its own lines to one file. Whoever is late is told, reads again and repeats."""
        self.at("甲/共同.md").write_bytes("开头\n<!--end-->\n".encode()); late = [0]*4
        def work(k):
            for i in range(8):
                while True:
                    now, error = self.s[k].call("read_file", path="甲/共同.md"); self.assertIsNone(error); self.assertTrue(now["text"].endswith("<!--end-->\n"))
                    _, error = self.s[k].call("edit_file", path="甲/共同.md", old="<!--end-->", new=f"{NAMES[k]}{i}\n<!--end-->", expected=now["sha256"])
                    if not error: break
                    late[k] += 1; self.assertLess(late[k], 200, error)
        with ThreadPoolExecutor(4) as pool: list(pool.map(work, range(4)))
        lines = self.at("甲/共同.md").read_text("utf-8").split("\n")[1:-2]
        self.assertEqual(sorted(n+str(i) for n in NAMES for i in range(8)), sorted(lines))
        for n in NAMES: self.assertEqual([n+str(i) for i in range(8)], [x for x in lines if x[0] == n])
        print(f"SAME FILE 32 edits by 4 sessions, all kept; refused because somebody was faster and repeated: {sum(late)}")

    @unittest.skipUnless(FIXTURE, "CVM_REVIEW is not set")
    def test_undo_while_others_work(self):
        for i in range(6): self.at(f"甲/{i}.md").write_text(f"原{i}", "utf-8"); self.assertIsNone(self.write(self.s[0], f"甲/{i}.md", f"改{i}")[1])
        stop, last, errors = threading.Event(), {}, []
        def work(k):
            i = 0
            while not stop.is_set():
                i += 1; _, error = self.write(self.s[k], f"{NAMES[k]}/{i%5}.md", f"{NAMES[k]} {i}")
                if error: errors.append(error)
                else: last[f"{NAMES[k]}/{i%5}.md"] = f"{NAMES[k]} {i}"
            return i
        with ThreadPoolExecutor(3) as pool:
            jobs = [pool.submit(work, k) for k in (1, 2, 3)]; time.sleep(.3)
            t = time.monotonic(); left = self.review("甲", "undo", "*"); undo = time.monotonic()-t
            t = time.monotonic(); again = self.review("甲", "toggle", "0"); redo = time.monotonic()-t; stop.set(); count = sum(j.result() for j in jobs)
        self.assertEqual(([], 6, []), (left["changes"], len(again["changes"]), errors))
        self.assertEqual([f"改{i}" for i in range(6)], [self.at(f"甲/{i}.md").read_text("utf-8") for i in range(6)])
        self.assertEqual(last, {n: self.at(n).read_text("utf-8") for n in last}); print(f"UNDO of 6 files {undo:.1f} s, taking it back {redo:.1f} s, while 3 sessions wrote {count} times elsewhere without an error")

    @unittest.skipUnless(FIXTURE, "CVM_REVIEW is not set")
    def test_undo_gets_its_turn_between_writes_without_a_pause(self):
        for i in range(2): self.at(f"甲/{i}.md").write_text(f"原{i}", "utf-8"); self.assertIsNone(self.write(self.s[0], f"甲/{i}.md", f"改{i}")[1])
        code = ("import sys,threading,time;sys.path.insert(0,sys.argv[1]);import review_batches as r\ndef work():\n while True:\n  with r.exclusive():time.sleep(.02)\n"
                "for _ in range(3):threading.Thread(target=work,daemon=True).start()\nprint('ready',flush=True);sys.stdin.read()")
        busy = subprocess.Popen([sys.executable, "-I", "-B", "-X", "utf8", "-c", code, str(self.lab.base)], stdin=subprocess.PIPE, stdout=subprocess.PIPE, creationflags=subprocess.CREATE_NO_WINDOW)
        try: busy.stdout.readline(); t = time.monotonic(); left = self.review("甲", "undo", "*"); took = time.monotonic()-t
        finally: busy.kill(); busy.communicate()
        print(f"UNDO between writes without a pause: {took:.1f} s"); self.assertEqual([], left.get("changes"), left); self.assertLess(took, 6)

    @unittest.skipUnless(FIXTURE, "CVM_REVIEW is not set")
    def test_undo_in_a_project_that_is_being_written(self):
        for i in range(4): self.at(f"甲/{i}.md").write_text(f"原{i}", "utf-8")
        stop, told = threading.Event(), []
        def work(k):
            i = 0
            while not stop.is_set():
                i += 1; _, error = self.write(self.s[k], f"甲/{k}.md", f"改 {k} {i}")
                if error: told.append(error)
        with ThreadPoolExecutor(4) as pool:
            jobs = [pool.submit(work, k) for k in range(4)]; replies = []
            for _ in range(3): time.sleep(.25); replies.append(self.review("甲", "undo", "*"))
            stop.set(); [j.result() for j in jobs]
        whole = all(self.at(f"甲/{i}.md").read_text("utf-8").startswith(("原", "改")) for i in range(4)); self.assertTrue(whole)
        left = self.review("甲", "list")
        if left.get("changes"): left = self.review("甲", "undo", "*")
        self.assertEqual([], left.get("changes"), left); self.assertEqual([f"原{i}" for i in range(4)], [self.at(f"甲/{i}.md").read_text("utf-8") for i in range(4)])
        print(f"UNDO in the same project while 4 sessions write: originals still complete; writes refused meanwhile: {len(told)} {sorted(set(told))[:2]}")


class Broken(Sessions):
    def test_session_killed_in_the_middle(self):
        import json
        texts = {("旧" if i % 2 else "新")*30000 for i in range(2)}; self.at("甲/大.md").write_text("旧"*30000, "utf-8"); longest = 0
        for round_ in range(6):
            victim = self.lab.session(); info, _ = victim.call("read_file", path="甲/大.md"); whole = self.whole("甲/大.md")
            victim.send("write_file", path="甲/大.md", text=next(t for t in texts if t != whole), expected=info["sha256"]); time.sleep(.002+round_*.004); victim.p.kill(); victim.p.wait()
            t = time.monotonic(); _, error = self.s[round_ % 4].call("read_file", path="甲/大.md"); longest = max(longest, time.monotonic()-t); self.assertIsNone(error)
            self.assertIn(self.whole("甲/大.md"), texts)
        for s in self.s: self.assertIsNone(self.write(s, "甲/后来.md", "好")[1])
        print(f"KILLED session while writing, 6 times: file always whole, the next session answered after {longest*1000:.0f} ms at most")

    def test_command_of_a_closed_session(self):
        a, b, c = self.s[0], self.lab.session(), self.lab.session()
        job = self.command(b, "甲", f"{WAIT} & echo done> 结果.txt"); ticket = self.command(c, "甲", "echo later> 排队的.txt")
        b.p.kill(); c.p.kill(); b.p.wait(); c.p.wait()
        self.assertEqual("completed", self.finish(a, job)["state"]); self.assertTrue(self.at("甲/结果.txt").is_file())
        row = self.finish(a, ticket); self.assertEqual("completed", row["state"]); self.assertTrue(self.at("甲/排队的.txt").exists()); print("CLOSED sessions: the running command finished, the waiting one ran afterwards")

    def test_service_killed_and_started_again(self):
        """The Windows part disappears while three sessions write. Nobody is told "done" about something that is not there."""
        said, unknown, lock = {}, [], threading.Lock(); gone = threading.Event()
        def work(k):
            i = 0
            while not gone.is_set() or i < 3:
                i += 1; path = f"{NAMES[k]}/{i}.md"; text = f"{k}-{i} "*4000
                _, error = self.s[k].call("write_file", path=path, text=text, expected="new")
                with lock:
                    if error: unknown.append((path, text, error)); return
                    said[path] = text
        with ThreadPoolExecutor(3) as pool:
            jobs = [pool.submit(work, k) for k in range(3)]; time.sleep(.6); self.lab.stop(); gone.set(); t = time.monotonic(); [j.result() for j in jobs]
        told = time.monotonic()-t; self.assertLess(told, 40)  # two attempts of 15 seconds, all sessions together and not in turn
        for path, text in said.items(): self.assertEqual(text, self.at(path).read_text("utf-8"), path)
        for path, text, _ in unknown: self.assertTrue(not self.at(path).exists() or self.at(path).read_text("utf-8") == text, path)
        self.lab.start(); t = time.monotonic(); self.assertIsNone(self.s[0].call("read_file", path=next(iter(said)))[1]); back = time.monotonic()-t
        self.assertIsNone(self.write(self.s[1], "乙/重启后.md", "好")[1])
        print(f"SERVICE killed: {len(said)} confirmed writes all there, {len(unknown)} answered as unknown and not repeated, all three knew after {told:.0f} s, first answer after restart {back*1000:.0f} ms:", sorted({e for *_, e in unknown}))


if __name__ == "__main__": unittest.main()
