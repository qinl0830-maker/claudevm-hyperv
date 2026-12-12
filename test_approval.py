"""Local-only approval tests. No user prompt, program execution, or real deployment."""
from contextlib import ExitStack
import hashlib
from pathlib import Path
import subprocess
import sys
from types import SimpleNamespace
from unittest import TestCase
from unittest.mock import patch

ROOT = Path(__file__).resolve().parent
sys.path.insert(0, str(ROOT / "src/Claude-HostFiles"))
from dev import review
import workbench as wb


class ReviewProtocol(TestCase):
    def setUp(self):
        fixture = Path(review.__file__).resolve()
        self.stack = ExitStack()
        self.addCleanup(self.stack.close)
        self.stack.enter_context(patch.object(review, "DIALOG", fixture))
        self.stack.enter_context(patch.object(review, "EXPECTED",
                                              hashlib.sha256(fixture.read_bytes()).hexdigest().upper()))
        self.run_app = self.stack.enter_context(patch.object(review.subprocess, "run"))

    def test_only_answer_for_current_request_is_accepted(self):
        def reply(args, **opts):
            self.assertEqual(args, [str(review.DIALOG)])
            self.assertEqual(opts.get("shell", False), False)
            self.assertEqual(opts["timeout"], 130)
            return SimpleNamespace(returncode=0, stdout=opts["input"].splitlines()[0])
        self.run_app.side_effect = reply
        self.assertTrue(review.confirm("Test", "Notice", "sample"))
        previous = self.run_app.call_args.kwargs["input"].splitlines()[0]
        self.run_app.side_effect = None
        self.run_app.return_value = SimpleNamespace(returncode=0, stdout=previous)
        self.assertFalse(review.confirm("Test", "Notice", "sample"))

    def test_close_error_and_empty_output_refused(self):
        for code in (0, 1, 2):
            self.run_app.return_value = SimpleNamespace(returncode=code, stdout=b"")
            self.assertFalse(review.confirm("Test", "Notice", "sample"))

    def test_timeout_refused(self):
        self.run_app.side_effect = subprocess.TimeoutExpired("review", 130)
        self.assertFalse(review.confirm("Test", "Notice", "sample"))

    def test_tamper_refused_before_launch(self):
        with patch.object(review, "EXPECTED", "mismatch"):
            with self.assertRaises(ValueError):
                review.confirm("Test", "Notice", "sample")
        self.run_app.assert_not_called()


class ApprovalBoundary(TestCase):
    def setUp(self):
        self.stack = ExitStack()
        self.addCleanup(self.stack.close)
        def stub(module, name, value):
            return self.stack.enter_context(patch.object(module, name, return_value=value))
        self.consent = stub(review, "confirm", False)
        self.verify = stub(wb, "verify", {})
        self.diff = stub(wb, "difference", "fixture change")
        self.preview = stub(wb, "test", "ok")
        self.publish = stub(wb, "publish", None)
        stub(wb, "recognized", "known")
        stub(wb, "sha", "output")
        stub(wb, "save", None)
        stub(wb, "gate", None)
        self.stack.enter_context(patch.object(wb, "active", {}))

    def invoke_worker(self, action):
        info = {"artifact": "fixture"}
        wb.worker(ROOT / "dummy-build", info, action)
        return info["state"]

    def test_reject_prevents_execution(self):
        for action in ("test", "run", "deploy", "rollback"):
            self.assertEqual(self.invoke_worker(action), "cancelled")
        self.assertEqual(self.consent.call_count, 4)
        self.preview.assert_not_called()
        self.publish.assert_not_called()

    def test_unchanged_baseline_preview_requires_no_extra_prompt(self):
        self.diff.return_value = ""
        self.assertEqual(self.invoke_worker("run"), "passed")
        self.consent.assert_not_called()
        self.preview.assert_called_once()
        for action in ("deploy", "rollback"):
            self.assertEqual(self.invoke_worker(action), "cancelled")
        self.publish.assert_not_called()

    def test_changed_during_review_is_not_executed(self):
        self.consent.return_value = True
        self.verify.side_effect = [{}, ValueError("changed")]
        self.assertEqual(self.invoke_worker("test"), "failed")
        self.preview.assert_not_called()
        self.publish.assert_not_called()
