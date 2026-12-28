"""Updates of the helpers inside the workstation. Real files, processes and signatures in a private home folder.

The programs are small stand-ins, the window protocol runs over a local socket instead of a Hyper-V one."""
import hashlib, importlib.util, json, os, secrets, socket, subprocess, sys, tempfile, threading, time, unittest, zlib
from pathlib import Path

HERE = Path(os.environ.get("CVM_SOURCE") or Path(__file__).resolve().parent / "src/Claude-HostFiles")


def load(name, path):
    spec = importlib.util.spec_from_file_location(name, path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


STUB = "#!/usr/bin/python3\n# {}\nimport time,sys\nfrom pathlib import Path\nPath(__file__).with_suffix('.ran').write_text('{}')\ntime.sleep(600)\n"
BAD = "#!/usr/bin/python3\nraise SystemExit(1)\n"


@unittest.skipUnless(sys.platform == "linux", "runs inside the workstation")
class Update(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.home = Path(folder.name).resolve()
        (self.home / ".config/Claude").mkdir(parents=True)
        self.h = load("helpers", HERE / "helpers.py")
        self.base = self.h.base(self.home)
        self.key = secrets.token_hex(32).encode()
        self.addCleanup(self.kill)
        self.old = self.files("old")
        self.new = self.files("new")

    def kill(self):
        for name, *_ in self.h.HELPERS:
            self.h.stop(self.base / name)

    def files(self, mark):
        result = {row[0]: STUB.format(mark, mark).encode() for row in self.h.HELPERS}
        result["windows_files.py"] = ("# " + mark + '\nKEY=bytes.fromhex("PAIR_KEY")\n').encode()
        return result

    def everything(self):
        return {p.relative_to(self.home).as_posix(): p.read_bytes() for p in self.home.rglob("*")
                if p.is_file() and "backup" not in p.parts and p.suffix not in (".ran", ".lock")}

    def ran(self, name):
        for _ in range(40):
            with __import__("contextlib").suppress(OSError):
                if text := (self.base / name).with_suffix(".ran").read_text():
                    return text
            time.sleep(.05)

    def begin(self):
        """A workstation that was set up by the earlier version, without any list of its own."""
        self.h.apply(self.home, self.old, {"paste_guest.py", "ctrl_v.py", "claude_window.py"}, self.key, "1.1")
        for name in ("installed.json",):
            (self.base / name).unlink()
        for folder in self.h.backups(self.home):
            __import__("shutil").rmtree(folder)
        self.h.EARLIER = frozenset(self.h.digest(v) for v in self.old.values())
        return self.everything()

    def cold_bundle(self):
        files = dict(self.new, **{"drive_link.py": b"# link", "drive_mount.py": b"# mount"})
        return {"release": "1.7", "files": {name: blob.decode() for name, blob in files.items()}}

    def test_cold_picker_older_pair_undo(self):
        self.h.apply(self.home, self.old, {"claude_window.py", "native_ime.py"}, self.key, "1.5", run=False)
        old = self.h.installed(self.home)
        bundle = self.cold_bundle()
        self.assertTrue(self.h.cold_picker(self.home, bundle))
        self.assertEqual(self.h.pair_key(self.home), self.key)
        self.assertIn("drive_mount.py", self.h.installed(self.home))
        self.assertNotIn("ctrl_v.py", self.h.installed(self.home))
        self.assertFalse(list(self.base.glob("*.ran")))
        saved = self.h.backups(self.home)
        self.assertTrue(self.h.cold_picker(self.home, bundle))
        self.assertEqual(saved, self.h.backups(self.home))
        self.assertEqual(self.h.undo(self.home, run=False), [])
        self.assertEqual(self.h.installed(self.home), old)
        self.assertEqual(self.h.pair_key(self.home), self.key)

    def test_cold_picker_no_pair_or_edited(self):
        bundle = self.cold_bundle()
        self.assertFalse(self.h.cold_picker(self.home, bundle))
        self.assertFalse(self.base.exists())
        self.h.apply(self.home, self.old, {"claude_window.py"}, self.key, "1.5", run=False)
        (self.base / "claude_window.py").write_bytes(b"# local edit")
        before = self.everything()
        with self.assertRaises(self.h.Edited):
            self.h.cold_picker(self.home, bundle)
        self.assertEqual(self.everything(), before)
        bundle["files"]["windows_files.py"] = "# invalid"
        with self.assertRaises(ValueError):
            self.h.cold_picker(self.home, bundle)
        self.assertEqual(self.everything(), before)

    def test_first_setup(self):
        done = self.h.apply(self.home, self.new, {row[0] for row in self.h.HELPERS}, self.key, "1.2")
        self.assertEqual(len(done), 9)
        self.assertEqual(self.h.pair_key(self.home), self.key)
        for name, *_ in self.h.HELPERS:
            self.assertEqual(self.ran(name), "new")
            self.assertEqual(len(self.h.running(self.base / name)), 1)
        self.assertEqual(self.h.apply(self.home, self.new, {"ctrl_v.py"}, self.key, "1.2"), [])

    def test_update_from_earlier_version_and_back(self):
        before = self.begin()
        done = self.h.apply(self.home, self.new, self.h.in_use(self.home), None, "1.2")
        self.assertIn("bridge.py", done)
        self.assertIn("native_ime.py", done)  # joined the window group later
        self.assertEqual(self.h.pair_key(self.home), self.key)
        for name, *_ in self.h.HELPERS:
            self.assertEqual(self.ran(name), "new")
            self.assertEqual(len(self.h.running(self.base / name)), 1, name)
        self.assertEqual(self.h.undo(self.home), [])
        after = self.everything()
        after.pop(".local/share/cvm-hostfiles/installed.json")
        self.assertEqual(after, before)
        self.assertEqual(self.ran("ctrl_v.py"), "old")
        self.assertEqual(self.h.running(self.base / "native_ime.py"), [])
        # Going forward again after going back works as well.
        self.assertTrue(self.h.apply(self.home, self.new, self.h.in_use(self.home), None, "1.2"))

    def test_broken_new_version_leaves_everything_as_it_was(self):
        before = self.begin()
        bad = dict(self.new, **{"claude_window.py": BAD.encode()})
        with self.assertRaisesRegex(ValueError, "恢复"):
            self.h.apply(self.home, bad, self.h.in_use(self.home), None, "1.2")
        self.assertEqual(self.everything(), before)
        self.assertEqual(self.h.backups(self.home), [])
        for name in ("paste_guest.py", "ctrl_v.py", "claude_window.py"):
            self.assertEqual(self.ran(name), "old")
            self.assertEqual(len(self.h.running(self.base / name)), 1, name)

    def test_edited_file_needs_the_owner(self):
        self.begin()
        mine = self.base / "ctrl_v.py"
        mine.write_bytes(mine.read_bytes() + b"# mine\n")
        before = self.everything()
        with self.assertRaisesRegex(self.h.Edited, "ctrl_v.py"):
            self.h.apply(self.home, self.new, self.h.in_use(self.home), None, "1.2")
        self.assertEqual(self.everything(), before)
        self.h.apply(self.home, self.new, self.h.in_use(self.home), None, "1.2", replace_edited=True)
        self.assertNotIn(b"# mine", mine.read_bytes())
        self.h.undo(self.home)
        self.assertIn(b"# mine", mine.read_bytes())

    def test_other_pair_and_links_are_refused(self):
        before = self.begin()
        with self.assertRaisesRegex(ValueError, "另一套"):
            self.h.apply(self.home, self.new, set(), secrets.token_hex(32).encode(), "1.2")
        self.assertEqual(self.everything(), before)
        target = self.base / "native_ime.py"
        target.symlink_to("/etc/hostname")
        with self.assertRaisesRegex(ValueError, "链接"):
            self.h.apply(self.home, self.new, self.h.in_use(self.home) | {"native_ime.py"}, None, "1.2")

    def test_change_after_the_update_survives_going_back(self):
        self.begin()
        self.h.apply(self.home, self.new, self.h.in_use(self.home), None, "1.2")
        mine = self.base / "paste_guest.py"
        mine.write_bytes(mine.read_bytes() + b"# later\n")
        self.assertEqual(self.h.undo(self.home), ["paste_guest.py"])
        self.assertIn(b"# later", mine.read_bytes())

    def test_order_ignores_random_suffix_and_clock_changes(self):
        from unittest.mock import patch
        name = "native_ime.py"
        dest = self.base / name
        original = time.strftime
        for i in range(8):
            when = "20261226-213805-" if i < 5 else "20261226-211000-"
            clock = lambda fmt: when if fmt == "%Y%m%d-%H%M%S-" else original(fmt)
            with patch.object(time, "strftime", side_effect=clock), patch.object(
                    secrets, "token_hex", return_value=f"{15-i:06x}"):
                self.h.apply(self.home, self.files(str(i)), {name}, run=False)
        self.assertEqual(len(self.h.backups(self.home)), self.h.KEEP)
        for i in range(6, 1, -1):
            self.assertEqual(self.h.undo(self.home, run=False), [])
            self.assertEqual(dest.read_bytes(), self.files(str(i))[name])
        self.assertEqual(self.h.backups(self.home), [])

    def test_mixed_legacy_backup_and_new_backup(self):
        name = "native_ime.py"
        for i, suffix in enumerate(("ffffff", "000000")):
            self.h.apply(self.home, self.files(str(i)), {name}, run=False)
            folder = self.h.backups(self.home)[-1]
            legacy = folder.rename(folder.with_name("20261226-213805-" + suffix))
            os.utime(legacy / "list.json", (100 + i, 100 + i))
        self.h.apply(self.home, self.files("2"), {name}, run=False)
        for mark in ("1", "0"):
            self.assertEqual(self.h.undo(self.home, run=False), [])
            self.assertEqual((self.base / name).read_bytes(), self.files(mark)[name])

    def test_only_five_backups(self):
        self.begin()
        for i in range(7):
            self.h.apply(self.home, self.files("v%d" % i), {"ctrl_v.py", "claude_window.py", "paste_guest.py"},
                         None, str(i), run=False)
        self.assertEqual(len(self.h.backups(self.home)), 5)


@unittest.skipUnless(sys.platform == "linux", "runs inside the workstation")
class Follow(unittest.TestCase):
    """Windows and the workstation agree on one version by themselves."""
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.home = Path(folder.name).resolve()
        self.h = load("helpers", HERE / "helpers.py")
        self.base = self.h.base(self.home)
        self.base.mkdir(parents=True)
        self.pair = os.urandom(32)
        self.path = str(self.home / "s")
        self.host = load("window_host", HERE / "view/window_host.py")
        self.k = self.host.mac(self.pair, b"view-1")
        self.addCleanup(lambda: [self.h.stop(self.base / row[0]) for row in self.h.HELPERS])
        real = (HERE / "view/claude_window.py").read_text("utf-8")
        # The real helper with its real protocol. Only the socket type and the X display are replaced.
        self.window = real.replace("socket.socket(socket.AF_VSOCK,socket.SOCK_STREAM);s.bind((socket.VMADDR_CID_ANY,PORT))",
                                   "socket.socket(socket.AF_UNIX);p=str(Path.home()/'s');Path(p).unlink(missing_ok=True);s.bind(p)") \
                          .replace("    ui=Screen()\n", "    ui=type('Ui',(),{'act':lambda self,c:b'Y'})()\n")
        self.assertNotEqual(real, self.window)

    def package(self, mark, release="1.2", **other):
        files = {row[0]: STUB.format(mark, mark) for row in self.h.HELPERS}
        files["claude_window.py"] = self.window + "# " + mark + "\n"
        files["windows_files.py"] = "# " + mark + '\nKEY=bytes.fromhex("PAIR_KEY")\n'
        files["toolbox.py"] = files["workroom.py"] = "# " + mark + "\n"  # part of every package since 1.4
        files["helpers.py"] = (HERE / "helpers.py").read_text("utf-8")
        files.update(other)
        return zlib.compress(json.dumps({"release": release, "files": files}).encode())

    def begin(self, package):
        files = {k: v.encode() for k, v in json.loads(zlib.decompress(package))["files"].items()}
        env = dict(os.environ, HOME=str(self.home))
        with unittest.mock.patch.dict(os.environ, env):
            self.h.apply(self.home, files, {"ctrl_v.py", "paste_guest.py", "claude_window.py", "native_ime.py"},
                         self.pair.hex().encode(), "1.2")

    def connect(self):
        s = socket.socket(socket.AF_UNIX)
        s.settimeout(3)
        s.connect(self.path)
        return s

    def reach(self):
        for _ in range(60):
            try:
                return self.connect().close()
            except OSError:
                time.sleep(.05)
        self.fail("helper did not start")

    def test_new_version_arrives_by_itself(self):
        first, second = self.package("one"), self.package("two", "1.3")
        self.begin(first)
        self.reach()
        self.assertEqual(self.host.update(self.connect, self.k, first), 0)
        began = time.monotonic()
        self.assertEqual(self.host.update(self.connect, self.k, second), 20)
        print("update of all helpers over the signed channel: %.1f s" % (time.monotonic() - began))
        self.assertIn(b"# two", (self.base / "ctrl_v.py").read_bytes())
        self.assertIn(self.pair.hex().encode(), (self.base / "bridge.py").read_bytes())
        self.assertEqual([b"# two\n"]*2, [(self.base / n).read_bytes() for n in ("toolbox.py", "workroom.py")])
        self.assertEqual(self.host.update(self.connect, self.k, second), 0)
        # Windows went back to its earlier version, so the helpers follow.
        self.assertEqual(self.host.update(self.connect, self.k, first), 20)
        self.assertIn(b"# one", (self.base / "ctrl_v.py").read_bytes())
        self.assertEqual([p for p in self.base.iterdir() if p.name.startswith("update-") and p.is_dir()], [])

    @unittest.skipUnless(os.environ.get("CVM_EARLIER"), "needs the source folder of the earlier release")
    def test_from_the_earlier_release_and_back(self):
        """The real helpers and the real Windows side of both releases, as after an update and after going back."""
        earlier = Path(os.environ["CVM_EARLIER"])
        def real(root, release):
            files = {p.name: p.read_text("utf-8") for p in root.rglob("*") if p.name in
                     ("helpers.py", "toolbox.py", "workroom.py", "claude_window.py", "drive_link.py", "drive_mount.py")}
            window = files["claude_window.py"].replace("socket.socket(socket.AF_VSOCK,socket.SOCK_STREAM);s.bind((socket.VMADDR_CID_ANY,PORT))",
                "socket.socket(socket.AF_UNIX);p=str(Path.home()/'s');Path(p).unlink(missing_ok=True);s.bind(p)").replace("    ui=Screen()\n", "    ui=type('Ui',(),{'act':lambda self,c:b'Y'})()\n")
            self.assertNotEqual(window, files["claude_window.py"])
            files.update({name: STUB.format(release, release) for name in ("paste_guest.py", "ctrl_v.py", "native_ime.py")})
            files.update({"claude_window.py": window, "windows_files.py": next(root.rglob("client.in")).read_text("utf-8")})
            return zlib.compress(json.dumps({"release": release, "files": files}).encode())
        before, after = real(earlier, "1.3"), real(HERE, "1.4")
        self.begin(before); self.reach()
        first = {n: (self.base / n).read_bytes() for n in ("bridge.py", "claude_window.py", "ctrl_v.py")}
        self.assertFalse((self.base / "toolbox.py").exists())
        self.assertEqual(20, self.host.update(self.connect, self.k, after))
        self.assertEqual(0, self.host.update(self.connect, self.k, after))
        for name in ("toolbox.py", "workroom.py", "drive_link.py", "drive_mount.py"):
            self.assertEqual(next(HERE.rglob(name)).read_bytes().replace(b"\r\n",b"\n"), (self.base / name).read_bytes())
        self.assertIn(self.pair.hex().encode(), (self.base / "bridge.py").read_bytes()); self.assertNotEqual(first["bridge.py"], (self.base / "bridge.py").read_bytes())
        old_windows = load("window_host_earlier", next(earlier.rglob("window_host.py")))
        self.assertEqual(20, old_windows.update(self.connect, self.k, before))
        self.assertEqual(0, old_windows.update(self.connect, self.k, before))
        self.assertEqual(first, {n: (self.base / n).read_bytes() for n in first})
        self.assertEqual(20, self.host.update(self.connect, self.k, after))  # and forward once more

    def test_edited_and_broken_versions_are_reported(self):
        first = self.package("one")
        self.begin(first)
        self.reach()
        broken = self.package("bad", "1.3", **{"ctrl_v.py": BAD})
        self.assertEqual(self.host.update(self.connect, self.k, broken), 23)
        self.reach()
        self.assertEqual(self.host.update(self.connect, self.k, first), 0)
        mine = self.base / "ctrl_v.py"
        mine.write_bytes(mine.read_bytes() + b"# mine\n")
        self.assertEqual(self.host.update(self.connect, self.k, self.package("two", "1.4")), 22)
        self.assertIn(b"# mine", mine.read_bytes())

    def test_wrong_signature_changes_nothing(self):
        first = self.package("one")
        self.begin(first)
        self.reach()
        before = (self.base / "ctrl_v.py").read_bytes()
        other = self.host.mac(os.urandom(32), b"view-1")
        self.assertEqual(self.host.update(self.connect, other, self.package("two", "1.3")), 12)
        # A valid greeting followed by a package with a bad signature.
        import hmac, struct
        with self.connect() as s:
            a = os.urandom(32)
            s.sendall(a)
            ab = a + self.host.read(s, 32)
            self.host.read(s, 32)
            s.sendall(b"U" + self.host.mac(self.k, b"host" + ab + b"U"))
            self.host.read(s, struct.unpack(">I", self.host.read(s, 4))[0] + 32)
            data = self.package("evil", "1.3")
            s.sendall(struct.pack(">I", len(data)) + data + os.urandom(32))
            with self.assertRaises((EOFError, ConnectionError)):
                self.host.read(s, 1)
        time.sleep(1)
        self.assertEqual((self.base / "ctrl_v.py").read_bytes(), before)
        self.assertFalse((self.base / "update-result.json").exists())

    def test_older_helper_without_this_ability(self):
        a, b = socket.socketpair()
        def older():
            greeting = b.recv(32)
            mine = os.urandom(32)
            b.sendall(mine + self.host.mac(self.k, b"guest" + greeting + mine))
            b.recv(1)
            b.close()
        threading.Thread(target=older, daemon=True).start()
        a.settimeout(3)
        with a:
            self.assertEqual(self.host.follow(a, self.k, self.package("two")), 21)


import unittest.mock
if __name__ == "__main__":
    unittest.main(verbosity=1)
