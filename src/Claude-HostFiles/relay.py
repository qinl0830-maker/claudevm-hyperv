"""Elevated transport. Only the registered workstation and two fixed VSOCK ports."""
import _winapi as w,sys,socket,time,re,os,subprocess,json,threading
from pathlib import Path
from multiprocessing.connection import PipeConnection
BASE=Path(__file__).absolute().parent
VM=BASE.parent/"Claude-HyperV"
ID=str(__import__('uuid').UUID((VM/'state/WS.id').read_text().strip()))
ADDR=(ID,"0000c476-facb-11e6-bd58-64006a7986d3")
MAX=4*1024*1024
LANES=8
BREATH=0.006 # after a connection, until the next session can listen. An attempt that begins earlier is made in vain
def pipe(name,folders=False):
    if not re.fullmatch("[a-f0-9]{32}",name): raise ValueError()
    stop=time.monotonic()+10
    while True:
        try:h=w.CreateFile("\\\\.\\pipe\\CVMHostFiles-"+name+("-Folders" if folders else ""),w.GENERIC_READ|w.GENERIC_WRITE,0,w.NULL,w.OPEN_EXISTING,w.FILE_FLAG_OVERLAPPED|0x100000,w.NULL);break
        except OSError as error: # 231: the next free end is being prepared
            if error.winerror!=231 or time.monotonic()>stop:raise
            time.sleep(.02)
    w.SetNamedPipeHandleState(h,w.PIPE_READMODE_MESSAGE,None,None)
    return PipeConnection(h)
def transfer(batch):
    if not re.fullmatch("[a-f0-9]{32}",batch):raise ValueError()
    worker=VM/"app/Worker.ps1"
    proc=subprocess.run([str(Path(os.environ["SystemRoot"])/"System32/WindowsPowerShell/v1.0/powershell.exe"),"-NoProfile","-NonInteractive","-ExecutionPolicy","Bypass","-File",str(worker)],input=json.dumps(dict(op="send",batch=batch,review=True)).encode()+b"\n",stdout=subprocess.PIPE,cwd=VM,creationflags=subprocess.CREATE_NO_WINDOW)
    result=json.loads(proc.stdout.splitlines()[-1])
    return "sent" if result["ok"] else "send failed "+str(result.get("code"))
class Search:
    """Only one lane at a time looks for a waiting request. It looks often while Claude is working and rarely when idle."""
    def __init__(self):
        self.turn=threading.Lock();self.stop=threading.Event();self.denied=threading.Event();self.last=self.met=-1e9;self.needed=0;self.missed=0
    def pause(self):
        quiet=time.monotonic()-self.last
        # Right after a request the next one is on its way, from this session or another one.
        return 0.004 if quiet<1.5 else 0.05 if quiet<10 else 0.2 if quiet<60 else 0.65
    def patience(self):
        """An attempt that begins before anybody listens is never answered and lasts until its time is up. So it is short.

        A workstation under load answers later. The time follows the last connection, and a longer attempt now and then
        reaches one that has become slow. exchange() has a time limit of its own."""
        quiet=time.monotonic()-self.last;usual=min(2,max(0.045,2*self.needed))
        if quiet<1.5 or self.missed%4!=3:return usual
        return max(usual,0.3 if quiet<10 else 1)
    def next(self):
        with self.turn:
            self.stop.wait(max(0,self.met+BREATH-time.monotonic()))
            while not self.stop.is_set():
                s=socket.socket(socket.AF_HYPERV,socket.SOCK_STREAM,socket.HV_PROTOCOL_RAW)
                s.settimeout(self.patience());began=time.monotonic()
                err=s.connect_ex(ADDR)
                if not err:
                    self.last=self.met=time.monotonic();self.needed=self.last-began;self.missed=0;return s
                s.close();self.missed+=1
                if err==10013:
                    self.denied.set();return None
                self.stop.wait(self.pause())
def exchange(p,s):
    s.settimeout(12)
    p.send_bytes(b"connected")
    nonce=p.recv_bytes(100)
    try:
        s.sendall(nonce+b"\n")
        with s.makefile("rb") as f:line=f.readline(MAX)
    except OSError:line=b""
    p.send_bytes(line)
    answer=p.recv_bytes(MAX)
    try:s.sendall(answer+b"\n")
    except OSError:pass
def lane(name,search):
    try:
        with pipe(name) as p:
            while True:
                s=search.next()
                if s is None:return
                with s:exchange(p,s)
                search.last=time.monotonic()
    except (EOFError,OSError):pass
def folder_stream(p,s):
    # Raw packets only. No unpickling, pairing material, paths or file operations here.
    limit=512*1024
    def receive(n):
        buf=bytearray()
        while len(buf)<n:
            part=s.recv(n-len(buf))
            if not part:raise EOFError()
            buf.extend(part)
        return buf
    def back():
        try:
            while True:
                data=p.recv_bytes(limit)
                s.sendall(len(data).to_bytes(4,"big")+data)
        except (OSError,EOFError,ValueError):
            try:s.shutdown(socket.SHUT_RDWR)
            except OSError:pass
    threading.Thread(target=back,daemon=True).start()
    while True:
        n=int.from_bytes(receive(4),"big")
        if not 0<n<=limit:raise ValueError()
        p.send_bytes(receive(n))

def folders(name,stop):
    while not stop.is_set():
        try:
            if (VM/"state/WS.id").read_text().strip()!=ID:return
            with socket.socket(socket.AF_HYPERV,socket.SOCK_STREAM,socket.HV_PROTOCOL_RAW) as s:
                s.settimeout(1.5)
                s.connect((ID,"0000c47d-facb-11e6-bd58-64006a7986d3"))
                s.settimeout(12)
                with pipe(name,True) as p:folder_stream(p,s)
        except (OSError,EOFError,ValueError):pass
        stop.wait(1)

def main():
    if (VM/"state/WS.id").read_text().strip()!=ID:return
    with pipe(sys.argv[1]) as p:
        if len(sys.argv)==3:
            p.send_bytes(transfer(sys.argv[2]).encode())
        else:p.send_bytes(b"ready")
        search=Search()
        team=[threading.Thread(target=lane,args=(sys.argv[1],search),daemon=True) for _ in range(LANES)]
        for t in team:t.start()
        threading.Thread(target=folders,args=(sys.argv[1],search.stop),daemon=True).start()
        try:
            while not p.poll(0.5):
                if search.denied.is_set():
                    p.send_bytes(b"denied");return
                if not any(t.is_alive() for t in team):return
        finally:search.stop.set()
if __name__=="__main__":
    try:main()
    except (EOFError,OSError):pass
