"""Several Claude sessions against a pretend Windows side. Runs on Linux only.

Usage: python3 queue_lanes.py <original client.py> <new client.py>
Both files are dev/client.in with PAIR_KEY replaced by 64 zeros.
Uses a private local socket name and a temporary folder. The real service, port, key and queue are never touched.
"""
import hmac, json, os, secrets, socket, subprocess, sys, tempfile, threading, time
from concurrent.futures import ThreadPoolExecutor

KEY = b"key used only by this test"

SESSION = r'''
import importlib.util, json, pathlib, socket, sys, types
path, port, queue = sys.argv[1], sys.argv[2], sys.argv[3]
spec = importlib.util.spec_from_file_location("bridge", path); bridge = importlib.util.module_from_spec(spec); spec.loader.exec_module(bridge)
class Local(socket.socket):
    def __init__(self, *_):
        super().__init__(socket.AF_UNIX, socket.SOCK_STREAM)
    def bind(self, _): super().bind(chr(0) + port)
    def settimeout(self, value): super().settimeout(min(value, 3) if value else value)
bridge.socket = types.SimpleNamespace(**{**vars(socket), "socket": Local})
bridge.KEY = b"key used only by this test"; bridge.QUEUE = pathlib.Path(queue); bridge.WAIT_STEP = 0.1
if len(sys.argv) > 4: bridge.serve(sys.stdin)
else:
    for line in sys.stdin: print(json.dumps(bridge.handle(json.loads(line))), flush=True)
'''


class Windows:
    """Connects to whichever session is listening, answers one request, and connects again."""

    def __init__(self, port, lanes=1):
        self.port, self.jobs, self.log, self.overlap, self.running = port, {}, [], 0, None
        self.lanes, self.known, self.side, self.most, self.finding = lanes, {}, 0, 0, threading.Lock()
        self.up, self.stop = True, False
        self.drop = None  # "before": hang up before reading a request. A command: hang up right after starting it.
        for _ in range(lanes): threading.Thread(target=self.loop, daemon=True).start()

    def loop(self):
        while not self.stop:
            if not self.up:
                time.sleep(0.01); continue
            try:
                with self.finding:
                    conn = socket.socket(socket.AF_UNIX); conn.settimeout(1)
                    try: conn.connect(chr(0) + self.port)
                    except OSError: conn.close(); raise
            except OSError:
                time.sleep(0.005); continue
            try:
                with conn, conn.makefile("rb") as f:
                    conn.settimeout(5)
                    if self.drop == "before":
                        self.drop = None; continue
                    challenge = secrets.token_hex(32).encode(); conn.sendall(challenge + b"\n")
                    line = f.readline()
                    if not line: continue
                    sig, data = line.rstrip(b"\n").split(b" ", 1)
                    assert hmac.compare_digest(sig, self.sign(challenge + data))
                    self.side += 1; self.most = max(self.most, self.side)
                    try: answer = json.dumps(dict(self.answer(json.loads(data)), **(dict(lanes=self.lanes) if self.lanes > 1 else {}))).encode()
                    finally: self.side -= 1
                    if self.log and self.drop == self.log[-1]:
                        self.drop = None; continue
                    conn.sendall(self.sign(data + answer) + b" " + answer + b"\n")
            except OSError:
                pass

    @staticmethod
    def sign(data): return hmac.digest(KEY, data, "sha256").hex().encode()

    def answer(self, q):
        a = q["arguments"]
        if q["name"] == "search_files": time.sleep(1); return dict(ok=True, result=dict(matches=[]))
        if q["name"] != "project_command": return dict(ok=True, result=dict(read=a["path"]))
        job = self.jobs.get(self.running)
        if a["action"] == "projects": return dict(ok=True, result=dict(projects=[]))  # as an earlier Windows side answers, without a list of what it can do
        if a["action"] == "run":
            if a.get("request_id") in self.known: return dict(ok=True, result=dict(job_id=self.known[a["request_id"]], recovered=True))
            host = a.get("execution") == "host"
            same = [k for k, v in self.jobs.items() if v["state"] == "running" and (not host or not v["host"] or v["project"] == a["project"])]
            if same: return dict(ok=False, error="another command job is currently running: " + same[0])
            self.running = secrets.token_hex(8); self.log.append(a["command"]); self.known.update({a["request_id"]: self.running} if "request_id" in a else {})
            self.jobs[self.running] = job = dict(state="running", name=a["command"], host=host, project=a["project"])
            threading.Timer(a.get("timeout_sec", 0.15), lambda: job["state"] == "running" and job.update(state="completed")).start()
            return dict(ok=True, result=dict(job_id=self.running, state="queued"))
        found = self.jobs.get(a["job_id"])
        if not found: return dict(ok=False, error="unknown job")
        if a["action"] == "cancel": found["state"] = "cancelled"
        return dict(ok=True, result=dict(job_id=a["job_id"], **found))


class Session:
    def __init__(self, path, port, queue, *mode):
        self.p = subprocess.Popen([sys.executable, "-c", SESSION, path, str(port), queue, *mode], stdin=subprocess.PIPE, stdout=subprocess.PIPE, text=True)
        self.turn = threading.Lock()

    def call(self, name, **args):
        with self.turn:
            self.p.stdin.write(json.dumps(dict(jsonrpc="2.0", id=1, method="tools/call", params=dict(name=name, arguments=args))) + "\n"); self.p.stdin.flush()
            r = json.loads(self.p.stdout.readline())["result"]
        value = json.loads(r["content"][0]["text"])
        return (None, value) if r["isError"] else (value, None)

    def run(self, command, seconds=0.15, **more): return self.call("project_command", **{**dict(action="run", project="p", command=command, timeout_sec=seconds), **more})
    def status(self, job): return self.call("project_command", action="status", job_id=job)
    def cancel(self, job): return self.call("project_command", action="cancel", job_id=job)

    def finish(self, job, limit=30):
        stop = time.monotonic() + limit
        while time.monotonic() < stop:
            value, error = self.status(job)
            if error or value["state"] not in ("queued", "running"): return value or dict(state="error", error=error)
            time.sleep(0.05)
        raise AssertionError("never finished")


class World:
    def __init__(self, *paths, lanes=1):
        port = "cvm-test-" + secrets.token_hex(8)
        self.folder = tempfile.TemporaryDirectory(); self.windows = Windows(port, lanes)
        self.sessions = [Session(path, port, self.folder.name) for path in paths]

    def __enter__(self): return self.windows, self.sessions
    def __exit__(self, *_):
        for s in self.sessions: s.p.kill(); s.p.wait()
        self.windows.stop = True; time.sleep(0.05); self.folder.cleanup()


def load(path, reads=25, runs=4):
    """Three sessions read files and start jobs at the same moment. Counts what fails."""
    with World(path, path, path) as (windows, sessions), ThreadPoolExecutor(3) as pool:
        def work(item):
            index, s = item; lost = refused = 0; jobs = []
            for i in range(reads): lost += s.call("read_file", path=f"{index}-{i}")[1] is not None
            for i in range(runs):
                value, error = s.run(f"{index}-{i}")
                if error: refused += 1
                else: jobs.append(value["job_id"])
            return lost, refused, sum(s.finish(job)["state"] == "completed" for job in jobs)
        lost, refused, done = map(sum, zip(*pool.map(work, enumerate(sessions))))
        return dict(reads=3 * reads, reads_failed=lost, jobs=3 * runs, jobs_refused=refused, jobs_done=done, ran_twice=len(windows.log) - len(set(windows.log)))


def test_order(new):
    with World(new, new) as (windows, (a, b)):
        a.run("first", 0.6); tickets = []
        for i in range(4): tickets.append((a if i % 2 else b).run(f"job {i}")[0])
        assert [t["state"] for t in tickets] == ["queued"] * 4 and [t["ahead"] for t in tickets] == [0, 1, 2, 3], tickets
        for t in tickets: assert a.finish(t["job_id"])["state"] == "completed"  # any session can ask
        assert windows.log == ["first", "job 0", "job 1", "job 2", "job 3"], windows.log

def test_cancel(new):
    with World(new) as (windows, (a,)):
        first = a.run("first", 0.8)[0]["job_id"]; waits = a.run("never")[0]["job_id"]; after = a.run("after", 5)[0]["job_id"]
        assert a.cancel(waits)[0]["state"] == "cancelled"
        a.finish(first)
        while a.status(after)[0]["state"] == "queued": time.sleep(0.05)
        assert a.cancel(after)[0]["state"] == "cancelled" and windows.log == ["first", "after"], windows.log

def test_closed_session(new):
    with World(new, new) as (windows, (a, b)):
        b.run("first", 0.8); head, kept, tail = a.run("head")[0]["job_id"], b.run("kept")[0]["job_id"], a.run("tail")[0]["job_id"]
        a.p.kill(); a.p.wait()
        assert b.finish(kept)["state"] == "completed", "the line got stuck behind a closed session"
        value = b.status(tail)[0]; assert value["state"] == "error" and "没有启动" in value["error"], value
        # The one in front may have been closed in the middle of asking. Then it must not claim to know.
        value = b.status(head)[0]; assert value["state"] == "error" and ("没有启动" in value["error"] or "不能确定" in value["error"]), value
        assert windows.log == ["first", "kept"], windows.log

def test_drop_before(new):
    with World(new) as (windows, (a,)):
        windows.drop = "before"; value, error = a.run("once"); assert value, error
        assert a.finish(value["job_id"])["state"] == "completed" and windows.log == ["once"], windows.log

def test_drop_after(new):
    """The answer is lost after the job started. Asking again with the same request_id finds that job."""
    with World(new) as (windows, (a,)):
        windows.drop = "direct"; value, error = a.run("direct"); assert not error and value["recovered"], (value, error)
        assert a.finish(value["job_id"])["state"] == "completed" and windows.log == ["direct"], windows.log
    with World(new) as (windows, (a,)):
        windows.drop = "waited"; a.run("first", 0.5); ticket = a.run("waited")[0]["job_id"]; value = a.finish(ticket)
        assert windows.drop is None and value["state"] == "completed" and windows.log == ["first", "waited"], (value, windows.log)

def test_side_by_side(new):
    """With several lanes a slow search holds up nobody."""
    with World(new, new, new, lanes=4) as (windows, (a, b, c)), ThreadPoolExecutor(3) as pool:
        for s in (a, b, c): s.call("read_file", path="first contact")
        slow = pool.submit(a.call, "search_files", query="x"); time.sleep(0.1); began = time.monotonic()
        jobs = [pool.submit(lambda s: [s.call("read_file", path=str(i))[1] for i in range(20)], s) for s in (b, c)]
        assert not any(sum((j.result() for j in jobs), [])), "a read failed"
        took = time.monotonic() - began; assert took < 0.8 and not slow.done(), took
        assert not slow.result()[1] and windows.most >= 2

def test_old_windows_blocks(new):
    """The same work against a Windows side with one lane still succeeds, only slower."""
    with World(new, new, lanes=1) as (windows, (a, b)), ThreadPoolExecutor(2) as pool:
        slow = pool.submit(a.call, "search_files", query="x"); time.sleep(0.1)
        assert not any(b.call("read_file", path=str(i))[1] for i in range(5)) and not slow.result()[1] and windows.most == 1

def test_projects_side_by_side(new):
    """Commands for Windows itself: one per project, different projects at the same time."""
    with World(new, new, lanes=4) as (windows, (a, b)):
        began = time.monotonic()
        first = a.run("p1", 1, execution="host", project="one")[0]; second = b.run("q1", 1, execution="host", project="two")[0]
        third = b.run("p2", 0.2, execution="host", project="one")[0]
        assert not first["job_id"].startswith("wait-") and not second["job_id"].startswith("wait-") and third["job_id"].startswith("wait-"), (first, second, third)
        assert a.finish(second["job_id"])["state"] == "completed" and b.finish(third["job_id"])["state"] == "completed"
        assert windows.log == ["p1", "q1", "p2"] and time.monotonic() - began < 1.9, windows.log

def test_one_session_many_calls(new):
    """One session asks for several things without waiting. Every answer arrives, and a read sees the change asked for before it."""
    with World(lanes=4) as (windows, _), tempfile.TemporaryDirectory() as folder:
        s = Session(new, windows.port, folder, "stream"); ask = lambda i, name, **a: json.dumps(dict(jsonrpc="2.0", id=i, method="tools/call", params=dict(name=name, arguments=a))) + "\n"
        try:
            s.p.stdin.write(ask(0, "read_file", path="first contact")); s.p.stdin.flush(); s.p.stdout.readline()
            s.p.stdin.write(ask(1, "search_files", query="x") + ask(2, "read_file", path="b") + ask(3, "write_file", path="c", text="", expected="new") + ask(4, "read_file", path="c") + json.dumps(dict(jsonrpc="2.0", id=5, method="ping")) + "\n"); s.p.stdin.flush()
            order = [json.loads(s.p.stdout.readline())["id"] for _ in range(5)]
        finally: s.p.kill(); s.p.wait()
        assert order[-1] == 1 and order[0] == 5 and order.index(3) < order.index(4), order

def test_offline(new):
    with World(new) as (windows, (a,)):
        windows.up = False; time.sleep(0.1); value, error = a.call("read_file", path="x"); assert "没有发出" in error, error
        windows.up = True; assert a.call("read_file", path="x")[0] == dict(read="x")

def test_five_sessions_offline(new):
    """Nobody waits for the others to find out that Windows is not there. Listening takes 3 seconds here, and there are two attempts."""
    with World(*[new]*5) as (windows, sessions), ThreadPoolExecutor(5) as pool:
        windows.up = False; time.sleep(0.1)
        def ask(item):
            time.sleep(item[0] * 0.3); began = time.monotonic(); error = item[1].call("read_file", path="x")[1]; return time.monotonic() - began, error
        rows = list(pool.map(ask, enumerate(sessions))); assert all("没有发出" in e for _, e in rows), rows
        assert max(t for t, _ in rows) < 7, rows
        windows.up = True; began = time.monotonic(); assert not any(e for _, e in pool.map(lambda s: s.call("read_file", path="x"), sessions)); assert time.monotonic() - began < 1

def test_mixed_versions(new):
    with World(OLD, new) as (windows, (old, a)), ThreadPoolExecutor(2) as pool:
        busy = pool.submit(lambda: [old.call("read_file", path=str(i)) for i in range(40)])
        failed = [e for _, e in (a.call("read_file", path=str(i)) for i in range(40)) if e]; busy.result(); assert not failed, failed[:2]

def test_bad_ticket(new):
    with World(new) as (windows, (a,)):
        for job in ("wait-../../x", "wait-1"): assert "没有这个排队任务" in a.status(job)[1]


if __name__ == "__main__":
    OLD, NEW = map(os.path.abspath, sys.argv[1:3])
    tests = [(name[5:], f) for name, f in list(globals().items()) if name.startswith("test_")]
    def attempt(item):
        name, f = item; start = time.monotonic()
        try: f(NEW); return f"PASS {time.monotonic() - start:5.1f} s  {name}"
        except Exception as error: return f"FAIL {time.monotonic() - start:5.1f} s  {name}: {type(error).__name__} {error}"
    with ThreadPoolExecutor(6) as pool:
        old, now = pool.submit(load, OLD), pool.submit(load, NEW); lines = list(pool.map(attempt, tests)); result = now.result()
    print("before", json.dumps(old.result())); print("after ", json.dumps(result))
    print("\n".join(lines))
    good = result == dict(reads=75, reads_failed=0, jobs=12, jobs_refused=0, jobs_done=12, ran_twice=0)
    sys.exit(0 if good and all(line.startswith("PASS") for line in lines) else 1)
