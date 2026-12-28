"""The first setup connects Claude in the workstation with the PC by itself. By hand it stays possible.

The shipped pipe.py, work.py, first_run.py and PowerShell function run for real, against a home folder of the test and a
stand-in for the serial line. No virtual machine, no real pipe, no real home and no running helper is touched."""
import base64
import contextlib
import hashlib
import importlib.util
import json
import os
from pathlib import Path
import select
import shutil
import subprocess
import sys
import tempfile
import threading
import time
import types
import unittest
from unittest import mock
import zlib

import test_startup

ROOT = Path(__file__).resolve().parent
SRC = ROOT/"src"
WORK = next(SRC.rglob("workstation/work.py"))
RUN = ["runuser", "-u", "claude", "--", "env", "-i", "HOME=/home/claude", "LANG=C.UTF-8", "PATH=/usr/bin:/bin", "/usr/bin/python3", "-I", "-B", "-", "--first"]
MACHINE = "22222222-2222-4222-8222-222222222222"


def guest(code=0):
    """The program of the workstation. It notes what it would start as the desktop user."""
    spec = importlib.util.spec_from_file_location("cvm_work_pairing", WORK)
    work = importlib.util.module_from_spec(spec)
    with mock.patch.dict(sys.modules, control=types.SimpleNamespace(cmd=None, serve=None)):
        spec.loader.exec_module(work)
    work.ran = []

    def run(args, input=None, **how):
        work.ran.append((args, input))
        return types.SimpleNamespace(returncode=code)
    work.subprocess = types.SimpleNamespace(run=run, DEVNULL=subprocess.DEVNULL)
    return work


def pieces(whole, size=700):
    text = base64.b64encode(zlib.compress(whole)).decode()
    rows = [text[i:i + size] for i in range(0, len(text), size)]
    return [dict(op="pair", part=n, count=len(rows), sha256=hashlib.sha256(whole).hexdigest(), data=row) for n, row in enumerate(rows)]


class Workstation(unittest.TestCase):
    whole = b"print('stand-in')\n" + os.urandom(2000).hex().encode()

    def test_parts_in_any_order_and_twice(self):
        work, rows = guest(), pieces(self.whole)
        self.assertGreater(len(rows), 3)
        self.assertEqual(dict(paired=False, next=0), work.handle(rows[1]))
        self.assertEqual(dict(paired=False, next=2), work.handle(rows[0]))
        self.assertEqual(dict(paired=False, next=2), work.handle(rows[0]))
        for row in rows[2:-1]:
            work.handle(row)
        self.assertEqual([], work.ran)
        self.assertEqual(dict(paired=True), work.handle(rows[-1]))
        # The answer got lost: nothing runs a second time.
        self.assertEqual(dict(paired=True), work.handle(rows[-1]))
        self.assertEqual([(RUN, self.whole)], work.ran)

    def test_a_shortened_part_is_asked_for_again(self):
        """The line lost some characters and what is left still reads as a request. Only this part comes again."""
        work, rows = guest(), pieces(self.whole)
        for row in rows:
            row["check"] = zlib.crc32(row["data"].encode())
        work.handle(rows[0])
        for data in (rows[1]["data"][:-9], rows[1]["data"][5:], "A" + rows[1]["data"][1:]):
            if data != rows[1]["data"]:
                self.assertEqual(dict(paired=False, next=1), work.handle({**rows[1], "data": data}))
        for row in rows[1:]:
            answer = work.handle(row)
        self.assertEqual((dict(paired=True), [(RUN, self.whole)]), (answer, work.ran))

    def test_many_parts_but_not_more_text_than_before(self):
        work, whole = guest(), b"#" + os.urandom(40000)
        rows = pieces(whole, 128)
        self.assertGreater(len(rows), 400)
        for row in rows:
            answer = work.handle(row)
        self.assertEqual((dict(paired=True), [(RUN, whole)]), (answer, work.ran))
        work = guest()
        with self.assertRaisesRegex(ValueError, "^pairing format rejected$"):
            for part in range(65):
                work.handle(dict(op="pair", part=part, count=2048, sha256="0" * 64, data="A" * 16384))
        self.assertEqual(63, part + 1 - 2)  # 64 times 16384 is 1 MiB, one more is too much
        self.assertIsNone(work.PAIRING["of"])

    def test_a_damaged_file_never_runs(self):
        for change in (lambda text: "A" + text[1:], lambda text: text[:-8]):
            work, rows = guest(), pieces(self.whole)
            rows[1]["data"] = change(rows[1]["data"])
            for row in rows:
                answer = work.handle(row)
            self.assertEqual((dict(paired=False, next=0), []), (answer, work.ran))
            for row in pieces(self.whole):  # and it can begin again
                answer = work.handle(row)
            self.assertEqual((dict(paired=True), 1), (answer, len(work.ran)))
        work = guest()
        for row in pieces(b"0" * 5000000):
            answer = work.handle(row)
        self.assertEqual((dict(paired=False, next=0), []), (answer, work.ran))

    def test_strange_requests_and_a_refusal(self):
        good = pieces(self.whole)[0]
        for bad in (dict(part=-1), dict(part=good["count"]), dict(part=True), dict(count=2049), dict(count="3"), dict(sha256="x"), dict(data=""), dict(data="A" * 16385), dict(data="a b")):
            with self.assertRaises(ValueError):
                guest().handle({**good, **bad})
        work = guest(3)
        with self.assertRaisesRegex(ValueError, "^pairing rc=3$"):
            for row in pieces(self.whole):
                work.handle(row)


@unittest.skipIf(os.name == "nt", "the program of the workstation")
class Setup(unittest.TestCase):
    """The file as configure.py makes it, started the way the workstation starts it."""

    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.home = Path(temp.name).resolve()/"home"
        self.home.mkdir()

    def made(self, key):
        find = lambda name: next(p for p in SRC.rglob(name)).read_text("utf-8")
        files = {"windows_files.py": find("client.in").replace("PAIR_KEY", key)}
        files.update({name: find(name) for name in ("paste_guest.py", "ctrl_v.py", "claude_window.py", "native_ime.py", "toolbox.py", "workroom.py", "helpers.py")})
        bundle = base64.b64encode(zlib.compress(json.dumps(files, ensure_ascii=False).encode(), 9)).decode()
        return find("first_run.py").replace("LOCAL_BUNDLE", bundle).replace("LOCAL_RELEASE", "9.9.9").encode()

    def start(self, whole):
        work, codes = guest(), []

        def run(args, input=None, **how):
            self.assertEqual(RUN, args)
            done = subprocess.run(["env", "-i", "HOME=" + str(self.home)] + args[args.index("LANG=C.UTF-8"):], input=input, capture_output=True, timeout=how["timeout"], cwd=how["cwd"])
            codes.append(done.returncode)
            self.assertEqual(b"", done.stderr)
            return done
        work.subprocess = types.SimpleNamespace(run=run, DEVNULL=subprocess.DEVNULL)
        with contextlib.suppress(ValueError):
            for row in pieces(whole, 512):
                work.handle(row)
        self.assertLess(len(pieces(whole, 12000)), 20, "it has to stay small")
        self.assertLess(len(pieces(whole, 128)), 2048, "it has to fit even into the shortest parts")
        return codes

    def tree(self):
        return {p.relative_to(self.home).as_posix(): p.read_bytes() for p in self.home.rglob("*") if p.is_file()}

    def test_a_new_workstation(self):
        key = os.urandom(32).hex()
        self.assertEqual([0], self.start(self.made(key)))
        tree = self.tree()
        tools = ".local/share/cvm-hostfiles/"
        self.assertIn(key.encode(), tree[tools + "bridge.py"])
        self.assertEqual({tools + name for name in ("bridge.py", "toolbox.py", "workroom.py", "paste_guest.py", "ctrl_v.py", "claude_window.py", "native_ime.py")},
                         {name for name in tree if name.endswith(".py")})
        self.assertEqual(4, len([name for name in tree if name.startswith(".config/autostart/cvm-")]))
        config = json.loads(tree[".config/Claude/claude_desktop_config.json"])
        self.assertEqual(["windows-files"], list(config["mcpServers"]))
        self.assertEqual([str(self.home/tools/"bridge.py"), "--stdio"], config["mcpServers"]["windows-files"]["args"][-2:])
        for path in self.home.rglob("*"):
            self.assertEqual(0, path.stat().st_mode & 0o077, path)
        # Nothing was started. The helpers come with the desktop.
        for line in Path("/proc").glob("[0-9]*/cmdline"):
            with contextlib.suppress(OSError):
                self.assertNotIn(os.fsencode(self.home/tools), line.read_bytes())
        # Once more, for a setup that was cut off before it could note the success.
        self.assertEqual([0], self.start(self.made(key)))
        self.assertEqual(tree, self.tree())
        # Another PC gets nothing.
        self.assertEqual([3], self.start(self.made(os.urandom(32).hex())))
        self.assertEqual(tree, self.tree())

    def test_what_is_there_stays(self):
        config = self.home/".config/Claude/claude_desktop_config.json"
        config.parent.mkdir(parents=True)
        config.write_text('{"mcpServers": {"mine": {"command": "x"}}, "theme": "dark"}')
        self.assertEqual([0], self.start(self.made(os.urandom(32).hex())))
        now = json.loads(config.read_text())
        self.assertEqual(("dark", {"command": "x"}, 2), (now["theme"], now["mcpServers"]["mine"], len(now["mcpServers"])))

    def test_a_failure_leaves_nothing_behind(self):
        config = self.home/".config/Claude/claude_desktop_config.json"
        config.parent.mkdir(parents=True)
        config.write_text('{"mcpServers": {"windows-files": {"command": "somebody else"}}}')
        before = config.read_bytes()
        self.assertEqual([3], self.start(self.made(os.urandom(32).hex())))
        tree = self.tree()
        self.assertEqual(before, tree.pop(".config/Claude/claude_desktop_config.json"))
        self.assertEqual([], [name for name in tree if name.endswith((".py", ".desktop"))])


@unittest.skipIf(os.name == "nt", "the program of the workstation")
class Port(unittest.TestCase):
    """The loop that reads the serial port, control.serve, on a terminal of its own. No real port is opened."""

    def setUp(self):
        import tty
        self.near, far = os.openpty()
        tty.setraw(self.near)
        spec = importlib.util.spec_from_file_location("cvm_control_pairing", next(SRC.rglob("gateway/control.py")))
        control = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(control)
        asked = []

        def opened(path, flags):
            asked.append(path)
            return far
        control.os = types.SimpleNamespace(**{name: getattr(os, name) for name in ("O_RDWR", "O_NOCTTY", "fdopen")}, open=opened)
        ready = threading.Event()
        control.tty = types.SimpleNamespace(setraw=lambda port: (tty.setraw(port), ready.set()))  # this empties the port
        self.work = guest()

        def run():
            with contextlib.suppress(OSError):
                control.serve(self.work.handle)
        self.thread = threading.Thread(target=run, daemon=True)
        self.thread.start()
        self.assertTrue(ready.wait(10))
        self.addCleanup(self.end)
        self.left, self.asked = b"", asked

    def end(self):
        os.close(self.near)
        self.thread.join(5)

    def send(self, data, size=64):
        for at in range(0, len(data), size):
            os.write(self.near, data[at:at + size])

    def answer(self):
        while b"\n" not in self.left:
            self.assertTrue(select.select([self.near], [], [], 10)[0], "no answer")
            self.left += os.read(self.near, 65536)
        row, self.left = self.left.split(b"\n", 1)
        return json.loads(row)

    def test_parts_with_losses_in_between(self):
        whole = b"#" + os.urandom(30000)
        rows = pieces(whole, 512)
        line = lambda row: json.dumps(dict(row, nonce="%032x" % row["part"], check=zlib.crc32(row["data"].encode())), separators=(",", ":")).encode() + b"\n"
        for row in rows:
            raw = line(row)
            self.assertLess(len(raw), 800)
            if row["part"] % 9 == 4:  # some bytes are missing: the request cannot be read, or its text is too short
                self.send(raw[:30] + raw[70:])
                answer = self.answer()
                self.assertEqual((False, ""), (answer["ok"], answer["nonce"]))
                self.send(raw[:-120] + raw[-100:])
                answer = self.answer()
                self.assertEqual((True, row["part"]), (answer["ok"], answer["next"]))
            if row["part"] % 9 == 7:  # the end of the line is missing. The next hello begins with a line break of its own.
                self.send(raw[:-80] + b"\n")
                self.assertFalse(self.answer()["ok"])
            self.send(raw)
            answer = self.answer()
            self.assertEqual(("%032x" % row["part"], True), (answer["nonce"], answer["ok"]))
            if row is not rows[-1]:
                self.assertEqual((False, row["part"] + 1), (answer["paired"], answer["next"]))
        self.assertTrue(answer["paired"])
        self.assertEqual([(RUN, whole)], self.work.ran)
        self.assertEqual(["/dev/ttyS0"], self.asked)


class Station(test_startup.Gateway):
    """The workstation behind the serial line. lose: answers that get lost, once each. again: it starts anew after so many parts.

    hold: the port keeps so many bytes and the machine takes 20 in a millisecond, what comes on top of that is lost.
    longest: no longer line gets through. cut: these parts arrive too short, once each. most: it takes no more parts than that."""

    def __init__(self, name, work, lose=(), again=0, hold=0, longest=0, cut=(), most=0):
        self.work, self.lose, self.again, self.parts = work, list(lose), again, []
        self.hold, self.longest, self.cut, self.most = hold, longest, list(cut), most
        self.level, self.seen_at, self.lost, self.lines = 0, time.monotonic(), 0, []
        super().__init__(name, role="workstation")

    def take(self, data):
        if not self.hold:
            return data
        now = time.monotonic()
        self.level = max(0, self.level - (now - self.seen_at) * 20000)
        self.seen_at = now
        kept = data[:max(0, int(self.hold - self.level))]
        self.level += len(kept)
        self.lost += len(data) - len(kept)
        return kept

    def line(self, number, raw):
        self.lines.append(len(raw))
        if self.longest and len(raw) > self.longest:
            return
        try:
            row = json.loads(raw or b"{}")
        except ValueError:
            return super().line(number, raw)
        if row.get("part") in self.cut:
            self.cut.remove(row["part"])
            row["data"] = row["data"][:-7]
        if self.most and row.get("count", 0) > self.most:
            return self.say(dict(nonce=row["nonce"], ok=False, reason="pairing format rejected"))
        if row.get("op") != "pair":
            return super().line(number, raw)
        self.parts.append(row["part"])
        try:
            answer = dict(ok=True, **self.work.handle(row))
        except ValueError as error:
            answer = dict(ok=False, reason=str(error))
        if len(self.parts) == self.again:
            self.work.PAIRING.update(of=None)
        if row["part"] in self.lose:
            self.lose.remove(row["part"])
            return
        self.say(dict(nonce=row["nonce"], **answer))


@unittest.skipUnless(os.name == "nt", "named pipes of Windows")
class Computer(test_startup.Script):
    def setUp(self):
        super().setUp()
        inner = self.root/"installed"
        inner.mkdir()
        for name in ("host", "logs", "state"):
            shutil.move(self.root/name, inner/name)
        (self.root/"首次接入").mkdir()
        self.whole = b"print('stand-in')\n" + os.urandom(48000).hex().encode()
        (self.root/"首次接入/connect.py").write_bytes(self.whole)
        self.outer, self.root, self.program = self.root, inner, inner/"host/pipe.py"
        self.quick("wait=75 if part==len(parts)-1 else 5", "wait=8 if part==len(parts)-1 else 1.5")

    def quick(self, old, new):
        text = self.program.read_text("utf-8")
        self.assertEqual(1, text.count(old), old)
        self.program.write_text(text.replace(old, new), "utf-8", newline="")

    def station(self, code=0, **how):
        station = Station(self.prefix + "WS", guest(code), **how)
        self.addCleanup(station.close)
        return station

    def test_the_whole_way(self):
        station = self.station()
        answer, took = self.ask("pair", to="WS")
        self.assertEqual((dict(ok=True, paired=True), [(RUN, self.whole)]), (answer, station.work.ran))
        self.assertEqual(list(range(len(station.parts))), station.parts)
        self.assertGreater(len(station.parts), 3)
        self.assertEqual(1, station.connections)
        self.assertLess(max(station.lines), 800)
        self.assertLess(took, 40)
        kept = [p for p in self.outer.rglob("*") if p.is_file() and p.name != "connect.py" and self.whole[100:160] in p.read_bytes()]
        self.assertEqual([], kept)
        print("NOTE %d bytes in %d parts, %.1f s" % (len(self.whole), len(station.parts), took))

    def small(self):
        """A shorter file where the number of parts does not matter."""
        self.whole = b"print('stand-in')\n" + os.urandom(6000).hex().encode()
        (self.outer/"首次接入/connect.py").write_bytes(self.whole)

    def test_a_port_that_loses_what_comes_too_fast(self):
        """As on the real PC of 2026-12-26: the hello was answered, 12000 characters at once never were."""
        self.small()
        for opening in (True, False):
            station = self.station(hold=1024)
            answer, took = self.ask("pair", to="WS", opening=opening)
            self.assertEqual((dict(ok=True, paired=True), [(RUN, self.whole)], 0), (answer, station.work.ran, station.lost))
            station.close()
        # The way it was before 1.4.5, on the same port.
        self.quick("PART=512 ", "PART=12000 ")
        self.quick("SLICE=64;", "SLICE=99999;")
        self.quick("SMALLEST=128 ", "SMALLEST=12000 ")
        self.quick("def pair(quiet=120,limit=600)", "def pair(quiet=6,limit=600)")
        station = self.station(hold=1024)
        answer, took = self.ask("pair", to="WS")
        self.assertEqual((False, "COM1 startup pair no reply", []), (answer["ok"], answer["reason"], station.work.ran))
        self.assertGreater(station.lost, 8000)

    def test_a_part_that_arrives_too_short(self):
        self.small()
        station = self.station(cut=(2, 5))
        answer, took = self.ask("pair", to="WS")
        self.assertEqual((True, [(RUN, self.whole)], 1), (answer["ok"], station.work.ran, station.connections))
        self.assertEqual([0, 1, 2, 2, 3, 4, 5, 5, 6], station.parts[:9])
        self.assertLess(took, 8)  # at once, without waiting for a time to run out

    def test_a_line_that_only_carries_short_requests(self):
        self.small()
        station = self.station(longest=480)
        answer, took = self.ask("pair", to="WS")
        self.assertEqual((True, [(RUN, self.whole)]), (answer["ok"], station.work.ran))
        self.assertEqual(list(range(len(station.parts))), station.parts)
        self.assertGreater(len(station.parts), 20)

    def test_a_workstation_from_before(self):
        """It takes 64 parts at most. The PC may already be newer, because the update package does not reach the workstation."""
        station = self.station(most=64)
        answer, took = self.ask("pair", to="WS")
        self.assertEqual((True, [(RUN, self.whole)]), (answer["ok"], station.work.ran))
        self.assertLessEqual(len(station.parts), 64)

    def test_lost_answers_and_a_workstation_that_starts_anew(self):
        station = self.station(lose=(1,), again=3)
        answer, _ = self.ask("pair", to="WS", opening=False)
        self.assertEqual((True, 1), (answer["paired"], len(station.work.ran)))
        self.assertEqual([0, 1, 1, 0], [station.parts[n] for n in (0, 1, 2, 4)])
        # Now the answer that says it is done. The file does not run a second time for it.
        station.work.PAIRING.update(of=None)
        station.lose[:] = [max(station.parts)]
        answer, _ = self.ask("pair", to="WS", opening=False)
        self.assertEqual((True, 2), (answer["paired"], len(station.work.ran)))

    def test_a_refusal_ends_it(self):
        station = self.station(code=3)
        self.assertEqual("guest refused: pairing rc=3", self.ask("pair", to="WS")[0]["reason"])
        self.assertEqual(1, len(station.work.ran))
        self.assertEqual("ValueError", self.ask("pair", to="GW")[0]["reason"])

    def test_silence_ends_it(self):
        self.quick("def pair(quiet=120,limit=600)", "def pair(quiet=2,limit=600)")
        self.gateway("WS", role="workstation", deaf=99)
        began = time.monotonic()
        self.assertFalse(self.ask("pair", to="WS", opening=False)[0]["ok"])
        self.assertLess(time.monotonic() - began, 12)

    SETUP = r'''. ([scriptblock]::Create((Take "$($args[0])\Common.ps1" 'CallGuest')-join"`n"))
. ([scriptblock]::Create((Take "$($args[0])\LauncherDeployment.ps1" 'Connect-SetupClaude','Write-SetupRecord','Test-SetupRecord')-join"`n"))
$Python=$args[2];$Root=$args[3]
function ScopedVM($role){[pscustomobject]@{Id=[guid]'%s'}}
function Write-Stage($text){"say $text"}
function Set-SetupProgress($step,$text,$more,$part){"window $step $text"}
function Kept{if([IO.File]::Exists("$Root\state\setup.paired")){"kept $([IO.File]::ReadAllText("$Root\state\setup.paired"))"}else{'nothing kept'}}
''' % MACHINE

    def test_the_setup_connects_once(self):
        station = self.station()
        rows = self.shell(self.SETUP + "Connect-SetupClaude;Kept;'again';Connect-SetupClaude;'end'")
        self.assertEqual(["kept " + MACHINE, "again", "end"], rows[2:])
        self.assertEqual((["say", "window"], 1), ([row.split()[0] for row in rows[:2]], len(station.work.ran)))

    def test_an_older_workstation_never_stops_the_setup(self):
        gate = self.gateway("WS", role="workstation", answers={"pair": "unknown operation"})
        rows = self.shell(self.SETUP + "[IO.File]::WriteAllText(\"$Root\\state\\setup.paired\",'of another machine');Connect-SetupClaude;Kept;Connect-SetupClaude;Kept;'goes on'")
        self.assertEqual(["nothing kept", "nothing kept", "goes on"], [row for row in rows if not row.startswith(("say ", "window "))])
        self.assertIn("unknown operation", rows[-3])
        self.assertIn("手动连一次", rows[-3])
        self.assertEqual(1, len(gate.ops("pair")))


for _name in [n for n in dir(test_startup.Script) if n.startswith("test_")]:
    setattr(Computer, _name, None)  # they run in test_startup.py


class Order(unittest.TestCase):
    def test_where_it_stands_in_the_setup(self):
        deploy = next(SRC.rglob("Deploy-ClaudeVM.ps1")).read_text("utf-8-sig")
        self.assertLess(deploy.index("Write-SetupRecord 'setup.password'"), deploy.index("Connect-SetupClaude\n"))
        self.assertLess(deploy.index("Connect-SetupClaude\n"), deploy.index("Complete-LauncherDesktop $p;return"))
        self.assertEqual(1, deploy.count("Connect-SetupClaude"))
        # Only the setup of a new workstation does it. Everyday starts and updates never do.
        users = {p.name for p in SRC.rglob("*") if p.suffix in (".ps1", ".py", ".cs", ".in", ".sh") and "Connect-SetupClaude" in p.read_text("utf-8", "replace")}
        self.assertEqual({"Deploy-ClaudeVM.ps1", "LauncherDeployment.ps1"}, users)


if __name__ == "__main__":
    unittest.main()
