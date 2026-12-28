"""An administrator can service a detached copy. No guest, package manager or real credential is used."""
import hashlib
import importlib.util
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch
from datetime import datetime, timezone

ROOT=Path(__file__).resolve().parent
def load(name):
    spec=importlib.util.spec_from_file_location(name,ROOT/f"src/Claude-HyperV/workstation/{name}.py")
    m=importlib.util.module_from_spec(spec)
    spec.loader.exec_module(m)
    return m

class Detached(unittest.TestCase):
    def setUp(self):
        self.m=load('desktop_offline')
        self.u=load('desktop_update')
        self.dir=Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.deb=self.dir/'claude-desktop.deb'
        self.deb.write_bytes(b"sample package")
        self.now=datetime(2026,12,28,tzinfo=timezone.utc)
        self.index=self.row('19.39161.7')+self.row('20.3155.1')
        self.manifest=self.release(self.index)
    def row(self,version):
        return (f"Package: claude-desktop\nArchitecture: amd64\nVersion: {version}\n"
                f"Filename: pool/main/c/claude-desktop/claude-desktop_{version}_amd64.deb\n"
                f"Size: {self.deb.stat().st_size}\nSHA256: {self.u.sha(self.deb)}\n\n").encode()
    def release(self,index):
        return ("Origin: Anthropic\nSuite: stable\nCodename: stable\nDate: Thu, 24 Dec 2026 23:15:59 +0000\n"
                f"Valid-Until: Sat, 23 Jan 2027 23:15:59 UTC\nSHA256:\n {hashlib.sha256(index).hexdigest()} {len(index)} main/binary-amd64/Packages\n").encode()
    def verify(self):return self.m.candidate(self.manifest,self.index,self.deb,self.now)
    def test_published_max_not_last(self):
        self.index=self.row("20.3155.1")+self.row("9.99.9")
        self.manifest=self.release(self.index)
        self.assertEqual(self.verify(),"20.3155.1")
    def test_expired_or_from_the_future(self):
        for year in (2025,2028):
            self.now=self.now.replace(year=year)
            with self.assertRaises(ValueError):self.verify()
    def test_forged_release_or_mixed_sources(self):
        saved=self.manifest
        for a,b in ((b"stable",b"beta"),(b"Anthropic",b"Other"),(b"SHA256:",b"SHA1:"),(b"Valid-Until:",b"Removed:")):
            self.manifest=saved.replace(a,b)
            with self.assertRaises(ValueError):self.verify()
    def test_stale_or_corrupt_index(self):
        self.index+=b"\n"
        with self.assertRaises(ValueError):self.verify()
    def test_mixed_package_arch_or_filename(self):
        for a,b in ((b"amd64",b"other"),(b"Package: claude-desktop",b"Package: another"),(b"pool/main/",b"../pool/")):
            self.index=self.row("20.3155.1").replace(a,b)
            self.manifest=self.release(self.index)
            with self.assertRaises(ValueError):self.verify()
    def test_changed_package_or_duplicate_target(self):
        self.index+=self.row("20.3155.1")
        self.manifest=self.release(self.index)
        with self.assertRaises(ValueError):self.verify()
        self.index=self.row("20.3155.1")
        self.manifest=self.release(self.index)
        self.deb.write_bytes(b"tampered bytes")
        with self.assertRaises(ValueError):self.verify()
    def test_no_network_or_running_client(self):
        with patch.object(self.u,'assert_inactive') as alert:
            with self.assertRaises(ValueError):self.m.quiet(self.u,['lo','cvmws0'])
            alert.assert_not_called()
            self.m.quiet(self.u,['lo'])
            alert.assert_called_once()
            alert.side_effect=RuntimeError
            with self.assertRaises(RuntimeError):self.m.quiet(self.u,['lo'])
    def test_preview_and_confirmation_never_downgrade(self):
        self.assertFalse(self.m.allowed("19.39161.7","20.3155.1",None))
        self.assertTrue(self.m.allowed("19.39161.7","20.3155.1","20.3155.1"))
        for args in (("20.5.1","20.1.1",None),("20.1.1","20.3.4","20.3.5"),("19.2.0","20.0.0","")):
            with self.assertRaises(ValueError):self.m.allowed(*args)
    def test_legacy_maintenance_has_no_remote_action(self):
        with self.assertRaises(ValueError):self.u.handle('offline-install')
        self.assertNotIn('desktop_offline',(ROOT/'src/Claude-HyperV/workstation/work.py').read_text('utf8'))
    def test_signature_failure_prevents_even_a_plan(self):
        from unittest.mock import Mock
        u=Mock()
        u.SIGNER_SHA256=hashlib.sha256(b'synthetic').hexdigest()
        for f in ('Release','Release.gpg','Packages','key.asc'):(self.dir/f).write_bytes(b'synthetic')
        u.call.side_effect=RuntimeError("invalid")
        with self.assertRaises(RuntimeError):self.m.verify(u,self.dir)
        self.assertFalse(any(c.args[0] in ('dpkg','apt-get') for c in u.call.call_args_list))
