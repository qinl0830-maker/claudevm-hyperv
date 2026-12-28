"""Owner controls individual paragraphs, cells and text lines within one preview."""
import unittest
from unittest.mock import patch
from docx import Document
from pptx import Presentation
from pptx.util import Inches
from xlsxwriter import Workbook
import test_batch
from test_batch import f,NAMES
import review_batches as batches
import review_local
import copy_desk

class Selection(unittest.TestCase):
    def setUp(self):
        self.b=test_batch.Batch()
        self.addCleanup(self.b.doCleanups)
        self.b.setUp()
        root=self.b.project
        doc=Document(root/NAMES[0])
        doc.add_paragraph("另一场 14:00，提醒 14:00。")
        doc.save(root/NAMES[0])
        with Workbook(str(root/NAMES[1]),{"in_memory":True}) as book:
            tab=book.add_worksheet("日程")
            tab.write_row("A1",["14:00","14:00","14:00"])
            tab.write_formula("A2","=1+1")
        slides=Presentation(root/NAMES[2])
        slides.slides.add_slide(slides.slide_layouts[6]).shapes.add_textbox(
            Inches(1),Inches(1),Inches(6),Inches(2)).text="另一场 14:00"
        slides.save(root/NAMES[2])
        self.md=root/"时间.md"
        self.md.write_bytes(b"\xef\xbb\xbfA 14:00\r\nB 14:00\r\nC 14:00\r\n")
        self.paths=[root/n for n in NAMES]+[self.md]
        self.initial={p.name:p.read_bytes() for p in self.paths}
        self.picks={"0":[1],"1":[1],"2":[0],"3":[0,2]}

    def assert_parts(self,root):
        rows=[p.text for p in Document(root/NAMES[0]).paragraphs]
        self.assertIn("14:00",rows[1])
        self.assertEqual(2,rows[-1].count("15:30"))
        with f.fmt.package((root/NAMES[1]).read_bytes()) as z:
            self.assertIsNone(z.testzip())
            self.assertEqual([v for k,v,*_ in f.fmt.office(z,".xlsx")],["14:00","15:30","14:00","=1+1"])
        slides=Presentation(root/NAMES[2])
        self.assertEqual(["开场时间 15:30","另一场 14:00"],[s.shapes[0].text for s in slides.slides])
        self.assertEqual((root/self.md.name).read_bytes(),b"\xef\xbb\xbfA 15:30\r\nB 14:00\r\nC 15:30\r\n")

    def preview(self):
        edits=[dict(path="会务/"+p.name,expected=f.digest(p.read_bytes()),old="14:00",new="15:30",target="*") for p in self.paths]
        return self.b.mcp("preview",edits=edits)

    def test_release_some_groups_and_undo(self):
        item=self.preview()
        view=review_local.model(item["batch_id"])
        review_local.respond(view,dict(challenge=view["challenge"],action="apply",selected=[0,1,2,3],parts=self.picks))
        saved=self.b.mcp("status",batch_id=item["batch_id"])
        self.assertEqual(saved["state"],"applied")
        self.assert_parts(self.b.project)
        self.assertEqual([2,1,1,2],[x["occurrences"] for x in saved["files"]])
        result=self.b.local(saved,"undo")
        self.assertEqual(result["state"],"restored")
        self.assertEqual(self.initial,{p.name:p.read_bytes() for p in self.paths})

    def test_offline_copy_from_selected_groups(self):
        session=copy_desk.Session(self.b.root/"导出文件")
        item=session.preview(list(map(str,self.paths)),"14:00","15:30")
        session.handle(dict(action="export",ticket=item["ticket"],selected=[0,1,2,3],parts=self.picks))
        self.assert_parts(session.published)
        self.assertEqual(self.initial,{p.name:p.read_bytes() for p in self.paths})

    def test_unknown_empty_or_invalid_selection_never_expands(self):
        item=self.preview()
        for wrong in ({"0":[]},{"1":[2]},{"0":[-1]},{"0":[2]},{"0":[True]},{"0":[1,1]},
                      {"00":[0]},[1],{"0":None}):
            with self.subTest(value=wrong),self.assertRaises(ValueError):
                batches.local(item["batch_id"],item["revision"],"apply",[0],parts=wrong)
        self.assertEqual(self.initial,{p.name:p.read_bytes() for p in self.paths})
        self.assertEqual("ready",self.b.mcp("status",batch_id=item["batch_id"])["state"])

    def test_recomputed_fragments_must_match_preview(self):
        item=self.preview()
        change=batches._suggest
        def wrong(*args,**kwargs):
            data,parts=change(*args,**kwargs)
            parts["changes"][0]["after"]="另一份"
            return data,parts
        with patch.object(batches,"_suggest",side_effect=wrong):
            with self.assertRaisesRegex(ValueError,"预览"):
                batches.local(item["batch_id"],item["revision"],"apply",[0],parts={"0":[0]})
        self.assertEqual(self.initial,{p.name:p.read_bytes() for p in self.paths})
