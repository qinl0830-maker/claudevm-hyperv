"""How requests wait for Windows and how Windows looks for them: in the order they came, with short attempts, never sent twice.

The socket between the machines is a stand-in with the behaviour of a real one: an attempt that begins before anybody listens
lasts until its time is up. Everything else is the shipped client, relay and file service."""
import os
from pathlib import Path
import statistics
import subprocess
import sys
import tempfile
import threading
import time
import types
import unittest
from unittest import mock

ROOT = Path(__file__).resolve().parent
sys.path.insert(0, str(ROOT/"test_native"))


@unittest.skipUnless(os.name == "nt", "runs on Windows")
class Waiting(unittest.TestCase):
    def lab(self, late):
        import wire
        self.enterContext(mock.patch.dict(os.environ, CVM_FIXTURE_LATE=str(late)))
        folder = self.enterContext(tempfile.TemporaryDirectory(dir=ROOT, ignore_cleanup_errors=True))
        lab = self.enterContext(wire.Lab(folder, ROOT, next((ROOT/"src").rglob("client.in"))))
        (lab.projects/"甲").mkdir()
        (lab.projects/"甲/a.md").write_text("好", "utf-8")
        return lab, lab.session()

    def reads(self, session, gaps):
        took = []
        for gap in gaps:
            time.sleep(gap)
            began = time.monotonic()
            value, error = session.call("read_file", path="甲/a.md")
            took.append(time.monotonic() - began)
            self.assertIsNone(error)
            self.assertEqual("好", value["text"])
        return took

    def test_a_small_read_does_not_wait_for_an_old_attempt(self):
        """With attempts of two seconds this took about two seconds each time."""
        _, session = self.lab(0.002)
        took = self.reads(session, [0]*8 + [0.4]*8 + [2.2]*2)
        print(f"NOTE small reads: median {statistics.median(took)*1000:.0f} ms, slowest {max(took)*1000:.0f} ms")
        self.assertLess(statistics.median(took), 0.5)

    def test_a_workstation_that_answers_late(self):
        """It needs longer than the shortest attempt lasts. With a fixed 45 ms it was never reached."""
        for late in (0.06, 0.2):
            with self.subTest(late):
                _, session = self.lab(late)
                took = self.reads(session, [0]*5 + [0.4]*3)
                print(f"NOTE workstation {late*1000:.0f} ms late: first {took[0]:.1f} s, then median {statistics.median(took[1:])*1000:.0f} ms")
                self.assertLess(took[0], 20)
                self.assertLess(statistics.median(took[1:]), 2)

    def test_given_up_connections_repeat_nothing(self):
        """Windows gives up some connections before a word is said. Each edit is done once."""
        lab, session = self.lab(0.2)
        for i in range(5):
            now, error = session.call("read_file", path="甲/a.md")
            self.assertIsNone(error)
            _, error = session.call("edit_file", path="甲/a.md", old="好", new=f"好{i}", expected=now["sha256"])
            self.assertIsNone(error)
        self.assertEqual("好43210", (lab.projects/"甲/a.md").read_text("utf-8"))


def locks():
    """The locks of Linux, or what stands for them on Windows."""
    try:
        import fcntl
        return fcntl
    except ImportError:
        import msvcrt

    def flock(file, flags):
        file.seek(0)
        try:
            msvcrt.locking(file.fileno(), msvcrt.LK_NBLCK, 1)
        except OSError:
            raise BlockingIOError() from None
    return types.SimpleNamespace(flock=flock, LOCK_EX=2, LOCK_NB=4, LOCK_SH=1)


class Turns(unittest.TestCase):
    """Several sessions wait for the one port. The shipped functions with real files and locks, on Windows and in the workstation."""

    def setUp(self):
        client = next((ROOT/"src").rglob("client.in"))
        self.b = types.ModuleType("turns")
        self.b.__file__ = str(client)
        exec(compile(client.read_text("utf-8").replace("PAIR_KEY", "00"*32), str(client), "exec"), self.b.__dict__)
        self.b.fcntl = locks()
        self.b.QUEUE = Path(self.enterContext(tempfile.TemporaryDirectory()))

    def left(self):
        return sorted(p.name for p in self.b.QUEUE.iterdir() if p.name != "nobody")

    def turn(self, limit=20):
        with open(self.b.QUEUE/"port.lock", "a") as file:
            began = time.monotonic()
            self.b._lock(file, limit)
            return time.monotonic() - began

    def until(self, check):
        stop = time.monotonic() + 10
        while not check():
            self.assertLess(time.monotonic(), stop)
            time.sleep(.005)

    def test_first_come_first_served(self):
        order = []

        def wait(k):
            with open(self.b.QUEUE/"port.lock", "a") as file:
                self.b._lock(file, 30)
                order.append(k)
                time.sleep(.01)
        with open(self.b.QUEUE/"port.lock", "a") as held:
            self.b._lock(held, 5)
            threads = [threading.Thread(target=wait, args=(k,), daemon=True) for k in range(8)]
            for k, one in enumerate(threads):
                one.start()
                self.until(lambda: len(self.left()) == k + 2)
                time.sleep(.02)
        for one in threads:
            one.join(20)
        self.assertEqual(list(range(8)), order)
        self.assertEqual(["port.lock"], self.left())

    def test_a_place_whose_session_has_ended(self):
        (self.b.QUEUE/("turn-%020d-00000000" % (time.time_ns() - 5*10**9))).touch()
        (self.b.QUEUE/"turn-broken").touch()
        self.assertLess(self.turn(), .8)
        self.assertEqual(["port.lock"], self.left())

    def test_a_session_that_ended_a_moment_ago(self):
        (self.b.QUEUE/("turn-%020d-00000000" % time.time_ns())).touch()
        self.assertLess(self.turn(), .5)
        self.assertEqual(["port.lock"], self.left())

    def test_who_does_not_take_it_holds_up_nobody(self):
        """A session that still lives but does not go on, for example because it was stopped."""
        name = "turn-%020d-00000000" % (time.time_ns() - 5*10**9)
        with open(self.b.QUEUE/name, "a") as other:
            self.b.fcntl.flock(other, self.b.fcntl.LOCK_EX | self.b.fcntl.LOCK_NB)
            self.assertTrue(.9 < self.turn() < 3)
            self.assertEqual(["port.lock", name], self.left())

    def test_nobody_comes_or_the_port_stays_busy(self):
        """Everybody is told at once, and no place stays behind."""
        said = []

        def wait(limit):
            try:
                self.turn(limit)
            except self.b.NotSent as why:
                said.append(str(why))
        with open(self.b.QUEUE/"port.lock", "a") as held:
            self.b._lock(held, 5)
            wait(.2)
            threads = [threading.Thread(target=wait, args=(30,), daemon=True) for _ in range(3)]
            for one in threads:
                one.start()
            self.until(lambda: len(self.left()) == 4)
            time.sleep(.05)
            (self.b.QUEUE/"nobody").write_bytes(b"")
            for one in threads:
                one.join(5)
        self.assertEqual(["the port stayed busy"] + ["nobody came while waiting"]*3, said)
        self.assertEqual(["port.lock"], self.left())


@unittest.skipUnless(os.name == "nt", "the module needs Windows")
class Patience(unittest.TestCase):
    def test_how_long_an_attempt_lasts(self):
        """The rule alone, asked in a process of its own with a clock that is set by hand."""
        relay = next((ROOT/"src").rglob("relay.py"))
        code = ("import json,sys,types;src=open(sys.argv[1],encoding='utf-8').read();a=src.index('class Search:');b=src.index('def exchange');now=[1000.0];"
                "ns=dict(threading=__import__('threading'),time=types.SimpleNamespace(monotonic=lambda:now[0]));exec(src[a:b],ns);out=[]\n"
                "def ask(quiet,needed,missed):\n s=ns['Search']();s.last=now[0]-quiet;s.needed=needed;s.missed=missed;return round(s.patience(),3)\n"
                "print(json.dumps([[ask(q,n,m) for m in range(4)] for q,n in ((0,0),(5,0),(60,0),(0,.03),(0,.2),(60,.2),(0,30))]))")
        done = subprocess.run([sys.executable, "-I", "-B", "-X", "utf8", "-c", code, str(relay)], capture_output=True, creationflags=subprocess.CREATE_NO_WINDOW)
        self.assertEqual(0, done.returncode, done.stderr.decode("utf-8", "replace"))
        import json
        self.assertEqual([[.045]*4, [.045]*3 + [.3], [.045]*3 + [1], [.06]*4, [.4]*4, [.4]*3 + [1], [2]*4], json.loads(done.stdout))

    def test_a_short_breath_after_a_connection(self):
        """The next session has to take its turn first. Without a connection just before, Windows does not wait."""
        relay = next((ROOT/"src").rglob("relay.py"))
        code = ("import json,re,sys,threading,types;src=open(sys.argv[1],encoding='utf-8').read();a=src.index('class Search:');b=src.index('def exchange');now=[1000.0]\n"
                "line=types.SimpleNamespace(settimeout=lambda t:None,connect_ex=lambda a:0,close=lambda:None)\n"
                "ns=dict(threading=threading,ADDR=None,BREATH=float(re.search(r'^BREATH=([0-9.]+)',src,re.M)[1]),time=types.SimpleNamespace(monotonic=lambda:now[0]),"
                "socket=types.SimpleNamespace(socket=lambda *a:line,AF_HYPERV=0,SOCK_STREAM=0,HV_PROTOCOL_RAW=0))\n"
                "exec(src[a:b],ns);s=ns['Search']();waits=[];s.stop=types.SimpleNamespace(wait=lambda t:waits.append(round(t,4)),is_set=lambda:False)\n"
                "s.next();s.next();now[0]+=.004;s.next();now[0]+=1;s.next();print(json.dumps(waits))")
        done = subprocess.run([sys.executable, "-I", "-B", "-X", "utf8", "-c", code, str(relay)], capture_output=True, creationflags=subprocess.CREATE_NO_WINDOW)
        self.assertEqual(0, done.returncode, done.stderr.decode("utf-8", "replace"))
        import json
        self.assertEqual([0, .006, .002, 0], json.loads(done.stdout))


if __name__ == "__main__":
    unittest.main()
