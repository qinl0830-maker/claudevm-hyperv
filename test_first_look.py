"""The desktop of a new workstation: its picture, Claude on the desktop and in the panel, no old transfer links.

The shipped file runs with all its folders in a temporary one. The settings of the desktop are a stand-in that writes down what it was
asked. Whether Cinnamon shows all this was looked at once in a private desktop (see docs), it is no part of this test."""
import importlib.util
import json
import os
from pathlib import Path
import struct
import tempfile
import types
import unittest
from unittest import mock
import zlib

ROOT = Path(__file__).resolve().parent
STATION = next((ROOT/"src").rglob("workstation/work.py")).parent


def load(name, **modules):
    spec = importlib.util.spec_from_file_location("cvm_fixture_" + name, STATION/(name + ".py"))
    module = importlib.util.module_from_spec(spec)
    with mock.patch.dict("sys.modules", modules):
        spec.loader.exec_module(module)
    return module


class Look(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name).resolve()
        self.look = load("first_look")
        self.look.PICTURE, self.look.PANEL, self.look.PROGRAMS, self.look.LOGIN = (self.root/name for name in ("share/bg.png", "panel", "programs", "login/look.desktop"))
        self.look.SESSION = self.root/"none/cvm-xrdp-desktop"
        self.home = self.root/"home"
        self.place = self.home/"桌面"
        for folder in (self.look.PANEL, self.look.PROGRAMS, self.home):
            folder.mkdir()
        (self.look.PROGRAMS/self.look.CLAUDE[1]).write_text("[Desktop Entry]\nName=Claude\n")
        self.look.desktop = lambda home: self.place
        self.asked = []

    def mine(self):
        self.look.mine(self.home, lambda *words: self.asked.append(words))

    def test_the_picture(self):
        data = self.look.png()
        self.assertEqual(b"\x89PNG\r\n\x1a\n", data[:8])
        at, parts = 8, []
        while at < len(data):
            size, kind = struct.unpack(">I4s", data[at:at + 8])
            body = data[at + 8:at + 8 + size]
            self.assertEqual(zlib.crc32(kind + body), struct.unpack(">I", data[at + 8 + size:at + 12 + size])[0])
            parts.append((kind, body))
            at += size + 12
        self.assertEqual([b"IHDR", b"IDAT", b"IEND"], [kind for kind, _ in parts])
        wide, high, bits, colours = struct.unpack(">IIBB", parts[0][1][:10])
        rows = zlib.decompress(parts[1][1])
        self.assertEqual((1920, 1080, 8, 2, 1080 * (1 + 1920 * 3)), (wide, high, bits, colours, len(rows)))
        self.assertEqual((b"\xf5\xf4\xef", b"\xe8\xe3\xd9"), (rows[1:4], rows[-3:]))
        self.assertLess(len(data), 20000)
        # The same two colours as the picture that the later discs carry.
        text = (STATION/"background.svg").read_text("utf-8").lower()
        for colour in ("#f5f4ef", "#e8e3d9"):
            self.assertIn(colour, text)

    def test_only_what_differs_is_written(self):
        file = self.root/"a/b.txt"
        self.look.put(file, b"one")
        first = file.stat().st_mtime_ns
        self.look.put(file, b"one")
        self.assertEqual((b"one", first), (file.read_bytes(), file.stat().st_mtime_ns))
        self.look.put(file, b"two")
        self.assertEqual((b"two", ["b.txt"]), (file.read_bytes(), [p.name for p in file.parent.iterdir()]))

    def test_claude_is_first_in_the_panel(self):
        known = ["nemo.desktop", "firefox.desktop", "org.gnome.Terminal.desktop"]
        (self.look.PANEL/"settings-schema.json").write_text(json.dumps({"pinned-apps": {"type": "generic", "default": known}}))
        self.look.panel()
        self.assertEqual({"pinned-apps": {"override-props": True, "default": ["claude-desktop.desktop"] + known}}, json.loads((self.look.PANEL/"settings-override.json").read_text()))
        # The panel of Cinnamon itself stays as the package brought it.
        self.assertEqual(known, json.loads((self.look.PANEL/"settings-schema.json").read_text())["pinned-apps"]["default"])

    def test_claude_lies_on_the_desktop_as_a_file_of_the_user(self):
        self.mine()
        icon = self.place/"claude-desktop.desktop"
        self.assertTrue(icon.is_file() and not icon.is_symlink())
        self.assertEqual((self.look.PROGRAMS/icon.name).read_bytes(), icon.read_bytes())
        if os.name != "nt":
            self.assertEqual(0o755, icon.stat().st_mode & 0o777)
            self.assertEqual(os.getuid(), icon.stat().st_uid)
        self.assertEqual([("set", self.look.SCHEMA, "picture-uri", "'%s'" % self.look.PICTURE.as_uri()), ("set", self.look.SCHEMA, "picture-options", "'zoom'")], self.asked)

    def test_what_the_owner_changes_stays(self):
        self.mine()
        (self.place/"claude-desktop.desktop").unlink()
        self.asked.clear()
        self.mine()
        self.assertEqual(([], []), (self.asked, list(self.place.iterdir())))

    def test_a_failure_is_made_good_with_the_next_login(self):
        with self.assertRaises(OSError):
            self.look.mine(self.home, mock.Mock(side_effect=OSError("no settings")))
        self.mine()
        self.assertEqual(2, len(self.asked))

    @unittest.skipIf(os.name == "nt", "needs links")
    def test_only_the_two_old_links_go(self):
        self.place.mkdir()
        for name, target in self.look.LINKS.items():
            (self.place/name).symlink_to(target)
        (self.place/"mine.desktop").symlink_to("/usr/share/applications/nemo.desktop")
        (self.place/"notes.txt").write_text("notes")
        self.mine()
        self.assertEqual(["claude-desktop.desktop", "mine.desktop", "notes.txt"], sorted(p.name for p in self.place.iterdir()))
        # The transfer disc has put them back. One of them is something else now, and that one is not ours.
        first, second = self.look.LINKS
        (self.place/first).symlink_to(self.look.LINKS[first])
        (self.place/second).write_text("my own")
        self.mine()
        self.assertEqual(sorted(["claude-desktop.desktop", "mine.desktop", "notes.txt", second]), sorted(p.name for p in self.place.iterdir()))

    def test_the_links_are_those_of_the_transfer_disc(self):
        text = (STATION.parent/"host/bloom_media.py").read_text("utf-8")
        for name, target in self.look.LINKS.items():
            folder = target.rpartition("/cvm-")[2].removesuffix(".desktop")
            self.assertIn('("%s", "%s", ' % (folder, name.removesuffix(".desktop")), text)
        self.assertIn('target = "/usr/local/share/applications/cvm-" + folder + ".desktop"', text)

    def test_every_login_looks_again_as_the_user(self):
        """The disc of an update puts the links back when the machine starts. No service, only an entry of the desktop."""
        self.look.login()
        rows = dict(row.split("=", 1) for row in self.look.LOGIN.read_text("utf-8").splitlines()[1:])
        self.assertTrue(rows["Exec"].startswith("/usr/bin/python3 -I -B ") and rows["Exec"].endswith("first_look.py --mine"), rows)
        self.assertEqual(("Application", "X-Cinnamon;"), (rows["Type"], rows["OnlyShowIn"]))

    def test_a_part_that_fails_does_not_stop_the_rest(self):
        done = []
        self.look.panel = mock.Mock(side_effect=KeyError("pinned-apps"))
        with mock.patch.object(self.look.subprocess, "run", lambda words, **more: done.append(words)), mock.patch.object(self.look.sys, "argv", ["first_look.py"]), mock.patch("builtins.print"):
            self.look.main()
        self.assertTrue(self.look.PICTURE.is_file() and self.look.LOGIN.is_file())
        self.assertEqual((["runuser", "-u", "claude"], "--mine"), (done[0][:3], done[0][-1]))


class Keyring(unittest.TestCase):
    """Another password of the workstation: the keyring that was locked with the old one is set aside, so nobody is asked for it."""

    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name).resolve()
        self.calls = []
        self.work = load("work", control=types.SimpleNamespace(cmd=lambda *a, **k: self.calls.append((a, k)) or "", serve=None))
        self.work.Path = lambda path: self.root/str(path).lstrip("/")
        (self.root/"etc").mkdir()

    def set(self, word):
        self.calls.clear()
        self.assertEqual({"updated": True}, self.work.handle({"op": "password", "password": word}))
        return [a[0] for a, k in self.calls]

    def test_the_order(self):
        """First the keyring, then the login. The word goes through the input of the program, never through its arguments."""
        self.assertEqual(["runuser", "chpasswd"], self.set("another word 1"))
        self.assertFalse([a for a, k in self.calls if "another word 1" in " ".join(a)])
        self.assertEqual(("runuser", "-u", "claude"), self.calls[0][0][:3])
        self.assertIs(False, self.calls[0][1]["check"])

    @unittest.skipIf(os.name == "nt", "needs crypt")
    def test_the_same_word_again_changes_nothing(self):
        import warnings
        with warnings.catch_warnings():
            warnings.simplefilter("ignore")
            try:
                import crypt
            except ImportError:
                self.skipTest("this Python has no crypt")
        (self.root/"etc/shadow").write_text("root:*:1::::::\nclaude:%s:1::::::\n" % crypt.crypt("the word of today", crypt.mksalt(crypt.METHOD_SHA512)))
        self.assertEqual(["chpasswd"], self.set("the word of today"))
        self.assertEqual(["runuser", "chpasswd"], self.set("the word of tomorrow"))
        for row in ("claude:!:1::::::\n", "claude:*:1::::::\n", "claude::1::::::\n", "root:*:1::::::\n"):  # no login yet
            (self.root/"etc/shadow").write_text(row)
            self.assertEqual(["runuser", "chpasswd"], self.set("the word of today"), row)

    def test_nothing_is_deleted(self):
        self.set("another word 1")
        code = self.calls[0][0][-1]
        self.assertIn("/home/claude/", code)
        folder = self.root/"home/.local/share/keyrings"
        folder.mkdir(parents=True)
        code = code.replace("/home/claude/", (self.root/"home").as_posix() + "/")
        exec(code, {})  # none yet: the first setup
        (folder/"login.keyring").write_bytes(b"sealed")
        (folder/"user.keystore").write_bytes(b"other")
        exec(code, {})
        names = sorted(p.name for p in folder.iterdir())
        self.assertRegex(" ".join(names), r"\Alogin\.keyring\.before-\d{8}-\d{6} user\.keystore\Z")
        self.assertEqual(b"sealed", (folder/names[0]).read_bytes())


if __name__ == "__main__":
    unittest.main()
