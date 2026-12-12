import re,msvcrt,sys,os,ctypes,json,secrets,hmac,threading,time
from pathlib import Path
from multiprocessing.connection import Listener
BASE=Path(__file__).absolute().parent
sys.path.insert(0,str(BASE))
import files
DEMO=BASE/"sample"
PAIR=BASE/"pair.bin"
def process(challenge,line):
    key=PAIR.read_bytes()
    sig,data=line.rstrip(b'\n').split(b' ',1)
    if not hmac.compare_digest(sig,hmac.digest(key,challenge+data,"sha256").hex().encode()):raise ValueError()
    msg=json.loads(data)
    if msg.get("probe") is True:root=DEMO
    else:root=BASE.parent
    result=files.reply(root,msg)
    answer=json.dumps(result,ensure_ascii=False).encode()
    return hmac.digest(key,data+answer,"sha256").hex().encode()+b" "+answer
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
            while ctypes.windll.kernel32.WaitForSingleObject(owner,0)==258:
                if (BASE/"stop.flag").exists() and (BASE/"stop.flag").stat().st_mtime_ns>=started:return
                if not p.poll(1):continue
                status=p.recv_bytes(100)
                if status!=b"connected":print(status);return
                nonce=secrets.token_hex(32).encode()
                p.send_bytes(nonce)
                line=p.recv_bytes(4*1024*1024)
                try:
                    answer=process(nonce,line)
                    print("请求完成" if json.loads(answer.split(b" ",1)[1])["ok"] else "请求失败",json.loads(line.split(b' ',1)[1])["name"],flush=True)
                except Exception as exc:
                    print("请求校验失败",type(exc).__name__,flush=True)
                    answer=b"error"
                p.send_bytes(answer)
if __name__=="__main__":
    try:main()
    except KeyboardInterrupt:pass
    except (EOFError,BrokenPipeError):sys.exit(9)
