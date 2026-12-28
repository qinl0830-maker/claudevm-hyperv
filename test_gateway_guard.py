"""The guard of the gateway on a clock of its own: a full line may answer late, everything else closes at once.

Also the start of the guard: a start that failed leaves nothing behind that blocks the next one, and a guard that has closed the
way is not started again without the whole gate. The shipped link_guard.py, dns_gate.py and control.py run. The kernel, the
service manager and the network are stand-ins. No gateway, no firewall and no network is used."""
import importlib.util
import inspect
from pathlib import Path
import re
import runpy
import ssl
import subprocess
import sys
import tempfile
from types import SimpleNamespace
import unittest
from unittest.mock import Mock, patch

GATEWAY = next((Path(__file__).resolve().parent/"src").rglob("gateway/link_guard.py")).parent
DNS = runpy.run_path(str(GATEWAY/"dns_gate.py"))
FULL = ("tcp-timeout", "tls-timeout", "tcp-error", "tls-error")


class Enough(Exception):
    """The watched time is over and the way is still open."""


class Guard(unittest.TestCase):
    def setUp(self):
        with patch.dict(sys.modules, dns_gate=SimpleNamespace(dot_handshake=None)):
            self.guard = runpy.run_path(str(GATEWAY/"link_guard.py"))
        self.state = self.guard["maintain"].__globals__
        self.now = 0.0
        self.link = lambda: "original"

    def watch(self, checks, limit=120, lease=None):
        """checks: (answer, seconds it took). Returns why it ended, the times of the renewals and the time it was closed."""
        rows = iter(checks)
        renewed, closed, ready = [], [], []

        def sleep(seconds):
            self.now += seconds
            if self.now > limit:
                raise Enough

        def submit(job):
            answer, took = next(rows)
            end = self.now + took
            return SimpleNamespace(done=lambda: self.now >= end, result=lambda: answer)

        def give(on):
            (renewed if on else closed).append(self.now)

        def member():  # the kernel drops the entry by itself when its time is over
            return bool(renewed) and self.now - renewed[-1] < (lease or self.state["LEASE"])

        self.state.update(time=SimpleNamespace(monotonic=lambda: self.now, sleep=sleep), lease=give, member=member,
                          attachment=lambda: self.link(), notify_ready=lambda: ready.append(self.now))
        try:
            self.guard["maintain"]("original", SimpleNamespace(submit=submit))
        except Enough:
            reason = "still open"
        except ValueError as exc:
            reason = str(exc)
        self.assertEqual(1, len(closed), "whatever ends the guard closes the way")
        self.ready = ready
        return reason, renewed, closed[0]

    def test_single_late_answers_do_not_close_the_way(self):
        """Seen on a real PC: one check that took more than 3 seconds, during a large download, closed it for good."""
        for late in FULL:
            for count in (1, 2):
                with self.subTest(late=late, count=count):
                    self.now = 0.0
                    reason, renewed, closed = self.watch(([("verified", .3)] + [(late, 5)]*count)*40)
                    self.assertEqual("still open", reason)
                    self.assertLess(max(b - a for a, b in zip(renewed, renewed[1:])), self.state["LEASE"] - 3, "the entry never runs out in between")

    def test_a_dead_line_is_closed_soon(self):
        for dead in FULL:
            with self.subTest(dead=dead):
                self.now = 0.0
                reason, renewed, closed = self.watch([("verified", .3)]*3 + [(dead, 5)]*9)
                self.assertEqual("gateway uplink verification failed", reason)
                self.assertEqual(3, len(renewed), "a missed check renews nothing")
                self.assertLessEqual(closed - renewed[-1], 21)
                self.assertLess(closed - renewed[-1], self.state["LEASE"])

    def test_everything_else_closes_at_once(self):
        for bad in ("certificate-rejected", "ca-load-error", "tun-bind-error", "tun-bind-timeout", "unavailable", "failed", None):
            with self.subTest(bad=bad):
                self.now = 0.0
                reason, renewed, closed = self.watch([("verified", .3), (bad, .3)] + [("verified", .3)]*99)
                self.assertEqual("gateway uplink verification failed", reason)
                self.assertEqual(1, len(renewed))
                self.assertLess(closed - renewed[0], 4)

    def test_a_changed_or_lost_link_closes_at_once_also_after_a_missed_check(self):
        def lost():
            raise ValueError("gateway WAN has no carrier")
        for other in (lambda: "another", lost):
            for moment in (2.0, 6.0, 9.0):  # quiet, during a late check, between two tries
                with self.subTest(moment=moment):
                    self.now = 0.0
                    self.link = lambda: "original" if self.now < moment else other()
                    reason, renewed, closed = self.watch([("verified", .3), ("tls-timeout", 5), ("verified", .3)] + [("verified", .3)]*99)
                    self.assertIn("WAN", reason)
                    self.assertLessEqual(closed - moment, .2)

    def test_an_entry_that_ran_out_is_not_opened_again(self):
        reason, renewed, closed = self.watch([("verified", .3)] + [("tls-timeout", 5)]*2 + [("verified", .3)]*99, lease=10)
        self.assertEqual("workstation forwarding lease expired", reason)
        self.assertEqual(1, len(renewed))

    def test_the_first_check_may_be_late_but_must_succeed(self):
        reason, renewed, closed = self.watch([("tls-timeout", 5), ("tcp-timeout", 5)] + [("verified", .3)]*99)
        self.assertEqual("still open", reason)
        self.assertEqual(1, len(self.ready))
        self.assertGreater(self.ready[0], 10)
        self.now = 0.0
        reason, renewed, closed = self.watch([("tls-timeout", 5)]*9)
        self.assertEqual(("gateway uplink verification failed", [], []), (reason, renewed, self.ready))
        # Longer than the slowest start, shorter than the time the caller waits for it.
        limit = int(re.search(r"(?m)^TimeoutStartSec=(\d+)s$", (GATEWAY/"cvm-link-guard.service").read_text("ascii"))[1])
        self.assertLess(closed, limit)
        self.assertLess(limit, int(re.search(r'"start","cvm-link-guard",timeout=(\d+)', (GATEWAY/"control.py").read_text("utf-8"))[1]))

    def test_the_times_fit_together(self):
        check = inspect.signature(DNS["dot_handshake"]).parameters["limit"].default
        state = self.state
        self.assertGreater(state["LEASE"], state["EVERY"] + state["MISSES"]*(check + state["AGAIN"]))
        self.assertLessEqual(state["LEASE"], 30)
        self.assertEqual(3, state["MISSES"])
        self.assertIn("flags timeout; timeout %ds;" % state["LEASE"], (GATEWAY/"filter.nft").read_text("utf-8"))
        service = (GATEWAY/"cvm-link-guard.service").read_text("ascii")
        self.assertRegex(service, r"(?m)^Restart=no$")
        self.assertRegex(service, r"(?m)^ExecStopPost=.*flush")

    def test_one_check_has_one_limit(self):
        """Connecting and the TLS greeting share the time. Before, each had its own."""
        for connect, expected in ((0, 5), (3.5, 1.5), (4.9, .5)):
            clock, given = [100.0], []
            sock = Mock()
            sock.__enter__ = lambda s: s
            sock.__exit__ = lambda *a: False
            sock.settimeout = given.append
            sock.connect = lambda where: clock.__setitem__(0, clock[0] + connect)
            context = Mock()
            context.wrap_socket.return_value.__enter__ = Mock()
            context.wrap_socket.return_value.__exit__ = Mock(return_value=False)
            real = DNS["socket"]
            net = SimpleNamespace(AF_INET=real.AF_INET, SOCK_STREAM=real.SOCK_STREAM, SOL_SOCKET=1, SO_BINDTODEVICE=25, socket=lambda *a: sock)
            tls = SimpleNamespace(create_default_context=lambda cafile: context, SSLCertVerificationError=ssl.SSLCertVerificationError, SSLError=ssl.SSLError)
            with patch.dict(DNS["dot_handshake"].__globals__, socket=net, ssl=tls, time=SimpleNamespace(monotonic=lambda: clock[0])):
                self.assertEqual("verified", DNS["dot_handshake"]())
                self.assertEqual(5, given[0])
                self.assertAlmostEqual(expected, given[1])
                context.wrap_socket.side_effect = TimeoutError
                self.assertEqual("tls-timeout", DNS["dot_handshake"]())
                context.wrap_socket.side_effect = ssl.SSLCertVerificationError
                self.assertEqual("certificate-rejected", DNS["dot_handshake"]())
                sock.setsockopt.side_effect = OSError
                self.assertEqual("tun-bind-error", DNS["dot_handshake"]())


class Start(unittest.TestCase):
    """control.py asks the service manager to start the guard, and keeps in mind whether it has ever started."""

    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.run_dir = Path(temp.name)
        self.epoch, self.active, self.lease, self.starts, self.calls = "7:3", False, False, [], []
        self.answers = []  # what the next starts do. Empty: the guard starts
        guard = SimpleNamespace(attachment=lambda: self.epoch, member=lambda: self.lease)
        modules = patch.dict(sys.modules, {"tty": Mock(), "link_guard": guard})
        modules.start()
        self.addCleanup(modules.stop)
        spec = importlib.util.spec_from_file_location("gateway_start", GATEWAY/"control.py")
        self.control = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(self.control)
        self.control.RUN = self.run_dir
        self.control.verify_path = lambda expected: self.epoch
        self.control.cmd = self.cmd

    def cmd(self, *args, check=True, timeout=20, data=None):
        self.calls.append(" ".join(args[:2]))
        if args[:2] == ("systemctl", "start"):
            # What the guard itself does first: it takes the permit, which names the checked attachment.
            permit = self.run_dir/"guard-start"
            self.starts.append((permit.read_text(), (self.run_dir/"wan-epoch").exists()))
            permit.unlink()
            what = self.answers.pop(0) if self.answers else None
            if what:
                raise what
            self.active = self.lease = True
        elif args[:2] == ("systemctl", "stop"):
            self.active = self.lease = False
        elif args[:2] == ("systemctl", "is-active"):
            return "active" if self.active else "failed"
        return ""

    def left(self):
        return sorted(p.name for p in self.run_dir.iterdir())

    def test_a_start_that_failed_may_be_repeated(self):
        """Seen on a real PC: the ticket was written first, so after one failed start every further probe was refused."""
        self.answers = [subprocess.CalledProcessError(1, "systemctl"), subprocess.TimeoutExpired("systemctl", 30)]
        for _ in range(2):
            with self.assertRaisesRegex(ValueError, "guard could not verify"):
                self.control.probe("8.8.8.8")
            self.assertEqual([], self.left())
            self.assertFalse(self.active)
        self.assertTrue(self.control.probe("8.8.8.8")["forwardingLease"])
        self.assertEqual([(self.epoch, False)]*3, self.starts)
        self.assertEqual(["wan-epoch"], self.left())
        self.assertTrue(self.control.probe("8.8.8.8")["ready"])
        self.assertEqual(3, len(self.starts), "a running guard is not started again")

    def test_a_guard_that_closed_the_way_is_not_started_again(self):
        self.control.probe("8.8.8.8")
        for closed in (dict(active=False), dict(lease=False), dict(epoch="7:5")):
            with self.subTest(closed=closed):
                self.active, self.lease, self.epoch = True, True, "7:3"
                for name, value in closed.items():
                    setattr(self, name, value)
                for _ in range(3):
                    with self.assertRaisesRegex(ValueError, "lease closed; rearm required"):
                        self.control.probe("8.8.8.8")
        self.assertEqual(1, len(self.starts))

    def test_a_link_that_changed_during_the_start_is_refused(self):
        def moved(*args, **how):
            self.epoch = "7:4" if args[:2] == ("systemctl", "start") else self.epoch
            return self.cmd(*args, **how)
        self.control.cmd = moved
        with self.assertRaisesRegex(ValueError, "rearm required"):
            self.control.probe("8.8.8.8")

    def test_the_guard_takes_what_the_control_program_leaves(self):
        """Both ends of the permit, with the real first lines of the guard."""
        source = (GATEWAY/"link_guard.py").read_text("utf-8").split('if __name__ == "__main__":')[1]
        seen = []
        permit = self.run_dir/"guard-start"
        names = dict(RUN=self.run_dir, ThreadPoolExecutor=Mock(), stay=lambda: seen.append("stays"), maintain=lambda epoch, pool: seen.append(epoch))
        names["ThreadPoolExecutor"].return_value.__enter__ = Mock()
        names["ThreadPoolExecutor"].return_value.__exit__ = Mock(return_value=False)
        with self.assertRaises(FileNotFoundError):  # a restart by itself has no permit
            exec("if 1:" + source, dict(names))
        permit.write_text("7:3")
        exec("if 1:" + source, dict(names))
        self.assertEqual((["stays", "stays", "7:3"], False), (seen, permit.exists()))


if __name__ == "__main__":
    unittest.main()
