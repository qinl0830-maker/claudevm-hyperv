"""Pictures of the review window with realistic content. Usage: python -B review_shots.py <ReviewWindow.exe> <picture folder>"""
import io, json, subprocess, sys, tempfile, zipfile
from pathlib import Path
from unittest.mock import patch
ROOT = Path(__file__).resolve().parent; sys.path[:0] = [str(ROOT), str(ROOT/"test_native")]
import wire
W = 'xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main"'


def pack(parts):
    out = io.BytesIO()
    with zipfile.ZipFile(out, "w", zipfile.ZIP_DEFLATED) as z:
        for name, text in parts.items(): z.writestr(name, '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'+text)
    return out.getvalue()


def word(lines):
    return pack({"[Content_Types].xml": '<Types xmlns="http://schemas.openxmlformats.org/package/2006/content-types"><Default Extension="xml" ContentType="application/xml"/></Types>',
                 "word/document.xml": f"<w:document {W}><w:body>"+"".join(f"<w:p><w:r><w:t>{t}</w:t></w:r></w:p>" for t in lines)+"</w:body></w:document>"})


def excel(rows):
    main = "http://schemas.openxmlformats.org/spreadsheetml/2006/main"; rel = "http://schemas.openxmlformats.org/officeDocument/2006/relationships"
    cell = lambda r, c, v: f'<c r="{chr(65+c)}{r+1}"><v>{v}</v></c>' if isinstance(v, (int, float)) else f'<c r="{chr(65+c)}{r+1}" t="inlineStr"><is><t>{v}</t></is></c>'
    return pack({"[Content_Types].xml": "<Types/>", "xl/workbook.xml": f'<workbook xmlns="{main}" xmlns:r="{rel}"><sheets><sheet name="报价" sheetId="1" r:id="rId1"/></sheets></workbook>',
                 "xl/_rels/workbook.xml.rels": f'<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships"><Relationship Id="rId1" Type="{rel}/worksheet" Target="worksheets/sheet1.xml"/></Relationships>',
                 "xl/worksheets/sheet1.xml": f'<worksheet xmlns="{main}"><sheetData>'+"".join(f'<row r="{r+1}">'+"".join(cell(r, c, v) for c, v in enumerate(row))+"</row>" for r, row in enumerate(rows))+"</sheetData></worksheet>"})


def main(window, pictures):
    with tempfile.TemporaryDirectory(dir=ROOT) as folder:
        sys.path.append(folder); wire.stand_ins(Path(folder))
        sys.path.insert(0, str(next((ROOT/"src").rglob("places.py")).parent))
        import files as f, changes, places, project_shell as ps, review_batches as rb
        root = Path(folder).resolve(); base, projects = root/"inst/Bridge", root/"Projects"
        for d in (base, projects, root/"inst/vm"): d.mkdir(parents=True)
        with patch.multiple(f, BASE=base, PROJECTS=projects, VM=root/"inst/vm"), patch.multiple(ps, SHELL_DIR=base/"project-shell", JOBS_DIR=base/"jobs", TOOLS_DIR=base/"tools"):
            def scene(picture, *names, file=None, select=None, pending=0):
                data = dict(changes=str(base/"changes"), gates=str(rb._store()), python=sys.executable, tool=str(Path(places.__file__)), projects=places.listing(), pending=pending, select=select)
                done = subprocess.run([str(window), "--render", str(pictures/(picture+".png")), *([file] if file else [])], input=json.dumps(data, ensure_ascii=False).encode(), capture_output=True, timeout=50)
                print(picture, done.returncode, done.stdout.decode("utf-8", "replace")[:300], done.stderr.decode("utf-8", "replace")[:600])
            scene("review-empty")
            real = root/"客户资料"/"2026 华东项目"; real.mkdir(parents=True); places.add(str(real)); (projects/"周报").mkdir(); (projects/"网站改版").mkdir()
            def change(name, old, new):
                path = places.resolve(name.split("/")); path.parent.mkdir(parents=True, exist_ok=True)
                if old is not None: path.write_bytes(old)
                changes.before(name, path, old, new); path.write_bytes(new)
            p = "2026 华东项目/"
            change(p+"合同/采购合同.docx", word(["采购合同", "甲方：华东贸易有限公司", "合同总价为人民币 120,000 元，分三期支付。", "交货日期为 2027 年 3 月 1 日。", "本合同一式两份。"]),
                   word(["采购合同", "甲方：华东贸易有限公司", "合同总价为人民币 138,000 元，分两期支付。", "交货日期为 2027 年 3 月 1 日。", "逾期交货的，每日按合同总价的千分之一支付违约金。", "本合同一式两份。"]))
            rows = [["品名", "数量", "单价", "小计"], ["传感器", 40, 850, 34000], ["控制柜", 2, 36000, 72000], ["安装调试", 1, 14000, 14000]]
            better = [list(r) for r in rows]; better[1][2:] = [900, 36000]; better[3][2:] = [30000, 30000]
            change(p+"报价单.xlsx", excel(rows), excel(better)); change(p+"说明.md", "# 项目说明\n\n预计 3 周完成。\n联系人：王工\n".encode(), "# 项目说明\n\n预计 4 周完成，含现场调试。\n联系人：王工\n".encode())
            change(p+"交付清单.md", None, "# 交付清单\n\n- 传感器 40 件\n- 控制柜 2 台\n".encode()); change("周报/第 51 周.md", None, "本周完成报价。\n".encode())
            scene("review-word", file="采购合同.docx", select="2026 华东项目"); scene("review-excel", file="报价单.xlsx", select="2026 华东项目", pending=2)
            path = places.resolve([*p.strip("/").split("/"), "说明.md"]); path.write_text(path.read_text("utf-8")+"\n机主自己补的一行\n", "utf-8")
            scene("review-mixed", file="说明.md", select="2026 华东项目"); scene("review-none", select="网站改版")


if __name__ == "__main__": main(Path(sys.argv[1]).resolve(), Path(sys.argv[2]).resolve())
