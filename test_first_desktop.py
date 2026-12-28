"""The end of the first installation: the workstation sets up login, clipboard rule, wallpaper and folders without a restart.

The shipped files are used. Discs, devices, systemd and the desktop are stand-ins, nothing is mounted or installed."""
import hashlib
import importlib
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import types
import unittest
from unittest import mock

try:
    import yaml
except ImportError:  # part of the build tools, not of every Python
    yaml = None

ROOT = Path(__file__).resolve().parent
STATION = next((ROOT/"src").rglob("workstation/work.py")).parent
HOST = STATION.parent/"host"
BASH = unittest.skipIf(os.name == "nt" or not shutil.which("bash"), "needs bash")


def digest(files):
    total = hashlib.sha256()
    for name, value in sorted(files.items()):
        data = value.encode("utf-8") if isinstance(value, str) else b"package" if value.suffix == ".deb" else value.read_bytes().replace(b"\r\n", b"\n")
        total.update(name.encode() + b"\0" + hashlib.sha256(data).digest())
    return total.hexdigest()


@unittest.skipIf(yaml is None, "needs PyYAML")
class Discs(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        temp = tempfile.TemporaryDirectory()
        cls.addClassCleanup(temp.cleanup)
        names = ("pycdlib", "pgpy", "dissect", "dissect.hypervisor", "dissect.hypervisor.disk", "dissect.hypervisor.disk.qcow2", "dissect.hypervisor.disk.c_vhdx",
                 "dissect.hypervisor.disk.vhdx", "dissect.extfs", "dissect.util", "dissect.util.hash", "dissect.util.hash.crc32c", "dissect.util.stream")
        own = ("media", "ws_media", "session_media", "bloom_media")
        # The programs that write discs and read images are not needed to look at what goes onto the discs.
        with mock.patch.dict(sys.modules, {name: mock.MagicMock() for name in names}), mock.patch.object(sys, "path", [str(HOST)] + sys.path):
            for name in own:
                sys.modules.pop(name, None)
            cls.station, cls.session, cls.bloom = (importlib.import_module(name) for name in own[1:])
            (Path(temp.name)/"ws-exfat-fuse.deb").write_bytes(b"package")
            with mock.patch.object(cls.session, "M", Path(temp.name)), mock.patch.object(cls.session, "hashfile", return_value=cls.session.PACKAGE_SHA):
                cls.old = (cls.session.files(), cls.bloom.contents(True))
                cls.new = cls.station.desktop_files()

    def test_the_two_later_discs_are_what_they_were(self):
        """An update compares them with the discs that are already on the PC. One changed byte, and it would refuse to go on."""
        self.assertEqual(["ad94144a81af3fefc757d384d44b314266f82ccb6db45881b968944a4376053f",
                          "657a094da7156d0bd75a4074da587af6228065e9d768204ad65bbfcbb6d0b05b"], [digest(files) for files in self.old])

    def test_the_first_disc_carries_the_same_steps_and_files(self):
        session, transfer = self.old
        steps = [step[2] for step in yaml.safe_load(transfer["user-data"])["bootcmd"]]
        self.assertEqual([step + "\n" for step in steps], [self.new.pop("first-theme.sh"), self.new.pop("first-folders.sh")])
        same = {name: value for files in self.old for name, value in files.items() if name not in ("meta-data", "user-data", "network-config")}
        self.assertEqual(same, self.new)
        # Every file the steps take from the disc is there, and the disc itself has them all by name.
        self.assertIn("cvm-background.svg", steps[0])
        text = (HOST/"ws_media.py").read_text("utf-8")
        for name in ("first-desktop.sh", "files.update(desktop_files())"):
            self.assertIn(name, text)
        start = (STATION/"bootstrap.sh").read_text("utf-8")
        self.assertIn(" first-desktop.sh /opt/cvm/\n", start)
        # What the start copies from the disc is on the disc.
        names = {name for row in start.splitlines() if row.startswith("install -m ") and row.endswith(" /opt/cvm/") for name in row.split()[3:-1]}
        self.assertLessEqual({"work.py", "first_look.py", "install-apps.sh", "picker_portal.py"}, names)
        for name in names - {"control.py", "desktop_update.py"}:
            self.assertIn('"%s"' % name, text, name)

    @BASH
    def test_the_steps_are_valid_shell(self):
        for name in ("first-theme.sh", "first-folders.sh"):
            text = [step[2] for step in yaml.safe_load(self.old[1]["user-data"])["bootcmd"]][name == "first-folders.sh"]
            done = subprocess.run(["sh", "-n"], input=text, text=True, capture_output=True)
            self.assertEqual((0, ""), (done.returncode, done.stderr), name)


@BASH
class End(unittest.TestCase):
    """The last lines of install-apps.sh and the whole of first-desktop.sh."""

    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name).resolve()
        for name in ("bin", "var/lib", "run", "mnt/cvmws", "opt/cvm", "disc"):
            (self.root/name).mkdir(parents=True)
        self.stand("umount", 'echo "umount ${1#$ROOT}" >>"$ROOT/calls"')
        self.stand("mountpoint", '[ -e "$ROOT/mounted" ]')
        self.stand("mount", 'for last; do :; done; [ ! -e "$ROOT/no-disc" ] || exit 32; cp "$ROOT"/disc/* "$last"/; echo "mount $*" | sed "s|$ROOT||g" >>"$ROOT/calls"')
        self.stand("modprobe", 'echo "modprobe $*" >>"$ROOT/calls"')
        self.stand("python3", '[ ! -e "$ROOT/no-look" ] || exit 1; case "$*" in "-I -B $ROOT/opt/cvm/first_look.py") echo look;; esac')

    def stand(self, name, body):
        (self.root/"bin"/name).write_text("#!/bin/sh\n" + body + "\n")
        (self.root/"bin"/name).chmod(0o755)

    def moved(self, text):
        for place in ("/var/lib/", "/run/", "/mnt/cvmws", "/opt/cvm/"):
            text = text.replace(place, str(self.root) + place)
        return text

    def go(self, text):
        file = self.root/"script.sh"
        file.write_text(self.moved(text), "utf-8")
        return subprocess.run(["bash", str(file)], env={"PATH": str(self.root/"bin") + ":/usr/bin:/bin", "ROOT": str(self.root)}, stdin=subprocess.DEVNULL, capture_output=True, text=True, timeout=30)

    def calls(self):
        return (self.root/"calls").read_text().splitlines() if (self.root/"calls").exists() else []

    def finish(self, step):
        text = (STATION/"install-apps.sh").read_text("utf-8")
        head, mark, tail = text.partition("# While this mark is there,")
        self.assertTrue(mark)
        self.assertIn("systemctl is-active --quiet lightdm\n", head[-60:])
        (self.root/"opt/cvm/first-desktop.sh").write_text(self.moved(step))
        done = self.go("set -Eeuo pipefail\nstage() { echo \"stage $1\"; }\ntrap 'echo TRAP' ERR\n#" + tail)
        self.assertEqual((0, ""), (done.returncode, done.stderr))
        return done.stdout.splitlines(), sorted(p.name for folder in ("run", "var/lib") for p in (self.root/folder).iterdir())

    def test_the_mark_says_the_desktop_is_complete(self):
        (self.root/"mounted").touch()
        said, marks = self.finish('test -e /run/cvm-first-desktop && test -e /var/lib/cvm-apps-ready && echo step\n')
        self.assertEqual((["step", "stage ws-ready"], ["cvm-apps-ready", "cvm-first-desktop"]), (said, marks))
        self.assertTrue((self.root/"var/lib/cvm-first-desktop").exists())
        self.assertEqual(["umount /mnt/cvmws"], self.calls())

    def test_a_failed_step_is_left_to_the_pc(self):
        """The installation counts as complete then, only without the mark. Nothing is installed a second time."""
        said, marks = self.finish("exit 7\n")
        self.assertEqual((["first desktop: rc 7, left to the later discs", "stage ws-ready"], ["cvm-apps-ready"]), (said, marks))

    def desktop(self, **steps):
        for name, body in {"repair-session.sh": "echo session; touch /var/lib/cvm-session-v4", "first-theme.sh": "echo theme; touch /var/lib/cvm-clipboard-v2", "first-folders.sh": "echo folders", **{k.replace("_", "-") + ".sh": v for k, v in steps.items()}}.items():
            (self.root/"disc"/name).write_text(self.moved(body) + "\n")
        done = self.go((STATION/"first-desktop.sh").read_text("utf-8"))
        return done.returncode, done.stdout.split(), self.calls()

    def test_the_steps_run_in_order(self):
        code, said, calls = self.desktop()
        self.assertEqual((0, ["session", "theme", "folders", "look"]), (code, said))
        self.assertEqual(["mount -o ro,nodev,nosuid,noexec /dev/disk/by-label/CIDATA /run/cvm-session-media", "modprobe fuse", "umount /run/cvm-session-media"], calls)

    def test_wallpaper_and_icons_are_no_reason_to_fail(self):
        (self.root/"no-look").touch()
        code, said, calls = self.desktop()
        self.assertEqual((0, "session theme folders first look: not complete".split()), (code, said))

    def test_any_doubt_is_a_failure(self):
        for steps, said in ((dict(repair_session="exit 3"), []), (dict(first_theme="echo theme; exit 1"), ["session", "theme"]), (dict(first_theme="false; echo on"), ["session"]),
                            (dict(first_folders="exit 1"), ["session", "theme"]), (dict(repair_session="echo session"), ["session", "theme", "folders", "look"])):
            with self.subTest(steps=steps):
                for name in ("calls", "var/lib/cvm-session-v4", "var/lib/cvm-clipboard-v2"):
                    (self.root/name).unlink(missing_ok=True)
                code, words, calls = self.desktop(**steps)
                self.assertEqual((True, said, "umount /run/cvm-session-media"), (code != 0, words, calls[-1]))
        (self.root/"calls").unlink()
        (self.root/"no-disc").touch()
        code, words, calls = self.desktop()
        self.assertEqual((32, [], []), (code, words, calls))


class Answer(unittest.TestCase):
    """What the workstation says about itself."""

    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        for name in ("var/lib", "run", "etc/firefox/policies"):
            (self.root/name).mkdir(parents=True)
        (self.root/"etc/firefox/policies/policies.json").write_text("{}")
        control = types.SimpleNamespace(cmd=lambda *a, **k: self.state if a[:1] == ("systemctl",) and "ActiveState" in a else "", serve=None)
        spec = importlib.util.spec_from_file_location("cvm_work_fixture", STATION/"work.py")
        self.work = importlib.util.module_from_spec(spec)
        with mock.patch.dict(sys.modules, control=control):
            spec.loader.exec_module(self.work)
        self.work.Path = lambda path: self.root/str(path).lstrip("/")
        self.state = "activating"

    def inspect(self, *marks):
        for folder in ("run", "var/lib"):
            for file in (self.root/folder).iterdir():
                file.unlink()
        for name in marks:
            (self.root/name).write_text("ws-session\n" if name.endswith("stage") else "")
        return self.work.handle({"op": "inspect"})

    def test_how_far_apt_is(self):
        """The last line that means something. Only numbers and one of two words leave the workstation."""
        load, inst = "dlstatus:%s:Retrieving file 75 of 180 (5min 3s remaining)", "pmstatus:%s"
        for rows, answer in (([], None), (["garbage"], None), ([load % "75:42.0833"], dict(kind="download", percent=42, item=75, total=180)), (["dlstatus:0:100.0000:Retrieving file 0 of 0"], dict(kind="download", percent=100)),
                             ([load % "1:1.0", inst % "libc6:33.3333:Unpacking libc6:amd64 (amd64)"], dict(kind="install", percent=33)), ([inst % "libc6:amd64:7:Installing libc6 3 of 4"], dict(kind="install", percent=7)),
                             ([inst % "a:12.5:Configuring a", "pmerror:a:13:trouble <b>", "pmstatus:a:1"], dict(kind="install", percent=12)), ([load % "1:142.0"], None), (["x" * 9000, load % "3:9.9999"], dict(kind="download", percent=9, item=75, total=180))):
            self.inspect()
            if rows:
                (self.root/"run/cvm-ws-apt-status").write_text("\n".join(rows) + "\n")
            self.assertEqual(answer, self.work.handle({"op": "inspect"}).get("progress"), rows)
        (self.root/"var/lib/cvm-apps-ready").touch()
        self.assertNotIn("progress", self.work.handle({"op": "inspect"}))

    def test_the_packages_of_the_disc(self):
        self.assertNotIn("stock", self.inspect())
        (self.root/"var/lib/cvm-ws-packages").write_text('{"ready": 428, "of": 430}\n')
        self.assertEqual(dict(ready=428, of=430), self.work.handle({"op": "inspect"})["stock"])
        (self.root/"var/lib/cvm-ws-packages").write_text("{")
        self.assertNotIn("stock", self.work.handle({"op": "inspect"}))

    def test_complete_only_after_the_last_step(self):
        ready, busy, done = "var/lib/cvm-apps-ready", "run/cvm-first-desktop", "var/lib/cvm-first-desktop"
        for state, marks, answer in (("activating", (), (False, False)), ("activating", (busy, ready), (False, False)), ("activating", (busy, ready, done), (False, True)),
                                     ("activating", (ready, done), (True, True)), ("inactive", (ready, done), (True, True)), ("activating", (ready,), (True, False)),
                                     # The installer was killed in between. Its mark must not keep the PC waiting for ever.
                                     ("failed", (busy, ready), (True, False)), ("inactive", (busy, ready), (True, False))):
            self.state = state
            row = self.inspect(*marks)
            self.assertEqual(answer, (row["ready"], row["desktop"]), (state, marks))


if __name__ == "__main__":
    unittest.main()
