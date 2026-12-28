"""The lines to the gateway and to the workstation: silence, a lost first frame, a wrong peer, a refusal, a lost answer.

The shipped pipe.py, the shipped PowerShell functions and the generated start script run for real. The machines are
stand-ins behind pipes with names of their own. No virtual machine, no network and none of the real pipes are touched."""
import ctypes
from ctypes import wintypes
import hashlib
import json
import os
from pathlib import Path
import re
import subprocess
import sys
import tempfile
import threading
import time
import unittest

ROOT = Path(__file__).resolve().parent
HOST = next((ROOT/"src").rglob("pipe.py")).parent if os.name == "nt" else None
SHELL = Path(os.environ.get("SystemRoot", "C:/Windows"))/"System32/WindowsPowerShell/v1.0/powershell.exe"
GOOD = dict(ipv4="192.0.2.12", ready=True, firewall=True, forwardingLease=True, dns=True, ipv6Blocked=True)
OPEN = "CVM_VIEW_OPEN_PID"


class Gateway:
    """Answers line by line like gateway/control.py. deaf: so many connections stay silent. drop: loses the first frame of each."""

    def __init__(self, name, deaf=0, drop=False, role="gateway", answers=None, busy=0):
        self.k = ctypes.WinDLL("kernel32", use_last_error=True)
        self.k.CreateNamedPipeW.restype = wintypes.HANDLE
        self.name, self.deaf, self.drop, self.role, self.answers = name, deaf, drop, role, {"probe": GOOD, "arm": {}, "seal": {}, **(answers or {})}
        self.busy, self.seen, self.connections, self.stop = busy, [], 0, False
        self.pipe = self.k.CreateNamedPipeW(name, 3, 0, 1, 65536, 65536, 0, None)
        assert self.pipe not in (None, wintypes.HANDLE(-1).value), ctypes.get_last_error()
        self.pipe = wintypes.HANDLE(self.pipe)
        self.thread = threading.Thread(target=self.serve, daemon=True)
        self.thread.start()

    def close(self):
        self.stop = True
        ctypes.WinDLL("kernel32").WaitNamedPipeW(self.name, 1)
        try:
            open(self.name, "r+b", buffering=0).close()  # ends a waiting ConnectNamedPipe
        except OSError:
            pass
        self.thread.join(5)
        self.k.CloseHandle(self.pipe)

    def take(self, data):
        """What of these bytes reaches the machine. A line can lose some, see test_pairing.py."""
        return data

    def say(self, row):
        data, done = (json.dumps(row) + "\n").encode(), wintypes.DWORD()
        self.k.WriteFile(self.pipe, data, len(data), ctypes.byref(done), None)

    def serve(self):
        while not self.stop:
            if not self.k.ConnectNamedPipe(self.pipe, None) and ctypes.get_last_error() != 535:
                return
            self.connections += 1
            number, buf, first = self.connections, b"", self.drop
            while True:
                count = wintypes.DWORD()
                if not self.k.PeekNamedPipe(self.pipe, None, 0, None, ctypes.byref(count), None):
                    break
                if not count.value:
                    time.sleep(.01)
                    continue
                piece = ctypes.create_string_buffer(count.value)
                if not self.k.ReadFile(self.pipe, piece, count.value, ctypes.byref(count), None):
                    break
                if first:
                    first = False
                    continue
                buf += self.take(piece.raw[:count.value])
                while b"\n" in buf:
                    raw, buf = buf.split(b"\n", 1)
                    self.line(number, raw)
            self.k.DisconnectNamedPipe(self.pipe)

    def line(self, number, raw):
        try:
            row = json.loads(raw)
            op, nonce = row["op"], row["nonce"]
        except ValueError:
            self.seen.append((number, "empty" if not raw else "broken"))
            if number > self.deaf:
                self.say(dict(nonce="", ok=False, reason="JSONDecodeError"))
            return
        self.seen.append((number, op))
        if number <= self.deaf:
            return
        if op == "ping":
            if self.busy:
                time.sleep(self.busy)
                self.busy = 0
            self.say(dict(nonce=nonce, ok=True, role=self.role))
        elif self.answers.get(op) == "silent":
            return
        elif isinstance(self.answers.get(op), str):
            self.say(dict(nonce=nonce, ok=False, reason=self.answers[op]))
        else:
            self.say(dict(nonce=nonce, ok=True, **self.answers[op]))

    def ops(self, name):
        return [n for n, op in self.seen if op == name]


@unittest.skipUnless(os.name == "nt", "named pipes of Windows")
class Line(unittest.TestCase):
    number = 0

    def setUp(self):
        folder = tempfile.TemporaryDirectory(prefix="cvm-start-")
        self.addCleanup(folder.cleanup)
        self.root = Path(folder.name)
        for name in ("host", "logs", "state"):
            (self.root/name).mkdir()
        Line.number += 1
        self.prefix = r"\\.\pipe\cvm-fixture-%d-%d-" % (os.getpid(), Line.number)
        self.program = self.root/"host/pipe.py"
        text = (HOST/"pipe.py").read_text("utf-8")
        real = re.findall(r'r"(\\\\\.\\pipe\\[A-Za-z]+-)"', text)
        self.assertEqual(1, len(real), "the pipe name must be in one place, or this test could reach a real machine")
        # The Python of the build tools does not look into the folder of the script by itself. An installed one does.
        self.text = text.replace(real[0], self.prefix).replace("import base64, ctypes", "import sys;sys.path.insert(0,__file__.rpartition('\\\\')[0])\nimport base64, ctypes", 1)
        (self.root/"host/bootstrap_stages.py").write_bytes((HOST/"bootstrap_stages.py").read_bytes())
        # Stands for the saved route. The real one needs the owner's own network data.
        (self.root/"host/profile.py").write_text('from pathlib import Path\nROOT=Path(__file__).resolve().parents[1]\ndef load_profile(name):return {},[{"name":"fixture"}]\n', "utf-8")
        self.pace()

    def pace(self, wait=None, pause=None, whole=None):
        """The shipped times, or shorter ones so that a long silence does not take minutes here."""
        text = self.text
        for old, new in (("HELLO_WAIT=6", wait and "HELLO_WAIT=%s" % wait), ("HELLO_PAUSE=2", pause and "HELLO_PAUSE=%s" % pause),
                         ('"fault-status":8}.get(op,75)', whole and '"fault-status":8}.get(op,%s)' % whole),
                         ("next_ping=time.monotonic()+1.5", wait and "next_ping=time.monotonic()+%s" % (wait/4)),
                         ("left()<HELLO_PAUSE+1", pause and "left()<HELLO_PAUSE")):
            self.assertEqual(1, text.count(old), old)
            text = text.replace(old, new or old)
        self.program.write_text(text, "utf-8", newline="")

    def gateway(self, where="GW", **how):
        gate = Gateway(self.prefix + where, **how)
        self.addCleanup(gate.close)
        return gate

    def workstation(self, **how):
        return self.gateway("WS", **{"role": "workstation", "answers": {"session-status": dict(xrdp=True), "password": dict(updated=True)}, **how})

    def ask(self, *args, opening=True, to="GW", typed=None):
        env = {k: v for k, v in os.environ.items() if k != OPEN}
        if opening:
            env[OPEN] = str(os.getpid() if opening is True else opening)
        began = time.monotonic()
        done = subprocess.run([sys.executable, "-B", str(self.program), to, *args], input=typed, capture_output=True, env=env, timeout=60, creationflags=subprocess.CREATE_NO_WINDOW)
        self.assertEqual(b"", done.stderr)
        *told, answer = [json.loads(row) for row in done.stdout.splitlines()]
        self.told = [row.pop("line") for row in told]
        self.assertFalse(any(told), "nothing but the two known words may come before the answer")
        return json.loads(done.stdout.splitlines()[-1]), time.monotonic() - began

    def log(self):
        file = self.root/"logs/startup-channel.log"
        rows = file.read_text("ascii").splitlines() if file.is_file() else []
        for row in rows:
            # Nothing but time, operation, stage and numbers may ever get in there.
            self.assertRegex(row, r"\A\d{4}-\d\d-\d\dT\d\d:\d\d:\d\d[+-]\d{4} [a-z-]{2,24} [a-z-]{6,24} line=\d+ after=\d+\.\ds\Z")
        return [" ".join(row.split()[1:4]) for row in rows]

    def test_silent_line_is_opened_again(self):
        """With the shipped times. The exit check itself is sent once."""
        gate = self.gateway(deaf=1)
        answer, took = self.ask("probe", GOOD["ipv4"])
        self.assertEqual((True, GOOD["ipv4"]), (answer["ok"], answer["ipv4"]))
        # One 3 s read-only hello and a short pause, formerly 6 s + 2 s.
        self.assertTrue(3 < took < 6.5, took)
        self.assertEqual([2], gate.ops("probe"))
        self.assertEqual(["probe handshake-silent line=1", "probe answered line=2"], self.log())
        self.assertEqual(["again", "answers"], self.told)
        print("NOTE one silent line: exit check answered after %.1f s" % took)

    def test_a_second_connection_retains_the_full_wait(self):
        """A slow machine after a failed first contact still has a full handshake window."""
        gate = self.gateway(deaf=1, busy=3.7)
        answer, took = self.ask("probe", GOOD["ipv4"])
        self.assertTrue(answer["ok"], answer)
        self.assertEqual([2], gate.ops("probe"))
        self.assertEqual(["again", "answers"], self.told)
        self.assertTrue(6.8 < took < 13, took)

    def test_a_state_change_keeps_the_original_deadline(self):
        gate = self.gateway(deaf=1)
        answer, took = self.ask("seal")
        self.assertTrue(answer["ok"], answer)
        self.assertEqual([2], gate.ops("seal"))
        self.assertEqual(["again", "answers"], self.told)
        self.assertTrue(7.5 < took < 12, took)

    def test_healthy_line(self):
        gate = self.gateway()
        answer, took = self.ask("probe", GOOD["ipv4"])
        self.assertTrue(answer["ok"])
        self.assertLess(took, 3)
        self.assertEqual([1], gate.ops("probe"))
        # One empty line comes with the hello. The request adds no second one.
        self.assertEqual(["empty", "ping", "probe"], [op for _, op in gate.seen])
        self.assertEqual(([], []), (self.log(), self.told))

    def test_lasting_silence_is_never_an_answer(self):
        self.pace(.4, .1, 4)
        gate = self.gateway(deaf=99)
        answer, took = self.ask("probe", GOOD["ipv4"])
        self.assertEqual(dict(ok=False, reason="COM1 startup handshake timeout"), answer)
        self.assertTrue(3.5 < took < 8, took)
        self.assertGreaterEqual(gate.connections, 5)
        self.assertEqual([], gate.ops("probe"))
        self.assertTrue(all("probe handshake-silent" in row for row in self.log()))

    def test_wrong_peer_and_refusal_end_it_at_once(self):
        gate = self.gateway(role="workstation")
        answer, took = self.ask("probe", GOOD["ipv4"])
        self.assertEqual(dict(ok=False, reason="unexpected serial peer"), answer)
        self.assertEqual((1, []), (gate.connections, gate.ops("probe")))
        self.assertLess(took, 3)
        self.assertEqual(["probe handshake-wrong-peer line=1"], self.log())

    def test_refusal_is_not_asked_twice(self):
        gate = self.gateway(answers=dict(probe="observed IPv4 differs from selected profile"))
        answer, took = self.ask("probe", GOOD["ipv4"])
        self.assertEqual("guest refused: observed IPv4 differs from selected profile", answer["reason"])
        self.assertEqual((1, [1]), (gate.connections, gate.ops("probe")))
        self.assertEqual([], self.log())

    def test_lost_answer_is_not_asked_twice(self):
        self.pace(.4, .1, 3)
        gate = self.gateway(answers=dict(probe="silent", arm="silent"))
        for op in ("probe", "arm"):
            answer, took = self.ask(op, "fixture")
            self.assertEqual(dict(ok=False, reason="COM1 startup %s no reply" % op), answer)
            self.assertEqual(1, len(gate.ops(op)))
        self.assertEqual(["probe answer-silent line=1", "arm answer-silent line=1"], self.log())

    def test_one_warm_probe_fits_a_short_write_buffer(self):
        """Deterministic congestion at the sender boundary. The synthetic sink drops the end of bursts over 16 bytes."""
        gate = self.gateway()
        self.pace(.4, .1, 3)
        src = self.program.read_text("utf-8")
        needle = "if f.write(piece)!=len(piece):"
        self.assertEqual(src.count(needle), 1)
        # A serial driver may acknowledge the entire write before the receiver has taken it.
        shim = 'with (ROOT/"sizes").open("a",encoding="ascii") as log:print(len(piece),file=log)\n        if f.write(piece[:16])!=len(piece[:16]):'
        self.program.write_text(src.replace(needle, shim), "utf-8", newline="")
        reply, _ = self.ask("probe", GOOD["ipv4"])
        self.assertTrue(reply.get("ok"))
        self.assertEqual([1], gate.ops("probe"))
        self.assertEqual([], gate.ops("broken"))
        sizes = list(map(int, (self.root/"sizes").read_text("ascii").split()))
        self.assertGreater(sum(sizes),64)
        self.assertTrue(all(0 < n <= 16 for n in sizes), sizes)
        self.assertEqual([], self.log())

    def test_busy_gateway_keeps_its_time(self):
        """It answers the hello after 3 of the short waits. The start goes on, and the check is still sent once."""
        self.pace(.6, .1, 6)
        gate = self.gateway(busy=2)
        answer, took = self.ask("probe", GOOD["ipv4"])
        self.assertTrue(answer["ok"], answer)
        self.assertEqual(1, len(gate.ops("probe")))

    def test_other_steps_of_the_start(self):
        """Arm asks who is there before the route is read. That question used to be sent once and the first frame can get lost."""
        gate = self.gateway(drop=True)
        answer, took = self.ask("arm", "fixture")
        self.assertTrue(answer["ok"], answer)
        self.assertLess(took, 8)
        self.assertEqual(1, len(gate.ops("arm")))

    def test_everybody_else_is_unchanged(self):
        """The watch and the management window: one line, the old words, the old empty lines, nothing written."""
        self.pace(.4, .1, 3)
        gate = self.gateway(deaf=1)
        answer, took = self.ask("probe", GOOD["ipv4"], opening=False)
        self.assertEqual(dict(ok=False, reason="COM1 open, no agent reply"), answer)
        self.assertEqual(1, gate.connections)
        answer, took = self.ask("probe", GOOD["ipv4"], opening=4)  # the number of some other process
        self.assertTrue(answer["ok"])
        self.assertEqual(["empty", "ping", "empty", "probe"], [op for n, op in gate.seen if n == 2])
        self.assertEqual([], self.log())

    def test_workstation_is_asked_first(self):
        """The first frame of a line can get lost. That used to cost the whole time of the request, 75 seconds."""
        for opening in (True, False):
            work = self.workstation(drop=True)
            answer, took = self.ask("session-status", to="WS", opening=opening)
            self.assertEqual((True, True), (answer["ok"], answer["xrdp"]))
            self.assertLess(took, 5)
            self.assertEqual((1, 1), (work.connections, len(work.ops("session-status"))))
            self.assertEqual([], self.told)
            work.close()
        print("NOTE first frame to the workstation lost: answered after %.1f s" % took)

    def test_silent_workstation_is_opened_again(self):
        self.pace(.6, .2, 8)
        work = self.workstation(deaf=2)
        answer, took = self.ask("session-status", to="WS")
        self.assertTrue(answer["ok"], answer)
        self.assertEqual([3], work.ops("session-status"))
        self.assertEqual(["again", "again", "answers"], self.told)
        self.assertEqual(["session-status handshake-silent line=1", "session-status handshake-silent line=2", "session-status answered line=3"], self.log())

    def test_first_hello_lost_on_read_only_open(self):
        peer = self.gateway(drop=True)
        times = []
        for i in range(3):
            answer, took = self.ask("probe", GOOD["ipv4"])
            self.assertTrue(answer["ok"])
            self.assertEqual(list(range(1, i+2)), peer.ops("probe"))
            self.assertEqual([], self.told)
            times.append(took)
        print("Read-only open, first hello dropped:", [round(t, 3) for t in times])
        self.assertLess(sorted(times)[1], 1.5)
        self.assertEqual([], self.log())

    def test_workstation_that_never_answers(self):
        self.pace(.4, .1, 3)
        work = self.workstation(deaf=99)
        for opening, reason in ((True, "COM1 startup handshake timeout"), (False, "COM1 open, no agent reply")):
            answer, took = self.ask("session-status", to="WS", opening=opening)
            self.assertEqual(dict(ok=False, reason=reason), answer)
        self.assertEqual([], work.ops("session-status"))
        self.assertNotIn("answers", self.told)

    def test_password_goes_only_to_the_workstation(self):
        """The login of the first setup. It leaves once, after the workstation has said on the same line who it is."""
        typed = b"fixture-only-1\n"
        work = self.workstation(drop=True)
        answer, took = self.ask("password", to="WS", opening=False, typed=typed)
        self.assertEqual((True, True), (answer["ok"], answer["updated"]))
        self.assertEqual(1, len(work.ops("password")))
        last = [op for number, op in work.seen if number == work.connections]
        self.assertLess(last.index("ping"), last.index("password"))
        work.close()
        # Somebody else on the line: first from the start, then only after the first question.
        for replies in (["gateway"], ["workstation", "gateway"]):
            other = self.workstation()
            say = other.say
            other.say = lambda row: say({**row, "role": replies[min(other.connections, len(replies)) - 1]} if "role" in row else row)
            answer, took = self.ask("password", to="WS", opening=False, typed=typed)
            self.assertEqual(dict(ok=False, reason="unexpected serial peer"), answer)
            self.assertEqual(len(replies), other.connections)
            self.assertEqual([], other.ops("password"))
            other.close()
        self.assertEqual([], self.log())

    def test_ping_alone_is_sent_once(self):
        """It may reach a machine that is still in its boot menu, so it does not type there again and again."""
        text = self.program.read_text("utf-8")
        self.assertEqual(1, text.count('"ping":10,'))
        self.program.write_text(text.replace('"ping":10,', '"ping":4,'), "utf-8", newline="")
        for where in ("GW", "WS"):
            peer = self.gateway(where, deaf=99)
            answer, took = self.ask("ping", to=where)
            self.assertFalse(answer["ok"])
            self.assertEqual(1, len(peer.ops("ping")))

    def test_log_stays_small(self):
        log = self.root/"logs/startup-channel.log"
        row = b"2026-01-01T00:00:00+0000 probe handshake-silent line=1 after=6.0s\n"
        log.write_bytes(row*1500)
        self.gateway(role="workstation")
        self.ask("probe", GOOD["ipv4"])
        self.assertLess(log.stat().st_size, 34000)
        self.assertEqual("probe handshake-wrong-peer line=1", self.log()[-1])


@unittest.skipUnless(os.name == "nt", "PowerShell of Windows")
class Script(Line):
    """The PowerShell side, taken out of the shipped files by the parser."""

    def shell(self, body):
        start = '''$ErrorActionPreference='Stop';[Console]::OutputEncoding=[Text.UTF8Encoding]::new($false)
function Take($file,[string[]]$names){$err=$null;$ast=[Management.Automation.Language.Parser]::ParseInput([IO.File]::ReadAllText($file),[ref]$null,[ref]$err);if($err){throw "$err"}
 foreach($f in $ast.EndBlock.Statements){if($f -is [Management.Automation.Language.FunctionDefinitionAst] -and $f.Name -in $names){$f.Extent.Text}}}
'''
        env = {k: v for k, v in os.environ.items() if k != OPEN}
        file = self.root/"check.ps1"
        file.write_text(start + body, "utf-8-sig")
        done = subprocess.run([str(SHELL), "-NoProfile", "-NonInteractive", "-ExecutionPolicy", "Bypass", "-File", str(file), str(HOST), str(HOST.parent), sys.executable, str(self.root)],
                              capture_output=True, env=env, timeout=60, creationflags=subprocess.CREATE_NO_WINDOW)
        self.assertEqual(b"", done.stderr, done.stderr.decode("utf-8", "replace")[-900:])
        return done.stdout.decode("utf-8").splitlines()

    def stage(self):
        """The folder compile_check made. It holds the generated start script."""
        for parent in Path(os.environ["CVM_REVIEW"]).parents:
            for file in parent.glob("*HyperV/app/ViewWorker.ps1"):
                return parent, file
        self.fail("compile a stage first")

    def test_ready_hint_changes_only_the_wait_for_a_daily_ping(self):
        """The hint is local. A non-view caller keeps its original reply budget."""
        peer = self.workstation(deaf=1)
        answer, took = self.ask("ping", "ready", to="WS")
        self.assertFalse(answer["ok"])
        self.assertLess(took, 6)
        self.assertEqual([1], peer.ops("ping"))
        peer.busy = 3.0
        answer, _ = self.ask("ping", "ready", to="WS", opening=False)
        self.assertTrue(answer["ok"])
        self.assertEqual([1, 2], peer.ops("ping"))

    def test_silent_readiness_is_fast_but_never_admits(self):
        peer = self.workstation(deaf=1)
        failed, took = self.ask("ping", "ready", to="WS")
        self.assertFalse(failed["ok"])
        good, second = self.ask("ping", "ready", to="WS")
        self.assertTrue(good["ok"])
        self.assertEqual("workstation", good["role"])
        self.assertEqual([1, 2], peer.ops("ping"))
        print("WS silent ready / fresh ready (seconds)",round(took,3),round(second,3))
        self.assertLess(took,2.2)

    def test_ready_poll_schedule_preserves_full_deadlines(self):
        rows = self.shell(r'''
. ([scriptblock]::Create((Take "$($args[0])\Common.ps1" 'WaitGuest')-join[Environment]::NewLine))
$stageSink=$true
function Test-SetupStop{}
function Set-SetupProgress{}
function Write-Stage{}
function Start-Sleep([int]$Seconds,[int]$Milliseconds){$pauses.Add(1000*$Seconds+$Milliseconds)}
function CallGuest($role,$op,$hints){
 if($role -ne 'WS' -or $op -ne 'ping'){throw 'unexpected op'}
 $calls.Add($(if($hints -and $hints[0] -ceq 'ready'){'short'}else{'full'}))
 if($calls.Count -ge 5){return @{ok=$true;role='workstation';wsRevision=1}}
 throw 'still booting'
}
foreach($path in 'ordinary','first','warm','other'){
 $calls=[Collections.Generic.List[string]]::new();$pauses=[Collections.Generic.List[int]]::new()
 $env:CVM_VIEW_OPEN_PID=if($path -eq 'other'){'0'}else{[string]$PID}
 $stageSink=$path -ne 'ordinary'
 WaitGuest WS 30 -AlreadyUp:($path -ne 'first')
 ($calls -join ',')+' '+($pauses -join ',')
}
''')
        usual = "full,full,full,full,full 2000,2000,2000,2000"
        self.assertEqual([usual, usual, "short,short,short,full,short 300,300,300,300", usual], rows)

    def test_open_contention_waits_before_dispatch(self):
        """Take the launch lock on a real isolated file. No Hyper-V command is loaded."""
        rows = self.shell(r'''
$Root=$args[3];$DesktopTicket=$true;$StageSink=$true;$env:CVM_VIEW_OPEN_PID=[string]$PID
. ([scriptblock]::Create((Take "$($args[0])\Common.ps1" 'LockProject')-join[Environment]::NewLine))
. ([scriptblock]::Create((Take "$($args[1])\Start-ClaudeVM.ps1" 'Lock-DesktopLaunch')-join[Environment]::NewLine))
$events=[Collections.Generic.List[string]]::new()
function Write-Stage([string]$Message){$events.Add('waiting')}
function Start-Sleep([int]$Milliseconds){
 if($Milliseconds -ne 200){throw 'wrong interval'}
 $events.Add('tick');if($events.Count -eq 3){$block.Dispose()}
}
$block=LockProject
try{
 $mine=Lock-DesktopLaunch
 if($mine -isnot [IO.FileStream]){throw 'did not get a file'}
 $events.Add('acquired')
 $env:CVM_VIEW_OPEN_PID='0'
 try{Lock-DesktopLaunch}catch [IO.IOException]{$events.Add('other refused')}
}finally{if($mine){$mine.Dispose()};$block.Dispose()}
$env:CVM_VIEW_OPEN_PID=[string]$PID
function LockProject {throw [UnauthorizedAccessException]::new('no')}
try{Lock-DesktopLaunch}catch [UnauthorizedAccessException]{$events.Add('access refused')}
$events
''')
        self.assertEqual(["waiting", "tick", "tick", "acquired", "other refused", "access refused"], rows)

    def test_only_verified_viewer_timeout_categories(self):
        stage, script = self.stage()
        self.assertIn("SafeReason $_.Exception.Message -ViewOpen:($request.op -ceq 'open')", script.read_text("utf-8-sig"))
        self.assertNotIn("-ViewOpen:", (script.parent/"Worker.ps1").read_text("utf-8-sig"))
        cases = {
            "GW/probe (COM1 startup probe no reply)": "GatewayCheckSilent",
            "GW/fault-status (COM1 startup fault-status no reply)": "GatewayCheckSilent",
            "GW/probe (COM1 startup handshake timeout)": "GatewayCheckSilent",
            "WS/public (COM1 startup public no reply)": "DesktopCheckSilent",
            "WS/public (COM1 pipe access denied)": "Access",
            "GW/probe (unexpected serial peer)": "Identity",
            "WS/public (unexpected serial peer)": "Identity",
            "GW/probe (guest refused: observed IPv4 differs from selected profile)": "IPv4",
            "GW/probe (guest refused: firewall not loaded)": "Firewall",
            "GW/arm (COM1 startup arm no reply)": "Interrupted",
            "GW/seal (COM1 startup short write)": "Interrupted",
            "WS/password (COM1 pipe disconnected)": "Interrupted",
            "GW/probe (COM1 startup public no reply)": "Serial",
        }
        body = r'''. ([scriptblock]::Create((Take "$($args[1])\app\Operations.ps1" 'SafeReason')-join[Environment]::NewLine))
'''
        body += "".join("SafeReason 'Guest operation failed: %s' -ViewOpen\n" % text for text in cases)
        body += "SafeReason 'Guest operation failed: GW/probe (COM1 startup probe no reply)'\n"
        self.assertEqual([*cases.values(), "Serial"], self.shell(body))

    def test_generated_start_script(self):
        stage, file = self.stage()
        gate = self.gateway(deaf=1)
        self.pace(.8, .2, 20)
        rows = self.shell('''$file='%s';$Python=$args[2];$Root=$args[3]
. ([scriptblock]::Create((Take "$($args[0])\\Common.ps1" 'CallGuest','ProbeGate')-join"`n"))
. ([scriptblock]::Create((Take "$($args[1])\\app\\Operations.ps1" 'GateStage','SendStage')-join"`n"))
function Write-Stage([string]$Message){& {param($text) GateStage $text} $Message} # as Start-ClaudeVM.ps1 does it
$ast=[Management.Automation.Language.Parser]::ParseInput([IO.File]::ReadAllText($file),[ref]$null,[ref]$null)
$branch=@($ast.FindAll({param($x)$x -is [Management.Automation.Language.IfStatementAst] -and $x.Extent.Text.Contains('%s')},$true)|Sort-Object {$_.Extent.Text.Length})[0]
$run=[scriptblock]::Create($branch.Extent.Text)
function InvokeDesk($r){"$($r.op) env=$($env:%s -ceq [string]$PID)";if($r.op -eq 'open'){(ProbeGate '%s').ipv4}}
foreach($op in 'open','status'){$request=[pscustomobject]@{op=$op};. $run;$result;"$op left=$([bool](Test-Path Env:%s))"}
function InvokeDesk($r){throw 'fixture'}
$request=[pscustomobject]@{op='open'};try{. $run}catch{"$_ left=$([bool](Test-Path Env:%s))"}
''' % (file, OPEN, OPEN, GOOD["ipv4"], OPEN, OPEN))
        self.assertEqual(['{"stage":"Again"}', '{"stage":"Answers"}'], rows[:2])
        self.assertEqual(["open env=True", GOOD["ipv4"], "open left=False", "status env=False", "status left=False", "fixture left=False"], rows[2:])
        self.assertEqual([2], gate.ops("probe"))
        # The watch and the helpers start after the mark is gone, so they never belong to the start.
        text = file.read_text("utf-8-sig")
        self.assertLess(text.index("Remove-Item Env:" + OPEN), text.index("Watch-ViewNetwork.ps1"))
        self.assertEqual(1, text.count("$env:" + OPEN))
        self.assertNotIn(OPEN, (file.parent/"Worker.ps1").read_text("utf-8-sig"))

    def test_words_of_the_start_window(self):
        """What the scripts write down becomes one fixed word, and the window has a sentence for each."""
        lines = {"Waiting for previous desktop check.": "OpenWait", "WS waiting for workstation via COM1 (limit 120 seconds).": "WSStart",
                 "Starting the project GW with its WAN disconnected.": "GWStart", "GW waiting for gateway via COM1 (limit 720 seconds).": "SerialWait",
                 "Rechecking IPv4 and DNS on the running desktop.": "Probing",
                 "Booting WS offline during gateway checks.": "WSOffline",
                 "Verifying workstation egress.": "WSExit",
                 "Checking transfer disk handoff.": "TransferCheck",
                 "Verifying egress after disk handoff.": "FinalExit",
                 "GW elapsed=12s lastStage= status=COM1 open, no agent reply": "SerialWait", "WS elapsed=12s lastStage= status=COM1 open, no agent reply": "WSStart",
                 "Gateway checks passed. Starting the project workstation.": "Admitted", "WS is silent. Opening the line again.": "Again", "GW answers again.": "Answers"}
        body = '. ([scriptblock]::Create((Take "$($args[1])\\app\\Operations.ps1" \'GateStage\',\'SendStage\')-join"`n"))\n' + "".join("GateStage '%s'\n" % line for line in lines)
        self.assertEqual(list(lines.values()), [json.loads(row)["stage"] for row in self.shell(body)])
        window = next((ROOT/"src").rglob("SessionWindow.in")).read_text("utf-8")
        for word in set(lines.values()):
            self.assertEqual(1, window.count('case "%s":return "' % word), word)

    def test_reasons_name_the_machine_that_is_silent(self):
        """The workstation is asked only after the exit has passed. Its silence says nothing about the network."""
        silent = "(COM1 open, no agent reply)"
        lines = {"Guest operation failed: WS/session-status (COM1 startup handshake timeout)": "WSSerial", "Guest operation failed: WS/public " + silent: "WSSerial",
                 "WS bootstrap failed after 120s. Last status: Guest operation failed: WS/ping %s." % silent: "WSSerial",
                 "Selected profile changed": "ProfileChanged", "Workstation private link not ready": "LinkWait",
                 "GW bootstrap failed after 720s. Last status: Guest operation failed: GW/ping %s." % silent: "Serial",
                 "Guest operation failed: GW/probe (COM1 startup probe no reply)": "Serial", "Guest operation failed: GW/arm " + silent: "Serial",
                 "Guest operation failed: WS/mount-exchange " + silent: "Mount", "Guest operation failed: WS/release-disk " + silent: "GuestBusy",
                 "Guest operation failed: GW/probe (guest refused: observed IPv4 differs from selected profile)": "IPv4"}
        body = '. ([scriptblock]::Create((Take "$($args[1])\\app\\Operations.ps1" \'SafeReason\')-join"`n"))\n' + "".join("SafeReason '%s'\n" % line for line in lines)
        self.assertEqual(list(lines.values()), self.shell(body))
        for name, words in (("SessionState.cs", 'case "%s":return "'), ("quick/Desktop.cs", '{"%s","')):
            text = next((ROOT/"src").rglob(name)).read_text("utf-8")
            for code in ("Serial", "WSSerial"):
                self.assertEqual(1, text.count(words % code), (name, code))

    # The machines are played by a table. Every order that would reach Windows is written down instead.
    PLAY = '''. ([scriptblock]::Create((Take "$($args[1])\\app\\Operations.ps1" 'Restart-SilentGateway','Stop-ProjectGateway','SafeReason')-join"`n"))
function Start-Sleep {}
function AssertTopology {'topology'}
function ScopedVM($role){[pscustomobject]@{Name=$role;State=$script:now[$role]}}
function Disconnect-DesktopUplink {[Console]::WriteLine('cut')}
function SendStage($x){[Console]::WriteLine("stage $x")}
function CallGuest($role,$op){[Console]::WriteLine("$role $op");if($script:line){throw $script:line}}
function Set-ProjectVMPower($role,$from,[int]$Seconds){[Console]::WriteLine("ask $role $Seconds");if($script:hears){$script:now[$role]='Off'}else{throw 'vm-state transition incomplete'}}
function Stop-VM {param($VM,[switch]$TurnOff,[switch]$Force,$Confirm,$ErrorAction) [Console]::WriteLine("off $($VM.Name)");$script:now[$VM.Name]='Off'}
$silent='Guest operation failed: GW/ping (COM1 open, no agent reply)'
function Play($ws,$gw,$line,[bool]$hears,[scriptblock]$do){$script:now=@{WS=$ws;GW=$gw};$script:line=$line;$script:hears=$hears;try{$r=@(& $do)[-1];[Console]::WriteLine("done $($r.restarted) $($now.GW)")}catch{[Console]::WriteLine("refused $(SafeReason $_.Exception.Message)")};[Console]::WriteLine('--')}
'''

    def played(self, *calls):
        return [part.strip().splitlines() for part in "\n".join(self.shell(self.PLAY + "\n".join(calls) + "\n")).split("--")[:-1]]

    def test_a_silent_gateway_gets_a_new_start(self):
        """Only with the workstation off, only when it does not answer, and with its way out cut before anything else."""
        do = "{Restart-SilentGateway}"
        rows = self.played("Play Off Running $silent $true " + do, "Play Off Running $silent $false " + do, "Play Off Running '' $true " + do,
                           "Play Running Running $silent $true " + do, "Play Off Off $silent $true " + do, "Play Off Paused $silent $true " + do,
                           "Play Off Running 'Guest operation failed: GW/ping (unexpected serial peer)' $true " + do)
        self.assertEqual([["cut", "GW ping", "stage GWRestart", "ask GW 40", "done True Off"],
                          ["cut", "GW ping", "stage GWRestart", "ask GW 40", "GW ping", "off GW", "done True Off"],
                          ["cut", "GW ping", "done False Running"], ["refused WSOn"], ["done False Off"], ["refused Power"]], rows[:6])
        self.assertEqual(["cut", "GW ping"], rows[6][:2])
        self.assertTrue(rows[6][2].startswith("refused "))

    def test_only_a_deaf_gateway_is_switched_off(self):
        do = "{Stop-ProjectGateway 120}"
        rows = self.played("Play Off Running $silent $true " + do, "Play Off Running '' $false " + do, "Play Running Running $silent $false " + do, "Play Off Running $silent $false " + do)
        self.assertEqual([["ask GW 120", "done  Off"], ["ask GW 120", "GW ping", "refused Power"], ["ask GW 120", "refused WSOn"], ["ask GW 120", "GW ping", "off GW", "done  Off"]], rows)
        text = (HOST.parent/"app/Operations.ps1").read_text("utf-8-sig")
        self.assertEqual(1, text.count("-TurnOff"))  # nowhere else, and never the workstation
        self.assertIn("Stop-VM -VM $g -TurnOff", text)

    def test_the_daily_start_does_not_wait_twelve_minutes_for_a_gateway_that_was_on(self):
        text = (HOST/"Common.ps1").read_text("utf-8-sig")
        line = next(x for x in text.splitlines() if x.strip().startswith("$patience="))
        self.assertIn("WaitGuest GW $patience", text)
        body = "function Look($StageSink,$state){$g=@{State=$state}\n%s\n$patience}\nLook {} Running;Look {} Off;Look $null Running;Look $null Off\n" % line
        self.assertEqual(["120", "720", "720", "720"], self.shell(body))

    def test_the_window_may_ask_for_what_its_menu_offers_and_no_more(self):
        """Both lists of the elevated side, the pipe and the script behind it. Profiles, files and passwords stay with the management window."""
        stage, file = self.stage()
        pipe = next(stage.glob("*HostFiles/view/Bridge.cs")).read_text("utf-8-sig")
        wanted = ["open", "status", "focus", "stop", "gateway-restart", "desktop-check", "desktop-install", "desktop-state"]
        self.assertEqual(sorted(wanted), sorted(re.search(r'"\^\(([a-z|-]+)\)\$"\)\)return;', pipe).group(1).split("|")))
        self.assertEqual(wanted, re.search(r"\$request\.op -cnotin @\(([^)]*)\)\)\{throw 'Invalid request'\}", file.read_text("utf-8-sig")).group(1).replace("'", "").split(","))
        self.assertIn('if((string)req["op"]=="stop"){approved=false;SessionWindow.Vanish();}', pipe)
        self.assertNotIn("gateway-restart", next(stage.glob("*HostFiles/quick/Bridge.cs")).read_text("utf-8-sig"))

    def test_programs_carry_the_digest_of_the_new_relay(self):
        stage, _ = self.stage()
        relay = next(stage.glob("*HostFiles/relay.py"))
        source = next((ROOT/"src").rglob("relay.py"))
        self.assertEqual(relay.read_bytes(), source.read_bytes(), "the stage is older than the source")
        digest = hashlib.sha256(relay.read_bytes()).hexdigest().upper()
        for name in ("quick/Bridge.cs", "view/Bridge.cs"):
            self.assertIn('!="%s"' % digest, (relay.parent/name).read_text("utf-8-sig"))
        exe = (relay.parent/"view/ClaudeView.exe").read_bytes()
        self.assertTrue(digest.encode("utf-16-le") in exe)
        self.assertIn("replace('@RELAY@',sha(F/'relay.py'))", (ROOT/"src/configure.py").read_text("utf-8"))  # the same on the user's PC

    def test_wrong_exit_and_missing_answer_stay_closed(self):
        self.pace(.4, .1, 3)
        gate = self.gateway(answers=dict(probe=dict(GOOD, ipv4="192.0.2.99")))
        body = '''$Python=$args[2];$Root=$args[3];$env:%s=[string]$PID
. ([scriptblock]::Create((Take "$($args[0])\\Common.ps1" 'CallGuest','ProbeGate')-join"`n"));. ([scriptblock]::Create((Take "$($args[1])\\app\\Operations.ps1" 'SafeReason')-join"`n"))
function Write-Stage([string]$Message){} # its words have a test of their own
try{ProbeGate '%s'|Out-Null;'passed'}catch{$m=$_.Exception.Message;$m;SafeReason $m;SafeReason "Gate denied. $m"}
''' % (OPEN, GOOD["ipv4"])
        self.assertEqual(["Gate: exit differs from selected profile", "IPv4", "IPv4"], self.shell(body))
        gate.answers["probe"] = "silent"
        self.assertEqual(["Guest operation failed: GW/probe (COM1 startup probe no reply)", "Serial", "Serial"], self.shell(body))
        gate.deaf = 999
        self.assertEqual(["Guest operation failed: GW/probe (COM1 startup handshake timeout)", "Serial", "Serial"], self.shell(body))
        gate.deaf = 0
        gate.answers["probe"] = "DNS Unbound query failed"
        self.assertEqual("DNS", self.shell(body)[1])


for _name in [n for n in vars(Line) if n.startswith("test_")]:
    setattr(Script, _name, None)  # not a second time


if __name__ == "__main__":
    unittest.main()
