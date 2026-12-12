"""Network guard and project discovery tests using local fixtures exclusively."""
from concurrent.futures import Future
from pathlib import Path
from types import ModuleType
from unittest.mock import patch, Mock
import runpy
import sys
import tempfile
import unittest

ROOT = Path(__file__).resolve().parent
SRC = ROOT / "src"
sys.path.insert(0, str(SRC / "Claude-HostFiles"))
import project_shell as shell


class GuardOffline(unittest.TestCase):
    def setUp(self):
        fake = ModuleType("dns_gate")
        fake.dot_handshake = Mock()
        with patch.dict(sys.modules, dns_gate=fake):
            self.run_guard = runpy.run_path(str(SRC/"Claude-HyperV/gateway/link_guard.py"))["maintain"]
        self.state = self.run_guard.__globals__
        self.calls = []
        self.pool = Mock()
        self.probe = Future()
        self.pool.submit.return_value = self.probe
        self.state.update(lease=self.calls.append, notify_ready=Mock(), member=lambda:True,
                          attachment=lambda:"original",time=Mock(monotonic=lambda:1))

    def test_link_changes_during_probe(self):
        self.state["attachment"] = Mock(side_effect=["original","new"])
        self.probe.set_result("verified")
        with self.assertRaises(ValueError):
            self.run_guard("original", self.pool)
        self.assertEqual(self.calls,[False])

    def test_dns_check_refuses(self):
        self.probe.set_result("failed")
        with self.assertRaises(ValueError):
            self.run_guard("original", self.pool)
        self.assertEqual(self.calls,[False])
        self.state["notify_ready"].assert_not_called()

    def test_probe_interrupted(self):
        self.probe.set_exception(TimeoutError())
        with self.assertRaises(TimeoutError):
            self.run_guard("original", self.pool)
        self.assertEqual(self.calls,[False])

    def test_change_after_ready(self):
        self.probe.set_result("verified")
        self.state["attachment"] = Mock(side_effect=["original","original","changed"])
        with self.assertRaises(ValueError):
            self.run_guard("original", self.pool)
        self.assertEqual(self.calls,[True, False])
        self.state["notify_ready"].assert_called_once()

    def test_expiry_does_not_reopen(self):
        self.probe.set_result("verified")
        self.state["member"] = lambda:False
        self.state["time"].monotonic = Mock(side_effect=[1,1,7])
        with self.assertRaisesRegex(ValueError,"expired"):
            self.run_guard("original", self.pool)
        self.assertEqual(self.calls,[True,False])


class Discovery(unittest.TestCase):
    def test_languages_do_not_execute(self):
        with tempfile.TemporaryDirectory(dir=ROOT) as d:
            root=Path(d)
            (root/".hidden.py").touch()
            self.assertEqual(shell.project_kind(root),"普通项目")
            for name in ("example.py","package.json","App.csproj","Cargo.toml","go.mod"):
                (root/name).write_bytes(b"\xff")
            with patch.object(Path,"read_bytes",side_effect=AssertionError), patch.object(Path,"read_text",side_effect=AssertionError):
                self.assertEqual(shell.project_kind(root),"Python、JavaScript / TypeScript、C#、Rust、Go")

    def test_window_and_clipboard_boundaries(self):
        files=SRC/"Claude-HostFiles"
        view=(files/"view/SessionWindow.in").read_text("utf8")
        self.assertIn("adv.EnableAutoReconnect=false",view)
        self.assertIn("redraws=2",view)
        clipboard=(files/"clipboard/ClipboardRecovery.cs").read_text("utf8")
        self.assertIn("attempts>=2",clipboard)
        self.assertIn("limit=now+5000",clipboard)
        bridge=(files/"quick/Desktop.cs").read_text("utf8").split('async void ObserveFiles')[1].split('void StopFiles')[0]
        self.assertIn("proc.ExitCode!=9",bridge)
        self.assertIn("await StartFiles(false)",bridge)
        self.assertNotIn("StopFiles()",bridge)
