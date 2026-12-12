"""Exercise MCP -> dispatcher through the offline loopback fixture, never start a real VM."""
import json
import unittest
from unittest.mock import patch
import test_tools as fixtures
from test_tools import ps, grants, portable_tools, vf


class Ready(unittest.TestCase):
    def setUp(self):
        self.wire = fixtures.Test()
        self.addCleanup(self.wire.doCleanups)
        self.wire.setUp()
        self.proj = self.wire.project
        self.call = self.wire.fetch
        self.tools = self.wire.tools
        self.enterContext(patch.object(ps,"JOBS_DIR",self.wire.root/"jobs"))
        self.enterContext(patch.object(ps,"_gate",ps.threading.Lock()))
        self.enterContext(patch.object(ps,"_active",{}))
        self.thread = self.enterContext(patch.object(ps.threading,"Thread"))

    def local(self, name, valid=True):
        lib = portable_tools.LIBRARY
        lib.mkdir(exist_ok=True)
        (lib/(name+".exe")).write_bytes(self.wire.data)
        (lib/(name+".exe.sha256")).write_text(self.wire.want if valid else "0"*64,encoding="ascii")

    def test_guest_to_verification(self):
        error, reply = self.call("@ensure jq")
        self.assertFalse(error,reply)
        self.assertTrue(reply["downloaded"])
        self.assertEqual(reply["tool_check"]["executable"],"jq.exe")
        self.assertEqual(self.wire.seen.count("github.com"),1)
        payload = self.thread.call_args.kwargs["args"][3]
        self.assertIn("Get-FileHash",payload)
        self.assertIn("--version",payload)
        self.assertIn(self.wire.want,payload)
        self.assertEqual(self.call("@recent")[1]["recent"][0]["job_id"],reply["job_id"])

    def test_offline_alias(self):
        self.wire.permission.unlink()
        self.local("node")
        self.assertIn("local-node",self.call("@tools 语法检查")[1]["offline_installable"])
        error, result = self.call("@ensure node")
        self.assertFalse(error,result)
        self.assertEqual(result["tool_check"]["executable"],"local-node.exe")
        self.assertFalse(self.wire.seen)

    def test_existing_pinned_program(self):
        self.wire.permission.unlink()
        (self.tools/"jq.exe").write_bytes(self.wire.data)
        error, result = self.call("@ensure jq.exe")
        self.assertFalse(error,result)
        self.assertEqual(result["tool_check"]["source"],"installed")
        self.assertFalse(self.wire.seen)

    def test_cache_without_permission(self):
        self.wire.permission.unlink()
        self.wire.zip_asset("dust")
        vf._archive(self.tools,vf.CATALOG["dust"]).write_bytes(self.wire.data)
        self.assertIn("dust",self.call("@tools dust")[1]["cache_candidates"])
        error,result = self.call("@ensure dust")
        self.assertFalse(error,result)
        self.assertEqual(result["tool_check"]["source"],"verified_cache")
        self.assertEqual((self.tools/"dust.exe").read_bytes(),b"MZfake")
        self.assertFalse(self.wire.seen)

    def test_invalid_sources_do_not_trigger_download(self):
        vf._archive(self.tools,vf.CATALOG["dust"]).write_bytes(b"bad")
        self.local("jq",False)
        self.assertTrue(self.call("@ensure dust")[0])
        self.assertTrue(self.call("@ensure jq")[0])
        (self.tools/"jq.exe").write_bytes(b"tampered")
        self.assertTrue(self.call("@ensure jq")[0])
        self.assertEqual((self.tools/"jq.exe").read_bytes(),b"tampered")
        self.assertFalse(self.wire.seen)
        self.thread.assert_not_called()

    def test_gate_closed(self):
        self.wire.permission.unlink()
        self.assertTrue(self.call("@ensure jq")[0])
        self.assertFalse(self.wire.seen)
        self.thread.assert_not_called()

    def test_bad_exit_stops(self):
        self.wire.answers[1]="1.1.1.1"
        self.assertTrue(self.call("@ensure jq")[0])
        self.assertNotIn("github.com",self.wire.seen)
        self.assertFalse((self.tools/"jq.exe").exists())
        self.thread.assert_not_called()

    def test_no_download_on_verify(self):
        for bad in ("@verify jq","@ensure xyz","@ensure ../jq","@ensure jq;test",
                    "@ensure jq\ncalc", "@ensure jq --foo", "@ensure", "@ensure https://example.org"):
            self.assertTrue(self.call(bad)[0],bad)
        self.assertFalse(self.wire.seen)
        self.thread.assert_not_called()

    def test_sandbox_missing(self):
        with patch.object(ps,"_backend",return_value=None):
            self.assertFalse(self.call("@doctor")[1]["sandbox_available"])
            self.assertTrue(self.call("@ensure jq")[0])
        self.assertFalse(self.wire.seen)
        self.thread.assert_not_called()

    def test_gui_without_cli(self):
        system = self.wire.root / "mockWindows"
        (system / "System32").mkdir(parents=True)
        with patch.object(ps, "WIN", system), patch.object(ps, "_find_wsb", return_value=None):
            self.assertIn("未找到 wsb.exe", self.call("@doctor")[1]["hint"])
            (system / "System32/WindowsSandbox.exe").touch()
            self.assertEqual("classic", self.call("@doctor")[1]["sandbox_backend"])
            self.assertTrue(self.call("@doctor")[1]["sandbox_available"])
            (system / "System32/WindowsSandbox.exe").unlink()
            for cmd in ("@install node", "@ensure jq", "@verify jq", "echo lab"):
                self.assertTrue(self.call(cmd)[0])
        self.assertFalse(self.wire.seen)
        self.thread.assert_not_called()

    def test_unknown_after_restart(self):
        for state in ("queued","preparing","starting_sandbox","running"):
            info = ps._reported(dict(state=state, owner="previous", sandbox_id="private"))
            self.assertEqual(info["state"],"unknown")
            self.assertNotIn("private",json.dumps(info))
        self.assertEqual(ps._reported(dict(state="completed"))["state"],"completed")
        self.thread.assert_not_called()

    def test_history_is_scoped_and_bounded(self):
        for i in range(8):
            path = ps.JOBS_DIR/f"{i:032x}"
            path.mkdir(parents=True)
            ps._save_state(path,dict(project=self.proj.name,project_ref=grants.record(self.proj).stem,
                              state="completed",job_id=path.name,error="sample private text"))
        result = self.call("@recent")[1]
        self.assertEqual(len(result["recent"]),5)
        self.assertNotIn("private",json.dumps(result))
        self.proj.rename(self.proj.with_name("other"))
        self.proj.mkdir()
        self.assertEqual(self.call("@recent")[1]["recent"],[])
        self.thread.assert_not_called()

    def test_create_without_grant(self):
        child = grants.create_project("项目 B")
        self.assertFalse(grants.allowed(child))
        for bad in ("项目 B", "工作台源码", "node_modules", "x/y", "..", ".env", "用户密码", "NUL", "D:\\other"):
            with self.assertRaises((ValueError,OSError)):
                grants.create_project(bad)
        self.assertEqual(list(child.iterdir()),[])
