#!/usr/bin/python3
"""Local window launcher. Only responds to a signed user launch. No chat access.

While the Claude window is open on Windows, a lasting signed connection keeps both sides in step: the window
buttons inside Claude, its notifications, files it saved to the download folder, and light or dark colours.
Nothing of this is stored or logged here."""
import os,sys,socket,threading,time,hmac,struct,ctypes as C,tempfile,re,subprocess,secrets,hashlib,json,zlib,html,queue,select,signal,stat
from pathlib import Path
PORT=50325
APP='/usr/bin/claude-desktop'
SCALES={b'a':100,b'b':125,b'c':150,b'd':175,b'e':200,b'f':225,b'g':250,b'h':300}
BASE=Path.home()/'.local/share/cvm-hostfiles'
def launch_desktop():
    # Before the first native key, Chromium may not yet have reported a caret
    # to GTK. Request on-screen glyph bounds for this launch only, never the
    # desktop's screen reader or a debugging port. Respect an explicit opt-out.
    env=os.environ.copy()
    args=[APP]
    if Path('/usr/share/xdg-desktop-portal/portals/cvm.portal').is_file():
        env['GTK_USE_PORTAL']='1'
        args.append('--xdg-portal-required-version=3')
    if (env.get('NO_AT_BRIDGE')!='1' and env.get('GTK_A11Y')!='none'
            and env.get('ACCESSIBILITY_ENABLED','').lower() not in ('0','false')):
        env['ACCESSIBILITY_ENABLED']='1'
        args.append('--force-renderer-accessibility=on-screen')
    subprocess.Popen(args,env=env,stdin=subprocess.DEVNULL,stdout=subprocess.DEVNULL,
                     stderr=subprocess.DEVNULL,start_new_session=True,cwd=Path.home())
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
    if cmd not in (b'O',b'D',b'P',b'U',b'T',b'N',*SCALES) or not hmac.compare_digest(recv(s,32),mac(k,b'host'+challenge+cmd)):return
    if cmd==b'U':return follow(s,k,challenge)
    if cmd==b'N':return live(s,k,challenge)
    if cmd==b'T':return tools(s,k,challenge)
    status=action(cmd)
    s.sendall(status+mac(k,b'done'+challenge+cmd+status))
def installed():
    """Digests of the helper files here, without the pairing key, and how the latest update went."""
    rows={}
    for name in ('bridge.py','paste_guest.py','ctrl_v.py','claude_window.py','native_ime.py','toolbox.py','workroom.py','drive_link.py','drive_mount.py'):
        p=BASE/name
        if p.is_file() and not p.is_symlink():
            data=re.sub(rb'KEY=bytes\.fromhex\("[0-9a-f]{64}"\)',b'KEY=bytes.fromhex("PAIR_KEY")',p.read_bytes().replace(b'\r\n',b'\n'))
            rows[name]=hashlib.sha256(data).hexdigest()
    try:last=json.loads((BASE/'update-result.json').read_bytes())
    except (OSError,ValueError):last=None
    return json.dumps({'have':rows,'last':last}).encode()
def tools(s,k,challenge):
    """The page about tools on Windows asks what is ready here, or to prepare, check or remove one set."""
    size=struct.unpack('>I',recv(s,4))[0]
    if not 0<size<=4096:return
    ask=recv(s,size)
    if not hmac.compare_digest(recv(s,32),mac(k,b'ask'+challenge+ask)):return
    import importlib.util
    spec=importlib.util.spec_from_file_location('toolbox',BASE/'toolbox.py');box=importlib.util.module_from_spec(spec);spec.loader.exec_module(box)
    answer=json.dumps(box.owner(json.loads(ask)),ensure_ascii=False).encode()
    s.sendall(struct.pack('>I',len(answer))+answer+mac(k,b'answer'+challenge+answer))
def follow(s,k,challenge):
    """Windows keeps these helpers at its own version. The whole package carries a signature of this pair."""
    now=installed()
    s.sendall(struct.pack('>I',len(now))+now+mac(k,b'have'+challenge+now))
    size=struct.unpack('>I',recv(s,4))[0]
    if not 0<size<=2000000:return
    data=bytearray()
    while len(data)<size:
        part=s.recv(min(65536,size-len(data)))
        if not part:raise EOFError()
        data+=part
    data=bytes(data)
    if not hmac.compare_digest(recv(s,32),mac(k,b'package'+challenge+data)):return
    status=quietly(unpack,data)
    s.sendall(status+mac(k,b'done'+challenge+b'U'+status))
def unpack(data):
    # The new version installs itself, backs up what it replaces and restarts only these helpers.
    source=json.loads(zlib.decompress(data))['files']['helpers.py'].encode()
    folder=Path(tempfile.mkdtemp(dir=BASE,prefix='update-'))
    save(folder/'package',data);save(folder/'helpers.py',source)
    (BASE/'update-result.json').unlink(missing_ok=True)
    subprocess.Popen(['/usr/bin/python3','-I','-B',str(folder/'helpers.py'),'--apply',str(folder)],stdin=subprocess.DEVNULL,
        stdout=subprocess.DEVNULL,stderr=subprocess.DEVNULL,start_new_session=True,cwd=BASE)
    return b'Y'
def settings(schema,key):
    from gi.repository import Gio
    source=Gio.SettingsSchemaSource.get_default()
    found=source and source.lookup(schema,True)
    if not found or not found.has_key(key):return None,None
    return Gio.Settings.new(schema),Gio
def remember(name,value):
    # Keep the owner's first setting once. Repeated launches never overwrite it.
    p=BASE/name
    if not p.exists() and not p.is_symlink():save(p,value.encode())
def recall(name):
    p=BASE/name
    if p.is_symlink() or not p.is_file():return None
    value=p.read_text()[:400];p.unlink()
    return value
def text_scale(percent):
    box,gio=settings('org.cinnamon.desktop.interface','text-scaling-factor')
    if not box:return b'N'
    key='text-scaling-factor';now=box.get_double(key)
    if percent==100:
        old=recall('text-scale.before')
        if old is None:return b'Y'
        target=min(3.0,max(.5,float(old)))
    else:
        remember('text-scale.before',repr(now));target=percent/100
    if abs(now-target)>.01:box.set_double(key,target);gio.Settings.sync()
    return b'Y'
def panels(quiet):
    # A covered panel slides away and comes back when no window overlaps it.
    box,gio=settings('org.cinnamon','panels-autohide')
    if not box:return
    key='panels-autohide';now=list(box.get_strv(key))
    if quiet:
        want=[row.split(':')[0]+':intel' for row in now]
        if want==now:return
        remember('panels.before','\n'.join(now))
    else:
        old=recall('panels.before')
        if old is None:return
        want=[row for row in old.splitlines() if re.fullmatch(r'\d{1,3}:(true|false|intel)',row)]
    if want and want!=now:box.set_strv(key,want);gio.Settings.sync()
# Nobody knows the password of the workstation, because Windows made it and types it. A lock screen would shut the owner out.
AWAKE=(('org.cinnamon.desktop.screensaver','lock-enabled',False),('org.cinnamon.desktop.screensaver','idle-activation-enabled',False),
       ('org.cinnamon.desktop.session','idle-delay',0),('org.cinnamon.settings-daemon.plugins.power','sleep-display-ac',0),
       ('org.cinnamon.settings-daemon.plugins.power','sleep-display-battery',0),('org.cinnamon.settings-daemon.plugins.power','lock-on-suspend',False))
def awake():
    """The desktop never locks and never goes dark by itself. The settings are made once, so whoever wants a lock screen later keeps it.
    The X server forgets its own part with every start of the desktop."""
    try:
        for words in (('s','off'),('-dpms',)):
            subprocess.run(['/usr/bin/xset',*words],stdin=subprocess.DEVNULL,stdout=subprocess.DEVNULL,stderr=subprocess.DEVNULL,timeout=5)
    except (OSError,subprocess.TimeoutExpired):
        # Cinnamon preferences remain available even if the X server is not ready yet.
        pass
    if (BASE/'awake.ready').exists():return
    from gi.repository import GLib
    for schema,key,value in AWAKE:
        box,gio=settings(schema,key)
        if not box:continue
        kind=box.get_value(key).get_type_string()
        if not box.set_value(key,GLib.Variant(kind,value)):raise ValueError('settings')
        gio.Settings.sync()
    save(BASE/'awake.ready',b'')
def quietly(action,*args):
    # Appearance is optional. A failure must never block opening Claude.
    try:return action(*args)
    except Exception:return b'N'
U=C.c_ulong;P=C.c_void_p
class Event(C.Structure):
    _fields_=[('kind',C.c_int),('serial',U),('send',C.c_int),('display',P),('window',U),('message',U),('fmt',C.c_int),('args',C.c_long*5),('pad',C.c_long*16)]
# One handler for every connection of this program. A window that is gone already is nothing unusual.
IGNORE=C.CFUNCTYPE(C.c_int,P,P)(lambda *_:0)
class Screen:
    def __init__(self):
        x=self.x=C.CDLL('libX11.so.6');x.XOpenDisplay.restype=P
        self.d=P(x.XOpenDisplay(None))
        if not self.d:raise ValueError('display')
        self.created=time.monotonic()
        x.XDefaultRootWindow.restype=U;x.XInternAtom.restype=U
        self.root=x.XDefaultRootWindow(self.d)
        x.XSetErrorHandler(IGNORE)
    def atom(self,name):return self.x.XInternAtom(self.d,name.encode(),0)
    def prop(self,w,name):
        kind=U();fmt=C.c_int();n=U();remain=U();data=P()
        rc=self.x.XGetWindowProperty(self.d,U(w),U(self.atom(name)),C.c_long(0),C.c_long(2048),0,U(0),C.byref(kind),C.byref(fmt),C.byref(n),C.byref(remain),C.byref(data))
        if rc or not data:return []
        try:return list(C.cast(data,C.POINTER(U))[:n.value]) if fmt.value==32 else []
        finally:self.x.XFree(data)
    def approval_name(self,w):
        # Compare a short literal locally. Do not collect titles or send them to the host.
        kind=U();fmt=C.c_int();n=U();rest=U();data=P()
        rc=self.x.XGetWindowProperty(self.d,U(w),U(self.atom('_NET_WM_NAME')),C.c_long(0),C.c_long(12),0,
            U(self.atom('UTF8_STRING')),C.byref(kind),C.byref(fmt),C.byref(n),C.byref(rest),C.byref(data))
        if not data:return False
        try:return not rc and fmt.value==8 and not rest.value and 0<n.value<=48 and is_approval(C.string_at(data,n.value))
        finally:self.x.XFree(data)
    def clients(self,others=False):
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
            try:
                label=[C.string_at(v).decode('utf8','replace') if v else '' for v in names]
                match=any(v.lower() in ('claude','claude-desktop','claude desktop','claude-desktop-linux','com.anthropic.claude') for v in label)
            finally:
                for v in names:
                    if v:self.x.XFree(P(v))
            if not match and not others:continue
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
            approval=bool(match and alive and pid and attrs.width<=880 and desktop_exe(pid) and self.approval_name(w))
            out.append(dict(id=w,pid=pid,alive=alive,claude=match,approval=approval,name=label[1] or label[0],
                wide=all(self.atom('_NET_WM_STATE_MAXIMIZED_'+d) in state for d in ('VERT','HORZ')),parent=value('WM_TRANSIENT_FOR'),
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
        if cmd in SCALES:return quietly(text_scale,SCALES[cmd])
        rows=self.clients()
        full=self.atom('_NET_WM_STATE_FULLSCREEN')
        if cmd==b'D':
            quietly(panels,False)
            if not rows:return b'N'
            for r in rows:
                if r['normal'] and not r.get('approval') and not r['parent'] and not r['modal'] and r['full'] and r['local']:
                    self.notify(r['id'],'_NET_WM_STATE',0,full,0,2)
            return b'Y'
        if cmd!=b'O':return b'F'
        if not rows:
            # X starts before the signed open arrives. Count the time already
            # spent waiting for this session. A real client still restoring
            # gets its own full grace period, including one started mid-wait.
            restoring=bool(desktop_roots())
            until=(time.monotonic() if restoring else self.created)+3
            while not rows:
                remaining=until-time.monotonic()
                if remaining>0:time.sleep(min(.25,remaining))
                rows=self.clients()
                if rows or time.monotonic()<until:continue
                if restoring or not desktop_roots():break
                restoring=True
                until=time.monotonic()+3
        if not rows:
            launch_desktop()
            for _ in range(45):
                time.sleep(.3);rows=self.clients()
                if rows:break
        if not rows:return b'N'
        dialogs=prompts(rows)
        if dialogs:
            if len(dialogs)!=1:return b'F'
            self.notify(dialogs[0]['id'],'_NET_ACTIVE_WINDOW',2,0,0)
            return b'Y'
        item=self.selected(rows)
        if not item:return b'F'
        w=item['id']
        if item['full']:self.notify(w,'_NET_WM_STATE',0,full,0,2)
        quietly(panels,True)
        self.notify(w,'_NET_WM_STATE',1,self.atom('_NET_WM_STATE_MAXIMIZED_VERT'),self.atom('_NET_WM_STATE_MAXIMIZED_HORZ'),2)
        self.notify(w,'_NET_ACTIVE_WINDOW',2,0,0)
        for _ in range(24):
            time.sleep(.10)
            rows=self.clients()
            if not any(r['id']==w and r['pid']==item['pid'] for r in rows):return b'F'
            if not choose(rows):return b'F'
            if self.prop(self.root,'_NET_ACTIVE_WINDOW')==[w] and full not in self.prop(w,'_NET_WM_STATE'):
                return b'Y'
        return b'F'
def is_approval(raw):
    return raw in (b'Authorize Claude',b'Approve Claude','授权 Claude'.encode(),'授權 Claude'.encode())

def desktop_exe(pid):
    try:
        p=Path('/proc',str(pid))
        return p.stat().st_uid==os.getuid() and os.readlink(p/'exe') in (
            '/usr/lib/claude-desktop/claude-desktop','/usr/bin/claude-desktop')
    except (OSError,AttributeError):return False

def desktop_roots():
    # Read no command lines or environment variables. Include the start tick to reject PID reuse.
    procs={}
    for folder in Path('/proc').glob('[0-9]*'):
        try:
            pid=int(folder.name)
            if desktop_exe(pid):
                fields=(folder/'stat').read_text(errors='replace').rsplit(')',1)[1].split()
                if fields[0]!='Z':procs[pid]=(int(fields[1]),int(fields[19]))
        except (ValueError,IndexError,OSError):pass
    return {p:start for p,(parent,start) in procs.items() if parent not in procs}

def request_exit(allow_absent=False):
    # Only on explicit confirmation. Pin the single main process before signalling it once.
    try:
        roots=desktop_roots()
        if allow_absent and not roots:return 'absent'
        if len(roots)!=1:return 'unsafe'
        fd=os.pidfd_open(next(iter(roots)))
        try:
            if desktop_roots()!=roots:return 'unsafe'
            signal.pidfd_send_signal(fd,signal.SIGTERM)
            if not select.select([fd],[],[],18)[0]:return 'busy'
        finally:os.close(fd)
        return 'exited'
    except (AttributeError,OSError,ValueError):return 'unsafe'

def reopen_client():
    state=request_exit()
    if state!='exited':return state
    try:
        if not desktop_roots():launch_desktop()
        return 'started'
    except (OSError,ValueError,subprocess.SubprocessError):return 'unsafe'

def stop_for_update():
    # No PID based solely on an application name is ever signalled here.
    # If another process starts before installation the updater checks again.
    result=request_exit(allow_absent=True)
    if result=='absent':return not claudes()
    if result!='exited':return False
    # A terminal or a second desktop stays untouched. Let already exiting children drain.
    for _ in range(10):
        if desktop_roots():return False
        if not claudes():return True
        time.sleep(.15)
    return False

def prompts(rows,hidden=False):
    return [r for r in rows if r.get('approval') and r.get('alive',True) and r['local'] and
            (hidden or not r['hidden'])]
def choose(rows,preferred=None):
    # Never cover a pending app dialog or force a hidden parent in front of it.
    if prompts(rows) or any(not r['hidden'] and r['local'] and (r['modal'] or (r['parent'] and not r['normal'])) for r in rows):
        return None
    options=[r for r in rows if not r.get('approval') and r.get('alive',True) and r['normal'] and not r['parent'] and not r['modal'] and r['input'] and r['local']]
    if not options:return None
    def rank(r):
        return ((r['id'],r['pid'])==preferred,not r['hidden'],r['active'],r['stamp'],not r['full'])
    return max(options,key=rank)
class Live:
    """One lasting connection. Every message carries its number and the signature of this pair."""
    def __init__(self,s,k,session):
        self.s,self.k,self.session=s,k,session;self.sent=self.got=0;self.lock=threading.Lock()
    def put(self,body):
        with self.lock:
            self.sent+=1
            self.s.sendall(struct.pack('>I',len(body))+body+mac(self.k,b'live-guest'+self.session+struct.pack('>I',self.sent)+body))
    def tell(self,kind,**row):self.put(json.dumps({'t':kind,**row},ensure_ascii=False).encode())
    def take(self):
        size=struct.unpack('>I',recv(self.s,4))[0]
        if not 0<size<=4096:raise ValueError('size')
        body=recv(self.s,size);self.got+=1
        if not hmac.compare_digest(recv(self.s,32),mac(self.k,b'live-host'+self.session+struct.pack('>I',self.got)+body)):raise ValueError('mac')
        return json.loads(body)
    def end(self):
        try:self.s.shutdown(socket.SHUT_RDWR)
        except OSError:pass
class Together:
    """Claude draws its own window buttons. Here they act on the Windows window, and the bare Linux desktop stays out of sight."""
    def __init__(self,line):
        self.line=line;self.orders=queue.Queue();self.wake=os.pipe();self.stop=False
        self.restarting=threading.Lock()
        self.main=self.wide=self.pull=self.told=None;self.pids=set();self.since={};self.fixes=[]
        self.absent=False;self.before=self.holder=0;self.held=None
        self.thread=threading.Thread(target=self.run,daemon=True);self.thread.start()
    def order(self,row):self.orders.put(row);os.write(self.wake[1],b'.')
    def close(self):self.stop=True;os.write(self.wake[1],b'.');self.thread.join(3)
    def run(self):
        ui=self.ui=Screen();x=ui.x;raw=(C.c_long*24)();watched=set();soon=0
        fd=x.XConnectionNumber(ui.d);x.XSelectInput(ui.d,U(ui.root),C.c_long(1<<22))
        try:
            while not self.stop:
                if not x.XPending(ui.d):
                    ready=select.select([fd,self.wake[0]],[],[],soon or 1)[0]
                    if self.wake[0] in ready:os.read(self.wake[0],4096)
                while x.XPending(ui.d):x.XNextEvent(ui.d,C.byref(raw))
                while not self.orders.empty():quietly(self.obey,self.orders.get())
                if self.stop:break
                rows=ui.clients(True)
                for r in rows:
                    if r['claude'] and r['id'] not in watched:
                        watched.add(r['id']);x.XSelectInput(ui.d,U(r['id']),C.c_long(1<<22|1<<17))
                soon=self.look(rows,time.monotonic())
        except OSError:pass
        finally:
            # Windows is gone or asks again later. Claude gets its focus back in any case.
            quietly(self.front);x.XSync(ui.d,0);x.XCloseDisplay(ui.d)
            for f in self.wake:os.close(f)
    def pointer(self):
        a=[U(),U(),C.c_int(),C.c_int(),C.c_int(),C.c_int(),C.c_uint()]
        self.ui.x.XQueryPointer(self.ui.d,U(self.ui.root),*map(C.byref,a))
        return bool(a[6].value&0x100),a[2].value,a[3].value
    def widen(self,w):
        ui=self.ui;ui.notify(w,'_NET_WM_STATE',1,ui.atom('_NET_WM_STATE_MAXIMIZED_VERT'),ui.atom('_NET_WM_STATE_MAXIMIZED_HORZ'),2)
    def lasting(self,name,now,seconds):
        """True once the same thing has been seen for a while. Restarts and quick changes are not reported."""
        self.since={name:self.since.get(name,now)}
        return now-self.since[name]>=seconds
    def look(self,rows,now):
        """Compares the screen with what Windows knows. Returns when to look again, in seconds."""
        dialogs=prompts(rows)
        mains=[r for r in rows if r['claude'] and not r.get('approval') and r['normal'] and not r['parent'] and not r['modal']]
        seen=[r for r in mains if not r['hidden'] and r['local']]
        self.pids|={r['pid'] for r in mains if r['pid']}
        soon=0
        if seen:
            top=next((r for r in seen if r['id']==self.main),None) or max(seen,key=lambda r:(r['active'],r['stamp']))
            if top['id']!=self.main:self.main,self.wide,self.pull=top['id'],None,None
            if not dialogs:soon=self.shape(top,now)
        if self.absent:self.leave(rows)
        active=(self.ui.prop(self.ui.root,'_NET_ACTIVE_WINDOW') or [0])[0]
        over=next((r for r in rows if r['id']==active and not r['claude'] and r['normal'] and not r['parent'] and not r['hidden']
                   and r['width']>=500 and r['height']>=350),None)
        state='live' if seen or dialogs else 'min' if mains else 'closed' if any(Path('/proc',str(p)).is_dir() for p in self.pids) else 'gone'
        if seen and over:state='covered'
        # Before Claude was visible once, opening it is the business of the launcher.
        if state!=self.told and (self.told or state in ('live','covered')):
            if self.lasting(state,now,{'closed':.7,'gone':.7,'covered':.4,'min':.12}.get(state,0)):
                self.told=state;self.line.tell('window',s=state,name=over['name'][:40] if state=='covered' else '')
            else:soon=.05
        else:self.since={}
        return soon
    def shape(self,top,now):
        if top['wide'] or top['full']:self.wide,self.pull=True,None;return 0
        if not self.wide:return 0
        pressed,x,y=self.pointer()
        if self.pull is None:self.pull=(x,y)
        # Dragging the title bar also takes a window out of its full size. Wait until the button is let go.
        if pressed:return .05
        moved=max(abs(x-self.pull[0]),abs(y-self.pull[1]))>8
        self.wide=self.pull=None
        self.fixes=[at for at in self.fixes if now-at<10]+[now]
        if len(self.fixes)>8:return 0  # something else insists on this size
        self.widen(top['id'])
        if not moved:self.line.tell('max')
        return 0
    def leave(self,rows):
        """The Windows window is not in front. Claude has to know, or it would not send notifications."""
        x,d=self.ui.x,self.ui.d
        active=next((r for r in rows if r['active'] and r['claude']),None)
        if not active:return
        at,how=U(),C.c_int();x.XGetInputFocus(d,C.byref(at),C.byref(how))
        if at.value<=1 or at.value==self.holder:return
        if not self.holder:
            x.XCreateWindow.restype=U
            attrs=(C.c_ulong*15)();attrs[11]=1  # override_redirect
            self.holder=x.XCreateWindow(d,U(self.ui.root),-9,-9,1,1,0,0,2,None,U(1<<9),C.byref(attrs));x.XMapWindow(d,U(self.holder))
        self.before,self.held=at.value,active['id']
        x.XSetInputFocus(d,U(self.holder),1,U(0));x.XFlush(d)
    def front(self):
        x,d=self.ui.x,self.ui.d;self.absent=False;back,self.before,main,self.held=self.before,0,self.held,None
        if not back:return
        at,how=U(),C.c_int();x.XGetInputFocus(d,C.byref(at),C.byref(how))
        if at.value not in (0,1,self.holder):return
        x.XSetInputFocus(d,U(back),2,U(0));x.XSync(d,0)
        x.XGetInputFocus(d,C.byref(at),C.byref(how))
        if at.value!=back:self.ui.notify(main,'_NET_ACTIVE_WINDOW',2,0,0)
    def approval(self):
        boxes=prompts(self.ui.clients(),hidden=True)
        if len(boxes)!=1:return 'absent'
        self.held=None
        self.ui.notify(boxes[0]['id'],'_NET_ACTIVE_WINDOW',2,0,0)
        return 'found'
    def recover(self,row):
        tag=row.get('tag')
        if not isinstance(tag,str) or not re.fullmatch('[0-9a-f]{32}',tag):return
        if row['t']=='approval':
            self.line.tell('code',tag=tag,result=self.approval())
            return
        update=row['t']=='quit-update'
        if not self.restarting.acquire(False):
            if update:self.line.tell('quit',tag=tag,ok=False)
            else:self.line.tell('code',tag=tag,result='busy')
            return
        def run():
            try:
                if update:self.line.tell('quit',tag=tag,ok=stop_for_update())
                else:self.line.tell('code',tag=tag,result=reopen_client())
            except OSError:pass
            finally:self.restarting.release()
        threading.Thread(target=run,daemon=True).start()
    def show(self):
        rows=self.ui.clients()
        dialogs=prompts(rows)
        if dialogs:
            if len(dialogs)==1:self.ui.notify(dialogs[0]['id'],'_NET_ACTIVE_WINDOW',2,0,0)
            return
        mains=[r for r in rows if not r.get('approval') and r['normal'] and not r['parent'] and not r['modal']]
        top=next((r for r in mains if r['id']==self.main),None) or max(mains,key=lambda r:r['stamp'],default=None)
        if not top:
            launch_desktop();return
        self.held=None
        self.ui.notify(top['id'],'_NET_ACTIVE_WINDOW',2,0,0)
        if not top['wide']:self.widen(top['id'])
    def obey(self,row):
        kind=row.get('t')
        if kind=='front':self.front()
        elif kind=='away':self.absent=True
        elif kind=='open':self.show()
        elif kind in ('approval','reopen','quit-update'):self.recover(row)
        elif kind=='quit':threading.Thread(target=quietly,args=(farewell,self.line),daemon=True).start()
        elif kind=='colours':colours(row.get('dark'))
def claudes():
    """Programs of Claude that belong to this user, as the updater looks for them: number and parent."""
    found={}
    for p in Path('/proc').glob('[0-9]*'):
        try:
            if p.stat().st_uid!=os.getuid():continue
            name,rest=(p/'stat').read_text(errors='replace').split('(',1)[1].rsplit(')',1)
            if name.lower() in ('claude','claude-desktop','claude desktop') and rest.split()[0]!='Z':found[int(p.name)]=(name.lower(),int(rest.split()[1]))
        except (OSError,IndexError,ValueError):continue
    return found
def farewell(line,wait=20,find=claudes,end=os.kill):
    """Before an update. Claude is asked to end, as by its own menu, and never forced. A claude in a terminal is left alone.
    The answer says whether nothing of it is running any more."""
    first=find();below={p for p,(name,_) in first.items() if name!='claude'}
    # What Claude Desktop has started belongs to it.
    while True:
        more={p for p,(_,parent) in first.items() if parent in below}-below
        if not more:break
        below|=more
    def ask(numbers):
        for p in numbers:
            try:end(p,signal.SIGTERM)
            except OSError:pass
    ask(p for p,(name,parent) in first.items() if name!='claude' and parent not in below)
    until=time.monotonic()+wait;later=time.monotonic()+wait/3
    while (left:=find()) and time.monotonic()<until:
        if time.monotonic()>later:ask(set(left)&below);later=until
        time.sleep(.3)
    line.tell('quit',ok=not left)
def colours(dark):
    """Claude follows the light or dark setting of its desktop. None brings the owner's own setting back."""
    for schema in ('org.gnome.desktop.interface','org.x.apps.portal'):
        box,gio=settings(schema,'color-scheme')
        if not box:continue
        name=schema+'.before';now=box.get_string('color-scheme')
        if dark is None:
            want=recall(name)
            if want is None:continue
        else:
            remember(name,now);want='prefer-dark' if dark else 'default'
        if want!=now and want in ('default','prefer-dark','prefer-light'):box.set_string('color-scheme',want);gio.Settings.sync()
class Arrivals:
    """Notifications of Claude, and files that were saved to the download folder while the window is open."""
    LIMIT=500*1024*1024
    # Offers outlive a broken connection, and what was saved meanwhile is not forgotten.
    offers={};count=0;known=None;looked=0
    def __init__(self,line,folder=None):
        from gi.repository import Gio,GLib
        self.line=line;self.stop=threading.Event()
        self.folder=Path(folder or GLib.get_user_special_dir(GLib.UserDirectory.DIRECTORY_DOWNLOAD) or Path.home()/'Downloads')
        self.heard=queue.Queue();self.bus=None
        recent=Arrivals.known is not None and time.monotonic()-Arrivals.looked<900
        threading.Thread(target=self.watch,args=(Arrivals.known if recent else self.scan(),recent),daemon=True).start()
        quietly(self.hear,Gio,GLib)
    def close(self):
        self.stop.set();self.heard.put(None)
        if self.bus:quietly(self.bus.close_sync,None)
    # ---- notifications ----
    def hear(self,Gio,GLib):
        flags=Gio.DBusConnectionFlags.AUTHENTICATION_CLIENT|Gio.DBusConnectionFlags.MESSAGE_BUS_CONNECTION
        ask=Gio.bus_get_sync(Gio.BusType.SESSION,None)
        self.bus=Gio.DBusConnection.new_for_address_sync(Gio.dbus_address_get_for_bus_sync(Gio.BusType.SESSION,None),flags,None,None)
        def filter(bus,message,incoming):
            if incoming and message.get_member()=='Notify' and message.get_interface()=='org.freedesktop.Notifications':
                body=message.get_body()
                if body and body.get_type_string()=='(susssasa{sv}i)':self.heard.put((message.get_sender(),body.get_child_value(3).get_string(),body.get_child_value(4).get_string()))
                return None
            return message
        self.bus.add_filter(filter)
        # A listener on the desktop's own message bus. It hears notifications only and cannot answer or change them.
        self.bus.call_sync('org.freedesktop.DBus','/org/freedesktop/DBus','org.freedesktop.DBus.Monitoring','BecomeMonitor',
            GLib.Variant('(asu)',(["type='method_call',interface='org.freedesktop.Notifications',member='Notify'"],0)),None,0,3000,None)
        def pass_on():
            while True:
                item=self.heard.get()
                if item is None:return
                try:
                    pid=ask.call_sync('org.freedesktop.DBus','/org/freedesktop/DBus','org.freedesktop.DBus','GetConnectionUnixProcessID',
                        GLib.Variant('(s)',(item[0],)),None,0,1500,None).unpack()[0]
                    # Only the installed Claude itself. Other programs in the workstation do not reach Windows.
                    if not os.readlink('/proc/%d/exe'%pid).startswith(PROGRAM):continue
                    self.line.tell('note',title=plain(item[1],80),text=plain(item[2],220))
                except OSError:pass
                except GLib.Error:pass
        threading.Thread(target=pass_on,daemon=True).start()
    # ---- saved files ----
    def scan(self):
        rows={}
        try:
            with os.scandir(self.folder) as found:
                for e in found:
                    if e.name.startswith('.') or e.name.lower().endswith(('.crdownload','.part','.partial','.tmp')) or not e.is_file(follow_symlinks=False):continue
                    info=e.stat(follow_symlinks=False);rows[e.name]=(info.st_ino,info.st_mtime_ns,info.st_size)
                    if len(rows)>=5000:break
        except OSError:pass
        return rows
    def watch(self,known,again):
        last={}
        if again:
            now=self.scan()
            for ident,(name,mark) in list(self.offers.items())[-8:]:
                if now.get(name)!=mark:continue
                try:self.line.tell('file',id=ident,name=name,size=mark[2],old=True)
                except OSError:return
        while not self.stop.wait(.6):
            now=self.scan()
            for name,mark in now.items():
                # Complete means: it has content and did not change between two looks.
                if known.get(name)==mark or last.get(name)!=mark or not mark[2]:continue
                known[name]=mark
                Arrivals.count+=1;self.offers[self.count]=(name,mark)
                for old in list(self.offers)[:-100]:del self.offers[old]
                try:self.line.tell('file',id=self.count,name=name,size=mark[2])
                except OSError:return
            known={n:m for n,m in known.items() if n in now};last=now
            Arrivals.known,Arrivals.looked=known,time.monotonic()
    def order(self,row):
        if row.get('t')=='get':self.send(row.get('id'))
    def send(self,ident):
        name,mark=self.offers.get(ident,(None,None))
        why='gone'
        if name:
            try:
                fd=os.open(self.folder/name,os.O_RDONLY|os.O_NOFOLLOW|os.O_CLOEXEC)
                with open(fd,'rb') as f:
                    info=os.fstat(fd)
                    if not stat.S_ISREG(info.st_mode) or info.st_ino!=mark[0]:raise OSError()
                    size=info.st_size
                    if size>self.LIMIT:why='large';raise OSError()
                    self.line.tell('start',id=ident,name=name,size=size)
                    total=hashlib.sha256();left=size
                    while left:
                        part=f.read(min(65536,left))
                        if not part:break
                        total.update(part);left-=len(part);self.line.put(b'='+part)
                    self.line.tell('end',id=ident,ok=not left,sha=total.hexdigest());return
            except (FileNotFoundError,PermissionError,IsADirectoryError):pass
            except OSError as error:
                if error.errno not in (None,40):raise
        self.line.tell('end',id=ident,ok=False,why=why)
PROGRAM='/usr/lib/claude-desktop/'
def plain(text,most):
    text=' '.join(html.unescape(re.sub('<[^>]*>',' ',text)).split())
    text=re.sub('[\\x00-\\x1f\\x7f-\\x9f\\u202a-\\u202e\\u2066-\\u2069]','',text)
    return text if len(text)<=most else text[:most-1]+'…'
LINES={}
def live(s,k,session):
    s.sendall(b'Y'+mac(k,b'done'+session+b'N'+b'Y'))
    threading.Thread(target=stay,args=(Live(s,k,session),),daemon=True).start()
    return True
def stay(line):
    """Windows sends a sign of life every 15 seconds. Silence ends the connection and undoes what it changed."""
    worker=None
    with line.s:
        try:
            line.s.settimeout(50);role=line.take().get('role')
            kind={'window':Together,'owner':Arrivals}[role]
            old=LINES.get(role);LINES[role]=line
            if old:old.end()
            worker=kind(line)
            while True:
                row=line.take()
                if row.get('t')!='ping':worker.order(row)
        except Exception:pass
        finally:
            if worker:quietly(worker.close)
def listen(server,k):
    ui=Screen()
    quietly(awake)
    drive=BASE/'drive_mount.py'
    if drive.is_file() and not drive.is_symlink():
        try:
            subprocess.Popen(['/usr/bin/python3','-I','-B',str(drive)],cwd=BASE,stdin=subprocess.DEVNULL,
                             stdout=subprocess.DEVNULL,stderr=subprocess.DEVNULL,start_new_session=True)
        except OSError:
            pass
    # A user's choice expires with the current window and listener.
    pref=os.environ.pop('CVM_DESKTOP_CHOICE','')
    if re.fullmatch(r'[0-9]{1,10},[0-9]{1,10}',pref):
        ui.preferred=tuple(map(int,pref.split(',')))
    while True:
        s,_=server.accept();kept=False
        try:s.settimeout(4);kept=serve_one(s,k,ui.act) is True
        except Exception:pass
        finally:
            if not kept:s.close()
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
