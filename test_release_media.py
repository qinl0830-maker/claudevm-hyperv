"""Release-only payload rules. No system or workstation is opened."""
import runpy
import tempfile
import unittest
from pathlib import Path


class Disc(unittest.TestCase):
    def setUp(self):
        self.m = runpy.run_path(str(Path(__file__).with_name("client_media.py")))

    def test_maintenance_is_explicit_and_separate(self):
        self.assertEqual(self.m["DISC"], "Claude-HyperV/ClaudeDesktop.iso")
        wanted = self.m["expected"]()
        self.assertEqual(len(wanted), 7)
        self.assertIn('Claude-HyperV/workstation/desktop_offline.py', wanted)
        self.assertIn('Claude-HyperV/workstation/desktop_update.py', wanted)
        self.assertIn('Claude-HyperV/media/claude-apt/claude-desktop.deb', wanted)
        self.assertFalse(any(p.endswith(('user-data', 'meta-data', 'network-config')) for p in wanted))

    def test_missing_or_altered_item_is_refused(self):
        expected = self.m['expected']()
        for bad in ({}, dict(expected, extra='0'), {k:'0'*64 for k in expected}):
            with self.assertRaises(ValueError):
                self.m['compare'](bad, expected)

    def test_bad_disc_is_refused(self):
        with tempfile.TemporaryDirectory() as tmp:
            p = Path(tmp)/"bad.iso"
            p.write_bytes(b'not an ISO')
            with self.assertRaises(ValueError):
                self.m['verify'](p, self.m['expected']())
