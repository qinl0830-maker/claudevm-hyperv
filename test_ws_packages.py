"""The build takes only desktop packages that are on the list of the source and that Ubuntu or Mozilla has signed. With small lists
and keys made here. And what the check program says about the room on the disk fits the files of the installer."""
import hashlib
import importlib.util
import lzma
from pathlib import Path
import re
import tempfile
import unittest
from unittest import mock

import build

ROOT = Path(__file__).resolve().parent
HOST = next((ROOT/"src").rglob("host/ws_packages.py")).parent
try:
    import pgpy
except ImportError:
    pgpy = None


def program():
    spec = importlib.util.spec_from_file_location("ws_packages", HOST/"ws_packages.py")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


class List(unittest.TestCase):
    def test_the_list_of_the_source(self):
        """One line for each file, whole and in order. The name of the file is the one that apt uses."""
        tool = program()
        text = (ROOT/"ws-packages.txt").read_text("utf-8")
        rows = tool.rows(text)
        self.assertEqual(sorted(row[0] for row in rows), [row[0] for row in rows])
        self.assertTrue(all(row[2] in ("amd64", "all") and int(row[3]) > 0 for row in rows))
        self.assertTrue(all(re.fullmatch(r"[a-z0-9.+-]+_[A-Za-z0-9.+~%-]+_(amd64|all)\.deb", tool.file_name(row)) for row in rows))
        self.assertEqual(len(rows), len({tool.file_name(row).lower() for row in rows}))
        self.assertEqual({"http://archive.ubuntu.com", "https://packages.mozilla.org"}, {"/".join(row[5].split("/")[:3]) for row in rows} - {"http://security.ubuntu.com"})

    def test_a_broken_list(self):
        tool = program()
        good = "\t".join(("a", "1:2~3", "all", "5", "0" * 64, "http://x.org/a_2~3_all.deb"))
        self.assertEqual("a_1%3a2~3_all.deb", tool.file_name(tool.rows("# note\n" + good + "\n")[0]))
        for bad in ("", "# note\n", "a\n", good + "\n" + good, good.replace("0" * 64, "0" * 63), good.replace("http:", "file:"), good.replace(".deb", ".exe"), good.replace("x.org/", "x.org/ ")):
            with self.subTest(bad=bad[:40]), self.assertRaises(ValueError):
                tool.rows(bad)

    def test_the_room_an_installation_needs(self):
        wizard = (ROOT/"src/Wizard.cs").read_text("utf-8-sig")
        said = int(re.search(r"const long Expanded=(\d+)L\*MiB;", wizard)[1]) << 20
        self.assertIn("if(CheckOnly)return Expanded;", wizard)
        for size in (said, said - (300 << 20)):
            build.fits(size, wizard)
        for size in (said + 1, said - (512 << 20), 0):
            with self.assertRaises(ValueError):
                build.fits(size, wizard)


@unittest.skipIf(pgpy is None, "needs pgpy, which the offline toolbox has")
class Signed(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        from pgpy.constants import EllipticCurveOID, HashAlgorithm, KeyFlags, PubKeyAlgorithm, SymmetricKeyAlgorithm
        cls.keys = []
        for name in ("archive", "browser", "stranger"):
            key = pgpy.PGPKey.new(PubKeyAlgorithm.EdDSA, EllipticCurveOID.Ed25519)
            key.add_uid(pgpy.PGPUID.new(name), usage={KeyFlags.Sign}, hashes=[HashAlgorithm.SHA256], ciphers=[SymmetricKeyAlgorithm.AES256])
            cls.keys.append(key)

    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.dir = Path(temp.name)
        self.tool = program()
        prints = [str(key.fingerprint).replace(" ", "") for key in self.keys]
        self.enterContext(mock.patch.object(self.tool, "SOURCES", (("noble", "http://u.org/ubuntu", "noble", ("main", "universe"), prints[0]), ("mozilla", "https://m.org/apt", "mozilla", ("main",), prints[1]))))
        (self.dir/"keys").mkdir()
        (self.dir/"files").mkdir()
        for name, key in zip("ab", self.keys):
            (self.dir/"keys"/name).write_bytes(bytes(key.pubkey))
        self.data = {"nemo": b"files", "fcitx5": b"input", "firefox": b"browser"}
        self.index = {("noble", "main"): [self.stanza("nemo", "1:6.0-1"), self.stanza("firefox", "1:1snap1", b"snap")], ("noble", "universe"): [self.stanza("fcitx5", "5.1.7-1")], ("mozilla", "main"): [self.stanza("firefox", "162.0~build1")]}
        self.publish()
        self.lines = [self.line("fcitx5", "5.1.7-1", "http://u.org/ubuntu"), self.line("firefox", "162.0~build1", "https://m.org/apt"), self.line("nemo", "1:6.0-1", "http://u.org/ubuntu")]
        self.write()

    def stanza(self, name, version, data=None):
        data = data or self.data[name]
        return f"Package: {name}\nArchitecture: amd64\nVersion: {version}\nFilename: pool/{name}_{version.split(':')[-1]}_amd64.deb\nSize: {len(data)}\nSHA256: {hashlib.sha256(data).hexdigest()}\nDescription: x\n"

    def line(self, name, version, base):
        data = self.data[name]
        return "\t".join((name, version, "amd64", str(len(data)), hashlib.sha256(data).hexdigest(), f"{base}/pool/{name}_{version.split(':')[-1]}_amd64.deb"))

    def publish(self, signer=None):
        for number, place in enumerate(("noble", "mozilla")):
            folder = self.dir/"lists"/place
            folder.mkdir(parents=True, exist_ok=True)
            text = f"Origin: {place}\nMD5Sum:\n {'1' * 32} 5 main/binary-amd64/Packages\nSHA256:\n"
            for (of, part), rows in self.index.items():
                if of == place:
                    data = "\n".join(rows).encode()
                    (folder/(part + ".xz")).write_bytes(lzma.compress(data))
                    text += f" {hashlib.sha256(data).hexdigest()} {len(data)} {part}/binary-amd64/Packages\n"
            message = pgpy.PGPMessage.new(text + "Acquire-By-Hash: yes\n", cleartext=True)
            message |= self.keys[number if signer is None else signer].sign(message)
            (folder/"InRelease").write_text(str(message), "utf-8", newline="\n")

    def write(self):
        (self.dir/"list.txt").write_text("# note\n" + "\n".join(self.lines) + "\n", "utf-8")
        for path in (self.dir/"files").iterdir():
            path.unlink()
        for line in self.lines:
            row = line.split("\t")
            (self.dir/"files"/self.tool.file_name(row)).write_bytes(self.data[row[0]])

    def refused(self, words):
        with self.assertRaisesRegex(Exception, words):
            self.tool.check(self.dir)

    def test_everything_right(self):
        self.assertEqual(["fcitx5", "firefox", "nemo"], [row[0] for row in self.tool.check(self.dir)])
        self.assertTrue((self.dir/"files/nemo_1%3a6.0-1_amd64.deb").is_file())

    def test_a_changed_file(self):
        (self.dir/"files/fcitx5_5.1.7-1_amd64.deb").write_bytes(b"inpuT")
        self.refused("integrity failure fcitx5")

    def test_a_file_too_few_or_too_many(self):
        (self.dir/"files/extra_1_all.deb").write_bytes(b"x")
        self.refused("files and list differ: extra_1_all.deb")
        (self.dir/"files/extra_1_all.deb").unlink()
        (self.dir/"files/fcitx5_5.1.7-1_amd64.deb").unlink()
        self.refused("files and list differ: fcitx5")

    def test_a_file_that_nobody_has_signed(self):
        """File and list agree, only the signed lists do not know it."""
        self.data["nemo"] = b"other"
        self.lines[2] = self.line("nemo", "1:6.0-1", "http://u.org/ubuntu")
        self.write()
        self.refused("not in the signed lists: nemo")
        # The same bytes under another version are not what was signed either.
        self.data["nemo"] = b"files"
        self.lines[2] = self.line("nemo", "1:6.1-1", "http://u.org/ubuntu")
        self.write()
        self.refused("not in the signed lists: nemo")

    def test_the_browser_only_from_mozilla(self):
        self.data["firefox"] = b"snap"
        self.lines[1] = self.line("firefox", "1:1snap1", "http://u.org/ubuntu")
        self.write()
        self.refused("not in the signed lists: firefox")

    def test_a_changed_package_list(self):
        (self.dir/"lists/noble/main.xz").write_bytes(lzma.compress(b"Package: x\n"))
        self.refused("differs from its signed digest: noble/main")

    def test_a_changed_release_file(self):
        path = self.dir/"lists/noble/InRelease"
        path.write_text(path.read_text("utf-8").replace("Origin: noble", "Origin: nobel"), "utf-8", newline="\n")
        self.refused("signature")

    def test_signed_by_somebody_else(self):
        self.publish(signer=2)
        self.refused("(?i)signature")
        # The key of the stranger beside the others does not help. Only the two fingerprints of the source count.
        (self.dir/"keys/c").write_bytes(bytes(self.keys[2].pubkey))
        self.refused("(?i)signature")
        (self.dir/"keys/a").unlink()
        self.refused("signing key missing")


if __name__ == "__main__":
    unittest.main()
