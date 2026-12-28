"""Everyday files in the installed office suite, before and after the review flow.  office_wps.py <toolkit python.exe> <new folder>

The suite is whatever answers to Word/Excel/PowerPoint.Application. On a PC with WPS that is WPS, and the result says so.
Nine files: written by libraries, the same three opened and saved by the suite, and three written by the suite itself.
It stops if it would be connected to a window with open files, closes only what it opened, and never tells a program to quit."""
import gc, json, os, re, subprocess, sys, time, zipfile
from pathlib import Path
ROOT = Path(__file__).resolve().parents[1]
SETS = ("", "-另存", "-新建")
EDITS = {"合同": [("海川家居有限公司", "海川家居（上海）有限公司"), ("人民币 100000 元整", "人民币 120000 元整"), ("12 月 1 日", "12 月 15 日"), ("三人沙发", "四人沙发")],
         "报价": [("报价!B3", "3200", "2980.5"), ("报价!E3", "2026-12-02", "2026-12-15"), ("报价!A5", "地毯", "羊毛地毯")], "汇报": [("总预算 10万元", "总预算 12万元"), ("3 月", "4 月")]}
END = {"合同": ".docx", "报价": ".xlsx", "汇报": ".pptx"}


# ---------- the review engine, with the toolkit's Python ----------
def engine(step, folder):
    sys.path[:0] = [str(next((ROOT/"src").rglob("relay.py")).parent), str(ROOT)]
    import office_samples as made
    if step == "samples":
        for kind, make in zip(END, (made.contract, made.quote, made.report)): make(folder/"Projects/采购"/(kind+END[kind]))
        (folder/"图.png").write_bytes(made.picture()); return
    import files as f, review_batches as rb
    from unittest.mock import patch
    with patch.multiple(f, BASE=folder/"inst/Bridge", PROJECTS=folder/"Projects"):
        f.BASE.mkdir(parents=True); project = f.PROJECTS/"采购"; names = [k+s+END[k] for k in END for s in SETS]; look = lambda: {n: (project/n).read_bytes() for n in names}
        first = look(); edits = []
        for name in names:
            seen = f.perform(f.BASE.parent, "read_file", dict(path="采购/"+name)); rows = re.findall(r"\[(.*?)\] (.*)", seen["text"])
            for *place, old, new in EDITS[name[:2]]: edits.append(dict(path="采购/"+name, expected=seen["sha256"], target=place[0] if place else next(k for k, v in rows if old in v), old=old, new=new))
        seen = rb.guest("preview", "采购", edits); state = {Path(r["path"]).name: r["state"]+" "+r.get("reason", "") for r in seen["files"]}
        saved = rb.local(seen["batch_id"], seen["revision"], "apply", [i for i, r in enumerate(seen["files"]) if r["state"] == "ready"]); after = look()
        back = rb.local(saved["batch_id"], saved["revision"], "undo"); same = look() == first; again = rb.local(back["batch_id"], back["revision"], "redo")
        for sub, blobs in (("前", first), ("后", after)):
            (folder/sub).mkdir()
            for n, data in blobs.items(): (folder/sub/n).write_bytes(data)
        print(json.dumps(dict(preview=state, saved=saved["state"], undone=back["state"], undo_identical=same, again=again["state"], again_identical=look() == after, edits=len(edits)), ensure_ascii=False))


# ---------- the office suite ----------
WHO = {}
HELD = []  # the suite exits as soon as nobody holds its program object


def app(kind, files):
    import win32com.client
    program = win32com.client.DispatchEx(kind+".Application")
    if getattr(program, files).Count: raise SystemExit(f"{kind}: connected to a window that already has files open. Stopped without touching it.")
    HELD.append(program); WHO[kind] = " ".join(str(getattr(program, k, "")) for k in ("Name", "Version", "Build", "Path"))
    try: program.DisplayAlerts = 0
    except Exception: pass
    return getattr(program, files)


def write(project, png):
    doc = app("Word", "Documents").Add(); doc.Content.Text = "采购合同\r甲方：海川家居有限公司\r合同总价为人民币 100000 元整，签订后七日内支付。\r交货日期：2026 年 12 月 1 日前。\r图片见下\r\r"
    doc.Paragraphs(1).Range.Font.Bold = True; line = doc.Paragraphs(3).Range; line.Find.Execute("100000 元整"); line.Font.Bold = True; line.Font.Color = 0x2139A3
    doc.Sections(1).Headers(1).Range.Text = "海川家居 · 内部"; doc.InlineShapes.AddPicture(str(png), False, True, doc.Paragraphs(6).Range); doc.Content.InsertAfter("\r")
    table = doc.Tables.Add(doc.Range(doc.Content.End-1), 2, 2)
    for r, c, text in ((1, 1, "品名"), (1, 2, "数量"), (2, 1, "三人沙发"), (2, 2, "20")): table.Cell(r, c).Range.Text = text
    table.Borders.Enable = True; doc.Comments.Add(doc.Paragraphs(4).Range, "日期待定"); doc.SaveAs2(str(project/"合同-新建.docx"), 16); doc.Close(False)
    yield
    book = app("Excel", "Workbooks").Add(); s = book.Worksheets(1); s.Name = "报价"; s.Range("A1:E1").Merge(); s.Range("A1").Value = "海川家居报价单"
    for i, row in enumerate((("品名", "单价", "数量", "小计", "交货日期"), ("三人沙发", 3200, 20, "=B3*C3", None), ("茶几", 680, 20, "=B4*C4", None), ("地毯", 450, 10, "=B5*C5", None), ("合计", None, None, "=SUM(D3:D5)", None)), 2): s.Range(f"A{i}:E{i}").Value = row
    s.Range("B3:B5").NumberFormat = "#,##0.00"; s.Range("E3").NumberFormat = "yyyy-mm-dd"; s.Range("E3").Value2 = 46358; s.Range("D3:D5").FormatConditions.Add(1, 5, "=10000").Font.Bold = True
    s.Range("C3:C5").Validation.Add(1, 1, 5, "0"); s.Shapes.AddPicture(str(png), False, True, 420, 20, 160, 90); chart = s.ChartObjects().Add(20, 160, 300, 180).Chart; chart.ChartType = 51; chart.SetSourceData(s.Range("A2:B5"))
    s.Columns("B:E").ColumnWidth = 13; t = book.Worksheets.Add(None, s); t.Name = "汇总"; t.Range("A1").Value = "报价总额"; t.Range("B1").Formula = "=报价!D6*1.13"; book.SaveAs(str(project/"报价-新建.xlsx"), 51); book.Close(False)
    yield
    show = app("PowerPoint", "Presentations").Add(WithWindow=False)
    for i, (title, body) in enumerate((("年度采购汇报", "海川家居 2026"), ("预算", "总预算 10万元，已用 6 万元"), ("进度", "打样 1 月\r量产 3 月")), 1):
        page = show.Slides.Add(i, 2); page.Shapes(1).TextFrame.TextRange.Text = title; page.Shapes(2).TextFrame.TextRange.Text = body
    part = show.Slides(2).Shapes(2).TextFrame.TextRange.Characters(5, 4); part.Font.Bold = True; show.Slides(2).Shapes.AddPicture(str(png), False, True, 460, 300, 180, 100)
    show.Slides(2).NotesPage.Shapes.Placeholders(2).TextFrame.TextRange.Text = "讲到这里停一下"; show.SaveAs(str(project/"汇报-新建.pptx")); show.Close()
    yield
    doc = app("Word", "Documents").Open(str(project/"合同.docx"), False, True, False); doc.SaveAs2(str(project/"合同-另存.docx"), 16); doc.Close(False)
    yield
    book = app("Excel", "Workbooks").Open(str(project/"报价.xlsx"), 0, True); book.SaveAs(str(project/"报价-另存.xlsx"), 51); book.Close(False)
    yield
    show = app("PowerPoint", "Presentations").Open(str(project/"汇报.pptx"), True, False, False); show.SaveAs(str(project/"汇报-另存.pptx")); show.Close()


def look_doc(files, path, out):
    doc = files.Open(str(path), False, True, False)
    fact = dict(text=doc.Content.Text, pages=doc.ComputeStatistics(2), tables=doc.Tables.Count, pictures=doc.InlineShapes.Count, comments=doc.Comments.Count, links=doc.Hyperlinks.Count, header=doc.Sections(1).Headers(1).Range.Text.strip(), sections=doc.Sections.Count, footers=doc.Sections(1).Footers(1).Range.Text.strip())
    find = doc.Content; find.Find.Execute("0000 元整"); fact["amount_bold"] = bool(find.Font.Bold); doc.ExportAsFixedFormat(str(out.with_suffix(".pdf")), 17); doc.Close(False); return fact


def look_book(files, path, out):
    book = files.Open(str(path), 0, True); s = book.Worksheets("报价")
    fact = dict(values={a: s.Range(a).Value2 for a in ("A1", "B3", "D3", "D4", "D6", "E3", "A5", "A8")}, sum=book.Worksheets("汇总").Range("B1").Value2, date=s.Range("E3").Text, price=s.Range("B3").Text, formula=s.Range("D6").Formula, sheets=book.Worksheets.Count, charts=s.ChartObjects().Count, shapes=s.Shapes.Count,
                conditions=s.Cells.FormatConditions.Count, merged=bool(s.Range("A1").MergeCells), rule=s.Range("C3").Validation.Type, names=book.Names.Count); s.ExportAsFixedFormat(0, str(out.with_suffix(".pdf"))); book.Close(False); return fact


def look_show(files, path, out):
    show = files.Open(str(path), True, False, False); texts = []
    for page in show.Slides:
        for shape in page.Shapes:
            if shape.HasTable: texts += [shape.Table.Cell(r, c).Shape.TextFrame.TextRange.Text for r in range(1, shape.Table.Rows.Count+1) for c in range(1, shape.Table.Columns.Count+1)]
            elif shape.HasTextFrame: texts.append(shape.TextFrame.TextRange.Text)
    fact = dict(text="\r".join(texts), slides=show.Slides.Count, shapes=[p.Shapes.Count for p in show.Slides], charts=sum(bool(x.HasChart) for p in show.Slides for x in p.Shapes), notes=show.Slides(2).NotesPage.Shapes.Placeholders(2).TextFrame.TextRange.Text)
    show.Slides(2).Export(str(out.with_suffix(".png")), "PNG", 960, 540); show.Close(); return fact


def main(kit, folder):
    project = folder/"Projects/采购"; project.mkdir(parents=True); run = lambda step: subprocess.run([kit, "-B", "-X", "utf8", __file__, "--engine", step, str(folder)], check=True, capture_output=True, encoding="utf-8", timeout=60).stdout
    run("samples"); began = time.monotonic()
    for _ in write(project, folder/"图.png"): HELD.clear(); gc.collect(); time.sleep(0.5)
    HELD.clear(); gc.collect(); made = {n: re.search(r"<Application>(.*?)</Application>", zipfile.ZipFile(project/n).read("docProps/app.xml").decode("utf-8"))[1] for n in ("合同-新建.docx", "报价-另存.xlsx", "汇报-另存.pptx")}
    flow = json.loads(run("change")); facts = {}; good = flow["saved"] == "applied" and flow["undo_identical"] and flow["again_identical"] and all(v == "ready " for v in flow["preview"].values())
    print("written by:", made); print("programs:", json.dumps(WHO, ensure_ascii=False)); print("flow:", json.dumps(flow, ensure_ascii=False))
    for kind, (program, files), view in (("合同", ("Word", "Documents"), look_doc), ("报价", ("Excel", "Workbooks"), look_book), ("汇报", ("PowerPoint", "Presentations"), look_show)):
        opened = app(program, files); idle = opened.Add(WithWindow=False) if kind == "汇报" else opened.Add()  # the suite exits after its last file closes
        for s in SETS:
            for side in "前后":
                facts[side, kind+s] = view(opened, folder/side/(kind+s+END[kind]), folder/f"{kind}{s}-{side}")
            a, b = facts["前", kind+s], facts["后", kind+s]; want = dict(a)
            if kind == "报价":
                want["values"] = dict(a["values"], B3=2980.5, E3=46371, A5="羊毛地毯", D3=59610, D6=77710); want.update(sum=b["sum"] if abs(b["sum"]-87812.3) < 1e-6 else "87812.3", date="2026-12-15", price=b["price"] if re.sub(r"[^\d.]", "", b["price"]) == "2980.50" else "2980.50")
            else:
                for old, new in EDITS[kind]: want["text"] = want["text"].replace(old, new, 1)
            wrong = {k: (want[k], b[k]) for k in want if want[k] != b[k]}; good &= not wrong
            print(("ok  " if not wrong else "FAIL"), kind+s, json.dumps({k: v for k, v in b.items() if k not in ("text", "values")}, ensure_ascii=False), wrong or "")
        idle.Close() if kind == "汇报" else idle.Close(False)
        del opened, idle; HELD.clear(); gc.collect(); time.sleep(0.5)
    print(f"{'PASS' if good else 'FAIL'} nine files, {time.monotonic()-began:.0f} s"); return 0 if good else 1


if __name__ == "__main__":
    if sys.argv[1] == "--engine": sys.exit(engine(sys.argv[2], Path(sys.argv[3])))
    sys.exit(main(sys.argv[1], Path(sys.argv[2]).resolve()))
