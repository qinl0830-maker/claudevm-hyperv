#!/usr/bin/python3
"""Local window launcher. Only responds to a signed user launch. No chat access."""
import os,sys,socket,threading,time,hmac,struct,ctypes as C,tempfile,re,subprocess,secrets
from pathlib import Path
PORT=50325
APP='/usr/bin/claude-desktop'
BASE=Path.home()/'.local/share/cvm-hostfiles'
def mac(k,v):return hmac.digest(k,v,'sha256')
def recv(s,n):
    result=b''
    while len(result)<n:
        b=s.recv(n-len(result))
        if not b:raise EOFError()
        result+=b
    return result
def key():
    b=(BASE/'bridge.py').read_bytes()
    q=re.search(rb'KEY=bytes.fromhex\("([0-9a-f]{64})"\)',b)
    if not q:raise ValueError('pair')
    return mac(bytes.fromhex(q[1].decode()),b'view-1')
def serve_one(s,k,action):
    a=recv(s,32);b=os.urandom(32);challenge=a+b
    s.sendall(b+mac(k,b'guest'+challenge))
    cmd=recv(s,1)
    if cmd not in (b'O',b'D',b'P') or not hmac.compare_digest(recv(s,32),mac(k,b'host'+challenge+cmd)):return
    status=action(cmd)
    s.sendall(status+mac(k,b'done'+challenge+cmd+status))
U=C.c_ulong;P=C.c_void_p
class Event(C.Structure):
    _fields_=[('kind',C.c_int),('serial',U),('send',C.c_int),('display',P),('window',U),('message',U),('fmt',C.c_int),('args',C.c_long*5),('pad',C.c_long*16)]
class Screen:
    def __init__(self):
        x=self.x=C.CDLL('libX11.so.6');x.XOpenDisplay.restype=P
        self.d=P(x.XOpenDisplay(None))
        if not self.d:raise ValueError('display')
        x.XDefaultRootWindow.restype=U;x.XInternAtom.restype=U
        self.root=x.XDefaultRootWindow(self.d)
        self.error=C.CFUNCTYPE(C.c_int,P,P)(lambda *_:0)
        x.XSetErrorHandler(self.error)
    def atom(self,name):return self.x.XInternAtom(self.d,name.encode(),0)
    def prop(self,w,name):
        kind=U();fmt=C.c_int();n=U();remain=U();data=P()
        rc=self.x.XGetWindowProperty(self.d,U(w),U(self.atom(name)),C.c_long(0),C.c_long(2048),0,U(0),C.byref(kind),C.byref(fmt),C.byref(n),C.byref(remain),C.byref(data))
        if rc or not data:return []
        try:return list(C.cast(data,C.POINTER(U))[:n.value]) if fmt.value==32 else []
        finally:self.x.XFree(data)
    def clients(self):
        class Attr(C.Structure):
            _fields_=[(n,C.c_int) for n in 'x y width height border depth'.split()]+[
                ('visual',P),('root',U),('cls',C.c_int),('bit',C.c_int),('gravity',C.c_int),
                ('backing',C.c_int),('planes',U),('pixel',U),('save',C.c_int),('cmap',U),
                ('installed',C.c_int),('mapped',C.c_int),('all',C.c_long),('mine',C.c_long),
                ('mask',C.c_long),('override',C.c_int),('screen',P)]
        out=[]
        active=self.prop(self.root,'_NET_ACTIVE_WINDOW')[:1]
        desk=self.prop(self.root,'_NET_CURRENT_DESKTOP')[:1]
        for w in reversed(self.prop(self.root,'_NET_CLIENT_LIST_STACKING')):
            names=(P*2)()
            if not self.x.XGetClassHint(self.d,U(w),C.byref(names)):continue
            try:match=any(v and C.string_at(v).lower() in (b'claude',b'claude-desktop',b'claude desktop',b'claude-desktop-linux',b'com.anthropic.claude') for v in names)
            finally:
                for v in names:
                    if v:self.x.XFree(P(v))
            if not match:continue
            def value(name):return (self.prop(w,name) or [0])[0]
            state=self.prop(w,'_NET_WM_STATE')
            types=self.prop(w,'_NET_WM_WINDOW_TYPE')
            place=self.prop(w,'_NET_WM_DESKTOP')
            user=value('_NET_WM_USER_TIME_WINDOW') or w
            stamp=(self.prop(user,'_NET_WM_USER_TIME') or [0])[0]&0xffffffff
            wm=value('WM_STATE')
            hints=self.prop(w,'WM_HINTS')
            attrs=Attr()
            if not self.x.XGetWindowAttributes(self.d,U(w),C.byref(attrs)):continue
            pid=value('_NET_WM_PID')
            alive=not pid or Path('/proc',str(pid)).is_dir()
            out.append(dict(id=w,pid=pid,alive=alive,parent=value('WM_TRANSIENT_FOR'),
                normal=not types or types[0]==self.atom('_NET_WM_WINDOW_TYPE_NORMAL'),
                active=active==[w],local=not place or not desk or place[0] in (desk[0],0xffffffff),
                modal=self.atom('_NET_WM_STATE_MODAL') in state,
                hidden=wm==3 or self.atom('_NET_WM_STATE_HIDDEN') in state or attrs.mapped!=2,
                full=self.atom('_NET_WM_STATE_FULLSCREEN') in state,
                input=not(len(hints)>1 and hints[0]&1 and not hints[1]),
                width=attrs.width,height=attrs.height,stamp=stamp))
        return out
    def notify(self,w,name,*args):
        e=Event();e.kind=33;e.display=self.d;e.window=w;e.message=self.atom(name);e.fmt=32
        for i,value in enumerate(args):e.args[i]=value
        self.x.XSendEvent(self.d,U(self.root),0,C.c_long(0x180000),C.byref(e))
        self.x.XFlush(self.d)
    def selected(self,rows):
        return choose(rows,getattr(self,'preferred',None))

    def act(self,cmd):
        if cmd==b'P':return b'Y'
        rows=self.clients()
        full=self.atom('_NET_WM_STATE_FULLSCREEN')
        if cmd==b'D':
            if not rows:return b'N'
            for r in rows:
                if r['normal'] and not r['parent'] and not r['modal'] and r['full'] and r['local']:
                    self.notify(r['id'],'_NET_WM_STATE',0,full,0,2)
            return b'Y'
        if cmd!=b'O':return b'F'
        if not rows:
            # Give desktop restoration a chance to publish its first window.
            for _ in range(12):
                time.sleep(.25);rows=self.clients()
                if rows:break
        if not rows:
            subprocess.Popen([APP],stdin=subprocess.DEVNULL,stdout=subprocess.DEVNULL,stderr=subprocess.DEVNULL,start_new_session=True,cwd=Path.home())
            for _ in range(45):
                time.sleep(.3);rows=self.clients()
                if rows:break
        if not rows:return b'N'
        item=self.selected(rows)
        if not item:return b'F'
        w=item['id']
        if item['full']:self.notify(w,'_NET_WM_STATE',0,full,0,2)
        self.notify(w,'_NET_ACTIVE_WINDOW',2,0,0)
        for _ in range(24):
            time.sleep(.10)
            rows=self.clients()
            if not any(r['id']==w and r['pid']==item['pid'] for r in rows):return b'F'
            if not choose(rows):return b'F'
            if self.prop(self.root,'_NET_ACTIVE_WINDOW')==[w] and full not in self.prop(w,'_NET_WM_STATE'):
                return b'Y'
        return b'F'
def choose(rows,preferred=None):
    # Never cover a pending app dialog or force a hidden parent in front of it.
    if any(not r['hidden'] and r['local'] and (r['modal'] or (r['parent'] and not r['normal'])) for r in rows):
        return None
    options=[r for r in rows if r.get('alive',True) and r['normal'] and not r['parent'] and not r['modal'] and r['input'] and r['local']]
    if not options:return None
    def rank(r):
        return ((r['id'],r['pid'])==preferred,not r['hidden'],r['active'],r['stamp'],not r['full'])
    return max(options,key=rank)
def listen(server,k):
    ui=Screen()
    # A user's choice expires with the current window and listener.
    pref=os.environ.pop('CVM_DESKTOP_CHOICE','')
    if re.fullmatch(r'[0-9]{1,10},[0-9]{1,10}',pref):
        ui.preferred=tuple(map(int,pref.split(',')))
    while True:
        s,_=server.accept()
        with s:
            try:s.settimeout(4);serve_one(s,k,ui.act)
            except Exception:pass
def save(p,data):
    if p.is_symlink():raise ValueError('link')
    with tempfile.NamedTemporaryFile(dir=p.parent,delete=False) as f:
        f.write(data);os.fchmod(f.fileno(),0o600)
    os.replace(f.name,p)
def main():
    if os.getuid()==0:return
    auto=Path.home()/'.config/autostart/cvm-window.desktop'
    dest=BASE/'claude_window.py'
    entry=('[Desktop Entry]\nType=Application\nName=Claude 窗口入口\nExec=/usr/bin/python3 -I -B "'+str(dest)+'" --listen\nX-GNOME-Autostart-enabled=true\n').encode()
    k=key()
    def bind():
        s=socket.socket(socket.AF_VSOCK,socket.SOCK_STREAM);s.bind((socket.VMADDR_CID_ANY,PORT));s.listen(2);return s
    if sys.argv[1:]==['--listen']:
        listen(bind(),k);return
    import gi
    gi.require_version('Gtk','3.0')
    from gi.repository import Gtk
    win=Gtk.Window(title='Claude 独立窗口');win.set_border_width(22);win.set_default_size(475,190)
    panel=Gtk.Box(orientation=Gtk.Orientation.VERTICAL,spacing=14)
    info=Gtk.Label(label='仅接收本机的窗口打开和还原请求。不会读取对话、模拟输入或代发消息。')
    info.set_line_wrap(True)
    button=Gtk.Button(label='启用独立窗口')
    panel.pack_start(info,True,True,0);panel.pack_start(button,False,False,0);win.add(panel)
    win.connect('destroy',Gtk.main_quit)
    def enable(*_):
        try:
            if not os.access(APP,os.X_OK):raise ValueError('未找到已安装的 Claude')
            if auto.is_symlink() or (auto.exists() and auto.read_bytes()!=entry):raise ValueError('发现已有的其他启动项')
            auto.parent.mkdir(exist_ok=True,parents=True)
            save(dest,Path(__file__).read_bytes());save(auto,entry)
            try:s=bind()
            except OSError as ex:
                if ex.errno!=98:raise
                info.set_text('窗口服务端口已在使用，请从 Windows 入口验证。');button.hide();return
            s.set_inheritable(True)
            proc=subprocess.Popen(['/usr/bin/python3','-I','-B',str(dest),'--socket',str(s.fileno())],pass_fds=[s.fileno()],start_new_session=True,cwd=BASE,stdin=subprocess.DEVNULL,stdout=subprocess.DEVNULL,stderr=subprocess.DEVNULL)
            s.close();time.sleep(.25)
            if proc.poll() is not None:raise ValueError('本地窗口服务未能启动')
            info.set_text('已启用。可关闭本窗口。以后从 Windows 的 ClaudeVM 入口打开，原工作台仍可使用。')
            button.hide()
        except Exception as ex:info.set_text('未能启用。'+(str(ex) if type(ex)==ValueError else type(ex).__name__))
    button.connect('clicked',enable);win.show_all();Gtk.main()
if __name__=='__main__':
    if len(sys.argv)==3 and sys.argv[1]=='--socket':listen(socket.socket(fileno=int(sys.argv[2])),key())
    else:main()
