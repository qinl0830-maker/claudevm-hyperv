"""The desktop and windows-files must count the same items without opening them."""
from pathlib import Path
import sys,tempfile,unittest,os
from unittest.mock import patch
ROOT=Path(__file__).resolve().parent
sys.path.insert(0,str(ROOT/"src/Claude-HostFiles"))
sys.path.insert(0,str(ROOT/"trial"))
import files


class Metadata(unittest.TestCase):
    def setUp(self):
        self.enterContext(patch.dict(os.environ, CVM_STRICT="1"))
        from project_profile import details
        self.details=details
        self.dir=Path(self.enterContext(tempfile.TemporaryDirectory(dir=ROOT)))/"数据"
        self.dir.mkdir()
        for d in ["game","node_modules","secret","邻居","apps",".git"]:
            (self.dir/d).mkdir()
        (self.dir/"README.md").write_bytes(b"Test")
        (self.dir/".env").write_bytes(b"hidden")
        (self.dir/"game/中文.js").write_bytes(b"1234")
        (self.dir/"game/File.JS").write_bytes(b"ABC")
        (self.dir/"game/测试.txt").write_bytes(b"x")
        (self.dir/"game/other").write_bytes(b"12")

    def test_rollup_and_scope(self):
        with patch.object(Path,"read_bytes",side_effect=AssertionError("read file")):
            flat=self.details(self.dir,"",None,display=True)
            self.assertEqual(flat["folders"],["apps","game","secret","邻居"]) # ordinary names, until 1.3 two of them were left out without a word
            ext=self.details(self.dir,"game",".JS")
            self.assertEqual(ext['files'],dict(count=2,bytes=7,extension=".js",recursive=False))
            all_files=self.details(self.dir,"game",None,display=True)
            self.assertEqual(all_files["files"]["bytes"],10)
            self.assertEqual(all_files["files"]["count"],4)
            self.assertNotIn("folders",ext)
            self.assertEqual(all_files["types"][0],dict(name=".js",count=2,bytes=7))
            self.assertNotIn("other",str(all_files))

    def test_standard_profile_accepts_ordinary_git_metadata(self):
        with patch.dict(os.environ, CVM_STRICT="0"), patch.dict(files._mode, clear=True):
            self.enterContext(patch.object(files, "BASE", self.dir.parent/"bridge"))
            self.assertFalse(files.strict())
            self.assertEqual(self.details(self.dir, ".git", None, display=True)["cwd"], ".git")

    def test_denied_roots_or_relative_segments(self):
        for cwd in ["gateways",".git","../数据",r"\\external.example\location","./game","game/../game","game/"]:
            with self.subTest(cwd=cwd), self.assertRaises(ValueError):
                self.details(self.dir,cwd,None,display=True)

    def test_changing_folder_discards_result(self):
        import project_profile as profile
        scan=profile._visible_entries
        def changing(folder,limit):
            yield from scan(folder,limit)
            if limit>256:
                folder.rename(self.dir.with_name("previous"))
                folder.mkdir()
        with patch.object(profile,"_visible_entries",changing), self.assertRaises(ValueError):
            self.details(self.dir,"",None,display=True)

    def test_desktop_request_rejects_remote_or_arbitrary_roots_without_contact(self):
        import project_sample
        with patch.object(files.policy,"local",side_effect=AssertionError("touched a path")):
            for path in ["bad",r"\\server\user",r"//server/folder","Z:/",r"Z:\Windows",r"Z:\some\.git\user",r"Z:\A\..\test"]:
                with self.subTest(path=path), self.assertRaises(ValueError):
                    project_sample.check_user_root(path)
