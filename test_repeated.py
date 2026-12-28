"""One explicit replace-all suggestion per file, verified through the public bridge."""
import sys, unittest, tempfile
from unittest.mock import patch
from pathlib import Path
from docx import Document
from demo_samples import samples, NAMES
ROOT=Path(__file__).resolve().parent
sys.path.insert(0,str(ROOT/"src/Claude-HostFiles"))
import files as f
import review_batches as batches

class ReplaceAll(unittest.TestCase):
    def setUp(self):
        root=Path(self.enterContext(tempfile.TemporaryDirectory(dir=ROOT)))
        self.enterContext(patch.multiple(f,BASE=root/"Bridge",PROJECTS=root/"Projects"))
        self.dir=f.PROJECTS/"会务"
        self.dir.mkdir(parents=True)
        samples(self.dir)
    def propose(self,path,old="14:00",new="15:30",target="*"):
        request=dict(path="会务/"+path.name,expected=f.digest(path.read_bytes()),old=old,new=new,target=target)
        return f.perform(f.PROJECTS.parent,"review_changes",dict(action="preview",project="会务",edits=[request]))
    def test_all_positions_explicit_and_restorable(self):
        path=self.dir/NAMES[0]
        doc=Document(path)
        doc.add_paragraph("提醒时间 14:00，开场 14:00。")
        doc.save(path)
        original=path.read_bytes()
        p=self.propose(path)
        self.assertEqual("ready",p["state"],p)
        row=p["files"][0]
        self.assertEqual(3,row["occurrences"])
        self.assertEqual(["Word · 第 2 段","Word · 第 4 段"],[x["position"] for x in row["changes"]])
        self.assertEqual(original,path.read_bytes())
        history=batches.guest("status","会务",batch_id=p["batch_id"])
        self.assertNotIn("提醒时间",str(history))
        result=batches.local(p["batch_id"],p["revision"],"apply",[0])
        self.assertEqual("written",result["files"][0]["state"])
        self.assertEqual("提醒时间 15:30，开场 15:30。",Document(path).paragraphs[3].text)
        batches.local(p["batch_id"],result["revision"],"undo")
        self.assertEqual(original,path.read_bytes())

    def test_excel_visible_text_only_keeps_numbers_formula_hidden_and_other_values(self):
        import xlsxwriter
        path=self.dir/"分组.xlsx"
        with xlsxwriter.Workbook(str(path),{"in_memory":True}) as w:
            sheet=w.add_worksheet("总表")
            sheet.write_row("A1",["14:00","14:00",14,'=IF(C1=14,"14:00",0)'])
            sheet.write("A2","14:00")
            sheet.set_row(1,None,None,{"hidden":True})
            sheet.set_column(1,1,None,None,{"hidden":True})
            second=w.add_worksheet("次表")
            second.write("C5","14:00")
            w.add_worksheet("隐藏表").hide()
        p=self.propose(path)
        self.assertEqual("ready",p["state"],p)
        self.assertEqual(["Excel · 总表!A1","Excel · 次表!C5"],[r["position"] for r in p["files"][0]["changes"]])
        batches.local(p["batch_id"],p["revision"],"apply",[0])
        import zipfile,xml.etree.ElementTree as ET
        with zipfile.ZipFile(path) as z:
            tree=ET.fromstring(z.read("xl/worksheets/sheet1.xml"))
            cells={e.get("r"):e for e in tree.findall(".//{*}c")}
            self.assertEqual("15:30",cells["A1"].findtext(".//{*}t"))
            self.assertEqual("s",cells["B1"].get("t"))
            self.assertEqual("s",cells["A2"].get("t"))
            self.assertEqual("14",cells["C1"].findtext("{*}v"))
            self.assertIn('"14:00"',cells["D1"].findtext("{*}f"))
            self.assertIn(b'15:30',z.read("xl/worksheets/sheet2.xml"))

    def test_text_all_code_with_bom_preserves_file_on_undo(self):
        path=self.dir/"viewer.js"
        data=b"\xef\xbb\xbfconst value = '14:00';\r\n// 14:00 and 14:00\r\n"
        path.write_bytes(data)
        self.assertEqual("skipped", self.propose(path,target="")["state"])
        p=self.propose(path)
        self.assertEqual("ready",p["state"],p)
        self.assertEqual(["文本 · 第 1 行","文本 · 第 2 行"],[x["position"] for x in p["files"][0]["changes"]])
        res=batches.local(p["batch_id"],p["revision"],"apply",[0])
        self.assertEqual(b"\xef\xbb\xbfconst value = '15:30';\r\n// 15:30 and 15:30\r\n",path.read_bytes())
        batches.local(p["batch_id"],res["revision"],"undo")
        self.assertEqual(data,path.read_bytes())

    def test_preview_multiple_slides_no_automatic_in_scope_widening(self):
        from pptx import Presentation
        from pptx.util import Inches
        path=self.dir/NAMES[2]
        deck=Presentation(path)
        slide=deck.slides.add_slide(deck.slide_layouts[6])
        slide.shapes.add_textbox(0,0,Inches(8),Inches(1)).text="第二处 14:00"
        deck.save(path)
        p=self.propose(path)
        row=p["files"][0]
        self.assertEqual(["PowerPoint · 第 1 页 · 第 1 段","PowerPoint · 第 2 页 · 第 1 段"],[x["position"] for x in row["changes"]])
        batches.local(p["batch_id"],p["revision"],"apply",[0])
        self.assertEqual(["开场时间 15:30","第二处 15:30"],[s.shapes[0].text for s in Presentation(path).slides])
    def test_automatic_batch_never_rewrites_fields_or_tracked_text(self):
        from docx.oxml import OxmlElement
        p=self.dir/NAMES[0]
        doc=Document(p)
        doc.paragraphs[1]._p.append(OxmlElement("w:fldSimple"))
        doc.save(p)
        self.assertEqual("skipped",self.propose(p)["state"])
    def test_no_surprise_when_lookup_fails_or_has_more_than_80_hits(self):
        path=self.dir/"正文.txt"
        for v in ("没有找到","14:00"*81):
            path.write_text(v,encoding="utf-8")
            self.assertEqual("skipped",self.propose(path)["state"])
        doc=Document()
        p=doc.add_paragraph()
        p.add_run("正常 14:00，另一处 14").bold=True
        p.add_run(":00")
        path=self.dir/"跨格式.docx"
        doc.save(path)
        self.assertEqual("skipped",self.propose(path)["state"])
