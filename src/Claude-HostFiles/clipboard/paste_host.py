"""Send one text selection to the paired VM only after the foreground hotkey."""
import ctypes as c,os,sys,time,struct,socket,hmac,threading,hashlib,re,subprocess,json
from ctypes import wintypes as t
from pathlib import Path
HERE=Path(__file__).resolve().parent
ROOT=HERE.parent.parent/'Claude-HyperV'
VM=str(__import__('uuid').UUID((ROOT/'state/WS.id').read_text().strip()))
ADDR=(VM,'%08x-facb-11e6-bd58-64006a7986d3'%50318)
LIMIT=262144
u=c.WinDLL('user32',use_last_error=True);k=c.WinDLL('kernel32',use_last_error=True)
for func in (u.GetForegroundWindow,u.GetClipboardData,u.GetClipboardOwner,k.OpenProcess,k.CreateMutexW,k.GlobalLock):func.restype=t.HANDLE
k.GlobalSize.restype=c.c_size_t
def code(state):
    # Fixed, non-content status only. No paths or data received from the guest.
    try:
        dest=HERE/'paste-state.txt'
        if not dest.is_symlink() and not (dest.exists() and dest.stat().st_nlink!=1):
            dest.write_text(time.strftime('%H:%M:%S ')+state,encoding='ascii')
    except OSError:pass
def foreground(pid):
    w=t.HWND(u.GetForegroundWindow());p=t.DWORD()
    u.GetWindowThreadProcessId(w,c.byref(p))
    if p.value!=pid:return False
    title=c.create_unicode_buffer(128);u.GetWindowTextW(w,title,len(title))
    return title.value.startswith('Claude VM · 工作机桌面')
def text_once(pid):
    if not foreground(pid) or not u.IsClipboardFormatAvailable(13) or u.IsClipboardFormatAvailable(15):return None
    if not u.OpenClipboard(None):return None
    try:
        h=t.HANDLE(u.GetClipboardData(13))
        if not h:return None
        n=k.GlobalSize(h)
        if n<2 or n>2*LIMIT+2:return None
        ptr=k.GlobalLock(h)
        if not ptr:return None
        try:
            text=c.string_at(ptr,n).decode('utf-16-le').split('\0',1)[0].replace('\r\n','\n')
            data=text.encode('utf8')
            if 0<len(data)<=LIMIT:return data
        finally:k.GlobalUnlock(h)
    finally:u.CloseClipboard()
def mac(key,data):return hmac.digest(key,data,'sha256')
def readn(s,n):
    b=bytearray()
    while len(b)<n:
        block=s.recv(n-len(b))
        if not block:raise EOFError()
        b.extend(block)
    return bytes(b)
def exchange(s,key,get_data):
    a=os.urandom(32);s.sendall(a);challenge=a+readn(s,32)
    if not hmac.compare_digest(readn(s,32),mac(key,b'hello'+challenge)):raise ValueError()
    payload=get_data()
    if payload is None:return 'no-text-or-focus'
    s.sendall(struct.pack('!I',len(payload))+payload+mac(key,b'data'+challenge+payload))
    result=readn(s,2)
    if not hmac.compare_digest(readn(s,32),mac(key,b'ack'+challenge+payload+result)):raise ValueError()
    if not payload:return 'ready' if result==b'P0' else 'selftest-failed'
    status={b'N':'native-match',b'E':'native-empty',b'D':'native-different',b'T':'native-timeout'}.get(result[:1])
    if not status:return 'readback-failed'
    return status+('-paste-key' if result[1:]==b'1' else '-clipboard-only')
def send(key,get_data):
    try:
        with socket.socket(socket.AF_HYPERV,socket.SOCK_STREAM,socket.HV_PROTOCOL_RAW) as s:
            s.settimeout(1);s.connect(ADDR);s.settimeout(5)
            return exchange(s,key,get_data)
    except ValueError:return 'authentication-failed'
    except (OSError,EOFError):return 'receiver-unavailable'
def owner(pid):
    p=t.HANDLE(k.OpenProcess(0x101000,False,pid))
    if not p:raise ValueError()
    name=c.create_unicode_buffer(1024);size=t.DWORD(1024)
    if not k.QueryFullProcessImageNameW(p,0,name,c.byref(size)) or Path(name.value)!=ROOT/'app/ClaudeVM.exe':raise ValueError()
    return p
def transfer(batch):
    if not re.fullmatch('[a-f0-9]{32}',batch):raise ValueError()
    args=[str(Path(os.environ['SystemRoot'])/'System32/WindowsPowerShell/v1.0/powershell.exe'),'-NoProfile','-NonInteractive','-ExecutionPolicy','Bypass','-File',str(ROOT/'app/Worker.ps1')]
    result=subprocess.run(args,input=json.dumps(dict(op='send',batch=batch,review=True)).encode()+b'\n',cwd=ROOT,stdout=subprocess.PIPE,stderr=subprocess.DEVNULL,creationflags=subprocess.CREATE_NO_WINDOW,timeout=110)
    answer=json.loads(result.stdout.splitlines()[-1])
    code('sent' if answer.get('ok') else 'transfer-failed')
    return bool(answer.get('ok'))
import io,contextlib
CAP=32*1024*1024
BLOCKED_EXT=set(("exe com scr msi msp msix appx appxbundle msixbundle dll sys drv cpl ocx pif lnk url scf library-ms search-ms settingcontent-ms "
    "bat cmd ps1 ps1xml psm1 psd1 vbs vbe wsf wsh hta jse reg chm desktop service command app sh bash zsh run bin deb rpm pkg dmg iso vhd vhdx avhdx "
    "pem key p12 pfx jks keystore kdbx dpapi token env ovpn wireguard rdp ssh gpg pgp cer crt ppk der wallet sqlite sqlite3 db docm xlsm pptm").split())
def ordinary(name):
    if not name or name.startswith('.') or name[-1] in ' .' or re.search(r'[/\\:\x00-\x1f\x7f\u202a-\u202e\u2066-\u2069]',name):return False
    if any(x in BLOCKED_EXT for x in name.casefold().split('.')[1:]):return False
    return not re.search(r'(?i)(password|credential|private.key|secret|access.token|id_rsa|id_ed25519|密钥|密码|凭据|私钥|助记词)',name)
def safe_content(data):
    return not data.startswith((b'MZ',b'\x7fELF',b'#!' + b'/bin/sh',b'#!' + b'/bin/bash')) and not (b'PRIVATE KEY-----' in data and b'-----BEGIN ' in data)
ATTACH_ADDR=(VM,'%08x-facb-11e6-bd58-64006a7986d3'%50329)
PNG=u.RegisterClipboardFormatW('PNG')
shell=c.WinDLL('shell32',use_last_error=True)
adv=c.WinDLL('advapi32',use_last_error=True)
u.GetShellWindow.restype=t.HWND
def state_only(status):
    try:
        path=HERE/'attachment-state.txt'
        if not path.is_symlink() and (not path.exists() or path.stat().st_nlink==1):
            path.write_text(time.strftime('%H:%M:%S ')+status,encoding='ascii')
    except OSError:pass
def has_attachment():
    return any(u.IsClipboardFormatAvailable(i) for i in (15,8,17,PNG) if i)
@contextlib.contextmanager
def normal_access():
    if not shell.IsUserAnAdmin():
        yield;return
    pid=t.DWORD();token=t.HANDLE();me=t.HANDLE()
    u.GetWindowThreadProcessId(t.HWND(u.GetShellWindow()),c.byref(pid))
    process=t.HANDLE(k.OpenProcess(0x1000,False,pid.value))
    def info(h,kind):
        n=t.DWORD();buf=c.create_string_buffer(4 if kind==20 else 512)
        if not adv.GetTokenInformation(h,kind,buf,c.sizeof(buf),c.byref(n)):raise PermissionError()
        return buf
    try:
        if not process or not adv.OpenProcessToken(process,10,c.byref(token)) or not adv.OpenProcessToken(t.HANDLE(-1),8,c.byref(me)):raise PermissionError()
        a,b=info(me,1),info(token,1)
        if not adv.EqualSid(c.c_void_p.from_buffer(a),c.c_void_p.from_buffer(b)) or t.DWORD.from_buffer(info(token,20)).value:raise PermissionError()
        if not adv.ImpersonateLoggedOnUser(token):raise PermissionError()
        try:yield
        finally:
            if not adv.RevertToSelf():os._exit(9)
    finally:
        for h in (process,token,me):
            if h:k.CloseHandle(h)
def file_frame(paths):
    if not 1<=len(paths)<=10:raise ValueError()
    out=bytearray((70,len(paths)));seen=set()
    for raw in paths:
        if not re.fullmatch(r'[a-zA-Z]:\\[^:]+',raw) or k.GetDriveTypeW(raw[:3])!=3:raise ValueError()
        p=Path(raw)
        if any(q in ('.','..') or not q or q[-1] in ' .' or os.path.isreserved(q) for q in raw[3:].split('\\')):raise ValueError()
        if not ordinary(p.name) or p.name.casefold() in seen:raise ValueError()
        if any(q.casefold() in ('claude-hyperv','claude-hostfiles','claude-novproxy','appdata','.ssh','.aws','.codex','.gnupg','.config','.git','首次接入') for q in p.parts):raise ValueError()
        for part in (*reversed(p.parents),p):
            if part.lstat().st_file_attributes & (0x400|0x1000|0x40000|0x400000):raise ValueError()
        name=p.name.encode('utf8')
        if not p.is_file() or p.stat().st_nlink!=1 or len(name)>240:raise ValueError()
        with p.open('rb') as f:
            size=os.fstat(f.fileno()).st_size
            if not size or size+len(out)+6+len(name)>CAP:raise ValueError()
            data=f.read(size+1)
            if len(data)!=size or not safe_content(data):raise ValueError()
        seen.add(p.name.casefold())
        out+=struct.pack('!IH',size,len(name))+name+data
    return bytes(out)
def picture_frame(raw,png):
    from PIL import Image
    with Image.open(io.BytesIO(raw),formats=['PNG'] if png else ['DIB']) as im:
        if im.width*im.height>24000000 or max(im.size)>8000:raise ValueError()
        out=io.BytesIO()
        im.convert('RGBA' if png else 'RGB').save(out,format='PNG',compress_level=2)
        if out.tell()+1>CAP:raise ValueError()
        return b'I'+out.getvalue()
def clipboard_frame():
    if not u.OpenClipboard(None):raise OSError()
    try:
        paths=[]
        if u.IsClipboardFormatAvailable(15):
            h=t.HANDLE(u.GetClipboardData(15))
            if not h:raise ValueError()
            count=shell.DragQueryFileW(h,0xffffffff,None,0)
            if not 1<=count<=10:raise ValueError()
            for i in range(count):
                n=shell.DragQueryFileW(h,i,None,0)
                if not 1<=n<=1024:raise ValueError()
                buf=c.create_unicode_buffer(n+1)
                if shell.DragQueryFileW(h,i,buf,n+1)!=n:raise ValueError()
                paths.append(buf.value)
        else:
            fmt=PNG if PNG and u.IsClipboardFormatAvailable(PNG) else 8
            h=t.HANDLE(u.GetClipboardData(fmt))
            if not h:raise ValueError()
            n=k.GlobalSize(h)
            if not 0<n<=100*1024*1024:raise ValueError()
            ptr=k.GlobalLock(h)
            if not ptr:raise OSError()
            try:raw=c.string_at(ptr,n)
            finally:k.GlobalUnlock(h)
    finally:u.CloseClipboard()
    return file_frame(paths) if paths else picture_frame(raw,fmt==PNG)
def attachment_exchange(s,key,get):
    a=os.urandom(32);s.sendall(a)
    challenge=a+readn(s,32);flag=readn(s,1)
    if not hmac.compare_digest(readn(s,32),mac(key,b'guest'+challenge+flag)):raise ValueError()
    if get and flag!=b'Y':return 'guest-unfocused'
    body=get() if get else b''
    if body is None:return 'changed'
    digest=hashlib.sha256(body).digest()
    s.sendall(struct.pack('!I',len(body))+body+mac(key,b'body'+challenge+digest))
    result=readn(s,1)
    if not hmac.compare_digest(readn(s,32),mac(key,b'done'+challenge+digest+result)):raise ValueError()
    return {b'P':'ready',b'K':'paste-key',b'F':'focus-lost'}.get(result,'failed')
def attach_send(key,get):
    try:
        with socket.socket(socket.AF_HYPERV,socket.SOCK_STREAM,socket.HV_PROTOCOL_RAW) as s:
            s.settimeout(1.5);s.connect(ATTACH_ADDR);s.settimeout(15)
            return attachment_exchange(s,key,get)
    except PermissionError:return 'access-denied'
    except (OSError,EOFError):return 'unavailable'
    except Exception:return 'refused'
def attachments(pid,p):
    lock=k.CreateMutexW(None,False,'Local\\CvmAttachment-'+str(pid))
    if not lock or c.get_last_error()==183:return
    key=mac((HERE.parent/'pair.bin').read_bytes(),b'cvm/attachment/1')
    state_only(attach_send(key,None))
    reg=False;msg=t.MSG();last=0
    while k.WaitForSingleObject(p,35)==258:
        focus=foreground(pid)
        want=focus and has_attachment()
        if want and not reg:reg=bool(u.RegisterHotKey(None,74,0x4002,0x56))
        elif not want and reg:u.UnregisterHotKey(None,74);reg=False
        hit=False
        while u.PeekMessageW(c.byref(msg),None,0x312,0x312,1):
            if msg.wParam==74:hit=True
        if want and not hit:
            hit=all(u.GetAsyncKeyState(v)&0x8000 for v in (0x11,0x56)) and not any(u.GetAsyncKeyState(v)&0x8000 for v in (0x10,0x12,0x5b,0x5c))
        if not want or not hit or time.monotonic()-last<.6:continue
        last=time.monotonic();seq=u.GetClipboardSequenceNumber()
        while time.monotonic()-last<2 and any(u.GetAsyncKeyState(v)&0x8000 for v in (0x11,0x56)):time.sleep(.02)
        if not foreground(pid) or time.monotonic()-last>=2:continue
        def get():
            if not foreground(pid) or u.GetClipboardSequenceNumber()!=seq:return None
            with normal_access():frame=clipboard_frame()
            return frame if foreground(pid) and u.GetClipboardSequenceNumber()==seq else None
        result=attach_send(key,get);state_only(result)
        if result not in ('paste-key','guest-unfocused'):u.MessageBeep(0x30)


def main():
    os.environ['TMP']=os.environ['TEMP']=str(HERE)
    if (ROOT/'state/WS.id').read_text().strip()!=VM:raise ValueError()
    pid=int(sys.argv[1]);p=owner(pid)
    if sys.argv[2:]==['--attachments']:
        attachments(pid,p);return
    threading.Thread(target=attachments,args=(pid,p),daemon=True).start()
    if len(sys.argv)==3 and not transfer(sys.argv[2]):return
    c.set_last_error(0)
    lock=k.CreateMutexW(None,False,'Local\\CvmManualPaste-'+str(pid))
    if not lock or c.get_last_error()==183:return
    key=mac((HERE.parent/'pair.bin').read_bytes(),b'cvm/manual-paste/v1')
    ready=threading.Event();used=threading.Event()
    def probe():
        while k.WaitForSingleObject(p,0)==258 and not used.is_set():
            status=send(key,lambda:b'')
            if status=='ready':
                if not used.is_set():code('ready')
                ready.set();return
            if status not in ('receiver-unavailable',):code(status)
            if used.wait(3):return
    threading.Thread(target=probe,daemon=True).start()
    reg=False;msg=t.MSG();last=0
    while k.WaitForSingleObject(p,40)==258:
        focus=foreground(pid)
        if focus and not reg:
            reg=bool(u.RegisterHotKey(None,71,0x4003,0x56))
        elif not focus and reg:
            u.UnregisterHotKey(None,71);reg=False
        hit=False
        while u.PeekMessageW(c.byref(msg),None,0x312,0x312,1):
            if msg.wParam==71:hit=True
        if focus and not hit:
            hit=all(u.GetAsyncKeyState(v)&0x8000 for v in (0xa2,0xa4,0x56))
        if not hit or not focus or time.monotonic()-last<1:continue
        last=time.monotonic()
        seq=u.GetClipboardSequenceNumber()
        while time.monotonic()-last<1.8 and any(u.GetAsyncKeyState(v)&0x8000 for v in (0x11,0x12,0x56)):time.sleep(.025)
        if not foreground(pid) or time.monotonic()-last>=1.8:continue
        def once():
            if u.GetClipboardSequenceNumber()!=seq:return None
            payload=text_once(pid)
            return payload if foreground(pid) and u.GetClipboardSequenceNumber()==seq else None
        result=send(key,once)
        if result!='receiver-unavailable':used.set()
        code(result)
if __name__=='__main__':main()
