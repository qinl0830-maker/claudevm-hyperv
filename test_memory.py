"""Memory that grows and shrinks: the small reserve inside both machines, and the guard that must outlive a shortage.

Linux commands are stand-ins, paths lie in a folder of the test. Hyper-V itself is not part of this."""
import importlib.util
import os
from pathlib import Path
import re
import shutil
import subprocess
import sys
import tempfile
import types
import unittest
from unittest import mock

SRC = Path(__file__).resolve().parent/"src/Claude-HyperV"
BOOT = (SRC/"workstation/bootstrap.sh").read_text("utf-8")


def module(name):
    spec = importlib.util.spec_from_file_location("cvm_memory_" + name, SRC/"gateway"/(name + ".py"))
    found = importlib.util.module_from_spec(spec)
    with mock.patch.dict(sys.modules, dns_gate=types.SimpleNamespace(dot_handshake=None), tty=sys.modules.get("tty") or types.SimpleNamespace(setraw=None)):
        spec.loader.exec_module(found)
    return found


@unittest.skipUnless(os.name == "posix" and shutil.which("bash"), "the shell of Linux")
class Workstation(unittest.TestCase):
    def setUp(self):
        self.root = Path(self.enterContext(tempfile.TemporaryDirectory()))
        for folder in ("bin", "etc", "var/lib"):
            (self.root/folder).mkdir(parents=True)
        (self.root/"etc/fstab").write_text("LABEL=cloudimg-rootfs / ext4 defaults 0 1\n")
        self.stub("fallocate", ': >"$3"')
        for name in ("mkswap", "swapon", "systemd-tmpfiles"):
            self.stub(name)

    def stub(self, name, body=":"):
        file = self.root/"bin"/name
        file.write_text('#!/bin/bash\necho "%s $*" >>"%s/log"\n%s\n' % (name, self.root, body))
        file.chmod(0o755)

    def run_it(self):
        """The function and the line that calls it, under the same rules as the whole script."""
        function = re.search(r"^spare_memory\(\) \{\n.*?^\}\n", BOOT, re.M | re.S).group()
        call = re.search(r"^spare_memory .*$", BOOT, re.M).group()
        for place in ("/etc", "/var/lib"):
            function = function.replace(place, "%s%s" % (self.root, place))
        text = "set -Eeuo pipefail\ntrap 'echo FAILED' ERR\n" + function + call + "\necho goes on\n"
        done = subprocess.run(["bash", "-c", text], capture_output=True, text=True, timeout=20, env={**os.environ, "PATH": "%s/bin:%s" % (self.root, os.environ["PATH"])})
        self.assertEqual(("goes on\n", "", 0), (done.stdout, done.stderr, done.returncode))
        log = (self.root/"log").read_text().replace(str(self.root), "").splitlines() if (self.root/"log").exists() else []
        (self.root/"log").unlink(missing_ok=True)
        return log

    def test_a_swap_file_and_its_compression(self):
        self.assertEqual(["fallocate -l 2G /var/lib/cvm-swap.new", "mkswap /var/lib/cvm-swap.new", "systemd-tmpfiles --create /etc/tmpfiles.d/cvm-zswap.conf", "swapon /var/lib/cvm-swap"], self.run_it())
        self.assertEqual(0o600, (self.root/"var/lib/cvm-swap").stat().st_mode & 0o777)
        rows = (self.root/"etc/tmpfiles.d/cvm-zswap.conf").read_text().splitlines()
        self.assertEqual(["w /sys/module/zswap/parameters/zpool - - - - zsmalloc", "w /sys/module/zswap/parameters/enabled - - - - 1"], rows)
        for row in rows if Path("/sys/module/zswap").is_dir() else []:
            self.assertTrue(Path(row.split()[1]).is_file(), row)

    def test_a_second_run_changes_nothing(self):
        self.run_it()
        self.assertEqual(["systemd-tmpfiles", "swapon"], [line.split()[0] for line in self.run_it()])
        table = (self.root/"etc/fstab").read_text()
        self.assertEqual(1, table.count("cvm-swap"))
        self.assertIn("nofail", table.splitlines()[1])
        self.assertTrue(table.startswith("LABEL=cloudimg-rootfs / ext4"))

    def test_no_failure_stops_the_installation(self):
        for name in ("fallocate", "mkswap", "swapon", "systemd-tmpfiles"):
            with self.subTest(name):
                self.stub(name, "exit 1")
                self.run_it()
                self.assertEqual([], list((self.root/"var/lib").glob("*.new")))
                self.stub(name, ': >"$3"' if name == "fallocate" else ":")

    def test_it_comes_before_the_large_installation(self):
        self.assertLess(BOOT.index("\nspare_memory "), BOOT.index("cvm-apps.service\ntouch"))
        self.assertGreater(BOOT.index("\nspare_memory "), BOOT.index("enable --now cvm-work.service"))


@unittest.skipUnless(os.name == "posix", "the gateway runs Linux")
class Gateway(unittest.TestCase):
    def setUp(self):
        self.block = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.control = module("control")
        self.asked = []

    def spare(self, size="0\n", fails=()):
        (self.block/"disksize").write_text(size)

        def cmd(*args):
            self.asked.append(" ".join(args))
            if args[0] in fails:
                raise subprocess.CalledProcessError(1, args)
        with mock.patch.object(self.control, "cmd", cmd):
            self.control.spare_memory(self.block)
        return (self.block/"disksize").read_text()

    def test_the_reserve_stays_in_memory(self):
        """The gateway keeps the login of the line in memory only. A reserve on its disk would write it down."""
        self.assertEqual("256M", self.spare())
        self.assertEqual(["modprobe zram", "mkswap /dev/zram0", "swapon -p 100 /dev/zram0"], self.asked)
        text = "".join(p.read_text("utf-8") for p in (SRC/"gateway").glob("*") if p.is_file())
        self.assertNotIn("fallocate", text)

    def test_a_new_start_of_the_agent_leaves_it_alone(self):
        self.assertEqual("268435456\n", self.spare("268435456\n"))
        self.assertEqual(["modprobe zram"], self.asked)

    def test_without_it_the_gateway_works_too(self):
        for name in ("modprobe", "mkswap", "swapon"):
            self.spare(fails=(name,))
        self.control.spare_memory(self.block/"missing")
        main = (SRC/"gateway/control.py").read_text("utf-8").split('if __name__=="__main__":')[1]
        self.assertLess(main.index("lockdown()"), main.index("spare_memory"))  # first of all the way out is closed

    def test_a_shortage_never_ends_the_guard(self):
        guard = module("link_guard")
        place = self.block/"oom_score_adj"
        guard.stay(place)
        self.assertEqual("-1000", place.read_text())
        guard.stay(self.block/"missing/oom_score_adj")  # no reason to leave the way out unguarded
        main = (SRC/"gateway/link_guard.py").read_text("utf-8").split('if __name__ == "__main__":')[1]
        self.assertLess(main.index("stay()"), main.index("maintain("))


if __name__ == "__main__":
    unittest.main()
