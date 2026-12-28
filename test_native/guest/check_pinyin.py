"""Real Fcitx 5 and GTK on the private, NIC-free acceptance display. Never run on a user desktop.
Run from the same read-only test disc as the reviewed native_ime.py and input_form.py helper.
Only the focused window created by the test can receive the fixed sample. No Enter, no clipboard.
"""
# Run only as labstep in the offline, private Xorg lab. No shell, no external user session.
from pathlib import Path
import os,sys,time,threading,json,importlib.util,subprocess,traceback,struct
from gi.repository import Gio,GLib
def tell(msg): print('CVM15X '+msg,flush=True)
D=Path(__file__).resolve().parent
if (__name__!='__main__' or not __debug__ or os.getuid()==0 or os.environ.get('DISPLAY')!=':77'
        or not os.environ['HOME'].startswith('/opt/lab15/r')
        or os.environ.get('XAUTHORITY')!='/opt/lab15/profile/.Xauthority'
        or sorted(os.listdir('/sys/class/net'))!=['lo']):
    raise SystemExit('Private offline Xorg test display required')
spec=importlib.util.spec_from_file_location('native_ime',D/'native_ime.py')
n=importlib.util.module_from_spec(spec);spec.loader.exec_module(n)
bus=Gio.bus_get_sync(Gio.BusType.SESSION,None);service=n.Service(bus,Gio,GLib)
switch=n.system_switch(service)
run=n.runner(GLib);act=n.actions(service,switch,run)
threading.Thread(target=GLib.MainLoop().run,daemon=True).start()
def remote(*args):
    try:
        p=subprocess.run(['fcitx5-remote','--check',*args],stdin=subprocess.DEVNULL,stdout=subprocess.PIPE,stderr=subprocess.DEVNULL,timeout=1.8)
        return p.stdout.decode('utf8').strip() if not p.returncode else 'off'
    except Exception:return 'err'
def state():
    a,b=remote(),remote('-n')
    return 's'+(a if a in ('0','1','2','off','err') else 'na')+'_'+(b if b in ('keyboard-us','pinyin','off','err') else 'nil')
def until(fn,seconds=3):
    end=time.monotonic()+seconds
    while time.monotonic()<end:
        if fn():return True
        time.sleep(.04)
    return False
import ctypes as C
def bind(lib,name,restype,*params):
    fn=getattr(lib,name)
    fn.restype=restype
    fn.argtypes=list(params)
    return fn
U=C.c_ulong;V=C.c_void_p;I=C.c_int
x=C.CDLL('libX11.so.6');xt=C.CDLL('libXtst.so.6')
xd=bind(x,'XOpenDisplay',V,C.c_char_p)(b':77')
assert xd
setfocus=bind(x,'XSetInputFocus',I,V,U,I,U)
getfocus=bind(x,'XGetInputFocus',I,V,C.POINTER(U),C.POINTER(I))
sync=bind(x,'XSync',I,V,I)
codeof=bind(x,'XKeysymToKeycode',C.c_ubyte,V,U)
keyof=bind(x,'XStringToKeysym',U,C.c_char_p)
send=bind(xt,'XTestFakeKeyEvent',I,V,C.c_uint,I,U)
def focused():
    focus,rv=U(),I()
    getfocus(xd,C.byref(focus),C.byref(rv))
    return focus.value
class Entry:
    def __init__(self):
        self.p=subprocess.Popen(['/usr/bin/python3','-I','-B',str(D/'input_form.py'),'--self-xid'],stdin=subprocess.PIPE,stdout=subprocess.PIPE,text=True,bufsize=1)
        self.value='';self.submit=False
        msg=self.p.stdout.readline().strip()
        if not msg.isnumeric():raise ValueError('missing test form')
        self.win=int(msg)
        threading.Thread(target=self.receive,daemon=True).start()
        self.focus()
    def focus(self):
        setfocus(xd,self.win,2,0);sync(xd,0);time.sleep(.28)
        assert focused()==self.win
    def receive(self):
        for line in self.p.stdout:
            if line.startswith('a '):self.value=json.loads(line[2:])
            elif line.startswith('SUBMIT'):self.submit=True
            elif line.startswith('at-end'):self.at_end=True
    def clear(self):
        self.p.stdin.write("clear\n");self.p.stdin.flush();time.sleep(.14)
        assert not self.value
    def press(self,name,down):
        assert focused()==self.win
        sym=keyof(name.encode("ascii"))
        assert sym
        code=codeof(xd,sym);assert code
        send(xd,code,down,0);sync(xd,0);time.sleep(.035)
    def chord(self):
        self.press('Control_L',1);self.press('space',1);self.press('space',0);self.press('Control_L',0);time.sleep(.24)
    def word(self):
        self.clear()
        for key in list('nihao')+['space']:
            self.press(key,1);self.press(key,0)
        time.sleep(.35)
        val=self.value
        kind='ok' if val=='你好' else 'ascii' if val.strip()=='nihao' else 'empty' if not val else 'other'
        self.press('Escape',1);self.press('Escape',0)
        self.clear()
        return kind
    def done(self):
        self.p.terminate();self.p.wait(3)
def verify_geometry():
    assert act(b'W',n.PROTOCOL)[0]==b'2'
    box=Entry()
    try:
        assert until(lambda:act(b'C',b'')[0]==b'Y')
        assert until(lambda:service.position.link is not None)
        tell('PASS optional-bus-local')
        for key in ('b','a'):
            box.p.stdin.write(key+'\n');box.p.stdin.flush();time.sleep(.3)
        assert until(lambda:service.position.target is not None)
        assert service.position.read(service.bus.get_unique_name(),service.position.target) is None
        tell('PASS refuse-other-process')
        for count in range(3):
            ident=struct.pack('!I',count)
            assert act(b'B',ident)[0]==b'Y'
            ok,ack=act(b'T',ident+'测试'.encode())
            assert ok==b'Y' and until(lambda:box.value=='测试'*(count+1))
            assert until(lambda:service.position.target is not None)
            time.sleep(.2)
            expected=service.caret()[1]
            assert ack[0]==expected[0]
            stale=(expected[0]+(68,38,12)[count],expected[1]+9,1,expected[3])
            def delay():
                service.contexts[service.focus]['rect']=stale
                return service.caret()
            assert run(delay)[1]==stale
            t=time.monotonic()
            status,fresh=act(b'C',b'')
            ms=int((time.monotonic()-t)*1000)
            tell(f'INFO gtk={expected[0]} old={stale[0]} poll={fresh[0]} ack={ack[0]} millis={ms}')
            assert status==b'Y' and fresh[0]==expected[0]
            assert act(b'B',ident)[1]==fresh
        tell('PASS stale-caret-geometry 3')
        assert not box.submit
        # A reply for the old field must not reposition the new one.
        ticket=run(service.location)
        box.p.stdin.write('b\n');box.p.stdin.flush();time.sleep(.3)
        assert run(lambda:service.refresh(ticket,stale))[1]!=stale
        tell('PASS stale-focus-refused')
        box.p.stdin.write('pw\n');box.p.stdin.flush();time.sleep(.3)
        assert run(service.location) is None and act(b'C',b'')[0]==b'S'
        assert act(b'B',ident)[0]==b'S'
        assert act(b'T',ident+'测试'.encode())[0]==b'S'
        tell('PASS private-target')
        source=service.position
        box.p.stdin.write('a\n');box.p.stdin.flush();time.sleep(.3)
        assert until(lambda:service.focus and service.caret()[0]==b'Y')
        # Gtk.Entry selects the whole value on focus. Choose the end explicitly for an append test.
        box.at_end=False
        box.p.stdin.write('end_a\n');box.p.stdin.flush()
        assert until(lambda:box.at_end)
        source.close()
        assert act(b'C',b'')==service.caret()
        ident=struct.pack('!I',100)
        assert act(b'B',ident)[0]==b'Y'
        assert act(b'T',ident+'续'.encode())[0]==b'Y'
        assert until(lambda:box.value=='测试'*3+'续') and not box.submit
        tell('PASS bus-absent-fallback-once')
        assert act(b'L',b'')[0]==b'F'
        assert source.target is None and source.link is None and service.position is None
        tell('PASS switch-closed')
    finally:box.done()

def observe():
    n.fcitx('fcitx5','-d')
    assert until(lambda:remote() in ('0','1','2'),4)
    assert act(b'L',b'')[0]==b'N', 'a daemon without a target must not report success'
    tell('PASS no-target-refused')
    box=Entry()
    try:
        assert until(lambda:remote() in ('1','2'))
        remote('-s','pinyin');time.sleep(.25)
        assert box.word()=='ok'
        tell('PASS initial-pinyin')
        last=None
        for i in range(10):
            t=time.monotonic()
            assert act(b'W',n.PROTOCOL)[0]==b'2'
            assert until(lambda:act(b'C',b'')[0]==b'Y')
            assert service.bus!=bus and not bus.is_closed() and service.bus.get_unique_name()!=last
            last=service.bus.get_unique_name()
            ident=struct.pack('!I',i+1)
            assert act(b'B',ident)[0]==b'Y'
            assert act(b'T',ident+'甲'.encode())[0]==b'Y'
            assert until(lambda:box.value=='甲')
            wait_ms=int(1000*(time.monotonic()-t))
            box.clear()
            old_channel=service.bus
            t=time.monotonic()
            assert act(b'L',b'')[0]==b'F'
            ms=int(1000*(time.monotonic()-t))
            assert old_channel.is_closed() and not bus.is_closed()
            assert not service.watches and not service.contexts and service.focus is None
            assert state()=='s2_pinyin' and box.word()=='ok'
            box.chord();assert box.word()=='ascii'
            box.chord();assert box.word()=='ok'
            assert not box.submit
            tell('PASS cycle='+str(i+1)+' Wms='+str(wait_ms)+' Lms='+str(ms)+' pinyin=1 en=1 zh=1')
        # The menu may steal focus briefly. A running daemon alone cannot acknowledge a handover.
        assert act(b'W',n.PROTOCOL)[0]==b'2' and until(lambda:act(b'C',b'')[0]==b'Y')
        setfocus(xd,1,2,0);sync(xd,0)
        assert until(lambda:act(b'C',b'')[0]!=b'Y')
        resume=threading.Timer(.55,box.focus)
        resume.start()
        result=act(b'L',b'')[0]
        resume.join(2)
        assert not resume.is_alive() and result==b'F' and state()=='s2_pinyin' and box.word()=='ok'
        tell('PASS delayed-focus-pinyin')
        assert act(b'W',n.PROTOCOL)[0]==b'2' and until(lambda:act(b'C',b'')[0]==b'Y')
        assert act(b'B',ident)[0]==b'Y'
        def leaving():return switch.linux(),(0,0,0,0)
        run(leaving,12)
        assert until(lambda:remote() in ('1','2'))
        assert not service.active and not service.contexts and not service.watches
        assert act(b'W',n.PROTOCOL)[0]==b'2' and until(lambda:act(b'C',b'')[0]==b'Y')
        assert act(b'T',ident+'甲'.encode())[0]!=b'Y'
        time.sleep(.20);assert not box.value
        assert act(b'L',b'')[0]==b'F' and box.word()=='ok'
        tell('PASS channel-lost-reacquire-old-text-refused')
        assert not box.submit and not box.value
        tell('PASS no-submit')
    finally:box.done()
try:
    if sys.argv[1:]==['--geometry']:verify_geometry()
    else:observe()
except Exception as e:
    tell('FAIL case='+type(e).__name__+' line='+str(traceback.extract_tb(e.__traceback__)[-1].lineno))
    raise
finally:
    if service.active:run(lambda:(service.release(),()))
    remote('-e')
