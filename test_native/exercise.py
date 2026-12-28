"""Run only from verify_native.py, in the freshly generated sample package."""
import json
import subprocess
import sys
from pathlib import Path
import zipfile

lab = Path.cwd()
folder = lab / "文件工作台"
app = folder / "审阅程序"
if (not __debug__ or not lab.name.startswith("window-test-") or lab.resolve() != lab
        or Path(sys.executable) != folder / "runtime/python.exe"
        or any((folder / "样本项目").iterdir()) or (app / "review-store").exists()):
    raise SystemExit("Fresh test fixture required")
sys.path.insert(0, str(app))
import copy_desk as desk
import files as f
import review_local as ui
import review_batches as batches


def invoke(*args, payload=None, code=0):
    reply = subprocess.run(args, cwd=lab, timeout=30, input=payload, capture_output=True,
                           creationflags=subprocess.CREATE_NO_WINDOW)
    assert reply.returncode == code, (args[0].name, reply.returncode, reply.stderr[:150])
    return reply.stdout


def exercise_desk():
    source = lab / "两行 测试.md"
    before = "版本 原名 和 原名\r\n保留 原名\r\n".encode()
    source.write_bytes(before)
    session = desk.Session(lab / "导出文件")
    with subprocess.Popen([lab / "DeskFixture.exe", app / "CopyDesk.exe", source],
                          stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                          creationflags=subprocess.CREATE_NO_WINDOW) as child:
        desk.serve(child.stdout, child.stdin, session)
        child.stdin.close()
        assert child.wait(timeout=30) == 0
    assert source.read_bytes() == before
    assert (session.published / source.name).read_bytes() == "版本 新名 和 新名\r\n保留 原名\r\n".encode()
    documents = list((lab / "导出文件").glob("*/*"))
    assert len(documents) == 3
    assert {x.suffix for x in documents} == {".docx", ".pptx", ".md"}
    parts = {".docx": "word/document.xml", ".pptx": "ppt/slides/slide1.xml"}
    for path in documents:
        if path.suffix in parts:
            with zipfile.ZipFile(path) as z:
                assert z.testzip() is None
                data = z.read(parts[path.suffix])
                assert b"15:30" in data and b"14:00" not in data
    print("PASS exported copies, selected text groups, CRLF and unchanged input")


def exercise_review():
    bid = ui.new_demo()
    view = ui.model(bid)
    project = f.PROJECTS / view["current"]["project"]

    def read():
        return [(project / name).read_bytes() for name in ui.NAMES]

    original = read()
    request = json.loads(invoke(lab / "DemoFixture.exe", app / "BatchWindow.exe",
                               payload=json.dumps(view, ensure_ascii=False).encode()))
    assert request["action"] == "apply" and request["selected"] == [0, 2]

    def reject(reply):
        try:
            ui.respond(view, reply)
        except ValueError:
            return
        raise AssertionError("Invalid authorization accepted")

    reject(dict(request, challenge="expired"))
    assert read() == original
    assert ui.respond(view, request) == bid
    changed = read()
    assert [a != b for a, b in zip(original, changed)] == [True, False, True]
    reject(request)
    assert read() == changed
    saved = ui.model(bid)
    assert saved["current"]["state"] == "applied"
    ui.respond(saved, dict(action="undo", challenge=saved["challenge"]))
    assert read() == original and ui.model(bid)["current"]["state"] == "restored"
    print("PASS owner selection, stale/replayed dialog rejected and byte-exact undo")

    sample = f.PROJECTS / "会务" / "参会通知.docx"
    sample.parent.mkdir()
    sample.write_bytes((lab / "三处时间.docx").read_bytes())
    edit = dict(path="会务/" + sample.name, expected=f.digest(sample.read_bytes()),
                old="14:00", new="15:30", target="*")
    bid = batches.guest("preview", "会务", [edit])["batch_id"]
    model = ui.model(bid)
    assert model["current"]["files"][0]["occurrences"] == 3
    data = lab / "model.json"
    data.write_text(json.dumps(model, ensure_ascii=False), encoding="utf8")
    invoke(lab / "ReviewFixture.exe", app / "BatchWindow.exe", data)
    assert f.digest(sample.read_bytes()) == edit["expected"]
    print("PASS real three-match Word preview, file and paragraph selection, no early writes")


assert f.PROJECTS == folder / "样本项目" and ui.demo_available()
for name in ("文件工作台.exe", "开始审阅.exe"):
    invoke(folder / name, "--verify")
    invoke(folder / name, "--apply", code=3)
exercise_desk()
exercise_review()
for name in ("文件工作台.exe", "开始审阅.exe"):
    invoke(folder / name, "--verify")
