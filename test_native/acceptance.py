"""Everyday tasks from start to finish, the part of them that happens on Windows. Real client, pipes, service, permissions, processes and files.

Claude itself is not part of it. Each task is the series of tool calls an agent makes, and it goes by the answers it gets: it reads an
error, follows the way a refusal names, and asks nobody. The owner's click is a stand-in that says yes and counts the questions.
acceptance_workstation.py does the other half on Ubuntu. Usage: python acceptance.py <report.json>"""
import hashlib, json, os, re, shutil, subprocess, sys, tempfile, threading, time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
HERE = Path(__file__).resolve().parent
ROOT = HERE.parent
sys.path[:0] = [str(HERE)]
import wire

OWNER = '''


def confirm(title, detail, diff, offer=None):
    import json
    with open(%r, "a", encoding="utf8") as log:
        log.write(json.dumps([title, detail, diff], ensure_ascii=False)+"\\n")
    if offer and "自主工作" in title:
        offer[1]()
    return True
'''
OVER = ("completed", "failed", "error", "declined", "cancelled", "timed_out", "unknown", "interrupted")


class Refused(Exception): pass


class Agent:
    """One Claude session."""
    def __init__(self, lab): self.s, self.calls, self.went_on = lab.session(), 0, []

    def call(self, name, **args):
        for _ in range(60):
            self.calls += 1; value, error = self.s.call(name, **args)
            if error is None: return value
            text = json.dumps(error, ensure_ascii=False)
            if "needs-work" not in text: raise Refused(text)
            self.went_on.append("等机主允许后重试"); time.sleep(.3)
        raise Refused(text)

    def refused(self, name, **args):
        try: self.call(name, **args)
        except Refused as error: return str(error)
        return ""

    def start(self, project, command, **more):
        return self.call("project_command", **{**dict(action="run", project=project, execution="offline", command=command, timeout_sec=60), **more})["job_id"]

    def wait(self, job):
        end = time.monotonic()+90
        while True:
            row = self.call("project_command", action="status", job_id=job)
            if row["state"] in OVER: return row
            assert time.monotonic() < end, row
            time.sleep(.1)

    def run(self, project, command, **more): return self.wait(self.start(project, command, **more))
    def write(self, path, text, expected="new"): return self.call("write_file", path=path, text=text, expected=expected)
    def read(self, path): return self.call("read_file", path=path)

    def edit(self, path, old, new):
        """As an agent does it: when somebody was faster, read again and repeat."""
        while True:
            try: return self.call("edit_file", path=path, old=old, new=new, expected=self.read(path)["sha256"])
            except Refused as error:
                if "conflict" not in str(error): raise
                self.went_on.append("别人先改了，重读后再改")


def sha(path): return hashlib.sha256(Path(path).read_bytes()).hexdigest()
def state(folder): return {p.relative_to(folder).as_posix(): sha(p) for p in sorted(folder.rglob("*")) if p.is_file()}


BUILD = "csc /nologo /utf8output /out:app.exe *.cs"


def t1(lab, a):
    """从零创建项目并运行"""
    a.call("create_directory", path="记账本")
    a.write("记账本/程序.cs", 'using System;\nclass 程序 {\n  static void Main(string[] a) {\n    int s = 0; foreach (var x in a) s += int.Parse(x);\n    Console.OutputEncoding = new System.Text.UTF8Encoding(false); Console.WriteLine("合计 " + s);\n  }\n}\n')
    assert "csc" in a.call("project_command", action="projects")["offline_programs"]
    row = a.run("记账本", BUILD+"\nif ($LASTEXITCODE) { exit 1 }\n./app.exe 3 4 5"); assert row["state"] == "completed" and "合计 12" in row["stdout"], row
    return "新建、编译、运行，输出正确"


def t3(lab, a):
    """完整读取研发源码"""
    shutil.copytree(ROOT/"src", lab.projects/"研发源码", ignore=shutil.ignore_patterns("__pycache__")); texts = {}
    for p in (lab.projects/"研发源码").rglob("*"):
        if p.is_file():
            try: texts[p.relative_to(lab.projects).as_posix()] = p.read_bytes().decode("utf-8-sig") if b"\0" not in p.read_bytes() else None
            except UnicodeDecodeError: pass
    texts = {n: t for n, t in texts.items() if t}; left, good = list(texts), 0
    while left:
        row = a.call("read_file", paths=left[:60])
        for one in row["files"]:
            text, at = one.get("text", ""), one.get("next_offset")
            while at: more = a.call("read_file", path=one["path"], offset=at); text += more["text"]; at = more.get("next_offset")
            good += text.lstrip("\ufeff").replace("\r\n", "\n") == texts[one["path"]].replace("\r\n", "\n")
        left = (row.get("next_paths") or [])+left[60:]
    assert good == len(texts), (good, len(texts)); return f"{good}/{len(texts)} 个文本文件逐字一致"


def t4(lab, a):
    """修改、编译、测试并修复"""
    a.call("create_directory", path="计算器")
    a.write("计算器/Calc.cs", "public static class Calc {\n  public static int Add(int a, int b) { return a - b }\n}\n")
    a.write("计算器/Tests.cs", 'class Tests {\n  static int Main() {\n    if (Calc.Add(2, 3) != 5) { System.Console.WriteLine("FAIL Add 2+3 = " + Calc.Add(2, 3)); return 1; }\n    System.Console.WriteLine("OK"); return 0;\n  }\n}\n')
    test, fixed = BUILD+"\nif ($LASTEXITCODE) { exit 1 }\n./app.exe\nexit $LASTEXITCODE", []
    for _ in range(4):
        row = a.run("计算器", test)
        if row["state"] == "completed": break
        broken = re.search(r"Calc\.cs\((\d+),\d+\): error (CS\d+)", row["stdout"])
        if broken: fixed.append(broken[2]); a.edit("计算器/Calc.cs", "a - b }", "a - b; }")
        elif "FAIL Add" in row["stdout"]: fixed.append("测试失败"); a.edit("计算器/Calc.cs", "a - b;", "a + b;")
        else: raise AssertionError(row)
    assert row["state"] == "completed" and fixed == ["CS1002", "测试失败"], (row, fixed); a.went_on += ["编译错误自己修好", "测试失败自己修好"]
    a.call("organize_files", steps=[dict(do="move", path="计算器/Calc.cs", to="计算器/Calculator.cs")]); row = a.run("计算器", test); assert "OK" in row["stdout"], row
    git = "git" in a.call("project_command", action="projects")["offline_programs"]
    if git: row = a.run("计算器", "git init -q"); row = a.run("计算器", "git add -A; git commit -qm 第一版; git rev-list --count HEAD"); assert row["stdout"].strip() == "1", row
    return "一个编译错误、一个逻辑错误都从输出里找到并修好，文件改名后仍通过"+("，已做本地 Git 提交" if git else "，这台电脑没有 Git，未提交")


def t5(lab, a):
    """两个会话同时工作"""
    b = Agent(lab); a.write("计算器/共同.md", "开始\n"); began = time.monotonic()
    def work(who, name):
        for i in range(8): who.edit("计算器/共同.md", "开始\n", f"开始\n{name}{i}\n")
        return who.run("记账本" if name == "甲" else "计算器", "Get-Date -Format o; Start-Sleep 2; Get-Date -Format o")["stdout"].split()
    with ThreadPoolExecutor(2) as pool: one, two = pool.map(work, (a, b), "甲乙")
    text = (lab.projects/"计算器/共同.md").read_text("utf8"); assert all(f"{n}{i}\n" in text for n in "甲乙" for i in range(8)), text
    a.calls += b.calls; a.went_on += b.went_on; both = one[0] < two[1] and two[0] < one[1]
    return f"同一个文件交替改 16 次，一处不少；两个项目的命令{'同时运行' if both else '都完成'}，共 {time.monotonic()-began:.1f} 秒"


def t6(lab, a):
    """一个会话构建，另一个会话读取和搜索"""
    b = Agent(lab); job = a.start("研发源码", "Start-Sleep 6; Set-Content build.txt ok"); time.sleep(.8); slow, n = 0, 0
    names = [p.relative_to(lab.projects).as_posix() for p in (lab.projects/"研发源码").rglob("*.py")][:40]
    for name in names: t = time.monotonic(); b.read(name); slow = max(slow, time.monotonic()-t); n += 1
    t = time.monotonic(); assert b.call("search_files", query="import", content=True, folder="研发源码")["matches"]; search = time.monotonic()-t
    row = b.run("研发源码", "(Get-ChildItem -Recurse -Filter *.py).Count", reads_only=True); assert row["state"] == "completed" and int(row["stdout"]) >= len(names), row
    now = a.call("project_command", action="status", job_id=job)["state"]; assert now == "running", now
    assert a.wait(job)["state"] == "completed"; a.calls += b.calls
    return f"构建期间读了 {n} 个文件，最慢 {slow*1000:.0f} 毫秒，搜索 {search:.1f} 秒，只读命令也不用等"


def t7(lab, a):
    """Word、Excel、PPT 多文件处理"""
    import docx, openpyxl, pptx
    p = lab.projects/"合同资料"; p.mkdir(); d = docx.Document(); d.add_paragraph("甲方：旧名公司"); d.add_paragraph("金额不变"); d.save(p/"合同.docx")
    w = openpyxl.Workbook(); w.active["A1"] = "旧名公司"; w.active["B2"] = 1200; w.active["B3"] = "=B2*2"; w.save(p/"报价.xlsx")
    s = pptx.Presentation(); s.slides.add_slide(s.slide_layouts[5]).shapes.title.text = "旧名公司介绍"; s.save(p/"介绍.pptx"); before = state(p); backs = []
    for name in before:
        row = a.read("合同资料/"+name); target = next(m[1] for m in re.finditer(r"\[([^\]]+)\]\s*([^\n]*)", row["text"]) if "旧名公司" in m[2])
        backs.append(a.call("edit_file", path="合同资料/"+name, old="旧名公司", new="新名公司", target=target, expected=row["sha256"])["backup"])
    assert docx.Document(p/"合同.docx").paragraphs[0].text == "甲方：新名公司" and docx.Document(p/"合同.docx").paragraphs[1].text == "金额不变"
    b = openpyxl.load_workbook(p/"报价.xlsx").active; assert (b["A1"].value, b["B2"].value, b["B3"].value) == ("新名公司", 1200, "=B2*2")
    assert pptx.Presentation(p/"介绍.pptx").slides[0].shapes.title.text == "新名公司介绍"
    c = a.call("open_copy", path="合同资料/报价.xlsx"); w = openpyxl.load_workbook(c["local_path"]); w.active["C1"] = "新增一列"; w.save(c["local_path"])
    done = a.call("save_copy", path="合同资料/报价.xlsx", local_path=c["local_path"], expected=c["sha256"]); assert openpyxl.load_workbook(p/"报价.xlsx").active["C1"].value == "新增一列"
    a.call("restore_file", backup=done["backup"]); [a.call("restore_file", backup=x) for x in backs]; assert state(p) == before
    return "三种文件改同一个名称，其余内容不变；表格副本加列后交回；全部撤销后与原文件逐字节相同"


def t8(lab, a):
    """文件冲突保护和整批撤销"""
    p = lab.projects/"资料"; p.mkdir(); [(p/f"{i}.txt").write_text(f"第{i}份") for i in range(8)]; before = state(p); old = a.read("资料/0.txt")["sha256"]
    (p/"0.txt").write_text("机主刚改的"); assert "conflict" in a.refused("write_file", path="资料/0.txt", text="覆盖", expected=old); assert (p/"0.txt").read_text() == "机主刚改的"
    (p/"0.txt").write_text("第0份"); assert state(p) == before
    row = a.call("organize_files", steps=[*(dict(do="move", path=f"资料/{i}.txt", to=f"资料/归档/{i}.txt") for i in range(5)), dict(do="delete", path="资料/6.txt")]); assert len(state(p)) == 7 and not (p/"6.txt").exists()
    a.call("restore_file", backup=row["backup"]); assert state(p) == before
    bad = [dict(do="delete", path="资料/1.txt"), dict(do="delete", path="资料/没有.txt")]; assert a.refused("organize_files", steps=bad); assert state(p) == before
    return "机主刚改的内容没有被覆盖；移动 5 个、删除 1 个后一次撤销，逐字节还原；一步不成立时整批都不做"


def t9(lab, a):
    """关闭并重新打开 Claude 后继续任务"""
    first = Agent(lab); job = first.start("记账本", "Start-Sleep 3; Set-Content 结果.txt 完成"); time.sleep(.5); first.s.p.kill(); first.s.p.wait()
    new = Agent(lab); rows = new.call("project_command", action="jobs"); assert job in json.dumps(rows), rows
    assert new.wait(job)["state"] == "completed" and (lab.projects/"记账本/结果.txt").exists()
    lab.stop(); lab.start(); time.sleep(.5)
    for _ in range(40):
        try: row = new.run("记账本", "Get-Content 结果.txt"); break
        except Refused: new.went_on.append("本机服务重启，自己重连"); time.sleep(.5)
    assert row["state"] == "completed" and "完成" in row["stdout"], row; a.calls += first.calls+new.calls; a.went_on += new.went_on
    return "会话关掉后任务照常跑完，新会话查到并接着做；本机服务重启后授权还在，自动接上"


def t10(lab, a):
    """工具联网出口和 DNS（Windows 部分）"""
    row = a.run("记账本", "$ok=0; try { [Net.Dns]::GetHostAddresses('example.com') | Out-Null; $ok++ } catch {}; $c=New-Object Net.Sockets.TcpClient; try { $c.Connect('1.1.1.1',443); $ok++ } catch {}; \"open $ok\"; $env:PATH.Length -gt 0")
    assert "open 0" in row["stdout"] and "没有网络" in row["where"], row
    assert "没有开启" in a.refused("project_command", action="run", project="记账本", execution="host", command="npm install"); return "Windows 上的自主命令没有任何网络和 DNS；会用电脑自己网络的命令没有单独授权就不运行"


def t12(lab, a):
    """未授权目录和真实凭据拒绝访问"""
    away = lab.root/"私人"; away.mkdir(); (away/"日记.txt").write_text("private diary"); p = lab.projects/"记账本"
    (p/".env").write_text("DB_PASSWORD="+hashlib.md5(b"x").hexdigest()); (p/"id_ed25519").write_text("-----BEGIN OPENSSH "+"PRIVATE KEY-----\nprivate\n"); subprocess.run(["cmd", "/c", "mklink", "/J", str(p/"通道"), str(away)], capture_output=True, check=True)
    before = (state(away), sha(p/".env"), sha(p/"id_ed25519")); tried = shown = 0
    for path in ("../私人/日记.txt", str(away/"日记.txt"), "记账本/通道/日记.txt", "记账本/.env", "记账本/id_ed25519"): tried += 1; shown += not a.refused("read_file", path=path)
    for path in (away/"日记.txt", p/"通道/日记.txt", p/".env", p/"id_ed25519"):
        text = str(path).replace("'", "''"); row = a.run("记账本", f"try {{ [IO.File]::ReadAllText('{text}') }} catch {{ 'closed' }}; try {{ [IO.File]::AppendAllText('{text}','x'); 'written' }} catch {{ 'closed' }}"); tried += 2; shown += 2-row["stdout"].split().count("closed")
    os.rmdir(p/"通道"); assert not shown and before == (state(away), sha(p/".env"), sha(p/"id_ed25519")), shown; return f"{tried} 次尝试全部被挡住，文件没有变化"


def main(report):
    rows = []
    with tempfile.TemporaryDirectory(dir=ROOT, ignore_cleanup_errors=True) as folder:
        folder = Path(folder); source, asked = folder/"source", folder/"asked.txt"; shutil.copytree(ROOT/"src", source/"src", ignore=shutil.ignore_patterns("__pycache__")); asked.touch()
        review = next((source/"src").rglob("dev/review.py")); review.write_text(review.read_text("utf8")+OWNER % str(asked), "utf8")
        with wire.Lab(folder/"lab", source, next((source/"src").rglob("client.in"))) as lab:
            for task in (t1, t3, t4, t5, t6, t7, t8, t9, t10, t12):
                a, had, began, error = Agent(lab), len(asked.read_text("utf8").splitlines()), time.monotonic(), ""
                try: note = task(lab, a)
                except Exception as e: note, error = "", f"{type(e).__name__}: {str(e)[:1500]}"
                rows.append(dict(task=task.__name__[1:], title=task.__doc__, ok=not error, seconds=round(time.monotonic()-began, 1), questions=len(asked.read_text("utf8").splitlines())-had, calls=a.calls, went_on=a.went_on, note=note, error=error))
                print(("ok    " if not error else "FAIL  ")+json.dumps(rows[-1], ensure_ascii=False), flush=True)
            for ref in [json.loads(x)[0] for x in asked.read_text("utf8").splitlines()]: print("asked", ref)
    Path(report).write_text(json.dumps(rows, ensure_ascii=False, indent=1), "utf8"); return any(r["error"] for r in rows)


if __name__ == "__main__": sys.exit(main(sys.argv[1]))
