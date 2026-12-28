import os
import json
import time
from pathlib import Path
import unittest
import test_tools
from test_tools import ps,files


class Service(unittest.TestCase):
    def setUp(self):
        self.wire=test_tools.Test()
        self.addCleanup(self.wire.doCleanups)
        self.wire.setUp()

    def test_report_only_authenticated_capabilities(self):
        self.assertFalse(self.wire.fetch("@doctor")[0])
        bad, report=self.wire.fetch("@doctor")
        self.assertFalse(bad,report)
        self.assertEqual("4.4",report["components"]["host_version"])
        self.assertEqual(report["components"]["host_version"],report["components"]["guest_version"])
        self.assertIn("review_video",report["components"]["guest_tools"])
        self.assertIn("review_changes",report["components"]["guest_tools"])
        self.assertNotIn("演示 软件",json.dumps(report["components"],ensure_ascii=False))
        self.assertFalse(self.wire.seen)

    def test_quiet_start_does_not_recommend_repair_without_evidence(self):
        import component_status as health
        text=health.summary()
        self.assertIn("只读查询",text)
        self.assertNotIn("请运行首次接入",text)
        self.assertFalse(self.wire.seen)
        health.publish(dict(guest_version="4.1",guest_tools=["read_file"]))
        self.assertIn("文件桥需更新",health.summary())
        health.publish(dict(guest_version=health.VERSION,guest_tools=["review_changes"]))
        self.assertIn("项目与改动可用",health.summary())
        os.utime(files.BASE/"bridge-receipt.json",(0,0))
        self.assertNotIn("项目与改动可用",health.summary())

    def test_prior_bridge_and_interrupted_clipboard_are_actionable(self):
        import component_status as health
        health.publish(dict(guest_version="3.3",guest_tools=["review_changes"]))
        folder=files.BASE/"view"
        folder.mkdir(parents=True,exist_ok=True)
        (folder/"paste-route.txt").write_text("08:00:00 files changed focused")
        text=health.summary()
        self.assertIn("需更新",text)
        self.assertIn("内容已变化",text)
        self.assertNotIn("项目与改动可用",text)
        self.assertFalse(self.wire.seen)

    def test_unpaired_and_clipboard_freshness(self):
        import component_status as health
        state=health.snapshot()
        self.assertEqual(None,state["guest_version"])
        self.assertEqual("unknown",state["attachments"]["state"])
        folder=files.BASE/"view"
        folder.mkdir(parents=True,exist_ok=True)
        path=folder/"attachment-state.txt"
        path.write_text("08:00:00 ready")
        self.assertEqual("ready",health.snapshot()["attachments"]["state"])
        os.utime(path,(0,0))
        self.assertEqual("stale",health.snapshot()["attachments"]["state"])
        path.write_text("08:00:00 secret_file_name.png")
        self.assertNotIn("secret_file",json.dumps(health.snapshot()))
        self.assertEqual("unknown",health.snapshot()["attachments"]["state"])
        health.request_probes()
        self.assertEqual(b"", (folder/"probe.request").read_bytes())
        self.assertFalse(self.wire.seen)
