"""Additional candidate checks. No real Claude account, VM or network calls."""
from pathlib import Path
import contextlib, json, re, sys, tempfile
from unittest import TestCase
from unittest.mock import patch
from types import SimpleNamespace
import os
import runpy
import xml.etree.ElementTree as ET

ROOT = Path(__file__).resolve().parent
SRC = ROOT/"src"
FILES = SRC/"Claude-HostFiles"
sys.path.insert(0, str(FILES))
import first_run
import verified_fetch


class Candidate(TestCase):
    def test_auth_registration(self):
        with tempfile.TemporaryDirectory(dir=ROOT) as folder:
            home = Path(folder)
            cfg = home/".config/Claude/claude_desktop_config.json"
            cfg.parent.mkdir(parents=True)
            cfg.write_text('{"mcpServers":{"another":{"command":"existing"}}}')
            script=home/"windows_files.py"
            script.write_bytes((FILES/"dev/client.in").read_bytes().replace(b"PAIR_KEY",os.urandom(32).hex().encode()))
            install=runpy.run_path(str(script))["install"]
            install(home)
            data=json.loads(cfg.read_bytes())
            self.assertEqual(data["mcpServers"]["another"]["command"],"existing")
            target=home/".local/share/cvm-hostfiles/bridge.py"
            self.assertEqual(target.read_bytes(),script.read_bytes())
            saved=cfg.read_bytes()
            install(home)
            self.assertEqual(len(list(target.parent.glob("*.bak"))),1)
            target.write_bytes(b"other")
            with self.assertRaises(ValueError):install(home)
            self.assertEqual(target.read_bytes(),b"other")
            self.assertEqual(cfg.read_bytes(),saved)

    def test_helper_rollback(self):
        with tempfile.TemporaryDirectory(dir=ROOT) as folder:
            home=Path(folder)
            (home/".config/Claude").mkdir(parents=True)
            (home/".local/share/cvm-hostfiles").mkdir(parents=True)
            home=home.resolve()
            bundle={x[0]:b"test" for x in first_run.HELPERS}
            bundle["windows_files.py"]=b'KEY=bytes.fromhex("'+b"0"*64+b'")'
            # Simulate a helper exiting before its startup check.
            with patch.object(first_run,"unpack",return_value=bundle), \
                 patch.object(first_run.os,"getuid",return_value=1000,create=True), \
                 patch.object(first_run.os,"umask"), \
                 patch.object(first_run.subprocess,"run",return_value=SimpleNamespace(returncode=0)), \
                 patch.object(first_run.helpers,"alone",lambda home:contextlib.nullcontext()), \
                 patch.object(first_run.helpers.os,"fchmod",create=True), \
                 patch.object(first_run.helpers,"stop"), \
                 patch.object(first_run.helpers.subprocess,"Popen",return_value=SimpleNamespace(
                     wait=lambda timeout:1,poll=lambda:1)):
                with self.assertRaisesRegex(ValueError,"已恢复为原来的助手"):
                    first_run.install(home,{x[0] for x in first_run.HELPERS})
            self.assertFalse([x for x in home.rglob("*") if x.is_file()])

    def test_integrated_actions(self):
        dom=ET.parse(SRC/"Claude-HyperV/app/Desktop.xaml")
        self.assertEqual(len(dom.findall(".//*[@Name='Pair']")),1)
        self.assertIn('Button("Pair"',(FILES/"quick/Desktop.cs").read_text('utf8'))
        self.assertIn('FormBorderStyle.Sizable',(FILES/"view/SessionWindow.in").read_text('utf8'))

    def test_safe_artifact(self):
        for path in SRC.rglob('*'):
            if not path.is_file() or path.suffix in {".ico",".pyc"}:
                continue
            text=path.read_text("utf-8-sig")
            relative=path.relative_to(SRC).as_posix()
            # Report a filename only. Do not echo possible credentials in CI.
            for pattern in (r"(?i)[a-z]:[\\/]+users[\\/]+[^\\/\s]+",
                            r"(?i)(?:https?|socks5h?)://[^\s/@]+:[^\s/@]+@",
                            r"(?i)-----BEGIN (?:[A-Z0-9 ]+ )?PRIVATE KEY-----",
                            r"(?i)bytes\.fromhex\(['\x22][a-f0-9]{64}['\x22]\)"):
                if re.search(pattern,text):
                    self.fail("Review possible private information in "+relative)
        self.assertEqual(set(verified_fetch.CATALOG),{"jq","fd","oxipng","jpegoptim","dust","hyperfine"})
        for spec in verified_fetch.CATALOG.values():
            self.assertRegex(spec["sha"],r"^[0-9a-f]{64}$")
            self.assertTrue(spec["url"].startswith("https://github.com/"))

