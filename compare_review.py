"""Synthetic, offline document benchmark, no personal account, service, or UI automation."""
from pathlib import Path
import json, subprocess, sys, tempfile, time
from unittest.mock import patch
from docx import Document
from pptx import Presentation
from pptx.util import Inches
from xlsxwriter import Workbook
from demo_samples import NAMES

HERE=Path(__file__).resolve().parent
OLD="14:00"
NEW="15:30"
TARGETS=(["document:p2","document:p3","document:p4"],["日程!C2","日程!C3","日程!C4"],
         ["slide1:p1","slide2:p1","slide3:p1"])

def make(folder):
    if any(folder.iterdir()):raise ValueError("Choose a fresh folder")
    doc=Document()
    doc.core_properties.author="ClaudeVM"
    doc.add_heading("培训时间表",0)
    for title in ("开场","答疑","复盘"):
        doc.add_paragraph(title+"将于 "+OLD+" 开始。")
    doc.save(folder/NAMES[0])
    with Workbook(str(folder/NAMES[1]),{"in_memory":True}) as book:
        sheet=book.add_worksheet("日程")
        sheet.write_row("A1",["日期","活动","时间","校验"])
        for i,title in enumerate(("开场","答疑","复盘"),1):
            sheet.write_row("A"+str(i+1),[str(i)+" 日",title,OLD])
        sheet.write_formula("D2","=1+1")
    deck=Presentation()
    deck.core_properties.author="ClaudeVM"
    for title in ("开场","答疑","复盘"):
        page=deck.slides.add_slide(deck.slide_layouts[6])
        page.shapes.add_textbox(Inches(1),Inches(1),Inches(6),Inches(1)).text=title+" "+OLD
    deck.save(folder/NAMES[2])

def trial(inputs,method):
    import files as f
    import review_batches as rb
    if not __debug__:raise RuntimeError("Assertions are required for this test")
    before={p:(inputs/p).read_bytes() for p in NAMES}
    with tempfile.TemporaryDirectory() as tmp:
        base=Path(tmp)
        root=base/"Projects/日程"
        root.mkdir(parents=True)
        for name,data in before.items():(root/name).write_bytes(data)
        bridge=base/"bridge"
        bridge.mkdir()
        def snapshot():return {n:(root/n).read_bytes() for n in NAMES}
        def observe():
            times=[]
            for name,ids in zip(NAMES,TARGETS):
                suffix=Path(name).suffix
                with f.fmt.package((root/name).read_bytes()) as z:
                    assert z.testzip() is None
                    values={k:v for k,v,*_ in f.fmt.office(z,suffix)}
                    if suffix==".xlsx":assert values.get("日程!D2")=="=1+1"
                    for key in ids:
                        value=values[key]
                        assert value.count(OLD)+value.count(NEW)==1
                        times.append(NEW if NEW in value else OLD)
            return times
        with patch.multiple(f,BASE=bridge,PROJECTS=base/"Projects"):
            assert observe()==[OLD]*9
            def prepare(index=None):
                original=snapshot()
                edits=[dict(path="日程/"+name,target="*" if index is None else ids[index],old=OLD,new=NEW,
                            expected=f.digest(original[name])) for name,ids in zip(NAMES,TARGETS)]
                batch=f.perform(base,"review_changes",dict(action="preview",project="日程",edits=edits))
                assert snapshot()==original
                assert batch["state"]=="ready" and all(r["state"]=="ready" for r in batch["files"])
                return batch
            def action(item,op,**options):
                return rb.local(item["batch_id"],item["revision"],op,[0,1,2] if op=="apply" else None,**options)
            saved=[]
            start=time.perf_counter()
            for i in ([0,1,2] if method=="single" else [None]):
                record=prepare(i)
                result=action(record,"apply")
                assert result["state"]=="applied"
                saved.append(result)
            assert observe()==[NEW]*9
            for record in reversed(saved):
                assert action(record,"undo")["state"]=="restored"
            assert snapshot()==before
            seconds=time.perf_counter()-start
            record=prepare(1 if method=="single" else None)
            kwargs={} if method=="single" else {"parts":{str(i):[1] for i in range(3)}}
            some=action(record,"apply",**kwargs)
            assert some["state"]=="applied" and observe()==[OLD,NEW,OLD]*3
            assert action(some,"undo")["state"]=="restored" and snapshot()==before
            pending=prepare(0 if method=="single" else None)
            notify=Document(root/NAMES[0])
            notify.add_paragraph("已由另一位编辑更新。")
            notify.save(root/NAMES[0])
            latest=snapshot()
            assert latest!=before
            denied=action(pending,"apply")
            assert denied["state"]=="ready" and snapshot()==latest
            return dict(mode=method,preview=len(saved),save=len(saved),undo=len(saved),positions=9,
                        formula_kept=True,exact_restore=True,selective=True,conflict_stopped=True,
                        seconds=round(seconds,4),samples=[f.digest(before[n]) for n in NAMES])

if __name__=="__main__":
    sys.path.insert(0,str(HERE/"src/Claude-HostFiles"))
    if len(sys.argv)!=3 or sys.argv[1] not in ("samples","single","all"):
        raise SystemExit("compare_review.py samples|single|all <synthetic sample directory>")
    mode=sys.argv[1]
    folder=Path(sys.argv[2])
    if mode=="samples":
        folder.mkdir()
        make(folder)
    else:
        print(json.dumps(trial(folder,mode),ensure_ascii=False))
