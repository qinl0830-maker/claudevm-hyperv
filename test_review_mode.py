"""A project owner can require review independently of the wording of a request."""
import os
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch
import test_batch
from test_batch import f
import grants
import review_batches as rb
import project_shell as shell

class OwnerMode(unittest.TestCase):
    def setUp(self):
        self.batch=test_batch.Batch()
        self.addCleanup(self.batch.doCleanups)
        self.batch.setUp()
        self.base=self.batch.root
        self.project=self.batch.project
        self.other=f.PROJECTS/"Other"
        self.other.mkdir()
        self.p=self.project/"备忘.txt"
        self.p.write_text("时间 14:00",encoding="utf-8")

    def lock(self,root=None,expected=False):
        root=root or self.project
        grants.set_review(root,not expected,grants.record(root),expected)

    def call(self,method,**args):
        return f.perform(self.base,method,args)

    def test_no_writes_or_host_until_owner_releases(self):
        grants.set_host_requests(self.project,True)
        self.assertFalse(grants.review_only(self.project))
        self.lock()
        data=self.call("read_file",path="会务/备忘.txt")
        self.assertIn("14:00",data["text"])
        with self.assertRaisesRegex(ValueError,"审阅"):
            self.call("write_file",path="会务/新建.md",text="test",expected="new")
        with self.assertRaisesRegex(ValueError,"审阅"):
            self.call("write_file",path="会务/备忘.txt",text="test",expected=data["sha256"])
        with self.assertRaisesRegex(ValueError,"审阅"):
            self.call("edit_file",path="会务/备忘.txt",old="时间",new="开始",expected=data["sha256"])
        with self.assertRaisesRegex(ValueError,"审阅"):
            self.call("create_directory",path="会务/子文件夹")
        self.assertFalse((self.project/"子文件夹").exists())
        self.assertFalse(grants.host_requests(self.project))
        with self.assertRaisesRegex(ValueError,"审阅"):
            grants.set_host_requests(self.project,True)
        visible=shell.dispatch("projects")["projects"]
        self.assertTrue(visible["会务"]["review_only"])
        self.assertFalse(visible["Other"]["review_only"])
        self.call("write_file",path="Other/其他.md",text="private",expected="new")
        self.lock(expected=True)
        self.assertTrue(grants.host_requests(self.project))
        self.call("write_file",path="会务/新建.md",text="new",expected="new")
        self.assertEqual((self.project/"新建.md").read_bytes(),b"new")

    def test_approval_and_undo_remain_local(self):
        self.lock()
        preview=self.batch.preview()
        result=self.batch.local(preview,"apply",[0,1])
        self.assertEqual("applied",result["state"])
        self.assertEqual(self.batch.before[test_batch.NAMES[2]],self.batch.blobs()[test_batch.NAMES[2]])
        self.assertEqual("restored",self.batch.local(result,"undo")["state"])
        self.assertEqual(self.batch.before,self.batch.blobs())
        self.assertTrue(grants.review_only(self.project))

    def test_older_backup_is_not_a_direct_write_exception(self):
        old=self.p.read_bytes()
        reply=self.call("write_file",path="会务/备忘.txt",text="new",expected=f.digest(old))
        self.lock()
        with self.assertRaisesRegex(ValueError,"审阅"):
            self.call("restore_file",backup=reply["backup"])
        self.assertEqual(b"new",self.p.read_bytes())

    def test_case_alias_cannot_silently_turn_off_review(self):
        self.lock(self.other)
        self.assertTrue(grants.review_only(f.PROJECTS/"OTHER"))
        with self.assertRaisesRegex(ValueError,"审阅"):
            self.call("write_file",path="other/new.txt",text="test",expected="new")
        with self.assertRaisesRegex(ValueError,"变化"):
            self.lock(self.other)
        self.assertTrue(grants.review_only(self.other))
        with patch.object(rb,"WAIT",.2), rb.exclusive(), self.assertRaises(ValueError):
            self.lock(self.other,expected=True)
        with self.assertRaises(ValueError):
            grants.set_review(self.other,False,grants.record(self.project),True)
        self.assertTrue(grants.review_only(self.other))

    def test_policy_cannot_be_changed_by_the_bridge(self):
        self.lock()
        for method in ("set_review","grants","review_only","host_requests"):
            with self.assertRaises((ValueError,KeyError)):
                self.call(method,path="会务/备忘.txt",project="会务",enabled=False)
        self.assertTrue(grants.review_only(self.project))

    def test_making_a_fresh_project_still_works(self):
        self.lock()
        self.call("create_directory",path="新项目/文档")
        self.assertTrue((f.PROJECTS/"新项目"/"文档").is_dir())
        self.assertFalse(grants.review_only(f.PROJECTS/"新项目"))
