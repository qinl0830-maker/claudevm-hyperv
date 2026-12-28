"""Generate synthetic Office samples for the local trial. No Office automation or network."""
from pathlib import Path
from docx import Document
from pptx import Presentation
from pptx.util import Inches
from xlsxwriter import Workbook

NAMES = ["参会通知.docx", "会议日程.xlsx", "开场演示.pptx"]
TARGETS = ["document:p2", "日程!C5", "slide1:p1"]


def samples(folder):
    if any(folder.iterdir()):
        raise ValueError("New empty sample directory required")
    doc = Document()
    doc.add_heading("春季产品说明会",0)
    doc.add_paragraph("说明会将于 14:00 开始，请提前十分钟入场。")
    doc.add_paragraph("联系方式请参阅日程。")
    doc.core_properties.author = "ClaudeVM"
    doc.core_properties.last_modified_by = "ClaudeVM"
    doc.save(folder/NAMES[0])
    with Workbook(str(folder/NAMES[1]), {"in_memory": True}) as wb:
        sh = wb.add_worksheet("日程")
        sh.set_column("A:D",19)
        sh.write_row("A4",["场次","事项","开始时间","校验公式"],wb.add_format({"bold":True}))
        sh.write_row("A5",["第一场","产品说明会","14:00"])
        sh.write_formula("D5","=1+1")
        sh.write_row("A6",["第二场","交流与答疑","16:30"])
    deck = Presentation()
    deck.core_properties.author = "ClaudeVM"
    deck.core_properties.last_modified_by = "ClaudeVM"
    slide = deck.slides.add_slide(deck.slide_layouts[6])
    slide.shapes.add_textbox(Inches(1),Inches(1),Inches(8),Inches(2)).text="开场时间 14:00"
    deck.save(folder/NAMES[2])
