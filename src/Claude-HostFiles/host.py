import re,msvcrt,sys,os,ctypes,json,secrets,hmac,hashlib,threading,time
from pathlib import Path
from multiprocessing.connection import Listener
BASE=Path(__file__).absolute().parent
sys.path.insert(0,str(BASE))
import files
DEMO=BASE/"sample"
PAIR=BASE/"pair.bin"
LANES=8 # requests answered side by side. relay.py opens this many connections
CAN=("queue","slices") # what a newer guest may use
_busy=set()
_names=(0,[])
def shared():
    """Names of the projects, so that a new session knows them. Looked up again every few seconds only."""
    global _names
    if time.monotonic()-_names[0]>5 or not _names[0]:
        try:
            found=set(files.places.names())|{p.name for p in files.PROJECTS.iterdir() if p.is_dir() and p.name!="工作台源码" and not p.name.startswith(".") and not files.deny(p.name)}
            _names=(time.monotonic(),sorted((n for n in found if n.isprintable()),key=str.casefold)[:30])
        except (OSError,ValueError):_names=(time.monotonic(),[])
    return _names[1]
def process(challenge,line):
    key=PAIR.read_bytes()
    sig,data=line.rstrip(b'\n').split(b' ',1)
    if not hmac.compare_digest(sig,hmac.digest(key,challenge+data,"sha256").hex().encode()):raise ValueError()
    msg=json.loads(data)
    if msg.get("probe") is not True:
        import component_status
        component_status.publish(msg.get("components"))
    if msg.get("probe") is True:root=DEMO
    else:root=BASE.parent
    result=files.reply(root,msg)
    # The guest lets the next session in early only after it has seen this number.
    reply=dict(result,lanes=LANES,can=CAN)
    seen=(msg.get("components") or {}).get("projects")
    if isinstance(seen,str) and msg.get("probe") is not True:
        names=shared()
        if hashlib.sha256(json.dumps(names,ensure_ascii=False,separators=(',',':')).encode()).hexdigest()[:16]!=seen:reply["projects"]=names
    answer=json.dumps(reply,ensure_ascii=False).encode()
    return hmac.digest(key,data+answer,"sha256").hex().encode()+b" "+answer
def lane(p):
    me=threading.get_ident()
    try:
        with p:
            while p.recv_bytes(100)==b"connected":
                nonce=secrets.token_hex(32).encode()
                p.send_bytes(nonce)
                line=p.recv_bytes(4*1024*1024)
                _busy.add(me)
                try:
                    answer=process(nonce,line)
                    print("请求完成" if json.loads(answer.split(b" ",1)[1])["ok"] else "请求失败",json.loads(line.split(b' ',1)[1])["name"],flush=True)
                except Exception as exc:
                    print("请求校验失败",type(exc).__name__,flush=True)
                    answer=b"error"
                finally:_busy.discard(me)
                p.send_bytes(answer)
    except (EOFError,OSError):pass
def look_back():
    """Finds out what became of earlier jobs. Questions about jobs wait for it, files do not."""
    import project_shell
    try:project_shell.resume()
    except Exception as exc:print("旧任务核对失败",type(exc).__name__,flush=True)
    finally:project_shell.known.set()
def lanes(listener):
    import project_shell
    project_shell.known.clear()
    threading.Thread(target=look_back,daemon=True).start()
    try:
        for _ in range(LANES):threading.Thread(target=lane,args=(listener.accept(),),daemon=True).start()
    except (EOFError,OSError):pass
def settle(limit=20):
    """Let requests that already started finish, so a stop never cuts a file operation in half."""
    stop=time.monotonic()+limit
    while _busy and time.monotonic()<stop:time.sleep(.05)
def folders(addr):
    try:
        import drive_host
        drive_host.listen(addr, PAIR)
    except (ImportError, OSError, ValueError):
        print("文件夹通道未启动，其他文件工具仍可用。", flush=True)
def main():
    if ctypes.windll.shell32.IsUserAnAdmin():sys.exit("请以普通用户启动")
    os.environ["TEMP"]=os.environ["TMP"]=str(BASE)
    paired=len(sys.argv)==3 and sys.argv[1]=="--workbench" and re.fullmatch("[a-f0-9]{32}",sys.argv[2])
    if not paired:sys.exit("请从工作台启动文件服务")
    print("projects",flush=True)
    guard=open(BASE/"host.lock","a+b")
    try:msvcrt.locking(guard.fileno(),msvcrt.LK_NBLCK,1)
    except OSError:
        print("active",flush=True);return
    started=time.time_ns()
    DEMO.mkdir(exist_ok=True)
    addr="\\\\.\\pipe\\CVMHostFiles-"+sys.argv[2]
    with Listener(addr,family="AF_PIPE") as listener:
        print("listening",flush=True)
        timer=threading.Timer(35,lambda:os._exit(3));timer.daemon=True;timer.start()
        with listener.accept() as p:
            timer.cancel()
            status=p.recv_bytes(500).decode()
            print(status,flush=True)
            if status not in ("ready","sent"):return
            owner=ctypes.windll.kernel32.OpenProcess(0x100000,False,os.getppid())
            if not owner:return
            threading.Thread(target=lanes,args=(listener,),daemon=True).start()
            threading.Thread(target=folders,args=(addr,),daemon=True).start()
            try:
                while ctypes.windll.kernel32.WaitForSingleObject(owner,0)==258:
                    if (BASE/"stop.flag").exists() and (BASE/"stop.flag").stat().st_mtime_ns>=started:return
                    if not p.poll(1):continue
                    print(p.recv_bytes(100),flush=True);return
            finally:settle()
if __name__=="__main__":
    try:main()
    except KeyboardInterrupt:pass
    except (EOFError,BrokenPipeError):sys.exit(9)
