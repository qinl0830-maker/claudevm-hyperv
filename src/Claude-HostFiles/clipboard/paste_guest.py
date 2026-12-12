#!/usr/bin/python3
"""One-shot paste receiver. No IP sockets, no clipboard history."""
import hashlib,hmac,os,secrets,socket,struct,threading,time,sys,re,tempfile,subprocess,ctypes as C
from pathlib import Path
PORT=50318
MAX=262144
def mac(key,data):return hmac.digest(key,data,'sha256')
def readn(s,n):
    b=bytearray()
    while len(b)<n:
        block=s.recv(n-len(b))
        if not block:raise EOFError()
        b.extend(block)
    return bytes(b)
def receive(s,key,apply):
    a=readn(s,32);b=os.urandom(32);challenge=a+b
    s.sendall(b+mac(key,b'hello'+challenge))
    n=struct.unpack('!I',readn(s,4))[0]
    if n>MAX:raise ValueError()
    payload=readn(s,n)
    if not hmac.compare_digest(readn(s,32),mac(key,b'data'+challenge+payload)):raise ValueError()
    result=apply(payload)
    s.sendall(result+mac(key,b'ack'+challenge+payload+result))
def derive(path):
    raw=path.read_bytes()
    m=re.search(rb'KEY=bytes.fromhex\("([a-f0-9]{64})"\)',raw)
    if not m:raise ValueError('文件工具尚未配对')
    return mac(bytes.fromhex(m[1].decode()),b'cvm/manual-paste/v1')
def atomic(path,body,mode):
    if path.is_symlink():raise ValueError('不支持链接')
    with tempfile.NamedTemporaryFile(dir=path.parent,delete=False) as out:
        out.write(body);out.flush();os.fchmod(out.fileno(),mode)
    os.replace(out.name,path)
def register(home):
    dest=home/'.local/share/cvm-hostfiles/paste_guest.py'
    key=derive(dest.with_name('bridge.py'))
    auto=home/'.config/autostart/cvm-manual-paste.desktop'
    auto.parent.mkdir(parents=True,exist_ok=True)
    entry=('[Desktop Entry]\nType=Application\nName=工作机手动粘贴\nExec=/usr/bin/python3 -I -B "'+str(dest)+'" --listen\nX-GNOME-Autostart-enabled=true\n').encode()
    if auto.is_symlink() or (auto.exists() and auto.read_bytes()!=entry):raise ValueError('自启动项冲突')
    atomic(dest,Path(__file__).read_bytes(),0o700)
    atomic(auto,entry,0o600)
    return dest,key
def gtk_modules():
    import gi
    gi.require_version('Gtk','3.0');gi.require_version('Gdk','3.0')
    from gi.repository import Gtk,Gdk,GLib
    return Gtk,Gdk,GLib
def active_claude():
    try:
        w=Gdk.Screen.get_default().get_active_window()
        if not w:return 0
        xid=w.get_xid()
        x=C.CDLL('libX11.so.6');x.XOpenDisplay.restype=C.c_void_p
        d=C.c_void_p(x.XOpenDisplay(None))
        if not d:return 0
        try:
            names=(C.c_void_p*2)()
            if not x.XGetClassHint(d,C.c_ulong(xid),C.byref(names)):return 0
            try:return xid if any(q and C.string_at(q).lower() in (b'claude',b'claude-desktop',b'claude desktop') for q in names) else 0
            finally:
                for q in names:
                    if q:x.XFree(C.c_void_p(q))
        finally:x.XCloseDisplay(d)
    except Exception:return 0
def paste(xid):
    if not xid or active_claude()!=xid:return False
    x=C.CDLL('libX11.so.6');xt=C.CDLL('libXtst.so.6')
    x.XOpenDisplay.restype=C.c_void_p
    d=C.c_void_p(x.XOpenDisplay(None))
    if not d:return False
    try:
        keys=C.create_string_buffer(32);x.XQueryKeymap(d,keys)
        if any(keys.raw):return False
        ctrl=x.XKeysymToKeycode(d,0xffe3);v=x.XKeysymToKeycode(d,ord('v'))
        if not ctrl or not v or active_claude()!=xid:return False
        for key,down in ((ctrl,1),(v,1),(v,0),(ctrl,0)):
            xt.XTestFakeKeyEvent(d,key,down,C.c_ulong(0))
        x.XSync(d,0)
        return True
    finally:x.XCloseDisplay(d)
def check_remote(payload):
    # Separate GTK client verifies the selection without putting text on the command line.
    name='CLIPBOARD' if payload else 'CVM_PASTE_SELFTEST'
    pending=threading.Event();state={'native':b'T','xid':0}
    def start():
        clip=Gtk.Clipboard.get(Gdk.Atom.intern(name,False))
        state['clip']=clip
        if not payload:
            clip.set_text('CVM-中文-72591',-1);pending.set();return False
        state['xid']=active_claude()
        def text_ready(clipboard,text,*unused):
            if pending.is_set():return
            if text is None:state['native']=b'E'
            elif text.replace('\r\n','\n').encode()==payload:state['native']=b'N'
            else:state['native']=b'D'
            pending.set()
        clip.request_text(text_ready,None)
        return False
    GLib.idle_add(start)
    pending.wait(.45);pending.set()
    if 'clip' not in state:return b'F0'
    clip=state['clip']
    if payload and state['native']!=b'N':
        done=threading.Event()
        def set_once():
            clip.set_text(payload.decode('utf8'),-1);done.set();return False
        GLib.idle_add(set_once)
        if not done.wait(.6):return b'F0'
    expected=payload or 'CVM-中文-72591'.encode()
    salt=os.urandom(32)
    r=subprocess.run(['/usr/bin/python3','-I','-B',str(Path.home()/'.local/share/cvm-hostfiles/paste_guest.py'),'--verify',name],input=salt,stdout=subprocess.PIPE,stderr=subprocess.DEVNULL,timeout=2)
    if not hmac.compare_digest(r.stdout,mac(salt,expected)):return b'F0'
    if not payload:return b'P0'
    done=threading.Event();auto=[False]
    def finish():
        try:auto[0]=paste(state['xid'])
        except Exception:pass
        done.set();return False
    GLib.idle_add(finish);done.wait(.5)
    return state['native']+(b'1' if auto[0] else b'0')
def serve(server,key):
    while True:
        conn,_=server.accept()
        with conn:
            try:conn.settimeout(4);receive(conn,key,check_remote)
            except Exception:pass
def main():
    global Gtk,Gdk,GLib
    Gtk,Gdk,GLib=gtk_modules()
    try:
        import gi
        gi.require_version('GdkX11','3.0')
        from gi.repository import GdkX11
    except Exception:pass
    if sys.argv[1:2]==['--verify']:
        data=Gtk.Clipboard.get(Gdk.Atom.intern(sys.argv[2],False)).wait_for_text()
        if data is not None:sys.stdout.buffer.write(mac(sys.stdin.buffer.read(32),data.replace('\r\n','\n').encode()))
        return
    if os.getuid()==0:return
    start=sys.argv[1:]==['--listen']
    def launch():
        s=socket.socket(socket.AF_VSOCK,socket.SOCK_STREAM)
        s.bind((socket.VMADDR_CID_ANY,PORT));s.listen(2)
        if start:key=derive(Path(__file__).with_name('bridge.py'))
        else:_,key=register(Path.home())
        threading.Thread(target=serve,args=(s,key),daemon=True).start()
    if start:launch();Gtk.main();return
    win=Gtk.Window(title='工作机手动粘贴')
    win.set_border_width(22);win.set_default_size(490,160)
    panel=Gtk.Box(orientation=Gtk.Orientation.VERTICAL,spacing=16)
    label=Gtk.Label(label='仅在工作机窗口按 Ctrl+Alt+V 时传送一次 Windows 文字。\\n接收程序随工作机桌面登录启动，不保存文字历史。'.replace('\\n','\n'))
    label.set_line_wrap(True)
    btn=Gtk.Button(label='启用手动粘贴并检测')
    panel.pack_start(label,True,True,0);panel.pack_start(btn,False,False,0);win.add(panel)
    win.connect('delete-event',lambda *_: (win.hide() or True) if getattr(win,'ready',False) else (Gtk.main_quit() or False))
    def click(*_):
        if getattr(win,'ready',False):win.hide();return
        try:
            launch();win.ready=True;btn.set_label('隐藏窗口')
            label.set_text('已启动。请在 Windows 复制测试文字，切回 Claude 输入框，按 Ctrl+Alt+V 后松手。如文字未显示，请再按一次 Ctrl+V。')
        except OSError as e:label.set_text('启动未完成，系统错误 '+str(e.errno)+'。错误 98 表示端口已占用，请检查是否已经启动。')
        except Exception as e:label.set_text('启动未完成 '+type(e).__name__)
    btn.connect('clicked',click);win.show_all();Gtk.main()
if __name__=='__main__':main()
