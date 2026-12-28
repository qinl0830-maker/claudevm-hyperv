"""Smoke test the local entry point with fake payloads. No test program is launched."""
import os
from pathlib import Path
import tempfile
import unittest
import subprocess

@unittest.skipUnless(os.name=="nt","WPF shell")
class HomeTest(unittest.TestCase):
    def test_preflight_and_integrity(self):
        from build_home import make
        with tempfile.TemporaryDirectory() as d:
            d=Path(d)
            folder=d/"文件工作台"
            folder.mkdir()
            desk=folder/"文件工作台.exe"
            desk.write_bytes(b"inert")
            review=folder/"开始审阅.exe"
            review.write_bytes(b"fixture")
            app=make(d)
            def check(code):
                p=subprocess.run([app,"--verify"],capture_output=True,cwd=d,timeout=15,
                                 creationflags=subprocess.CREATE_NO_WINDOW)
                self.assertEqual(p.returncode,code,p.stderr[:90])
            check(0)
            extra=d/"安装程序"
            extra.mkdir()
            installer=extra/"ClaudeVM-Setup.exe"
            installer.write_bytes(b"post-build replacement")
            check(3)
            installer.unlink()
            desk.write_bytes(b"altered")
            check(3)
            with self.assertRaises(FileExistsError):make(d)
            self.assertFalse((d/"Projects").exists())

    def test_combined(self):
        from build_home import make
        with tempfile.TemporaryDirectory() as d:
            d=Path(d)
            assets=[]
            for name in ("文件工作台/文件工作台.exe","文件工作台/开始审阅.exe","安装程序/ClaudeVM-Setup.exe"):
                path=d/name
                path.parent.mkdir(exist_ok=True)
                path.write_bytes(b"dummy")
                assets.append(path)
            app=make(d)
            def verify(n):
                p=subprocess.run([app,"--verify"],capture_output=True,cwd=d,timeout=15,
                                 creationflags=subprocess.CREATE_NO_WINDOW)
                self.assertEqual(p.returncode,n,p.stderr[:150])
            verify(0)
            assets[-1].unlink()
            verify(3)
