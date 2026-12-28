"""The installation script of the workstation with mirrors that fail and an installation that was cut off.

The shipped script runs in bash up to the point where the desktop session is set up. All its folders are moved into a temporary
one, and apt, dpkg and the like are stand-ins that write down how they were called. Nothing is installed and nothing is fetched.
Windows has no bash, so there this file is skipped. Run it in Linux: python3 -B -m unittest test_install_apps"""
import os
from pathlib import Path
import re
import shutil
import subprocess
import tempfile
import unittest

ROOT = Path(__file__).resolve().parent
PLACES = ("/var/lib/cvm", "/var/log/cvm", "/dev/ttyS0", "/usr/share/keyrings", "/etc/apt", "/opt/cvm", "/proc/sys/net", "/run/cvm")
STANDS = {
    "apt-get": '''echo "apt $*" >>"$FAKE/calls"
case " $* " in *" -o APT::Status-Fd=3 "*) echo "dlstatus:1:12.5000:Retrieving file 1 of 8" >&3;; esac
case " $* " in *" update "*) kind=update;; *" --download-only "*) kind=fetch;; *" -f install "*) kind=fix;; *) kind=install;; esac
[ "$kind" != install ] && [ "$kind" != fetch ] || [ ! -e "$FAKE/cut" ] || exit 100
left=$(cat "$FAKE/bad-$kind" 2>/dev/null || echo 0)
[ "$left" -gt 0 ] || exit 0
echo $((left - 1)) >"$FAKE/bad-$kind"
[ ! -e "$FAKE/cuts" ] || touch "$FAKE/cut"
exit 100''',
    "dpkg": 'echo "dpkg $*" >>"$FAKE/calls"\ncase " $* " in *" --configure -a "*) rm -f "$FAKE/cut";; esac',
    "sleep": 'echo "sleep $1" >>"$FAKE/calls"',
    "getent": '''[ "$1" = ahostsv4 ] || exit 0
left=$(cat "$FAKE/bad-names" 2>/dev/null || echo 0)
[ "$left" -gt 0 ] || exit 0
echo $((left - 1)) >"$FAKE/bad-names"; exit 2''',
    "df": "echo 1B-blocks; echo 48000000000",
    "ip": "echo default via 172.29.252.1 dev cvmws0",
    "resolvectl": 'echo "Link 2 (cvmws0): 172.29.252.1"',
    "apt-cache": 'echo "  Candidate: 140.0~build1"',
    "debconf-set-selections": "cat >/dev/null",
    "systemctl": "exit 0",
    "python3": "exit 0",
    "dpkg-query": "printf 1.0",
    "dpkg-deb": "echo 1.0",
}


@unittest.skipIf(os.name == "nt" or not shutil.which("bash"), "needs bash")
class Install(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name).resolve()
        self.fake = self.root/"fake"
        self.fake.mkdir()
        for name, body in STANDS.items():
            (self.fake/name).write_text("#!/bin/sh\n" + body + "\n")
            (self.fake/name).chmod(0o755)
        text = next((ROOT/"src").rglob("workstation/install-apps.sh")).read_text("utf-8")
        head, mark, _ = text.partition("\nstage ws-session\n")
        self.assertTrue(mark)
        # The value of a kernel setting is read with cat, everything else is a file of the script.
        for place in PLACES:
            self.assertIn(place, head)
            head = head.replace(place, str(self.root) + place)
        for name in ("run", "var/lib", "var/log", "dev", "usr/share/keyrings", "etc/apt/sources.list.d", "etc/apt/preferences.d", "opt/cvm", "proc/sys/net/ipv6/conf/all"):
            (self.root/name).mkdir(parents=True)
        (self.root/"proc/sys/net/ipv6/conf/all/disable_ipv6").write_text("1\n")
        for name in ("mozilla.asc", "key.asc", "claude-desktop.deb"):
            (self.root/"opt/cvm"/name).touch()
        self.script = self.root/"install.sh"
        self.script.write_text(head + "\nstage ws-session\n", "utf-8")

    def run_it(self, **bad):
        for name, times in bad.items():
            (self.fake/("bad-" + name)).write_text(str(times))
        done = subprocess.run(["bash", str(self.script)], env={"PATH": str(self.fake) + ":/usr/bin:/bin", "FAKE": str(self.fake)}, stdin=subprocess.DEVNULL, timeout=60)
        calls = (self.fake/"calls").read_text().splitlines() if (self.fake/"calls").is_file() else []
        self.log = (self.root/"var/log/cvm-ws-install.log").read_text("utf-8")
        return done.returncode, (self.root/"var/lib/cvm-ws-stage").read_text().strip(), calls

    @staticmethod
    def kinds(calls):
        rows = []
        for row in calls:
            words = row.split()
            rows.append(words[0] + " " + words[1] if words[0] == "sleep" else "configure" if "--configure" in words else "update" if "update" in words else
                        "fetch" if "--download-only" in words else "fix" if "-f" in words else "install" if words[0] == "apt" else row)
        return rows

    def test_everything_works(self):
        code, stage, calls = self.run_it()
        self.assertEqual((0, "ws-session"), (code, stage), self.log)
        self.assertEqual(["configure", "fix", "update"] + ["fetch", "install"] * 3, self.kinds(calls))
        installs = [row for row in calls if " install " in row and "-f install" not in row]
        self.assertTrue(all("--no-install-recommends" in row for row in installs))
        self.assertIn(" firefox=140.0~build1", installs[2])
        self.assertTrue(all("--force-confold" in row for row in calls if not row.startswith("sleep")), calls)

    def test_apt_says_how_far_it_is(self):
        """Every call writes into the same file, and a new group of packages begins with none."""
        code, stage, calls = self.run_it()
        self.assertEqual(0, code, self.log)
        self.assertTrue(all("APT::Status-Fd=3" in row for row in calls if row.startswith("apt ")), calls)
        self.assertFalse((self.root/"run/cvm-ws-apt-status").exists())  # the next stage has begun
        text = self.script.read_text("utf-8")
        self.script.write_text(text.partition("\nstage ws-input\n")[0] + "\n", "utf-8")
        (self.fake/"calls").unlink()
        self.run_it()
        self.assertEqual(["dlstatus:1:12.5000:Retrieving file 1 of 8"]*2, (self.root/"run/cvm-ws-apt-status").read_text().splitlines())

    def test_a_mirror_that_fails_is_asked_again(self):
        code, stage, calls = self.run_it(update=3, fetch=2, names=2)
        self.assertEqual((0, "ws-session"), (code, stage), self.log)
        kinds = self.kinds(calls)
        self.assertEqual(["sleep 10", "sleep 20"], kinds[:2])  # the name of the mirror
        self.assertEqual(["update", "sleep 10", "update", "sleep 20", "update", "sleep 40", "update"], kinds[4:11])
        self.assertEqual(["fetch", "sleep 10", "fetch", "sleep 20", "fetch", "install"], kinds[11:17])

    def test_an_installation_that_was_cut_off_is_finished_first(self):
        """Seen on a real PC: every further run ended at the desktop packages with 100."""
        (self.fake/"cut").touch()
        code, stage, calls = self.run_it()
        self.assertEqual((0, "ws-session"), (code, stage), self.log)
        self.assertEqual("configure", self.kinds(calls)[0])

    def test_an_installation_cut_off_now_is_repaired_too(self):
        (self.fake/"cuts").touch()
        code, stage, calls = self.run_it(install=1)
        self.assertEqual((0, "ws-session"), (code, stage), self.log)
        kinds = self.kinds(calls)
        at = kinds.index("install")
        self.assertEqual(["install", "configure", "fix", "sleep 10", "install"], kinds[at:at + 5])

    def test_it_ends_and_says_where(self):
        for bad, phase, tries in (("update", "ws-apt", 8), ("fetch", "ws-desktop", 8), ("install", "ws-desktop", 3), ("fix", "ws-apt", 6)):
            with self.subTest(bad=bad):
                for left in list(self.fake.glob("bad-*")) + [self.fake/"calls"]:
                    left.unlink(missing_ok=True)
                code, stage, calls = self.run_it(**{bad: 99})
                self.assertEqual(100, code)
                self.assertRegex(stage, r"\AFAILED-%s-line-\d+-rc-100\Z" % phase)
                self.assertEqual(tries, sum(row == bad for row in self.kinds(calls)))
                pauses = [int(row.split()[1]) for row in calls if row.startswith("sleep ")]
                self.assertLessEqual(max(pauses), 60)
                self.assertLess(sum(pauses), 400)

    def test_pictures_and_the_keyring_come_along(self):
        """Seen on a real PC: a black desktop without icons, and Claude that could not keep its sign-in. Both only recommended, so apt left them out."""
        code, stage, calls = self.run_it()
        self.assertEqual(0, code, self.log)
        desk, word, claude = [row.split() for row in calls if " install " in row and "-f install" not in row and "--download-only" not in row]
        self.assertLessEqual({"librsvg2-common", "dbus-user-session"}, set(desk))
        self.assertLessEqual({"gnome-keyring", "libpam-gnome-keyring", "xrdp"}, set(word))

    def test_the_login_opens_the_keyring(self):
        """The lines go into the file as Ubuntu ships it. A second run, or a file of the owner that has them already, changes nothing."""
        text = next((ROOT/"src").rglob("workstation/install-apps.sh")).read_text("utf-8")
        steps = "set -Eeuo pipefail\ntrap 'echo TRAP' ERR\nadduser xrdp ssl-cert\n" + text.partition("\nadduser xrdp ssl-cert\n")[2].partition("systemctl unmask xrdp.service")[0]
        file = self.root/"etc/pam.d/xrdp-sesman"
        file.parent.mkdir()
        self.assertIn("/etc/pam.d/xrdp-sesman", steps)
        for name, body in (("adduser", "exit 0"), ("systemctl", 'echo "systemctl $*" >>"$FAKE/calls"; exit 1')):
            (self.fake/name).write_text("#!/bin/sh\n" + body + "\n")
            (self.fake/name).chmod(0o755)

        def go():
            done = subprocess.run(["bash", "-c", steps.replace("/etc/pam.d/", str(file.parent) + "/")], env={"PATH": str(self.fake) + ":/usr/bin:/bin", "FAKE": str(self.fake)}, capture_output=True, text=True, timeout=20)
            self.assertEqual((0, ""), (done.returncode, done.stderr))
            return done.stdout, file.read_text().splitlines()
        file.write_text("#%PAM-1.0\nauth required pam_env.so readenv=1\nauth required pam_env.so readenv=1 envfile=/etc/default/locale\n@include common-auth\n@include common-account\n@include common-session\n@include common-password\n")
        for _ in range(2):
            said, rows = go()
            self.assertEqual("", said)
            self.assertEqual(["@include common-auth", "-auth optional pam_gnome_keyring.so", "@include common-account", "@include common-session", "-session optional pam_gnome_keyring.so auto_start", "@include common-password"], rows[3:])
        self.assertIn("systemctl --global enable gnome-keyring-daemon.socket", (self.fake/"calls").read_text())
        # Another layout stays as it is, and the installation goes on.
        file.write_text("auth include other\n")
        said, rows = go()
        self.assertEqual(("the keyring does not open with the login\n", ["auth include other"]), (said, rows))

    def test_the_host_can_read_the_failure(self):
        known = {}
        exec(next((ROOT/"src").rglob("bootstrap_stages.py")).read_text("utf-8"), known)
        phases = re.findall(r"(?m)^stage (ws-[a-z]+)$", next((ROOT/"src").rglob("workstation/install-apps.sh")).read_text("utf-8"))
        self.assertLess(5, len(phases))
        for phase in phases:
            for line in (phase, "FAILED-%s-line-120-rc-100" % phase):
                self.assertEqual([line], known["STAGE"].findall("CVMBOOT stage=" + line)[:1], line)


if __name__ == "__main__":
    unittest.main()
