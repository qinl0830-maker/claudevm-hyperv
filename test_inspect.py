"""Offline signed protocol. The bookmark may select a read, never a command."""
import json
import os
import unittest
from unittest.mock import patch
import test_tools as fixtures
from test_tools import grants, ps, files


class Inspect(unittest.TestCase):
    def setUp(self):
        wire = self.wire = fixtures.Test()
        self.addCleanup(wire.doCleanups)
        wire.setUp()
        self.root = wire.project
        self.game = self.root/"resources/app/game"
        self.game.mkdir(parents=True)
        (self.game.parent/"package.json").write_text("do not execute or parse", encoding="ascii")
        (self.game/"one.js").write_bytes(b"one")
        (self.game/"two.JS").write_bytes(b"two!")
        (self.game/"x.js.map").write_bytes(b"not js")
        (self.game/"sub.js").mkdir()
        (self.game/"sub.js/hidden.js").write_bytes(b"nested")
        (self.game/"secret-settings.js").write_bytes(b"sensitive")
        (self.game/".hidden.js").write_bytes(b"hidden")
        (self.game/".env.js").write_bytes(b"a file for keys")  # stays closed. secret-settings.js is ordinary code since 1.4
        self.enterContext(patch.object(ps,"_backend",return_value=None))
        self.thread=self.enterContext(patch.object(ps.threading,"Thread"))
        self.addCleanup(self.thread.assert_not_called)

    def call(self,action="inspect",error=False,**kw):
        q=dict(id=1,method="tools/call",params=dict(name="project_command",arguments=dict(action=action,**kw)))
        r=self.wire.ctx["handle"](q)["result"]
        value=json.loads(r["content"][0]["text"])
        self.assertIs(r["isError"],error,value)
        self.assertEqual(self.wire.seen,[])
        return value

    def pin(self,p,previous=None):
        grants.select_current(p,grants.record(p),previous,True)

    def test_schema_and_only_project(self):
        tools=self.wire.ctx["handle"](dict(id=1,method="tools/list"))["result"]["tools"]
        spec=next(t for t in tools if t["name"]=="project_command")["inputSchema"]["properties"]
        self.assertIn("inspect",spec["action"]["enum"])
        self.assertEqual("string",spec["extension"]["type"])
        with patch.object(files,"read",side_effect=AssertionError("project content")):
            result=self.call(cwd="resources/app/game",extension="JS")
        self.assertEqual(self.root.name,result["project"])
        self.assertEqual("only_project",result["selection"])
        self.assertEqual("JavaScript / TypeScript",result["kind"])
        self.assertIn("resources/app/package.json",result["markers"])
        self.assertEqual({"count":3,"bytes":16,"extension":".js","recursive":False},result["files"])
        self.assertFalse(result["sandbox_available"])
        self.assertTrue(result["download_allowed"])
        self.assertFalse(result["host_requests"])
        self.assertNotIn(str(self.root),str(result))
        self.assertFalse(list(self.wire.root.glob("jobs/*")))

    def test_ambiguous_choose_unpin_and_no_implicit_execution(self):
        b=grants.create_project("同名项目 B")
        self.assertEqual(2,len(self.call()["choose_project"]))
        self.pin(self.root)
        mark=grants.record(self.root).stem
        self.assertEqual(mark,grants.read_current())
        self.assertEqual("current",self.call()["selection"])
        self.assertEqual(self.root.name,self.call("projects")["current_project"])
        self.assertEqual(b.name,self.call(project=b.name)["project"])
        with self.assertRaises(ValueError):self.pin(b)  # stale settings dialog
        self.call("run",command="Write-Output unused",error=True)
        self.call("select",project=b.name,error=True)
        self.assertEqual(mark,grants.read_current())
        self.pin(b,mark)
        self.assertEqual(b.name,self.call()["project"])
        self.assertFalse(self.call()["download_allowed"])
        self.assertFalse(self.call()["host_requests"])
        grants.select_current(b,grants.record(b),grants.record(b).stem,False)
        self.assertIsNone(grants.read_current())
        self.assertEqual(2,len(self.call()["choose_project"]))

    def test_stale_identity_not_reused(self):
        self.pin(self.root)
        identity=grants.record(self.root)
        self.root.rename(self.root.with_name(".moved"))
        self.root.mkdir()
        with self.assertRaises(ValueError):grants.select_current(self.root,identity,identity.stem,False)
        response=self.call()
        self.assertNotIn("files",response)
        self.assertEqual("stale",response["selection"])
        self.assertIsNone(self.call("projects")["current_project"])
        self.assertFalse(self.call(project=self.root.name)["download_allowed"])

    def test_no_execution_or_escape(self):
        for item in [dict(extension=x) for x in ["..js","*.js","",r"x\js","js:evil",1]] + [
            dict(cwd=s) for s in ["../outside","/resources","resources/../resources",r"D:\hidden",
                r"\\remote\share",r".\resources","resources:ads","node_modules","resources//app","resources/app/game/one.js",True]
        ]+[dict(command="@fetch jq"),dict(command="@ensure jq"),dict(execution="host"),dict(shell="cmd"),
            dict(request_id="d"*32),dict(job_id="f"*32),dict(timeout_sec=17),dict(project=""),
            dict(project="工作台源码"),dict(project="unregistered")]:
            with self.subTest(item=item):self.call(error=True,**item)
        self.call("projects",extension="js",error=True)
        self.call("run",extension="js",command="@fetch jq",project=self.root.name,error=True)

    def test_bound_and_hardlinks(self):
        os.link(self.game/"one.js",self.game/"duplicate.js")
        result=self.call(cwd=r"resources\app\game",extension=".js")
        self.assertEqual(2,result["files"]["count"])  # neither of the two names of the linked file
        self.assertEqual(13,result["files"]["bytes"])
        with patch.object(ps.project_profile,"MAX_INSPECT_ENTRIES",2):
            self.call(cwd="resources/app/game",error=True)

    def test_marker_scope_and_grants(self):
        p=self.root
        for sub in ("node_modules/example","packages/toolkit","packages/secret-app","packages/.aws","apps/site","gateways"):
            (p/sub).mkdir(parents=True)
            (p/sub/"pyproject.toml").touch()
        grants.set_review(p,True,grants.record(p),False)
        self.pin(p)
        result=self.call()
        self.assertTrue(result["review_only"])
        self.assertFalse(result["host_requests"])
        self.assertEqual(set(result["markers"]),{"resources/app/package.json","packages/toolkit/pyproject.toml","packages/secret-app/pyproject.toml"})
        self.assertEqual("Python、JavaScript / TypeScript",result["kind"])
        self.assertFalse(result["files"]["recursive"])
        self.assertEqual(0,result["files"]["count"])

    def test_missing_and_damaged_marker(self):
        self.pin(self.root)
        path=grants.current_file()
        path.write_bytes(b"bad")
        self.call(error=True)
        self.assertIsNone(self.call("projects")["current_project"])
        self.assertEqual(b"bad",path.read_bytes())
        self.assertEqual(self.root.name,self.call(project=self.root.name)["project"])
