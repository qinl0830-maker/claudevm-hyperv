"""Everyday Office files with everything that is easily lost: split text, pictures, tables, charts, formulas, notes, links.

Written by python-docx, xlsxwriter and python-pptx, then given the marks real programs leave while people type."""
import io, re, zipfile
from pathlib import Path
from docx import Document
from docx.enum.section import WD_ORIENT
from docx.oxml import OxmlElement, parse_xml
from docx.oxml.ns import qn, nsdecls
from docx.shared import Inches, Pt, RGBColor
from PIL import Image, ImageDraw
from pptx import Presentation
from pptx.chart.data import CategoryChartData
from pptx.enum.chart import XL_CHART_TYPE
from pptx.util import Inches as PInches
import datetime, xlsxwriter

NAMES = ("采购合同.docx", "报价单.xlsx", "项目汇报.pptx")


def picture(color="#C98B6B", size=(320, 180)):
    im = Image.new("RGB", size, color); ImageDraw.Draw(im).rectangle((20, 20, size[0]-20, size[1]-20), outline="white", width=6)
    out = io.BytesIO(); im.save(out, "PNG"); return out.getvalue()


def typed(paragraph, *pieces):
    """Text the way Word stores it after some typing: many runs that look the same but carry different marks."""
    for n, piece in enumerate(pieces):
        text, bold = piece if isinstance(piece, tuple) else (piece, None)
        run = paragraph.add_run(text); run.bold = bold; run._r.set(qn("w:rsidR"), f"00{n+16:02X}4B7A")
        if n % 2: run._r.get_or_add_rPr().append(parse_xml(f'<w:rFonts {nsdecls("w")} w:hint="eastAsia"/>'))
        if n % 3 == 1: run._r.addprevious(parse_xml(f'<w:proofErr {nsdecls("w")} w:type="gramStart"/>'))
    return paragraph


def contract(path):
    doc = Document(); doc.styles["Normal"].font.name = "宋体"; doc.styles["Normal"].font.size = Pt(11)
    doc.sections[0].header.paragraphs[0].text = "海川家居 · 采购合同"
    foot = doc.sections[0].footer.paragraphs[0]; foot.add_run("第 ")
    for kind, text in (("begin", None), (None, "PAGE"), ("separate", None), ("t", "1"), ("end", None)):
        run = foot.add_run()
        if kind == "t": run.text = text
        elif kind is None: node = OxmlElement("w:instrText"); node.text = text; run._r.append(node)
        else: node = OxmlElement("w:fldChar"); node.set(qn("w:fldCharType"), kind); run._r.append(node)
    doc.add_heading("采购合同", 0)                                                                    # p1
    typed(doc.add_paragraph(), "甲方：", ("海川", True), ("家居", True), ("有限公司", True))              # p2
    typed(doc.add_paragraph(), "合同总价为人民币 ", ("10", True), ("0000", True), (" 元整", True), "，签订后", "七", "日内支付。")  # p3
    typed(doc.add_paragraph(), "交货", "日期", "：2026 年 ", "12", " 月 ", "1", " 日前。")                 # p4
    link = doc.add_paragraph("详情见 "); rid = doc.part.relate_to("https://example.com/spec", "http://schemas.openxmlformats.org/officeDocument/2006/relationships/hyperlink", is_external=True)
    link._p.append(parse_xml(f'<w:hyperlink {nsdecls("w","r")} r:id="{rid}"><w:r><w:rPr><w:color w:val="0563C1"/><w:u w:val="single"/></w:rPr><w:t>产品说明</w:t></w:r></w:hyperlink>')); link.add_run("，质保期一年。")  # p5
    doc.add_picture(io.BytesIO(picture()), width=Inches(2.5))                                         # p6
    table = doc.add_table(4, 3); table.style = "Light Grid Accent 1"
    for r, row in enumerate((("品名", "数量", "单价"), ("三人沙发", "20", "3200"), ("茶几", "20", "680"), ("合计", "", "77600"))):
        for c, text in enumerate(row): table.cell(r, c).text = text
    table.cell(3, 0).merge(table.cell(3, 1))
    note = doc.add_paragraph("付款账户以甲方书面通知为准。", style="List Bullet"); doc.add_comment(note.runs, "请法务确认", author="林", initials="L")
    note.runs[0].font.color.rgb = RGBColor(0x9A, 0x3B, 0x21)
    wide = doc.add_section(); wide.orientation = WD_ORIENT.LANDSCAPE; wide.page_width, wide.page_height = wide.page_height, wide.page_width
    doc.add_paragraph("附件：安装图纸"); doc.add_picture(io.BytesIO(picture("#6B87A8")), width=Inches(3)); doc.save(path)


def quote(path):
    with xlsxwriter.Workbook(str(path)) as book:
        day, money, head = book.add_format({"num_format": "yyyy-mm-dd"}), book.add_format({"num_format": "¥#,##0.00"}), book.add_format({"bold": True, "bg_color": "#EADFD3", "border": 1})
        bold, plain = book.add_format({"bold": True}), book.add_format({"color": "#7A4B2A"})
        s = book.add_worksheet("报价"); s.freeze_panes(2, 1); s.set_column("A:A", 18); s.set_column("B:E", 13); s.set_column("G:G", None, None, {"hidden": True})
        s.merge_range("A1:E1", "海川家居报价单", head); s.write_row("A2", ["品名", "单价", "数量", "小计", "交货日期"], head)
        for r, (name, price, n) in enumerate((("三人沙发", 3200, 20), ("茶几", 680, 20), ("地毯", 450, 10)), 2):
            s.write(r, 0, name); s.write(r, 1, price, money); s.write(r, 2, n); s.write_formula(r, 3, f"=B{r+1}*C{r+1}", money, price*n); s.write_datetime(r, 4, datetime.datetime(2026, 12, r), day)
        s.write("A6", "合计", bold); s.write_formula("D6", "=SUM(D3:D5)", money, 82100); s.write("G3", "成本 2100")
        s.write_rich_string("A8", "备注：含", bold, "送货上门", "，不含", plain, "安装费"); s.write("B8", "地毯")
        s.conditional_format("D3:D5", {"type": "data_bar", "bar_color": "#D8A47F"}); s.data_validation("C3:C5", {"validate": "integer", "criteria": ">", "value": 0})
        s.write_comment("B3", "老客户价"); s.insert_image("G9", "p.png", {"image_data": io.BytesIO(picture())}); book.define_name("总价", "=报价!$D$6")
        chart = book.add_chart({"type": "column"}); chart.add_series({"name": "小计", "categories": "=报价!$A$3:$A$5", "values": "=报价!$D$3:$D$5"}); s.insert_chart("A10", chart)
        t = book.add_worksheet("汇总"); t.write("A1", "报价总额"); t.write_formula("B1", "=报价!D6*1.13", money, 92773)
        book.add_worksheet("底价").hide()


def report(path):
    deck = Presentation(); one = deck.slides.add_slide(deck.slide_layouts[0]); one.shapes.title.text = "年度采购汇报"; one.placeholders[1].text = "海川家居 2026"
    two = deck.slides.add_slide(deck.slide_layouts[1]); two.shapes.title.text = "预算"; body = two.placeholders[1].text_frame; body.text = "总预算 "
    for text, bold in (("10", True), ("万元", True), ("，已用 6 万元", False)): run = body.paragraphs[0].add_run(); run.text = text; run.font.bold = bold
    body.paragraphs[0].runs[2]._r.get_or_add_rPr().set("lang", "zh-CN"); body.paragraphs[0].runs[1]._r.get_or_add_rPr().set("dirty", "0")
    two.notes_slide.notes_text_frame.text = "讲到这里停一下"; two.shapes.add_picture(io.BytesIO(picture()), PInches(6), PInches(4), PInches(2.5))
    three = deck.slides.add_slide(deck.slide_layouts[5]); three.shapes.title.text = "进度"
    table = three.shapes.add_table(3, 2, PInches(1), PInches(1.8), PInches(4), PInches(1.5)).table
    for r, row in enumerate((("阶段", "时间"), ("打样", "1 月"), ("量产", "3 月"))):
        for c, text in enumerate(row): table.cell(r, c).text = text
    data = CategoryChartData(); data.categories = ["一季度", "二季度"]; data.add_series("支出", (3, 5)); three.shapes.add_chart(XL_CHART_TYPE.COLUMN_CLUSTERED, PInches(5.5), PInches(1.8), PInches(4), PInches(3), data)
    deck.save(path)


def samples(folder):
    for name, make in zip(NAMES, (contract, quote, report)): make(Path(folder)/name)


def parts(data):
    with zipfile.ZipFile(io.BytesIO(data)) as z: return {n: z.read(n) for n in z.namelist()}


def bones(xml, words=("t", "v", "is", "si")):
    """Everything about a part except the words themselves."""
    from lxml import etree
    def walk(node):
        name = etree.QName(node).localname
        if name in words: return ("words",)
        return (node.tag, tuple(sorted((k, v) for k, v in node.attrib.items() if k not in ("t", "{http://www.w3.org/XML/1998/namespace}space"))), node.text if name not in words else "", tuple(walk(c) for c in node if isinstance(c.tag, str)))
    return walk(etree.fromstring(xml))
