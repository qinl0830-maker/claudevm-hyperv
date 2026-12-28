"""Exercise the standalone diagnostic without importing an image or changing Windows."""
import os
from pathlib import Path
import subprocess
import tempfile
import unittest
import zipfile
import build


@unittest.skipUnless(os.name == "nt", "Windows installer")
class Preflight(unittest.TestCase):
    def test_standalone_and_payload_guards(self):
        with tempfile.TemporaryDirectory() as tmp:
            work = Path(tmp)
            exe = build.compile_installer(work)
            self.assertLess(exe.stat().st_size, 1024 * 1024)
            self.assertFalse(zipfile.is_zipfile(exe))
            new = work / "未安装"
            def run(*args):
                return subprocess.run([exe, *args], timeout=30, cwd=work).returncode
            self.assertEqual(run("--verify"), 1)
            self.assertEqual(run("--preflight", work), 3)
            self.assertEqual(run("--preflight", r"\\example.invalid\files"), 3)
            self.assertIn(run("--preflight", new), (0, 3))
            self.assertFalse(new.exists())
            self.assertEqual(run("--install", new), 2)
            self.assertFalse(new.exists())
            # A tiny full installer with an intentionally damaged payload.
            (work / "contents.tsv").write_text("0"*64 + "\tfixture.txt\n",encoding="ascii")
            full = build.compile_installer(work, "Setup")
            with zipfile.ZipFile(full, "a") as bundle:
                bundle.writestr("fixture.txt", "corrupt")
            self.assertEqual(subprocess.run([full, "--verify"], timeout=20).returncode, 1)

    def test_resume_identifies_active_child_before_measuring_files(self):
        # The process itself is inside the unfinished folder, so the test never needs a timed kill.
        source = r'''using System;
using System.IO;
using System.Reflection;
class ResumeOwner {
 static int Main(string[] args) {
  var t=Assembly.LoadFrom(args[0]).GetType("ClaudeVM.Setup.Launcher");
  var flags=BindingFlags.NonPublic|BindingFlags.Static;
  foreach(string method in new[]{"CheckCapacity","Resume"}){
   object[] call=method=="Resume"?new object[]{args[1],null}:new object[]{args[1]};
   try{t.GetMethod(method,flags).Invoke(null,call);return 3;}
   catch(TargetInvocationException e){
    if(!(e.InnerException is IOException)||!e.InnerException.Message.Contains("还没有退出"))return 4;
   }
  }
  t.GetMethod("CheckCapacity",flags).Invoke(null,new object[]{args[2]});
  return 0;
 }
}'''
        with tempfile.TemporaryDirectory() as temp:
            folder = Path(temp)
            work = folder / "半途"
            other = folder / "半途2"
            work.mkdir()
            other.mkdir()
            for target in (work, other):
                (target / "安装未完成.txt").write_text("test", "utf-8")
            sample = work / "合同.txt"
            sample.write_bytes(b"unchanged")
            (folder / "contents.tsv").write_text("0"*64 + "\tfixture.txt\n", encoding="ascii")
            setup = build.compile_installer(folder, "Setup")
            with zipfile.ZipFile(setup, "a") as payload:
                payload.writestr("fixture.txt", b"fixture")
            compiler = Path(os.environ["SystemRoot"]) / "Microsoft.NET/Framework64/v4.0.30319/csc.exe"
            driver, process = folder / "owner.cs", work / "owner.exe"
            driver.write_text(source, encoding="utf-8-sig")
            subprocess.run([compiler, "/nologo", "/platform:x64", "/out:"+str(process), str(driver)],
                           cwd=folder, check=True, timeout=30, creationflags=subprocess.CREATE_NO_WINDOW)
            result = subprocess.run([process, setup, work, other], cwd=folder, timeout=20,
                                    creationflags=subprocess.CREATE_NO_WINDOW)
            self.assertEqual(0, result.returncode)
            self.assertEqual(b"unchanged", sample.read_bytes())

    def test_mandatory_checks_precede_creation(self):
        src = (build.ROOT / "src" / "Wizard.cs").read_text("utf8")
        body = src.split("static void Install(")[1].split("ReadPayload(root")[0]
        self.assertLess(body.index("CheckCapacity(root"), body.index("Directory.CreateDirectory(root)"))
        self.assertIn("HypervisorPresent", src)
        self.assertIn("静态公网出口 IPv4",src)
        self.assertIn("SOCKS5",src)
        self.assertIn("TUN",src)
        self.assertIn("HTTPS 订阅",src)
        self.assertNotIn("new ProgressBar()",src)
