"""The desktop packages that come on the disc: all there, one missing, one damaged, one out of date. It always ends well, and
nothing is installed that the signed lists do not name.

Real.test_* runs the shipped script with the real apt, dpkg and signature check, in a folder of its own, against a small signed
archive on this machine that writes down what was asked for. It needs Ubuntu: python3 -B -m unittest test_first_packages
Sort.test_* looks at the program that compares the files and runs everywhere."""
import contextlib
import functools
import gzip
import hashlib
import http.server
import importlib.util
import io
import json
import os
from pathlib import Path
import re
import shutil
import subprocess
import tempfile
import threading
import unittest

ROOT = Path(__file__).resolve().parent
STATION = next((ROOT/"src").rglob("workstation/work.py")).parent
NEEDS = ("bash", "apt-get", "apt-cache", "dpkg", "dpkg-deb", "gpg", "unshare")


def program():
    spec = importlib.util.spec_from_file_location("first_packages", STATION/"first_packages.py")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def ready():
    return os.name != "nt" and all(map(shutil.which, NEEDS)) and subprocess.run(["unshare", "-r", "true"], capture_output=True).returncode == 0


def wanted():
    """What the shipped script asks apt for."""
    text = (STATION/"install-apps.sh").read_text("utf-8")
    names = [name for row in re.findall(r"(?m)^add ([a-z].*)$", text) for name in row.split() if not name.startswith('"')]
    return names + ["firefox"]


class Sort(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.stock, self.ready = Path(temp.name, "stock"), Path(temp.name, "ready")
        self.stock.mkdir()
        self.ready.mkdir()
        self.program = program()

    @staticmethod
    def row(name, version, data, arch="amd64"):
        return f"Package: {name}\nVersion: {version}\nArchitecture: {arch}\nSize: {len(data)}\nSHA256: {hashlib.sha256(data).hexdigest()}\nDescription: x\n more: y\n\n"

    def sort(self, text):
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            self.count = self.program.sort(self.stock, self.ready, self.program.listed(text))
        self.said = out.getvalue()
        return {p.name: p.read_bytes() for p in self.ready.iterdir()}

    def test_the_name_is_the_one_apt_looks_for(self):
        """The name on the disc does not matter. Seen in the folder of a real installation: a colon becomes %3a, plus and tilde stay."""
        (self.stock/"a.deb").write_bytes(b"one")
        (self.stock/"b.deb").write_bytes(b"two")
        self.assertEqual({"fonts-noto-cjk_1%3a20230817+repack1-3_all.deb": b"one", "firefox_162.0.2~build1_amd64.deb": b"two"},
                         self.sort(self.row("fonts-noto-cjk", "1:20230817+repack1-3", b"one", "all") + self.row("firefox", "162.0.2~build1", b"two")))
        self.assertEqual((2, 2), self.count)
        self.assertFalse(self.stock.exists())

    def test_only_the_listed_bytes_pass(self):
        (self.stock/"same-size_1_amd64.deb").write_bytes(b"0002")
        (self.stock/"cut_1_amd64.deb").write_bytes(b"00")
        (self.stock/"unknown_1_amd64.deb").write_bytes(b"what")
        (self.stock/"good_1_amd64.deb").write_bytes(b"good")
        (self.stock/"folder").mkdir()
        self.assertEqual({"good_1_amd64.deb": b"good"}, self.sort("".join(self.row(n, "1", d) for n, d in (("same-size", b"0001"), ("cut", b"0001x"), ("good", b"good")))))
        self.assertEqual((1, 5), self.count)
        self.assertEqual(4, self.said.count("loaded instead"))
        self.assertFalse(self.stock.exists())

    @unittest.skipIf(os.name == "nt", "links need a right on Windows")
    def test_a_link_is_not_followed(self):
        (self.ready.parent/"outside").write_bytes(b"good")
        (self.stock/"good_1_amd64.deb").symlink_to(self.ready.parent/"outside")
        self.assertEqual({}, self.sort(self.row("good", "1", b"good")))
        self.assertTrue((self.ready.parent/"outside").is_file())

    def test_what_an_earlier_run_left_is_compared_again(self):
        (self.ready/"good_1_amd64.deb").write_bytes(b"g00d")
        (self.ready/"other_1_amd64.deb").write_bytes(b"other")
        (self.ready/"of-the-owner_7_amd64.deb").write_bytes(b"not ours to judge")
        self.assertEqual({"other_1_amd64.deb", "of-the-owner_7_amd64.deb"}, set(self.sort(self.row("good", "1", b"good") + self.row("other", "1", b"other"))))
        self.assertEqual((0, 0), self.count)

    def test_lists_without_a_digest_name_nothing(self):
        self.assertEqual({}, self.program.listed("Package: a\nVersion: 1\nArchitecture: all\n\nPackage: b\nVersion: 1\nArchitecture: all\nSHA256: 12\n\n\n"))

    def test_the_disc_brings_what_the_script_asks_for(self):
        listed = {row.split("\t")[0]: row.split("\t") for row in (ROOT/"ws-packages.txt").read_text("utf-8").splitlines() if row and not row.startswith("#")}
        self.assertGreater(len(listed), 400)
        self.assertEqual([], sorted(set(wanted()) - set(listed)))
        self.assertTrue(listed["firefox"][5].startswith("https://packages.mozilla.org/apt/"))
        self.assertEqual({"firefox"}, {name for name, row in listed.items() if "ubuntu.com/ubuntu/pool/" not in row[5]})


class Archive(http.server.SimpleHTTPRequestHandler):
    protocol_version = "HTTP/1.1"
    asked = []

    def do_GET(self):
        self.asked.append(self.path)
        super().do_GET()

    def log_message(self, *args):
        pass


@unittest.skipUnless(ready(), "needs apt, dpkg and gpg of Ubuntu")
class Real(unittest.TestCase):
    PLACES = ("/var/lib/cvm", "/var/log/cvm", "/var/cache/cvm", "/dev/ttyS0", "/usr/share/keyrings", "/etc/apt", "/opt/cvm", "/proc/sys/net", "/run/cvm")
    STANDS = {"sleep": "exit 0", "getent": "exit 0", "df": "echo 1B-blocks; echo 48000000000", "ip": "echo default via 172.29.252.1 dev cvmws0",
              "resolvectl": 'echo "Link 2 (cvmws0): 172.29.252.1"', "debconf-set-selections": "cat >/dev/null", "systemctl": "exit 0",
              "dpkg": 'exec /usr/bin/dpkg --root="$BASE" --force-unsafe-io "$@"', "dpkg-query": 'exec /usr/bin/dpkg-query --admindir="$BASE/var/lib/dpkg" "$@"'}

    @classmethod
    def setUpClass(cls):
        # dpkg waits for the disk after every file, so this is kept in memory where that is possible.
        temp = tempfile.TemporaryDirectory(prefix="cvm-", dir="/dev/shm" if os.access("/dev/shm", os.W_OK) else None)
        cls.addClassCleanup(temp.cleanup)
        cls.top = Path(temp.name).resolve()
        cls.web, cls.home = cls.top/"web", cls.top/"gpg"
        cls.home.mkdir(mode=0o700)
        cls.gpg("--quick-gen-key", "archive", "ed25519", "sign", "never")
        cls.gpg("--quick-gen-key", "stranger", "ed25519", "sign", "never")
        cls.addClassCleanup(subprocess.run, ["gpgconf", "--homedir", str(cls.home), "--kill", "all"], capture_output=True)
        (cls.top/"key.asc").write_bytes(cls.gpg("--armor", "--export", "archive"))
        names = wanted()
        cls.needed = names + ["helper-of-cinnamon", "helper-of-claude"]
        cls.debs = {}
        for name in cls.needed:
            cls.debs[name] = cls.deb(name, "2:1.0+x~1", {"cinnamon": "helper-of-cinnamon"}.get(name))
        cls.debs["firefox"] = cls.deb("firefox", "162.0~build1")
        cls.old = {name: cls.deb(name, "2:0.9") for name in ("nemo", "firefox")}
        cls.claude = cls.deb("claude-desktop", "1.0", "helper-of-claude")
        half = len(names)//2
        snap = cls.deb("firefox", "1:1snap1-0ubuntu5", text="snap")
        cls.archive("ubuntu", "noble", main=[cls.debs[n] for n in names[:half] if n != "firefox"] + [cls.old["nemo"], snap], universe=[cls.debs[n] for n in names[half:] if n != "firefox"])
        cls.archive("ubuntu", "noble-updates", main=[cls.debs["helper-of-cinnamon"]], universe=[cls.debs["helper-of-claude"]])
        cls.archive("security", "noble-security", main=[], universe=[])
        cls.archive("mozilla", "mozilla", main=[cls.debs["firefox"]])
        server = http.server.ThreadingHTTPServer(("127.0.0.1", 0), functools.partial(Archive, directory=str(cls.web)))
        threading.Thread(target=server.serve_forever, daemon=True).start()
        cls.addClassCleanup(server.server_close)
        cls.addClassCleanup(server.shutdown)
        cls.port = server.server_address[1]

    @classmethod
    def gpg(cls, *args, data=None):
        return subprocess.run(["gpg", "--homedir", str(cls.home), "--batch", "--yes", "--passphrase", "", "--pinentry-mode", "loopback", *args], input=data, check=True, capture_output=True).stdout

    @classmethod
    def deb(cls, name, version, depends=None, text="official"):
        """A real package with one file in it."""
        tree = cls.top/"trees"/f"{name}-{len(list(cls.top.glob('trees/*')))}"
        (tree/"DEBIAN").mkdir(parents=True)
        (tree/"usr/share/cvm").mkdir(parents=True)
        (tree/"usr/share/cvm"/name).write_text(f"{text} {version}\n")
        (tree/"DEBIAN/control").write_text(f"Package: {name}\nVersion: {version}\nArchitecture: all\nMaintainer: test\nDescription: test\n" + (f"Depends: {depends}\n" if depends else ""))
        file = tree.with_suffix(".deb")
        subprocess.run(["dpkg-deb", "--root-owner-group", "-Znone", "-b", str(tree), str(file)], check=True, capture_output=True)
        return file

    @classmethod
    def archive(cls, place, suite, signer="archive", **parts):
        folder = cls.web/place/"dists"/suite
        for part in ("main", "universe", "restricted", "multiverse") if place != "mozilla" else ("main",):
            rows = []
            for file in parts.get(part, []):
                name = "pool/" + file.name
                (cls.web/place/"pool").mkdir(parents=True, exist_ok=True)
                shutil.copyfile(file, cls.web/place/name)
                control = subprocess.run(["dpkg-deb", "-f", str(file)], check=True, capture_output=True, text=True).stdout
                rows.append(control + f"Filename: {name}\nSize: {file.stat().st_size}\nSHA256: {hashlib.sha256(file.read_bytes()).hexdigest()}\n")
            # apt does not ask for an empty list, so the parts that are not needed have something in them too.
            rows = rows or [f"Package: unused-{part}\nVersion: 1\nArchitecture: all\nFilename: pool/unused\nSize: 1\nSHA256: {'0' * 64}\n"]
            for kind, text in (("binary-amd64/Packages", "\n".join(rows)), ("i18n/Translation-en", "Package: x\nDescription-md5: 0\nDescription-en: x\n"), ("cnf/Commands-amd64", "suite: x\n")):
                path = folder/part/kind
                path.parent.mkdir(parents=True, exist_ok=True)
                path.write_text(text)
                path.with_name(path.name + ".gz").write_bytes(gzip.compress(text.encode()))
        files = sorted(p for p in folder.rglob("*") if p.is_file() and p.parent != folder)
        text = f"Origin: test\nSuite: {suite}\nCodename: {suite}\nDate: Fri, 25 Dec 2026 05:30:12 UTC\nArchitectures: amd64\nComponents: main universe restricted multiverse\nAcquire-By-Hash: no\nSHA256:\n"
        text += "".join(f" {hashlib.sha256(p.read_bytes()).hexdigest()} {p.stat().st_size} {p.relative_to(folder).as_posix()}\n" for p in files)
        (folder/"InRelease").write_bytes(cls.gpg("--local-user", signer, "--clearsign", data=text.encode()))

    def setUp(self):
        temp = tempfile.TemporaryDirectory(dir=self.top)
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        for name in ("run", "tmp", "dev", "fake", "opt/cvm", "usr/share/keyrings", "etc/apt/apt.conf.d", "etc/apt/preferences.d", "etc/apt/sources.list.d", "var/log/apt", "var/lib/apt/lists/partial",
                     "var/lib/dpkg/updates", "var/lib/dpkg/info", "var/cache/apt/archives/partial", "proc/sys/net/ipv6/conf/all", "disc/packages"):
            (self.root/name).mkdir(parents=True)
        (self.root/"proc/sys/net/ipv6/conf/all/disable_ipv6").write_text("1\n")
        (self.root/"var/lib/dpkg/status").touch()
        for name, body in self.STANDS.items():
            (self.root/"fake"/name).write_text("#!/bin/sh\n" + body + "\n")
            (self.root/"fake"/name).chmod(0o755)
        (self.root/"apt.conf").write_text(f'Dir "{self.root}/";\nDir::State::status "{self.root}/var/lib/dpkg/status";\nDir::Bin::methods "/usr/lib/apt/methods/";\nDir::Bin::dpkg "{self.root}/fake/dpkg";\n'
                                          'APT::Sandbox::User "root";\nAPT::Architecture "amd64";\nAPT::Architectures { "amd64"; };\nAcquire::Languages { "en"; "none"; };\nAcquire::http::Proxy "DIRECT";\n'
                                          'Acquire::IndexTargets::deb::CNF { MetaKey "$(COMPONENT)/cnf/Commands-$(NATIVE_ARCHITECTURE)"; ShortDescription "c"; Description "c"; };\n')
        ubuntu, mozilla = f"http://127.0.0.1:{self.port}", f"http://localhost:{self.port}/mozilla"
        for name in ("mozilla.asc", "key.asc", "ubuntu.asc"):
            shutil.copyfile(self.top/"key.asc", self.root/"opt/cvm"/name)
        # The file as cloud-init writes it on the first start.
        (self.root/"etc/apt/sources.list.d/ubuntu.sources").write_text("## Note\n" + "\n".join(
            f"Types: deb\nURIs: {ubuntu}/{place}\nSuites: {suites}\nComponents: main universe restricted multiverse\nSigned-By: {self.root}/opt/cvm/ubuntu.asc\n"
            for place, suites in (("ubuntu", "noble noble-updates noble-backports"), ("security", "noble-security"))))
        shutil.copyfile(self.claude, self.root/"opt/cvm/claude-desktop.deb")
        (self.root/"opt/cvm/verified.json").write_text(json.dumps(dict(sha256=hashlib.sha256(self.claude.read_bytes()).hexdigest())))
        head, mark, _ = (STATION/"install-apps.sh").read_text("utf-8").partition("\nstage ws-session\n")
        text = (STATION/"first_packages.py").read_text("utf-8")
        for place in self.PLACES:
            self.assertIn(place, head)
            head = head.replace(place, str(self.root) + place)
        for old, new in (("https://packages.mozilla.org/apt", mozilla), ("origin packages.mozilla.org", "origin localhost")):
            self.assertIn(old, head)
            head = head.replace(old, new)
        self.assertEqual(3, text.count('Path("/var/'))
        text = text.replace('Path("/var/', f'Path("{self.root}/var/')
        (self.root/"opt/cvm/first_packages.py").write_text(text, "utf-8")
        (self.root/"install.sh").write_text(head + "\nstage ws-session\n", "utf-8")
        self.stock = {name: file for name, file in self.debs.items()}

    def disc(self):
        """The lines of bootstrap.sh that take the packages from the disc."""
        for name, file in self.stock.items():
            shutil.copyfile(file, self.root/"disc/packages"/f"{name}.deb")
        lines = re.search(r"(?ms)^rm -rf /var/cache/cvm-packages\n.*?(?=^install -d /etc)", (STATION/"bootstrap.sh").read_text("utf-8"))[0]
        subprocess.run(["bash", "-Eeuo", "pipefail", "-c", lines.replace("/var/cache", f"{self.root}/var/cache")], cwd=self.root/"disc", check=True, stderr=subprocess.DEVNULL)

    def run_it(self):
        Archive.asked.clear()
        (self.root/"var/log/cvm-ws-install.log").unlink(missing_ok=True)
        env = {"PATH": f"{self.root}/fake:/usr/sbin:/usr/bin:/sbin:/bin", "BASE": str(self.root), "APT_CONFIG": str(self.root/"apt.conf"), "TMPDIR": str(self.root/"tmp"), "HOME": str(self.root/"tmp")}
        done = subprocess.run(["unshare", "-r", "bash", str(self.root/"install.sh")], env=env, stdin=subprocess.DEVNULL, timeout=120)
        self.log = (self.root/"var/log/cvm-ws-install.log").read_text("utf-8", "replace")
        self.loaded = sorted(path.split("/")[-1].rpartition("-")[0] for path in Archive.asked if "/pool/" in path)
        count = self.root/"var/lib/cvm-ws-packages"
        self.count = json.loads(count.read_text()) if count.is_file() else None
        return done.returncode, (self.root/"var/lib/cvm-ws-stage").read_text().strip()

    def installed(self):
        return {p.name: p.read_text().strip() for p in (self.root/"usr/share/cvm").glob("*")}

    def complete(self):
        self.assertEqual((0, "ws-session"), self.run_it(), self.log[-3000:])
        right = {name: "official 2:1.0+x~1" for name in self.needed} | {"firefox": "official 162.0~build1", "claude-desktop": "official 1.0"}
        self.assertEqual(right, self.installed())
        self.assertFalse((self.root/"var/cache/cvm-packages").exists())

    def test_all_there(self):
        self.disc()
        self.complete()
        self.assertEqual([], self.loaded)
        self.assertEqual(dict(ready=len(self.debs), of=len(self.debs)), self.count)

    def test_one_missing(self):
        del self.stock["nemo"]
        self.disc()
        self.complete()
        self.assertEqual(["nemo"], self.loaded)

    def test_one_damaged(self):
        for how, change in (("one byte", lambda d: d[:-9] + bytes([d[-9] ^ 1]) + d[-8:]), ("cut off", lambda d: d[:-100]), ("empty", lambda d: b"")):
            with self.subTest(how=how):
                self.setUp()
                bad = self.root/"bad.deb"
                bad.write_bytes(change(self.debs["fonts-noto-cjk"].read_bytes()))
                self.stock["fonts-noto-cjk"] = bad
                self.disc()
                self.complete()
                self.assertEqual(["fonts-noto-cjk"], self.loaded)
                self.assertEqual(dict(ready=len(self.debs) - 1, of=len(self.debs)), self.count)

    def test_one_out_of_date(self):
        self.stock.update(self.old)
        self.disc()
        self.complete()
        self.assertEqual(["firefox", "nemo"], self.loaded)

    def forged(self):
        """A whole and installable package of the same name, version and size, with something else in it."""
        file = self.deb("nemo", "2:1.0+x~1", text="0fficial")
        self.assertEqual(self.debs["nemo"].stat().st_size, file.stat().st_size)
        self.assertNotEqual(self.debs["nemo"].read_bytes(), file.read_bytes())
        return file

    def test_a_forged_one_is_not_installed(self):
        self.stock["nemo"] = self.forged()
        self.disc()
        self.complete()
        self.assertEqual(["nemo"], self.loaded)

    def test_apt_alone_would_install_it(self):
        """Why the files are compared at all. If this ever fails, apt has begun to compare them itself."""
        shutil.copyfile(self.forged(), self.root/"var/cache/apt/archives/nemo_2%3a1.0+x~1_all.deb")
        text = (self.root/"install.sh").read_text("utf-8")
        self.assertEqual(1, text.count("python3 -I -B "))
        (self.root/"install.sh").write_text(re.sub(r"(?m)^python3 -I -B .*$", ":", text), "utf-8")
        self.assertEqual(0, self.run_it()[0], self.log[-2000:])
        self.assertEqual("0fficial 2:1.0+x~1", self.installed()["nemo"])
        self.assertNotIn("nemo", self.loaded)

    def test_a_forged_one_in_the_folder_of_apt(self):
        """Left there by whatever was cut off."""
        shutil.copyfile(self.forged(), self.root/"var/cache/apt/archives/nemo_2%3a1.0+x~1_all.deb")
        self.complete()
        self.assertIn("nemo", self.loaded)

    def test_nothing_on_the_disc(self):
        """As before: everything is loaded. An older disc has no such folder at all."""
        shutil.rmtree(self.root/"disc/packages")
        self.stock = {}
        self.disc()
        self.complete()
        self.assertEqual(sorted(self.debs), self.loaded)
        self.assertIsNone(self.count)

    def test_the_comparison_itself_fails(self):
        self.disc()
        (self.root/"opt/cvm/first_packages.py").write_text("raise SystemExit(3)\n")
        self.complete()
        self.assertEqual(sorted(self.debs), self.loaded)

    def test_cut_off_and_started_again(self):
        self.disc()
        text = (self.root/"install.sh").read_text("utf-8")
        (self.root/"install.sh").write_text(text.partition("\nstage ws-input\n")[0] + "\nexit 9\n", "utf-8")
        self.assertEqual(9, self.run_it()[0])
        self.assertEqual([], self.loaded)
        (self.root/"install.sh").write_text(text, "utf-8")
        self.complete()
        self.assertEqual([], self.loaded)
        self.assertEqual(dict(ready=len(self.debs), of=len(self.debs)), self.count)

    def test_lists_of_a_stranger(self):
        """Without a good signature nothing of the disc reaches apt, and nothing is installed."""
        kept = (self.web/"ubuntu/dists/noble/InRelease").read_bytes()
        self.addCleanup((self.web/"ubuntu/dists/noble/InRelease").write_bytes, kept)
        text = kept.split(b"\n\n", 1)[1].split(b"-----BEGIN PGP SIGNATURE")[0]
        (self.web/"ubuntu/dists/noble/InRelease").write_bytes(self.gpg("--local-user", "stranger", "--clearsign", data=text))
        self.disc()
        code, stage = self.run_it()
        self.assertNotEqual(0, code)
        self.assertRegex(stage, r"\AFAILED-ws-apt-line-\d+-rc-100\Z")
        self.assertEqual(({}, [], []), (self.installed(), self.loaded, list((self.root/"var/cache/apt/archives").glob("*.deb"))))

    def test_the_first_lists_are_short(self):
        self.disc()
        self.complete()
        lists = [path for path in Archive.asked if "/dists/" in path and not path.endswith("InRelease")]
        self.assertTrue(lists)
        self.assertEqual([], [path for path in lists if not re.search(r"/(main|universe)/binary-amd64/Packages", path)])
        self.assertFalse([path for path in Archive.asked if "backports" in path])
        # The settings of the computer are what they were, so the daily update loads everything again.
        self.assertEqual(2, (self.root/"etc/apt/sources.list.d/ubuntu.sources").read_text().count("Components: main universe restricted multiverse\n"))

    def test_another_layout_of_the_sources(self):
        path = self.root/"etc/apt/sources.list.d/ubuntu.sources"
        path.write_text(path.read_text().replace("noble noble-updates noble-backports", "noble noble-updates").replace("main universe restricted multiverse", "universe main restricted"))
        self.disc()
        self.complete()
        self.assertTrue([path for path in Archive.asked if "/restricted/" in path])


if __name__ == "__main__":
    unittest.main()
