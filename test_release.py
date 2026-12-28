"""Offline release checks. No Hyper-V management, external requests or saved profiles."""
import importlib.util
import os
from pathlib import Path
import re
import sys
import types
import unittest
from unittest.mock import patch, Mock

import build

ROOT = Path(__file__).resolve().parent
SRC = ROOT / "src"
HV = SRC / "Claude-HyperV"
sys.path.insert(0, str(HV / "host"))
import simple_route as route


class StaticIP(unittest.TestCase):
    def setUp(self):
        self.data = dict(mode="vpn", address="1.1.1.1", port=1080, username="test",
                         password="test", vpnGuid="00000000-0000-0000-0000-000000000001")

    def test_required_before_resolution(self):
        with patch.object(route, "resolve") as resolve:
            for mode in ("vpn", "subscription"):
                for value in (None, "", " ", 12345, False, "localhost", "10.0.0.1",
                              "127.0.0.1", "100.64.1.2", "172.16.0.1", "192.168.0.1",
                              "192.0.2.1", "169.254.1.1", "224.1.2.3", "255.255.255.255", "::1"):
                    with self.subTest(value=value, mode=mode), self.assertRaises(ValueError):
                        route.create(dict(self.data, expected=value, mode=mode))
            with self.assertRaises(ValueError):
                route.create(self.data)
            resolve.assert_not_called()

    def test_server_and_exit_are_separate(self):
        with patch.object(route, "wrap", side_effect=lambda value: value), \
             patch.object(route, "unwrap", side_effect=lambda value: value):
            for expected in ("1.1.1.1", "8.8.8.8"):
                profile = route.create(dict(self.data, expected=expected))
                self.assertEqual(profile["socksIPv4"], self.data["address"])
                self.assertEqual(profile["expectedIPv4"], expected)
                self.assertEqual(route.guest_nodes(profile)[1]["server"], self.data["address"])
                profile["expectedIPv4"] = "9.9.9.9"
                with self.assertRaisesRegex(ValueError, "integrity"):
                    route.parts(profile)

    def test_gateway_checks_both_observations(self):
        spec = importlib.util.spec_from_file_location("gateway_test", HV / "gateway/control.py")
        gw = importlib.util.module_from_spec(spec)
        guard = types.SimpleNamespace(attachment=lambda: "epoch", member=lambda: True)
        dns = types.SimpleNamespace(fresh=Mock())
        with patch.dict(sys.modules, {"tty": Mock(), "link_guard": guard, "dns_gate": dns}):
            spec.loader.exec_module(gw)
            gw.RUN = Mock()
            gw.RUN.__truediv__ = Mock(return_value=Mock())
            gw.require_worker = Mock()
            gw.subprocess = Mock()
            gw.subprocess.run.return_value.returncode = 1
            for results in [("8.8.8.8", "8.8.8.8"), ("1.1.1.1", "8.8.8.8"),
                            ("8.8.8.8", "1.1.1.1")]:
                answers = iter(results)
                def command(*args):
                    if args[0] == "curl":
                        return next(answers)
                    if args[0] == "ip":
                        return "" if "-6" in args else "dev cvmtun"
                    return "policy drop" if args[0] == "nft" else "1"
                gw.cmd = command
                if len(set(results)) == 1:
                    self.assertEqual(gw.verify_path("8.8.8.8"), "epoch")
                    self.assertFalse(list(answers))
                else:
                    with self.assertRaisesRegex(ValueError, "differs"):
                        gw.verify_path("8.8.8.8")
            self.assertEqual(dns.fresh.call_count, 3)

    def test_visible_requirement(self):
        form = (HV / "app/NetworkForm.cs").read_text("utf-8")
        self.assertIn('Field(body,"静态公网出口 IPv4（必填）"', form)
        self.assertIn("if(!Address(ip))", form)
        self.assertIn("if(fixedExit.IsChecked!=true)", form)
        self.assertNotIn("ip.Length==0?host:ip", form)
        self.assertIn("静态公网出口 IPv4", (SRC / "Wizard.cs").read_text("utf-8"))


class Distribution(unittest.TestCase):
    def test_allowlist(self):
        names = {f.relative_to(SRC).as_posix() for f in SRC.rglob("*")
                 if f.is_file() and "__pycache__" not in f.parts}
        self.assertEqual(sorted(names), build.sources())
        for name in names:
            self.assertFalse(set(Path(name).parts) & {"profiles", "state", "vm", "logs", "tools", "media"})
            self.assertNotRegex(name.lower(), r"\.(exe|dll|bin|key|pem|iso|vhdx?|zip|lnk|dpapi)$")
            if name.endswith(".ico"):
                continue
            code = (SRC / name).read_text("utf-8-sig")
            if name.endswith(".py") or name.endswith("client.in"):
                compile(code, name, "exec")
            self.assertFalse(bool(re.search(r'(?i)[A-Z]:[\\/]Users[\\/]|bytes\.fromhex\("[0-9a-f]{64}"\)', code)), name)
        self.assertIn(build.RELAY.upper(), (HV / "host/GuidedRelay.ps1").read_text("utf-8-sig"))

    def test_project_scope(self):
        client = (SRC / "Claude-HostFiles/dev/client.in").read_text("utf-8")
        self.assertIn('enum=["projects"]', client)
        self.assertIn('tool("project_command"', client)
        self.assertIn('bytes.fromhex("PAIR_KEY")', client)


class HostExec(unittest.TestCase):
    def test_host_mode_and_guardrails(self):
        # Host execution is never a virtual project. Keep all original guard assertions
        # against an opted-in, registered directory without executing host commands.
        import tempfile
        sys.path.insert(0, str(SRC / "Claude-HostFiles"))
        import files as hf_files
        import project_shell as ps
        import grants

        with tempfile.TemporaryDirectory(dir=ROOT) as tmp:
            base = Path(tmp)
            proj_dir = base / "Projects"
            proj_dir.mkdir()
            with patch.object(hf_files, "PROJECTS", proj_dir), patch.object(hf_files,"BASE",base/"Bridge"), patch.object(hf_files,"VM",base/"Claude-HyperV"), \
                 patch.object(ps, "JOBS_DIR", base/"jobs"), patch.object(ps,"SHELL_DIR",base/"shell"), \
                 patch.object(ps.ctypes.windll.shell32, "IsUserAnAdmin", return_value=0), \
                 patch.object(ps.subprocess, "Popen", side_effect=AssertionError):
                self.assertNotIn("host", ps.dispatch("projects")["projects"])
                host = grants.create_project("host")
                grants.set_host_requests(host, True)
                work_dir = "sub"
                (host / work_dir).mkdir()
                (base/"Claude-HyperV/state").mkdir(parents=True) # the folder that is in use, wherever it is. A name alone says nothing
                (base/"Claude-HyperV/state/WS.id").touch()
                for bad_cwd, bad_cmd in [
                    (str(work_dir), "netsh interface ip show config"),
                    (str(work_dir), "Stop-VM -Name WS"),
                    (str(work_dir), "Stop-Process -Name mihomo -Force"),
                    (str(work_dir), "Start-Process cmd -Verb RunAs"),
                    (str(work_dir), rf"Get-Content '{base}\Claude-HyperV\state\WS.id'"),
                    (str(work_dir), r'Get-ItemProperty "HKCU:\Software\Microsoft\Windows\CurrentVersion\Internet Settings"'),
                    (r"C:\Claude-HyperV", "dir"),
                ]:
                    with self.assertRaises(ValueError, msg=bad_cmd):
                        ps.dispatch("run", project="host", execution="host", cwd=bad_cwd, command=bad_cmd)


if __name__ == "__main__":
    unittest.main()
