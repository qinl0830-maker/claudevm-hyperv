"""Offline checks for the public 1.7 bootstrapper. Fixtures never contact external services."""
from datetime import datetime, timezone
import hashlib
import io
import os
from pathlib import Path
import subprocess
import tempfile
import unittest
from unittest.mock import patch
import zipfile

from online import build_online as pack, download as d, installer, verify_apt as apt


class Reply(io.BytesIO):
    def __init__(self, data, content_range=None):
        super().__init__(data)
        self.status = 206 if content_range else 200
        self.headers = {"Content-Length": str(len(data))}
        if content_range:
            self.headers["Content-Range"] = content_range


def record(data):
    return dict(bytes=len(data), url="https://archive.ubuntu.com/ubuntu/sample",
                sha256=hashlib.sha256(data).hexdigest())


class Cache(unittest.TestCase):
    def setUp(self):
        self.home = Path(self.enterContext(tempfile.TemporaryDirectory())).resolve()
        self.store = d.Store(self.home/"cache")
        self.data = b"pinned sample"
        self.item = record(self.data)
        self.cache = self.store.cache / (self.item["sha256"] + ".bin")
        self.enterContext(patch.object(self.store.stop, "wait", return_value=False))

    def test_origins(self):
        for bad in ("http://archive.ubuntu.com/x", "https://archive.ubuntu.com.example.org/x",
                    "https://user@github.com/x", "https://github.com:444/x",
                    "https://localhost/pkg", "file:///D:/x", "https://github.com/a\\x"):
            with self.subTest(bad=bad), self.assertRaises(ValueError):
                d.allow(bad)
        self.assertEqual(d.allow(self.item["url"]), self.item["url"])

    def test_debian_redirect_locked_to_source_and_path(self):
        src = "https://cloud.debian.org/images/cloud/example.tar.xz"
        dst = "https://mirror.ftp.acc.umu.se/images/cloud/example.tar.xz"
        self.assertEqual(d.allow(dst, src), dst)
        for final, original in ((dst, None), (dst+"2", src),
                                (dst.replace("acc.umu.se", "acc.umu.se.invalid"), src),
                                (dst, src.replace("cloud.debian.org", "www.python.org"))):
            with self.assertRaises(ValueError):
                d.allow(final, original)

    def test_cache_reuse(self):
        self.cache.write_bytes(self.data)
        with patch.object(self.store, "open", side_effect=AssertionError):
            self.assertEqual(self.store.batch({"a": self.item})["a"].read_bytes(), self.data)

    def test_invalid_cache_replaced_only_with_verified_download(self):
        self.cache.write_bytes(b"?" * len(self.data))
        with patch.object(self.store, "open", return_value=Reply(self.data)):
            self.store.fetch("a", self.item)
        self.assertEqual(self.cache.read_bytes(), self.data)

    def test_untrusted_bytes_never_committed(self):
        for bad in (b"?" * len(self.data), b"short", self.data + b"appended"):
            with patch.object(self.store, "open", side_effect=lambda *args: Reply(bad)), self.assertRaises(ValueError):
                self.store.fetch("a", self.item)
            self.assertFalse(self.cache.exists())
            self.assertEqual(list(self.store.cache.glob("*.part")), [])

    def test_cancel_releases_temporary_file(self):
        def cancel(*args):
            self.store.stop.set()
            return Reply(self.data)
        with patch.object(self.store, "open", side_effect=cancel), self.assertRaises(d.Cancelled):
            self.store.fetch("a", self.item)
        self.assertEqual(list(self.store.cache.iterdir()), [])

    def test_catalog_limit_and_hash(self):
        with patch.object(self.store, "open", side_effect=lambda *args: Reply(self.data)):
            with self.assertRaises(ValueError):
                self.store.catalog(self.item["url"], 2)
            with self.assertRaises(ValueError):
                self.store.catalog(self.item["url"], 50, "0"*64)
            self.assertEqual(self.store.catalog(self.item["url"], 50, self.item["sha256"]), self.data)

    def block_item(self):
        self.enterContext(patch.object(d, "SEGMENT", 5))
        self.item["blocks"] = [record(self.data[i:i+5])["sha256"] for i in range(0, len(self.data), 5)]

    def test_resume_verified_blocks(self):
        self.block_item()
        cached = self.store.cache / (self.item["blocks"][0]+".segment")
        cached.write_bytes(self.data[:5])
        def serve(url, start, end):
            self.assertGreaterEqual(start, 5)
            return Reply(self.data[start:end], f"bytes {start}-{end-1}/{len(self.data)}")
        with patch.object(self.store, "open", side_effect=serve) as get:
            self.store.fetch("a", self.item)
            self.assertEqual(get.call_count, 2)
        self.assertEqual(self.cache.read_bytes(), self.data)
        self.assertFalse(cached.exists())

    def test_bad_range_rejected(self):
        self.block_item()
        with patch.object(self.store, "open", side_effect=lambda *args: Reply(self.data[:5], "bytes 1-5/13")):
            with self.assertRaises(ValueError):
                self.store.fetch("a", self.item)
        self.assertFalse(self.cache.exists())

    def test_complete_response_instead_of_ranges(self):
        self.block_item()
        with patch.object(self.store, "open", side_effect=lambda *args: Reply(self.data)):
            self.store.fetch("a", self.item)
        self.assertEqual(self.cache.read_bytes(), self.data)

    def test_unsafe_member_paths(self):
        for name in ("../x", "foo/../x", "folder//x", "/absolute", "AUX.txt", "D:/a", "a:b", "a. /b", "lib\\x"):
            with self.subTest(name=name), self.assertRaises(ValueError):
                installer.checked_name(name)

    def test_wheel_never_runs_hooks(self):
        path = self.home/"data.whl"
        with zipfile.ZipFile(path, "w") as z:
            z.writestr("start.pth", "never run")
        with self.assertRaises(ValueError):
            installer.extract_library(path, "wheels/data.whl", self.home/"py")


class Release(unittest.TestCase):
    def test_every_artifact_has_an_origin_and_lock(self):
        data = d.manifest()
        self.assertEqual(577, len(data))
        self.assertEqual(1666944379, sum(r["bytes"] for r in data.values()))
        self.assertEqual(444, sum(k.startswith("ws-packages/files/") for k in data))
        self.assertEqual(set(k for k, v in data.items() if "blocks" in v),
                         {"ws-ubuntu-noble.img", "claude-apt/claude-desktop.deb"})
        for name in ("key.asc", "claude-desktop.deb"):
            self.assertEqual(data["claude-apt/" + name]["sha256"], apt.PIN[name])

    def test_executable_source_has_no_upstream_artifacts(self):
        with tempfile.TemporaryDirectory() as tmp:
            name = Path(tmp)/"source.zip"
            wanted = pack.payload(name)
            self.assertEqual(d.sha(name), wanted)
            with zipfile.ZipFile(name) as z:
                self.assertEqual(z.namelist(), list(pack.files()))
                self.assertEqual(sum(n.startswith("src/") for n in z.namelist()), 181)
                for n in z.namelist():
                    self.assertEqual(z.read(n), (pack.ROOT/n).read_bytes())
                    self.assertNotIn(Path(n).suffix.lower(), pack.EXCLUSIONS)
                    self.assertNotIn("pair.bin", n)

    @staticmethod
    def entry(ver):
        return (f"Package: claude-desktop\nArchitecture: amd64\nVersion: {ver}\n"
                f"Filename: pool/main/c/claude-desktop/claude-desktop_{ver}_amd64.deb\n"
                f"Size: 12\nSHA256: {apt.PIN['claude-desktop.deb']}\n").encode()

    @staticmethod
    def release(data):
        return ("Origin: Anthropic\nSuite: stable\nCodename: stable\n"
                "Date: Mon, 01 Jan 2024 00:00:00 UTC\nValid-Until: Wed, 31 Jan 2024 00:00:00 UTC\n"
                f"SHA256:\n {hashlib.sha256(data).hexdigest()} {len(data)} main/binary-amd64/Packages\n").encode()

    def test_signed_index_selects_exact_pinned_client(self):
        self.assertEqual(apt.VERSION, "20.3155.1")
        now = datetime(2024,1,10,tzinfo=timezone.utc)
        index = self.entry(apt.VERSION)+b"\n"+self.entry("99.0.0")
        self.assertEqual(12, apt.check_index(self.release(index), index, now))
        with self.assertRaises(ValueError):
            apt.check_index(self.release(index), index+b"x", now)

    def test_missing_duplicate_wrong_hash_and_stale_catalog(self):
        row = self.entry(apt.VERSION)
        for data in (self.entry("99.0.0"), row+b"\n"+row, row.replace(apt.PIN["claude-desktop.deb"].encode(), b"0"*64)):
            with self.assertRaises(ValueError):
                apt.check_index(self.release(data), data, datetime(2024,1,10,tzinfo=timezone.utc))
        for year in (2023, 2025):
            with self.assertRaises(ValueError):
                apt.check_index(self.release(row), row, datetime(year,1,10,tzinfo=timezone.utc))

    @unittest.skipUnless(os.name == "nt", "Windows C# compiler required")
    def test_embedded_project_is_verified_even_without_network(self):
        with tempfile.TemporaryDirectory() as tmp:
            exe = pack.build(Path(tmp)/"build")
            buf = bytearray(exe.read_bytes())
            offset = buf.index(b"PK\x03\x04")
            buf[offset+6] ^= 1
            alternate = exe.with_name("modified.exe")
            alternate.write_bytes(buf)
            code = subprocess.run([alternate, "--verify"], timeout=20, creationflags=subprocess.CREATE_NO_WINDOW)
            self.assertEqual(code.returncode, 1)


if __name__ == "__main__":
    unittest.main()
