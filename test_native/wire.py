"""Runs the real relay.py, host.py and guest client together on one PC, without a virtual machine.

Only the socket between the two machines is replaced: a small board on 127.0.0.1 joins the client that waits
with the relay that asks. Everything else is the shipped code, including the named pipes and the signatures.
"""
import json, os, re, secrets, select, shutil, socket, subprocess, sys, threading, time, uuid
from pathlib import Path

RELAY = r'''
import os, runpy, socket, sys, time
port, script, late = int(sys.argv[1]), sys.argv[2], float(os.environ.get("CVM_FIXTURE_LATE") or 0.002)
class Line(socket.socket):
    def __init__(self, *_): super().__init__(socket.AF_INET, socket.SOCK_STREAM); self.setsockopt(socket.IPPROTO_TCP, socket.TCP_NODELAY, 1)
    def connect(self, address):
        assert address[1] == "0000c47d-facb-11e6-bd58-64006a7986d3"
        raise ConnectionRefusedError("folder client not attached")
    def connect_ex(self, _):
        # Like a socket between two machines: an attempt that began before anybody listened is never answered and lasts until its
        # time is up. An answer needs a moment, the more the busier the other side is. Who gives up earlier leaves an open end there.
        limit, began = self.gettimeout(), time.monotonic()
        try:
            if super().connect_ex(("127.0.0.1", port)): return 10061
            self.sendall(b"A"); there = self.recv(1) == b"1"
        except TimeoutError: return 10035  # the real one returns this number, it does not raise
        answered = there and late <= limit
        time.sleep(max(0, (late if answered else limit) - (time.monotonic() - began)))
        if answered: return 0
        if not there: self.setsockopt(socket.SOL_SOCKET, socket.SO_LINGER, b"\1\0\0\0")  # leaves nothing behind when it is closed
        return 10035
class Module:
    def __getattr__(self, name): return Line if name == "socket" else {"AF_HYPERV": 1, "HV_PROTOCOL_RAW": 1}.get(name) or getattr(socket, name)
sys.modules["socket"] = Module(); sys.argv = [script, sys.argv[3]]
runpy.run_path(script, run_name="__main__")
'''

SESSION = r'''
import json, msvcrt, pathlib, socket, sys, types
path, port, queue, mode = sys.argv[1], int(sys.argv[2]), sys.argv[3], sys.argv[4]
def flock(file, flags):
    file.seek(0) if file.seekable() else None
    try: msvcrt.locking(file.fileno(), msvcrt.LK_NBLCK, 1)
    except OSError: raise BlockingIOError() from None
sys.modules["fcntl"] = types.SimpleNamespace(flock=flock, LOCK_EX=2, LOCK_NB=4, LOCK_SH=1)
class Line(socket.socket):
    def __init__(self, family=None, kind=None, proto=-1, fileno=None):
        super().__init__(socket.AF_INET, socket.SOCK_STREAM, -1, fileno)
    def bind(self, _):
        self.setsockopt(socket.IPPROTO_TCP, socket.TCP_NODELAY, 1); super().connect(("127.0.0.1", port)); self.sendall(b"L")
        if self.recv(1) != b"1": self.close(); self.__init__(); raise OSError(98, "in use")  # the same socket may try again
    def listen(self, _): self.sendall(b"R")
    def accept(self):
        if self.recv(1) != b"1": raise OSError("board closed")
        self.settimeout(None); return Line(fileno=self.detach()), None
bridge = types.ModuleType("bridge"); bridge.__file__ = path
exec(compile(pathlib.Path(path).read_text("utf-8"), path, "exec"), bridge.__dict__)
import errno
bridge.errno = types.SimpleNamespace(EADDRINUSE=98)
bridge.socket = types.SimpleNamespace(**{**vars(socket), "socket": Line, "AF_VSOCK": 1, "VMADDR_CID_ANY": 0})
if hasattr(bridge, "QUEUE"): bridge.QUEUE = pathlib.Path(queue); bridge.WAIT_STEP = 0.1
if mode == "stream": bridge.serve(sys.stdin.buffer)
else:
    for line in sys.stdin.buffer: print(json.dumps(bridge.handle(json.loads(line))), flush=True)
'''


class Board:
    """One waiting client at a time, like one listener on one port."""

    def __init__(self):
        self.server = socket.create_server(("127.0.0.1", 0)); self.port = self.server.getsockname()[1]
        self.turn, self.waiting, self.taken = threading.Lock(), None, None
        threading.Thread(target=self.loop, daemon=True).start()

    def loop(self):
        while True:
            try: conn, _ = self.server.accept()
            except OSError: return
            conn.setsockopt(socket.IPPROTO_TCP, socket.TCP_NODELAY, 1); threading.Thread(target=self.greet, args=(conn,), daemon=True).start()

    def greet(self, conn):
        other = None
        try:
            kind = conn.recv(1)
            if kind == b"L":
                with self.turn:
                    self.sweep(); free = self.taken is None
                    if free: self.taken = conn
                conn.sendall(b"1" if free else b"0")
                if not free: conn.close(); return
                if conn.recv(1) != b"R":
                    self.free(conn); conn.close(); return
                with self.turn: self.waiting = conn
                return
            with self.turn: self.sweep(); other, self.waiting = self.waiting, None
            if other is None: conn.sendall(b"0"); conn.close(); return
            self.free(other); other.sendall(b"1"); conn.sendall(b"1")
            threading.Thread(target=self.copy, args=(conn, other), daemon=True).start(); self.copy(other, conn)
        except OSError:
            self.free(conn); conn.close()
            if other is not None: other.close()

    def sweep(self):
        """A client that listened in vain and closed its socket has given the port back, as with a real one."""
        conn = self.waiting
        if conn is None or not select.select([conn], [], [], 0)[0]: return
        try: gone = not conn.recv(1, socket.MSG_PEEK)
        except OSError: gone = True
        if gone: self.waiting = None; self.taken = None if self.taken is conn else self.taken; conn.close()

    def free(self, conn):
        with self.turn:
            if self.taken is conn: self.taken = None

    def close(self):
        self.server.close()
        with self.turn:
            if self.taken is not None: self.taken.close()
            self.waiting = self.taken = None

    @staticmethod
    def copy(a, b):
        try:
            while data := a.recv(65536): b.sendall(data)
        except OSError: pass
        for s in (a, b):
            try: s.shutdown(socket.SHUT_RDWR)
            except OSError: pass
        # Each forwarding thread owns its read end; shutdown alone leaves the handle open.
        a.close()


STOOD_IN = set()


def stand_ins(folder):
    """Stand-ins for packages this Python does not have. Office and picture content is not covered then."""
    missing = []
    for name, body in (("lxml", {"__init__.py": "", "etree.py": "class XMLSyntaxError(Exception):pass\nclass QName:pass\nclass XMLParser:pass\n"}),
                       ("PIL", {"__init__.py": "", "Image.py": "", "ImageOps.py": ""}),
                       ("psutil", {"__init__.py": ""})): # only the Windows Sandbox route uses it; empty, so any use fails loudly
        try:
            if name in STOOD_IN: raise ImportError(name)
            __import__(name)
        except ImportError:
            STOOD_IN.add(name); missing.append(name); (folder/name).mkdir(parents=True, exist_ok=True)
            for file, text in body.items(): (folder/name/file).write_text(text)
    return missing


class Lab:
    """A throw-away copy of the service with its own key and an empty project folder."""

    def __init__(self, folder, source, client, approve=False, reserve=None):
        self.root = Path(folder); names = sorted(p.name for p in (Path(source)/"src").iterdir() if p.is_dir())
        bridge, machine = (next(n for n in names if n.endswith(end)) for end in ("HostFiles", "HyperV"))
        self.base, self.vm, self.projects = self.root/bridge, self.root/machine, self.root/"Projects"
        for part, target in ((bridge, self.base), (machine + "/host", self.vm/"host")):
            shutil.copytree(Path(source)/"src"/part, target, ignore=shutil.ignore_patterns("__pycache__"))
        self.projects.mkdir(); (self.root/"user").mkdir(); (self.vm/"state").mkdir(); (self.vm/"state/WS.id").write_text(str(uuid.uuid4()))
        for file in self.base.rglob("*.py"):
            text = file.read_text("utf-8-sig"); fresh = text.replace("@ROOT@", str(self.root)).replace("@PROJECTS@", self.projects.as_posix())
            if approve and file.name == "project_shell.py":
                # Stands for the owner's click on "allow". The question itself is a window and is tested elsewhere.
                asks = '    return confirm("在 Windows 本机运行"'
                assert fresh.count(asks) == 1; fresh = fresh.replace(asks, "    return True\n" + asks)
            if reserve is not None and file.name == "jobs.py":  # free memory below which only one command runs. None: as delivered
                rule = "MEMORY_RESERVE = 1536 * 1024 * 1024"; assert fresh.count(rule) == 1; fresh = fresh.replace(rule, f"MEMORY_RESERVE = {reserve}")
            if fresh != text: file.write_text(fresh, "utf-8")
        self.missing = stand_ins(self.base); key = secrets.token_bytes(32); (self.base/"pair.bin").write_bytes(key)
        self.client = self.root/"client.py"
        self.client.write_text(Path(client).read_text("utf-8").replace("PAIR_KEY", key.hex()).replace("@PROJECTS@", self.projects.as_posix()), "utf-8")
        self.queue = self.root/"queue"; self.board = Board(); self.sessions = []; self.channel = secrets.token_hex(16)
        (self.root/"relay_line.py").write_text(RELAY); (self.root/"session.py").write_text(SESSION)
        self.log = (self.root/"host.log").open("wb"); self.start()

    def stop(self):
        """The Windows part disappears without a word, as after a crash."""
        for p in (self.host, self.relay): p.kill(); p.wait()
        self.reader.join(2)
        self.host.stdout.close()

    def start(self):
        flags = dict(creationflags=subprocess.CREATE_NO_WINDOW, stdin=subprocess.DEVNULL, cwd=self.base)
        # On Windows patch.dict can restore an empty Git config value in
        # os.environ while dropping it from the process environment block.
        # Launch with the complete test environment, including empty values.
        self.host = subprocess.Popen([sys.executable, "-I", "-B", "-X", "utf8", str(self.base/"host.py"), "--workbench", self.channel],
                                     env=os.environ.copy(), stdout=subprocess.PIPE, stderr=self.log, **flags)
        for line in self.host.stdout:
            if line.strip() == b"listening": break
        else:
            self.host.wait(5); self.host.stdout.close(); self.log.close(); self.board.close()
            raise AssertionError("host did not start: " + (self.root/"host.log").read_text("utf-8", "replace")[-600:])
        self.lines = []
        self.reader = threading.Thread(target=self.lines.extend, args=(self.host.stdout,), daemon=True)
        self.reader.start()
        self.relay = subprocess.Popen([sys.executable, "-I", "-B", "-X", "utf8", str(self.root/"relay_line.py"), str(self.board.port), str(self.base/"relay.py"), self.channel], stdout=subprocess.DEVNULL, stderr=self.log, **flags)

    def session(self, mode="one"):
        s = Session(self, mode); self.sessions.append(s); return s

    def __enter__(self): return self

    def __exit__(self, *_):
        for s in self.sessions: s.p.stdin.close()
        for p in [s.p for s in self.sessions] + [self.relay, self.host]:
            try: p.wait(0.3)
            except subprocess.TimeoutExpired: p.kill(); p.wait()
        self.reader.join(2)
        self.host.stdout.close()
        for s in self.sessions: s.p.stdout.close()
        self.board.close(); self.log.close()


class Session:
    """One Claude session: one guest client process."""

    def __init__(self, lab, mode):
        self.p = subprocess.Popen([sys.executable, "-I", "-B", "-X", "utf8", str(lab.root/"session.py"), str(lab.client), str(lab.board.port), str(lab.queue), mode],
                                  stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=lab.log, creationflags=subprocess.CREATE_NO_WINDOW,
                                  env={**os.environ, "USERPROFILE": str(lab.root/"user")})  # working copies stay in the lab
        self.turn, self.number = threading.Lock(), 0

    def send(self, name, **args):
        self.number += 1
        self.p.stdin.write(json.dumps(dict(jsonrpc="2.0", id=self.number, method="tools/call", params=dict(name=name, arguments=args))).encode() + b"\n"); self.p.stdin.flush()
        return self.number

    def receive(self):
        reply = json.loads(self.p.stdout.readline()); result = reply["result"]; value = json.loads(result["content"][0]["text"])
        return reply["id"], None if result["isError"] else value, value if result["isError"] else None

    def call(self, name, **args):
        with self.turn: self.send(name, **args); return self.receive()[1:]
