"""Isolated upgrade tests. No Hyper-V calls, account access or network."""
import hashlib
import importlib.util
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

ROOT = Path(__file__).resolve().parent
HV = ROOT / "src/Claude-HyperV"
WS = HV / "workstation"


def module(path):
    spec = importlib.util.spec_from_file_location("picker_lab_" + path.stem, path)
    m = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(m)
    return m


p = module(WS / "portal_install.py")


class Upgrade(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name).resolve()
        self.deps = patch.object(p, "ensure_packages")
        self.deps.start()
        self.addCleanup(self.deps.stop)

    def test_install_idempotent_and_repair(self):
        p.install(self.root, WS)
        digest = hashlib.sha256((WS / "picker_portal.py").read_bytes()).hexdigest()
        self.assertEqual(digest, (self.root / p.READY).read_text())
        with patch.object(p, "replace", side_effect=AssertionError):
            p.install(self.root, WS)
        (self.root / p.SERVICE).unlink()
        p.install(self.root, WS)
        self.assertEqual((self.root / p.SERVICE).read_bytes(), p.FILES[p.SERVICE])

    def test_existing_policy_unchanged(self):
        dst = self.root / p.PREFS
        dst.parent.mkdir(parents=True)
        dst.write_bytes(b"owner")
        with self.assertRaises(ValueError):
            p.install(self.root, WS)
        self.assertEqual(dst.read_bytes(), b"owner")
        self.assertFalse((self.root / p.SCRIPT).exists())
        self.assertFalse((self.root / p.READY).exists())

    def test_failed_registration_reverts(self):
        replace = p.replace
        def full(path, blob):
            if path == self.root / p.DESCRIPTOR:
                raise OSError("full")
            replace(path, blob)
        with patch.object(p, "replace", side_effect=full), self.assertRaises(OSError):
            p.install(self.root, WS)
        self.assertEqual([], [x for x in self.root.rglob("*") if x.is_file()])

    def test_ubuntu_pins(self):
        rows = (ROOT / "ws-packages.txt").read_text().splitlines()
        for name, digest in p.PACKAGES.items():
            self.assertTrue(any(line.endswith("/"+name) and digest in line for line in rows), name)

    def test_missing_and_corrupt_packages(self):
        self.deps.stop()
        missing = subprocess.CompletedProcess([], 1, stdout=b"")
        with patch.object(subprocess, "run", return_value=missing) as run:
            with self.assertRaises(FileNotFoundError):
                p.ensure_packages(self.root)
            (self.root / next(iter(p.PACKAGES))).write_bytes(b"bad")
            with self.assertRaises(ValueError):
                p.ensure_packages(self.root)
            self.assertEqual(["dpkg-query"] * 2, [c.args[0][0] for c in run.call_args_list])

    def test_only_missing_packages_from_disc_and_dry_run_first(self):
        self.deps.stop()
        missing = subprocess.CompletedProcess([], 1, stdout=b"")
        present = subprocess.CompletedProcess([], 0, stdout=b"install ok installed")
        name = "python3-xlib_test.deb"
        blob = b"synthetic test package"
        path = self.root / name
        path.write_bytes(blob)
        packages = {name: hashlib.sha256(blob).hexdigest(), "python3-gi_test.deb": "unused"}
        with patch.dict(p.PACKAGES, packages, clear=True), patch.object(
                subprocess, "run", side_effect=[missing, present, present, present, present]) as call:
            p.ensure_packages(self.root)
        args = [item.args[0] for item in call.call_args_list]
        self.assertEqual(args[2:4], [["dpkg", "--dry-run", "-i", str(path)], ["dpkg", "-i", str(path)]])
        self.assertEqual(args[-1][0], "/usr/bin/python3")
        rejected = subprocess.CalledProcessError(1, ["dpkg", "--dry-run"])
        with patch.dict(p.PACKAGES, packages, clear=True), patch.object(
                subprocess, "run", side_effect=[missing, present, rejected]) as call:
            with self.assertRaises(subprocess.CalledProcessError):
                p.ensure_packages(self.root)
            self.assertEqual(call.call_count, 3)

    def test_already_installed_no_package_transaction(self):
        self.deps.stop()
        good = subprocess.CompletedProcess([], 0, stdout=b"install ok installed")
        with patch.object(subprocess, "run", return_value=good) as run:
            p.ensure_packages(self.root)
            self.assertEqual(["dpkg-query"] * 4 + ["/usr/bin/python3"], [c.args[0][0] for c in run.call_args_list])

    def test_cold_helpers_from_configure(self):
        import json
        import zlib
        media = module(HV / "host/media.py")
        with patch.dict(sys.modules, media=media):
            b = module(HV / "host/bloom_media.py")
        b.ROOT = self.root / "Claude-HyperV"
        host = self.root / "Claude-HostFiles"
        for folder in (host / "original", host / "dev", host / "view", b.ROOT / "app"):
            folder.mkdir(parents=True)
        version = (HV / "app/version.txt").read_text("utf-8-sig").strip()
        (b.ROOT / "app/version.txt").write_text(version)
        template = (HV.parent / "Claude-HostFiles/dev/client.in").read_text("utf-8-sig")
        (host / "dev/client.in").write_text(template, encoding="utf-8")
        helper = host / "helpers.py"
        helper.write_bytes((HV.parent / "Claude-HostFiles/helpers.py").read_bytes())
        bundle = host / "view/guest-helpers.bin"
        def stage(release, client):
            raw = dict(release=release, files={"windows_files.py": client})
            bundle.write_bytes(zlib.compress(json.dumps(raw).encode()))
            (host / "original/entry-check.txt").write_text("".join(
                hashlib.sha256(p.read_bytes()).hexdigest().upper() + "\t" + str(p.relative_to(self.root)) + "\n"
                for p in (helper, bundle)), encoding="utf-8")
        stage(version, template)
        self.assertEqual(set(b.picker_helpers()), {"helpers.py", "guest-helpers.bin"})
        bundle.write_bytes(b"damaged")
        with self.assertRaises(ValueError):
            b.picker_helpers()
        for release, client in (("0.1", template), (version, template.replace("PAIR_KEY", "0" * 64))):
            stage(release, client)
            with self.assertRaises(ValueError):
                b.picker_helpers()

    def test_disc_and_network_preserved(self):
        import yaml
        media = module(HV / "host/media.py")
        with patch.dict(sys.modules, media=media):
            b = module(HV / "host/bloom_media.py")
        b.M = self.root
        b.TRANSFER_ISO = self.root / "ws-transfer-v1.iso"
        raw = b.contents(True)
        media.make_iso(b.TRANSFER_ISO, "CIDATA", raw)
        baseline = b.TRANSFER_ISO.read_bytes()
        fixture = self.root / "ws-packages/files"
        fixture.mkdir(parents=True)
        name = "fixture.deb"
        data = b"non-executable offline fixture"
        (fixture / name).write_bytes(data)
        packages = {name: hashlib.sha256(data).hexdigest()}
        with patch("runpy.run_path", return_value={"PACKAGES": packages}), patch.object(b, "picker_helpers", return_value={}):
            new = b.picker_contents()
            self.assertEqual(raw["network-config"], new["network-config"])
            commands = yaml.safe_load(new["user-data"])["bootcmd"]
            self.assertEqual(yaml.safe_load(raw["user-data"])["bootcmd"], commands[1:])
            self.assertIn("sha256sum --check", commands[0][2])
            self.assertNotIn("apt-get", commands[0][2])
            media.make_iso(self.root / "ws-picker-v1.iso", "CIDATA", new)
            b.verify(picker=True)
            b.verify(True)
            self.assertEqual(baseline, b.TRANSFER_ISO.read_bytes())
            (fixture / name).write_bytes(b"changed")
            with self.assertRaises(ValueError):
                b.picker_contents()
