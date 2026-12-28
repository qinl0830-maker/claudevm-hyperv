"""Private status from authenticated requests and non-content receiver receipts."""
import json
import os
from pathlib import Path
import re
import sys
import tempfile
import time
sys.path.insert(0, str(Path(__file__).resolve().parent))
import files as f

VERSION="4.4"
KNOWN={"read_file","write_file","edit_file","restore_file","search_files","create_directory","review_video",
       "review_changes","open_copy","save_copy","ask_owner","workstation_tools","project_command","project_task"}
RECEIPTS={"ready","paste-key","unavailable","guest-unfocused","refused","access-denied",
          "receiver-unavailable","no-text-or-focus","focus-lost","failed","changed",
          "selftest-failed","readback-failed","native","hotkey-busy","unknown","manual"}
ROUTES={"none","mixed-text","web-mixed","text","files","image"}


def _safe_caps(meta):
    if not isinstance(meta,dict):
        return dict(guest_version=None,guest_tools=[])
    version=meta.get("guest_version")
    tools=meta.get("guest_tools")
    if (not isinstance(version,str) or not re.fullmatch(r"[0-9]{1,3}\.[0-9]{1,3}",version)
            or not isinstance(tools,list) or len(tools)>40):
        return dict(guest_version=None,guest_tools=[])
    return dict(guest_version=version,guest_tools=sorted({t for t in tools if isinstance(t,str) and t in KNOWN}))


_said=(None,0)
def publish(meta):
    """Called only after host.process verifies the existing request MAC. The same news is written every few seconds only."""
    global _said
    try:
        dest=f.policy.local(f.BASE/"bridge-receipt.json")
        doc=dict(host_version=VERSION,pid=os.getpid(),**_safe_caps(meta))
        if _said[0]==(str(dest),doc) and time.monotonic()-_said[1]<5 and dest.is_file():return
        _said=((str(dest),doc),time.monotonic())
        with tempfile.NamedTemporaryFile(dir=f.BASE,delete=False) as stream:
            stream.write(json.dumps(doc).encode("ascii"))
        try:
            os.replace(stream.name,dest)
        finally:
            Path(stream.name).unlink(missing_ok=True)
    except (OSError,ValueError):
        pass


def _receipt(name):
    latest={"state":"unknown","at":None}
    newest=-1
    for side in ("clipboard","view"):
        try:
            p=f.policy.local(f.BASE/side/name)
            st=p.stat()
            if st.st_nlink!=1 or st.st_size>120 or st.st_mtime_ns<=newest:
                continue
            newest=st.st_mtime_ns
            parts=p.read_text("ascii").strip().split(" ")
            latest=dict(state="unknown",at=None)
            if not re.fullmatch(r"\d\d:\d\d:\d\d",parts[0]):
                continue
            if name=="paste-route.txt" and len(parts)==4 and parts[1] in ROUTES and parts[3] in ("focused","background"):
                latest.update(kind=parts[1],focus=parts[3])
                status=parts[2]
            elif len(parts)==2:
                status=parts[1]
            else:
                continue
            if re.fullmatch("native-(match|empty|different|timeout)-(paste-key|clipboard-only)",status):
                status="paste-key" if status.endswith("-paste-key") else "unknown"
            if status in RECEIPTS:
                latest.update(state=status if 0<=time.time()-st.st_mtime<=180 else "stale",
                              at=time.strftime("%m-%d %H:%M:%S",time.localtime(st.st_mtime)))
        except (ValueError,OSError):
            continue
    return latest


def request_probes():
    for side in ("clipboard","view"):
        try:
            dest=f.policy.local(f.BASE/side/"probe.request")
            if dest.parent.is_dir():
                if dest.exists() and (not dest.is_file() or dest.stat().st_nlink!=1 or dest.stat().st_size!=0):
                    continue
                dest.touch()
        except (OSError,ValueError):
            continue


def snapshot():
    result=dict(host_version=VERSION,guest_version=None,guest_tools=[],last_request=None,live_receipt=False,
                text=_receipt("paste-state.txt"),attachments=_receipt("attachment-state.txt"),route=_receipt("paste-route.txt"))
    try:
        path=f.policy.local(f.BASE/"bridge-receipt.json")
        st=path.stat()
        if st.st_size>2048 or st.st_nlink!=1:
            return result
        doc=json.loads(path.read_bytes())
        if isinstance(doc,dict):
            result.update(_safe_caps(doc))
            result["last_request"]=time.strftime("%m-%d %H:%M:%S",time.localtime(st.st_mtime))
            result["live_receipt"]=(doc.get("host_version")==VERSION and 0<=time.time()-st.st_mtime<=180)
    except (OSError,ValueError):
        pass
    return result


def summary():
    import project_shell as shell
    s=snapshot()
    version=s["guest_version"]
    guest=("等待工具回执。先在 Claude 进行一次只读查询，找不到工具时再检查接入。" if not version else
           "上次回执 "+version+" · "+str(len(s["guest_tools"]))+" 项工具 · "+s["last_request"])
    if version and (version!=VERSION or "review_changes" not in s["guest_tools"]):
        guest+=" · 文件桥需更新"
    elif version and not s["live_receipt"]:
        guest+=" · 回执过期，请重新查询"
    elif version:
        guest+=" · 项目与改动可用"
    backend={"cli":"命令行入口","classic":"经典兼容入口"}.get(shell._backend(),"未检测到入口，请检查 Windows 沙盒")
    def show(obj):
        state=obj["state"]
        text={"ready":"已就绪","stale":"回执已过期","paste-key":"已发粘贴键",
              "guest-unfocused":"请点入输入框","focus-lost":"焦点已移开","unknown":"待确认"}.get(state,"未就绪")
        return text+(" "+obj["at"][6:] if obj["at"] else "")
    hint="文字无响应时可以右键粘贴。附件未确认时先检查聊天框，避免重复上传。"
    if s["route"]["state"]=="hotkey-busy":
        hint="快捷键被占用，请检查其他快捷键工具。文字可右键粘贴。"
    elif s["route"]["state"]=="changed":
        hint="剪贴板内容已变化，已取消本次传输。核对输入框后再复制粘贴。"
    return "\n".join(("本机文件桥 "+VERSION+"     ·     沙盒  "+backend,
        "工作机  "+guest,"文字  "+show(s["text"])+"     ·     附件  "+show(s["attachments"]),hint))


if __name__=="__main__":
    if sys.argv[1:]==["--probe"]:
        request_probes()
        time.sleep(1.5)
    elif sys.argv[1:]!=["--summary"]:
        raise SystemExit(2)
    print(summary())
