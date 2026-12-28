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
def open_stable(valid):
    # Retry the lock only, before reading any payload. Never retry a delivery.
    for delay in (0,.015,.030,.045,.060,.090,.110):
        if delay:time.sleep(delay)
        if not valid():return False
        if not u.OpenClipboard(None):continue
        held=False
        try:
            held=bool(valid())
            return held
        finally:
            if not held:u.CloseClipboard()
    return False

def text_once(pid,expected=None):
    seq=u.GetClipboardSequenceNumber() if expected is None else expected
    def valid():
        return (seq and foreground(pid) and u.GetClipboardSequenceNumber()==seq
                and u.IsClipboardFormatAvailable(13) and not u.IsClipboardFormatAvailable(15))
    if not open_stable(valid):return None
    try:
        return unicode_text(valid)
    finally:u.CloseClipboard()
def _read_block(fmt,limit):
    # Caller holds the clipboard open for this single user action.
    h=t.HANDLE(u.GetClipboardData(fmt))
    if not h:return None
    n=k.GlobalSize(h)
    if not 0<n<=limit:return None
    ptr=k.GlobalLock(h)
    if not ptr:return None
    try:return c.string_at(ptr,n)
    finally:k.GlobalUnlock(h)


def unicode_text(valid):
    raw=_read_block(13,2*LIMIT+2)
    if not raw:return None
    text=raw.decode('utf-16-le').split('\0',1)[0].replace('\r\n','\n')
    data=text.encode('utf8')
    if 0<len(data)<=LIMIT and valid():return data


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
def owner(pid,wait=True):
    # A one-shot tray request only checks the image, without requesting wait rights.
    p=t.HANDLE(k.OpenProcess(0x101000 if wait else 0x1000,False,pid))
    if not p:raise ValueError()
    try:
        name=c.create_unicode_buffer(1024);size=t.DWORD(1024)
        if not k.QueryFullProcessImageNameW(p,0,name,c.byref(size)) or Path(name.value)!=ROOT/'app/ClaudeVM.exe':raise ValueError()
        return p
    except BaseException:
        k.CloseHandle(p)
        raise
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
CODE_EXT=set("py js mjs ts jsx tsx cs java cpp c h hpp rs go kt swift m lua php rb r vue html htm css scss sql xaml ipynb".split())
TELLING=re.compile(r'(?i)(password|credential|private.key|secret|access.token|id_rsa|id_ed25519|密钥|密码|凭据|私钥|助记词)')
def ordinary(name):
    if not name or name.startswith('.') or name[-1] in ' .' or re.search(r'[/\\:\x00-\x1f\x7f\u202a-\u202e\u2066-\u2069]',name):return False
    if any(x in BLOCKED_EXT for x in name.casefold().split('.')[1:]):return False
    if name.casefold().rpartition('.')[2] in CODE_EXT and not re.match(r'(?i)id_(rsa|dsa|ecdsa|ed25519)',name):return True
    return not TELLING.search(name)
def safe_content(data):
    return not data.startswith((b'MZ',b'\x7fELF',b'#!' + b'/bin/sh',b'#!' + b'/bin/bash')) and not (b'PRIVATE KEY-----' in data and b'-----BEGIN ' in data)
ATTACH_ADDR=(VM,'%08x-facb-11e6-bd58-64006a7986d3'%50329)
PNG=u.RegisterClipboardFormatW('PNG')
HTML=u.RegisterClipboardFormatW('HTML Format')
OFFICE=tuple(x for x in (u.RegisterClipboardFormatW(n) for n in (
    'Biff5','Biff8','Biff12','XML Spreadsheet','Csv','Rich Text Format')) if x)
MAX_HTML=512*1024
shell=c.WinDLL('shell32',use_last_error=True)
adv=c.WinDLL('advapi32',use_last_error=True)
u.GetShellWindow.restype=t.HWND
def state_only(status):
    try:
        path=HERE/'attachment-state.txt'
        if not path.is_symlink() and (not path.exists() or path.stat().st_nlink==1):
            path.write_text(time.strftime('%H:%M:%S ')+status,encoding='ascii')
    except OSError:pass
def web_image(raw):
    """Only one selected inline image. Parse markup locally, never load its src."""
    from html.parser import HTMLParser
    if not raw or len(raw)>MAX_HTML:return False
    raw=raw.rstrip(b'\0')
    if b'\0' in raw:return False
    # CF_HTML offsets count bytes, not Unicode characters.
    head=raw[:1024].split(b'<',1)[0]
    if b'StartFragment:' in head or b'EndFragment:' in head:
        positions=[]
        for label in (b'StartFragment',b'EndFragment'):
            matches=re.findall(rb'(?m)^'+label+rb':[ \t]*(\d{1,10})[ \t]*\r?$',head)
            if len(matches)!=1:return False
            positions.append(int(matches[0]))
        a,b=positions
        if not 0<a<b<=len(raw):return False
        raw=raw[a:b]
    else:
        start,end=b'<!--StartFragment-->',b'<!--EndFragment-->'
        if raw.count(start)!=1 or raw.count(end)!=1 or raw.find(start)>=raw.find(end):return False
        raw=raw.split(start,1)[1].split(end,1)[0]

    class Picture(HTMLParser):
        count=0
        def handle_starttag(self,tag,attrs):
            if tag=='img' and dict(attrs).get('src'):
                self.count+=1
            elif tag not in ('a','span','div','p','figure','picture','br','source'):
                raise ValueError()
        def handle_data(self,data):
            if data.strip():raise ValueError()
        def handle_decl(self,decl):raise ValueError()
        def handle_pi(self,data):raise ValueError()
    try:
        parser=Picture()
        parser.feed(raw.decode('utf8'))
        parser.close()
        return parser.count==1
    except (ValueError,AssertionError):
        return False


def select_format(has):
    if has(15):
        return 'files'
    image=any(has(i) for i in (8,17,PNG) if i)
    if has(13):
        # Office frequently publishes DIB alongside Unicode. Keep its text on native Ctrl+V.
        if image and HTML and has(HTML) and not any(has(i) for i in OFFICE):
            return 'web-mixed'
        return 'mixed-text' if image else 'text'
    return 'image' if image else 'none'


def hotkey_route(kind,focused,registered,hit,start,current):
    if (kind not in ('image','files','web-mixed') or not (focused and registered and hit)
            or not start or start!=current):
        return None
    return kind


def probe_receiver(ping,alive,wait):
    # Only an empty, authenticated handshake can be retried. No clipboard read.
    for delay in (0,1,2,3,5,8,10,12,15):
        if not alive() or (delay and wait(delay)) or not alive():
            return 'stopped'
        status=ping(None)
        if status not in ('unavailable','receiver-unavailable'):
            return status
    return status


# Why this computer declined, in fixed words. The Claude window turns them into a sentence.
REASONS=('too-many','too-large','empty','folder','file-type','file-place','same-name','unreadable','maybe-keys')
def last_route(kind,state,focused):
    if kind not in ('text','mixed-text','web-mixed','files','image','none'):
        return
    if state not in ('native','hotkey-busy','focus-lost','changed','paste-key','guest-unfocused',
                     'unavailable','access-denied','failed','refused','manual','unknown',*REASONS):
        state='unknown'
    try:
        path=HERE/'paste-route.txt'
        if not path.is_symlink() and (not path.exists() or path.stat().st_nlink==1):
            path.write_text('%s %s %s %s'%(time.strftime('%H:%M:%S'),kind,state,
                            'focused' if focused else 'background'),encoding='ascii')
    except OSError:
        pass


def refresh_stamp():
    try:
        path=HERE/'probe.request'
        return path.lstat().st_mtime_ns if not path.is_symlink() else 0
    except OSError:
        return 0


def probe_thread(p,ping,report,busy):
    def run():
        def alive():
            return k.WaitForSingleObject(p,0)==258
        def check(empty):
            with busy:
                return ping(empty)
        seen=refresh_stamp()
        while alive():
            result=probe_receiver(check,alive,lambda delay:k.WaitForSingleObject(p,int(1000*delay))!=258)
            if result!='stopped':
                report(result)
            while alive() and refresh_stamp()==seen:
                k.WaitForSingleObject(p,1000)
            seen=refresh_stamp()
    threading.Thread(target=run,daemon=True).start()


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
def own_places():
    # The running installation, whatever its folders are called. A copy of the source elsewhere is an ordinary folder.
    out=set()
    for p in (HERE.parent,ROOT,HERE.parent.parent/'首次接入'):
        try:s=p.stat();out.add((s.st_dev,s.st_ino))
        except OSError:pass
    return out
def file_frame(paths):
    if not 1<=len(paths)<=10:raise Refused('too-many')
    out=bytearray((70,len(paths)));seen=set();own=own_places()
    for raw in paths:
        if not re.fullmatch(r'[a-zA-Z]:\\[^:]+',raw) or k.GetDriveTypeW(raw[:3])!=3:raise Refused('file-place')
        p=Path(raw)
        if any(q in ('.','..') or not q or q[-1] in ' .' or os.path.isreserved(q) for q in raw[3:].split('\\')):raise Refused('file-place')
        if p.is_dir():raise Refused('folder')
        if not ordinary(p.name):raise Refused('maybe-keys' if TELLING.search(p.name) and ordinary(TELLING.sub('x',p.name)) else 'file-type')
        if p.name.casefold() in seen:raise Refused('same-name')
        if any(q.casefold() in ('claude-novproxy','appdata','.ssh','.aws','.codex','.gnupg','.config','.git','首次接入') for q in p.parts):raise Refused('file-place')
        for part in (*reversed(p.parents),p):
            s=part.lstat()
            if s.st_file_attributes & (0x400|0x1000|0x40000|0x400000) or (s.st_dev,s.st_ino) in own:raise Refused('file-place')
        name=p.name.encode('utf8')
        if not p.is_file() or p.stat().st_nlink!=1 or len(name)>240:raise Refused('file-place')
        with p.open('rb') as f:
            size=os.fstat(f.fileno()).st_size
            if not size:raise Refused('empty')
            if size+len(out)+6+len(name)>CAP:raise Refused('too-large')
            data=f.read(size+1)
            if len(data)!=size:raise Refused('unreadable')
            if not safe_content(data):raise Refused('file-type')
        seen.add(p.name.casefold())
        out+=struct.pack('!IH',size,len(name))+name+data
    return bytes(out)
def picture_frame(raw,png):
    from PIL import Image
    with Image.open(io.BytesIO(raw),formats=['PNG'] if png else ['DIB']) as im:
        if im.width*im.height>24000000 or max(im.size)>8000:raise Refused('too-large')
        out=io.BytesIO()
        im.convert('RGBA' if png else 'RGB').save(out,format='PNG',compress_level=2)
        if out.tell()+1>CAP:raise Refused('too-large')
        return b'I'+out.getvalue()
def clipboard_frame(valid):
    if not open_stable(valid):return None
    try:
        paths=[]
        if u.IsClipboardFormatAvailable(15):
            h=t.HANDLE(u.GetClipboardData(15))
            if not h:raise ValueError()
            count=shell.DragQueryFileW(h,0xffffffff,None,0)
            if not 1<=count<=10:raise Refused('too-many')
            for i in range(count):
                n=shell.DragQueryFileW(h,i,None,0)
                if not 1<=n<=1024:raise ValueError()
                buf=c.create_unicode_buffer(n+1)
                if shell.DragQueryFileW(h,i,buf,n+1)!=n:raise ValueError()
                paths.append(buf.value)
        else:
            if select_format(u.IsClipboardFormatAvailable)=='web-mixed':
                use_picture=web_image(_read_block(HTML,MAX_HTML))
                if not valid():return None
                if not use_picture:
                    text=unicode_text(valid)
                    return b'T'+text if text and safe_content(text) else None
            fmt=PNG if PNG and u.IsClipboardFormatAvailable(PNG) else (8 if u.IsClipboardFormatAvailable(8) else 17)
            raw=_read_block(fmt,100*1024*1024)
            if not raw:raise ValueError()
    finally:u.CloseClipboard()
    if not valid():return None
    return file_frame(paths) if paths else picture_frame(raw,fmt==PNG)
class Refused(ValueError):
    """A fixed reason word. It never contains a name, a path or any content."""
    def __init__(self,state):
        super().__init__(state);self.state=state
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
    sent=False
    def content():
        nonlocal sent
        try:body=get()
        except PermissionError:raise Refused('access-denied')
        except OSError:raise Refused('unreadable')
        sent=body is not None
        return body
    try:
        with socket.socket(socket.AF_HYPERV,socket.SOCK_STREAM,socket.HV_PROTOCOL_RAW) as s:
            s.settimeout(1.5);s.connect(ATTACH_ADDR);s.settimeout(15)
            return attachment_exchange(s,key,content if get else None)
    except Refused as e:return e.state
    except PermissionError:return 'access-denied'
    # After the content has left, a missing answer is not proof of failure.
    except (OSError,EOFError):return 'failed' if sent else 'unavailable'
    except Exception:return 'refused'
def deliver(send_once,valid,wait,clock=time.monotonic):
    # These two answers arrive before any content is sent, for example while the window is still being
    # restored. Only they are repeated. Nothing that may have arrived is ever sent twice.
    end=clock()+2.4
    while True:
        result=send_once()
        if result not in ('guest-unfocused','unavailable') or clock()>=end or not wait(.18) or not valid():
            return result
def drop_once(pid,paths):
    # Local owner confirmed these paths. The working guest still needs a live Claude window.
    if not foreground(pid):return "focus-lost"
    if (type(paths) is not list or not 1<=len(paths)<=10 or
            any(not isinstance(p,str) or len(p)>1024 for p in paths)):return "refused"
    key=mac((HERE.parent/'pair.bin').read_bytes(),b'cvm/attachment/1')
    def get():
        if not foreground(pid):return None
        frame=file_frame(paths)
        return frame if foreground(pid) else None
    return attach_send(key,get)

def drop_request(pid,caller,stream):
    # No listener. Only the ordinary, installed tray executable may issue this one request.
    if shell.IsUserAnAdmin() or caller==pid or min(pid,caller)<=0:return "refused"
    handles=[]
    try:
        handles.append(owner(caller,wait=False))
        handles.append(owner(pid,wait=False))
        body=stream.read(65537)
        if len(body)>65536:return "refused"
        paths=json.loads(body.decode("utf-8"))
        return drop_once(pid,paths)
    except (ValueError,OSError,UnicodeError,RecursionError):return "refused"
    finally:
        for h in handles:k.CloseHandle(h)

@contextlib.contextmanager
def focus_pulse(pid):
    # The viewer can request a focus rescan only. This auto-reset event never
    # represents a key press, and it cannot authorise a clipboard read.
    k.CreateEventW.restype=t.HANDLE
    c.set_last_error(0)
    signal=k.CreateEventW(None,False,False,'Local\\CvmPasteFocus-'+str(pid))
    if not signal:
        yield None
        return
    already_open=c.get_last_error()==183
    handle=t.HANDLE(signal)
    try:
        # Fall back to the timer if the name was already in use.
        yield None if already_open else handle
    finally:k.CloseHandle(handle)


def await_route(process,pulse):
    if not pulse:return k.WaitForSingleObject(process,35)==258
    handles=(t.HANDLE*2)(process,pulse)
    # Process termination always has priority over a simultaneous focus change.
    return k.WaitForMultipleObjects(2,handles,False,35) in (1,258)


def attachments(pid,p):
    lock=k.CreateMutexW(None,False,'Local\\CvmAttachment-'+str(pid))
    if not lock:return
    try:
        if c.get_last_error()==183:return
        with focus_pulse(pid) as pulse:
            _attachment_loop(pid,p,pulse)
    finally:k.CloseHandle(t.HANDLE(lock))


def _attachment_loop(pid,p,pulse):
    key=mac((HERE.parent/'pair.bin').read_bytes(),b'cvm/attachment/1')
    busy=threading.Lock()
    probe_thread(p,lambda empty:attach_send(key,empty),state_only,busy)
    reg=False;msg=t.MSG();last=0;observed=None
    while await_route(p,pulse):
        focus=foreground(pid)
        seq=u.GetClipboardSequenceNumber() if focus else 0
        kind=select_format(u.IsClipboardFormatAvailable) if focus else 'none'
        changed_while_armed=reg and observed is not None and observed!=seq
        want=focus and kind in ('files','image','web-mixed')
        if want and not reg:
            reg=bool(u.RegisterHotKey(None,74,0x4002,0x56))
            if not reg and observed!=seq:last_route(kind,'hotkey-busy',True)
        elif not want and reg:u.UnregisterHotKey(None,74);reg=False
        if focus and kind in ('text','mixed-text') and seq!=observed:
            last_route(kind,'native',True)
        observed=seq
        hit=False
        while u.PeekMessageW(c.byref(msg),None,0x312,0x312,1):
            if msg.wParam==74:hit=True
        # A queued key has no sequence number. Never substitute a newer clipboard.
        if hit and changed_while_armed:
            last_route(kind,'changed',focus)
            if focus:u.MessageBeep(0x30)
            continue
        # Never poll the same shortcut as a second trigger. Let native paste own unclaimed keys.
        if not hotkey_route(kind,focus,reg,hit,seq,u.GetClipboardSequenceNumber()) or time.monotonic()-last<.6:
            continue
        last=time.monotonic()
        while time.monotonic()-last<2 and foreground(pid) and any(u.GetAsyncKeyState(v)&0x8000 for v in (0x11,0x56)):
            time.sleep(.02)
        # Do not keep a desktop-wide accelerator during a potentially slow VM round trip.
        if reg:
            u.UnregisterHotKey(None,74)
            reg=False
        if not foreground(pid) or time.monotonic()-last>=2:
            last_route(kind,'focus-lost',False)
            continue
        def valid():
            return (foreground(pid) and u.GetClipboardSequenceNumber()==seq
                    and select_format(u.IsClipboardFormatAvailable)==kind)
        def get():
            if not valid():return None
            with normal_access():frame=clipboard_frame(valid)
            return frame if valid() else None
        with busy:
            result=deliver(lambda:attach_send(key,get),valid,lambda s:k.WaitForSingleObject(p,int(1000*s))==258)
        last_route(kind,result,foreground(pid))
        state_only('refused' if result in REASONS else result)
        if result!='paste-key':u.MessageBeep(0x30)


def main():
    os.environ['TMP']=os.environ['TEMP']=str(HERE)
    if (ROOT/'state/WS.id').read_text().strip()!=VM:raise ValueError()
    pid=int(sys.argv[1])
    if sys.argv[2:]==["--drop"]:
        if HERE.name!="view":return
        status=drop_request(pid,os.getppid(),sys.stdin.buffer)
        if status in ("paste-key","focus-lost","guest-unfocused","refused","changed","access-denied","unavailable","failed",*REASONS):
            last_route("files",status,foreground(pid))
            print(status,flush=True)
        return
    p=owner(pid)
    if sys.argv[2:]==['--attachments']:
        attachments(pid,p);return
    threading.Thread(target=attachments,args=(pid,p),daemon=True).start()
    if len(sys.argv)==3 and not transfer(sys.argv[2]):return
    c.set_last_error(0)
    lock=k.CreateMutexW(None,False,'Local\\CvmManualPaste-'+str(pid))
    if not lock or c.get_last_error()==183:return
    key=mac((HERE.parent/'pair.bin').read_bytes(),b'cvm/manual-paste/v1')
    busy=threading.Lock()
    probe_thread(p,lambda empty:send(key,lambda:b''),code,busy)
    reg=False;msg=t.MSG();last=0;observed=None
    while k.WaitForSingleObject(p,40)==258:
        focus=foreground(pid)
        seq=u.GetClipboardSequenceNumber() if focus else 0
        changed_while_armed=reg and observed is not None and observed!=seq
        observed=seq
        if focus and not reg:
            reg=bool(u.RegisterHotKey(None,71,0x4003,0x56))
        elif not focus and reg:
            u.UnregisterHotKey(None,71);reg=False
        hit=False
        while u.PeekMessageW(c.byref(msg),None,0x312,0x312,1):
            if msg.wParam==71:hit=True
        if not reg or not hit or not focus or time.monotonic()-last<1:continue
        last=time.monotonic()
        if changed_while_armed or not seq or u.GetClipboardSequenceNumber()!=seq:
            last_route('text','changed',focus)
            u.MessageBeep(0x30)
            continue
        while time.monotonic()-last<1.8 and foreground(pid) and any(u.GetAsyncKeyState(v)&0x8000 for v in (0x11,0x12,0x56)):
            time.sleep(.025)
        if reg:
            u.UnregisterHotKey(None,71)
            reg=False
        if not foreground(pid) or time.monotonic()-last>=1.8:continue
        def once():
            if u.GetClipboardSequenceNumber()!=seq:return None
            payload=text_once(pid,seq)
            return payload if foreground(pid) and u.GetClipboardSequenceNumber()==seq else None
        with busy:
            result=send(key,once)
        last_route('text','manual' if result.endswith('-paste-key') else 'unknown',foreground(pid))
        code(result)
if __name__=='__main__':main()
