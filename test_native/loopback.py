"""A tiny remote desktop server for window tests. Listens on this computer's loopback address only.

The real Windows remote desktop control connects to it, so keyboard, focus, resize and reconnect
behaviour can be measured without any virtual machine. It shows one plain colour and records the
input events it receives. It is not part of the product.
"""
import hashlib
import importlib.util
import json
import os
from pathlib import Path
import socket
import struct
import threading
import time

IO = 1003
USER = 50


def u16(*v):
    return struct.pack("<%dH" % len(v), *v)


def u32(*v):
    return struct.pack("<%dI" % len(v), *v)


class Session:
    def __init__(self, server, sock):
        self.server, self.s = server, sock
        self.size = (0, 0)
        self.lock = threading.Lock()

    def read(self, n):
        data = b""
        while len(data) < n:
            part = self.s.recv(n - len(data))
            if not part:
                raise EOFError
            data += part
        return data

    def packet(self):
        """Returns ('x', payload) for a TPKT packet or ('f', count, payload) for fast-path input."""
        first = self.read(1)[0]
        if first == 3:
            size = struct.unpack(">xH", self.read(3))[0]
            body = self.read(size - 4)
            self.server.trace("in", body)
            return "x", body
        size = self.read(1)[0]
        used = 2
        if size & 0x80:
            size = (size & 0x7F) << 8 | self.read(1)[0]
            used = 3
        body = self.read(size - used)
        count = first >> 2 & 15
        if not count:
            count, body = body[0], body[1:]
        return "f", count, body

    def tpkt(self, body):
        with self.lock:
            self.s.sendall(struct.pack(">BBH", 3, 0, len(body) + 4) + body)

    def mcs(self, body):
        self.server.trace("out", body)
        self.tpkt(b"\x02\xf0\x80" + body)

    def send(self, body, channel=IO):
        size = struct.pack(">H", len(body) | 0x8000)
        self.mcs(b"\x68" + struct.pack(">HH", 1, channel) + b"\x70" + size + body)

    def data(self, kind, body):
        inner = u32(0x103EA) + bytes((0, 1)) + u16(len(body) + 18) + bytes((kind, 0)) + u16(0) + body
        self.send(u16(len(inner) + 6, 0x17, 1002) + inner)

    def handshake(self):
        self.packet()
        self.tpkt(bytes.fromhex("0ed00000123400") + bytes.fromhex("02000800") + u32(0))
        _, first = self.packet()
        at = first.index(b"\x01\xc0", first.index(b"Duca"))
        while at + 4 < len(first):
            kind, size = struct.unpack_from("<HH", first, at)
            if kind == 0xC001:
                self.size = struct.unpack_from("<HH", first, at + 8)
            if kind == 0xC003:
                self.channels = struct.unpack_from("<I", first, at + 4)[0]
            if size < 4:
                break
            at += size
        count = getattr(self, "channels", 0)
        ids = [1004 + i for i in range(count)]
        net = u16(IO, count, *ids) + (b"\0\0" if count % 2 else b"")
        blocks = (u16(0xC01, 12) + u32(0x80004, 0) + u16(0xC02, 12) + u32(0, 0) + u16(0xC03, len(net) + 4) + net)
        gcc = bytes.fromhex("000500147c00012a14760a01010001c0004d63446e") + struct.pack(">H", len(blocks) | 0x8000) + blocks
        tail = (bytes.fromhex("0a0100020100301a020122020103020100020101020100020101020300fff8020102")
                + b"\x04\x82" + struct.pack(">H", len(gcc)) + gcc)
        self.mcs(b"\x7f\x66\x82" + struct.pack(">H", len(tail)) + tail)
        while True:
            body = self.packet()[1][3:]
            if body[0] == 0x28:
                self.mcs(b"\x2e\x00" + struct.pack(">H", USER))
            elif body[0] == 0x38:
                self.mcs(b"\x3e\x00" + body[1:3] + body[3:5] + body[3:5])
            elif body[0] == 0x64:
                break
        self.send(u16(0x80, 0) + bytes((0xFF, 3)) + u16(16) + u32(7, 2) + u16(4, 0))
        self.demand()
        while True:
            p = self.packet()
            if p[0] == "x" and self.kind(p[1]) == 39:
                break
        self.data(31, u16(1, 1001 + USER))
        self.data(20, u16(4, 0) + u32(0))
        self.data(20, u16(2, 1001 + USER) + u32(1002))
        self.data(40, u16(0, 0, 3, 4))
        self.data(38, u32(2) + bytes(576))

    @staticmethod
    def kind(body):
        """PDU number of a share data packet on the main channel, otherwise -1."""
        body = body[3:]
        if len(body) < 24 or body[0] != 0x64 or struct.unpack_from(">H", body, 3)[0] != IO:
            return -1
        at = 8 if body[6] & 0x80 else 7
        if len(body) < at + 15 or struct.unpack_from("<H", body, at + 2)[0] & 15 != 7:
            return -1
        return body[at + 14]

    def demand(self):
        w, h = self.size
        caps = [(9, u16(1002, 0)),
                (1, u16(1, 3, 0x200, 0, 0, 0x405, 0, 0, 0) + bytes((1, 1))),
                (2, u16(32, 1, 1, 1, w, h, 0, 1, 1) + bytes((0, 0)) + u16(1, 0)),
                (3, bytes(16) + u32(0) + u16(1, 20, 0, 1, 0, 0x2A) + bytes(32) + u16(0, 0) + u32(0, 480 * 480) + u16(0, 0, 0, 0)),
                (8, u16(1, 25, 25)),
                (13, u16(0x3D, 0) + u32(0, 0, 0, 0) + bytes(64)),
                (20, u32(0, 1600)),
                (14, u16(1, 0))]
        body = b"".join(u16(k, len(v) + 4) + v for k, v in caps)
        inner = u32(0x103EA) + u16(4, len(body) + 4) + b"RDP\0" + u16(len(caps), 0) + body + u32(0)
        self.send(u16(len(inner) + 6, 0x11, 1002) + inner)

    def paint(self):
        w, h = self.size
        pixel = bytes(self.server.colour) + b"\xff"
        for y in range(0, h, 60):
            out = []
            for x in range(0, w, 64):
                tw, th = 64, 60
                body = u16(1, 1, x, y, min(x + tw, w) - 1, min(y + th, h) - 1, tw, th, 32, 0, tw * th * 4) + pixel * (tw * th)
                size = len(body) + 6
                out.append(b"\0" + struct.pack(">H", size | 0x8000) + b"\x01" + u16(len(body)) + body)
            with self.lock:
                self.s.sendall(b"".join(out))

    def run(self):
        self.handshake()
        self.server.note(event="connected", width=self.size[0], height=self.size[1])
        self.paint()
        self.server.note(event="painted")
        while True:
            p = self.packet()
            if p[0] == "f":
                self.fast(p[1], p[2])
            elif self.kind(p[1]) == 28:
                self.slow(p[1])
            elif self.kind(p[1]) == 33:
                self.paint()

    def fast(self, count, body):
        at = 0
        for _ in range(count):
            head = body[at]
            at += 1
            code, flags = head >> 5, head & 31
            if code == 0:
                self.server.note(event="key", code=body[at] | (0x100 if flags & 2 else 0), up=bool(flags & 1))
                at += 1
            elif code in (1, 2):
                action, x, y = struct.unpack_from("<HHH", body, at)
                at += 6
                if action & 0x7000:
                    self.server.note(event="mouse", down=bool(action & 0x8000), x=x, y=y)
            elif code == 3:
                self.server.note(event="sync", flags=flags)
            elif code == 4:
                self.server.note(event="unicode", code=struct.unpack_from("<H", body, at)[0], up=bool(flags & 1))
                at += 2
            elif code == 6:
                at += 4
            else:
                return

    def slow(self, body):
        body = body[3:]
        at = (8 if body[6] & 0x80 else 7) + 18
        count = struct.unpack_from("<H", body, at)[0]
        for i in range(count):
            kind, a, b, c = struct.unpack_from("<HHHH", body, at + 8 + i * 12)
            if kind == 4:
                self.server.note(event="key", code=b | (a & 0x100), up=bool(a & 0x8000))
            elif kind == 0x8001 and a & 0x7000:
                self.server.note(event="mouse", down=bool(a & 0x8000), x=b, y=c)


class Server:
    def __init__(self, log, colour=(0x99, 0x66, 0x33)):
        self.log = Path(log)
        self.log.write_text("", "utf-8")
        self.colour = colour
        self.began = time.monotonic()
        self.guard = threading.Lock()
        self.live = []
        self.door = socket.create_server(("127.0.0.2", 0))
        self.port = self.door.getsockname()[1]
        threading.Thread(target=self.accept, daemon=True).start()

    def note(self, **row):
        with self.guard, self.log.open("a", encoding="utf-8") as f:
            f.write(json.dumps({**row, "at": round(time.monotonic() - self.began, 3)}, ensure_ascii=False) + "\n")

    def trace(self, way, body):
        if os.environ.get("LOOPBACK_TRACE"):
            self.note(event=way, size=len(body), head=body[:60].hex())

    def accept(self):
        while True:
            s, _ = self.door.accept()
            s.settimeout(120)
            s.setsockopt(socket.IPPROTO_TCP, socket.TCP_NODELAY, 1)
            session = Session(self, s)
            self.live.append(session)
            threading.Thread(target=self.one, args=(session,), daemon=True).start()

    def one(self, session):
        try:
            session.run()
        except (EOFError, OSError) as e:
            self.note(event="closed", why=type(e).__name__)
        except Exception as e:
            self.note(event="failed", why=repr(e))
        finally:
            session.s.close()

    def cut(self):
        """Ends every connection at once, like a crashed or restarted workstation."""
        for session in self.live:
            try:
                session.s.shutdown(socket.SHUT_RDWR)
            except OSError:
                pass
        self.live = []


class Text:
    """The workstation's own text protocol code in front of a pretend input box."""
    def __init__(self, server, module, pair):
        spec = importlib.util.spec_from_file_location("native_ime", module)
        self.code = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(self.code)
        self.server, self.pair = server, self.code.mac(pair, b"cvm/ime/1")
        self.status, self.delay, self.drop = b"Y", 0, False
        self.linux_status = b"F"
        self.fresh = None
        self.caret_x, self.after_click, self.after_word = 100, False, False
        self.visit, self.bound, self.kick, self.unsure, self.version = 0, None, False, False, b"2"
        self.door = socket.create_server(("127.0.0.2", 0))
        self.port = self.door.getsockname()[1]
        threading.Thread(target=self.code.listen, args=(self.door, self.pair, self.act, self.gone), daemon=True).start()

    def gone(self):
        self.bound = None

    def act(self, kind, body):
        """The same rules as the workstation: a text needs the box where its sentence was announced."""
        nowhere = (0, 0, 0, 0)
        if self.kick:
            self.kick = False
            self.server.note(event="kicked")
            raise ValueError
        if kind == b"L":
            self.server.note(event="mode", windows=False)
            return self.linux_status, nowhere
        if kind == b"W":
            good = body == self.code.PROTOCOL and self.version == b"2"
            self.server.note(event="mode", windows=good)
            return self.version if body == self.code.PROTOCOL else b"N", nowhere
        place = (self.caret_x, 200, 0, 20)
        if kind == b"C" and self.caret_x == 102:
            self.server.note(event="jitter_probe")
        # Focus moved without a click. Focus and the early read preceded layout.
        # These are the line bounds measured in the offline editable fixture.
        if self.fresh is not None:
            place = nowhere
            if kind == b"B":
                self.fresh = 0
            if kind == b"C" and self.fresh >= 0:
                self.fresh += 1
                if self.fresh >= 3:
                    place = (345, 296, 1, 19)
                    self.server.note(event="fresh_position")
            if kind == b"T":
                place = (345, 296, 1, 19)
                self.fresh = None
        # The picture and the IME replies use different transports. Return the old
        # position once, then publish the real caret without another key event.
        if kind == b"C" and self.after_click:
            self.after_click = False
            self.caret_x = 158
            self.server.note(event="first_probe")
        if kind == b"B":
            self.bound = (body, self.visit) if self.status == b"Y" else None
            self.server.note(event="begin")
        if kind == b"T":
            ident, text = body[:4], body[4:].decode()
            if self.drop:
                self.drop = False
                self.server.note(event="dropped")
                raise ValueError
            time.sleep(self.delay)
            self.delay = 0
            if not self.code.clean(text):
                return b"X", place
            if self.status != b"Y" or self.bound != (ident, self.visit):
                self.bound = None
                self.server.note(event="refused")
                return b"M" if self.status == b"Y" else self.status, place
            if self.unsure:
                self.unsure = False
                self.server.note(event="unsure")
                return b"U", nowhere
            if self.after_word:
                self.after_word = False
                self.caret_x = 242
            self.server.note(event="text", text=text, ok=True)
            return b"Y", place
        return self.status, place

    def commands(self):
        def put(**values):
            return lambda: [setattr(self, k, v() if callable(v) else v) for k, v in values.items()]
        moved = lambda: self.visit + 1
        return {"body_jitter": put(caret_x=102, visit=moved),
                "empty_editor": put(fresh=-1, visit=moved), "late_click": put(after_click=True), "late_word": put(after_word=True),
                "slow": put(delay=.45), "drop": put(drop=True), "hidden": put(status=b"S", visit=moved), "text": put(status=b"Y", visit=moved),
                "move": put(visit=moved), "kick": put(kick=True), "unsure": put(unsure=True), "old": put(version=b"Y"), "new": put(version=b"2"),
                "no_linux": put(linux_status=b"N"), "legacy_linux": put(linux_status=b"Y"), "linux_ok": put(linux_status=b"F")}


class Side:
    """The workstation's own code of the lasting connection. What Windows asks is written down, the test says what happens inside."""
    def __init__(self, server, module, pair):
        spec = importlib.util.spec_from_file_location("claude_window", module)
        self.code = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(self.code)
        self.server, self.lines, self.files = server, {}, {}
        side, self.pair = self, self.code.mac(pair, b"view-1")

        def role(name):
            class Role:
                def __init__(self, line):
                    side.lines[name] = line
                    server.note(event="line", role=name)

                def order(self, row):
                    server.note(event="asked", role=name, **row)
                    if row["t"] == "get":
                        side.give(side.lines[name], row["id"])

                def close(self):
                    pass
            return Role
        self.code.Together, self.code.Arrivals = role("window"), role("owner")
        self.door = socket.create_server(("127.0.0.2", 0))
        self.port = self.door.getsockname()[1]
        threading.Thread(target=self.accept, daemon=True).start()

    def accept(self):
        while True:
            s, _ = self.door.accept()
            s.settimeout(4)
            s.setsockopt(socket.IPPROTO_TCP, socket.TCP_NODELAY, 1)
            kept = False
            try:
                kept = self.code.serve_one(s, self.pair, None) is True
            except Exception as error:
                self.server.note(event="refused", why=repr(error))
            finally:
                if not kept:
                    s.close()

    def say(self, rest):
        role, row = rest.split(" ", 1)
        row = json.loads(row)
        self.lines[role].tell(row.pop("t"), **row)

    def file(self, rest):
        ident, size, name = rest.split(" ", 2)
        data = (hashlib.sha256(ident.encode()).digest() * (int(size) // 32 + 1))[:int(size)]
        self.files[int(ident)] = name, data
        self.server.note(event="content", id=int(ident), sha=hashlib.sha256(data).hexdigest())
        self.lines["owner"].tell("file", id=int(ident), name=name, size=len(data))

    def push(self, rest):
        """A workstation that sends something nobody asked for."""
        ident, size, name = rest.split(" ", 2)
        self.files[int(ident)] = name, bytes(int(size))
        self.give(self.lines["owner"], int(ident))

    def give(self, line, ident):
        name, data = self.files[ident]
        if ident == 5:
            return line.tell("end", id=ident, ok=False, why="large")
        line.tell("start", id=ident, name=name, size=len(data))
        for at in range(0, len(data), 65536):
            line.put(b"=" + data[at:at+65536])
            if ident == 8 and at:
                return line.end()
        if ident == 6:
            line.put(b"=more than announced")
        line.tell("end", id=ident, ok=True, sha=hashlib.sha256(data if ident != 4 else b"other").hexdigest())

    def cut(self):
        self.lines["window"].end()

    def forged(self):
        line = self.lines["window"]
        body = b'{"t":"max"}'
        line.s.sendall(struct.pack(">I", len(body)) + body + bytes(32))

    def commands(self):
        return {"say": self.say, "file": self.file, "push": self.push, "line-cut": self.cut, "forged": self.forged}


class Remote:
    """Commands from the window test: one line on a loopback connection, for example `cut`."""
    def __init__(self, server, extra=None):
        self.door = socket.create_server(("127.0.0.2", 0))
        self.port = self.door.getsockname()[1]
        actions = {"cut": server.cut, **(extra or {})}

        def loop():
            while True:
                s, _ = self.door.accept()
                with s:
                    s.settimeout(5)
                    try:
                        name = s.makefile("r", encoding="utf-8").readline().strip()
                        name, _, rest = name.partition(" ")
                        actions[name](*([rest] if rest else []))
                        s.sendall(b"ok\n")
                    except (OSError, KeyError, ValueError):
                        pass
        threading.Thread(target=loop, daemon=True).start()


if __name__ == "__main__":
    server = Server(Path(os.environ["TEMP"]) / ("loopback-%d.txt" % os.getpid()))
    print(server.port, Remote(server).port, server.log, flush=True)
    time.sleep(60)
