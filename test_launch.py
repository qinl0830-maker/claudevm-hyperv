"""Read-only setup report. Both installer builds must use the same prerequisites."""
import json
import os
from pathlib import Path
import subprocess
import tempfile
import unittest
import shutil
import build

def run(exe,*args):
    return subprocess.run([exe,*args],capture_output=True,timeout=30,cwd=exe.parent,
                          creationflags=subprocess.CREATE_NO_WINDOW)

@unittest.skipUnless(os.name=="nt","Windows desktop")
class SetupReport(unittest.TestCase):
    def test_read_only_diagnostics(self):
        with tempfile.TemporaryDirectory() as tmp:
            work=Path(tmp)
            exe=build.compile_installer(work)
            folder=work/"SecretName"
            before=list(work.iterdir())
            def probe(*args):
                p=run(exe,"--report",*args)
                self.assertIn(p.returncode,(0,3))
                self.assertEqual(p.stderr,b"")
                text=p.stdout.decode("utf-8-sig")
                self.assertRegex(text,r'^[a-z0-9\t\r\n._-]+$')
                rows=dict(row.split("\t") for row in text.splitlines())
                keys=["architecture","windows","edition","compiler","client","module","vmms","virtualization","capacity","permission"]
                self.assertEqual(set(rows),set(keys+["sandbox","directory","network","result"]))
                self.assertIn(rows["sandbox"],{"cli","classic","absent","unknown"})
                self.assertEqual(rows["network"],"untested")
                ready=all(rows[key]=="ok" for key in keys) and rows["directory"] in ("ok","unset")
                self.assertEqual(rows["result"],"ready" if ready else "blocked")
                self.assertEqual(p.returncode,0 if ready else 3)
                return rows
            self.assertEqual(probe()["directory"],"unset")
            self.assertEqual(probe(folder)["directory"],"ok" if shutil.disk_usage(work).free>=7*1024**3 else "space")
            self.assertFalse(folder.exists())
            self.assertEqual(probe(work)["directory"],"invalid")
            self.assertEqual(probe(r"\\example.invalid\test")["directory"],"invalid")
            self.assertEqual(run(exe,"--report",work,folder).returncode,2)
            self.assertEqual(before,list(work.iterdir()))

    def test_repair_uses_authenticated_list(self):
        src=(build.ROOT/"src/Wizard.cs").read_text("utf8")
        repair=src.split("static void Repair(")[1].split("static readonly string[] Entries")[0]
        self.assertNotIn("lines.Length!=",repair)
        self.assertIn("VerifiedInventory(",repair)
        self.assertIn("entry-check.txt",src)
        self.assertIn("文件工作台.lnk",src)
        self.assertNotIn("-RC2",src)
