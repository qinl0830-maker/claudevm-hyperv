"""Local Hyper-V serial channel. Never print secret-bearing frames."""
import base64, ctypes, json, msvcrt, os, re, sys, time, uuid
from pathlib import Path
from profile import ROOT,load_profile
from bootstrap_stages import STAGE

def rpc(role,request,timeout=65):
    if role not in ("GW","WS"):raise ValueError("invalid role")
    return _serial_request(r"\\.\pipe\ClaudeHyperV-"+role,request,timeout,
                           synchronize=role=="GW" and request.get("op")!="ping")

def _serial_request(path,request,timeout,synchronize=False):
    start=time.monotonic()
    while True:
        try:
            f=open(path,"r+b",buffering=0);break
        except OSError as exc:
            code=getattr(exc,"winerror",None)
            if code is None:
                if not ctypes.windll.kernel32.WaitNamedPipeW(ctypes.c_wchar_p(path),1):
                    code=ctypes.windll.kernel32.GetLastError()
                elif isinstance(exc,PermissionError):
                    code=5
            if code==5:raise RuntimeError("COM1 pipe access denied") from None
            reason={2:"COM1 pipe absent",121:"COM1 pipe busy",231:"COM1 pipe busy"}.get(code,"COM1 pipe could not be opened")
            if time.monotonic()-start>timeout:raise TimeoutError(reason)
            time.sleep(.4)
    with f:
        nonce=uuid.uuid4().hex;request=dict(request,nonce=nonce)
        frame=b"\n"+json.dumps(request,separators=(",",":")).encode()+b"\n"
        # Hyper-V can discard the first frame on a newly connected serial pipe.
        # Only ping may repeat. Send the actual operation exactly once.
        hello=uuid.uuid4().hex if synchronize else None
        ping=b'\n{"op":"ping","nonce":"'+hello.encode()+b'"}\n' if hello else None
        if not hello:f.write(frame)
        next_ping=0
        handle=ctypes.c_void_p(msvcrt.get_osfhandle(f.fileno()))
        buf=b"";stage=None
        while time.monotonic()-start<timeout:
            if hello and time.monotonic()>=next_ping:
                f.write(ping)
                next_ping=time.monotonic()+1.5
            count=ctypes.c_ulong(0)
            if not ctypes.windll.kernel32.PeekNamedPipe(handle,None,0,None,ctypes.byref(count),None):
                raise RuntimeError("COM1 pipe disconnected")
            if count.value:
                buf+=f.read(min(count.value,65536))
                while b"\n" in buf:
                    line,buf=buf.split(b"\n",1)
                    phase=STAGE.fullmatch(line.strip().decode("ascii",errors="replace"))
                    if phase:
                        stage=phase.group(1)
                        continue
                    try:r=json.loads(line)
                    except (ValueError,UnicodeError):continue
                    if hello and isinstance(r,dict) and r.get("nonce")==hello and r.get("ok") is True:
                        if r.get("role")!="gateway":raise RuntimeError("unexpected serial peer")
                        hello=None
                        f.write(frame)
                        continue
                    if isinstance(r,dict) and r.get("nonce")==nonce and type(r.get("ok")) is bool:
                        if not r["ok"]:raise RuntimeError("guest refused: "+str(r.get("reason","error"))[:100])
                        return r
            time.sleep(.03)
    raise TimeoutError("COM1 open, no agent reply"+("; stage="+stage if stage else ""))

def main():
    role,op=sys.argv[1:3];args=sys.argv[3:]
    q={"op":op}
    if op=="arm":
        if rpc(role,{"op":"ping"}).get("role")!="gateway":raise ValueError("control handshake failed")
        p,nodes=load_profile(args[0]);q["nodes"]=nodes
    if op=="probe":q["expected"]=args[0]
    if op=="password":
        if rpc(role,{"op":"ping"}).get("role")!="workstation":raise ValueError("workstation handshake failed")
        q["password"]=sys.stdin.readline().rstrip("\r\n")
    if op in ("dns","transfer","transfer-rdp","transfer-disk"):q["value"]=args[0]
    if op in ("transfer-disk","release-disk","mount-exchange"):
        if role!="WS":raise ValueError("exchange requires workstation")
        from exchange_partition import partition
        q["partition"]=partition()
    if op=="export":
        dev=args[0]
        if dev not in ("cvmwan","cvmlan") or not re.fullmatch(r"[a-zA-Z0-9-]+",args[1]):raise ValueError("invalid capture target")
        out=ROOT/"logs"/(args[1]+"-"+dev+".pcap")
        partial=out.with_suffix(".pcap.part")
        from guest_capture import complete,copy_stopped
        def read(offset):
            return rpc(role,{"op":"capture-read","dev":dev,"offset":offset},timeout=15)["data"]
        with partial.open("x+b") as f:
            copy_stopped(f,read)
            try:frames=complete(f)
            except ValueError as exc:raise RuntimeError(str(exc)) from None
        partial.rename(out)
        print(json.dumps({"ok":True,"bytes":out.stat().st_size,"frames":frames}));return
    print(json.dumps(rpc(role,q,{"ping":10,"dns-diagnostics":15,"fault-status":8}.get(op,75))))

if __name__=="__main__":
    try:main()
    except Exception as e:
        print(json.dumps({"ok":False,"reason":str(e) if isinstance(e,(RuntimeError,TimeoutError)) else type(e).__name__}))
        sys.exit(1)
