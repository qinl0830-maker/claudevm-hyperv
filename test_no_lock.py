"""The desktop of the workstation never locks and never goes dark by itself, because nobody knows its password.

The shipped files run with all their folders in a temporary one. The settings are a stand-in or live in memory only."""
import importlib.util
import json
import os
from pathlib import Path
import re
import shutil
import subprocess
import sys
import tempfile
import unittest
from unittest import mock

ROOT = Path(__file__).resolve().parent
STATION = next((ROOT/"src").rglob("workstation/first_look.py")).parent
HELPER = next((ROOT/"src").rglob("view/claude_window.py"))
WANTED = {"screensaver lock-enabled": False, "screensaver idle-activation-enabled": False, "session idle-delay": 0,
          "power sleep-display-ac": 0, "power sleep-display-battery": 0, "power lock-on-suspend": False}


def load(path):
    spec = importlib.util.spec_from_file_location("cvm_fixture_" + path.stem, path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


class FirstInstallation(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name).resolve()
        self.look = load(STATION/"first_look.py")
        self.look.SESSION = self.root/"cvm-xrdp-desktop"
        shutil.copyfile(STATION/"cvm-xrdp-desktop", self.look.SESSION)
        self.asked = []

    def awake(self):
        self.look.awake(self.root, lambda *words: self.asked.append(words))

    def test_every_setting(self):
        self.awake()
        self.assertTrue(all(row[0] == "set" for row in self.asked))
        self.assertEqual(WANTED, {row[1].rpartition(".")[2] + " " + row[2]: {"false": False, "0": 0}[row[3]] for row in self.asked})

    def test_a_lock_screen_the_owner_wants_later_stays(self):
        self.awake()
        self.asked.clear()
        self.awake()
        self.assertEqual([], self.asked)

    def test_a_failure_is_made_good_with_the_next_login(self):
        def broken(*words):
            raise OSError("no settings")
        with self.assertRaises(OSError):
            self.look.awake(self.root, broken)
        self.awake()
        self.assertEqual(len(WANTED), len(self.asked))

    def test_the_pictures_are_no_reason_to_leave_it_out(self):
        text = (STATION/"first_look.py").read_text("utf-8")
        self.assertRegex(text, r"(?s)try:\s+mine\(Path\.home\(\)\)\s+finally:\s+awake\(Path\.home\(\)\)")

    def test_the_start_of_the_desktop(self):
        """The file on the disc is what it was. The installed one turns the screen saver of the X server off before anything else."""
        before = self.look.SESSION.read_text("utf-8")
        self.assertNotIn("xset", before)
        self.look.session()
        text = self.look.SESSION.read_text("utf-8")
        self.assertEqual(before, text.replace(self.look.LIGHT, ""))
        self.assertLess(text.index("xset s off -dpms"), text.index("export "))
        self.look.session()
        self.assertEqual(text, self.look.SESSION.read_text("utf-8"))
        if os.name != "nt":
            self.assertEqual(0o755, self.look.SESSION.stat().st_mode & 0o777)

    def test_a_start_of_somebody_else_stays(self):
        self.look.SESSION.write_text("#!/bin/sh\nexec my-desktop\n")
        with self.assertRaises(ValueError):
            self.look.session()
        self.assertEqual("#!/bin/sh\nexec my-desktop\n", self.look.SESSION.read_text())

    @unittest.skipIf(os.name == "nt" or not shutil.which("sh"), "needs sh")
    def test_the_desktop_starts_whatever_the_saver_says(self):
        self.look.session()
        folder = self.root/"bin"
        folder.mkdir()
        for name in ("cinnamon-session-cinnamon2d", "dbus-run-session"):
            (folder/name).write_text("#!/bin/sh\necho desktop $*\n")
        text = self.look.SESSION.read_text("utf-8").replace("/usr/bin/", str(folder) + "/")
        for body in (None, "exit 1", 'echo "$*" >"$ROOT/said"'):
            if body:
                (folder/"xset").write_text("#!/bin/sh\n" + body + "\n")
            for file in folder.iterdir():
                file.chmod(0o755)
            done = subprocess.run(["sh", "-c", text], env={"PATH": "/usr/bin:/bin", "ROOT": str(self.root), "DBUS_SESSION_BUS_ADDRESS": "x"}, capture_output=True, text=True)
            self.assertEqual((0, "desktop\n", ""), (done.returncode, done.stdout, done.stderr), body)
        self.assertEqual("s off -dpms\n", (self.root/"said").read_text())


class Helper(unittest.TestCase):
    """Workstations from before 1.5 get it from the helper that Windows keeps at its own version."""

    def test_the_same_settings_as_at_the_first_installation(self):
        rows = re.findall(r"\('([\w.-]+)','([\w-]+)',(False|0)\)", re.search(r"(?s)\nAWAKE=\((.*?)\)\)\n", HELPER.read_text("utf-8").replace("\r\n", "\n"))[0])
        first = [(schema, key, {"false": "False", "0": "0"}[value]) for schema, key, value in load(STATION/"first_look.py").AWAKE]
        self.assertEqual(first, rows)
        self.assertEqual(WANTED, {schema.rpartition(".")[2] + " " + key: {"False": False, "0": 0}[value] for schema, key, value in rows})

    def test_with_every_start_of_the_helper(self):
        self.assertRegex(HELPER.read_text("utf-8").replace("\r\n", "\n"), r"def listen\(server,k\):\n    ui=Screen\(\)\n    quietly\(awake\)\n")

    def test_display_tool_failure_does_not_skip_desktop_preferences(self):
        for failure in (FileNotFoundError(), subprocess.TimeoutExpired("xset", 5)):
            with self.subTest(error=type(failure).__name__), tempfile.TemporaryDirectory() as folder:
                helper = load(HELPER)
                helper.BASE = Path(folder)
                helper.save = mock.Mock()
                box, gio = mock.Mock(), mock.Mock()
                helper.settings = mock.Mock(return_value=(box, gio))
                with mock.patch.dict(sys.modules, {"gi.repository": mock.Mock()}), \
                     mock.patch.object(helper.subprocess, "run", side_effect=failure):
                    helper.awake()
                self.assertEqual([mock.call(s, k) for s, k, _ in helper.AWAKE], helper.settings.call_args_list)
                self.assertEqual(len(WANTED), box.set_value.call_count)
                helper.save.assert_called_once_with(helper.BASE/"awake.ready", b"")

    @unittest.skipIf(os.name == "nt", "needs the desktop of the workstation")
    def test_with_the_real_settings_library(self):
        program = """
import importlib.util, json, sys
spec = importlib.util.spec_from_file_location("cw", sys.argv[1]); m = importlib.util.module_from_spec(spec); spec.loader.exec_module(m)
from gi.repository import Gio, GLib
known = Gio.SettingsSchemaSource.get_default()
if not known or not all(known.lookup(row[0], True) for row in m.AWAKE):
    raise SystemExit(77)
m.BASE.mkdir(parents=True)
read = lambda: [Gio.Settings.new(schema).get_value(key).unpack() for schema, key, _ in m.AWAKE]
before = read(); m.awake(); after = read()
Gio.Settings.new(m.AWAKE[0][0]).set_boolean(m.AWAKE[0][1], True); m.awake()
print(json.dumps([before, after, read()]))
"""
        with tempfile.TemporaryDirectory() as home:
            done = subprocess.run(["/usr/bin/python3", "-I", "-B", "-c", program, str(HELPER)], capture_output=True, text=True, timeout=60,
                                  env={"PATH": "/usr/bin:/bin", "HOME": home, "GSETTINGS_BACKEND": "memory",
                                       "XDG_DATA_DIRS": os.environ.get("CVM_TEST_DESKTOP_DATA", "/usr/local/share:/usr/share")})
        if done.returncode == 77 or "No module named 'gi'" in done.stderr:
            self.skipTest("no Cinnamon here")
        self.assertEqual(0, done.returncode, done.stderr)
        before, after, kept = json.loads(done.stdout.splitlines()[-1])
        self.assertTrue(all(not value for value in after) and any(before), (before, after))
        self.assertEqual([True] + after[1:], kept)


if __name__ == "__main__":
    unittest.main()
