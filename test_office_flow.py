"""The whole way of an Office task on everyday files: preview, choose, save, conflict, undo, a failed undo, and taking the undo back.

Files are read and compared as packages. How WPS shows them is tested by test_native/office_wps.py, Microsoft Office is not tested."""
import base64, hashlib, io, os, re, subprocess, sys, tempfile, time, unittest, zipfile
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from unittest.mock import patch
ROOT = Path(__file__).resolve().parent
sys.path[:0] = [str(next((ROOT/"src").rglob("relay.py")).parent), str(ROOT/"test_native")]
import files as f
import copies, grants, review_batches as rb, review_local
from docx import Document
from openpyxl import load_workbook
from pptx import Presentation
import office_samples as made
from office_samples import NAMES, bones, parts
from test_batch import locked, while_saving
FIXTURE = os.environ.get("CVM_REVIEW", "")
WORD, BOOK, SHOW = NAMES


class Base(unittest.TestCase):
    def setUp(self):
        self.root = Path(self.enterContext(tempfile.TemporaryDirectory(dir=ROOT))); self.dir = self.root/"Projects/采购"; self.dir.mkdir(parents=True)
        self.enterContext(patch.multiple(f, BASE=self.root/"inst/Bridge", PROJECTS=self.dir.parent)); f.BASE.mkdir(parents=True); made.samples(self.dir)
        self.first = self.blobs()

    def blobs(self): return {n: (self.dir/n).read_bytes() for n in NAMES}
    def call(self, name, **args): return f.perform(f.BASE.parent, name, args)
    def sha(self, name): return f.digest((self.dir/name).read_bytes())
    def edit(self, name, target, old, new): return dict(path="采购/"+name, expected=self.sha(name), target=target, old=old, new=new)
    def preview(self, *edits): return self.call("review_changes", action="preview", project="采购", edits=list(edits))
    def local(self, batch, action, selected=None, picks=None): return rb.local(batch["batch_id"], batch["revision"], action, selected, picks)
    def where(self, name, text):
        rows = re.findall(r"\[(.*?)\] (.*)", self.call("read_file", path="采购/"+name)["text"]); return next(k for k, v in rows if text in v)

    def hand_in(self, name, data, expected=None, **more):
        ticket = os.urandom(16).hex()
        for at in range(0, len(data), copies.PART): copies.part(ticket, at, base64.b64encode(data[at:at+copies.PART]).decode())
        return self.call("copy_file", step="save", path="采购/"+name, expected=expected or self.sha(name), ticket=ticket, sha256=f.digest(data), **more)

    def only_words_changed(self, name, changed):
        """Every other part is identical to the byte, and the changed parts differ in nothing but words."""
        old, new = parts(self.first[name]), parts((self.dir/name).read_bytes()); self.assertEqual(list(old), list(new))
        self.assertEqual(sorted(changed), sorted(k for k in old if old[k] != new[k]))
        for k in changed:
            if k != "xl/workbook.xml": self.assertEqual(bones(old[k]), bones(new[k]), k)


class Words(Base):
    def everyday(self):
        w = lambda text: self.where(WORD, text)
        return [self.edit(WORD, w("甲方："), "海川家居有限公司", "海川家居（上海）有限公司"), self.edit(WORD, w("合同总价"), "人民币 100000 元整，签订后七日", "人民币 120000 元整，签订后七日"),
                self.edit(WORD, w("合同总价"), "七日内", "十日内"), self.edit(WORD, w("交货日期"), "2026 年 12 月 1 日", "2026 年 12 月 15 日"), self.edit(WORD, w("77600"), "77600", "97600"),
                self.edit(BOOK, "报价!B3", "3200", "2980.5"), self.edit(BOOK, "报价!E3", "2026-12-02", "2026-12-15"), self.edit(BOOK, "报价!A5", "地毯", "羊毛地毯"), self.edit(BOOK, "报价!A8", "送货上门", "送货到店"),
                self.edit(SHOW, "slide2:p2", "总预算 10万元", "总预算 12万元"), self.edit(SHOW, "slide3:p7", "3 月", "4 月")]

    def test_three_files_many_edits_choose_save_undo_and_back(self):
        seen = self.preview(*self.everyday()); self.assertEqual(["ready"]*3, [r["state"] for r in seen["files"]], seen); self.assertEqual(self.first, self.blobs())
        self.assertEqual([4, 4, 2], [len(r["changes"]) for r in seen["files"]]); self.assertIn("120000 元整，签订后十日内", seen["files"][0]["changes"][1]["after"]); self.assertIn("重新计算", seen["files"][1]["note"])
        self.assertEqual(["Word · 第 2 段", "Word · 第 3 段", "Word · 第 4 段"], [c["position"] for c in seen["files"][0]["changes"]][:3])
        saved = self.local(seen, "apply", [0, 1]); self.assertEqual(["written", "written", "excluded"], [r["state"] for r in saved["files"]], saved); self.assertEqual(self.first[SHOW], (self.dir/SHOW).read_bytes())
        self.only_words_changed(WORD, ["word/document.xml"]); self.only_words_changed(BOOK, ["xl/worksheets/sheet1.xml", "xl/workbook.xml"])
        doc = Document(self.dir/WORD); self.assertEqual("甲方：海川家居（上海）有限公司", doc.paragraphs[1].text); self.assertEqual([None, True, True, True], [r.bold for r in doc.paragraphs[1].runs])
        self.assertEqual("合同总价为人民币 120000 元整，签订后十日内支付。", doc.paragraphs[2].text); self.assertEqual("120000 元整", "".join(r.text for r in doc.paragraphs[2].runs if r.bold).strip())
        self.assertEqual("97600", doc.tables[0].cell(3, 2).text); self.assertEqual(2, len(doc.inline_shapes)); self.assertEqual(1, len(list(doc.comments)))
        book = load_workbook(self.dir/BOOK, rich_text=True); s = book["报价"]; self.assertEqual((2980.5, "=B3*C3", "2026-12-15", "羊毛地毯"), (s["B3"].value, s["D3"].value, str(s["E3"].value)[:10], s["A5"].value)); self.assertTrue(book.calculation.fullCalcOnLoad)
        self.assertEqual(["¥#,##0.00", "yyyy-mm-dd"], [s["B3"].number_format, s["E3"].number_format]); self.assertTrue(any(getattr(x, "font", None) is not None and x.font.b and x.text == "送货到店" for x in s["A8"].value), s["A8"].value)
        after = self.blobs(); back = self.local(saved, "undo"); self.assertEqual("restored", back["state"], back); self.assertEqual(self.first, self.blobs())
        again = self.local(back, "redo"); self.assertEqual("applied", again["state"], again); self.assertEqual(after, self.blobs())
        self.assertEqual("restored", self.local(again, "undo")["state"]); self.assertEqual(self.first, self.blobs())

    def test_choose_single_places(self):
        seen = self.preview(*self.everyday()); saved = self.local(seen, "apply", [0, 1], {"0": [1, 3], "1": [0]}); self.assertEqual("applied", saved["state"], saved)
        doc = Document(self.dir/WORD); self.assertEqual(["甲方：海川家居有限公司", "合同总价为人民币 120000 元整，签订后十日内支付。", "交货日期：2026 年 12 月 1 日前。"], [p.text for p in doc.paragraphs[1:4]]); self.assertEqual("97600", doc.tables[0].cell(3, 2).text)
        s = load_workbook(self.dir/BOOK)["报价"]; self.assertEqual((2980.5, "地毯"), (s["B3"].value, s["A5"].value)); self.assertEqual("restored", self.local(saved, "undo")["state"]); self.assertEqual(self.first, self.blobs())

    def test_somebody_else_saved_in_between(self):
        seen = self.preview(*self.everyday()); doc = Document(self.dir/WORD); doc.add_paragraph("同事补充"); doc.save(self.dir/WORD); theirs = self.blobs()
        held = self.local(seen, "apply", [0, 1, 2]); self.assertEqual("ready", held["state"]); self.assertIn("版本已变化", held["files"][0]["reason"]); self.assertEqual(theirs, self.blobs())
        saved = self.local(held, "apply", [1, 2]); back = self.local(saved, "undo"); self.assertEqual("restored", back["state"]); self.assertEqual(theirs, self.blobs())
        (self.dir/SHOW).write_bytes(self.first[SHOW]+b"\0"); held = self.local(back, "redo"); self.assertEqual("restored", held["state"]); self.assertIn("版本已变化", " ".join(r.get("reason", "") for r in held["files"])); self.assertEqual(self.first[BOOK], (self.dir/BOOK).read_bytes())

    def test_undo_that_fails_half_way_can_be_finished(self):
        from contextlib import ExitStack
        saved = self.local(self.preview(*self.everyday()), "apply", [0, 1, 2]); after = self.blobs()
        with ExitStack() as stack:
            def hold():
                for n in (BOOK, SHOW): stack.enter_context(locked(self.dir/n))
            stack.enter_context(while_saving(1, hold)); stuck = self.local(saved, "undo")
        self.assertIn(stuck["state"], ("manual", "applied"), stuck)
        if stuck["state"] == "manual": stuck = self.local(stuck, "recover")
        self.assertEqual("applied", stuck["state"], stuck); self.assertEqual(after, self.blobs()); self.assertEqual("restored", self.local(stuck, "undo")["state"]); self.assertEqual(self.first, self.blobs())

    def test_reasons_are_said(self):
        doc = Document(self.dir/WORD); p = doc.add_paragraph("起始 "); p.add_run("甲").bold = True; p.add_run("乙"); q = doc.add_paragraph("上"); q.add_run().add_tab(); q.add_run("下"); doc.save(self.dir/WORD)
        last = len(re.findall(r"\[document:p", self.call("read_file", path="采购/"+WORD)["text"]))
        for edit, word in ((self.edit(WORD, self.where(WORD, "起始"), "甲乙", "丙丁"), "两种样式"), (self.edit(WORD, self.where(WORD, "上下"), "上下", "左右"), "换行、图片"), (self.edit(BOOK, "报价!B3", "3200", "三千"), "数字"), (self.edit(BOOK, "报价!B3", "320", "298"), "完整的原值"),
                           (self.edit(BOOK, "报价!E3", "2026-12-02", "12月15日"), "日期"), (self.edit(BOOK, "报价!D3", "=B3", "=B4"), "公式"), (self.edit(WORD, self.where(WORD, "甲方："), "没有的字", "x"), "唯一")):
            row = self.preview(edit)["files"][0]; self.assertEqual("skipped", row["state"], row); self.assertIn(word, row["reason"])
        self.assertGreater(last, 5)

    def test_text_files_keep_every_byte_around_the_edits(self):
        (self.dir/"说明.md").write_bytes("\ufeff# 标题\r\n一、价格 100\r\n二、价格 100\n三、日期".encode()); e = lambda old, new, target="": self.edit("说明.md", target, old, new)
        seen = self.preview(e("标题", "新标题"), e("100", "120", "*"), e("二、", "2. "))
        self.assertEqual(([1, 2, 1], 4), ([c["count"] for c in seen["files"][0]["changes"]], seen["files"][0]["occurrences"])); self.local(seen, "apply", [0], {"0": [1, 2]})
        self.assertEqual("\ufeff# 标题\r\n一、价格 120\r\n2. 价格 120\n三、日期".encode(), (self.dir/"说明.md").read_bytes())
        self.assertIn("同一段", self.preview(e("一、价格", "x"), e("价格 120\r\n2", "y"))["files"][0]["reason"])


class Search(Base):
    def find(self, query, **more):
        found = self.call("search_files", query=query, content=True, folder="采购", **more); return {Path(m["path"]).name: (m["at"], m["text"]) for m in found["matches"]}, found["next_offset"]

    def test_words_inside_office_files(self):
        (self.dir/"联系人.md").write_text("# 人\n海川家居 林\n", "utf-8"); (self.dir/"旧.txt").write_bytes("海川家居".encode("gbk"))
        found, more = self.find("海川家居"); self.assertIsNone(more); self.assertEqual({*NAMES, "联系人.md"}, set(found)); self.assertEqual(("line 2", "海川家居 林"), found["联系人.md"])
        self.assertEqual(("document:p2", "甲方：海川家居有限公司"), found[WORD]); self.assertEqual("报价!A1", found[BOOK][0]); self.assertEqual({BOOK}, set(self.find("2026-12-03")[0])); self.assertEqual({SHOW}, set(self.find("量产")[0]))
        self.assertEqual({}, self.find("成本 2099")[0]); self.assertEqual({}, self.find("讲到这里")[0])
        doc = Document(self.dir/WORD); doc.add_paragraph("补充：独家供货"); doc.save(self.dir/WORD); self.assertEqual({WORD}, set(self.find("独家供货")[0])); self.assertEqual({}, self.find("独家供货不存在")[0])
        secret = lambda text, name="": [(m.start(), m.end(), "测试", True) for m in re.finditer("质保期一年", text)]
        self.assertIn(WORD, self.find("质保期一年")[0])
        with patch.object(f.access, "scan", secret):  # only the secret itself is hidden, the rest of the file stays usable
            f.words.kept.clear(); f.words.size = 0; self.assertNotIn(WORD, self.find("质保期一年")[0]); self.assertIn(WORD, self.find("海川家居")[0])
        f.words.kept.clear(); f.words.size = 0

    def test_pages_do_not_skip_or_repeat(self):
        for n in range(150): (self.dir/f"记录 {n:03}.md").write_text(f"第 {n} 天\n共同的词\n", "utf-8")
        seen, at = [], 0
        while at is not None: found, at = self.find("共同的词", offset=at); seen += found
        self.assertEqual([f"记录 {n:03}.md" for n in range(150)], seen)
        with patch.object(f.time, "monotonic", side_effect=[0, *[99]*999]): self.assertEqual(({}, 0), self.find("共同的词"))


class Whole(Base):
    def better(self, name):
        path = self.root/name; path.write_bytes(self.first[name])
        if name == WORD:
            doc = Document(path); row = doc.tables[0].add_row(); row.cells[0].text = "地毯"; row.cells[2].text = "450"; doc.paragraphs[3].runs[-2].text = "15"; doc.save(path)
        elif name == BOOK:
            data = parts(self.first[BOOK]); sheet = data["xl/worksheets/sheet1.xml"].decode().replace('<row r="6"', '<row r="6" ht="30" customHeight="1"').replace("<v>3200</v>", "<v>2980</v>"); return pack(self.first[BOOK], {"xl/worksheets/sheet1.xml": sheet.encode()})
        else:
            deck = Presentation(path); deck.slides[0].shapes.title.text = "2026 年采购汇报"; s = deck.slides.add_slide(deck.slide_layouts[1]); s.shapes.title.text = "下一步"; s.placeholders[1].text = "确认打样"; deck.save(path)
        return path.read_bytes()

    def test_hand_out_and_hand_in(self):
        for name in NAMES:
            got = self.call("copy_file", step="fetch", path="采购/"+name); self.assertEqual(self.first[name], base64.b64decode(got["data"])); self.assertEqual(self.sha(name), got["sha256"])
            new = self.better(name); done = self.hand_in(name, new); self.assertEqual(new, (self.dir/name).read_bytes()); self.assertNotIn("missing", done, done); self.assertIn("处文字不同", done["summary"])
            if name == SHOW: self.assertIn("多了 幻灯片 1 个", done["summary"])
            self.call("restore_file", backup=done["backup"]); self.assertEqual(self.first[name], (self.dir/name).read_bytes())
        done = self.hand_in("新方案.docx", self.better(WORD), "new"); self.assertTrue((self.dir/"新方案.docx").is_file())
        with self.assertRaisesRegex(ValueError, "同名"): self.hand_in("新方案.docx", self.better(WORD), "new")
        with self.assertRaisesRegex(ValueError, "conflict"): self.hand_in(WORD, self.better(WORD), "0"*64)
        self.assertEqual([], list((f.BASE/"incoming").iterdir())[2:], "used parts are removed")

    def test_lost_content_is_named(self):
        doc = Document(); doc.add_heading("采购合同", 0); doc.add_paragraph("甲方：海川家居有限公司"); out = io.BytesIO(); doc.save(out)
        done = self.hand_in(WORD, out.getvalue())
        for word in ("图片 2 个", "表格 1 个", "批注 1 个", "页眉页脚 2 个"): self.assertIn(word, done["missing"])
        self.assertIn("restore_file", done["hint"]); self.call("restore_file", backup=done["backup"]); self.assertEqual(self.first, self.blobs())
        from openpyxl import load_workbook as load
        out = io.BytesIO(); load(self.dir/BOOK).save(out); print("openpyxl round trip loses:", copies.compare(self.first[BOOK], out.getvalue(), ".xlsx")["missing"] or "nothing counted")

    def test_review_first_project_with_whole_and_single_edits(self):
        self.enterContext(patch.object(grants, "review_only", return_value=True))
        staged = {n: self.hand_in(n, self.better(n)) for n in (WORD, SHOW)}; self.assertEqual(self.first, self.blobs())
        with self.assertRaisesRegex(ValueError, "不能直接新建"): self.hand_in("新.docx", self.better(WORD), "new")
        edits = [dict(path="采购/"+n, expected=self.sha(n), copy=s["staged"], copy_sha256=s["sha256"]) for n, s in staged.items()]
        seen = self.preview(*edits, self.edit(BOOK, "报价!B3", "3200", "2980")); self.assertEqual(["ready"]*3, [r["state"] for r in seen["files"]], seen); self.assertTrue(seen["files"][0]["whole"])
        view = review_local.model(seen["batch_id"]); self.assertEqual(self.better(SHOW) and f.digest(Path(view["current"]["files"][1]["blob"]).read_bytes()), view["current"]["files"][1]["proposed"]); self.assertEqual(str(self.dir/WORD), view["current"]["files"][0]["file"])
        with self.assertRaisesRegex(ValueError, "整体"): self.local(seen, "apply", [0], {"0": [0]})
        saved = self.local(seen, "apply", [0, 1, 2]); self.assertEqual("applied", saved["state"], saved); self.assertEqual("地毯", Document(self.dir/WORD).tables[0].cell(4, 0).text); after = self.blobs()
        back = self.local(saved, "undo"); self.assertEqual(self.first, self.blobs()); self.local(back, "redo"); self.assertEqual(after, self.blobs())

    def test_dangerous_or_damaged_versions_are_refused(self):
        word, book = parts(self.first[WORD]), parts(self.first[BOOK]); rels = word["word/_rels/document.xml.rels"].decode()
        remote = rels.replace("</Relationships>", '<Relationship Id="rId900" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/image" Target="https://example.com/a.png" TargetMode="External"/></Relationships>')
        dde = word["word/document.xml"].decode().replace("</w:body>", '<w:p><w:r><w:instrText>DDEAUTO c:\\x</w:instrText></w:r></w:p></w:body>')
        web = book["xl/worksheets/sheet1.xml"].decode().replace("<f>SUM(D3:D5)</f>", '<f>WEBSERVICE("https://example.com")</f>')
        for name, data, word_ in ((WORD, pack(self.first[WORD], {"word/_rels/document.xml.rels": remote.encode()}), "联网"), (WORD, pack(self.first[WORD], {"word/document.xml": dde.encode()}), "联网"), (BOOK, pack(self.first[BOOK], {"xl/worksheets/sheet1.xml": web.encode()}), "联网"),
                                  (WORD, pack(self.first[WORD], {"word/vbaProject.bin": b"x"}), "宏"), (WORD, pack(self.first[WORD], drop="word/media/image1.png"), "缺少"), (WORD, self.first[WORD][:-900], "无法读取"), (WORD, self.first[BOOK], "不是完整")):
            with self.subTest(word_), self.assertRaisesRegex(ValueError, word_): self.hand_in(name, data)
        secret = lambda text, name="": [(m.start(), m.end(), "测试", True) for m in re.finditer("海川家居 · 采购合同", text)]
        with patch.object(f.access, "scan", secret), self.assertRaisesRegex(ValueError, "敏感"): self.hand_in(WORD, self.better(WORD))  # only the page header has it
        (self.dir/"图.png").write_bytes(made.picture()); jpg = io.BytesIO(); made.Image.open(io.BytesIO(made.picture())).save(jpg, "JPEG")
        with self.assertRaisesRegex(ValueError, "不一致"): self.hand_in("图.png", jpg.getvalue())
        from pypdf import PdfWriter
        for script in (False, True):
            w = PdfWriter(); w.add_blank_page(300, 300); script and w.add_js("app.alert(1)"); out = io.BytesIO(); w.write(out)
            if script:
                with self.assertRaisesRegex(ValueError, "自动运行"): self.hand_in("报价.pdf", out.getvalue())
            else: self.hand_in("报价.pdf", out.getvalue(), "new")
        self.assertEqual(self.first, self.blobs())

    @unittest.skipUnless(FIXTURE, "CVM_REVIEW is not set")
    def test_undo_in_the_review_window(self):
        import json
        def window(verb, *names):
            done = subprocess.run([FIXTURE, str(f.BASE/"changes"), str(f.BASE/"review-store"), "采购", verb, *names], capture_output=True, timeout=60, creationflags=subprocess.CREATE_NO_WINDOW); return json.loads(done.stdout)
        for n in NAMES: self.hand_in(n, self.better(n))
        after = self.blobs(); self.assertEqual(sorted(NAMES), sorted(c["path"] for c in window("list")["changes"])); text = window("text", WORD)["text"]; self.assertTrue(any("地毯" in row for row in text), text)
        self.assertEqual([], window("undo", "*")["changes"]); self.assertEqual(self.first, self.blobs()); window("toggle", "0"); self.assertEqual(after, self.blobs())


def pack(data, change=(), drop=None):
    out = io.BytesIO(); change = dict(change)
    with zipfile.ZipFile(io.BytesIO(data)) as z, zipfile.ZipFile(out, "w", zipfile.ZIP_DEFLATED) as w:
        for n in z.namelist():
            if n != drop: w.writestr(n, change.pop(n, None) or z.read(n))
        for n, body in change.items(): w.writestr(n, body)
    return out.getvalue()


@unittest.skipUnless(os.name == "nt", "runs on Windows")
class Sessions(unittest.TestCase):
    def test_copies_through_real_sessions(self):
        import wire
        folder = self.enterContext(tempfile.TemporaryDirectory(dir=ROOT, ignore_cleanup_errors=True)); lab = self.enterContext(wire.Lab(folder, ROOT, next((ROOT/"src").rglob("client.in"))))
        project = lab.projects/"采购"; project.mkdir(); made.samples(project); s = [lab.session() for _ in range(4)]
        def work(k):
            name = NAMES[k]; got, error = s[k].call("open_copy", path="采购/"+name); self.assertIsNone(error); local = Path(got["local_path"]); self.assertTrue(local.is_relative_to(lab.root))
            if k == 0: d = Document(local); d.add_paragraph("会话一"); d.save(local)
            elif k == 1: d = load_workbook(local); d["汇总"]["A3"] = "会话二"; d.save(local)
            else: d = Presentation(local); d.slides[0].shapes.title.text = "会话三"; d.save(local)
            return s[k].call("save_copy", path="采购/"+name, local_path=str(local), expected=got["sha256"])
        began = time.monotonic()
        with ThreadPoolExecutor(3) as pool: replies = list(pool.map(work, range(3)))
        self.assertEqual([None]*3, [e for _, e in replies]); print(f"3 sessions each took out, changed and handed in one Office file at the same time: {time.monotonic()-began:.1f} s; reported as missing: {[r.get('missing', '') for r, _ in replies]}")
        a, b = (x.call("open_copy", path="采购/"+WORD)[0] for x in s[:2])
        for x, text in ((a, "甲改的"), (b, "乙改的")): d = Document(x["local_path"]); d.add_paragraph(text); d.save(x["local_path"])
        self.assertIsNone(s[0].call("save_copy", path="采购/"+WORD, local_path=a["local_path"], expected=a["sha256"])[1]); error = s[1].call("save_copy", path="采购/"+WORD, local_path=b["local_path"], expected=b["sha256"])[1]
        self.assertIn("conflict", error); self.assertIn("甲改的", Document(project/WORD).paragraphs[-1].text)
        big = Document(project/WORD); noise = made.Image.effect_noise((3000, 2400), 90).convert("RGB"); out = io.BytesIO(); noise.save(out, "PNG"); big.add_picture(out); big.save(project/"大文件.docx"); size = (project/"大文件.docx").stat().st_size
        t = time.monotonic(); got, error = s[3].call("open_copy", path="采购/大文件.docx"); self.assertIsNone(error); out_s = time.monotonic()-t; d = Document(got["local_path"]); d.add_paragraph("完"); d.save(got["local_path"])
        t = time.monotonic(); reply, error = s[3].call("save_copy", path="采购/大文件.docx", local_path=got["local_path"], expected=got["sha256"]); self.assertIsNone(error); print(f"{size/1048576:.1f} MiB document: taken out in {out_s:.1f} s, handed in with all checks in {time.monotonic()-t:.1f} s"); self.assertIn("1 处文字不同", reply["summary"])
        hidden = lab.root/"user/.hidden"; hidden.mkdir(parents=True, exist_ok=True); (hidden/"a.docx").write_bytes(b"x")
        for bad in (str(hidden/"a.docx"), str(project/WORD), "没有.docx"): self.assertIn("找不到", s[3].call("save_copy", path="采购/x.docx", local_path=bad, expected="new")[1])


if __name__ == "__main__": unittest.main()
