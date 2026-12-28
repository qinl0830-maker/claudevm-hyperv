"""Working copies and confined commands on the workstation, with real processes, locks and the real kernel. Only the Windows side is
a stand-in here. test_autonomy.py runs the same module against the real one. Runs on the Ubuntu workstation only."""
import base64, contextlib, hashlib, importlib.util, json, os, re, shutil, signal, socket, subprocess, sys, tempfile, threading, time, unittest
from pathlib import Path
from unittest.mock import patch
HERE = Path(__file__).resolve().parent


def part(name):
    return next(p for p in (HERE/name, *HERE.glob("src/*/dev/"+name)) if p.is_file())


STAND_IN = r'''
import base64, hashlib, json, os, sys, zlib
from pathlib import Path
sys.path.insert(0, %(here)r)
WINDOWS, LOG = Path(%(windows)r), Path(%(windows)r+".log")
sha = lambda d: hashlib.sha256(d).hexdigest()
tickets = {}
class Refused(Exception): pass
def ask(step, **a):
    """What copies.py on Windows answers."""
    with LOG.open("a") as log: log.write(step+"\n")
    if step == "part": tickets[a["ticket"]] = tickets.get(a["ticket"], b"")+base64.b64decode(a["data"]); return dict(received=1)
    path = WINDOWS/a["path"]
    if step == "fetch":
        data = path.read_bytes(); end = min(len(data), a["offset"]+1000000)
        return dict(sha256=sha(data), size=len(data), data=base64.b64encode(data[a["offset"]:end]).decode(), next_offset=end if end < len(data) else None)
    if not path.is_dir(): raise Refused("找不到这个项目")
    files = {p.relative_to(path).as_posix(): p for p in path.rglob("*") if p.is_file() and not {"node_modules", ".git"} & set(p.parts)}
    if step == "tree": return dict(pack=base64.b64encode(zlib.compress(json.dumps(dict(files={n: dict(sha=sha(p.read_bytes()), size=p.stat().st_size) for n, p in files.items() if n != ".env"}, left=[[".env", "密钥文件"]] if ".env" in files else [])).encode())).decode())
    if step == "many":
        out, large, size, body = {}, [], 0, []
        for n in a["names"]:
            data = files[n].read_bytes()
            if len(data) > 500000: large.append(n); continue
            if size+len(data) > 1000000: break
            size += len(data); body.append(zlib.compress(data)); out[n] = dict(sha=sha(data), size=len(data), packed=len(body[-1]), masked=False)
        return dict(files=out, large=large, left={}, body=base64.b64encode(b"".join(body)).decode())
    if step == "apply":
        assert len(a["order"]) == 32
        hook = WINDOWS.with_name("hook")
        if hook.exists(): name, _, text = hook.read_text().partition("\n"); hook.unlink(); (path/name).write_text(text)
        refused = {c["path"]: "双击就会运行的文件" for c in a["changes"] if c["path"].endswith(".exe")}
        if refused: return dict(refused=refused)
        for c in a["changes"]+a["remove"]:
            p = path/c["path"]
            if (sha(p.read_bytes()) if p.exists() else "new") != c["expected"]: return dict(state="changed", files=[c["path"]])
        for c in a["changes"]:
            t = a["tickets"][c["ticket"]]; data = tickets[t["id"]][c["offset"]:c["offset"]+c["size"]]; assert sha(tickets[t["id"]]) == t["sha256"] and sha(data) == c["sha256"]
            (path/c["path"]).parent.mkdir(parents=True, exist_ok=True); (path/c["path"]).write_bytes(data)
        if WINDOWS.with_name("granted").exists():
            for c in a["remove"]: (path/c["path"]).unlink()
        return dict(files={c["path"]: c["sha256"] for c in a["changes"]}, removed=WINDOWS.with_name("granted").exists() and bool(a["remove"]), undo="项目与改动")
    raise AssertionError(step)
if sys.argv[1:2] == ["--work"]:
    import workroom, toolbox
    try: workroom.work(sys.argv[2], ask, toolbox)
    except Refused as e: raise
'''


@unittest.skipUnless(sys.platform == "linux", "runs in the workstation")
class Room(unittest.TestCase):
    def setUp(self):
        self.top = Path(self.enterContext(tempfile.TemporaryDirectory(prefix="工作 间 ", dir=os.environ.get("ROOMS_TEST_FOLDER"))))
        self.home, self.windows, code = self.top/"home", self.top/"windows", self.top/"code"
        for d in (self.home, self.windows/"项目", code): d.mkdir(parents=True)
        shutil.copy(part("workroom.py"), code); shutil.copy(part("toolbox.py"), code)
        self.enterContext(patch.dict(os.environ, HOME=str(self.home)))
        self.bridge = code/"bridge.py"; self.bridge.write_text(STAND_IN % dict(here=str(code), windows=str(self.windows)))
        spec = importlib.util.spec_from_file_location("workroom_under_test", code/"workroom.py"); self.w = importlib.util.module_from_spec(spec); spec.loader.exec_module(self.w)
        names = {}; exec(compile(self.bridge.read_text(), "stand-in", "exec"), names); self.ask = names["ask"]
        self.p, self.copy = self.windows/"项目", self.home/"项目/项目"
        (self.top/"granted").touch()
        self.addCleanup(self.stop)

    def stop(self):
        for path in self.w._list():
            if self.w._alive(path): (path/"cancel").touch()
        end = time.monotonic()+15
        while any(self.w._alive(p) for p in self.w._list()) and time.monotonic() < end: time.sleep(.05)

    def put(self, name, text): path = self.p/name; path.parent.mkdir(parents=True, exist_ok=True); path.write_text(text, "utf8", newline="")
    def open(self): return self.w.project(self.ask, "open", "项目")
    def save(self): return self.w.project(self.ask, "save", "项目")
    def run_(self, command, **more): return self.w.start("项目", command, bridge=self.bridge, **more)

    def done(self, job, limit=60):
        end = time.monotonic()+limit
        while True:
            row = self.w.status(job, wait=5)
            if row["state"] not in self.w.PENDING: return row
            self.assertLess(time.monotonic(), end, row)

    def do(self, command, **more): return self.done(self.run_(command, **more))


class Copies(Room):
    def test_there_and_back(self):
        self.put("a.txt", "一\r\n二\r\n"); self.put("子/b.md", "b"); self.put(".env", "K=1"); self.put("node_modules/x.js", "no"); (self.p/"图.png").write_bytes(os.urandom(1200000))
        seen = self.open(); self.assertEqual((3, str(self.copy)), (seen["files"], seen["local_path"])); self.assertEqual([[".env", "密钥文件"]], seen["left_out"]); self.assertFalse((self.copy/".env").exists() or (self.copy/"node_modules").exists())
        self.assertEqual((self.p/"图.png").read_bytes(), (self.copy/"图.png").read_bytes()); self.assertEqual(b"\xe4\xb8\x80\r\n\xe4\xba\x8c\r\n", (self.copy/"a.txt").read_bytes())
        (self.copy/"a.txt").write_text("改过", "utf8"); (self.copy/"新").mkdir(); (self.copy/"新/c.txt").write_text("c"); (self.copy/"子/b.md").unlink(); (self.copy/"build.exe").write_bytes(b"MZ\0"); (self.copy/"node_modules").mkdir(); (self.copy/"node_modules/y.js").write_text("y")
        state = self.w.project(self.ask, "status", "项目"); self.assertEqual((["a.txt"], ["子/b.md"]), (state["changed"], state["removed"])); self.assertEqual({"新/c.txt", "build.exe"}, set(state["new"]))
        done = self.save(); self.assertEqual(("saved", 2, ["子/b.md"], ["build.exe"]), (done["state"], done["saved"], done["removed"], list(done["left_here"])), done)
        self.assertEqual("改过", (self.p/"a.txt").read_text("utf8")); self.assertEqual("c", (self.p/"新/c.txt").read_text()); self.assertFalse((self.p/"子/b.md").exists() or (self.p/"build.exe").exists() or (self.p/"node_modules/y.js").exists())
        self.assertEqual(0, self.save()["saved"])

    def test_both_sides_changed(self):
        lines = [f"第 {i} 行" for i in range(30)]; self.put("a.txt", "\n".join(lines)+"\n"); self.put("b.txt", "原\n"); (self.p/"c.bin").write_bytes(b"\0\1"); self.open()
        (self.copy/"a.txt").write_text("\n".join(["我改的", *lines[1:]])+"\n"); (self.copy/"b.txt").write_text("工作机\n"); (self.copy/"c.bin").write_bytes(b"\0mine")
        self.put("a.txt", "\n".join([*lines[:-1], "他改的"])+"\n"); self.put("b.txt", "本机\n"); (self.p/"c.bin").write_bytes(b"\0theirs")
        done = self.save(); self.assertEqual(("conflict", {"b.txt", "c.bin"}), (done["state"], set(done["conflicts"])), done); self.assertEqual("本机\n", (self.p/"b.txt").read_text()); self.assertTrue((self.p/"a.txt").read_text().startswith("第 0"))
        both = (self.copy/"a.txt").read_text(); self.assertTrue(both.startswith("我改的") and both.endswith("他改的\n"), both)
        text = (self.copy/"b.txt").read_text(); self.assertTrue("工作机\n" in text and "本机\n" in text and "<<<<<<< 工作机" in text)
        self.assertEqual("conflict", self.save()["state"]); (self.copy/"b.txt").write_text("合好了\n"); (self.copy/("c.bin"+self.w.THEIRS)).unlink()
        done = self.save(); self.assertEqual(("saved", 3), (done["state"], done["saved"]), done); self.assertEqual(("合好了\n", b"\0mine", both), ((self.p/"b.txt").read_text(), (self.p/"c.bin").read_bytes(), (self.p/"a.txt").read_text()))

    def test_changed_on_windows_at_the_last_moment(self):
        self.put("a.txt", "1\n2\n3\n4\n5\n"); self.open(); (self.copy/"a.txt").write_text("一\n2\n3\n4\n5\n"); (self.top/"hook").write_text("a.txt\n1\n2\n3\n4\n五\n")
        done = self.save(); self.assertEqual("saved", done["state"], done); self.assertEqual("一\n2\n3\n4\n五\n", (self.p/"a.txt").read_text())

    def test_removed_copy_removes_nothing(self):
        self.put("a.txt", "1"); self.open(); shutil.rmtree(self.copy); done = self.save(); self.assertEqual(("saved", 0), (done["state"], done["saved"])); self.assertEqual("1", (self.p/"a.txt").read_text()); self.assertEqual("1", (self.copy/"a.txt").read_text())

    def test_deleting_needs_the_grant(self):
        (self.top/"granted").unlink(); self.put("a.txt", "1"); self.put("b.txt", "1"); self.open(); (self.copy/"a.txt").unlink(); (self.copy/"b.txt").write_text("2")
        done = self.save(); self.assertEqual((["a.txt"], 1), (done["not_removed"], done["saved"]), done); self.assertTrue((self.p/"a.txt").exists())

    def test_links_do_not_lead_out(self):
        self.put("d/a.txt", "1"); self.open(); other = self.top/"other"; other.mkdir(); shutil.rmtree(self.copy/"d"); (self.copy/"d").symlink_to(other); self.put("d/a.txt", "2")
        with self.assertRaisesRegex(self.w.Problem, "链接"): self.open()
        self.assertEqual([], list(other.iterdir()))

    def test_names(self):
        for bad in ("", "../x", "a/../b", ".ssh", None, 5, "a\nb", " a"):
            with self.subTest(bad), self.assertRaises(self.w.Problem): self.w.project(self.ask, "open", bad)


class Commands(Room):
    def loopback_only(self):
        # Independent of workroom.network(): a guest without a NIC must enforce the offline branch.
        return {name for _, name in socket.if_nameindex()} == {"lo"}

    def test_work_with_the_newest_files_and_hand_in(self):
        self.put("计算.py", "print(6*7)\nopen('结果.txt','w').write('好')\n"); row = self.do("python3 计算.py")
        self.assertEqual(("completed", 0, "42\n", 1), (row["state"], row["exit_code"], row["stdout"], row["handed_in"]["saved"]), row); self.assertEqual("好", (self.p/"结果.txt").read_text())
        if self.loopback_only():
            self.assertFalse(self.w.network())
            self.assertEqual(("工作机", "已断网"), (row["place"], row["network"]))
            self.assertIn("断网", row["network_note"])
        else:
            self.assertEqual(("工作机", "工作机的固定出口"), (row["place"], row["network"]))
        self.put("计算.py", "import sys\nopen('结果.txt','w').write('坏')\nsys.exit(3)\n"); row = self.do("python3 计算.py")
        self.assertEqual(("failed", 3, ["结果.txt"]), (row["state"], row["exit_code"], row["kept_here"]), row); self.assertEqual("好", (self.p/"结果.txt").read_text())

    def test_confined(self):
        secret = self.home/".config/Claude/sign-in"; secret.parent.mkdir(parents=True); secret.write_text("geheim"); (self.top/"outside.txt").write_text("draussen"); self.put("a.txt", "1")
        server = socket.socket(socket.AF_UNIX); address = str(self.top/"s"); server.bind(address); server.listen(); self.addCleanup(server.close)
        probe = f"""import os,socket,json,subprocess,multiprocessing as m
def t(f):
    try: return str(f())[:80]
    except Exception as e: return type(e).__name__
r=dict(secret=t(lambda:open({str(secret)!r}).read()), outside=t(lambda:open({str(self.top/'outside.txt')!r}).read()), write=t(lambda:open({str(self.top/'made.txt')!r},'w')), home=t(lambda:os.listdir({str(self.home)!r})),
 local=t(lambda:socket.socket(socket.AF_UNIX)), windows=t(lambda:socket.socket(40,socket.SOCK_STREAM)), pair=t(lambda:len(socket.socketpair())), datagram=t(lambda:socket.socketpair(socket.AF_UNIX,socket.SOCK_DGRAM)),
 environ=t(lambda:open('/proc/{os.getpid()}/environ').read()), link=t(lambda:os.symlink({str(secret)!r},'l') or open('l').read()), hard=t(lambda:os.link({str(self.top/'outside.txt')!r},'h')), tmp=t(lambda:open('/tmp/cvm-x','w')),
 key=t(lambda:os.open('/dev/mem',os.O_RDONLY)), sudo=subprocess.run(['sudo','-n','true'],capture_output=True).returncode!=0, inet=t(lambda:socket.socket().close()), own=t(lambda:open('b.txt','w').write('x')), home2=t(lambda:open(os.environ['HOME']+'/x','w').write('y')),
 child=subprocess.run(['cat',{str(secret)!r}],capture_output=True).returncode!=0)
if __name__=='__main__':
    with m.Pool(2) as p: r['pool']=p.map(abs,[-1,-2])
    print(json.dumps(r)); os.unlink('l')
"""
        self.put("probe.py", probe); row = self.do("python3 probe.py"); r = json.loads(row["stdout"] or "{}") if row["exit_code"] == 0 else self.fail(row)
        for name in ("secret", "outside", "write", "home", "local", "windows", "datagram", "environ", "link", "hard", "tmp", "key"): self.assertIn(r[name], ("PermissionError", "OSError"), (name, r))
        self.assertTrue(r["sudo"] and r["child"])
        inet = "PermissionError" if self.loopback_only() else "None"
        self.assertEqual(("2", inet, "1", "1", [1, 2]), (r["pair"], r["inet"], r["own"], r["home2"], r["pool"]), r)
        self.assertFalse((self.top/"made.txt").exists())

    def test_offline(self):
        self.put("n.py", "import socket\ntry: socket.socket(); print('open')\nexcept OSError as e: print(type(e).__name__)\n"); row = self.do("python3 n.py", offline=True); self.assertEqual(("PermissionError\n", "已断网"), (row["stdout"], row["network"]), row)

    def test_other_way_out_means_no_network(self):
        code = self.top/"code/workroom.py"; code.write_text(code.read_text().replace('!= {"lo", "cvmws0"}', '!= {"lo", "eth0"}')); self.put("n.py", "import socket\ntry: socket.socket(); print('open')\nexcept OSError as e: print(type(e).__name__)\n")
        row = self.do("python3 n.py"); self.assertEqual("PermissionError\n", row["stdout"]); self.assertIn("断网", row["network_note"])

    def test_side_by_side(self):
        for n in ("甲", "乙"): (self.windows/n).mkdir()
        def together(jobs, *words):
            rows = [self.done(j)["stdout"].split() for j in jobs]; self.assertEqual(list(words), [r[1] for r in rows], rows)
            self.assertLess(max(int(r[0]) for r in rows), min(int(r[2]) for r in rows), "one waited for the other")
        together([self.w.start(n, f"date +%s%N; sleep 2.5; echo {n}; date +%s%N", bridge=self.bridge) for n in ("甲", "乙")], "甲", "乙")
        self.put("a.txt", "1 "); self.do("true"); together([self.run_("date +%s%N; sleep 2.5; cat a.txt; date +%s%N", reads_only=True) for _ in range(3)], *"111")
        slow = self.run_("sleep 6; echo ende", reads_only=True); time.sleep(.5); began = time.monotonic(); self.assertEqual("completed", self.do("echo 0 > other.txt")["state"]); self.assertIn(self.w.status(slow)["state"], self.w.PENDING); self.done(slow)
        first = self.run_("sleep 1; echo 1 > order.txt"); time.sleep(.4); second = self.run_("echo 2 >> order.txt"); time.sleep(.3)
        waiting = self.w.status(second); self.assertEqual(("queued", 1), (waiting["state"], waiting["ahead"]), waiting); self.done(first); self.done(second); self.assertEqual("1\n2\n", (self.p/"order.txt").read_text())

    def test_reading_only_is_kept(self):
        self.put("a.txt", "1"); row = self.do("echo 2 > a.txt; cat a.txt", reads_only=True); self.assertEqual("1", (self.p/"a.txt").read_text()); self.assertEqual("1", (self.copy/"a.txt").read_text()); self.assertIn("Permission denied", row["stderr"])

    def test_stop_and_time_limit(self):
        own = "."+str(os.getpid()); job = self.run_(f"sleep 60{own} & setsid sleep 61{own} & echo da; sleep 62{own}"); end = time.monotonic()+10
        while self.w.status(job).get("stdout") != "da\n": self.assertLess(time.monotonic(), end); time.sleep(.05)
        began = time.monotonic(); self.w.cancel(job); row = self.done(job); self.assertEqual("cancelled", row["state"]); self.assertLess(time.monotonic()-began, 5)
        self.assertEqual("", subprocess.run(["pgrep", "-f", f"sleep 6[012][.]{own[1:]}$"], capture_output=True, text=True).stdout)
        row = self.do("echo x > half.txt; sleep 30", timeout=1); self.assertEqual(("timed_out", ["half.txt"]), (row["state"], row["kept_here"]), row); self.assertFalse((self.p/"half.txt").exists())

    def test_goes_on_when_the_session_is_gone(self):
        code = f"import sys; sys.path.insert(0, {str(self.top/'code')!r}); import workroom; print(workroom.start('项目', 'sleep 1.5; echo fertig > f.txt', bridge={str(self.bridge)!r}))"
        job = subprocess.run([sys.executable, "-B", "-c", code], capture_output=True, text=True, start_new_session=True).stdout.strip()
        self.assertEqual("completed", self.done(job)["state"]); self.assertEqual("fertig\n", (self.p/"f.txt").read_text()); self.assertIn(job, [r["job_id"] for r in self.w.jobs()["finished"]])

    def test_broken_off_and_run_again(self):
        job = self.run_("sleep 3; echo ok"); end = time.monotonic()+10
        while self.w.status(job)["state"] != "running": self.assertLess(time.monotonic(), end); time.sleep(.05)
        for pid in subprocess.run(["pgrep", "-f", job], capture_output=True, text=True).stdout.split(): os.kill(int(pid), signal.SIGKILL)
        subprocess.run(["pkill", "-f", "sleep 3; echo ok"]); state = json.loads((self.w._job(job)/"state.json").read_text()); state["created"] -= 10; (self.w._job(job)/"state.json").write_text(json.dumps(state))
        row = self.w.status(job); self.assertEqual("interrupted", row["state"], row); self.assertEqual("ok\n", self.done(self.w.again(job, self.bridge))["stdout"])

    def test_conflict_stops_before_the_command(self):
        self.put("a.txt", "0\n"); self.open(); (self.copy/"a.txt").write_text("1\n"); self.put("a.txt", "2\n"); row = self.do("echo run > r.txt"); self.assertEqual(("failed", "conflict"), (row["state"], row["reason"]), row); self.assertFalse((self.copy/"r.txt").exists())

    def test_missing_things_are_named(self):
        self.put("a.py", "import openpyxl_nicht_da"); row = self.do("python3 a.py"); self.assertIn("pip install", row["hint"]); row = self.do("gibtsnicht --x"); self.assertEqual(127, row["exit_code"]); self.assertIn("gibtsnicht", row["hint"])
        for bad in ("", None, "x"*70000):
            with self.assertRaises(self.w.Problem): self.run_(bad)
        with self.assertRaises(self.w.Problem): self.w.status("../x")
        row = self.do("pwd", folder="../.."); self.assertIn("cwd", row["error"])

    def test_broken_connection_is_explained(self):
        cut = "echo 'curl: (56) Recv failure: Connection reset by peer' >&2; exit 56"
        hint = self.do(cut)["hint"]
        if self.loopback_only():
            self.assertIn("没有网络", hint)
            self.assertNotIn("重跑", hint)
        else:
            self.assertRegex(hint, "固定出口.*重跑.*不要改到 Windows")
        self.assertIn("没有网络", self.do(cut, offline=True)["hint"])
        self.assertNotIn("hint", self.do(cut.replace("exit 56", "exit 0")))

    def test_failed_installation_is_taken_back(self):
        self.put("package.json", "{}"); self.do("mkdir -p node_modules/alt && echo gut > node_modules/alt/x.js && echo da > .venv-note"); fake = self.copy/"npm"; fake.write_text("#!/bin/sh\nrm -rf node_modules/alt; echo halb > node_modules/neu; exit 1\n"); fake.chmod(0o755)
        code = self.top/"code/workroom.py"; code.write_text(code.read_text().replace('    missing = _needs(', '    missing = [] and _needs('))
        row = self.do("PATH=.:$PATH; npm install x"); self.assertEqual("failed", row["state"], row); self.assertIn("恢复", row["packages"]); self.assertEqual("gut\n", (self.copy/"node_modules/alt/x.js").read_text()); self.assertFalse((self.copy/"node_modules/neu").exists())

    def test_windows_not_there(self):
        shutil.move(self.p, self.windows/"weg"); row = self.do("echo x"); self.assertEqual("failed", row["state"]); self.assertNotIn("stdout\": \"x", json.dumps(row))


class Sessions(Room):
    """The delivered bridge as Claude starts it. Only its line to Windows ends at the stand-in."""
    def setUp(self):
        super().setUp()
        text = part("client.in").read_text("utf8").replace("PAIR_KEY", "00"*32); mark = "if __name__==\"__main__\":"; self.assertEqual(1, text.count(mark))
        names = STAND_IN.split("if sys.argv[1:2]")[0] % dict(here=str(self.bridge.parent), windows=str(self.windows))
        (self.bridge.parent/"stand_in.py").write_text(names, "utf8")
        text = text.replace(mark, """
sys.path.insert(0, %r)
import stand_in
def _local_request(name,args,**more):
    try: return dict(ok=True, result=stand_in.ask(args.pop("step"), **args)) if name == "copy_file" else dict(ok=False, error="not here")
    except stand_in.Refused as e: return dict(ok=False, error=str(e))
""" % str(self.bridge.parent)+mark)
        (self.bridge.parent/"bridge.py").write_text(text, "utf8")

    def session(self, *asks):
        rows = [dict(jsonrpc="2.0", id=i, method=m, params=p) for i, (m, p) in enumerate((("initialize", {}), ("tools/list", {}), *(("tools/call", dict(name=n, arguments=a)) for n, a in asks)))]
        out = subprocess.run([sys.executable, "-I", "-B", str(self.bridge), "--stdio"], input="".join(json.dumps(r)+"\n" for r in rows), capture_output=True, text=True, timeout=90, env={"HOME": str(self.home), "PATH": "/usr/bin:/bin", "LANG": "C.UTF-8"})
        self.assertEqual("", out.stderr); found = [r["result"] for r in sorted(map(json.loads, out.stdout.splitlines()), key=lambda r: r["id"])]
        return found[0], {t["name"]: t for t in found[1]["tools"]}, [(r.get("isError", False), json.loads(r["content"][0]["text"]) if not r.get("isError") else r["content"][0]["text"]) for r in found[2:]]

    def test_a_new_session_knows_and_works(self):
        self.put("a.txt", "eins\n"); hello, tools, (ran, seen) = self.session(("workstation_run", dict(action="run", project="项目", command="echo zwei >> a.txt; cat a.txt")), ("workstation_run", dict(action="jobs")))
        self.assertIn("workstation_run", hello["instructions"]); self.assertIn("workstation_run", tools); self.assertEqual((False, "completed", "eins\nzwei\n"), (ran[0], ran[1]["state"], ran[1]["stdout"]), ran); self.assertEqual("eins\nzwei\n", (self.p/"a.txt").read_text())
        _, tools, (state, bad, wrong) = self.session(("workstation_project", dict(action="status", project="项目")), ("workstation_run", dict(action="run", project="没有", command="true")), ("workstation_run", dict(action="fly")))
        self.assertIn("项目", tools["workstation_project"]["description"]); self.assertEqual(str(self.copy), state[1]["local_path"]); self.assertEqual("failed", bad[1]["state"]); self.assertIn("找不到", bad[1]["error"]); self.assertTrue(wrong[0])

    def test_goes_on_after_claude_is_closed(self):
        self.put("a.txt", "1"); _, _, ((_, row),) = self.session(("workstation_run", dict(action="run", project="项目", command="sleep 2; echo fertig > b.txt", wait_sec=0))); self.assertIn(row["state"], self.w.PENDING)
        self.assertFalse((self.p/"b.txt").exists()); _, _, ((_, jobs),) = self.session(("workstation_run", dict(action="jobs"))); self.assertEqual([row["job_id"]], [j["job_id"] for j in jobs["active"]])
        _, _, ((_, end),) = self.session(("workstation_run", dict(action="status", job_id=row["job_id"], wait_sec=20))); self.assertEqual("completed", end["state"], end); self.assertEqual("fertig\n", (self.p/"b.txt").read_text())

    def test_two_sessions_at_once(self):
        self.put("a.txt", "x\n"*3); self.put("Makefile", "all:\n\tsleep 3; echo gebaut > fertig.txt\n"); self.w.project(self.ask, "open", "项目"); found = {}
        def one(): found["build"] = self.session(("workstation_run", dict(action="run", project="项目", command="sleep 3; echo gebaut > fertig.txt")))[2][0]
        def two():
            time.sleep(1.2); began = time.monotonic(); found["read"] = self.session(("workstation_run", dict(action="run", project="项目", command="grep -c x a.txt", reads_only=True)), ("workstation_project", dict(action="status", project="项目")))[2]; found["took"] = time.monotonic()-began; found["still"] = not (self.p/"fertig.txt").exists()
        threads = [threading.Thread(target=t) for t in (one, two)]; [t.start() for t in threads]; [t.join() for t in threads]
        self.assertEqual(("completed", "3\n"), (found["read"][0][1]["state"], found["read"][0][1]["stdout"])); self.assertTrue(found["still"], found)
        self.assertEqual("completed", found["build"][1]["state"]); self.assertEqual("项目", found["read"][1][1]["project"]); print(f"read while building: {found['took']:.1f} s")


if __name__ == "__main__": unittest.main()
