"""Office integration through Windows bridge and local review, using only synthetic samples."""
import os
import sys
import json
import ctypes
from ctypes import wintypes
import unittest
import tempfile
from pathlib import Path
from contextlib import contextmanager
from unittest.mock import patch
from demo_samples import samples, NAMES, TARGETS

ROOT = Path(__file__).resolve().parent
HF = ROOT/"src/Claude-HostFiles"
sys.path.insert(0, str(HF))
import files as f


class Batch(unittest.TestCase):
    def setUp(self):
        self.root = Path(self.enterContext(tempfile.TemporaryDirectory(dir=ROOT)))
        self.projects = self.root/"Projects"
        self.project = self.projects/"会务"
        self.project.mkdir(parents=True)
        self.enterContext(patch.multiple(f,BASE=self.root/"Bridge",PROJECTS=self.projects))
        f.BASE.mkdir()
        samples(self.project)
        self.before = self.blobs()
        self.edits = [dict(path="会务/"+name,target=target,old="14:00",new="15:30",
                           expected=f.digest(self.before[name])) for name, target in zip(NAMES,TARGETS)]

    def blobs(self):
        return {name:(self.project/name).read_bytes() for name in NAMES}

    def mcp(self, action, **kwargs):
        return f.perform(self.root, "review_changes", dict(action=action,project="会务",**kwargs))

    def preview(self):
        return self.mcp("preview", edits=self.edits)

    def test_review_only_no_direct_commit(self):
        result = self.preview()
        self.assertEqual("ready", result["state"])
        self.assertEqual([e["path"] for e in self.edits], [r["path"] for r in result["files"]])
        for pos, row in zip(("第 2 段", "日程!C5", "第 1 页"), result["files"]):
            self.assertIn(pos, row["position"])
            self.assertIn("14:00", row["before"])
            self.assertIn("15:30", row["after"])
        self.assertEqual(self.before, self.blobs())
        self.assertFalse((f.BASE/"backups").exists())
        bid = result["batch_id"]
        self.assertEqual(bid, self.mcp("recent")["batches"][0]["batch_id"])
        self.assertEqual("ready", self.mcp("status",batch_id=bid)["state"])
        for op in ("apply", "undo", "cancel", "recover", "approve"):
            with self.assertRaises(ValueError):
                self.mcp(op,batch_id=bid)
        with self.assertRaisesRegex(ValueError,"审阅"):
            f.perform(self.root,"edit_file",self.edits[0])
        self.assertEqual(self.before, self.blobs())

    def local(self,batch,action,selected=None):
        import review_batches
        return review_batches.local(batch["batch_id"],batch["revision"],action,selected)

    def test_apply_and_restore_every_byte(self):
        from docx import Document
        from pptx import Presentation
        preview = self.preview()
        applied = self.local(preview,"apply",[0,1,2])
        self.assertEqual("applied", applied["state"],applied)
        self.assertEqual(["written"]*3,[r["state"] for r in applied["files"]])
        self.assertIn("15:30",Document(self.project/NAMES[0]).paragraphs[1].text)
        self.assertEqual("开场时间 15:30",Presentation(self.project/NAMES[2]).slides[0].shapes[0].text)
        xlsx=f.perform(self.root,"read_file",dict(path="会务/"+NAMES[1]))["text"]
        self.assertIn("15:30",xlsx)
        self.assertIn("=1+1",xlsx)
        with self.assertRaises(ValueError):
            self.local(preview,"apply",[0])
        result=self.local(applied,"undo")
        self.assertEqual("restored",result["state"],result)
        self.assertEqual(self.before,self.blobs())

    def test_conflict_before_any_writes_then_exclude(self):
        preview = self.preview()
        (self.project/NAMES[1]).write_bytes(b"edited by another person")
        seen = self.blobs()
        blocked=self.local(preview,"apply",[0,1,2])
        self.assertEqual("ready",blocked["state"])
        self.assertIn("版本",blocked["files"][1]["reason"])
        self.assertEqual(seen,self.blobs())
        applied=self.local(blocked,"apply",[0,2])
        self.assertEqual(["written","excluded","written"],[r["state"] for r in applied["files"]])
        self.assertEqual(seen[NAMES[1]],(self.project/NAMES[1]).read_bytes())
        self.assertEqual("restored",self.local(applied,"undo")["state"])
        self.assertEqual(seen,self.blobs())

    def test_undo_refuses_after_newer_change(self):
        applied=self.local(self.preview(),"apply",[0,1,2])
        (self.project/NAMES[0]).write_bytes(b"user version")
        seen = self.blobs()
        stopped=self.local(applied,"undo")
        self.assertEqual("applied",stopped["state"])
        self.assertIn("版本",stopped["files"][0]["reason"])
        self.assertEqual(seen,self.blobs())

    def test_unsupported_types_and_skips_explained(self):
        from docx import Document
        import shutil
        doc = Document()
        p=doc.add_paragraph()
        p.add_run("14:").bold=True
        p.add_run("00")
        doc.save(self.project/NAMES[0])
        self.edits[0].update(expected=f.digest((self.project/NAMES[0]).read_bytes()),target="document:p1")
        self.edits[1].update(target="日程!D5",old="=1+1")
        self.edits[2].update(path="会务/开场.pptm")
        self.edits.append(dict(self.edits[1],path="会务/其他.txt",old="14:00",expected=f.digest(b"14:00 14:00")))
        (self.project/"其他.txt").write_bytes(b"14:00 14:00")
        for word, rec in zip(("样式","公式","宏","唯一"), self.preview()["files"]):
            self.assertEqual("skipped",rec["state"])
            self.assertIn(word,rec["reason"])
        with self.assertRaises(ValueError):
            self.mcp("preview",edits=[dict(self.edits[0],path="其他项目/文件.txt")])

    def test_skip_readonly_lock_failures(self):
        import stat
        p=self.project/NAMES[2]
        try:
            p.chmod(stat.S_IREAD)
            result=self.preview()
            self.assertEqual("skipped",result["files"][2]["state"])
            self.assertIn("只读",result["files"][2]["reason"])
            self.assertEqual("cancelled",self.local(result,"cancel")["state"])
        finally:
            p.chmod(stat.S_IWRITE)
        preview = self.preview()
        with locked(p):
            blocked=self.local(preview,"apply",[0,1,2])
            self.assertEqual("ready",blocked["state"])
            self.assertIn("占用",blocked["files"][2]["reason"])
            self.assertEqual(self.before,self.blobs())

    def test_real_lock_when_second_write_starts_undo_also(self):
        from contextlib import ExitStack
        batch=self.preview()
        with ExitStack() as stack:
            stack.enter_context(while_saving(1,lambda: stack.enter_context(locked(self.project/NAMES[1]))))
            failed=self.local(batch,"apply",[0,1,2])
        self.assertEqual("ready",failed["state"],failed)
        self.assertEqual(self.before,self.blobs())
        applied=self.local(failed,"apply",[0,1,2])
        self.assertEqual("applied",applied["state"])
        changed=self.blobs()
        with ExitStack() as stack:
            stack.enter_context(while_saving(1,lambda: stack.enter_context(locked(self.project/NAMES[1]))))
            refused=self.local(applied,"undo")
        self.assertEqual("applied",refused["state"],refused)
        self.assertEqual(changed,self.blobs())
        self.assertEqual("restored",self.local(refused,"undo")["state"])
        self.assertEqual(self.before,self.blobs())

    def test_compensation_failure_then_recovery(self):
        from contextlib import ExitStack
        preview=self.preview()
        with ExitStack() as stack:
            def hold_both():
                for name in NAMES[:2]:
                    stack.enter_context(locked(self.project/name))
            stack.enter_context(while_saving(1,hold_both))
            failed=self.local(preview,"apply",[0,1,2])
            self.assertEqual("manual",failed["state"])
            self.assertEqual("manual",failed["files"][0]["state"])
        restored=self.local(failed,"recover")
        self.assertEqual("ready",restored["state"])
        self.assertEqual(self.before,self.blobs())

    def test_new_review_holds_older_undo(self):
        applied=self.local(self.preview(),"apply",[0])
        saved=self.blobs()
        new=dict(self.edits[0],old="15:30",new="17:00",expected=f.digest(saved[NAMES[0]]))
        newer=self.mcp("preview",edits=[new])
        self.assertEqual("ready",newer["state"])
        stopped=self.local(applied,"undo")
        self.assertEqual(f.digest(saved[NAMES[0]]),f.digest(self.blobs()[NAMES[0]]))
        self.assertEqual("applied",stopped["state"])
        self.assertIn("审阅",stopped["files"][0]["reason"])
        self.local(newer,"cancel")
        self.assertEqual("restored",self.local(stopped,"undo")["state"])
        self.assertEqual(self.before,self.blobs())

    def test_no_claim_on_equal_version_written_by_another_process(self):
        import review_batches as rb
        preview=self.preview()
        original=rb._read(preview["batch_id"])
        theirs=rb._blob(original,1,"proposed")
        p=self.project/NAMES[1]
        with while_saving(1,lambda:p.write_bytes(theirs)):
            result=self.local(preview,"apply",[0,1,2])
        self.assertEqual(theirs,p.read_bytes())
        self.assertEqual(self.before[NAMES[0]],self.blobs()[NAMES[0]])
        self.assertEqual("manual",result["state"])
        self.assertEqual("manual",self.local(result,"recover")["state"])
        self.assertEqual(theirs,p.read_bytes())
        p.write_bytes(self.before[NAMES[1]])
        again=self.local(self.mcp("status",batch_id=preview["batch_id"]),"recover")
        self.assertEqual("ready",again["state"])

    def test_overlapping_text_is_ambiguous(self):
        (self.project/"示例.txt").write_bytes(b"aaa")
        edit=dict(path="会务/示例.txt",expected=f.digest(b"aaa"),old="aa",new="b")
        self.assertEqual("skipped",self.mcp("preview",edits=[edit])["state"])

    def test_open_project_when_first_change_skipped(self):
        import review_local as ui
        self.edits[0]["path"]="会务/未包含/缺失.docx"
        view=ui.model(self.preview()["batch_id"])
        with patch.object(os,"startfile") as open_folder:
            ui.respond(view,dict(challenge=view["challenge"],action="project"))
            open_folder.assert_called_once_with(str(self.project),"explore")

    def test_process_died_after_replace_before_ack(self):
        import subprocess
        preview=self.preview()
        bid=preview["batch_id"]
        for action in ("apply","undo"):
            before=self.blobs()
            code = r"""
import sys
from pathlib import Path
root, bid, action, revision = sys.argv[1:]
sys.path.insert(0, str(Path.cwd()/"src/Claude-HostFiles"))
import files, review_batches, os
files.BASE=Path(root)/"Bridge"
files.PROJECTS=Path(root)/"Projects"
def cut(event, args):
    if event=="claudevm.review.after_replace" and args[0]==1:
        os._exit(67)
sys.addaudithook(cut)
review_batches.local(bid,int(revision),action,[0,1,2])
"""
            proc=subprocess.run([sys.executable,"-B","-c",code,str(self.root),bid,action,str(preview["revision"])],
                                cwd=ROOT,timeout=60,creationflags=subprocess.CREATE_NO_WINDOW)
            self.assertEqual(67,proc.returncode)
            self.assertNotEqual(before,self.blobs())
            record=self.mcp("status",batch_id=bid)
            self.assertEqual("applying" if action=="apply" else "undoing",record["state"])
            resume=self.local(record,"recover")
            self.assertEqual(before,self.blobs())
            if action=="apply":
                preview=self.local(resume,"apply",[0,1,2])
            else:
                self.assertEqual("restored",self.local(resume,"undo")["state"])
                self.assertEqual(self.before,self.blobs())


@contextmanager
def locked(p):
    kernel = ctypes.WinDLL("kernel32",use_last_error=True)
    op=kernel.CreateFileW
    op.argtypes=(wintypes.LPCWSTR,wintypes.DWORD,wintypes.DWORD,wintypes.LPVOID,
                 wintypes.DWORD,wintypes.DWORD,wintypes.HANDLE)
    op.restype=wintypes.HANDLE
    close=kernel.CloseHandle
    close.argtypes=(wintypes.HANDLE,)
    handle=op(str(p),0x80000000,1,None,3,0x80,None)
    if handle==wintypes.HANDLE(-1).value:
        raise ctypes.WinError(ctypes.get_last_error())
    try:
        yield
    finally:
        close(handle)


@contextmanager
def while_saving(index,callback):
    flag=[True]
    def observe(event,args):
        if flag[0] and event=="claudevm.review.before_replace" and args[0]==index:
            flag[0]=False
            callback()
    sys.addaudithook(observe)
    try:
        yield
    finally:
        flag[0]=False


class GuestBoundary(unittest.TestCase):
    def test_paired_wire_previews_text_cannot_approve_or_bypass(self):
        import test_tools
        wire=test_tools.Test()
        self.addCleanup(wire.doCleanups)
        wire.setUp()
        p = wire.project/"公告.txt"
        p.write_text("14:00",encoding="utf8")
        digest=f.digest(p.read_bytes())
        path=wire.project.name+"/公告.txt"
        def call(name,**args):
            answer=wire.ctx["handle"](dict(id=1,method="tools/call",params=dict(name=name,arguments=args)))["result"]
            return answer["isError"],json.loads(answer["content"][0]["text"])
        tools=wire.ctx["handle"](dict(id=1,method="tools/list"))["result"]["tools"]
        schema=next(row["inputSchema"] for row in tools if row["name"]=="review_changes")
        self.assertCountEqual(["preview","status","recent"],schema["properties"]["action"]["enum"])
        edit=dict(path=path,expected=digest,old="14:00",new="15:30")
        error,staged=call("review_changes",action="preview",project=wire.project.name,edits=[edit])
        self.assertFalse(error,staged)
        self.assertEqual("ready",staged["state"])
        self.assertTrue(call("review_changes",action="apply",project=wire.project.name,batch_id=staged["batch_id"])[0])
        self.assertTrue(call("write_file",path=path,text="X",expected=digest)[0])
        self.assertTrue(call("edit_file",**edit)[0])
        self.assertEqual(b"14:00",p.read_bytes())
        self.assertFalse(wire.seen)

    def test_one_confirmation_binds_exact_selection_and_history(self):
        # A guest can request a preview. It cannot drive this owner UI or issue a save token.
        import test_tools
        import review_local
        wire=test_tools.Test()
        self.addCleanup(wire.doCleanups)
        wire.setUp()
        self.assertEqual([],review_local.model()["history"])
        p = wire.project/"会务.txt"
        p.write_bytes(b"14:00")
        change = dict(path=wire.project.name+"/会务.txt",expected=f.digest(p.read_bytes()),old="14:00",new="15:30")
        f.perform(f.BASE.parent,"review_changes",dict(action="preview",project=wire.project.name,edits=[change]))
        model=review_local.model()
        self.assertEqual(1,len(model["history"]))
        self.assertEqual("ready",model["current"]["state"])
        accept={"action":"apply","selected":[0],"challenge":"forged"}
        with self.assertRaises(ValueError):
            review_local.respond(model,accept)
        self.assertEqual(b"14:00",p.read_bytes())
        review_local.respond(model,dict(accept,challenge=model["challenge"]))
        self.assertEqual(b"15:30",p.read_bytes())
        with self.assertRaises(ValueError):
            review_local.respond(model,dict(accept,challenge=model["challenge"]))
        updated=review_local.model()
        self.assertEqual("applied",updated["current"]["state"])
        review_local.respond(updated,dict(action="undo",challenge=updated["challenge"]))
        self.assertEqual(b"14:00",p.read_bytes())
