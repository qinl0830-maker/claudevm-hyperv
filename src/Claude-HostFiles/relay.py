"""Elevated transport. Only the registered workstation and the one VSOCK port."""
import _winapi as w,sys,socket,time,re,os,subprocess,json
from pathlib import Path
from multiprocessing.connection import PipeConnection
BASE=Path(__file__).absolute().parent
VM=BASE.parent/"Claude-HyperV"
ID=str(__import__('uuid').UUID((VM/'state/WS.id').read_text().strip()))
ADDR=(ID,"0000c476-facb-11e6-bd58-64006a7986d3")
MAX=4*1024*1024
def pipe(name):
    if not re.fullmatch("[a-f0-9]{32}",name): raise ValueError()
    h=w.CreateFile("\\\\.\\pipe\\CVMHostFiles-"+name,w.GENERIC_READ|w.GENERIC_WRITE,0,w.NULL,w.OPEN_EXISTING,w.FILE_FLAG_OVERLAPPED|0x100000,w.NULL)
    w.SetNamedPipeHandleState(h,w.PIPE_READMODE_MESSAGE,None,None)
    return PipeConnection(h)
def transfer(batch):
    if not re.fullmatch("[a-f0-9]{32}",batch):raise ValueError()
    worker=VM/"app/Worker.ps1"
    proc=subprocess.run([str(Path(os.environ["SystemRoot"])/"System32/WindowsPowerShell/v1.0/powershell.exe"),"-NoProfile","-NonInteractive","-ExecutionPolicy","Bypass","-File",str(worker)],input=json.dumps(dict(op="send",batch=batch,review=True)).encode()+b"\n",stdout=subprocess.PIPE,cwd=VM,creationflags=subprocess.CREATE_NO_WINDOW)
    result=json.loads(proc.stdout.splitlines()[-1])
    return "sent" if result["ok"] else "send failed "+str(result.get("code"))
def main():
    if (VM/"state/WS.id").read_text().strip()!=ID:return
    with pipe(sys.argv[1]) as p:
        if len(sys.argv)==3:
            p.send_bytes(transfer(sys.argv[2]).encode())
        else:p.send_bytes(b"ready")
        while not p.poll(0.65):
            with socket.socket(socket.AF_HYPERV,socket.SOCK_STREAM,socket.HV_PROTOCOL_RAW) as s:
                s.settimeout(2)
                err=s.connect_ex(ADDR)
                if err:
                    if err==10013:
                        p.send_bytes(b"denied");return
                    continue
                s.settimeout(12)
                p.send_bytes(b"connected")
                s.sendall(p.recv_bytes(100)+b"\n")
                try:
                    with s.makefile("rb") as f:line=f.readline(MAX)
                except OSError:line=b""
                p.send_bytes(line)
                answer=p.recv_bytes(MAX)
                try:s.sendall(answer+b"\n")
                except OSError:pass
if __name__=="__main__":
    try:main()
    except (EOFError,OSError):pass
