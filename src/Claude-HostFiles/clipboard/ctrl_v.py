#!/usr/bin/python3
"""Foreground-only X11 paste. Authenticated local Hyper-V attachments."""
import ctypes as C
import os,sys,time,tempfile,threading,secrets
from pathlib import Path
U=C.c_ulong
P=C.c_void_p
MASKS=(4,6,20,22)
def is_claude(names):
    return any(n.lower() in (b'claude',b'claude-desktop',b'claude desktop',b'claude-desktop-linux',b'com.anthropic.claude') for n in names)
def shortcut(ctrl,shift,v,held):
    if held:return ((shift,1),(v,1),(v,0),(shift,0))
    return ((ctrl,1),(shift,1),(v,1),(v,0),(shift,0),(ctrl,0))
class KeyEvent(C.Structure):
    _fields_=[('kind',C.c_int),('serial',U),('synthetic',C.c_int),('display',P),('window',U),('root',U),('subwindow',U),('time',U),('coords',C.c_int*4),('state',C.c_uint),('keycode',C.c_uint),('same',C.c_int)]
class Keys:
    def __init__(self):
        x=self.x=C.CDLL('libX11.so.6')
        self.xt=C.CDLL('libXtst.so.6')
        x.XOpenDisplay.restype=P
        self.d=P(x.XOpenDisplay(None))
        if not self.d:raise ValueError('桌面连接不可用')
        x.XDefaultRootWindow.restype=U
        self.root=U(x.XDefaultRootWindow(self.d))
        x.XInternAtom.restype=U
        self.atom=U(x.XInternAtom(self.d,b'_NET_ACTIVE_WINDOW',0))
        x.XkbKeycodeToKeysym.restype=U
        self.errors=[];self.previous=None
        def err(_d,e):
            if _d==self.d.value:self.errors.append(1)
            elif self.previous:return C.CFUNCTYPE(C.c_int,P,P)(self.previous.value)(_d,e)
            return 0
        self.callback=C.CFUNCTYPE(C.c_int,P,P)(err)
        x.XSetErrorHandler.restype=P
        self.previous=P(x.XSetErrorHandler(self.callback))
        self.ctrl,self.right,self.shift,self.v=[x.XKeysymToKeycode(self.d,U(k)) for k in (0xffe3,0xffe4,0xffe1,118)]
        if not all((self.ctrl,self.right,self.shift,self.v)):raise ValueError('键盘映射不可用')
        self.window=0;self.pending=0;self.deadline=0;self.stuck=0;self.receiving=0
        if C.sizeof(P)!=8:raise ValueError("需要 64 位工作机")
        self.next_check=0;self.last=0
    def active(self):
        x=self.x;d=self.d
        kind=U();fmt=C.c_int();n=U();left=U();data=P()
        rc=x.XGetWindowProperty(d,self.root,self.atom,C.c_long(0),C.c_long(1),0,U(33),C.byref(kind),C.byref(fmt),C.byref(n),C.byref(left),C.byref(data))
        if rc or not data:return 0
        try:
            if n.value!=1 or fmt.value!=32:return 0
            xid=C.cast(data,C.POINTER(U))[0]
        finally:x.XFree(data)
        if not xid:return 0
        names=(P*2)()
        if not x.XGetClassHint(d,U(xid),C.byref(names)):return 0
        try:return xid if is_claude([C.string_at(q) for q in names if q]) else 0
        finally:
            for q in names:
                if q:x.XFree(P(q))
    def bind(self,target):
        self.pending=0
        if self.window:
            for mask in MASKS:self.x.XUngrabKey(self.d,self.v,mask,U(self.window))
        self.window=0
        if not target:return
        self.x.XSync(self.d,0);self.errors.clear()
        for mask in MASKS:self.x.XGrabKey(self.d,self.v,mask,U(target),0,1,1)
        self.x.XSync(self.d,0)
        self.window=target
        if self.errors:
            self.bind(0)
    def down(self,key):
        keys=C.create_string_buffer(32);self.x.XQueryKeymap(self.d,keys)
        return bool(keys.raw[key//8] & (1<<(key%8)))
    def tick(self):
        now=time.monotonic()
        if now>=self.next_check:
            self.next_check=now+.16
            target=self.active()
            if target!=self.window:self.bind(target)
            if not self.window:self.stuck=0
            if self.window and self.x.XkbKeycodeToKeysym(self.d,8,0,0)==0xfe11 and self.down(8):
                if not self.stuck:self.stuck=now
                elif now-self.stuck>2 and self.active()==self.window:
                    self.xt.XTestFakeKeyEvent(self.d,8,0,U(0));self.x.XFlush(self.d);self.stuck=0
            else:self.stuck=0
        event=(C.c_long*24)()
        while self.x.XPending(self.d):
            self.x.XNextEvent(self.d,C.byref(event))
            press=C.cast(event,C.POINTER(KeyEvent)).contents
            if press.kind!=2 or press.window!=self.window or press.synthetic:continue
            # Never retain any key except the single passive Ctrl+V accelerator.
            if press.keycode!=self.v or press.state & 255 not in MASKS:continue
            self.x.XUngrabKeyboard(self.d,U(0));self.x.XFlush(self.d)
            # An attachment is on its way for the previous press. Another press now would paste something older.
            if now<self.receiving:continue
            if self.window and self.active()==self.window and not self.pending and now-self.last>.30:
                self.pending=self.window;self.deadline=now+1.6
        if self.pending:
            if now>self.deadline or now<self.receiving or self.active()!=self.pending:self.pending=0;return True
            if self.down(self.v):return True
            mask=C.c_uint();a=U();b=U();coords=[C.c_int() for _ in range(4)]
            if not self.x.XQueryPointer(self.d,self.root,C.byref(a),C.byref(b),*[C.byref(q) for q in coords],C.byref(mask)):return True
            if mask.value & (1|8|32|64|128):return True
            seq=shortcut(self.ctrl,self.shift,self.v,bool(mask.value&4))
            target=self.pending;self.pending=0
            if self.active()!=target:return True
            for key,down in seq:self.xt.XTestFakeKeyEvent(self.d,key,down,U(0))
            self.x.XSync(self.d,0);self.last=now
        return True
def atomic(path,data,mode):
    if path.is_symlink():raise ValueError('安装路径不支持链接')
    with tempfile.NamedTemporaryFile(dir=path.parent,delete=False) as f:
        f.write(data);f.flush();os.fchmod(f.fileno(),mode)
    os.replace(f.name,path)
import socket,struct,hmac,hashlib,re,shutil
PORT=50329
LIMIT=32*1024*1024
BLOCKED_EXT=set(("exe com scr msi msp msix appx appxbundle msixbundle dll sys drv cpl ocx pif lnk url scf library-ms search-ms settingcontent-ms "
    "bat cmd ps1 ps1xml psm1 psd1 vbs vbe wsf wsh hta jse reg chm desktop service command app sh bash zsh run bin deb rpm pkg dmg iso vhd vhdx avhdx "
    "pem key p12 pfx jks keystore kdbx dpapi token env ovpn wireguard rdp ssh gpg pgp cer crt ppk der wallet sqlite sqlite3 db docm xlsm pptm").split())
def ordinary(name):
    if not name or name.startswith('.') or name[-1] in ' .' or re.search(r'[/\\:\x00-\x1f\x7f\u202a-\u202e\u2066-\u2069]',name):return False
    if any(x in BLOCKED_EXT for x in name.casefold().split('.')[1:]):return False
    return not re.search(r'(?i)(password|credential|private.key|secret|access.token|id_rsa|id_ed25519|密钥|密码|凭据|私钥|助记词)',name)
def safe_content(data):
    return not data.startswith((b'MZ',b'\x7fELF',b'#!' + b'/bin/sh',b'#!' + b'/bin/bash')) and not (b'PRIVATE KEY-----' in data and b'-----BEGIN ' in data)
def tag(k,b):return hmac.digest(k,b,'sha256')
def read_exact(s,n):
    out=bytearray()
    while len(out)<n:
        chunk=s.recv(min(262144,n-len(out)))
        if not chunk:raise EOFError()
        out.extend(chunk)
    return bytes(out)
def unpack(body):
    if body[:1]==b'T':
        data=body[1:]
        if not 0<len(data)<=262144 or b'\0' in data or not safe_content(data):raise ValueError()
        return data.decode('utf8'),[]
    if body[:1]==b'I' and body[1:9]==b'\x89PNG\r\n\x1a\n':return body[1:],[]
    if body[:1]!=b'F' or not 1<=body[1]<=10:raise ValueError()
    files=[];seen=set();pos=2
    for _ in range(body[1]):
        size,n=struct.unpack_from('!IH',body,pos);pos+=6
        if not 0<n<=240 or not size or pos+n+size>len(body):raise ValueError()
        name=body[pos:pos+n].decode('utf8');pos+=n
        if not ordinary(name) or name.casefold() in seen or not safe_content(body[pos:pos+size]):raise ValueError()
        seen.add(name.casefold());files.append((name,body[pos:pos+size]));pos+=size
    if pos!=len(body):raise ValueError()
    return None,files
def receive_attachment(s,k,active,apply,begin=lambda:None):
    challenge=read_exact(s,32)+os.urandom(32)
    target=active()
    flag=b'Y' if target else b'N'
    s.sendall(challenge[32:]+flag+tag(k,b'guest'+challenge+flag))
    n=struct.unpack('!I',read_exact(s,4))[0]
    if n>LIMIT or (n and not target):raise ValueError()
    if n:begin()
    data=read_exact(s,n)
    digest=hashlib.sha256(data).digest()
    if not hmac.compare_digest(read_exact(s,32),tag(k,b'body'+challenge+digest)):raise ValueError()
    result=b'P' if not n else apply(target,unpack(data))
    s.sendall(result+tag(k,b'done'+challenge+digest+result))
class Selection:
    def __init__(self):
        self.g=C.CDLL('libgtk-3.so.0');self.gdk=C.CDLL('libgdk-3.so.0')
        self.gdk.gdk_atom_intern_static_string.restype=P
        self.gdk.gdk_atom_intern.restype=P;self.g.gtk_clipboard_get.restype=P
        self.clip=P(self.g.gtk_clipboard_get(P(self.gdk.gdk_atom_intern(b'CLIPBOARD',0))))
        self.g.gtk_selection_data_get_target.restype=P
        self.get=C.CFUNCTYPE(None,P,P,C.c_uint,P)(self.give)
        self.clear=C.CFUNCTYPE(None,P,P)(self.lost)
        self.current=None
    def give(self,clip,selection,idx,user):
        if not self.current:return
        data=self.current[0]
        atom=self.g.gtk_selection_data_get_target(P(selection))
        self.g.gtk_selection_data_set(P(selection),P(atom),8,C.c_char_p(data),len(data))
    def lost(self,*args):self.current=None
    def publish(self,mime,data):
        class Entry(C.Structure):_fields_=[('target',C.c_char_p),('flags',C.c_uint),('info',C.c_uint)]
        formats=(mime,b'text/plain;charset=utf-8',b'text/plain') if mime==b'UTF8_STRING' else (mime,)
        entries=(Entry*len(formats))(*(Entry(fmt,0,0) for fmt in formats))
        if not self.g.gtk_clipboard_set_with_data(self.clip,entries,len(entries),self.get,self.clear,None):raise ValueError()
        self.current=(data,entries,time.monotonic())
        return self.current
    def forget(self):
        # Whatever was pasted before must not appear again while something new is being received.
        if self.current and time.monotonic()-self.current[2]>1:self.g.gtk_clipboard_clear(self.clip)
    def expire(self,record):
        if self.current is record:self.g.gtk_clipboard_clear(self.clip)
        return False
def install_receiver(keys,folder,GLib):
    raw=(folder/'bridge.py').read_bytes()
    pair=re.search(rb'KEY=bytes.fromhex\("([0-9a-f]{64})"\)',raw)
    k=tag(bytes.fromhex(pair[1].decode()),b'cvm/attachment/1')
    selection=Selection()
    server=socket.socket(socket.AF_VSOCK,socket.SOCK_STREAM)
    server.bind((socket.VMADDR_CID_ANY,PORT));server.listen(2)
    cache=folder/'paste-temp';cache.mkdir(mode=0o700,exist_ok=True)
    if cache.is_symlink() or cache.stat().st_uid!=os.getuid():raise ValueError()
    def clean(d):
        if d.parent==cache and not d.is_symlink():shutil.rmtree(d,ignore_errors=True)
        return False
    for d in cache.glob('batch-*'):
        if d.is_dir() and not d.is_symlink():clean(d)
    def in_ui(fn,unsure=None):
        # A step that was given up never runs later. One that had begun may have happened, so the answer is unsure.
        lock=threading.Lock();done=threading.Event();out=[];state=['waiting']
        def run():
            with lock:
                if state[0]!='waiting':return False
                state[0]='begun'
            try:out.append(fn())
            finally:done.set()
            return False
        GLib.idle_add(run);done.wait(2)
        with lock:
            if out:return out[0]
            begun=state[0]=='begun';state[0]='given up'
        return unsure if begun else None
    def apply(target,item):
        image,files=item;batch=None
        if files:
            batch=Path(tempfile.mkdtemp(dir=cache,prefix='batch-'))
            uris=[]
            for name,data in files:
                p=batch/name;atomic(p,data,0o600)
                if p.read_bytes()!=data:clean(batch);raise ValueError()
                uris.append(p.as_uri())
            data=('\r\n'.join(uris)+'\r\n').encode();mime=b'text/uri-list'
            GLib.timeout_add_seconds(600,clean,batch)
        elif isinstance(image,str):
            data=image.encode('utf8');mime=b'UTF8_STRING'
        else:data=image;mime=b'image/png'
        def deliver():
            if keys.active()!=target or any(keys.down(q) for q in (keys.ctrl,keys.right,keys.shift,keys.v)):return b'F'
            keys.pending=0
            try:record=selection.publish(mime,data)
            except ValueError:return b'F'
            GLib.timeout_add_seconds(30,selection.expire,record)
            keys.bind(0);keys.x.XSync(keys.d,0)
            try:
                if keys.active()!=target:return b'F'
                for key,down in ((keys.ctrl,1),(keys.v,1),(keys.v,0),(keys.ctrl,0)):
                    keys.xt.XTestFakeKeyEvent(keys.d,key,down,U(0))
                keys.x.XSync(keys.d,0);keys.last=time.monotonic()
                return b'K'
            finally:keys.bind(keys.active())
        # F: certainly not pasted. U: nobody can tell, so Windows asks the user to look instead of trying again.
        return in_ui(deliver,b'U') or b'F'
    def begin():
        keys.receiving=time.monotonic()+12;in_ui(selection.forget)
    def serve():
        while True:
            s,_=server.accept()
            with s:
                try:
                    s.settimeout(12)
                    receive_attachment(s,k,lambda:in_ui(keys.active),apply,begin)
                except Exception:pass
                finally:keys.receiving=0
    threading.Thread(target=serve,daemon=True).start()


def main():
    import fcntl,gi
    gi.require_version('Gtk','3.0')
    from gi.repository import Gtk,GLib
    home=Path.home();folder=home/'.local/share/cvm-hostfiles'
    if os.getuid()==0 or not (folder/'bridge.py').is_file():return
    dest=folder/'ctrl_v.py';auto=home/'.config/autostart/cvm-ctrl-v.desktop'
    entry=('[Desktop Entry]\nType=Application\nName=Claude 粘贴快捷键\nExec=/usr/bin/python3 -I -B "'+str(dest)+'" --start\nX-GNOME-Autostart-enabled=true\n').encode()
    lock=(folder/'ctrl-v.lock').open('a+')
    def start():
        fcntl.flock(lock,fcntl.LOCK_EX|fcntl.LOCK_NB)
        keys=Keys();install_receiver(keys,folder,GLib)
        def step():
            if not auto.exists():Gtk.main_quit();return False
            return keys.tick()
        GLib.timeout_add(30,step)
    if sys.argv[1:]==['--start']:
        try:start()
        except BlockingIOError:return
        Gtk.main();return
    win=Gtk.Window(title='Claude 附件粘贴');win.set_border_width(20);win.set_default_size(460,150)
    box=Gtk.Box(orientation=Gtk.Orientation.VERTICAL,spacing=12)
    lab=Gtk.Label(label='Ctrl+V 保留普通文件的原名、后缀和内容。聊天框可能拒收部分格式。原件暂存 10 分钟。')
    lab.set_line_wrap(True)
    ok=Gtk.Button(label='启用原件粘贴');off=Gtk.Button(label='停用并退出')
    for w in (lab,ok,off):box.pack_start(w,True,True,0)
    win.add(box)
    def enable(*args):
        if getattr(win,'started',False):win.hide();return
        try:
            if auto.is_symlink() or (auto.exists() and auto.read_bytes()!=entry):raise ValueError('自启动项冲突')
            auto.parent.mkdir(parents=True,exist_ok=True)
            import hashlib
            current=dest.read_bytes() if dest.is_file() else None
            new=Path(__file__).read_bytes()
            if current and current!=new and hashlib.sha256(current).hexdigest() not in ('c4fb0fd71afd1b328d2c2da418158195eab7cca774a6c11e0095a1c59741c0d6','888ca7f6b46e9ccffa2a0de22b396a5c8acddc0271a55a68222116fd91764989'):raise ValueError('版本冲突')
            if current==new:
                try:fcntl.flock(lock,fcntl.LOCK_EX|fcntl.LOCK_NB)
                except BlockingIOError:lab.set_text('原件粘贴已启用。');return
            old=auto.exists()
            if old:auto.unlink()
            try:
                for i in range(40):
                    try:fcntl.flock(lock,fcntl.LOCK_EX|fcntl.LOCK_NB);break
                    except BlockingIOError:time.sleep(.05)
                else:raise ValueError('原快捷键未退出')
                if current and current!=new:atomic(folder/'ctrl_v.before-original',current,0o600)
                atomic(dest,new,0o700);atomic(auto,entry,0o600)
                start()
            except Exception:
                if current:atomic(dest,current,0o700)
                if old:atomic(auto,entry,0o600)
                fcntl.flock(lock,fcntl.LOCK_UN)
                if old and current and current!=new:
                    import subprocess
                    subprocess.Popen(['/usr/bin/python3','-I','-B',str(dest),'--start'],start_new_session=True)
                raise
            win.started=True;ok.set_label('隐藏窗口')
            lab.set_text('原件粘贴已启用。请隐藏窗口，切回 Claude 输入框，按 Ctrl+V 粘贴。')
        except Exception as e:lab.set_text('未能启用 '+type(e).__name__)
    def disable(*args):
        if auto.exists() and not auto.is_symlink() and auto.read_bytes()==entry:auto.unlink()
        Gtk.main_quit()
    ok.connect('clicked',enable);off.connect('clicked',disable)
    win.connect('delete-event',lambda *_:(win.hide() or True) if getattr(win,'started',False) else (Gtk.main_quit() or False))
    win.show_all();Gtk.main()
if __name__=='__main__':main()
