"""Windows owner UI. No listener, IPC server or command arguments to approve changes."""
from pathlib import Path
import ctypes
import hmac
import json
import os
import re
import secrets
import subprocess
import sys
import uuid
sys.path.insert(0,str(Path(__file__).resolve().parent))
import files as f
import review_batches as batch

EXPECTED = "@BATCH_SHA256@"
WINDOW = "@WINDOW_SHA256@"
NAMES = ("参会通知.docx","会议日程.xlsx","开场演示.pptx")
TARGETS = ("document:p2","日程!C5","slide1:p1")


def demo_available():
    return all((f.BASE/"samples"/name).is_file() for name in NAMES)


def new_demo():
    if not demo_available():
        raise ValueError("此版本未附带样本。")
    name="说明会-"+uuid.uuid4().hex[:6]
    dest=f.check(f.PROJECTS,name,True)
    dest.mkdir(exist_ok=False)
    edits=[]
    for doc,target in zip(NAMES,TARGETS):
        data=f.fmt.raw(f.BASE/"samples"/doc)
        path=f.check(f.PROJECTS,name+"/"+doc)
        with path.open("xb") as out:
            out.write(data)
        edits.append(dict(path=name+"/"+doc,target=target,expected=f.digest(data),old="14:00",new="15:30"))
    return batch.guest("preview",name,edits)["batch_id"]


def model(selected=None):
    with batch.exclusive():
        folders = [d for d in batch._store().iterdir() if batch.ID.fullmatch(d.name)]
        folders.sort(key=lambda d:d.stat().st_mtime_ns,reverse=True)
        rows=[]
        current=None
        for folder in folders:
            doc=batch._read(folder.name)
            rows.append({k:doc[k] for k in ("batch_id","created","project","state")})
            if (selected is None and current is None) or selected==folder.name:
                current=batch._public(doc)
                if doc["state"]=="ready":
                    # For the owner's eyes only. The window opens read-only copies of both versions.
                    for index,(row,full) in enumerate(zip(current["files"],doc["files"])):
                        blob=folder/f"{index}.proposed"
                        if row["state"]=="ready" and not full.get("partial") and blob.is_file() and Path(full["path"]).suffix.lower() in f.fmt.BINARY|{".txt",".md"}:
                            row.update(proposed=full["proposed"],blob=str(blob),file=str(f.places.resolve(re.split(r"[/\\]",full["path"]))))
        return dict(challenge=secrets.token_hex(24),history=rows,current=current,demo=demo_available())


def respond(view,reply):
    if not hmac.compare_digest(reply.get("challenge",""),view["challenge"]):
        raise ValueError("窗口已失效。")
    row=view["current"]
    action=reply["action"]
    if action=="new_demo":
        return new_demo()
    if action=="refresh":
        return None
    if action=="select" and reply.get("batch_id") in {r["batch_id"] for r in view["history"]}:
        return reply["batch_id"]
    bid=row["batch_id"]
    if action in ("project","backup"):
        with batch.exclusive():
            doc=batch._read(bid)
            if action=="backup":
                path=batch._folder(bid)
            else:
                if batch._project(doc["project"])!=doc["ref"]:
                    raise ValueError("项目目录已更换。")
                path=f.check(f.PROJECTS,doc["project"],True)
            if path.is_dir():
                os.startfile(str(path),"explore")
    else:
        batch.local(bid,row["revision"],action,reply.get("selected"),parts=reply.get("parts"))
    return bid


def overview(select=None):
    """What the main window needs to know. It holds no file content."""
    import places
    with batch.exclusive():
        waiting=sum(doc["state"] not in batch.CLOSED for doc in batch._history())
    return dict(changes=str(f.policy.local(f.BASE/"changes")),gates=str(batch._store()),python=sys.executable,
                tool=str(Path(__file__).resolve().with_name("places.py")),projects=places.listing(),
                pending=waiting,select=select)


def main():
    """--project only chooses what is shown first. Nothing can be approved from outside the window."""
    choice=sys.argv[2] if len(sys.argv)==3 and sys.argv[1]=="--project" else None
    if (len(sys.argv)!=1 and choice is None) or ctypes.windll.shell32.IsUserAnAdmin():
        raise ValueError("请以普通用户从本机打开项目与改动。")
    if demo_available(): # the portable trial shows its samples straight away
        return batches()
    window=f.BASE/"review"/"ReviewWindow.exe"
    if f.digest(f.fmt.raw(window)).upper()!=WINDOW:
        raise ValueError("项目与改动程序与安装记录不符。")
    while True:
        result=subprocess.run([str(window)],cwd=window.parent,input=json.dumps(overview(choice),ensure_ascii=False).encode("utf-8"),
            stdout=subprocess.PIPE,stderr=subprocess.DEVNULL)
        if result.returncode:
            raise ValueError("无法打开本机项目与改动窗口。")
        if result.stdout.strip()!=b"batches":
            return
        batches()


def batches():
    selected=None
    current=model()
    if current["demo"] and not current["history"]:
        selected=new_demo()
    while True:
        dialog=f.BASE/"BatchWindow.exe"
        if f.digest(f.fmt.raw(dialog)).upper()!=EXPECTED:
            raise ValueError("项目与改动程序与安装记录不符。")
        view=model(selected)
        result=subprocess.run([str(dialog)],cwd=f.BASE,
            input=json.dumps(view,ensure_ascii=False).encode("utf-8"),
            stdout=subprocess.PIPE,stderr=subprocess.DEVNULL,creationflags=subprocess.CREATE_NO_WINDOW)
        if result.returncode:
            raise ValueError("无法打开本机项目与改动窗口。")
        if not result.stdout:
            break
        try:
            selected=respond(view,json.loads(result.stdout))
        except (ValueError,OSError):
            ctypes.windll.user32.MessageBoxW(None,"操作未确认。请刷新记录，核对文件版本和权限。","项目与改动",48)
            selected=None


if __name__=="__main__":
    try:
        main()
    except Exception:
        ctypes.windll.user32.MessageBoxW(None,"请以普通用户打开并检查本机的项目与改动组件和项目目录。","ClaudeVM",16)
