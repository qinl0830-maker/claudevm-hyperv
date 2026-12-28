"""Pictures of the confirmation window with everyday files.  batch_shots.py <BatchWindow.exe> <picture folder>   (toolkit Python)"""
import base64, io, json, os, subprocess, sys, tempfile
from pathlib import Path
from unittest.mock import patch
ROOT = Path(__file__).resolve().parents[1]; sys.path[:0] = [str(ROOT), str(ROOT/"test_native")]
import test_office_flow as t


class Shots(t.Whole):
    def runTest(self):
        def shot(name, batch, size="--render"):
            view = t.review_local.model(batch["batch_id"]); done = subprocess.run([sys.argv[1], size], input=json.dumps(view, ensure_ascii=False).encode(), capture_output=True, timeout=40, creationflags=subprocess.CREATE_NO_WINDOW)
            self.assertEqual(0, done.returncode, done.stderr.decode("utf-8", "replace")); (Path(sys.argv[2])/(name+".png")).write_bytes(done.stdout); print(name, len(done.stdout))
        w = lambda text: self.where(t.WORD, text)
        batch = self.preview(self.edit(t.WORD, w("合同总价"), "人民币 100000 元整", "人民币 120000 元整"), self.edit(t.WORD, w("交货日期"), "12 月 1 日", "12 月 15 日"), self.edit(t.BOOK, "报价!B3", "3200", "2980"), self.edit(t.BOOK, "报价!E3", "2026-12-02", "2026-12-15"), self.edit(t.SHOW, "slide2:p2", "10万元", "12万元"))
        shot("batch-several", batch); shot("batch-small", batch, "--small"); saved = self.local(batch, "apply", [0, 1, 2]); back = self.local(saved, "undo"); shot("batch-undone", back)
        self.enterContext(patch.object(t.grants, "review_only", return_value=True)); doc = t.Document(io.BytesIO(self.first[t.WORD])); table = doc.tables[0]._tbl; table.getparent().remove(table); doc.paragraphs[3].runs[-2].text = "15"; out = io.BytesIO(); doc.save(out)
        staged = self.hand_in(t.WORD, out.getvalue()); show = self.hand_in(t.SHOW, self.better(t.SHOW))
        shot("batch-whole", self.preview(dict(path="采购/"+t.WORD, expected=self.sha(t.WORD), copy=staged["staged"], copy_sha256=staged["sha256"]), dict(path="采购/"+t.SHOW, expected=self.sha(t.SHOW), copy=show["staged"], copy_sha256=show["sha256"])))


if __name__ == "__main__":
    result = t.unittest.TextTestRunner().run(Shots()); sys.exit(not result.wasSuccessful())
