"""Owner-only local window. Preview in memory; publish new copies, never edit the input."""
import ctypes
from ctypes import wintypes
from contextlib import ExitStack
import msvcrt
import json
import os
from pathlib import Path
import re
import secrets
import subprocess
import sys
import time
import zipfile

sys.path.insert(0,str(Path(__file__).resolve().parent))
import files as f
import review_batches as batch

DIALOG_SHA256="@DESK_SHA256@"
FORMATS=f.fmt.OFFICE|{".txt",".md"}

def _source(raw):
    if not isinstance(raw,str) or not re.match(r"^[a-zA-Z]:[\\/]",raw) or len(raw)>1250:
        raise ValueError("仅可选择本机文件。")
    path=f.access.ordinary(raw)
    if path.suffix.lower() not in FORMATS or f.access.closed(path.name,False):
        raise ValueError("仅支持普通 DOCX、XLSX、PPTX、TXT 或 MD 文件。")
    if any(p.lower()=="onedrive" or p.lower().startswith("onedrive - ") for p in path.parts[1:-1]):
        raise ValueError("请使用已下载到本地普通目录的副本。")
    return path

def _hold(path):
    # Share reads only. A concurrent writer or rename must block publication.
    kernel=ctypes.WinDLL("kernel32",use_last_error=True)
    create=kernel.CreateFileW
    create.argtypes=(wintypes.LPCWSTR,wintypes.DWORD,wintypes.DWORD,wintypes.LPVOID,
                     wintypes.DWORD,wintypes.DWORD,wintypes.HANDLE)
    create.restype=wintypes.HANDLE
    handle=create(str(_source(str(path))),0x80000000,1,None,3,0x00200000,None)
    if handle==wintypes.HANDLE(-1).value:
        raise OSError("read lock")
    try:
        descriptor=msvcrt.open_osfhandle(handle,os.O_RDONLY|os.O_BINARY)
    except OSError:
        kernel.CloseHandle(wintypes.HANDLE(handle))
        raise
    return os.fdopen(descriptor,"rb")

def _keep_zone(source,dest):
    # Keep Office/Windows trust protections, without copying URLs or referrer metadata.
    try:
        with Path(str(source)+":Zone.Identifier").open("rb") as marker:
            label=marker.read(16385)
    except FileNotFoundError:
        return
    match=re.search(rb"(?im)^[ \t]*ZoneId[ \t]*=[ \t]*([0-4])[ \t\r]*$",label)
    zone=match[1] if match and len(label)<=16384 else b"4"
    value=b"[ZoneTransfer]\r\nZoneId="+zone+b"\r\n"
    stream=Path(str(dest)+":Zone.Identifier")
    with stream.open("xb") as out:
        out.write(value)
    if stream.read_bytes()!=value:
        raise ValueError("无法保留下载文件的安全标记，已停止导出。")

class Session:
    def __init__(self,destination):
        self.destination=destination
        self.ticket=None
        self.prepared={}
        self.published=None

    def preview(self,paths,old,new):
        self.ticket=None
        self.prepared={}
        if not isinstance(paths,list) or not 1<=len(paths)<=batch.LIMIT or not all(isinstance(p,str) for p in paths):
            raise ValueError("每批可选 1 至 12 份文件。")
        if not isinstance(old,str) or not isinstance(new,str):
            raise ValueError("请填写查找内容和新文字。")
        rows=[]
        total=0
        names=set()
        for i,raw in enumerate(paths):
            row=dict(state="skipped",path=Path(raw).name)
            rows.append(row)
            try:
                path=_source(raw)
                key=path.name.casefold()
                if key in names:
                    raise ValueError("文件重名，请分别处理。")
                names.add(key)
                body=f.fmt.raw(path)
                output,fields=batch._suggest(path,body,{"old":old,"new":new,"target":"*"})
            except (ValueError,OSError,zipfile.BadZipFile,LookupError,TypeError,SyntaxError,RuntimeError) as e:
                row["reason"]=str(e) if type(e) is ValueError and re.search(r"[\u4e00-\u9fff]",str(e)) else "无法读取，请检查文件格式、加密状态和本地权限。"
                continue
            total+=len(body)+len(output)
            if total>64*batch.MIB:
                self.prepared={}
                raise ValueError("原件与副本合计超过 64 MiB，请减少本批文件。")
            self.prepared[i]=(path,f.digest(body),output,fields)
            row.update(fields,state="ready")
        self.ticket=secrets.token_hex(24)
        return dict(state="preview",files=rows,ticket=self.ticket)

    def export(self,ticket,selected,parts=None):
        if not self.ticket or ticket!=self.ticket:
            raise ValueError("预览已失效，请重新预览。")
        if (type(selected) is not list or not selected or
            any(type(i) is not int or i not in self.prepared for i in selected) or len(set(selected))!=len(selected)):
            raise ValueError("请勾选可导出的文件。")
        subset=batch.selections(parts,selected)
        selection=[self.prepared[i] for i in selected]
        chosen=[]
        self.ticket=None
        self.prepared={}
        with ExitStack() as stack:
            try:
                for i,(path,sha,output,fields) in zip(selected,selection):
                    file=stack.enter_context(_hold(path))
                    info=os.fstat(file.fileno())
                    if (info.st_nlink!=1 or not os.path.samestat(info,path.lstat()) or
                        info.st_size>f.fmt.MAX or f.digest(file.read(f.fmt.MAX+1))!=sha):
                        raise ValueError("version")
                    if i in subset:
                        file.seek(0)
                        output,_=batch.select_groups(path,file.read(f.fmt.MAX+1),fields,subset[i])
                    chosen.append((path,sha,output))
            except (ValueError,OSError):
                raise ValueError("选中文件的版本已变化、已移动或正被占用。未导出，请重新预览。") from None
            return self._publish(chosen)

    def _publish(self,chosen):
        root=f.policy.local(self.destination)
        root.mkdir(exist_ok=True)
        stamp=time.strftime("%Y%m%d-%H%M%S")+"-"+secrets.token_hex(4)
        stage=f.policy.local(root/(".part-"+stamp))
        final=f.policy.local(root/("已修改-"+stamp))
        stage.mkdir()
        created=[]
        try:
            for path,sha,output in chosen:
                dest=f.policy.local(stage/path.name)
                with dest.open("xb") as out:
                    created.append(dest)
                    out.write(output)
                    out.flush()
                    os.fsync(out.fileno())
                _keep_zone(path,dest)
                if f.fmt.raw(dest)!=output:
                    raise ValueError("副本校验失败。")
            f.policy.local(stage).rename(f.policy.local(final))
        except Exception:
            for p in created:
                try:f.policy.local(p).unlink(missing_ok=True)
                except (ValueError,OSError):pass
            try:f.policy.local(stage).rmdir()
            except (ValueError,OSError):pass
            raise
        self.published=final
        return dict(state="exported",directory=str(final),count=len(chosen))

    def handle(self,message):
        action=message.get("action")
        if action=="clear":
            self.ticket=None
            self.prepared={}
            return dict(state="cleared")
        if action=="open" and self.published:
            folder=f.policy.local(self.published)
            if not folder.is_dir():
                raise ValueError("导出目录已移动。")
            os.startfile(str(folder),"explore")
            return dict(state="opened")
        if action=="preview":
            return self.preview(message["paths"],message["old"],message["new"])
        if action=="export":
            return self.export(message["ticket"],message["selected"],message.get("parts"))
        raise ValueError("该操作不可用。")

def serve(reader,writer,session):
    def reply(view):
        data=json.dumps(view,ensure_ascii=False,separators=(",",":")).encode("utf-8")
        writer.write(data+b"\n")
        writer.flush()
    samples=[f.BASE/"samples"/name for name in ("参会通知.docx","会议日程.xlsx","开场演示.pptx")]
    reply(dict(state="ready",samples=list(map(str,samples)) if all(x.is_file() for x in samples) else []))
    while True:
        line=reader.readline(131073)
        if not line or len(line)>131072 or not line.endswith(b"\n"):
            return
        try:
            data=session.handle(json.loads(line))
        except Exception as ex:
            note=str(ex) if type(ex) is ValueError and re.search(r"[\u4e00-\u9fff]",str(ex)) else "未能完成操作，请核对文件、磁盘空间和写入权限。"
            data=dict(state="error",message=note)
        reply(data)

def main():
    if len(sys.argv)!=1 or ctypes.windll.shell32.IsUserAnAdmin():
        raise ValueError("ordinary local user only")
    dialog=f.BASE/"CopyDesk.exe"
    if f.digest(f.fmt.raw(dialog)).upper()!=DIALOG_SHA256:
        raise ValueError("window integrity")
    with subprocess.Popen([str(dialog)],cwd=f.BASE,creationflags=subprocess.CREATE_NO_WINDOW,
                          stdout=subprocess.PIPE,stdin=subprocess.PIPE,stderr=subprocess.DEVNULL) as child:
        try:
            serve(child.stdout,child.stdin,Session(f.BASE.parent/"导出文件"))
        except BrokenPipeError:
            pass
        finally:
            child.stdin.close()
        if child.wait()!=0:
            raise ValueError("local window failed")

if __name__=="__main__":
    try:
        main()
    except Exception:
        ctypes.windll.user32.MessageBoxW(None,"请用普通用户打开完整的文件工作台目录。","ClaudeVM",16)
        raise SystemExit(2)
