"""Local Hyper-V serial channel. Never print secret-bearing frames."""
import base64, ctypes, json, msvcrt, os, re, sys, time, uuid
from pathlib import Path
from profile import ROOT,load_profile
from bootstrap_stages import STAGE

HELLO_WAIT=6 # so long a line may stay silent while a window is being opened
HELLO_PAUSE=2 # before the line is opened again
PEER={"GW":"gateway","WS":"workstation"} # who has to answer the hello before a request leaves

def rpc(role,request,timeout=65,checked=False,following=None):
    if role not in PEER:raise ValueError("invalid role")
    path=r"\\.\pipe\ClaudeHyperV-"+role
    other=request.get("op")!="ping"
    # The start script of the window sets its process number for the time of one start. Only its direct children see themselves here.
    if (other or checked) and os.environ.get("CVM_VIEW_OPEN_PID")==str(os.getppid()):
        return _opening_request(path,request,timeout,PEER[role],following)
    # A ping alone is sent once: it may reach a machine that has not finished booting. Checked: WaitGuest has heard it before.
    return _serial_request(path,request,timeout,PEER[role],synchronize=other or checked and role=="WS",following=following)

SLICE=64;SLICE_PAUSE=.005 # bytes at once and seconds between them: about what a real serial port carries

def _write(f,frame,*,part=SLICE,pause=SLICE_PAUSE):
    """The serial port of a virtual machine holds only a few bytes and cannot ask the PC to wait.

    What comes faster than the machine takes it is lost without a word. So a long line goes in slices."""
    for at in range(0,len(frame),part):
        if at:time.sleep(pause)
        piece=frame[at:at+part]
        if f.write(piece)!=len(piece):raise RuntimeError("COM1 startup short write")

def _opening_request(path,request,timeout,peer,following=None):
    """While a window opens, a line on which nobody answers the hello is closed and opened again.

    Only the hello has been sent by then, so the request itself still leaves at most once. A wrong peer, a refusal
    and a lost answer end the start as before. The last line is kept until the time is up."""
    op=re.sub("[^a-z-]","",str(request.get("op")))[:24]
    start=time.monotonic();limit=max(timeout,3*HELLO_WAIT+2*HELLO_PAUSE);lines=0
    left=lambda:limit-(time.monotonic()-start)
    while True:
        lines+=1;rest=left();last=rest<2*HELLO_WAIT+HELLO_PAUSE
        # Before a read-only check, try one shorter hello. Only a ping has
        # left at this point. Keep the usual waits for a busy peer after that.
        quick=lines==1 and not last and op in ("probe","public","fault-status","session-status")
        hello_wait=min(3,HELLO_WAIT) if quick else HELLO_WAIT
        state=dict(op=op,stage="open",wait=rest if last else hello_wait,reply=timeout,quick=quick)
        try:reply=_serial_request(path,request,rest,peer,synchronize=True,opening=state,following=following)
        except (OSError,RuntimeError) as exc:
            text=str(exc) if isinstance(exc,(TimeoutError,RuntimeError)) else "COM1 pipe disconnected"
            kind=("refused" if text.startswith("guest refused") else "wrong-peer" if text=="unexpected serial peer" else
                  "denied" if text=="COM1 pipe access denied" else "silent" if isinstance(exc,TimeoutError) else "broken")
            if kind!="refused":_note(op,state["stage"]+"-"+kind,lines,start) # a refusal is an answer, the line is fine
            if last or kind in ("refused","wrong-peer","denied") or state["stage"] not in ("open","handshake") or left()<HELLO_PAUSE+1:
                if isinstance(exc,(TimeoutError,RuntimeError)):raise
                raise RuntimeError(text) from None
            _tell("again")
            time.sleep(min(.4,HELLO_PAUSE) if quick and state["stage"]=="handshake" else HELLO_PAUSE)
            continue
        if lines>1:_note(op,"answered",lines,start);_tell("answers")
        return reply

def _tell(word):
    """For the start window, before the answer. CallGuest in Common.ps1 knows these two words."""
    print(json.dumps({"line":word}),flush=True)

def _note(op,stage,lines,start):
    """Where a start got stuck. Fixed words and numbers only: no address, name, key or anything the other side said."""
    try:
        log=ROOT/"logs/startup-channel.log"
        if log.is_file() and log.stat().st_size>65536:
            rows=log.read_bytes()[-32768:];log.write_bytes(rows[rows.find(b"\n")+1:])
        with log.open("a",encoding="ascii",newline="\n") as f:
            f.write("%s %s %s line=%d after=%.1fs\n"%(time.strftime("%Y-%m-%dT%H:%M:%S%z"),op,stage,lines,time.monotonic()-start))
    except OSError:pass

def _serial_request(path,request,timeout,peer,synchronize=False,opening=None,following=None):
    """following: gets each answer and says what goes out next on the same line, as (request, seconds), or None at the end."""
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
        if not hello:_write(f,frame)
        # Only the launcher's pre-dispatch hello may time out early.
        # _opening_request opens the pipe again under the existing startup deadline.
        if opening:opening["stage"]="handshake";hello_limit=time.monotonic()+opening["wait"]
        next_ping=0
        first_hello=True
        handle=ctypes.c_void_p(msvcrt.get_osfhandle(f.fileno()))
        buf=b"";stage=None
        while time.monotonic()-start<timeout:
            if hello and time.monotonic()>=next_ping:
                if opening and time.monotonic()>=hello_limit:
                    raise TimeoutError("COM1 startup handshake timeout")
                f.write(ping)
                next_ping=time.monotonic()+1.5
                if opening and opening.get("quick"):
                    # One earlier retry for a dropped hello, then back off.
                    # At most four pings in the same 3 s read-only window.
                    next_ping=min(next_ping,time.monotonic()+(.30 if first_hello else 1.0))
                    first_hello=False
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
                        if r.get("role")!=peer:raise RuntimeError("unexpected serial peer")
                        hello=None
                        if opening:
                            # From here on the request has its whole time, however long the hello took.
                            opening["stage"]="write";start=time.monotonic();timeout=opening["reply"]
                            # The complete hello reply establishes a line boundary.
                            # A second leading LF would cause an empty JSON error reply.
                            # One probe, split below the length of a serial FIFO burst.
                            # Never repeat a command if its matching reply is late or lost.
                            if peer=="gateway" and request.get("op")=="probe":
                                _write(f,frame[1:],part=16,pause=.010)
                            else:
                                _write(f,frame[1:])
                            opening["stage"]="answer"
                        else:
                            _write(f,frame)
                        continue
                    if isinstance(r,dict) and r.get("nonce")==nonce and type(r.get("ok")) is bool:
                        if not r["ok"]:raise RuntimeError("guest refused: "+str(r.get("reason","error"))[:100])
                        more=following(r) if following else None
                        if more is None:return r
                        request,timeout=more;nonce=uuid.uuid4().hex
                        _write(f,json.dumps(dict(request,nonce=nonce),separators=(",",":")).encode()+b"\n")
                        start=time.monotonic()
            time.sleep(.03)
    if opening:
        raise TimeoutError("COM1 startup handshake timeout" if hello else "COM1 startup %s no reply"%opening["op"])
    raise TimeoutError("COM1 open, no agent reply"+("; stage="+stage if stage else ""))

PART=512 # characters of the setup file in one request. 12000 never arrived on a real PC, requests of this length always did.
SMALLEST=128 # a line that loses even those gets shorter ones

def pair(quiet=120,limit=600):
    """Hands the setup file of this installation to the workstation, which starts it for its desktop user.

    The workstation says which part it needs next. Each part has a check value of its own and may arrive twice, so a loss
    repeats this one part only. The whole file is compared there with its SHA-256 before anything of it runs. A refusal ends it.
    quiet: seconds without one new part. limit: seconds for everything. Nothing of the file is printed or written anywhere."""
    import hashlib,zlib
    whole=(ROOT.parent/"首次接入/connect.py").read_bytes()
    text=base64.b64encode(zlib.compress(whole,9)).decode()
    name=hashlib.sha256(whole).hexdigest();begin=news=time.monotonic();size=PART;part=missed=0
    split=lambda:[text[i:i+size] for i in range(0,len(text),size)]
    parts=split()
    def ask():
        # With the last part the workstation also does the work.
        wait=75 if part==len(parts)-1 else 5
        return {"op":"pair","part":part,"count":len(parts),"sha256":name,"data":parts[part],"check":zlib.crc32(parts[part].encode())},wait
    def heard(r):
        nonlocal part,news,missed
        if r.get("paired") is True:return None
        after=r.get("next")
        if type(after) is not int or not 0<=after<len(parts):raise RuntimeError("pairing answer")
        if after>part:news=time.monotonic();missed=0
        else:missed+=1
        part=after
        if missed>=3:raise TimeoutError("pairing line loses data")
        if time.monotonic()-begin>limit:raise TimeoutError("pairing took too long")
        return ask()
    while True:
        try:
            rpc("WS",*ask(),checked=True,following=heard)
            return {"ok":True,"paired":True}
        except (OSError,RuntimeError) as exc:
            now=time.monotonic();why=str(exc)
            if why=="guest refused: pairing format rejected" and len(parts)>64:
                # A workstation from before 1.4.5 takes 64 parts at most.
                size=-(-len(text)//64);parts=split();part=missed=0
                continue
            if why.startswith("guest refused") or why in ("unexpected serial peer","pairing answer") or now-news>quiet or now-begin>limit:raise
            missed+=1
            if missed>=3:
                missed=0
                if SMALLEST<size<=PART:size=max(SMALLEST,size//2);parts=split();part=0
            time.sleep(1)

def main():
    role,op=sys.argv[1:3];args=sys.argv[3:]
    q={"op":op}
    if op=="arm":
        if rpc(role,{"op":"ping"},checked=True).get("role")!="gateway":raise ValueError("control handshake failed")
        p,nodes=load_profile(args[0]);q["nodes"]=nodes
    if op=="probe":q["expected"]=args[0]
    if op=="password":
        if rpc(role,{"op":"ping"},checked=True).get("role")!="workstation":raise ValueError("workstation handshake failed")
        q["password"]=sys.stdin.readline().rstrip("\r\n")
    if op=="pair":
        if role!="WS":raise ValueError("pairing requires workstation")
        print(json.dumps(pair()));return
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
    timeout={"ping":10,"dns-diagnostics":15,"fault-status":8}.get(op,75)
    # This is a local scheduling hint. Never put it on the wire, never shorten
    # the deadline for an actual operation or repeat the ping on this line.
    if op=="ping" and args==["ready"] and os.environ.get("CVM_VIEW_OPEN_PID")==str(os.getppid()):
        # Only the short readiness slots of WaitGuest. Cold boot keeps its
        # first long slot and every fourth slot still waits the full 10 s.
        timeout=1.0
    print(json.dumps(rpc(role,q,timeout)))

if __name__=="__main__":
    try:main()
    except Exception as e:
        print(json.dumps({"ok":False,"reason":str(e) if isinstance(e,(RuntimeError,TimeoutError)) else type(e).__name__}))
        sys.exit(1)
