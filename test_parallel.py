"""Many commands at the same time: who waits for whom, places for commands that only read, and originals that stay right.

The rules are tested with plain rows. Originals: the shipped code with real files, notes and the real undo engine. Sessions: real
clients, service, processes and files, only the socket between the machines and the owner's click are stand-ins."""
import os, random, sys, threading, time, unittest
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from unittest.mock import patch

ROOT = Path(__file__).resolve().parent
if os.name != "nt": raise unittest.SkipTest("runs on Windows")
import test_collab
from test_collab import Base, changes, f, grants, ps
from test_many_sessions import Case, NAMES, pause
from test_autonomy import Work
import commands, jobs


def row(name, project="p", **more): return dict(job_id=name, project_ref=project, state="queued", **more)


class Rules(unittest.TestCase):
    def setUp(self): self.enterContext(patch.object(jobs, "short", lambda: False)); self.line = jobs.Line()

    def add(self, *rows, **more):
        for r in rows: r.update(more); self.line.add(r)
        return rows

    def fill(self):
        """Everybody who may start now, in this order."""
        begun = []
        while r := self.line.next(): r.update(slot=True, ready=False); self.line.count += 1; self.line.served[r["project_ref"]] = self.line.count; begun.append(r["job_id"])
        return begun

    def test_who_waits_for_whom(self):
        for a, b, waits in (("甲", "甲", True), ("甲", "乙", False), ("甲", "甲/深", True), ("甲/深/更深", "甲", True), ("甲", "甲乙", False), ("SRC", "src", True), ("SRC/a", "src", True),
                            ("", "", True), ("", "甲", False), ("甲", "", False)):
            one, two = row("1", area=a), row("2", area=b)
            with self.subTest(a=a, b=b):
                self.assertEqual(waits, jobs._clash(one, two)); self.assertEqual(waits, jobs._clash(two, one))
                self.assertFalse(jobs._clash(dict(one, reads_only=True), two) or jobs._clash(one, dict(two, reads_only=True)) or jobs._clash(one, dict(two, project_ref="q")))
        self.assertTrue(jobs._clash(row("1", scope="甲"), row("2", area="甲")))  # taken over from an earlier version

    def test_long_work_never_takes_the_places_for_reading(self):
        self.assertEqual((8, True), (jobs.PARALLEL, jobs.READERS > 0))
        self.add(*(row(f"w{i}", f"p{i}") for i in range(jobs.PARALLEL+1)), ready=True); self.assertEqual([f"w{i}" for i in range(8)], self.fill())
        self.add(*(row(f"r{i}", f"p{i % 3}", reads_only=True) for i in range(jobs.READERS+2)), ready=True); begun = self.fill()
        self.assertEqual(jobs.READERS, len(begun)); self.assertTrue(all(n[0] == "r" for n in begun))
        self.line.drop("w3"); self.assertEqual(["w8"], self.fill()); self.line.drop(begun[0]); self.assertEqual("r", self.fill()[0][0])

    def test_reading_never_takes_the_places_for_work(self):
        self.add(*(row(f"r{i}", reads_only=True) for i in range(20)), ready=True); self.assertEqual(jobs.READERS, len(self.fill()))
        self.add(*(row(f"w{i}", f"p{i}") for i in range(9)), ready=True); self.assertEqual(8, len(self.fill()))

    def test_the_top_of_a_project_is_no_barrier(self):
        self.add(row("top", area=""), ready=True); self.assertEqual(["top"], self.fill())
        self.add(row("a", area="甲"), row("top2", area=""), row("b", area="乙"), row("a2", area="甲/深"), row("a3", area="甲"), ready=True); self.assertEqual(["a", "b"], self.fill())
        self.assertTrue(self.line.held(self.line.rows["top2"]) and self.line.held(self.line.rows["a3"]))
        self.line.drop("a"); self.assertEqual(["a2"], self.fill())  # a3 came later for the same files and does not overtake
        self.line.drop("a2"); self.line.drop("top"); self.assertEqual({"a3", "top2"}, set(self.fill()))

    def test_little_memory(self):
        """One command, and beside it one that only reads. A look at a file does not wait for an hour of work."""
        with patch.object(jobs, "short", lambda: True):
            self.add(row("w0"), row("w1", "q"), row("r0", reads_only=True), row("r1", reads_only=True), ready=True); self.assertEqual(["w0", "r0"], self.fill())
            self.line.drop("w0"); self.assertEqual([], self.fill()); self.line.drop("r0"); self.assertEqual(["w1", "r1"], self.fill())

    def test_what_is_told_to_clients_that_do_not_wait(self):
        self.add(row("a", area="甲"), row("top", area=""), slot=True); ask = lambda **more: (self.line.blocker(row("new", **more)) or {}).get("job_id")
        self.assertEqual(("a", "a", None, "top", None, None), (ask(area="甲"), ask(area="甲/深"), ask(area="乙"), ask(area=""), ask(area="甲", reads_only=True), ask(area="甲", project="q")))
        self.add(*(row(f"w{i}", f"p{i}") for i in range(6)), slot=True); self.assertIsNotNone(ask(project="q")); self.assertIsNone(ask(project="q", reads_only=True))
        self.add(*(row(f"r{i}", reads_only=True) for i in range(jobs.READERS))); self.assertEqual("r0", ask(project="q", reads_only=True))

    def test_place_in_the_line(self):
        self.add(*(row(f"w{i}", f"p{i}") for i in range(12)), ready=True); self.fill(); late, = self.add(row("r", "p11", reads_only=True), ready=True)
        with patch.object(ps, "_line", self.line): self.assertEqual((0, 3), (ps._place(late), ps._place(self.line.rows["w11"])))


class Looks(unittest.TestCase):
    """Commands nobody marked. Only what clearly does nothing but look is taken for it."""
    def test_looking(self):
        for text in ("Get-ChildItem -Recurse -Filter *.py | Select-Object -First 5", "Get-Content a.txt -Encoding UTF8 -TotalCount 20", "gc a.txt; git status --short", "Select-String -Path *.py -Pattern 'def (foo|bar)\\('",
                     "git --no-pager log --oneline -5", "git diff HEAD~1 -- src", "git branch -a", "git -C sub log --format='%H %s'", "Test-Path x; Get-FileHash a.bin", "Get-ChildItem | Where-Object { $_.Length -gt 5 -and -not $_.PSIsContainer } | ForEach-Object { $_.FullName }",
                     "[Console]::OutputEncoding=[Text.UTF8Encoding]::new($false); $ErrorActionPreference='Stop'; Get-Content a.txt 2>$null", "[Console]::OutputEncoding = [System.Text.Encoding]::UTF8\nls", "node --version", "python -V", "cd sub; dir", "rg -n foo src", "Get-Content a.txt; exit 0"):
            with self.subTest(text): self.assertTrue(commands.looks(text, "powershell", ROOT))
        for text in ("dir /b", "chcp 65001 >nul & type a.txt", "@echo off\ntype a.txt | findstr /n x", 'type "a b.txt" 2>&1', "git status", "where git", "node -v"):
            with self.subTest(text): self.assertTrue(commands.looks(text, "cmd", ROOT/"src"))

    def test_anything_else_waits_its_turn(self):
        for text in ("", "echo x", "Write-Output x", "python a.py", "npm test", "Get-Content a.txt > b.txt", "Get-Content a.txt | Out-File b.txt", "Get-Content a.txt | Set-Content b.txt", "Get-ChildItem | Remove-Item", "Get-ChildItem | ForEach-Object { $_.Delete() }",
                     "Get-ChildItem | ForEach-Object Delete", "Get-ChildItem | % { $_.IsReadOnly = $true }", "$x = Get-Content a.txt", "Get-Content (New-Item b.txt)", 'Get-Content "$(New-Item b.txt)"', "Get-Content a.txt; & $cmd", ". .\\a.ps1; ls", "ls; .\\git.exe status", "ls; 'x'",
                     "git checkout .", "git add a.txt; git status", "git branch neu", "git branch -d a", "git tag v1", "git diff --output=x.txt", "git diff --outp=x.txt", "git -c core.pager=x log", "git diff --ext-diff", "git grep -Oless x", "git stash", "git stash pop", "git config user.name x", "git fetch", "git",
                     "rg --pre x y", "Get-Content a.txt | Tee-Object b.txt", "sort.exe a.txt /o b.txt; ls", "Get-Content \u2018a\u2019; ls", "Get-Content 'a\u2019; Remove-Item x; \u2018b'", "ls `\n; rm x", "[IO.File]::Delete('x'); ls", "Get-ChildItem @args", "node -e 1", "node", "cmd /c dir", "powershell ls", "Invoke-Expression ls", "Start-Process ls", 7, None):
            with self.subTest(text): self.assertFalse(commands.looks(text, "powershell", ROOT))
        for text in ("echo x> a.txt", "type a.txt > b.txt", "dir & del a.txt", "if exist a.txt del a.txt", "for %i in (*) do type %i", "type %X%", "dir ^& del x", "sort a.txt /o b.txt", "cd sub & git status", "call a.cmd", "a.cmd", "dir | more.txt", "(dir)", 'type "a" & "b.cmd"'):
            with self.subTest(text): self.assertFalse(commands.looks(text, "cmd", ROOT/"src"))
        self.assertFalse(commands.looks("dir", "bash", ROOT)); self.assertFalse(commands.looks("dir; "+"x"*5000, "powershell", ROOT))

    def test_a_program_of_the_project_with_a_known_name(self):
        import tempfile
        with tempfile.TemporaryDirectory(dir=ROOT) as folder:
            self.assertTrue(commands.looks("git status", "cmd", folder)); (Path(folder)/"git.cmd").write_text("x"); self.assertFalse(commands.looks("git status", "cmd", folder))
            self.assertTrue(commands.looks("dir", "cmd", folder)); self.assertTrue(commands.looks("git status", "powershell", folder))  # PowerShell does not look there


def notes(base):
    """[(path, original, after)] in the order they were written."""
    rows = []
    for file in sorted(base.glob("*/inbox/*.tsv"), key=lambda p: p.name):
        part = file.read_text("utf-8").split("\n")[0].split("\t"); rows.append((part[5].replace("\\", "/"), part[0], part[1]))
    return rows


def folded(rows):
    """{path: (original, last, somebody else was in between)}, as the undo engine takes them in."""
    out = {}
    for path, before, after in rows:
        first, last, mixed = out.get(path, ("", "", False)); opened = path in out and first != last
        out[path] = (first, after, mixed or before != last and after != last) if opened else (before, after, False)
    return out


class Originals(Base):
    """Commands that overlap: what is recorded is what was there before the first of them, once, and never a half written state."""
    def setUp(self):
        super().setUp(); self.p = self.projects/"项目"
        for n in ("a.txt", "甲/a.txt", "甲/b.txt", "甲/深/c.txt", "乙/a.txt"): self.put(n, "原 "+n)
        self.addCleanup(changes._shared.clear)

    def put(self, name, text): path = self.p/name; path.parent.mkdir(parents=True, exist_ok=True); path.write_text(text, "utf-8")

    def sha(self, text): return f.digest(text.encode())

    def start(self, scope="", reads=False, job=None): return changes.remember("项目", self.p, scope, changes.WIDE, job or os.urandom(16).hex(), reads)

    def end(self, kept, lost=None): return changes.collect("项目", self.p, kept, lost)

    def notes(self): return notes(self.base/"changes")

    def running(self): return list((self.base/"changes").glob("*/running-*.json"))

    def test_the_folder_ends_first(self):
        top = self.start(); self.put("甲/a.txt", "写了一半"); sub = self.start("甲"); self.put("甲/a.txt", "写完"); self.put("甲/b.txt", "改"); self.put("a.txt", "改")
        self.assertEqual(self.sha("原 甲/a.txt"), sub["甲/a.txt"][0]); self.assertEqual(2, self.end(sub)); self.assertEqual(3, self.end(top)); rows = self.notes(); self.assertEqual(3, len(rows))
        self.assertEqual({n: (self.sha("原 "+n), self.sha(t), False) for n, t in (("甲/a.txt", "写完"), ("甲/b.txt", "改"), ("a.txt", "改"))}, folded(rows)); self.assertEqual([], self.running())

    def test_the_top_ends_first(self):
        top = self.start(); self.put("甲/a.txt", "一"); sub = self.start("甲"); self.assertEqual(1, self.end(top)); self.put("甲/a.txt", "二"); (self.p/"甲/b.txt").unlink(); self.put("甲/新.txt", "新")
        self.assertEqual(3, self.end(sub)); now = folded(self.notes())
        self.assertEqual({"甲/a.txt": (self.sha("原 甲/a.txt"), self.sha("二"), False), "甲/b.txt": (self.sha("原 甲/b.txt"), "", False), "甲/新.txt": ("", self.sha("新"), False)}, now)

    def test_new_and_removed_before_the_second_began(self):
        top = self.start(); self.put("甲/新.txt", "半"); (self.p/"甲/b.txt").unlink(); sub = self.start("甲"); self.assertEqual(0, self.end(sub))  # not its work, but on record
        self.put("甲/新.txt", "好"); self.assertEqual(2, self.end(top)); self.assertEqual({"甲/新.txt": ("", self.sha("好"), False), "甲/b.txt": (self.sha("原 甲/b.txt"), "", False)}, folded(self.notes()))

    def test_real_undo(self):
        top = self.start(); self.put("甲/a.txt", "写了一半"); self.put("甲/新.txt", "x"); sub = self.start("甲"); self.put("甲/a.txt", "写完"); self.end(sub); self.put("甲/a.txt", "又改"); self.put("乙/a.txt", "改"); self.end(top)
        listed = self.review("项目")["changes"]; self.assertEqual({"甲/a.txt": "Modified", "甲/新.txt": "Added", "乙/a.txt": "Modified"}, {c["path"].replace("\\", "/"): c["kind"] for c in listed})
        self.assertEqual([], self.review("项目", "undo", "*")["changes"]); self.assertEqual(["原 甲/a.txt", "原 乙/a.txt", False], [(self.p/"甲/a.txt").read_text("utf-8"), (self.p/"乙/a.txt").read_text("utf-8"), (self.p/"甲/新.txt").exists()])

    def test_folders_that_are_left_out_are_not_taken_for_new(self):
        """A command at the top does not look into bin of a build. One that begins there does, and must not think the files are new."""
        self.put("甲/x.csproj", "<Project/>"); self.put("甲/bin/alt.dll", "alt"); top = self.start(); self.assertNotIn("甲/bin/alt.dll", top); inner = self.start("甲/bin"); self.assertEqual(self.sha("alt"), inner["甲/bin/alt.dll"][0])
        self.assertEqual(0, self.end(inner)); self.assertEqual([], self.notes()); inner = self.start("甲/bin"); self.put("甲/bin/alt.dll", "neu"); self.assertEqual((1, 0), (self.end(inner), self.end(top)))
        self.assertEqual([("甲/bin/alt.dll", self.sha("alt"), self.sha("neu"))], self.notes())

    def test_capital_letters_of_a_folder(self):
        self.put("Src/a.txt", "原"); top = self.start(); self.put("Src/a.txt", "半"); sub = self.start("sRC"); self.assertEqual(self.sha("原"), sub["Src/a.txt"][0]); self.put("Src/a.txt", "好"); self.end(sub); self.end(top)
        self.assertEqual({"Src/a.txt": (self.sha("原"), self.sha("好"), False)}, folded(self.notes()))

    def test_after_a_restart_of_the_service(self):
        top, sub = self.start(job="1"*32), None; self.put("甲/a.txt", "半"); sub = self.start("甲", job="2"*32); third = self.start("乙", job="3"*32); self.put("乙/a.txt", "改"); self.end(third)
        changes._shared.clear(); self.assertEqual(2, len(self.running())); self.put("甲/a.txt", "好")  # everything in memory is gone, the commands went on
        top, sub = changes.remembered("项目", self.p, "", "1"*32), changes.remembered("项目", self.p, "甲", "2"*32); self.assertEqual(self.sha("改"), top["乙/a.txt"][0])
        self.assertEqual(1, self.end(sub)); self.end(top); self.assertEqual({"甲/a.txt": (self.sha("原 甲/a.txt"), self.sha("好"), False), "乙/a.txt": (self.sha("原 乙/a.txt"), self.sha("改"), False)}, folded(self.notes())); self.assertEqual([], self.running())

    def test_a_file_without_original_is_still_told(self):
        with patch.object(f.fmt, "MAX", 100):
            self.put("甲/groß.bin", "0"*200); top, sub = self.start(), self.start("甲"); self.put("甲/groß.bin", "1"*300); lost = []; self.assertEqual(1, self.end(sub, lost)); self.assertEqual(["甲/groß.bin"], lost); self.end(top)

    def test_who_only_read_is_not_blamed(self):
        reads = self.start(reads=True); self.assertFalse(reads.shared); other = self.start(reads=True); self.assertFalse(reads.shared); top = self.start("甲"); self.assertTrue(reads.shared and other.shared); self.assertFalse(top.shared)
        for k in (reads, other, top): self.end(k)

    def test_the_second_waits_until_the_first_has_looked(self):
        """Before that nobody may change anything, also not in a folder below."""
        real, looking, go = changes._walk, threading.Event(), threading.Event()
        def slow(*a, **k): looking.set(); go.wait(10); return real(*a, **k)
        with ThreadPoolExecutor(3) as pool:
            with patch.object(changes, "_walk", slow): one = pool.submit(self.start); self.assertTrue(looking.wait(5))
            two, aside = pool.submit(self.start, "甲"), pool.submit(self.start, "乙"); time.sleep(.3); self.assertFalse(two.done() or aside.done()); go.set(); kept = [x.result(10) for x in (one, two, aside)]
        for k in kept: self.end(k)
        with ThreadPoolExecutor(2) as pool:  # one that fails holds up nobody
            with patch.object(changes, "WIDE", (0, 1, 5)): self.assertIsNone(self.start())
            self.assertIsNotNone(pool.submit(self.start, "甲").result(5))

    def test_many_at_once(self):
        """Six commands with overlapping folders change, remove and create the same files without any order, forty times each."""
        before = {p.relative_to(self.p).as_posix(): f.digest(p.read_bytes()) for p in self.p.rglob("*") if p.is_file()}; names = [*before, "新.txt", "甲/新.txt", "甲/深/新.txt", "乙/新.txt"]; errors = []
        def work(k):
            dice = random.Random(k)
            for i in range(40):
                scope = dice.choice(("", "", "甲", "甲/深", "乙")); kept = self.start(scope); mine = [n for n in names if n.startswith(scope)]
                try:
                    for n in dice.sample(mine, 1+dice.randrange(len(mine))):
                        try: (self.p/n).unlink() if dice.random() < .2 else self.put(n, f"{k}-{i}-"*dice.randrange(1, 400))
                        except OSError: pass  # another one holds it at this moment
                    self.end(kept)
                except Exception as e: errors.append(repr(e)); changes.let_go(kept)
        with ThreadPoolExecutor(6) as pool: list(pool.map(work, range(6)))
        self.end(self.start()); self.assertEqual([], errors[:3]); now = folded(self.notes()); self.assertEqual([], self.running()); wrong = []
        for n in names:
            is_ = f.digest((self.p/n).read_bytes()) if (self.p/n).exists() else ""; first, last, mixed = now.get(n, (before.get(n, ""),)*2+(False,))
            if first == last: first = before.get(n, "")  # back to how it was: closed, and the next change opens it anew
            if (first, last, mixed) != (before.get(n, ""), is_, False): wrong.append((n, first == before.get(n, ""), last == is_, mixed))
        print(f"NOTE 240 overlapping commands, {len(self.notes())} notes"); self.assertEqual([], wrong)


class Admission(Base):
    """Clients up to 1.4.1 keep their own waiting line and are told no. Now only when there is a reason."""
    def setUp(self):
        super().setUp(); self.p = self.projects/"项目"; (self.p/"甲/深").mkdir(parents=True); (self.p/"乙").mkdir(); grants.set_host_requests(self.p, True)
        self.enterContext(patch.object(ps, "_confirm_host", return_value=True)); self.enterContext(patch.object(ps.jobs, "memory", lambda: (16 << 30, 8 << 30))); self.addCleanup(self.calm)

    def calm(self):
        for job in list(ps._host):
            try: ps.dispatch("cancel", job_id=job)
            except ValueError: pass
        end = time.monotonic()+15
        while ps._host and time.monotonic() < end: time.sleep(.05)

    def ask(self, text=pause(20), **more): return self.command("项目", text, **more)["job_id"]

    def refused(self, by, **more):
        with self.assertRaisesRegex(ValueError, "^another command job is currently running: "+by+"$"): self.ask(**more)

    def test_only_the_same_folder_is_refused(self):
        first = self.ask(cwd="甲"); self.refused(first, cwd="甲"); self.refused(first, cwd="甲/深"); self.ask(cwd="乙"); top = self.ask(); self.refused(top)
        for more in (dict(text="type nul", reads_only=True, cwd="甲"), dict(text="dir /b", cwd="甲"), dict(text="dir")): self.assertEqual("completed", self.finish(dict(job_id=self.ask(**more)))["state"], more)
        for job in (first, top): self.assertEqual("running", self.call("project_command", action="status", job_id=job)["state"])

    def test_no_place_left(self):
        with patch.multiple(ps.jobs, PARALLEL=2, READERS=1):
            first = self.ask(cwd="甲"); self.ask(cwd="乙"); self.refused(first); reader = self.ask(reads_only=True); self.refused(reader, reads_only=True)

    def test_a_suggestion_that_came_in_meanwhile(self):
        """Commands share the turn of their project, but nobody joins once a change waits for the owner."""
        import review_batches as rb
        with ps._project_turn(self.p, "x"):
            with ps._project_turn(self.p, "x"): pass
            with patch.object(rb, "no_pending", side_effect=ValueError("等确认")), self.assertRaisesRegex(ValueError, "等确认"):
                with ps._project_turn(self.p, "x"): self.fail("joined")
            with self.assertRaisesRegex(ValueError, "正在运行"), rb.command(self.p): self.fail("a review came in between")
        with rb.command(self.p): pass


class Offline(Work):
    """Without network Windows itself decides who may write where. Whoever ends first must not take that away from the other."""
    def test_the_other_goes_on_writing(self):
        grants.set_autonomous(self.p, True); (self.p/"甲").mkdir(); (self.p/"a.txt").write_text("原", "utf8"); wait = "Set-Content {0}-1 1; while(-not (Test-Path (Join-Path $env:PROJECT_ROOT {0}-go))) {{ Start-Sleep -Milliseconds 50 }}; Set-Content {1} 1; Set-Content {0}-2 1"
        for k, first in enumerate(("top", "sub")):
            jobs_ = dict(top=self.run_(wait.format(f"top{k}", f"甲/von-oben{k}")), sub=self.run_(wait.format(f"sub{k}", f"tief{k}"), cwd="甲")); self.later(lambda: (self.p/f"top{k}-1").exists() and (self.p/f"甲/sub{k}-1").exists())
            row = self.finish(self.run_("Get-ChildItem | Select-Object -ExpandProperty Name", cwd="甲")); self.assertEqual(("completed", True), (row["state"], f"sub{k}-1" in row["stdout"]), row)  # nobody marked it, and it does not wait
            for name in (first, "sub" if first == "top" else "top"): (self.p/f"{name}{k}-go").write_text("1"); row = self.finish(jobs_[name]); self.assertEqual(("completed", ""), (row["state"], row["stderr"]), row)
            self.assertTrue(all((self.p/n).exists() for n in (f"top{k}-2", f"甲/von-oben{k}", f"甲/sub{k}-2", f"甲/tief{k}")))
        # The strict worker can write only within its own folder. The standard local
        # worker snapshots the entire small project, including the coordination file
        # created at the root while only the child was active.
        if not f.strict():
            self.assertIn("sub0-go", self.kinds("项目"))
            self.review("项目", "undo", "*")
            self.assertEqual({"a.txt"}, {p.name for p in self.p.rglob("*") if p.is_file()})
            self.review("项目", "toggle", 0)
            self.assertEqual("1", (self.p/"sub0-go").read_text())
            return
        self.review("项目", "undo", "*"); self.assertEqual({"a.txt", "sub0-go"}, {p.name for p in self.p.rglob("*") if p.is_file()})


class Together(Case):
    """Several sessions, real processes."""
    def step(self, tag, seconds=2): return f"type nul > {tag}-1.txt & {pause(seconds)} & type nul > {tag}-2.txt"

    def when(self, path): return self.at(path).stat().st_mtime

    def running(self, s, jobs_): return [self.status(s, j)["state"] for j in jobs_] == ["running"]*len(jobs_)

    def test_sessions_in_folders_of_one_project(self):
        """Six sessions, each in a folder of its own, and one at the top. The second one in a folder waits."""
        s = [self.session() for _ in range(4)]; folders = [f"模块 {i}" for i in range(6)]; name = NAMES[0]
        for n in folders: (self.at(name)/n).mkdir()
        began = time.monotonic()
        with ThreadPoolExecutor(4) as pool:
            work = list(pool.map(lambda i: self.run_(s[i % 4], name, self.step("a", 3), cwd=folders[i]), range(6))); top = self.run_(s[0], name, self.step("顶", 3)); late = self.run_(s[1], name, self.step("b", 0), cwd=folders[2])
            self.soon(lambda: self.status(s[2], late)["state"] == "queued" and "一个接一个" in self.status(s[2], late)["hint"]); rows = [self.until(s[3], j) for j in (*work, top, late)]
        self.assertEqual(["completed"]*8, [r["state"] for r in rows], rows); places = [f"{name}/{n}/a" for n in folders]+[f"{name}/顶"]; starts, ends = [self.when(p+"-1.txt") for p in places], [self.when(p+"-2.txt") for p in places]
        print(f"NOTE 7 commands of 3 s in one project: all together for {min(ends)-max(starts):.1f} s, everything done after {time.monotonic()-began:.1f} s")
        self.assertGreater(min(ends), max(starts)); self.assertGreaterEqual(self.when(f"{name}/{folders[2]}/b-1.txt"), self.when(f"{name}/{folders[2]}/a-2.txt"))

    def test_eight_long_commands_do_not_hold_up_a_look(self):
        s = [self.session() for _ in range(3)]; self.at(NAMES[0]+"/资料.txt").write_text("内容", "utf-8")
        long = [self.run_(s[i % 3], NAMES[i], pause(40)) for i in range(8)]; self.soon(lambda: self.running(s[0], long)); ninth = self.run_(s[0], NAMES[8], pause(40)); began, took = time.monotonic(), []
        for i in range(6):  # half of them marked, half of them only recognised, also in a project where long work runs
            t = time.monotonic(); row = self.until(s[i % 3], self.run_(s[i % 3], NAMES[0], "type 资料.txt", **(dict(reads_only=True) if i % 2 else {}))); took.append(time.monotonic()-t); self.assertEqual(("completed", "内容"), (row["state"], row["stdout"].strip()), row)
        self.assertTrue(self.running(s[0], long)); self.assertEqual("queued", self.status(s[1], ninth)["state"]); print(f"NOTE beside eight long commands: six looks done after {time.monotonic()-began:.1f} s, slowest {max(took):.1f} s, the ninth long one still waits")
        self.assertLess(max(took), 10)
        for j in (ninth, *long): self.assertIsNone(s[0].call("project_command", action="cancel", job_id=j)[1])
        self.assertEqual(["cancelled"]*9, [self.until(s[1], j)["state"] for j in (ninth, *long)])

    def test_one_is_cancelled_the_others_go_on(self):
        s = [self.session() for _ in range(3)]; name = NAMES[0]; folders = "甲乙丙"
        for n in folders: (self.at(name)/n).mkdir()
        child = f"start \"\" /b cmd /c \"{pause(5)} & echo late> 晚.txt\" & {pause(30)}"
        long = self.run_(s[0], name, child, cwd="甲"); others = [self.run_(s[i], name, f"{pause(6)} & echo 到底> 完.txt", cwd=folders[i]) for i in (1, 2)]; top = self.run_(s[1], name, f"{pause(6)} & echo 到底> 完.txt"); far = self.run_(s[2], NAMES[1], f"{pause(6)} & echo 到底> 完.txt")
        waits, gone = self.run_(s[1], name, "echo 后来> 后来.txt", cwd="甲"), self.run_(s[2], name, "echo no> 不该有.txt", cwd="甲"); self.soon(lambda: self.running(s[0], [long, *others, top, far])); self.assertEqual("queued", self.status(s[0], waits)["state"])
        self.assertIsNone(s[2].call("project_command", action="cancel", job_id=gone)[1]); self.assertEqual("cancelled", self.until(s[0], gone)["state"]); t = time.monotonic(); self.assertIsNone(s[1].call("project_command", action="cancel", job_id=long)[1])
        self.assertEqual("cancelled", self.until(s[0], long)["state"]); self.assertLess(time.monotonic()-t, 4); self.assertEqual("completed", self.until(s[0], waits)["state"]); self.assertTrue(self.running(s[0], [*others, top, far]))
        self.assertEqual(["completed"]*4, [self.until(s[2], j)["state"] for j in (*others, top, far)]); self.assertEqual(["到底"]*4, [self.at(p+"/完.txt").read_text("utf-8").strip() for p in (name+"/乙", name+"/丙", name, NAMES[1])])
        self.assertFalse(self.at(name+"/甲/不该有.txt").exists() or self.at(name+"/甲/晚.txt").exists())

    def test_originals_when_the_service_is_killed_between_two_commands(self):
        """The top writes in a folder where another command works, the service goes away, both end while it is back."""
        s = self.session(); name = NAMES[0]; (self.at(name)/"甲").mkdir(); self.at(name+"/甲/a.txt").write_text("原", "utf-8"); original = f.digest("原".encode())
        top = self.run_(s, name, f"echo 半> 甲\\a.txt & {pause(5)} & echo 顶> 顶.txt"); self.soon(lambda: self.at(name+"/甲/a.txt").read_bytes() != "原".encode()); sub = self.run_(s, name, f"{pause(3)} & echo 好> a.txt", cwd="甲")
        self.soon(lambda: self.running(s, [top, sub])); time.sleep(.5); self.lab.stop(); self.lab.start(); s = self.session(); rows = [self.until(s, j) for j in (sub, top)]; self.assertEqual(["completed"]*2, [r["state"] for r in rows], rows)
        self.assertEqual([1, 2], [r["changed_files"] for r in rows], rows); now = folded(notes(self.lab.base/"changes")); self.assertEqual((original, f.digest(self.at(name+"/甲/a.txt").read_bytes()), False), now["甲/a.txt"]); self.assertEqual({"甲/a.txt", "顶.txt"}, set(now))


if __name__ == "__main__": unittest.main()
