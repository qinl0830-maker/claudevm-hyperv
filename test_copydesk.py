"""Public local window contract. Temporary synthetic source documents only."""
import unittest,sys,tempfile,os
from pathlib import Path
from unittest.mock import patch
from demo_samples import samples,NAMES
ROOT=Path(__file__).resolve().parent
HF=ROOT/"src/Claude-HostFiles"
sys.path.insert(0,str(HF))
import files as f
import copy_desk

class Desk(unittest.TestCase):
    def setUp(self):
        self.root=Path(self.enterContext(tempfile.TemporaryDirectory(dir=ROOT)))
        self.docs=self.root/"部门年度 说明会"
        self.docs.mkdir()
        samples(self.docs)
        self.inputs=[self.docs/n for n in NAMES]
        self.out=self.root/"导出文件"
        self.session=copy_desk.Session(self.out)
    def snapshots(self):
        return {p.name:p.read_bytes() for p in self.docs.iterdir()}
    def preview(self,old="14:00",new="15:30",paths=None):
        return self.session.handle(dict(action="preview",paths=list(map(str,paths or self.inputs)),old=old,new=new))
    def export(self,preview,selected=(0,2)):
        return self.session.handle(dict(action="export",ticket=preview["ticket"],selected=list(selected)))
    def test_select_two_from_real_paths_without_staging_source(self):
        from docx import Document
        from pptx import Presentation
        before=self.snapshots()
        p=self.preview()
        self.assertFalse(self.out.exists())
        self.assertEqual(before,self.snapshots())
        self.assertEqual([f.name for f in self.inputs],[r["path"] for r in p["files"]])
        self.assertEqual(["ready"]*3,[r["state"] for r in p["files"]])
        result=self.export(p)
        self.assertEqual("exported",result["state"])
        outputs=list(self.out.iterdir())
        self.assertEqual(1,len(outputs))
        dest=outputs[0]
        self.assertEqual({NAMES[0],NAMES[2]},{p.name for p in dest.iterdir()})
        self.assertEqual("说明会将于 15:30 开始，请提前十分钟入场。",Document(dest/NAMES[0]).paragraphs[1].text)
        self.assertEqual("开场时间 15:30",Presentation(dest/NAMES[2]).slides[0].shapes[0].text)
        self.assertEqual(before,self.snapshots())

    def test_new_version_stops_whole_selection_even_if_expected_content_matches(self):
        p=self.preview()
        data=self.inputs[2].read_bytes()
        os.replace(self.inputs[0],self.docs/"改名.docx")
        with self.assertRaisesRegex(ValueError,"版本|占用|变化"):
            self.export(p)
        self.assertFalse(self.out.exists())
        self.assertEqual(data,self.inputs[2].read_bytes())
    def test_replacement_with_other_content_and_file_currently_writable(self):
        p=self.preview()
        before=self.inputs[0].read_bytes()
        with self.inputs[2].open("rb+") as other:
            with self.assertRaisesRegex(ValueError,"版本|占用|变化"):
                self.export(p)
        p=self.preview()
        self.inputs[2].write_bytes(b"some newer revision")
        with self.assertRaisesRegex(ValueError,"版本|占用|变化"):
            self.export(p)
        self.assertEqual(before,self.inputs[0].read_bytes())
        self.assertFalse(self.out.exists())
    def test_stale_double_click_wrong_row_and_projection_only_checks_selected(self):
        first=self.preview()
        second=self.preview(new="18:00")
        with self.assertRaises(ValueError):self.export(first)
        for ids in ([True],[1,1],[2,-1],[0,8],[]):
            with self.assertRaises(ValueError):self.export(second,ids)
        self.inputs[1].write_bytes(b"updated, not requested")
        r=self.export(second)
        with self.assertRaises(ValueError):self.export(second)
        self.assertEqual(2,r["count"])
        self.assertEqual(1,len(list(self.out.iterdir())))

    def test_saved_copy_keeps_download_mark(self):
        zone=Path(str(self.inputs[0])+":Zone.Identifier")
        zone.write_bytes(b"[ZoneTransfer]\r\nZoneId=3\r\nHostUrl=https://source.invalid/sample\r\n")
        result=self.export(self.preview(),[0])
        first=Path(result["directory"])/NAMES[0]
        label=Path(str(first)+":Zone.Identifier")
        self.assertTrue(label.exists(),"Internet zone must not disappear on export")
        self.assertIn(b"ZoneId=3",label.read_bytes())
        self.assertNotIn(b"HostUrl",label.read_bytes())
    def test_unsupported_missing_duplicate_unc_and_executable_do_not_participate(self):
        cases=[self.inputs[0],self.inputs[0],self.docs/"demo.xlam",self.docs/"run.ps1",
               r"\\invalid.local\share\never-open.docx",self.docs/"file.txt:stuff",self.docs/"fake.docx"]
        p=self.preview(paths=cases)
        self.assertEqual(["ready"]+["skipped"]*6,[r["state"] for r in p["files"]])
        with self.assertRaises(ValueError):self.export(p,[0,2])
        self.assertFalse(self.out.exists())
        self.assertEqual(1,self.export(p,[0])["count"])
    def test_local_only_never_accept_change_to_destination_or_other_verbs(self):
        for verb in ["run","shell","overwrite","save","read_file","review_changes","apply"]:
            with self.assertRaises(ValueError):self.session.handle(dict(action=verb))
        self.assertFalse(self.out.exists())

    def test_window_channel_emits_four_newline_delimited_views_and_never_auto_saves(self):
        from io import BytesIO
        import json
        def stream(*requests):
            src=BytesIO(b"".join(json.dumps(x).encode()+b"\n" for x in requests))
            dst=BytesIO()
            copy_desk.serve(src,dst,self.session)
            return [json.loads(x) for x in dst.getvalue().splitlines()]
        rows=stream(dict(action="preview",paths=list(map(str,self.inputs)),old="14:00",new="15:30"),
                    dict(action="export",ticket="not-current",selected=[0,1]),
                    dict(action="clear"))
        self.assertEqual(["ready","preview","error","cleared"],[r["state"] for r in rows])
        self.assertNotIn(str(self.inputs[0]),str(rows))
        with self.assertRaises(ValueError):self.export(rows[1])
        self.assertFalse(self.out.exists())
