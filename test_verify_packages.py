"""Does verify_packages.py keep quiet about what is right, and does it still find what is wrong?

The files on the computer are written by the real src/configure.py. Only the compiler and the packages of the toolkit are stand-ins,
so nothing is installed. For every false alarm of 1.4.1 there is the harmless case and the case that has to be found."""
import contextlib
import hashlib
import io
import os
import re
from pathlib import Path
import runpy
import subprocess
import sys
import tempfile
import types
import unittest
from unittest import mock
import zipfile

ROOT = Path(__file__).resolve().parent
sys.path.insert(0, str(ROOT))
import verify_packages as v

NAMES = [n for n in (ROOT/"sources.txt").read_text("utf-8").splitlines() if n]
PRODUCT = [n for n in NAMES if n not in v.INSTALLER]
WHERE = v.parts(PRODUCT)


def committed(name):
    return (ROOT/"src"/name).read_bytes()


def set_up(root):
    """An installed folder: the source files, then the real configure.py with a stand-in for the compiler."""
    for name in PRODUCT:
        (root/name).parent.mkdir(parents=True, exist_ok=True)
        (root/name).write_bytes(committed(name))
    home, files = root/WHERE["h"], root/WHERE["f"]
    python = home/"tools/setup-python/python.exe"
    python.parent.mkdir(parents=True)
    for name in ("python.exe", "pythonw.exe", "vcruntime140.dll", "vcruntime140_1.dll"):
        python.with_name(name).write_bytes(b"stand-in " + name.encode())
    for name in ("tmp", "state", "logs"):
        (home/name).mkdir()

    def made(path):
        path.write_bytes(b"MZ compiled " + path.name.encode())

    def build():
        (files/"dev/jobs/one").mkdir(parents=True)
        made(files/"dev/jobs/one/ClaudeVM.exe")
        return dict(build_id="one")

    def viewer(path):
        for name in ("ClaudeView.exe", "ClipboardRecovery.exe"):
            made(files/"view"/name)
        for name in ("Desktop.cs", "Bridge.cs"):
            (files/"view"/name).write_text("generated", "utf-8")
        (home/"app/ViewWorker.ps1").write_text(v.sha(files/"view/ClaudeView.exe").upper(), "utf-8-sig")

    bench = types.ModuleType("workbench")
    bench.NAMES = ("Bridge.cs", "Worker.ps1")
    bench.FX, bench.build, bench.task = files, build, lambda action: dict(changed=[])
    bench.compile_exe = lambda folder, name, args: made(folder/name)
    others = {n: types.ModuleType(n) for n in ("lxml", "lxml.etree", "PIL", "PIL.Image", "pypdf", "files", "simple_route", "psutil", "dissect", "dissect.hypervisor", "dissect.hypervisor.disk", "dissect.hypervisor.disk.qcow2")}
    quiet = {k: os.environ.get(k) for k in ("TMP", "TEMP", "LOCALAPPDATA", "APPDATA")}
    with mock.patch.dict(sys.modules, dict(others, workbench=bench)), mock.patch.object(sys, "executable", str(python)), mock.patch.object(sys, "path", list(sys.path)), \
            mock.patch.object(subprocess, "run", lambda *a, **k: made(home/"app/Files.dll")), mock.patch.object(subprocess, "CREATE_NO_WINDOW", 0, create=True), \
            mock.patch.dict(os.environ), contextlib.redirect_stdout(io.StringIO()):
        setup = runpy.run_path(str(root/"configure.py"))["setup"]
        with mock.patch.object(runpy, "run_path", viewer):
            setup()
    assert {k: os.environ.get(k) for k in quiet} == quiet
    return root


class Folder(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.home = Path(cls.enterClassContext(tempfile.TemporaryDirectory(ignore_cleanup_errors=True))).resolve()/"安装 甲"
        set_up(cls.home)

    def changed(self, name, data):
        path = self.home/name
        before = path.read_bytes()
        path.write_bytes(data(before))
        self.addCleanup(path.write_bytes, before)

    def wrong(self):
        return v.compare(self.home, PRODUCT, committed)[2]

    def name(self, short):
        found, = [n for n in PRODUCT if n.endswith("/" + short)]
        return found


class Installed(Folder):
    def test_a_right_installation(self):
        same, made, wrong = v.compare(self.home, PRODUCT, committed)
        self.assertEqual([], wrong)
        self.assertEqual(len(PRODUCT), len(same) + len(made))
        # Exactly the files that differ from the commit are explained, not a single one is left out.
        self.assertEqual(sorted(n for n in PRODUCT if (self.home/n).read_bytes() != committed(n)), sorted(n for n in made if (self.home/n).read_bytes() != committed(n)))
        self.assertGreater(len(made), 10)
        for name in v.DIGESTS:
            self.assertIn(name.format(**WHERE), made)
        print(f"NOTE installed files: {len(same)} as committed, {len(made)} filled in, 0 unexplained")

    def test_a_changed_file_is_found(self):
        for short, change in {"relay.py": lambda d: d + b"\n", "access.py": lambda d: d.replace(b"return", b"retrun", 1), "gateway/filter.nft": lambda d: d.replace(b"drop", b"accept", 1),
                              "app/Worker.ps1": lambda d: d + b"\r\n# one more line", "quick/Bridge.cs": lambda d: d.replace(b"static", b"public", 1), "host/pipe.py": lambda d: d[:-1]}.items():
            with self.subTest(short):
                name = self.name(short)
                path = self.home/name
                before = path.read_bytes()
                self.assertNotEqual(before, change(before))
                path.write_bytes(change(before))
                try:
                    self.assertIn(name, self.wrong())
                finally:
                    path.write_bytes(before)
        self.assertEqual([], self.wrong())

    def test_another_folder_in_a_filled_in_file(self):
        name = next(n for n in v.compare(self.home, PRODUCT, committed)[1] if str(self.home).encode() in (self.home/n).read_bytes())
        self.changed(name, lambda d: d.replace(str(self.home).encode(), str(self.home.with_name("安装 乙")).encode(), 1))
        self.assertEqual([name], self.wrong())

    def test_a_program_that_is_not_the_expected_one(self):
        self.changed(WHERE["f"] + "/review/ReviewWindow.exe", lambda d: d + b"other")
        self.assertEqual([self.name("review_local.py")], self.wrong())

    def test_an_open_placeholder_and_a_missing_file(self):
        self.changed(self.name("copy_desk.py"), lambda d: committed(self.name("copy_desk.py")))
        self.assertEqual([self.name("copy_desk.py")], self.wrong())
        path = self.home/self.name("records.py")
        kept = path.read_bytes()
        path.unlink()
        self.addCleanup(path.write_bytes, kept)
        self.assertEqual(sorted([self.name("copy_desk.py"), self.name("records.py")]), sorted(self.wrong()))


class Report(Folder):
    """The whole report, about a repository and an update file made for this test."""
    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.repo, cls.box = cls.home.with_name("源码"), cls.home.with_name("更新包")
        cls.box.mkdir()
        for name in NAMES:
            (cls.repo/"src"/name).parent.mkdir(parents=True, exist_ok=True)
            (cls.repo/"src"/name).write_bytes(committed(name))
        (cls.repo/"sources.txt").write_bytes((ROOT/"sources.txt").read_bytes())
        (cls.repo/"docs").mkdir()
        (cls.repo/"docs/1-问题与回归测试清单.csv").write_text("编号,源码文件,在完整安装包里,在更新包里\n1,relay.py、Update.cs,是,是\n2,没有的.py,否,否\n", "utf-8-sig")
        update = cls.repo/"src/Update.cs"
        now = update.read_text("utf-8")
        cls.old = "项目工具授权"  # the former name of an entry. The file name with this text stays
        both = now + (cls.repo/"src/Wizard.cs").read_text("utf-8-sig")
        assert cls.old + ".lnk" in both and f'"{cls.old}"' not in both
        update.write_text(now + f'\n// "{cls.old}"\nclass Former{{string a="{cls.old}",b="这一句后来删掉了";}}\n', "utf-8", newline="")
        cls.git("init", "-q")
        cls.git("add", "-A")
        cls.before = cls.commit()
        update.write_text(now, "utf-8", newline="")
        cls.git("add", "-A")
        cls.commit()
        texts = {n: v.literals(committed(n).decode("utf-8-sig")) for n in v.INSTALLER}
        cls.program = b"MZ" + b"".join(b"\1" + t.encode("utf-16-le") for t in sorted(set().union(*texts.values())))

    @classmethod
    def git(cls, *args):
        return subprocess.run(["git", "-C", str(cls.repo), "-c", "core.autocrlf=false", "-c", "user.name=test", "-c", "user.email=test@example.invalid", "-c", "commit.gpgsign=false", *args],
                              env=os.environ.copy(), check=True, capture_output=True).stdout.decode()

    @classmethod
    def commit(cls):
        cls.git("commit", "-q", "-m", "one")
        return cls.git("rev-parse", "HEAD").strip()

    def update(self, more=b"", files=None):
        exe = self.box/"Fixture-Update.exe"
        exe.write_bytes(self.program + more)
        with zipfile.ZipFile(exe, "a", zipfile.ZIP_STORED) as z:
            for name in PRODUCT:
                z.writestr(name, (files or {}).get(name, committed(name)))
        (self.box/"SHA256.txt").write_text(hashlib.sha256(exe.read_bytes()).hexdigest() + "  " + exe.name + "\n", "utf-8")

    def report(self, *more, before=None):
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            count = v.main([*more, str(self.repo), before or self.before, "-", "-", str(self.box), str(self.home)])
        return count, [line for line in out.getvalue().splitlines() if line.startswith("不一致")], out.getvalue()

    def installer(self, whole):
        self.update()
        box = self.box.with_name("安装包")
        box.mkdir(exist_ok=True)
        exe = box/"Fixture-Setup.exe"
        exe.write_bytes((self.box/"Fixture-Update.exe").read_bytes())
        (box/"SHA256.txt").write_text(hashlib.sha256(exe.read_bytes()).hexdigest() + "  " + exe.name + "\n", "utf-8")
        out = io.StringIO()
        with contextlib.redirect_stdout(out), mock.patch.object(v, "unpacked", lambda package: whole):
            v.main([str(self.repo), self.before, "-", str(box), "-"])
        return [line for line in out.getvalue().splitlines() if "估算磁盘空间" in line]

    def test_the_room_told_to_the_user(self):
        """Enough and not far too much is right. Too little, or half a GiB more than needed, is found."""
        told = int(re.search(r"const long Expanded=(\d+)L\*MiB;", committed("Wizard.cs").decode("utf-8-sig"))[1]) << 20
        for whole, right in ((told, True), (told - (511 << 20), True), (told + 1, False), (told - (512 << 20), False)):
            with self.subTest(whole):
                line, = self.installer(whole)
                self.assertEqual(right, line.startswith("一致"), line)

    def backup(self, version):
        path = self.home/"更新备份/20260101-120000/files"/self.name("app/version.txt")
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(version, "utf-8")

    def test_nothing_to_complain_about(self):
        """All five false alarms of 1.4.1 at once: the file name with an old text, the filled-in files, an earlier version in the backup."""
        self.update()
        self.backup("0.9")
        count, lines, text = self.report()
        self.assertEqual((0, []), (count, lines), text)
        self.assertIn("全部一致", text)

    def test_old_text_in_the_program(self):
        for old in (self.old, "这一句后来删掉了"):
            for shift in (b"", b"\0"):  # at an even and at an odd place
                self.update(shift + b"\1" + old.encode("utf-16-le") + b"\1")
                count, lines, text = self.report()
                self.assertEqual(1, count, text)
                self.assertIn(old, lines[0])

    def test_wrong_file_in_the_package(self):
        self.update(files={self.name("relay.py"): b"other"})
        count, lines, text = self.report()
        self.assertGreaterEqual(count, 2, text)  # the package itself, and the issue that names this file
        self.assertIn("relay.py", lines[0])

    def test_wrong_version_and_wrong_file_on_the_computer(self):
        self.update()
        self.backup(committed(self.name("app/version.txt")).decode("utf-8-sig").strip())  # the backup must not vouch for the installation either
        self.changed(self.name("app/version.txt"), lambda d: b"0.9")
        count, lines, text = self.report()
        self.assertTrue(any("版本号" in line and "0.9" in line for line in lines), text)
        self.assertTrue(any("version.txt" in line and "装好的文件夹" in line for line in lines), text)

    def test_a_package_of_an_earlier_version_and_open_changes(self):
        self.update()
        packed = self.git("rev-parse", "HEAD").strip()
        path = self.repo/"src"/self.name("relay.py")
        kept = path.read_bytes()
        path.write_bytes(kept + b"# later\n")
        self.assertIn("没有未提交的改动", self.report()[1][0])
        self.git("add", "-A")
        self.commit()
        try:
            self.assertIn("relay.py", " ".join(self.report()[1]))  # against the newest commit it is a different file
            self.assertEqual((0, []), self.report("--commit", packed)[:2])  # against its own commit nothing is wrong
        finally:
            self.git("reset", "-q", "--hard", packed)


class PortalPayload(unittest.TestCase):
    def setUp(self):
        self.check = object.__new__(v.Check)
        self.check.product = PRODUCT
        self.check.read = committed
        self.check.commit = "fixture"
        self.check.show = lambda _, n: (ROOT/n).read_bytes()
        self.check.failed = 0

    def test_real_manifest_and_legacy_disc_only(self):
        files = self.check.portal_payload()
        self.assertEqual(len(files), 4)
        self.assertTrue(all(name.startswith("Claude-HyperV/workstation/picker-packages/") for name in files))
        self.check.product = []
        self.assertEqual(self.check.portal_payload(), {})

    def test_unknown_or_mismatched_digest(self):
        source = committed("Claude-HyperV/workstation/portal_install.py")
        self.check.read = lambda _: re.sub(rb"[0-9a-f]{64}", b"0"*64, source, count=1)
        with self.assertRaises(ValueError):
            self.check.portal_payload()

    def test_missing_extra_or_corrupt_dependencies(self):
        self.check.portal_payload = lambda: {"a.deb": (3, hashlib.sha256(b"pkg").hexdigest())}
        for entries, ok in [({"a.deb": b"pkg"}, True), ({}, False), ({"a.deb": b"bad"}, False),
                            ({"a.deb": b"pkg", "other.deb": b""}, False), ({"a.deb": b"pkg!"}, False)]:
            with self.subTest(entries=entries), zipfile.ZipFile(io.BytesIO(), "w") as z:
                z.writestr("client.iso", b"")
                for name, contents in entries.items():
                    z.writestr(name, contents)
                self.check.failed = 0
                with contextlib.redirect_stdout(io.StringIO()):
                    self.check.check_extras(z, z.namelist(), "client.iso")
                self.assertEqual(self.check.failed == 0, ok)


class Texts(unittest.TestCase):
    def test_literals(self):
        source = r'''a="普通一句话"; // "注释里的一句"
/* "也是注释里的" */ b=@"目录\中文 ""引号"" 后面"; c='"'; d="第一行\n第二行\u4e2d"; e="甲"+x+"另外一句话"; f='\''; g="//不是注释的";'''
        self.assertEqual({"普通一句话", '目录\\中文 "引号" 后面', "第一行\n第二行中", "甲", "另外一句话", "//不是注释的"}, v.literals(source))

    def test_left_over(self):
        now, then = {"旧的名字.lnk", "新的名字啊"}, {"旧的名字", "新的名字啊"}
        self.assertEqual([], v.left_over("..旧的名字.lnk..新的名字啊", now, then))
        self.assertEqual(["旧的名字"], v.left_over("..旧的名字.lnk..旧的名字..", now, then))
        self.assertEqual(["旧的名字"], v.left_over("..旧的名字.exe..", now, then))

    @unittest.skipUnless(os.name == "nt", "needs the compiler of Windows")
    def test_what_the_real_compiler_writes(self):
        now = r'''class P{const string Old="旧的名字.lnk";static void Main(string[] a){System.Console.Write("一句新的话 "+a.Length+"\n第二行的话"+@"目录\中文名"+Old);}}'''
        with tempfile.TemporaryDirectory() as folder:
            for more, left in (("", []), ('class Q{string a="旧的名字";}', ["旧的名字"])):
                source, exe = Path(folder, "p.cs"), Path(folder, "p.exe")
                source.write_text(now + more, "utf-8-sig")
                compiler = Path(os.environ["SystemRoot"])/"Microsoft.NET/Framework64/v4.0.30319/csc.exe"
                subprocess.run([str(compiler), "/nologo", "/out:" + str(exe), str(source)], check=True, capture_output=True, creationflags=subprocess.CREATE_NO_WINDOW)
                text = v.compiled_text(exe.read_bytes())
                self.assertEqual([], [t for t in v.telling(v.literals(now)) if t not in text])
                self.assertEqual(left, v.left_over(text, v.literals(now), {"旧的名字"}))


if __name__ == "__main__":
    unittest.main()
